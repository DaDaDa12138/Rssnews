"""User-owned scheduled AI briefs and in-app notifications.

The API is intentionally small and uses the existing AI task center. A schedule
starts paused; only an explicit activation can create a paid recurring task. The
scheduler advances ``next_run_at`` itself, so editing a paused schedule cannot
backfill missed occurrences.
"""

import datetime
import json as jsonlib
import uuid
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.http import Http404
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST
from django.views.decorators.csrf import ensure_csrf_cookie

from ._base import *  # noqa: F401,F403
from apps.reader import ai_language, scheduling
from apps.rss_feeds.models import MStory
from apps.reader.models import (
    AIDigest,
    ReaderNotification,
    SavedSearch,
    ScheduledDigest,
    ScheduledDigestRun,
    UserSubscription,
    UserSubscriptionFolders,
)


def _json_body(request):
    if request.content_type == "application/json":
        try:
            payload = jsonlib.loads(request.body.decode("utf-8") or "{}")
            return payload if isinstance(payload, dict) else {}
        except (UnicodeDecodeError, ValueError):
            return {}
    return request.POST


def _parse_bool(value, default=False):
    if value is None:
        return default
    return str(value).lower() in {"1", "true", "on", "yes"}


def _feed_ids(values):
    if isinstance(values, (str, int)):
        values = [values]
    result = []
    for value in values or []:
        for part in str(value).split(","):
            part = part.strip()
            if part.isdigit():
                result.append(int(part))
    return sorted(set(result))


def _folder_exists(user, folder):
    try:
        folders = UserSubscriptionFolders.objects.get(user=user)
    except UserSubscriptionFolders.DoesNotExist:
        return False
    target = (folder or "").strip().lower()
    return any((title or "").strip().lower() == target for title in folders.flatten_folders())


def _validate(user, payload, existing=None):
    name = (payload.get("name") or "").strip()[:128]
    if not name:
        return None, _("Give the brief a name.")
    cadence = payload.get("cadence") or ScheduledDigest.CADENCE_DAILY
    if cadence not in dict(ScheduledDigest.CADENCE_CHOICES):
        return None, _("Choose daily or weekly.")
    local_time = payload.get("local_time") or "09:00"
    try:
        parsed_time = datetime.time.fromisoformat(local_time)
    except (TypeError, ValueError):
        return None, _("Use a local time such as 09:30.")
    try:
        zone = ZoneInfo((payload.get("timezone") or "UTC").strip())
    except (ZoneInfoNotFoundError, ValueError, TypeError):
        return None, _("That timezone is not recognized.")
    try:
        weekday = int(payload.get("weekday")) if cadence == ScheduledDigest.CADENCE_WEEKLY else None
    except (TypeError, ValueError):
        return None, _("Choose a weekday.")
    if weekday is not None and not 0 <= weekday <= 6:
        return None, _("Choose a weekday.")
    scope_kind = payload.get("scope_kind") or ScheduledDigest.SCOPE_ALL
    if scope_kind not in dict(ScheduledDigest.SCOPE_CHOICES):
        return None, _("Choose a valid source scope.")
    allowed = set(
        UserSubscription.objects.filter(user=user, active=True).values_list("feed_id", flat=True)
    )
    feed_ids = _feed_ids(payload.get("feed_ids"))
    folder = (payload.get("folder") or "").strip()[:128]
    topic = None
    if scope_kind == ScheduledDigest.SCOPE_FEEDS:
        if not feed_ids:
            return None, _("Choose at least one feed.")
        if not set(feed_ids).issubset(allowed):
            return None, _("One of those feeds is not in your subscriptions.")
    elif scope_kind == ScheduledDigest.SCOPE_FOLDER:
        if not folder or not _folder_exists(user, folder):
            return None, _("Choose a folder with subscribed feeds.")
    elif scope_kind == ScheduledDigest.SCOPE_TOPIC:
        try:
            topic = SavedSearch.objects.get(
                pk=int(payload.get("topic_id")), user=user, kind=SavedSearch.KIND_TOPIC
            )
        except (SavedSearch.DoesNotExist, TypeError, ValueError):
            return None, _("Choose one of your topics.")
        if not topic.active:
            return None, _("That topic is paused.")
    try:
        window_hours = max(1, min(int(payload.get("window_hours") or 24), 168))
        max_stories = max(1, min(int(payload.get("max_stories") or 40), 100))
    except (TypeError, ValueError):
        return None, _("Use a bounded window and article count.")
    requested_language = payload.get("language") or "auto"
    language = "auto" if requested_language == "auto" else ai_language.normalize(requested_language)
    source_languages = ai_language.normalize_languages(
        payload.get("source_languages") or payload.get("source_language")
    )
    style = payload.get("style") or "brief"
    if style not in {"brief", "detailed"}:
        return None, _("Choose a valid summary style.")
    if not language:
        return None, _("Choose a supported language.")
    return {
        "name": name,
        "cadence": cadence,
        "local_time": parsed_time,
        "weekday": weekday,
        "timezone": zone.key,
        "scope_kind": scope_kind,
        "feed_ids": feed_ids if scope_kind == ScheduledDigest.SCOPE_FEEDS else [],
        "folder": folder if scope_kind == ScheduledDigest.SCOPE_FOLDER else "",
        "topic": topic,
        "window_hours": window_hours,
        "max_stories": max_stories,
        "language": language,
        "source_languages": source_languages,
        "style": style,
        "incremental": _parse_bool(payload.get("incremental"), True),
    }, None


def _serialize(schedule):
    zone = scheduling._zone(schedule.timezone)
    next_local = schedule.next_run_at.astimezone(zone) if schedule.next_run_at else None
    return {
        "id": schedule.pk,
        "name": schedule.name,
        "cadence": schedule.cadence,
        "local_time": schedule.local_time.strftime("%H:%M") if schedule.local_time else "",
        "weekday": schedule.weekday,
        "timezone": schedule.timezone,
        "scope_kind": schedule.scope_kind,
        "feed_ids": schedule.feed_ids or [],
        "folder": schedule.folder,
        "topic_id": schedule.topic_id,
        "topic_name": schedule.topic.name if schedule.topic_id else "",
        "window_hours": schedule.window_hours,
        "max_stories": schedule.max_stories,
        "language": schedule.language,
        "source_languages": schedule.source_languages or [],
        "style": schedule.style,
        "incremental": schedule.incremental,
        "active": schedule.active,
        "revision": schedule.revision,
        "next_run_at": schedule.next_run_at.isoformat() if schedule.next_run_at else None,
        "next_run_local": next_local.strftime("%Y-%m-%d %H:%M %Z") if next_local else "",
        "last_run_at": schedule.last_run_at.isoformat() if schedule.last_run_at else None,
        "last_status": schedule.last_status,
        "last_error": schedule.last_error,
        "runs": [
            {
                "id": run.pk,
                "scheduled_for": run.scheduled_for.isoformat(),
                "status": run.status,
                "candidate_count": run.candidate_count,
                "new_count": run.new_count,
                "input_count": run.input_count,
                "error": run.error,
                "notification_sent": run.notification_sent,
                "digest_id": run.digest_id,
            }
            for run in schedule.runs.all()[:12]
        ],
    }


@ajax_login_required
@json.json_view
def scheduled_digests(request):
    user = get_user(request)
    if request.method == "GET":
        schedules = ScheduledDigest.objects.filter(user=user).select_related("topic").prefetch_related("runs")
        return {"code": 0, "schedules": [_serialize(schedule) for schedule in schedules]}
    if request.method not in ("POST", "PUT"):
        return {"code": -1, "message": "method not allowed"}
    payload = _json_body(request)
    schedule = None
    if payload.get("id"):
        schedule = ScheduledDigest.objects.filter(user=user, pk=payload.get("id")).first()
        if schedule is None:
            return {"code": -1, "message": _("That brief no longer exists.")}
    fields, error = _validate(user, payload, existing=schedule)
    if error:
        return {"code": -1, "message": error}
    if schedule is None:
        schedule = ScheduledDigest(user=user)
    for key, value in fields.items():
        setattr(schedule, key, value)
    schedule.revision = (schedule.revision or 0) + 1
    schedule.active = _parse_bool(payload.get("active"), schedule.active)
    if schedule.active:
        schedule.next_run_at = scheduling.next_occurrence(schedule, timezone.now())
    else:
        schedule.next_run_at = None
    try:
        schedule.save()
    except Exception:
        return {"code": -1, "message": _("A brief with that name already exists.")}
    return {"code": 1, "schedule": _serialize(schedule)}


@ajax_login_required
@require_POST
@json.json_view
def scheduled_digest_toggle(request):
    user = get_user(request)
    payload = _json_body(request)
    schedule = ScheduledDigest.objects.filter(user=user, pk=payload.get("id")).first()
    if schedule is None:
        raise Http404("schedule not found")
    action = payload.get("action") or "pause"
    if action == "delete":
        schedule.delete()
        return {"code": 1, "deleted": True}
    if action not in {"pause", "resume"}:
        return {"code": -1, "message": "unknown action"}
    schedule.active = action == "resume"
    schedule.revision = (schedule.revision or 0) + 1
    schedule.next_run_at = (
        scheduling.next_occurrence(schedule, timezone.now()) if schedule.active else None
    )
    schedule.save(update_fields=["active", "revision", "next_run_at", "updated_at"])
    return {"code": 1, "schedule": _serialize(schedule)}


@ajax_login_required
@require_POST
@json.json_view
def scheduled_digest_run_now(request):
    user = get_user(request)
    payload = _json_body(request)
    schedule = ScheduledDigest.objects.filter(user=user, pk=payload.get("id")).first()
    if schedule is None:
        raise Http404("schedule not found")
    existing = (
        ScheduledDigestRun.objects.filter(
            schedule=schedule,
            status__in=(ScheduledDigestRun.STATUS_PENDING,
                        ScheduledDigestRun.STATUS_DISPATCHED,
                        ScheduledDigestRun.STATUS_RUNNING),
        )
        .order_by("-pk")
        .first()
    )
    if existing is not None:
        return {
            "code": 1,
            "status": existing.status,
            "run_id": existing.pk,
            "digest_id": existing.digest_id,
            "coalesced": True,
            "message": _("This brief is already running."),
        }
    now = timezone.now()
    run = ScheduledDigestRun.objects.create(
        schedule=schedule,
        occurrence_key="manual:%s:%s" % (now.strftime("%Y%m%dT%H%M%SZ"), uuid.uuid4().hex[:8]),
        scheduled_for=now,
        window_since=now - datetime.timedelta(hours=max(1, schedule.window_hours)),
        window_until=now,
        status=ScheduledDigestRun.STATUS_PENDING,
    )
    result = scheduling.dispatch_run(run, manual=True)
    run.refresh_from_db()
    return {"code": 0 if result in {"dispatched", "no_new_content", "worker_blocked", "error"} else -1,
            "status": run.status, "run_id": run.pk, "dispatch": result,
            "message": run.error or ""}


@ajax_login_required
@json.json_view
def scheduled_digest_preview(request):
    user = get_user(request)
    schedule = None
    if request.method == "GET":
        schedule = ScheduledDigest.objects.filter(user=user, pk=request.GET.get("id")).first()
    else:
        payload = _json_body(request)
        schedule = ScheduledDigest.objects.filter(user=user, pk=payload.get("id")).first()
    if schedule is None:
        raise Http404("schedule not found")
    now = timezone.now()
    run = ScheduledDigestRun(
        schedule=schedule,
        occurrence_key="preview:%s" % uuid.uuid4().hex,
        scheduled_for=now,
        window_since=now - datetime.timedelta(hours=max(1, schedule.window_hours)),
        window_until=now,
        status=ScheduledDigestRun.STATUS_PENDING,
    )
    run.save()
    selection = {"error": "could not preview this brief"}
    try:
        selection = scheduling.select_incremental(schedule, run)
    finally:
        run.delete()
    if selection.get("error"):
        return {"code": -1, "message": selection["error"]}
    return {
        "code": 0,
        "candidate_count": selection["candidate_count"],
        "new_count": selection["new_count"],
        "feed_ids": selection["feed_ids"],
        "since": selection["since"].isoformat(),
        "until": selection["until"].isoformat(),
        "estimated_model_calls": 1 if selection["groups"] else 0,
        "note": _("Preview does not call the AI provider."),
    }


@ajax_login_required
@json.json_view
def notifications(request):
    user = get_user(request)
    if request.method == "GET":
        rows = ReaderNotification.objects.filter(user=user)
        try:
            limit = max(1, min(int(request.GET.get("limit") or 30), 50))
        except (TypeError, ValueError):
            limit = 30
        before = request.GET.get("before")
        page = rows
        if before:
            try:
                page = page.filter(pk__lt=int(before))
            except (TypeError, ValueError):
                page = page.none()
        items = list(page[: limit + 1])
        has_more = len(items) > limit
        items = items[:limit]
        return {
            "code": 0,
            "unread": rows.filter(read_at__isnull=True).count(),
            "has_more": has_more,
            "next_before": items[-1].pk if has_more and items else None,
            "notifications": [
                {
                    "id": row.pk,
                    "kind": row.kind,
                    "title": row.title,
                    "body": row.body[:500],
                    "url": row.url,
                    "read": bool(row.read_at),
                    "created_at": row.created_at.isoformat(),
                }
                for row in items
            ],
        }
    if request.method != "POST":
        return {"code": -1, "message": "method not allowed"}
    payload = _json_body(request)
    rows = ReaderNotification.objects.filter(user=user)
    if payload.get("all"):
        updated = rows.filter(read_at__isnull=True).update(read_at=timezone.now())
        return {"code": 1, "updated": updated}
    updated = rows.filter(pk=payload.get("id"), read_at__isnull=True).update(read_at=timezone.now())
    if not updated:
        return {"code": -1, "message": _("That notification is not available.")}
    return {"code": 1, "updated": updated}


@login_required
@ensure_csrf_cookie
def ai_brief_page(request, digest_id):
    """A standalone, owner-scoped page for a notification link.

    The reader's AI dialogs are AJAX-only, so a notification cannot link to the
    JSON detail endpoint. This page renders the persisted result without making a
    new model call and without exposing another reader's digest.
    """
    digest = get_object_or_404(AIDigest, pk=digest_id, user=request.user)
    sections = []
    for section in digest.sections or []:
        stories = []
        for story in section.get("stories") or []:
            # build_sections() stores the reader's snake_case story fields; accept
            # both shapes so old digests and the compact source API render alike.
            permalink = (
                story.get("permalink") or story.get("story_permalink") or ""
            ).strip()
            if not permalink.startswith(("http://", "https://")):
                permalink = ""
            title = story.get("title") or story.get("story_title") or ""
            stories.append({
                "title": title,
                "permalink": permalink,
                "lang": ai_language.guess_language(title) or "",
            })
        sections.append({
            "title": section.get("title") or "",
            "line": section.get("line") or "",
            "stories": stories,
            # Older rows predate validated citations; an empty map keeps their
            # [[#hash]] markers from failing template argument resolution.
            "citations": section.get("citations") or {},
        })
    story_index = {}
    for section in sections:
        for story_hash, cited in (section.get("citations") or {}).items():
            permalink = (cited.get("permalink") or "").strip()
            if not permalink.startswith(("http://", "https://")):
                permalink = ""
            story_index[story_hash] = {
                "title": cited.get("title") or "",
                "permalink": permalink,
            }
    # Persisted bullets are the theme claims. Resolve only ids the server kept when
    # the digest was written; never infer a source from entity text.
    themes = []
    for bullet in digest.bullets or []:
        if isinstance(bullet, str):
            themes.append({"label": "", "text": bullet, "sources": []})
            continue
        sources = []
        for index, story_hash in enumerate(bullet.get("sources") or []):
            story = story_index.get(story_hash)
            if not story:
                continue
            sources.append({
                "label": index + 1,
                "title": story.get("title") or "",
                "permalink": story.get("permalink") or "",
            })
        themes.append({
            "label": bullet.get("label") or "",
            "text": bullet.get("text") or "",
            "sources": sources,
        })
    if not sections:
        # A compact/legacy digest may persist only the input manifest. Render the
        # exact stories it was submitted with instead of an empty brief page.
        hashes = (digest.input_manifest or {}).get("story_hashes") or []
        rows = {
            row["story_hash"]: row
            for row in MStory.objects.filter(story_hash__in=hashes).values(
                "story_hash", "story_title", "story_permalink"
            )
        }
        stories = []
        for story_hash in hashes:
            row = rows.get(story_hash)
            if not row:
                continue
            permalink = (row.get("story_permalink") or "").strip()
            if not permalink.startswith(("http://", "https://")):
                permalink = ""
            title = row.get("story_title") or ""
            stories.append({
                "title": title,
                "permalink": permalink,
                "lang": ai_language.guess_language(title) or "",
            })
        if stories:
            sections.append({"title": _("Stories"), "line": "", "stories": stories, "citations": {}})
    status_label = {
        "done": _("Done"),
        "running": _("Running"),
        "pending": _("Queued"),
        "error": _("Failed"),
        "cancelled": _("Cancelled"),
    }.get(digest.status, digest.status)
    options = digest.options or {}
    brief_language = (
        ai_language.normalize(options.get("output_language"))
        or ai_language.normalize(options.get("language"))
        or "en"
    )
    return render(request, "reader/ai_brief.xhtml", {
        "digest": digest,
        "sections": sections,
        "themes": themes,
        "status_label": status_label,
        "citation_audit": options.get("citation_audit") or {},
        "prompt_version": options.get("prompt_version") or "",
        "schedule_name": options.get("schedule_name") or "",
        "brief_language": brief_language,
    })
