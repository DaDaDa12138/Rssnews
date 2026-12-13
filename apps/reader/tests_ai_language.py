"""R13: the output language is the UI locale unless the caller pins it."""

import json
from unittest.mock import patch

from django.contrib.auth.models import User
from django.utils import timezone, translation
from django.test import RequestFactory, TestCase, override_settings

from apps.reader import ai_language, ai_summary
from apps.reader.models import MStory, TranslationCache


class LanguageContractTests(TestCase):
    def request(self, language="zh-hans"):
        request = RequestFactory().get("/reader/")
        request.LANGUAGE_CODE = language
        return request

    def test_ui_locale_is_the_default(self):
        self.assertEqual(ai_language.resolve(self.request("zh-hans")), "zh-Hans")
        self.assertEqual(ai_language.resolve(self.request("en")), "en")

    def test_explicit_language_wins(self):
        self.assertEqual(
            ai_language.resolve(self.request("zh-hans"), explicit="en"), "en"
        )
        self.assertEqual(ai_language.policy("en"), ai_language.FIXED)

    def test_article_language_is_never_the_default(self):
        # No request and no explicit override must not silently become the
        # article's language; it falls back to the deployment default.
        with translation.override("zh-hans"):
            self.assertEqual(ai_language.resolve(None), "zh-Hans")

    def test_cache_identity_changes_with_language(self):
        token = ai_language.set_output_language("zh-Hans")
        try:
            zh = ai_summary.cache_identity()
        finally:
            ai_language.reset_output_language(token)
        token = ai_language.set_output_language("en")
        try:
            en = ai_summary.cache_identity()
        finally:
            ai_language.reset_output_language(token)
        self.assertNotEqual(zh, en)
        self.assertEqual(zh["language"], "zh-Hans")
        self.assertEqual(en["language"], "en")

    def test_instruction_names_the_target(self):
        token = ai_language.set_output_language("zh-Hans")
        try:
            text = ai_language.with_instruction("Summarise.")
        finally:
            ai_language.reset_output_language(token)
        self.assertIn("Simplified Chinese", text)
        self.assertIn("Summarise.", text)


@override_settings(
    AI_ENABLED=True,
    AI_BASE_URL="http://example.invalid/v1",
    AI_MODEL="mock",
    AI_ALLOW_UNBOUNDED_BUDGET=True,
)
class TranslationTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("r13", password="x")
        from apps.rss_feeds.models import Feed
        from apps.reader.models import UserSubscription

        self.feed = Feed.objects.create(feed_title="R13", feed_address="http://example.invalid/feed")
        UserSubscription.objects.create(user=self.user, feed=self.feed, active=True)
        self.story = MStory.objects.create(
            story_feed_id=self.feed.pk,
            story_title="A title",
            story_content="<p>First paragraph.</p><p>Second paragraph.</p>",
            story_guid="r13-story",
            story_date=timezone.now(),
        )
        TranslationCache.objects.all().delete()

    @patch("apps.reader.ai_translate.ai_summary.call_model")
    def test_translation_preserves_paragraphs_and_caches(self, call_model):
        call_model.return_value = json.dumps(
            {"title": "标题", "blocks": [{"id": "b1", "text": "第一段。"}, {"id": "b2", "text": "第二段。"}]},
            ensure_ascii=False,
        )
        from apps.reader import ai_translate

        first, cached = ai_translate.start_job(self.user, self.story, "zh-Hans")
        first.refresh_from_db()
        self.assertFalse(cached)
        self.assertEqual(first.status, "done")
        self.assertEqual(first.result["title"], "标题")
        self.assertEqual([block["translated_text"] for block in first.result["blocks"]], ["第一段。", "第二段。"])
        self.assertEqual(call_model.call_count, 1)
        self.assertEqual(TranslationCache.objects.count(), 1)

        second, cached = ai_translate.start_job(self.user, self.story, "zh-Hans")
        self.assertTrue(cached)
        self.assertEqual(second.pk, first.pk)
        self.assertEqual(call_model.call_count, 1)

    @patch("apps.reader.ai_translate.ai_summary.call_model")
    def test_translation_rejects_unreadable_content_before_provider(self, call_model):
        self.story.story_content = "<p>[image]</p>"
        self.story.save()
        from apps.reader import ai_translate

        with self.assertRaises(ai_summary.AISummaryError):
            ai_translate.start_job(self.user, self.story, "zh-Hans")
        self.assertEqual(call_model.call_count, 0)
