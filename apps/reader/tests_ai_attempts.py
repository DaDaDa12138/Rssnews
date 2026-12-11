"""R10: every provider HTTP attempt is recorded without private content."""

import datetime
from types import SimpleNamespace
from unittest import mock

import requests
from django.test import TestCase, override_settings
from django.utils import timezone

from apps.reader import ai_budget, ai_summary, ai_usage
from apps.reader.models import AIProviderAttempt, AIUsageDaily
from apps.reader.tasks import ReapAIProviderAttempts


class ProviderAttemptTests(TestCase):
    def setUp(self):
        AIProviderAttempt.objects.all().delete()
        AIUsageDaily.objects.all().delete()
        day, month, auto_day, auto_month = (
            ai_budget._keys() + ai_budget._auto_keys()
        )
        ai_budget._client().delete(day, month, auto_day, auto_month)

    def _config(self):
        return SimpleNamespace(
            usable=True,
            source=None,
            timeout=5,
            max_tokens=100,
            model="test-model",
            base_url="http://ai.invalid/v1",
            api_key="k",
        )

    def _response(self, status=200, body=None):
        response = mock.Mock()
        response.status_code = status
        response.text = "error body"
        response.json.return_value = body or {
            "choices": [{"message": {"content": "ok"}}],
            "usage": {"prompt_tokens": 7, "completion_tokens": 3, "total_tokens": 10},
        }
        return response

    @override_settings(AI_DAILY_TOKEN_BUDGET=1000)
    def test_blocking_success_records_usage_metadata(self):
        with mock.patch.object(ai_summary.requests, "post", return_value=self._response()):
            self.assertEqual(ai_summary.call_model("hello", config=self._config()), "ok")
        attempt = AIProviderAttempt.objects.get()
        self.assertEqual(attempt.status, AIProviderAttempt.STATUS_OK)
        self.assertEqual(attempt.http_status, 200)
        self.assertEqual(attempt.category, "manual")
        self.assertEqual(attempt.total_tokens, 10)
        self.assertEqual(attempt.usage_source, "provider")
        self.assertFalse(attempt.job_id)

    @override_settings(AI_DAILY_TOKEN_BUDGET=1000)
    def test_http_error_is_recorded_and_may_have_billed(self):
        with mock.patch.object(ai_summary.requests, "post", return_value=self._response(500)):
            with self.assertRaises(ai_summary.AISummaryError):
                ai_summary.call_model("hello", config=self._config())
        attempt = AIProviderAttempt.objects.get()
        self.assertEqual(attempt.status, AIProviderAttempt.STATUS_HTTP_ERROR)
        self.assertEqual(attempt.http_status, 500)
        self.assertTrue(attempt.may_have_billed)

    @override_settings(AI_DAILY_TOKEN_BUDGET=1000)
    def test_transport_error_is_recorded(self):
        with mock.patch.object(
            ai_summary.requests, "post", side_effect=requests.ConnectionError("down")
        ):
            with self.assertRaises(ai_summary.AISummaryError):
                ai_summary.call_model("hello", config=self._config())
        attempt = AIProviderAttempt.objects.get()
        self.assertEqual(attempt.status, AIProviderAttempt.STATUS_TRANSPORT_ERROR)
        self.assertIsNone(attempt.http_status)

    @override_settings(AI_DAILY_TOKEN_BUDGET=1000)
    def test_scheduled_context_records_category_and_job(self):
        config = self._config()
        with mock.patch.object(ai_summary.requests, "post", return_value=self._response()):
            token = ai_budget.set_category("scheduled")
            job = ai_summary.set_attempt_job(42)
            try:
                ai_summary.call_model("hello", config=config)
            finally:
                ai_summary.reset_attempt_job(job)
                ai_budget.reset_category(token)
        attempt = AIProviderAttempt.objects.get()
        self.assertEqual(attempt.category, "scheduled")
        self.assertEqual(attempt.job_id, "42")
        self.assertGreater(ai_budget.usage_snapshot()["auto_day"], 0)

    @override_settings(AI_DAILY_TOKEN_BUDGET=1000)
    def test_stream_success_records_one_attempt(self):
        response = mock.MagicMock()
        response.status_code = 200
        response.iter_lines.return_value = [
            b'data: {"choices":[{"delta":{"content":"hi"}}]}',
            b"data: [DONE]",
        ]
        response.__enter__.return_value = response
        with mock.patch.object(ai_summary.requests, "post", return_value=response):
            self.assertEqual(
                list(ai_summary.stream_model("hello", config=self._config())), ["hi"]
            )
        attempt = AIProviderAttempt.objects.get()
        self.assertEqual(attempt.status, AIProviderAttempt.STATUS_OK)
        self.assertEqual(attempt.http_status, 200)
        self.assertFalse(attempt.may_have_billed is False)

    @override_settings(AI_ATTEMPT_RETENTION_DAYS=30)
    def test_retention_task_deletes_only_expired_rows(self):
        old = AIProviderAttempt.objects.create(
            request_id="old",
            status=AIProviderAttempt.STATUS_OK,
        )
        AIProviderAttempt.objects.filter(pk=old.pk).update(
            created_at=timezone.now() - datetime.timedelta(days=60)
        )
        fresh = AIProviderAttempt.objects.create(
            request_id="fresh", status=AIProviderAttempt.STATUS_OK
        )
        self.assertEqual(ReapAIProviderAttempts(), 1)
        self.assertFalse(AIProviderAttempt.objects.filter(pk=old.pk).exists())
        self.assertTrue(AIProviderAttempt.objects.filter(pk=fresh.pk).exists())

    @override_settings(AI_ATTEMPT_RETENTION_DAYS=30)
    def test_usage_ledger_survives_raw_attempt_retention(self):
        old = AIProviderAttempt.objects.create(
            request_id="old-ledger",
            status=AIProviderAttempt.STATUS_OK,
            model="test-model",
            prompt_tokens=7,
            completion_tokens=3,
            total_tokens=10,
            usage_source="provider",
            may_have_billed=True,
        )
        ai_usage.record(old)
        AIProviderAttempt.objects.filter(pk=old.pk).update(
            created_at=timezone.now() - datetime.timedelta(days=60)
        )
        self.assertEqual(ReapAIProviderAttempts(), 1)
        row = AIUsageDaily.objects.get()
        self.assertEqual(row.attempts, 1)
        self.assertEqual(row.total_tokens, 10)
        self.assertEqual(row.provider_usage_attempts, 1)
