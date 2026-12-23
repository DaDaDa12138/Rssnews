"""Hash-bound `.verified` marker tests (R52)."""

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HELPER = ROOT / "deploy" / "ops" / "backup_verified.py"
import sys
sys.path.insert(0, str(ROOT / "deploy" / "ops"))
import backup_verified  # noqa: E402


def write_fixture(path, valid=True):
    path.mkdir()
    (path / "manifest.json").write_text(json.dumps({"manifest_version": 4, "created_at": "x"}))
    for name in ("postgres.dump", "redis.rdb", "media.tar.gz", "redis-dbs.json",
                 "redis-dbs.txt", "redis-ttl.json", "media-members.json"):
        (path / name).write_text("fixture-" + name)
    lines = []
    for name in ("postgres.dump", "redis.rdb", "media.tar.gz", "redis-dbs.json",
                 "redis-dbs.txt", "redis-ttl.json", "media-members.json", "manifest.json"):
        lines.append("%s  %s" % (backup_verified.sha256(path / name), name))
    (path / "SHA256SUMS").write_text("\n".join(lines) + "\n")
    if valid:
        backup_verified.write_marker(path, path / ".verified")


class BackupVerifiedTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "full-test"
        write_fixture(self.path)

    def test_valid_marker_binds_manifest_sums_and_files(self):
        ok, message = backup_verified.validate(self.path, self.path / ".verified")
        self.assertTrue(ok, message)
        marker = json.loads((self.path / ".verified").read_text())
        self.assertEqual(marker["schema"], backup_verified.SCHEMA)
        self.assertEqual(len(marker["files"]), 8)

    def test_manifest_replacement_invalidates_marker(self):
        (self.path / "manifest.json").write_text('{"manifest_version": 4, "changed": true}')
        ok, message = backup_verified.validate(self.path, self.path / ".verified")
        self.assertFalse(ok)
        self.assertIn("manifest hash", message)

    def test_archive_replacement_invalidates_marker(self):
        (self.path / "postgres.dump").write_text("tampered")
        ok, message = backup_verified.validate(self.path, self.path / ".verified")
        self.assertFalse(ok)
        self.assertIn("backup file hash", message)

    def test_missing_sidecar_invalidates_marker(self):
        (self.path / "redis-ttl.json").unlink()
        ok, message = backup_verified.validate(self.path, self.path / ".verified")
        self.assertFalse(ok)
        self.assertIn("missing", message)

    def test_timestamp_only_marker_is_not_trusted(self):
        (self.path / ".verified").write_text("2026-12-23T00:00:00Z\n")
        ok, _ = backup_verified.validate(self.path, self.path / ".verified")
        self.assertFalse(ok)

    def test_write_refuses_tampered_archive(self):
        (self.path / "redis.rdb").write_text("tampered")
        result = subprocess.run(["python3", str(HELPER), "write", str(self.path)],
                                text=True, capture_output=True, timeout=30)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("mismatch", result.stderr)


if __name__ == "__main__":
    unittest.main()
