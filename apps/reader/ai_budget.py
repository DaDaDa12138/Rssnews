"""R02-G: a single gate for AI spend and concurrency.

Every model call reserves tokens before the request leaves the process. The
reservation is a Redis counter guarded by a Lua script, so fifty concurrent
requests cannot all read the same remaining budget and then overspend. Actual
usage from the provider settles the reservation; a cached summary never reserves.

Budgets default to 0 (off) so an existing installation keeps working. Setting
AI_DAILY_TOKEN_BUDGET or AI_MONTHLY_TOKEN_BUDGET turns the gate on.
"""

import datetime
import logging
import time

import redis
from django.conf import settings

logger = logging.getLogger(__name__)


class BudgetUnavailable(RuntimeError):
    """The counter store is down while a budget is configured.

    Failing closed is deliberate: silently allowing calls would spend money the
    operator asked to cap. Callers turn this into a 503, not a 429.
    """

_RESERVE_LUA = """
local day = redis.call('GET', KEYS[1]) or '0'
local month = redis.call('GET', KEYS[2]) or '0'
local amount = tonumber(ARGV[1])
local day_limit = tonumber(ARGV[2])
local month_limit = tonumber(ARGV[3])
if day_limit > 0 and tonumber(day) + amount > day_limit then return 0 end
if month_limit > 0 and tonumber(month) + amount > month_limit then return 0 end
redis.call('INCRBY', KEYS[1], amount)
redis.call('INCRBY', KEYS[2], amount)
redis.call('EXPIRE', KEYS[1], ARGV[4])
redis.call('EXPIRE', KEYS[2], ARGV[5])
return 1
"""

_SLOT_LUA = """
local current = tonumber(redis.call('GET', KEYS[1]) or '0')
if current >= tonumber(ARGV[1]) then return 0 end
redis.call('INCR', KEYS[1])
redis.call('EXPIRE', KEYS[1], ARGV[2])
return 1
"""


def _client():
    return redis.Redis(connection_pool=settings.REDIS_POOL)


def _keys():
    now = datetime.datetime.utcnow()
    return (
        "ai:budget:day:%s" % now.strftime("%Y%m%d"),
        "ai:budget:month:%s" % now.strftime("%Y%m"),
    )


def _row():
    """The settings row, if the reader ever saved one (no import at module load)."""
    try:
        from apps.reader.models import AISettings

        return AISettings.load()
    except Exception:  # noqa: BLE001 - a missing table during migrations means env only
        return None


def limits():
    row = _row()
    day = int(getattr(row, "daily_token_budget", 0) or 0) if row else 0
    month = int(getattr(row, "monthly_token_budget", 0) or 0) if row else 0
    return (
        day or int(getattr(settings, "AI_DAILY_TOKEN_BUDGET", 0) or 0),
        month or int(getattr(settings, "AI_MONTHLY_TOKEN_BUDGET", 0) or 0),
    )


def estimate_tokens(prompt, max_tokens):
    return max(1, len(prompt or "") // 4) + max(1, int(max_tokens or 0))


def reserve(tokens):
    """Reserve `tokens` or return None when the budget would be exceeded."""
    day_limit, month_limit = limits()
    if day_limit <= 0 and month_limit <= 0:
        return 0
    day_key, month_key = _keys()
    try:
        allowed = _client().eval(
            _RESERVE_LUA,
            2,
            day_key,
            month_key,
            int(tokens),
            day_limit,
            month_limit,
            90000,
            4000000,
        )
    except Exception as error:  # noqa: BLE001 - a budget that cannot count must not spend
        logger.warning("AI budget counter unavailable; refusing the call", exc_info=True)
        raise BudgetUnavailable("the AI budget counter is unavailable") from error
    if int(allowed) != 1:
        return None
    return int(tokens)


def settle(reserved, actual):
    """Return the unused part of a reservation and charge any overshoot.

    `actual` must be real provider usage when the gateway reports it, otherwise the
    reservation estimate. A negative difference charges the overshoot, which is
    recorded rather than hidden: the next call is then refused by the same limit.
    """
    if not reserved:
        return
    difference = int(reserved) - int(actual or 0)
    if difference == 0:
        return
    day_key, month_key = _keys()
    try:
        client = _client()
        client.decrby(day_key, difference)
        client.decrby(month_key, difference)
    except Exception:  # noqa: BLE001
        logger.warning("could not settle the AI budget reservation", exc_info=True)


def mark_unknown(reserved):
    """Keep a reservation whose request may have reached the provider.

    A timeout after the bytes left the process cannot be refunded honestly: the
    provider may bill it. The budget keeps the charge and the unknown counter makes
    the uncertainty visible instead of pretending the call was free.
    """
    if not reserved:
        return
    try:
        client = _client()
        client.incrby("ai:budget:unknown", int(reserved))
        client.expire("ai:budget:unknown", 4000000)
    except Exception:  # noqa: BLE001
        logger.warning("could not record an unknown AI charge", exc_info=True)


def _slot_limit():
    """The DB setting is the live one; env is only the deployment default."""
    row = _row()
    limit = int(getattr(row, "max_concurrent", 0) or 0) if row else 0
    return limit or int(getattr(settings, "AI_MAX_CONCURRENT", 0) or 0)


def concurrency_limit():
    """The effective limit for callers that need to size a worker pool."""
    return _slot_limit()


def acquire_slot():
    limit = _slot_limit()
    if limit <= 0:
        return True
    try:
        return int(_client().eval(_SLOT_LUA, 1, "ai:concurrent", limit, 300)) == 1
    except Exception:  # noqa: BLE001
        logger.warning("AI concurrency counter unavailable; allowing the call", exc_info=True)
        return True


def release_slot():
    if _slot_limit() <= 0:
        return
    try:
        client = _client()
        if int(client.get("ai:concurrent") or 0) > 0:
            client.decr("ai:concurrent")
    except Exception:  # noqa: BLE001
        pass


def usage_snapshot():
    """Numbers for the settings page: used, limits and live reservations."""
    day_limit, month_limit = limits()
    day_key, month_key = _keys()
    try:
        client = _client()
        return {
            "day": int(client.get(day_key) or 0),
            "month": int(client.get(month_key) or 0),
            "day_limit": day_limit,
            "month_limit": month_limit,
            "concurrent": int(client.get("ai:concurrent") or 0),
            "max_concurrent": (
                int(getattr(_row(), "max_concurrent", 0) or 0)
                or int(getattr(settings, "AI_MAX_CONCURRENT", 0) or 0)
            ),
            "unknown": int(client.get("ai:budget:unknown") or 0),
            "checked_at": time.time(),
        }
    except Exception:  # noqa: BLE001
        return {
            "day": None,
            "month": None,
            "day_limit": day_limit,
            "month_limit": month_limit,
            "concurrent": None,
            "max_concurrent": (
                int(getattr(_row(), "max_concurrent", 0) or 0)
                or int(getattr(settings, "AI_MAX_CONCURRENT", 0) or 0)
            ),
            "unknown": int(client.get("ai:budget:unknown") or 0),
        }
