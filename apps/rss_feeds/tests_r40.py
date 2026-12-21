import gzip
import json
import os
import stat
import tempfile
import time
from pathlib import Path
from unittest import mock

from django.core.cache import cache
from django.test import SimpleTestCase

from apps.rss_feeds import feed_diagnostics
from apps.rss_feeds.tests_r39 import RUST_PAYLOAD, SAMPLE_RSS, fake_binary
from utils import feed_parser_adapter


def shell_binary(body):
    handle = tempfile.NamedTemporaryFile("w", delete=False)
    handle.write("#!/bin/sh\n")
    handle.write(body)
    handle.close()
    os.chmod(handle.name, stat.S_IRWXU)
    return handle.name


class R40ParserContractTests(SimpleTestCase):
    def setUp(self):
        self.binary = fake_binary(RUST_PAYLOAD)
        self.addCleanup(lambda: os.path.exists(self.binary) and os.unlink(self.binary))
        cache.delete(feed_diagnostics.parser_cache_key(1))
        feed_parser_adapter.reset_runtime_state()

    def _env(self, mode="rust_canary", binary=None):
        return {
            "RSSNEWS_FEED_PARSER_MODE": mode,
            "RSSNEWS_FEED_PARSER_ALLOWLIST": "1",
            "RSSNEWS_FEED_PARSER_BINARY": binary or self.binary,
            "RSSNEWS_FEED_PARSER_TEST_BINARY": "1",
        }

    def _parse(self, payload, mode="rust_canary"):
        binary = fake_binary(payload)
        self.addCleanup(lambda: os.path.exists(binary) and os.unlink(binary))
        with mock.patch.dict(os.environ, self._env(mode, binary), clear=False):
            parsed = feed_parser_adapter.parse_xml(SAMPLE_RSS, feed_id=1)
        diagnostic = feed_diagnostics.load_parser_result(1)
        return parsed, diagnostic

    def _assert_fallback(self, payload, error):
        parsed, diagnostic = self._parse(payload)
        self.assertEqual(parsed.entries[0].title, "Item One")
        self.assertTrue(diagnostic["fallback"], diagnostic)
        self.assertEqual(diagnostic["used"], "python", diagnostic)
        self.assertEqual(diagnostic["error"], error, diagnostic)

    def test_rejects_changed_content(self):
        payload = json.loads(json.dumps(RUST_PAYLOAD))
        payload["feed"]["entries"][0]["content"] = [{
            "type": "text/html", "value": "<p>different body</p>", "language": None, "base": None,
        }]
        self._assert_fallback(payload, "compatibility_mismatch")

    def test_rejects_changed_parsed_date(self):
        payload = json.loads(json.dumps(RUST_PAYLOAD))
        payload["feed"]["entries"][0]["published_parsed"] += 1
        self._assert_fallback(payload, "compatibility_mismatch")

    def test_rejects_changed_author(self):
        payload = json.loads(json.dumps(RUST_PAYLOAD))
        payload["feed"]["entries"][0]["author"] = "Mallory"
        self._assert_fallback(payload, "compatibility_mismatch")

    def test_rejects_changed_tags(self):
        payload = json.loads(json.dumps(RUST_PAYLOAD))
        payload["feed"]["entries"][0]["tags"] = [{"term": "injected", "scheme": None, "label": None}]
        self._assert_fallback(payload, "compatibility_mismatch")

    def test_rejects_changed_entry_link(self):
        payload = json.loads(json.dumps(RUST_PAYLOAD))
        payload["feed"]["entries"][0]["link"] = "https://example.com/other"
        self._assert_fallback(payload, "compatibility_mismatch")

    def test_rejects_changed_feed_link(self):
        payload = json.loads(json.dumps(RUST_PAYLOAD))
        payload["feed"]["link"] = "https://example.com/other"
        self._assert_fallback(payload, "compatibility_mismatch")

    def test_rejects_changed_plain_title_with_same_detail(self):
        payload = json.loads(json.dumps(RUST_PAYLOAD))
        payload["feed"]["entries"][0]["title"] = "Injected title"
        self._assert_fallback(payload, "compatibility_mismatch")

    def test_rejects_changed_plain_summary_with_same_detail(self):
        payload = json.loads(json.dumps(RUST_PAYLOAD))
        payload["feed"]["entries"][0]["summary"] = "Injected summary"
        self._assert_fallback(payload, "compatibility_mismatch")

    def test_rejects_unknown_schema(self):
        payload = json.loads(json.dumps(RUST_PAYLOAD))
        payload["schema"] = "newsblur.feed_core.v3"
        self._assert_fallback(payload, "invalid_payload:schema_mismatch")

    def test_rejects_unknown_protocol(self):
        payload = json.loads(json.dumps(RUST_PAYLOAD))
        payload["protocol_version"] = 3
        self._assert_fallback(payload, "invalid_payload:protocol_version_mismatch")

    def test_rejects_truncated_entries(self):
        payload = json.loads(json.dumps(RUST_PAYLOAD))
        payload["stats"]["entries_truncated"] = True
        self._assert_fallback(payload, "invalid_payload:entries_truncated")

    def test_rejects_wrong_stats_input_bytes(self):
        payload = json.loads(json.dumps(RUST_PAYLOAD))
        payload["stats"]["input_bytes"] += 1
        self._assert_fallback(payload, "invalid_payload:stats_input_bytes")

    def test_rejects_wrong_field_type(self):
        payload = json.loads(json.dumps(RUST_PAYLOAD))
        payload["feed"]["entries"] = "not-a-list"
        self._assert_fallback(payload, "invalid_payload:entries_count")

    def test_rejects_duplicate_json_keys(self):
        text = json.dumps(RUST_PAYLOAD).replace('"ok": true', '"ok": true, "ok": true', 1)
        binary = shell_binary("cat >/dev/null\nprintf '%s\\n' " + json.dumps(text) + "\n")
        self.addCleanup(lambda: os.path.exists(binary) and os.unlink(binary))
        with mock.patch.dict(os.environ, self._env(binary=binary), clear=False):
            parsed = feed_parser_adapter.parse_xml(SAMPLE_RSS, feed_id=1)
        diagnostic = feed_diagnostics.load_parser_result(1)
        self.assertEqual(parsed.entries[0].title, "Item One")
        self.assertEqual(diagnostic["error"], "invalid_json")
        self.assertTrue(diagnostic["fallback"])

    def test_rejects_nan_json(self):
        binary = shell_binary("cat >/dev/null\nprintf '%s\\n' '{\"schema\":NaN}'\n")
        self.addCleanup(lambda: os.path.exists(binary) and os.unlink(binary))
        with mock.patch.dict(os.environ, self._env(binary=binary), clear=False):
            feed_parser_adapter.parse_xml(SAMPLE_RSS, feed_id=1)
        self.assertEqual(feed_diagnostics.load_parser_result(1)["error"], "invalid_json")

    def test_rejects_nonzero_exit_with_typed_error(self):
        error = {
            "schema": feed_parser_adapter.SCHEMA,
            "protocol_version": feed_parser_adapter.PROTOCOL_VERSION,
            "ok": False,
            "error": {"code": "parse_error", "message": "bad feed"},
        }
        binary = shell_binary("cat >/dev/null\nprintf '%s\\n' " + json.dumps(json.dumps(error)) + "\nexit 1\n")
        self.addCleanup(lambda: os.path.exists(binary) and os.unlink(binary))
        with mock.patch.dict(os.environ, self._env(binary=binary), clear=False):
            feed_parser_adapter.parse_xml(SAMPLE_RSS, feed_id=1)
        self.assertEqual(feed_diagnostics.load_parser_result(1)["error"], "parse_error")

    def test_missing_binary_falls_back(self):
        with mock.patch.object(feed_parser_adapter, "parser_binary", return_value=None):
            with mock.patch.dict(os.environ, self._env(), clear=False):
                feed_parser_adapter.parse_xml(SAMPLE_RSS, feed_id=1)
        diagnostic = feed_diagnostics.load_parser_result(1)
        self.assertEqual(diagnostic["error"], "binary_not_found")
        self.assertTrue(diagnostic["fallback"])

    def test_output_cap(self):
        binary = shell_binary("cat >/dev/null\n/usr/bin/head -c 4096 /dev/zero | /usr/bin/tr '\\0' 'x'\n")
        self.addCleanup(lambda: os.path.exists(binary) and os.unlink(binary))
        with mock.patch.object(feed_parser_adapter, "DEFAULT_MAX_OUTPUT_BYTES", 1024):
            with mock.patch.dict(os.environ, self._env(binary=binary), clear=False):
                feed_parser_adapter.parse_xml(SAMPLE_RSS, feed_id=1)
        self.assertEqual(feed_diagnostics.load_parser_result(1)["error"], "output_too_large")

    def test_stderr_cap(self):
        binary = shell_binary("cat >/dev/null\n/usr/bin/head -c 4096 /dev/zero | /usr/bin/tr '\\0' 'e' >&2\n")
        self.addCleanup(lambda: os.path.exists(binary) and os.unlink(binary))
        with mock.patch.object(feed_parser_adapter, "MAX_STDERR_BYTES", 128):
            with mock.patch.dict(os.environ, self._env(binary=binary), clear=False):
                feed_parser_adapter.parse_xml(SAMPLE_RSS, feed_id=1)
        self.assertEqual(feed_diagnostics.load_parser_result(1)["error"], "stderr_too_large")

    def test_timeout_kills_and_reaps(self):
        binary = shell_binary("cat >/dev/null\nsleep 5\n")
        self.addCleanup(lambda: os.path.exists(binary) and os.unlink(binary))
        started = time.monotonic()
        with mock.patch.object(feed_parser_adapter, "DEFAULT_TIMEOUT_MS", 50):
            with mock.patch.dict(os.environ, self._env(binary=binary), clear=False):
                feed_parser_adapter.parse_xml(SAMPLE_RSS, feed_id=1)
        elapsed = time.monotonic() - started
        self.assertLess(elapsed, 3.0)
        self.assertEqual(feed_diagnostics.load_parser_result(1)["error"], "timeout")

    def test_cooldown_after_failures(self):
        for _ in range(feed_parser_adapter.RUST_FAILURE_THRESHOLD):
            feed_parser_adapter._note_failure("test_failure")
        with mock.patch.dict(os.environ, self._env(), clear=False):
            feed_parser_adapter.parse_xml(SAMPLE_RSS, feed_id=1)
        diagnostic = feed_diagnostics.load_parser_result(1)
        self.assertEqual(diagnostic["error"], "cooldown")
        self.assertTrue(diagnostic["fallback"])

    def test_busy_when_semaphore_is_held(self):
        acquired = 0
        try:
            while feed_parser_adapter._RUST_SEMAPHORE.acquire(blocking=False):
                acquired += 1
            self.assertEqual(acquired, feed_parser_adapter.MAX_CONCURRENT_RUST)
            with mock.patch.dict(os.environ, self._env(), clear=False):
                feed_parser_adapter.parse_xml(SAMPLE_RSS, feed_id=1)
        finally:
            for _ in range(acquired):
                feed_parser_adapter._RUST_SEMAPHORE.release()
        self.assertEqual(feed_diagnostics.load_parser_result(1)["error"], "busy")

    def test_child_environment_is_minimal(self):
        env_file = tempfile.NamedTemporaryFile(delete=False)
        env_file.close()
        self.addCleanup(lambda: os.path.exists(env_file.name) and os.unlink(env_file.name))
        binary = shell_binary(
            "cat >/dev/null\n/usr/bin/env > " + env_file.name + "\n"
            "printf '%s\\n' " + json.dumps(json.dumps(RUST_PAYLOAD)) + "\n"
        )
        self.addCleanup(lambda: os.path.exists(binary) and os.unlink(binary))
        with mock.patch.dict(os.environ, self._env(binary=binary), clear=False):
            os.environ["SECRET_TEST_TOKEN"] = "must-not-leak"
            feed_parser_adapter.parse_xml(SAMPLE_RSS, feed_id=1)
        text = open(env_file.name).read()
        self.assertNotIn("SECRET_TEST_TOKEN", text)
        self.assertNotIn("DATABASE_URL", text)
        self.assertIn("PATH=", text)


class R40CorpusTests(SimpleTestCase):
    def setUp(self):
        cache.delete(feed_diagnostics.parser_cache_key(1))
        feed_parser_adapter.reset_runtime_state()
        env_binary = os.environ.get("RSSNEWS_FEED_PARSER_BINARY")
        self.binary = (
            Path(env_binary)
            if env_binary
            else feed_parser_adapter._REPO_ROOT / "rust" / "target" / "release" / "feed_core"
        )
        if not self.binary.exists():
            if os.environ.get("RSSNEWS_REQUIRE_RUST_BINARY") == "1":
                self.fail("RSSNEWS_REQUIRE_RUST_BINARY=1 but the real feed_core binary is missing")
            self.skipTest("real feed_core binary not available")

    def _run(self, raw, expected_used, headers=None):
        env = {
            "RSSNEWS_FEED_PARSER_MODE": "rust_canary",
            "RSSNEWS_FEED_PARSER_ALLOWLIST": "1",
            "RSSNEWS_FEED_PARSER_BINARY": str(self.binary),
        }
        if os.environ.get("RSSNEWS_FEED_PARSER_TEST_BINARY") == "1":
            env["RSSNEWS_FEED_PARSER_TEST_BINARY"] = "1"
        with mock.patch.dict(os.environ, env, clear=False):
            parsed = feed_parser_adapter.parse_xml(raw, response_headers=headers, feed_id=1)
        diagnostic = feed_diagnostics.load_parser_result(1)
        self.assertEqual(diagnostic["used"], expected_used, diagnostic)
        return parsed, diagnostic

    def test_corpus_rss2_cdata_media(self):
        raw = b'''<rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/"><channel>
<title>Corpus</title><link>https://example.com/</link><description>Feed desc</description>
<item><title><![CDATA[Item <b>One</b>]]></title><link>https://example.com/a</link><guid>g1</guid>
<description><![CDATA[Hello <b>world</b>]]></description>
<author>alice@example.com (Alice)</author><category>Tech</category>
<enclosure url="https://example.com/a.mp3" type="audio/mpeg" length="1234"/>
<media:content url="https://example.com/a.jpg" type="image/jpeg" width="640" height="480"/>
</item></channel></rss>'''
        parsed, diagnostic = self._run(raw, "rust_canary")
        self.assertEqual(parsed.entries[0].title, "Item <b>One</b>")
        self.assertEqual(diagnostic["mismatches"], [])

    def test_corpus_guid_resolves_against_content_location(self):
        raw = b'<rss version="2.0"><channel><title>Base</title><link>https://example.com/</link><description>D</description><item><title>G</title><link>https://example.com/g2</link><guid>g2</guid><description>Body</description></item></channel></rss>'
        parsed, diagnostic = self._run(
            raw,
            "rust_canary",
            headers={"content-type": "application/rss+xml", "content-location": "http://example.com/feed.xml"},
        )
        self.assertEqual(parsed.entries[0].id, "http://example.com/g2")
        self.assertEqual(diagnostic["mismatches"], [])

    def test_corpus_python_content_serialization_is_authoritative(self):
        raw = b'<rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/"><channel><title>C</title><link>https://example.com/</link><description>D</description><item><title>I</title><link>https://example.com/i1</link><guid>i1</guid><description>Summary</description><content:encoded><![CDATA[<div><img src="https://example.com/a.jpg" alt="A"></div>]]></content:encoded></item></channel></rss>'
        parsed, diagnostic = self._run(raw, "rust_canary")
        self.assertEqual(diagnostic["mismatches"], [])
        self.assertIn('alt="A"', parsed.entries[0].content[0].value)
        self.assertIn('src="https://example.com/a.jpg"', parsed.entries[0].content[0].value)

    def test_corpus_atom(self):
        raw = b'''<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom"><title>Atom Feed</title><link href="https://example.com/"/>
<updated>2024-01-02T03:04:05Z</updated><author><name>Alice</name></author>
<entry><title>Atom Entry</title><link href="https://example.com/e1"/><id>urn:e1</id>
<updated>2024-01-02T03:04:05Z</updated><summary>Summary</summary><content type="html">&lt;p&gt;Body&lt;/p&gt;</content>
<author><name>Bob</name></author><category term="Tech"/></entry></feed>'''
        parsed, diagnostic = self._run(raw, "rust_canary")
        self.assertEqual(parsed.entries[0].title, "Atom Entry")
        self.assertEqual(diagnostic["mismatches"], [])

    def test_corpus_rss1_rdf(self):
        raw = b'''<?xml version="1.0"?><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns="http://purl.org/rss/1.0/" xmlns:dc="http://purl.org/dc/elements/1.1/"><channel rdf:about="https://example.com/"><title>RDF</title><link>https://example.com/</link><description>D</description></channel><item rdf:about="https://example.com/1"><title>RDF Item</title><link>https://example.com/1</link><description>Body</description><dc:creator>Alice</dc:creator></item></rdf:RDF>'''
        parsed, diagnostic = self._run(raw, "rust_canary")
        self.assertEqual(parsed.entries[0].title, "RDF Item")
        self.assertEqual(diagnostic["mismatches"], [])

    def test_corpus_utf8_cjk(self):
        raw = '''<?xml version="1.0" encoding="utf-8"?><rss version="2.0"><channel>
<title>中文源</title><link>https://example.com/</link><description>描述</description>
<item><title>标题</title><link>https://example.com/cn</link><guid>cn1</guid><description>正文内容</description></item>
</channel></rss>'''.encode("utf-8")
        parsed, diagnostic = self._run(raw, "rust_canary")
        self.assertEqual(parsed.entries[0].title, "标题")
        self.assertEqual(diagnostic["mismatches"], [])

    def test_unsupported_encodings_fall_back(self):
        for raw in (
            '<?xml version="1.0" encoding="iso-8859-1"?><rss version="2.0"><channel><title>Caf\xe9</title></channel></rss>'.encode("latin-1"),
            '<?xml version="1.0" encoding="utf-16"?><rss version="2.0"><channel><title>x</title></channel></rss>'.encode("utf-16"),
        ):
            _, diagnostic = self._run(raw, "python")
            self.assertTrue(diagnostic["fallback"], diagnostic)

    def test_doctype_json_empty_and_malformed_fall_back(self):
        for raw in (
            b'<!DOCTYPE rss [<!ENTITY x "y">]><rss version="2.0"><channel><title>&x;</title></channel></rss>',
            b'{"version":"https://jsonfeed.org/version/1.1","items":[]}',
            b"",
            b"<rss><channel><title>unclosed</rss>",
        ):
            _, diagnostic = self._run(raw, "python")
            self.assertTrue(diagnostic["fallback"], diagnostic)

    def test_entry_limit_falls_back(self):
        items = "".join("<item><title>%s</title></item>" % i for i in range(501))
        raw = ("<rss version=\"2.0\"><channel><title>Many</title>%s</channel></rss>" % items).encode()
        _, diagnostic = self._run(raw, "python")
        self.assertEqual(diagnostic["error"], "too_many_entries")

    def test_gzip_corpus(self):
        raw = gzip.compress(b'<rss version="2.0"><channel><title>Gzip</title><item><title>G</title></item></channel></rss>')
        _, diagnostic = self._run(raw, "python")
        self.assertTrue(diagnostic["fallback"], diagnostic)

    def test_health_parser_row_has_identity_ingest_and_never_leaks_cache_extras(self):
        from django.core.cache import cache
        from apps.rss_feeds import feed_diagnostics
        from apps.reader.views.health import _parser_rows
        from utils.feed_parser_adapter import PROTOCOL_VERSION, SCHEMA


        cache.set(feed_diagnostics.parser_cache_key(9), {
            "mode": "shadow",
            "effective_mode": "shadow",
            "used": "python",
            "eligible": True,
            "rust_attempted": True,
            "rust_ok": True,
            "fallback": False,
            "error": None,
            "mismatches": [],
            "entries": 3,
            "checked_at": "2026-12-21T09:00:00Z",
            "source": "refresh",
            "schema": SCHEMA,
            "protocol_version": PROTOCOL_VERSION,
            "runtime_commit": "abc123",
            "app_version": "0.40.0",
            "binary_sha256": "a" * 64,
            "ingest": {"ok": True, "new": 2, "updated": 1, "same": 0, "error": 0, "stories": 3, "lease_lost": False, "at": "2026-12-21T09:01:00Z"},
            "secret": "not exposed",
        })
        with mock.patch.dict(os.environ, {"RUNTIME_COMMIT": "abc123"}, clear=False):
            row = _parser_rows([9])[9]
        self.assertTrue(row["eligible"])
        self.assertTrue(row["schema_matches"])
        self.assertTrue(row["runtime_matches"])
        self.assertEqual(row["source"], "refresh")
        self.assertEqual(row["ingest"]["ok"], True)
        self.assertEqual(row["ingest"]["stories"], 3)
        self.assertEqual(row["binary_sha256"], "a" * 64)
        self.assertNotIn("secret", row)


    def test_benchmark_corpus_parity_with_real_binary(self):
        if not self.binary.exists():
            self.skipTest("real feed_core binary not available")
        corpus = sorted((Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "r40" / "bench").glob("*.xml"))
        self.assertGreaterEqual(len(corpus), 12)
        for path in corpus:
            cache.delete(feed_diagnostics.parser_cache_key(1))
            feed_parser_adapter.reset_runtime_state()
            parsed, diagnostic = self._run(path.read_bytes(), "rust_canary")
            self.assertTrue(parsed.entries, path.name)
            self.assertFalse(diagnostic.get("fallback"), (path.name, diagnostic))
            self.assertEqual(diagnostic.get("mismatches"), [], (path.name, diagnostic))
