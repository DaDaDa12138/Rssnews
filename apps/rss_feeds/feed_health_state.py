"""Durable, route-bound refresh outcomes for the reader health workspace.

The state is deliberately small and aggregate: no feed body, URL, credential,
parser payload, or article text is stored. Every record is bound to the exact
feed address hash and route revision captured when the attempt starts. A
newer attempt fences older terminal writes with a Redis Lua CAS, so a slow
worker cannot overwrite the result of a refresh that started after it.
"""

import datetime
import json
import secrets

from django.utils import timezone

from utils.feed_fetcher import FEED_ERRHTTP, FEED_ERREXC, FEED_ERRPARSE, FEED_OK, FEED_SAME

STATE_TTL_SECONDS = 14 * 24 * 60 * 60
STATE_KEY = "rssnews:feed_health_state:%s"
VALID_SOURCES = ("scheduled", "forced", "probe", "replay", "unknown")
FAILURE_OUTCOMES = ("request_failed", "parse_failed", "ingest_failed", "partial", "lease_lost")
SUCCESS_OUTCOMES = ("new_articles", "updated_articles", "no_new_articles", "not_modified")

_BEGIN_LUA = """
local function same_binding(a, b)
  if type(a) ~= 'table' or type(b) ~= 'table' then return false end
  return tostring(a.address_hash) == tostring(b.address_hash)
    and tostring(a.route_mode) == tostring(b.route_mode)
    and tostring(a.route_profile_id) == tostring(b.route_profile_id)
    and tostring(a.route_revision) == tostring(b.route_revision)
end
local key = KEYS[1]
local token = ARGV[1]
local binding = cjson.decode(ARGV[2])
local started = ARGV[3]
local source = ARGV[4]
local seq = tonumber(ARGV[5])
local raw = redis.call('GET', key)
local old = {}
if raw then
  local ok, obj = pcall(cjson.decode, raw)
  if ok and type(obj) == 'table' then old = obj end
end
if not same_binding(old.binding, binding) then old = {} end
old.binding = binding
old.attempt_token = token
old.attempt_started_at = started
old.last_attempt_at = started
old.last_attempt_source = source
old.latest_outcome = 'refreshing'
old.latest_stage = 'request'
old.latest_reason = ''
if old.attempt_seq and seq <= tonumber(old.attempt_seq) then
  seq = tonumber(old.attempt_seq) + 1
end
old.attempt_seq = seq
redis.call('SET', key, cjson.encode(old), 'EX', ARGV[6])
return cjson.encode(old)
"""

_END_LUA = """
local function same_binding(a, b)
  if type(a) ~= 'table' or type(b) ~= 'table' then return false end
  return tostring(a.address_hash) == tostring(b.address_hash)
    and tostring(a.route_mode) == tostring(b.route_mode)
    and tostring(a.route_profile_id) == tostring(b.route_profile_id)
    and tostring(a.route_revision) == tostring(b.route_revision)
end
local key = KEYS[1]
local token = ARGV[1]
local binding = cjson.decode(ARGV[2])
local raw = redis.call('GET', key)
if not raw then return {0, 'missing'} end
local ok, old = pcall(cjson.decode, raw)
if not ok or type(old) ~= 'table' then return {0, 'corrupt'} end
if old.attempt_token ~= token then return {0, 'stale'} end
if not same_binding(old.binding, binding) then return {0, 'route'} end
if old.latest_outcome ~= 'refreshing' then return {0, 'consumed'} end
local patch = cjson.decode(ARGV[3])
for k, v in pairs(patch) do old[k] = v end
redis.call('SET', key, cjson.encode(old), 'EX', ARGV[4])
return {1, cjson.encode(old)}
"""


def state_key(feed_id):
    return STATE_KEY % int(feed_id)


def _redis_client(key):
    from django.core.cache import cache

    return cache._connections["default"].client.get_client(write=True)


def _raw_get(key):
    try:
        raw = _redis_client(key).get(key)
    except Exception:
        return None
    if not raw:
        return None
    try:
        value = json.loads(raw)
    except Exception:
        return None
    return value if isinstance(value, dict) else None


def _iso(value=None):
    if value is None:
        value = timezone.now()
    if isinstance(value, str):
        parsed = datetime.datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=datetime.timezone.utc)
        return parsed.astimezone(datetime.timezone.utc).isoformat()
    if timezone.is_naive(value):
        value = timezone.make_aware(value, datetime.timezone.utc)
    return value.astimezone(datetime.timezone.utc).isoformat()


def _binding(feed, route=None):
    from apps.rss_feeds import feed_diagnostics

    return feed_diagnostics.binding_for_feed(feed, route)


def load_state(feed, route=None):
    """Return stored state only when it belongs to this address+route."""
    value = _raw_get(state_key(feed.pk))
    if not isinstance(value, dict):
        return None
    if value.get("binding") != _binding(feed, route):
        return None
    return value


def begin_attempt(feed, *, source="scheduled", started_at=None):
    """Start a fenced refresh attempt and return its opaque token.

    The token carries the route binding captured before any HTTP work. A later
    terminal write is accepted only if this exact attempt is still authoritative.
    """
    if feed is None or getattr(feed, "pk", None) is None:
        return None
    source = source if source in VALID_SOURCES else "unknown"
    route = feed.route_status()
    binding = _binding(feed, route)
    started = _iso(started_at)
    token = secrets.token_hex(12)
    key = state_key(feed.pk)
    seq = int(timezone.now().timestamp() * 1000)
    try:
        _redis_client(key).eval(_BEGIN_LUA, 1, key, token, json.dumps(binding), started, source, seq, STATE_TTL_SECONDS)
    except Exception:
        return None
    return {
        "token": token,
        "binding": binding,
        "started_at": started,
        "source": source,
    }


def record_outcome(
    feed,
    ret_feed,
    ret_values=None,
    *,
    source="unknown",
    http_status=None,
    attempt_id=None,
    error=None,
    lease_lost=False,
    checked_at=None,
    attempt=None,
):
    """Persist the terminal result of one real fetch attempt.

    `attempt` is the token returned by `begin_attempt` before HTTP started. The
    route binding is the one captured at start, never recomputed for the stored
    value. The current route must still match or the write is rejected.
    """
    if feed is None or getattr(feed, "pk", None) is None:
        return None
    source = source if source in VALID_SOURCES else "unknown"
    at = _iso(checked_at)
    route = feed.route_status()
    current_binding = _binding(feed, route)
    if attempt is None:
        # Compatibility path for callers that did not start an attempt: never
        # let an explicitly older completion replace a newer observed start.
        existing = _raw_get(state_key(feed.pk))
        if isinstance(existing, dict) and existing.get("binding") == current_binding:
            if existing.get("latest_outcome") == "refreshing":
                return existing
            old_at = existing.get("last_attempt_at")
            if old_at:
                try:
                    if datetime.datetime.fromisoformat(old_at) > datetime.datetime.fromisoformat(at):
                        return existing
                except Exception:
                    pass
        attempt = begin_attempt(feed, source=source, started_at=at)
        if attempt is None:
            return None
    if attempt.get("binding") != current_binding:
        return None

    ret_values = ret_values if isinstance(ret_values, dict) else {}
    new = max(0, int(ret_values.get("new") or 0))
    updated = max(0, int(ret_values.get("updated") or 0))
    same = max(0, int(ret_values.get("same") or 0))
    errors = max(0, int(ret_values.get("error") or 0))
    http_status = int(http_status) if isinstance(http_status, (int, float)) else None
    lease_lost = bool(lease_lost or ret_values.get("lease_lost"))

    if http_status == 304:
        outcome, stage = "not_modified", "http"
    elif lease_lost:
        outcome, stage = "lease_lost", "ingest"
    elif ret_feed == FEED_ERRHTTP or ret_feed == FEED_ERREXC:
        outcome, stage = "request_failed", "http"
    elif ret_feed == FEED_ERRPARSE:
        outcome, stage = "parse_failed", "parse"
    elif ret_feed == FEED_OK and errors:
        outcome, stage = "partial", "ingest"
    elif ret_feed == FEED_OK:
        outcome = "new_articles" if new else ("updated_articles" if updated else "no_new_articles")
        stage = "ingest"
    elif ret_feed == FEED_SAME:
        outcome, stage = "no_new_articles", "terminal"
    else:
        outcome, stage = "unknown", "terminal"

    checked_ok = bool(
        (http_status is not None and 200 <= http_status < 400)
        or (ret_feed in (FEED_OK, FEED_ERRPARSE) and http_status in (None, 200, 301, 302, 307, 308))
    )
    ingest_ok = bool(ret_feed == FEED_OK and not lease_lost and errors == 0)
    started = attempt.get("started_at") or at

    patch = {
        "binding": attempt["binding"],
        "last_attempt_at": started,
        "last_completed_at": at,
        "last_attempt_source": source,
        "last_attempt_id": str(attempt_id or "")[:24],
        "last_http_status": http_status,
        "latest_outcome": outcome,
        "latest_stage": stage,
        "latest_reason": str(error or "")[:120],
        "latest_new": new,
        "latest_updated": updated,
        "latest_same": same,
        "latest_error": errors,
        "latest_lease_lost": lease_lost,
    }
    # Lua applies these only when the attempt token is still authoritative.
    patch["checked_ok_at"] = at if checked_ok else None
    patch["ingest_ok_at"] = at if ingest_ok else None
    patch["new_article_at"] = at if new else None
    patch["new_article_count"] = new
    patch["_apply_success"] = 1

    # The success fields need conditional preservation. Do that in a tiny Lua
    # prelude rather than reading and writing outside the CAS.
    lua = _END_LUA.replace(
        "local patch = cjson.decode(ARGV[3])\nfor k, v in pairs(patch) do old[k] = v end",
        "local patch = cjson.decode(ARGV[3])\n"
        "local ck = patch.checked_ok_at; patch.checked_ok_at = nil\n"
        "local io = patch.ingest_ok_at; patch.ingest_ok_at = nil\n"
        "local na = patch.new_article_at; patch.new_article_at = nil\n"
        "local nc = patch.new_article_count; patch.new_article_count = nil\n"
        "patch._apply_success = nil\n"
        "if ck ~= nil and ck ~= cjson.null then old.last_checked_ok = ck end\n"
        "if io ~= nil and io ~= cjson.null then old.last_content_ingest_success = io end\n"
        "if na ~= nil and na ~= cjson.null then old.last_new_article_at = na; old.last_new_article_count = nc end\n"
        "for k, v in pairs(patch) do old[k] = v end",
    )
    key = state_key(feed.pk)
    try:
        result = _redis_client(key).eval(lua, 1, key, attempt["token"], json.dumps(attempt["binding"]), json.dumps(patch), STATE_TTL_SECONDS)
    except Exception:
        return None
    if not result or int(result[0]) != 1:
        return None
    try:
        return json.loads(result[1])
    except Exception:
        return _raw_get(key)


def outcome_label(outcome):
    return {
        "new_articles": "new_articles",
        "updated_articles": "updated_articles",
        "no_new_articles": "no_new_articles",
        "not_modified": "not_modified",
        "request_failed": "request_failed",
        "parse_failed": "parse_failed",
        "ingest_failed": "ingest_failed",
        "partial": "partial",
        "lease_lost": "lease_lost",
        "refreshing": "refreshing",
        "unknown": "unknown",
    }.get(outcome or "", "unknown")


def next_action(outcome, route_unavailable=False, probe_failed=False):
    if route_unavailable:
        return "route_settings"
    if outcome in ("request_failed", "ingest_failed", "partial", "lease_lost", "parse_failed"):
        return "retry"
    if outcome in ("not_modified", "no_new_articles", "new_articles", "updated_articles"):
        return "none"
    if probe_failed:
        return "retry"
    return "wait"
