"""Feed health: which subscriptions stopped delivering, and why.

A reader accumulates feeds that answer 200 with an empty body, feeds that time
out, feeds routed through a disabled proxy, and feeds that simply went quiet.
This endpoint ranks the worst offenders and explains each one. It never reports
a feed as healthy when nothing has been observed about it yet.
"""

import json as jsonlib
import os
import secrets
from datetime import timedelta, timezone as dt_timezone

from django.core.cache import cache
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from ._base import *  # noqa: F401,F403

from apps.reader.models import UserSubscription
from apps.rss_feeds import feed_diagnostics, fulltext_cache
from apps.rss_feeds.tasks import RefreshFeedHealth
from apps.rss_feeds.models import Feed, MStory
from utils.feed_parser_adapter import PROTOCOL_VERSION as PARSER_PROTOCOL_VERSION
from utils.feed_parser_adapter import SCHEMA as PARSER_SCHEMA

PAGE_SIZE = 50
MAX_PAGE_SIZE = 100
REFRESH_RATE_SECONDS = 30
REFRESH_JOB_TTL = 300
_REFRESH_JOB_KEY = "feed_health_refresh_job:%s:%s"
_REFRESH_RUNNING_KEY = "feed_health_refresh_running:%s"
_REFRESH_RATE_KEY = "feed_health_refresh_rate:%s"

_STATUS_RANK = {"error": 0, "quiet": 1, "unknown": 2, "ok": 3}


def _iso(value):
    if not value:
        return None
    if isinstance(value, str):
        return value
    parsed = _as_aware(value)
    return parsed.isoformat() if parsed else value.isoformat()


def _probe_rows(feed_ids):
    """Read cached staff-probe results in one bulk call when the cache supports it."""
    if not feed_ids:
        return {}
    keys = {feed_diagnostics.probe_cache_key(feed_id): feed_id for feed_id in feed_ids}
    try:
        values = cache.get_many(list(keys))
    except Exception:
        values = {}
    safe = {}
    for key, value in values.items():
        if key not in keys or not isinstance(value, dict):
            continue
        probe = dict(value)
        error = str(probe.get("error") or "")
        allowed_prefixes = (
            "route unavailable", "blocked url", "response too large",
            "network error:", "feed parse:", "upstream status",
        )
        if error and not error.startswith(allowed_prefixes):
            probe["error"] = "historical probe"
        safe[keys[key]] = probe
    return safe


def _as_aware(value):
    """Normalize stored cache timestamps before comparing/maxing them."""
    if isinstance(value, datetime.datetime):
        parsed = value
    elif isinstance(value, str) and value.strip():
        try:
            parsed = datetime.datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=datetime.timezone.utc)
    return parsed


def _success_rows(feed_ids):
    if not feed_ids:
        return {}
    keys = {feed_diagnostics.last_success_cache_key(feed_id): feed_id for feed_id in feed_ids}
    try:
        values = cache.get_many(list(keys))
    except Exception:
        values = {}
    return {keys[key]: value for key, value in values.items() if key in keys and isinstance(value, dict)}


def _parser_rows(feed_ids):
    """Read the last adapter decision for each feed without exposing feed data."""
    if not feed_ids:
        return {}
    keys = {feed_diagnostics.parser_cache_key(feed_id): feed_id for feed_id in feed_ids}
    try:
        values = cache.get_many(list(keys))
    except Exception:
        values = {}
    safe = {}
    for key, value in values.items():
        if key not in keys or not isinstance(value, dict):
            continue
        mode = str(value.get("mode") or "python")[:20]
        used = str(value.get("used") or "python")[:20]
        error = str(value.get("error") or "")[:80]
        mismatches = value.get("mismatches") or []
        if not isinstance(mismatches, list):
            mismatches = []
        checked_at = str(value.get("checked_at") or "")[:40]
        checked = parse_datetime(checked_at) if checked_at else None
        age_seconds = None
        if checked is not None:
            now = timezone.now()
            if timezone.is_aware(now) and timezone.is_naive(checked):
                checked = timezone.make_aware(checked, dt_timezone.utc)
            elif timezone.is_naive(now) and timezone.is_aware(checked):
                checked = timezone.make_naive(checked, dt_timezone.utc)
            age_seconds = max(0, int((now - checked).total_seconds()))
        current_runtime = str(os.environ.get("RUNTIME_COMMIT") or "")
        runtime_commit = str(value.get("runtime_commit") or "")[:40]
        ingest = value.get("ingest") if isinstance(value.get("ingest"), dict) else None
        safe_ingest = None
        if ingest:
            safe_ingest = {
                "ok": bool(ingest.get("ok")),
                "lease_lost": bool(ingest.get("lease_lost")),
                "new": int(ingest.get("new") or 0),
                "updated": int(ingest.get("updated") or 0),
                "same": int(ingest.get("same") or 0),
                "error": int(ingest.get("error") or 0),
                "stories": int(ingest.get("stories") or 0),
                "attempt_id": str(ingest.get("attempt_id") or "")[:24],
                "at": str(ingest.get("at") or "")[:40],
            }
        attempt_id = str(value.get("attempt_id") or "")[:24]
        ingest_attempt_matches = bool(
            safe_ingest
            and attempt_id
            and safe_ingest.get("attempt_id") == attempt_id
        )
        safe[keys[key]] = {
            "mode": mode,
            "effective_mode": str(value.get("effective_mode") or "python")[:20],
            "used": used,
            "eligible": bool(value.get("eligible")),
            "rust_attempted": bool(value.get("rust_attempted")),
            "rust_ok": bool(value.get("rust_ok")),
            "fallback": bool(value.get("fallback")),
            "error": error,
            "mismatches": [str(item)[:80] for item in mismatches[:5]],
            "entries": int(value.get("entries") or 0),
            "checked_at": checked_at,
            "attempt_id": attempt_id,
            "age_seconds": age_seconds,
            "stale": age_seconds is None or age_seconds > 24 * 60 * 60,
            "schema": str(value.get("schema") or "")[:40],
            "protocol_version": int(value.get("protocol_version") or 0),
            "schema_matches": (
                value.get("schema") == PARSER_SCHEMA
                and value.get("protocol_version") == PARSER_PROTOCOL_VERSION
            ),
            "source": str(value.get("source") or "unknown")[:20],
            "runtime_commit": runtime_commit,
            "runtime_matches": bool(current_runtime and runtime_commit == current_runtime),
            "current": bool(
                checked is not None
                and age_seconds is not None
                and age_seconds <= 24 * 60 * 60
                and current_runtime
                and runtime_commit == current_runtime
                and value.get("schema") == PARSER_SCHEMA
                and value.get("protocol_version") == PARSER_PROTOCOL_VERSION
            ),
            "app_version": str(value.get("app_version") or "unknown")[:20],
            "binary_sha256": str(value.get("binary_sha256") or "")[:64],
            "ingest": safe_ingest,
            "ingest_attempt_matches": ingest_attempt_matches,
        }
    return safe


def _latest_stories(feed_ids):
    """Newest story per feed: hash/date for freshness and a metadata-only sample.

    The sample never decompresses the article body. It reports what is actually
    stored (RSS body or cached full text), the cached quality metadata, and the
    number of stored image candidates; image decoding is a separate article-level
    check and is not guessed here.
    """
    if not feed_ids:
        return {}
    try:
        rows = (
            MStory.objects.filter(story_feed_id__in=feed_ids)
            .exclude(story_hash__isnull=True).exclude(story_hash="")
            .order_by("story_feed_id", "-story_date")
            .distinct("story_feed_id")
            .values(
                "story_feed_id", "story_hash", "story_date", "story_title",
                "story_content", "story_content_z", "original_text_z",
                "original_text_meta", "image_urls", "story_permalink",
            )
        )
    except Exception:
        return {}
    found = {}
    for story in rows:
        meta = story.get("original_text_meta") if isinstance(story.get("original_text_meta"), dict) else {}
        status = meta.get("status") or ""
        if status == "saved":
            quality = meta.get("candidate") or meta.get("existing") or meta.get("quality") or {}
        else:
            quality = meta.get("existing") or meta.get("candidate") or meta.get("quality") or {}
        cache_state = fulltext_cache.state(
            story.get("original_text_z"), meta, verify=False
        )
        if cache_state["available"]:
            source = "saved_fulltext"
        elif story.get("story_content") or story.get("story_content_z"):
            source = "rss"
        else:
            source = "none"
        images = story.get("image_urls") or []
        sample = {
            "story_hash": story.get("story_hash") or "",
            "story_title": story.get("story_title") or "",
            "story_date": _iso(story.get("story_date")),
            "story_permalink": story.get("story_permalink") or "",
            "content_source": source,
            "cached_fulltext": {
                "available": cache_state["available"],
                "valid": cache_state["valid"],
                "verification": cache_state["verification"],
                "reason": cache_state["reason"] or meta.get("reason") or "",
                "fetched_at": meta.get("fetched_at") or "",
                "cache_revision": cache_state["cache_revision"],
                "content_sha256": cache_state["content_sha256"],
                "quality": {
                    "score": quality.get("score"),
                    "paragraphs": quality.get("paragraphs"),
                    "chars": quality.get("chars"),
                },
            },
            "image_count": len(images) if isinstance(images, (list, tuple)) else 0,
            "image_decode": "not_checked",
        }
        found[story["story_feed_id"]] = (
            story.get("story_hash"), story.get("story_date"), sample
        )
    return found


def _latest_story_hashes(feed_ids):
    return {feed_id: value[0] for feed_id, value in _latest_stories(feed_ids).items()}


def _row(feed, probe, now, stale_after, quiet_after, latest_hash=None, latest_date=None, last_success=None, latest_sample=None, parser=None):
    # Feed.last_story_date is maintained by historical fetchers and can lag behind
    # archived stories (for example after an import). Prefer the real newest story
    # when a feed has never recorded its date, so a populated feed is not called
    # "no story on record".
    # Both values are observations from different eras (scheduled fetch vs
    # archive import); the newest real story wins instead of letting a stale
    # denormalized date hide a newly delivered one.
    story_dates = [value for value in (feed.last_story_date, latest_date) if value]
    last_story = max(story_dates) if story_dates else None
    # Feed.last_update is auto-filled at creation time; only a completed fetch
    # makes it an actual attempt/success observation.
    last_fetch = feed.last_update if feed.fetched_once else None
    days_since_story = (now - last_story).days if last_story else None
    days_since_update = (now - last_fetch).days if last_fetch else None
    route = feed.route_status()
    route_unavailable = route.get("mode") == "unavailable"

    try:
        from apps.rss_feeds import feed_health_state
        health_state = feed_health_state.load_state(feed, route)
    except Exception:
        feed_health_state = None
        health_state = None
    state = health_state if isinstance(health_state, dict) else {}

    current_probe = probe if feed_diagnostics.probe_matches(probe, feed, route) else None
    probe_stale = bool(probe) and not current_probe
    probe_state = current_probe.get("state") if current_probe else None
    probe_reachable = current_probe.get("reachable") if current_probe else None
    probe_failed = bool(current_probe) and probe_reachable is False
    probe_invalid = bool(current_probe) and probe_state == feed_diagnostics._STATE_INVALID
    probe_incomplete = bool(current_probe) and probe_state == feed_diagnostics._STATE_INCOMPLETE
    # A bounded probe that stopped at the body cap is not proof that scheduled
    # fetches fail. Only a failed reachability test or a definitely invalid
    # document is allowed to mark the subscription as an error.
    probe_bad = probe_failed or probe_invalid
    success_at = None
    success_source = "none"
    if isinstance(last_success, dict) and last_success.get("binding") == feed_diagnostics.binding_for_feed(feed, route):
        success_at = last_success.get("tested_at")
        success_source = "probe" if success_at else "none"
    if current_probe and probe_reachable and probe_state in (
        feed_diagnostics._STATE_VALID, feed_diagnostics._STATE_VALID_EMPTY
    ):
        probe_at = current_probe.get("tested_at")
        if probe_at and (not success_at or probe_at >= success_at):
            success_at = probe_at
            success_source = "probe"
    # A fetch that completed without an exception/error streak is the real
    # subscription success signal. Do not let a route probe masquerade as one.
    if (feed.fetched_once and last_fetch and not feed.has_feed_exception
            and not route_unavailable and not (feed.errors_since_good or 0)):
        if success_source != "fetch":
            success_at = last_fetch
            success_source = "fetch"
    fetch_ok = bool(
        feed.fetched_once and last_fetch and not feed.has_feed_exception
        and not route_unavailable and not (feed.errors_since_good or 0)
    )
    # A route-bound state written by the worker is authoritative.  The old
    # Feed.last_update fallback is kept only for legacy rows, and is marked as
    # such rather than pretending it proves a content ingest.
    state_outcome = state.get("latest_outcome") or ""
    state_attempt = state.get("last_attempt_at")
    last_checked_ok = state.get("last_checked_ok")
    health_state_source = "live" if health_state else "unknown"
    if not health_state and fetch_ok:
        last_checked_ok = _iso(last_fetch)
        health_state_source = "legacy"
    if health_state and not state_attempt:
        health_state_source = "unknown"
    last_content_ingest_success = state.get("last_content_ingest_success")
    last_new_article_at = state.get("last_new_article_at")
    latest_outcome = state_outcome or ("unknown" if not health_state else "unknown")
    latest_stage = state.get("latest_stage") or ""
    latest_reason = state.get("latest_reason") or ""
    if not health_state and (feed.errors_since_good or 0) > 0:
        latest_outcome = "request_failed"
        latest_stage = "http"
    elif not health_state and feed.has_feed_exception:
        latest_outcome = "request_failed"
        latest_stage = "http"
    elif not health_state and route_unavailable:
        latest_outcome = "request_failed"
        latest_stage = "http"
    next_action = "wait"
    if feed_health_state is not None:
        next_action = feed_health_state.next_action(latest_outcome, route_unavailable, probe_bad)
    observed = bool(
        feed.fetched_once
        or last_fetch
        or last_story
        or (feed.errors_since_good or 0) > 0
        or feed.has_feed_exception
        or current_probe
        or success_at
        or route_unavailable
    )

    reasons = []
    if (feed.errors_since_good or 0) > 0:
        reasons.append("fetch_errors")
    if feed.has_feed_exception:
        reasons.append("feed_exception")
    if route_unavailable:
        reasons.append("route_unavailable")
    if probe_failed:
        reasons.append("probe_failed")
    elif probe_invalid:
        reasons.append("probe_invalid")
    elif probe_incomplete:
        reasons.append("probe_incomplete")
    elif probe_state == feed_diagnostics._STATE_VALID_EMPTY:
        reasons.append("probe_valid_empty")
    if probe_stale:
        reasons.append("probe_stale")
    if route.get("mode") == "proxy":
        reasons.append("via_proxy")

    if (feed.errors_since_good or 0) > 0 or feed.has_feed_exception or route_unavailable or probe_bad:
        status = "error"
    elif latest_outcome in ("request_failed", "parse_failed", "ingest_failed", "partial", "lease_lost"):
        status = "error"
    elif not observed:
        status = "unknown"
        reasons.append("no_observation")
    elif not last_story:
        status = "quiet"
        reasons.append("no_story_on_record")
    elif last_story < quiet_after:
        status = "quiet"
        reasons.append("quiet_30d")
        if last_story < stale_after:
            reasons.append("quiet_60d")
    else:
        status = "ok"
        reasons.append("delivering")

    if probe_state == feed_diagnostics._STATE_VALID_EMPTY and status == "ok":
        reasons.append("feed_empty")

    parser_data = parser if isinstance(parser, dict) else {}
    parser_current = bool(parser_data.get("current"))
    attempt_values = [
        _as_aware(last_fetch),
        _as_aware(parser_data.get("checked_at")),
    ]
    if current_probe:
        attempt_values.append(_as_aware(current_probe.get("tested_at")))
    attempt_values = [v for v in attempt_values if v is not None]
    last_attempt = max(attempt_values) if attempt_values else None
    # New contract: last_attempt_at is only a real fetch attempt.  Parser cache
    # timestamps and probes are deliberately kept in their own fields.
    last_attempt_at = state_attempt or (_iso(last_fetch) if fetch_ok or (feed.errors_since_good or 0) or feed.has_feed_exception else None)
    last_attempt_source = state.get("last_attempt_source") or ("unknown" if last_attempt_at else "")
    if (feed.errors_since_good or 0) > 0 or feed.has_feed_exception:
        current_result = "fetch_error"
    elif route_unavailable:
        current_result = "route_unavailable"
    elif probe_bad:
        current_result = "probe_failed"
    elif parser_current and parser_data.get("error"):
        current_result = "parser_error"
    elif parser_current and parser_data.get("fallback"):
        current_result = "parser_fallback"
    elif parser_current and parser_data.get("used"):
        current_result = "parser_ok"
    elif fetch_ok:
        current_result = "fetch_ok"
    elif success_source == "probe":
        current_result = "probe_ok"
    elif observed:
        current_result = "observed"
    else:
        current_result = "not_run"

    return {
        "feed_id": feed.pk,
        "feed_title": feed.feed_title,
        # Private query strings and credentials never leave the server.
        "feed_address": feed_diagnostics.mask_feed_address(feed.feed_address),
        "errors_since_good": feed.errors_since_good or 0,
        "has_feed_exception": bool(feed.has_feed_exception),
        "fetched_once": bool(feed.fetched_once),
        "known_good": bool(feed.known_good),
        "last_update": _iso(last_fetch),
        "last_story_date": _iso(last_story),
        "days_since_story": days_since_story,
        "days_since_update": days_since_update,
        "stories_per_month": feed.average_stories_per_month or 0,
        "stale": bool(last_story and last_story < quiet_after),
        "status": status,
        "reasons": reasons,
        # Legacy fields stay for older clients/tests; new clients use the
        # explicit contract below and never treat a probe as a fetch success.
        "last_success": _iso(last_checked_ok) if last_checked_ok else (_iso(success_at) if success_source == "fetch" else None),
        "last_success_source": "fetch" if last_checked_ok else success_source,
        "last_attempt": _iso(last_attempt),
        "last_attempt_at": _iso(last_attempt_at),
        "last_attempt_source": last_attempt_source,
        "last_checked_ok": _iso(last_checked_ok),
        "last_content_ingest_success": _iso(last_content_ingest_success),
        "last_new_article_at": _iso(last_new_article_at),
        "last_new_article_count": int(state.get("last_new_article_count") or 0),
        "last_probe_at": _iso(current_probe.get("tested_at")) if current_probe else None,
        "last_probe_result": probe_state if current_probe else None,
        "latest_outcome": latest_outcome,
        "latest_stage": latest_stage,
        "latest_reason": latest_reason,
        "latest_new": int(state.get("latest_new") or 0),
        "latest_updated": int(state.get("latest_updated") or 0),
        "latest_same": int(state.get("latest_same") or 0),
        "latest_error": int(state.get("latest_error") or 0),
        "latest_lease_lost": bool(state.get("latest_lease_lost")),
        "latest_http_status": state.get("last_http_status"),
        "next_action": next_action,
        "health_state_source": health_state_source,
        "observation_state": ("observed" if state and latest_outcome and latest_outcome != "unknown"
                              else ("historical" if (fetch_ok or last_checked_ok) else "never")),
        "current_result": current_result,
        "route": {
            "mode": route.get("mode"),
            "profile_name": route.get("profile_name"),
            "available": bool(route.get("available", route.get("mode") != "unavailable")),
            "reason": route.get("reason"),
            "revision": route.get("revision") or "",
        },
        "probe": current_probe,
        "probe_current": bool(current_probe),
        "probe_stale": probe_stale,
        "probe_stale_tested_at": (probe or {}).get("tested_at") if probe_stale else None,
        "latest_story_hash": latest_hash or "",
        "latest_sample": latest_sample or None,
        "parser": parser or None,
    }


@ajax_login_required
@json.json_view
def feed_health(request):
    if request.method != "GET":
        return dict(code=-1, message=gettext("feed health takes a GET"))

    user = request.user
    now = timezone.now()
    quiet_after = now - timedelta(days=30)
    stale_after = now - timedelta(days=60)

    active_subs = UserSubscription.objects.filter(user=user, active=True)
    feed_ids = list(active_subs.values_list("feed_id", flat=True))
    inactive_total = UserSubscription.objects.filter(user=user, active=False).count()
    feeds = Feed.objects.filter(pk__in=feed_ids).select_related("route_profile").only(
        "id", "feed_title", "feed_address", "last_update", "last_story_date",
        "errors_since_good", "min_to_decay", "average_stories_per_month",
        "fetched_once", "known_good", "has_feed_exception", "route_profile",
    )
    probes = _probe_rows(feed_ids)
    successes = _success_rows(feed_ids)
    parsers = _parser_rows(feed_ids)
    latest = _latest_stories(feed_ids)
    rows = [
        _row(feed, probes.get(feed.pk), now, stale_after, quiet_after,
             latest.get(feed.pk, (None, None, None))[0], latest.get(feed.pk, (None, None, None))[1],
             successes.get(feed.pk), latest.get(feed.pk, (None, None, None))[2],
             parsers.get(feed.pk))
        for feed in feeds
    ]

    # Legacy ranking kept for the original summary and its tests.
    broken = sorted(
        [row for row in rows if row["errors_since_good"] > 0 or row["days_since_story"] is None
         or (row["days_since_story"] or 0) > 60],
        key=lambda row: (-row["errors_since_good"], -(row["days_since_story"] or 9999)),
    )

    filter_key = (request.GET.get("filter") or "all").strip().lower()
    if filter_key not in ("all", "issues", "attention", "quiet", "ok", "unknown"):
        filter_key = "all"
    query = (request.GET.get("query") or request.GET.get("q") or "").strip().lower()[:120]
    sort_key = (request.GET.get("sort") or "worst").strip().lower()
    if sort_key not in ("worst", "name", "recent", "quietest"):
        sort_key = "worst"

    filtered = rows
    if filter_key == "issues":
        filtered = [row for row in filtered if row["status"] == "error"]
    elif filter_key == "attention":
        filtered = [row for row in filtered if row["status"] in ("error", "quiet")]
    elif filter_key == "quiet":
        filtered = [row for row in filtered if row["status"] == "quiet"]
    elif filter_key in ("ok", "unknown"):
        filtered = [row for row in filtered if row["status"] == filter_key]
    if query:
        filtered = [
            row for row in filtered
            if query in (row["feed_title"] or "").lower()
            or query in (row["feed_address"] or "").lower()
        ]

    if sort_key == "name":
        filtered.sort(key=lambda row: (row["feed_title"] or "").lower())
    elif sort_key == "recent":
        # Newest fetch attempt first; feeds with no attempt are last, not first.
        filtered.sort(key=lambda row: (
            row["last_update"] is None,
            -(datetime.datetime.fromisoformat(row["last_update"]).timestamp()
              if row["last_update"] else 0),
        ))
    elif sort_key == "quietest":
        filtered.sort(key=lambda row: (row["last_story_date"] is None, row["last_story_date"] or ""))
    else:
        filtered.sort(key=lambda row: (
            _STATUS_RANK.get(row["status"], 9),
            -row["errors_since_good"],
            -(row["days_since_story"] if row["days_since_story"] is not None else 9999),
            (row["feed_title"] or "").lower(),
        ))

    try:
        page_size = int(request.GET.get("per_page") or PAGE_SIZE)
    except (TypeError, ValueError):
        page_size = PAGE_SIZE
    page_size = max(1, min(page_size, MAX_PAGE_SIZE))
    try:
        page = max(1, int(request.GET.get("page") or 1))
    except (TypeError, ValueError):
        page = 1
    page_count = max(1, (len(filtered) + page_size - 1) // page_size)
    page = min(page, page_count)
    start = (page - 1) * page_size

    counts = {key: 0 for key in ("error", "quiet", "unknown", "ok")}
    for row in rows:
        counts[row["status"]] = counts.get(row["status"], 0) + 1

    return dict(
        code=1,
        total=len(rows),
        filtered_total=len(filtered),
        page=page,
        per_page=page_size,
        page_count=page_count,
        rows=filtered[start:start + page_size],
        broken=broken[:50],
        error_count=sum(1 for row in rows if row["errors_since_good"] > 0),
        stale_count=sum(1 for row in rows if row["stale"]),
        issue_count=counts["error"],
        quiet_count=counts["quiet"],
        unknown_count=counts["unknown"],
        ok_count=counts["ok"],
        summary=dict(
            total=len(rows),
            error=counts["error"],
            quiet=counts["quiet"],
            unknown=counts["unknown"],
            ok=counts["ok"],
            errors_since_good=sum(1 for row in rows if row["errors_since_good"] > 0),
            stale=sum(1 for row in rows if row["stale"]),
            probe_checked=sum(1 for row in rows if row["probe"]),
            probe_stale=sum(1 for row in rows if row["probe_stale"]),
            inactive_total=inactive_total,
            subscriptions_total=len(rows) + inactive_total,
        ),
        filters=dict(filter=filter_key, query=query, sort=sort_key),
    )


def _refresh_job_key(user_id, job_id):
    return _REFRESH_JOB_KEY % (user_id, job_id)


def _refresh_payload(request):
    """Accept JSON or the form encoding used by NEWSBLUR.assets.make_request."""
    if request.content_type and "json" in request.content_type:
        try:
            return jsonlib.loads(request.body.decode("utf-8") or "{}")
        except (UnicodeDecodeError, ValueError):
            return None
    if request.POST:
        payload = request.POST.dict()
        # Read the two scalar parameters explicitly so the parameter-contract
        # scanner can see them as well as the form payload.
        payload["job_id"] = request.POST.get("job_id") or ""
        payload["feed_id"] = request.POST.get("feed_id") or ""
        return payload
    try:
        return jsonlib.loads(request.body.decode("utf-8") or "{}")
    except (UnicodeDecodeError, ValueError):
        return None


@ajax_login_required
@json.json_view
def feed_health_refresh(request):
    """Queue one bounded fetch for the caller's own active subscription.

    The worker performs the actual fetch through Feed.update(), so the web
    request never blocks and one feed cannot be refreshed twice concurrently.
    The caller polls the job id; the result is a stable state, not a promise
    that the next scheduled fetch will succeed.
    """
    if request.method != "POST":
        return dict(code=-1, message=gettext("feed health refresh takes a POST"))
    payload = _refresh_payload(request)
    if not isinstance(payload, dict):
        return dict(code=-1, message=gettext("malformed request body"))

    job_id = str(payload.get("job_id") or "").strip()
    if job_id:
        try:
            job = cache.get(_refresh_job_key(request.user.pk, job_id))
        except Exception:
            return dict(code=-1, error_code="cache_unavailable",
                        message=gettext("Refresh status is temporarily unavailable."))
        if not isinstance(job, dict):
            return dict(code=-1, error_code="job_expired", message=gettext("That refresh job expired."))
        return dict(code=1, job=job, job_id=job_id, state=job.get("state"), feed_id=job.get("feed_id"))

    try:
        feed_id = int(payload.get("feed_id"))
    except (TypeError, ValueError):
        return dict(code=-1, message=gettext("feed_id is required"))
    if not UserSubscription.objects.filter(user=request.user, feed_id=feed_id, active=True).exists():
        return dict(code=-1, message=gettext("Feed not found."))

    feed = Feed.get_for_route(feed_id)
    if feed is None:
        return dict(code=-1, message=gettext("Feed not found."))
    route = feed.route_status()
    if route.get("mode") == "unavailable":
        return dict(code=-1, error_code="route_unavailable", message=gettext("This feed's network route is unavailable."))

    try:
        running = cache.get(_REFRESH_RUNNING_KEY % feed.pk)
    except Exception:
        return dict(code=-1, error_code="cache_unavailable",
                    message=gettext("Refresh is temporarily unavailable."))
    if isinstance(running, dict) and running.get("state") in ("queued", "running"):
        try:
            running_job = cache.get(_refresh_job_key(running.get("user_id"), running.get("job_id")))
        except Exception:
            running_job = None
        if isinstance(running_job, dict) and running_job.get("state") in ("queued", "running"):
            if running.get("user_id") != request.user.pk:
                return dict(code=-1, error_code="refresh_in_progress",
                            message=gettext("Another refresh for this feed is already running. Try again shortly."))
            return dict(code=1, job=running_job, job_id=running_job.get("job_id"),
                        state=running_job.get("state"), feed_id=feed.pk, deduplicated=True)

    try:
        if not cache.add(_REFRESH_RATE_KEY % feed.pk, 1, timeout=REFRESH_RATE_SECONDS):
            return dict(code=-1, error_code="rate_limited",
                        message=gettext("Please wait a few seconds before refreshing this feed again."))
    except Exception:
        return dict(code=-1, error_code="cache_unavailable", message=gettext("Refresh is temporarily unavailable."))

    job_id = secrets.token_urlsafe(12)
    job = {
        "job_id": job_id,
        "feed_id": feed.pk,
        "state": "queued",
        "queued_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    }
    try:
        cache.set(_refresh_job_key(request.user.pk, job_id), job, REFRESH_JOB_TTL)
        cache.set(_REFRESH_RUNNING_KEY % feed.pk,
                  {"user_id": request.user.pk, "job_id": job_id, "state": "queued"}, REFRESH_JOB_TTL)
    except Exception:
        return dict(code=-1, error_code="cache_unavailable",
                    message=gettext("Refresh is temporarily unavailable."))
    try:
        RefreshFeedHealth.apply_async(args=(feed.pk, request.user.pk, job_id), queue="update_feeds")
    except Exception:
        job.update(state="failed", error_code="queue_unavailable")
        try:
            cache.set(_refresh_job_key(request.user.pk, job_id), job, REFRESH_JOB_TTL)
            cache.delete(_REFRESH_RATE_KEY % feed.pk)
            cache.delete(_REFRESH_RUNNING_KEY % feed.pk)
        except Exception:
            pass
        return dict(code=-1, error_code="queue_unavailable", message=gettext("Refresh could not be queued."),
                    job_id=job_id, state="failed", feed_id=feed.pk)
    return dict(code=1, job=job, job_id=job_id, state="queued", feed_id=feed.pk)
