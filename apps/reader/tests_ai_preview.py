"""R13: previewing a digest never calls the provider."""

import json

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.reader.models import AIProviderAttempt, MStory, UserSubscription
from apps.profile.models import Profile
from apps.rss_feeds.models import Feed


@override_settings(
    AI_ENABLED=True,
    AI_BASE_URL="http://example.invalid/v1",
    AI_MODEL="mock",
    AI_ALLOW_UNBOUNDED_BUDGET=True,
)
class DigestPreviewTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("preview", password="x")
        self.feed = Feed.objects.create(feed_title="Preview", feed_address="http://example.invalid/feed")
        UserSubscription.objects.create(user=self.user, feed=self.feed, active=True)
        MStory.objects.create(
            story_feed_id=self.feed.pk,
            story_title="A story",
            story_content="<p>Enough readable text for a preview to count.</p>",
            story_guid="preview-story",
            story_date=timezone.now(),
        )
        Profile.objects.filter(user=self.user).update(preferences='{"language": "zh-hans"}')
        self.client.force_login(self.user)

    def test_preview_reports_counts_and_makes_no_attempt(self):
        response = self.client.post(
            reverse("ai-digest-preview"),
            data=json.dumps({"feed_ids": [self.feed.pk], "window_hours": 24,
                             "options": {"language": "", "source_language": "all"}}),
            content_type="application/json",
            HTTP_USER_AGENT="Mozilla/5.0",
        )
        self.assertEqual(response.status_code, 200)
        payload = json.loads(response.content)
        self.assertEqual(payload["code"], 1)
        self.assertEqual(payload["total"], 1)
        self.assertEqual(payload["output_language"], "zh-Hans")
        self.assertEqual(AIProviderAttempt.objects.count(), 0)

    @override_settings(AI_ENABLED=False)
    def test_preview_works_without_ai_configuration(self):
        response = self.client.post(
            reverse("ai-digest-preview"),
            data=json.dumps({"feed_ids": [self.feed.pk], "window_hours": 24,
                             "options": {"language": "", "source_languages": ["zh", "en"]}}),
            content_type="application/json",
            HTTP_USER_AGENT="Mozilla/5.0",
        )
        payload = json.loads(response.content)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(payload["code"], 1)
        self.assertEqual(payload["total"], 1)
        self.assertEqual(payload["source_languages"], ["zh", "en"])
        self.assertEqual(AIProviderAttempt.objects.count(), 0)

    def test_preview_skips_image_only_stories_and_reports_them(self):
        MStory.objects.create(
            story_feed_id=self.feed.pk,
            story_title="[图片] 12-13 06:50",
            story_content='<p><img src="https://example.invalid/x.jpg" alt="image"></p>',
            story_guid="preview-image-only",
            story_date=timezone.now(),
        )
        response = self.client.post(
            reverse("ai-digest-preview"),
            data=json.dumps({"feed_ids": [self.feed.pk], "window_hours": 24,
                             "options": {"language": "", "source_languages": ["zh", "en"]}}),
            content_type="application/json",
            HTTP_USER_AGENT="Mozilla/5.0",
        )
        payload = json.loads(response.content)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(payload["code"], 1)
        self.assertEqual(payload["total"], 1)
        self.assertEqual(payload["no_content_count"], 1)
        self.assertEqual([row["title"] for row in payload["sample"]], ["A story"])
        self.assertEqual(AIProviderAttempt.objects.count(), 0)

    def _preview_items(self, preview_payload, **extra):
        body = {"preview_token": preview_payload["preview_token"],
                "manifest_key": preview_payload["manifest_key"]}
        body.update(extra)
        return json.loads(self.client.post(
            reverse("ai-digest-preview-items"), data=json.dumps(body),
            content_type="application/json", HTTP_USER_AGENT="Mozilla/5.0").content)

    def test_preview_items_lists_every_story_with_paging_without_spending_token(self):
        for index in range(26):
            MStory.objects.create(
                story_feed_id=self.feed.pk,
                story_title="Story %d" % index,
                story_content="<p>Readable paragraph %d with enough words for the model.</p>" % index,
                story_guid="preview-page-%d" % index,
                story_date=timezone.now(),
            )
        preview = json.loads(self.client.post(
            reverse("ai-digest-preview"),
            data=json.dumps({"feed_ids": [self.feed.pk], "window_hours": 24,
                             "options": {"language": "", "source_languages": ["zh", "en"]}}),
            content_type="application/json", HTTP_USER_AGENT="Mozilla/5.0").content)
        self.assertEqual(preview["code"], 1)
        token = preview["preview_token"]
        first = self._preview_items(preview)
        self.assertEqual(first["code"], 1)
        self.assertEqual(first["unfiltered_total"], 27)
        self.assertEqual(first["page_count"], 2)
        self.assertEqual(len(first["items"]), 25)
        self.assertTrue(all("AI summary: not generated yet" not in json.dumps(item) for item in first["items"]))
        self.assertIn("title", first["items"][0])
        self.assertIn("source_excerpt", first["items"][0])
        self.assertIn("input_kind", first["items"][0])
        self.assertIn("reason", first["items"][0])
        second = self._preview_items(preview, page=2)
        self.assertEqual(second["page"], 2)
        self.assertEqual(len(second["items"]), 2)
        self.assertEqual(second["preview_token"], token)
        # Read-only paging leaves the token valid for another read and for generation.
        self.assertEqual(self._preview_items(preview)["code"], 1)
        self.assertEqual(AIProviderAttempt.objects.count(), 0)

    def test_preview_items_filter_search_and_token_scope(self):
        MStory.objects.create(
            story_feed_id=self.feed.pk,
            story_title="Image only",
            story_content='<p><img src="https://example.invalid/x.jpg" alt="image"></p>',
            story_guid="preview-items-image",
            story_date=timezone.now(),
        )
        preview = json.loads(self.client.post(
            reverse("ai-digest-preview"),
            data=json.dumps({"feed_ids": [self.feed.pk], "window_hours": 24,
                             "options": {"language": "", "source_languages": ["zh", "en"]}}),
            content_type="application/json", HTTP_USER_AGENT="Mozilla/5.0").content)
        skipped = self._preview_items(preview, filter="no_content")
        self.assertEqual(skipped["total"], 1)
        self.assertEqual(skipped["items"][0]["title"], "Image only")
        self.assertFalse(skipped["items"][0]["selected"])
        self.assertEqual(skipped["items"][0]["reason"], "no_content")
        found = self._preview_items(preview, query="enough readable")
        self.assertEqual(found["total"], 1)
        self.assertEqual(found["items"][0]["title"], "A story")

        changed = self._preview_items(preview, manifest_key="another-selection")
        self.assertEqual(changed["code"], -1)
        self.assertEqual(changed["error_code"], "preview_changed")

        stranger = User.objects.create_user("preview-stranger", password="x")
        self.client.force_login(stranger)
        foreign = self._preview_items(preview)
        self.assertEqual(foreign["code"], -1)
        self.assertEqual(foreign["error_code"], "preview_expired")
        self.assertEqual(AIProviderAttempt.objects.count(), 0)
