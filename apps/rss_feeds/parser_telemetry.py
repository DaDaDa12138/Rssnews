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
    try:
        _record_v3_parse_terminal(feed_id, result, duration_ms=duration_ms, raw_bytes=raw_bytes)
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


def record_refresh_attempt(feed_id, outcome, forced=False, source=None, status_code=None, has_body=None):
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
        _record_v2_refresh(feed_id, outcome, forced=forced, source=source, status_code=status_code, has_body=has_body)
    except Exception:
        pass
    try:
        _record_v3_refresh_terminal(feed_id, outcome, source=source, status_code=status_code, has_body=has_body, forced=forced)
    except Exception:
        pass


def record_ingest_attempt(feed_id, result, ok, lease_lost=False, diag_stored=True, skip_reason=None):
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
        _record_v2_ingest(feed_id, result, ok, diag_stored=diag_stored)
    except Exception:
        pass
    try:
        _record_v3_consumer(feed_id, result, ok, lease_lost=lease_lost, diag_stored=diag_stored, skip_reason=skip_reason)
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


def record_parse_started(feed_id, source="unknown", raw_bytes=None, attempt_id=None, refresh_id=None):
    if not feed_id:
        return
    try:
        _record_v2_parse(feed_id, {"source": source}, raw_bytes=raw_bytes, phase="started")
    except Exception:
        pass
    try:
        _record_v3_parse_started(feed_id, source=source, raw_bytes=raw_bytes, attempt_id=attempt_id, refresh_id=refresh_id)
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
            elif result.get("compared") is True and result.get("rust_attempted") is True and result.get("rust_ok") is True:
                fields["mismatch:matched"] = 1
            elif result.get("compared") is False:
                fields["mismatch:not_compared"] = 1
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


# R45 v3: hourly buckets with exact window semantics, strict enums, atomic
# capacity/drop accounting, opaque source sets and per-stage denominators.
KEY_PREFIX_V3 = "rss_feeds:parser_telemetry:v3:h:"
SOURCES_PREFIX_V3 = "rss_feeds:parser_telemetry:v3:sources:"
COLLECTOR_START_KEY_V3 = "rss_feeds:parser_telemetry:v3:collector_start"
TTL_SECONDS_V3 = 8 * 24 * 3600
FIELD_CAP_V3 = 512
SOURCE_SET_CAP_V3 = 4096
MAX_WINDOW_HOURS_V3 = 168
V3_SCHEMA = "newsblur.feed_parser_telemetry.v3"
V3_COLLECTOR_VERSION = "3.0"

SOURCES_V3 = ("scheduled", "forced", "probe", "replay", "unknown")
MODES_V3 = ("python", "shadow", "rust_canary", "rust_first", "rust_only", "probe", "unknown")
USED_V3 = ("python", "rust", "rust_first", "rust_only", "probe", "unknown")
FORMATS_V3 = ("rss", "atom", "rdf", "json", "xml", "unknown")
STAGES_V3 = (
    "refresh_started", "refresh_304", "refresh_no_body", "refresh_completed", "refresh_error",
    "parse_started", "parse_completed", "parse_error",
    "compare_matched", "compare_mismatch", "compare_not_compared", "compare_unavailable",
    "consumer_attempted", "consumer_committed", "consumer_no_change", "consumer_failed",
    "consumer_lease_lost", "consumer_skipped",
)

_V3_ADD_LUA = """
local key = KEYS[1]
local setkey = KEYS[2]
local ttl = tonumber(ARGV[1])
local cap = tonumber(ARGV[2])
local member = ARGV[3]
local setcap = tonumber(ARGV[4])
local i = 5
while i <= #ARGV do
  local field = ARGV[i]
  local amount = tonumber(ARGV[i + 1])
  i = i + 2
  if amount then
    if redis.call('HEXISTS', key, field) == 1 or redis.call('HLEN', key) < cap then
      redis.call('HINCRBY', key, field, amount)
    else
      redis.call('HINCRBY', key, 'drop:fields', amount)
    end
  end
end
if member ~= '' then
  if redis.call('SISMEMBER', setkey, member) == 0 and redis.call('SCARD', setkey) >= setcap then
    redis.call('HINCRBY', key, 'drop:source_ids', 1)
  else
    redis.call('SADD', setkey, member)
    redis.call('EXPIRE', setkey, ttl)
  end
end
redis.call('EXPIRE', key, ttl)
return 1
"""


def _v3_now():
    return datetime.datetime.now(datetime.timezone.utc)


def _v3_hour(now=None):
    now = now or _v3_now()
    return now.replace(minute=0, second=0, microsecond=0)


def hour_key_v3(hour):
    if isinstance(hour, str):
        hour = datetime.datetime.fromisoformat(hour.replace("Z", "+00:00"))
    if hour.tzinfo is None:
        hour = hour.replace(tzinfo=datetime.timezone.utc)
    hour = hour.astimezone(datetime.timezone.utc).replace(minute=0, second=0, microsecond=0)
    return KEY_PREFIX_V3 + hour.strftime("%Y%m%d%H")


def sources_key_v3(hour, stage, source, runtime="unknown", binary="unknown"):
    return "%s%s:%s:%s:%s:%s" % (
        SOURCES_PREFIX_V3, hour_key_v3(hour).rsplit(":", 1)[-1],
        stage, source, runtime, binary,
    )


def _v3_enum(value, allowed, default="unknown"):
    text = str(value or "").strip().lower()
    return text if text in allowed else default


def _v3_source(value):
    text = str(value or "").strip().lower()
    if text == "refresh":
        return "scheduled"
    if text in ("forced", "force", "user"):
        return "forced"
    if text in SOURCES_V3:
        return text
    return "unknown"


def _v3_runtime(result):
    value = str((result or {}).get("runtime_commit") or "").strip().lower()
    return value[:12] if len(value) >= 7 and all(c in "0123456789abcdef" for c in value) else "unknown"


def _v3_binary(result):
    value = str((result or {}).get("binary_sha256") or "").strip().lower()
    return value[:12] if len(value) >= 12 and all(c in "0123456789abcdef" for c in value) else "unknown"


def _v3_bucket(value, edges):
    return _bucket(value, edges) if isinstance(value, int) and value >= 0 else "unknown"


def _v3_latency(value):
    if isinstance(value, (int, float)) and value >= 0 and value == value:
        return _v3_bucket(int(value), (5, 20, 100, 500, 2000))
    return "unknown"


def _v3_field(stage, source, mode, used, fmt, size, entries, runtime, binary, latency):
    return "e:%s|%s|%s|%s|%s|%s|%s|%s|%s|%s" % (
        stage, source, mode, used, fmt, size, entries, runtime, binary, latency,
    )


def _v3_dims(result, raw_bytes=None):
    return {
        "source": _v3_source(result.get("refresh_source") or result.get("source")),
        "mode": _v3_enum(result.get("mode"), MODES_V3),
        "used": _v3_enum(result.get("used"), USED_V3),
        "fmt": _v3_enum(result.get("format"), FORMATS_V3),
        "size": _v3_bucket(raw_bytes, (2048, 16384, 65536, 262144, 1048576, 4194304)),
        "entries": _v3_bucket(result.get("entries"), (1, 10, 50, 200, 1000)),
        "runtime": _v3_runtime(result),
        "binary": _v3_binary(result),
    }


def _v3_member(feed_id):
    import hashlib

    return hashlib.sha256(("%s:%s" % (V3_COLLECTOR_VERSION, feed_id)).encode("utf-8")).hexdigest()[:24]


def _v3_write(feed_id, hour, fields, dims, stage, drop_source=False):
    if not feed_id or not fields:
        return False
    fields = dict(fields)
    fields.setdefault("heartbeat", 1)
    try:
        client = _v2_client()
        if client is None:
            return False
        if not fields.get("collector_started"):
            try:
                client.set(COLLECTOR_START_KEY_V3, _v3_now().strftime("%Y-%m-%dT%H:%M:%SZ"), nx=True)
            except Exception:
                pass
        key = hour_key_v3(hour)
        setkey = sources_key_v3(hour, stage, dims["source"], dims["runtime"], dims["binary"])
        member = _v3_member(feed_id) if (feed_id and not drop_source) else ""
        args = [TTL_SECONDS_V3, FIELD_CAP_V3, member, SOURCE_SET_CAP_V3]
        for field, amount in fields.items():
            if amount:
                args.extend([field, int(amount)])
        client.eval(_V3_ADD_LUA, 2, key, setkey, *args)
        return True
    except Exception:
        return False


def _v3_add_stage(feed_id, stage, result, raw_bytes=None, duration_ms=None, phase=None, latency=None, extra_fields=None):
    dims = _v3_dims(result, raw_bytes)
    fields = {}
    if phase:
        fields.update(phase)
    if extra_fields:
        fields.update(extra_fields)
    if stage:
        latency_label = latency if latency is not None else _v3_latency(duration_ms)
        fields[_v3_field(stage, dims["source"], dims["mode"], dims["used"], dims["fmt"],
                         dims["size"], dims["entries"], dims["runtime"], dims["binary"], latency_label)] = 1
    return _v3_write(feed_id, _v3_hour(), fields, dims, stage or "unknown")


def record_v3_refresh_started(feed_id, source="unknown", refresh_id=None):
    if not feed_id:
        return False
    dims = {"source": _v3_source(source), "mode": "unknown", "used": "unknown", "fmt": "unknown",
            "size": "unknown", "entries": "unknown", "runtime": "unknown", "binary": "unknown"}
    return _v3_write(feed_id, _v3_hour(), {
        _v3_field("refresh_started", dims["source"], "unknown", "unknown", "unknown", "unknown", "unknown", "unknown", "unknown", "unknown"): 1,
    }, dims, "refresh_started")


def _record_v3_parse_started(feed_id, source="unknown", raw_bytes=None, attempt_id=None, refresh_id=None):
    if not feed_id:
        return False
    result = {"source": source, "refresh_source": source, "mode": "unknown", "used": "unknown",
              "entries": None, "runtime_commit": None, "binary_sha256": None}
    dims = _v3_dims(result, raw_bytes)
    return _v3_write(feed_id, _v3_hour(), {
        _v3_field("parse_started", dims["source"], dims["mode"], dims["used"], dims["fmt"],
                  dims["size"], dims["entries"], dims["runtime"], dims["binary"], "unknown"): 1,
    }, dims, "parse_started")


def _record_v3_parse_terminal(feed_id, result, duration_ms=None, raw_bytes=None):
    if not feed_id:
        return False
    result = result if isinstance(result, dict) else {}
    dims = _v3_dims(result, raw_bytes)
    latency = _v3_latency(duration_ms)
    final_error = bool(result.get("error")) and not result.get("fallback") and result.get("error") != "not_allowlisted"
    stage = "parse_error" if final_error else "parse_completed"
    fields = {
        _v3_field(stage, dims["source"], dims["mode"], dims["used"], dims["fmt"],
                  dims["size"], dims["entries"], dims["runtime"], dims["binary"], latency): 1,
    }
    if result.get("fallback"):
        fields["parse_fallback"] = 1
    if result.get("mismatches"):
        compare = "compare_mismatch"
    elif result.get("compared") is True and result.get("rust_attempted") is True and result.get("rust_ok") is True:
        compare = "compare_matched"
    elif result.get("compared") is False:
        compare = "compare_not_compared"
    else:
        compare = "compare_unavailable"
    compare_fields = {
        _v3_field(compare, dims["source"], dims["mode"], dims["used"], dims["fmt"],
                  dims["size"], dims["entries"], dims["runtime"], dims["binary"], latency): 1,
    }
    _v3_write(feed_id, _v3_hour(), fields, dims, stage)
    return _v3_write(feed_id, _v3_hour(), compare_fields, dims, compare)


def _record_v3_refresh_terminal(feed_id, outcome, source=None, status_code=None, has_body=None, forced=False):
    if not feed_id:
        return False
    source_label = _v3_source(source or ("forced" if forced else "scheduled"))
    outcome_label = str(outcome or "unknown").strip().lower()
    if outcome_label in ("not_modified", "304"):
        stage = "refresh_304"
    elif outcome_label in ("no_body", "empty", "no_feed"):
        stage = "refresh_no_body"
    elif outcome_label in ("completed", "ok"):
        stage = "refresh_completed"
    else:
        stage = "refresh_error"
    dims = {"source": source_label, "mode": "unknown", "used": "unknown", "fmt": "unknown",
            "size": "unknown", "entries": "unknown", "runtime": "unknown", "binary": "unknown"}
    fields = {_v3_field(stage, source_label, "unknown", "unknown", "unknown", "unknown", "unknown", "unknown", "unknown", "unknown"): 1}
    if isinstance(status_code, int):
        fields["http:" + _v3_bucket(status_code, (200, 300, 400, 500)) + ":" + source_label] = 1
    if has_body is False:
        fields["body:empty:" + source_label] = 1
    elif has_body is True:
        fields["body:present:" + source_label] = 1
    return _v3_write(feed_id, _v3_hour(), fields, dims, stage)


def _record_v3_consumer(feed_id, result, ok, lease_lost=False, diag_stored=None, skip_reason=None):
    if not feed_id:
        return False
    result = result if isinstance(result, dict) else {}
    dims = _v3_dims(result)
    if lease_lost:
        stage = "consumer_lease_lost"
    elif ok:
        # A successful ProcessFeed call is the consumer boundary.  Diagnostic
        # persistence is a separate signal: it must never turn a real DB write
        # into "no change" or a diagnostic-only success into "committed".
        new_count = result.get("new")
        updated_count = result.get("updated")
        ingest = result.get("ingest")
        if isinstance(ingest, dict):
            if new_count is None:
                new_count = ingest.get("new")
            if updated_count is None:
                updated_count = ingest.get("updated")
        if int(new_count or 0) or int(updated_count or 0):
            stage = "consumer_committed"
        else:
            stage = "consumer_no_change"
    elif diag_stored:
        stage = "consumer_failed"
    else:
        stage = "consumer_skipped"
    fields = {
        _v3_field(stage, dims["source"], dims["mode"], dims["used"], dims["fmt"],
                  dims["size"], dims["entries"], dims["runtime"], dims["binary"], "unknown"): 1,
    }
    if skip_reason:
        reason = _v3_enum(skip_reason, ("diag_not_stored", "late", "duplicate", "probe", "no_authority", "no_lock", "missing_attempt", "attempt_mismatch", "error", "unknown"))
        cohort = "|".join((dims["source"], dims["mode"], dims["used"], dims["fmt"],
                           dims["size"], dims["entries"], dims["runtime"], dims["binary"]))
        fields["consumer_skip:" + reason + ":" + cohort] = 1
    readback = result.get("db_readback") if isinstance(result.get("db_readback"), dict) else None
    if readback is not None:
        checked = int(readback.get("checked") or 0)
        found = int(readback.get("found") or 0)
        expected = int(readback.get("expected", checked) or 0)
        actual = int(readback.get("actual", found) or 0)
        digest = str(readback.get("content_sha256") or "").strip()
        expected_digest = str(readback.get("expected_digest") or "").strip()
        actual_digest = str(readback.get("actual_digest") or digest).strip()
        mode = str(readback.get("mode") or "mutations")
        if expected <= 0:
            rb_status = "empty"
        elif mode == "sample":
            # No new/updated mutations in this fetch.  Checking that the
            # unchanged rows still read back is useful, but it must never be
            # counted as a verified write.
            rb_status = "unchanged" if (
                found == checked and actual == checked and digest
            ) else "fail"
        elif (actual == expected and found == expected and not readback.get("missing")
              and not readback.get("mismatch") and not readback.get("truncated") and digest
              and (not expected_digest or expected_digest == actual_digest)):
            rb_status = "ok"
        else:
            rb_status = "fail"
        cohort = "|".join((dims["source"], dims["mode"], dims["used"], dims["fmt"],
                           dims["size"], dims["entries"], dims["runtime"], dims["binary"]))
        fields["consumer_readback:" + rb_status + ":" + cohort] = 1
        if rb_status == "unchanged":
            fields["consumer_readback_unchanged_expected:" + cohort] = expected
            fields["consumer_readback_unchanged_actual:" + cohort] = actual
        elif expected > 0:
            fields["consumer_readback_expected:" + cohort] = expected
            fields["consumer_readback_actual:" + cohort] = actual
        if rb_status == "fail":
            if readback.get("mismatch"):
                fields["consumer_readback_mismatch:" + cohort] = len(readback["mismatch"])
            if readback.get("missing"):
                fields["consumer_readback_missing:" + cohort] = len(readback["missing"])
            if readback.get("truncated"):
                fields["consumer_readback_truncated:" + cohort] = 1
    return _v3_write(feed_id, _v3_hour(), fields, dims, stage)


def _v3_parse_field(field):
    parts = field.split("|")
    if len(parts) != 10 or not parts[0].startswith("e:"):
        return None
    stage = parts[0][2:]
    if stage not in STAGES_V3:
        return None
    return {
        "stage": stage, "source": parts[1], "mode": parts[2], "used": parts[3],
        "format": parts[4], "size": parts[5], "entries": parts[6],
        "runtime": parts[7], "binary": parts[8], "latency": parts[9],
    }


def _v3_window(since=None, until=None, hours=24, as_of=None):
    now = as_of or _v3_now()
    if now.tzinfo is None:
        now = now.replace(tzinfo=datetime.timezone.utc)
    now = now.astimezone(datetime.timezone.utc)
    if since or until:
        if hours is not None and hours != 24:
            raise ValueError("hours cannot be combined with since/until")
        if not since or not until:
            raise ValueError("since and until are required together")
        start = datetime.datetime.fromisoformat(str(since).replace("Z", "+00:00"))
        end = datetime.datetime.fromisoformat(str(until).replace("Z", "+00:00"))
        if start.tzinfo is None:
            start = start.replace(tzinfo=datetime.timezone.utc)
        if end.tzinfo is None:
            end = end.replace(tzinfo=datetime.timezone.utc)
        start = start.astimezone(datetime.timezone.utc)
        end = end.astimezone(datetime.timezone.utc)
        if end <= start:
            raise ValueError("until must be after since")
        if end - start > datetime.timedelta(hours=MAX_WINDOW_HOURS_V3):
            raise ValueError("window exceeds 168 hours")
        requested = {"since": start.isoformat(), "until": end.isoformat()}
    else:
        hours = max(1, min(MAX_WINDOW_HOURS_V3, int(hours or 24)))
        end = now
        start = end - datetime.timedelta(hours=hours)
        requested = {"hours": hours}
    first = start.replace(minute=0, second=0, microsecond=0)
    last = (end - datetime.timedelta(microseconds=1)).replace(minute=0, second=0, microsecond=0)
    return {
        "start": start, "end": end, "first": first, "last": last,
        "requested": requested, "as_of": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def summarize_v3(since=None, until=None, hours=24, source=None, runtime=None, binary=None,
                 cohort=None, stage=None, limit=50, as_of=None):
    try:
        window = _v3_window(since, until, hours=hours, as_of=as_of)
    except Exception as exc:
        return {"schema": V3_SCHEMA, "collector_version": V3_COLLECTOR_VERSION, "error": str(exc), "no_data": True}
    source_f = _v3_source(source) if source else None
    runtime_f = str(runtime or "").strip().lower()[:12] if runtime else None
    binary_f = str(binary or "").strip().lower()[:12] if binary else None
    client = _v2_client()
    buckets = {}
    read_errors = 0
    if client is not None:
        hour = window["first"]
        while hour <= window["last"]:
            try:
                raw = client.hgetall(hour_key_v3(hour))
            except Exception:
                read_errors += 1
                raw = {}
            if raw:
                parsed = {}
                for k, v in raw.items():
                    key = k.decode() if isinstance(k, bytes) else str(k)
                    try:
                        parsed[key] = int(v)
                    except Exception:
                        continue
                if parsed:
                    buckets[hour] = parsed
            hour += datetime.timedelta(hours=1)
    totals = {}
    cohorts = {}
    latency_dist = {}
    by_source = {}
    by_used = {}
    by_mode = {}
    by_format = {}
    by_runtime = {}
    by_binary = {}
    by_size = {}
    by_entries = {}
    stages_seen = set()
    stage_specs = {}
    heartbeat_hours = 0
    for hour in sorted(buckets):
        for key, count in buckets[hour].items():
            if not key.startswith("e:"):
                if key == "heartbeat":
                    heartbeat_hours += 1
                    continue
                if key.startswith("drop:"):
                    totals[key] = totals.get(key, 0) + count
                elif key == "parse_fallback":
                    totals["parse_fallback"] = totals.get("parse_fallback", 0) + count
                elif key.startswith("consumer_readback:"):
                    parts = key.split(":", 2)
                    if len(parts) == 3 and parts[2].count("|") == 7:
                        rb_parts = parts[2].split("|")
                        rb = {"source": rb_parts[0], "mode": rb_parts[1], "used": rb_parts[2],
                              "format": rb_parts[3], "size": rb_parts[4], "entries": rb_parts[5],
                              "runtime": rb_parts[6], "binary": rb_parts[7]}
                        if source_f and rb["source"] != source_f:
                            continue
                        if runtime_f and rb["runtime"] != runtime_f:
                            continue
                        if binary_f and rb["binary"] != binary_f:
                            continue
                        if cohort and not _v3_cohort_key(rb).startswith(cohort):
                            continue
                        if stage:
                            continue
                        totals["consumer_readback:" + parts[1]] = totals.get(
                            "consumer_readback:" + parts[1], 0) + count
                    elif not (source_f or runtime_f or binary_f or cohort or stage):
                        totals[key] = totals.get(key, 0) + count
                elif key.startswith("consumer_readback_expected:") or key.startswith("consumer_readback_actual:"):
                    metric = "expected" if key.startswith("consumer_readback_expected:") else "actual"
                    parts = key.split(":", 1)
                    if len(parts) == 2 and parts[1].count("|") == 7:
                        rb_parts = parts[1].split("|")
                        rb = {"source": rb_parts[0], "mode": rb_parts[1], "used": rb_parts[2],
                              "format": rb_parts[3], "size": rb_parts[4], "entries": rb_parts[5],
                              "runtime": rb_parts[6], "binary": rb_parts[7]}
                        if source_f and rb["source"] != source_f:
                            continue
                        if runtime_f and rb["runtime"] != runtime_f:
                            continue
                        if binary_f and rb["binary"] != binary_f:
                            continue
                        if cohort and not _v3_cohort_key(rb).startswith(cohort):
                            continue
                        if stage:
                            continue
                        totals["consumer_readback_" + metric] = totals.get(
                            "consumer_readback_" + metric, 0) + count
                    elif not (source_f or runtime_f or binary_f or cohort or stage):
                        totals[key] = totals.get(key, 0) + count
                elif (key.startswith("consumer_readback_unchanged_expected:")
                      or key.startswith("consumer_readback_unchanged_actual:")):
                    metric = "expected" if "expected" in key.split(":", 1)[0] else "actual"
                    parts = key.split(":", 1)
                    if len(parts) == 2 and parts[1].count("|") == 7:
                        rb_parts = parts[1].split("|")
                        rb = {"source": rb_parts[0], "mode": rb_parts[1], "used": rb_parts[2],
                              "format": rb_parts[3], "size": rb_parts[4], "entries": rb_parts[5],
                              "runtime": rb_parts[6], "binary": rb_parts[7]}
                        if source_f and rb["source"] != source_f:
                            continue
                        if runtime_f and rb["runtime"] != runtime_f:
                            continue
                        if binary_f and rb["binary"] != binary_f:
                            continue
                        if cohort and not _v3_cohort_key(rb).startswith(cohort):
                            continue
                        if stage:
                            continue
                        totals["consumer_readback_unchanged_" + metric] = totals.get(
                            "consumer_readback_unchanged_" + metric, 0) + count
                    elif not (source_f or runtime_f or binary_f or cohort or stage):
                        totals[key] = totals.get(key, 0) + count
                elif (key.startswith("consumer_readback_mismatch:")
                      or key.startswith("consumer_readback_missing:")
                      or key.startswith("consumer_readback_truncated:")):
                    metric = key.split(":", 1)[0]
                    parts = key.split(":", 1)
                    if len(parts) == 2 and parts[1].count("|") == 7:
                        rb_parts = parts[1].split("|")
                        rb = {"source": rb_parts[0], "mode": rb_parts[1], "used": rb_parts[2],
                              "format": rb_parts[3], "size": rb_parts[4], "entries": rb_parts[5],
                              "runtime": rb_parts[6], "binary": rb_parts[7]}
                        if source_f and rb["source"] != source_f:
                            continue
                        if runtime_f and rb["runtime"] != runtime_f:
                            continue
                        if binary_f and rb["binary"] != binary_f:
                            continue
                        if cohort and not _v3_cohort_key(rb).startswith(cohort):
                            continue
                        if stage:
                            continue
                        totals[metric] = totals.get(metric, 0) + count
                    elif not (source_f or runtime_f or binary_f or cohort or stage):
                        totals[key] = totals.get(key, 0) + count
                elif key.startswith("consumer_skip:"):
                    parts = key.split(":", 2)
                    if len(parts) == 3 and parts[2].count("|") == 7:
                        skip_parts = parts[2].split("|")
                        skip = {"source": skip_parts[0], "mode": skip_parts[1], "used": skip_parts[2],
                                "format": skip_parts[3], "size": skip_parts[4], "entries": skip_parts[5],
                                "runtime": skip_parts[6], "binary": skip_parts[7]}
                        if source_f and skip["source"] != source_f:
                            continue
                        if runtime_f and skip["runtime"] != runtime_f:
                            continue
                        if binary_f and skip["binary"] != binary_f:
                            continue
                        if cohort and not _v3_cohort_key(skip).startswith(cohort):
                            continue
                        if stage:
                            continue
                        totals["consumer_skip:" + parts[1]] = totals.get("consumer_skip:" + parts[1], 0) + count
                    elif not (source_f or runtime_f or binary_f or cohort or stage):
                        totals[key] = totals.get(key, 0) + count
                continue
            parsed = _v3_parse_field(key)
            if not parsed:
                continue
            if source_f and parsed["source"] != source_f:
                continue
            if runtime_f and parsed["runtime"] != runtime_f:
                continue
            if binary_f and parsed["binary"] != binary_f:
                continue
            if stage and parsed["stage"] != stage:
                continue
            if cohort and not _v3_cohort_key(parsed).startswith(cohort):
                continue
            st = parsed["stage"]
            stages_seen.add(st)
            stage_specs.setdefault(st, set()).add((hour, parsed["source"], parsed["runtime"], parsed["binary"]))
            totals[st] = totals.get(st, 0) + count
            for bucket, dim in ((by_source, "source"), (by_used, "used"), (by_mode, "mode"),
                                (by_format, "format"), (by_runtime, "runtime"), (by_binary, "binary"),
                                (by_size, "size"), (by_entries, "entries")):
                label = parsed[dim]
                bucket[label] = bucket.get(label, 0) + count
            latency_dist[parsed["latency"]] = latency_dist.get(parsed["latency"], 0) + count
            ckey = _v3_cohort_key(parsed)
            entry = cohorts.setdefault(ckey, {"key": ckey, "count": 0, "stages": {}})
            entry["count"] += count
            entry["stages"][st] = entry["stages"].get(st, 0) + count
    for key, value in totals.items():
        if key.startswith("e:"):
            continue
    selected = []
    for key, entry in sorted(cohorts.items(), key=lambda item: (-item[1]["count"], item[0]))[:max(1, min(500, int(limit or 50)))]:
        parts = key.split("|")
        selected.append({
            "key": key, "source": parts[0], "mode": parts[1], "used": parts[2], "format": parts[3],
            "size": parts[4], "entries": parts[5], "runtime": parts[6], "binary": parts[7],
            "count": entry["count"], "stages": dict(sorted(entry["stages"].items())),
        })
    unique_sources = {}
    if client is not None:
        for st in sorted(stages_seen):
            seen = set()
            for hour, src, rt, bn in stage_specs.get(st, ()):
                try:
                    raw = client.smembers(sources_key_v3(hour, st, src, rt, bn))
                    seen.update(raw or [])
                except Exception:
                    pass
            unique_sources[st] = len(seen)
    observed_hours = len(buckets)
    total_hours = int((window["last"] - window["first"]).total_seconds() // 3600) + 1
    missing = []
    hour = window["first"]
    while hour <= window["last"]:
        if hour not in buckets:
            missing.append(hour.strftime("%Y-%m-%dT%H:%M:%SZ"))
        hour += datetime.timedelta(hours=1)
    collector_start = None
    if client is not None:
        try:
            value = client.get(COLLECTOR_START_KEY_V3)
            collector_start = value.decode() if isinstance(value, bytes) else value
        except Exception:
            pass
    return {
        "schema": V3_SCHEMA,
        "collector_version": V3_COLLECTOR_VERSION,
        "window_start": window["start"].strftime("%Y-%m-%dT%H:%M:%SZ"),
        "window_end": window["end"].strftime("%Y-%m-%dT%H:%M:%SZ"),
        "effective_start": window["first"].strftime("%Y-%m-%dT%H:%M:%SZ"),
        "effective_end": (window["last"] + datetime.timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "boundary_error_seconds": 3600,
        "requested": window["requested"],
        "as_of": window["as_of"],
        "collector_start": collector_start,
        "hours_requested": int((window["end"] - window["start"]).total_seconds() // 3600),
        "observed_hours": observed_hours,
        "missing_hours": missing,
        "completeness": {
            "complete": (not missing and read_errors == 0 and heartbeat_hours >= total_hours
                         and int(totals.get("drop:fields", 0)) == 0
                         and int(totals.get("drop:source_ids", 0)) == 0),
            "observed_hours": observed_hours,
            "heartbeat_hours": heartbeat_hours,
            "read_errors": read_errors,
            "total_hours": total_hours,
            "missing_hours": len(missing),
            "drop_fields": int(totals.get("drop:fields", 0)),
            "drop_source_ids": int(totals.get("drop:source_ids", 0)),
        },
        "filters": {"source": source_f, "runtime": runtime_f, "binary": binary_f, "cohort": cohort, "stage": stage},
        "totals": dict(sorted(totals.items())),
        "readback": {
            "ok": int(totals.get("consumer_readback:ok", 0)),
            "verified_mutations": int(totals.get("consumer_readback:ok", 0)),
            "unchanged_checked": int(totals.get("consumer_readback:unchanged", 0)),
            "fail": int(totals.get("consumer_readback:fail", 0)),
            "empty": int(totals.get("consumer_readback:empty", 0)),
            "expected": int(totals.get("consumer_readback_expected", 0)),
            "actual": int(totals.get("consumer_readback_actual", 0)),
            "expected_unchanged": int(totals.get("consumer_readback_unchanged_expected", 0)),
            "actual_unchanged": int(totals.get("consumer_readback_unchanged_actual", 0)),
            "mismatch": int(totals.get("consumer_readback_mismatch", 0)),
            "missing": int(totals.get("consumer_readback_missing", 0)),
            "truncated": int(totals.get("consumer_readback_truncated", 0)),
        },
        "by_source": by_source, "by_used": by_used, "by_mode": by_mode, "by_format": by_format,
        "by_runtime": by_runtime, "by_binary": by_binary, "by_size": by_size, "by_entries": by_entries,
        "latency": latency_dist,
        "cohorts": selected, "cohort_count": len(cohorts), "cohort_omitted": max(0, len(cohorts) - len(selected)),
        "unique_sources": unique_sources,
        "no_data": not bool(totals),
    }


def _v3_cohort_key(parsed):
    return "|".join((parsed["source"], parsed["mode"], parsed["used"], parsed["format"],
                     parsed["size"], parsed["entries"], parsed["runtime"], parsed["binary"]))
