"""AI digests over many feeds: the feed tree, generation, caching, and history."""

import json
import re
import time
import threading
from pathlib import Path
from datetime import timedelta
from unittest.mock import MagicMock, patch

import redis
from django.conf import settings
from django.contrib.auth.models import User
from django.core.cache import cache
from django.db import connections
from django.test import Client, SimpleTestCase, TestCase, TransactionTestCase, override_settings
from django.utils import timezone

from apps.reader import ai_summary
from apps.reader.views.ai_digest import SYNC_STORY_LIMIT
from apps.reader.digest_runner import _persist_run_extras
from apps.reader.models import AIDigest, UserSubscription, UserSubscriptionFolders
from apps.rss_feeds.models import Feed, MStory

BROWSER_UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)

LOCO_MEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}


class DigestBase(TestCase):
    def setUp(self):
        cache.clear()
        self.redis = redis.Redis(connection_pool=settings.REDIS_POOL)
        self.redis.set(settings.AI_WORKER_HEARTBEAT_KEY, "idle:%s" % time.time(), ex=180)
        self.user = User.objects.create_user("digest-owner", "digest@example.com", "x")
        self.client.defaults["HTTP_USER_AGENT"] = BROWSER_UA
        self.client.force_login(self.user)

        self.feed_a = Feed.objects.create(feed_address="http://a.example.com/feed", feed_title="Alpha")
        self.feed_b = Feed.objects.create(feed_address="http://b.example.com/feed", feed_title="Beta")
        for feed in (self.feed_a, self.feed_b):
            UserSubscription.objects.create(user=self.user, feed=feed, active=True)
        UserSubscriptionFolders.objects.create(
            user=self.user,
            folders=json.dumps([{"Tech": [self.feed_a.pk]}, {"News": [{"Deep": [self.feed_b.pk]}]}]),
        )

    def tearDown(self):
        self.redis.delete(settings.AI_WORKER_HEARTBEAT_KEY)

    def story(self, feed, title, hours_ago=1, content="<p>This is a substantive article body with enough context for a useful summary.</p>"):
        return MStory.objects.create(
            story_hash="%s:%s" % (feed.pk, title.replace(" ", "-")),
            story_guid="guid-%s-%s" % (feed.pk, title.replace(" ", "-")),
            story_feed_id=feed.pk,
            story_title=title,
            story_content=content,
            story_date=timezone.now() - timedelta(hours=hours_ago),
        )

    def post(self, path, payload):
        # Generation now requires the bounded preview snapshot. Most tests predate
        # that contract, so make the same two-step request a reader makes.
        if path in ("/reader/ai/digest", "/reader/ai/digest/stream") and isinstance(payload, dict) and "preview_token" not in payload:
            preview_payload = {
                key: payload[key]
                for key in ("feed_ids", "window_hours", "options", "language")
                if key in payload
            }
            preview = json.loads(self.client.post(
                "/reader/ai/digest/preview", data=json.dumps(preview_payload),
                content_type="application/json",
            ).content)
            if preview.get("preview_token"):
                payload = dict(payload, preview_token=preview["preview_token"])
        return json.loads(self.client.post(path, data=json.dumps(payload), content_type="application/json").content)

    def preview_token(self, payload):
        preview = self.post("/reader/ai/digest/preview", payload)
        return preview.get("preview_token")


@override_settings(
    AI_ENABLED=True,
    AI_SCOPE_BACKGROUND=False,
    AI_ALLOW_UNBOUNDED_BUDGET=True,
    AI_BASE_URL="http://ai.invalid/v1",
    AI_API_KEY="k",
    AI_MODEL="test-model",
    CACHES=LOCO_MEM,
)
class FeedTreeTests(DigestBase):
    def test_tree_nests_folders_and_reports_counts(self):
        self.story(self.feed_a, "One")
        self.story(self.feed_b, "Two")
        payload = json.loads(self.client.get("/reader/ai/digest/feeds?hours=24").content)

        self.assertEqual(payload["code"], 1)
        self.assertEqual(payload["total"], 2)
        tech = [folder for folder in payload["folders"] if folder["title"] == "Tech"][0]
        self.assertEqual([feed["title"] for feed in tech["feeds"]], ["Alpha"])
        news = [folder for folder in payload["folders"] if folder["title"] == "News"][0]
        deep = news["folders"][0]
        self.assertEqual(deep["title"], "Deep")
        self.assertEqual([feed["title"] for feed in deep["feeds"]], ["Beta"])

    def test_counts_only_cover_the_window(self):
        self.story(self.feed_a, "Fresh", hours_ago=2)
        self.story(self.feed_a, "Old", hours_ago=48)
        payload = json.loads(self.client.get("/reader/ai/digest/feeds?hours=24").content)
        tech = [folder for folder in payload["folders"] if folder["title"] == "Tech"][0]
        self.assertEqual(tech["feeds"][0]["count"], 1)

    def test_top_level_feeds_are_listed(self):
        """Feeds sitting at the top of the folder JSON come back in `feeds`.

        The picker used to render only folders and `loose`, so every subscription
        that lives at the reader's top level was invisible.
        """
        top = Feed.objects.create(feed_address="http://top.example.com/feed", feed_title="Top level")
        UserSubscription.objects.create(user=self.user, feed=top, active=True)
        folders = json.loads(UserSubscriptionFolders.objects.get(user=self.user).folders)
        UserSubscriptionFolders.objects.filter(user=self.user).update(
            folders=json.dumps(folders + [top.pk])
        )

        payload = json.loads(self.client.get("/reader/ai/digest/feeds?hours=24").content)
        self.assertEqual([feed["title"] for feed in payload["feeds"]], ["Top level"])
        self.assertEqual(payload["loose"], [])
        self.assertEqual(payload["total"], 3)

    def test_feeds_missing_from_the_folder_json_are_loose(self):
        orphan = Feed.objects.create(feed_address="http://orphan.example.com/feed", feed_title="Orphan")
        UserSubscription.objects.create(user=self.user, feed=orphan, active=True)

        payload = json.loads(self.client.get("/reader/ai/digest/feeds?hours=24").content)
        self.assertEqual([feed["title"] for feed in payload["loose"]], ["Orphan"])

    def test_nested_folder_feeds_are_not_duplicated(self):
        """Deep feeds live in the tree only: loose used to repeat them."""
        payload = json.loads(self.client.get("/reader/ai/digest/feeds?hours=24").content)
        self.assertEqual(payload["loose"], [])

    def test_pick_count_matches_the_window_total(self):
        """The picker says how many stories the digest will actually read."""
        for index in range(10):
            self.story(self.feed_a, "Bulk %s" % index, hours_ago=index + 1)

        payload = json.loads(self.client.get("/reader/ai/digest/feeds?hours=24").content)
        tech = [folder for folder in payload["folders"] if folder["title"] == "Tech"][0]
        feed = tech["feeds"][0]
        # The window is the only limit, so the picker offers every story in it.
        self.assertEqual(feed["count"], 10)
        self.assertEqual(feed["total"], 10)
        self.assertEqual(payload["per_feed"], 0)
        self.assertFalse(payload["unread_only"])

    def test_a_single_feed_summarises_every_story_in_the_window(self):
        """The bug report: one feed with 23 unread stories summarised only three."""
        for index in range(23):
            self.story(self.feed_a, "Many %s" % index, hours_ago=index + 1)

        prompts = []

        def fake(prompt, system=None, config=None, style=None, **kwargs):
            prompts.append(prompt)
            return json.dumps({"overview": "Overview", "themes": [], "items": [
                {"id": h, "summary": "Own summary"} for h in re.findall(r"\[\[#([^\]]+)\]\]", prompt)
            ]})

        with patch.object(ai_summary, "call_model", side_effect=fake):
            payload = self.post("/reader/ai/digest", {
                "feed_ids": [self.feed_a.pk], "window_hours": 24,
                "options": {"unread_only": False},
            })

        self.assertEqual(sum(p.count("- Many") for p in prompts), 23)
        self.assertEqual(payload["story_count"], 23)

    def test_per_feed_query_parameter_is_honoured(self):
        for index in range(10):
            self.story(self.feed_a, "Bulk %s" % index, hours_ago=index + 1)

        payload = json.loads(self.client.get("/reader/ai/digest/feeds?hours=24&per_feed=5").content)
        tech = [folder for folder in payload["folders"] if folder["title"] == "Tech"][0]
        self.assertEqual(tech["feeds"][0]["count"], 5)

    def test_other_users_feeds_are_not_listed(self):
        stranger = User.objects.create_user("stranger", "s@example.com", "x")
        other = Feed.objects.create(feed_address="http://other.example.com/feed", feed_title="Other")
        UserSubscription.objects.create(user=stranger, feed=other, active=True)

        payload = json.loads(self.client.get("/reader/ai/digest/feeds?hours=24").content)
        titles = json.dumps(payload)
        self.assertNotIn("Other", titles)


@override_settings(
    AI_ENABLED=True,
    AI_SCOPE_BACKGROUND=False,
    AI_ALLOW_UNBOUNDED_BUDGET=True,
    AI_BASE_URL="http://ai.invalid/v1",
    AI_API_KEY="k",
    AI_MODEL="test-model",
    CACHES=LOCO_MEM,
    AI_DIGEST_COOLDOWN_SECONDS=0,
)
class GenerateTests(DigestBase):
    def test_digest_parses_bullets_and_source_lines(self):
        story_a = self.story(self.feed_a, "Rates hold")
        story_b = self.story(self.feed_b, "Chips rebound")

        answer = "• Central banks held rates\n• Chips rebounded\n• Oil slipped\nAlpha: rates unchanged\nBeta: chips up"
        with patch.object(ai_summary, "call_model", return_value=answer) as call:
            payload = self.post("/reader/ai/digest", {
                "feed_ids": [self.feed_a.pk, self.feed_b.pk],
                "window_hours": 24,
                "options": {"unread_only": False},
            })

        self.assertEqual(payload["code"], 1)
        self.assertEqual(len(payload["bullets"]), 3)
        self.assertEqual(payload["bullets"][0], {"label": "", "text": "Central banks held rates"})
        self.assertEqual(payload["fallback"], False)
        lines = {section["title"]: section["line"] for section in payload["sections"]}
        self.assertEqual(lines["Alpha"], "rates unchanged")
        self.assertEqual(lines["Beta"], "chips up")
        self.assertEqual(call.call_count, 1)
        self.assertEqual(AIDigest.objects.count(), 1)
        digest = AIDigest.objects.get()
        self.assertEqual(digest.options["sent"]["sent_count"], 2)
        self.assertEqual(
            set(digest.options["sent"]["sent_story_hashes"]),
            {story_a.story_hash, story_b.story_hash},
        )
        self.assertEqual(digest.options["prompt_version"], ai_summary.DIGEST_PROMPT_VERSION)
        self.assertEqual(digest.options["citation_audit"]["themes"], 3)
        self.assertEqual(digest.options["citation_audit"]["themes_with_sources"], 0)
        self.assertEqual(digest.options["citation_audit"]["allowed_ids"], 2)

    def test_digest_persists_a_real_claim_to_source_link(self):
        story = self.story(self.feed_a, "Rates hold")
        answer = "• Central banks held rates [[#%s]]\nAlpha: rates unchanged" % story.story_hash
        with patch.object(ai_summary, "call_model", return_value=answer):
            payload = self.post("/reader/ai/digest", {
                "feed_ids": [self.feed_a.pk], "window_hours": 24,
                "options": {"unread_only": False},
            })
        self.assertEqual(payload["code"], 1)
        self.assertEqual(payload["bullets"][0]["sources"], [story.story_hash])
        digest = AIDigest.objects.get()
        self.assertEqual(digest.options["citation_audit"]["themes_with_sources"], 1)
        self.assertEqual(digest.options["citation_audit"]["source_ids"], 1)
        self.assertEqual(digest.sections[0]["citations"][story.story_hash]["title"], "Rates hold")

    def test_background_runner_merges_sent_and_citation_audit(self):
        story = self.story(self.feed_a, "Rates hold")
        digest = AIDigest.objects.create(
            user=self.user,
            feed_ids=[self.feed_a.pk],
            window_hours=24,
            options={"output_language": "en"},
            status="done",
            bullets=[{"label": "", "text": "Rates held", "sources": [story.story_hash]}],
        )
        _persist_run_extras(digest, [{"feed_id": self.feed_a.pk, "stories": [story]}])
        digest.refresh_from_db()
        self.assertEqual(digest.options["sent"]["sent_count"], 1)
        self.assertEqual(digest.options["sent"]["sent_story_hashes"], [story.story_hash])
        self.assertEqual(digest.options["prompt_version"], ai_summary.DIGEST_PROMPT_VERSION)
        self.assertEqual(digest.options["citation_audit"]["themes_with_sources"], 1)
        self.assertEqual(digest.options["citation_audit"]["source_ids"], 1)

    def test_second_call_is_served_from_cache(self):
        self.story(self.feed_a, "Rates hold")
        story_hash = MStory.objects.get().story_hash
        answer = json.dumps({
            "overview": "Overview", "themes": [],
            "items": [{"id": story_hash, "summary": "Own summary"}],
        })
        with patch.object(ai_summary, "call_model", return_value=answer) as call:
            self.post("/reader/ai/digest", {"feed_ids": [self.feed_a.pk], "options": {"unread_only": False}})
            payload = self.post("/reader/ai/digest", {"feed_ids": [self.feed_a.pk], "options": {"unread_only": False}})

        self.assertEqual(call.call_count, 1)
        self.assertEqual(payload["code"], 1)

    def test_refresh_calls_the_model_again(self):
        self.story(self.feed_a, "Rates hold")
        with patch.object(ai_summary, "call_model", return_value="• One\nAlpha: line") as call:
            self.post("/reader/ai/digest", {"feed_ids": [self.feed_a.pk], "options": {"unread_only": False}})
            self.post("/reader/ai/digest", {
                "feed_ids": [self.feed_a.pk], "options": {"unread_only": False}, "refresh": True,
            })
        self.assertEqual(call.call_count, 2)

    def test_per_feed_cap_limits_stories(self):
        for index in range(5):
            self.story(self.feed_a, "Story %s" % index)
        with patch.object(ai_summary, "call_model", return_value="• One\nAlpha: line") as call:
            self.post("/reader/ai/digest", {
                "feed_ids": [self.feed_a.pk],
                "options": {"unread_only": False, "per_feed": 2},
            })
        prompt = call.call_args[0][0]
        self.assertEqual(prompt.count("- Story"), 2)

    def test_big_windows_are_read_in_batches(self):
        """A window too big for one prompt is mapped in batches, then merged."""
        for index in range(45):
            self.story(self.feed_a, "Bulk %s" % index, hours_ago=1)

        prompts = []

        def fake(prompt, system=None, config=None, style=None, **kwargs):
            prompts.append(prompt)
            return "• One\nAlpha: line"

        with patch.object(ai_summary, "call_model", side_effect=fake):
            payload = self.post("/reader/ai/digest", {
                "feed_ids": [self.feed_a.pk], "window_hours": 24,
            })

        self.assertEqual(payload["story_count"], 45)
        limit, _ = ai_summary._digest_batch_limits()
        batches = (45 + limit - 1) // limit
        self.assertEqual(payload["batches"], batches)
        self.assertEqual(len(prompts), batches + 1)
        joined = "\n".join(prompts)
        self.assertIn("Batch 1 of %s" % batches, joined)
        self.assertIn("Batch %s of %s" % (batches, batches), joined)

    def test_huge_windows_run_in_the_background(self):
        """Past the sync limit the request returns a job id and the page polls it."""
        for index in range(SYNC_STORY_LIMIT + 5):
            self.story(self.feed_a, "Bulk %s" % index, hours_ago=1)

        with patch("apps.reader.tasks.TaskAIDigest.delay") as delay:
            with patch.object(ai_summary, "call_model") as call:
                payload = self.post("/reader/ai/digest", {
                    "feed_ids": [self.feed_a.pk], "window_hours": 24,
                })

        self.assertEqual(payload["status"], "pending")
        self.assertEqual(payload["story_count"], SYNC_STORY_LIMIT + 5)
        self.assertEqual(delay.call_args[0][0], payload["digest_id"])
        self.assertFalse(call.called)
        self.assertEqual(AIDigest.objects.get(pk=payload["digest_id"]).status, "pending")

    def test_background_worker_finishes_the_digest(self):
        for index in range(SYNC_STORY_LIMIT + 5):
            self.story(self.feed_a, "Bulk %s" % index, hours_ago=1)

        with patch("apps.reader.tasks.TaskAIDigest.delay"):
            created = self.post("/reader/ai/digest", {"feed_ids": [self.feed_a.pk], "window_hours": 24})

        from apps.reader.digest_runner import run_digest

        with patch.object(ai_summary, "call_model", return_value="• One\nAlpha: line"):
            self.assertEqual(run_digest(created["digest_id"]), "done")

        row = AIDigest.objects.get(pk=created["digest_id"])
        self.assertEqual(row.status, "done")
        self.assertEqual(row.story_count, SYNC_STORY_LIMIT + 5)
        self.assertEqual(row.bullets, [{"label": "", "text": "One"}])

    def test_stories_outside_the_window_are_ignored(self):
        self.story(self.feed_a, "Fresh", hours_ago=2)
        self.story(self.feed_a, "Ancient", hours_ago=24 * 10)
        with patch.object(ai_summary, "call_model", return_value="• One\nAlpha: line"):
            payload = self.post("/reader/ai/digest", {
                "feed_ids": [self.feed_a.pk], "window_hours": 24, "options": {"unread_only": False},
            })
        self.assertEqual(payload["story_count"], 1)

    def test_unread_only_filters_already_read_stories(self):
        self.story(self.feed_a, "Read one")
        self.story(self.feed_a, "Unread one")

        read_hashes = {story.story_hash for story in MStory.objects.filter(story_title="Read one")}

        class FakeReader:
            def sismember(self, key, story_hash):
                return story_hash in read_hashes

        with patch("apps.reader.views.ai_digest._read_keys", return_value=(FakeReader(), "RS:1")):
            with patch.object(ai_summary, "call_model", return_value="• One\nAlpha: line"):
                payload = self.post("/reader/ai/digest", {
                    "feed_ids": [self.feed_a.pk], "options": {"unread_only": True},
                })
        self.assertEqual(payload["story_count"], 1)

    def test_history_keeps_the_overview_bullets(self):
        """Reopening a digest must show the same bullets, not an empty list."""
        self.story(self.feed_a, "Rates hold")
        answer = "• One\n• Two\n• Three\nAlpha: line"
        with patch.object(ai_summary, "call_model", return_value=answer):
            created = self.post("/reader/ai/digest", {
                "feed_ids": [self.feed_a.pk], "options": {"unread_only": False},
            })

        detail = json.loads(self.client.get("/reader/ai/digest/%s" % created["digest_id"]).content)
        self.assertEqual(
            [bullet["text"] for bullet in detail["digest"]["bullets"]],
            ["One", "Two", "Three"],
        )

    def test_bullets_carry_a_topic_label(self):
        """A bullet shaped '政策：…' keeps its label, so the page can show a chip."""
        self.story(self.feed_a, "Rates hold")
        answer = "• 政策：英国把未成年人社媒禁令定在[[2027年5月26日]]\n• 硬件：华为Mate X8起售价[[12999元]]\nAlpha: line"
        with patch.object(ai_summary, "call_model", return_value=answer):
            payload = self.post("/reader/ai/digest", {
                "feed_ids": [self.feed_a.pk], "options": {"unread_only": False},
            })

        self.assertEqual(payload["bullets"][0]["label"], "政策")
        self.assertEqual(payload["bullets"][1]["label"], "硬件")
        self.assertTrue(payload["bullets"][1]["text"].startswith("华为"))

    def test_full_digest_keeps_every_theme_past_eight(self):
        """R30: the summary covers the material and older eight-line cap is gone."""
        self.story(self.feed_a, "Rates hold")
        answer = "\n".join("• Theme %s: fact %s" % (i, i) for i in range(12)) + "\nAlpha: line"
        with patch.object(ai_summary, "call_model", return_value=answer):
            payload = self.post("/reader/ai/digest", {
                "feed_ids": [self.feed_a.pk], "options": {"unread_only": False},
            })
        self.assertEqual(len(payload["bullets"]), 12)

    def test_sections_list_the_stories_they_read(self):
        """The page shows every title behind a count, so 46 stories are not three lines."""
        for index in range(4):
            self.story(self.feed_a, "Item %s" % index, hours_ago=index + 1)
        with patch.object(ai_summary, "call_model", return_value="• One\nAlpha: line"):
            payload = self.post("/reader/ai/digest", {
                "feed_ids": [self.feed_a.pk], "options": {"unread_only": False},
            })
        section = payload["sections"][0]
        self.assertEqual(len(section["stories"]), 4)
        self.assertTrue(all(story["title"].startswith("Item ") for story in section["stories"]))

    def test_story_count_matches_the_prompt(self):
        """story_count is what the model saw, not everything the feeds published."""
        for index in range(10):
            self.story(self.feed_a, "Bulk %s" % index, hours_ago=index + 1)

        prompts = []

        def fake(prompt, system=None, config=None, style=None, **kwargs):
            prompts.append(prompt)
            return json.dumps({"overview": "Overview", "themes": [], "items": [
                {"id": h, "summary": "Own summary"} for h in re.findall(r"\[\[#([^\]]+)\]\]", prompt)
            ]})

        with patch.object(ai_summary, "call_model", side_effect=fake):
            payload = self.post("/reader/ai/digest", {
                "feed_ids": [self.feed_a.pk], "window_hours": 24,
                "options": {"unread_only": False},
            })

        self.assertEqual(sum(p.count("- Bulk") for p in prompts), 10)
        self.assertEqual(payload["story_count"], 10)

    def test_foreign_or_unknown_feeds_are_dropped(self):
        stranger = User.objects.create_user("stranger2", "s2@example.com", "x")
        other = Feed.objects.create(feed_address="http://other2.example.com/feed", feed_title="Other")
        UserSubscription.objects.create(user=stranger, feed=other, active=True)
        self.story(self.feed_a, "Rates hold")

        with patch.object(ai_summary, "call_model", return_value="• One\nAlpha: line"):
            payload = self.post("/reader/ai/digest", {
                "feed_ids": [self.feed_a.pk, other.pk, 999999], "options": {"unread_only": False},
            })
        self.assertEqual(payload["code"], 1)
        self.assertEqual([section["feed_id"] for section in payload["sections"]], [self.feed_a.pk])

    def test_empty_selection_is_rejected(self):
        payload = self.post("/reader/ai/digest", {"feed_ids": []})
        self.assertEqual(payload["code"], -1)

    def test_too_many_feeds_is_rejected(self):
        payload = self.post("/reader/ai/digest", {"feed_ids": list(range(1, 60))})
        self.assertEqual(payload["code"], -1)

    def test_empty_window_reports_no_stories(self):
        payload = self.post("/reader/ai/digest", {
            "feed_ids": [self.feed_a.pk], "options": {"unread_only": False},
        })
        self.assertEqual(payload["code"], -1)
        self.assertEqual(payload["state"], "no_new")
        self.assertTrue(payload["message"])

    def test_preview_reports_content_without_calling_the_provider(self):
        self.story(self.feed_a, "Rates hold")
        with patch.object(ai_summary, "call_model") as call:
            payload = self.post("/reader/ai/digest/preview", {
                "feed_ids": [self.feed_a.pk], "window_hours": 24,
                "options": {"unread_only": False, "source_languages": ["en"]},
            })
        self.assertEqual(payload["code"], 1)
        self.assertEqual(payload["total"], 1)
        self.assertEqual(payload["state"], "one_valid_story")
        self.assertEqual(payload["content"]["picked"], 1)
        self.assertEqual(payload["content"]["readable"], 1)
        self.assertEqual(payload["content"]["sent"], 1)
        self.assertEqual(payload["content"]["selected_feeds"], 1)
        self.assertEqual(payload["content"]["window_matched"], 1)
        self.assertEqual(payload["content"]["scanned"], 1)
        call.assert_not_called()

    def test_fast_preview_selects_a_bounded_source_balanced_core(self):
        for index in range(18):
            self.story(self.feed_a, "Alpha story %s" % index, hours_ago=index + 1)
            self.story(self.feed_b, "Beta story %s" % index, hours_ago=index + 1)
        with patch.object(ai_summary, "call_model") as call:
            fast = self.post("/reader/ai/digest/preview", {
                "feed_ids": [self.feed_a.pk, self.feed_b.pk], "window_hours": 48,
                "options": {"unread_only": False, "depth": "fast"},
            })
            standard = self.post("/reader/ai/digest/preview", {
                "feed_ids": [self.feed_a.pk, self.feed_b.pk], "window_hours": 48,
                "options": {"unread_only": False, "depth": "standard"},
            })
        self.assertEqual(fast["code"], 1)
        self.assertEqual(fast["content"]["readable"], 36)
        self.assertLessEqual(fast["content"]["sent"], 24)
        self.assertEqual(fast["content"]["sent"], fast["fast_limit"]["selected_stories"])
        self.assertEqual(fast["fast_limit"]["candidate_stories"], 36)
        self.assertEqual(fast["fast_limit"]["mode"], "fast")
        self.assertEqual(fast["total"], fast["content"]["sent"])
        self.assertEqual(standard["content"]["sent"], 36)
        self.assertIsNone(standard.get("fast_limit"))
        call.assert_not_called()

    @override_settings(AI_MAX_TOKENS=512)
    def test_preview_warns_when_the_output_limit_is_low(self):
        self.story(self.feed_a, "A detailed report with enough text", content="<p>Substantive body for the detailed preview test.</p>")
        preview = self.post("/reader/ai/digest/preview", {
            "feed_ids": [self.feed_a.pk], "window_hours": 24,
            "options": {"unread_only": False, "depth": "detailed"},
        })
        self.assertEqual(preview["code"], 1)
        self.assertEqual(preview["output_limit"], 512)
        self.assertIn("Detailed analysis", preview["budget_hint"])

    def test_preview_reports_title_only_without_calling_the_provider(self):
        self.story(self.feed_a, "A copied headline that is long enough to pass a naive length check",
                   content="A copied headline that is long enough to pass a naive length check")
        with patch.object(ai_summary, "call_model") as call:
            payload = self.post("/reader/ai/digest/preview", {
                "feed_ids": [self.feed_a.pk], "window_hours": 24,
                "options": {"unread_only": False},
            })
        self.assertEqual(payload["code"], 1)
        self.assertEqual(payload["state"], "title_only")
        self.assertEqual(payload["total"], 0)
        self.assertEqual(payload["no_content_count"], 1)
        self.assertTrue(payload["preview_token"])
        call.assert_not_called()

    def test_preview_token_is_required_and_snapshots_do_not_call_the_provider(self):
        self.story(self.feed_a, "Rates hold")
        with patch.object(ai_summary, "call_model") as call:
            missing = json.loads(self.client.post(
                "/reader/ai/digest",
                data=json.dumps({
                    "feed_ids": [self.feed_a.pk], "window_hours": 24,
                    "options": {"unread_only": False},
                }),
                content_type="application/json",
            ).content)
            preview = self.post("/reader/ai/digest/preview", {
                "feed_ids": [self.feed_a.pk], "window_hours": 24,
                "options": {"unread_only": False},
            })
            self.assertTrue(preview["preview_token"])
            self.assertEqual(preview["preview_version"], 1)
            self.assertIn("preview_expires_at", preview)
            self.assertTrue(preview["preview_cutoff"])
        self.assertEqual(missing["error_code"], "preview_required")
        call.assert_not_called()

    def test_changed_stories_invalidate_a_preview_snapshot(self):
        self.story(self.feed_a, "Rates hold")
        preview = self.post("/reader/ai/digest/preview", {
            "feed_ids": [self.feed_a.pk], "window_hours": 24,
            "options": {"unread_only": False},
        })
        self.story(self.feed_a, "A new story arrived")
        with patch.object(ai_summary, "call_model") as call:
            payload = self.post("/reader/ai/digest", {
                "feed_ids": [self.feed_a.pk], "window_hours": 24,
                "options": {"unread_only": False},
                "preview_token": preview["preview_token"],
            })
        self.assertEqual(payload["error_code"], "preview_changed")
        self.assertTrue(payload["preview_changed"])
        self.assertGreaterEqual(payload["delta"]["added_picked"], 1)
        self.assertEqual(AIDigest.objects.count(), 0)
        call.assert_not_called()

    def test_title_only_selection_never_calls_the_provider(self):
        title = "A copied headline that is long enough to pass a naive length check"
        self.story(self.feed_a, title, content=title)
        with patch.object(ai_summary, "call_model") as call:
            payload = self.post("/reader/ai/digest", {
                "feed_ids": [self.feed_a.pk], "window_hours": 24,
                "options": {"unread_only": False},
            })
        self.assertEqual(payload["code"], 1)
        self.assertEqual(payload["status"], "done")
        self.assertEqual(payload["coverage"]["matched"], 1)
        self.assertEqual(payload["coverage"]["content_missing"], 1, payload)
        self.assertEqual(payload["coverage"]["valid"], 0)
        self.assertEqual(len(payload["items"]), 1)
        self.assertEqual(payload["items"][0]["status"], "content_missing")
        self.assertEqual(AIDigest.objects.count(), 1)
        call.assert_not_called()

    def test_unparseable_answer_falls_back_to_raw_text(self):
        self.story(self.feed_a, "Rates hold")
        with patch.object(ai_summary, "call_model", return_value="A paragraph with no structure at all."):
            payload = self.post("/reader/ai/digest", {
                "feed_ids": [self.feed_a.pk], "options": {"unread_only": False},
            })
        self.assertEqual(payload["fallback"], True)
        self.assertEqual(payload["overview"], "A paragraph with no structure at all.")

    @override_settings(AI_DIGEST_COOLDOWN_SECONDS=20)
    def test_cooldown_blocks_a_second_run(self):
        self.story(self.feed_a, "Rates hold")
        with patch.object(ai_summary, "call_model", return_value="• One\nAlpha: line"):
            first = self.post("/reader/ai/digest", {"feed_ids": [self.feed_a.pk], "options": {"unread_only": False}})
            second = self.post("/reader/ai/digest", {
                "feed_ids": [self.feed_a.pk], "options": {"unread_only": False}, "refresh": True,
            })
        self.assertEqual(first["code"], 1)
        self.assertEqual(second["code"], -1)
        self.assertIn("retry_after", second)


@override_settings(
    AI_ENABLED=True,
    AI_SCOPE_BACKGROUND=False,
    AI_ALLOW_UNBOUNDED_BUDGET=True,
    AI_BASE_URL="http://ai.invalid/v1",
    AI_API_KEY="k",
    AI_MODEL="test-model",
    CACHES=LOCO_MEM,
)
class SourceAndHistoryTests(DigestBase):
    def make_digest(self):
        self.story(self.feed_a, "Rates hold")
        with patch.object(ai_summary, "call_model", return_value="• One\nAlpha: line"):
            payload = self.post("/reader/ai/digest", {
                "feed_ids": [self.feed_a.pk], "options": {"unread_only": False},
            })
        return payload["digest_id"]

    def test_source_detail_is_generated_once(self):
        digest_id = self.make_digest()
        with patch.object(ai_summary, "call_model", return_value="Three sentences about rates.") as call:
            first = self.post("/reader/ai/digest/source", {"digest_id": digest_id, "feed_id": self.feed_a.pk})
            second = self.post("/reader/ai/digest/source", {"digest_id": digest_id, "feed_id": self.feed_a.pk})
        self.assertEqual(first["code"], 1)
        self.assertEqual(second["text"], "Three sentences about rates.")
        self.assertEqual(call.call_count, 1)

    def test_source_outside_the_digest_is_rejected(self):
        digest_id = self.make_digest()
        payload = self.post("/reader/ai/digest/source", {"digest_id": digest_id, "feed_id": self.feed_b.pk})
        self.assertEqual(payload["code"], -1)

    def test_source_stream_is_owner_scoped_and_checks_the_feed(self):
        digest_id = self.make_digest()
        outside = self.client.post(
            "/reader/ai/digest/source/stream",
            data=json.dumps({"digest_id": digest_id, "feed_id": self.feed_b.pk}),
            content_type="application/json",
        )
        self.assertIn("not part of this digest", sse_events(outside)[0]["message"])

        stranger = User.objects.create_user("source-stranger", "ss@example.com", "x")
        self.client.force_login(stranger)
        denied = self.client.post(
            "/reader/ai/digest/source/stream",
            data=json.dumps({"digest_id": digest_id, "feed_id": self.feed_a.pk}),
            content_type="application/json",
        )
        self.assertIn("not available", sse_events(denied)[0]["message"])

    def test_source_stream_handles_a_digest_without_stored_window_dates(self):
        digest_id = self.make_digest()
        AIDigest.objects.filter(pk=digest_id).update(since=None, until=None)

        def fake(prompt, system=None, config=None, style="brief", **kwargs):
            yield "Source with missing dates."

        with patch.object(ai_summary, "stream_model", fake):
            events = sse_events(self.client.post(
                "/reader/ai/digest/source/stream",
                data=json.dumps({"digest_id": digest_id, "feed_id": self.feed_a.pk}),
                content_type="application/json",
            ))
        self.assertEqual(events[-1]["stage"], "result")
        self.assertEqual(events[-1]["text"], "Source with missing dates.")

    def test_source_stream_reuses_the_cache_without_a_second_provider_call(self):
        digest_id = self.make_digest()
        def fake(prompt, system=None, config=None, style="brief", **kwargs):
            yield "Cached source detail."
        model = MagicMock(side_effect=fake)
        with patch.object(ai_summary, "stream_model", model):
            first = sse_events(self.client.post(
                "/reader/ai/digest/source/stream",
                data=json.dumps({"digest_id": digest_id, "feed_id": self.feed_a.pk}),
                content_type="application/json",
            ))
            second = sse_events(self.client.post(
                "/reader/ai/digest/source/stream",
                data=json.dumps({"digest_id": digest_id, "feed_id": self.feed_a.pk}),
                content_type="application/json",
            ))
        self.assertEqual(first[-1]["text"], "Cached source detail.")
        self.assertEqual(second[-1]["text"], "Cached source detail.")
        self.assertEqual(model.call_count, 1)

    def test_history_lists_only_own_digests(self):
        self.make_digest()
        stranger = User.objects.create_user("stranger3", "s3@example.com", "x")
        AIDigest.objects.create(user=stranger, window_hours=24, feed_ids=[1], story_count=1)

        payload = json.loads(self.client.get("/reader/ai/digest/history").content)
        self.assertEqual(payload["code"], 1)
        self.assertEqual(len(payload["digests"]), 1)
        self.assertRegex(payload["digests"][0]["created_at_local"], r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$")

    def test_retry_refuses_to_clobber_a_live_lease(self):
        digest = AIDigest.objects.create(
            user=self.user,
            window_hours=24,
            feed_ids=[self.feed_a.pk],
            story_count=1,
            status="running",
            lease_owner="live-worker",
            lease_expires_at=timezone.now() + timedelta(minutes=5),
        )
        payload = self.post("/reader/ai/digest/%s/retry" % digest.pk, {})
        self.assertEqual(payload["code"], -1)
        digest.refresh_from_db()
        self.assertEqual(digest.status, "running")
        self.assertEqual(digest.lease_owner, "live-worker")

    def test_cancel_pending_is_conditional_and_owner_scoped(self):
        digest = AIDigest.objects.create(
            user=self.user,
            window_hours=24,
            feed_ids=[self.feed_a.pk],
            story_count=1,
            status="pending",
        )
        payload = self.post("/reader/ai/digest/%s/cancel" % digest.pk, {})
        self.assertEqual(payload["code"], 1)
        digest.refresh_from_db()
        self.assertEqual(digest.status, "cancelled")
        self.assertTrue(digest.cancel_requested)
        stranger = User.objects.create_user("stranger5", "s5@example.com", "x")
        self.client.force_login(stranger)
        payload = self.post("/reader/ai/digest/%s/cancel" % digest.pk, {})
        self.assertEqual(payload["code"], -1)

    def test_detail_and_delete_are_owner_only(self):
        digest_id = self.make_digest()
        detail = json.loads(self.client.get("/reader/ai/digest/%s/" % digest_id).content)
        self.assertEqual(detail["code"], 1)
        self.assertEqual(detail["digest"]["story_count"], 1)

        stranger = User.objects.create_user("stranger4", "s4@example.com", "x")
        self.client.force_login(stranger)
        self.assertEqual(json.loads(self.client.get("/reader/ai/digest/%s/" % digest_id).content)["code"], -1)

        self.client.force_login(self.user)
        deleted = json.loads(self.client.delete("/reader/ai/digest/%s/" % digest_id).content)
        self.assertEqual(deleted["code"], 1)
        self.assertFalse(AIDigest.objects.filter(pk=digest_id).exists())


@override_settings(AI_ENABLED=False, CACHES=LOCO_MEM)
class UnconfiguredTests(DigestBase):
    def test_generation_reports_missing_configuration(self):
        payload = self.post("/reader/ai/digest", {"feed_ids": [self.feed_a.pk]})
        self.assertEqual(payload["code"], -1)
        self.assertIn("not configured", payload["message"])

    def test_feed_tree_still_works(self):
        payload = json.loads(self.client.get("/reader/ai/digest/feeds").content)
        self.assertEqual(payload["code"], 1)

    def test_json_brief_endpoint_is_not_the_html_brief_page(self):
        response = self.client.post(
            "/reader/ai/brief", data=json.dumps({"scope": "river:"}),
            content_type="application/json",
        )
        payload = json.loads(response.content)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(payload["code"], -1)
        self.assertIn("not configured", payload["message"])


def sse_events(response):
    body = b"".join(response.streaming_content).decode("utf-8")
    events = []
    for block in body.split("\n\n"):
        for line in block.split("\n"):
            if line.startswith("data: "):
                events.append(json.loads(line[len("data: "):]))
    return events


@override_settings(
    AI_ENABLED=True,
    AI_SCOPE_BACKGROUND=False,
    AI_ALLOW_UNBOUNDED_BUDGET=True,
    AI_BASE_URL="http://ai.invalid/v1",
    AI_API_KEY="k",
    AI_MODEL="test-model",
    CACHES=LOCO_MEM,
)
class StreamTests(DigestBase):
    def stream_model(self, pieces):
        def fake(prompt, system=None, config=None, style="brief", **kwargs):
            for piece in pieces:
                yield piece
        return fake

    def test_digest_streams_deltas_then_persists(self):
        self.story(self.feed_a, "Rates hold")
        pieces = ["• 政策：利率保持不变\n", "Alpha: 一句话来源摘要"]
        payload = {"feed_ids": [self.feed_a.pk], "options": {"unread_only": False}}
        token = self.preview_token(payload)
        with patch.object(ai_summary, "stream_model", self.stream_model(pieces)):
            response = self.client.post(
                "/reader/ai/digest/stream",
                data=json.dumps(dict(payload, preview_token=token)),
                content_type="application/json",
            )
            self.assertEqual(response["Content-Encoding"], "identity")
            self.assertEqual(response["X-Accel-Buffering"], "no")
            events = sse_events(response)

        stages = [event.get("type") or event.get("stage") for event in events]
        self.assertEqual(stages[0], "accepted")
        self.assertIn("content_delta", stages)
        self.assertEqual(stages[-1], "completed")

        streamed = "".join(event.get("text", "") for event in events if (event.get("type") or event.get("stage")) in ("content_delta", "delta"))
        self.assertIn("政策", streamed)

        digest = events[-1]["digest"]
        self.assertEqual(digest["status"], "done")
        self.assertEqual(digest["bullets"][0]["label"], "政策")
        self.assertEqual(digest["bullets"][0]["text"], "利率保持不变")
        stored = AIDigest.objects.get(pk=digest["id"])
        self.assertEqual(stored.story_count, 1)
        self.assertIn("sent", stored.options)
        self.assertEqual(stored.options["prompt_version"], ai_summary.DIGEST_PROMPT_VERSION)
        self.assertIn("citation_audit", stored.options)

    def test_digest_stream_reports_a_model_failure(self):
        self.story(self.feed_a, "Rates hold")

        def boom(prompt, system=None, config=None, style="brief", **kwargs):
            raise ai_summary.AISummaryError(-1, "the model said no")
            yield  # pragma: no cover

        payload = {"feed_ids": [self.feed_a.pk], "options": {"unread_only": False}}
        token = self.preview_token(payload)
        with patch.object(ai_summary, "stream_model", boom):
            response = self.client.post(
                "/reader/ai/digest/stream",
                data=json.dumps(dict(payload, preview_token=token)),
                content_type="application/json",
            )
            events = sse_events(response)

        self.assertEqual(events[-1]["type"], "failed")
        self.assertIn("model said no", events[-1]["message"])
        self.assertTrue(AIDigest.objects.filter(status="error").exists())

    def test_reconnect_replays_without_calling_the_provider_again(self):
        self.story(self.feed_a, "Rates hold")
        pieces = ["• 政策：利率保持不变\n", "Alpha: 一句话来源摘要"]
        payload = {"feed_ids": [self.feed_a.pk], "options": {"unread_only": False}}
        token = self.preview_token(payload)
        model = MagicMock(side_effect=self.stream_model(pieces))
        with patch.object(ai_summary, "stream_model", model):
            response = self.client.post(
                "/reader/ai/digest/stream",
                data=json.dumps(dict(payload, preview_token=token, client_job_id="job-abc")),
                content_type="application/json",
            )
            events = sse_events(response)
            digest_id = events[-1]["digest"]["id"]
            self.assertEqual(model.call_count, 1)

            replay = self.client.get(
                "/reader/ai/digest/%s/events?after=0" % digest_id,
                HTTP_ACCEPT="text/event-stream",
            )
            replayed = sse_events(replay)
            self.assertEqual(replayed[-1]["type"], "completed")
            self.assertEqual(
                [e.get("seq") for e in replayed], [e.get("seq") for e in events]
            )
            self.assertEqual(model.call_count, 1)

            duplicate = self.client.post(
                "/reader/ai/digest/stream",
                data=json.dumps(dict(payload, preview_token=token, client_job_id="job-abc")),
                content_type="application/json",
            )
            again = sse_events(duplicate)
            self.assertEqual(again[-1]["digest"]["id"], digest_id)
            self.assertEqual(model.call_count, 1)

    def test_events_endpoint_is_owner_scoped(self):
        self.story(self.feed_a, "Rates hold")
        payload = {"feed_ids": [self.feed_a.pk], "options": {"unread_only": False}}
        token = self.preview_token(payload)
        with patch.object(ai_summary, "stream_model", self.stream_model(["• 政策：利率保持不变\n"])):
            response = self.client.post(
                "/reader/ai/digest/stream",
                data=json.dumps(dict(payload, preview_token=token)),
                content_type="application/json",
            )
            digest_id = sse_events(response)[-1]["digest"]["id"]

        other = User.objects.create_user("other-owner", "other@example.com", "x")
        self.client.force_login(other)
        denied = self.client.get(
            "/reader/ai/digest/%s/events" % digest_id, HTTP_ACCEPT="text/event-stream"
        )
        denied_events = sse_events(denied)
        self.assertEqual(denied_events[0]["type"], "failed")
        self.assertIn("not available", denied_events[0]["message"])

    def test_source_streams_and_returns_the_final_text(self):
        self.story(self.feed_a, "Rates hold")
        with patch.object(ai_summary, "call_model", return_value="• One\nAlpha: line"):
            digest_id = self.post("/reader/ai/digest", {
                "feed_ids": [self.feed_a.pk], "options": {"unread_only": False},
            })["digest_id"]
        pieces = ["监管是这半个月", "最硬的一条线。"]
        with patch.object(ai_summary, "stream_model", self.stream_model(pieces)):
            response = self.client.post(
                "/reader/ai/digest/source/stream",
                data=json.dumps({"digest_id": digest_id, "feed_id": self.feed_a.pk}),
                content_type="application/json",
            )
            events = sse_events(response)

        self.assertEqual(events[0]["stage"], "start")
        self.assertEqual(events[0]["count"], 1)
        self.assertEqual([event["stage"] for event in events][-1], "result")
        self.assertEqual(events[-1]["text"], "监管是这半个月最硬的一条线。")


class PartialDigestTests(SimpleTestCase):
    def test_length_finish_reason_marks_the_result_partial(self):
        complete = ai_summary._digest_payload("• One\nAlpha: line", [], 1, "stop")
        partial = ai_summary._digest_payload("• One\nAlpha: line", [], 1, "length")
        self.assertFalse(complete["partial"])
        self.assertEqual(complete["finish_reason"], "stop")
        self.assertTrue(partial["partial"])
        self.assertEqual(partial["finish_reason"], "length")


class HistoryStatusJsTests(SimpleTestCase):
    def test_cancelled_history_is_rendered_as_cancelled_not_completed(self):
        js = (Path(settings.BASE_DIR) / "media/js/newsblur/reader/reader_ai_digest.js").read_text()
        self.assertIn("status_info: function", js)
        self.assertIn("if (info.cancelled)", js)
        self.assertIn("Generation cancelled. No summary was saved.", js)
        self.assertIn("NB-digest-state-' + (info.status || 'unknown')", js)


@override_settings(
    AI_ENABLED=True,
    AI_SCOPE_BACKGROUND=False,
    AI_ALLOW_UNBOUNDED_BUDGET=True,
    AI_BASE_URL="http://ai.invalid/v1",
    AI_API_KEY="k",
    AI_MODEL="test-model",
    CACHES=LOCO_MEM,
)
class R28TerminalAndIdempotencyTests(DigestBase):
    def test_partial_provider_failure_is_persisted_and_returned_in_history(self):
        self.story(self.feed_a, "Rates hold")
        payload = {"feed_ids": [self.feed_a.pk], "options": {"unread_only": False}}
        token = self.preview_token(payload)
        story_hash = MStory.objects.get(story_feed_id=self.feed_a.pk).story_hash

        def cut_off(prompt, system=None, config=None, style="brief", **kwargs):
            yield "• 政策：[[日本央行]] 维持 [[#%s]] 利率\n" % story_hash
            raise ai_summary.AISummaryError(-1, "the provider stopped")

        with patch.object(ai_summary, "stream_model", cut_off):
            response = self.client.post(
                "/reader/ai/digest/stream",
                data=json.dumps(dict(payload, preview_token=token)),
                content_type="application/json",
            )
            events = sse_events(response)

        self.assertEqual(events[-1]["type"], "failed")
        self.assertIn("provider stopped", events[-1]["message"])
        digest_payload = events[-1]["digest"]
        self.assertEqual(digest_payload["status"], "error")
        self.assertIn("日本央行", digest_payload["overview"])
        self.assertNotIn("[[#", digest_payload["overview"])
        self.assertTrue(digest_payload["options"]["partial"])
        self.assertTrue(digest_payload["options"]["fallback"])
        digest_id = digest_payload["id"]
        stored = AIDigest.objects.get(pk=digest_id)
        self.assertEqual(stored.status, "error")
        self.assertTrue(stored.options["partial"])
        self.assertIn("日本央行", stored.overview)

        history = json.loads(self.client.get("/reader/ai/digest/history").content)
        row = [item for item in history["digests"] if item["id"] == digest_id][0]
        self.assertEqual(row["status"], "error")
        self.assertTrue(row["partial"])
        detail = json.loads(self.client.get("/reader/ai/digest/%s" % digest_id).content)
        self.assertEqual(detail["digest"]["status"], "error")
        self.assertIn("日本央行", detail["digest"]["overview"])

    def test_overview_only_stream_keeps_valid_citations_for_ui_and_export(self):
        self.story(self.feed_a, "Rates hold")
        story_hash = MStory.objects.get(story_feed_id=self.feed_a.pk).story_hash
        payload = {"feed_ids": [self.feed_a.pk], "options": {"unread_only": False}}
        token = self.preview_token(payload)

        def overview_only(prompt, system=None, config=None, style="brief", **kwargs):
            yield "央行[[日本央行]]维持[[#%s]]利率\n" % story_hash

        with patch.object(ai_summary, "stream_model", overview_only):
            response = self.client.post(
                "/reader/ai/digest/stream",
                data=json.dumps(dict(payload, preview_token=token)),
                content_type="application/json",
            )
            events = sse_events(response)

        digest_payload = events[-1]["digest"]
        self.assertEqual(digest_payload["status"], "done")
        self.assertEqual(digest_payload["bullets"], [])
        self.assertIn("[[日本央行]]", digest_payload["overview"])
        self.assertIn("[[#%s]]" % story_hash, digest_payload["overview"])
        stored = AIDigest.objects.get(pk=digest_payload["id"])
        self.assertIn("[[#%s]]" % story_hash, stored.overview)

    def test_late_provider_failure_does_not_overwrite_requested_cancel(self):
        self.story(self.feed_a, "Rates hold")
        payload = {"feed_ids": [self.feed_a.pk], "options": {"unread_only": False}}
        token = self.preview_token(payload)

        def cut_off_after_cancel(prompt, system=None, config=None, style="brief", **kwargs):
            yield "• 政策：[[日本央行]] 先写出的一段"
            AIDigest.objects.filter(user=self.user).update(cancel_requested=True)
            raise ai_summary.AISummaryError(-1, "provider failed after cancel")

        with patch.object(ai_summary, "stream_model", cut_off_after_cancel):
            response = self.client.post(
                "/reader/ai/digest/stream",
                data=json.dumps(dict(payload, preview_token=token)),
                content_type="application/json",
            )
            events = sse_events(response)

        self.assertEqual(events[-1]["type"], "canceled")
        self.assertEqual(events[-1]["status"], "cancelled")
        digest_payload = events[-1]["digest"]
        self.assertEqual(digest_payload["status"], "cancelled")
        self.assertIn("日本央行", digest_payload["overview"])
        self.assertIn("先写出的一段", digest_payload["overview"])
        stored = AIDigest.objects.get(pk=digest_payload["id"])
        self.assertEqual(stored.status, "cancelled")
        self.assertEqual(stored.error, "cancelled by the reader")
        self.assertTrue(stored.options["partial"])


@override_settings(CACHES=LOCO_MEM)
class R28StreamReplayTests(DigestBase):
    def test_running_snapshot_uses_streamed_text_even_when_events_are_trimmed(self):
        digest = AIDigest.objects.create(
            user=self.user, window_hours=24, feed_ids=[self.feed_a.pk],
            status="running", options={},
        )
        from apps.reader import digest_stream
        digest_stream.clear(digest.pk)
        digest_stream.publish(digest.pk, {"type": "content_delta", "text": "第一段"})
        digest_stream.publish(digest.pk, {"type": "delta", "text": "第二段"})
        self.assertEqual(digest_stream.snapshot(digest)["overview"], "第一段第二段")
        # Drop the head of the event list as a long job would; the full text key
        # must still let a zero-cursor reconnect rebuild the document.
        self.redis.ltrim(digest_stream._list_key(digest.pk), -1, -1)
        self.assertEqual(digest_stream.snapshot(digest)["overview"], "第一段第二段")
        digest_stream.clear(digest.pk)

    def test_zero_cursor_after_trimmed_log_resets_instead_of_skipping_prefix(self):
        digest = AIDigest.objects.create(
            user=self.user, window_hours=24, feed_ids=[self.feed_a.pk],
            status="done", overview="最终正文", options={},
        )
        from apps.reader import digest_stream
        digest_stream.clear(digest.pk)
        for text in ("一", "二", "三"):
            digest_stream.publish(digest.pk, {"type": "content_delta", "text": text})
        self.redis.ltrim(digest_stream._list_key(digest.pk), -1, -1)
        response = self.client.get("/reader/ai/digest/%s/events?after=0" % digest.pk)
        events = sse_events(response)
        self.assertEqual(events[0]["type"], "snapshot")
        self.assertTrue(events[0].get("reset"))
        self.assertEqual(events[0]["digest"]["overview"], "最终正文")
        self.assertIn("completed", [event.get("type") for event in events])
        digest_stream.clear(digest.pk)


@override_settings(CACHES=LOCO_MEM)
class R28SourceLockTests(SimpleTestCase):
    def test_concurrent_source_requests_pay_for_one_provider_call(self):
        started = threading.Event()
        release = threading.Event()
        calls = []

        def slow_model(prompt, system=None, config=None, style="brief", **kwargs):
            calls.append(prompt)
            started.set()
            release.wait(5)
            yield "one source detail"

        stories = [{
            "story_hash": "1:one", "story_title": "One", "story_content": "Body",
            "feed_title": "Alpha", "story_date": "2026-01-01T00:00:00+00:00",
        }]
        results = []

        def consume():
            events = list(ai_summary.summarize_source_stream(
                "Alpha", stories, "24h", "r28-lock-%s" % time.time_ns()
            ))
            results.append(events[-1])

        with patch.object(ai_summary, "plan_chunks", lambda groups: [{
            "feed_id": stories[0].get("feed_id", 1), "title": "Alpha",
            "stories": stories, "chunks": [stories],
        }]), patch.object(ai_summary, "build_digest_prompt", return_value="prompt"), \
                patch.object(ai_summary, "stream_model", slow_model):
            # Both threads must use the same cache key, so wrap the unique key once.
            key = "r28-lock-%s" % time.time_ns()
            original = ai_summary.summarize_source_stream
            first = threading.Thread(target=lambda: results.append(list(original(
                "Alpha", stories, "24h", key))[-1]))
            first.start()
            self.assertTrue(started.wait(5), "first request never reached the provider")
            second = threading.Thread(target=lambda: results.append(list(original(
                "Alpha", stories, "24h", key))[-1]))
            second.start()
            time.sleep(0.3)
            self.assertEqual(len(calls), 1)
            release.set()
            first.join(5)
            second.join(5)

        self.assertEqual(len(calls), 1)
        self.assertEqual(len(results), 2)
        self.assertTrue(all(item.get("text") == "one source detail" for item in results))


@override_settings(
    AI_ENABLED=True,
    AI_SCOPE_BACKGROUND=False,
    AI_ALLOW_UNBOUNDED_BUDGET=True,
    AI_BASE_URL="http://ai.invalid/v1",
    AI_API_KEY="k",
    AI_MODEL="test-model",
    CACHES=LOCO_MEM,
)
class R28GenerationConcurrencyTests(TransactionTestCase):
    reset_sequences = True

    def setUp(self):
        cache.clear()
        self.redis = redis.Redis(connection_pool=settings.REDIS_POOL)
        self.redis.set(settings.AI_WORKER_HEARTBEAT_KEY, "idle:%s" % time.time(), ex=180)
        self.user = User.objects.create_user("r28-owner", "r28@example.com", "x")
        self.feed = Feed.objects.create(feed_address="http://r28.example.com/feed", feed_title="R28")
        UserSubscription.objects.create(user=self.user, feed=self.feed, active=True)
        UserSubscriptionFolders.objects.create(
            user=self.user, folders=json.dumps([{"Tech": [self.feed.pk]}])
        )
        MStory.objects.create(
            story_hash="%s:r28" % self.feed.pk, story_guid="r28-guid", story_feed_id=self.feed.pk,
            story_title="R28 story", story_content="<p>A substantive body for the digest.</p>",
            story_date=timezone.now() - timedelta(hours=1),
        )
        self.client = Client()
        self.client.force_login(self.user)
        self.client.defaults["HTTP_USER_AGENT"] = BROWSER_UA
        self.second = Client()
        self.second.force_login(self.user)
        self.second.defaults["HTTP_USER_AGENT"] = BROWSER_UA

    def tearDown(self):
        self.redis.delete(settings.AI_WORKER_HEARTBEAT_KEY)

    def test_two_tabs_with_the_same_job_create_one_digest_and_call_the_provider_once(self):
        from apps.reader.views import ai_digest as _ai_digest_view
        import importlib

        ai_digest_views = importlib.import_module("apps.reader.views.ai_digest")

        payload = {"feed_ids": [self.feed.pk], "options": {"unread_only": False}}
        preview = json.loads(self.client.post(
            "/reader/ai/digest/preview", data=json.dumps(payload), content_type="application/json"
        ).content)
        body = json.dumps(dict(payload, preview_token=preview["preview_token"], client_job_id="same-job"))
        original_prepare = ai_digest_views._prepare_digest
        entered = threading.Event()
        proceed = threading.Event()
        first_prepare = [True]

        def delayed_prepare(request, data):
            # Hold the first request after it has claimed the client-job lock,
            # so the second request is guaranteed to contend for the same job.
            if first_prepare[0]:
                first_prepare[0] = False
                entered.set()
                proceed.wait(5)
            return original_prepare(request, data)

        calls = []

        def fake_stream(prompt, system=None, config=None, style="brief", **kwargs):
            calls.append(prompt)
            yield "• 政策：利率保持不变\n"

        results = []
        errors = []

        def post(client):
            try:
                response = client.post(
                    "/reader/ai/digest/stream", data=body, content_type="application/json"
                )
                results.append(sse_events(response))
            except Exception as exc:  # pragma: no cover - shows up as a failed test
                errors.append(exc)
            finally:
                connections.close_all()

        with patch.object(ai_digest_views, "_prepare_digest", delayed_prepare), \
                patch.object(ai_summary, "stream_model", fake_stream):
            first = threading.Thread(target=post, args=(self.client,))
            first.start()
            self.assertTrue(entered.wait(5), "first request did not reach prepare")
            # The lock belongs to the first request before we start the second.
            lock_key = "ai-digest-client:%s:same-job:lock" % self.user.pk
            self.assertIsNotNone(cache.get(lock_key))
            second = threading.Thread(target=post, args=(self.second,))
            second.start()
            time.sleep(0.3)
            proceed.set()
            first.join(10)
            second.join(10)

        self.assertFalse(first.is_alive() or second.is_alive(), "concurrent streams did not finish")
        self.assertEqual(errors, [])
        self.assertEqual(len(results), 2)
        for events in results:
            self.assertEqual(events[-1]["type"], "completed", events[-1])
        ids = {events[-1]["digest"]["id"] for events in results}
        self.assertEqual(len(ids), 1)
        self.assertEqual(len(calls), 1)
        self.assertEqual(AIDigest.objects.filter(user=self.user).count(), 1)
