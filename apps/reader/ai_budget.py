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

import contextvars
import datetime
import json
import logging
import re
import time
import uuid

import redis
from django.conf import settings

logger = logging.getLogger(__name__)


class BudgetUnavailable(RuntimeError):
    """The counter store is down while a budget or slot limit is configured."""


class Reservation(int):
    """An integer amount plus the identity needed for an idempotent settle."""

    def __new__(
        cls,
        amount,
        reservation_id="",
        day_key="",
        month_key="",
        automatic=False,
        auto_day_key="",
        auto_month_key="",
    ):
        value = super().__new__(cls, int(amount))
        value.id = reservation_id
        value.day_key = day_key
        value.month_key = month_key
        value.automatic = bool(automatic)
        value.auto_day_key = auto_day_key
        value.auto_month_key = auto_month_key
        return value


_CATEGORY = contextvars.ContextVar("ai_budget_category", default="manual")


def set_category(category):
    """Mark the current execution as manual or scheduled for nested calls."""
    category = "scheduled" if category == "scheduled" else "manual"
    return _CATEGORY.set(category)


def reset_category(token):
    try:
        _CATEGORY.reset(token)
    except ValueError:
        _CATEGORY.set("manual")


def current_category():
    return _CATEGORY.get()


# R54 run-scoped ledger: compact reservation events for one digest job. The
# contextvar is handed to map workers explicitly (ThreadPoolExecutor does not
# copy it). Events contain token amounts and reservation ids only — never a
# prompt, article body, endpoint or credential.
_LEDGER_JOB = contextvars.ContextVar("ai_budget_ledger_job", default=None)


def set_ledger_job(job_id):
    return _LEDGER_JOB.set(str(job_id) if job_id not in (None, "") else None)


def reset_ledger_job(token):
    try:
        _LEDGER_JOB.reset(token)
    except ValueError:
        _LEDGER_JOB.set(None)


def _ledger_event(event, tokens=0, reservation_id="", **fields):
    job_id = _LEDGER_JOB.get()
    if not job_id:
        return
    payload = {
        "event": event,
        "tokens": int(tokens or 0),
        "reservation_id": str(reservation_id or ""),
        "at": round(time.time(), 3),
    }
    payload.update(fields)
    try:
        client = _client()
        key = "ai:budget:ledger:%s" % job_id
        client.rpush(key, json.dumps(payload, separators=(",", ":"), sort_keys=True))
        client.ltrim(key, -400, -1)
        client.expire(key, 86400)
    except Exception:  # noqa: BLE001 - the ledger must never fail a paid call
        logger.debug("could not record an AI budget ledger event", exc_info=True)


def ledger_events(job_id, since=None):
    """Read back the compact budget events for one run, oldest first."""
    if job_id in (None, ""):
        return []
    try:
        raw = _client().lrange("ai:budget:ledger:%s" % job_id, 0, -1)
    except Exception:  # noqa: BLE001 - a receipt is best effort
        logger.debug("could not read the AI budget ledger", exc_info=True)
        return []
    events = []
    for item in raw or []:
        try:
            event = json.loads(item)
        except (TypeError, ValueError):
            continue
        if not isinstance(event, dict):
            continue
        if since is not None:
            try:
                if float(event.get("at") or 0) < float(since):
                    continue
            except (TypeError, ValueError):
                continue
        events.append(event)
    return events



# R37 scoped campaign guard. The scope is a deliberate operator allow-list of
# user ids, used only for a bounded release validation; ordinary accounts keep
# their existing limits. Redis counters are per user and fail closed.
_CAMPAIGN = contextvars.ContextVar("ai_budget_campaign", default=None)

_CAMPAIGN_JOB_LUA = """
if redis.call('SISMEMBER', KEYS[2], ARGV[1]) == 1 then return 1 end
local jobs = tonumber(redis.call('GET', KEYS[1]) or '0')
if jobs >= tonumber(ARGV[2]) then return 0 end
redis.call('INCR', KEYS[1])
redis.call('SADD', KEYS[2], ARGV[1])
redis.call('EXPIRE', KEYS[1], ARGV[3])
redis.call('EXPIRE', KEYS[2], ARGV[3])
return 1
"""

_CAMPAIGN_RESERVE_LUA = """
local attempts = tonumber(redis.call('GET', KEYS[1]) or '0')
local tokens = tonumber(redis.call('GET', KEYS[2]) or '0')
local amount = tonumber(ARGV[1])
if attempts + 1 > tonumber(ARGV[2]) then return 0 end
if tokens + amount > tonumber(ARGV[3]) then return 0 end
redis.call('INCR', KEYS[1])
redis.call('INCRBY', KEYS[2], amount)
redis.call('HSET', KEYS[3], 'amount', amount, 'settled', '0')
redis.call('EXPIRE', KEYS[1], ARGV[4])
redis.call('EXPIRE', KEYS[2], ARGV[4])
redis.call('EXPIRE', KEYS[3], ARGV[4])
return 1
"""

_CAMPAIGN_SETTLE_LUA = """
if redis.call('SETNX', KEYS[2], '1') == 0 then return 0 end
local difference = tonumber(ARGV[1]) - tonumber(ARGV[2])
if difference ~= 0 then redis.call('INCRBY', KEYS[1], -difference) end
redis.call('EXPIRE', KEYS[1], ARGV[3])
redis.call('EXPIRE', KEYS[2], ARGV[3])
return 1
"""


def campaign_user_scope(user_id):
    users = [str(value) for value in (getattr(settings, "AI_CAMPAIGN_USERS", []) or [])]
    return str(user_id) if user_id is not None and str(user_id) in users else None


def set_campaign_user(user_id):
    return _CAMPAIGN.set(campaign_user_scope(user_id))


def campaign_user():
    """Return the active campaign user, if any."""
    return _CAMPAIGN.get()


def reset_campaign_user(token):
    try:
        _CAMPAIGN.reset(token)
    except ValueError:
        _CAMPAIGN.set(None)


def campaign_limits():
    return {
        "jobs": max(0, int(getattr(settings, "AI_CAMPAIGN_MAX_JOBS", 3) or 0)),
        "attempts": max(0, int(getattr(settings, "AI_CAMPAIGN_MAX_ATTEMPTS", 20) or 0)),
        "tokens": max(0, int(getattr(settings, "AI_CAMPAIGN_MAX_TOKENS", 200000) or 0)),
        "ttl": max(60, int(getattr(settings, "AI_CAMPAIGN_TTL", 86400 * 7) or 86400 * 7)),
    }


def _campaign_keys(user):
    return (
        "ai:campaign:%s:jobs" % user,
        "ai:campaign:%s:jobset" % user,
        "ai:campaign:%s:attempts" % user,
        "ai:campaign:%s:tokens" % user,
    )


def campaign_admit_job(digest_id, user_id):
    """Count one user-confirmed generation job, idempotently by digest id."""
    user = campaign_user_scope(user_id)
    if not user:
        return True
    limits = campaign_limits()
    if limits["jobs"] <= 0:
        return True
    keys = _campaign_keys(user)
    try:
        allowed = _client().eval(
            _CAMPAIGN_JOB_LUA, 2, keys[0], keys[1],
            str(digest_id), limits["jobs"], limits["ttl"],
        )
    except redis.RedisError as error:
        raise BudgetUnavailable("campaign budget counter is unavailable") from error
    return bool(allowed)


def campaign_reserve(tokens):
    """Reserve one network attempt and its conservative token amount.

    Returns "" when no campaign is active, None when denied, or a reservation id.
    """
    user = _CAMPAIGN.get()
    if not user:
        return ""
    limits = campaign_limits()
    if limits["attempts"] <= 0 or limits["tokens"] <= 0:
        return ""
    keys = _campaign_keys(user)
    reservation_id = uuid.uuid4().hex
    try:
        allowed = _client().eval(
            _CAMPAIGN_RESERVE_LUA, 3,
            keys[2], keys[3], "ai:campaign:%s:reservation:%s" % (user, reservation_id),
            int(tokens), limits["attempts"], limits["tokens"], limits["ttl"],
        )
    except redis.RedisError as error:
        raise BudgetUnavailable("campaign budget counter is unavailable") from error
    return reservation_id if allowed else None


def campaign_settle(reservation_id, reserved, actual):
    if not reservation_id:
        return
    user = _CAMPAIGN.get()
    if not user:
        return
    limits = campaign_limits()
    try:
        _client().eval(
            _CAMPAIGN_SETTLE_LUA, 2,
            "ai:campaign:%s:tokens" % user,
            "ai:campaign:%s:settled:%s" % (user, reservation_id),
            int(reserved), int(actual or 0), limits["ttl"],
        )
    except redis.RedisError:
        logger.warning("campaign settlement unavailable; reservation stays held")


def campaign_snapshot(user_id):
    user = campaign_user_scope(user_id)
    if not user:
        return {}
    keys = _campaign_keys(user)
    try:
        pipe = _client().pipeline()
        pipe.get(keys[0])
        pipe.get(keys[2])
        pipe.get(keys[3])
        jobs, attempts, tokens = pipe.execute()
    except redis.RedisError:
        return {"unavailable": True}
    return {
        "user_id": user,
        "jobs": int(jobs or 0),
        "attempts": int(attempts or 0),
        "tokens": int(tokens or 0),
        "limits": campaign_limits(),
    }

_RESERVE_LUA = """
local day = redis.call('GET', KEYS[1]) or '0'
local month = redis.call('GET', KEYS[2]) or '0'
local auto_day = redis.call('GET', KEYS[3]) or '0'
local auto_month = redis.call('GET', KEYS[4]) or '0'
local amount = tonumber(ARGV[1])
local day_limit = tonumber(ARGV[2])
local month_limit = tonumber(ARGV[3])
local auto_day_limit = tonumber(ARGV[4])
local auto_month_limit = tonumber(ARGV[5])
local automatic = ARGV[6] == '1'
if day_limit > 0 and tonumber(day) + amount > day_limit then return 0 end
if month_limit > 0 and tonumber(month) + amount > month_limit then return 0 end
if automatic then
  if auto_day_limit > 0 and tonumber(auto_day) + amount > auto_day_limit then return 0 end
  if auto_month_limit > 0 and tonumber(auto_month) + amount > auto_month_limit then return 0 end
end
redis.call('INCRBY', KEYS[1], amount)
redis.call('INCRBY', KEYS[2], amount)
if automatic then
  redis.call('INCRBY', KEYS[3], amount)
  redis.call('INCRBY', KEYS[4], amount)
  redis.call('EXPIRE', KEYS[3], ARGV[9])
  redis.call('EXPIRE', KEYS[4], ARGV[10])
end
redis.call('EXPIRE', KEYS[1], ARGV[7])
redis.call('EXPIRE', KEYS[2], ARGV[8])
redis.call('HSET', KEYS[5], 'amount', amount, 'day', KEYS[1], 'month', KEYS[2],
  'auto_day', KEYS[3], 'auto_month', KEYS[4], 'automatic', automatic and '1' or '0')
redis.call('EXPIRE', KEYS[5], ARGV[11])
return 1
"""

_SETTLE_LUA = """
if redis.call('SETNX', KEYS[5], '1') == 0 then return 0 end
local amount = tonumber(ARGV[1])
local actual = tonumber(ARGV[2])
local automatic = ARGV[3] == '1'
local difference = amount - actual
if difference ~= 0 then
  redis.call('INCRBY', KEYS[1], -difference)
  redis.call('INCRBY', KEYS[2], -difference)
  if automatic then
    redis.call('INCRBY', KEYS[3], -difference)
    redis.call('INCRBY', KEYS[4], -difference)
  end
end
redis.call('EXPIRE', KEYS[5], ARGV[4])
redis.call('DEL', KEYS[6])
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


def _auto_keys():
    now = datetime.datetime.utcnow()
    return (
        "ai:budget:auto:day:%s" % now.strftime("%Y%m%d"),
        "ai:budget:auto:month:%s" % now.strftime("%Y%m"),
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


def auto_limits(day_limit=None, month_limit=None):
    """The scheduled-task subquota, bounded by the global allowance.

    Explicit ``AI_AUTO_*`` settings win; otherwise 30% of the global limit is a
    conservative default. The subquota is a slice of the global budget, never an
    extra allowance: it is clamped to the global value when that is positive.
    """
    if day_limit is None or month_limit is None:
        day_limit, month_limit = limits()
    explicit_day = max(0, int(getattr(settings, "AI_AUTO_DAILY_TOKEN_BUDGET", 0) or 0))
    explicit_month = max(0, int(getattr(settings, "AI_AUTO_MONTHLY_TOKEN_BUDGET", 0) or 0))
    auto_day = explicit_day or int(day_limit * 0.30) if day_limit > 0 else explicit_day
    auto_month = explicit_month or int(month_limit * 0.30) if month_limit > 0 else explicit_month
    if day_limit > 0:
        auto_day = min(auto_day, day_limit)
    if month_limit > 0:
        auto_month = min(auto_month, month_limit)
    return auto_day, auto_month


def estimate_tokens(prompt, max_tokens):
    return max(1, len(prompt or "") // 4) + max(1, int(max_tokens or 0))


def estimate_prompt_tokens(prompt):
    """Language-aware prompt estimate for the preview, not a billing oracle.

    The legacy budget helper assumes ~4 ASCII characters per token. CJK text is
    closer to one token per character, so a mixed Chinese/English digest prompt
    must not be estimated as if it were English. This is deliberately a stable
    heuristic: no tokenizer or provider request is involved.
    """
    text = prompt or ""
    if not text:
        return 0
    cjk = len(re.findall(r"[\u3400-\u9fff\u3040-\u30ff\uac00-\ud7af]", text))
    other = max(0, len(text) - cjk)
    return max(1, cjk + (other + 3) // 4)


def reserve(tokens, category=None):
    """Reserve `tokens` or return None when the budget would be exceeded.

    Scheduled work additionally reserves from its own day/month subquota. Manual
    work only consumes the global counters, so it can still use the global
    remainder after an automatic burst; it does not inherit an automatic
    reservation. The category is server-derived (TaskAIDigest input_kind), never
    a client-supplied bypass.
    """
    day_limit, month_limit = limits()
    category = category or current_category()
    automatic = category == "scheduled"
    auto_day_limit, auto_month_limit = auto_limits(day_limit, month_limit) if automatic else (0, 0)
    if day_limit <= 0 and month_limit <= 0 and auto_day_limit <= 0 and auto_month_limit <= 0:
        return 0
    day_key, month_key = _keys()
    auto_day_key, auto_month_key = _auto_keys()
    reservation_id = uuid.uuid4().hex
    reservation_key = "ai:budget:reservation:%s" % reservation_id
    try:
        allowed = _client().eval(
            _RESERVE_LUA,
            5,
            day_key,
            month_key,
            auto_day_key,
            auto_month_key,
            reservation_key,
            int(tokens),
            day_limit,
            month_limit,
            auto_day_limit,
            auto_month_limit,
            "1" if automatic else "0",
            90000,
            4000000,
            90000,
            4000000,
            604800,
        )
    except Exception as error:  # noqa: BLE001 - a budget that cannot count must not spend
        logger.warning("AI budget counter unavailable; refusing the call", exc_info=True)
        _ledger_event("unavailable", tokens=int(tokens), category=category)
        raise BudgetUnavailable("the AI budget counter is unavailable") from error
    if int(allowed) != 1:
        _ledger_event("deny", tokens=int(tokens), category=category)
        return None
    _ledger_event(
        "reserve", tokens=int(tokens), reservation_id=reservation_id,
        category=category, automatic=automatic,
    )
    return Reservation(
        int(tokens),
        reservation_id,
        day_key,
        month_key,
        automatic,
        auto_day_key,
        auto_month_key,
    )


def settle(reserved, actual):
    """Return the unused part of a reservation and charge any overshoot.

    The original day/month keys are used, not the current clock, and the
    reservation id makes the operation idempotent. A negative difference charges
    the overshoot rather than hiding it. Automatic reservations also refund or
    charge their subquota keys.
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
        _ledger_event(
            "release" if actual == 0 else "settle", tokens=amount, actual=actual,
            category=current_category(),
        )
        return
    day_key = getattr(reserved, "day_key", "") or _keys()[0]
    month_key = getattr(reserved, "month_key", "") or _keys()[1]
    automatic = bool(getattr(reserved, "automatic", False))
    auto_day_key = getattr(reserved, "auto_day_key", "") or "ai:budget:auto:day:unused"
    auto_month_key = getattr(reserved, "auto_month_key", "") or "ai:budget:auto:month:unused"
    settled_key = "ai:budget:settled:%s" % reservation_id
    reservation_key = "ai:budget:reservation:%s" % reservation_id
    try:
        first_settle = _client().eval(
            _SETTLE_LUA,
            6,
            day_key,
            month_key,
            auto_day_key,
            auto_month_key,
            settled_key,
            reservation_key,
            amount,
            actual,
            "1" if automatic else "0",
            604800,
        )
    except Exception:  # noqa: BLE001
        logger.warning("could not settle the AI budget reservation", exc_info=True)
        return
    if int(first_settle) == 1:
        _ledger_event(
            "release" if actual == 0 else "settle", tokens=amount, actual=actual,
            reservation_id=reservation_id, category=current_category(),
            automatic=automatic,
        )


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
    first_unknown = 1
    try:
        client = _client()
        if reservation_id:
            first_unknown = int(client.eval(
                _UNKNOWN_LUA,
                2,
                key,
                "ai:budget:unknown:%s" % reservation_id,
                amount,
                604800,
            ) or 0)
            if getattr(reserved, "automatic", False):
                client.eval(
                    _UNKNOWN_LUA,
                    2,
                    "ai:budget:unknown:auto",
                    "ai:budget:unknown:auto:%s" % reservation_id,
                    amount,
                    604800,
                )
        else:
            client.incrby(key, amount)
            client.expire(key, 4000000)
            if getattr(reserved, "automatic", False):
                client.incrby("ai:budget:unknown:auto", amount)
                client.expire("ai:budget:unknown:auto", 4000000)
    except Exception:  # noqa: BLE001
        logger.warning("could not record an unknown AI charge", exc_info=True)
        return
    if first_unknown:
        _ledger_event(
            "unknown", tokens=amount, reservation_id=reservation_id,
            category=current_category(), automatic=bool(getattr(reserved, "automatic", False)),
        )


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
    auto_day_limit, auto_month_limit = auto_limits(day_limit, month_limit)
    day_key, month_key = _keys()
    auto_day_key, auto_month_key = _auto_keys()
    try:
        client = _client()
        return {
            "day": int(client.get(day_key) or 0),
            "month": int(client.get(month_key) or 0),
            "day_limit": day_limit,
            "month_limit": month_limit,
            "auto_day": int(client.get(auto_day_key) or 0),
            "auto_month": int(client.get(auto_month_key) or 0),
            "auto_day_limit": auto_day_limit,
            "auto_month_limit": auto_month_limit,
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
            "auto_day": None,
            "auto_month": None,
            "auto_day_limit": auto_day_limit,
            "auto_month_limit": auto_month_limit,
            "concurrent": None,
            "max_concurrent": (
                int(getattr(_row(), "max_concurrent", 0) or 0)
                or int(getattr(settings, "AI_MAX_CONCURRENT", 0) or 0)
            ),
            "unknown": None,
        }
