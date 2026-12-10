"""The restore cleanup must clear transient state without touching reading state."""

import redis
from django.conf import settings
from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase
from unittest import mock

from apps.reader.models import AIDigest


class RestoreCleanupTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("restore-user", password="x")
        self.digest = AIDigest.objects.create(
            user=self.user,
            status="running",
            lease_owner="dead-worker",
            lease_expires_at=None,
        )
        self.broker = redis.Redis(
            host=settings.REDIS_HOST, port=settings.REDIS_PORT, db=15, decode_responses=True
        )
        self.main = redis.Redis(
            host=settings.REDIS_HOST, port=settings.REDIS_PORT, db=14, decode_responses=True
        )
        self.broker.flushdb()
        self.main.flushdb()
        self.broker.rpush("ai", "stale-task")
        self.broker.rpush("celery", "stale-task")
        self.main.set("newsblur:worker:heartbeat", "123")
        self.main.set("newsblur:ai:worker:state", "busy")
        self.main.set("ai:concurrent", "2")
        self.main.set("RS:1", "keep-me")
        self.main.set("ai:budget:day:20260101", "500")

    def tearDown(self):
        self.broker.flushdb()
        self.main.flushdb()

    def _run(self, *args):
        with mock.patch("apps.reader.management.commands.restore_after_backup._broker", return_value=self.broker):
            with mock.patch("apps.reader.management.commands.restore_after_backup._main", return_value=self.main):
                call_command("restore_after_backup", *args)

    def test_cleanup_clears_transient_state_and_keeps_reading_state(self):
        self._run("--yes")
        self.assertEqual(self.broker.llen("ai"), 0)
        self.assertEqual(self.broker.llen("celery"), 0)
        self.assertFalse(self.main.exists("newsblur:worker:heartbeat"))
        self.assertFalse(self.main.exists("newsblur:ai:worker:state"))
        self.assertFalse(self.main.exists("ai:concurrent"))
        self.assertEqual(self.main.get("RS:1"), "keep-me")
        self.assertEqual(self.main.get("ai:budget:day:20260101"), "500")
        self.assertTrue(self.main.exists("ai:budget:restored_gap"))
        self.digest.refresh_from_db()
        self.assertEqual(self.digest.status, "error")
        self.assertEqual(self.digest.lease_owner, "")

    def test_dry_run_changes_nothing(self):
        self._run()
        self.assertEqual(self.broker.llen("ai"), 1)
        self.assertTrue(self.main.exists("newsblur:worker:heartbeat"))
        self.digest.refresh_from_db()
        self.assertEqual(self.digest.status, "running")

    def test_pending_digest_is_not_silently_retried(self):
        pending = AIDigest.objects.create(user=self.user, status="pending")
        self._run("--yes")
        pending.refresh_from_db()
        self.assertEqual(pending.status, "error")
        self.assertIn("restore", pending.error)
