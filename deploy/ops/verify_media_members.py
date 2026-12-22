#!/usr/bin/env python3
"""Verify every member of a media tar against media-members.json (sha256+crc32)."""
import hashlib
import json
import posixpath
import sys
import tarfile
import zlib


def safe_name(name):
    norm = posixpath.normpath(name)
    if name.startswith("/") or norm in ("..", "") or norm.startswith("../") or "/../" in "/" + name + "/":
        raise SystemExit("unsafe media path: %r" % name)
    return norm


def main():
    if len(sys.argv) != 3:
        raise SystemExit("usage: verify_media_members.py MEDIA_TAR MEDIA_MEMBERS_JSON")
    tar_path, members_path = sys.argv[1], sys.argv[2]
    try:
        doc = json.load(open(members_path))
    except Exception as exc:
        raise SystemExit("media-members.json invalid: %s" % exc)
    if doc.get("schema") != "newsblur.media_members.v1" or not isinstance(doc.get("members"), list):
        raise SystemExit("media-members.json schema invalid")
    expected = {}
    for row in doc["members"]:
        if not isinstance(row, dict) or not isinstance(row.get("name"), str) or row.get("type") not in ("file", "symlink"):
            raise SystemExit("media-members.json entry invalid: %r" % (row,))
        name = safe_name(row["name"])
        if name in expected:
            raise SystemExit("media-members.json duplicate name: %r" % name)
        expected[name] = row
    seen = set()
    files = symlinks = total = 0
    with tarfile.open(tar_path, "r:gz") as tf:
        for member in tf:
            name = safe_name(member.name)
            if name in seen:
                raise SystemExit("media archive duplicate name: %r" % name)
            if member.isdir():
                continue
            seen.add(name)
            row = expected.get(name)
            if row is None:
                raise SystemExit("media member missing from manifest: %r" % name)
            if member.issym():
                if row.get("type") != "symlink" or row.get("target") != member.linkname:
                    raise SystemExit("media symlink manifest mismatch: %r" % name)
                symlinks += 1
                continue
            if not member.isfile() or row.get("type") != "file":
                raise SystemExit("media member type mismatch: %r" % name)
            if int(row.get("size", -1)) != member.size:
                raise SystemExit("media member size mismatch: %r" % name)
            stream = tf.extractfile(member)
            if stream is None:
                raise SystemExit("unreadable media file: %r" % name)
            sha = hashlib.sha256()
            crc = 0
            size = 0
            while True:
                chunk = stream.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                sha.update(chunk)
                crc = zlib.crc32(chunk, crc)
            if size != member.size:
                raise SystemExit("short media file: %r" % name)
            if sha.hexdigest() != row.get("sha256"):
                raise SystemExit("media member sha256 mismatch: %r" % name)
            if ("%08x" % (crc & 0xFFFFFFFF)) != row.get("crc32"):
                raise SystemExit("media member crc32 mismatch: %r" % name)
            files += 1
            total += size
    extra = set(expected) - seen
    if extra:
        raise SystemExit("media manifest entries missing from archive: %r" % sorted(extra)[:5])
    print("[verify] media members OK files=%d symlinks=%d bytes=%d" % (files, symlinks, total))


if __name__ == "__main__":
    main()
