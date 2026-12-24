"""R54: digest run ledger, missing-only resume, and citation counts."""

import json
from datetime import timedelta
from types import SimpleNamespace
from unittest import mock
from unittest.mock import patch

import requests
from django.test import SimpleTestCase, override_settings
from django.utils import timezone

from apps.reader import ai_budget, ai_summary, digest_runner
from apps.reader.models import AIDigest, AIProviderAttempt, AIUsageDaily
from apps.reader.tests_ai_digest import DigestBase, LOCO_MEM, sse_events


class R54CitationCountTests(SimpleTestCase):
    def test_occurrence_count_and_unique_story_count_are_separate(self):
        bullets = [
            {"text": "One", "sources": ["h1", "h2"]},
            {"text": "Two", "sources": ["h1"]},
            {"text": "Three", "sources": ["invented"]},
        ]
        audit = ai_summary.citation_audit(bullets, {"h1", "h2"})
        self.assertEqual(audit["unique_story_count"], 2)
        self.assertEqual(audit["occurrence_count"], 3)
        self.assertEqual(audit["source_ids"], 2)
        self.assertEqual(audit["themes_with_sources"], 2)
        self.assertEqual(audit["allowed_ids"], 2)

    def test_unsupported_sources_never_inflate_either_count(self):
        audit = ai_summary.citation_audit(
            [{"text": "One", "sources": ["invented", "h1"]}], {"h1"}
        )
        self.assertEqual(audit["unique_story_count"], 1)
        self.assertEqual(audit["occurrence_count"], 1)


@override_settings(
    AI_ENABLED=True,
    AI_SCOPE_BACKGROUND=False,
    AI_ALLOW_UNBOUNDED_BUDGET=True,
    AI_BASE_URL="http://ai.invalid/v1",
    AI_API_KEY="k",
    AI_MODEL="test-model",
    CACHES=LOCO_MEM,
)
class R54StreamReceiptTests(DigestBase):
    def stream_model(self, pieces):
        def fake(prompt, system=None, config=None, style="brief", **kwargs):
            for piece in pieces:
                yield piece
        return fake

    def test_stream_receipt_is_run_scoped_and_contains_no_source_text(self):
        story = self.story(
            self.feed_a, "Rates hold",
            content="<p>SECRET-CONTENT-R54 this sentence must never enter a receipt.</p>",
        )
        payload = {
            "feed_ids": [self.feed_a.pk],
            "window_hours": 24,
            "language": "zh",
            "options": {"unread_only": False},
        }
        token = self.preview_token(payload)
        pieces = ["• 政策：利率保持不变 [[#%s]]\n" % story.story_hash, "Alpha: 一句话来源摘要"]
        with patch.object(ai_summary, "stream_model", self.stream_model(pieces)):
            response = self.client.post(
                "/reader/ai/digest/stream",
                data=json.dumps(dict(
                    payload, preview_token=token, client_job_id="r54-receipt-job"
                )),
                content_type="application/json",
            )
            events = sse_events(response)

        self.assertEqual(events[-1]["type"], "completed")
        digest = AIDigest.objects.get(pk=events[-1]["digest"]["id"])
        ledger = digest.options["ledger"]
        self.assertEqual(ledger["schema_version"], 1)
        self.assertEqual(ledger["logical_job_id"], digest.pk)
        self.assertEqual(len(ledger["run_id"]), 32)
        self.assertEqual(ledger["feature"], "ai_digest")
        self.assertEqual(ledger["input_kind"], "feed")
        self.assertEqual(len(ledger["owner_scope"]), 16)
        self.assertNotEqual(ledger["owner_scope"], str(self.user.pk))
        self.assertNotIn(self.user.username, ledger["owner_scope"])
        self.assertEqual(len(ledger["input_fingerprint"]), 64)
        self.assertEqual(ledger["target_language"], "zh-Hans")
        self.assertEqual(ledger["plan"]["planned_count"], 1)
        self.assertEqual(ledger["plan"]["calls"], digest.options["plan"]["calls"])
        self.assertEqual(ledger["tokens"]["plan_estimated"], ledger["plan"]["estimated_tokens"])
        self.assertIn("reported", ledger["tokens"])
        self.assertIn("provider_estimated", ledger["tokens"])
        self.assertIn("usage_counts", ledger["tokens"])
        self.assertIn("unknown_cost", ledger["tokens"])
        self.assertIn("events", ledger["budget"])
        self.assertEqual(ledger["status"], "done")
        self.assertIn("started_at", ledger)
        self.assertIn("finished_at", ledger)

        audit = digest.options["citation_audit"]
        self.assertEqual(audit["unique_story_count"], 1)
        self.assertEqual(audit["occurrence_count"], 1)
        self.assertEqual(digest.bullets[0]["sources"], [story.story_hash])

        serialized = json.dumps(ledger)
        self.assertNotIn("SECRET-CONTENT-R54", serialized)
        self.assertNotIn("http://ai.invalid", serialized)
        self.assertNotIn("api_key", serialized)
        self.assertNotIn("Authorization", serialized)
        self.assertNotIn("Rates hold", serialized)

    def test_cancelled_run_records_cancelled_ledger(self):
        self.story(self.feed_a, "Rates hold")
        payload = {"feed_ids": [self.feed_a.pk], "options": {"unread_only": False}}
        token = self.preview_token(payload)

        def cancel_after_first_chunk(prompt, system=None, config=None, style="brief", **kwargs):
            yield "• 政策：[[日本央行]] 先写出的一段"
            AIDigest.objects.filter(user=self.user).update(cancel_requested=True)
            raise ai_summary.AISummaryError(-1, "provider failed after cancel")

        with patch.object(ai_summary, "stream_model", cancel_after_first_chunk):
            response = self.client.post(
                "/reader/ai/digest/stream",
                data=json.dumps(dict(
                    payload, preview_token=token, client_job_id="r54-cancel-job"
                )),
                content_type="application/json",
            )
            events = sse_events(response)

        self.assertEqual(events[-1]["type"], "canceled")
        digest = AIDigest.objects.get(pk=events[-1]["digest_id"])
        self.assertEqual(digest.status, "cancelled")
        ledger = digest.options["ledger"]
        self.assertEqual(ledger["status"], "cancelled")
        self.assertEqual(ledger["logical_job_id"], digest.pk)
        self.assertIn("finished_at", ledger)

    def test_preview_never_calls_the_provider(self):
        self.story(self.feed_a, "Rates hold")
        payload = {"feed_ids": [self.feed_a.pk], "options": {"unread_only": False}}
        with patch.object(ai_summary, "call_model", side_effect=AssertionError("provider called")), \
             patch.object(ai_summary, "stream_model", side_effect=AssertionError("provider called")):
            preview = self.post("/reader/ai/digest/preview", payload)
        self.assertTrue(preview.get("preview_token"))
        self.assertFalse(AIProviderAttempt.objects.exists())


class R54BudgetReceiptTests(DigestBase):
    def setUp(self):
        super().setUp()
        AIProviderAttempt.objects.all().delete()
        AIUsageDaily.objects.all().delete()
        day, month, auto_day, auto_month = ai_budget._keys() + ai_budget._auto_keys()
        ai_budget._client().delete(
            day, month, auto_day, auto_month,
            "ai:budget:unknown", "ai:budget:unknown:auto",
        )

    def _config(self):
        return SimpleNamespace(
            usable=True, source=None, timeout=5, max_tokens=100,
            model="test-model", base_url="http://ai.invalid/v1", api_key="k",
        )

    def _response(self, status=200):
        response = mock.Mock()
        response.status_code = status
        response.text = "error body"
        response.json.return_value = {
            "choices": [{"message": {"content": "ok"}}],
            "usage": {"prompt_tokens": 7, "completion_tokens": 3, "total_tokens": 10},
        }
        return response

    def _digest(self):
        return AIDigest.objects.create(
            user=self.user,
            window_hours=24,
            feed_ids=[self.feed_a.pk],
            status="running",
            options={
                "stream": True,
                "prompt_version": ai_summary.DIGEST_PROMPT_VERSION,
                "output_language": "en",
                "plan": {
                    "calls": 2, "map_calls": 1, "merge_calls": 1, "single_calls": 0,
                    "planned_count": 3, "estimated_tokens": 900, "prompt_version": "p1",
                },
            },
        )

    @override_settings(AI_DAILY_TOKEN_BUDGET=1000, AI_MONTHLY_TOKEN_BUDGET=100000)
    def test_receipt_sums_reported_estimated_and_unknown_usage_separately(self):
        digest = self._digest()
        started = timezone.now() - timedelta(seconds=1)
        AIProviderAttempt.objects.create(
            request_id="r54-map-provider", job_id=str(digest.pk), stage="map",
            status="ok", http_status=200, latency_ms=50, prompt_tokens=100,
            completion_tokens=20, total_tokens=120, usage_source="provider",
            may_have_billed=True,
        )
        AIProviderAttempt.objects.create(
            request_id="r54-map-429", job_id=str(digest.pk), stage="map",
            status="http_error", http_status=429, latency_ms=20,
            usage_source="unknown", may_have_billed=False, error="HTTP 429",
        )
        AIProviderAttempt.objects.create(
            request_id="r54-merge-estimated", job_id=str(digest.pk), stage="merge",
            status="ok", http_status=200, latency_ms=30, prompt_tokens=20,
            completion_tokens=10, total_tokens=30, usage_source="estimated",
            may_have_billed=False,
        )
        token = ai_budget.set_ledger_job(digest.pk)
        try:
            first = ai_budget.reserve(200)
            ai_budget.settle(first, 120)
            second = ai_budget.reserve(50)
            ai_budget.mark_unknown(second)
        finally:
            ai_budget.reset_ledger_job(token)
        digest_runner._write_run_ledger(digest.pk, "run-r54", started, "done", groups=[])
        digest.refresh_from_db()
        ledger = digest.options["ledger"]
        self.assertEqual(ledger["run_id"], "run-r54")
        self.assertEqual(ledger["actual"]["attempts"], 3)
        self.assertEqual(ledger["actual"]["map"], 2)
        self.assertEqual(ledger["actual"]["merge"], 1)
        self.assertEqual(ledger["tokens"]["reported"]["total"], 120)
        self.assertEqual(ledger["tokens"]["provider_estimated"]["total"], 30)
        self.assertEqual(ledger["tokens"]["usage_counts"],
                         {"reported": 1, "estimated": 1, "unknown": 1})
        self.assertTrue(ledger["tokens"]["unknown_cost"])
        self.assertEqual(ledger["budget"]["reserve_count"], 2)
        self.assertEqual(ledger["budget"]["settle_count"], 1)
        self.assertEqual(ledger["budget"]["settle_actual_tokens"], 120)
        self.assertEqual(ledger["budget"]["unknown_count"], 1)
        self.assertEqual(ledger["budget"]["unknown_tokens"], 50)
        self.assertNotIn("HTTP 429", json.dumps(ledger))

    @override_settings(AI_DAILY_TOKEN_BUDGET=1000, AI_MONTHLY_TOKEN_BUDGET=100000)
    def test_429_and_timeout_become_unknown_cost_events(self):
        digest = self._digest()
        started = timezone.now() - timedelta(seconds=1)
        token = ai_budget.set_ledger_job(digest.pk)
        attempt_token = ai_summary.set_attempt_job(digest.pk)
        try:
            with patch.object(ai_summary.requests, "post", return_value=self._response(429)):
                with self.assertRaises(ai_summary.AISummaryError):
                    ai_summary.call_model("hello", config=self._config())
            with patch.object(
                ai_summary.requests, "post", side_effect=requests.Timeout("slow")
            ):
                with self.assertRaises(ai_summary.AISummaryError):
                    ai_summary.call_model("hello", config=self._config())
        finally:
            ai_summary.reset_attempt_job(attempt_token)
            ai_budget.reset_ledger_job(token)
        rows = list(AIProviderAttempt.objects.filter(job_id=str(digest.pk)))
        self.assertEqual(len(rows), 2)
        by_status = {row.status: row for row in rows}
        self.assertEqual(by_status["http_error"].http_status, 429)
        self.assertEqual(by_status["http_error"].usage_source, "unknown")
        self.assertEqual(by_status["transport_error"].usage_source, "unknown")
        self.assertTrue(by_status["transport_error"].may_have_billed)
        digest_runner._write_run_ledger(digest.pk, "run-fault", started, "error", groups=[])
        digest.refresh_from_db()
        ledger = digest.options["ledger"]
        self.assertEqual(ledger["tokens"]["usage_counts"]["unknown"], 2)
        self.assertTrue(ledger["tokens"]["unknown_cost"])
        self.assertEqual(ledger["budget"]["unknown_count"], 2)
        self.assertEqual(ledger["budget"]["reserve_count"], 2)

    @override_settings(AI_DAILY_TOKEN_BUDGET=1, AI_MONTHLY_TOKEN_BUDGET=100000)
    def test_exhausted_budget_makes_no_provider_request(self):
        digest = self._digest()
        token = ai_budget.set_ledger_job(digest.pk)
        attempt_token = ai_summary.set_attempt_job(digest.pk)
        try:
            with patch.object(ai_summary.requests, "post") as post:
                with self.assertRaises(ai_summary.AISummaryError) as caught:
                    ai_summary.call_model("hello", config=self._config())
        finally:
            ai_summary.reset_attempt_job(attempt_token)
            ai_budget.reset_ledger_job(token)
        self.assertEqual(caught.exception.code, 429)
        post.assert_not_called()
        self.assertFalse(AIProviderAttempt.objects.filter(job_id=str(digest.pk)).exists())
        events = ai_budget.ledger_events(digest.pk)
        self.assertTrue(any(event["event"] == "deny" for event in events))


@override_settings(
    AI_ENABLED=True,
    AI_SCOPE_BACKGROUND=False,
    AI_ALLOW_UNBOUNDED_BUDGET=True,
    AI_BASE_URL="http://ai.invalid/v1",
    AI_API_KEY="k",
    AI_MODEL="test-model",
    CACHES=LOCO_MEM,
)
class R54ResumeMissingOnlyTests(DigestBase):
    def test_resume_reuses_completed_story_and_only_sends_the_missing_one(self):
        done_story = self.story(self.feed_a, "Already done")
        missing_story = self.story(self.feed_a, "Still missing")
        groups = [{
            "feed_id": self.feed_a.pk,
            "title": "Alpha",
            "stories": [done_story, missing_story],
        }]
        prompts = []

        def fake_map(prompt, system=None, config=None, style="brief", **kwargs):
            prompts.append(prompt)
            return json.dumps({
                "items": {missing_story.story_hash: {"summary": "New summary"}}
            })

        def fake_merge(prompt, system=None, config=None, style="brief", **kwargs):
            yield json.dumps({"overview": "Overview", "themes": [], "items": []})

        with patch.object(ai_summary, "call_model", side_effect=fake_map), \
             patch.object(ai_summary, "stream_model", side_effect=fake_merge):
            events = list(ai_summary.summarize_overview_stream(
                groups, "24 hours", key="r54-resume-key", refresh=True,
                depth="standard", full=True,
                resume_items=[{
                    "hash": done_story.story_hash,
                    "status": "summarized",
                    "ai_summary": "Existing summary",
                }],
            ))
        result = [event for event in events if event.get("stage") == "result"][-1]["result"]
        self.assertEqual(len(prompts), 1)
        self.assertNotIn("Already done", prompts[0])
        self.assertIn("Still missing", prompts[0])
        self.assertEqual(
            result["item_summaries"][done_story.story_hash]["summary"],
            "Existing summary",
        )
        self.assertEqual(
            result["item_summaries"][missing_story.story_hash]["summary"],
            "New summary",
        )
        self.assertFalse(result["partial"])

