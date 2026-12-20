"""R36: reliable map batches, semantic ledger and parent-aware repairs."""

import importlib
import json
import re
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.reader import ai_summary
from apps.reader.models import AIDigest, AIProviderAttempt, UserSubscription
digest_view = importlib.import_module("apps.reader.views.ai_digest")
from apps.rss_feeds.models import Feed, MStory

LOCO = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
AI = dict(
    CACHES=LOCO,
    AI_ENABLED=True,
    AI_SCOPE_BACKGROUND=False,
    AI_ALLOW_UNBOUNDED_BUDGET=True,
    AI_BASE_URL="http://ai.invalid/v1",
    AI_API_KEY="k",
    AI_MODEL="r36-test-model",
    AI_MAX_TOKENS=8000,
    AI_MAX_INPUT_CHARS=40000,
    AI_DIGEST_COOLDOWN_SECONDS=0,
)


def _stories(count, feed_id=21):
    return [
        SimpleNamespace(
            story_hash="%s:%06x" % (feed_id, index),
            story_title="R36 story %d" % index,
            story_content="<p>Article %d has a concrete body with enough readable text for a map summary.</p>" % index,
            original_text_z=None,
        )
        for index in range(count)
    ]


def _ids_from(prompt):
    return list(dict.fromkeys(re.findall(r"\[\[#([^\]]+)\]\]", prompt or "")))


def _fake_provider(calls, bad_hash=None, merge_text=None):
    def call(prompt, system=None, config=None, style="brief", **kwargs):
        system = system or ""
        calls.append((prompt, system, style))
        if "one batch" in system:
            ids = _ids_from(prompt)
            if bad_hash and bad_hash in ids:
                raise ai_summary.AISummaryError(500, "provider failed on batch")
            return json.dumps({"items": [
                {"id": story_id, "summary": "Specific summary for %s." % story_id}
                for story_id in ids
            ]})
        if "compressed batch notes" in system:
            if merge_text is not None:
                return merge_text
            return json.dumps({
                "overview": "The window has a clear overview.",
                "themes": [{"label": "Theme", "text": "A concrete theme.", "sources": []}],
            })
        return json.dumps({"items": [], "overview": "Unexpected prompt", "themes": []})
    return call


@override_settings(**AI)
class R36MapReliabilityTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_108_story_map_uses_items_only_batches_and_keeps_all(self):
        stories = _stories(108)
        groups = [{"feed_id": 21, "title": "Feed 21", "stories": stories}]
        calls = []
        with patch.object(ai_summary, "call_model", side_effect=_fake_provider(calls)):
            result = ai_summary.summarize_overview(
                groups, "24h", "r36-test-108", refresh=True, full=True,
            )
        self.assertEqual(len(result["item_summaries"]), 108, result.get("partial_reasons"))
        self.assertFalse(result["partial"])
        self.assertEqual(result["missing_item_ids"], [])
        self.assertEqual(len(result["batch_results"]), 6)
        self.assertEqual(sum(len(report["valid_ids"]) for report in result["batch_results"]), 108)
        self.assertTrue(all(report["semantic_status"] == "ok" for report in result["batch_results"]))
        self.assertTrue(all(report["structured"] and not report["missing_ids"] for report in result["batch_results"]))
        self.assertTrue(all(report["invalid_count"] == 0 for report in result["batch_results"]))
        map_calls = [system for _prompt, system, _style in calls if "one batch" in system]
        self.assertEqual(len(map_calls), 6)
        self.assertTrue(all("Do not add \"overview\" or \"notes\"" in system for system in map_calls))
        self.assertEqual(len(calls), 7)

    def test_failed_map_batch_and_merge_keep_valid_items_readable(self):
        stories = _stories(45)
        groups = [{"feed_id": 21, "title": "Feed 21", "stories": stories}]
        calls = []
        bad_hash = stories[-1].story_hash
        with patch.object(
            ai_summary, "call_model",
            side_effect=_fake_provider(calls, bad_hash=bad_hash, merge_text='{"overview": "broken'),
        ):
            result = ai_summary.summarize_overview(
                groups, "24h", "r36-test-failure", refresh=True, full=True,
            )
        self.assertEqual(len(result["item_summaries"]), 40)
        self.assertEqual(len(result["item_summaries"]), sum(
            len(report["valid_ids"]) for report in result["batch_results"]
        ))
        self.assertEqual(len(result["batch_results"]), 3)
        self.assertFalse(result["fallback"])
        self.assertTrue(result["partial"])
        self.assertIn("map_batch_failed", result["partial_reasons"])
        self.assertIn("merge_parse_failed", result["partial_reasons"])
        failed = [report for report in result["batch_results"] if report["semantic_status"] == "error"]
        self.assertEqual(len(failed), 1)
        self.assertEqual(failed[0]["missing_ids"], sorted(story.story_hash for story in stories[40:]))

    def test_streaming_failed_map_and_merge_keep_valid_items(self):
        stories = _stories(45)
        groups = [{"feed_id": 21, "title": "Feed 21", "stories": stories}]
        calls = []
        bad_hash = stories[-1].story_hash

        def stream(prompt, system=None, config=None, style="digest", **kwargs):
            calls.append((prompt, system, style))
            if "compressed batch notes" in (system or ""):
                yield '{"overview": "broken'
            else:
                yield json.dumps({"overview": "Unexpected prompt", "themes": []})

        with patch.object(ai_summary, "call_model", side_effect=_fake_provider(calls, bad_hash=bad_hash)), \
                patch.object(ai_summary, "stream_model", side_effect=stream):
            events = list(ai_summary.summarize_overview_stream(
                groups, "24h", "r36-test-stream-failure", refresh=True,
                full=True,
            ))
        result = [event["result"] for event in events if event.get("stage") == "result"][-1]
        self.assertEqual(len(result["item_summaries"]), 40)
        self.assertTrue(result["partial"])
        self.assertIn("map_batch_failed", result["partial_reasons"])
        self.assertIn("merge_parse_failed", result["partial_reasons"])
        failed = [report for report in result["batch_results"] if report["semantic_status"] == "error"]
        self.assertEqual(len(failed), 1)
        self.assertEqual(failed[0]["missing_ids"], sorted(story.story_hash for story in stories[40:]))

    def test_semantic_classification_and_invalid_cache_rejected(self):
        allowed = {"21:000000", "21:000001"}
        partial = ai_summary._chunk_semantic(json.dumps({"items": [
            {"id": "21:000000", "summary": "Good summary"},
            {"id": "invented", "summary": "Bad id"},
        ]}), allowed)
        self.assertEqual(partial["semantic_status"], "partial")
        self.assertEqual(partial["invalid_count"], 1)
        self.assertEqual(partial["returned_count"], 1)
        self.assertEqual(partial["missing_ids"], ["21:000001"])

        empty = ai_summary._chunk_semantic("plain prose, no object", allowed)
        self.assertEqual(empty["semantic_status"], "parse_failed")
        self.assertTrue(empty["parse_failed"])

        bad_cache = {
            "version": ai_summary.CHUNK_CACHE_VERSION,
            "input_ids": sorted(allowed),
            "items": {"21:000000": {"summary": "Only one"}},
            "semantic_status": "partial",
            "invalid_count": 0,
            "parse_failed": False,
            "error": "",
        }
        self.assertFalse(ai_summary._valid_cached_chunk(bad_cache, allowed))
        calls = []
        group = {"feed_id": 21, "title": "Feed 21", "stories": [
            SimpleNamespace(story_hash="21:000000", story_title="One",
                            story_content="A concrete body with enough readable text for testing.", original_text_z=None),
        ]}
        with patch.object(ai_summary, "call_model", side_effect=_fake_provider(calls)):
            result = ai_summary._chunk_note_inner(
                {"feed_id": 21, "title": "Feed 21", "stories": group["stories"]},
                0, 1, "24h", "r36-bad-cache", refresh=False, full=True,
            )
        self.assertEqual(len(calls), 1)
        self.assertEqual(result["source"], "provider")
        self.assertEqual(result["semantic_status"], "ok")

    def test_map_prompt_does_not_request_overview(self):
        system = ai_summary.full_digest_system_prompt("standard", chunk=True)
        self.assertIn("one batch", system)
        self.assertIn('{"items"', system)
        self.assertIn("Do not add", system)


@override_settings(**AI)
class R36RepairTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user("r36-repair", "r36r@example.com", "x")
        self.feed = Feed.objects.create(feed_title="R36 Repair Feed", feed_address="http://r36repair.example.invalid/feed")
        UserSubscription.objects.create(user=self.user, feed=self.feed, active=True)
        self.stories = []
        for index in range(108):
            self.stories.append(MStory.objects.create(
                story_hash="%s:%06x" % (self.feed.pk, index),
                story_guid="r36-repair-%d" % index,
                story_feed_id=self.feed.pk,
                story_title="R36 repair story %d" % index,
                story_content="<p>Article %d has enough readable article text for a per-article summary.</p>" % index,
                story_date=timezone.now(),
            ))
        now = timezone.now()
        self.items = []
        for index, story in enumerate(self.stories):
            self.items.append({
                "hash": story.story_hash,
                "story_hash": story.story_hash,
                "feed_id": self.feed.pk,
                "title": story.story_title,
                "status": "summarized" if index < 68 else "missing",
                "ai_summary": ("Original summary %d" % index) if index < 68 else "",
                "selected": True,
                "content_state": "ok",
            })
        self.parent = AIDigest.objects.create(
            user=self.user,
            window_hours=24,
            since=now - timedelta(hours=2),
            until=now + timedelta(hours=2),
            feed_ids=[self.feed.pk],
            options={
                "digest_mode": "full", "depth": "standard", "scope": "all",
                "items": self.items,
                "coverage": {"matched": 108, "selected": 108, "valid": 68, "missing": 40,
                             "failed": 0, "partial": True, "partial_reasons": ["items_missing"]},
                "partial": True,
                "input_audit": {"partial_reasons": ["items_missing"]},
            },
            input_kind="feed",
            input_manifest={"story_hashes": [story.story_hash for story in self.stories]},
            story_count=108,
            model_name="r36-test-model",
            status="done",
            revision=1,
        )
        self.client.defaults["HTTP_USER_AGENT"] = UA
        self.client.force_login(self.user)

    def post(self, path, payload):
        return json.loads(self.client.post(
            path, data=json.dumps(payload), content_type="application/json",
        ).content)

    def test_preview_repairs_only_missing_and_calls_no_provider(self):
        result = self.post(reverse("ai-digest-preview"), {"repair_parent_id": self.parent.pk})
        self.assertEqual(result["code"], 1, result)
        self.assertEqual(result["total"], 40)
        self.assertEqual(result["parent_id"], self.parent.pk)
        self.assertEqual(result["parent_revision"], 1)
        self.assertEqual(len(result["repair"]["candidate_ids"]), 40)
        expected_missing = {item["hash"] for item in self.items if item["status"] == "missing"}
        self.assertEqual(set(result["repair"]["candidate_ids"]), expected_missing)
        self.assertEqual(len(result["sample"]), 5)
        self.assertTrue(all(row["hash"] in expected_missing for row in result["sample"]))
        self.assertEqual(AIProviderAttempt.objects.count(), 0)
        self.assertEqual(AIDigest.objects.count(), 1)

    def test_create_repair_idempotent_then_merge_same_revision(self):
        preview = self.post(reverse("ai-digest-preview"), {"repair_parent_id": self.parent.pk})
        token = preview["preview_token"]
        with patch.object(digest_view, "_ai_worker_enabled", return_value=True), \
                patch("apps.reader.tasks.TaskAIDigest.delay") as delay:
            created = self.post(reverse("ai-digest"), {
                "repair_parent_id": self.parent.pk,
                "preview_token": token,
                "idempotency_key": "r36-repair-fixture",
            })
            self.assertEqual(created["code"], 1, created)
            child = AIDigest.objects.get(pk=created["digest_id"])
            self.assertEqual(child.parent_id, self.parent.pk)
            self.assertEqual(child.revision, 0)
            self.assertEqual(child.status, "pending")
            self.assertEqual(child.repair_key, "r36-repair-fixture")
            self.assertEqual(delay.call_count, 1)
            again = self.post(reverse("ai-digest"), {
                "repair_parent_id": self.parent.pk,
                "preview_token": token,
                "idempotency_key": "r36-repair-fixture",
            })
            self.assertEqual(again["digest_id"], child.pk)
            self.assertTrue(again["reused"])
            self.assertEqual(delay.call_count, 1)

        child.status = "done"
        child.options = {
            "repair": {"parent_id": self.parent.pk, "parent_revision": 1, "attempt": 1},
            "items": [
                {"hash": item["hash"], "story_hash": item["hash"], "feed_id": self.feed.pk,
                 "title": item["title"], "status": "summarized",
                 "ai_summary": "Repaired summary %d" % index,
                 "selected": True, "content_state": "ok"}
                for index, item in enumerate(self.items[68:], start=68)
            ],
            "coverage": {"valid": 40, "missing": 0, "failed": 0, "partial": False},
        }
        child.save(update_fields=["status", "options"])
        result = digest_view._merge_repair_into_parent(child)
        self.assertEqual(result["status"], "merged")
        self.parent.refresh_from_db()
        self.assertEqual(self.parent.revision, 2)
        parent_items = {item["hash"]: item for item in self.parent.options["items"]}
        self.assertEqual(len(parent_items), 108)
        self.assertEqual(sum(1 for item in parent_items.values() if item["status"] == "summarized"), 108)
        self.assertEqual(sum(1 for item in parent_items.values() if item["status"] == "missing"), 0)
        self.assertFalse(self.parent.options["partial"])
        self.assertEqual(self.parent.options["coverage"]["valid"], 108)
        self.assertEqual(self.parent.options["coverage"]["missing"], 0)
        for index, item in enumerate(self.items[:68]):
            self.assertEqual(parent_items[item["hash"]]["ai_summary"], "Original summary %d" % index)
        self.assertEqual(parent_items[self.items[68]["hash"]]["ai_summary"], "Repaired summary 68")
        self.assertTrue(parent_items[self.items[68]["hash"]].get("repaired"))
        self.assertEqual(parent_items[self.items[68]["hash"]].get("repair_child_id"), child.pk)
        self.assertEqual(len(self.parent.options["repairs"]), 1)
        self.assertEqual(self.parent.options["repairs"][0]["added_ids"], sorted(item["hash"] for item in self.items[68:]))
        # A repeated call is a no-op and cannot duplicate audit entries.
        repeat = digest_view._merge_repair_into_parent(child)
        self.assertEqual(repeat["status"], "merged")
        self.parent.refresh_from_db()
        self.assertEqual(self.parent.revision, 2)
        self.assertEqual(len(self.parent.options["repairs"]), 1)

    def test_second_different_key_is_busy_while_repair_child_active(self):
        preview = self.post(reverse("ai-digest-preview"), {"repair_parent_id": self.parent.pk})
        with patch.object(digest_view, "_ai_worker_enabled", return_value=True), \
                patch("apps.reader.tasks.TaskAIDigest.delay") as delay:
            first = self.post(reverse("ai-digest"), {
                "repair_parent_id": self.parent.pk,
                "preview_token": preview["preview_token"],
                "idempotency_key": "r37-repair-first",
            })
            second = self.post(reverse("ai-digest"), {
                "repair_parent_id": self.parent.pk,
                "preview_token": preview["preview_token"],
                "idempotency_key": "r37-repair-second",
            })
        self.assertEqual(first["code"], 1, first)
        self.assertEqual(second["code"], -1)
        self.assertEqual(second["error_code"], "repair_busy")
        self.assertEqual(AIDigest.objects.filter(parent=self.parent).count(), 1)
        self.assertEqual(delay.call_count, 1)

    def test_attempt_telemetry_links_parent_stage_batch_and_semantics(self):
        from apps.reader import ai_summary as summary

        request_id = "r36-telemetry-attempt"
        summary.clear_last_attempt()
        summary._LAST_ATTEMPT_ID.set(request_id)
        token = summary.set_attempt_meta(
            stage="map", batch_id="21:0", parent_id=77, prompt_version="r36-test",
            planned_count=3, sent_count=2, planned_ids_hash="planned",
            sent_ids_hash="sent", input_chars=1234,
        )
        try:
            summary._record_provider_attempt(
                request_id, status="ok", latency_ms=12,
                usage={"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18,
                       "completion_tokens_details": {"reasoning_tokens": 3}},
                model="r36-test-model",
            )
        finally:
            summary.reset_attempt_meta(token)
        attempt = AIProviderAttempt.objects.get(request_id=request_id)
        self.assertEqual(attempt.stage, "map")
        self.assertEqual(attempt.batch_id, "21:0")
        self.assertEqual(attempt.parent_id, 77)
        self.assertEqual(attempt.prompt_version, "r36-test")
        self.assertEqual(attempt.planned_count, 3)
        self.assertEqual(attempt.sent_count, 2)
        self.assertEqual(attempt.planned_ids_hash, "planned")
        self.assertEqual(attempt.sent_ids_hash, "sent")
        self.assertEqual(attempt.input_chars, 1234)
        self.assertEqual(attempt.reasoning_tokens, 3)
        self.assertEqual(attempt.job_id, "")

        summary.record_attempt_semantics(
            {"semantic_status": "ok", "structured": True, "invalid_count": 0,
             "returned_count": 2, "missing_ids": []},
            output_chars=456,
        )
        attempt.refresh_from_db()
        self.assertEqual(attempt.semantic_status, "ok")
        self.assertTrue(attempt.structured)
        self.assertEqual(attempt.returned_count, 2)
        self.assertEqual(attempt.output_chars, 456)
        self.assertEqual(attempt.error_class, "")
        summary.clear_last_attempt()

    def test_stream_creation_persists_plan(self):
        request = RequestFactory().post("/reader/ai/digest/stream")
        request.user = self.user
        ctx = {
            "hours": 24, "since": self.parent.since, "until": self.parent.until,
            "feed_ids": [self.feed.pk], "options": {}, "manifest": {},
            "total": 108,
            "estimate": {"calls": 55, "map_calls": 54, "merge_calls": 1,
                         "single_calls": 0, "planned_count": 108},
        }
        digest = digest_view._create_stream_digest(request, ctx, "", "")
        self.assertEqual(digest.options["plan"]["calls"], 55)
        self.assertEqual(digest.options["plan"]["map_calls"], 54)
        self.assertTrue(digest.options["stream"])

    def test_history_hides_repair_child(self):
        child = AIDigest.objects.create(
            user=self.user, parent=self.parent, revision=0, repair_key="r36-history-child",
            window_hours=24, since=self.parent.since, until=self.parent.until,
            feed_ids=[self.feed.pk], options={}, input_kind="feed", story_count=40,
            status="done",
        )
        response = json.loads(self.client.get(reverse("ai-digest-history")).content)
        ids = [row["id"] for row in response["digests"]]
        self.assertIn(self.parent.pk, ids)
        self.assertNotIn(child.pk, ids)
