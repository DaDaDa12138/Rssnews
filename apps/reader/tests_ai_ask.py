"""The bounded, cited subscription Q&A MVP."""

import json
import time
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

import redis
from django.conf import settings
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone

from apps.reader import ai_inputs, ai_summary
from apps.reader.models import AIDigest, UserSubscription
from apps.reader.views.ai_digest import _question_query
from apps.rss_feeds.models import Feed, MStory

LOCO = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
BROWSER = "Mozilla/5.0 (X11; Linux x86_64) Chrome/131.0.0.0 Safari/537.36"


@override_settings(
    AI_ENABLED=True,
    AI_SCOPE_BACKGROUND=False,
    AI_BASE_URL="http://ai.invalid/v1",
    AI_API_KEY="k",
    AI_MODEL="test-model",
    AI_ALLOW_UNBOUNDED_BUDGET=True,
    CACHES=LOCO,
)
class AskTests(TestCase):
    def setUp(self):
        cache.clear()
        self.redis = redis.Redis(connection_pool=settings.REDIS_POOL)
        self.redis.set(settings.AI_WORKER_HEARTBEAT_KEY, "idle:%s" % time.time(), ex=180)
        self.user = User.objects.create_user("ask-owner", "ask@example.com", "x")
        self.other = User.objects.create_user("ask-other", "ask-other@example.com", "x")
        self.client.defaults["HTTP_USER_AGENT"] = BROWSER
        self.client.force_login(self.user)
        self.feed = Feed.objects.create(feed_address="http://ask.example.com/feed", feed_title="Ask Feed")
        UserSubscription.objects.create(user=self.user, feed=self.feed, active=True)
        self.stories = []
        for index in range(3):
            self.stories.append(
                MStory.objects.create(
                    story_hash="%s:ask%s" % (self.feed.pk, index),
                    story_guid="ask-%s" % index,
                    story_feed_id=self.feed.pk,
                    story_title="AI release %s" % index,
                    story_content="<p>A substantive article body for question %s with enough readable text.</p>" % index,
                    story_date=timezone.now() - timedelta(hours=1),
                )
            )

    def tearDown(self):
        self.redis.delete(settings.AI_WORKER_HEARTBEAT_KEY)

    def ask(self, payload):
        return json.loads(
            self.client.post(
                "/reader/ai/ask", data=json.dumps(payload), content_type="application/json"
            ).content
        )

    def test_answer_is_bounded_cited_and_stored(self):
        target = self.stories[0].story_hash
        with patch.object(ai_summary, "call_model", return_value="It shipped [[#%s]]" % target):
            payload = self.ask({"question": "What happened with AI release?", "scope": {"kind": "all"}})
        self.assertEqual(payload["code"], 1, payload)
        self.assertIn("[1]", payload["answer"])
        self.assertEqual(payload["sources"][0]["hash"], target)
        row = AIDigest.objects.get(pk=payload["digest_id"])
        self.assertEqual(row.input_kind, "question")
        self.assertEqual(row.input_manifest["kind"], "question")
        self.assertLessEqual(row.input_manifest["count"], 20)
        self.assertEqual(row.status, "done")

    def test_repeat_question_reuses_the_cached_answer(self):
        with patch.object(ai_summary, "call_model", return_value="It shipped") as model:
            first = self.ask({"question": "What happened with AI release?", "scope": {"kind": "all"}})
            cache.delete("ai-ask-cooldown:%s" % self.user.pk)
            second = self.ask({"question": "What happened with AI release?", "scope": {"kind": "all"}})
        self.assertEqual(first["code"], 1, first)
        self.assertEqual(second["code"], 1, second)
        self.assertEqual(first["answer"], second["answer"])
        self.assertEqual(model.call_count, 1)

    def test_unknown_citation_is_removed(self):
        with patch.object(ai_summary, "call_model", return_value="No such item [[#9:zzzzzz]]"):
            payload = self.ask({"question": "What happened with AI release?", "scope": {"kind": "all"}})
        self.assertEqual(payload["code"], 1, payload)
        self.assertNotIn("[[#", payload["answer"])
        self.assertEqual(payload["sources"], [])

    def test_scope_rejects_an_unowned_feed(self):
        foreign = Feed.objects.create(feed_address="http://foreign.example.com/feed", feed_title="Foreign")
        payload = self.ask(
            {"question": "What happened with AI release?", "scope": {"kind": "feed", "feed_id": foreign.pk}}
        )
        self.assertEqual(payload["code"], -1)

    def test_manifest_does_not_expand_after_unsubscribe(self):
        with patch.object(ai_summary, "call_model", return_value="It shipped"):
            payload = self.ask({"question": "What happened with AI release?", "scope": {"kind": "all"}})
        row = AIDigest.objects.get(pk=payload["digest_id"])
        UserSubscription.objects.filter(user=self.user, feed=self.feed).update(active=False)
        groups, stats = ai_inputs.groups_from_manifest(row.input_manifest, self.user)
        self.assertEqual(groups, [])
        self.assertEqual(stats["reason"], "no subscriptions")

    def test_content_change_is_recorded_and_not_silently_used(self):
        with patch.object(ai_summary, "call_model", return_value="It shipped"):
            payload = self.ask({"question": "What happened with AI release?", "scope": {"kind": "all"}})
        row = AIDigest.objects.get(pk=payload["digest_id"])
        story = MStory.objects.get(story_hash=row.input_manifest["story_hashes"][0])
        story.story_content = "<p>changed body</p>"
        story.save()
        groups, stats = ai_inputs.groups_from_manifest(row.input_manifest, self.user)
        self.assertEqual(stats["changed"], 1)
        self.assertNotIn(story.story_hash, {s.story_hash for g in groups for s in g["stories"]})


    def test_no_match_does_not_call_the_model(self):
        with patch.object(ai_summary, "call_model") as model:
            payload = self.ask({"question": "completely unrelated zebra", "scope": {"kind": "all"}})
        self.assertEqual(payload["code"], -1, payload)
        self.assertEqual(payload["retrieval"], "no_match")
        model.assert_not_called()

    def test_unknown_scope_is_rejected_not_widened(self):
        payload = self.ask({"question": "AI release", "scope": {"kind": "everything"}})
        self.assertEqual(payload["code"], -1, payload)
        self.assertIn("unknown", payload["message"])

    def test_time_window_is_applied_before_retrieval(self):
        MStory.objects.filter(story_feed_id=self.feed.pk).update(
            story_date=timezone.now() - timedelta(hours=100)
        )
        payload = self.ask({"question": "AI release", "hours": 24, "scope": {"kind": "all"}})
        self.assertEqual(payload["code"], -1, payload)
        self.assertEqual(payload["retrieval"], "no_match")

    def test_a_matching_subset_is_labelled_relaxed(self):
        with patch.object(ai_summary, "call_model", return_value="It shipped"):
            payload = self.ask(
                {"question": "AI release nonexistentterm", "scope": {"kind": "all"}}
            )
        self.assertEqual(payload["code"], 1, payload)
        self.assertEqual(payload["retrieval"], "relaxed")

    def test_feed_scope_still_uses_the_question(self):
        with patch.object(ai_summary, "call_model", return_value="It shipped"):
            payload = self.ask(
                {
                    "question": "AI release",
                    "scope": {"kind": "feed", "feed_id": self.feed.pk},
                }
            )
        self.assertEqual(payload["code"], 1, payload)
        self.assertEqual(payload["feed_count"], 1)


    def test_a_citation_to_an_omitted_story_is_not_a_source(self):
        stories = [
            SimpleNamespace(
                story_hash="%s:long%s" % (self.feed.pk, index),
                story_title="Long report %s" % index,
                story_content="x" * 2000,
                story_content_z=None,
                story_date=timezone.now(),
            )
            for index in range(30)
        ]
        prompt, sent, stats = ai_summary.build_question_context(
            [{"title": "Ask Feed", "stories": stories}], "long report", "one feed"
        )
        self.assertTrue(stats["truncated"])
        self.assertLess(len(sent), len(stories))
        omitted = stories[-1].story_hash
        self.assertNotIn(omitted, sent)
        answer, sources = ai_summary.parse_question_answer(
            "Only the omitted one [[#%s]]" % omitted, set(sent), stories
        )
        self.assertEqual(answer, "Only the omitted one")
        self.assertEqual(sources, [])
        self.assertIn("omitted", prompt)

    def test_question_query_drops_short_function_words(self):
        self.assertEqual(
            _question_query("What is in the synthetic Q&A report?"),
            "synthetic",
        )

    def test_question_query_removes_chinese_interrogative_scaffolding(self):
        self.assertEqual(_question_query("开源模型发布有什么变化？"), "开源模型发布")
        self.assertEqual(_question_query("AI 监管框架有哪些变化？"), "ai 监管框架")
