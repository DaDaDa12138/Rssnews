import fcntl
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


class R42SharedStateTests(SimpleTestCase):
    def setUp(self):
        self.slot_dir = tempfile.mkdtemp(prefix="r42-slots-")
        self.addCleanup(lambda: __import__("shutil").rmtree(self.slot_dir, ignore_errors=True))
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
        self.binary = fake_binary(RUST_PAYLOAD)
        self.addCleanup(lambda: os.path.exists(self.binary) and os.unlink(self.binary))

    def _write_state(self, payload, mode=0o600):
        path = Path(self.slot_dir, "state.json")
        if isinstance(payload, bytes):
            path.write_bytes(payload)
        else:
            path.write_text(json.dumps(payload))
        os.chmod(path, mode)

    def _parse(self):
        with mock.patch.dict(os.environ, {"RSSNEWS_FEED_PARSER_BINARY": self.binary}, clear=False):
            return feed_parser_adapter.parse_xml(SAMPLE_RSS, feed_id=1, source="refresh")

    def test_list_state_falls_back_to_python_without_exception(self):
        self._write_state([])
        parsed = self._parse()
        self.assertTrue(parsed.get("entries"))
        self.assertEqual(feed_diagnostics.load_parser_result(1)["used"], "python")
        self.assertEqual(feed_diagnostics.load_parser_result(1)["error"], "state_corrupt")

    def test_bad_state_types_fall_back_to_python(self):
        self._write_state({"failures": "bad", "cooldown_until": 0})
        self._parse()
        diagnostic = feed_diagnostics.load_parser_result(1)
        self.assertEqual(diagnostic["used"], "python")
        self.assertEqual(diagnostic["error"], "state_schema")

    def test_state_nan_and_oversized_are_bounded(self):
        self._write_state(b'{"version":2,"generation":1,"failures":1,"cooldown_until":NaN}')
        self._parse()
        self.assertEqual(feed_diagnostics.load_parser_result(1)["error"], "state_corrupt")
        self._write_state(b"x" * 5000)
        self._parse()
        self.assertEqual(feed_diagnostics.load_parser_result(1)["error"], "state_too_large")

    def test_state_lock_held_is_bounded(self):
        lock_path = Path(self.slot_dir, "state.lock")
        lock_path.touch(mode=0o600)
        holder = subprocess.Popen([
            sys.executable, "-c",
            "import fcntl,sys,time; f=open(sys.argv[1],'r+'); fcntl.flock(f.fileno(), fcntl.LOCK_EX); print('held', flush=True); time.sleep(5)",
            str(lock_path),
        ], stdout=subprocess.PIPE, text=True)
        self.addCleanup(holder.kill)
        self.assertEqual(holder.stdout.readline().strip(), "held")
        started = time.monotonic()
        self._parse()
        elapsed = time.monotonic() - started
        self.assertLess(elapsed, 2.0)
        self.assertEqual(feed_diagnostics.load_parser_result(1)["error"], "state_lock_unavailable")
        holder.kill()
        holder.wait(timeout=5)

    def test_late_success_cannot_clear_active_cooldown(self):
        self._write_state({"version": 2, "generation": 3, "failures": 3, "cooldown_until": time.time() + 60})
        self.assertEqual(feed_parser_adapter._note_shared_success(3), "cooldown")
        state, reason = feed_parser_adapter._shared_state_snapshot()
        self.assertIsNone(reason)
        self.assertGreater(state["cooldown_until"], time.time() + 30)
        self.assertEqual(state["generation"], 3)

    def test_stale_generation_success_is_rejected(self):
        self._write_state({"version": 2, "generation": 5, "failures": 1, "cooldown_until": 0})
        self.assertEqual(feed_parser_adapter._note_shared_success(4), "stale_generation")
        state, _ = feed_parser_adapter._shared_state_snapshot()
        self.assertEqual(state["generation"], 5)
        self.assertEqual(state["failures"], 1)

    def test_failure_state_schema_is_not_mutated(self):
        self._write_state({"version": 2, "generation": 1, "failures": "bad", "cooldown_until": 0})
        self.assertEqual(feed_parser_adapter._note_shared_failure(), "state_schema")
        state, reason = feed_parser_adapter._shared_state_snapshot()
        self.assertEqual(reason, "state_schema")
        self.assertIsNone(state)


class R42DiagnosticsCasTests(SimpleTestCase):
    def setUp(self):
        cache.delete(feed_diagnostics.parser_cache_key(1))
        cache.delete(feed_diagnostics.parser_probe_cache_key(1))
        cache.delete(feed_diagnostics._generation_state_key(1))
        cache.delete(feed_diagnostics._generation_state_key(1, probe=True))
        self.gen, self.epoch = feed_diagnostics.allocate_parser_generation(1)
        feed_diagnostics.store_parser_result(1, {
            "attempt_id": "a1", "generation": self.gen, "generation_epoch": self.epoch,
            "source": "refresh", "used": "python",
            "entries": 1, "checked_at": "2026-12-21T00:00:00Z",
        })

    def test_acquire_false_skips_write_and_keeps_existing(self):
        lock = mock.Mock()
        lock.acquire.return_value = False
        with mock.patch.object(cache, "lock", return_value=lock):
            self.assertFalse(feed_diagnostics.store_parser_result(1, {
                "attempt_id": "a2", "generation": 3, "source": "refresh", "used": "rust",
            }))
            self.assertFalse(feed_diagnostics.record_parser_ingest(
                1, {"new": 1}, ["s"], attempt_id="a1",
            ))
        self.assertEqual(feed_diagnostics.load_parser_result(1)["attempt_id"], "a1")
        self.assertNotIn("ingest", feed_diagnostics.load_parser_result(1))

    def test_lost_lock_ownership_skips_write(self):
        lock = mock.Mock()
        lock.acquire.return_value = True
        lock.owned.return_value = False
        with mock.patch.object(cache, "lock", return_value=lock):
            self.assertFalse(feed_diagnostics.store_parser_result(1, {
                "attempt_id": "a2", "generation": 3, "source": "refresh", "used": "rust",
            }))
            self.assertFalse(feed_diagnostics.record_parser_ingest(
                1, {"new": 1}, ["s"], attempt_id="a1",
            ))
        self.assertEqual(feed_diagnostics.load_parser_result(1)["attempt_id"], "a1")

    def test_real_redis_lock_contention_skips_without_waiting(self):
        import threading
        acquired = threading.Event()
        release = threading.Event()

        def holder():
            with feed_diagnostics._parser_lock(1):
                acquired.set()
                release.wait(2)

        thread = threading.Thread(target=holder)
        thread.start()
        try:
            self.assertTrue(acquired.wait(2))
            self.assertFalse(feed_diagnostics.store_parser_result(1, {
                "attempt_id": "a2", "generation": 3, "source": "refresh", "used": "rust",
            }))
        finally:
            release.set()
            thread.join(timeout=3)
        self.assertEqual(feed_diagnostics.load_parser_result(1)["attempt_id"], "a1")

    def test_older_generation_cannot_overwrite_newer(self):
        gen2, epoch2 = feed_diagnostics.allocate_parser_generation(1)
        self.assertFalse(feed_diagnostics.store_parser_result(1, {
            "attempt_id": "old", "generation": self.gen, "generation_epoch": self.epoch,
            "source": "refresh", "used": "rust",
        }))
        self.assertTrue(feed_diagnostics.store_parser_result(1, {
            "attempt_id": "new", "generation": gen2, "generation_epoch": epoch2,
            "source": "refresh", "used": "rust",
        }))
        self.assertEqual(feed_diagnostics.load_parser_result(1)["attempt_id"], "new")

    def test_probe_does_not_replace_refresh_or_receive_ingest(self):
        pgen, pepoch = feed_diagnostics.allocate_parser_generation(1, probe=True)
        self.assertTrue(feed_diagnostics.store_parser_result(1, {
            "attempt_id": "p1", "generation": pgen, "generation_epoch": pepoch,
            "source": "probe", "used": "python",
        }))
        self.assertEqual(feed_diagnostics.load_parser_result(1)["attempt_id"], "a1")
        self.assertEqual(feed_diagnostics.load_parser_probe_result(1)["attempt_id"], "p1")
        self.assertFalse(feed_diagnostics.record_parser_ingest(1, {}, [], attempt_id="p1"))

    def test_ingest_is_idempotent_and_attempt_bound(self):
        self.assertTrue(feed_diagnostics.record_parser_ingest(
            1, {"new": 1, "updated": 0, "same": 0, "error": 0}, ["s1"], attempt_id="a1",
        ))
        self.assertFalse(feed_diagnostics.record_parser_ingest(
            1, {"new": 2}, ["s1"], attempt_id="a1",
        ))
        self.assertFalse(feed_diagnostics.record_parser_ingest(1, {}, [], attempt_id="other"))
        self.assertEqual(feed_diagnostics.load_parser_result(1)["ingest"]["new"], 1)


class R42ParityContentTests(SimpleTestCase):
    def test_rust_content_canonicalization_uses_sanitizer(self):
        payload = json.loads(json.dumps(RUST_PAYLOAD))
        entry = payload["feed"]["entries"][0]
        entry["summary"] = '<p>Hello <script>alert(1)</script><b>world</b></p>'
        entry["summary_detail"] = {"type": "text/html", "value": entry["summary"], "language": None, "base": None}
        entry["content"] = [{
            "type": "text/html", "value": '<p>Body <img src="https://example.com/x.png" onerror="alert(1)"></p>',
            "language": None, "base": None,
        }]
        canon = feed_parser_adapter._canonical_rust(payload, "utf-8")
        serialized = json.dumps(canon)
        self.assertNotIn("<script", serialized.lower())
        self.assertNotIn("onerror", serialized.lower())
        self.assertIn("Body", serialized)


class R42ProcessAndParityTests(SimpleTestCase):
    def setUp(self):
        self.slot_dir = tempfile.mkdtemp(prefix="r42-proc-")
        self.addCleanup(lambda: __import__("shutil").rmtree(self.slot_dir, ignore_errors=True))

    def test_four_processes_share_at_most_two_rust_slots(self):
        barrier = Path(self.slot_dir, "go")
        events = Path(self.slot_dir, "events")
        script = Path(self.slot_dir, "hold_slot.py")
        script.write_text(
            "import fcntl, os, sys, time\n"
            "sys.path.insert(0, os.getcwd())\n"
            "from utils import feed_parser_adapter as a\n"
            "while not os.path.exists(sys.argv[1]):\n"
            "    time.sleep(0.005)\n"
            "with a._shared_rust_slot() as ok:\n"
            "    if not ok:\n"
            "        print('busy', flush=True)\n"
            "    else:\n"
            "        with open(sys.argv[2], 'a') as f:\n"
            "            fcntl.flock(f, fcntl.LOCK_EX)\n"
            "            f.write('start %s\\n' % time.monotonic())\n"
            "            f.flush()\n"
            "        time.sleep(0.5)\n"
            "        with open(sys.argv[2], 'a') as f:\n"
            "            fcntl.flock(f, fcntl.LOCK_EX)\n"
            "            f.write('end %s\\n' % time.monotonic())\n"
            "            f.flush()\n"
        )
        env = dict(os.environ, RSSNEWS_FEED_PARSER_SLOT_DIR=str(self.slot_dir), RSSNEWS_FEED_PARSER_TEST_BINARY="1")
        procs = [subprocess.Popen([sys.executable, str(script), str(barrier), str(events)], env=env, stdout=subprocess.PIPE, text=True) for _ in range(4)]
        barrier.touch()
        try:
            outputs = [p.communicate(timeout=10)[0] for p in procs]
        finally:
            for p in procs:
                if p.poll() is None:
                    p.kill()
                    p.wait(timeout=5)
        self.assertEqual(sum('busy' in out for out in outputs), 2)
        active = 0
        peak = 0
        for line in sorted(events.read_text().splitlines(), key=lambda x: float(x.split()[1])):
            if line.startswith("start"):
                active += 1
                peak = max(peak, active)
            else:
                active -= 1
        self.assertLessEqual(peak, 2)
        self.assertGreaterEqual(peak, 1)
        with feed_parser_adapter._shared_rust_slot() as ok:
            self.assertTrue(ok)

    def test_rust_exception_returns_python_without_cooldown(self):
        env = mock.patch.dict(os.environ, {
            "RSSNEWS_FEED_PARSER_MODE": "rust_canary",
            "RSSNEWS_FEED_PARSER_ALLOWLIST": "1",
            "RSSNEWS_FEED_PARSER_SLOT_DIR": self.slot_dir,
            "RSSNEWS_FEED_PARSER_TEST_BINARY": "1",
        }, clear=False)
        env.start()
        self.addCleanup(env.stop)
        feed_parser_adapter.reset_runtime_state()
        with mock.patch.object(feed_parser_adapter, "_run_rust", side_effect=RuntimeError("boom")):
            parsed = feed_parser_adapter.parse_xml(SAMPLE_RSS, feed_id=1, source="refresh")
        self.assertTrue(parsed.get("entries"))
        diagnostic = feed_diagnostics.load_parser_result(1)
        self.assertEqual(diagnostic["used"], "python")
        self.assertEqual(diagnostic["error"], "adapter_error")
        self.assertEqual(feed_parser_adapter._shared_state_remaining(), 0.0)

    def test_rich_fixture_parity_with_release_binary(self):
        binary = Path("/srv/newsblur/rust/target/release/feed_core")
        fixture = Path(__file__).resolve().parents[2] / "tests/fixtures/r42/parity_rich.xml"
        if not binary.exists() or not fixture.exists():
            self.skipTest("release binary or rich fixture unavailable")
        env = mock.patch.dict(os.environ, {
            "RSSNEWS_FEED_PARSER_MODE": "shadow",
            "RSSNEWS_FEED_PARSER_ALLOWLIST": "1",
            "RSSNEWS_FEED_PARSER_SLOT_DIR": self.slot_dir,
            "RSSNEWS_FEED_PARSER_TEST_BINARY": "1",
            "RSSNEWS_FEED_PARSER_BINARY": str(binary),
        }, clear=False)
        env.start()
        self.addCleanup(env.stop)
        feed_parser_adapter.reset_runtime_state()
        parsed = feed_parser_adapter.parse_xml(fixture.read_bytes(), feed_id=1, source="refresh")
        self.assertTrue(parsed.get("entries"))
        diagnostic = feed_diagnostics.load_parser_result(1)
        self.assertEqual(diagnostic["used"], "python")
        self.assertTrue(diagnostic["rust_ok"])
        self.assertEqual(diagnostic["mismatches"], [])
