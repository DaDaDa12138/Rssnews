import json
import os
import tempfile
from unittest import mock

from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from apps.reader.models import UserSubscription
from apps.rss_feeds import feed_diagnostics, feed_health_state
from apps.rss_feeds.models import Feed
from apps.rss_feeds.tests_r39 import RUST_PAYLOAD, SAMPLE_RSS
import feedparser
from utils import feed_parser_adapter
from utils.feed_fetcher import FEED_ERRHTTP, FEED_ERRPARSE, FEED_OK, FEED_SAME


class R45RustFirstBoundaryTests(SimpleTestCase):
    def setUp(self):
        self.slot_dir = tempfile.mkdtemp(prefix="r45-slots-")
        self.addCleanup(lambda: __import__("shutil").rmtree(self.slot_dir, ignore_errors=True))
        os.chmod(self.slot_dir, 0o700)
        self.env_patch = mock.patch.dict(os.environ, {
            "RSSNEWS_FEED_PARSER_MODE": "rust_first",
            "RSSNEWS_FEED_PARSER_ALLOWLIST": "45",
            "RSSNEWS_FEED_PARSER_SLOT_DIR": self.slot_dir,
            "RSSNEWS_FEED_PARSER_TEST_BINARY": "1",
        }, clear=False)
        self.env_patch.start()
        self.addCleanup(self.env_patch.stop)
        feed_parser_adapter.reset_runtime_state()
        cache.delete(feed_diagnostics.parser_cache_key(45))
        cache.delete(feed_diagnostics._generation_state_key(45))

    def _parse(self):
        return feed_parser_adapter.parse_xml(SAMPLE_RSS, feed_id=45, source="refresh")

    def test_candidate_exception_falls_back_to_python(self):
        with mock.patch.object(feed_parser_adapter, "_run_rust", return_value=(RUST_PAYLOAD, None)), \
             mock.patch.object(feed_parser_adapter, "_rust_first_candidate", side_effect=ValueError("bad candidate")):
            parsed = self._parse()
        self.assertTrue(parsed.entries)
        diag = feed_diagnostics.load_parser_result(45)
        self.assertEqual(diag["used"], "python")
        self.assertTrue(diag["fallback"])
        self.assertIn("rust_first_candidate_failed", diag["error"])

    def test_sanitizer_exception_falls_back_and_preserves_reason(self):
        with mock.patch.object(feed_parser_adapter, "_run_rust", return_value=(RUST_PAYLOAD, None)), \
             mock.patch.object(feed_parser_adapter, "_rust_first_candidate", side_effect=RuntimeError("sanitizer")):
            parsed = self._parse()
        self.assertTrue(parsed.entries)
        diag = feed_diagnostics.load_parser_result(45)
        self.assertTrue(diag["fallback"])
        self.assertEqual(diag["used"], "python")

    def test_base_exception_is_not_swallowed(self):
        with mock.patch.object(feed_parser_adapter, "_run_rust", return_value=(RUST_PAYLOAD, None)), \
             mock.patch.object(feed_parser_adapter, "_rust_first_candidate", side_effect=KeyboardInterrupt()):
            with self.assertRaises(KeyboardInterrupt):
                self._parse()

    def test_invalid_payload_and_binary_failure_fall_back(self):
        with mock.patch.object(feed_parser_adapter, "_run_rust", return_value=([], None)):
            parsed = self._parse()
        self.assertTrue(parsed.entries)
        self.assertEqual(feed_diagnostics.load_parser_result(45)["error"], "rust_first_invalid_payload")
        with mock.patch.object(feed_parser_adapter, "_run_rust", return_value=(None, "binary_not_found")):
            parsed = self._parse()
        self.assertTrue(parsed.entries)
        diag = feed_diagnostics.load_parser_result(45)
        self.assertTrue(diag["fallback"])
        self.assertEqual(diag["error"], "binary_not_found")

    def test_diagnostic_write_failure_does_not_break_fallback(self):
        with mock.patch.object(feed_parser_adapter, "_run_rust", return_value=(RUST_PAYLOAD, None)), \
             mock.patch.object(feed_parser_adapter, "_rust_first_candidate", side_effect=ValueError("x")), \
             mock.patch.object(feed_diagnostics, "store_parser_result", return_value=False):
            parsed = self._parse()
        self.assertTrue(parsed.entries)

    def test_true_rust_first_does_not_call_feedparser(self):
        with mock.patch.object(feed_parser_adapter, "_run_rust", return_value=(RUST_PAYLOAD, None)), \
             mock.patch.object(feed_parser_adapter, "_rust_first_candidate") as candidate, \
             mock.patch("feedparser.parse") as python_parse:
            candidate.return_value = feedparser.FeedParserDict({"entries": [feedparser.FeedParserDict({"title": "rust"})], "feed": {}})
            parsed = self._parse()
        self.assertEqual(parsed["entries"][0]["title"], "rust")
        python_parse.assert_not_called()


class R45HealthStateTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user("r45-health", "h45@example.com", "x")
        self.feed = Feed.objects.create(feed_address="http://r45.example.com/feed", feed_title="R45")
        UserSubscription.objects.create(user=self.user, feed=self.feed, active=True)

    def _state(self, **kwargs):
        return feed_health_state.record_outcome(self.feed, **kwargs)

    def test_route_binding_invalidates_old_state(self):
        state = self._state(ret_feed=FEED_OK, ret_values={"new": 2, "updated": 0, "same": 0, "error": 0},
                            source="scheduled", http_status=200)
        self.assertIsNotNone(state)
        self.assertEqual(state["latest_outcome"], "new_articles")
        self.feed.feed_address = "http://changed.example.com/feed"
        self.feed.save()
        self.assertIsNone(feed_health_state.load_state(self.feed))

    def test_late_older_attempt_does_not_replace_newer_state(self):
        now = timezone.now()
        newer = self._state(ret_feed=FEED_OK, ret_values={"new": 0, "updated": 0, "same": 1, "error": 0},
                            source="forced", http_status=200, checked_at=now)
        older = self._state(ret_feed=FEED_ERRHTTP, ret_values={}, source="scheduled", http_status=500,
                            checked_at=now - timezone.timedelta(seconds=30))
        self.assertEqual(older["latest_outcome"], newer["latest_outcome"])
        self.assertEqual(feed_health_state.load_state(self.feed)["latest_outcome"], "no_new_articles")

    def test_304_sets_checked_ok_but_not_ingest_success(self):
        state = self._state(ret_feed=FEED_SAME, source="scheduled", http_status=304)
        self.assertEqual(state["latest_outcome"], "not_modified")
        self.assertEqual(state["last_checked_ok"], state["last_attempt_at"])
        self.assertIsNone(state.get("last_content_ingest_success"))

    def test_parse_failure_does_not_replace_last_ingest_success(self):
        good = self._state(ret_feed=FEED_OK, ret_values={"new": 1, "updated": 0, "same": 0, "error": 0},
                           source="scheduled", http_status=200)
        failed = self._state(ret_feed=FEED_ERRPARSE, source="scheduled", http_status=200)
        self.assertEqual(failed["latest_outcome"], "parse_failed")
        self.assertEqual(failed["last_content_ingest_success"], good["last_content_ingest_success"])

    def test_lease_lost_is_partial_and_not_ingest_success(self):
        state = self._state(ret_feed=FEED_OK, ret_values={"new": 3, "updated": 0, "same": 0, "error": 0},
                            source="scheduled", http_status=200, lease_lost=True)
        self.assertEqual(state["latest_outcome"], "lease_lost")
        self.assertIsNone(state.get("last_content_ingest_success"))

    def test_health_api_exposes_new_contract_and_keeps_probe_separate(self):
        from apps.reader.views.health import _row
        self._state(ret_feed=FEED_OK, ret_values={"new": 1, "updated": 0, "same": 0, "error": 0},
                    source="forced", http_status=200)
        row = _row(self.feed, None, timezone.now(), timezone.now() - timezone.timedelta(days=60),
                   timezone.now() - timezone.timedelta(days=30), parser={})
        self.assertEqual(row["latest_outcome"], "new_articles")
        self.assertEqual(row["last_attempt_source"], "forced")
        self.assertEqual(row["last_new_article_count"], 1)
        self.assertIsNone(row["last_probe_at"])
        self.assertIsNotNone(row["last_checked_ok"])
        self.assertIsNotNone(row["last_content_ingest_success"])

    def test_health_api_unknown_feed_has_no_fake_success(self):
        from apps.reader.views.health import _row
        row = _row(self.feed, None, timezone.now(), timezone.now() - timezone.timedelta(days=60),
                   timezone.now() - timezone.timedelta(days=30), parser={})
        self.assertEqual(row["latest_outcome"], "unknown")
        self.assertIsNone(row["last_content_ingest_success"])
        self.assertIsNone(row["last_attempt_at"])

    def test_started_attempt_token_fences_late_terminal_write(self):
        first = feed_health_state.begin_attempt(self.feed, source="scheduled")
        second = feed_health_state.begin_attempt(self.feed, source="forced")
        self.assertIsNotNone(first)
        self.assertIsNotNone(second)
        stale = feed_health_state.record_outcome(
            self.feed, FEED_ERRHTTP, {}, source="scheduled", http_status=500, attempt=first)
        self.assertIsNone(stale)
        current = feed_health_state.record_outcome(
            self.feed, FEED_OK, {"new": 1, "updated": 0, "same": 0, "error": 0},
            source="forced", http_status=200, attempt=second)
        self.assertIsNotNone(current)
        self.assertEqual(current["latest_outcome"], "new_articles")
        self.assertEqual(current["last_attempt_source"], "forced")

    def test_duplicate_terminal_write_is_rejected(self):
        attempt = feed_health_state.begin_attempt(self.feed, source="scheduled")
        first = feed_health_state.record_outcome(
            self.feed, FEED_OK, {"new": 2, "updated": 0, "same": 0, "error": 0},
            source="scheduled", http_status=200, attempt=attempt)
        second = feed_health_state.record_outcome(
            self.feed, FEED_ERRPARSE, {}, source="scheduled", http_status=200, attempt=attempt)
        self.assertIsNotNone(first)
        self.assertIsNone(second)
        state = feed_health_state.load_state(self.feed)
        self.assertEqual(state["latest_outcome"], "new_articles")
        self.assertEqual(state["latest_new"], 2)

    def test_legacy_write_cannot_replace_in_flight_attempt(self):
        attempt = feed_health_state.begin_attempt(self.feed, source="scheduled")
        legacy = feed_health_state.record_outcome(
            self.feed, FEED_ERRPARSE, {}, source="scheduled", http_status=200)
        self.assertIsNotNone(legacy)
        self.assertEqual(legacy["latest_outcome"], "refreshing")
        state = feed_health_state.load_state(self.feed)
        self.assertEqual(state["attempt_token"], attempt["token"])
        self.assertEqual(state["latest_outcome"], "refreshing")

    def test_health_api_observation_state_distinguishes_history(self):
        from apps.reader.views.health import _row
        self._state(ret_feed=FEED_OK, ret_values={"new": 0, "updated": 0, "same": 1, "error": 0},
                    source="scheduled", http_status=200)
        row = _row(self.feed, None, timezone.now(), timezone.now() - timezone.timedelta(days=60),
                   timezone.now() - timezone.timedelta(days=30), parser={})
        self.assertEqual(row["observation_state"], "observed")
        from django.core.cache import cache
        cache.client.get_client().delete(feed_health_state.state_key(self.feed.pk))
        row = _row(self.feed, None, timezone.now(), timezone.now() - timezone.timedelta(days=60),
                   timezone.now() - timezone.timedelta(days=30), parser={})
        self.assertIn(row["observation_state"], ("historical", "never"))


class R45GenerationPrecisionTests(SimpleTestCase):
    def test_generation_state_is_stored_as_decimal_string(self):
        cache.delete(feed_diagnostics._generation_state_key(451))
        with mock.patch.object(feed_diagnostics, "_PARSER_GEN_MAX", 9007199254740991):
            gen, epoch = feed_diagnostics.allocate_parser_generation(451)
        self.assertIsNotNone(gen)
        state = feed_diagnostics._authoritative_state(451)
        self.assertEqual(state["generation"], gen)
        client = cache.client.get_client()
        raw = client.get(cache.make_key(feed_diagnostics._generation_state_key(451)))
        if isinstance(raw, bytes):
            raw = raw.decode()
        payload = json.loads(raw)
        self.assertIsInstance(payload["generation"], str)


class R45TelemetryV3Tests(TestCase):
    def setUp(self):
        from apps.rss_feeds import parser_telemetry
        self.telemetry = parser_telemetry
        self.client = cache.client.get_client()
        for key in self.client.scan_iter(match="rss_feeds:parser_telemetry:v3:*"):
            self.client.delete(key)

    def _record(self, feed_id, source="scheduled", runtime="abcdef0123456789", used="python", mode="shadow",
                compared=False, rust_attempted=False, rust_ok=False, mismatches=None, error=None, raw_bytes=100):
        result = {
            "source": "refresh", "refresh_source": source, "mode": mode, "used": used,
            "entries": 3, "runtime_commit": runtime, "binary_sha256": "f" * 64,
            "compared": compared, "rust_attempted": rust_attempted, "rust_ok": rust_ok,
            "mismatches": mismatches or [], "error": error, "format": "rss",
        }
        self.telemetry.record_parse_started(feed_id, source=source, raw_bytes=raw_bytes)
        self.telemetry.record_parse_attempt(feed_id, result, duration_ms=12, raw_bytes=raw_bytes)

    def test_filters_apply_before_totals_and_unique_sources(self):
        self._record(501, source="scheduled", runtime="aaaaaaa111111111")
        self._record(502, source="probe", runtime="bbbbbbb222222222")
        scheduled = self.telemetry.summarize_v3(hours=1, source="scheduled")
        self.assertEqual(scheduled["totals"].get("parse_completed"), 1)
        self.assertEqual(scheduled["totals"].get("parse_started"), 1)
        self.assertEqual(scheduled["unique_sources"].get("parse_completed"), 1)
        self.assertEqual(scheduled["unique_sources"].get("parse_started"), 1)
        probe = self.telemetry.summarize_v3(hours=1, source="probe")
        self.assertEqual(probe["totals"].get("parse_completed"), 1)
        self.assertEqual(probe["unique_sources"].get("parse_completed"), 1)
        missing = self.telemetry.summarize_v3(hours=1, source="replay")
        self.assertEqual(missing["totals"], {})
        self.assertTrue(missing["no_data"])
        self.assertEqual(missing["unique_sources"], {})

    def test_runtime_filter_and_strict_source(self):
        self._record(503, source="forced", runtime="ccccccc333333333")
        self._record(504, source="scheduled", runtime="ddddddd444444444")
        forced = self.telemetry.summarize_v3(hours=1, source="forced", runtime="ccccccc33333")
        self.assertEqual(forced["totals"].get("parse_completed"), 1)
        self.assertEqual(forced["by_source"], {"forced": 2})
        self.assertEqual(forced["unique_sources"].get("parse_completed"), 1)
        other = self.telemetry.summarize_v3(hours=1, source="forced", runtime="ddddddd44444")
        self.assertTrue(other["no_data"])

    def test_not_allowlisted_is_not_a_parse_error(self):
        result = {"source": "refresh", "refresh_source": "scheduled", "mode": "shadow",
                  "used": "python", "entries": 3, "runtime_commit": "aaaaaaa111111111",
                  "binary_sha256": None, "format": "rss", "error": "not_allowlisted"}
        self.telemetry.record_parse_started(507, source="scheduled", raw_bytes=100)
        self.telemetry.record_parse_attempt(507, result, duration_ms=12, raw_bytes=100)
        data = self.telemetry.summarize_v3(hours=1)
        self.assertEqual(data["totals"].get("parse_completed"), 1)
        self.assertEqual(data["totals"].get("parse_error", 0), 0)

    def test_legacy_diagnostic_without_epoch_can_be_replaced(self):
        from apps.rss_feeds import feed_diagnostics
        current = {"generation": 9, "generation_epoch": None, "attempt_id": "old"}
        incoming = {"generation": 1, "generation_epoch": "new-epoch", "attempt_id": "new"}
        self.assertTrue(feed_diagnostics._generation_allowed(current, incoming, {"epoch": "new-epoch", "generation": 1}))
        current["generation_epoch"] = "new-epoch"
        self.assertFalse(feed_diagnostics._generation_allowed(current, incoming, {"epoch": "new-epoch", "generation": 1}))

    def test_skip_reason_is_filtered_by_source_and_runtime(self):
        result = {"source": "refresh", "refresh_source": "scheduled", "mode": "shadow",
                  "used": "python", "entries": 3, "runtime_commit": "aaaaaaa111111111",
                  "binary_sha256": "f" * 64, "format": "rss"}
        self.telemetry.record_ingest_attempt(501, result, ok=False, diag_stored=False, skip_reason="attempt_mismatch")
        result["refresh_source"] = "forced"
        result["runtime_commit"] = "bbbbbbb222222222"
        self.telemetry.record_ingest_attempt(502, result, ok=False, diag_stored=False, skip_reason="attempt_mismatch")
        forced = self.telemetry.summarize_v3(hours=1, source="forced")
        self.assertEqual(forced["totals"].get("consumer_skip:attempt_mismatch"), 1)
        self.assertEqual(forced["totals"].get("consumer_skipped"), 1)
        scheduled = self.telemetry.summarize_v3(hours=1, source="scheduled")
        self.assertEqual(scheduled["totals"].get("consumer_skip:attempt_mismatch"), 1)

    def test_mismatch_requires_compared_and_rust_ok(self):
        self._record(505, compared=False, rust_attempted=True, rust_ok=False, mismatches=[])
        data = self.telemetry.summarize_v3(hours=1)
        self.assertEqual(data["totals"].get("compare_not_compared"), 1)
        self.assertEqual(data["totals"].get("compare_matched", 0), 0)
        self._record(506, compared=True, rust_attempted=True, rust_ok=True, mismatches=[])
        data = self.telemetry.summarize_v3(hours=1)
        self.assertEqual(data["totals"].get("compare_matched"), 1)
        self._record(507, compared=True, rust_attempted=True, rust_ok=True, mismatches=["x"])
        data = self.telemetry.summarize_v3(hours=1)
        self.assertEqual(data["totals"].get("compare_mismatch"), 1)

    def test_window_contract_and_missing_buckets(self):
        self._record(508)
        data = self.telemetry.summarize_v3(hours=24)
        for key in ("schema", "window_start", "window_end", "effective_start", "effective_end", "as_of",
                    "collector_start", "hours_requested", "observed_hours", "missing_hours", "completeness",
                    "unique_sources", "cohorts"):
            self.assertIn(key, data)
        self.assertEqual(data["schema"], self.telemetry.V3_SCHEMA)
        self.assertEqual(data["hours_requested"], 24)
        self.assertEqual(data["observed_hours"], 1)
        self.assertEqual(len(data["missing_hours"]), data["completeness"]["total_hours"] - 1)
        self.assertFalse(data["completeness"]["complete"])
        exact = self.telemetry.summarize_v3(
            since=data["window_start"], until=data["window_end"], hours=None)
        self.assertEqual(exact["window_start"], data["window_start"])
        self.assertIn("parse_completed", exact["totals"])

    def test_atomic_field_cap_and_drop_counter(self):
        old_cap = self.telemetry.FIELD_CAP_V3
        self.telemetry.FIELD_CAP_V3 = 2
        try:
            for index in range(8):
                self._record(600 + index, runtime="%012x" % index)
            data = self.telemetry.summarize_v3(hours=1)
            self.assertGreater(data["completeness"]["drop_fields"], 0)
            self.assertLessEqual(len(self.client.hgetall(self.telemetry.hour_key_v3(self.telemetry._v3_hour()))), 3)
        finally:
            self.telemetry.FIELD_CAP_V3 = old_cap

    def test_consumer_stage_and_unique_per_stage(self):
        self._record(509)
        self.telemetry.record_ingest_attempt(509, {
            "mode": "shadow", "used": "python", "source": "refresh",
            "refresh_source": "scheduled", "entries": 3, "new": 1,
            "runtime_commit": "abcdef0123456789", "binary_sha256": "f" * 64,
        }, True, diag_stored=True)
        data = self.telemetry.summarize_v3(hours=1)
        self.assertEqual(data["totals"].get("consumer_committed"), 1)
        self.assertEqual(data["unique_sources"].get("parse_completed"), 1)
        self.assertEqual(data["unique_sources"].get("consumer_committed"), 1)
        self.assertEqual(data["unique_sources"].get("compare_not_compared"), 1)

    def test_consumer_commit_does_not_depend_on_diagnostic_persistence(self):
        self.telemetry.record_ingest_attempt(511, {
            "mode": "rust_first", "used": "rust_first", "source": "refresh",
            "refresh_source": "scheduled", "entries": 2, "new": 2,
            "format": "rss2", "runtime_commit": "abcdef0123456789",
            "binary_sha256": "f" * 64,
            "db_readback": {"checked": 2, "found": 2, "content_sha256": "abc"},
        }, True, diag_stored=False, skip_reason="diag_not_stored")
        data = self.telemetry.summarize_v3(hours=1)
        self.assertEqual(data["totals"].get("consumer_committed"), 1)
        self.assertEqual(data["totals"].get("consumer_skip:diag_not_stored"), 1)
        self.assertEqual(data["totals"].get("consumer_readback:ok"), 1)

    def test_diagnostic_ingest_payload_counts_real_new_stories(self):
        self.telemetry.record_ingest_attempt(513, {
            "mode": "rust_first", "used": "rust_first", "source": "refresh",
            "refresh_source": "scheduled", "format": "rss2",
            "runtime_commit": "abcdef0123456789", "binary_sha256": "f" * 64,
            "ingest": {"ok": True, "new": 3, "updated": 0, "same": 40},
        }, True, diag_stored=True)
        data = self.telemetry.summarize_v3(hours=1)
        self.assertEqual(data["totals"].get("consumer_committed"), 1)
        self.assertEqual(data["totals"].get("consumer_no_change"), None)

    def test_successful_rust_fallback_is_not_a_parse_error(self):
        self.telemetry.record_parse_attempt(512, {
            "mode": "rust_first", "used": "python", "error": "rust_first_candidate_failed",
            "fallback": True, "compared": False, "rust_attempted": True,
            "rust_ok": False, "format": "rss2", "source": "refresh",
            "refresh_source": "scheduled", "entries": 1,
            "runtime_commit": "abcdef0123456789", "binary_sha256": "f" * 64,
        }, duration_ms=12, raw_bytes=2048)
        data = self.telemetry.summarize_v3(hours=1)
        self.assertEqual(data["totals"].get("parse_completed"), 1)
        self.assertEqual(data["totals"].get("parse_fallback"), 1)
        self.assertNotIn("parse_error", data["totals"])

    def test_latency_size_and_entries_buckets(self):
        self._record(510, raw_bytes=70000)
        data = self.telemetry.summarize_v3(hours=1)
        self.assertEqual(data["by_size"].get("lt_262144"), 3)
        self.assertEqual(data["by_entries"].get("lt_10"), 2)
        self.assertEqual(data["latency"].get("lt_20"), 2)


class R48ReadbackTests(TestCase):
    """R48: zero checked rows is not a successful database readback."""

    def setUp(self):
        self.telemetry = __import__("apps.rss_feeds.parser_telemetry", fromlist=["x"])

    def test_empty_readback_is_counted_but_not_ok(self):
        self.telemetry.record_ingest_attempt(530, {
            "mode": "rust_first", "used": "rust_first", "source": "refresh",
            "refresh_source": "scheduled", "entries": 0, "new": 0,
            "format": "rss2", "runtime_commit": "abcdef012345", "binary_sha256": "f" * 64,
            "db_readback": {"checked": 0, "found": 0, "content_sha256": ""},
        }, True, diag_stored=True)
        data = self.telemetry.summarize_v3(hours=1)
        self.assertEqual(data["readback"]["ok"], 0)
        self.assertEqual(data["readback"]["empty"], 1)
        self.assertEqual(data["totals"].get("consumer_readback:ok"), None)

    def test_readback_is_filtered_by_runtime_and_requires_digest(self):
        self.telemetry.record_ingest_attempt(531, {
            "mode": "rust_first", "used": "rust_first", "source": "scheduled",
            "refresh_source": "scheduled", "entries": 2, "new": 1,
            "format": "rss2", "runtime_commit": "abcdef012345", "binary_sha256": "f" * 64,
            "db_readback": {"checked": 2, "found": 2, "content_sha256": "abc"},
        }, True, diag_stored=True)
        self.telemetry.record_ingest_attempt(531, {
            "mode": "shadow", "used": "python", "source": "scheduled",
            "refresh_source": "scheduled", "entries": 2, "new": 0,
            "format": "rss2", "runtime_commit": "111111111111", "binary_sha256": "e" * 64,
            "db_readback": {"checked": 2, "found": 2, "content_sha256": "def"},
        }, True, diag_stored=True)
        data = self.telemetry.summarize_v3(hours=1, runtime="abcdef012345")
        self.assertEqual(data["readback"]["ok"], 1)
        self.assertEqual(data["totals"].get("consumer_readback:ok"), 1)
        legacy = self.telemetry.summarize_v3(hours=1)
        self.assertEqual(legacy["readback"]["ok"], 2)
