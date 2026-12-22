import datetime
import json
from unittest import mock

from django.core.cache import cache
from django.test import SimpleTestCase

from apps.rss_feeds import parser_telemetry


class R44TelemetryV2Tests(SimpleTestCase):
    def setUp(self):
        self.today = datetime.datetime.now(datetime.timezone.utc).date()
        self.day = self.today.isoformat()
        self.client = cache.client.get_client()
        self._clear()

    def tearDown(self):
        self._clear()

    def _clear(self):
        try:
            self.client.delete(parser_telemetry.day_key_v2(self.today))
            self.client.delete(parser_telemetry.sources_key_v2(self.today))
            self.client.delete(parser_telemetry.day_key(self.today))
        except Exception:
            pass

    def test_started_and_completed_have_separate_denominators(self):
        parser_telemetry.record_parse_started(101, source="refresh", raw_bytes=100)
        parser_telemetry.record_parse_attempt(101, {
            "mode": "shadow", "used": "python", "source": "refresh",
            "format": "rss", "entries": 5, "compared": True, "rust_attempted": True,
            "runtime_commit": "abcdef1234567890", "binary_sha256": "1234567890abcdef",
        }, duration_ms=15.0, raw_bytes=100)
        data = parser_telemetry.summarize_v2(self.day, self.day)
        totals = data["totals"]
        self.assertEqual(totals["parse_started"], 1)
        self.assertEqual(totals["parse_completed"], 1)
        self.assertEqual(totals["source_started:refresh"], 1)
        self.assertEqual(totals["source:refresh"], 1)
        self.assertEqual(data["unique_sources"], 1)
        self.assertEqual(data["cohorts"][0]["source"], "refresh")
        self.assertEqual(data["cohorts"][0]["mode"], "shadow")
        self.assertEqual(data["cohorts"][0]["used"], "python")

    def test_not_allowlisted_is_not_a_parse_error(self):
        parser_telemetry.record_parse_attempt(106, {
            "mode": "shadow", "used": "python", "source": "refresh",
            "format": "rss", "entries": 1, "compared": False,
            "rust_attempted": False, "error": "not_allowlisted",
        }, duration_ms=1.0, raw_bytes=10)
        totals = parser_telemetry.summarize_v2(self.day, self.day)["totals"]
        self.assertEqual(totals["parse_completed"], 1)
        self.assertEqual(totals.get("parse_error", 0), 0)

    def test_refresh_ingest_and_error_counters(self):
        parser_telemetry.record_refresh_attempt(102, "completed", forced=True)
        parser_telemetry.record_refresh_attempt(102, "error", forced=False)
        parser_telemetry.record_ingest_attempt(102, {"mode": "shadow", "used": "python"}, False)
        data = parser_telemetry.summarize_v2(self.day, self.day)
        totals = data["totals"]
        self.assertEqual(totals["refresh_attempts"], 2)
        self.assertEqual(totals["refresh_source:forced"], 1)
        self.assertEqual(totals["refresh_source:scheduled"], 1)
        self.assertEqual(totals["refresh_completed"], 1)
        self.assertEqual(totals["refresh_error"], 1)
        self.assertEqual(totals["ingest_attempts"], 1)
        self.assertEqual(totals["ingest_error"], 1)

    def test_filters_and_bounded_window_and_no_private_data(self):
        parser_telemetry.record_parse_attempt(103, {
            "mode": "rust_first", "used": "rust_first", "source": "refresh",
            "format": "atom", "entries": 2, "compared": False, "rust_attempted": True,
        }, duration_ms=3.0, raw_bytes=300)
        parser_telemetry.record_parse_attempt(104, {
            "mode": "shadow", "used": "python", "source": "probe",
            "format": "rss", "entries": 1, "compared": True, "rust_attempted": True,
            "runtime_commit": "abcdef1234567890", "binary_sha256": "1234567890abcdef",
        }, duration_ms=30.0, raw_bytes=3000)
        all_data = parser_telemetry.summarize_v2(self.day, self.day)
        self.assertEqual(all_data["unique_sources"], 2)
        self.assertEqual(all_data["cohort_count"], 2)
        only_refresh = parser_telemetry.summarize_v2(self.day, self.day, source="refresh")
        self.assertEqual(only_refresh["cohort_count"], 1)
        self.assertEqual(only_refresh["cohorts"][0]["used"], "rust_first")
        only_runtime = parser_telemetry.summarize_v2(self.day, self.day, runtime="abcdef")
        self.assertEqual(only_runtime["cohort_count"], 1)
        self.assertEqual(only_runtime["cohorts"][0]["mode"], "shadow")
        bad = parser_telemetry.summarize_v2("2020-01-01", "2020-01-08")
        self.assertEqual(bad["day_count"], 0)
        self.assertEqual(bad["cohorts"], [])
        text = json.dumps(all_data)
        self.assertNotIn("103", text)
        self.assertNotIn("104", text)
        self.assertNotIn("http", text)

    def test_day_hash_schema_is_bounded(self):
        parser_telemetry.record_parse_attempt(105, {
            "mode": "shadow", "used": "python", "source": "refresh",
            "format": "rss", "entries": 1,
        }, duration_ms=1.0, raw_bytes=10)
        raw = self.client.hgetall(parser_telemetry.day_key_v2(self.today))
        self.assertLessEqual(len(raw), 512)
        self.assertTrue(all(b"105" not in key for key in raw))


class R44RustFirstTests(SimpleTestCase):
    def test_rust_first_does_not_call_feedparser(self):
        import os
        import tempfile
        from pathlib import Path
        from apps.rss_feeds import feed_diagnostics
        from utils import feed_parser_adapter

        binary = Path("/srv/newsblur/rust/target/release/feed_core")
        fixture = Path(__file__).resolve().parents[2] / "tests/fixtures/r43/parity_links.xml"
        if not binary.exists() or not fixture.exists():
            self.skipTest("release binary or fixture unavailable")
        slot = tempfile.mkdtemp(prefix="r44-rust-first-")
        env = mock.patch.dict(os.environ, {
            "RSSNEWS_FEED_PARSER_MODE": "rust_first",
            "RSSNEWS_FEED_PARSER_ALLOWLIST": "1041",
            "RSSNEWS_FEED_PARSER_SLOT_DIR": slot,
            "RSSNEWS_FEED_PARSER_TEST_BINARY": "1",
            "RSSNEWS_FEED_PARSER_BINARY": str(binary),
        }, clear=False)
        env.start()
        self.addCleanup(env.stop)
        feed_parser_adapter.reset_runtime_state()
        cache.delete(feed_diagnostics.parser_cache_key(1041))
        cache.delete(feed_diagnostics._generation_state_key(1041))
        with mock.patch.object(feed_parser_adapter.feedparser, "parse") as feedparser_parse:
            parsed = feed_parser_adapter.parse_xml(fixture.read_bytes(), feed_id=1041, source="refresh")
        feedparser_parse.assert_not_called()
        self.assertTrue(parsed.get("entries"))
        diagnostic = feed_diagnostics.load_parser_result(1041)
        self.assertEqual(diagnostic["used"], "rust_first")
        self.assertEqual(diagnostic["effective_mode"], "rust_first")
        self.assertTrue(diagnostic["rust_ok"])
        self.assertFalse(diagnostic["compared"])
        self.assertEqual(parsed.get("_parser_attempt_id"), diagnostic["attempt_id"])
