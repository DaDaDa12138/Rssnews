"""Storage maintenance and deploy capacity gates (R51)."""

import hashlib
import json
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MAINT = ROOT / "deploy" / "ops" / "storage-maintenance.py"
GATE = ROOT / "deploy" / "ops" / "capacity-gate.sh"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_full(path, stamp, valid=True):
    path.mkdir(parents=True)
    created = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - stamp * 86400))
    (path / "manifest.json").write_text(json.dumps({
        "manifest_version": 4 if valid else 3,
        "created_at": created,
        "redis": {
            "keys_total": 1, "rs_keys": 0, "keys_with_ttl": 0,
            "durable_keys": 1, "durable_digest": "0" * 64, "rs_digest": "0" * 64,
            "rs_card_digest": "0" * 64, "rs_members_digest": "0" * 64,
            "rs_non_set": 0, "ttl_digest": "0" * 64, "ttl_file": "redis-ttl.json",
        },
    }))
    for name in ("postgres.dump", "redis.rdb", "media.tar.gz", "redis-dbs.json",
                 "redis-dbs.txt", "redis-ttl.json", "media-members.json"):
        (path / name).write_text("fixture-" + name + "\n")
    lines = ["%s  %s" % (sha(path / name), name) for name in (
        "postgres.dump", "redis.rdb", "media.tar.gz", "redis-dbs.json",
        "redis-dbs.txt", "redis-ttl.json", "media-members.json", "manifest.json")]
    (path / "SHA256SUMS").write_text("\n".join(lines) + "\n")
    if valid:
        subprocess.run(["python3", str(ROOT / "deploy" / "ops" / "backup_verified.py"),
                        "write", str(path)], check=True, capture_output=True)
    os.utime(path, (time.time() - stamp * 86400, time.time() - stamp * 86400))


class StorageMaintenanceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.backups = self.root / "backups"
        self.state = self.root / "state"
        self.backups.mkdir()
        self.state.mkdir()
        for i in range(6):
            write_full(self.backups / ("full-202612%02d-010000" % (18 + i)), 5 - i)
        for i in range(8):
            path = self.backups / ("newsblur-202612%02d-010000.dump" % (10 + i))
            path.write_text("x")
            os.utime(path, (time.time() - i * 86400, time.time() - i * 86400))
        for i in range(5):
            for name in (".env", "docker-compose.yml"):
                (self.state / ("%s.bak-202612%02d-010000" % (name, 10 + i))).write_text("x")
        (self.state / ".deploy-state").write_text(
            "phase=succeeded\ncurrent_tag=cur\nprevious_tag=prev\ncandidate_tag=cur\nstamp=20261223-010000\n"
        )
        (self.state / ".last-full-backup").write_text(
            str(self.backups / "full-20261223-010000") + "\n"
        )
        (self.backups / "newsblur-20261223-010000.dump").write_text("x")
        (self.state / ".last-backup").write_text(
            str(self.backups / "newsblur-20261223-010000.dump") + "\n"
        )

    def run_maint(self, *args):
        return subprocess.run(
            ["python3", str(MAINT), "--backup-dir", str(self.backups),
             "--state-dir", str(self.state), "--no-docker", "--json", *args],
            text=True, capture_output=True, timeout=60,
        )

    def test_dry_run_is_read_only_and_apply_is_idempotent(self):
        before = sorted(p.name for p in self.backups.iterdir())
        dry = self.run_maint()
        self.assertEqual(dry.returncode, 0, dry.stderr)
        report = json.loads(dry.stdout)
        self.assertEqual(report["mode"], "dry-run")
        self.assertEqual(sorted(p.name for p in self.backups.iterdir()), before)
        self.assertEqual(len(report["full_backups"]["keep"]), 3)
        self.assertGreater(len(report["full_backups"]["delete"]), 0)
        self.assertFalse(set(report["full_backups"]["delete"]) & set(report["failed_backups"]["delete"]))
        applied = self.run_maint("--apply")
        self.assertEqual(applied.returncode, 0, applied.stderr)
        after = sorted(p.name for p in self.backups.glob("full-*"))
        self.assertEqual(len(after), 3)
        again = self.run_maint("--apply")
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertEqual(json.loads(again.stdout)["delete"]["full_backups"], [])
        # 7 days of daily dumps plus the protected pointer/newest dump.
        self.assertEqual(len(list(self.backups.glob("newsblur-*.dump"))), 8)

    def test_invalid_partial_samples_are_bounded_not_kept_as_full(self):
        for i in range(7):
            bad = self.backups / ("full-202612%02d-020000.partial.%d" % (10 + i, i))
            bad.mkdir()
            (bad / "manifest.json").write_text("{}")
            os.utime(bad, (time.time() - i * 86400, time.time() - i * 86400))
        report = json.loads(self.run_maint().stdout)
        self.assertLessEqual(len(report["failed_backups"]["keep"]), 5)
        self.assertGreater(len(report["failed_backups"]["delete"]), 0)

    def test_legacy_full_is_kept_and_not_mislabeled_as_failed(self):
        legacy = self.backups / "full-20261224-010000"
        write_full(legacy, 0, valid=False)
        report = json.loads(self.run_maint().stdout)
        self.assertGreaterEqual(report["legacy_backups"]["total"], 1)
        self.assertIn(str(legacy.resolve()), report["legacy_backups"]["keep"])
        self.assertNotIn(str(legacy.resolve()), report["failed_backups"]["keep"])
        self.assertNotIn(str(legacy.resolve()), report["failed_backups"]["delete"])
        self.assertIn(str(legacy.resolve()), report["full_backups"]["keep"])

    def test_deploy_pointer_is_protected(self):
        pointer = self.backups / "full-20261218-010000"
        (self.state / ".previous-full-backup").write_text(str(pointer) + "\n")
        report = json.loads(self.run_maint().stdout)
        self.assertIn(str(pointer.resolve()), report["full_backups"]["keep"])

    def test_deploy_detail_directory_is_protected(self):
        pointer = self.backups / "full-20261218-010000"
        state = (self.state / ".deploy-state").read_text()
        state += "detail=backup=%s\n" % pointer
        (self.state / ".deploy-state").write_text(state)
        report = self.run_maint()
        self.assertEqual(report.returncode, 0, report.stderr)
        data = json.loads(report.stdout)
        self.assertIn(str(pointer.resolve()), data["full_backups"]["keep"])

    def test_deploy_lock_refuses_apply(self):
        (self.state / ".deploy.lock").write_text("lock\n")
        result = self.run_maint("--apply")
        self.assertEqual(result.returncode, 75)

    def test_apply_refuses_when_verified_floor_is_missing(self):
        fulls = sorted(self.backups.glob("full-*"))
        for path in fulls[1:]:
            (path / ".verified").unlink()
        result = self.run_maint("--apply")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(len(list(self.backups.glob("full-*"))), len(fulls))

    @unittest.skipUnless(os.geteuid() == 0, "root operator only")
    def test_root_operator_allows_app_owned_state_dir(self):
        os.chown(self.state, 1000, 1000)
        report = self.run_maint()
        self.assertEqual(report.returncode, 0, report.stderr)

    def test_invalid_pointer_target_is_still_protected(self):
        pointer = self.backups / "full-20261218-010000"
        (pointer / ".verified").unlink()
        (self.state / ".previous-full-backup").write_text(str(pointer) + "\n")
        report = json.loads(self.run_maint().stdout)
        self.assertIn(str(pointer.resolve()), report["full_backups"]["keep"])


class CapacityGateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.backups = self.root / "backups"
        self.docker = self.root / "docker"
        (self.backups / "full-20261223-010000").mkdir(parents=True)
        self.docker.mkdir()

    def run_gate(self, **env):
        environment = os.environ.copy()
        environment.update({
            "DOCKER_ROOT": str(self.docker),
            "MIN_FREE_BYTES": "0",
            "EXTRA_PEAK_BYTES": "0",
            "MAX_USE_PCT": "100",
            "MAX_INODE_PCT": "100",
            "DEFAULT_FULL_ESTIMATE_BYTES": "0",
        })
        environment.update(env)
        return subprocess.run(["bash", str(GATE), str(self.backups)],
                              env=environment, text=True, capture_output=True, timeout=60)

    def test_gate_passes_with_fixture_roots(self):
        result = self.run_gate()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("[capacity] PASS", result.stdout)

    def test_gate_refuses_insufficient_reserve(self):
        result = self.run_gate(MIN_FREE_BYTES=str(10 * 1024 * 1024 * 1024 * 1024))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("FAIL: backup", result.stderr)

    def test_gate_refuses_high_usage_percentage(self):
        result = self.run_gate(MAX_USE_PCT="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("used", result.stderr)


if __name__ == "__main__":
    unittest.main()
