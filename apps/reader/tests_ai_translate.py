"""R13: AI article translation parsing and error envelopes."""

import json
import zlib
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.reader import ai_summary, ai_translate
from apps.reader.models import MStory, UserSubscription
from apps.rss_feeds.models import Feed


class ParseTests(TestCase):
    def test_code_fence_and_surrounding_prose_are_tolerated(self):
        title, paragraphs = ai_translate._parse(
            'Here is the JSON:\n```json\n{"title": "标题", "paragraphs": ["第一段", "第二段"]}\n```',
            "Original",
            ["one", "two"],
        )
        self.assertEqual(title, "标题")
        self.assertEqual(paragraphs, ["第一段", "第二段"])

    def test_empty_response_is_a_localized_error(self):
        with self.assertRaises(ai_summary.AISummaryError):
            ai_translate._parse("", "Original", ["one"])

    def test_missing_paragraphs_fall_back_to_source(self):
        title, paragraphs = ai_translate._parse('{"title": "标题"}', "Original", ["one", "two"])
        self.assertEqual(title, "标题")
        self.assertEqual(paragraphs, ["one", "two"])


@override_settings(
    AI_ENABLED=True,
    AI_BASE_URL="http://example.invalid/v1",
    AI_MODEL="mock",
    AI_ALLOW_UNBOUNDED_BUDGET=True,
)
class TranslateArticleTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("translator", password="x")
        self.feed = Feed.objects.create(feed_title="Feed", feed_address="http://example.invalid/feed")
        UserSubscription.objects.create(user=self.user, feed=self.feed, active=True)
        self.story = MStory.objects.create(
            story_feed_id=self.feed.pk,
            story_title="Title",
            story_content_z=zlib.compress(b"<p>This is a long enough article body for translation.</p>"),
            story_guid="translate-story",
            story_date=timezone.now(),
        )
        self.client.force_login(self.user)

    def test_provider_error_is_json_not_a_500(self):
        with patch(
            "apps.reader.views.translate.ai_translate.translate_story",
            side_effect=ai_summary.AISummaryError(-1, "translation failed"),
        ):
            response = self.client.post(
                reverse("translate-article"),
                data=json.dumps({"story_hash": self.story.story_hash, "target_language": "en"}),
                content_type="application/json",
                HTTP_USER_AGENT="Mozilla/5.0",
            )
        self.assertEqual(response.status_code, 200)
        payload = json.loads(response.content)
        self.assertEqual(payload["code"], -1)
        self.assertTrue(payload["message"])
