from django.test import SimpleTestCase

from apps.reader.ai_content import strip_rich_markers
from apps.reader.templatetags.ai_rich import render_ai_text


class AIRenderTests(SimpleTestCase):
    def test_entity_brackets_become_marks(self):
        rendered = str(render_ai_text("[[ChatGPT Pro]] 发布了 [[GPT-5]]。"))
        self.assertIn('<mark class="NB-ai-entity">ChatGPT Pro</mark>', rendered)
        self.assertNotIn("[[", rendered)
        self.assertNotIn("]]", rendered)

    def test_numeric_entities_get_the_number_class(self):
        rendered = str(render_ai_text("规模达到 [[503亿美元]]。"))
        self.assertIn("NB-ai-entity-num", rendered)

    def test_unresolved_citations_do_not_render(self):
        rendered = str(render_ai_text("事实[[#abc123]]。"))
        self.assertNotIn("abc123", rendered)
        self.assertNotIn("[[", rendered)

    def test_model_html_is_escaped(self):
        rendered = str(render_ai_text('<script>alert(1)</script> & text'))
        self.assertNotIn("<script>", rendered)
        self.assertIn("&lt;script&gt;", rendered)

    def test_newlines_become_breaks(self):
        self.assertIn("<br>", str(render_ai_text("第一段\n第二段")))

    def test_notification_plain_text_strips_entity_and_citation_markers(self):
        plain = strip_rich_markers("[[上海市通信管理局]] 约谈 [[哔哩哔哩]]。[[#abc123]]")
        self.assertEqual(plain, "上海市通信管理局 约谈 哔哩哔哩。")

    def test_resolved_citation_links_to_its_story(self):
        rendered = str(render_ai_text(
            "事实[[#abc123]]。",
            {"abc123": {"title": "Source title", "permalink": "https://example.com/story"}},
        ))
        self.assertIn('href="https://example.com/story"', rendered)
        self.assertIn(">[1]</a>", rendered)
        self.assertNotIn("[[", rendered)

    def test_unresolved_citation_is_dropped_even_with_other_links(self):
        rendered = str(render_ai_text(
            "事实[[#missing]]。",
            {"abc123": {"title": "Source", "permalink": "https://example.com/story"}},
        ))
        self.assertNotIn("missing", rendered)
        self.assertNotIn("NB-ai-citation", rendered)
