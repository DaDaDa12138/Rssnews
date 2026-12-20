"""R30 coverage contract: every submitted article has its own summary and bound."""

import json
import re
import uuid
from unittest.mock import patch

from django.test import override_settings

from apps.reader import ai_summary
from apps.reader.models import AIDigest
from apps.reader.tests_ai_digest import DigestBase, LOCO_MEM, sse_events
from apps.rss_feeds.models import MStory

HASH_RE = re.compile(r"\[\[#([^\]]+)\]\]")


@override_settings(
    AI_ENABLED=True,
    AI_SCOPE_BACKGROUND=False,
    AI_ALLOW_UNBOUNDED_BUDGET=True,
    AI_BASE_URL="http://ai.invalid/v1",
    AI_API_KEY="k",
    AI_MODEL="test-model",
    AI_DIGEST_COOLDOWN_SECONDS=0,
    CACHES=LOCO_MEM,
)
class R30DigestCoverageTests(DigestBase):
    def _stories(self, count):
        from django.utils import timezone
        from datetime import timedelta
        for index in range(count):
            while True:
                guid = "r30-%s-%s" % (index, uuid.uuid4().hex[:10])
                story_hash = MStory.feed_guid_hash_unsaved(self.feed_a.pk, guid)
                if not MStory.objects.filter(story_hash=story_hash).exists():
                    break
            MStory.objects.create(
                story_hash=story_hash,
                story_guid=guid,
                story_feed_id=self.feed_a.pk,
                story_title="Article %s" % index,
                story_content="<p>Substantive article body for subject %s with enough detail to read.</p>" % index,
                story_date=timezone.now() - timedelta(hours=(index % 20) + 1),
            )

    def _full_fake(self, calls):
        def fake(prompt, system=None, config=None, style="brief", **kwargs):
            calls.append(system or "")
            if "compress a batch" in (system or ""):
                hashes = HASH_RE.findall(prompt)
                return json.dumps({
                    "notes": "Batch notes covering " + " ".join(hashes[:2]),
                    "items": [
                        {"id": h, "summary": "Specific report for article [[%s]]." % h}
                        for h in dict.fromkeys(hashes)
                    ],
                }, ensure_ascii=False)
            if "compressed batch notes" in (system or ""):
                hashes = HASH_RE.findall(prompt)
                return json.dumps({
                    "overview": "Overview covers all batches.",
                    "themes": [
                        {"label": "T%d" % i, "text": "Theme %d detail" % i,
                         "sources": hashes[:2] if hashes else []}
                        for i in range(12)
                    ],
                }, ensure_ascii=False)
            hashes = HASH_RE.findall(prompt)
            return json.dumps({
                "overview": "One-call overview",
                "themes": [{"label": "T1", "text": "Theme one", "sources": hashes[:1]}],
                "items": [{"id": h, "summary": "Own summary for %s" % h} for h in dict.fromkeys(hashes)],
            }, ensure_ascii=False)
        return fake

    def test_130_stories_yield_130_items_and_full_coverage(self):
        self._stories(130)
        calls = []
        payload = {"feed_ids": [self.feed_a.pk], "window_hours": 24,
                   "options": {"unread_only": False}}
        with patch("apps.reader.views.ai_digest.SYNC_STORY_LIMIT", 200), \
                patch.object(ai_summary, "call_model", side_effect=self._full_fake(calls)):
            created = self.post("/reader/ai/digest", payload)
        self.assertEqual(created["code"], 1)
        self.assertEqual(created["status"], "done")
        self.assertEqual(created["digest_mode"], "full")
        self.assertEqual(created["schema_version"], 2)
        coverage = created["coverage"]
        self.assertEqual(coverage["matched"], 130)
        self.assertEqual(coverage["listed"], 130)
        self.assertEqual(coverage["eligible"], 130)
        self.assertEqual(coverage["selected"], 130)
        self.assertEqual(coverage["submitted"], 130)
        self.assertEqual(coverage["valid"], 130)
        self.assertEqual(coverage["themes"], 12)
        self.assertEqual(coverage["not_requested"], 0)
        self.assertEqual(coverage["content_missing"], 0)
        self.assertTrue(coverage["historical_input_verified"])
        self.assertEqual(len(created["items"]), 130)
        self.assertTrue(all(item["status"] == "summarized" for item in created["items"]))
        self.assertTrue(all(item["ai_summary"] for item in created["items"]))
        self.assertTrue(all(item["title"].startswith("Article ") for item in created["items"]))
        self.assertTrue(all(item["permalink"] is not None for item in created["items"]))
        self.assertEqual(len(created["bullets"]), 12)
        limit, _ = ai_summary._digest_batch_limits()
        expected_calls = (130 + limit - 1) // limit + 1
        self.assertEqual(len(calls), expected_calls)

        detail = json.loads(self.client.get("/reader/ai/digest/%s" % created["digest_id"]).content)["digest"]
        self.assertEqual(detail["coverage"]["submitted"], 130)
        self.assertEqual(len(detail["items"]), 130)
        self.assertEqual(detail["themes"], detail["bullets"])

        page = json.loads(self.client.get(
            "/reader/ai/digest/%s/items/?page=2&page_size=25" % created["digest_id"]
        ).content)
        self.assertEqual(page["total"], 130)
        self.assertEqual(len(page["items"]), 25)
        self.assertEqual(page["page"], 2)
        self.assertTrue(page["has_next"])
        self.assertEqual(page["schema_version"], 2)

        # The same request reuses the persisted overview; no second provider call.
        with patch("apps.reader.views.ai_digest.SYNC_STORY_LIMIT", 200), \
                patch.object(ai_summary, "call_model", side_effect=self._full_fake(calls)):
            again = self.post("/reader/ai/digest", payload)
        self.assertEqual(again["code"], 1)
        self.assertEqual(len(calls), expected_calls)
        self.assertEqual(again["coverage"]["submitted"], 130)

    def test_fast_mode_is_bounded_and_reports_full_window(self):
        self._stories(70)
        calls = []
        payload = {"feed_ids": [self.feed_a.pk], "window_hours": 24,
                   "options": {"unread_only": False, "digest_mode": "fast"}}
        with patch("apps.reader.views.ai_digest.SYNC_STORY_LIMIT", 200), \
                patch.object(ai_summary, "call_model", side_effect=self._full_fake(calls)):
            created = self.post("/reader/ai/digest", payload)
        self.assertEqual(created["code"], 1)
        self.assertEqual(created["digest_mode"], "fast")
        limit, _ = ai_summary._digest_batch_limits()
        expected_calls = (24 + limit - 1) // limit + 1
        self.assertEqual(len(calls), expected_calls)
        self.assertEqual(len(created["items"]), 70)
        self.assertEqual(len([i for i in created["items"] if i["status"] == "summarized"]), 24)
        self.assertEqual(len([i for i in created["items"] if i["status"] == "not_requested"]), 46)
        self.assertTrue(all(item["ai_summary"] for item in created["items"] if item["status"] == "summarized"))
        self.assertTrue(all(item["ai_summary"] == "" for item in created["items"] if item["status"] == "not_requested"))
        self.assertEqual(created["coverage"]["matched"], 70)
        self.assertEqual(created["coverage"]["listed"], 70)
        self.assertEqual(created["coverage"]["selected"], 24)
        self.assertEqual(created["coverage"]["submitted"], 24)
        self.assertEqual(created["coverage"]["valid"], 24)
        self.assertEqual(created["coverage"]["not_requested"], 46)
        detail = json.loads(self.client.get("/reader/ai/digest/%s" % created["digest_id"]).content)["digest"]
        self.assertEqual(len(detail["items"]), 70)
        self.assertEqual(detail["coverage"]["submitted"], 24)
        self.assertNotIn("coverage_input", detail["options"])
        self.assertNotIn("rows", detail["options"])

    def test_legacy_row_is_labeled_without_regeneration(self):
        digest = AIDigest.objects.create(
            user=self.user, window_hours=24, feed_ids=[self.feed_a.pk],
            options={"output_language": "en"}, story_count=3, status="done",
            overview="Old overview", bullets=[{"label": "Old", "text": "Old bullet"}],
        )
        with patch.object(ai_summary, "call_model", side_effect=AssertionError("no call")):
            detail = json.loads(self.client.get("/reader/ai/digest/%s" % digest.pk).content)["digest"]
            history = json.loads(self.client.get("/reader/ai/digest/history").content)
        self.assertEqual(detail["schema_version"], 1)
        self.assertEqual(detail["digest_mode"], "legacy")
        self.assertEqual(detail["items"], [])
        self.assertEqual(detail["coverage"]["themes"], 1)
        self.assertFalse(detail["coverage"]["historical_input_verified"])
        row = [r for r in history["digests"] if r["id"] == digest.pk][0]
        self.assertEqual(row["digest_mode"], "legacy")
        self.assertEqual(row["schema_version"], 1)
        self.assertFalse(row["has_items"])
        page = json.loads(self.client.get("/reader/ai/digest/%s/items/" % digest.pk).content)
        self.assertEqual(page["total"], 0)
        self.assertEqual(page["digest_mode"], "legacy")

    def test_stream_full_json_returns_items_and_overview(self):
        self._stories(3)
        payload = {"feed_ids": [self.feed_a.pk], "window_hours": 24,
                   "options": {"unread_only": False}}
        token = self.preview_token(payload)
        calls = []

        def stream(prompt, system=None, config=None, style="brief", **kwargs):
            calls.append(system or "")
            hashes = HASH_RE.findall(prompt)
            doc = json.dumps({
                "overview": "Streamed overview",
                "themes": [{"label": "T1", "text": "Theme one", "sources": hashes[:1]}],
                "items": [{"id": h, "summary": "Stream item %s" % h} for h in dict.fromkeys(hashes)],
            }, ensure_ascii=False)
            for index in range(0, len(doc), 17):
                yield doc[index:index + 17]

        with patch.object(ai_summary, "stream_model", stream):
            response = self.client.post(
                "/reader/ai/digest/stream",
                data=json.dumps(dict(payload, preview_token=token)),
                content_type="application/json",
            )
            events = sse_events(response)
        self.assertEqual(events[-1]["type"], "completed")
        data = events[-1]["digest"]
        self.assertEqual(data["status"], "done")
        self.assertEqual(data["digest_mode"], "full")
        self.assertEqual(len(data["items"]), 3)
        self.assertEqual({item["status"] for item in data["items"]}, {"summarized"})
        self.assertEqual(data["overview"], "Streamed overview")
        self.assertEqual(len(calls), 1)
    def test_original_text_requires_subscription_and_returns_meta(self):
        story = self.story(self.feed_a, "Fulltext permission")
        story.original_text_meta = {"status": "saved", "reason": "quality_better"}
        story.save(update_fields=["original_text_meta"])
        with patch.object(MStory, "fetch_original_text", return_value="<p>%s</p>" % ("full text " * 40)):
            allowed = json.loads(self.client.get(
                "/rss_feeds/original_text", {"story_hash": story.story_hash}
            ).content)
            self.assertFalse(allowed["failed"])
            self.assertEqual(allowed["original_text_meta"]["status"], "saved")
            other = type(self.user).objects.create_user("r30-other", "o@example.com", "x")
            self.client.force_login(other)
            denied = json.loads(self.client.get(
                "/rss_feeds/original_text", {"story_hash": story.story_hash}
            ).content)
            self.assertTrue(denied["failed"])
            self.assertIsNone(denied["original_text"])
            self.assertNotIn("original_text_meta", denied)
    def test_boundary_story_counts_keep_every_item(self):
        for count in (1, 8, 9, 24, 25, 39, 40, 41, 400):
            with self.subTest(count=count):
                MStory.objects.filter(story_feed_id=self.feed_a.pk).delete()
                self._stories(count)
                calls = []
                payload = {"feed_ids": [self.feed_a.pk], "window_hours": 24,
                           "options": {"unread_only": False}}
                with patch("apps.reader.views.ai_digest.SYNC_STORY_LIMIT", 500), \
                        patch.object(ai_summary, "call_model", side_effect=self._full_fake(calls)):
                    created = self.post("/reader/ai/digest", payload)
                self.assertEqual(created["code"], 1)
                self.assertEqual(created["status"], "done")
                self.assertEqual(len(created["items"]), count)
                self.assertEqual(created["coverage"]["matched"], count)
                self.assertEqual(created["coverage"]["listed"], count)
                self.assertEqual(created["coverage"]["submitted"], count)
                self.assertEqual(created["coverage"]["valid"], count)

    def test_401_stories_are_all_listed_and_summarized(self):
        self._stories(401)
        calls = []
        payload = {"feed_ids": [self.feed_a.pk], "window_hours": 24,
                   "options": {"unread_only": False}}
        with patch("apps.reader.views.ai_digest.SYNC_STORY_LIMIT", 500), \
                patch.object(ai_summary, "call_model", side_effect=self._full_fake(calls)):
            created = self.post("/reader/ai/digest", payload)
        self.assertEqual(created["code"], 1)
        self.assertEqual(created["status"], "done")
        self.assertEqual(len(created["items"]), 401)
        self.assertEqual(created["coverage"]["matched"], 401)
        self.assertEqual(created["coverage"]["listed"], 401)
        self.assertEqual(created["coverage"]["submitted"], 401)
        self.assertEqual(created["coverage"]["valid"], 401)
        self.assertEqual(created["coverage"]["themes"], 12)
        self.assertGreaterEqual(len(calls), 11)

