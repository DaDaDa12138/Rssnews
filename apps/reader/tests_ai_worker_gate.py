"""AI worker availability: no unbounded pending digests when nobody consumes ``ai``."""

import json
from datetime import timedelta
from unittest.mock import patch

from django.test import override_settings
from django.utils import timezone

from apps.reader.models import AIDigest
from apps.reader.tasks import ReapAIDigests
from apps.reader.tests_ai_digest import DigestBase, LOCO_MEM
from apps.reader.views.ai_digest import SYNC_STORY_LIMIT


@override_settings(
    AI_ENABLED=True,
    AI_BASE_URL="http://ai.invalid/v1",
    AI_API_KEY="k",
    AI_MODEL="test-model",
    AI_WORKER_ENABLED=False,
    CACHES=LOCO_MEM,
)
class WorkerDisabledTests(DigestBase):
    def test_large_digest_is_refused_instead_of_queued(self):
        for index in range(SYNC_STORY_LIMIT + 2):
            self.story(self.feed_a, "Bulk %s" % index)

        with patch("apps.reader.tasks.TaskAIDigest.delay") as delay:
            payload = self.post("/reader/ai/digest", {
                "feed_ids": [self.feed_a.pk], "window_hours": 24,
            })

        self.assertEqual(payload["code"], -1)
        self.assertTrue(payload["worker_disabled"])
        self.assertEqual(payload["status"], "error")
        self.assertFalse(delay.called)
        self.assertEqual(AIDigest.objects.get(pk=payload["digest_id"]).status, "error")

    def test_retry_is_refused_instead_of_leaving_pending(self):
        digest = AIDigest.objects.create(
            user=self.user, status="error", error="previous failure", story_count=100
        )
        payload = self.post("/reader/ai/digest/%s/retry" % digest.pk, {})
        self.assertEqual(payload["code"], -1)
        self.assertTrue(payload["worker_disabled"])
        digest.refresh_from_db()
        self.assertEqual(digest.status, "error")


class ReaperTests(DigestBase):
    def test_old_pending_digest_is_failed(self):
        digest = AIDigest.objects.create(user=self.user, status="pending", story_count=100)
        AIDigest.objects.filter(pk=digest.pk).update(
            created_at=timezone.now() - timedelta(hours=1)
        )
        self.assertEqual(ReapAIDigests(), 1)
        digest.refresh_from_db()
        self.assertEqual(digest.status, "error")
        self.assertIn("no AI worker", digest.error)

    def test_fresh_pending_digest_is_left_alone(self):
        digest = AIDigest.objects.create(user=self.user, status="pending", story_count=100)
        self.assertEqual(ReapAIDigests(), 0)
        digest.refresh_from_db()
        self.assertEqual(digest.status, "pending")
