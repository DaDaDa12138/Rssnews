"""Durable, route-bound refresh outcomes for the reader health workspace.

The state is deliberately small and aggregate: no feed body, URL, credential,
parser payload, or article text is stored.  Every record is bound to the exact
feed address hash and route revision, so a route/address change invalidates an
old outcome instead of making it look current.
"""

import datetime

from django.core.cache import cache
from django.utils import timezone

from utils.feed_fetcher import FEED_ERRHTTP, FEED_ERREXC, FEED_ERRPARSE, FEED_OK, FEED_SAME

STATE_TTL_SECONDS = 14 * 24 * 60 * 60
STATE_KEY = "feed_health_state:%s"
VALID_SOURCES = ("scheduled", "forced", "probe", "replay", "unknown")
FAILURE_OUTCOMES = ("request_failed", "parse_failed", "ingest_failed", "partial", "lease_lost")
SUCCESS_OUTCOMES = ("new_articles", "updated_articles", "no_new_articles", "not_modified")


def state_key(feed_id):
    return STATE_KEY % int(feed_id)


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
    """Return the stored state only when it belongs to this address+route."""
    try:
        value = cache.get(state_key(feed.pk))
    except Exception:
        return None
    if not isinstance(value, dict):
        return None
    if value.get("binding") != _binding(feed, route):
        return None
    return value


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
):
    """Persist the terminal result of one real fetch attempt.

    Callers are the feed worker (scheduled/forced fetches) and the replay
    harness; the staff probe has its own cache and must never call this.
    """
    if feed is None or getattr(feed, "pk", None) is None:
        return None
    source = source if source in VALID_SOURCES else "unknown"
    route = feed.route_status()
    binding = _binding(feed, route)
    at = _iso(checked_at)
    ret_values = ret_values if isinstance(ret_values, dict) else {}
    new = max(0, int(ret_values.get("new") or 0))
    updated = max(0, int(ret_values.get("updated") or 0))
    same = max(0, int(ret_values.get("same") or 0))
    errors = max(0, int(ret_values.get("error") or 0))
    http_status = int(http_status) if isinstance(http_status, (int, float)) else None
    lease_lost = bool(lease_lost or ret_values.get("lease_lost"))

    if http_status == 304 or ret_feed == FEED_SAME and http_status == 304:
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
        if new:
            outcome = "new_articles"
        elif updated:
            outcome = "updated_articles"
        else:
            outcome = "no_new_articles"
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

    try:
        old = cache.get(state_key(feed.pk))
    except Exception:
        old = None
    if not isinstance(old, dict) or old.get("binding") != binding:
        old = {}
    # A late worker from an older attempt must not replace a newer outcome.
    old_at = old.get("last_attempt_at")
    if old_at:
        try:
            if datetime.datetime.fromisoformat(old_at) > datetime.datetime.fromisoformat(at):
                return old
        except Exception:
            pass

    state = dict(old)
    state.update({
        "binding": binding,
        "last_attempt_at": at,
        "last_attempt_source": source,
        "last_attempt_id": str(attempt_id or "")[:24],
        "last_http_status": http_status,
        "last_checked_ok": at if checked_ok else old.get("last_checked_ok"),
        "last_content_ingest_success": at if ingest_ok else old.get("last_content_ingest_success"),
        "last_new_article_at": at if new else old.get("last_new_article_at"),
        "last_new_article_count": new if new else int(old.get("last_new_article_count") or 0),
        "latest_outcome": outcome,
        "latest_stage": stage,
        "latest_reason": str(error or "")[:120],
        "latest_new": new,
        "latest_updated": updated,
        "latest_same": same,
        "latest_error": errors,
        "latest_lease_lost": lease_lost,
    })
    try:
        cache.set(state_key(feed.pk), state, timeout=STATE_TTL_SECONDS)
    except Exception:
        pass
    return state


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
