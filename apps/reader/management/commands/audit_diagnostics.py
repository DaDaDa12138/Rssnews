"""Bounded, read-only production diagnostics used by the round audit.

The R06/R07 audits polluted the PostgreSQL log with shell-expanded SQL and
guessed table names. This command is the supported alternative: it uses the ORM
and validated model fields, opens a read-only transaction, applies a statement
timeout, returns counts and identifiers only, and reports failures instead of
swallowing them.

It is intentionally a diagnostic, not a monitoring daemon. Run it on demand:

    python manage.py audit_diagnostics --json
    python manage.py audit_diagnostics --hours 24 --section feeds,events
"""

import datetime
import json
import time

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import connection, transaction
from django.db.models import Count
from django.utils import timezone


SECTIONS = ("core", "feeds", "events", "ai", "queues")


class Command(BaseCommand):
    help = "Read-only bounded production diagnostics (no article bodies or secrets)."

    def add_arguments(self, parser):
        parser.add_argument("--hours", type=int, default=72, help="Recent-story window; capped at 168.")
        parser.add_argument("--section", default=",".join(SECTIONS), help="Comma-separated sections.")
        parser.add_argument("--json", action="store_true", help="Emit one JSON object.")
        parser.add_argument("--statement-timeout", type=int, default=10, help="PostgreSQL statement timeout in seconds.")

    def handle(self, *args, **options):
        hours = max(1, min(int(options["hours"]), 168))
        requested = [part.strip() for part in options["section"].split(",") if part.strip()]
        sections = [section for section in requested if section in SECTIONS]
        unknown = sorted(set(requested) - set(sections))
        result = {
            "generated_at": timezone.now().isoformat(),
            "window_hours": hours,
            "sections": sections,
            "unknown_sections": unknown,
            "errors": [],
            "data": {},
            "duration_ms": 0,
        }
        started = time.monotonic()
        try:
            with transaction.atomic():
                if connection.vendor == "postgresql":
                    with connection.cursor() as cursor:
                        cursor.execute("SET LOCAL statement_timeout = %s", [int(options["statement_timeout"]) * 1000])
                        cursor.execute("SET TRANSACTION READ ONLY")
                for section in sections:
                    try:
                        result["data"][section] = getattr(self, "_section_%s" % section)(hours)
                    except Exception as error:  # noqa: BLE001 - report, do not hide
                        result["errors"].append({"section": section, "error": type(error).__name__, "message": str(error)[:200]})
        except Exception as error:  # noqa: BLE001
            result["errors"].append({"section": "transaction", "error": type(error).__name__, "message": str(error)[:200]})
        result["duration_ms"] = round((time.monotonic() - started) * 1000, 1)
        if options["json"]:
            self.stdout.write(json.dumps(result, sort_keys=True, ensure_ascii=False))
        else:
            self.stdout.write(json.dumps(result, indent=2, sort_keys=True, ensure_ascii=False))
        if result["errors"]:
            raise SystemExit(2)

    def _section_core(self, hours):
        from django.contrib.auth.models import User

        from apps.reader.models import UserSubscription, UserSubscriptionFolders

        return {
            "users": User.objects.count(),
            "subscriptions": UserSubscription.objects.count(),
            "active_subscriptions": UserSubscription.objects.filter(active=True).count(),
            "folders": UserSubscriptionFolders.objects.count(),
        }

    def _section_feeds(self, hours):
        from apps.reader.models import UserSubscription
        from apps.rss_feeds.models import Feed, MStory

        now = timezone.now()
        stale = Feed.objects.filter(
            active=True,
            active_subscribers=0,
            last_update__lt=now - datetime.timedelta(days=7),
        ).order_by("pk")
        subscribed_ids = UserSubscription.objects.filter(active=True).values_list("feed_id", flat=True)
        stale_subscribed = Feed.objects.filter(
            active=True,
            pk__in=subscribed_ids,
            last_update__lt=now - datetime.timedelta(days=7),
        ).order_by("pk")
        duplicate_hashes = (
            MStory.objects.values("story_hash")
            .annotate(rows=Count("id"))
            .filter(rows__gt=1)
            .order_by("-rows")[:20]
        )
        return {
            "feeds_total": Feed.objects.count(),
            "feeds_active": Feed.objects.filter(active=True).count(),
            "stories": MStory.objects.count(),
            "stale_zero_subscriber": stale.count(),
            "stale_active_subscriptions": stale_subscribed.count(),
            "stale_active_feed_ids": list(stale_subscribed.values_list("pk", flat=True)[:20]),
            "stale_feeds": [
                {
                    "id": feed.pk,
                    "exception_code": feed.exception_code,
                    "errors_since_good": feed.errors_since_good,
                    "last_update": feed.last_update.isoformat() if feed.last_update else None,
                }
                for feed in stale[:20]
            ],
            "duplicate_story_hashes": [
                {"story_hash": row["story_hash"], "rows": row["rows"]} for row in duplicate_hashes
            ],
        }

    def _section_events(self, hours):
        from django.db.models import Subquery

        from apps.reader.models import (
            EventCluster,
            EventClusterCorrection,
            EventClusterMember,
        )
        from apps.rss_feeds.models import MStory

        since = timezone.now() - datetime.timedelta(hours=hours)
        member_hashes = EventClusterMember.objects.values("story_hash")[:5000]
        known = MStory.objects.filter(story_hash__in=Subquery(member_hashes)).values("story_hash")
        return {
            "clusters": EventCluster.objects.count(),
            "members": EventClusterMember.objects.count(),
            "corrections": EventClusterCorrection.objects.count(),
            "unclustered_recent": MStory.objects.filter(
                story_date__gte=since, cluster_checked=False
            ).count(),
            "checked_recent": MStory.objects.filter(
                story_date__gte=since, cluster_checked=True
            ).count(),
            "orphan_members": EventClusterMember.objects.exclude(
                story_hash__in=Subquery(known)
            ).count(),
        }

    def _section_ai(self, hours):
        from apps.reader import ai_worker
        from apps.reader.models import AIDigest, AISettings

        now = timezone.now()
        row = AISettings.load()
        status = ai_worker.status()
        return {
            "settings_present": bool(row),
            "settings_enabled": bool(row and row.enabled),
            "daily_budget": row.daily_token_budget if row else None,
            "monthly_budget": row.monthly_token_budget if row else None,
            "max_concurrent": row.max_concurrent if row else None,
            "key_length": len(row.api_key or "") if row else 0,
            "effective": {
                "state": status.get("state"),
                "accepting": status.get("accepting"),
                "sync_allowed": status.get("sync_allowed"),
                "background_allowed": status.get("background_allowed"),
                "queue_depth": status.get("queue_depth"),
                "age_seconds": status.get("age_seconds"),
            },
            "digests": {
                state: AIDigest.objects.filter(status=state).count()
                for state in ("pending", "running", "done", "error", "cancelled")
            },
            "old_pending_or_running": AIDigest.objects.filter(
                status__in=("pending", "running"),
                created_at__lt=now - datetime.timedelta(minutes=30),
            ).count(),
        }

    def _section_queues(self, hours):
        import redis

        client = redis.Redis(connection_pool=settings.REDIS_POOL)
        broker = redis.Redis.from_url(settings.CELERY_BROKER_URL)
        return {
            "main_redis": {
                name: int(client.llen(name))
                for name in ("celery", "ai", "update_feeds", "new_feeds", "archive")
            },
            "broker": {
                name: int(broker.llen(name))
                for name in ("celery", "ai", "update_feeds", "new_feeds", "archive")
            },
        }
