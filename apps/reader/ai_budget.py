"""A single gate for AI spend and concurrency.

Every model request reserves tokens before it leaves the process. A reservation
carries its own id and the original day/month keys, so a request that crosses
midnight is settled against the period it actually started in and a duplicate
settle cannot refund twice. Concurrency slots are owned by the caller: an old
request cannot release a slot acquired by a newer request.

Budgets default to 0 (off) so an existing installation keeps working. Setting
AI_DAILY_TOKEN_BUDGET or AI_MONTHLY_TOKEN_BUDGET turns the gate on. A configured
budget with an unavailable Redis counter fails closed.
"""

import datetime
import logging
import time
import uuid

import redis
from django.conf import settings

logger = logging.getLogger(__name__)


class BudgetUnavailable(RuntimeError):
    """The counter store is down while a budget or slot limit is configured."""


class Reservation(int):
    """An integer amount plus the identity needed for an idempotent settle."""

    def __new__(cls, amount, reservation_id="", day_key="", month_key=""):
        value = super().__new__(cls, int(amount))
        value.id = reservation_id
        value.day_key = day_key
        value.month_key = month_key
        return value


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
redis.call('HSET', KEYS[3], 'amount', amount, 'day', KEYS[1], 'month', KEYS[2])
redis.call('EXPIRE', KEYS[3], ARGV[6])
return 1
"""

_SETTLE_LUA = """
if redis.call('SETNX', KEYS[3], '1') == 0 then return 0 end
local amount = tonumber(ARGV[1])
local actual = tonumber(ARGV[2])
local difference = amount - actual
if difference ~= 0 then
  redis.call('INCRBY', KEYS[1], -difference)
  redis.call('INCRBY', KEYS[2], -difference)
end
redis.call('EXPIRE', KEYS[3], ARGV[3])
redis.call('DEL', KEYS[4])
return 1
"""

_UNKNOWN_LUA = """
if redis.call('SETNX', KEYS[2], '1') == 0 then return 0 end
redis.call('INCRBY', KEYS[1], tonumber(ARGV[1]))
redis.call('EXPIRE', KEYS[1], ARGV[2])
redis.call('EXPIRE', KEYS[2], ARGV[2])
return 1
"""

_SLOT_ACQUIRE_LUA = """
local now = tonumber(ARGV[2])
local ttl = tonumber(ARGV[3])
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', now)
local current = redis.call('ZCARD', KEYS[1])
if current >= tonumber(ARGV[1]) then return 0 end
redis.call('ZADD', KEYS[1], now + ttl, ARGV[4])
-- Do not shorten the key lifetime when a later request has a shorter TTL:
-- the set must outlive every token already in it.
local current_ttl = redis.call('TTL', KEYS[1])
if current_ttl < 0 or current_ttl < ttl * 2 then
  redis.call('EXPIRE', KEYS[1], ttl * 2)
end
return 1
"""

_SLOT_RELEASE_LUA = """
return redis.call('ZREM', KEYS[1], ARGV[1])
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
    reservation_id = uuid.uuid4().hex
    reservation_key = "ai:budget:reservation:%s" % reservation_id
    try:
        allowed = _client().eval(
            _RESERVE_LUA,
            3,
            day_key,
            month_key,
            reservation_key,
            int(tokens),
            day_limit,
            month_limit,
            90000,
            4000000,
            604800,
        )
    except Exception as error:  # noqa: BLE001 - a budget that cannot count must not spend
        logger.warning("AI budget counter unavailable; refusing the call", exc_info=True)
        raise BudgetUnavailable("the AI budget counter is unavailable") from error
    if int(allowed) != 1:
        return None
    return Reservation(int(tokens), reservation_id, day_key, month_key)


def settle(reserved, actual):
    """Return the unused part of a reservation and charge any overshoot.

    The original day/month keys are used, not the current clock, and the
    reservation id makes the operation idempotent. A negative difference charges
    the overshoot rather than hiding it.
    """
    if not reserved:
        return
    amount = int(reserved)
    actual = int(actual or 0)
    reservation_id = getattr(reserved, "id", "")
    if not reservation_id:
        # Legacy integer reservation: keep the old behavior for callers/tests that
        # did not go through reserve().
        difference = amount - actual
        if difference == 0:
            return
        day_key, month_key = _keys()
        try:
            client = _client()
            client.decrby(day_key, difference)
            client.decrby(month_key, difference)
        except Exception:  # noqa: BLE001
            logger.warning("could not settle the AI budget reservation", exc_info=True)
        return
    day_key = getattr(reserved, "day_key", "") or _keys()[0]
    month_key = getattr(reserved, "month_key", "") or _keys()[1]
    settled_key = "ai:budget:settled:%s" % reservation_id
    reservation_key = "ai:budget:reservation:%s" % reservation_id
    try:
        _client().eval(
            _SETTLE_LUA,
            4,
            day_key,
            month_key,
            settled_key,
            reservation_key,
            amount,
            actual,
            604800,
        )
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
    amount = int(reserved)
    reservation_id = getattr(reserved, "id", "")
    key = "ai:budget:unknown"
    try:
        client = _client()
        if reservation_id:
            client.eval(
                _UNKNOWN_LUA,
                2,
                key,
                "ai:budget:unknown:%s" % reservation_id,
                amount,
                604800,
            )
        else:
            client.incrby(key, amount)
            client.expire(key, 4000000)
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


def acquire_slot(owner=None, ttl=300):
    """Acquire one owned concurrency slot.

    Returns a truthy token that must be passed to release_slot(). With no
    configured limit it returns True and release is a no-op. A configured limit
    with a broken counter fails closed instead of silently allowing a request.
    """
    limit = _slot_limit()
    if limit <= 0:
        return True
    token = str(owner or uuid.uuid4().hex)
    ttl = max(30, min(int(ttl or 300), 3600))
    now = time.time()
    try:
        acquired = _client().eval(
            _SLOT_ACQUIRE_LUA,
            1,
            "ai:concurrent:owners",
            limit,
            now,
            ttl,
            token,
        )
    except Exception as error:  # noqa: BLE001
        logger.warning("AI concurrency counter unavailable; refusing the call", exc_info=True)
        raise BudgetUnavailable("the AI concurrency counter is unavailable") from error
    return token if int(acquired) == 1 else None


def release_slot(token):
    """Release only the slot owned by `token`; an old request cannot free a new one."""
    if not token or token is True:
        return False
    try:
        return bool(
            _client().eval(_SLOT_RELEASE_LUA, 1, "ai:concurrent:owners", token)
        )
    except Exception:  # noqa: BLE001
        logger.warning("could not release the AI concurrency slot", exc_info=True)
        return False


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
            "concurrent": int(client.zcard("ai:concurrent:owners") or 0),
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
            "unknown": None,
        }
