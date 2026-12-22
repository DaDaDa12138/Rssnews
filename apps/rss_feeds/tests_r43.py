import json
import os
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
from utils import feed_parser_adapter


class R43SharedStateTests(SimpleTestCase):
    def setUp(self):
        self.slot_dir = tempfile.mkdtemp(prefix="r43-slots-")
        self.addCleanup(lambda: __import__("shutil").rmtree(self.slot_dir, ignore_errors=True))
        os.chmod(self.slot_dir, 0o700)
        self.env_patch = mock.patch.dict(os.environ, {
            "RSSNEWS_FEED_PARSER_MODE": "rust_canary",
            "RSSNEWS_FEED_PARSER_ALLOWLIST": "1",
            "RSSNEWS_FEED_PARSER_SLOT_DIR": self.slot_dir,
            "RSSNEWS_FEED_PARSER_TEST_BINARY": "1",
        }, clear=False)
        self.env_patch.start()
        self.addCleanup(self.env_patch.stop)
        cache.delete(feed_diagnostics.parser_cache_key(1))
        feed_parser_adapter.reset_runtime_state()

    def _write_state(self, payload):
        path = Path(self.slot_dir, "state.json")
        if isinstance(payload, bytes):
            path.write_bytes(payload)
        else:
            path.write_text(json.dumps(payload))
        os.chmod(path, 0o600)

    def test_huge_integer_is_schema_not_overflow(self):
        raw = ('{"version":2,"generation":1,"failures":1,"cooldown_until":'
               + "9" * 400 + "}")
        self._write_state(raw.encode())
        state, reason = feed_parser_adapter._shared_state_status()
        self.assertIsNone(state)
        self.assertEqual(reason, "state_schema")

    def test_duplicate_keys_extra_fields_and_float_version_are_rejected(self):
        self._write_state(b'{"version":2,"version":2,"generation":1,"failures":0,"cooldown_until":0}')
        self.assertEqual(feed_parser_adapter._shared_state_status()[1], "state_corrupt")
        self._write_state({"version": 2, "generation": 1, "failures": 0, "cooldown_until": 0, "extra": 1})
        self.assertEqual(feed_parser_adapter._shared_state_status()[1], "state_schema")
        self._write_state({"version": 2.0, "generation": 1, "failures": 0, "cooldown_until": 0})
        self.assertEqual(feed_parser_adapter._shared_state_status()[1], "state_schema")

    def test_fifo_state_is_rejected_without_blocking(self):
        path = Path(self.slot_dir, "state.json")
        os.mkfifo(path, 0o600)
        started = time.monotonic()
        state, reason = feed_parser_adapter._shared_state_status()
        self.assertLess(time.monotonic() - started, 1.0)
        self.assertIsNone(state)
        self.assertEqual(reason, "state_io")

    def test_dangling_symlink_is_not_absent(self):
        path = Path(self.slot_dir, "state.json")
        os.symlink("does-not-exist", path)
        state, reason = feed_parser_adapter._shared_state_status()
        self.assertIsNone(state)
        self.assertEqual(reason, "state_io")

    def test_write_failure_is_reported_and_local_cooldown_is_preserved(self):
        self._write_state({"version": 2, "generation": 2, "failures": 1, "cooldown_until": 0})
        with mock.patch.object(feed_parser_adapter, "_write_shared_state", return_value=False):
            self.assertEqual(feed_parser_adapter._note_shared_failure(), "state_write_failed")
        with feed_parser_adapter._STATE_LOCK:
            feed_parser_adapter._RUST_STATE["cooldown_until"] = time.monotonic() + 30
        with mock.patch.object(feed_parser_adapter, "_write_shared_state", return_value=False):
            self.assertEqual(feed_parser_adapter._note_success(2), "state_write_failed")
        self.assertGreater(feed_parser_adapter._local_cooldown_remaining(), 20)

    def test_generation_exhaustion_fails_closed(self):
        max_gen = feed_parser_adapter._MAX_GENERATION
        self._write_state({"version": 2, "generation": max_gen, "failures": 0, "cooldown_until": 0})
        self.assertEqual(feed_parser_adapter._note_shared_failure(), "generation_exhausted")
        state, reason = feed_parser_adapter._shared_state_snapshot()
        self.assertIsNone(reason)
        self.assertEqual(state["generation"], max_gen)

    def test_state_io_uses_the_same_directory_fd_as_the_lock(self):
        self._write_state({"version": 2, "generation": 7, "failures": 0, "cooldown_until": 0})
        old_dir = Path(self.slot_dir + ".old")
        real_lock = feed_parser_adapter._lock_state_dir

        def swap_after_lock(base):
            base_fd, lock_fd = real_lock(base)
            if base_fd is not None:
                os.rename(base, old_dir)
                os.mkdir(base, 0o700)
                os.chmod(base, 0o700)
                Path(base, "state.json").write_text(json.dumps({
                    "version": 2, "generation": 99, "failures": 0, "cooldown_until": 0,
                }))
                os.chmod(Path(base, "state.json"), 0o600)
            return base_fd, lock_fd

        try:
            with mock.patch.object(feed_parser_adapter, "_lock_state_dir", side_effect=swap_after_lock):
                state, reason = feed_parser_adapter._shared_state_snapshot()
            self.assertIsNone(reason)
            self.assertEqual(state["generation"], 7)
        finally:
            import shutil
            shutil.rmtree(self.slot_dir, ignore_errors=True)
            if old_dir.exists():
                os.rename(old_dir, self.slot_dir)

    def test_late_shared_success_does_not_clear_newer_local_failure(self):
        with feed_parser_adapter._STATE_LOCK:
            feed_parser_adapter._RUST_STATE["cooldown_until"] = time.monotonic() + 30
            feed_parser_adapter._RUST_STATE["consecutive_failures"] = 2
            feed_parser_adapter._RUST_STATE["local_epoch"] += 1

        def racing_success(generation):
            with feed_parser_adapter._STATE_LOCK:
                feed_parser_adapter._RUST_STATE["local_epoch"] += 1
            return None

        with mock.patch.object(feed_parser_adapter, "_note_shared_success", side_effect=racing_success):
            self.assertIsNone(feed_parser_adapter._note_success(1))
        self.assertGreater(feed_parser_adapter._local_cooldown_remaining(), 20)

    def test_rust_success_fails_closed_when_state_cannot_advance(self):
        self._write_state({"version": 2, "generation": 1, "failures": 0, "cooldown_until": 0})
        with mock.patch.object(feed_parser_adapter, "parser_binary", return_value="/bin/true"), \
             mock.patch.object(feed_parser_adapter, "_execute_rust", return_value=({"ok": True}, None)), \
             mock.patch.object(feed_parser_adapter, "_note_success", return_value="state_write_failed"):
            payload, error = feed_parser_adapter._run_rust(SAMPLE_RSS, base_url=None)
        self.assertIsNone(payload)
        self.assertEqual(error, "state_write_failed")

    def test_slot_recheck_aborts_on_newer_generation(self):
        self._write_state({"version": 2, "generation": 1, "failures": 0, "cooldown_until": 0})
        snapshots = [
            ({"version": 2, "generation": 1, "failures": 0, "cooldown_until": 0}, None),
            ({"version": 2, "generation": 2, "failures": 0, "cooldown_until": 0}, None),
        ]
        with mock.patch.object(feed_parser_adapter, "parser_binary", return_value="/bin/true"), \
             mock.patch.object(feed_parser_adapter, "_shared_state_snapshot", side_effect=snapshots), \
             mock.patch.object(feed_parser_adapter, "_execute_rust") as execute:
            payload, error = feed_parser_adapter._run_rust(SAMPLE_RSS, base_url=None)
        self.assertIsNone(payload)
        self.assertEqual(error, "stale_generation")
        execute.assert_not_called()


class R43DiagnosticsTests(SimpleTestCase):
    def setUp(self):
        self.feed_id = 1
        cache.delete(feed_diagnostics.parser_cache_key(self.feed_id))
        cache.delete(feed_diagnostics.parser_probe_cache_key(self.feed_id))
        cache.delete(feed_diagnostics._generation_state_key(self.feed_id))
        cache.delete(feed_diagnostics._generation_state_key(self.feed_id, probe=True))
        gen, epoch = feed_diagnostics.allocate_parser_generation(self.feed_id)
        self.assertIsNotNone(gen)
        feed_diagnostics.store_parser_result(self.feed_id, {
            "attempt_id": "a1", "generation": gen, "generation_epoch": epoch,
            "source": "refresh", "used": "python",
        })

    def test_same_generation_different_attempt_is_rejected(self):
        current = feed_diagnostics.load_parser_result(self.feed_id)
        self.assertFalse(feed_diagnostics.store_parser_result(self.feed_id, {
            "attempt_id": "a2", "generation": current["generation"],
            "generation_epoch": current["generation_epoch"],
            "source": "refresh", "used": "rust",
        }))
        self.assertEqual(feed_diagnostics.load_parser_result(self.feed_id)["attempt_id"], "a1")

    def test_missing_generation_cannot_replace(self):
        self.assertFalse(feed_diagnostics.store_parser_result(self.feed_id, {
            "attempt_id": "a2", "generation": None, "source": "refresh", "used": "rust",
        }))

    def test_epoch_eviction_restart_rejects_old_epoch(self):
        gen1, epoch1 = feed_diagnostics.allocate_parser_generation(self.feed_id)
        self.assertTrue(feed_diagnostics.store_parser_result(self.feed_id, {
            "attempt_id": "old", "generation": gen1, "generation_epoch": epoch1,
            "source": "refresh", "used": "rust",
        }))
        cache.delete(feed_diagnostics._generation_state_key(self.feed_id))
        gen2, epoch2 = feed_diagnostics.allocate_parser_generation(self.feed_id)
        self.assertNotEqual(epoch1, epoch2)
        self.assertGreaterEqual(gen2, 1)
        self.assertFalse(feed_diagnostics.store_parser_result(self.feed_id, {
            "attempt_id": "old-epoch", "generation": gen2, "generation_epoch": epoch1,
            "source": "refresh", "used": "rust",
        }))
        self.assertTrue(feed_diagnostics.store_parser_result(self.feed_id, {
            "attempt_id": "current-epoch", "generation": gen2, "generation_epoch": epoch2,
            "source": "refresh", "used": "rust",
        }))
        self.assertEqual(feed_diagnostics.load_parser_result(self.feed_id)["attempt_id"], "current-epoch")

    def test_newer_allocation_fences_late_old_result(self):
        gen, epoch = feed_diagnostics.allocate_parser_generation(self.feed_id)
        newer_gen, newer_epoch = feed_diagnostics.allocate_parser_generation(self.feed_id)
        self.assertEqual(newer_epoch, epoch)
        self.assertEqual(newer_gen, gen + 1)
        self.assertFalse(feed_diagnostics.store_parser_result(self.feed_id, {
            "attempt_id": "late", "generation": gen, "generation_epoch": epoch,
            "source": "refresh", "used": "rust",
        }))

    def test_target_changed_cas_is_rejected(self):
        lock = cache.lock(feed_diagnostics._PARSER_LOCK_KEY % self.feed_id, timeout=5, blocking_timeout=0.5)
        self.assertTrue(lock.acquire(blocking=True))
        try:
            expected = cache.get(feed_diagnostics.parser_cache_key(self.feed_id))
            cache.set(feed_diagnostics.parser_cache_key(self.feed_id), {
                "attempt_id": "other", "generation": 99, "source": "refresh", "used": "rust",
            }, timeout=60)
            self.assertFalse(feed_diagnostics._atomic_parser_write(
                lock, feed_diagnostics.parser_cache_key(self.feed_id),
                {"attempt_id": "mine", "generation": 100, "source": "refresh"},
                expected=expected,
            ))
        finally:
            lock.release()

    def test_probe_same_generation_different_attempt_is_rejected(self):
        pgen, pepoch = feed_diagnostics.allocate_parser_generation(self.feed_id, probe=True)
        self.assertTrue(feed_diagnostics.store_parser_result(self.feed_id, {
            "attempt_id": "p1", "generation": pgen, "generation_epoch": pepoch,
            "source": "probe", "used": "python",
        }))
        self.assertFalse(feed_diagnostics.store_parser_result(self.feed_id, {
            "attempt_id": "p2", "generation": pgen, "generation_epoch": pepoch,
            "source": "probe", "used": "python",
        }))
        self.assertEqual(feed_diagnostics.load_parser_probe_result(self.feed_id)["attempt_id"], "p1")


class R43ParseAttemptTests(SimpleTestCase):
    def test_parse_allocates_generation_before_feedparser(self):
        seen = {}
        original = feed_parser_adapter.feedparser.parse

        def fake_parse(*args, **kwargs):
            seen["during"] = feed_parser_adapter._shared_state_status()
            return original(*args, **kwargs)

        with tempfile.TemporaryDirectory() as slot:
            os.chmod(slot, 0o700)
            with mock.patch.dict(os.environ, {
                "RSSNEWS_FEED_PARSER_MODE": "python",
                "RSSNEWS_FEED_PARSER_SLOT_DIR": slot,
                "RSSNEWS_FEED_PARSER_TEST_BINARY": "1",
            }, clear=False), mock.patch.object(feed_parser_adapter.feedparser, "parse", side_effect=fake_parse):
                feed_parser_adapter.reset_runtime_state()
                feed_parser_adapter.parse_xml(SAMPLE_RSS, feed_id=1, source="refresh")
        self.assertEqual(seen["during"][1], None)


class R43TelemetryTests(SimpleTestCase):
    def setUp(self):
        self.today = __import__("datetime").datetime.now(__import__("datetime").timezone.utc).date().isoformat()
        from apps.rss_feeds.parser_telemetry import day_key
        try:
            cache.client.get_client().delete(day_key(self.today))
        except Exception:
            pass

    def tearDown(self):
        from django.core.cache import cache
        from apps.rss_feeds.parser_telemetry import day_key
        try:
            cache.client.get_client().delete(day_key(self.today))
        except Exception:
            pass

    def test_aggregate_is_bounded_and_has_no_feed_ids(self):
        from apps.rss_feeds.parser_telemetry import record_parse_attempt, summarize, day_key
        record_parse_attempt(77, {
            "mode": "shadow", "used": "python", "source": "refresh",
            "error": None, "entries": 20, "mismatches": ["feed.feed.language"],
        }, duration_ms=12.5, raw_bytes=5000)
        record_parse_attempt(78, {
            "mode": "shadow", "used": "python", "source": "refresh",
            "error": "timeout", "entries": 1, "mismatches": [],
        }, duration_ms=700, raw_bytes=100)
        data = summarize(self.today, self.today)
        totals = data["totals"]
        self.assertEqual(totals["attempts"], 2)
        self.assertEqual(totals["mode:shadow"], 2)
        self.assertEqual(totals["error:timeout"], 1)
        self.assertEqual(totals["mismatch:yes"], 1)
        self.assertEqual(totals["bytes:lt_2048"], 1)
        self.assertEqual(totals["bytes:lt_16384"], 1)
        from django.core.cache import cache
        raw = cache.client.get_client().hgetall(day_key(self.today))
        self.assertNotIn(b"77", b"".join(raw.keys()))
        self.assertNotIn(b"78", b"".join(raw.keys()))

    def test_missing_and_invalid_ranges_are_empty(self):
        from apps.rss_feeds.parser_telemetry import summarize
        self.assertEqual(summarize("2020-01-02", "2020-01-01")["totals"], {})
        self.assertEqual(summarize("not-a-date", "2020-01-01")["totals"], {})


class R43ParityLinkTests(SimpleTestCase):
    def test_atom_xml_lang_and_comment_links_match_release_binary(self):
        binary = Path("/srv/newsblur/rust/target/release/feed_core")
        fixture = Path(__file__).resolve().parents[2] / "tests/fixtures/r43/parity_links.xml"
        if not binary.exists() or not fixture.exists():
            self.skipTest("release binary or R43 fixture unavailable")
        slot_dir = tempfile.mkdtemp(prefix="r43-parity-")
        env = mock.patch.dict(os.environ, {
            "RSSNEWS_FEED_PARSER_MODE": "shadow",
            "RSSNEWS_FEED_PARSER_ALLOWLIST": "943",
            "RSSNEWS_FEED_PARSER_SLOT_DIR": slot_dir,
            "RSSNEWS_FEED_PARSER_TEST_BINARY": "1",
            "RSSNEWS_FEED_PARSER_BINARY": str(binary),
        }, clear=False)
        env.start()
        self.addCleanup(env.stop)
        feed_parser_adapter.reset_runtime_state()
        parsed = feed_parser_adapter.parse_xml(fixture.read_bytes(), feed_id=943, source="refresh")
        self.assertTrue(parsed.get("entries"))
        diagnostic = feed_diagnostics.load_parser_result(943)
        self.assertEqual(diagnostic["mismatches"], [])

    def test_rss_feed_language_and_link_match_release_binary(self):
        binary = Path("/srv/newsblur/rust/target/release/feed_core")
        fixture = Path(__file__).resolve().parents[2] / "tests/fixtures/r43/parity_rss_meta.xml"
        if not binary.exists() or not fixture.exists():
            self.skipTest("release binary or R43 fixture unavailable")
        slot_dir = tempfile.mkdtemp(prefix="r43-parity-rss-")
        env = mock.patch.dict(os.environ, {
            "RSSNEWS_FEED_PARSER_MODE": "shadow",
            "RSSNEWS_FEED_PARSER_ALLOWLIST": "944",
            "RSSNEWS_FEED_PARSER_SLOT_DIR": slot_dir,
            "RSSNEWS_FEED_PARSER_TEST_BINARY": "1",
            "RSSNEWS_FEED_PARSER_BINARY": str(binary),
        }, clear=False)
        env.start()
        self.addCleanup(env.stop)
        feed_parser_adapter.reset_runtime_state()
        parsed = feed_parser_adapter.parse_xml(fixture.read_bytes(), feed_id=944, source="refresh")
        self.assertEqual(parsed["feed"]["language"], "en-US")
        self.assertEqual(parsed["feed"]["link"], "https://example.com")
        diagnostic = feed_diagnostics.load_parser_result(944)
        self.assertEqual(diagnostic["mismatches"], [])
