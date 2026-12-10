"""Make a restored Redis snapshot safe to boot against.

A Redis dump is not just user state: it also contains queued Celery messages, worker
heartbeats, AI leases, concurrency slots and budget counters. Restoring it verbatim
would replay notifications or AI jobs that were already delivered, resurrect a dead
worker as healthy, and hand a new worker a lease that a dead process still owns.

This command deliberately does not touch reading state (``RS:*``), sessions or
caches. It removes or neutralises only the transient keys whose staleness causes
external side effects, and records that the budget counters have a gap.
"""

import datetime
import time

import redis
from django.conf import settings
from django.core.management.base import BaseCommand
from apps.reader.models import AIDigest

QUEUE_NAMES = ("celery", "update_feeds", "new_feeds", "archive", "ai")
HEARTBEAT_KEYS = (
    "newsblur:worker:heartbeat",
    "newsblur:ai:worker:heartbeat",
    "newsblur:ai:worker:state",
)
BUDGET_GAP_KEY = "ai:budget:restored_gap"


def _broker():
    return redis.Redis.from_url(settings.CELERY_BROKER_URL, decode_responses=True)


def _main():
    return redis.Redis(connection_pool=settings.REDIS_POOL)


class Command(BaseCommand):
    help = "Neutralise stale queue, lease and heartbeat state after restoring a Redis backup."

    def add_arguments(self, parser):
        parser.add_argument(
            "--yes",
            action="store_true",
            help="Apply the changes. Without it the command only reports what it would do.",
        )

    def handle(self, *args, **options):
        apply = options["yes"]
        broker = _broker()
        main = _main()
        actions = []

        for queue in QUEUE_NAMES:
            depth = broker.llen(queue)
            if depth:
                actions.append("purge queue %s (%s messages)" % (queue, depth))
                if apply:
                    broker.delete(queue)
        for key in ("unacked", "unacked_index"):
            if broker.exists(key):
                actions.append("delete broker key %s" % key)
                if apply:
                    broker.delete(key)

        for key in HEARTBEAT_KEYS:
            if main.exists(key):
                actions.append("delete stale heartbeat %s" % key)
                if apply:
                    main.delete(key)

        if main.exists("ai:concurrent"):
            actions.append("release stale AI concurrency slots (%s)" % main.get("ai:concurrent"))
            if apply:
                main.delete("ai:concurrent")

        running = AIDigest.objects.filter(status__in=("running", "pending"))
        if running.exists():
            actions.append(
                "mark %s queued/running AI digests as interrupted" % running.count()
            )
            if apply:
                running.update(
                    status="error",
                    error="interrupted by a backup restore; retry from the task list",
                    lease_owner="",
                    lease_expires_at=None,
                    cancel_requested=False,
                )

        # Keep the counters: deleting them would silently hand the restored instance a
        # fresh budget. Record that usage between the dump and now is unknown instead.
        if apply:
            main.set(BUDGET_GAP_KEY, str(int(time.time())))
        actions.append("record an unknown AI budget gap from the backup timestamp")

        if not actions:
            self.stdout.write(self.style.SUCCESS("Nothing to clean; the snapshot was already quiescent."))
            return

        for action in actions:
            self.stdout.write(("applied: " if apply else "would: ") + action)
        if not apply:
            self.stdout.write(self.style.WARNING("Dry run. Re-run with --yes to apply."))
        else:
            self.stdout.write(self.style.SUCCESS("Restore cleanup complete."))
