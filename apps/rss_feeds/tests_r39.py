import json
import os
import stat
import tempfile
import zlib
from types import SimpleNamespace
from unittest import mock

from django.core.cache import cache
from django.test import SimpleTestCase

from apps.rss_feeds import feed_diagnostics
from utils import feed_parser_adapter


SAMPLE_RSS = b"""<?xml version="1.0"?>
<rss version="2.0"><channel><title>Test Feed</title><link>https://example.com/</link>
<description>Desc</description><item><title>Item One</title>
<link>https://example.com/a</link><guid>g1</guid><description>Hello <b>world</b></description>
<pubDate>Mon, 01 Jan 2024 00:00:00 GMT</pubDate></item></channel></rss>"""

RUST_PAYLOAD = {
    "schema": "newsblur.feed_core.v1",
    "ok": True,
    "feed_type": "rss2",
    "feed": {
        "version": "rss2",
        "title": "Test Feed",
        "link": "https://example.com/",
        "description": "Desc",
        "icon": None,
        "logo": None,
        "links": [{"rel": None, "type": None, "href": "https://example.com/", "title": None}],
        "entries": [
            {
                "id": "g1",
                "guid": "g1",
                "link": "https://example.com/a",
                "links": [{"rel": None, "type": None, "href": "https://example.com/a", "title": None}],
                "title": "Item One",
                "summary": "Hello <b>world</b>",
                "summary_detail": {"type": "text/html", "value": "Hello <b>world</b>"},
                "content": [],
                "published": "2024-01-01T00:00:00Z",
                "updated": "2024-01-01T00:00:00Z",
                "author": None,
                "authors": [],
                "credit": None,
                "media_content": [],
            }
        ],
    },
    "stats": {"input_bytes": len(SAMPLE_RSS), "decompressed_bytes": len(SAMPLE_RSS), "entries": 1,
              "entries_truncated": False, "max_depth": 5},
}


def fake_binary(payload):
    handle = tempfile.NamedTemporaryFile("w", delete=False)
    handle.write("#!/bin/sh\ncat >/dev/null\n")
    handle.write("printf '%s\\n' " + json.dumps(json.dumps(payload)))
    handle.write("\n")
    handle.close()
    os.chmod(handle.name, stat.S_IRWXU)
    return handle.name


class R39ParserAdapterTests(SimpleTestCase):
    def setUp(self):
        self.binary = fake_binary(RUST_PAYLOAD)
        self.addCleanup(lambda: os.path.exists(self.binary) and os.unlink(self.binary))
        cache.delete(feed_diagnostics.parser_cache_key(1))

    def _env(self, mode, allowlist="1"):
        return {
            "RSSNEWS_FEED_PARSER_MODE": mode,
            "RSSNEWS_FEED_PARSER_ALLOWLIST": allowlist,
            "RSSNEWS_FEED_PARSER_BINARY": self.binary,
        }

    def test_python_mode_does_not_invoke_rust(self):
        with mock.patch.dict(os.environ, self._env("python"), clear=False):
            parsed = feed_parser_adapter.parse_xml(SAMPLE_RSS, feed_id=1)
        self.assertEqual(parsed.entries[0].title, "Item One")
        diagnostic = feed_diagnostics.load_parser_result(1)
        self.assertEqual(diagnostic["mode"], "python")
        self.assertFalse(diagnostic["rust_attempted"])

    def test_shadow_mode_records_rust_agreement_and_keeps_python_result(self):
        with mock.patch.dict(os.environ, self._env("shadow"), clear=False):
            parsed = feed_parser_adapter.parse_xml(SAMPLE_RSS, feed_id=1)
        self.assertEqual(parsed.entries[0].title, "Item One")
        diagnostic = feed_diagnostics.load_parser_result(1)
        self.assertEqual(diagnostic["mode"], "shadow")
        self.assertEqual(diagnostic["used"], "python")
        self.assertTrue(diagnostic["rust_ok"])
        self.assertEqual(diagnostic["mismatches"], [])

    def test_canary_uses_rust_result_when_compatible(self):
        with mock.patch.dict(os.environ, self._env("rust_canary"), clear=False):
            parsed = feed_parser_adapter.parse_xml(SAMPLE_RSS, feed_id=1)
        self.assertEqual(parsed.entries[0].title, "Item One")
        self.assertEqual(parsed.entries[0].summary, "Hello <b>world</b>")
        diagnostic = feed_diagnostics.load_parser_result(1)
        self.assertEqual(diagnostic["used"], "rust_canary")
        self.assertFalse(diagnostic["fallback"])

    def test_canary_falls_back_on_compatibility_mismatch(self):
        payload = json.loads(json.dumps(RUST_PAYLOAD))
        payload["feed"]["entries"][0]["title"] = "Different title"
        binary = fake_binary(payload)
        self.addCleanup(lambda: os.path.exists(binary) and os.unlink(binary))
        env = self._env("rust_canary")
        env["RSSNEWS_FEED_PARSER_BINARY"] = binary
        with mock.patch.dict(os.environ, env, clear=False):
            parsed = feed_parser_adapter.parse_xml(SAMPLE_RSS, feed_id=1)
        self.assertEqual(parsed.entries[0].title, "Item One")
        diagnostic = feed_diagnostics.load_parser_result(1)
        self.assertTrue(diagnostic["fallback"])
        self.assertEqual(diagnostic["error"], "compatibility_mismatch")

    def test_non_allowlisted_feed_never_invokes_rust(self):
        with mock.patch.dict(os.environ, self._env("shadow", "2"), clear=False):
            feed_parser_adapter.parse_xml(SAMPLE_RSS, feed_id=1)
        diagnostic = feed_diagnostics.load_parser_result(1)
        self.assertEqual(diagnostic["mode"], "shadow")
        self.assertFalse(diagnostic["rust_attempted"])
        self.assertEqual(diagnostic["error"], "not_allowlisted")

    def test_real_rust_binary_agrees_on_fixture(self):
        binary = feed_parser_adapter.parser_binary()
        if not binary:
            self.skipTest("feed_core binary not built")
        env = {
            "RSSNEWS_FEED_PARSER_MODE": "rust_canary",
            "RSSNEWS_FEED_PARSER_ALLOWLIST": "1",
            "RSSNEWS_FEED_PARSER_BINARY": str(binary),
        }
        with mock.patch.dict(os.environ, env, clear=False):
            parsed = feed_parser_adapter.parse_xml(SAMPLE_RSS, feed_id=1)
        self.assertEqual(parsed.entries[0].title, "Item One")
        diagnostic = feed_diagnostics.load_parser_result(1)
        self.assertTrue(diagnostic["rust_ok"], diagnostic)
        self.assertEqual(diagnostic["used"], "rust_canary", diagnostic)
        self.assertEqual(diagnostic["mismatches"], [])

    def test_parser_health_row_is_sanitized(self):
        from apps.reader.views.health import _parser_rows

        cache.set(feed_diagnostics.parser_cache_key(7), {
            "mode": "shadow",
            "used": "python",
            "rust_ok": True,
            "error": None,
            "mismatches": ["entry[0].title", "x" * 200],
            "entries": 3,
            "secret": "not exposed",
        })
        row = _parser_rows([7])[7]
        self.assertEqual(row["mode"], "shadow")
        self.assertTrue(row["rust_ok"])
        self.assertEqual(row["mismatches"][0], "entry[0].title")
        self.assertLessEqual(len(row["mismatches"][1]), 80)
        self.assertNotIn("secret", row)

    def test_explicit_hellogithub_cleanup_replaces_chrome_rss(self):
        from apps.rss_feeds.text_importer import TextImporter

        old = (
            "<p>Repository Details</p><p><a href='https://hellogithub.com/en/user/author1'>Shared by</a></p><p>HelloGitHub Rating</p>"
            "<p>10.0</p><p>1 ratings</p><p>Use arrow keys to explore dates.</p>"
            "<p>An old article paragraph.</p>"
        )
        candidate = (
            "<p><a href='https://hellogithub.com/en/user/author1'>Author</a></p>"
            "<p>An intro paragraph about the project that explains what the framework does and why it matters to readers who want a concise summary.</p>"
            "<table><tr><th>Star history</th></tr><tr><th>Date</th><th>Star</th></tr>"
            "<tr><td>Mon</td><td>8,237</td></tr></table>"
            "<p>This is the final article description and must stay because it contains the complete explanation of the project and its practical use cases for developers.</p>"
        )
        story = SimpleNamespace(
            story_permalink="https://hellogithub.com/repository/abc",
            story_content_z=zlib.compress(old.encode()),
            image_urls=[],
            original_text_z=None,
            original_text_meta={},
            save=lambda: None,
        )
        ti = TextImporter(story=story)
        ti.allow_hellogithub_cleanup = True
        result = ti.process_content(
            candidate, "title", "https://hellogithub.com/repository/abc", None,
            skip_save=True, return_document=True,
        )
        self.assertIsNotNone(result)
        self.assertNotIn("Repository Details", result["content"])
        self.assertNotIn("HelloGitHub Rating", result["content"])
        self.assertIn("Star history", result["content"])
        self.assertIn("final article description", result["content"])

    def test_hellogithub_cleanup_keeps_author_star_history_and_article(self):
        from apps.rss_feeds.text_importer import TextImporter

        html = (
            "<p>Repository Details</p>"
            "<p><a href='https://hellogithub.com/en/user/author1'>Shared by</a></p>"
            "<p>HelloGitHub Rating</p><p>10.0</p><p>1 ratings</p>"
            "<p>An intro paragraph about the project that explains what the framework does and why it matters to readers who want a concise summary.</p>"
            "<p>Use arrow keys to explore dates, Home and End for the first and last date, Escape to dismiss.</p>"
            "<table><tr><th>Star history</th></tr><tr><th>Date</th><th>Star</th><th>Daily change</th></tr>"
            "<tr><td>Mon</td><td>8,237</td><td>+108</td></tr></table>"
            "<p>8.5k</p><p>Stars</p><p>Go</p><p>Language</p><p>Yes</p><p>Active</p>"
            "<p>MIT</p><p>License</p>"
            "<p>This is the final article description and must stay because it contains the complete explanation of the project and its practical use cases for developers.</p>"
        )
        cleaned = TextImporter().clean_extracted_content(html)
        self.assertNotIn("Repository Details", cleaned)
        self.assertNotIn("HelloGitHub Rating", cleaned)
        self.assertNotIn("10.0", cleaned)
        self.assertNotIn("Use arrow keys", cleaned)
        self.assertNotIn("Stars</p>", cleaned)
        self.assertNotIn("Language</p>", cleaned)
        self.assertIn("Star history", cleaned)
        self.assertIn("8,237", cleaned)
        self.assertIn("An intro paragraph", cleaned)
        self.assertIn("final article description", cleaned)
        self.assertIn("https://hellogithub.com/en/user/author1", cleaned)
        self.assertIn("Author", cleaned)
