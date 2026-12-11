"""Regression tests for the R01 AI correctness fixes.

The summary cache used to be keyed by (story_hash, style) only, so switching the
model or editing the article kept serving the old text under the new model name.
"""

import datetime
import zlib
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase, override_settings

from apps.reader import ai_summary
from apps.reader.models import AIDigest, AISettings, StorySummary
from apps.rss_feeds.models import Feed, MStory


def make_story(body="<p>This is a substantive first article body for the summary cache tests.</p>"):
    feed = Feed.objects.create(feed_address="http://example.com/feed", feed_title="Example")
    return MStory.objects.create(
        story_feed_id=feed.pk,
        story_hash="%s:cache1" % feed.pk,
        story_guid="guid-cache1",
        story_title="A title",
        story_permalink="https://example.com/cache1",
        story_date=datetime.datetime(2026, 1, 1, 12, 0, 0),
        story_content_z=zlib.compress(body.encode("utf-8")),
    )


@override_settings(AI_ENABLED=True, AI_ALLOW_UNBOUNDED_BUDGET=True)
class SummaryCacheTestCase(TestCase):
    def setUp(self):
        self.story = make_story()
        self.config = ai_summary.AIConfig(
            enabled=True,
            base_url="http://ai.example/v1",
            api_key="test-key",
            model="model-a",
            timeout=10,
            max_tokens=100,
            max_input_chars=6000,
            source="test",
        )

    def _summarize(self, config, body=None):
        with patch.object(ai_summary, "get_config", return_value=config), patch.object(
            ai_summary, "call_model", return_value="summary text"
        ) as call:
            if body is not None:
                self.story.story_content_z = zlib.compress(body.encode("utf-8"))
                self.story.save(update_fields=["story_content_z"])
            text = ai_summary.summarize_story(self.story, style="brief")
        return text, call.call_count

    def test_second_call_reuses_the_cached_summary(self):
        _, first = self._summarize(self.config)
        _, second = self._summarize(self.config)
        self.assertEqual(first, 1)
        self.assertEqual(second, 0)

    def test_switching_the_model_regenerates_the_summary(self):
        _, first = self._summarize(self.config)
        other = ai_summary.AIConfig(
            enabled=self.config.enabled,
            base_url=self.config.base_url,
            api_key=self.config.api_key,
            model="model-b",
            timeout=self.config.timeout,
            max_tokens=self.config.max_tokens,
            max_input_chars=self.config.max_input_chars,
            source=self.config.source,
        )
        _, second = self._summarize(other)
        self.assertEqual(first, 1)
        self.assertEqual(second, 1)
        row = StorySummary.objects.get(story_hash=self.story.story_hash, style="brief")
        self.assertEqual(row.model_name, "model-b")

    def test_same_model_on_another_provider_regenerates_the_summary(self):
        _, first = self._summarize(self.config)
        other = ai_summary.AIConfig(
            enabled=self.config.enabled,
            base_url="http://other-provider.example/v1",
            api_key=self.config.api_key,
            model=self.config.model,
            timeout=self.config.timeout,
            max_tokens=self.config.max_tokens,
            max_input_chars=self.config.max_input_chars,
            source=self.config.source,
        )
        _, second = self._summarize(other)
        self.assertEqual(first, 1)
        self.assertEqual(second, 1)

    def test_changing_max_tokens_regenerates_the_summary(self):
        _, first = self._summarize(self.config)
        other = ai_summary.AIConfig(
            enabled=self.config.enabled,
            base_url=self.config.base_url,
            api_key=self.config.api_key,
            model=self.config.model,
            timeout=self.config.timeout,
            max_tokens=self.config.max_tokens + 100,
            max_input_chars=self.config.max_input_chars,
            source=self.config.source,
        )
        _, second = self._summarize(other)
        self.assertEqual(first, 1)
        self.assertEqual(second, 1)

    def test_editing_the_story_body_regenerates_the_summary(self):
        _, first = self._summarize(self.config)
        _, second = self._summarize(self.config, body="<p>This is a fully rewritten article body with enough readable text for a new summary.</p>")
        self.assertEqual(first, 1)
        self.assertEqual(second, 1)


class AISettingsDefaultTestCase(TestCase):
    def setUp(self):
        self.staff = User.objects.create_user("aistaff", "ai@example.com", "pass", is_staff=True)
        self.client.force_login(self.staff)
        # The attack-ban middleware rejects a missing User-Agent before the view runs.
        self.client.defaults["HTTP_USER_AGENT"] = "Mozilla/5.0 (test)"

    def test_saving_without_the_enabled_flag_keeps_ai_off(self):
        response = self.client.post(
            "/reader/ai/config",
            data='{"base_url": "http://ai.example/v1", "model": "m", "api_key": "k"}',
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200, response.content[:200])
        self.assertFalse(AISettings.objects.get().enabled)

    def test_explicit_true_enables_it(self):
        response = self.client.post(
            "/reader/ai/config",
            data='{"enabled": true, "base_url": "http://ai.example/v1", "model": "m", "api_key": "k"}',
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200, response.content[:200])
        self.assertTrue(AISettings.objects.get().enabled)


class DigestClaimTestCase(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("digestuser", "d@example.com", "pass")
        self.digest = AIDigest.objects.create(user=self.user, status="pending")

    def test_a_second_delivery_does_not_claim_a_running_digest(self):
        from apps.reader.digest_runner import run_digest

        with patch("apps.reader.views.ai_digest.collect_groups", return_value=[]):
            self.assertEqual(run_digest(self.digest.pk), "empty")
            self.digest.refresh_from_db()
            self.assertEqual(self.digest.status, "error")
            # A second delivery of the same task sees a finished row.
            self.assertIn("already", run_digest(self.digest.pk))
