"""R02-F: digest leases, cancellation and retry.

The old claim used a fixed 15-minute age, so a digest that legitimately ran longer
could be claimed by a second delivery. These tests pin the lease behaviour without
calling a model.
"""

import datetime
import time
from types import SimpleNamespace
from unittest import mock

import redis
from django.conf import settings
from django.contrib.auth.models import User
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from apps.reader import ai_summary
from apps.reader.digest_runner import run_digest
from apps.reader.views.ai_digest import LeaseLost, finish_digest
from apps.reader.models import AIDigest


@override_settings(
    AI_ENABLED=True,
    AI_BASE_URL="https://ai.invalid/v1",
    AI_MODEL="test-model",
    AI_WORKER_ENABLED=True,
    AI_ALLOW_UNBOUNDED_BUDGET=True,
)
class DigestLeaseTests(TestCase):
    def setUp(self):
        self.redis = redis.Redis(connection_pool=settings.REDIS_POOL)
        self.redis.set(settings.AI_WORKER_HEARTBEAT_KEY, "idle:%s" % time.time(), ex=180)
        self.user = User.objects.create_user("lease-user", password="x")
        self.digest = AIDigest.objects.create(
            user=self.user, window_hours=24, feed_ids=[], status="running",
            started_at=timezone.now(),
            lease_owner="other:1",
            lease_expires_at=timezone.now() + datetime.timedelta(minutes=5),
        )

    def tearDown(self):
        self.redis.delete(settings.AI_WORKER_HEARTBEAT_KEY)

    def test_live_lease_is_not_claimed_twice(self):
        self.assertEqual(run_digest(self.digest.pk), "already running")
        self.digest.refresh_from_db()
        self.assertEqual(self.digest.lease_owner, "other:1")

    def test_expired_lease_is_taken_over(self):
        AIDigest.objects.filter(pk=self.digest.pk).update(
            lease_expires_at=timezone.now() - datetime.timedelta(seconds=1)
        )
        groups = [{"feed_id": 1, "stories": [{"story_hash": "a"}]}]
        with mock.patch(
            "apps.reader.views.ai_digest.collect_groups", return_value=groups
        ), mock.patch(
            "apps.reader.views.ai_digest.finish_digest"
        ) as finish:
            result = run_digest(self.digest.pk)
        self.assertEqual(result, "done")
        finish.assert_called_once()
        self.digest.refresh_from_db()
        self.assertEqual(self.digest.status, "running")
        self.assertEqual(self.digest.lease_owner, "")

    def test_cancel_pending_marks_it_cancelled(self):
        pending = AIDigest.objects.create(user=self.user, status="pending")
        client = Client(HTTP_USER_AGENT="r02-test")
        client.force_login(self.user)
        response = client.post("/reader/ai/digest/%s/cancel" % pending.pk)
        self.assertEqual(response.status_code, 200)
        pending.refresh_from_db()
        self.assertEqual(pending.status, "cancelled")
        self.assertTrue(pending.cancel_requested)

    def test_cancel_running_sets_the_flag(self):
        client = Client(HTTP_USER_AGENT="r02-test")
        client.force_login(self.user)
        response = client.post("/reader/ai/digest/%s/cancel" % self.digest.pk)
        self.assertEqual(response.status_code, 200)
        self.digest.refresh_from_db()
        self.assertEqual(self.digest.status, "running")
        self.assertTrue(self.digest.cancel_requested)

    def test_another_user_cannot_cancel(self):
        other = User.objects.create_user("lease-other", password="x")
        client = Client(HTTP_USER_AGENT="r02-test")
        client.force_login(other)
        response = client.post("/reader/ai/digest/%s/cancel" % self.digest.pk)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["code"], -1)

    def test_retry_requeues_and_clears_the_lease(self):
        AIDigest.objects.filter(pk=self.digest.pk).update(
            status="error", error="boom", lease_expires_at=None
        )
        client = Client(HTTP_USER_AGENT="r02-test")
        client.force_login(self.user)
        with mock.patch("apps.reader.tasks.TaskAIDigest.delay") as delay:
            response = client.post("/reader/ai/digest/%s/retry" % self.digest.pk)
        self.assertEqual(response.status_code, 200)
        delay.assert_called_once_with(self.digest.pk)
        self.digest.refresh_from_db()
        self.assertEqual(self.digest.status, "pending")
        self.assertEqual(self.digest.error, "")


    def test_a_worker_that_lost_its_lease_cannot_write_the_result(self):
        digest = AIDigest.objects.create(
            user=self.user, window_hours=24, feed_ids=[], status="running",
            started_at=timezone.now(), lease_owner="new:2",
            lease_expires_at=timezone.now() + datetime.timedelta(minutes=5),
        )
        with mock.patch.object(
            ai_summary, "summarize_overview",
            return_value={"overview": "x", "bullets": [], "lines": {}, "fallback": False, "batches": 1},
        ):
            story = SimpleNamespace(
                story_title="Lease test",
                story_content="A substantive article body for the lease test.",
                story_content_z=None,
                story_hash="lease:1",
                story_feed_id=1,
                story_permalink="https://example.com/lease",
            )
            groups = [{"feed_id": 1, "title": "Lease", "stories": [story]}]
            with self.assertRaises(LeaseLost):
                finish_digest(digest, groups, "24h", "key", owner="old:1")
        digest.refresh_from_db()
        self.assertEqual(digest.overview, "")
        self.assertEqual(digest.lease_owner, "new:2")

    def test_duplicate_delivery_returns_already_running(self):
        AIDigest.objects.filter(pk=self.digest.pk).update(
            status="pending", lease_owner="", lease_expires_at=None
        )
        first = run_digest(self.digest.pk)
        second = run_digest(self.digest.pk)
        self.assertIn(first, ("empty", "done", "error: no stories in that window"))
        self.assertTrue(second.startswith("already "), second)
