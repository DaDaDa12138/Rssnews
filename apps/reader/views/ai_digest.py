"""Digests over many feeds: the AI summary page in the rail.

The page picks a set of subscriptions and a time window, and this module answers
three questions: which feeds exist (with per-window counts), what the model makes of
them, and what was generated before. Single-story summaries live in views/ai.py; the
prompt and cache helpers live in apps.reader.ai_summary.
"""

import json as jsonlib
from datetime import timedelta
# _base does a wildcard import that brings a module named `logging` into scope, so the
# logger has to be built from an explicitly imported symbol.
from logging import getLogger

from django.conf import settings as django_settings
from django.http import HttpResponseNotAllowed, StreamingHttpResponse
from django.utils import timezone
from django.utils.translation import gettext as _

from ._base import *  # noqa: F401,F403

from apps.reader import ai_summary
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


def _ai_worker_enabled():
    """Whether this deployment actually runs a consumer for the ``ai`` queue."""
    return bool(getattr(django_settings, "AI_WORKER_ENABLED", True))


def _ai_worker_disabled_response(digest=None):
    message = _(
        "AI background jobs are disabled on this server; enable AI_WORKER_ENABLED "
        "or use a window of at most %(limit)s stories."
    ) % {"limit": SYNC_STORY_LIMIT}
    if digest is not None:
        AIDigest.objects.filter(pk=digest.pk).update(status="error", error=message[:250])
    payload = dict(code=-1, message=message, status="error", worker_disabled=True)
    if digest is not None:
        payload["digest_id"] = digest.pk
    return payload


def _window(payload):
    """Return (since, until, hours, label). Presets win over explicit dates."""
    hours = payload.get("window_hours")
    try:
        hours = int(hours)
    except (TypeError, ValueError):
        hours = 24
    hours = max(1, min(hours, MAX_WINDOW_HOURS))

    until = _now()
    since = until - timedelta(hours=hours)
    label = _window_label(hours)
    return since, until, hours, label


def _window_label(hours):
    if hours % 24 == 0:
        days = hours // 24
        return _("the last %(days)s days") % {"days": days} if days > 1 else _("the last 24 hours")
    return _("the last %(hours)s hours") % {"hours": hours}


def _options(payload, n_feeds=1):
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
    length = options.get("length") if options.get("length") in ("brief", "detailed") else "brief"
    return {
        "per_feed": per_feed,
        "max_stories": max_stories,
        "length": length,
        "unread_only": bool(options.get("unread_only", False)),
        "language": options.get("language") if isinstance(options.get("language"), str) else "",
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


def _counts_in_window(feed_ids, since):
    """One grouped query for every feed, instead of a count per feed."""
    if not feed_ids:
        return {}
    from django.db.models import Count

    rows = (
        MStory.objects.filter(story_feed_id__in=list(feed_ids), story_date__gte=since)
        .values("story_feed_id")
        .annotate(n=Count("pk"))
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


def _pick_stories(user_id, feed_ids, since, until, per_feed=0, unread_only=False, max_stories=0):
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
        if reader is not None:
            read_flags = _read_flags(reader, read_key, rows)
            rows = [story for story, is_read in zip(rows, read_flags) if not is_read]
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


def collect_groups(user_id, feed_ids, since, until, options):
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
    )
    titles = dict(Feed.objects.filter(pk__in=list(buckets.keys())).values_list("pk", "feed_title"))
    groups = []
    for feed_id in feed_ids:
        stories = buckets.get(feed_id) or []
        if not stories:
            continue
        groups.append({"feed_id": feed_id, "title": titles.get(feed_id) or str(feed_id), "stories": stories})
    return groups


def _prepare_digest(request, payload):
    """Validate a digest request and collect what it will read.

    Returns (error, ctx): exactly one of them is None. Both the JSON view and the
    streaming view go through here, so they cannot drift apart.
    """
    if not ai_summary.is_configured():
        return dict(code=-1, message="AI summaries are not configured"), None

    if not isinstance(payload, dict):
        return dict(code=-1, message="malformed request body"), None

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

    since, until, hours, label = _window(payload)
    options = _options(payload, len(feed_ids))
    refresh = bool(payload.get("refresh"))

    key = ai_summary.digest_key(feed_ids, hours, None, None, options)
    user_key = "%s:%s" % (request.user.pk, key)

    # The cooldown exists to stop a reader from paying for the same call twice in a
    # row. A cached answer costs nothing, so it is not held to it.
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

    groups = collect_groups(request.user.pk, feed_ids, since, until, options)
    if not groups:
        return dict(code=-1, message="no stories in that window"), None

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
        "total": sum(len(group["stories"]) for group in groups),
    }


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

    config = ai_summary.get_config()
    digest = AIDigest.objects.create(
        user=request.user,
        window_hours=ctx["hours"],
        since=ctx["since"],
        until=ctx["until"],
        feed_ids=[group["feed_id"] for group in ctx["groups"]],
        options=ctx["options"],
        story_count=ctx["total"],
        model_name=config.model or "",
        status="pending" if ctx["total"] > SYNC_STORY_LIMIT else "running",
    )

    # A window with thousands of stories would outlive the request, so it becomes a
    # background job and the page polls the same digest row for progress.
    if ctx["total"] > SYNC_STORY_LIMIT:
        if not _ai_worker_enabled():
            return _ai_worker_disabled_response(digest)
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

    try:
        return finish_digest(digest, ctx["groups"], ctx["label"], ctx["key"], refresh=ctx["refresh"])
    except ai_summary.AISummaryError as error:
        digest.status = "error"
        digest.error = error.message[:250]
        digest.save(update_fields=["status", "error"])
        return dict(code=error.code, message=_(error.message))


def build_sections(groups, result):
    """One row per source, plus the titles it read.

    The reader asked why 46 stories collapse into three lines, so every digest
    carries the list of stories it actually read.
    """
    sections = []
    for group in groups:
        stories = group["stories"]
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
            "line": result["lines"].get(group["title"], ""),
        })
    return sections


class LeaseLost(Exception):
    """The worker no longer owns the row; its result must not overwrite the new owner."""


def finish_digest(digest, groups, label, key, refresh=False, progress=None, owner=None):
    """Summarise and persist. Shared by the request path and the celery worker."""
    result = ai_summary.summarize_overview(groups, label, key, refresh=refresh, progress=progress)
    if owner and not AIDigest.objects.filter(
        pk=digest.pk, lease_owner=owner, status="running"
    ).exists():
        raise LeaseLost()
    sections = build_sections(groups, result)

    digest.overview = result["overview"]
    digest.bullets = result.get("bullets") or []
    digest.sections = sections
    digest.story_count = sum(len(group["stories"]) for group in groups)
    digest.model_name = ai_summary.get_config().model or ""
    digest.status = "done"
    digest.error = ""
    digest.save()

    return dict(
        code=1,
        digest_id=digest.pk,
        status="done",
        overview=digest.overview,
        bullets=digest.bullets,
        fallback=result["fallback"],
        sections=sections,
        story_count=digest.story_count,
        feed_count=len(groups),
        window_hours=digest.window_hours,
        model=digest.model_name,
        batches=result.get("batches", 1),
    )


@ajax_login_required
@json.json_view
def ai_digest_source(request):
    """The expanded, per-source detail. Generated on demand and cached for hours."""
    if request.method != "POST":
        return dict(code=-1, message="a source summary takes a POST")
    if not ai_summary.is_configured():
        return dict(code=-1, message="AI summaries are not configured")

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
    key = "%s:%s:%s" % (request.user.pk, feed_id, digest.pk)

    try:
        text = ai_summary.summarize_source(title, stories, label, key, refresh=bool(payload.get("refresh")))
    except ai_summary.AISummaryError as error:
        return dict(code=error.code, message=_(error.message))

    return dict(code=1, feed_id=feed_id, title=title, text=text, count=len(stories))


@ajax_login_required
@json.json_view
def ai_digest_history(request):
    try:
        limit = int(request.GET.get("limit", 20))
    except (TypeError, ValueError):
        limit = 20
    limit = max(1, min(limit, 50))
    rows = AIDigest.objects.filter(user=request.user)[:limit]
    return dict(code=1, digests=[
        {
            "id": row.pk,
            "created_at": row.created_at.isoformat(),
            "window_hours": row.window_hours,
            "feed_count": len(row.feed_ids or []),
            "story_count": row.story_count,
            "status": row.status,
            "error": row.error,
            "progress_done": row.progress_done,
            "progress_total": row.progress_total,
            "cancel_requested": row.cancel_requested,
            "model_name": row.model_name,
        }
        for row in rows
    ])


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
        AIDigest.objects.filter(pk=digest.pk).update(
            status="cancelled", cancel_requested=True, error="cancelled before it started"
        )
        return dict(code=1, digest_id=digest.pk, status="cancelled")
    AIDigest.objects.filter(pk=digest.pk).update(cancel_requested=True)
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

    AIDigest.objects.filter(pk=digest.pk).update(
        status="pending",
        error="",
        cancel_requested=False,
        lease_owner="",
        lease_expires_at=None,
        progress_done=0,
        progress_total=0,
    )
    from apps.reader.tasks import TaskAIDigest

    TaskAIDigest.delay(digest.pk)
    return dict(code=1, digest_id=digest.pk, status="pending")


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


def _sse(payload):
    return "data: " + jsonlib.dumps(payload, ensure_ascii=False) + "\n\n"


def _stream(events):
    response = StreamingHttpResponse(events, content_type="text/event-stream")
    response["Cache-Control"] = "no-cache, no-store"
    # openresty sits in front of the app; without this it buffers the whole stream
    # and the page sees one chunk at the end.
    response["X-Accel-Buffering"] = "no"
    return response


@ajax_login_required
def ai_digest_stream(request):
    """Same digest as ai_digest, delivered as server-sent events."""
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])

    try:
        payload = jsonlib.loads(request.body.decode("utf-8") or "{}")
    except (UnicodeDecodeError, ValueError):
        payload = {}

    error, ctx = _prepare_digest(request, payload)
    if error:
        def failed():
            yield _sse(dict(error, stage="error"))
        return _stream(failed())

    config = ai_summary.get_config()
    digest = AIDigest.objects.create(
        user=request.user,
        window_hours=ctx["hours"],
        since=ctx["since"],
        until=ctx["until"],
        feed_ids=[group["feed_id"] for group in ctx["groups"]],
        options=ctx["options"],
        story_count=ctx["total"],
        model_name=config.model or "",
        status="running",
    )

    def events():
        yield _sse({
            "stage": "start",
            "digest_id": digest.pk,
            "story_count": ctx["total"],
            "feed_count": len(ctx["groups"]),
            "window_hours": ctx["hours"],
        })
        result = None
        try:
            for event in ai_summary.summarize_overview_stream(
                ctx["groups"], ctx["label"], ctx["key"], refresh=ctx["refresh"]
            ):
                if event.get("stage") == "result":
                    result = event["result"]
                    continue
                yield _sse(event)
            if result is None:
                raise ai_summary.AISummaryError(-1, "the AI endpoint returned nothing")

            digest.overview = result["overview"]
            digest.bullets = result.get("bullets") or []
            digest.sections = build_sections(ctx["groups"], result)
            digest.story_count = ctx["total"]
            digest.model_name = config.model or ""
            digest.status = "done"
            digest.error = ""
            digest.save()
            yield _sse({
                "stage": "done",
                "digest": digest.summary_dict(),
                "fallback": result["fallback"],
                "batches": result.get("batches", 1),
            })
        except ai_summary.AISummaryError as err:
            digest.status = "error"
            digest.error = (err.message or "")[:250]
            digest.save(update_fields=["status", "error"])
            yield _sse({"stage": "error", "code": err.code, "message": _(err.message)})
        except Exception:
            logger.exception("digest stream failed for digest %s", digest.pk)
            digest.status = "error"
            digest.error = "unexpected error"
            digest.save(update_fields=["status", "error"])
            yield _sse({"stage": "error", "code": -1, "message": _("the digest failed")})
        finally:
            # GeneratorExit is not an Exception, so a browser that closes the tab
            # mid-stream used to leave the row at status="running" forever. The
            # worker thread may still finish its current batch; this only makes the
            # stored job state honest. apps/reader/views/ai_digest.py
            if digest.status == "running":
                digest.status = "error"
                digest.error = "client disconnected"
                digest.save(update_fields=["status", "error"])

    return _stream(events())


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
    picks = _pick_stories(
        request.user.pk,
        [feed_id],
        digest.since,
        digest.until,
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
    key = "%s:%s:%s" % (request.user.pk, feed_id, digest.pk)
    refresh = bool(payload.get("refresh"))

    def events():
        yield _sse({"stage": "start", "feed_id": feed_id, "title": title, "count": len(stories)})
        try:
            for event in ai_summary.summarize_source_stream(
                title, stories, label, key, refresh=refresh
            ):
                yield _sse(event)
        except ai_summary.AISummaryError as err:
            yield _sse({"stage": "error", "code": err.code, "message": _(err.message)})
        except Exception:
            logger.exception("digest source stream failed for digest %s", digest_id)
            yield _sse({"stage": "error", "code": -1, "message": _("the summary failed")})

    return _stream(events())
