"""Digests over many feeds: the AI summary page in the rail.

The page picks a set of subscriptions and a time window, and this module answers
three questions: which feeds exist (with per-window counts), what the model makes of
them, and what was generated before. Single-story summaries live in views/ai.py; the
prompt and cache helpers live in apps.reader.ai_summary.
"""

import functools
import hashlib
import json as jsonlib
import re
import secrets
import time
import uuid
from contextlib import contextmanager, nullcontext
from datetime import datetime as dt_datetime, timedelta, timezone as dt_timezone
# _base does a wildcard import that brings a module named `logging` into scope, so the
# logger has to be built from an explicitly imported symbol.
from logging import getLogger

from django.conf import settings as django_settings
from django.contrib.auth import get_user_model
from django.db import connection, transaction
from django.http import HttpResponseNotAllowed, StreamingHttpResponse
from django.utils import timezone
from django.utils.translation import gettext as _

from ._base import *  # noqa: F401,F403

from apps.reader import ai_budget, ai_content, ai_inputs, ai_language, ai_summary, digest_stream
from apps.reader.models import AIDigest, UserSubscription, UserSubscriptionFolders

logger = getLogger(__name__)

MAX_FEEDS = 40
MAX_WINDOW_HOURS = 24 * 90
# The time window is the only filter a reader picks, so a digest reads every story
# in it. These numbers are safety valves against a pathological window, not budgets.
HARD_MAX_STORIES = 4000
HARD_MAX_PER_FEED = 1000
SCAN_PER_FEED = 1000
# Below this many stories the answer is built inside the request; above it the work
# moves to celery and the page polls, because a big window can mean thousands of
# stories and hundreds of model calls.
SYNC_STORY_LIMIT = 60
SECTION_STORY_LIMIT = 400


def _now():
    return timezone.localtime() if django_settings.USE_TZ else timezone.now()


PREVIEW_VERSION = 1
PREVIEW_TTL = getattr(django_settings, "AI_DIGEST_PREVIEW_SECONDS", 900)


def _preview_cache_key(token):
    return "ai-digest-preview:%s" % token


def _story_hashes(groups):
    return sorted(
        story.story_hash
        for group in groups
        for story in group.get("stories", [])
        if getattr(story, "story_hash", None)
    )


def _snapshot_summary(snapshot):
    """A bounded, safe-to-send view of a stored preview snapshot."""
    return {
        "preview_token": snapshot["token"],
        "preview_version": snapshot["version"],
        "preview_created_at": snapshot["created_at"],
        "preview_expires_at": snapshot["expires_at"],
        "preview_cutoff": snapshot["cutoff"],
        "preview_since": snapshot.get("since", snapshot["cutoff"]),
        "preview_manifest_key": snapshot["manifest_key"],
    }


def _load_preview_snapshot(request, payload):
    """Load the owner's unexpired preview snapshot, or return the safe error."""
    from django.core.cache import cache

    token = payload.get("preview_token")
    if not token:
        return None, dict(
            code=-1,
            error_code="preview_required",
            preview_required=True,
            message=_("Preview this selection before generating."),
        )
    snapshot = cache.get(_preview_cache_key(token))
    if not snapshot or snapshot.get("user_id") != request.user.pk:
        return None, dict(
            code=-1,
            error_code="preview_expired",
            preview_changed=True,
            message=_("That preview expired. Preview the selection again."),
        )
    try:
        expires = dt_datetime.fromisoformat(snapshot["expires_at"])
        current = timezone.now()
        if timezone.is_naive(expires) != timezone.is_naive(current):
            if timezone.is_naive(current):
                expires = expires.replace(tzinfo=None)
            else:
                expires = expires.replace(tzinfo=dt_timezone.utc)
    except (KeyError, TypeError, ValueError):
        expires = None
    if not expires or timezone.now() >= expires:
        return None, dict(
            code=-1,
            error_code="preview_expired",
            preview_changed=True,
            message=_("That preview expired. Preview the selection again."),
        )
    return snapshot, None


def _validate_preview_token(request, payload, ctx, manifest_key):
    """Refuse to silently generate from a different selection than the preview."""
    snapshot, error = _load_preview_snapshot(request, payload)
    if error:
        return error
    picked = _story_hashes(ctx.get("raw_groups") or [])
    readable = _story_hashes(ctx["groups"])
    changed = (
        snapshot.get("manifest_key") != manifest_key
        or snapshot.get("picked") != picked
        or snapshot.get("readable") != readable
    )
    if changed:
        old_picked = set(snapshot.get("picked") or [])
        old_readable = set(snapshot.get("readable") or [])
        delta = {
            "added_picked": len(set(picked) - old_picked),
            "removed_picked": len(old_picked - set(picked)),
            "added_readable": len(set(readable) - old_readable),
            "removed_readable": len(old_readable - set(readable)),
        }
        return dict(
            code=-1,
            error_code="preview_changed",
            preview_changed=True,
            delta=delta,
            message=_("Stories changed since that preview. Preview the selection again."),
        )
    return None

def _ai_worker_enabled():
    """Whether this deployment actually runs a consumer for the ``ai`` queue."""
    from apps.reader import ai_worker

    return ai_worker.status()["accepting"]


def _ai_worker_disabled_response(digest=None):
    from apps.reader import ai_worker

    state = ai_worker.status()
    message = state.get("message") or _(
        "AI background jobs are unavailable on this server; use a window of at "
        "most %(limit)s stories."
    ) % {"limit": SYNC_STORY_LIMIT}
    if digest is not None:
        # Only a still-pending row can be failed here. A running task may have
        # already started (or another request may have retried it); clobbering
        # that row would make the task center lie about its state.
        AIDigest.objects.filter(pk=digest.pk, status="pending").update(
            status="error", error=message[:250]
        )
    payload = dict(
        code=-1,
        message=message,
        status="error",
        worker_disabled=True,
        worker_state=state["state"],
    )
    if digest is not None:
        payload["digest_id"] = digest.pk
    return payload


def _window_hours(payload):
    hours = payload.get("window_hours")
    try:
        hours = int(hours)
    except (TypeError, ValueError):
        hours = 24
    return max(1, min(hours, MAX_WINDOW_HOURS))


def _window(payload, until=None):
    """Return (since, until, hours, label). Presets win over explicit dates."""
    hours = _window_hours(payload)
    if until is None:
        raw_until = payload.get("until")
        if isinstance(raw_until, str) and raw_until:
            try:
                parsed = dt_datetime.fromisoformat(raw_until)
                current = _now()
                if timezone.is_naive(parsed) != timezone.is_naive(current):
                    if timezone.is_naive(parsed):
                        parsed = parsed.replace(tzinfo=current.tzinfo)
                    else:
                        parsed = parsed.replace(tzinfo=None)
                until = parsed
            except (TypeError, ValueError):
                until = None
    until = until or _now()
    since = until - timedelta(hours=hours)
    label = _window_label(hours)
    return since, until, hours, label


def _window_from_snapshot(snapshot, payload):
    """Use the exact window the user previewed, not the clock at click time."""
    until = _now()
    try:
        parsed = dt_datetime.fromisoformat(snapshot.get("cutoff") or "")
        if timezone.is_naive(parsed) != timezone.is_naive(until):
            if timezone.is_naive(parsed):
                parsed = parsed.replace(tzinfo=until.tzinfo)
            else:
                parsed = parsed.replace(tzinfo=None)
        until = parsed
    except (TypeError, ValueError):
        pass
    try:
        hours = int(snapshot.get("hours"))
    except (TypeError, ValueError):
        hours = _window_hours(payload)
    hours = max(1, min(hours, MAX_WINDOW_HOURS))
    return until - timedelta(hours=hours), until, hours, _window_label(hours)


def _window_label(hours):
    if hours % 24 == 0:
        days = hours // 24
        return _("the last %(days)s days") % {"days": days} if days > 1 else _("the last 24 hours")
    return _("the last %(hours)s hours") % {"hours": hours}


class ScopeError(ValueError):
    """A digest request with an explicit but invalid article scope."""


def _options(payload, n_feeds=1, strict=False):
    """0 means "no cap": every story of every selected source in the window."""
    options = payload.get("options") if isinstance(payload.get("options"), dict) else {}
    try:
        per_feed = max(0, min(int(options.get("per_feed") or 0), HARD_MAX_PER_FEED))
    except (TypeError, ValueError):
        per_feed = 0
    try:
        max_stories = max(0, min(int(options.get("max_stories") or 0), HARD_MAX_STORIES))
    except (TypeError, ValueError):
        max_stories = 0
    depth = options.get("depth") or options.get("length") or "standard"
    if depth == "brief":
        depth = "standard"
    if depth not in ("fast", "standard", "detailed"):
        depth = "standard"
    length = options.get("length") if options.get("length") in ("brief", "detailed") else (
        "detailed" if depth == "detailed" else "brief"
    )
    source_languages = ai_language.normalize_languages(
        options.get("source_languages") or options.get("source_language")
    )
    digest_mode = options.get("digest_mode") or payload.get("digest_mode") or ""
    if digest_mode not in (ai_summary.DIGEST_MODE_FULL, ai_summary.DIGEST_MODE_FAST):
        digest_mode = ai_summary.DIGEST_MODE_FAST if depth == "fast" else ai_summary.DIGEST_MODE_FULL
    has_scope_option = "scope" in options
    has_scope_root = "scope" in payload
    if has_scope_option and has_scope_root and options.get("scope") != payload.get("scope"):
        if strict:
            raise ScopeError("scope conflicts between options and the request")
    if has_scope_option:
        scope = options.get("scope")
    elif has_scope_root:
        scope = payload.get("scope")
    else:
        scope = "all"
    if not isinstance(scope, str) or scope not in ("all", "selected"):
        if strict:
            raise ScopeError("scope must be all or selected")
        scope = "all"

    has_selected_option = "selected_story_hashes" in options
    has_selected_root = "selected_story_hashes" in payload
    if has_selected_option and has_selected_root and options.get("selected_story_hashes") != payload.get("selected_story_hashes"):
        if strict:
            raise ScopeError("selected_story_hashes conflicts between options and the request")
    raw_selected = options.get("selected_story_hashes") if has_selected_option else payload.get("selected_story_hashes")
    if raw_selected is None:
        raw_selected = []
    if not isinstance(raw_selected, list):
        if strict:
            raise ScopeError("selected_story_hashes must be a list")
        raw_selected = []
    selected_story_hashes = []
    for value in raw_selected:
        if not isinstance(value, str) or not value.strip():
            if strict:
                raise ScopeError("selected_story_hashes must contain non-empty strings")
            continue
        value = value.strip()
        if value not in selected_story_hashes:
            selected_story_hashes.append(value)
    if len(selected_story_hashes) > 500:
        if strict:
            raise ScopeError("select no more than 500 articles")
        selected_story_hashes = selected_story_hashes[:500]
    selected_story_hashes = sorted(selected_story_hashes)
    if scope == "selected" and not selected_story_hashes and strict:
        raise ScopeError("select at least one article for this digest")
    if scope == "all" and selected_story_hashes and strict:
        raise ScopeError("selected_story_hashes is only valid with scope=selected")
    return {
        "per_feed": per_feed,
        "max_stories": max_stories,
        "length": length,
        "depth": depth,
        "digest_mode": digest_mode,
        "unread_only": bool(options.get("unread_only", False)),
        "language": options.get("language") if isinstance(options.get("language"), str) else "",
        "source_languages": source_languages,
        "source_language": source_languages[0] if len(source_languages) == 1 else "all",
        "scope": scope,
        "selected_story_hashes": selected_story_hashes if scope == "selected" else [],
    }


def output_language_options(request, payload):
    """Resolve one explicit language override, or follow the request UI locale."""
    options = payload.get("options") if isinstance(payload.get("options"), dict) else {}
    explicit = payload.get("language") or options.get("language")
    return {
        "output_language": ai_language.resolve(request, explicit=explicit),
        "language_policy": ai_language.policy(explicit),
    }


def _feed_ids_for_user(user):
    return list(
        UserSubscription.objects.filter(user_id=user.pk, active=True).values_list("feed_id", flat=True)
    )


def _folder_tree(user, feed_ids, counts, totals=None):
    """Nested folders -> feeds, with the pick count and the window total on every feed."""
    totals = totals or {}
    try:
        usf = UserSubscriptionFolders.objects.get(user=user)
        raw = jsonlib.loads(usf.folders or "[]")
    except (UserSubscriptionFolders.DoesNotExist, ValueError):
        raw = []

    from apps.rss_feeds.models import Feed

    titles = dict(Feed.objects.filter(pk__in=feed_ids).values_list("pk", "feed_title"))
    allowed = set(feed_ids)
    seen = set()

    def feed_node(feed_id):
        seen.add(feed_id)
        return {
            "id": feed_id,
            "title": titles.get(feed_id) or str(feed_id),
            "count": counts.get(feed_id, 0),
            "total": totals.get(feed_id, 0),
        }

    def walk(items):
        folders, feeds = [], []
        for item in items:
            if isinstance(item, int):
                # The folder JSON keeps ids in the order the reader shows them; a
                # feed can only live in one place, so the first sighting wins.
                if item in allowed and item not in seen:
                    feeds.append(feed_node(item))
            elif isinstance(item, dict):
                for title, children in item.items():
                    child_folders, child_feeds = walk(children or [])
                    folders.append({"title": title, "folders": child_folders, "feeds": child_feeds})
        return folders, feeds

    folders, feeds = walk(raw)
    loose = [feed_node(feed_id) for feed_id in feed_ids if feed_id not in seen]
    return folders, feeds, loose


def _counts_in_window(feed_ids, since, until=None):
    """Exact two-bound raw window counts per authorized feed."""
    if not feed_ids:
        return {}
    from django.db.models import Count

    queryset = MStory.objects.filter(story_feed_id__in=list(feed_ids), story_date__gte=since)
    if until is not None:
        queryset = queryset.filter(story_date__lte=until)
    rows = (
        queryset.values("story_feed_id").annotate(n=Count("pk"))
    )
    return {row["story_feed_id"]: row["n"] for row in rows}


def _read_keys(user_id):
    import redis

    reader = redis.Redis(connection_pool=django_settings.REDIS_STORY_HASH_POOL)
    return reader, "RS:%s" % user_id


def _read_flags(reader, read_key, stories):
    """One round trip when the client supports pipelines, one call per story otherwise."""
    hashes = [story.story_hash for story in stories]
    pipeline = getattr(reader, "pipeline", None)
    if pipeline:
        pipe = pipeline()
        for story_hash in hashes:
            pipe.sismember(read_key, story_hash)
        return [bool(flag) for flag in pipe.execute()]
    return [reader.sismember(read_key, story_hash) for story_hash in hashes]


def _pick_stories(user_id, feed_ids, since, until, per_feed=0, unread_only=False, max_stories=0,
                  source_language=None, source_languages=None, stats=None):
    """Every story a feed published in the window, which is what the digest reads.

    This is the single source of truth for both the picker counts and the prompt, so
    the number shown next to a source is the number of stories that get summarised.
    """
    reader = None
    if unread_only:
        reader, read_key = _read_keys(user_id)

    picks = {}
    taken = 0
    for feed_id in feed_ids:
        query = MStory.objects.filter(
            story_feed_id=feed_id, story_date__gte=since, story_date__lte=until
        ).order_by("-story_date")
        # The window is the filter; per_feed only exists as a safety valve now.
        limit = per_feed or SCAN_PER_FEED
        if max_stories:
            limit = min(limit, max(1, max_stories - taken))
        rows = list(query[:limit])
        if stats is not None:
            stats["scanned"] = stats.get("scanned", 0) + len(rows)
            if len(rows) >= limit:
                stats["scan_truncated"] = True
        wanted = ai_language.normalize_languages(source_languages or source_language)
        if wanted:
            before = len(rows)
            rows = [story for story in rows if ai_language.matches_source_languages(story, wanted)]
            if stats is not None:
                stats["language_excluded"] = stats.get("language_excluded", 0) + before - len(rows)
        if reader is not None:
            read_flags = _read_flags(reader, read_key, rows)
            before = len(rows)
            rows = [story for story, is_read in zip(rows, read_flags) if not is_read]
            if stats is not None:
                stats["unread_excluded"] = stats.get("unread_excluded", 0) + before - len(rows)
        picks[feed_id] = rows
        taken += len(rows)
        if max_stories and taken >= max_stories:
            break
    return picks


@ajax_login_required
@json.json_view
def ai_digest_feeds(request):
    """The subscription tree plus how much each feed published in the window."""
    feed_ids = _feed_ids_for_user(request.user)
    if not feed_ids:
        return dict(code=1, folders=[], feeds=[], loose=[], total=0, hours=24)

    try:
        hours = int(request.GET.get("hours", 24))
    except (TypeError, ValueError):
        hours = 24
    hours = max(1, min(hours, MAX_WINDOW_HOURS))

    try:
        per_feed = max(0, min(int(request.GET.get("per_feed") or 0), HARD_MAX_PER_FEED))
    except (TypeError, ValueError):
        per_feed = 0
    unread_only = request.GET.get("unread_only", "0") == "1"

    until = _now()
    since = until - timedelta(hours=hours)

    totals = _counts_in_window(feed_ids, since)
    picks = _pick_stories(request.user.pk, feed_ids, since, until, per_feed, unread_only)
    counts = {feed_id: len(picks.get(feed_id) or []) for feed_id in feed_ids}
    folders, feeds, loose = _folder_tree(request.user, feed_ids, counts, totals)
    return dict(
        code=1,
        folders=folders,
        feeds=feeds,
        loose=loose,
        total=len(feed_ids),
        hours=hours,
        per_feed=per_feed,
        unread_only=unread_only,
        stories=sum(counts.values()),
        window_stories=sum(totals.values()),
    )


FAST_MAX_STORIES = 24
FAST_MAX_CHARS = 9000


def _fast_groups(groups):
    """Pick a bounded, source-balanced core for the fast overview.

    The selection is deliberately transparent: one newest story from each source,
    then the next one, until the story or character budget is reached. It never
    claims to have read the whole window.
    """
    candidate_total = sum(len(group.get("stories") or []) for group in groups)
    queues = [list(group.get("stories") or []) for group in groups]
    selected = [[] for _ in groups]
    used_chars = 0
    used_stories = 0
    exhausted = False
    while not exhausted:
        progressed = False
        for index, queue in enumerate(queues):
            if not queue:
                continue
            progressed = True
            story = queue.pop(0)
            cost = len(ai_summary._digest_item_line(story, snippet_chars=200))
            if used_stories >= FAST_MAX_STORIES or (used_stories and used_chars + cost > FAST_MAX_CHARS):
                exhausted = True
                break
            selected[index].append(story)
            used_chars += cost
            used_stories += 1
            if used_stories >= FAST_MAX_STORIES or used_chars >= FAST_MAX_CHARS:
                exhausted = True
                break
        if not progressed:
            break
    result = []
    for group, stories in zip(groups, selected):
        if stories:
            result.append({**group, "stories": stories})
    return result, {
        "mode": "fast",
        "strategy": "source_balanced_newest",
        "candidate_stories": candidate_total,
        "selected_stories": used_stories,
        "selected_chars": used_chars,
        "max_stories": FAST_MAX_STORIES,
        "max_chars": FAST_MAX_CHARS,
    }


def collect_groups(user_id, feed_ids, since, until, options, stats=None):
    """Everything the digest will read, grouped per source."""
    from apps.rss_feeds.models import Feed

    buckets = _pick_stories(
        user_id,
        feed_ids,
        since,
        until,
        options.get("per_feed") or 0,
        options.get("unread_only", False),
        options.get("max_stories") or 0,
        options.get("source_languages") or options.get("source_language"),
        stats=stats,
    )
    titles = dict(Feed.objects.filter(pk__in=list(buckets.keys())).values_list("pk", "feed_title"))
    groups = []
    for feed_id in feed_ids:
        stories = buckets.get(feed_id) or []
        if not stories:
            continue
        groups.append({"feed_id": feed_id, "title": titles.get(feed_id) or str(feed_id), "stories": stories})
    return groups


def _prepare_digest(request, payload, preview=False):
    """Validate a digest request and collect what it will read.

    Returns (error, ctx): exactly one of them is None. Both the JSON view and the
    streaming view go through here, so they cannot drift apart.
    """
    if not preview and not ai_summary.is_configured():
        return dict(code=-1, message=_("AI summaries are not configured")), None

    if not isinstance(payload, dict):
        return dict(code=-1, message="malformed request body"), None

    if payload.get("repair_parent_id") not in (None, ""):
        return _prepare_repair_context(request, payload, preview=preview)

    requested = payload.get("feed_ids")
    if not isinstance(requested, list):
        return dict(code=-1, message="feed_ids is required"), None
    owned = set(_feed_ids_for_user(request.user))
    feed_ids = [feed_id for feed_id in requested if isinstance(feed_id, int) and feed_id in owned]
    feed_ids = list(dict.fromkeys(feed_ids))
    if not feed_ids:
        return dict(code=-1, message="pick at least one feed"), None
    if len(feed_ids) > MAX_FEEDS:
        return dict(code=-1, message="too many feeds; pick %(max)s or fewer" % {"max": MAX_FEEDS}), None

    snapshot = None
    if not preview and payload.get("preview_token"):
        snapshot, error = _load_preview_snapshot(request, payload)
        if error:
            return error, None
        # The preview token is authoritative for an older client that did not
        # echo the scope it previewed. Explicit values still win, so a client
        # that changes the scope cannot silently reuse the token.
        if isinstance(snapshot.get("options"), dict):
            options_payload = payload.get("options") if isinstance(payload.get("options"), dict) else None
            if options_payload is None:
                options_payload = {}
                payload["options"] = options_payload
            for key in ("scope", "selected_story_hashes"):
                if key not in options_payload and key not in payload and key in snapshot["options"]:
                    options_payload[key] = snapshot["options"][key]
    try:
        options = _options(payload, len(feed_ids), strict=True)
    except ScopeError as exc:
        return dict(code=-1, error_code="invalid_scope", message=str(exc)), None
    if not preview and snapshot is not None:
        since, until, hours, label = _window_from_snapshot(snapshot, payload)
    else:
        since, until, hours, label = _window(payload)
    explicit_mode = (payload.get("options") or {}).get("digest_mode") or payload.get("digest_mode")
    if explicit_mode == ai_summary.DIGEST_MODE_FULL and options.get("depth") == "fast":
        return dict(code=-1, message="full mode cannot be combined with fast depth"), None
    options["output_language"] = ai_language.resolve(
        request, explicit=options.get("language") or payload.get("language")
    )
    options["language_policy"] = ai_language.policy(options.get("language") or payload.get("language"))
    refresh = bool(payload.get("refresh"))

    key = ai_summary.digest_key(feed_ids, hours, None, None, options)
    user_key = "%s:%s" % (request.user.pk, key)

    scan_stats = {"scanned": 0, "language_excluded": 0, "unread_excluded": 0, "scan_truncated": False}
    raw_groups = collect_groups(request.user.pk, feed_ids, since, until, options, stats=scan_stats)
    all_rows = _coverage_rows(raw_groups)
    selected_requested = set(options.get("selected_story_hashes") or [])
    if options.get("scope") == "selected":
        if not selected_requested:
            return dict(code=-1, error_code="selected_empty",
                        message=gettext("Select at least one article for this digest.")), None
        matched_hashes = {row.get("hash") for row in all_rows}
        if not selected_requested.issubset(matched_hashes):
            return dict(code=-1, error_code="selected_changed",
                        message=gettext("The selected articles changed. Preview again.")), None
        filtered_groups = []
        for group in raw_groups:
            stories = [
                story for story in (group.get("stories") or [])
                if (getattr(story, "story_hash", "") or "") in selected_requested
            ]
            if stories:
                filtered_groups.append({**group, "stories": stories})
        raw_groups = filtered_groups
    groups, content_counts, state = ai_content.classify_selection(raw_groups)
    candidate_readable = sum(len(group.get("stories") or []) for group in groups)
    if options.get("digest_mode") == ai_summary.DIGEST_MODE_FAST:
        groups, fast_limit = _fast_groups(groups)
        options["fast_limit"] = fast_limit
    else:
        fast_limit = None
    selected_hashes = {
        (getattr(story, "story_hash", "") or "")
        for group in groups for story in (group.get("stories") or [])
    }
    for row in all_rows:
        row["selected"] = row["hash"] in selected_hashes
    coverage_rows = all_rows
    if options.get("scope") == "selected":
        coverage_rows = [row for row in all_rows if row["hash"] in selected_requested]
    options["selected_requested"] = len(selected_requested)
    window_counts = _counts_in_window(feed_ids, since, until)
    content_counts = dict(content_counts)
    matched_unique = len(all_rows)
    content_counts.update({
        "selected_feeds": len(feed_ids),
        "raw_window_total": sum(window_counts.values()),
        "window_matched": matched_unique,
        "matched": matched_unique,
        "scanned": scan_stats.get("scanned", 0),
        "language_excluded": scan_stats.get("language_excluded", 0),
        "unread_excluded": scan_stats.get("unread_excluded", 0),
        "scan_truncated": bool(scan_stats.get("scan_truncated")),
        "sent": len(selected_hashes),
        "selected": len(selected_hashes),
        "candidate_readable": candidate_readable,
        "scope": options.get("scope") or "all",
        "selected_requested": len(selected_requested),
        "input_saved_fulltext": sum(1 for row in all_rows if row.get("input_kind") == "original_full"),
        "input_rss": sum(1 for row in all_rows if row.get("input_kind") == "rss_full"),
        "input_truncated": sum(1 for row in all_rows if row.get("input_truncated")),
        "input_unavailable": sum(1 for row in all_rows if row.get("input_kind") == "unavailable"),
    })
    if fast_limit is not None:
        content_counts["fast_limit"] = fast_limit
    options["coverage_input"] = {
        "window_matched": matched_unique,
        "matched": matched_unique,
        "raw_window_total": sum(window_counts.values()),
        "picked": content_counts.get("picked", 0),
        "readable": content_counts.get("readable", 0),
        "candidate_readable": candidate_readable,
        "sampled": len(selected_hashes),
        "selected": len(selected_hashes),
        "scan_truncated": bool(content_counts.get("scan_truncated")),
        "fast_limit": fast_limit or 0,
        "rows": coverage_rows,
        "all_rows": all_rows,
        "scope": options.get("scope") or "all",
        "selected_requested": len(selected_requested),
        "input_saved_fulltext": sum(1 for row in all_rows if row.get("input_kind") == "original_full"),
        "input_rss": sum(1 for row in all_rows if row.get("input_kind") == "rss_full"),
        "input_truncated": sum(1 for row in all_rows if row.get("input_truncated")),
        "input_unavailable": sum(1 for row in all_rows if row.get("input_kind") == "unavailable"),
    }
    if not groups and not all_rows:
        return dict(
            code=-1,
            message=ai_content.availability_message(state, content_counts),
            state=state,
            content=content_counts,
            total=0,
            feed_count=0,
            no_content_count=content_counts["no_content"] + content_counts["insufficient_text"] + content_counts["title_only"],
        ), None
    # Full/fast digests still list matched rows when none of them has readable
    # text. The empty groups path below records them as content_missing instead
    # of turning the whole window into an opaque "nothing to summarise" error.

    # The manifest is part of the cache identity: the same feeds and window with a
    # different article set must not reuse an answer built from the old set.
    manifest = ai_inputs.from_groups(
        "feed", request.user, groups, since, until, filters={"hours": hours, **options}
    )
    key_options = dict(options)
    key_options["input_kind"] = "feed"
    key_options["manifest"] = manifest["story_hashes"]
    key_options["manifest_key"] = ai_inputs.manifest_key(manifest)
    key_options.update(ai_summary.cache_identity())
    key = ai_summary.digest_key(feed_ids, hours, None, None, key_options)
    user_key = "%s:%s" % (request.user.pk, key)

    if not preview:
        error = _validate_preview_token(request, payload, {
            "groups": groups, "raw_groups": raw_groups,
        }, ai_inputs.manifest_key(manifest))
        if error:
            return error, None

        from django.core.cache import cache

        cooldown = getattr(django_settings, "AI_DIGEST_COOLDOWN_SECONDS", 20)
        if cooldown and (refresh or not ai_summary.digest_overview_cached(user_key)):
            cooldown_key = "ai-digest-cooldown:%s" % request.user.pk
            if not cache.add(cooldown_key, 1, cooldown):
                ttl = cache.ttl(cooldown_key) if hasattr(cache, "ttl") else 20
                return dict(
                    code=-1,
                    message="one digest at a time, try again shortly",
                    retry_after=ttl or 20,
                ), None

    return None, {
        "feed_ids": feed_ids,
        "since": since,
        "until": until,
        "hours": hours,
        "label": label,
        "options": options,
        "refresh": refresh,
        "key": user_key,
        "groups": groups,
        "raw_groups": raw_groups,
        "manifest": manifest,
        "no_content": content_counts["no_content"] + content_counts["insufficient_text"] + content_counts["title_only"],
        "content": content_counts,
        "state": state,
        "total": sum(len(group["stories"]) for group in groups),
        "estimate": (snapshot.get("estimate") or {}) if (not preview and snapshot) else {},
    }


def _repair_parent(request, payload):
    """Return (parent, error) for an optional repair request."""
    raw = payload.get("repair_parent_id") if isinstance(payload, dict) else None
    if raw in (None, ""):
        return None, None
    if isinstance(raw, bool):
        return None, dict(code=-1, error_code="invalid_repair_parent", message=_("That digest cannot be repaired."))
    try:
        parent_id = int(raw)
    except (TypeError, ValueError):
        return None, dict(code=-1, error_code="invalid_repair_parent", message=_("That digest cannot be repaired."))
    parent = AIDigest.objects.filter(
        pk=parent_id, user=request.user, input_kind="feed", parent__isnull=True,
    ).first()
    if parent is None:
        return None, dict(code=-1, error_code="repair_parent_missing", message=_("That digest is not available."))
    if parent.status != "done":
        return None, dict(code=-1, error_code="repair_parent_not_done", message=_("Only a finished digest can be repaired."))
    return parent, None


def _repair_candidates(parent):
    """Missing/failed rows from the original digest that can be retried."""
    options = parent.options or {}
    items = options.get("items") or []
    candidates = []
    seen = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        story_hash = str(item.get("hash") or item.get("story_hash") or "")
        if not story_hash or story_hash in seen:
            continue
        if item.get("status") in ("missing", "failed") and not str(item.get("ai_summary") or "").strip():
            candidates.append(item)
            seen.add(story_hash)
    return candidates


def _prepare_repair_context(request, payload, preview=False):
    """Build a frozen, parent-aware context for repairing only missing items."""
    if not preview and not ai_summary.is_configured():
        return dict(code=-1, message=_("AI summaries are not configured")), None
    parent, error = _repair_parent(request, payload)
    if error:
        return error, None
    if parent is None:
        return dict(code=-1, error_code="repair_parent_missing", message=_("That digest cannot be repaired.")), None
    parent_options = dict(parent.options or {})
    if (parent_options.get("digest_mode") or ai_summary.DIGEST_MODE_LEGACY) not in (
        ai_summary.DIGEST_MODE_FULL, ai_summary.DIGEST_MODE_FAST,
    ):
        return dict(code=-1, error_code="repair_requires_structured", message=_("This digest has no per-article summary ledger to repair.")), None
    candidates = _repair_candidates(parent)
    if not candidates:
        return dict(
            code=1, nothing_to_repair=True, parent_id=parent.pk, parent_revision=parent.revision,
            message=_("This digest is already complete."),
        ), None

    owned = set(_feed_ids_for_user(request.user))
    parent_feeds = [int(feed_id) for feed_id in (parent.feed_ids or []) if feed_id in owned]
    if not parent_feeds:
        return dict(code=-1, error_code="repair_parent_missing", message=_("That digest has no accessible sources.")), None

    candidate_hashes = []
    for item in candidates:
        story_hash = str(item.get("hash") or item.get("story_hash") or "")
        if story_hash:
            candidate_hashes.append(story_hash)
    from apps.rss_feeds.models import Feed, MStory

    stories = {
        story.story_hash: story
        for story in MStory.objects.filter(
            story_hash__in=candidate_hashes, story_feed_id__in=parent_feeds,
        )
    }
    titles = dict(Feed.objects.filter(pk__in=parent_feeds).values_list("pk", "feed_title"))
    raw_by_feed = {}
    readable_by_feed = {}
    skipped = []
    for item in candidates:
        story_hash = str(item.get("hash") or item.get("story_hash") or "")
        feed_id = item.get("feed_id")
        if not isinstance(feed_id, int):
            try:
                feed_id = int(story_hash.split(":", 1)[0])
            except (TypeError, ValueError):
                feed_id = None
        if feed_id not in parent_feeds:
            skipped.append({"hash": story_hash, "title": item.get("title") or "", "reason": "feed_not_accessible"})
            continue
        story = stories.get(story_hash)
        if story is None:
            skipped.append({"hash": story_hash, "title": item.get("title") or "", "reason": "removed"})
            continue
        story_date = getattr(story, "story_date", None)
        if story_date and parent.since and story_date < parent.since:
            skipped.append({"hash": story_hash, "title": item.get("title") or "", "reason": "changed"})
            continue
        if story_date and parent.until and story_date > parent.until:
            skipped.append({"hash": story_hash, "title": item.get("title") or "", "reason": "changed"})
            continue
        raw_by_feed.setdefault(feed_id, []).append(story)
        _body, quality = ai_content.readable_body(story)
        if quality == ai_content.OK and ai_content.is_title_only(story):
            quality = ai_content.TITLE_ONLY
        if quality != ai_content.OK:
            skipped.append({"hash": story_hash, "title": item.get("title") or "", "reason": "content_missing"})
            continue
        readable_by_feed.setdefault(feed_id, []).append(story)

    def make_groups(by_feed):
        result = []
        for feed_id in parent_feeds:
            stories_for_feed = by_feed.get(feed_id) or []
            if stories_for_feed:
                result.append({
                    "feed_id": feed_id,
                    "title": titles.get(feed_id) or str(feed_id),
                    "stories": stories_for_feed,
                })
        return result

    raw_groups = make_groups(raw_by_feed)
    groups = make_groups(readable_by_feed)
    readable_hashes = {
        getattr(story, "story_hash", "")
        for group in groups for story in group["stories"]
        if getattr(story, "story_hash", "")
    }
    all_rows = _coverage_rows(raw_groups)
    for row in all_rows:
        row["selected"] = row["hash"] in readable_hashes
    if not groups:
        return dict(
            code=-1, error_code="no_readable_repair_candidates",
            message=_("None of the missing articles still has readable text."),
            skipped=skipped, parent_id=parent.pk, parent_revision=parent.revision,
        ), None

    options = dict(parent_options)
    for key in (
        "coverage_input", "items", "coverage", "input_audit", "sent", "citation_audit",
        "partial", "partial_reasons", "finish_reason", "repair", "repairs", "initial_job",
        "schema_version", "themes_refresh", "stream", "client_job_id", "fast_limit",
    ):
        options.pop(key, None)
    options.update({
        "scope": "selected",
        "selected_story_hashes": sorted(readable_hashes),
        "per_feed": 0,
        "max_stories": 0,
        "unread_only": False,
        "refresh": bool(payload.get("refresh")),
    })
    options["repair"] = {
        "parent_id": parent.pk,
        "parent_revision": parent.revision,
        "candidate_ids": sorted(readable_hashes),
        "skipped": skipped,
        "attempt": len(parent_options.get("repairs") or []) + 1,
    }
    coverage_input = {
        "window_matched": len(all_rows),
        "matched": len(all_rows),
        "raw_window_total": len(all_rows),
        "picked": len(all_rows),
        "readable": len(readable_hashes),
        "candidate_readable": len(readable_hashes),
        "sampled": len(readable_hashes),
        "selected": len(readable_hashes),
        "rows": all_rows,
        "all_rows": all_rows,
        "scope": "selected",
        "selected_requested": len(readable_hashes),
    }
    options["coverage_input"] = coverage_input
    options["selected_requested"] = len(readable_hashes)
    content_counts = {
        "matched": len(all_rows), "window_matched": len(all_rows), "raw_window_total": len(all_rows),
        "picked": len(all_rows), "readable": len(readable_hashes),
        "candidate_readable": len(readable_hashes), "selected": len(readable_hashes),
        "sent": len(readable_hashes), "scope": "selected",
        "selected_requested": len(readable_hashes),
        "no_content": len(skipped), "insufficient_text": 0, "title_only": 0,
        "scan_truncated": False,
    }
    manifest = ai_inputs.from_groups(
        "feed", request.user, groups, parent.since, parent.until,
        filters={"hours": parent.window_hours, **options},
    )
    key_options = dict(options)
    key_options["input_kind"] = "feed"
    key_options["manifest"] = manifest["story_hashes"]
    key_options["manifest_key"] = ai_inputs.manifest_key(manifest)
    key_options.update(ai_summary.cache_identity())
    key = ai_summary.digest_key(parent_feeds, parent.window_hours, None, None, key_options)
    user_key = "%s:%s" % (request.user.pk, key)
    ctx = {
        "feed_ids": parent_feeds,
        "since": parent.since,
        "until": parent.until,
        "hours": parent.window_hours,
        "label": _window_label(parent.window_hours),
        "options": options,
        "refresh": bool(payload.get("refresh")),
        "key": user_key,
        "groups": groups,
        "raw_groups": raw_groups,
        "manifest": manifest,
        "content": content_counts,
        "state": ai_content.NORMAL_MULTI,
        "no_content": len(skipped),
        "total": len(readable_hashes),
        "payload": payload,
        "repair": options["repair"],
        "parent": parent,
        "parent_id": parent.pk,
        "parent_revision": parent.revision,
    }
    if not preview:
        snapshot, error = _load_preview_snapshot(request, payload)
        if error:
            return error, None
        if snapshot.get("repair_parent_id") != parent.pk:
            return dict(code=-1, error_code="preview_changed", preview_changed=True,
                        message=_("That preview was for a different repair. Preview again.")), None
        if snapshot.get("repair_revision") != parent.revision:
            return dict(code=-1, error_code="parent_changed", preview_changed=True,
                        message=_("The original digest changed. Preview the repair again.")), None
        error = _validate_preview_token(request, payload, ctx, ai_inputs.manifest_key(manifest))
        if error:
            return error, None
        ctx["estimate"] = snapshot.get("estimate") or {}
    return None, ctx


def _create_repair_digest(request, ctx):
    """Idempotently create a child job that repairs one parent revision."""
    parent = ctx["parent"]
    repair = dict(ctx["repair"])
    raw_key = ""
    payload = ctx.get("payload") or {}
    if isinstance(payload, dict):
        raw_key = str(payload.get("idempotency_key") or "")
    if raw_key and not re.fullmatch(r"[A-Za-z0-9_.:-]{1,80}", raw_key):
        return dict(code=-1, error_code="invalid_idempotency_key", message=_("That retry key is not valid."))
    if not raw_key:
        raw_key = hashlib.sha256(
            ("%s:%s:%s" % (parent.pk, parent.revision, ",".join(repair["candidate_ids"]))).encode("utf-8")
        ).hexdigest()[:32]
    from django.core.cache import cache

    cooldown = getattr(django_settings, "AI_DIGEST_COOLDOWN_SECONDS", 20)
    if cooldown:
        cooldown_key = "ai-digest-cooldown:%s" % request.user.pk
        if not cache.add(cooldown_key, 1, cooldown):
            ttl = cache.ttl(cooldown_key) if hasattr(cache, "ttl") else 20
            return dict(code=-1, message="one digest at a time, try again shortly", retry_after=ttl or 20)
    if not _ai_worker_enabled():
        return _ai_worker_disabled_response(None)
    config = ai_summary.get_config()
    options = dict(ctx["options"])
    if ctx.get("estimate"):
        options["plan"] = dict(ctx["estimate"])
    with transaction.atomic():
        parent = AIDigest.objects.select_for_update().get(pk=parent.pk)
        if parent.revision != int(repair.get("parent_revision") or 0):
            return dict(
                code=-1, error_code="parent_changed", preview_changed=True,
                message=_("The original digest changed. Preview the repair again."),
            )
        existing = AIDigest.objects.filter(parent=parent, repair_key=raw_key).first()
        if existing is not None:
            return dict(
                code=1, digest_id=existing.pk, parent_id=parent.pk, revision=parent.revision,
                status=existing.status, reused=True,
            )
        active = AIDigest.objects.filter(
            parent=parent, status__in=("pending", "running"),
        ).order_by("-created_at").first()
        if active is not None:
            return dict(
                code=-1, error_code="repair_busy", preview_changed=True,
                message=_("Another update is already running for this digest. Wait for it to finish."),
                active_digest_id=active.pk,
            )
        digest = AIDigest.objects.create(
            user=request.user,
            window_hours=parent.window_hours,
            since=parent.since,
            until=parent.until,
            feed_ids=list(ctx["feed_ids"]),
            options=options,
            input_kind="feed",
            input_manifest=ctx["manifest"],
            story_count=ctx["total"],
            model_name=config.model or "",
            status="pending",
            parent=parent,
            revision=0,
            repair_key=raw_key,
        )
    from apps.reader.tasks import TaskAIDigest

    TaskAIDigest.delay(digest.pk)
    return dict(
        code=1, digest_id=digest.pk, parent_id=parent.pk, revision=parent.revision,
        status="pending", repair=repair, reused=False,
    )


def _theme_valid_items(parent):
    """Return only the parent's currently valid article summaries."""
    items = (parent.options or {}).get("items") or []
    out = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        story_id = str(item.get("hash") or item.get("story_hash") or item.get("story_id") or "")
        summary = item.get("ai_summary") or item.get("summary") or ""
        if story_id and item.get("status") == "summarized" and isinstance(summary, str) and summary.strip():
            out[story_id] = {"summary": summary.strip(), "title": item.get("title") or ""}
    return out


def _theme_status(parent):
    options = parent.options or {}
    status = options.get("themes_status")
    if status:
        return status
    if parent.bullets:
        # R36 and earlier did not record a theme completion state. The bullets
        # are readable, but claiming they cover the current valid set would be
        # invented; expose the uncertainty until the user refreshes themes.
        return "unknown"
    return "missing"


def _theme_plan(parent, valid):
    language = ai_language.normalize((parent.options or {}).get("output_language")) or "unknown"
    summaries = [row["summary"] for row in valid.values()]
    chars = sum(len(value) for value in summaries) + 300
    try:
        max_tokens = int(getattr(ai_summary.get_config(), "max_tokens", 0) or 0)
    except Exception:
        max_tokens = 0
    coverage = (parent.options or {}).get("coverage") or {}
    if coverage:
        missing_count = int(coverage.get("missing") or 0) + int(coverage.get("failed") or 0)
    else:
        missing_count = max(0, int(parent.story_count or 0) - len(valid))
    return {
        "parent_id": parent.pk, "parent_revision": parent.revision,
        "valid_count": len(valid), "missing_count": missing_count,
        "themes_status": _theme_status(parent), "language": language,
        "calls": 1, "input_chars": chars,
        "estimated_tokens": ai_budget.estimate_tokens("x" * chars, max_tokens),
        "input_hash": ai_summary._theme_input_hash(valid),
    }


@ajax_login_required
@json.json_view
def ai_digest_themes(request):
    """Preview and generate a theme-only refresh for one existing parent digest."""
    if request.method != "POST":
        return dict(code=-1, message="theme synthesis takes a POST")
    try:
        payload = jsonlib.loads(request.body.decode("utf-8") or "{}")
    except (UnicodeDecodeError, ValueError):
        return dict(code=-1, message="malformed request body")
    parent_id = payload.get("parent_id")
    parent = AIDigest.objects.filter(
        pk=parent_id, user=request.user, parent__isnull=True, status="done"
    ).first() if parent_id else None
    if parent is None:
        return dict(code=-1, message=_("That digest is no longer available."))
    valid = _theme_valid_items(parent)
    if not valid:
        return dict(code=-1, message=_("This digest has no verified article summaries yet."))
    input_hash = ai_summary._theme_input_hash(valid)
    plan = _theme_plan(parent, valid)
    if payload.get("action") == "preview":
        token = secrets.token_urlsafe(24)
        from django.core.cache import cache
        cache.set("ai-theme-preview:%s" % token, {
            "parent_id": parent.pk, "revision": parent.revision,
            "input_hash": input_hash, "language": plan["language"],
        }, 1800)
        return dict(code=1, preview_token=token, **plan, preview=True)
    token = str(payload.get("preview_token") or "")
    from django.core.cache import cache
    snapshot = cache.get("ai-theme-preview:%s" % token) if token else None
    if not snapshot or snapshot.get("parent_id") != parent.pk or snapshot.get("revision") != parent.revision or snapshot.get("input_hash") != input_hash:
        return dict(code=-1, error_code="preview_stale",
                    message=_("The digest changed. Refresh its preview before generating themes."))
    key = str(payload.get("idempotency_key") or "").strip()
    if key and not re.fullmatch(r"[A-Za-z0-9_.:-]{1,80}", key):
        return dict(code=-1, message=_("That retry key is not valid."))
    if not key:
        key = ("theme:%s:%s" % (parent.pk, input_hash[:16]))[:80]
    if not _ai_worker_enabled():
        return _ai_worker_disabled_response(None)
    config = ai_summary.get_config()
    from apps.reader.tasks import TaskAIDigest
    with transaction.atomic():
        locked_parent = AIDigest.objects.select_for_update().filter(
            pk=parent.pk, user=request.user, parent__isnull=True, status="done"
        ).first()
        if locked_parent is None:
            return dict(code=-1, message=_("That digest is no longer available."))
        existing = AIDigest.objects.filter(parent=locked_parent, repair_key=key).first()
        if existing is None:
            active = AIDigest.objects.filter(
                parent=locked_parent, status__in=("pending", "running")
            ).first()
            if active is not None:
                if not (active.options or {}).get("theme_only"):
                    return dict(code=-1, error_code="busy",
                                message=_("Another update is already running for this digest."))
                existing = active
        if existing is not None:
            return dict(code=1, digest_id=existing.pk, parent_id=locked_parent.pk,
                        revision=locked_parent.revision, status=existing.status, reused=True)
        options = dict(locked_parent.options or {})
        options.update({
            "theme_only": True, "theme_input_hash": input_hash,
            "theme_input_ids": sorted(valid), "parent_revision": locked_parent.revision,
            "output_language": plan["language"], "plan": dict(plan),
            "preview_token": token, "stream": False,
        })
        child = AIDigest.objects.create(
            user=request.user, window_hours=locked_parent.window_hours, since=locked_parent.since,
            until=locked_parent.until, feed_ids=[], options=options, input_kind=locked_parent.input_kind,
            input_manifest=locked_parent.input_manifest, story_count=locked_parent.story_count,
            model_name=config.model or "", status="pending", parent=locked_parent,
            revision=0, repair_key=key,
        )
        parent_options = dict(locked_parent.options or {})
        parent_options["themes_status"] = "pending"
        locked_parent.options = parent_options
        locked_parent.save(update_fields=["options"])
    TaskAIDigest.delay(child.pk)
    return dict(code=1, digest_id=child.pk, parent_id=parent.pk,
                revision=parent.revision, status="pending", plan=plan, reused=False)


def finish_theme_digest(digest, owner=None):
    """Apply one theme-only child to its parent without touching article summaries."""
    parent = AIDigest.objects.filter(pk=digest.parent_id, user=digest.user).first()
    if parent is None:
        raise ai_summary.AISummaryError(-1, "the parent digest is no longer available")
    valid = _theme_valid_items(parent)
    options = digest.options or {}
    expected = options.get("theme_input_hash") or ""
    if not valid or ai_summary._theme_input_hash(valid) != expected:
        raise ai_summary.AISummaryError(-1, "the digest changed before themes could be generated")
    try:
        result = ai_summary.summarize_themes(
            valid, _window_label(digest.window_hours), language=options.get("output_language"),
            parent_id=digest.parent_id,
        )
    except Exception:
        parent_options = dict(parent.options or {})
        parent_options.update({"themes_status": "failed", "themes_stale": True,
                               "theme_error": "theme generation failed"})
        parent.options = parent_options
        parent.save(update_fields=["options"])
        raise
    with transaction.atomic():
        locked = AIDigest.objects.select_for_update().get(pk=parent.pk)
        valid_now = _theme_valid_items(locked)
        if ai_summary._theme_input_hash(valid_now) != expected:
            raise ai_summary.AISummaryError(-1, "the digest changed while themes were generating")
        parent_options = dict(locked.options or {})
        ok = result["themes_status"] == "ok"
        parent_options.update({
            "themes_status": result["themes_status"],
            "themes_stale": not ok,
            "theme_updated_at": timezone.now().isoformat(),
            "theme_language": result["language"],
            "theme_language_status": result.get("language_status") or "uncertain",
            "theme_input_hash": result["input_hash"],
            "theme_prompt_version": result["prompt_version"],
            "theme_citation_audit": ai_summary.citation_audit(
                result.get("bullets") or [], set(valid_now)
            ),
        })
        if ok:
            parent_options["theme_revision"] = int(parent_options.get("theme_revision") or 0) + 1
            coverage = dict(parent_options.get("coverage") or {})
            coverage["themes"] = len(result.get("bullets") or [])
            coverage["themes_unreferenced"] = 0
            parent_options["coverage"] = coverage
            locked.overview = result["overview"]
            locked.bullets = result["bullets"]
            locked.options = parent_options
            locked.save(update_fields=["overview", "bullets", "options"])
        else:
            # A failed/partial theme refresh must not erase the last usable themes.
            parent_options["theme_error"] = "theme generation incomplete"
            locked.options = parent_options
            locked.save(update_fields=["options"])
    _persist_digest(
        digest, result["overview"], result["bullets"], [], parent.story_count,
        owner=owner, options_extra={
            "theme_result": result, "theme_only": True,
            "parent_id": parent.pk, "parent_revision": parent.revision,
        },
    )
    return dict(code=1, digest_id=digest.pk, parent_id=parent.pk,
                status="done", themes=result["bullets"], overview=result["overview"],
                themes_status=result["themes_status"], revision=parent.revision)


def _merge_repair_into_parent(digest):
    """Merge only validated missing rows from a finished child into its parent."""
    if not digest.parent_id:
        return None
    from apps.reader.models import AIProviderAttempt

    with transaction.atomic():
        parent = AIDigest.objects.select_for_update().filter(
            pk=digest.parent_id, user_id=digest.user_id, parent__isnull=True,
        ).first()
        if parent is None:
            return {"status": "parent_missing"}
        options = dict(parent.options or {})
        items = [dict(item) for item in (options.get("items") or []) if isinstance(item, dict)]
        by_hash = {item.get("hash") or item.get("story_hash"): item for item in items}
        child_options = dict(digest.options or {})
        previous_merge = child_options.get("repair_merge") or {}
        if previous_merge.get("status") in ("merged", "nothing_merged"):
            return previous_merge
        valid_before = sum(1 for item in items if item.get("status") == ai_summary.ITEM_STATUS_SUMMARIZED and str(item.get("ai_summary") or "").strip())
        missing_before = sum(1 for item in items if item.get("status") == "missing")
        failed_before = sum(1 for item in items if item.get("status") == "failed")
        child_items = [item for item in (child_options.get("items") or []) if isinstance(item, dict)]
        added, unchanged, rejected = [], [], []
        for child_item in child_items:
            story_hash = child_item.get("hash") or child_item.get("story_hash")
            summary = str(child_item.get("ai_summary") or "").strip()
            if not story_hash or not summary or child_item.get("status") != ai_summary.ITEM_STATUS_SUMMARIZED:
                continue
            parent_item = by_hash.get(story_hash)
            if parent_item is None:
                rejected.append(story_hash)
                continue
            if parent_item.get("status") == ai_summary.ITEM_STATUS_SUMMARIZED and str(parent_item.get("ai_summary") or "").strip():
                unchanged.append(story_hash)
                continue
            if parent_item.get("status") not in ("missing", "failed"):
                rejected.append(story_hash)
                continue
            parent_item.update({
                "ai_summary": summary,
                "status": ai_summary.ITEM_STATUS_SUMMARIZED,
                "batch_id": child_item.get("batch_id") or "",
                "content_state": child_item.get("content_state") or parent_item.get("content_state") or ai_content.OK,
                "selected": parent_item.get("selected", True),
                "repaired": True,
                "repair_child_id": digest.pk,
            })
            added.append(story_hash)

        coverage = dict(options.get("coverage") or {})
        valid = sum(1 for item in items if item.get("status") == ai_summary.ITEM_STATUS_SUMMARIZED and str(item.get("ai_summary") or "").strip())
        missing = sum(1 for item in items if item.get("status") == "missing")
        failed = sum(1 for item in items if item.get("status") == "failed")
        reasons = [reason for reason in (coverage.get("partial_reasons") or []) if reason not in ("items_missing", "map_items_missing", "map_batch_failed")]
        if missing:
            reasons.append("items_missing")
        if failed:
            reasons.append("map_batch_failed")
        coverage.update({
            "valid": valid, "missing": missing, "failed": failed,
            "partial": bool(missing or failed or reasons),
            "partial_reasons": reasons,
        })
        options["items"] = items
        options["coverage"] = coverage
        options["partial"] = bool(coverage["partial"])
        input_audit = dict(options.get("input_audit") or {})
        input_audit["partial_reasons"] = reasons
        options["input_audit"] = input_audit
        attempts = list(AIProviderAttempt.objects.filter(job_id=str(digest.pk)).values("total_tokens", "prompt_tokens", "completion_tokens", "status"))
        repairs = list(options.get("repairs") or [])
        entry = {
            "child_id": digest.pk,
            "attempt": (child_options.get("repair") or {}).get("attempt"),
            "merged_at": timezone.now().isoformat(),
            "added_ids": sorted(added),
            "unchanged_ids": sorted(unchanged),
            "rejected_ids": sorted(rejected),
            "valid_before": valid_before,
            "valid_after": valid,
            "missing_before": missing_before,
            "missing_after": missing,
            "failed_before": failed_before,
            "failed_after": failed,
            "themes_refreshed": False,
            "provider_attempts": len(attempts),
            "tokens": sum(int(row.get("total_tokens") or 0) for row in attempts),
        }
        repairs.append(entry)
        options["repairs"] = repairs
        if added:
            options["themes_refresh"] = {
                "status": "not_refreshed",
                "note": "Repair merged missing per-article summaries; themes remain from the original revision.",
            }
            options["themes_stale"] = True
            options["themes_status"] = "stale"
            parent.revision = int(parent.revision or 1) + 1
            merge_status = "merged"
        else:
            merge_status = "nothing_merged"
        # Persist the parent audit even when a repair produced no new rows. The
        # revision only increments for an actual content change, so a no-op stays
        # on the same revision and cannot invalidate an existing preview.
        parent.options = options
        parent.save(update_fields=["options", "revision"] if added else ["options"])
        child_options["repair_merge"] = {"status": merge_status, "entry": entry}
        digest.options = child_options
        digest.save(update_fields=["options"])
        return {"status": merge_status, "entry": entry}


def _preview_estimate(ctx):
    """Estimate what this snapshot would send, without calling a provider.

    It uses the same selection, prompt builders, batch planner and configured
    limits as the real digest. Output caps are the configured per-call maximum,
    not a promise: cache hits, retries and merge-note truncation are unknown
    until generation runs.
    """
    options = ctx.get("options") or {}
    depth = options.get("depth") or "standard"
    mode = options.get("digest_mode") or ai_summary.DIGEST_MODE_FULL
    try:
        config = ai_summary.get_config()
        max_tokens = int(getattr(config, "max_tokens", 0) or 0) or 400
        max_input = int(getattr(config, "max_input_chars", 0) or 0) or 6000
    except Exception:
        max_tokens, max_input = 400, 6000
    groups = ctx.get("groups") or []
    selected_stories = sum(len(group.get("stories") or []) for group in groups)
    try:
        readable_groups, _skipped = ai_content.filter_groups(groups)
    except Exception:
        readable_groups = groups
    readable_stories = sum(len(group.get("stories") or []) for group in readable_groups)
    plan_meta = ai_summary._digest_batch_plan(readable_groups)
    item_limit, char_limit = plan_meta["item_limit"], plan_meta["char_limit"]
    total_chars = sum(
        len(ai_summary._digest_item_line(story))
        for group in readable_groups for story in (group.get("stories") or [])
    )
    planned = ai_summary.plan_chunks(readable_groups) if readable_groups else []
    batches = sum(len(group.get("chunks") or []) for group in planned)
    planned_hashes = sorted({
        getattr(story, "story_hash", "") or ""
        for group in readable_groups for story in (group.get("stories") or [])
        if getattr(story, "story_hash", "")
    })
    single_call = bool(readable_stories) and readable_stories <= item_limit and total_chars <= char_limit
    input_chars = 0
    input_tokens = 0
    calls = 0
    output_max = 0
    if single_call:
        prompt = ai_summary.build_digest_prompt(readable_groups, ctx["label"])
        system = ai_summary.full_digest_system_prompt(depth)
        input_chars = len(prompt) + len(system)
        input_tokens = ai_budget.estimate_prompt_tokens(prompt) + ai_budget.estimate_prompt_tokens(system)
        calls = 1
        output_max = max_tokens
    elif planned:
        for group in planned:
            chunks = group.get("chunks") or []
            for index, chunk in enumerate(chunks):
                chunk_group = dict(group)
                chunk_group["stories"] = chunk
                prompt = ai_summary.build_chunk_prompt(chunk_group, ctx["label"], index + 1, len(chunks))
                system = ai_summary.full_digest_system_prompt(depth, chunk=True)
                input_chars += len(prompt) + len(system)
                input_tokens += ai_budget.estimate_prompt_tokens(prompt) + ai_budget.estimate_prompt_tokens(system)
                calls += 1
        # The merge prompt is built from bounded batch notes; the notes are
        # unknown until the map calls finish. Estimate the full input allowance.
        merge_system = ai_summary.full_digest_system_prompt(depth, merge=True)
        merge_base = ai_summary.build_merge_prompt(planned, {}, ctx["label"])
        merge_chars = min(max_input, len(merge_base) + max(24, max_input // max(1, batches)) * batches)
        input_chars += len(merge_system) + merge_chars
        input_tokens += ai_budget.estimate_prompt_tokens(merge_system) + max(1, merge_chars // 4)
        calls += 1
        output_max = max_tokens * calls
    return {
        "mode": mode,
        "depth": depth,
        "selected_stories": selected_stories,
        "readable_stories": readable_stories,
        "item_limit": item_limit,
        "char_limit": char_limit,
        "input_budget_chars": max_input,
        "single_call": single_call,
        "batches": batches,
        "map_calls": 0 if single_call else batches,
        "merge_calls": 0 if single_call or not batches else 1,
        "single_calls": 1 if single_call else 0,
        "reasoning_reserve_tokens": plan_meta["reasoning_reserve_tokens"],
        "envelope_reserve_tokens": plan_meta["envelope_reserve_tokens"],
        "per_item_output_tokens": plan_meta["per_item_output_tokens"],
        "planned_count": len(planned_hashes),
        "planned_ids_hash": ai_summary._hash_ids(planned_hashes),
        "prompt_version": ai_summary.DIGEST_PROMPT_VERSION,
        "calls": calls,
        "input_chars": input_chars,
        "input_tokens": input_tokens,
        "max_output_tokens_per_call": max_tokens,
        "max_output_tokens": output_max,
        "estimated_tokens": input_tokens + output_max,
        "note": _("Estimate only: based on the selected texts, prompt builders and per-call output cap. Cache hits, retries and merge-note truncation can change the real total; this is not a price."),
    }


@ajax_login_required
@json.json_view
def ai_digest_preview(request):
    """What the digest would read, without a provider call or a digest row."""
    if request.method != "POST":
        return dict(code=-1, message="a preview takes a POST")
    try:
        payload = jsonlib.loads(request.body.decode("utf-8") or "{}")
    except (UnicodeDecodeError, ValueError):
        return dict(code=-1, message="malformed request body")
    error, ctx = _prepare_digest(request, payload, preview=True)
    if error:
        return error
    by_language = {}
    sample = []
    for group in ctx["groups"]:
        for story in group["stories"]:
            code = ai_language.guess_language(
                (story.story_title or "") + " " + (story.story_content or "")[:2000]
            ) or "unknown"
            by_language[code] = by_language.get(code, 0) + 1
            if len(sample) < 5:
                sample.append({"hash": story.story_hash, "title": story.story_title})
    estimate = _preview_estimate(ctx)
    manifest_key = ai_inputs.manifest_key(ctx["manifest"])
    now = timezone.now()
    expires = now + timedelta(seconds=PREVIEW_TTL)
    token = secrets.token_urlsafe(24)
    snapshot = {
        "token": token,
        "version": PREVIEW_VERSION,
        "user_id": request.user.pk,
        "created_at": now.isoformat(),
        "expires_at": expires.isoformat(),
        "cutoff": ctx["until"].isoformat() if hasattr(ctx["until"], "isoformat") else str(ctx["until"]),
        "since": ctx["since"].isoformat() if hasattr(ctx["since"], "isoformat") else str(ctx["since"]),
        "hours": ctx["hours"],
        "manifest_key": manifest_key,
        "manifest": ctx["manifest"],
        "picked": _story_hashes(ctx.get("raw_groups") or []),
        "readable": _story_hashes(ctx["groups"]),
        "counts": ctx.get("content") or {},
        "total": ctx["total"],
        "feed_count": len(ctx["groups"]),
        "options": ctx["options"],
        "state": ctx.get("state") or ai_content.NORMAL_MULTI,
        # Bounded metadata only: excerpts are capped at 250 characters and no
        # full article body or prompt is stored here. Read-only paging reuses this
        # exact snapshot, so it cannot drift from the preview the user approved.
        "rows": list((ctx["options"].get("coverage_input") or {}).get("rows") or []),
        "estimate": estimate,
    }
    if ctx.get("repair"):
        snapshot["repair"] = ctx["repair"]
        snapshot["repair_parent_id"] = ctx["parent_id"]
        snapshot["repair_revision"] = ctx["parent_revision"]
    from django.core.cache import cache
    cache.set(_preview_cache_key(token), snapshot, PREVIEW_TTL)
    config = ai_summary.get_config()
    depth = (ctx["options"] or {}).get("depth") or "standard"
    budget_hint = ""
    if depth == "detailed" and (config.max_tokens or 0) < 6000:
        budget_hint = _(
            "Detailed analysis may need more than %(limit)s output tokens. "
            "Raise Max tokens in AI settings (up to 8000), or use Standard."
        ) % {"limit": config.max_tokens or 0}
    elif depth == "standard" and (config.max_tokens or 0) < 3000:
        budget_hint = _(
            "Standard summaries may hit a low output limit at %(limit)s tokens. "
            "Consider 3000 or more in AI settings."
        ) % {"limit": config.max_tokens or 0}
    return dict(
        code=1,
        preview=True,
        output_limit=config.max_tokens or 0,
        budget_hint=budget_hint,
        campaign=ai_budget.campaign_snapshot(request.user.pk),
        total=ctx["total"],
        feed_count=len(ctx["groups"]),
        window_hours=ctx["hours"],
        output_language=ctx["options"].get("output_language"),
        source_languages=ctx["options"].get("source_languages") or [],
        source_language=ctx["options"].get("source_language") or "all",
        by_language=by_language,
        no_content_count=ctx.get("no_content", 0),
        content=ctx.get("content") or {},
        state=ctx.get("state") or ai_content.NORMAL_MULTI,
        state_message=ai_content.availability_message(ctx.get("state"), ctx.get("content")),
        fast_limit=ctx["options"].get("fast_limit"),
        estimated_tokens=estimate["estimated_tokens"],
        estimate=estimate,
        sample=sample,
        manifest_key=manifest_key,
        repair=ctx.get("repair"),
        parent_id=ctx.get("parent_id"),
        parent_revision=ctx.get("parent_revision"),
        **_snapshot_summary(snapshot),
    )


PREVIEW_ITEMS_PER_PAGE = 25
PREVIEW_ITEMS_MAX_PER_PAGE = 100


def _preview_expired_error():
    return dict(
        code=-1,
        error_code="preview_expired",
        preview_changed=True,
        message=_("That preview expired. Preview the selection again."),
    )


def _read_preview_snapshot(request, token):
    """Owner-checked, expiry-checked read of one preview snapshot.

    This helper never consumes or rewrites the snapshot: paging through the
    input list is read-only and the same token stays valid for generation.
    """
    from django.core.cache import cache

    if not isinstance(token, str) or not token:
        return None, dict(
            code=-1, error_code="preview_required", preview_required=True,
            message=_("Preview this selection before generating."),
        )
    snapshot = cache.get(_preview_cache_key(token))
    if not snapshot or snapshot.get("user_id") != request.user.pk:
        return None, _preview_expired_error()
    try:
        expires = dt_datetime.fromisoformat(snapshot["expires_at"])
        current = timezone.now()
        if timezone.is_naive(expires) != timezone.is_naive(current):
            if timezone.is_naive(current):
                expires = expires.replace(tzinfo=None)
            else:
                expires = expires.replace(tzinfo=dt_timezone.utc)
    except (KeyError, TypeError, ValueError):
        expires = None
    if not expires or timezone.now() >= expires:
        return None, _preview_expired_error()
    return snapshot, None


def _preview_public_row(row, options):
    quality = row.get("content_state") or row.get("content_kind") or ai_content.OK
    selected = bool(row.get("selected"))
    reason = ""
    if quality != ai_content.OK:
        reason = quality
    elif not selected:
        mode = (options or {}).get("digest_mode")
        reason = "fast_limit" if mode == ai_summary.DIGEST_MODE_FAST or (options or {}).get("fast_limit") else "not_selected"
    permalink = str(row.get("permalink") or "").strip()
    if not re.match(r"^https?://", permalink, re.I):
        permalink = ""
    return {
        "hash": row.get("hash") or row.get("story_hash") or "",
        "story_hash": row.get("story_hash") or row.get("hash") or "",
        "feed_id": row.get("feed_id"),
        "feed_title": str(row.get("feed_title") or ""),
        "title": str(row.get("title") or ""),
        "permalink": permalink,
        "date": row.get("date") or "",
        "source_excerpt": str(row.get("source_excerpt") or "")[:240],
        "excerpt_kind": row.get("excerpt_kind") or "none",
        "input_kind": row.get("input_kind") or "unavailable",
        "input_length": int(row.get("input_length") or 0),
        "input_truncated": bool(row.get("input_truncated")),
        "content_kind": quality,
        "content_state": quality,
        "selected": selected,
        "reason": reason,
    }


@ajax_login_required
@json.json_view
def ai_digest_preview_items(request):
    """Read-only page of the exact articles a preview snapshot matched.

    The user can browse all matched articles (title, source, date, RSS/full-text
    excerpt, whether it is planned for the model, and why not) without spending
    an AI request. Paging never consumes the preview token.
    """
    if request.method != "POST":
        return dict(code=-1, message="preview items take a POST")
    try:
        payload = jsonlib.loads(request.body.decode("utf-8") or "{}")
    except (UnicodeDecodeError, ValueError):
        return dict(code=-1, message="malformed request body")
    if not isinstance(payload, dict):
        return dict(code=-1, message="malformed request body")

    snapshot, error = _read_preview_snapshot(request, payload.get("preview_token"))
    if error:
        return error
    manifest_key = snapshot.get("manifest_key") or ""
    # The manifest is the identity of the exact snapshot the client displayed;
    # accepting a missing one would let a stale page browse or generate from a
    # different selection. Older clients already send it (R32 contract).
    if payload.get("manifest_key") != manifest_key:
        return dict(
            code=-1, error_code="preview_changed", preview_changed=True,
            message=_("The selection changed. Preview it again before browsing or generating."),
        )
    if "rows" not in snapshot:
        return _preview_expired_error()
    manifest = snapshot.get("manifest")
    if not isinstance(manifest, dict):
        return _preview_expired_error()
    # The stored manifest pins the exact articles the user previewed. Check
    # ownership and content versions again on every read: an unsubscribed feed
    # or freshly prepared full text must not leave a stale list browsable.
    try:
        _groups, manifest_stats = ai_inputs.groups_from_manifest(manifest, request.user)
    except Exception:
        return _preview_expired_error()
    if (
        manifest_stats.get("missing")
        or manifest_stats.get("excluded")
        or manifest_stats.get("changed")
        or manifest_stats.get("used") != manifest_stats.get("submitted")
    ):
        return dict(
            code=-1, error_code="preview_changed", preview_changed=True,
            message=_("The selection changed. Preview it again before browsing or generating."),
        )

    rows = list(snapshot.get("rows") or [])
    options = snapshot.get("options") or {}
    public = [_preview_public_row(row, options) for row in rows]
    feed_counts = {}
    for row in public:
        key = row.get("feed_id")
        if key is None:
            continue
        entry = feed_counts.setdefault(key, {
            "feed_id": key, "feed_title": row["feed_title"], "count": 0,
        })
        entry["count"] += 1
    feeds = sorted(feed_counts.values(), key=lambda item: (-item["count"], item["feed_title"]))

    query = payload.get("query")
    query = query.strip().lower()[:120] if isinstance(query, str) else ""
    wanted_filter = payload.get("filter") or "all"
    if wanted_filter not in ("all", "selected", "skipped", "no_content"):
        wanted_filter = "all"
    feed_id = payload.get("feed_id")
    try:
        feed_id = int(feed_id) if feed_id not in (None, "") else None
    except (TypeError, ValueError):
        feed_id = None

    counts = {
        "all": len(public),
        "selected": sum(1 for row in public if row["selected"]),
        "skipped": sum(1 for row in public if not row["selected"]),
        "no_content": sum(1 for row in public if row["content_state"] != ai_content.OK),
    }
    if query:
        public = [
            row for row in public
            if query in row["title"].lower()
            or query in row["feed_title"].lower()
            or query in row["source_excerpt"].lower()
        ]
    if feed_id is not None:
        public = [row for row in public if row["feed_id"] == feed_id]
    if wanted_filter == "selected":
        public = [row for row in public if row["selected"]]
    elif wanted_filter == "skipped":
        public = [row for row in public if not row["selected"]]
    elif wanted_filter == "no_content":
        public = [row for row in public if row["content_state"] != ai_content.OK]

    try:
        page = int(payload.get("page") or 1)
    except (TypeError, ValueError):
        page = 1
    try:
        per_page = int(payload.get("per_page") or PREVIEW_ITEMS_PER_PAGE)
    except (TypeError, ValueError):
        per_page = PREVIEW_ITEMS_PER_PAGE
    per_page = max(1, min(per_page, PREVIEW_ITEMS_MAX_PER_PAGE))
    total = len(public)
    page_count = max(1, (total + per_page - 1) // per_page)
    page = max(1, min(page, page_count))
    start = (page - 1) * per_page
    return dict(
        code=1,
        preview_items=True,
        manifest_key=manifest_key,
        preview_token=snapshot["token"],
        preview_expires_at=snapshot["expires_at"],
        items=public[start:start + per_page],
        total=total,
        unfiltered_total=len(rows),
        page=page,
        per_page=per_page,
        page_count=page_count,
        filter=wanted_filter,
        query=query,
        feed_id=feed_id,
        feeds=feeds,
        counts=counts,
        estimate=snapshot.get("estimate") or {},
    )


@ajax_login_required
@json.json_view
def ai_digest(request):
    if request.method != "POST":
        return dict(code=-1, message="a digest takes a POST")

    try:
        payload = jsonlib.loads(request.body.decode("utf-8") or "{}")
    except (UnicodeDecodeError, ValueError):
        return dict(code=-1, message="malformed request body")

    error, ctx = _prepare_digest(request, payload)
    if error:
        return error
    if ctx.get("repair"):
        return _create_repair_digest(request, ctx)

    config = ai_summary.get_config()

    # A window with thousands of stories would outlive the request, so it becomes a
    # background job and the page polls the same digest row for progress.
    background = ctx["total"] > SYNC_STORY_LIMIT
    options = dict(ctx["options"])
    if ctx.get("estimate"):
        options["plan"] = dict(ctx["estimate"])

    digest = AIDigest.objects.create(
        user=request.user,
        window_hours=ctx["hours"],
        since=ctx["since"],
        until=ctx["until"],
        feed_ids=list(ctx["feed_ids"]),
        options=options,
        input_kind="feed",
        input_manifest=ctx["manifest"],
        story_count=ctx["total"],
        model_name=config.model or "",
        status="pending" if background else "running",
    )

    if background and not _ai_worker_enabled():
        return _ai_worker_disabled_response(digest)

    if background:
        from apps.reader.tasks import TaskAIDigest

        TaskAIDigest.delay(digest.pk)
        return dict(
            code=1,
            digest_id=digest.pk,
            status="pending",
            story_count=ctx["total"],
            feed_count=len(ctx["groups"]),
            window_hours=ctx["hours"],
            progress_done=0,
            progress_total=0,
        )

    campaign_token = ai_budget.set_campaign_user(digest.user_id)
    try:
        return finish_digest(digest, ctx["groups"], ctx["label"], ctx["key"], refresh=ctx["refresh"])
    except ai_summary.AISummaryError as error:
        AIDigest.objects.filter(pk=digest.pk, status="running").update(
            status="error", error=error.message[:250]
        )
        return dict(code=error.code, message=_(error.message))
    finally:
        ai_budget.reset_campaign_user(campaign_token)


def build_sections(groups, result):
    """One row per source, plus the titles it read.

    The reader asked why 46 stories collapse into three lines, so every digest
    carries the list of stories it actually read.
    """
    sections = []
    for group in groups:
        stories = group["stories"]
        story_map = {
            getattr(story, "story_hash", ""): {
                "title": (story.story_title or "").strip(),
                "permalink": (story.story_permalink or "").strip(),
            }
            for story in stories
            if getattr(story, "story_hash", "")
        }
        line = result["lines"].get(group["title"], "")
        # Keep the full map of stories the section actually read. The renderer
        # resolves [[#id]] against it, and the brief page uses the same map to link
        # theme-level citations without trusting anything outside the sent set.
        cited = dict(story_map)
        sections.append({
            "feed_id": group["feed_id"],
            "title": group["title"],
            "count": len(stories),
            "stories": [
                {
                    "hash": getattr(story, "story_hash", "") or "",
                    "title": (story.story_title or "").strip(),
                    "permalink": (story.story_permalink or "").strip(),
                }
                for story in stories[:SECTION_STORY_LIMIT]
            ],
            "line": line,
            "citations": cited,
        })
    return sections


class LeaseLost(Exception):
    """The worker no longer owns the row; its result must not overwrite the new owner."""


class DigestCancelled(Exception):
    """The owner cancelled the digest; a late result must not turn it into success."""


def _coverage_rows(groups):
    """Snapshot metadata and content state for every matched unique item.

    This is a ledger row, not a claim that the item was submitted. Selection is
    marked later by the caller. The source excerpt is the feed's own description
    when it has one; a title is never relabelled as a source summary.
    """
    rows = []
    seen = set()
    for group in groups:
        for story in group.get("stories") or []:
            story_hash = getattr(story, "story_hash", "") or ""
            if not story_hash or story_hash in seen:
                continue
            seen.add(story_hash)
            body, quality = ai_content.readable_body(story)
            if quality == ai_content.OK and ai_content.is_title_only(story):
                quality = ai_content.TITLE_ONLY
            description = ai_content.normalize_text(getattr(story, "story_content", "") or "")[:240].strip()
            if quality == ai_content.TITLE_ONLY:
                description = ""
            title = (story.story_title or "").strip()
            date = getattr(story, "story_date", None)
            excerpt = description
            excerpt_kind = "description" if excerpt else "none"
            if not excerpt and body and quality == ai_content.OK:
                excerpt = body[:240].strip()
                excerpt_kind = "body"
            # The digest reads the original full text when it is substantial,
            # otherwise the RSS body. Keep that same input kind here so the preview
            # does not claim the model will read different text from what it gets.
            _input_text, input_kind, input_length, input_truncated = ai_summary._story_digest_text(story)
            # Keep the feed's own excerpt separate from the actual model input.
            # A saved fulltext story must not make the RSS/feed excerpt look like
            # it was the source of the summary.
            rows.append({
                "hash": story_hash,
                "story_hash": story_hash,
                "feed_id": group.get("feed_id"),
                "feed_title": group.get("title") or "",
                "title": title,
                "permalink": (story.story_permalink or "").strip(),
                "date": date.isoformat() if date else "",
                "source_excerpt": excerpt,
                "excerpt_kind": excerpt_kind,
                "saved_fulltext_available": bool(input_kind == "original_full"),
                "saved_fulltext_chars": input_length if input_kind == "original_full" else 0,
                "input_kind": input_kind,
                "input_length": input_length,
                "input_truncated": bool(input_truncated),
                "input_excerpt": _input_text,
                "input_excerpt_chars": len(_input_text),
                "input_excerpt_strategy": "head_middle_tail" if input_truncated else "full",
                "content_kind": quality,
                "content_state": quality,
                "selected": False,
            })
    return rows


def _digest_items_and_coverage(groups, result, digest, terminal_status=None):
    """Build one item per matched unique story plus an auditable coverage ledger."""
    opts = digest.options or {}
    mode = opts.get("digest_mode") or ai_summary.DIGEST_MODE_LEGACY
    summaries = result.get("item_summaries") or {}
    coverage_input = opts.get("coverage_input") or {}
    scope_rows = list(coverage_input.get("rows") or [])
    rows = list(coverage_input.get("all_rows") or scope_rows)
    if not rows:
        rows = _coverage_rows(groups)
        for row in rows:
            row["selected"] = True
    if not scope_rows:
        scope_rows = rows
    batch_results = result.get("batch_results") or []
    sent_ids = set()
    for batch in batch_results:
        sent_ids.update(batch.get("input_ids") or [])
    failed_ids = set()
    for batch in batch_results:
        if batch.get("error"):
            failed_ids.update(batch.get("input_ids") or [])
    manifest = digest.input_manifest or {}
    manifest_hashes = set(manifest.get("story_hashes") or []) if isinstance(manifest, dict) else set()
    selected_hashes = {row["hash"] for row in rows if row.get("selected")}
    items = []
    for row in rows:
        story_hash = row.get("hash") or row.get("story_hash") or ""
        if not story_hash:
            continue
        item = dict(row)
        summary_row = summaries.get(story_hash) or {}
        summary = str(summary_row.get("summary") or "").strip()
        content_state = row.get("content_state") or row.get("content_kind") or ai_content.OK
        if summary:
            status = ai_summary.ITEM_STATUS_SUMMARIZED
        elif mode == ai_summary.DIGEST_MODE_FULL and content_state != ai_content.OK:
            status = "content_missing"
        elif not row.get("selected"):
            status = "not_requested"
        elif story_hash in failed_ids:
            status = "failed"
        elif content_state != ai_content.OK:
            status = "content_missing"
        elif story_hash in sent_ids:
            status = "missing"
        elif terminal_status == "cancelled":
            status = "cancelled"
        elif terminal_status == "running":
            status = "pending"
        else:
            status = "not_requested"
        item.update({
            "ai_summary": summary,
            "status": status,
            "batch_id": summary_row.get("batch_id") or "",
            "content_state": content_state,
            "selected": bool(row.get("selected")),
        })
        items.append(item)
    scope_hashes = {row.get("hash") or row.get("story_hash") or "" for row in scope_rows}
    scope_items = [item for item in items if item["hash"] in scope_hashes]
    valid_hashes = {item["hash"] for item in items if item["status"] == ai_summary.ITEM_STATUS_SUMMARIZED}
    submitted_hashes = sent_ids or ({item["hash"] for item in items if item["ai_summary"]})
    submitted_network = len({h for b in batch_results for h in (b.get("input_ids") or []) if b.get("source") != "cache"})
    submitted_cached = len({h for b in batch_results for h in (b.get("input_ids") or []) if b.get("source") == "cache"})
    bullets = result.get("bullets") or []
    cited = set()
    for bullet in bullets:
        if isinstance(bullet, dict):
            cited.update(bullet.get("sources") or [])
    historical = bool(
        selected_hashes and submitted_hashes and selected_hashes <= submitted_hashes
        and manifest_hashes == selected_hashes
        and all(isinstance(batch, dict) and batch.get("input_ids") is not None for batch in batch_results)
    )
    coverage = {
        "raw_window_total": int(coverage_input.get("raw_window_total") or 0),
        "matched": int(coverage_input.get("matched") or len(items)),
        "scope_total": len(scope_items),
        "listed": len(items),
        "eligible": sum(1 for item in scope_items if item.get("content_state") == ai_content.OK),
        "selected": len(selected_hashes),
        "submitted": len(submitted_hashes),
        "submitted_network": submitted_network,
        "submitted_cached": submitted_cached,
        "valid": len(valid_hashes),
        "themes": len(bullets),
        "theme_cited_unique": len(cited),
        "themes_unreferenced": sum(1 for b in bullets if not (isinstance(b, dict) and b.get("sources"))),
        "not_requested": sum(1 for item in items if item["status"] == "not_requested"),
        "content_missing": sum(1 for item in items if item["status"] == "content_missing"),
        "missing": sum(1 for item in items if item["status"] == "missing"),
        "failed": sum(1 for item in items if item["status"] == "failed"),
        "cancelled": sum(1 for item in items if item["status"] == "cancelled"),
        "pending": sum(1 for item in items if item["status"] == "pending"),
        "historical_input_verified": historical,
        "partial": bool(result.get("partial")),
        "partial_reasons": list(result.get("partial_reasons") or []),
        "parse_failed": bool(result.get("parse_failed")),
    }
    # R57: keep the user-facing denominators explicit instead of leaving the
    # reader to subtract them.  These are additive keys, so digests saved by
    # older builds (which lack them) still render from the legacy fields above.
    matched_count = int(coverage["matched"] or 0)
    selected_count = int(coverage["selected"] or 0)
    submitted_count = int(coverage["submitted"] or 0)
    readable_count = int(coverage["eligible"] or 0)
    processed_count = int(coverage["valid"] or 0)
    truncated_count = sum(1 for item in items if item.get("input_truncated"))
    coverage.update({
        "readable": readable_count,
        "sent": submitted_count,
        "processed": processed_count,
        "skipped": max(matched_count - selected_count, 0),
        "not_selected": max(matched_count - selected_count, 0),
        "omitted": max(selected_count - submitted_count, 0),
        "truncated": truncated_count,
    })
    by_feed = {}
    for item in items:
        feed_id = item.get("feed_id")
        bucket = by_feed.setdefault(feed_id, {
            "feed_id": feed_id,
            "feed_title": item.get("feed_title") or str(feed_id),
            "matched": 0,
            "selected": 0,
            "readable": 0,
            "sent": 0,
            "processed": 0,
            "not_selected": 0,
            "content_missing": 0,
            "failed": 0,
            "missing": 0,
            "not_requested": 0,
            "truncated": 0,
        })
        bucket["matched"] += 1
        if item.get("selected"):
            bucket["selected"] += 1
        if item.get("content_state") == ai_content.OK:
            bucket["readable"] += 1
        if item["hash"] in submitted_hashes:
            bucket["sent"] += 1
        if item["status"] == ai_summary.ITEM_STATUS_SUMMARIZED:
            bucket["processed"] += 1
        if item["status"] == "content_missing":
            bucket["content_missing"] += 1
        if item["status"] == "failed":
            bucket["failed"] += 1
        if item["status"] == "missing":
            bucket["missing"] += 1
        if item["status"] == "not_requested":
            bucket["not_requested"] += 1
        if item.get("input_truncated"):
            bucket["truncated"] += 1
    for bucket in by_feed.values():
        bucket["not_selected"] = max(bucket["matched"] - bucket["selected"], 0)
    coverage["by_feed"] = sorted(
        by_feed.values(), key=lambda item: (-item["matched"], str(item["feed_title"]))
    )
    return items, coverage

def _persist_digest(digest, overview, bullets, sections, story_count, owner=None,
                    options_extra=None):
    """Write a result only if this execution still owns the row."""
    overview = ai_summary.clean_model_text(overview)
    model_name = ai_summary.get_config().model or ""
    options = dict(digest.options or {})
    if options_extra:
        options.update(options_extra)
    if owner:
        updated = AIDigest.objects.filter(
            pk=digest.pk,
            lease_owner=owner,
            status="running",
            cancel_requested=False,
        ).update(
            overview=overview,
            bullets=bullets,
            sections=sections,
            story_count=story_count,
            model_name=model_name,
            options=options,
            status="done",
            error="",
            lease_owner="",
            lease_expires_at=None,
        )
        if not updated:
            if AIDigest.objects.filter(pk=digest.pk, cancel_requested=True).exists():
                raise DigestCancelled()
            raise LeaseLost()
        digest.refresh_from_db()
        if not digest.parent_id:
            from apps.reader import scheduling

            scheduling.on_digest_terminal(digest, "done")
        return
    if digest.cancel_requested:
        raise DigestCancelled()
    digest.overview = overview
    digest.bullets = bullets
    digest.sections = sections
    digest.story_count = story_count
    digest.model_name = model_name
    digest.options = options
    digest.status = "done"
    digest.error = ""
    digest.save()
    if not digest.parent_id:
        from apps.reader import scheduling

        scheduling.on_digest_terminal(digest, "done")


def _digest_language(digest):
    options = digest.options or {}
    return ai_language.resolve(
        explicit=options.get("output_language") or options.get("language"), fallback="en"
    )


def with_digest_language(fn):
    @functools.wraps(fn)
    def wrapper(digest, *args, **kwargs):
        token = ai_language.set_output_language(_digest_language(digest))
        try:
            return fn(digest, *args, **kwargs)
        finally:
            ai_language.reset_output_language(token)
    return wrapper


@with_digest_language
def finish_digest(digest, groups, label, key, refresh=False, progress=None, owner=None, result=None):
    """Summarise and persist. Shared by the request path and the celery worker."""
    if not ai_budget.campaign_admit_job(digest.pk, digest.user_id):
        raise ai_summary.AISummaryError(
            429, "this test campaign has reached its job, attempt or token cap"
        )
    groups, _no_content_count = ai_content.filter_groups(groups)
    mode = (digest.options or {}).get("digest_mode") or ai_summary.DIGEST_MODE_LEGACY
    if not groups and not (
        digest.input_kind == "feed" and mode in (ai_summary.DIGEST_MODE_FULL, ai_summary.DIGEST_MODE_FAST)
    ):
        raise ai_summary.AISummaryError(
            -1, ai_content.no_content_message(ai_content.NO_CONTENT)
        )
    if not groups and result is None:
        result = {
            "overview": "", "bullets": [], "lines": [], "fallback": False,
            "item_summaries": {}, "batches": 0, "batch_results": [],
            "partial": False, "partial_reasons": [], "missing_item_ids": [],
            "parse_failed": False,
            "sent": {"sent_story_hashes": [], "sent_count": 0, "omitted_count": 0,
                     "no_content_count": 0, "sent_chars": 0, "truncated": False,
                     "truncation_reason": ""},
        }
    if digest.input_kind == "event":
        result = ai_summary.summarize_event(groups, label, key, refresh=refresh, progress=progress)
        sections = [{
            "feed_id": 0,
            "title": "Sources",
            "count": len(result["sources"]),
            "stories": result["sources"],
            "line": "",
        }]
        story_count = sum(len(group["stories"]) for group in groups)
        _persist_digest(
            digest, result["overview"], [], sections, story_count, owner=owner,
            options_extra={
                "sent": result.get("sent") or {},
                "prompt_version": ai_summary.DIGEST_PROMPT_VERSION,
            },
        )
        return dict(
            code=1,
            digest_id=digest.pk,
            status="done",
            overview=digest.overview,
            sources=result["sources"],
            sections=sections,
            story_count=digest.story_count,
            feed_count=len(groups),
            window_hours=digest.window_hours,
            model=digest.model_name,
            fallback=result["fallback"],
        )
    digest_options = digest.options or {}
    mode = digest_options.get("digest_mode") or ai_summary.DIGEST_MODE_LEGACY
    full = mode in (ai_summary.DIGEST_MODE_FULL, ai_summary.DIGEST_MODE_FAST)
    if result is None:
        result = ai_summary.summarize_overview(
            groups, label, key, refresh=refresh, progress=progress,
            depth=digest_options.get("depth"), full=full, parent_id=digest.parent_id,
            language=digest_options.get("output_language") or ai_language.current(),
        )
    sections = build_sections(groups, result)
    items, coverage = _digest_items_and_coverage(groups, result, digest)

    # Keep complete citation tokens in the overview: an overview-only / fallback
    # document must be able to resolve the same validated source map in the UI and
    # Markdown export. Unknown ids are never trusted by the renderer; a truncated
    # token at the tail is still removed so raw markup cannot leak.
    overview = ai_summary.INCOMPLETE_CITATION_RE.sub(
        "", result["overview"] or ""
    ).strip()
    story_count = sum(len(group["stories"]) for group in groups)
    allowed_hashes = {
        getattr(story, "story_hash", "")
        for group in groups
        for story in group["stories"]
        if getattr(story, "story_hash", "")
    }
    audit = ai_summary.citation_audit(result.get("bullets") or [], allowed_hashes)
    audit_sent_ids = sorted({
        story_id for batch in (result.get("batch_results") or [])
        for story_id in (batch.get("input_ids") or [])
    }) or sorted(allowed_hashes)
    sent = result.get("sent") or {
        "sent_count": len(allowed_hashes),
        "sent_story_hashes": sorted(allowed_hashes),
        "truncated": False,
    }
    language_audit = ai_language.audit_items(items, digest_options.get("output_language"))
    theme_status = (
        "failed" if result.get("parse_failed")
        else ("ok" if (result.get("bullets") or []) else "missing")
    )
    _persist_digest(
        digest, overview, result.get("bullets") or [], sections, story_count, owner=owner,
        options_extra={
            "sent": sent,
            "prompt_version": ai_summary.DIGEST_PROMPT_VERSION,
            "citation_audit": audit,
            "partial": bool(result.get("partial")),
            "finish_reason": result.get("finish_reason"),
            "schema_version": ai_summary.DIGEST_SCHEMA_VERSION if mode != ai_summary.DIGEST_MODE_LEGACY else 1,
            "digest_mode": mode,
            "coverage": coverage,
            "items": items,
            "themes_status": theme_status,
            "themes_stale": False,
            "language_audit": language_audit,
            "input_audit": {
                "sent_ids": audit_sent_ids,
                "sent_ids_hash": ai_summary._hash_ids(audit_sent_ids),
                "sent_count": len(audit_sent_ids),
                "plan": dict((digest.options or {}).get("plan") or {}),
                "batch_results": result.get("batch_results") or [],
                "partial_reasons": result.get("partial_reasons") or [],
                "parse_failed": bool(result.get("parse_failed")),
            },
        },
    )
    if digest.parent_id:
        try:
            _merge_repair_into_parent(digest)
        except Exception:
            logger.exception("R36 repair merge failed for digest %s", digest.pk)
            child_options = dict(digest.options or {})
            child_options["repair_merge"] = {"status": "merge_failed"}
            digest.options = child_options
            digest.save(update_fields=["options"])

    return dict(
        code=1,
        digest_id=digest.pk,
        status="done",
        overview=digest.overview,
        bullets=digest.bullets,
        themes=digest.bullets,
        items=items,
        coverage=coverage,
        schema_version=ai_summary.DIGEST_SCHEMA_VERSION if mode != ai_summary.DIGEST_MODE_LEGACY else 1,
        digest_mode=mode,
        fallback=result["fallback"],
        sections=sections,
        story_count=digest.story_count,
        feed_count=len(groups),
        window_hours=digest.window_hours,
        model=digest.model_name,
        batches=result.get("batches", 1),
        sent=sent,
        prompt_version=ai_summary.DIGEST_PROMPT_VERSION,
        citation_audit=audit,
        partial=bool(result.get("partial")),
        finish_reason=result.get("finish_reason"),
    )


@with_digest_language
def finish_question(digest, groups, question, coverage, key, refresh=False, progress=None, owner=None):
    """Answer a subscription question and persist the cited sources."""
    groups, _no_content_count = ai_content.filter_groups(groups)
    if not groups:
        raise ai_summary.AISummaryError(
            -1, ai_content.no_content_message(ai_content.NO_CONTENT)
        )
    result = ai_summary.summarize_question(
        groups, question, coverage, key, refresh=refresh, progress=progress
    )
    sections = [{
        "feed_id": 0,
        "title": "Sources",
        "count": len(result["sources"]),
        "stories": result["sources"],
        "line": "",
    }]
    story_count = sum(len(group["stories"]) for group in groups)
    _persist_digest(
        digest, result["answer"], [], sections, story_count, owner=owner,
        options_extra={"sent": result.get("sent") or {}},
    )
    return dict(
        code=1,
        digest_id=digest.pk,
        status="done",
        answer=digest.overview,
        sources=result["sources"],
        fallback=result["fallback"],
        story_count=digest.story_count,
        feed_count=len(groups),
        model=digest.model_name,
        window_hours=digest.window_hours,
        retrieval=(digest.options or {}).get("retrieval", ""),
    )

@with_digest_language
def finish_research(digest, groups, question, coverage, key, result, owner=None):
    """Persist a selected-document answer with its server-validated sources."""
    sources = result.get("sources") or []
    sections = [{
        "feed_id": 0,
        "title": "Sources",
        "count": len(sources),
        "stories": sources,
        "line": "",
    }]
    story_count = sum(len(group["stories"]) for group in groups)
    allowed = {
        story.story_hash for group in groups for story in group["stories"]
    }
    audit = {
        "themes": 1 if result.get("answer") else 0,
        "themes_with_sources": 1 if sources else 0,
        "source_ids": len({source.get("hash") for source in sources if source.get("hash")}),
        "coverage": 1.0 if sources else 0.0,
        "allowed_ids": len(allowed),
    }
    _persist_digest(
        digest, result.get("answer") or "", [], sections, story_count, owner=owner,
        options_extra={
            "sent": result.get("sent") or {},
            "partial": bool(result.get("partial")),
            "finish_reason": result.get("finish_reason") or "",
            "citation_audit": audit,
            "prompt_version": ai_summary.DIGEST_PROMPT_VERSION,
        },
    )
    return dict(
        code=1,
        digest_id=digest.pk,
        status="done",
        answer=digest.overview,
        sources=sources,
        fallback=result.get("fallback", not sources),
        partial=bool(result.get("partial")),
        story_count=digest.story_count,
        feed_count=len(groups),
        model=digest.model_name,
    )


@ajax_login_required
@json.json_view
def ai_digest_source(request):
    """The expanded, per-source detail. Generated on demand and cached for hours."""
    if request.method != "POST":
        return dict(code=-1, message="a source summary takes a POST")
    if not ai_summary.is_configured():
        return dict(code=-1, message=_("AI summaries are not configured"))

    try:
        payload = jsonlib.loads(request.body.decode("utf-8") or "{}")
    except (UnicodeDecodeError, ValueError):
        return dict(code=-1, message="malformed request body")

    digest_id = payload.get("digest_id")
    feed_id = payload.get("feed_id")
    try:
        digest = AIDigest.objects.get(pk=digest_id, user=request.user)
    except (AIDigest.DoesNotExist, TypeError, ValueError):
        return dict(code=-1, message="that digest is not available")
    if not isinstance(feed_id, int) or feed_id not in (digest.feed_ids or []):
        return dict(code=-1, message="that feed is not part of this digest")

    since, until = digest.since, digest.until
    options = digest.options or {}
    if digest.input_manifest:
        groups, _stats = ai_inputs.groups_from_manifest(digest.input_manifest, request.user)
        stories = next(
            (group["stories"] for group in groups if group["feed_id"] == feed_id), []
        )
    else:
        picks = _pick_stories(
            request.user.pk,
            [feed_id],
            since,
            until,
            options.get("per_feed") or 0,
            options.get("unread_only", False),
        )
        stories = picks.get(feed_id) or []
    if not stories:
        return dict(code=-1, message="no stories for that feed any more")

    from apps.rss_feeds.models import Feed

    feed = Feed.objects.filter(pk=feed_id).first()
    title = (feed.feed_title if feed else "") or str(feed_id)
    label = _window_label(digest.window_hours)
    key = "%s:%s:%s" % (
        request.user.pk,
        feed_id,
        "%s:%s" % (
            ai_inputs.manifest_key(digest.input_manifest) or digest.pk,
            ai_summary.digest_key([], digest.window_hours, None, None, ai_summary.cache_identity()),
        ),
    )

    try:
        text = ai_summary.summarize_source(
            title, stories, label, key, refresh=bool(payload.get("refresh")),
            language=(digest.options or {}).get("output_language"),
        )
    except ai_summary.AISummaryError as error:
        return dict(code=error.code, message=_(error.message))

    return dict(code=1, feed_id=feed_id, title=title, text=text, count=len(stories))


def _local_digest_time(user, value):
    """Return a stable display time in the reader's profile timezone."""
    from zoneinfo import ZoneInfo
    from django.utils import timezone as django_timezone
    zone = "UTC"
    try:
        zone = str(user.profile.timezone or "UTC") if getattr(user, "profile", None) else "UTC"
    except Exception:
        zone = "UTC"
    if django_timezone.is_naive(value):
        from datetime import timezone as datetime_timezone
        value = django_timezone.make_aware(value, datetime_timezone.utc)
    try:
        return django_timezone.localtime(value, ZoneInfo(zone)).strftime("%Y-%m-%d %H:%M")
    except Exception:
        return django_timezone.localtime(value).strftime("%Y-%m-%d %H:%M")


def _digest_ledger_summary(row):
    """Return the small history-list receipt summary, never the full ledger.

    The history endpoint is already owner-scoped; this summary deliberately
    exposes only counters that a reader needs to see in the list.  The full
    receipt (run id, owner scope, attempts, budget events) stays on the detail
    endpoint's options.ledger payload.
    """
    ledger = (row.options or {}).get("ledger")
    if not isinstance(ledger, dict) or not ledger:
        return False, None
    tokens = ledger.get("tokens") or {}
    actual = ledger.get("actual") or {}
    attempts = ledger.get("attempts") or []
    usage_counts = tokens.get("usage_counts") or {}
    reported_count = usage_counts.get("reported")
    if reported_count is None:
        reported_count = sum(
            1 for attempt in attempts
            if isinstance(attempt, dict) and attempt.get("usage_source") == "provider"
        )
    reported_count = int(reported_count or 0)
    actual_requests = actual.get("attempts")
    if actual_requests is None:
        actual_requests = len(attempts)
    actual_requests = int(actual_requests or 0)
    cache_hit = bool(ledger.get("cache_hit"))
    reported_known = reported_count > 0 or (cache_hit and actual_requests == 0)
    reported = tokens.get("reported") or {}
    return True, {
        "run_id": ledger.get("run_id") or "",
        "status": ledger.get("status") or "",
        "actual_requests": actual_requests,
        "cache_hit": cache_hit,
        "reported_tokens": int(reported.get("total") or 0) if reported_known else None,
        "reported_known": reported_known,
        "unknown_cost": bool(tokens.get("unknown_cost")),
    }


@ajax_login_required
@json.json_view
def ai_digest_history(request):
    try:
        limit = int(request.GET.get("limit", 100))
    except (TypeError, ValueError):
        limit = 100
    limit = max(1, min(limit, 100))
    kind = (request.GET.get("kind") or "").strip()
    rows = AIDigest.objects.filter(user=request.user, parent__isnull=True)
    if kind == "research":
        rows = rows.filter(input_kind="research")
    else:
        # The digest history is a reader's digest archive; research questions
        # have their own tab and should not crowd it.
        rows = rows.exclude(input_kind="research")
    rows = list(rows[:limit])
    feed_ids = set()
    for row in rows:
        feed_ids.update(row.feed_ids or [])
    titles_by_feed = {}
    if feed_ids:
        from apps.rss_feeds.models import Feed

        titles_by_feed = dict(
            Feed.objects.filter(pk__in=list(feed_ids)).values_list("pk", "feed_title")
        )
    digests = []
    for row in rows:
        has_ledger, ledger_summary = _digest_ledger_summary(row)
        titles = [titles_by_feed.get(fid) or str(fid) for fid in (row.feed_ids or [])]
        question = (row.options or {}).get("question", "")
        digests.append({
            "id": row.pk,
            "created_at": row.created_at.isoformat(),
            "created_at_local": _local_digest_time(request.user, row.created_at),
            "window_hours": row.window_hours,
            "feed_count": len(row.feed_ids or []),
            "story_count": row.story_count,
            "status": row.status,
            "partial": bool((row.options or {}).get("partial")),
            "error": row.error,
            "progress_done": row.progress_done,
            "progress_total": row.progress_total,
            "cancel_requested": row.cancel_requested,
            "model_name": row.model_name,
            "input_kind": row.input_kind,
            "question": question,
            "name": question or (titles[0] if titles else ""),
            "feed_title": titles[0] if titles else "",
            "feed_titles": titles[:8],
            "run_id": (ledger_summary or {}).get("run_id") or "",
            "schema_version": int((row.options or {}).get("schema_version") or (
                2 if (row.options or {}).get("digest_mode") in ("full", "fast") else 1
            )),
            "digest_mode": (row.options or {}).get("digest_mode") or "legacy",
            "coverage": (row.options or {}).get("coverage") or {},
            "has_items": bool((row.options or {}).get("items")),
            "has_ledger": has_ledger,
            "ledger_summary": ledger_summary,
        })
    return dict(code=1, digests=digests)


@ajax_login_required
@json.json_view
def ai_digest_cancel(request, digest_id):
    """Ask a queued or running digest to stop between batches.

    A model call already in flight still completes and may still be billed; the
    flag stops the remaining batches, which is the only cancellation a remote
    provider can honour.
    """
    if request.method != "POST":
        return dict(code=-1, message="cancelling a digest takes a POST")
    try:
        digest = AIDigest.objects.get(pk=digest_id, user=request.user)
    except AIDigest.DoesNotExist:
        return dict(code=-1, message="that digest is not available")

    if digest.status in ("done", "error", "cancelled"):
        return dict(code=-1, message="that digest already finished", status=digest.status)
    if digest.status == "pending":
        updated = AIDigest.objects.filter(pk=digest.pk, status="pending").update(
            status="cancelled", cancel_requested=True, error="cancelled before it started"
        )
        if updated:
            return dict(code=1, digest_id=digest.pk, status="cancelled")
        digest.refresh_from_db()
        if digest.status in ("done", "error", "cancelled"):
            return dict(code=-1, message="that digest already finished", status=digest.status)
    updated = AIDigest.objects.filter(
        pk=digest.pk, status="running", cancel_requested=False
    ).update(cancel_requested=True)
    if not updated:
        return dict(code=-1, message="that digest is no longer running", status=digest.status)
    return dict(code=1, digest_id=digest.pk, status="cancelling")


@ajax_login_required
@json.json_view
def ai_digest_retry(request, digest_id):
    """Re-queue a failed, cancelled or expired digest as a fresh background job."""
    if request.method != "POST":
        return dict(code=-1, message="retrying a digest takes a POST")
    try:
        digest = AIDigest.objects.get(pk=digest_id, user=request.user)
    except AIDigest.DoesNotExist:
        return dict(code=-1, message="that digest is not available")

    if not _ai_worker_enabled():
        return _ai_worker_disabled_response(digest)

    if digest.status == "running" and digest.lease_expires_at:
        from django.utils import timezone

        if digest.lease_expires_at > timezone.now():
            return dict(code=-1, message="that digest is still running", status="running")

    allowed_statuses = ["error", "cancelled"]
    if digest.status == "running":
        allowed_statuses.append("running")
    updated = AIDigest.objects.filter(
        pk=digest.pk, status__in=allowed_statuses
    ).update(
        status="pending",
        error="",
        cancel_requested=False,
        lease_owner="",
        lease_expires_at=None,
        progress_done=0,
        progress_total=0,
    )
    if not updated:
        digest.refresh_from_db()
        return dict(code=-1, message="that digest changed state; refresh and retry", status=digest.status)
    if (digest.options or {}).get("stream"):
        digest_stream.clear(digest.pk)
        digest_stream.publish(digest.pk, {
            "type": "accepted", "digest_id": digest.pk, "status": "pending",
            "story_count": digest.story_count,
            "feed_count": len(digest.feed_ids or []),
            "window_hours": digest.window_hours,
        })
    from apps.reader.tasks import TaskAIDigest

    TaskAIDigest.delay(digest.pk)
    return dict(code=1, digest_id=digest.pk, status="pending")


@ajax_login_required
@json.json_view
def ai_digest_items(request, digest_id):
    """Paginated v2 per-article list; pagination never starts generation."""
    try:
        digest = AIDigest.objects.get(pk=digest_id, user=request.user)
    except AIDigest.DoesNotExist:
        return dict(code=-1, message="that digest is not available")
    if request.method != "GET":
        return dict(code=-1, message="digest items are read with GET")
    data = digest.summary_dict()
    items = data.get("items") or []
    status = (request.GET.get("status") or "").strip()
    if status:
        items = [item for item in items if item.get("status") == status]
    feed_id = request.GET.get("feed_id")
    if feed_id:
        try:
            feed_value = int(feed_id)
        except (TypeError, ValueError):
            feed_value = None
        if feed_value is not None:
            items = [item for item in items if item.get("feed_id") == feed_value]
    try:
        page = max(1, int(request.GET.get("page") or 1))
    except (TypeError, ValueError):
        page = 1
    try:
        page_size = int(request.GET.get("page_size") or request.GET.get("per_page") or 50)
    except (TypeError, ValueError):
        page_size = 50
    page_size = max(1, min(page_size, 200))
    total = len(items)
    start = (page - 1) * page_size
    page_items = items[start:start + page_size]
    return dict(
        code=1,
        digest_id=digest_id,
        items=page_items,
        total=total,
        page=page,
        page_size=page_size,
        has_next=start + len(page_items) < total,
        has_previous=page > 1,
        schema_version=data.get("schema_version", 1),
        digest_mode=data.get("digest_mode", "legacy"),
        coverage=data.get("coverage") or {},
    )


@ajax_login_required
@json.json_view
def ai_digest_detail(request, digest_id):
    try:
        digest = AIDigest.objects.get(pk=digest_id, user=request.user)
    except AIDigest.DoesNotExist:
        return dict(code=-1, message="that digest is not available")
    if request.method == "DELETE":
        digest.delete()
        return dict(code=1, deleted=digest_id)
    return dict(code=1, digest=digest.summary_dict())


# ---------------------------------------------------------------------------
# Streaming
# ---------------------------------------------------------------------------
#
# The blocking endpoints above stay for the celery path and for clients that do not
# stream. The page itself uses these: a reader watching a 40 second digest wants to
# see the text arrive instead of a spinner.


def _sse(payload, seq=None):
    lines = []
    if seq is not None:
        lines.append("id: %s" % seq)
    lines.append("data: " + jsonlib.dumps(payload, ensure_ascii=False))
    return "\n".join(lines) + "\n\n"


def _stream(events):
    response = StreamingHttpResponse(events, content_type="text/event-stream")
    response["Cache-Control"] = "no-cache, no-store"
    # GZipMiddleware compresses text/event-stream and can hold the first chunks
    # until its buffer fills. SSE must stay uncompressed end to end.
    response["Content-Encoding"] = "identity"
    # openresty sits in front of the app; without this it buffers the whole stream
    # and the page sees one chunk at the end.
    response["X-Accel-Buffering"] = "no"
    return response


CLIENT_JOB_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,80}$")
CLIENT_JOB_WAIT_SECONDS = 6.0
# The worker flips the digest status to terminal before it writes the run ledger
# and publishes its own terminal event. The stream waits this long for that
# event before it synthesises one from the database row.
TERMINAL_EVENT_GRACE_SECONDS = 2.0


def _client_job_fingerprint(payload):
    """Stable request identity for one client job, ignoring one-time tokens."""
    if not isinstance(payload, dict):
        return ""
    feed_ids = payload.get("feed_ids")
    if isinstance(feed_ids, list):
        feed_ids = sorted({
            item for item in feed_ids if isinstance(item, int) and not isinstance(item, bool)
        })
    # Fingerprint the same normalized contract the preview and scheduler use.
    # Raw options would treat {"depth":"fast"} and {"digest_mode":"fast"} as
    # different jobs even though both select the same bounded sample.
    options = _options(payload, len(feed_ids or []))
    body = {
        "feed_ids": feed_ids,
        "options": options,
        "window_hours": payload.get("window_hours"),
        "since": payload.get("since"),
        "until": payload.get("until"),
        "refresh": bool(payload.get("refresh")),
        "language": payload.get("language") or options.get("language") or "",
        "output_language": payload.get("output_language") or "",
    }
    raw = jsonlib.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _find_client_job(user, client_job_id):
    if not client_job_id:
        return None
    return (
        AIDigest.objects.filter(
            user=user, input_kind="feed", options__client_job_id=client_job_id
        ).order_by("-pk").first()
    )


@contextmanager
def _generation_db_lock(user_id, client_job_id):
    """Serialize the durable lookup-and-create step for one client job.

    PostgreSQL uses a transaction-scoped advisory lock keyed by user and job, so
    different jobs remain independent. Other databases fall back to locking the
    owner row; that is coarser but still prevents a second paid job.
    """
    if connection.vendor == "postgresql":
        digest = hashlib.sha256(("%s:%s" % (user_id, client_job_id)).encode("utf-8")).digest()
        key = int.from_bytes(digest[:8], "big", signed=True)
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_xact_lock(%s)", [key])
            yield
    else:
        with transaction.atomic():
            get_user_model().objects.select_for_update().get(pk=user_id)
            yield


def _enqueue_digest_job(digest_id):
    """Enqueue one durable job; a duplicate delivery is harmless to the worker."""
    try:
        from apps.reader.tasks import TaskAIDigest

        TaskAIDigest.delay(digest_id)
        return True
    except Exception:
        logger.exception("could not enqueue streamed digest %s", digest_id)
        AIDigest.objects.filter(pk=digest_id, status="pending").update(
            status="error", error="could not start the background worker"
        )
        digest_stream.publish(digest_id, {
            "type": "failed", "digest_id": digest_id, "status": "error",
            "message": _("the digest could not start"),
        })
        return False


def _existing_client_response(request, digest, fingerprint):
    """Reuse one durable job, rejecting a conflicting request on the same id."""
    options = dict(digest.options or {})
    saved = options.get("client_job_fingerprint")
    if saved and saved != fingerprint:
        def conflict():
            yield _sse({
                "type": "failed", "stage": "error", "code": -1,
                "message": _("this digest job was already started with different settings"),
            })
        return _stream(conflict())
    if not saved:
        # Jobs created before R29 only stored client_job_id. Reuse the durable
        # row (never a second paid call) and record its identity from now on.
        options["client_job_fingerprint"] = fingerprint
        AIDigest.objects.filter(pk=digest.pk).update(options=options)
    if digest.status == "pending" and digest.started_at is None:
        # Recover the narrow create/commit -> first enqueue crash window. A
        # duplicate Celery delivery is filtered by the worker's lease claim.
        _enqueue_digest_job(digest.pk)
    return _stream(_digest_event_generator(digest.pk, request.user.pk, 0))


@ajax_login_required
def ai_digest_stream(request):
    """Create a durable digest job and subscribe to its real event stream.

    The provider call belongs to the Celery worker. This request only creates the
    job and follows its Redis event log. A client_job_id is idempotent: the
    durable AIDigest row is authoritative, while a unique-owner cache lock keeps
    the common path fast and serializes the lookup-and-create step.
    """
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])

    try:
        payload = jsonlib.loads(request.body.decode("utf-8") or "{}")
    except (UnicodeDecodeError, ValueError):
        payload = {}
    if not isinstance(payload, dict):
        payload = {}

    def failed(message, code=-1):
        def events():
            yield _sse({
                "type": "failed", "stage": "error", "code": code,
                "message": message,
            })
        return _stream(events())

    try:
        _options(payload, 1, strict=True)
    except ScopeError as exc:
        return failed(str(exc))

    raw_job = payload.get("client_job_id")
    client_job_id = ""
    if raw_job not in (None, ""):
        if not isinstance(raw_job, str) or not CLIENT_JOB_RE.match(raw_job):
            return failed(_("that digest job id is not valid"))
        client_job_id = raw_job

    fingerprint = _client_job_fingerprint(payload)
    cache = None
    cache_key = ""
    lock_key = ""
    lock_owner = ""
    lock_owned = False
    cache_locks = None

    if client_job_id:
        from django.core.cache import cache as django_cache

        from apps.reader import cache_locks as cache_lock_helpers

        cache = django_cache
        cache_locks = cache_lock_helpers
        cache_key = "ai-digest-client:%s:%s" % (request.user.pk, client_job_id)
        lock_key = cache_key + ":lock"
        lock_owner = uuid.uuid4().hex

        existing = _find_client_job(request.user, client_job_id)
        if existing is not None:
            return _existing_client_response(request, existing, fingerprint)
        try:
            existing_id = cache.get(cache_key)
        except Exception:
            existing_id = None
        if existing_id:
            existing = AIDigest.objects.filter(
                pk=existing_id, user=request.user, input_kind="feed"
            ).first()
            if existing is not None:
                return _existing_client_response(request, existing, fingerprint)
            try:
                cache.delete(cache_key)
            except Exception:
                pass

        try:
            lock_owned = cache_locks.acquire(cache, lock_key, lock_owner, 120)
        except Exception:
            lock_owned = False
        if not lock_owned:
            deadline = time.monotonic() + CLIENT_JOB_WAIT_SECONDS
            while time.monotonic() < deadline:
                existing = _find_client_job(request.user, client_job_id)
                if existing is not None:
                    return _existing_client_response(request, existing, fingerprint)
                try:
                    existing_id = cache.get(cache_key)
                except Exception:
                    existing_id = None
                if existing_id:
                    existing = AIDigest.objects.filter(
                        pk=existing_id, user=request.user, input_kind="feed"
                    ).first()
                    if existing is not None:
                        return _existing_client_response(request, existing, fingerprint)
                try:
                    if cache_locks.acquire(cache, lock_key, lock_owner, 120):
                        lock_owned = True
                        break
                except Exception:
                    pass
                time.sleep(0.1)
            if not lock_owned:
                return failed(_("this digest is already starting; retry in a moment"))

    digest = None
    try:
        if client_job_id:
            # Recheck inside the lock: the previous owner may have created the
            # row while this request was waiting for its delayed acquire.
            existing = _find_client_job(request.user, client_job_id)
            if existing is not None:
                return _existing_client_response(request, existing, fingerprint)

            # The advisory lock is held only for durable lookup, prepare, create
            # and mapping. Enqueue happens after commit so the worker can see the
            # row immediately, including in eager test mode.
            with _generation_db_lock(request.user.pk, client_job_id):
                existing = _find_client_job(request.user, client_job_id)
                if existing is not None:
                    return _existing_client_response(request, existing, fingerprint)
                error, ctx = _prepare_digest(request, payload)
                if error:
                    return _stream(_sse_error_events(error))
                if not _ai_worker_enabled():
                    return failed(_("the AI worker is not running; a streaming digest needs it"))
                digest = _create_stream_digest(
                    request, ctx, client_job_id, fingerprint
                )
                if cache is not None:
                    try:
                        cache.set(cache_key, digest.pk, 60 * 60)
                    except Exception:
                        logger.warning("could not cache digest mapping for job %s", client_job_id)
        else:
            error, ctx = _prepare_digest(request, payload)
            if error:
                return _stream(_sse_error_events(error))
            if not _ai_worker_enabled():
                return failed(_("the AI worker is not running; a streaming digest needs it"))
            digest = _create_stream_digest(request, ctx, "", "")

        digest_stream.clear(digest.pk)
        digest_stream.publish(digest.pk, {
            "type": "accepted",
            "digest_id": digest.pk,
            "status": "pending",
            "story_count": digest.story_count,
            "feed_count": len(digest.feed_ids or []),
            "window_hours": digest.window_hours,
        })
        _enqueue_digest_job(digest.pk)
        return _stream(_digest_event_generator(digest.pk, request.user.pk, 0))
    finally:
        if lock_owned and cache is not None and cache_locks is not None:
            cache_locks.release(cache, lock_key, lock_owner)


def _sse_error_events(error):
    def failed():
        yield _sse(dict(error, stage="error", type="failed"))
    return failed()


def _create_stream_digest(request, ctx, client_job_id, fingerprint):
    config = ai_summary.get_config()
    options = dict(ctx["options"])
    options.update({
        "stream": True,
        "client_job_id": client_job_id,
        "coverage": ctx.get("content") or {},
    })
    if ctx.get("estimate"):
        options["plan"] = dict(ctx["estimate"])
    if client_job_id:
        options["client_job_fingerprint"] = fingerprint
    return AIDigest.objects.create(
        user=request.user,
        window_hours=ctx["hours"],
        since=ctx["since"],
        until=ctx["until"],
        feed_ids=list(ctx["feed_ids"]),
        options=options,
        input_kind="feed",
        input_manifest=ctx["manifest"],
        story_count=ctx["total"],
        model_name=config.model or "",
        status="pending",
    )


@ajax_login_required
def ai_research_stream(request):
    """Create a selected-document research job and stream its real answer."""
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])

    try:
        payload = jsonlib.loads(request.body.decode("utf-8") or "{}")
    except (UnicodeDecodeError, ValueError):
        payload = {}
    if not isinstance(payload, dict):
        payload = {}

    def failed(message, code=-1, **extra):
        def events():
            yield _sse(dict({
                "type": "failed", "stage": "error", "code": code, "message": message,
            }, **extra))
        return _stream(events())

    if not ai_summary.is_configured():
        from apps.reader import ai_worker

        state = ai_worker.status()
        return failed(state.get("message") or _("AI summaries are not configured"))
    if not _ai_worker_enabled():
        return failed(_("the AI worker is not running; research needs it"))

    question = payload.get("question")
    if not isinstance(question, str):
        return failed(_("Ask a question between 3 and 500 characters."))
    question = question.strip()
    if not (3 <= len(question) <= 500):
        return failed(_("Ask a question between 3 and 500 characters."))

    if "include_notes" in payload and not isinstance(payload.get("include_notes"), bool):
        return failed(_("include_notes must be true or false."))
    include_notes = payload.get("include_notes") is True

    from apps.reader import research

    parent_id = payload.get("parent_id")
    parent = None
    context = {
        "parent_id": None, "previous_included": False,
        "context_reset": False, "context_reset_reason": "",
    }
    if parent_id not in (None, ""):
        if isinstance(parent_id, bool):
            return failed(_("That research answer is not available."))
        try:
            parent_id = int(parent_id)
        except (TypeError, ValueError):
            return failed(_("That research answer is not available."))
        if parent_id <= 0:
            return failed(_("That research answer is not available."))
        try:
            parent = AIDigest.objects.get(
                pk=parent_id, user=request.user, input_kind="research", status="done"
            )
        except AIDigest.DoesNotExist:
            return failed(_("That research answer is not available."))

    if parent is not None:
        manifest = dict(parent.input_manifest or {})
        groups, stats = research.groups_from_manifest(
            manifest, request.user, include_notes=include_notes
        )
        expected_count = len(manifest.get("story_hashes") or [])
        if stats.get("changed") or stats.get("notes_changed") or stats.get("used", 0) != expected_count:
            return failed(_(
                "The selected documents or your notes changed. Start a new research question to confirm the new scope."
            ))
        if not groups:
            return failed(_("The selected documents are no longer available."))
        context = research.followup_context(parent, include_notes)
        coverage = (parent.options or {}).get("coverage") or _("selected documents")
        selected_count = expected_count
        manifest = research.build_manifest(
            request.user, groups, question, include_notes, stats, context=context
        )
    else:
        selected = payload.get("selected_hashes") or payload.get("hashes") or []
        if not isinstance(selected, list):
            return failed(_("Select at least one document."))
        selected = [value for value in selected if isinstance(value, str) and value.strip()]
        if not selected:
            return failed(_("Select at least one document."))
        if len(selected) > research.MAX_SELECTED:
            return failed(_("Select at most %(count)s documents.") % {"count": research.MAX_SELECTED})
        groups, stats = research.load_selected_groups(
            request.user, selected, include_notes=include_notes
        )
        if not groups:
            return failed(_("None of the selected documents are available to this account."))
        manifest = research.build_manifest(
            request.user, groups, question, include_notes, stats, context=context
        )
        coverage = _("selected documents")
        selected_count = len(manifest.get("story_hashes") or [])

    total = sum(len(group["stories"]) for group in groups)
    if not total:
        return failed(_("The selected documents have no readable text."))

    from django.core.cache import cache

    client_job_id = str(payload.get("client_job_id") or "")[:80]
    if client_job_id:
        idempotency = hashlib.sha256(jsonlib.dumps({
            "question": question,
            "parent_id": parent.pk if parent else None,
            "selected": sorted(manifest.get("story_hashes") or []),
            "include_notes": include_notes,
            "refresh": bool(payload.get("refresh")),
            "manifest_key": ai_inputs.manifest_key(manifest),
            "context_version": research.CONTEXT_VERSION,
            "notes_fingerprints": (manifest.get("filters") or {}).get("notes_fingerprints") or {},
        }, sort_keys=True).encode("utf-8")).hexdigest()[:24]
        cache_key = "ai-research-client:%s:%s:%s" % (
            request.user.pk, client_job_id, idempotency
        )
        existing_id = cache.get(cache_key)
        if existing_id:
            existing = AIDigest.objects.filter(
                pk=existing_id, user=request.user, input_kind="research"
            ).first()
            if existing is not None:
                return _stream(_digest_event_generator(existing.pk, request.user.pk, 0))

    refresh = bool(payload.get("refresh"))
    duplicate = None if refresh else _active_duplicate(request.user, "research", manifest)
    if duplicate:
        return _stream(_digest_event_generator(duplicate.pk, request.user.pk, 0))

    cooldown = getattr(django_settings, "AI_DIGEST_COOLDOWN_SECONDS", 20)
    cooldown_key = "ai-research-cooldown:%s" % request.user.pk
    if cooldown and not cache.add(cooldown_key, 1, cooldown):
        return failed(_("one question at a time, try again shortly"), retry_after=cooldown)

    config = ai_summary.get_config()
    output_limit = int(config.max_tokens or 0)
    budget_hint = ""
    if output_limit and output_limit < 3000:
        budget_hint = _(
            "The AI output limit is %(limit)s tokens; a long answer may stop early."
        ) % {"limit": output_limit}
    digest = AIDigest.objects.create(
        user=request.user,
        window_hours=0,
        since=_now() - timedelta(days=3650),
        until=_now(),
        feed_ids=[group["feed_id"] for group in groups],
        options={
            "question": question,
            "coverage": coverage,
            "include_notes": include_notes,
            "scope": "research",
            "parent_id": parent.pk if parent else None,
            "context_notes_included": bool(include_notes),
            "context_reset": bool(context.get("context_reset")),
            "context_reset_reason": context.get("context_reset_reason") or "",
            "previous_included": bool(context.get("previous_included")),
            "notes_policy": research.NOTES_POLICY_VERSION,
            "selection": stats,
            "selected_count": selected_count,
            "stream": True,
            "client_job_id": client_job_id,
            "refresh": refresh,
            "length": "brief",
            "output_limit": output_limit,
            "budget_hint": budget_hint,
            **output_language_options(request, payload),
        },
        input_kind="research",
        input_manifest=manifest,
        story_count=total,
        model_name=config.model or "",
        status="pending",
    )
    if client_job_id:
        cache.set(cache_key, digest.pk, 60 * 60)
    digest_stream.clear(digest.pk)
    digest_stream.publish(digest.pk, {
        "type": "accepted",
        "digest_id": digest.pk,
        "status": "pending",
        "story_count": total,
        "feed_count": len(groups),
        "coverage": coverage,
        "selection": stats,
        "include_notes": include_notes,
        "context_reset": bool(context.get("context_reset")),
        "context_reset_reason": context.get("context_reset_reason") or "",
        "output_limit": output_limit,
        "budget_hint": budget_hint,
        "window_hours": 0,
    })
    try:
        from apps.reader.tasks import TaskAIDigest

        TaskAIDigest.delay(digest.pk)
    except Exception:
        logger.exception("could not enqueue research %s", digest.pk)
        AIDigest.objects.filter(pk=digest.pk, status="pending").update(
            status="error", error="could not start the background worker"
        )
        digest_stream.publish(digest.pk, {
            "type": "failed", "digest_id": digest.pk, "status": "error",
            "message": _("the research question could not start"),
        })
    return _stream(_digest_event_generator(digest.pk, request.user.pk, 0))


def _digest_event_generator(digest_id, user_id, after=0):
    """Replay events after a cursor, then follow the worker to a terminal state.

    Heartbeats are SSE comments, not progress.  A trimmed buffer produces one
    authoritative snapshot with reset=True; a normal reconnect replays only
    events newer than the cursor and never calls the provider.
    """
    cursor = max(0, int(after or 0))
    last_heartbeat = time.monotonic()
    while True:
        digest = AIDigest.objects.filter(pk=digest_id, user_id=user_id).first()
        if digest is None:
            yield _sse({"type": "failed", "stage": "error", "code": -1,
                        "message": _("that digest is not available")})
            return
        events, first_seq, last_seq, running = digest_stream.read_after_state(digest_id, cursor)
        if (first_seq and cursor < first_seq - 1) or (not events and last_seq > cursor):
            snapshot = dict(digest_stream.snapshot(digest, text=running), reset=True)
            snapshot["seq"] = max(cursor, last_seq, first_seq - 1)
            yield _sse(snapshot, seq=snapshot["seq"] or None)
            cursor = max(cursor, snapshot["seq"])
            continue
        for event in events:
            cursor = max(cursor, int(event.get("seq") or 0))
            yield _sse(event, seq=event.get("seq"))
        if digest.status in ("done", "error", "cancelled"):
            terminal = digest_stream.terminal_event(digest)
            if terminal is not None and not any(
                event.get("type") == terminal["type"] for event in events
            ):
                # The status flips to terminal inside finish_digest, before the
                # worker writes options["ledger"] and publishes its completed
                # event. Wait for that published event so a live stream never
                # renders a receipt-less completion for a run whose ledger is
                # already being written.
                deadline = time.monotonic() + TERMINAL_EVENT_GRACE_SECONDS
                while time.monotonic() < deadline:
                    time.sleep(0.15)
                    more, _first, _last, _text = digest_stream.read_after_state(digest_id, cursor)
                    if more:
                        for event in more:
                            cursor = max(cursor, int(event.get("seq") or 0))
                            yield _sse(event, seq=event.get("seq"))
                        if any(event.get("type") == terminal["type"] for event in more):
                            return
                    digest = AIDigest.objects.filter(pk=digest_id, user_id=user_id).first()
                    if digest is None:
                        return
                terminal = digest_stream.terminal_event(digest)
                if terminal is not None:
                    yield _sse(terminal, seq=cursor or None)
            return
        if not events:
            now = time.monotonic()
            if now - last_heartbeat >= 10:
                yield ": keep-alive\n\n"
                last_heartbeat = now
        time.sleep(0.15)


@ajax_login_required
def ai_digest_events(request, digest_id):
    """Owner-scoped reconnect/subscribe endpoint for a durable digest job."""
    if request.method != "GET":
        return HttpResponseNotAllowed(["GET"])
    digest = AIDigest.objects.filter(pk=digest_id, user=request.user).first()
    if digest is None:
        def missing():
            yield _sse({"type": "failed", "stage": "error", "code": -1,
                        "message": _("that digest is not available")})
        return _stream(missing())
    try:
        after = int(request.GET.get("after") or request.headers.get("Last-Event-ID") or 0)
    except (TypeError, ValueError):
        after = 0
    return _stream(_digest_event_generator(digest.pk, request.user.pk, after))


@ajax_login_required
def ai_digest_source_stream(request):
    """Per-source detail, streamed so the expanded row fills in as it is written."""
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])
    if not ai_summary.is_configured():
        def missing():
            yield _sse({"stage": "error", "code": -1, "message": _("AI summaries are not configured")})
        return _stream(missing())

    try:
        payload = jsonlib.loads(request.body.decode("utf-8") or "{}")
    except (UnicodeDecodeError, ValueError):
        payload = {}
    if not isinstance(payload, dict):
        payload = {}

    digest_id = payload.get("digest_id")
    feed_id = payload.get("feed_id")
    try:
        digest = AIDigest.objects.get(pk=digest_id, user=request.user)
    except (AIDigest.DoesNotExist, TypeError, ValueError):
        def unavailable():
            yield _sse({"stage": "error", "code": -1, "message": _("that digest is not available")})
        return _stream(unavailable())

    if not isinstance(feed_id, int) or feed_id not in (digest.feed_ids or []):
        def not_included():
            yield _sse({"stage": "error", "code": -1, "message": _("that feed is not part of this digest")})
        return _stream(not_included())

    options = digest.options or {}
    if digest.input_manifest:
        groups, _stats = ai_inputs.groups_from_manifest(digest.input_manifest, request.user)
        stories = next(
            (group["stories"] for group in groups if group["feed_id"] == feed_id), []
        )
    else:
        # Older/imported digests may not have stored window edges. Never pass
        # None into a date filter: derive the same bounded window the digest
        # used so an existing source can still be expanded without a new call.
        until = digest.until or digest.created_at or timezone.now()
        since = digest.since or (until - timedelta(hours=digest.window_hours or 24))
        picks = _pick_stories(
            request.user.pk,
            [feed_id],
            since,
            until,
            options.get("per_feed") or 0,
            options.get("unread_only", False),
        )
        stories = picks.get(feed_id) or []
    if not stories:
        def empty():
            yield _sse({"stage": "error", "code": -1, "message": _("no stories for that feed any more")})
        return _stream(empty())

    from apps.rss_feeds.models import Feed

    feed = Feed.objects.filter(pk=feed_id).first()
    title = (feed.feed_title if feed else "") or str(feed_id)
    label = _window_label(digest.window_hours)
    key = "%s:%s:%s" % (
        request.user.pk,
        feed_id,
        "%s:%s" % (
            ai_inputs.manifest_key(digest.input_manifest) or digest.pk,
            ai_summary.digest_key([], digest.window_hours, None, None, ai_summary.cache_identity()),
        ),
    )
    refresh = bool(payload.get("refresh"))

    def events():
        yield _sse({"stage": "start", "feed_id": feed_id, "title": title, "count": len(stories)})
        try:
            for event in ai_summary.summarize_source_stream(
                title, stories, label, key, refresh=refresh,
                language=(digest.options or {}).get("output_language"),
            ):
                yield _sse(event)
        except ai_summary.AISummaryError as err:
            yield _sse({"stage": "error", "code": err.code, "message": _(err.message)})
        except Exception:
            logger.exception("digest source stream failed for digest %s", digest_id)
            yield _sse({"stage": "error", "code": -1, "message": _("the summary failed")})

    return _stream(events())

def _active_duplicate(user, kind, manifest):
    """Return an in-flight task with the same authorized input, if one exists."""
    wanted = ai_inputs.manifest_key(manifest)
    if not wanted:
        return None
    rows = AIDigest.objects.filter(
        user=user, input_kind=kind, status__in=("pending", "running")
    ).only("pk", "status", "input_manifest", "story_count").order_by("-pk")[:20]
    for row in rows:
        if ai_inputs.manifest_key(row.input_manifest) == wanted:
            return row
    return None


@ajax_login_required
@json.json_view
def ai_scope_digest(request):
    """Generate a digest for one topic or one event, from a fixed article set.

    The feed picker is not involved: the scope comes from a SavedSearch or an
    EventCluster, and both are resolved with the same visibility rules as the
    page the reader is looking at.
    """
    if request.method != "POST":
        return dict(code=-1, message="a digest takes a POST")
    if not ai_summary.is_configured():
        return dict(code=-1, message=_("AI summaries are not configured"))

    try:
        payload = jsonlib.loads(request.body.decode("utf-8") or "{}")
    except (UnicodeDecodeError, ValueError):
        return dict(code=-1, message="malformed request body")
    if not isinstance(payload, dict):
        return dict(code=-1, message="malformed request body")

    kind = payload.get("kind")
    if kind not in ("topic", "event"):
        return dict(code=-1, message="kind must be topic or event")

    from apps.reader.models import EventClusterMember, SavedSearch
    from apps.reader.views.saved_searches import _topic_feed_ids

    groups = []
    filters = {}
    cluster_id = None
    topic_id = None
    hours = 72
    if kind == "topic":
        try:
            topic_id = int(payload.get("topic_id"))
        except (TypeError, ValueError):
            return dict(code=-1, message="topic_id is required")
        saved = SavedSearch.objects.filter(
            pk=topic_id, user=request.user, kind=SavedSearch.KIND_TOPIC
        ).first()
        if saved is None:
            return dict(code=-1, message="that topic is not available")
        if not saved.active:
            return dict(code=-1, message="activate this topic before generating a brief")
        feed_ids = _topic_feed_ids(saved, request.user)
        if not feed_ids:
            return dict(code=-1, message="this topic has no subscribed sources")
        from apps.rss_feeds.models import Feed

        stories = Feed.find_feed_stories(
            list(feed_ids), saved.query, order="newest", offset=0, limit=30, user=request.user
        )
        hashes = [story.get("story_hash") for story in stories if story.get("story_hash")]
        groups, _stats = ai_inputs.groups_from_hashes(request.user, hashes, feed_ids)
        filters = {"query": saved.query, "scope": saved.scope, "hours": 72}
        hours = 72
        if not groups:
            return dict(code=-1, message="no stories match this topic right now")
    else:
        story_hash = (payload.get("story_hash") or "").strip()
        member = (
            EventClusterMember.objects.filter(story_hash=story_hash)
            .select_related("cluster")
            .first()
        )
        if member is None or member.story_feed_id not in ai_inputs.allowed_feeds(request.user):
            return dict(code=-1, message="that event is not available")
        from apps.reader.event_visibility import visible_clusters

        visible = visible_clusters(
            request.user,
            [member.cluster],
            hours=72,
            feed_ids=ai_inputs.allowed_feeds(request.user),
        ).get(member.cluster.pk)
        if visible is None or len(visible["items"]) < 2 or visible["source_count"] < 2:
            return dict(code=-1, message="that event needs at least two sources")
        clusters = sorted(visible["items"], key=lambda pair: pair[1].story_date or pair[0].added_at)
        groups = []
        by_feed = {}
        titles = {}
        from apps.rss_feeds.models import Feed

        for _member, story in clusters:
            by_feed.setdefault(story.story_feed_id, []).append(story)
        titles = dict(Feed.objects.filter(pk__in=by_feed).values_list("pk", "feed_title"))
        groups = [
            {"feed_id": feed_id, "title": titles.get(feed_id) or str(feed_id), "stories": stories}
            for feed_id, stories in by_feed.items()
        ]
        cluster_id = member.cluster_id
        filters = {"hours": 72}

    total = sum(len(group["stories"]) for group in groups)
    if not total:
        return dict(code=-1, message="no authorized reports for this scope")

    until = _now()
    if kind == "topic":
        # A topic query is not required to carry a date filter. Anchor the
        # manifest to the oldest selected report instead of silently dropping
        # matches older than the event window.
        dates = [
            story.story_date
            for group in groups
            for story in group["stories"]
            if getattr(story, "story_date", None)
        ]
        since = min(dates) if dates else until
    else:
        since = until - timedelta(hours=hours)
    manifest = ai_inputs.from_groups(
        kind,
        request.user,
        groups,
        since,
        until,
        filters=filters,
        cluster_id=cluster_id,
        topic_id=topic_id,
        matched_count=len(stories) if kind == "topic" else None,
        selection_limit=30 if kind == "topic" else None,
    )
    key_options = dict(filters)
    key_options["input_kind"] = kind
    key_options["manifest"] = manifest["story_hashes"]
    key_options["manifest_key"] = ai_inputs.manifest_key(manifest)
    key_options.update(ai_summary.cache_identity())
    key = ai_summary.digest_key(
        [group["feed_id"] for group in groups], hours, None, None, key_options
    )
    user_key = "%s:%s" % (request.user.pk, key)

    from django.core.cache import cache

    cooldown = getattr(django_settings, "AI_DIGEST_COOLDOWN_SECONDS", 20)
    cooldown_key = "ai-digest-cooldown:%s" % request.user.pk
    if cooldown and not cache.add(cooldown_key, 1, cooldown):
        return dict(code=-1, message="one digest at a time, try again shortly", retry_after=cooldown)

    refresh = bool(payload.get("refresh"))
    duplicate = None if refresh else _active_duplicate(request.user, kind, manifest)
    if duplicate:
        return dict(code=1, digest_id=duplicate.pk, status=duplicate.status,
                    coalesced=True, story_count=duplicate.story_count)
    background = total > SYNC_STORY_LIMIT or bool(getattr(django_settings, "AI_SCOPE_BACKGROUND", True))
    config = ai_summary.get_config()
    digest = AIDigest.objects.create(
        user=request.user,
        window_hours=hours,
        since=since,
        until=until,
        feed_ids=[group["feed_id"] for group in groups],
        options={**filters, "length": "brief", "refresh": refresh, **output_language_options(request, payload)},
        input_kind=kind,
        input_manifest=manifest,
        story_count=total,
        model_name=config.model or "",
        status="pending" if background else "running",
    )
    if background and not _ai_worker_enabled():
        return _ai_worker_disabled_response(digest)
    if background:
        from apps.reader.tasks import TaskAIDigest

        TaskAIDigest.delay(digest.pk)
        return dict(
            code=1,
            digest_id=digest.pk,
            status="pending",
            input_kind=kind,
            story_count=total,
            source_count=len(groups),
            input_truncated=manifest["truncated"],
        )
    try:
        return finish_digest(
            digest, groups, _window_label(hours), key, refresh=refresh, progress=None
        )
    except ai_summary.AISummaryError as error:
        AIDigest.objects.filter(pk=digest.pk, status="running").update(
            status="error", error=error.message[:250]
        )
        return dict(code=error.code, message=_(error.message))


@ajax_login_required
@json.json_view
def ai_ask(request):
    """One bounded, cited answer over the reader's own subscriptions.

    The MVP deliberately uses the existing search and digest plumbing instead of
    a vector store: resolve a scope, retrieve a small candidate set, freeze it in
    a manifest, then answer from that set with the normal AI worker and budget.
    """
    if request.method != "POST":
        return dict(code=-1, message="a question takes a POST")
    if not ai_summary.is_configured():
        from apps.reader import ai_worker

        state = ai_worker.status()
        return dict(code=-1, message=state.get("message") or _("AI summaries are not configured"))

    try:
        payload = jsonlib.loads(request.body.decode("utf-8") or "{}")
    except (UnicodeDecodeError, ValueError):
        return dict(code=-1, message="malformed request body")
    if not isinstance(payload, dict):
        return dict(code=-1, message="malformed request body")
    question = (payload.get("question") or "").strip()
    if not (3 <= len(question) <= 500):
        return dict(code=-1, message="ask a question between 3 and 500 characters")

    scope = payload.get("scope") if isinstance(payload.get("scope"), dict) else {"kind": "all"}
    kind = scope.get("kind") or "all"
    if kind not in ("all", "feed", "folder", "topic", "event"):
        return dict(code=-1, message="unknown question scope")
    try:
        hours = int(payload.get("hours") or 72)
    except (TypeError, ValueError):
        hours = 72
    hours = 24 if hours <= 24 else (168 if hours > 72 else 72)
    until = _now()
    since = until - timedelta(hours=hours)

    from apps.reader.models import EventClusterMember, SavedSearch
    from apps.reader.views.saved_searches import _folder_feed_ids, _topic_feed_ids
    from apps.rss_feeds.models import Feed

    allowed = ai_inputs.allowed_feeds(request.user)
    feed_ids = set()
    query = _question_query(question)
    event_hashes = []
    coverage = "your subscriptions"
    if kind == "feed":
        try:
            feed_id = int(scope.get("feed_id"))
        except (TypeError, ValueError):
            return dict(code=-1, message="feed_id is required")
        if feed_id not in allowed:
            return dict(code=-1, message="that feed is not in your subscriptions")
        feed_ids = {feed_id}
        coverage = "one subscribed feed"
    elif kind == "folder":
        folder = (scope.get("folder") or "").strip()
        if not folder:
            return dict(code=-1, message="folder is required")
        feed_ids = allowed & _folder_feed_ids(request.user, folder)
        if not feed_ids:
            return dict(code=-1, message="that folder has no subscribed feeds")
        coverage = "one folder"
    elif kind == "topic":
        try:
            topic_id = int(scope.get("topic_id"))
        except (TypeError, ValueError):
            return dict(code=-1, message="topic_id is required")
        saved = SavedSearch.objects.filter(
            pk=topic_id, user=request.user, kind=SavedSearch.KIND_TOPIC, active=True
        ).first()
        if saved is None:
            return dict(code=-1, message="that topic is not available")
        feed_ids = _topic_feed_ids(saved, request.user)
        topic_query = (saved.query or "").strip()
        query = " ".join(part for part in (topic_query, query) if part).strip()
        coverage = "the topic “%s”" % saved.name
    elif kind == "event":
        story_hash = (scope.get("story_hash") or "").strip()
        member = (
            EventClusterMember.objects.filter(story_hash=story_hash)
            .select_related("cluster")
            .first()
        )
        if member is None or member.story_feed_id not in allowed:
            return dict(code=-1, message="that event is not available")
        from apps.reader.event_visibility import visible_clusters

        visible = visible_clusters(request.user, [member.cluster], hours=hours, feed_ids=allowed).get(
            member.cluster.pk
        )
        if visible is None or len(visible["items"]) < 2 or visible["source_count"] < 2:
            return dict(code=-1, message="that event needs at least two sources")
        event_hashes = [story.story_hash for _member, story in visible["items"]]
        feed_ids = {story.story_feed_id for _member, story in visible["items"]}
        coverage = "one cross-source event"
    else:
        feed_ids = allowed
        coverage = "all current subscriptions"

    if not feed_ids:
        return dict(code=-1, message="there are no subscribed sources in that scope")

    if event_hashes:
        groups, stats = ai_inputs.groups_from_hashes(
            request.user, event_hashes, feed_ids, cluster_id=member.cluster_id
        )
        matched_count = len(event_hashes)
        retrieval = "event"
    else:
        if not query:
            return dict(
                code=-1,
                message="The question did not contain searchable terms; try a more specific question.",
                retrieval="no_match",
                window_hours=hours,
            )
        stories = Feed.find_feed_stories(
            list(feed_ids), query, order="newest", offset=0, limit=20,
            user=request.user, since=since, until=until,
        )
        retrieval = "exact"
        terms = query.split()
        for width in (3, 2, 1):
            if stories or len(terms) <= width:
                continue
            stories = Feed.find_feed_stories(
                list(feed_ids), " ".join(terms[:width]), order="newest", offset=0, limit=20,
                user=request.user, since=since, until=until,
            )
            if stories:
                retrieval = "relaxed"
        if not stories:
            return dict(
                code=-1,
                message=_(
                    "No relevant stories were found in the selected time range. "
                    "Try a wider time range or a different source scope."
                ),
                retrieval="no_match",
                window_hours=hours,
                story_count=0,
            )
        hashes = [story.get("story_hash") if isinstance(story, dict) else story for story in stories]
        hashes = [story_hash for story_hash in hashes if story_hash]
        groups, stats = ai_inputs.groups_from_hashes(request.user, hashes, feed_ids)
        matched_count = len(hashes)
    if not groups:
        return dict(
            code=-1,
            message="No authorized stories remain for that question.",
            retrieval="no_match",
            window_hours=hours,
            story_count=0,
        )
    groups, no_content = ai_content.filter_groups(groups)
    if not groups:
        return dict(
            code=-1,
            message=ai_content.no_content_message(ai_content.NO_CONTENT),
            retrieval="no_content",
            window_hours=hours,
            story_count=0,
            no_content_count=no_content,
        )

    manifest = ai_inputs.from_groups(
        "question",
        request.user,
        groups,
        since,
        until,
        filters={
            "question": question,
            "scope": kind,
            "query": query,
            "hours": hours,
            "retrieval": retrieval,
        },
        cluster_id=member.cluster_id if kind == "event" else None,
        topic_id=scope.get("topic_id") if kind == "topic" else None,
        matched_count=matched_count,
        selection_limit=20,
    )
    key_options = {
        "input_kind": "question",
        "question": question,
        "scope": kind,
        "hours": hours,
        "retrieval": retrieval,
        "manifest": manifest["story_hashes"],
        "manifest_key": ai_inputs.manifest_key(manifest),
    }
    key_options.update(ai_summary.cache_identity())
    key = ai_summary.digest_key(list(feed_ids), hours, None, None, key_options)
    user_key = "%s:%s" % (request.user.pk, key)

    from django.core.cache import cache

    cooldown = getattr(django_settings, "AI_DIGEST_COOLDOWN_SECONDS", 20)
    cooldown_key = "ai-ask-cooldown:%s" % request.user.pk
    if cooldown and not cache.add(cooldown_key, 1, cooldown):
        return dict(code=-1, message="one question at a time, try again shortly", retry_after=cooldown)

    total = sum(len(group["stories"]) for group in groups)
    refresh = bool(payload.get("refresh"))
    duplicate = None if refresh else _active_duplicate(request.user, "question", manifest)
    if duplicate:
        return dict(code=1, digest_id=duplicate.pk, status=duplicate.status,
                    coalesced=True, story_count=duplicate.story_count)
    background = total > SYNC_STORY_LIMIT or bool(getattr(django_settings, "AI_SCOPE_BACKGROUND", True))
    config = ai_summary.get_config()
    digest = AIDigest.objects.create(
        user=request.user,
        window_hours=hours,
        since=since,
        until=until,
        feed_ids=list(feed_ids),
        options={
            "question": question,
            "coverage": coverage,
            "scope": kind,
            "hours": hours,
            "retrieval": retrieval,
            "refresh": refresh,
            "length": "brief",
            **output_language_options(request, payload),
        },
        input_kind="question",
        input_manifest=manifest,
        story_count=total,
        model_name=config.model or "",
        status="pending" if background else "running",
    )
    if background and not _ai_worker_enabled():
        return _ai_worker_disabled_response(digest)
    if background:
        from apps.reader.tasks import TaskAIDigest

        TaskAIDigest.delay(digest.pk)
        return dict(
            code=1,
            digest_id=digest.pk,
            status="pending",
            input_kind="question",
            story_count=total,
            source_count=len(groups),
            input_truncated=manifest["truncated"],
        )
    try:
        return finish_question(
            digest,
            groups,
            question,
            coverage,
            key,
            refresh=refresh,
        )
    except ai_summary.AISummaryError as error:
        AIDigest.objects.filter(pk=digest.pk, status="running").update(
            status="error", error=error.message[:250]
        )
        return dict(code=error.code, message=_(error.message))


def _question_query(question):
    """Small keyword query for the existing PostgreSQL search; no extra model call."""
    import re

    text = (question or "").lower()
    # Chinese questions often arrive as one unspaced run.  The search backend
    # applies every term with AND, so keeping the whole sentence makes an
    # otherwise relevant story impossible to match.  Drop the interrogative
    # scaffolding first; the remaining noun phrase is what the reader meant.
    for phrase in (
        "有什么变化", "有哪些变化", "发生了什么", "发生什么", "有什么", "有哪些",
        "什么", "怎么", "如何", "是否", "以及", "关于", "最近", "情况",
        "变化", "进展", "消息", "新闻",
    ):
        text = text.replace(phrase, " ")
    tokens = re.findall(r"[A-Za-z0-9_]{2,}|[\u4e00-\u9fff]{2,}", text)
    stop = {
        "the", "and", "for", "with", "what", "when", "where", "which", "who", "how",
        "does", "did", "are", "was", "were", "from", "that", "this", "about", "any",
        "is", "in", "on", "to", "of", "it", "at", "by", "be", "as", "do", "an",
        "has", "have", "had", "can", "could", "would", "should", "will", "please",
        "say", "says", "said", "explain", "tell", "show", "give",
        "happen", "happened", "happens", "happening",
        "report", "reports", "article", "articles", "story", "stories",
        "news", "item", "items", "document", "documents", "mention", "mentions",
        "cover", "covers", "according",
        "有什么", "什么", "怎么", "哪些", "是否", "以及", "关于", "最近", "情况",
    }
    return " ".join(token for token in tokens if token not in stop)[:200]
