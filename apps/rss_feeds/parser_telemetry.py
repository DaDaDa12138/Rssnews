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
        pass
    try:
        _record_v2_parse(feed_id, result, duration_ms=duration_ms, raw_bytes=raw_bytes)
    except Exception:
        pass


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
        pass
    try:
        _record_v2_refresh(feed_id, outcome, forced=forced)
    except Exception:
        pass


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
        pass
    try:
        _record_v2_ingest(feed_id, result, ok, diag_stored=True)
    except Exception:
        pass


# R44 v2: aggregate lifecycle counters with explicit denominators and joint
# source/mode/used/format/size cohorts. Only internal Redis keys carry feed ids;
# public summaries expose aggregate counts and a bounded cohort list.
KEY_PREFIX_V2 = "rss_feeds:parser_telemetry:v2:"
SOURCES_PREFIX_V2 = "rss_feeds:parser_telemetry:v2:sources:"
TTL_SECONDS_V2 = 8 * 24 * 3600
MAX_SUMMARY_DAYS = 7


def day_key_v2(day):
    if isinstance(day, str):
        day = datetime.date.fromisoformat(day)
    return KEY_PREFIX_V2 + day.isoformat()


def sources_key_v2(day):
    if isinstance(day, str):
        day = datetime.date.fromisoformat(day)
    return SOURCES_PREFIX_V2 + day.isoformat()


def _v2_client():
    return _client()


def _v2_day():
    return datetime.datetime.now(datetime.timezone.utc).date()


def _v2_bucket(value, edges):
    return _bucket(value, edges)


def _v2_add(client, day, fields, feed_id=None):
    key = day_key_v2(day)
    try:
        existing = set(k.decode() if isinstance(k, bytes) else str(k) for k in client.hkeys(key))
    except Exception:
        existing = set()
    pipe = client.pipeline()
    for field, amount in fields.items():
        if not amount:
            continue
        # Bound the per-day aggregate schema: a hostile or buggy source label
        # cannot grow Redis memory without limit. Existing counters still move.
        if field not in existing and len(existing) >= 512:
            continue
        pipe.hincrby(key, field, int(amount))
    pipe.expire(key, TTL_SECONDS_V2)
    if feed_id:
        pipe.sadd(sources_key_v2(day), int(feed_id))
        pipe.expire(sources_key_v2(day), TTL_SECONDS_V2)
    pipe.execute()


def _v2_cohort(result, raw_bytes, source):
    mode = _safe_label(result.get("mode"))
    used = _safe_label(result.get("used"))
    fmt = _safe_label(result.get("format"), "unknown")
    runtime = _safe_label(result.get("runtime_commit"), "unknown")[:12]
    binary = _safe_label(result.get("binary_sha256"), "unknown")[:12]
    size = _v2_bucket(raw_bytes, (2048, 16384, 65536, 262144, 1048576, 4194304)) if isinstance(raw_bytes, int) else "unknown"
    entries = _v2_bucket(result.get("entries"), (1, 10, 50, 200, 1000)) if isinstance(result.get("entries"), int) else "unknown"
    return "cohort:%s:%s:%s:%s:%s:%s:%s:%s" % (source, mode, used, fmt, size, entries, runtime, binary)


def record_parse_started(feed_id, source="unknown", raw_bytes=None):
    if not feed_id:
        return
    try:
        _record_v2_parse(feed_id, {"source": source}, raw_bytes=raw_bytes, phase="started")
    except Exception:
        pass


def _record_v2_parse(feed_id, result, duration_ms=None, raw_bytes=None, phase="completed"):
    if not feed_id:
        return
    try:
        client = _v2_client()
        if client is None:
            return
        result = result if isinstance(result, dict) else {}
        day = _v2_day()
        source = _safe_label(result.get("source"), "unknown")
        fields = {
            "parse_started": 1 if phase == "started" else 0,
            "parse_completed": 1 if phase == "completed" else 0,
            "parse_error": 1 if (phase == "error" or (result.get("error") and result.get("error") != "not_allowlisted")) else 0,
            "source_started:" + source if phase == "started" else "source:" + source: 1,
        }
        if phase != "started":
            fields.update({
                "mode:" + _safe_label(result.get("mode")): 1,
                "used:" + _safe_label(result.get("used")): 1,
                "format:" + _safe_label(result.get("format"), "unknown"): 1,
                "runtime:" + _safe_label(result.get("runtime_commit"), "unknown")[:12]: 1,
                "binary:" + _safe_label(result.get("binary_sha256"), "unknown")[:12]: 1,
            })
        if phase != "started":
            if result.get("mismatches"):
                fields["mismatch:mismatch"] = 1
            elif result.get("compared") is False:
                fields["mismatch:not_compared"] = 1
            elif result.get("rust_attempted"):
                fields["mismatch:matched"] = 1
            else:
                fields["mismatch:unavailable"] = 1
            if isinstance(raw_bytes, int):
                fields["bytes:" + _v2_bucket(raw_bytes, (2048, 16384, 65536, 262144, 1048576, 4194304))] = 1
            if isinstance(result.get("entries"), int):
                fields["entries:" + _v2_bucket(result.get("entries"), (1, 10, 50, 200, 1000))] = 1
            if isinstance(duration_ms, (int, float)):
                fields["latency:" + _v2_bucket(duration_ms, (5, 20, 100, 500, 2000))] = 1
            fields[_v2_cohort(result, raw_bytes, source)] = 1
        _v2_add(client, day, fields, feed_id)
    except Exception:
        return


def _record_v2_refresh(feed_id, outcome, forced=False, source=None, status_code=None, has_body=None):
    if not feed_id:
        return
    try:
        client = _v2_client()
        if client is None:
            return
        day = _v2_day()
        source_label = _safe_label(source or ("forced" if forced else "scheduled"), "scheduled")
        outcome_label = _safe_label(outcome, "unknown")
        fields = {
            "refresh_attempts": 1,
            "refresh_outcome:" + outcome_label: 1,
            "refresh_source:" + source_label: 1,
        }
        if outcome_label == "completed":
            fields["refresh_completed"] = 1
        elif outcome_label in ("not_modified", "304"):
            fields["refresh_304"] = 1
        elif outcome_label in ("no_body", "empty", "no_feed"):
            fields["refresh_no_body"] = 1
        else:
            fields["refresh_error"] = 1
        if isinstance(status_code, int):
            fields["http:" + _v2_bucket(status_code, (200, 300, 400, 500))] = 1
        if has_body is False:
            fields["body:empty"] = 1
        elif has_body is True:
            fields["body:present"] = 1
        _v2_add(client, day, fields, feed_id)
    except Exception:
        return


def _record_v2_ingest(feed_id, result, ok, diag_stored=None, skip_reason=None):
    if not feed_id:
        return
    try:
        client = _v2_client()
        if client is None:
            return
        result = result if isinstance(result, dict) else {}
        day = _v2_day()
        fields = {
            "ingest_attempts": 1,
            "ingest_ok" if ok else "ingest_error": 1,
            "ingest_mode:" + _safe_label(result.get("mode")): 1,
            "ingest_used:" + _safe_label(result.get("used")): 1,
            "ingest_stored" if diag_stored else "ingest_skipped": 1,
        }
        if skip_reason:
            fields["ingest_skip:" + _safe_label(skip_reason)] = 1
        _v2_add(client, day, fields, feed_id)
    except Exception:
        return


def read_days_v2(since=None, until=None):
    try:
        client = _v2_client()
        if client is None:
            return {}, 0
        today = datetime.datetime.now(datetime.timezone.utc).date()
        since = datetime.date.fromisoformat(since) if since else today
        until = datetime.date.fromisoformat(until) if until else today
        if until < since or (until - since).days + 1 > MAX_SUMMARY_DAYS:
            return {}, 0
        days = {}
        day = since
        while day <= until:
            raw = client.hgetall(day_key_v2(day))
            if raw:
                days[day.isoformat()] = {
                    (k.decode() if isinstance(k, bytes) else str(k)): int(v)
                    for k, v in raw.items()
                }
            day += datetime.timedelta(days=1)
        return days, (until - since).days + 1
    except Exception:
        return {}, 0


def _unique_sources_v2(since=None, until=None):
    try:
        client = _v2_client()
        if client is None:
            return None
        today = datetime.datetime.now(datetime.timezone.utc).date()
        since_d = datetime.date.fromisoformat(since) if since else today
        until_d = datetime.date.fromisoformat(until) if until else today
        if until_d < since_d or (until_d - since_d).days + 1 > MAX_SUMMARY_DAYS:
            return None
        seen = set()
        day = since_d
        while day <= until_d:
            raw = client.smembers(sources_key_v2(day))
            for value in raw or []:
                try:
                    seen.add(int(value))
                except Exception:
                    pass
            day += datetime.timedelta(days=1)
        return len(seen)
    except Exception:
        return None


def summarize_v2(since=None, until=None, source=None, runtime=None, cohort=None):
    days, window_days = read_days_v2(since, until)
    totals = {}
    cohorts = {}
    for fields in days.values():
        for key, value in fields.items():
            if key.startswith("cohort:"):
                cohorts[key] = cohorts.get(key, 0) + value
                continue
            totals[key] = totals.get(key, 0) + value
    if source:
        prefix = "source:" + _safe_label(source)
        if prefix not in totals:
            return {"schema": "newsblur.feed_parser_telemetry.v2", "error": "source_not_found", "days": [], "day_count": 0, "totals": {}, "cohorts": []}
    runtime_label = _safe_label(runtime)[:12] if runtime else ""
    if runtime and not any(key == "runtime:" + runtime_label or key.startswith("runtime:" + runtime_label)
                          for key in totals):
        return {"schema": "newsblur.feed_parser_telemetry.v2", "error": "runtime_not_found", "days": [], "day_count": 0, "totals": {}, "cohorts": []}
    if cohort:
        if cohort not in cohorts:
            return {"schema": "newsblur.feed_parser_telemetry.v2", "error": "cohort_not_found", "days": [], "day_count": 0, "totals": {}, "cohorts": []}
    selected = []
    for key, count in sorted(cohorts.items(), key=lambda item: (-item[1], item[0]))[:200]:
        parts = key.split(":")
        if len(parts) != 9:
            continue
        if source and parts[1] != _safe_label(source):
            continue
        if runtime and not (parts[7] == runtime_label or parts[7].startswith(runtime_label)):
            continue
        if cohort and key != cohort:
            continue
        selected.append({
            "key": key, "source": parts[1], "mode": parts[2], "used": parts[3],
            "format": parts[4], "bytes": parts[5], "entries": parts[6],
            "runtime": parts[7], "binary": parts[8], "count": count,
        })
    return {
        "schema": "newsblur.feed_parser_telemetry.v2",
        "since": since, "until": until,
        "window_days": window_days, "max_days": MAX_SUMMARY_DAYS,
        "days": sorted(days), "day_count": len(days),
        "totals": dict(sorted(totals.items())),
        "cohorts": selected,
        "cohort_count": len(selected),
        "source_filter": source, "runtime_filter": runtime, "cohort_filter": cohort,
        "unique_sources": _unique_sources_v2(since, until),
    }
