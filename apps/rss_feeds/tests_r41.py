import fcntl
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest import mock

from django.core.cache import cache
from django.test import SimpleTestCase

from apps.rss_feeds import feed_diagnostics
from apps.rss_feeds.tests_r39 import RUST_PAYLOAD, SAMPLE_RSS, fake_binary
from apps.rss_feeds.tests_r40 import shell_binary
from utils import feed_parser_adapter


class R41ContractTests(SimpleTestCase):
    def setUp(self):
        self.slot_dir = tempfile.mkdtemp(prefix="r41-slots-")
        self.addCleanup(lambda: __import__("shutil").rmtree(self.slot_dir, ignore_errors=True))
        self.env = {
            "RSSNEWS_FEED_PARSER_MODE": "rust_canary",
            "RSSNEWS_FEED_PARSER_ALLOWLIST": "1",
            "RSSNEWS_FEED_PARSER_SLOT_DIR": self.slot_dir,
            "RSSNEWS_FEED_PARSER_TEST_BINARY": "1",
        }
        cache.delete(feed_diagnostics.parser_cache_key(1))
        feed_parser_adapter.reset_runtime_state()

    def _payload_binary(self, payload):
        binary = fake_binary(payload)
        self.addCleanup(lambda: os.path.exists(binary) and os.unlink(binary))
        return binary

    def _parse_payload(self, payload, mode="rust_canary"):
        binary = self._payload_binary(payload)
        env = dict(self.env, RSSNEWS_FEED_PARSER_BINARY=binary)
        with mock.patch.dict(os.environ, env, clear=False):
            parsed = feed_parser_adapter.parse_xml(SAMPLE_RSS, feed_id=1)
        return parsed, feed_diagnostics.load_parser_result(1)

    def test_malformed_link_list_is_rejected_without_exception(self):
        payload = json.loads(json.dumps(RUST_PAYLOAD))
        payload["feed"]["links"] = 1
        _, diagnostic = self._parse_payload(payload)
        self.assertEqual(diagnostic["used"], "python")
        self.assertEqual(diagnostic["error"], "invalid_payload:feed.links_not_list")

    def test_malformed_feed_type_is_rejected(self):
        payload = json.loads(json.dumps(RUST_PAYLOAD))
        payload["feed_type"] = []
        _, diagnostic = self._parse_payload(payload)
        self.assertEqual(diagnostic["error"], "invalid_payload:feed_type_unsupported")

    def test_stats_over_limit_is_rejected(self):
        payload = json.loads(json.dumps(RUST_PAYLOAD))
        payload["stats"]["decompressed_bytes"] = 999999999
        _, diagnostic = self._parse_payload(payload)
        self.assertEqual(diagnostic["error"], "invalid_payload:stats.decompressed_bytes_range")
        payload = json.loads(json.dumps(RUST_PAYLOAD))
        payload["stats"]["max_depth"] = 999999
        _, diagnostic = self._parse_payload(payload)
        self.assertEqual(diagnostic["error"], "invalid_payload:stats.max_depth_range")

    def test_unknown_error_code_is_not_trusted(self):
        error = {
            "schema": feed_parser_adapter.SCHEMA,
            "protocol_version": feed_parser_adapter.PROTOCOL_VERSION,
            "ok": False,
            "error": {"code": "unrecognized_code", "message": "x"},
        }
        binary = shell_binary("cat >/dev/null\nprintf '%s\\n' " + json.dumps(json.dumps(error)) + "\nexit 1\n")
        self.addCleanup(lambda: os.path.exists(binary) and os.unlink(binary))
        with mock.patch.dict(os.environ, dict(self.env, RSSNEWS_FEED_PARSER_BINARY=binary), clear=False):
            feed_parser_adapter.parse_xml(SAMPLE_RSS, feed_id=1)
        self.assertEqual(feed_diagnostics.load_parser_result(1)["error"], "unrecognized_error_code")

    def test_deep_json_is_rejected(self):
        nested = "[" * 80 + "]" * 80
        binary = shell_binary("cat >/dev/null\nprintf '%s\\n' " + json.dumps(nested) + "\n")
        self.addCleanup(lambda: os.path.exists(binary) and os.unlink(binary))
        with mock.patch.dict(os.environ, dict(self.env, RSSNEWS_FEED_PARSER_BINARY=binary), clear=False):
            feed_parser_adapter.parse_xml(SAMPLE_RSS, feed_id=1)
        self.assertEqual(feed_diagnostics.load_parser_result(1)["error"], "invalid_json")

    def test_shared_slots_bound_independent_processes(self):
        # Hold both host-wide flock slots from a separate process.
        holder = subprocess.Popen(
            [sys.executable, "-c", (
                "import fcntl, os, sys, time; base=sys.argv[1]; fds=[]\n"
                "for i in range(2):\n"
                " f=open(os.path.join(base, 'slot-%d.lock' % i), 'a+');"
                " fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB); fds.append(f)\n"
                "print('held', flush=True); time.sleep(30)\n"
            ), self.slot_dir],
            stdout=subprocess.PIPE, text=True,
        )
        self.addCleanup(holder.kill)
        self.assertEqual(holder.stdout.readline().strip(), "held")
        binary = self._payload_binary(RUST_PAYLOAD)
        with mock.patch.dict(os.environ, dict(self.env, RSSNEWS_FEED_PARSER_BINARY=binary), clear=False):
            feed_parser_adapter.parse_xml(SAMPLE_RSS, feed_id=1)
        self.assertEqual(feed_diagnostics.load_parser_result(1)["error"], "busy")
        holder.kill()
        holder.wait(timeout=5)

    def test_shared_cooldown_is_visible_across_processes(self):
        state_path = Path(self.slot_dir, "state.json")
        state_path.write_text(json.dumps({
            "version": 2, "generation": 1, "failures": 3,
            "cooldown_until": time.time() + 60,
        }))
        os.chmod(state_path, 0o600)
        binary = self._payload_binary(RUST_PAYLOAD)
        with mock.patch.dict(os.environ, dict(self.env, RSSNEWS_FEED_PARSER_BINARY=binary), clear=False):
            feed_parser_adapter.parse_xml(SAMPLE_RSS, feed_id=1)
        self.assertEqual(feed_diagnostics.load_parser_result(1)["error"], "cooldown")

    def test_attempt_id_binds_ingest_and_rejects_stale_or_duplicate(self):
        binary = self._payload_binary(RUST_PAYLOAD)
        with mock.patch.dict(os.environ, dict(self.env, RSSNEWS_FEED_PARSER_BINARY=binary), clear=False):
            parsed = feed_parser_adapter.parse_xml(SAMPLE_RSS, feed_id=1, source="refresh")
        attempt = getattr(parsed, "_parser_attempt_id", None)
        self.assertTrue(attempt)
        diagnostic = feed_diagnostics.load_parser_result(1)
        self.assertEqual(diagnostic["attempt_id"], attempt)
        self.assertTrue(feed_diagnostics.record_parser_ingest(
            1, {"new": 1, "updated": 0, "same": 0, "error": 0}, ["s1"], attempt_id=attempt,
        ))
        self.assertFalse(feed_diagnostics.record_parser_ingest(
            1, {"new": 2, "updated": 0, "same": 0, "error": 0}, ["s1"], attempt_id=attempt,
        ))
        self.assertEqual(feed_diagnostics.load_parser_result(1)["ingest"]["new"], 1)
        self.assertFalse(feed_diagnostics.record_parser_ingest(1, {}, [], attempt_id="stale-attempt"))

    def test_probe_refresh_separation_and_late_ingest(self):
        binary = self._payload_binary(RUST_PAYLOAD)
        with mock.patch.dict(os.environ, dict(self.env, RSSNEWS_FEED_PARSER_BINARY=binary), clear=False):
            prose = feed_parser_adapter.parse_xml(SAMPLE_RSS, feed_id=1, source="probe")
            probe_attempt = getattr(prose, "_parser_attempt_id")
            refresh = feed_parser_adapter.parse_xml(SAMPLE_RSS, feed_id=1, source="refresh")
            refresh_attempt = getattr(refresh, "_parser_attempt_id")
        self.assertNotEqual(probe_attempt, refresh_attempt)
        self.assertEqual(feed_diagnostics.load_parser_result(1)["source"], "refresh")
        self.assertFalse(feed_diagnostics.record_parser_ingest(1, {}, [], attempt_id=probe_attempt))
        self.assertTrue(feed_diagnostics.record_parser_ingest(1, {}, [], attempt_id=refresh_attempt))

    def test_payload_with_invalid_media_types_falls_back(self):
        payload = json.loads(json.dumps(RUST_PAYLOAD))
        payload["feed"]["entries"][0]["media_content"] = [{"url": "https://example.com/x", "type": "text/html", "medium": "video", "size": 1, "width": 1, "height": 1}]
        _, diagnostic = self._parse_payload(payload)
        self.assertEqual(diagnostic["used"], "python")
        self.assertTrue(diagnostic["fallback"])

    def test_health_row_exposes_attempt_matches_and_hides_secret(self):
        from apps.reader.views.health import _parser_rows
        binary = self._payload_binary(RUST_PAYLOAD)
        with mock.patch.dict(os.environ, dict(self.env, RSSNEWS_FEED_PARSER_BINARY=binary, RUNTIME_COMMIT="abc123"), clear=False):
            parsed = feed_parser_adapter.parse_xml(SAMPLE_RSS, feed_id=1, source="refresh")
            attempt = getattr(parsed, "_parser_attempt_id")
            feed_diagnostics.record_parser_ingest(1, {}, [], attempt_id=attempt)
        row = _parser_rows([1])[1]
        self.assertEqual(row["ingest_attempt_matches"], True)
        self.assertEqual(row["attempt_id"], attempt)
        self.assertEqual(row["source"], "refresh")
        self.assertNotIn("secret", row)


class R41StaticCachePolicyTests(SimpleTestCase):
    def test_manifest_revalidates_while_fingerprinted_assets_stay_immutable(self):
        from utils.staticfiles import _cache_control
        self.assertEqual(
            _cache_control("staticfiles.json"),
            "no-cache, max-age=0, must-revalidate",
        )
        self.assertEqual(
            _cache_control("build-info.json"),
            "no-cache, max-age=0, must-revalidate",
        )
        self.assertEqual(
            _cache_control("js/common.89cdc387929f.js"),
            "public, max-age=31536000, immutable",
        )
        self.assertEqual(_cache_control("favicon.ico"), "public, max-age=604800")
