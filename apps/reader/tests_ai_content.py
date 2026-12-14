"""R12: unusable story bodies are rejected before a paid model request."""

from types import SimpleNamespace

from django.test import SimpleTestCase

from apps.reader import ai_content, ai_summary


class ReadableBodyTests(SimpleTestCase):
    def story(self, title="", body="", compressed=None):
        return SimpleNamespace(
            story_title=title,
            story_content=body,
            story_content_z=compressed,
            story_hash="a" * 12,
            story_feed_id=1,
        )

    def test_empty_and_invisible_bodies_are_no_content(self):
        for body in ("", "   ", "\u00ad\u00ad\u00ad", "<p> </p>", "[image]"):
            with self.subTest(body=body):
                self.assertEqual(ai_content.readable_body(self.story(body=body))[1], ai_content.NO_CONTENT)

    def test_image_only_and_control_junk_are_rejected(self):
        self.assertEqual(
            ai_content.readable_body(self.story(body="[image] [photo]"))[1],
            ai_content.NO_CONTENT,
        )
        self.assertEqual(
            ai_content.readable_body(self.story(body="\x00\x01\x02\x03"))[1],
            ai_content.NO_CONTENT,
        )

    def test_short_title_is_not_a_body(self):
        text, status = ai_content.readable_body(self.story(title="AI", body="AI"))
        self.assertEqual(status, ai_content.INSUFFICIENT)
        self.assertEqual(text, "AI")

    def test_technical_text_is_not_mistaken_for_markup_or_placeholders(self):
        text = ai_content.normalize_text("<p>image recognition is useful; a &lt; b</p>")
        self.assertIn("image recognition", text)
        self.assertIn("a < b", text)

    def test_normal_chinese_and_emoji_text_is_usable(self):
        text, status = ai_content.readable_body(
            self.story(body="<p>日本央行今天宣布维持利率不变，并上调了通胀预期。</p>")
        )
        self.assertEqual(status, ai_content.OK)
        self.assertIn("日本央行", text)

    def test_build_prompt_rejects_before_the_provider(self):
        with self.assertRaises(ai_summary.AISummaryError) as caught:
            ai_summary.build_prompt(self.story(body="\u00ad"), style="brief")
        self.assertEqual(caught.exception.code, -1)
        self.assertTrue(caught.exception.message)

    def test_selection_distinguishes_empty_no_content_and_title_only(self):
        empty, counts, state = ai_content.classify_selection([])
        self.assertEqual(empty, [])
        self.assertEqual(state, ai_content.NO_NEW)
        self.assertEqual(counts["picked"], 0)

        image, counts, state = ai_content.classify_selection([
            {"feed_id": 1, "title": "A", "stories": [self.story(body="[image]")]},
        ])
        self.assertEqual(image, [])
        self.assertEqual(state, ai_content.NO_CONTENT)
        self.assertEqual(counts["no_content"], 1)

        copied, counts, state = ai_content.classify_selection([
            {"feed_id": 1, "title": "A", "stories": [
                self.story(title="A long headline that was copied into the body field", body="A long headline that was copied into the body field"),
            ]},
        ])
        self.assertEqual(copied, [])
        self.assertEqual(state, ai_content.TITLE_ONLY)
        self.assertEqual(counts["title_only"], 1)

    def test_one_readable_story_is_reported_as_thin(self):
        kept, counts, state = ai_content.classify_selection([
            {"feed_id": 1, "title": "A", "stories": [self.story(body="A real article body with enough words to summarize.")]},
        ])
        self.assertEqual(len(kept), 1)
        self.assertEqual(counts["readable"], 1)
        self.assertEqual(state, ai_content.ONE_VALID_STORY)
        self.assertTrue(ai_content.availability_message(state, counts))

    def test_filter_groups_drops_empty_stories_and_keeps_good_sources(self):
        good = self.story(body="A real article body with enough words to summarize.")
        empty = self.story(body="[image]")
        groups, skipped = ai_content.filter_groups([
            {"feed_id": 1, "title": "A", "stories": [good, empty]},
            {"feed_id": 2, "title": "B", "stories": [empty]},
        ])
        self.assertEqual(skipped, 2)
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0]["stories"], [good])
