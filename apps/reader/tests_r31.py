"""R31: real multi-batch generation, truthful coverage and parser/cache bounds."""

import json
import re
import uuid
from unittest.mock import patch

from django.test import override_settings
from django.utils import timezone
from datetime import timedelta

from apps.reader import ai_summary
from apps.reader.models import AIDigest
from apps.reader.tests_ai_digest import DigestBase, LOCO_MEM, sse_events
from apps.rss_feeds.models import MStory
from apps.reader.views.ai_digest import SYNC_STORY_LIMIT

HASH_RE = re.compile(r"\[\[#([^\]]+)\]\]")


@override_settings(
    AI_ENABLED=True,
    AI_SCOPE_BACKGROUND=False,
    AI_ALLOW_UNBOUNDED_BUDGET=True,
    AI_BASE_URL="http://ai.invalid/v1",
    AI_API_KEY="k",
    AI_MODEL="test-model",
    AI_MAX_TOKENS=512,
    AI_MAX_INPUT_CHARS=6000,
    AI_DIGEST_COOLDOWN_SECONDS=0,
    CACHES=LOCO_MEM,
)
class R31DigestTests(DigestBase):
    def _stories(self, count, unreadable=0):
        for index in range(count):
            while True:
                guid = "r31-%s-%s" % (index, uuid.uuid4().hex[:10])
                story_hash = MStory.feed_guid_hash_unsaved(self.feed_a.pk, guid)
                if not MStory.objects.filter(story_hash=story_hash).exists():
                    break
            content = "" if index < unreadable else (
                "<p>Substantive article body for subject %s with enough detail to read.</p>" % index
            )
            MStory.objects.create(
                story_hash=story_hash, story_guid=guid, story_feed_id=self.feed_a.pk,
                story_title="Article %s" % index, story_content=content,
                story_date=timezone.now() - timedelta(hours=(index % 20) + 1),
            )

    def _map(self, calls, fail_on=None):
        def fake(prompt, system=None, config=None, style="brief", **kwargs):
            calls.append(("map", system or ""))
            if fail_on and len(calls) == fail_on:
                raise ai_summary.AISummaryError(-1, "batch failed")
            hashes = list(dict.fromkeys(HASH_RE.findall(prompt)))
            return json.dumps({
                "notes": "Batch notes " + " ".join(hashes[:3]),
                "items": [{"id": h, "summary": "Specific report [[%s]]." % h} for h in hashes],
            }, ensure_ascii=False)
        return fake

    def _stream(self, calls, merge_mode="empty_items", merge_items=None):
        def fake(prompt, system=None, config=None, style="brief", **kwargs):
            calls.append(("merge", system or ""))
            if merge_mode == "malformed":
                yield '{"overview": "broken'
                return
            if merge_mode == "plain":
                yield "• Theme: a concrete merged theme\nAlpha: source detail"
                return
            hashes = list(dict.fromkeys(HASH_RE.findall(prompt)))
            payload = {
                "overview": "Merged overview from batch notes.",
                "themes": [{"label": "Theme 1", "text": "Theme detail", "sources": hashes[:2]}],
            }
            if merge_items is not None:
                payload["items"] = merge_items
            yield json.dumps(payload, ensure_ascii=False)
        return fake

    def _stream_post(self, payload, map_fake, stream_fake):
        token = self.preview_token(payload)
        with patch.object(ai_summary, "call_model", side_effect=map_fake), \
                patch.object(ai_summary, "stream_model", side_effect=stream_fake):
            response = self.client.post(
                "/reader/ai/digest/stream",
                data=json.dumps(dict(payload, preview_token=token)),
                content_type="application/json",
            )
            return sse_events(response)

    def test_real_130_stream_keeps_all_map_items_when_merge_has_no_items(self):
        self.assertEqual(SYNC_STORY_LIMIT, 60)
        self._stories(130)
        calls = []
        payload = {"feed_ids": [self.feed_a.pk], "window_hours": 24,
                   "options": {"unread_only": False}}
        events = self._stream_post(payload, self._map(calls), self._stream(calls))
        self.assertEqual(events[-1]["type"], "completed")
        digest = events[-1]["digest"]
        self.assertEqual(digest["status"], "done")
        self.assertEqual(digest["digest_mode"], "full")
        self.assertEqual(len(digest["items"]), 130)
        self.assertTrue(all(i["status"] == "summarized" for i in digest["items"]))
        self.assertTrue(all(i["ai_summary"] for i in digest["items"]))
        self.assertEqual(digest["coverage"]["valid"], 130)
        self.assertEqual(digest["coverage"]["matched"], 130)
        self.assertEqual(digest["coverage"]["submitted"], 130)
        self.assertFalse(digest["coverage"]["partial"])
        self.assertEqual(digest["coverage"]["not_requested"], 0)
        self.assertEqual(digest["coverage"]["content_missing"], 0)
        limit, _ = ai_summary._digest_batch_limits()
        self.assertEqual(len(calls), (130 + limit - 1) // limit + 1)
        stored = AIDigest.objects.get(pk=digest["id"])
        self.assertEqual(stored.options["schema_version"], 2)
        self.assertEqual(len(stored.options["items"]), 130)

    def test_401_stories_are_all_generated_without_raising_the_sync_limit(self):
        self._stories(401)
        calls = []
        payload = {"feed_ids": [self.feed_a.pk], "window_hours": 24,
                   "options": {"unread_only": False}}
        events = self._stream_post(payload, self._map(calls), self._stream(calls))
        self.assertEqual(events[-1]["type"], "completed")
        digest = events[-1]["digest"]
        self.assertEqual(len(digest["items"]), 401)
        self.assertEqual(digest["coverage"]["valid"], 401)
        self.assertTrue(all(i["status"] == "summarized" for i in digest["items"]))

    def test_merge_unknown_ids_do_not_replace_map_items(self):
        self._stories(10)
        calls = []
        payload = {"feed_ids": [self.feed_a.pk], "window_hours": 24,
                   "options": {"unread_only": False}}
        unknown = [{"id": "invented-id", "summary": "Wrong text"}]
        events = self._stream_post(payload, self._map(calls), self._stream(calls, merge_items=unknown))
        digest = events[-1]["digest"]
        self.assertEqual(digest["coverage"]["valid"], 10)
        self.assertTrue(all(i["ai_summary"].startswith("Specific report") for i in digest["items"]))

    def test_plain_text_merge_keeps_map_items_and_marks_structured_fallback(self):
        self._stories(8)
        calls = []
        payload = {"feed_ids": [self.feed_a.pk], "window_hours": 24,
                   "options": {"unread_only": False}}
        events = self._stream_post(payload, self._map(calls), self._stream(calls, merge_mode="plain"))
        digest = events[-1]["digest"]
        self.assertEqual(digest["coverage"]["valid"], 8)
        self.assertTrue(all(i["status"] == "summarized" for i in digest["items"]))

    def test_failed_map_batch_is_partial_and_keeps_other_items(self):
        self._stories(10)
        calls = []
        payload = {"feed_ids": [self.feed_a.pk], "window_hours": 24,
                   "options": {"unread_only": False}}
        events = self._stream_post(payload, self._map(calls, fail_on=2), self._stream(calls))
        self.assertEqual(events[-1]["type"], "completed")
        digest = events[-1]["digest"]
        statuses = [i["status"] for i in digest["items"]]
        self.assertIn("failed", statuses)
        self.assertGreater(digest["coverage"]["valid"], 0)
        self.assertLess(digest["coverage"]["valid"], 10)
        self.assertTrue(digest["coverage"]["partial"])
        self.assertIn("map_batch_failed", digest["coverage"]["partial_reasons"])
        stored = AIDigest.objects.get(pk=digest["id"])
        self.assertTrue(stored.options["input_audit"]["partial_reasons"])

    def test_malformed_merge_is_not_persisted_as_overview_or_cached(self):
        self._stories(4)
        calls = []
        payload = {"feed_ids": [self.feed_a.pk], "window_hours": 24,
                   "options": {"unread_only": False}}
        events = self._stream_post(payload, self._map(calls), self._stream(calls, merge_mode="malformed"))
        digest = events[-1]["digest"]
        self.assertEqual(digest["overview"], "")
        self.assertTrue(digest["coverage"]["partial"])
        self.assertIn("merge_parse_failed", digest["coverage"]["partial_reasons"])
        self.assertEqual(digest["coverage"]["valid"], 4)
        self.assertTrue(all(i["status"] == "summarized" for i in digest["items"]))
        self.assertFalse(ai_summary._valid_cached_digest({"parse_failed": True}, True))
        self.assertFalse(ai_summary._valid_cached_digest({"overview": "x", "batch_results": []}, True))

    def test_full_lists_unreadable_rows_as_content_missing(self):
        self._stories(10, unreadable=1)
        calls = []
        payload = {"feed_ids": [self.feed_a.pk], "window_hours": 24,
                   "options": {"unread_only": False}}
        with patch.object(ai_summary, "call_model", side_effect=self._map(calls)), \
                patch.object(ai_summary, "stream_model", side_effect=self._stream(calls)):
            created = self.post("/reader/ai/digest", payload)
        self.assertEqual(created["status"], "done")
        self.assertEqual(len(created["items"]), 10)
        self.assertEqual(created["coverage"]["matched"], 10)
        self.assertEqual(created["coverage"]["listed"], 10)
        self.assertEqual(created["coverage"]["selected"], 9)
        self.assertEqual(created["coverage"]["valid"], 9)
        self.assertEqual(created["coverage"]["content_missing"], 1)
        missing = [i for i in created["items"] if i["status"] == "content_missing"]
        self.assertEqual(len(missing), 1)
        self.assertEqual(missing[0]["ai_summary"], "")

    def test_fast_mode_summarizes_only_selected_24_and_lists_all_70(self):
        self._stories(70)
        calls = []
        payload = {"feed_ids": [self.feed_a.pk], "window_hours": 24,
                   "options": {"unread_only": False, "digest_mode": "fast"}}
        with patch.object(ai_summary, "call_model", side_effect=self._map(calls)), \
                patch.object(ai_summary, "stream_model", side_effect=self._stream(calls)):
            created = self.post("/reader/ai/digest", payload)
        self.assertEqual(created["digest_mode"], "fast")
        self.assertEqual(len(created["items"]), 70)
        self.assertEqual(created["coverage"]["matched"], 70)
        self.assertEqual(created["coverage"]["selected"], 24)
        self.assertEqual(created["coverage"]["submitted"], 24)
        self.assertEqual(created["coverage"]["valid"], 24)
        self.assertEqual(created["coverage"]["not_requested"], 46)
        self.assertEqual(len([i for i in created["items"] if i["status"] == "summarized"]), 24)
        self.assertEqual(len([i for i in created["items"] if i["status"] == "not_requested"]), 46)

    def test_full_with_fast_depth_is_rejected(self):
        self._stories(1)
        payload = {"feed_ids": [self.feed_a.pk], "window_hours": 24,
                   "options": {"unread_only": False, "digest_mode": "full", "depth": "fast"}}
        with patch.object(ai_summary, "call_model", side_effect=AssertionError("no call")):
            created = self.post("/reader/ai/digest", payload)
        self.assertEqual(created["code"], -1)
        self.assertIn("cannot be combined", created["message"].lower())

    def test_cache_contract_is_v2_and_rejects_incomplete_entries(self):
        self.assertTrue(ai_summary.DIGEST_PROMPT_VERSION.startswith("r37"))
        self.assertFalse(ai_summary._valid_cached_digest(None, True))
        self.assertFalse(ai_summary._valid_cached_digest({"overview": "x", "batch_results": []}, True))
        self.assertFalse(ai_summary._valid_cached_digest({
            "overview": "x", "batch_results": [{"input_ids": ["a"], "missing_ids": ["a"]}],
        }, True))
        self.assertTrue(ai_summary._valid_cached_digest({
            "overview": "x", "batch_results": [{"input_ids": ["a"], "missing_ids": []}],
            "item_summaries": {"a": {"summary": "x"}},
        }, True))


    def test_cancel_after_map_batches_keeps_verified_items_and_marks_partial(self):
        self._stories(130)
        calls = []

        def cancel_merge(prompt, system=None, config=None, style="brief", **kwargs):
            AIDigest.objects.filter(user=self.user).update(cancel_requested=True)
            yield '{"overview": "late", "themes": []}'

        payload = {"feed_ids": [self.feed_a.pk], "window_hours": 24,
                   "options": {"unread_only": False}}
        events = self._stream_post(payload, self._map(calls), cancel_merge)
        self.assertEqual(events[-1]["type"], "canceled")
        digest = AIDigest.objects.filter(user=self.user).latest("pk")
        self.assertEqual(digest.status, "cancelled")
        stored = digest.summary_dict()
        self.assertEqual(len(stored["items"]), 130)
        self.assertEqual(sum(1 for i in stored["items"] if i["status"] == "summarized"), 130)
        self.assertTrue(stored["coverage"]["partial"])
        self.assertIn("cancelled", stored["coverage"]["partial_reasons"])
        self.assertEqual(stored["coverage"]["valid"], 130)

    def test_completed_digest_redelivery_is_a_noop(self):
        from apps.reader import digest_runner
        self._stories(130)
        calls = []
        payload = {"feed_ids": [self.feed_a.pk], "window_hours": 24,
                   "options": {"unread_only": False}}
        events = self._stream_post(payload, self._map(calls), self._stream(calls))
        digest = AIDigest.objects.get(pk=events[-1]["digest"]["id"])
        before_calls = len(calls)
        before_items = digest.summary_dict()["items"]
        self.assertEqual(digest_runner.run_digest(digest.pk), "already done")
        digest.refresh_from_db()
        self.assertEqual(len(calls), before_calls)
        self.assertEqual(digest.summary_dict()["items"], before_items)

    def test_digest_input_prefers_cached_original_text_and_stays_under_budget(self):
        import zlib
        from django.test import override_settings
        self._stories(20)
        story = MStory.objects.filter(story_feed_id=self.feed_a.pk).first()
        marker = "ORIGINAL-TEXT-MARKER-" + ("x" * 180)
        story.original_text_z = zlib.compress(("<p>%s full fetched article body with enough words.</p>" % marker).encode("utf-8"))
        story.save(update_fields=["original_text_z"])
        prompts = []

        def fake(prompt, system=None, config=None, style="brief", **kwargs):
            prompts.append(prompt)
            return json.dumps({"overview": "O", "themes": [], "items": [
                {"id": h, "summary": "Own summary"} for h in re.findall(r"\[\[#([^\]]+)\]\]", prompt)
            ]})

        with override_settings(AI_MAX_INPUT_CHARS=2400), \
                patch.object(ai_summary, "call_model", side_effect=fake):
            created = self.post("/reader/ai/digest", {
                "feed_ids": [self.feed_a.pk], "window_hours": 24,
                "options": {"unread_only": False},
            })
        self.assertEqual(created["code"], 1)
        self.assertTrue(any(marker[:20] in prompt for prompt in prompts))
        self.assertTrue(all(len(prompt) <= 2400 for prompt in prompts))
        self.assertEqual(created["coverage"]["valid"], 20)

    def test_all_unreadable_full_window_lists_rows_without_a_provider_call(self):
        self._stories(5, unreadable=5)
        payload = {"feed_ids": [self.feed_a.pk], "window_hours": 24,
                   "options": {"unread_only": False}}
        with patch.object(ai_summary, "call_model", side_effect=AssertionError("no call")), \
                patch.object(ai_summary, "stream_model", side_effect=AssertionError("no call")):
            created = self.post("/reader/ai/digest", payload)
        self.assertEqual(created["code"], 1, created)
        self.assertEqual(created["status"], "done")
        self.assertEqual(len(created["items"]), 5)
        self.assertTrue(all(i["status"] == "content_missing" for i in created["items"]))
        self.assertEqual(created["coverage"]["matched"], 5)
        self.assertEqual(created["coverage"]["valid"], 0)
        self.assertEqual(created["coverage"]["content_missing"], 5)
