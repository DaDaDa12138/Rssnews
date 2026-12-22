"""Bounded, privacy-safe natural parser workload telemetry.

Only aggregate counters are stored, keyed by UTC day. No feed ids, URLs,
titles, payloads or per-attempt keys are kept. A failed telemetry write must
never affect parsing; every entry point catches and returns.
"""

import datetime
import time

from django.core.cache import cache

KEY_PREFIX = "rss_feeds:parser_telemetry:v1:"
TTL_SECONDS = 8 * 24 * 3600


def day_key(day):
    if isinstance(day, str):
        day = datetime.date.fromisoformat(day)
    return KEY_PREFIX + day.isoformat()


def _client():
    try:
        return cache.client.get_client()
    except Exception:
        return None


def _bucket(value, edges):
    for edge in edges:
        if value < edge:
            return "lt_%s" % edge
    return "ge_%s" % edges[-1]


def _safe_label(value, default="unknown"):
    text = str(value or default).strip().lower()
    return text[:32] if text and text.isascii() else default


def record_parse_attempt(feed_id, result, duration_ms=None, raw_bytes=None):
    if not feed_id:
        return
    try:
        client = _client()
        if client is None:
            return
        result = result if isinstance(result, dict) else {}
        day = datetime.datetime.now(datetime.timezone.utc).date()
        key = day_key(day)
        fields = {
            "attempts": 1,
            "mode:" + _safe_label(result.get("mode")): 1,
            "used:" + _safe_label(result.get("used")): 1,
            "source:" + _safe_label(result.get("source")): 1,
            "error:" + _safe_label(result.get("error"), "none"): 1,
            "mismatch:" + ("yes" if result.get("mismatches") else "no"): 1,
        }
        entries = result.get("entries")
        if isinstance(entries, int):
            fields["entries:" + _bucket(entries, (1, 10, 50, 200, 1000))] = 1
        if isinstance(raw_bytes, int):
            fields["bytes:" + _bucket(raw_bytes, (2048, 16384, 65536, 262144, 1048576, 4194304))] = 1
        if isinstance(duration_ms, (int, float)):
            fields["latency:" + _bucket(duration_ms, (5, 20, 100, 500, 2000))] = 1
        pipe = client.pipeline()
        for field, amount in fields.items():
            pipe.hincrby(key, field, amount)
        pipe.expire(key, TTL_SECONDS)
        pipe.execute()
    except Exception:
        return


def read_days(since=None, until=None):
    """Return raw day hashes in the inclusive UTC date range."""
    try:
        client = _client()
        if client is None:
            return {}
        today = datetime.datetime.now(datetime.timezone.utc).date()
        since = datetime.date.fromisoformat(since) if since else today
        until = datetime.date.fromisoformat(until) if until else today
        if until < since:
            return {}
        days = {}
        day = since
        while day <= until:
            raw = client.hgetall(day_key(day))
            if raw:
                days[day.isoformat()] = {
                    (k.decode() if isinstance(k, bytes) else str(k)): int(v)
                    for k, v in raw.items()
                }
            day += datetime.timedelta(days=1)
        return days
    except Exception:
        return {}


def summarize(since=None, until=None):
    days = read_days(since, until)
    totals = {}
    for fields in days.values():
        for key, value in fields.items():
            totals[key] = totals.get(key, 0) + value
    return {
        "schema": "newsblur.feed_parser_telemetry.v1",
        "since": since,
        "until": until,
        "days": sorted(days),
        "day_count": len(days),
        "totals": dict(sorted(totals.items())),
    }


def record_refresh_attempt(feed_id, outcome, forced=False):
    if not feed_id:
        return
    try:
        client = _client()
        if client is None:
            return
        day = datetime.datetime.now(datetime.timezone.utc).date()
        key = day_key(day)
        fields = {
            "refresh_attempts": 1,
            "refresh_outcome:" + _safe_label(outcome): 1,
            "refresh_source:" + ("forced" if forced else "scheduled"): 1,
        }
        pipe = client.pipeline()
        for field, amount in fields.items():
            pipe.hincrby(key, field, amount)
        pipe.expire(key, TTL_SECONDS)
        pipe.execute()
    except Exception:
        return


def record_ingest_attempt(feed_id, result, ok):
    if not feed_id:
        return
    try:
        client = _client()
        if client is None:
            return
        day = datetime.datetime.now(datetime.timezone.utc).date()
        key = day_key(day)
        result = result if isinstance(result, dict) else {}
        fields = {
            "ingest_attempts": 1,
            "ingest_ok" if ok else "ingest_failed": 1,
            "ingest_mode:" + _safe_label(result.get("mode")): 1,
            "ingest_used:" + _safe_label(result.get("used")): 1,
        }
        pipe = client.pipeline()
        for field, amount in fields.items():
            pipe.hincrby(key, field, amount)
        pipe.expire(key, TTL_SECONDS)
        pipe.execute()
    except Exception:
        return
