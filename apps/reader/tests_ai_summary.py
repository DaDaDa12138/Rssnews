"""AI summary: prompt building, caching, and the endpoint contract."""

import json
import time
import zlib
from unittest.mock import patch

from django.contrib.auth.models import User
from django.conf import settings
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone

import redis

from apps.reader import ai_summary
from apps.reader.models import StorySummary, UserSubscription
from apps.rss_feeds.models import Feed, MStory


class BuildPromptTests(TestCase):
    def test_html_is_stripped_and_trimmed(self):
        class FakeStory:
            story_title = "<b>Hello</b> &amp; welcome"
            story_content = "<p>" + ("word " * 4000) + "</p>"
            story_content_z = None

        with override_settings(AI_MAX_INPUT_CHARS=100):
            prompt = ai_summary.build_prompt(FakeStory())

        self.assertIn("Hello & welcome", prompt)
        self.assertNotIn("<p>", prompt)
        self.assertLess(len(prompt), 200)

    def test_story_without_text_is_rejected(self):
        class EmptyStory:
            story_title = "Headline"
            story_content = "   "
            story_content_z = None

        with self.assertRaises(ai_summary.AISummaryError):
            ai_summary.build_prompt(EmptyStory())


@override_settings(AI_ENABLED=True, AI_BASE_URL="http://ai.invalid/v1", AI_API_KEY="k", AI_MODEL="test-model")
class SummarizeTests(TestCase):
    def setUp(self):
        ai_summary.forget_config()
        redis.Redis(connection_pool=settings.REDIS_POOL).set(
            settings.AI_WORKER_HEARTBEAT_KEY, "idle:%s" % time.time(), ex=180
        )

    def test_summary_is_cached_after_the_first_call(self):
        story = _FakeStory()
        with patch.object(ai_summary, "call_model", return_value="A short summary.") as call:
            first = ai_summary.summarize_story(story)
            second = ai_summary.summarize_story(story)

        self.assertEqual(first, "A short summary.")
        self.assertEqual(second, "A short summary.")
        self.assertEqual(call.call_count, 1)
        self.assertEqual(StorySummary.objects.filter(story_hash=story.story_hash).count(), 1)

    def test_model_markdown_is_removed_from_stored_text(self):
        story = _FakeStory()
        with patch.object(ai_summary, "call_model", return_value="## Heading\n**bold** claim"):
            summary = ai_summary.summarize_story(story)

        self.assertEqual(summary, "Heading\nbold claim")

    def test_refresh_calls_the_model_again(self):
        story = _FakeStory()
        with patch.object(ai_summary, "call_model", return_value="First."):
            ai_summary.summarize_story(story)
        with patch.object(ai_summary, "call_model", return_value="Second.") as call:
            refreshed = ai_summary.summarize_story(story, refresh=True)

        self.assertEqual(refreshed, "Second.")
        self.assertEqual(call.call_count, 1)
        self.assertEqual(StorySummary.objects.get(story_hash=story.story_hash).summary, "Second.")

    def test_upstream_failure_leaves_no_row(self):
        story = _FakeStory()
        with patch.object(ai_summary, "call_model", side_effect=ai_summary.AISummaryError(-1, "boom")):
            with self.assertRaises(ai_summary.AISummaryError):
                ai_summary.summarize_story(story)

        self.assertFalse(StorySummary.objects.filter(story_hash=story.story_hash).exists())


class _CompressedStory:
    story_hash = "1:compressed"
    story_title = "A compressed headline"
    story_content = None
    story_content_z = zlib.compress(
        ("<p>" + "the body lives in the z column. " * 20 + "</p>").encode("utf-8")
    )


class _FakeStory:
    story_hash = "1:abcdef"
    story_title = "A headline worth summarizing"
    story_content = "<p>" + ("sentence. " * 40) + "</p>"
    story_content_z = None


class CompressedBodyTests(TestCase):
    """Bodies normally live in story_content_z; decoding that blob as text is noise."""

    def test_story_html_decompresses_the_z_column(self):
        html_body = ai_summary.story_html(_CompressedStory())
        self.assertIn("the body lives in the z column", html_body)
        self.assertNotIn("\\x", html_body)

    def test_prompt_carries_the_real_body(self):
        prompt = ai_summary.build_prompt(_CompressedStory())
        self.assertIn("the body lives in the z column", prompt)
        self.assertIn("A compressed headline", prompt)

    def test_story_html_survives_a_corrupt_blob(self):
        class _Broken(_CompressedStory):
            story_content_z = b"not zlib at all"

        self.assertEqual(ai_summary.story_html(_Broken()), "")


class SummaryStyleTests(TestCase):
    def test_each_style_asks_for_a_different_length(self):
        story = _FakeStory()
        prompts = {style: ai_summary.build_prompt(story, style) for style in ai_summary.MAX_STYLES}
        self.assertEqual(len(set(prompts.values())), 3)
        self.assertIn("one sentence", prompts["short"])
        self.assertIn("in depth", prompts["detailed"])

    def test_each_style_gets_its_own_system_prompt(self):
        self.assertEqual(len(set(ai_summary.SYSTEM_PROMPTS.values())), 3)
        self.assertIn("single sentence", ai_summary.SYSTEM_PROMPTS["short"])
        self.assertIn("6 to 10 sentences", ai_summary.SYSTEM_PROMPTS["detailed"])

    @override_settings(AI_ENABLED=True, AI_BASE_URL="http://ai.invalid/v1", AI_API_KEY="k", AI_MODEL="m")
    def test_lengths_are_cached_apart(self):
        story = _FakeStory()
        with patch.object(ai_summary, "call_model", side_effect=lambda prompt, system=None, style=None: "text-" + str(len(prompt))) as call:
            short = ai_summary.summarize_story(story, "short")
            detailed = ai_summary.summarize_story(story, "detailed")
            short_again = ai_summary.summarize_story(story, "short")

        self.assertNotEqual(short, detailed)
        self.assertEqual(short, short_again)
        self.assertEqual(call.call_count, 2)
        self.assertEqual(StorySummary.objects.filter(story_hash=story.story_hash).count(), 2)

    @override_settings(AI_ENABLED=True, AI_BASE_URL="http://ai.invalid/v1", AI_API_KEY="k", AI_MODEL="m")
    def test_unknown_style_falls_back_to_brief(self):
        story = _FakeStory()
        with patch.object(ai_summary, "call_model", return_value="x"):
            ai_summary.summarize_story(story, "novella")
        self.assertEqual(StorySummary.objects.get(story_hash=story.story_hash).style, "brief")

    @override_settings(AI_ENABLED=True, AI_BASE_URL="http://ai.invalid/v1", AI_API_KEY="k", AI_MODEL="m")
    def test_regenerating_one_length_keeps_the_other(self):
        story = _FakeStory()
        with patch.object(ai_summary, "call_model", return_value="short v1"):
            ai_summary.summarize_story(story, "short")
        with patch.object(ai_summary, "call_model", return_value="detailed v1"):
            ai_summary.summarize_story(story, "detailed")
        with patch.object(ai_summary, "call_model", return_value="short v2"):
            ai_summary.summarize_story(story, "short", refresh=True)

        self.assertEqual(
            StorySummary.objects.get(story_hash=story.story_hash, style="short").summary, "short v2"
        )
        self.assertEqual(
            StorySummary.objects.get(story_hash=story.story_hash, style="detailed").summary, "detailed v1"
        )


class BriefPromptTests(TestCase):
    def test_stories_without_a_body_are_skipped(self):
        class _Empty(_FakeStory):
            story_hash = "1:empty"
            story_title = "Only a headline here"
            story_content = ""
            story_content_z = None

        prompt = ai_summary.build_brief_prompt([_CompressedStory(), _Empty()])
        self.assertIn("the body lives in the z column", prompt)
        self.assertNotIn("Only a headline here", prompt)

    def test_a_brief_with_no_bodies_is_an_error(self):
        class _Empty(_FakeStory):
            story_content = ""
            story_content_z = None

        with self.assertRaises(ai_summary.AISummaryError):
            ai_summary.build_brief_prompt([_Empty()])


class BriefGroupingTests(TestCase):
    class _Story:
        def __init__(self, feed_id, title, body):
            self.story_feed_id = feed_id
            self.story_hash = f"1:{title}"
            self.story_title = title
            self.story_content = body
            self.story_content_z = None

    def test_stories_are_grouped_under_their_source(self):
        stories = [
            self._Story(1, "A one", "<p>" + "alpha " * 20 + "</p>"),
            self._Story(2, "B one", "<p>" + "beta " * 20 + "</p>"),
            self._Story(1, "A two", "<p>" + "gamma " * 20 + "</p>"),
        ]
        prompt = ai_summary.build_brief_prompt(stories, feed_titles={1: "Alpha Feed", 2: "Beta Feed"})
        self.assertIn("## Alpha Feed", prompt)
        self.assertIn("## Beta Feed", prompt)
        # The two Alpha stories stay together, in arrival order.
        self.assertLess(prompt.index("A one"), prompt.index("A two"))
        self.assertLess(prompt.index("A two"), prompt.index("## Beta Feed"))

    def test_unknown_source_still_gets_a_heading(self):
        prompt = ai_summary.build_brief_prompt(
            [self._Story(9, "Orphan", "<p>" + "body " * 20 + "</p>")], feed_titles={}
        )
        self.assertIn("## Unknown source", prompt)

    def test_detailed_style_asks_for_bullets(self):
        self.assertIn("bullet", ai_summary.SYSTEM_PROMPTS["detailed"])
        self.assertNotIn("bullet", ai_summary.SYSTEM_PROMPTS["short"])


class UsageCounterTests(TestCase):
    @override_settings(AI_ENABLED=True, AI_BASE_URL="http://ai.invalid/v1", AI_API_KEY="k", AI_MODEL="m")
    def test_a_successful_call_is_counted(self):
        from apps.reader.models import AIUsage

        class _Response:
            status_code = 200

            @staticmethod
            def json():
                return {
                    "choices": [{"message": {"content": "a summary"}}],
                    "usage": {"prompt_tokens": 120, "completion_tokens": 30, "total_tokens": 150},
                }

        with patch.object(ai_summary.requests, "post", return_value=_Response()):
            ai_summary.call_model("prompt", style="detailed")

        row = AIUsage.objects.get(style="detailed")
        self.assertEqual(row.calls, 1)
        self.assertEqual(row.prompt_tokens, 120)
        self.assertEqual(row.completion_tokens, 30)
        self.assertEqual(row.tokens, 150)

    @override_settings(AI_ENABLED=True, AI_BASE_URL="http://ai.invalid/v1", AI_API_KEY="k", AI_MODEL="m")
    def test_tokens_are_estimated_when_the_gateway_omits_usage(self):
        from apps.reader.models import AIUsage

        class _Response:
            status_code = 200

            @staticmethod
            def json():
                return {"choices": [{"message": {"content": "x" * 100}}]}

        with patch.object(ai_summary.requests, "post", return_value=_Response()):
            ai_summary.call_model("p" * 400, style="short")

        row = AIUsage.objects.get(style="short")
        self.assertEqual(row.prompt_tokens, 100)
        self.assertEqual(row.completion_tokens, 50)

    @override_settings(AI_ENABLED=True, AI_BASE_URL="http://ai.invalid/v1", AI_API_KEY="k", AI_MODEL="m")
    def test_a_failed_call_counts_an_error(self):
        import requests as requests_lib

        from apps.reader.models import AIUsage

        with patch.object(ai_summary.requests, "post", side_effect=requests_lib.ConnectionError("nope")):
            with self.assertRaises(ai_summary.AISummaryError):
                ai_summary.call_model("prompt", style="brief")

        row = AIUsage.objects.get(style="brief")
        self.assertEqual(row.errors, 1)
        self.assertEqual(row.calls, 0)

    def test_prompts_ask_for_bracketed_entities(self):
        for style, prompt in ai_summary.SYSTEM_PROMPTS.items():
            self.assertIn("[[", prompt, style)
        self.assertIn("[[", ai_summary.BRIEF_SYSTEM_PROMPT)


class ReasoningBudgetTests(TestCase):
    """Reasoning models spend max_tokens on their thinking before they write anything.

    With a budget tuned for the answer alone they stop at finish_reason=length with an
    empty content field. That used to surface as "the AI endpoint returned an empty
    summary"; call_model now retries once with a bigger budget.
    """

    class _Empty:
        status_code = 200

        @staticmethod
        def json():
            return {
                "choices": [{"message": {"content": "", "reasoning_content": "hmm"}, "finish_reason": "length"}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 400,
                          "completion_tokens_details": {"reasoning_tokens": 400}},
            }

    class _Full:
        status_code = 200

        @staticmethod
        def json():
            return {
                "choices": [{"message": {"content": "a real summary"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 120},
            }

    @override_settings(AI_ENABLED=True, AI_BASE_URL="http://ai.invalid/v1", AI_API_KEY="k",
                       AI_MODEL="m", AI_MAX_TOKENS=400)
    def test_a_reasoning_only_answer_is_retried_with_a_bigger_budget(self):
        with patch.object(ai_summary.requests, "post", side_effect=[self._Empty(), self._Full()]) as post:
            text = ai_summary.call_model("prompt", style="detailed")

        self.assertEqual(text, "a real summary")
        self.assertEqual(post.call_count, 2)
        first = post.call_args_list[0].kwargs["json"]["max_tokens"]
        second = post.call_args_list[1].kwargs["json"]["max_tokens"]
        self.assertEqual(first, 400)
        self.assertEqual(second, 1600)

    @override_settings(AI_ENABLED=True, AI_BASE_URL="http://ai.invalid/v1", AI_API_KEY="k",
                       AI_MODEL="m", AI_MAX_TOKENS=400)
    def test_two_empty_reasoning_answers_raise_a_budget_error(self):
        with patch.object(ai_summary.requests, "post", side_effect=[self._Empty(), self._Empty()]):
            with self.assertRaises(ai_summary.AISummaryError) as caught:
                ai_summary.call_model("prompt", style="detailed")

        self.assertIn("reasoning", str(caught.exception))

    @override_settings(AI_ENABLED=True, AI_BASE_URL="http://ai.invalid/v1", AI_API_KEY="k", AI_MODEL="m")
    def test_an_empty_answer_without_reasoning_keeps_the_plain_error(self):
        class _Blank:
            status_code = 200

            @staticmethod
            def json():
                return {"choices": [{"message": {"content": ""}, "finish_reason": "stop"}]}

        with patch.object(ai_summary.requests, "post", return_value=_Blank()):
            with self.assertRaises(ai_summary.AISummaryError) as caught:
                ai_summary.call_model("prompt", style="detailed")

        self.assertIn("empty summary", str(caught.exception))


class FakeStreamResponse:
    """Just enough of a requests response for stream_model: context manager + lines."""

    def __init__(self, lines, status_code=200):
        self.lines = lines
        self.status_code = status_code
        self.text = ""

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def iter_lines(self, decode_unicode=False):
        for line in self.lines:
            yield line.encode("utf-8")


@override_settings(AI_ENABLED=True, AI_BASE_URL="http://ai.invalid/v1", AI_API_KEY="k", AI_MODEL="m")
class StreamModelTests(TestCase):
    def test_deltas_are_yielded_in_order(self):
        lines = [
            'data: {"choices": [{"delta": {"content": "Hel"}}]}',
            "",
            'data: {"choices": [{"delta": {"content": "lo"}}]}',
            "",
            "data: [DONE]",
        ]
        response = FakeStreamResponse(lines)
        with patch.object(ai_summary.requests, "post", return_value=response):
            pieces = list(ai_summary.stream_model("prompt", style="brief"))
        self.assertEqual(pieces, ["Hel", "lo"])

    def test_usage_from_the_last_chunk_is_recorded(self):
        from apps.reader.models import AIUsage

        lines = [
            'data: {"choices": [{"delta": {"content": "ok"}}]}',
            "",
            'data: {"choices": [], "usage": {"prompt_tokens": 40, "completion_tokens": 10}}',
            "",
            "data: [DONE]",
        ]
        response = FakeStreamResponse(lines)
        with patch.object(ai_summary.requests, "post", return_value=response):
            list(ai_summary.stream_model("prompt", style="brief"))

        row = AIUsage.objects.get(style="brief")
        self.assertEqual(row.calls, 1)
        self.assertEqual(row.prompt_tokens, 40)
        self.assertEqual(row.completion_tokens, 10)

    def test_an_upstream_error_raises(self):
        response = FakeStreamResponse([], status_code=500)
        with patch.object(ai_summary.requests, "post", return_value=response):
            with self.assertRaises(ai_summary.AISummaryError):
                list(ai_summary.stream_model("prompt", style="brief"))


class ParseDigestTests(TestCase):
    def test_a_shortened_source_label_still_matches(self):
        bullets, lines = ai_summary.parse_digest(
            "• 连更：《傲慢与偏见》三集\n人人影视：一句话来源摘要\n",
            ["人人影视-今日播出", "其他源"],
        )
        self.assertEqual(bullets[0]["label"], "连更")
        self.assertEqual(lines["人人影视-今日播出"], "一句话来源摘要")

    def test_an_unknown_label_is_kept_as_its_own_line(self):
        _bullets, lines = ai_summary.parse_digest("某站：一句话\n", ["别的源"])
        self.assertEqual(lines["某站"], "一句话")

    def test_a_line_without_a_colon_is_ignored(self):
        _bullets, lines = ai_summary.parse_digest("just prose without a label\n", ["源"])
        self.assertEqual(lines, {})

    def test_an_incomplete_citation_fragment_is_removed(self):
        bullets, _lines = ai_summary.parse_digest(
            "• Rates held [[#story-a]]\n• Output stopped mid-citation [[#story-b:\n",
            ["源"],
            {"story-a", "story-b"},
        )
        self.assertEqual(bullets[0]["sources"], ["story-a"])
        self.assertNotIn("[[", bullets[1]["text"])
        self.assertEqual(bullets[1]["text"], "Output stopped mid-citation")

class CacheIdentityTests(TestCase):
    @override_settings(
        AI_ENABLED=True, AI_BASE_URL="http://ai.invalid/v1",
        AI_API_KEY="k", AI_MODEL="model-a",
    )
    def test_cache_identity_tracks_model_and_prompt_version(self):
        ai_summary.forget_config()
        first = ai_summary.cache_identity()
        self.assertEqual(first["model"], "model-a")
        self.assertEqual(first["prompt_version"], ai_summary.DIGEST_PROMPT_VERSION)
        self.assertNotIn("k", first.values())
        with override_settings(AI_MODEL="model-b"):
            ai_summary.forget_config()
            second = ai_summary.cache_identity()
        self.assertNotEqual(first, second)
        self.assertNotEqual(
            ai_summary.digest_key([1], 24, None, None, {"identity": first}),
            ai_summary.digest_key([1], 24, None, None, {"identity": second}),
        )

@override_settings(
    AI_ENABLED=True, AI_BASE_URL="http://ai.invalid/v1",
    AI_API_KEY="k", AI_MODEL="test-model",
)
class SummarizeEndpointTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("summary-reader", password="pw")
        self.feed = Feed.objects.create(
            feed_address="http://summary.example.com/feed", feed_title="Summary feed"
        )
        self.feed_id = self.feed.pk
        UserSubscription.objects.create(user=self.user, feed_id=self.feed_id, active=True)
        self.story = MStory.objects.create(
            story_feed_id=self.feed_id,
            story_guid="summary-test",
            story_title="A real row",
            story_permalink="https://example.com/story",
            story_date=timezone.now(),
            story_content_z=zlib.compress(b"<p>Body text for the summary.</p>"),
        )
        self.client.force_login(self.user)

    @patch("apps.reader.views.ai.ai_summary.summarize_story", return_value="Short.")
    def test_endpoint_uses_story_feed_id(self, summarize):
        response = self.client.post(
            "/reader/ai/summarize/",
            data=json.dumps({"story_hash": self.story.story_hash, "style": "brief"}),
            content_type="application/json",
            HTTP_USER_AGENT="Mozilla/5.0 (summary test)",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["code"], 1)
        self.assertEqual(response.json()["summary"], "Short.")
        summarize.assert_called_once()


class DigestDepthPromptTests(SimpleTestCase):
    def test_each_depth_gets_a_distinct_overview_prompt(self):
        self.assertEqual(
            ai_summary._digest_system_prompt("fast"),
            ai_summary.FAST_DIGEST_SYSTEM_PROMPT,
        )
        self.assertEqual(
            ai_summary._digest_system_prompt("standard"),
            ai_summary.DIGEST_SYSTEM_PROMPT,
        )
        self.assertEqual(
            ai_summary._digest_system_prompt("detailed"),
            ai_summary.DETAILED_DIGEST_SYSTEM_PROMPT,
        )
        self.assertIn("two sentences", ai_summary.DETAILED_DIGEST_SYSTEM_PROMPT)
        self.assertIn("under 220 words", ai_summary.DETAILED_DIGEST_SYSTEM_PROMPT)

    def test_detailed_merge_uses_its_own_prompt(self):
        self.assertEqual(
            ai_summary._digest_system_prompt("detailed", merge=True),
            ai_summary.DETAILED_DIGEST_MERGE_SYSTEM_PROMPT,
        )
        self.assertEqual(
            ai_summary._digest_system_prompt("standard", merge=True),
            ai_summary.DIGEST_MERGE_SYSTEM_PROMPT,
        )
