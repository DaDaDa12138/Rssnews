"""R02-E: the AI queue is separate from the core queue.

These tests do not need a broker: they assert the routing table the worker reads
and the health endpoint that tells a busy AI worker from a dead one.
"""

import time

import redis
from django.conf import settings
from django.test import TestCase, override_settings

from newsblur_web.celeryapp import app


class TaskRoutingTests(TestCase):
    def test_digest_goes_to_the_ai_queue(self):
        routed = app.amqp.router.route({}, "ai-digest-run")
        self.assertEqual(routed["queue"].name, "ai")

    def test_core_tasks_stay_on_the_default_queue(self):
        routed = app.amqp.router.route({}, "task-feeds")
        self.assertEqual(routed["queue"].name, "celery")

    def test_ai_queue_is_declared(self):
        self.assertIn("ai", {queue.name for queue in settings.CELERY_TASK_QUEUES})


class AIHealthTests(TestCase):
    def setUp(self):
        from apps.reader import ai_summary

        ai_summary.forget_config()
        self.client = redis.Redis(connection_pool=settings.REDIS_POOL)
        self.client.delete(settings.AI_WORKER_HEARTBEAT_KEY)

    def tearDown(self):
        self.client.delete(settings.AI_WORKER_HEARTBEAT_KEY)

    @override_settings(AI_ENABLED=True, AI_BASE_URL="https://ai.invalid/v1", AI_MODEL="test-model")
    def test_missing_heartbeat_is_unhealthy(self):
        from django.test import Client

        response = Client(HTTP_USER_AGENT="r02-test").get("/_health/ai")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["status"], "missing")

    @override_settings(AI_ENABLED=True, AI_BASE_URL="https://ai.invalid/v1", AI_MODEL="test-model")
    def test_fresh_heartbeat_is_healthy(self):
        from django.test import Client

        self.client.set(
            settings.AI_WORKER_HEARTBEAT_KEY, "busy:%s" % time.time(), ex=180
        )
        response = Client(HTTP_USER_AGENT="r02-test").get("/_health/ai")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["status"], "ok")
        self.assertEqual(body["state"], "busy")

    @override_settings(AI_ENABLED=True, AI_BASE_URL="https://ai.invalid/v1", AI_MODEL="test-model")
    def test_stale_heartbeat_is_unhealthy(self):
        from django.test import Client

        self.client.set(
            settings.AI_WORKER_HEARTBEAT_KEY, "idle:%s" % (time.time() - 600), ex=180
        )
        response = Client(HTTP_USER_AGENT="r02-test").get("/_health/ai")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["status"], "stale")

    @override_settings(AI_ENABLED=False, AI_WORKER_ENABLED=True)
    def test_settings_enabled_but_environment_ai_off_is_a_configuration_mismatch(self):
        from django.test import Client

        from apps.reader import ai_summary
        from apps.reader.models import AISettings

        AISettings.objects.create(
            enabled=True, base_url="https://ai.invalid/v1", model="test-model"
        )
        ai_summary.forget_config()
        response = Client(HTTP_USER_AGENT="r02-test").get("/_health/ai")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["state"], "configuration_mismatch")

    def test_disabled_worker_reports_disabled(self):
        from django.test import Client, override_settings

        with override_settings(AI_ENABLED=False, AI_WORKER_ENABLED=False):
            response = Client(HTTP_USER_AGENT="r02-test").get("/_health/ai")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "disabled")

    def test_ai_disabled_ignores_a_leftover_heartbeat(self):
        from django.test import Client, override_settings

        self.client.set(settings.AI_WORKER_HEARTBEAT_KEY, "idle:%s" % time.time(), ex=180)
        with override_settings(AI_ENABLED=False):
            response = Client(HTTP_USER_AGENT="r02-test").get("/_health/ai")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "disabled")
