"""Durable event log for AI digest jobs.

The browser is an observer, not the owner of the generation.  A Celery worker
publishes real provider deltas and task state into a short Redis list; any tab,
refresh or reconnect can replay from a cursor.  Events are bounded by count and
TTL, and are deleted when the test/cleanup path asks for it.
"""

import json

import redis
from django.conf import settings
from django.utils import timezone

MAX_EVENTS = 4000
EVENT_TTL = 60 * 60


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
    seq = client.incr(_seq_key(digest_id))
    payload = dict(event)
    payload["seq"] = int(seq)
    payload["ts"] = timezone.now().isoformat()
    pipe = client.pipeline()
    pipe.rpush(_list_key(digest_id), json.dumps(payload, ensure_ascii=False))
    pipe.ltrim(_list_key(digest_id), -MAX_EVENTS, -1)
    if payload.get("type") in ("content_delta", "delta") and payload.get("text"):
        pipe.append(_text_key(digest_id), payload["text"])
        pipe.expire(_text_key(digest_id), EVENT_TTL)
    pipe.expire(_list_key(digest_id), EVENT_TTL)
    pipe.expire(_seq_key(digest_id), EVENT_TTL)
    pipe.execute()
    return payload


def read_after(digest_id, after=0):
    """Return (events, first_seq, last_seq) after the cursor.

    If the requested cursor predates the retained window, the caller must send a
    snapshot with reset=True instead of silently skipping deltas.
    """
    client = _client()
    key = _list_key(digest_id)
    first_raw = client.lindex(key, 0)
    if not first_raw:
        return [], 0, 0
    try:
        first = json.loads(first_raw.decode("utf-8") if isinstance(first_raw, bytes) else first_raw)
    except (ValueError, TypeError):
        return [], 0, 0
    first_seq = int(first.get("seq") or 0)
    start = max(0, int(after) - first_seq + 1)
    raw_events = client.lrange(key, start, -1)
    events = []
    for raw in raw_events:
        try:
            event = json.loads(raw.decode("utf-8") if isinstance(raw, bytes) else raw)
        except (ValueError, TypeError):
            continue
        if int(event.get("seq") or 0) > int(after):
            events.append(event)
    last_seq = events[-1]["seq"] if events else max(first_seq - 1, int(after))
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


def snapshot(digest):
    """A compact authoritative state for reconnects and expired buffers."""
    terminal = digest.status in ("done", "error", "cancelled")
    return {
        "type": "snapshot",
        "digest_id": digest.pk,
        "status": digest.status,
        "overview": (digest.overview or "") if terminal else (running_text(digest.pk) or digest.overview or ""),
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
