"""Regression tests for the story HTML hardening added in R01."""

from django.test import SimpleTestCase

from utils.bluesky_fetcher import build_embed_html
from utils.story_functions import strip_dangerous_urls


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
