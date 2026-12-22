import hashlib
import io
import json
import subprocess
import sys
import tarfile
import tempfile
import unittest
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
VERIFY = ROOT / "deploy" / "ops" / "verify_media_members.py"


class MediaMemberVerifierTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.tar = self.root / "media.tar.gz"
        self.members = self.root / "media-members.json"
        payload = b"hello media"
        with tarfile.open(self.tar, "w:gz") as tf:
            root = tarfile.TarInfo("img")
            root.type = tarfile.DIRTYPE
            tf.addfile(root)
            info = tarfile.TarInfo("img/a.txt")
            info.size = len(payload)
            tf.addfile(info, io.BytesIO(payload))
            link = tarfile.TarInfo("img/link.txt")
            link.type = tarfile.SYMTYPE
            link.linkname = "a.txt"
            tf.addfile(link)
        self.doc = {
            "schema": "newsblur.media_members.v1",
            "members": [
                {"name": "img/a.txt", "type": "file", "size": len(payload),
                 "sha256": hashlib.sha256(payload).hexdigest(),
                 "crc32": "%08x" % (zlib.crc32(payload) & 0xffffffff)},
                {"name": "img/link.txt", "type": "symlink", "target": "a.txt"},
            ],
        }
        self.members.write_text(json.dumps(self.doc))

    def run_verify(self):
        return subprocess.run([sys.executable, str(VERIFY), str(self.tar), str(self.members)],
                              text=True, capture_output=True)

    def test_valid_members_pass(self):
        result = self.run_verify()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("media members OK", result.stdout)

    def test_directory_members_are_not_manifest_entries(self):
        result = self.run_verify()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_sha_mismatch_fails(self):
        self.doc["members"][0]["sha256"] = "0" * 64
        self.members.write_text(json.dumps(self.doc))
        result = self.run_verify()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("sha256 mismatch", result.stderr)

    def test_crc_mismatch_fails(self):
        self.doc["members"][0]["crc32"] = "00000000"
        self.members.write_text(json.dumps(self.doc))
        result = self.run_verify()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("crc32 mismatch", result.stderr)

    def test_missing_member_fails(self):
        self.doc["members"] = self.doc["members"][:1]
        self.members.write_text(json.dumps(self.doc))
        result = self.run_verify()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("missing from manifest", result.stderr)

    def test_extra_manifest_entry_fails(self):
        self.doc["members"].append({"name": "img/ghost.txt", "type": "file", "size": 0,
                                    "sha256": hashlib.sha256(b"").hexdigest(), "crc32": "00000000"})
        self.members.write_text(json.dumps(self.doc))
        result = self.run_verify()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("missing from archive", result.stderr)

    def test_schema_mismatch_fails(self):
        self.doc["schema"] = "wrong"
        self.members.write_text(json.dumps(self.doc))
        result = self.run_verify()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("schema invalid", result.stderr)


if __name__ == "__main__":
    unittest.main()
