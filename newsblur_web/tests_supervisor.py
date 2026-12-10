from django.test import SimpleTestCase

from newsblur_web.supervisor import ai_worker_enabled


class AIWorkerGateTests(SimpleTestCase):
    def test_ai_worker_requires_ai_enabled(self):
        self.assertFalse(ai_worker_enabled({}))
        self.assertFalse(ai_worker_enabled({"AI_WORKER_ENABLED": "1"}))
        self.assertFalse(ai_worker_enabled({"AI_ENABLED": "0", "AI_WORKER_ENABLED": "1"}))

    def test_ai_worker_starts_when_both_are_on(self):
        self.assertTrue(ai_worker_enabled({"AI_ENABLED": "1"}))
        self.assertTrue(ai_worker_enabled({"AI_ENABLED": "true", "AI_WORKER_ENABLED": "yes"}))

    def test_explicit_worker_off_wins(self):
        self.assertFalse(ai_worker_enabled({"AI_ENABLED": "1", "AI_WORKER_ENABLED": "0"}))
