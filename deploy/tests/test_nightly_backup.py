"""R53 nightly PostgreSQL-only backup contracts."""

import hashlib
import json
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NIGHTLY = ROOT / "deploy" / "ops" / "newsblur-backup.py"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class NightlyBackupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.backups = self.root / "backups"
        self.state = self.root / "state"
        self.bin = self.root / "bin"
        self.backups.mkdir()
        self.state.mkdir()
        self.bin.mkdir()
        fake = self.bin / "docker"
        fake.write_text(
            "#!/usr/bin/env bash\n"
            "set -euo pipefail\n"
            "if [ \"$1\" = exec ]; then\n"
            "  shift\n"
            "  if [ \"$1\" = -i ]; then shift; fi\n"
            "  shift\n"
            "  cmd=\"$1\"; shift || true\n"
            "  case \"$cmd\" in\n"
            "    psql) echo 1048576 ;;\n"
            "    pg_dump) printf 'fake-pg-dump-v1' ;;\n"
            "    pg_restore) cat >/dev/null; printf '; TOC\\n215; 1259 16385 TABLE public auth_group postgres\\n216; 0 0 TABLE DATA public auth_group postgres\\n' ;;\n"
            "    printenv) printf '%s' \"${FAKE_RUNTIME_COMMIT:-}\" ;;\n"
            "    *) echo bad-command >&2; exit 2 ;;\n"
            "  esac\n"
            "  exit 0\n"
            "fi\n"
            "exit 2\n"
        )
        fake.chmod(0o755)
        self.env = os.environ.copy()
        self.env.update({
            "PATH": str(self.bin) + os.pathsep + self.env.get("PATH", ""),
            "CAPACITY_RESERVE_BYTES": "0",
            "WARN_FREE_BYTES": "0",
            "MAX_GENERATIONS": "7",
            "RETAIN_DAYS": "7",
            "RUNTIME_COMMIT": "",
        })

    def run_nightly(self, **env):
        e = self.env.copy()
        e.update(env)
        return subprocess.run(
            ["python3", str(NIGHTLY), "--backup-dir", str(self.backups),
             "--state-dir", str(self.state)],
            env=e, text=True, capture_output=True, timeout=120,
        )

    def write_owned(self, name, age_days, content=b"old-dump"):
        path = self.backups / name
        path.write_bytes(content)
        stamp = time.time() - age_days * 86400
        os.utime(path, (stamp, stamp))
        meta = {"schema": "newsblur.nightly_backup.v1", "size": len(content),
                "sha256": sha(path), "created_at": "2026-01-01T00:00:00Z"}
        path.with_name(path.name + ".meta.json").write_text(json.dumps(meta))
        return path

    def test_success_creates_sidecar_pointer_and_result(self):
        result = self.run_nightly()
        self.assertEqual(result.returncode, 0, result.stderr)
        dumps = list(self.backups.glob("newsblur-*.dump"))
        self.assertEqual(len(dumps), 1)
        dump = dumps[0]
        self.assertEqual(dump.read_bytes(), b"fake-pg-dump-v1")
        self.assertTrue(dump.with_name(dump.name + ".meta.json").is_file())
        self.assertEqual((self.state / ".last-backup").read_text().strip(), str(dump))
        data = json.loads((self.state / ".last-nightly-backup.json").read_text())
        self.assertEqual(data["status"], "success")
        self.assertEqual(data["pg_restore"]["exit"], 0)
        self.assertEqual(data["pg_restore"]["table_count"], 1)
        self.assertEqual(data["pointer_after"], str(dump))
        self.assertEqual(data["dump"]["sha256"], sha(dump))

    def test_active_deploy_lock_skips_and_records_result(self):
        (self.state / ".deploy.lock").mkdir()
        (self.state / ".deploy.lock" / "owner").write_text(
            "pid=%d\nhost=%s\nstarted=%d\nid=x\n" % (os.getpid(), os.uname().nodename, int(time.time()))
        )
        result = self.run_nightly()
        self.assertEqual(result.returncode, 75)
        self.assertEqual(list(self.backups.glob("newsblur-*.dump")), [])
        data = json.loads((self.state / ".last-nightly-backup.json").read_text())
        self.assertEqual(data["status"], "skipped")
        self.assertEqual(data["deploy_lock"]["state"], "active")

    def test_capacity_failure_leaves_no_dump(self):
        result = self.run_nightly(CAPACITY_RESERVE_BYTES=str(10 ** 18))
        self.assertEqual(result.returncode, 1)
        self.assertEqual(list(self.backups.glob("newsblur-*.dump")), [])
        data = json.loads((self.state / ".last-nightly-backup.json").read_text())
        self.assertEqual(data["status"], "failed")
        self.assertIn("free", data["reason"])

    def test_rotation_caps_owned_dumps_but_keeps_legacy(self):
        for i in range(8):
            self.write_owned("newsblur-202601%02d-010000.dump" % (i + 1), 30 - i)
        legacy = self.backups / "newsblur-20251201-010000.dump"
        legacy.write_bytes(b"legacy")
        result = self.run_nightly()
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads((self.state / ".last-nightly-backup.json").read_text())
        self.assertTrue(legacy.exists())
        owned = [p for p in self.backups.glob("newsblur-*.dump")
                 if p.with_name(p.name + ".meta.json").exists()]
        self.assertLessEqual(len(owned), 7)
        self.assertEqual(data["retention"]["legacy_without_sidecar"],
                         ["newsblur-20251201-010000.dump"])

    def test_runtime_commit_prefers_the_environment(self):
        result = self.run_nightly(RUNTIME_COMMIT="a" * 40, FAKE_RUNTIME_COMMIT="b" * 40)
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads((self.state / ".last-nightly-backup.json").read_text())
        self.assertEqual(data["runtime_commit"], "a" * 40)
        self.assertEqual(data["runtime_commit_source"], "env")

    def test_runtime_commit_falls_back_to_the_running_web_container(self):
        result = self.run_nightly(FAKE_RUNTIME_COMMIT="c" * 40)
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads((self.state / ".last-nightly-backup.json").read_text())
        self.assertEqual(data["runtime_commit"], "c" * 40)
        self.assertEqual(data["runtime_commit_source"], "container")

    def test_runtime_commit_is_unknown_when_no_source_yields_a_value(self):
        result = self.run_nightly()
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads((self.state / ".last-nightly-backup.json").read_text())
        self.assertEqual(data["runtime_commit"], "UNKNOWN")
        self.assertEqual(data["runtime_commit_source"], "empty")
        self.assertNotEqual(data["runtime_commit"], "")

    def test_tampered_sidecar_is_not_deleted(self):
        path = self.write_owned("newsblur-20260101-010000.dump", 30)
        meta = path.with_name(path.name + ".meta.json")
        meta.write_text(meta.read_text().replace(sha(path), "0" * 64))
        result = self.run_nightly()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(path.exists())
        data = json.loads((self.state / ".last-nightly-backup.json").read_text())
        self.assertTrue(any(row["name"] == path.name for row in data["retention"]["unknown"]))


if __name__ == "__main__":
    unittest.main()
