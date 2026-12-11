"""Topic/event digests and the fixed article manifest they execute from."""

import json
import time
from datetime import timedelta
from unittest.mock import patch

import redis
from django.conf import settings
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone

from apps.reader import ai_inputs, ai_summary
from apps.reader.models import AIDigest, SavedSearch, UserSubscription
from apps.rss_feeds.models import Feed, MStory

LOCO = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
BROWSER = "Mozilla/5.0 (X11; Linux x86_64) Chrome/131.0.0.0 Safari/537.36"


@override_settings(
    AI_ENABLED=True,
    AI_SCOPE_BACKGROUND=False,
    AI_ALLOW_UNBOUNDED_BUDGET=True,
    AI_BASE_URL="http://ai.invalid/v1",
    AI_API_KEY="k",
    AI_MODEL="test-model",
    CACHES=LOCO,
)
class ScopeDigestTests(TestCase):
    def setUp(self):
        cache.clear()
        self.redis = redis.Redis(connection_pool=settings.REDIS_POOL)
        self.redis.set(settings.AI_WORKER_HEARTBEAT_KEY, "idle:%s" % time.time(), ex=180)
        self.user = User.objects.create_user("scope-owner", "scope@example.com", "x")
        self.other = User.objects.create_user("scope-other", "other@example.com", "x")
        self.client.defaults["HTTP_USER_AGENT"] = BROWSER
        self.client.force_login(self.user)
        self.feed = Feed.objects.create(feed_address="http://scope.example.com/feed", feed_title="Scope")
        UserSubscription.objects.create(user=self.user, feed=self.feed, active=True)
        for index in range(3):
            MStory.objects.create(
                story_hash="%s:%s" % (self.feed.pk, index),
                story_guid="scope-%s" % index,
                story_feed_id=self.feed.pk,
                story_title="AI release %s" % index,
                story_content="<p>This is a substantive article body with enough context for a useful summary.</p>",
                story_date=timezone.now() - timedelta(hours=1),
            )
        self.topic = SavedSearch.objects.create(
            user=self.user,
            name="AI",
            query="AI date:72h",
            kind=SavedSearch.KIND_TOPIC,
            scope=SavedSearch.SCOPE_ALL,
        )

    def tearDown(self):
        self.redis.delete(settings.AI_WORKER_HEARTBEAT_KEY)

    def post(self, payload):
        return json.loads(
            self.client.post(
                "/reader/ai/scope/digest", data=json.dumps(payload), content_type="application/json"
            ).content
        )

    def test_topic_digest_records_a_manifest_and_finishes(self):
        with patch.object(ai_summary, "call_model", return_value="• AI moved\nScope: line") as call:
            payload = self.post({"kind": "topic", "topic_id": self.topic.pk})
        self.assertEqual(payload["code"], 1, payload)
        row = AIDigest.objects.get(pk=payload["digest_id"])
        self.assertEqual(row.input_kind, "topic")
        self.assertEqual(row.input_manifest["kind"], "topic")
        self.assertEqual(row.input_manifest["count"], 3)
        self.assertEqual(row.status, "done")
        self.assertTrue(call.called)

    def test_scope_digest_does_not_force_a_cache_refresh(self):
        import importlib

        ai_digest_view = importlib.import_module("apps.reader.views.ai_digest")
        with patch.object(ai_digest_view, "finish_digest", return_value={"code": 1}) as finish:
            payload = self.post({"kind": "topic", "topic_id": self.topic.pk})
        self.assertEqual(payload["code"], 1)
        self.assertFalse(finish.call_args.kwargs["refresh"])

    def test_topic_digest_is_owner_only(self):
        self.client.force_login(self.other)
        payload = self.post({"kind": "topic", "topic_id": self.topic.pk})
        self.assertEqual(payload["code"], -1)

    def test_paused_topic_refuses_generation(self):
        self.topic.active = False
        self.topic.save(update_fields=["active"])
        payload = self.post({"kind": "topic", "topic_id": self.topic.pk})
        self.assertEqual(payload["code"], -1)

    def test_manifest_does_not_expand_after_a_topic_edit(self):
        with patch.object(ai_summary, "call_model", return_value="• AI moved\nScope: line"):
            payload = self.post({"kind": "topic", "topic_id": self.topic.pk})
        row = AIDigest.objects.get(pk=payload["digest_id"])
        submitted = list(row.input_manifest["story_hashes"])
        self.topic.query = "unrelated"
        self.topic.save(update_fields=["query"])
        groups, stats = ai_inputs.groups_from_manifest(row.input_manifest, self.user)
        self.assertEqual({story.story_hash for group in groups for story in group["stories"]}, set(submitted))
        self.assertEqual(stats["missing"], 0)

    def test_topic_without_date_filter_keeps_older_selected_reports(self):
        MStory.objects.create(
            story_hash="%s:old" % self.feed.pk,
            story_guid="scope-old",
            story_feed_id=self.feed.pk,
            story_title="AI release older",
            story_content="<p>This is a substantive article body with enough context for a useful summary.</p>",
            story_date=timezone.now() - timedelta(hours=100),
        )
        self.topic.query = "AI"
        self.topic.save(update_fields=["query"])
        with patch.object(ai_summary, "call_model", return_value="• AI moved\nScope: line"):
            payload = self.post({"kind": "topic", "topic_id": self.topic.pk})
        row = AIDigest.objects.get(pk=payload["digest_id"])
        groups, stats = ai_inputs.groups_from_manifest(row.input_manifest, self.user)
        self.assertEqual(stats["used"], 4)
        self.assertEqual(len(row.input_manifest["story_hashes"]), 4)

    def test_story_moved_outside_manifest_window_is_skipped(self):
        with patch.object(ai_summary, "call_model", return_value="• AI moved\nScope: line"):
            payload = self.post({"kind": "topic", "topic_id": self.topic.pk})
        row = AIDigest.objects.get(pk=payload["digest_id"])
        story = MStory.objects.get(story_hash=row.input_manifest["story_hashes"][0])
        story.story_date = timezone.now() + timedelta(days=1)
        story.save(update_fields=["story_date"])
        groups, stats = ai_inputs.groups_from_manifest(row.input_manifest, self.user)
        self.assertEqual(stats["missing"], 1)
        self.assertEqual(stats["used"], 2)

    def test_deleted_story_is_skipped_and_by_hash_only(self):
        with patch.object(ai_summary, "call_model", return_value="• AI moved\nScope: line"):
            payload = self.post({"kind": "topic", "topic_id": self.topic.pk})
        row = AIDigest.objects.get(pk=payload["digest_id"])
        MStory.objects.filter(story_hash=row.input_manifest["story_hashes"][0]).delete()
        groups, stats = ai_inputs.groups_from_manifest(row.input_manifest, self.user)
        self.assertEqual(stats["missing"], 1)
        self.assertEqual(stats["used"], 2)
