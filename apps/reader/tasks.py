"""Reader tasks: periodic maintenance for reader subscriptions."""

import redis
from django.conf import settings
from django.contrib.auth.models import User

from apps.reader.models import UserSubscription
from newsblur_web.celeryapp import app


@app.task(name="maintain-feed-subscriptions")
def MaintainFeedSubscriptions(user_id, changed, feed_ids):
    # apps/reader/tasks.py keeps Redis and subscriber maintenance outside the batch HTTP request.
    from apps.rss_feeds.models import Feed

    user = User.objects.filter(pk=user_id).first()
    if user is None:
        return
    feeds = Feed.objects.in_bulk(feed_id for feed_id, _ in changed)
    for feed_id, created in changed:
        feed = feeds.get(feed_id)
        if feed is None:
            continue
        if created:
            feed.setup_feed_for_premium_subscribers()
        if feed.archive_count:
            feed.schedule_fetch_archive_feed()
    redis.Redis(connection_pool=settings.REDIS_PUBSUB_POOL).publish(user.username, "reload:feeds")


@app.task(name="mark-stories-as-unread")
def MarkStoriesAsUnread(user_id, feed_ids, days):
    UserSubscription.mark_stories_as_unread(user_id, feed_ids, days)


@app.task(name="task-rules")
def TaskRules():
    """Apply every user's standing rules to stories from the last window."""
    from apps.reader.rules import apply_rules

    results = apply_rules()
    return {"rules": len(results), "matched": sum(results.values())}


@app.task(name="task-push")
def TaskPush():
    """Deliver one digest per user with a push subscription.

    A per-story push would be a notification storm on a busy account, so each run
    sends at most one message per user: how many unread stories arrived since the
    last push, plus the newest headline to make it worth tapping.
    """
    import datetime

    from django.conf import settings
    from django.utils import timezone

    from apps.reader import push
    from apps.reader.models import PushSubscription, UserSubscription
    from apps.rss_feeds.models import MStory

    if not getattr(settings, "PUSH_ENABLED", False) or not push.is_configured():
        return {"sent": 0, "reason": "disabled"}

    now = timezone.now()
    default_since = now - datetime.timedelta(minutes=15)
    sent = 0

    user_ids = PushSubscription.objects.values_list("user_id", flat=True).distinct()
    for user_id in user_ids:
        subscriptions = PushSubscription.objects.filter(user_id=user_id)
        since = max([s.last_pushed_at or default_since for s in subscriptions] + [default_since])

        feed_ids = list(
            UserSubscription.objects.filter(user_id=user_id, active=True).values_list("feed_id", flat=True)
        )
        if not feed_ids:
            continue

        fresh = list(
            MStory.objects(story_feed_id__in=feed_ids, story_date__gte=since).order_by("-story_date")[:5]
        )
        if not fresh:
            continue

        newest = fresh[0]
        delivered = push.send_to_user(user_id, {
            "title": newest.story_title or "NewsBlur",
            "body": "%%s new stories" % len(fresh) if len(fresh) > 1 else (newest.story_title or ""),
            "url": "/reader/page/%s" % newest.story_feed_id,
            "tag": "newsblur-digest",
        })
        if delivered:
            subscriptions.update(last_pushed_at=now)
            sent += delivered

    return {"sent": sent}

@app.task(name="ai-digest-run", queue="ai")
def TaskAIDigest(digest_id):
    """Build one large digest in the background; the page polls its row for progress."""
    from apps.reader.digest_runner import run_digest

    return run_digest(digest_id)


@app.task(name="ai-translation-run", queue="ai")
def TaskAITranslation(job_id):
    """Translate one article in the AI worker; the reader polls the job row."""
    from apps.reader.ai_translate import run_job

    return run_job(job_id)


@app.task(name="reap-ai-digests")
def ReapAIDigests():
    """Fail digests that have waited too long for an AI worker.

    Without this, a deployment with ``AI_WORKER_ENABLED=False`` (or a worker that
    never starts) leaves rows at ``pending`` forever and the page polls a job that
    no process will ever claim. The reaper runs on the core queue, which is always
    present, and only touches rows older than the configured grace period.
    """
    import datetime

    from django.conf import settings
    from django.utils import timezone

    from apps.reader.models import AIDigest

    max_age = int(getattr(settings, "AI_DIGEST_PENDING_MAX_AGE", 900))
    now = timezone.now()
    cutoff = now - datetime.timedelta(seconds=max_age)
    message = "no AI worker claimed this digest; retry after the worker is enabled"
    rows = list(
        AIDigest.objects.filter(status="pending", created_at__lt=cutoff)
        .order_by("pk")
        .values_list("pk", flat=True)[:50]
    )
    stale = list(
        AIDigest.objects.filter(status="running", lease_expires_at__lt=now)
        .exclude(lease_owner="")
        .order_by("pk")
        .values_list("pk", "lease_owner")[:20]
    )
    if not rows and not stale:
        return 0
    updated = 0
    if rows:
        updated += AIDigest.objects.filter(pk__in=rows, status="pending").update(
            status="error", error=message, lease_owner="", lease_expires_at=None
        )
    for pk, owner in stale:
        updated += AIDigest.objects.filter(
            pk=pk, status="running", lease_owner=owner, lease_expires_at__lt=now
        ).update(
            status="error",
            error="the AI worker lease expired; retry after the worker is healthy",
            lease_owner="",
            lease_expires_at=None,
        )
    if updated:
        from apps.reader import scheduling

        for digest in AIDigest.objects.filter(
            pk__in=rows + [pk for pk, _owner in stale], status="error"
        ):
            scheduling.on_digest_terminal(digest, "error")
    return updated


@app.task(name="reap-reader-notifications")
def ReapReaderNotifications():
    """Report or bound notification history, never touching unread alerts.

    Physical deletion is opt-in: without ``NOTIFICATION_RETENTION_ENABLED`` the
    task returns a bounded dry-run count and deletes nothing. When enabled, read
    rows older than the retention window are deleted and each reader keeps at
    most the configured number of newest read rows. Unread rows are never
    removed here: an alert the reader has not seen is still actionable.
    """
    import datetime

    from django.conf import settings
    from django.db.models import Count, Subquery
    from django.utils import timezone

    from apps.reader.models import ReaderNotification

    now = timezone.now()
    days = max(1, int(getattr(settings, "NOTIFICATION_RETENTION_DAYS", 90)))
    keep = max(1, int(getattr(settings, "NOTIFICATION_HISTORY_LIMIT", 500)))
    enabled = bool(getattr(settings, "NOTIFICATION_RETENTION_ENABLED", False))
    cutoff = now - datetime.timedelta(days=days)
    expired_qs = ReaderNotification.objects.filter(read_at__lt=cutoff)
    expired_candidates = expired_qs.count()

    capped_candidates = 0
    for row in (
        ReaderNotification.objects.filter(read_at__isnull=False)
        .values("user_id")
        .annotate(read_count=Count("pk"))
        .filter(read_count__gt=keep)
    ):
        capped_candidates += row["read_count"] - keep

    if not enabled:
        return {
            "enabled": False,
            "expired": 0,
            "capped": 0,
            "would_expire": expired_candidates,
            "would_cap": capped_candidates,
        }

    deleted, _ = expired_qs.delete()

    capped = 0
    user_ids = list(
        ReaderNotification.objects.filter(read_at__isnull=False)
        .values_list("user_id", flat=True)
        .distinct()
    )
    for user_id in user_ids:
        newest = (
            ReaderNotification.objects.filter(user_id=user_id, read_at__isnull=False)
            .order_by("-created_at", "-pk")
            .values("pk")[:keep]
        )
        removed, _ = (
            ReaderNotification.objects.filter(user_id=user_id, read_at__isnull=False)
            .exclude(pk__in=Subquery(newest))
            .delete()
        )
        capped += removed
    return {
        "enabled": True,
        "expired": deleted,
        "capped": capped,
        "would_expire": expired_candidates,
        "would_cap": capped_candidates,
    }


@app.task(name="cluster-recent-stories")
def ClusterRecentStories():
    """Link recent stories into events on the core queue.

    Bounded by a 72-hour window and a fixed batch size: the first run after a
    deploy cannot scan the whole archive, and a busy feed cannot starve fetching.
    """
    from apps.reader.event_clustering import cluster_recent

    return cluster_recent()


@app.task(name="dispatch-scheduled-digests")
def DispatchScheduledDigests():
    """Create due schedule occurrences and hand them to the AI queue.

    Bounded at both steps. Beat can run this every minute; a slow or unavailable
    AI worker leaves explicit ``worker_blocked`` rows instead of a growing
    pending queue, and a restarted Beat cannot replay an old year of briefs.
    """
    from apps.reader.scheduling import create_due_runs, dispatch_due_runs, reconcile_runs

    created = create_due_runs(limit=20)
    dispatched = dispatch_due_runs(limit=20)
    recovered = reconcile_runs(limit=20)
    return {
        "created": [run.pk for run in created],
        "dispatched": dispatched,
        "recovered": recovered,
    }


@app.task(name="reap-ai-provider-attempts")
def ReapAIProviderAttempts():
    """Bound metadata-only provider attempt rows.

    Attempts are useful for reconciliation, not as an unbounded audit archive.
    Delete at most 5,000 expired rows per daily run so a large backlog cannot
    hold a long transaction or grow the table forever.
    """
    import datetime

    from django.conf import settings
    from django.utils import timezone

    from apps.reader.models import AIProviderAttempt

    days = max(1, int(getattr(settings, "AI_ATTEMPT_RETENTION_DAYS", 30)))
    cutoff = timezone.now() - datetime.timedelta(days=days)
    ids = list(
        AIProviderAttempt.objects.filter(created_at__lt=cutoff)
        .order_by("pk")
        .values_list("pk", flat=True)[:5000]
    )
    if not ids:
        return 0
    deleted, _ = AIProviderAttempt.objects.filter(pk__in=ids).delete()
    return deleted
