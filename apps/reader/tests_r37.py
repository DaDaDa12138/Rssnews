"""R37: frozen language, semantic diagnostics, scoped budget and theme-only refresh."""

import importlib
import json
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest import mock
import zlib

from django.contrib.auth.models import User
from django.test import RequestFactory, TestCase, override_settings
from django.utils import timezone

from apps.reader import ai_budget, ai_content, ai_language, ai_summary, digest_runner
from apps.reader.models import AIDigest

digest_view = importlib.import_module("apps.reader.views.ai_digest")


def _stories(count, feed_id=37):
    from types import SimpleNamespace

    return [
        SimpleNamespace(
            story_hash="%s:%06x" % (feed_id, index),
            story_title="R37 story %d" % index,
            story_content="<p>Article %d has a concrete body with enough readable text for a summary.</p>" % index,
            original_text_z=None,
        )
        for index in range(count)
    ]


def _ids(prompt):
    import re

    return list(dict.fromkeys(re.findall(r"\[\[#([^\]]+)\]\]", prompt or "")))


def _provider(calls):
    def call(prompt, system=None, config=None, style="brief", language=None, **kwargs):
        calls.append((language, ai_language.with_instruction(system or "", code=language)))
        if "one batch" in (system or ""):
            return json.dumps({"items": [
                {"id": story_id, "summary": "Summary for %s." % story_id}
                for story_id in _ids(prompt)
            ]})
        return json.dumps({
            "overview": "A clear overview.",
            "themes": [{"label": "Theme", "text": "A concrete theme.", "sources": []}],
        })
    return call


class R37LanguageTests(TestCase):
    def test_each_map_and_merge_call_receives_the_frozen_language(self):
        calls = []
        groups = [{"feed_id": 37, "title": "Feed", "stories": _stories(45)}]
        with mock.patch.object(ai_summary, "call_model", side_effect=_provider(calls)):
            result = ai_summary.summarize_overview(
                groups, "24h", "r37-lang", refresh=True, full=True, language="en"
            )
        self.assertEqual(len(result["item_summaries"]), 45)
        self.assertTrue(calls)
        self.assertTrue(all(language == "en" for language, _system in calls))
        self.assertTrue(all("English" in system for _language, system in calls))

    def test_two_concurrent_jobs_do_not_share_a_language(self):
        calls = []
        groups = [{"feed_id": 37, "title": "Feed", "stories": _stories(45)}]

        def run(language):
            ai_summary.summarize_overview(
                groups, "24h", "r37-%s" % language, refresh=True,
                full=True, language=language,
            )

        # One patch shared by both threads. Patching the module attribute from
        # inside each worker is not thread-safe and can leave the mock installed
        # after the pool exits, poisoning unrelated tests.
        with mock.patch.object(ai_summary, "call_model", side_effect=_provider(calls)):
            with ThreadPoolExecutor(max_workers=2) as pool:
                list(pool.map(run, ["en", "zh-Hans"]))
        self.assertEqual({language for language, _system in calls}, {"en", "zh-Hans"})
        for language, system in calls:
            expected = "English" if language == "en" else "Simplified Chinese"
            self.assertIn(expected, system)


class R37CheckpointTests(TestCase):
    def test_running_checkpoint_keeps_valid_batches_and_separates_pending_items(self):
        hashes = ["37:000000", "37:000001"]
        rows = [{
            "hash": story_hash, "feed_id": 37, "feed_title": "Feed",
            "title": "Story " + story_hash, "selected": True,
            "content_state": ai_content.OK, "content_kind": "rss",
        } for story_hash in hashes]
        digest = SimpleNamespace(
            input_kind="feed",
            input_manifest={"story_hashes": hashes},
            options={
                "digest_mode": "full",
                "coverage_input": {
                    "rows": rows, "all_rows": rows, "raw_window_total": 2,
                    "matched": 2,
                },
            },
        )
        batches = [{
            "input_ids": [hashes[0]], "source": "network", "error": "",
            "items": {hashes[0]: {"summary": "A valid summary.", "batch_id": "37:0"}},
        }]
        fields = digest_runner._checkpoint_options(digest, [], batches)
        items = fields["options"]["items"]
        self.assertEqual(items[0]["status"], "summarized")
        self.assertEqual(items[1]["status"], "pending")
        self.assertEqual(fields["options"]["coverage"]["valid"], 1)
        self.assertEqual(fields["options"]["coverage"]["pending"], 1)
        self.assertEqual(fields["options"]["checkpoint"]["batch_count"], 1)
        self.assertEqual(fields["options"]["input_audit"]["sent_ids"], [hashes[0]])


class R37ResumeTests(TestCase):
    def test_resume_skips_checkpoint_items_and_still_synthesizes(self):
        calls = []
        stories = _stories(3)
        groups = [{"feed_id": 37, "title": "Feed", "stories": stories}]
        resumed = [{
            "hash": stories[0].story_hash, "status": "summarized",
            "summary": "Checkpoint summary for %s." % stories[0].story_hash,
        }]
        events = []
        with mock.patch.object(ai_summary, "call_model", side_effect=_provider(calls)), \
             mock.patch.object(
                 ai_summary, "stream_model",
                 side_effect=lambda *args, **kwargs: iter([_provider(calls)(*args, **kwargs)]),
             ):
            for event in ai_summary.summarize_overview_stream(
                groups, "24h", "r37-resume", refresh=True, full=True,
                language="en", resume_items=resumed,
            ):
                events.append(event)
        result = next(event["result"] for event in events if event.get("stage") == "result")
        self.assertEqual(set(result["item_summaries"]), {story.story_hash for story in stories})
        self.assertEqual(result["item_summaries"][stories[0].story_hash]["summary"],
                         "Checkpoint summary for %s." % stories[0].story_hash)
        # Only the articles without a checkpoint summary are sent for map calls.
        pending = set()
        for event in events:
            batch = event.get("batch") or {}
            if event.get("stage") == "batch" and batch.get("source") != "checkpoint":
                pending.update(batch.get("input_ids") or [])
        self.assertEqual(pending, {stories[1].story_hash, stories[2].story_hash})


class R37LanguageAuditTests(TestCase):
    def test_audit_is_conservative_for_short_and_mixed_text(self):
        self.assertEqual(ai_language.assess_output("short", "en"), "uncertain")
        self.assertEqual(
            ai_language.assess_output(
                "This is a sufficiently long English summary with concrete facts and numbers.", "en"
            ), "consistent"
        )
        self.assertEqual(
            ai_language.assess_output(
                "这是一段足够长的中文摘要，包含具体事实和数字，以及完整的句子结构。", "en"
            ), "warning"
        )
        items = [{"ai_summary": "short"}]
        counts = ai_language.audit_items(items, "en")
        self.assertEqual(counts["uncertain"], 1)
        self.assertEqual(items[0]["language_status"], "uncertain")


class R37InputTests(TestCase):
    def test_standard_excerpt_reads_head_middle_and_tail(self):
        paragraphs = ["HEAD_MARKER first paragraph with a concrete fact."]
        paragraphs += ["Middle filler paragraph %d explains the background." % index for index in range(8)]
        paragraphs += ["MIDDLE_MARKER the middle section has a key number 42."]
        paragraphs += ["More filler paragraph %d adds context." % index for index in range(8)]
        paragraphs += ["TAIL_MARKER the closing section has the final number 99."]
        body = "<p>" + "</p><p>".join(paragraphs) + "</p>"
        story = SimpleNamespace(
            story_hash="37:abc", story_title="Long story", story_content=body,
            original_text_z=zlib.compress(body.encode("utf-8")), original_text_meta={},
        )
        excerpt, kind, length, truncated = ai_summary._story_digest_text(story)
        self.assertEqual(kind, "original_full")
        self.assertTrue(truncated)
        self.assertLessEqual(len(excerpt), ai_summary.DIGEST_EXCERPT_CHARS)
        self.assertIn("HEAD_MARKER", excerpt)
        self.assertIn("MIDDLE_MARKER", excerpt)
        self.assertIn("TAIL_MARKER", excerpt)
        self.assertGreater(length, len(excerpt))

    def test_extraction_cleanup_drops_page_chrome_but_keeps_article(self):
        from apps.rss_feeds.text_importer import TextImporter

        html = (
            "<nav>Home · Trending</nav>"
            "<article><h1>Real title</h1>"
            "<p>Repository Details</p>"
            "<p>Shared by</p>"
            "<p>Use arrow keys to explore dates. Escape to dismiss.</p>"
            "<p>This paragraph is a real article paragraph about a rating system and must stay.</p>"
            "<div class='share-tools'><button>Share</button></div>"
            "</article><footer>Copyright</footer>"
        )
        cleaned = TextImporter().clean_extracted_content(html)
        self.assertIn("Real title", cleaned)
        self.assertIn("real article paragraph", cleaned)
        self.assertNotIn("Repository Details", cleaned)
        self.assertNotIn("Shared by", cleaned)
        self.assertNotIn("Use arrow keys", cleaned)
        self.assertNotIn("Copyright", cleaned)


class R37SemanticTests(TestCase):
    def test_diagnostics_distinguish_raw_valid_duplicate_unknown_and_invalid(self):
        raw = {
            "items": [
                {"id": "a", "summary": "valid"},
                {"id": "a", "summary": "duplicate"},
                {"id": "unknown", "summary": "not allowed"},
                {"id": "b", "summary": ""},
                "not-an-object",
                {"id": "c", "summary": 123},
            ]
        }
        result = ai_summary._chunk_semantic(json.dumps(raw), {"a", "b", "c", "d"})
        self.assertEqual(result["raw_items_count"], 6)
        self.assertEqual(result["returned_count"], 1)
        self.assertEqual(result["recognized_id_count"], 4)
        self.assertEqual(result["duplicate_id_count"], 1)
        self.assertEqual(result["unknown_id_count"], 1)
        self.assertEqual(result["invalid_type_count"], 1)
        self.assertEqual(result["invalid_summary_count"], 2)
        self.assertEqual(result["missing_ids"], ["b", "c", "d"])
        self.assertEqual(result["semantic_status"], "partial")

    def test_empty_array_is_distinct_from_absent_items(self):
        empty = ai_summary._chunk_semantic('{"items": []}', {"a"})
        absent = ai_summary._chunk_semantic('{"overview": "x"}', {"a"})
        self.assertEqual(empty["raw_items_count"], 0)
        self.assertEqual(empty["error_class"], "empty_items_array")
        self.assertIsNone(absent["raw_items_count"])
        self.assertEqual(absent["error_class"], "no_items_field")


@override_settings(
    AI_ENABLED=True,
    AI_ALLOW_UNBOUNDED_BUDGET=True,
    AI_CAMPAIGN_USERS=["37"],
    AI_CAMPAIGN_MAX_ATTEMPTS=1,
    AI_CAMPAIGN_MAX_TOKENS=200000,
)
class R37CampaignTests(TestCase):
    def test_denied_campaign_reservation_never_calls_the_provider(self):
        config = mock.Mock(usable=True, max_tokens=100, base_url="http://ai.invalid", model="m")
        token = ai_budget.set_campaign_user(37)
        try:
            with mock.patch.object(ai_summary, "get_config", return_value=config), \
                 mock.patch.object(ai_budget, "reserve", return_value=object()), \
                 mock.patch.object(ai_budget, "settle"), \
                 mock.patch.object(ai_budget, "campaign_reserve", return_value=None), \
                 mock.patch.object(ai_summary, "_call_model_impl") as impl:
                with self.assertRaises(ai_summary.AISummaryError) as caught:
                    ai_summary.call_model("hello")
            self.assertEqual(caught.exception.code, 429)
            impl.assert_not_called()
        finally:
            ai_budget.reset_campaign_user(token)


class R37CampaignJobTests(TestCase):
    @override_settings(
        AI_CAMPAIGN_USERS=["37"], AI_CAMPAIGN_MAX_JOBS=1,
        AI_CAMPAIGN_MAX_ATTEMPTS=5, AI_CAMPAIGN_MAX_TOKENS=1000,
    )
    def test_job_cap_counts_once_and_denies_the_second_job(self):
        client = ai_budget._client()
        client.delete(*ai_budget._campaign_keys("37"))
        self.assertTrue(ai_budget.campaign_admit_job(101, 37))
        self.assertTrue(ai_budget.campaign_admit_job(101, 37))
        self.assertFalse(ai_budget.campaign_admit_job(102, 37))
        snap = ai_budget.campaign_snapshot(37)
        self.assertEqual(snap["jobs"], 1)
        self.assertEqual(snap["limits"]["jobs"], 1)

    @override_settings(AI_CAMPAIGN_USERS=["37"])
    def test_map_workers_inherit_the_campaign_context(self):
        with mock.patch.object(
            ai_summary, "_chunk_note_inner",
            side_effect=lambda *args, **kwargs: ai_budget.campaign_user(),
        ):
            with ThreadPoolExecutor(max_workers=2) as pool:
                result = pool.submit(
                    ai_summary._chunk_note, {}, 0, 1, "", "", False,
                    campaign_user="37",
                ).result()
        self.assertEqual(result, "37")


class R37CampaignTokenTests(TestCase):
    @override_settings(
        AI_CAMPAIGN_USERS=["37"], AI_CAMPAIGN_MAX_JOBS=5,
        AI_CAMPAIGN_MAX_ATTEMPTS=1, AI_CAMPAIGN_MAX_TOKENS=100,
    )
    def test_attempt_and_token_caps_are_checked_before_spend(self):
        client = ai_budget._client()
        client.delete(*ai_budget._campaign_keys("37"))
        token = ai_budget.set_campaign_user(37)
        try:
            reservation = ai_budget.campaign_reserve(80)
            self.assertTrue(reservation)
            self.assertIsNone(ai_budget.campaign_reserve(10))
            ai_budget.campaign_settle(reservation, 80, 120)
            snap = ai_budget.campaign_snapshot(37)
            self.assertEqual(snap["attempts"], 1)
            self.assertEqual(snap["tokens"], 120)
        finally:
            ai_budget.reset_campaign_user(token)


class R37ThemeOnlyTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("r37-theme", password="x")
        self.parent = AIDigest.objects.create(
            user=self.user, window_hours=24, feed_ids=[37], input_kind="feed",
            story_count=2, status="done",
            overview="Old overview", bullets=[{"label": "Old", "text": "Old theme", "sources": []}],
            options={
                "output_language": "en", "themes_status": "ok",
                "coverage": {"themes": 1, "valid": 2},
                "items": [
                    {"hash": "h1", "title": "One", "ai_summary": "Summary one", "status": "summarized"},
                    {"hash": "h2", "title": "Two", "ai_summary": "Summary two", "status": "summarized"},
                ],
            },
        )

    def _post(self, payload):
        request = RequestFactory().post(
            "/reader/ai/digest/themes/", data=json.dumps(payload),
            content_type="application/json",
        )
        request.user = self.user
        response = digest_view.ai_digest_themes(request)
        return json.loads(response.content.decode("utf-8"))

    def test_preview_is_zero_attempts_and_uses_only_valid_items(self):
        with mock.patch.object(ai_summary, "call_model") as call:
            response = self._post({"action": "preview", "parent_id": self.parent.pk})
        call.assert_not_called()
        self.assertEqual(response["code"], 1)
        self.assertEqual(response["valid_count"], 2)
        self.assertEqual(response["calls"], 1)
        self.assertEqual(response["language"], "en")
        self.assertTrue(response["preview_token"])

    def test_theme_refresh_preserves_items_and_revision(self):
        preview = self._post({"action": "preview", "parent_id": self.parent.pk})
        with mock.patch.object(digest_view, "_ai_worker_enabled", return_value=True), \
             mock.patch("apps.reader.tasks.TaskAIDigest.delay") as delay:
            created = self._post({
                "parent_id": self.parent.pk, "preview_token": preview["preview_token"],
                "idempotency_key": "r37-theme-test",
            })
        self.assertEqual(created["code"], 1)
        child = AIDigest.objects.get(pk=created["digest_id"])
        self.assertEqual(child.parent_id, self.parent.pk)
        delay.assert_called_once_with(child.pk)
        result = {
            "overview": "New overview", "bullets": [{"label": "New", "text": "New theme", "sources": ["h1"]}],
            "themes_status": "ok", "language": "en", "input_hash": preview["input_hash"],
            "prompt_version": ai_summary.DIGEST_PROMPT_VERSION,
        }
        with mock.patch.object(ai_summary, "summarize_themes", return_value=result):
            digest_view.finish_theme_digest(child)
        self.parent.refresh_from_db()
        self.assertEqual(self.parent.overview, "New overview")
        self.assertEqual(self.parent.bullets[0]["text"], "New theme")
        self.assertEqual(self.parent.revision, 1)
        self.assertEqual(self.parent.options["items"][0]["ai_summary"], "Summary one")
        self.assertEqual(self.parent.options["themes_status"], "ok")

    def test_failed_theme_refresh_keeps_the_last_usable_themes(self):
        preview = self._post({"action": "preview", "parent_id": self.parent.pk})
        with mock.patch.object(digest_view, "_ai_worker_enabled", return_value=True), \
             mock.patch("apps.reader.tasks.TaskAIDigest.delay"):
            created = self._post({
                "parent_id": self.parent.pk, "preview_token": preview["preview_token"],
                "idempotency_key": "r37-theme-fail",
            })
        child = AIDigest.objects.get(pk=created["digest_id"])
        failed = {
            "overview": "", "bullets": [], "themes_status": "failed", "language": "en",
            "input_hash": preview["input_hash"], "prompt_version": ai_summary.DIGEST_PROMPT_VERSION,
        }
        with mock.patch.object(ai_summary, "summarize_themes", return_value=failed):
            digest_view.finish_theme_digest(child)
        self.parent.refresh_from_db()
        self.assertEqual(self.parent.overview, "Old overview")
        self.assertEqual(self.parent.bullets[0]["text"], "Old theme")
        self.assertEqual(self.parent.options["themes_status"], "failed")
        self.assertTrue(self.parent.options["themes_stale"])

    def test_summary_change_after_preview_makes_token_stale(self):
        preview = self._post({"action": "preview", "parent_id": self.parent.pk})
        options = dict(self.parent.options)
        items = [dict(row) for row in options["items"]]
        items[0]["ai_summary"] = "Summary one was repaired"
        options["items"] = items
        self.parent.options = options
        self.parent.save(update_fields=["options"])
        with mock.patch.object(digest_view, "_ai_worker_enabled", return_value=True):
            stale = self._post({
                "parent_id": self.parent.pk, "preview_token": preview["preview_token"],
                "idempotency_key": "r37-theme-stale",
            })
        self.assertEqual(stale["code"], -1)
        self.assertEqual(stale["error_code"], "preview_stale")

    def test_second_generate_with_same_token_reuses_child(self):
        preview = self._post({"action": "preview", "parent_id": self.parent.pk})
        with mock.patch.object(digest_view, "_ai_worker_enabled", return_value=True), \
             mock.patch("apps.reader.tasks.TaskAIDigest.delay") as delay:
            first = self._post({
                "parent_id": self.parent.pk, "preview_token": preview["preview_token"],
                "idempotency_key": "r37-theme-once",
            })
            second = self._post({
                "parent_id": self.parent.pk, "preview_token": preview["preview_token"],
                "idempotency_key": "r37-theme-once",
            })
        self.assertEqual(first["code"], 1)
        self.assertEqual(second["code"], 1)
        self.assertTrue(second["reused"])
        self.assertEqual(first["digest_id"], second["digest_id"])
        delay.assert_called_once()
