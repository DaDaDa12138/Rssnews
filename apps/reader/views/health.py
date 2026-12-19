"""Feed health: which subscriptions stopped delivering, and why.

A reader accumulates feeds that answer 200 with an empty body, feeds that time
out, feeds routed through a disabled proxy, and feeds that simply went quiet.
This endpoint ranks the worst offenders and explains each one. It never reports
a feed as healthy when nothing has been observed about it yet.
"""

from datetime import timedelta

from django.core.cache import cache

from ._base import *  # noqa: F401,F403

from apps.reader.models import UserSubscription
from apps.rss_feeds import feed_diagnostics
from apps.rss_feeds.models import Feed, MStory

PAGE_SIZE = 50
MAX_PAGE_SIZE = 100

_STATUS_RANK = {"error": 0, "quiet": 1, "unknown": 2, "ok": 3}


def _iso(value):
    if not value:
        return None
    return value.isoformat()


def _probe_rows(feed_ids):
    """Read cached staff-probe results in one bulk call when the cache supports it."""
    if not feed_ids:
        return {}
    keys = {feed_diagnostics.probe_cache_key(feed_id): feed_id for feed_id in feed_ids}
    try:
        values = cache.get_many(list(keys))
    except Exception:
        values = {}
    return {
        keys[key]: value for key, value in values.items()
        if key in keys and isinstance(value, dict)
    }


def _latest_stories(feed_ids):
    """One row per feed for the newest story: hash for a link, date for freshness."""
    if not feed_ids:
        return {}
    try:
        rows = (
            MStory.objects.filter(story_feed_id__in=feed_ids)
            .exclude(story_hash__isnull=True).exclude(story_hash="")
            .order_by("story_feed_id", "-story_date")
            .distinct("story_feed_id")
            .values_list("story_feed_id", "story_hash", "story_date")
        )
        return {feed_id: (story_hash, story_date) for feed_id, story_hash, story_date in rows}
    except Exception:
        return {}


def _latest_story_hashes(feed_ids):
    return {feed_id: value[0] for feed_id, value in _latest_stories(feed_ids).items()}


def _row(feed, probe, now, stale_after, quiet_after, latest_hash=None, latest_date=None):
    # Feed.last_story_date is maintained by historical fetchers and can lag behind
    # archived stories (for example after an import). Prefer the real newest story
    # when a feed has never recorded its date, so a populated feed is not called
    # "no story on record".
    last_story = feed.last_story_date or latest_date
    last_update = feed.last_update
    days_since_story = (now - last_story).days if last_story else None
    days_since_update = (now - last_update).days if last_update else None
    route = feed.route_status()
    route_unavailable = route.get("mode") == "unavailable"

    probe_state = probe.get("state") if probe else None
    probe_reachable = probe.get("reachable") if probe else None
    probe_bad = bool(probe) and (
        probe_reachable is False
        or probe_state in (
            feed_diagnostics._STATE_INVALID,
            feed_diagnostics._STATE_INCOMPLETE,
        )
    )
    probe_failed = bool(probe) and probe_reachable is False
    observed = bool(
        feed.fetched_once
        or last_update
        or last_story
        or (feed.errors_since_good or 0) > 0
        or feed.has_feed_exception
        or probe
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
    elif probe_bad:
        reasons.append("probe_incomplete" if probe_state == "incomplete" else "probe_invalid")
    elif probe_state == feed_diagnostics._STATE_VALID_EMPTY:
        reasons.append("probe_valid_empty")
    if route.get("mode") == "proxy":
        reasons.append("via_proxy")

    if (feed.errors_since_good or 0) > 0 or feed.has_feed_exception or route_unavailable or probe_bad:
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

    return {
        "feed_id": feed.pk,
        "feed_title": feed.feed_title,
        # Private query strings and credentials never leave the server.
        "feed_address": feed_diagnostics.mask_feed_address(feed.feed_address),
        "errors_since_good": feed.errors_since_good or 0,
        "has_feed_exception": bool(feed.has_feed_exception),
        "fetched_once": bool(feed.fetched_once),
        "known_good": bool(feed.known_good),
        "last_update": _iso(last_update),
        "last_story_date": _iso(last_story),
        "days_since_story": days_since_story,
        "days_since_update": days_since_update,
        "stories_per_month": feed.average_stories_per_month or 0,
        "stale": bool(last_story and last_story < quiet_after),
        "status": status,
        "reasons": reasons,
        "route": {
            "mode": route.get("mode"),
            "profile_name": route.get("profile_name"),
            "available": bool(route.get("available", route.get("mode") != "unavailable")),
            "reason": route.get("reason"),
        },
        "probe": probe,
        "latest_story_hash": latest_hash or "",
    }


@ajax_login_required
@json.json_view
def feed_health(request):
    if request.method != "GET":
        return dict(code=-1, message="feed health takes a GET")

    user = request.user
    now = datetime.datetime.utcnow()
    quiet_after = now - timedelta(days=30)
    stale_after = now - timedelta(days=60)

    feed_ids = list(
        UserSubscription.objects.filter(user=user, active=True).values_list("feed_id", flat=True)
    )
    feeds = Feed.objects.filter(pk__in=feed_ids).select_related("route_profile").only(
        "id", "feed_title", "feed_address", "last_update", "last_story_date",
        "errors_since_good", "min_to_decay", "average_stories_per_month",
        "fetched_once", "known_good", "has_feed_exception", "route_profile",
    )
    probes = _probe_rows(feed_ids)
    latest = _latest_stories(feed_ids)
    rows = [
        _row(feed, probes.get(feed.pk), now, stale_after, quiet_after,
             latest.get(feed.pk, (None, None))[0], latest.get(feed.pk, (None, None))[1])
        for feed in feeds
    ]

    # Legacy ranking kept for the original summary and its tests.
    broken = sorted(
        [row for row in rows if row["errors_since_good"] > 0 or row["days_since_story"] is None
         or (row["days_since_story"] or 0) > 60],
        key=lambda row: (-row["errors_since_good"], -(row["days_since_story"] or 9999)),
    )

    filter_key = (request.GET.get("filter") or "all").strip().lower()
    if filter_key not in ("all", "issues", "quiet", "ok", "unknown"):
        filter_key = "all"
    query = (request.GET.get("query") or request.GET.get("q") or "").strip().lower()[:120]
    sort_key = (request.GET.get("sort") or "worst").strip().lower()
    if sort_key not in ("worst", "name", "recent", "quietest"):
        sort_key = "worst"

    filtered = rows
    if filter_key == "issues":
        filtered = [row for row in filtered if row["status"] == "error"]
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
        filtered.sort(key=lambda row: (row["last_update"] is None, (row["last_update"] or "")))
        filtered.reverse()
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
        ),
        filters=dict(filter=filter_key, query=query, sort=sort_key),
    )
