"""The idle AI worker must keep /_health/ai green between digests."""

from types import SimpleNamespace

from django.conf import settings
from django.test import TestCase

from newsblur_web.celeryapp import refresh_ai_worker_heartbeat
from apps.reader import ai_budget


class AIWorkerHeartbeatTests(TestCase):
    def setUp(self):
        import redis

        self.client = redis.Redis(connection_pool=settings.REDIS_POOL)
        self.key = settings.AI_WORKER_HEARTBEAT_KEY
        self.client.delete(self.key)

    def tearDown(self):
        self.client.delete(self.key)

    def test_an_idle_heartbeat_is_refreshed(self):
        refresh_ai_worker_heartbeat(sender=SimpleNamespace(hostname="ai@host"))
        value = self.client.get(self.key)
        self.assertTrue(value and value.startswith("idle:"))

    def test_a_busy_digest_keeps_its_heartbeat(self):
        self.client.set(self.key, "busy:123", ex=180)
        refresh_ai_worker_heartbeat(sender=SimpleNamespace(hostname="ai@host"))
        self.assertEqual(self.client.get(self.key), "busy:123")

    def test_the_core_worker_does_not_write_the_ai_key(self):
        refresh_ai_worker_heartbeat(sender=SimpleNamespace(hostname="celery@host"))
        self.assertIsNone(self.client.get(self.key))
