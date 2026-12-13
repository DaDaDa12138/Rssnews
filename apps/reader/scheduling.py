"""Scheduled briefs: local-time semantics, idempotent runs and dispatch.

The scheduler is deliberately small. Celery Beat calls one bounded scanner; the
scanner creates a ``ScheduledDigestRun`` for a due occurrence using a database
unique constraint, then a second bounded step creates an ``AIDigest`` with an
explicit story manifest and hands it to the existing AI worker. No second AI
service, broker or scheduler is introduced.

Two different idempotency boundaries are kept separate:

* ``ScheduledDigestRun.occurrence_key`` deduplicates a local scheduling slot.
* ``AIDigest`` lease/state fencing deduplicates execution of that run.

An upstream model call can still be billed if the process dies after sending it
but before persisting the result. That is recorded as an uncertain outcome; this
module never claims exactly-once provider billing.
"""

import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.urls import reverse

from apps.reader import ai_content, ai_language
from django.utils import timezone
from django.utils.translation import gettext as _

UTC = datetime.timezone.utc


def _zone(name):
    try:
        return ZoneInfo((name or "UTC").strip())
    except (ZoneInfoNotFoundError, ValueError, TypeError):
        return ZoneInfo("UTC")


def resolve_local(zone_name, naive_local):
    """Resolve a wall-clock time, skipping nonexistent and duplicate DST hours.

    A nonexistent local time (spring forward) moves forward to the first valid
    minute. An ambiguous time (fall back) uses the earlier UTC instant exactly
    once, so a daily/weekly schedule cannot run twice at the same local label.
    """
    zone = _zone(zone_name)
    for offset in range(0, 181):
        candidate = naive_local + datetime.timedelta(minutes=offset)
        aware = candidate.replace(tzinfo=zone)
        round_trip = aware.astimezone(UTC).astimezone(zone).replace(tzinfo=None)
        if round_trip == candidate:
            return aware.astimezone(UTC)
    raise ValueError("could not resolve local time in %s" % zone_name)


def next_occurrence(schedule, after=None):
    """The first scheduled instant strictly after ``after`` in UTC."""
    after = after or timezone.now()
    if timezone.is_naive(after):
        after = timezone.make_aware(after, UTC)
    local_after = after.astimezone(_zone(schedule.timezone))
    start = local_after.date()
    weekday = schedule.weekday if schedule.cadence == schedule.CADENCE_WEEKLY else None
    if schedule.cadence == schedule.CADENCE_WEEKLY and weekday is None:
        raise ValueError("a weekly schedule needs a weekday")
    for day_offset in range(0, 371):
        day = start + datetime.timedelta(days=day_offset)
        if weekday is not None and day.weekday() != int(weekday):
            continue
        naive = datetime.datetime.combine(day, schedule.local_time)
        candidate = resolve_local(schedule.timezone, naive)
        if candidate > after:
            return candidate
    raise ValueError("no occurrence found within a year")


def occurrence_key(schedule, scheduled_for):
    stamp = scheduled_for.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
    return "%s:%s" % (schedule.pk, stamp)


def window_for(schedule, scheduled_for):
    until = scheduled_for.astimezone(UTC)
    since = until - datetime.timedelta(hours=max(1, int(schedule.window_hours)))
    return since, until


def _output_language(schedule):
    """FOLLOW_UI schedules use the owner's account locale, not the worker's."""
    if not schedule.language or schedule.language.lower() == "auto":
        from utils.languages import account_language
        return ai_language.normalize(account_language(schedule.user.profile)) or "en"
    return ai_language.normalize(schedule.language) or "en"


def _timeline(run, kind, detail=""):
    from apps.reader.models import ScheduledDigestRunEvent

    ScheduledDigestRunEvent.objects.create(run=run, kind=kind, detail=(detail or "")[:255])


def _notify(run, kind, title, body, url, dedupe_suffix):
    """Create one owner-scoped in-app notification, never an external delivery.

    Delivery is deliberately best-effort: a notification write must not turn a
    successful AI result into a failed run or trigger another paid model call.
    """
    import logging

    from apps.reader.models import ReaderNotification

    try:
        notification, created = ReaderNotification.objects.get_or_create(
            user=run.schedule.user,
            dedupe_key="scheduled:%s:%s" % (run.pk, dedupe_suffix),
            defaults={
                "kind": kind,
                "title": title[:200],
                "body": (body or "")[:4000],
                "url": (url or "")[:500],
                "metadata": {"schedule_id": run.schedule_id, "run_id": run.pk},
            },
        )
        if created:
            run.notification_sent = True
            run.save(update_fields=["notification_sent", "updated_at"])
        return notification
    except Exception:  # noqa: BLE001 - delivery is separate from generation
        logging.getLogger(__name__).exception("scheduled notification failed for run %s", run.pk)
        return None


# ---------------------------------------------------------------------------
# Scope and incremental selection
# ---------------------------------------------------------------------------


def _subscription_feed_ids(user):
    from apps.reader.models import UserSubscription

    return set(
        UserSubscription.objects.filter(user=user, active=True).values_list("feed_id", flat=True)
    )


def _folder_feed_ids(user, folder):
    from apps.reader.models import UserSubscriptionFolders

    try:
        folders = UserSubscriptionFolders.objects.get(user=user)
    except UserSubscriptionFolders.DoesNotExist:
        return set()
    target = (folder or "").strip().lower()
    for title, feed_ids in folders.flatten_folders().items():
        if (title or "").strip().lower() == target:
            return set(feed_ids)
    return set()


def scope_feed_ids(schedule):
    """The hard authorization/scope boundary for one schedule."""
    allowed = _subscription_feed_ids(schedule.user)
    if schedule.scope_kind == schedule.SCOPE_ALL:
        return allowed
    if schedule.scope_kind == schedule.SCOPE_FEEDS:
        return allowed & {int(value) for value in (schedule.feed_ids or []) if str(value).isdigit()}
    if schedule.scope_kind == schedule.SCOPE_FOLDER:
        return allowed & _folder_feed_ids(schedule.user, schedule.folder)
    if schedule.scope_kind == schedule.SCOPE_TOPIC:
        topic = schedule.topic
        if topic is None or topic.user_id != schedule.user_id or not topic.active:
            return set()
        from apps.reader.views.saved_searches import _topic_feed_ids

        return allowed & _topic_feed_ids(topic, schedule.user)
    return set()


def _previous_success(run):
    return (
        run.schedule.runs.filter(status="done", digest__isnull=False, scheduled_for__lt=run.scheduled_for)
        .select_related("digest")
        .order_by("-scheduled_for")
        .first()
    )


def _candidate_stories(schedule, feed_ids, since, until, max_stories):
    from apps.rss_feeds.models import MStory

    if not feed_ids:
        return []
    if schedule.scope_kind == schedule.SCOPE_TOPIC and schedule.topic:
        from apps.reader.ai_inputs import topic_story_hashes

        hashes, _feeds = topic_story_hashes(schedule.topic, limit=max_stories * 3)
        rows = list(
            MStory.objects.filter(
                story_hash__in=hashes,
                story_feed_id__in=feed_ids,
                story_date__gte=since,
                story_date__lt=until,
            ).order_by("-story_date")[: max_stories * 3]
        )
        return rows
    return list(
        MStory.objects.filter(
            story_feed_id__in=feed_ids,
            story_date__gte=since,
            story_date__lt=until,
        ).order_by("-story_date")[: max_stories * 3]
    )


def select_incremental(schedule, run):
    """Select a bounded, authorized, genuinely new set for this occurrence."""
    from apps.reader import ai_inputs, ai_language, ai_worker
    feed_ids = scope_feed_ids(schedule)
    if schedule.scope_kind == schedule.SCOPE_TOPIC and not feed_ids:
        return {"error": "the topic is paused, deleted or outside this reader's subscriptions"}

    since, until = run.window_since, run.window_until
    previous = _previous_success(run) if schedule.incremental else None
    previous_hashes = set()
    previous_fingerprints = {}
    if previous and previous.digest and previous.digest.input_manifest:
        manifest = previous.digest.input_manifest
        previous_hashes = set(manifest.get("story_hashes") or [])
        previous_fingerprints = manifest.get("fingerprints") or {}
        # A small overlap catches delayed ingestion without re-reading the whole
        # previous window. The hash/fingerprint check below removes duplicates.
        overlap_start = previous.window_until - datetime.timedelta(hours=2)
        since = max(since, overlap_start)

    candidates = _candidate_stories(schedule, feed_ids, since, until, max(1, schedule.max_stories))
    hashes = [story.story_hash for story in candidates if story.story_hash]
    excluded = ai_inputs._excluded_hashes(schedule.user, hashes)
    fresh = []
    for story in candidates:
        if story.story_hash in excluded:
            continue
        fingerprint = ai_inputs.content_fingerprint(story)
        if story.story_hash in previous_hashes:
            old = previous_fingerprints.get(story.story_hash)
            if old is None or old == fingerprint:
                continue
        fresh.append(story)

    # Keep the newest stories and preserve a stable feed grouping.
    wanted_languages = ai_language.normalize_languages(schedule.source_languages or [])
    if wanted_languages:
        fresh = [
            story for story in fresh
            if ai_language.matches_source_languages(story, wanted_languages)
        ]
    fresh = fresh[: max(1, int(schedule.max_stories))]
    groups = []
    by_feed = {}
    for story in fresh:
        by_feed.setdefault(story.story_feed_id, []).append(story)
    if by_feed:
        from apps.rss_feeds.models import Feed

        titles = dict(Feed.objects.filter(pk__in=by_feed).values_list("pk", "feed_title"))
        for feed_id in sorted(by_feed):
            groups.append({
                "feed_id": feed_id,
                "title": titles.get(feed_id) or str(feed_id),
                "stories": by_feed[feed_id],
            })

    output_language = _output_language(schedule)
    filters = {
        "schedule_id": schedule.pk,
        "cadence": schedule.cadence,
        "scope_kind": schedule.scope_kind,
        "incremental": schedule.incremental,
        "language": output_language,
        "source_languages": wanted_languages,
        "language_policy": ai_language.policy(schedule.language),
        "style": schedule.style,
    }
    manifest = ai_inputs.from_groups(
        "scheduled",
        schedule.user,
        groups,
        since,
        until,
        filters=filters,
        topic_id=schedule.topic_id,
        matched_count=len(fresh),
        selection_limit=max(1, int(schedule.max_stories)),
    )
    return {
        "groups": groups,
        "manifest": manifest,
        "candidate_count": len(candidates),
        "new_count": len(fresh),
        "since": since,
        "until": until,
        "feed_ids": sorted(feed_ids),
    }


# ---------------------------------------------------------------------------
# Creation and dispatch
# ---------------------------------------------------------------------------


def create_due_runs(now=None, limit=20):
    """Create at most ``limit`` logical runs for due active schedules.

    ``next_run_at`` is advanced to the first occurrence after ``now``, not after
    the old due time. A long outage therefore cannot replay a week of daily briefs
    and spend a week of budget at once. A stale occurrence is recorded as a
    cancelled run with a reason instead of silently disappearing.
    """
    from apps.reader.models import ScheduledDigest, ScheduledDigestRun

    now = now or timezone.now()
    created = []
    with transaction.atomic():
        schedules = list(
            ScheduledDigest.objects.select_for_update(skip_locked=True)
            .filter(active=True)
            .filter(Q(next_run_at__isnull=True) | Q(next_run_at__lte=now))
            .order_by("next_run_at", "pk")[:limit]
        )
        for schedule in schedules:
            scheduled_for = schedule.next_run_at
            if scheduled_for is None:
                scheduled_for = next_occurrence(schedule, now)
                schedule.next_run_at = scheduled_for
                schedule.save(update_fields=["next_run_at", "updated_at"])
                continue
            key = occurrence_key(schedule, scheduled_for)
            since, until = window_for(schedule, scheduled_for)
            stale_after = datetime.timedelta(hours=max(24, int(schedule.window_hours) * 2))
            stale = now - scheduled_for > stale_after
            defaults = {
                "scheduled_for": scheduled_for,
                "window_since": since,
                "window_until": until,
                "status": ScheduledDigestRun.STATUS_CANCELLED if stale else ScheduledDigestRun.STATUS_PENDING,
                "error": "missed occurrence; not replayed" if stale else "",
                "finished_at": now if stale else None,
            }
            run, was_created = ScheduledDigestRun.objects.get_or_create(
                schedule=schedule, occurrence_key=key, defaults=defaults
            )
            if was_created:
                created.append(run)
                _timeline(run, "stale_skipped" if stale else "created", key)
            schedule.next_run_at = next_occurrence(schedule, after=now)
            schedule.save(update_fields=["next_run_at", "updated_at"])
    return created


def dispatch_run(run, manual=False):
    """Turn one due run into an AI digest, or record a precise blocked state."""
    from apps.reader import ai_worker
    from apps.reader.models import AIDigest, ScheduledDigestRun
    from apps.reader.tasks import TaskAIDigest

    with transaction.atomic():
        run = (
            ScheduledDigestRun.objects.select_for_update(of=("self",))
            .select_related("schedule", "schedule__user", "schedule__topic")
            .filter(pk=run.pk)
            .first()
        )
        if run is None or run.status != ScheduledDigestRun.STATUS_PENDING:
            return "not pending"
        schedule = run.schedule
        if not schedule.active and not manual:
            run.status = ScheduledDigestRun.STATUS_CANCELLED
            run.error = "schedule is paused"
            run.finished_at = timezone.now()
            run.save()
            _timeline(run, "cancelled", "schedule paused")
            return "paused"

        state = ai_worker.status()
        if not state.get("background_allowed"):
            run.status = (
                ScheduledDigestRun.STATUS_BUDGET_BLOCKED
                if state.get("state") == "budget_required"
                else ScheduledDigestRun.STATUS_WORKER_BLOCKED
            )
            run.error = state.get("message") or "AI worker is unavailable"
            run.finished_at = timezone.now()
            run.save()
            schedule.last_status = run.status
            schedule.last_error = run.error[:255]
            schedule.save(update_fields=["last_status", "last_error", "updated_at"])
            _timeline(run, run.status, run.error)
            _notify(
                run,
                "scheduled_blocked",
                _("Scheduled brief blocked: %(name)s") % {"name": schedule.name},
                (
                    _("The daily AI budget is exhausted. The brief was not generated and no new provider request was made.")
                    if run.status == ScheduledDigestRun.STATUS_BUDGET_BLOCKED
                    else _("The AI worker is not available. The brief was not generated and no new provider request was made.")
                ),
                "/reader/#scheduled-briefs",
                "blocked:%s" % run.pk,
            )
            return run.status

        selection = select_incremental(schedule, run)
        if selection.get("error"):
            run.status = ScheduledDigestRun.STATUS_ERROR
            run.error = selection["error"][:255]
            run.finished_at = timezone.now()
            run.save()
            schedule.last_status = run.status
            schedule.last_error = run.error
            schedule.save(update_fields=["last_status", "last_error", "updated_at"])
            _timeline(run, "error", run.error)
            _notify(
                run,
                "scheduled_error",
                _("Scheduled brief failed: %(name)s") % {"name": schedule.name},
                run.error,
                "/reader/#scheduled-briefs",
                "error:%s" % run.pk,
            )
            return "error"

        run.candidate_count = selection["candidate_count"]
        run.new_count = selection["new_count"]
        run.input_count = selection["new_count"]
        if not selection["groups"]:
            run.status = ScheduledDigestRun.STATUS_NO_NEW
            run.finished_at = timezone.now()
            run.save()
            schedule.last_status = run.status
            schedule.last_error = ""
            schedule.last_run_at = timezone.now()
            schedule.save(update_fields=["last_status", "last_error", "last_run_at", "updated_at"])
            _timeline(run, "no_new_content", "no new authorized stories")
            return "no_new_content"

        output_language = _output_language(schedule)
        options = {
            "style": schedule.style,
            "length": schedule.style,
            "language": output_language,
            "output_language": output_language,
            "source_languages": schedule.source_languages or [],
            "language_policy": ai_language.policy(schedule.language),
            "scheduled_run_id": run.pk,
            "schedule_id": schedule.pk,
            "schedule_name": schedule.name,
            "incremental": schedule.incremental,
            "refresh": False,
        }
        digest = AIDigest.objects.create(
            user=schedule.user,
            window_hours=max(1, int(schedule.window_hours)),
            since=run.window_since,
            until=run.window_until,
            feed_ids=[group["feed_id"] for group in selection["groups"]],
            options=options,
            input_kind="scheduled",
            input_manifest=selection["manifest"],
            story_count=selection["new_count"],
            status="pending",
        )
        run.digest = digest
        run.status = ScheduledDigestRun.STATUS_DISPATCHED
        run.dispatch_attempts += 1
        run.dispatch_error = ""
        run.started_at = timezone.now()
        run.save()
        _timeline(run, "dispatched", "digest=%s stories=%s" % (digest.pk, selection["new_count"]))
        digest_id = digest.pk
        run_id = run.pk
        attempts = run.dispatch_attempts
    # Queue after the row is committed. A worker can otherwise receive the task
    # before the transaction that created its AIDigest is visible and fail with
    # "missing" while the run looks dispatched forever.
    try:
        TaskAIDigest.apply_async(args=[digest_id], queue="ai")
    except Exception as error:  # noqa: BLE001 - broker/delivery failure is recoverable
        message = str(error)[:255]
        with transaction.atomic():
            AIDigest.objects.filter(pk=digest_id, status="pending").update(
                status="error", error=("dispatch failed: %s" % message)[:250]
            )
            run = (
                ScheduledDigestRun.objects.select_for_update(of=("self",))
                .filter(pk=run_id)
                .first()
            )
            if run is not None and run.status == ScheduledDigestRun.STATUS_DISPATCHED:
                run.status = ScheduledDigestRun.STATUS_PENDING
                run.dispatch_error = message
                if attempts >= 3:
                    run.status = ScheduledDigestRun.STATUS_ERROR
                    run.finished_at = timezone.now()
                run.save()
                _timeline(run, "dispatch_failed", message)
        return "dispatch_failed"
    return "dispatched"


def dispatch_due_runs(limit=20):
    from apps.reader.models import ScheduledDigestRun

    results = []
    for run in ScheduledDigestRun.objects.filter(status=ScheduledDigestRun.STATUS_PENDING).order_by("scheduled_for")[:limit]:
        results.append((run.pk, dispatch_run(run)))
    return results


def on_digest_terminal(digest, status=None):
    """Hook called after an AIDigest reaches a terminal state.

    Kept idempotent because retries and lease takeover can deliver the same
    terminal state more than once. The run row is locked so two workers cannot
    append duplicate timeline events or notifications, and a terminal run is
    never reopened by a late delivery.
    """
    from apps.reader.models import ScheduledDigestRun

    terminal = {
        ScheduledDigestRun.STATUS_DONE,
        ScheduledDigestRun.STATUS_NO_NEW,
        ScheduledDigestRun.STATUS_BUDGET_BLOCKED,
        ScheduledDigestRun.STATUS_WORKER_BLOCKED,
        ScheduledDigestRun.STATUS_ERROR,
        ScheduledDigestRun.STATUS_CANCELLED,
    }
    with transaction.atomic():
        run = (
            ScheduledDigestRun.objects.select_for_update()
            .select_related("schedule")
            .filter(digest=digest)
            .first()
        )
        if run is None or run.status in terminal:
            return
        state = status or digest.status
        if state == "done":
            run.status = ScheduledDigestRun.STATUS_DONE
            run.error = ""
            run.finished_at = timezone.now()
            run.input_count = digest.story_count or run.input_count
            run.save()
            schedule = run.schedule
            schedule.last_status = run.status
            schedule.last_error = ""
            schedule.last_run_at = timezone.now()
            schedule.save(update_fields=["last_status", "last_error", "last_run_at", "updated_at"])
            _timeline(run, "done", "digest=%s" % digest.pk)
            _notify(
                run,
                "scheduled_digest",
                _("Scheduled brief ready: %(name)s") % {"name": schedule.name},
                ai_content.strip_rich_markers(digest.overview or "")[:500],
                reverse("ai-brief-page", args=[digest.pk]),
                "done:%s" % run.pk,
            )
            return
        if state == "cancelled":
            run.status = ScheduledDigestRun.STATUS_CANCELLED
            run.error = "cancelled by the reader"
        else:
            run.status = ScheduledDigestRun.STATUS_ERROR
            run.error = (digest.error or "AI generation failed")[:255]
        run.finished_at = timezone.now()
        run.save()
        schedule = run.schedule
        schedule.last_status = run.status
        schedule.last_error = run.error
        schedule.save(update_fields=["last_status", "last_error", "updated_at"])
        _timeline(run, run.status, run.error)
        _notify(
            run,
            "scheduled_error",
            _("Scheduled brief failed: %(name)s") % {"name": schedule.name},
            run.error,
            "/reader/#scheduled-briefs",
            "error:%s" % run.pk,
        )


def reconcile_runs(limit=20):
    """Recover runs whose digest finished but whose terminal hook was lost.

    The digest write and the run/notification write are separate statements. A
    worker crash between them must not leave a run ``dispatched`` forever, so the
    periodic scanner closes that gap using the digest's own terminal status.
    """
    from apps.reader.models import ScheduledDigestRun

    runs = list(
        ScheduledDigestRun.objects.filter(
            status__in=(ScheduledDigestRun.STATUS_DISPATCHED, ScheduledDigestRun.STATUS_RUNNING)
        )
        .select_related("digest", "schedule")
        .order_by("updated_at")[:limit]
    )
    recovered = 0
    for run in runs:
        if run.digest is None:
            with transaction.atomic():
                locked = ScheduledDigestRun.objects.select_for_update().get(pk=run.pk)
                if locked.status not in (ScheduledDigestRun.STATUS_DISPATCHED, ScheduledDigestRun.STATUS_RUNNING):
                    continue
                locked.status = ScheduledDigestRun.STATUS_ERROR
                locked.error = "the AI digest no longer exists"
                locked.finished_at = timezone.now()
                locked.save()
                _timeline(locked, "error", locked.error)
                recovered += 1
            continue
        if run.digest.status in ("done", "error", "cancelled"):
            on_digest_terminal(run.digest, run.digest.status)
            recovered += 1
    return recovered
