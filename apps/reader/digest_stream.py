"""Durable event log for AI digest jobs.

The browser is an observer, not the owner of the generation.  A Celery worker
publishes real provider deltas and task state into a short Redis list; any tab,
refresh or reconnect can replay from a cursor.  Events are bounded by count and
TTL, and are deleted when the test/cleanup path asks for it.

Publishing and reading a snapshot use Redis Lua scripts so the sequence number,
event window and accumulated text always describe one consistent boundary.
"""

import json

import redis
from django.conf import settings
from django.utils import timezone

MAX_EVENTS = 4000
EVENT_TTL = 60 * 60

# One script assigns the sequence, appends/trims the event list and appends the
# text under the same Redis atomic execution.  cjson is available in Redis.
_PUBLISH_SCRIPT = """
local seq = redis.call('INCR', KEYS[2])
-- Prefix the original JSON instead of cjson-decoding/re-encoding it.  Redis
-- cjson turns empty arrays into objects and would silently change the digest
-- payload (for example bullets: [] becomes {}).
local body = string.sub(ARGV[1], 2)
local payload = '{"seq":' .. seq .. ',"ts":' .. cjson.encode(ARGV[2])
if body ~= '}' then
    payload = payload .. ',' .. body
else
    payload = payload .. '}'
end
redis.call('RPUSH', KEYS[1], payload)
redis.call('LTRIM', KEYS[1], -tonumber(ARGV[3]), -1)
if ARGV[4] == '1' then
    redis.call('APPEND', KEYS[3], ARGV[5])
end
if redis.call('EXISTS', KEYS[3]) == 1 then
    redis.call('EXPIRE', KEYS[3], tonumber(ARGV[6]))
end
redis.call('EXPIRE', KEYS[1], tonumber(ARGV[6]))
redis.call('EXPIRE', KEYS[2], tonumber(ARGV[6]))
return {seq, payload}
"""

# Return the events after ARGV[1] together with the first retained sequence,
# the current global sequence and the full text from that same boundary.
_READ_SCRIPT = """
local raw_first = redis.call('LINDEX', KEYS[1], 0)
local first_seq = 0
local events = {}
if raw_first then
    local ok, first = pcall(cjson.decode, raw_first)
    if ok and first['seq'] then
        first_seq = tonumber(first['seq'])
        local after = tonumber(ARGV[1])
        local start = math.max(0, after - first_seq + 1)
        local raw = redis.call('LRANGE', KEYS[1], start, -1)
        for _, item in ipairs(raw) do
            local valid, obj = pcall(cjson.decode, item)
            if valid and obj['seq'] and tonumber(obj['seq']) > after then
                table.insert(events, item)
            end
        end
    end
end
local seq = tonumber(redis.call('GET', KEYS[2]) or 0)
local text = redis.call('GET', KEYS[3]) or ''
return {events, first_seq, seq, text}
"""


def _client():
    return redis.Redis(connection_pool=settings.REDIS_POOL)


def _list_key(digest_id):
    return "ai-digest:events:%s" % digest_id


def _seq_key(digest_id):
    return "ai-digest:seq:%s" % digest_id


def _text_key(digest_id):
    """Full streamed text, kept even when the bounded event list trims its head."""
    return "ai-digest:text:%s" % digest_id


def clear(digest_id):
    try:
        _client().delete(_list_key(digest_id), _seq_key(digest_id), _text_key(digest_id))
    except Exception:  # noqa: BLE001 - best effort cleanup must not hide the job
        pass


def publish(digest_id, event):
    """Append one event with a monotonically increasing sequence number."""
    client = _client()
    payload = dict(event)
    payload.pop("seq", None)
    payload.pop("ts", None)
    delta_text = ""
    is_delta = payload.get("type") in ("content_delta", "delta")
    if is_delta and payload.get("text"):
        delta_text = str(payload["text"])
    result = client.eval(
        _PUBLISH_SCRIPT,
        3,
        _list_key(digest_id),
        _seq_key(digest_id),
        _text_key(digest_id),
        json.dumps(payload, ensure_ascii=False),
        timezone.now().isoformat(),
        MAX_EVENTS,
        "1" if delta_text else "0",
        delta_text,
        EVENT_TTL,
    )
    return json.loads(result[1].decode("utf-8") if isinstance(result[1], bytes) else result[1])


def read_after_state(digest_id, after=0):
    """Atomically return (events, first_seq, last_seq, text) after a cursor.

    A snapshot taken from this result can be sent with reset=True using
    last_seq as its sequence and text as its overview.  Publishing another
    delta cannot split the text from the cursor because both are read by one
    Redis script.
    """
    client = _client()
    result = client.eval(
        _READ_SCRIPT,
        3,
        _list_key(digest_id),
        _seq_key(digest_id),
        _text_key(digest_id),
        int(after or 0),
    )
    raw_events, first_seq, last_seq, raw_text = result
    events = []
    for raw in raw_events or []:
        try:
            event = json.loads(raw.decode("utf-8") if isinstance(raw, bytes) else raw)
        except (ValueError, TypeError):
            continue
        events.append(event)
    if isinstance(raw_text, bytes):
        raw_text = raw_text.decode("utf-8")
    return events, int(first_seq or 0), int(last_seq or 0), raw_text or ""


def read_after(digest_id, after=0):
    """Return (events, first_seq, last_seq) after the cursor."""
    events, first_seq, last_seq, _text = read_after_state(digest_id, after)
    return events, first_seq, last_seq


def running_text(digest_id):
    """Full streamed text accumulated outside the bounded event list."""
    try:
        value = _client().get(_text_key(digest_id))
    except Exception:  # noqa: BLE001 - snapshot falls back to the persisted row
        return ""
    if value is None:
        return ""
    return value.decode("utf-8") if isinstance(value, bytes) else str(value)


def snapshot(digest, text=None):
    """A compact authoritative state for reconnects and expired buffers."""
    terminal = digest.status in ("done", "error", "cancelled")
    if terminal:
        overview = digest.overview or ""
    elif text is not None:
        overview = text or digest.overview or ""
    else:
        overview = running_text(digest.pk) or digest.overview or ""
    return {
        "type": "snapshot",
        "digest_id": digest.pk,
        "status": digest.status,
        "overview": overview,
        "progress_done": digest.progress_done,
        "progress_total": digest.progress_total,
        "error": digest.error or "",
        "partial": bool((digest.options or {}).get("partial")),
        "finish_reason": (digest.options or {}).get("finish_reason"),
        "digest": digest.summary_dict() if terminal else None,
    }


def terminal_event(digest):
    if digest.status == "done":
        return {"type": "completed", "digest": digest.summary_dict(), "partial": bool((digest.options or {}).get("partial"))}
    if digest.status == "cancelled":
        return {
            "type": "canceled", "digest_id": digest.pk, "status": "cancelled",
            "digest": digest.summary_dict(),
        }
    if digest.status == "error":
        return {
            "type": "failed", "digest_id": digest.pk, "status": "error",
            "message": digest.error or "the digest failed",
            "digest": digest.summary_dict(),
        }
    return None
