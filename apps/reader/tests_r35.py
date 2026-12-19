"""R35: strict digest scope and a stable preview/generation contract."""

import json
import time
from datetime import datetime, timedelta
from unittest.mock import patch

import redis
from django.conf import settings
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.reader import ai_summary
from apps.reader.digest_runner import run_digest
from apps.reader.models import AIDigest, AIProviderAttempt, UserSubscription
from apps.rss_feeds.models import Feed, MStory

LOCO = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"


@override_settings(
    CACHES=LOCO,
    AI_ENABLED=True,
    AI_SCOPE_BACKGROUND=False,
    AI_ALLOW_UNBOUNDED_BUDGET=True,
    AI_BASE_URL="http://ai.invalid/v1",
    AI_API_KEY="k",
    AI_MODEL="test-model",
)
class DigestStrictScopeR35Tests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user("r35-scope", "r35s@example.com", "x")
        self.feed = Feed.objects.create(feed_title="R35 News", feed_address="http://r35news.example.invalid/feed")
        UserSubscription.objects.create(user=self.user, feed=self.feed, active=True)
        self.story_hashes = []
        for suffix in ("aaaaaa", "bbbbbb"):
            story = MStory.objects.create(
                story_hash="%s:%s" % (self.feed.pk, suffix),
                story_guid="r35-scope-%s" % suffix,
                story_feed_id=self.feed.pk,
                story_title="R35 scope story %s" % suffix,
                story_content="<p>This article has enough substantive text for a useful summary and a stable preview.</p>",
                story_date=timezone.now(),
            )
            self.story_hashes.append(story.story_hash)
        self.client.defaults["HTTP_USER_AGENT"] = UA
        self.client.force_login(self.user)

    def post_preview(self, options, extra=None):
        payload = {"feed_ids": [self.feed.pk], "window_hours": 24, "options": options}
        payload.update(extra or {})
        return json.loads(self.client.post(
            reverse("ai-digest-preview"), data=json.dumps(payload), content_type="application/json",
        ).content)

    def test_explicit_invalid_scope_fails_closed(self):
        result = self.post_preview({"scope": "nonsense"})
        self.assertEqual(result["code"], -1)
        self.assertEqual(result["error_code"], "invalid_scope")
        self.assertEqual(AIProviderAttempt.objects.count(), 0)

    def test_generation_invalid_scope_creates_no_task_or_attempt(self):
        created = json.loads(self.client.post(
            "/reader/ai/digest", data=json.dumps({
                "feed_ids": [self.feed.pk], "window_hours": 24,
                "options": {"scope": "nonsense"},
            }), content_type="application/json",
        ).content)
        self.assertEqual(created["code"], -1, created)
        self.assertEqual(created["error_code"], "invalid_scope")
        self.assertEqual(AIDigest.objects.count(), 0)
        self.assertEqual(AIProviderAttempt.objects.count(), 0)

    def test_selected_scope_rejects_empty_nonstring_conflict_and_over_500(self):
        cases = [
            ({"scope": "selected", "selected_story_hashes": []}, None),
            ({"scope": "selected", "selected_story_hashes": [1]}, None),
            ({"scope": "all", "selected_story_hashes": ["1:abcdef"]}, None),
            ({"scope": "selected", "selected_story_hashes": ["1:%06d" % i for i in range(501)]}, None),
            ({"scope": "selected", "selected_story_hashes": ["1:abcdef"]}, {"scope": "all"}),
        ]
        for options, extra in cases:
            result = self.post_preview(options, extra)
            self.assertEqual(result["code"], -1, result)
            self.assertEqual(result["error_code"], "invalid_scope", result)
        self.assertEqual(AIProviderAttempt.objects.count(), 0)

    def test_missing_scope_still_defaults_to_all_for_legacy_clients(self):
        result = self.post_preview({"depth": "standard"})
        self.assertEqual(result["code"], 1, result)
        self.assertEqual(result["content"]["scope"], "all")

    def test_selected_hashes_are_sorted_and_deduplicated(self):
        hashes = list(reversed(self.story_hashes)) + [self.story_hashes[0]]
        result = self.post_preview({"scope": "selected", "selected_story_hashes": hashes})
        self.assertEqual(result["code"], 1, result)
        self.assertEqual(result["content"]["selected"], 2)
        self.assertEqual(result["content"]["selected_requested"], 2)


@override_settings(
    CACHES=LOCO,
    AI_ENABLED=True,
    AI_SCOPE_BACKGROUND=False,
    AI_ALLOW_UNBOUNDED_BUDGET=True,
    AI_BASE_URL="http://ai.invalid/v1",
    AI_API_KEY="k",
    AI_MODEL="test-model",
)
class DigestPreviewWindowR35Tests(TestCase):
    def setUp(self):
        cache.clear()
        self.redis = redis.Redis(connection_pool=settings.REDIS_POOL)
        self.redis.set(settings.AI_WORKER_HEARTBEAT_KEY, "idle:%s" % time.time(), ex=180)
        self.user = User.objects.create_user("r35-window", "r35w@example.com", "x")
        self.feed = Feed.objects.create(feed_title="R35 Window", feed_address="http://r35window.example.invalid/feed")
        UserSubscription.objects.create(user=self.user, feed=self.feed, active=True)
        self.story = MStory.objects.create(
            story_hash="%s:aaaaaa" % self.feed.pk,
            story_guid="r35-window-1",
            story_feed_id=self.feed.pk,
            story_title="A story that stays inside the preview window",
            story_content="<p>This article has enough substantive text for a useful summary and a stable preview.</p>",
            story_date=timezone.now(),
        )
        self.client.defaults["HTTP_USER_AGENT"] = UA
        self.client.force_login(self.user)

    def tearDown(self):
        self.redis.delete(settings.AI_WORKER_HEARTBEAT_KEY)

    def post(self, path, payload):
        return json.loads(self.client.post(
            path, data=json.dumps(payload), content_type="application/json",
        ).content)

    def test_old_client_without_scope_uses_selected_preview_after_clock_moves(self):
        preview = self.post(reverse("ai-digest-preview"), {
            "feed_ids": [self.feed.pk], "window_hours": 24,
            "options": {"language": "en", "depth": "standard", "scope": "selected",
                        "selected_story_hashes": [self.story.story_hash]},
        })
        self.assertEqual(preview["code"], 1, preview)
        self.assertEqual(preview["content"]["picked"], 1)

        later = timezone.now() + timedelta(days=2)
        with patch("apps.reader.views.ai_digest._now", return_value=later):
            with patch("apps.reader.views.ai_digest.SYNC_STORY_LIMIT", 0):
                with patch("apps.reader.tasks.TaskAIDigest.delay"):
                    created = self.post("/reader/ai/digest", {
                        "feed_ids": [self.feed.pk], "window_hours": 24,
                        "options": {"language": "en", "depth": "standard"},
                        "preview_token": preview["preview_token"],
                    })
        self.assertEqual(created["code"], 1, created)
        self.assertEqual(created["status"], "pending")
        cache.delete("ai-digest-cooldown:%s" % self.user.pk)
        with patch.object(ai_summary, "call_model", return_value="• One\nStory: line"):
            self.assertEqual(run_digest(created["digest_id"]), "done")
        row = AIDigest.objects.get(pk=created["digest_id"])
        self.assertEqual(row.input_manifest["count"], 1)
        self.assertEqual(row.options.get("scope"), "selected")
        self.assertEqual(row.options.get("selected_requested"), 1)
        self.assertEqual(row.since, datetime.fromisoformat(preview["preview_since"]))
        self.assertEqual(row.until, datetime.fromisoformat(preview["preview_cutoff"]))


@override_settings(
    CACHES=LOCO,
    AI_ENABLED=True,
    AI_SCOPE_BACKGROUND=False,
    AI_ALLOW_UNBOUNDED_BUDGET=True,
    AI_BASE_URL="http://ai.invalid/v1",
    AI_API_KEY="k",
    AI_MODEL="test-model",
)
class DigestFeedIdsR35Tests(TestCase):
    def setUp(self):
        cache.clear()
        self.redis = redis.Redis(connection_pool=settings.REDIS_POOL)
        self.redis.set(settings.AI_WORKER_HEARTBEAT_KEY, "idle:%s" % time.time(), ex=180)
        self.user = User.objects.create_user("r35-feedids", "r35f@example.com", "x")
        self.feed1 = Feed.objects.create(feed_title="R35 Feed One", feed_address="http://r35f1.example.invalid/feed")
        self.feed2 = Feed.objects.create(feed_title="R35 Feed Two", feed_address="http://r35f2.example.invalid/feed")
        UserSubscription.objects.create(user=self.user, feed=self.feed1, active=True)
        UserSubscription.objects.create(user=self.user, feed=self.feed2, active=True)
        self.story1 = MStory.objects.create(
            story_hash="%s:aaaaaa" % self.feed1.pk, story_guid="r35-feedids-1",
            story_feed_id=self.feed1.pk, story_title="One selected story",
            story_content="<p>This article has enough substantive text for a useful summary and a stable preview.</p>",
            story_date=timezone.now(),
        )
        MStory.objects.create(
            story_hash="%s:bbbbbb" % self.feed2.pk, story_guid="r35-feedids-2",
            story_feed_id=self.feed2.pk, story_title="Another matched story",
            story_content="<p>This article is matched in the same window but not selected for the digest.</p>",
            story_date=timezone.now(),
        )
        self.client.defaults["HTTP_USER_AGENT"] = UA
        self.client.force_login(self.user)

    def tearDown(self):
        self.redis.delete(settings.AI_WORKER_HEARTBEAT_KEY)

    def test_selected_digest_keeps_all_window_feeds_for_gap_retry(self):
        preview = json.loads(self.client.post(
            reverse("ai-digest-preview"),
            data=json.dumps({
                "feed_ids": [self.feed1.pk, self.feed2.pk], "window_hours": 24,
                "options": {"language": "en", "depth": "standard", "scope": "selected",
                            "selected_story_hashes": [self.story1.story_hash]},
            }), content_type="application/json",
        ).content)
        self.assertEqual(preview["code"], 1, preview)
        self.assertEqual(preview["content"]["matched"], 2)
        self.assertEqual(preview["content"]["selected"], 1)
        with patch("apps.reader.views.ai_digest.SYNC_STORY_LIMIT", 0):
            with patch("apps.reader.tasks.TaskAIDigest.delay"):
                created = json.loads(self.client.post("/reader/ai/digest", data=json.dumps({
                    "feed_ids": [self.feed1.pk, self.feed2.pk], "window_hours": 24,
                    "options": {"language": "en", "depth": "standard"},
                    "preview_token": preview["preview_token"],
                }), content_type="application/json").content)
        self.assertEqual(created["code"], 1, created)
        cache.delete("ai-digest-cooldown:%s" % self.user.pk)
        with patch.object(ai_summary, "call_model", return_value="• One\nStory: line"):
            self.assertEqual(run_digest(created["digest_id"]), "done")
        row = AIDigest.objects.get(pk=created["digest_id"])
        self.assertEqual(row.feed_ids, [self.feed1.pk, self.feed2.pk])
        self.assertEqual(row.input_manifest["count"], 1)
        data = row.summary_dict()
        self.assertEqual(len(data["items"]), 2)
        self.assertEqual(data["coverage"]["matched"], 2)
        self.assertEqual(data["coverage"]["scope_total"], 1)
        self.assertEqual(data["coverage"]["listed"], 2)
        self.assertEqual(data["coverage"]["eligible"], 1)
        self.assertEqual(data["coverage"]["not_requested"], 1)


class DigestPromptContractR35Tests(SimpleTestCase):
    def test_full_digest_prompt_puts_items_first(self):
        single = ai_summary.full_digest_system_prompt("standard")
        chunk = ai_summary.full_digest_system_prompt("standard", chunk=True)
        for prompt in (single, chunk):
            self.assertIn("CRITICAL", prompt)
            self.assertIn('"items"', prompt)
            self.assertLess(prompt.index('"items"'), prompt.index('"overview"') if '"overview"' in prompt else prompt.index('"notes"'))
            self.assertIn("mandatory", prompt)
