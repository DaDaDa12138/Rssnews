"""Regression tests for the story HTML hardening added in R01."""

from django.test import SimpleTestCase

from utils.bluesky_fetcher import build_embed_html
from utils.story_functions import sanitize_story_html, strip_dangerous_urls


class DangerousUrlTests(SimpleTestCase):
    def test_javascript_href_is_removed(self):
        self.assertEqual(
            strip_dangerous_urls('<p>ok</p><a href="javascript:alert(1)">x</a>'),
            "<p>ok</p><a>x</a>",
        )

    def test_entity_encoded_scheme_is_removed(self):
        self.assertNotIn(
            "javascript", strip_dangerous_urls('<a href="jav&#x09;ascript:alert(1)">x</a>')
        )

    def test_svg_xlink_href_is_removed(self):
        cleaned = strip_dangerous_urls(
            '<svg><a xlink:href="javascript:alert(1)"><text>x</text></a></svg>'
        )
        self.assertNotIn("javascript", cleaned)

    def test_data_image_is_kept(self):
        content = '<img src="data:image/png;base64,AAAA">'
        self.assertEqual(strip_dangerous_urls(content), content)

    def test_data_html_is_removed(self):
        self.assertEqual(
            strip_dangerous_urls('<img src="data:text/html;base64,AAAA">'), "<img>"
        )

    def test_srcdoc_is_removed(self):
        self.assertEqual(
            strip_dangerous_urls('<iframe srcdoc="<script>alert(1)</script>"></iframe>'),
            "<iframe></iframe>",
        )

    def test_srcset_with_script_scheme_is_removed(self):
        cleaned = strip_dangerous_urls(
            '<img srcset="https://a/1.jpg 1x, javascript:alert(1) 2x">'
        )
        self.assertNotIn("javascript", cleaned)

    def test_safe_markup_is_returned_byte_identical(self):
        content = '<p>a &amp; b</p><a href="https://example.com/x?a=1&amp;b=2">safe</a>'
        self.assertIs(strip_dangerous_urls(content), content)

    def test_plain_text_is_untouched(self):
        self.assertEqual(strip_dangerous_urls("no markup here"), "no markup here")


class BlueskyEmbedTests(SimpleTestCase):
    def test_alt_text_cannot_break_out_of_the_attribute(self):
        html = build_embed_html(
            {
                "embed": {
                    "$type": "app.bsky.embed.images#view",
                    "images": [{"fullsize": "https://cdn/1.jpg", "alt": 'a" onerror="alert(1)'}],
                }
            }
        )
        self.assertNotIn('onerror="alert(1)"', html)
        self.assertIn("&quot;", html)

    def test_non_http_media_url_is_dropped(self):
        html = build_embed_html(
            {
                "embed": {
                    "$type": "app.bsky.embed.images#view",
                    "images": [{"fullsize": "javascript:alert(1)", "alt": ""}],
                }
            }
        )
        self.assertEqual(html, "")


class HistoricalHtmlSanitizerTests(SimpleTestCase):
    """Rows written before R01 never went through pre_process_story."""

    def test_script_and_handlers_are_removed(self):
        cleaned = sanitize_story_html(
            '<p onclick="alert(1)">safe</p><script>alert(2)</script>'
            '<img src=x onerror="alert(3)">'
        )
        self.assertNotIn("<script", cleaned)
        self.assertNotIn("onclick", cleaned)
        self.assertNotIn("onerror", cleaned)
        self.assertIn("<p>safe</p>", cleaned)

    def test_javascript_urls_are_removed_after_sanitizing(self):
        cleaned = sanitize_story_html('<a href="javascript:alert(1)">go</a>')
        self.assertNotIn("javascript", cleaned)
        self.assertIn("go", cleaned)

    def test_reading_structure_is_preserved(self):
        content = (
            "<table><tr><td>cell</td></tr></table>"
            "<pre><code>x = 1 &lt; 2</code></pre>"
            '<p><a href="https://example.com/a">link</a></p>'
        )
        cleaned = sanitize_story_html(content)
        for fragment in ("<table>", "<td>cell</td>", "<pre>", "<code>", "example.com/a"):
            self.assertIn(fragment, cleaned)

    def test_safe_markup_is_idempotent(self):
        content = '<p>a &amp; b</p><a href="https://example.com/x">safe</a>'
        self.assertEqual(sanitize_story_html(content), sanitize_story_html(sanitize_story_html(content)))
