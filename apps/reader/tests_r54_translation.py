"""R54: translation context, job binding and table-block contracts."""

import json
import zlib
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.utils import timezone

from apps.reader import ai_blocks, ai_summary, ai_translate
from apps.reader.models import MStory, TranslationJob, UserSubscription
from apps.rss_feeds.models import Feed


class TableBlockTests(TestCase):
    def story(self, body):
        return MStory(
            story_title="Table story",
            story_content_z=zlib.compress(body.encode("utf-8")),
            story_hash="r54-table",
        )

    def test_consecutive_rows_keep_header_and_span_metadata(self):
        blocks = ai_blocks.parse_blocks(self.story(
            "<p>Intro</p><table>"
            "<tr><th>Name</th><th>Value</th></tr>"
            "<tr><td colspan=\"2\">Merged</td></tr>"
            "<tr><td></td><td>Only value</td></tr>"
            "</table><p>After</p>"
        ))
        self.assertEqual([b["type"] for b in blocks], ["paragraph", "table_row", "table_row", "table_row", "paragraph"])
        self.assertEqual(blocks[1]["cells"], ["Name", "Value"])
        self.assertEqual(blocks[1]["header_cells"], [True, True])
        self.assertEqual(blocks[2]["cells"], ["Merged"])
        self.assertEqual(blocks[2]["colspans"], [2])
        self.assertEqual(blocks[3]["cells"], ["", "Only value"])
        self.assertEqual(blocks[3]["text"], " | Only value")

    def test_cell_links_and_images_use_the_protocol_filter(self):
        blocks = ai_blocks.parse_blocks(self.story(
            "<table><tr><td><a href=\"javascript:alert(1)\">bad</a>"
            "<a href=\"https://example.invalid/x\">good</a>"
            "<img src=\"data:image/png;base64,AAAA\"><img src=\"/img.png\" alt=\"ok\">"
            "</td></tr></table>"
        ))
        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0]["cells"], ["badgood"])
        self.assertEqual(blocks[0]["links"], [{"href": "https://example.invalid/x", "text": "good"}])
        self.assertEqual(blocks[0]["images"], [{"src": "/img.png", "alt": "ok"}])


class ValidationTests(TestCase):
    def test_table_translation_must_keep_the_cell_count(self):
        blocks = [{"id": "b1", "type": "table_row", "text": "A | B", "cells": ["A", "B"]}]
        self.assertEqual(ai_translate._valid_translations({"b1": "甲 | 乙"}, blocks), {"b1": "甲 | 乙"})
        self.assertEqual(ai_translate._valid_translations({"b1": "甲"}, blocks), {})
        self.assertEqual(ai_translate._valid_translations({"b1": "甲 | 乙 | 丙"}, blocks), {})

    def test_unknown_ids_and_blank_values_are_dropped(self):
        blocks = [{"id": "b1", "type": "paragraph", "text": "one"}]
        self.assertEqual(ai_translate._valid_translations({"b1": "  ", "b9": "x"}, blocks), {})
        self.assertEqual(ai_translate._valid_translations({"b1": "一"}, blocks), {"b1": "一"})


@override_settings(
    AI_ENABLED=True,
    AI_BASE_URL="http://example.invalid/v1",
    AI_MODEL="mock",
    AI_ALLOW_UNBOUNDED_BUDGET=True,
)
class JobBindingTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("r54translator", password="x")
        self.other = User.objects.create_user("r54other", password="x")
        self.feed = Feed.objects.create(feed_title="Feed", feed_address="http://example.invalid/feed")
        UserSubscription.objects.create(user=self.user, feed=self.feed, active=True)
        self.story = MStory.objects.create(
            story_feed_id=self.feed.pk,
            story_title="Title",
            story_content_z=zlib.compress(b"<p>This is a long enough article body for translation.</p>"),
            story_guid="r54-translate-story",
            story_date=timezone.now(),
        )

    def make_job(self, **overrides):
        result = overrides.pop("result", {
            "story_hash": self.story.story_hash,
            "source_version": "v",
            "target_language": "en",
            "blocks": [{"id": "b1", "type": "paragraph", "text": "one", "translated_text": ""}],
        })
        data = {
            "user": self.user,
            "story_hash": self.story.story_hash,
            "target_language": "en",
            "source_version": "v",
            "status": TranslationJob.STATUS_PENDING,
            "result": result,
        }
        data.update(overrides)
        return TranslationJob.objects.create(**data)

    def test_job_binding_rejects_owner_story_and_result_tampering(self):
        job = self.make_job()
        self.assertTrue(ai_translate.job_binding(job)[0])
        self.assertFalse(ai_translate.job_binding(job, user=self.other)[0])
        self.assertFalse(ai_translate.job_binding(job, story_hash="another-story")[0])
        self.assertFalse(ai_translate.job_binding(job, target_language="zh-Hans")[0])
        job.result = dict(job.result, story_hash="another-story")
        self.assertFalse(ai_translate.job_binding(job)[0])
        job.result = dict(job.result, story_hash=job.story_hash, source_version="stale")
        self.assertFalse(ai_translate.job_binding(job)[0])

    def test_retry_does_not_resurrect_a_finished_job(self):
        job = self.make_job(status=TranslationJob.STATUS_DONE)
        with patch("apps.reader.tasks.TaskAITranslation.delay") as delay:
            ai_translate.retry_job(job)
        delay.assert_not_called()
        job.refresh_from_db()
        self.assertEqual(job.status, TranslationJob.STATUS_DONE)

    @patch("apps.reader.ai_translate.ai_summary.call_model")
    def test_tampered_result_fails_closed_without_a_provider_call(self, call_model):
        job = self.make_job(result={
            "story_hash": "another-story",
            "source_version": "v",
            "target_language": "en",
            "blocks": [{"id": "b1", "type": "paragraph", "text": "one", "translated_text": ""}],
        })
        self.assertEqual(ai_translate.run_job(job.pk), "error")
        call_model.assert_not_called()
        job.refresh_from_db()
        self.assertEqual(job.status, TranslationJob.STATUS_ERROR)
        self.assertIn("story mismatch", job.error)

    @patch("apps.reader.ai_translate.ai_summary.call_model")
    def test_unreadable_story_fails_closed_without_a_provider_call(self, call_model):
        with patch.object(ai_translate, "SYNC_CHARS", 0), patch.object(ai_translate, "SYNC_BLOCKS", 0), \
                patch("apps.reader.tasks.TaskAITranslation.delay"):
            job, _cached = ai_translate.start_job(self.user, self.story, "en")
        UserSubscription.objects.filter(user=self.user).delete()
        self.assertEqual(ai_translate.run_job(job.pk), "error")
        call_model.assert_not_called()
        job.refresh_from_db()
        self.assertEqual(job.status, TranslationJob.STATUS_ERROR)
        self.assertIn("not readable", job.error)

    def test_retry_requires_current_story_access(self):
        version = ai_translate.source_version(self.story, "en")
        job = self.make_job(status=TranslationJob.STATUS_PARTIAL, source_version=version, result={
            "story_hash": self.story.story_hash,
            "source_version": version,
            "target_language": "en",
            "blocks": [{"id": "b1", "type": "paragraph", "text": "one", "translated_text": ""}],
        })
        UserSubscription.objects.filter(user=self.user).delete()
        with patch("apps.reader.tasks.TaskAITranslation.delay") as delay:
            ai_translate.retry_job(job)
        delay.assert_not_called()
        job.refresh_from_db()
        self.assertEqual(job.status, TranslationJob.STATUS_PARTIAL)

    def test_start_job_rejects_a_story_outside_the_owner_subscriptions(self):
        stranger = MStory.objects.create(
            story_feed_id=self.feed.pk + 999,
            story_title="Other",
            story_content_z=zlib.compress(b"<p>Another article body that is long enough.</p>"),
            story_guid="r54-stranger-story",
            story_date=timezone.now(),
        )
        with self.assertRaises(ai_summary.AISummaryError):
            ai_translate.start_job(self.user, stranger, "en")

    @patch("apps.reader.ai_translate.ai_summary.call_model")
    def test_retry_only_sends_the_missing_blocks(self, call_model):
        self.story.story_content_z = zlib.compress(
            b"<p>This is a long enough first paragraph for translation.</p>"
            b"<p>This is a long enough second paragraph for translation.</p>"
        )
        self.story.save(update_fields=["story_content_z"])
        call_model.side_effect = [
            json.dumps({"title": "标题", "blocks": [{"id": "b1", "text": "第一段。"}]}, ensure_ascii=False),
            json.dumps({"title": "标题", "blocks": [{"id": "b2", "text": "第二段。"}]}, ensure_ascii=False),
        ]
        job, _cached = ai_translate.start_job(self.user, self.story, "zh-Hans")
        job.refresh_from_db()
        self.assertEqual(job.status, TranslationJob.STATUS_PARTIAL)
        self.assertEqual(call_model.call_count, 1)

        with patch("apps.reader.tasks.TaskAITranslation.delay") as delay:
            ai_translate.retry_job(job)
            delay.assert_called_once_with(job.pk)
        self.assertEqual(ai_translate.run_job(job.pk), "done")
        self.assertEqual(call_model.call_count, 2)
        retry_prompt = call_model.call_args_list[1].args[0]
        self.assertIn('"id": "b2", "type"', retry_prompt)
        self.assertNotIn('"id": "b1", "type"', retry_prompt)
        job.refresh_from_db()
        self.assertEqual(job.status, TranslationJob.STATUS_DONE)
        self.assertEqual(job.result["blocks"][0]["translated_text"], "第一段。")
        self.assertEqual(job.result["blocks"][1]["translated_text"], "第二段。")

    @patch("apps.reader.tasks.TaskAITranslation.delay")
    def test_duplicate_active_requests_share_one_job(self, delay):
        with patch.object(ai_translate, "SYNC_CHARS", 0), patch.object(ai_translate, "SYNC_BLOCKS", 0):
            first, cached = ai_translate.start_job(self.user, self.story, "en")
            second, cached_second = ai_translate.start_job(self.user, self.story, "en")
        self.assertEqual(first.pk, second.pk)
        self.assertFalse(cached)
        self.assertFalse(cached_second)
        self.assertEqual(TranslationJob.objects.filter(user=self.user, story_hash=self.story.story_hash).count(), 1)
        self.assertEqual(delay.call_count, 1)

    def test_retry_rejects_a_result_from_another_story(self):
        job = self.make_job(status=TranslationJob.STATUS_PARTIAL, result={
            "story_hash": "another-story",
            "source_version": "v",
            "target_language": "en",
            "blocks": [{"id": "b1", "type": "paragraph", "text": "one", "translated_text": ""}],
        })
        with patch("apps.reader.tasks.TaskAITranslation.delay") as delay:
            ai_translate.retry_job(job)
        delay.assert_not_called()
        job.refresh_from_db()
        self.assertEqual(job.status, TranslationJob.STATUS_PARTIAL)
