"""R14: structured translation parsing, jobs and error envelopes."""

import json
import zlib
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.reader import ai_language, ai_summary, ai_translate
from apps.reader.models import MStory, TranslationJob, UserSubscription
from apps.rss_feeds.models import Feed


class ParseTests(TestCase):
    def blocks(self):
        return [
            {"id": "b1", "type": "paragraph", "text": "one"},
            {"id": "b2", "type": "paragraph", "text": "two"},
        ]

    def test_code_fence_and_surrounding_prose_are_tolerated(self):
        title, blocks = ai_translate._parse(
            'Here is the JSON:\n```json\n{"title": "标题", "blocks": [{"id": "b1", "text": "第一段"}, {"id": "b2", "text": "第二段"}]}\n```',
            "Original",
            self.blocks(),
        )
        self.assertEqual(title, "标题")
        self.assertEqual(blocks, {"b1": "第一段", "b2": "第二段"})

    def test_empty_response_is_a_localized_error(self):
        with self.assertRaises(ai_summary.AISummaryError):
            ai_translate._parse("", "Original", self.blocks())

    def test_missing_block_is_dropped_not_filled_with_source(self):
        title, blocks = ai_translate._parse('{"title": "标题", "blocks": [{"id": "b1", "text": "第一段"}]}', "Original", self.blocks())
        self.assertEqual(title, "标题")
        self.assertEqual(blocks, {"b1": "第一段"})
        self.assertNotIn("b2", blocks)


class SourceLanguageTests(TestCase):
    def test_legacy_string_and_list_are_equivalent(self):
        self.assertEqual(ai_language.normalize_languages("en"), ["en"])
        self.assertEqual(ai_language.normalize_languages(["en", "ja"]), ["en", "ja"])

    def test_chinese_family_matches_zh_hans_and_hant(self):
        self.assertEqual(ai_language.normalize_languages(["zh-Hans", "zh-Hant"]), ["zh"])
        self.assertEqual(ai_language.normalize_source("zh-Hans"), "zh")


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
            "apps.reader.views.translate.ai_translate.start_job",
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

    @patch("apps.reader.ai_translate.ai_summary.call_model")
    def test_missing_block_is_partial_not_a_fake_success(self, call_model):
        call_model.return_value = json.dumps(
            {"title": "标题", "blocks": [{"id": "b1", "text": "第一段。"}]},
            ensure_ascii=False,
        )
        self.story.story_content_z = zlib.compress(
            b"<p>This is a long enough first paragraph for translation.</p>"
            b"<p>This is a long enough second paragraph for translation.</p>"
        )
        self.story.save(update_fields=["story_content_z"])
        job, _cached = ai_translate.start_job(self.user, self.story, "zh-Hans")
        job.refresh_from_db()
        self.assertEqual(job.status, "partial")
        self.assertEqual(job.translated_blocks, 1)
        self.assertEqual(job.failed_blocks, 1)
        self.assertEqual(job.result["blocks"][1]["translated_text"], "")
        self.assertFalse(job.result["completeness"]["complete"])

    def test_job_endpoint_is_owner_scoped(self):
        job = TranslationJob.objects.create(
            user=self.user, story_hash=self.story.story_hash, target_language="en",
            source_version="v", status=TranslationJob.STATUS_DONE,
            result={"title": "Title", "blocks": []},
        )
        response = self.client.get(
            reverse("translation-job", args=[job.pk]), HTTP_USER_AGENT="Mozilla/5.0"
        )
        self.assertEqual(json.loads(response.content)["job"]["id"], job.pk)
        other = User.objects.create_user("other", password="x")
        self.client.force_login(other)
        response = self.client.get(
            reverse("translation-job", args=[job.pk]), HTTP_USER_AGENT="Mozilla/5.0"
        )
        self.assertEqual(json.loads(response.content)["code"], -1)
