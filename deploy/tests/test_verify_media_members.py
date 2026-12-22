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


class SafeExtractTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.tar = self.root / "media.tar.gz"
        self.dest = self.root / "out"

    def make_tar(self, members):
        with tarfile.open(self.tar, "w:gz") as tf:
            for info, data in members:
                tf.addfile(info, io.BytesIO(data) if data is not None else None)

    def run_extract(self):
        return subprocess.run([sys.executable, str(ROOT / "deploy" / "ops" / "safe_extract_media.py"),
                               str(self.tar), str(self.dest)], text=True, capture_output=True)

    def test_safe_extract_rejects_traversal(self):
        info = tarfile.TarInfo("../evil.txt"); info.size = 1
        self.make_tar([(info, b"x")])
        result = self.run_extract()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("unsafe media path", result.stderr)

    def test_safe_extract_rejects_absolute(self):
        info = tarfile.TarInfo("/tmp/evil.txt"); info.size = 1
        self.make_tar([(info, b"x")])
        result = self.run_extract()
        self.assertNotEqual(result.returncode, 0)

    def test_safe_extract_rejects_hardlink(self):
        info = tarfile.TarInfo("img/hard"); info.type = tarfile.LNKTYPE; info.linkname = "img/a.txt"
        self.make_tar([(info, None)])
        result = self.run_extract()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("unsafe media member type", result.stderr)

    def test_safe_extract_rejects_escaping_symlink(self):
        info = tarfile.TarInfo("img/link"); info.type = tarfile.SYMTYPE; info.linkname = "../../etc/passwd"
        self.make_tar([(info, None)])
        result = self.run_extract()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("unsafe media symlink", result.stderr)

    def test_safe_extract_rejects_symlink_loop(self):
        a = tarfile.TarInfo("img/a"); a.type = tarfile.SYMTYPE; a.linkname = "b"
        b = tarfile.TarInfo("img/b"); b.type = tarfile.SYMTYPE; b.linkname = "a"
        self.make_tar([(a, None), (b, None)])
        result = self.run_extract()
        self.assertNotEqual(result.returncode, 0)

    def test_safe_extract_rejects_duplicate(self):
        a = tarfile.TarInfo("img/a"); a.size = 1
        self.make_tar([(a, b"x"), (a, b"y")])
        result = self.run_extract()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("duplicate", result.stderr)

    def test_safe_extract_rejects_pax(self):
        info = tarfile.TarInfo("img/a"); info.size = 1; info.pax_headers = {"path": "../../evil"}
        self.make_tar([(info, b"x")])
        result = self.run_extract()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("PAX", result.stderr)

    def test_safe_extract_valid(self):
        a = tarfile.TarInfo("img/a.txt"); a.size = 1
        b = tarfile.TarInfo("img/link"); b.type = tarfile.SYMTYPE; b.linkname = "a.txt"
        self.make_tar([(a, b"x"), (b, None)])
        result = self.run_extract()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual((self.dest / "img" / "a.txt").read_bytes(), b"x")
        self.assertTrue((self.dest / "img" / "link").is_symlink())


if __name__ == "__main__":
    unittest.main()
