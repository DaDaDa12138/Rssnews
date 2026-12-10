"""R02-H: digest citations must point at stories the model actually received."""

from django.test import SimpleTestCase

from apps.reader.ai_summary import _digest_item_line, parse_digest


class FakeStory:
    def __init__(self, story_hash, title="A story"):
        self.story_hash = story_hash
        self.story_title = title
        self.story_content = "<p>body</p>"


class CitationTests(SimpleTestCase):
    def test_prompt_lines_carry_the_story_id(self):
        line = _digest_item_line(FakeStory("abc123", "Title"))
        self.assertIn("[[#abc123]]", line)

    def test_valid_citations_are_kept(self):
        text = "• 政策：央行维持利率 [[#abc123,#def456]]\nSource: line"
        bullets, _lines = parse_digest(text, ["Source"], {"abc123", "def456"})
        self.assertEqual(bullets[0]["sources"], ["abc123", "def456"])
        self.assertNotIn("[[#", bullets[0]["text"])

    def test_invented_citations_are_dropped(self):
        text = "• 政策：央行维持利率 [[#abc123,#notmine]]"
        bullets, _lines = parse_digest(text, [], {"abc123"})
        self.assertEqual(bullets[0]["sources"], ["abc123"])

    def test_citation_block_is_removed_when_nothing_matches(self):
        text = "• 政策：央行维持利率 [[#invented]]"
        bullets, _lines = parse_digest(text, [], {"abc123"})
        self.assertNotIn("sources", bullets[0])
        self.assertNotIn("invented", bullets[0]["text"])
