import hashlib
import json
import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
VERIFY = ROOT / "deploy" / "ops" / "verify-backup.sh"
CORE = [
    "auth_user", "feeds", "stories", "reader_usersubscription",
    "starred_stories", "story_tags", "classifier_author",
    "reader_feedrule", "reader_storysummary", "django_migrations",
    "reader_aiproviderattempt",
]
DIGESTS = [
    "starred_digest", "subscription_digest", "story_digest",
    "stories_core_digest", "starred_core_digest", "read_state_digest",
    "folders_digest", "user_digest", "ai_attempt_digest",
]


class BackupManifestGateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.backup = self.root / "backup"
        self.backup.mkdir()
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.docker = self.bin / "docker"
        self.docker.write_text("""#!/bin/sh
if [ "$1" = "exec" ]; then
    shift
    [ "$1" = "-i" ] && shift
    shift
    case "$1" in
      pg_restore)
        cat >/dev/null
        exit 0
        ;;
      psql)
        for arg in "$@"; do sql="$arg"; done
        case "$sql" in
          *"SELECT count(*)"*) echo 0 ;;
          *"SELECT md5"*) echo digest ;;
        esac
        exit 0
        ;;
    esac
fi
exit 0
""")
        self.docker.chmod(self.docker.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        self.dump = self.backup / "postgres.dump"
        self.dump.write_bytes(b"fake dump")
        self.manifest = self.backup / "manifest.json"

    def write_manifest(self, version=2, full=True):
        manifest = {
            "manifest_version": version,
            "postgres": {"counts": {name: 0 for name in CORE}},
            "content": {name: "digest" for name in DIGESTS},
            "source": {"database": "newsblur"},
        }
        if full:
            manifest["redis"] = {"keys_total": 1, "rs_keys": 1, "dbs": [{"db": 0, "keys": 1, "rs_keys": 1}]}
            manifest["media"] = {"entries": 1, "files": 1, "symlinks": 0, "bytes": 1}
        self.manifest.write_text(json.dumps(manifest, indent=2) + "\n")
        self.write_checksums()

    def write_checksums(self):
        lines = []
        for path in sorted(self.backup.iterdir()):
            if path.name == "SHA256SUMS" or not path.is_file():
                continue
            lines.append(f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}")
        (self.backup / "SHA256SUMS").write_text("\n".join(lines) + "\n")

    def run_verify(self, extra_env=None):
        env = os.environ.copy()
        env.update({
            "PATH": f"{self.bin}:{env.get('PATH', '')}",
            "MANIFEST": str(self.manifest),
            "PG_CONTAINER": "fake-pg",
            "PGUSER": "newsblur",
            "SOURCE_DB": "newsblur",
        })
        for key in ("REDIS_DUMP", "MEDIA_TAR", "MEDIA_MEMBERS"):
            env.pop(key, None)
        env.update(extra_env or {})
        return subprocess.run(
            ["bash", str(VERIFY), str(self.dump)],
            text=True, capture_output=True, env=env, timeout=60,
        )

    def test_legacy_manifest_is_partial(self):
        self.write_manifest(version=1)
        result = self.run_verify()
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("legacy manifest", result.stdout)

    def test_corrupt_archive_checksum_fails(self):
        self.write_manifest()
        (self.backup / "SHA256SUMS").write_text("0" * 64 + "  postgres.dump\n")
        result = self.run_verify()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("SHA256SUMS mismatch", result.stderr)

    def test_missing_redis_and_media_archives_are_partial(self):
        self.write_manifest(full=True)
        result = self.run_verify()
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("redis archive not supplied", result.stdout)
        self.assertIn("media archive not supplied", result.stdout)

    def test_pg_only_manifest_is_partial(self):
        self.write_manifest(full=False)
        result = self.run_verify()
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("PostgreSQL-only", result.stdout)

    def test_media_archive_without_member_manifest_fails(self):
        self.write_manifest(full=True)
        media = self.backup / "media.tar.gz"
        import io, tarfile
        with tarfile.open(media, "w:gz") as tf:
            info = tarfile.TarInfo("a.txt")
            info.size = 1
            tf.addfile(info, io.BytesIO(b"x"))
        self.write_checksums()
        result = self.run_verify({"MEDIA_TAR": str(media)})
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("media-members.json missing", result.stderr)

    def test_media_member_hash_mismatch_fails(self):
        self.write_manifest(full=True)
        media = self.backup / "media.tar.gz"
        import io, tarfile, zlib
        with tarfile.open(media, "w:gz") as tf:
            info = tarfile.TarInfo("a.txt")
            info.size = 1
            tf.addfile(info, io.BytesIO(b"x"))
        members = self.backup / "media-members.json"
        members.write_text(json.dumps({"schema": "newsblur.media_members.v1", "members": [
            {"name": "a.txt", "type": "file", "size": 1,
             "sha256": "0" * 64, "crc32": "%08x" % (zlib.crc32(b"x") & 0xffffffff)}]}))
        self.write_checksums()
        result = self.run_verify({"MEDIA_TAR": str(media)})
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("sha256 mismatch", result.stderr)

if __name__ == "__main__":
    unittest.main()
