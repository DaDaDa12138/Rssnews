#!/usr/bin/env python3
"""Create and validate the hash-bound `.verified` marker for a full backup.

The marker is deliberately not a timestamp alone.  It names the manifest and
SHA256SUMS hashes plus every archive hash from SHA256SUMS.  Storage maintenance
therefore cannot keep a stale marker after a manifest, checksum file or archive
is replaced, truncated, or deleted.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tempfile
import time
from pathlib import Path

SCHEMA = "newsblur.backup_verified.v1"
REQUIRED_FILES = ("manifest.json", "postgres.dump", "redis.rdb", "media.tar.gz")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def parse_sums(path: Path) -> dict:
    result = {}
    for line in path.read_text().splitlines():
        if not line.strip():
            continue
        parts = line.split(None, 1)
        if len(parts) != 2:
            raise ValueError("malformed SHA256SUMS line: %r" % line)
        checksum, name = parts
        name = name.lstrip("*")
        if len(checksum) != 64 or any(ch not in "0123456789abcdef" for ch in checksum):
            raise ValueError("malformed SHA256SUMS checksum: %r" % line)
        if name.startswith("/") or ".." in Path(name).parts:
            raise ValueError("unsafe SHA256SUMS path: %r" % name)
        result[name] = checksum
    return result


def build(backup_dir: Path) -> dict:
    manifest = backup_dir / "manifest.json"
    sums = backup_dir / "SHA256SUMS"
    if not manifest.is_file() or not sums.is_file():
        raise ValueError("manifest.json and SHA256SUMS are required")
    files = parse_sums(sums)
    manifest_doc = json.loads(manifest.read_text())
    required = list(REQUIRED_FILES)
    if manifest_doc.get("manifest_version", 0) >= 4:
        required.extend(("redis-dbs.json", "redis-ttl.json", "media-members.json"))
    missing_required = [name for name in required if name not in files]
    if missing_required:
        raise ValueError("SHA256SUMS missing required files: %s" % ",".join(missing_required))
    actual = {}
    for name, expected in sorted(files.items()):
        path = backup_dir / name
        if not path.is_file():
            raise ValueError("backup file missing: %s" % name)
        got = sha256(path)
        if got != expected:
            raise ValueError("SHA256SUMS mismatch for %s" % name)
        actual[name] = got
    return {
        "schema": SCHEMA,
        "verified_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "manifest_version": manifest_doc.get("manifest_version"),
        "manifest_sha256": sha256(manifest),
        "sums_sha256": sha256(sums),
        "files": actual,
    }


def validate(backup_dir: Path, marker_path: Path) -> tuple[bool, str]:
    try:
        marker = json.loads(marker_path.read_text())
    except FileNotFoundError:
        return False, "marker missing"
    except Exception as exc:
        return False, "marker unreadable: %s" % exc
    if marker.get("schema") != SCHEMA:
        return False, "marker schema is not %s" % SCHEMA
    manifest = backup_dir / "manifest.json"
    sums = backup_dir / "SHA256SUMS"
    if not manifest.is_file() or not sums.is_file():
        return False, "manifest or SHA256SUMS missing"
    if marker.get("manifest_sha256") != sha256(manifest):
        return False, "manifest hash differs from marker"
    if marker.get("sums_sha256") != sha256(sums):
        return False, "SHA256SUMS hash differs from marker"
    try:
        files = parse_sums(sums)
    except Exception as exc:
        return False, "SHA256SUMS unreadable: %s" % exc
    if marker.get("files") != files:
        return False, "marker file list differs from SHA256SUMS"
    for name, expected in files.items():
        path = backup_dir / name
        if not path.is_file():
            return False, "backup file missing: %s" % name
        if sha256(path) != expected:
            return False, "backup file hash differs: %s" % name
    return True, "marker binds manifest, SHA256SUMS and %d files" % len(files)


def write_marker(backup_dir: Path, marker_path: Path):
    marker = build(backup_dir)
    marker_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".verified.", dir=str(marker_path.parent))
    try:
        with os.fdopen(fd, "w") as handle:
            json.dump(marker, handle, sort_keys=True, separators=(",", ":"))
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, marker_path)
        os.chmod(marker_path, 0o644)
    finally:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    write = sub.add_parser("write")
    write.add_argument("backup_dir")
    write.add_argument("marker", nargs="?", default=".verified")
    check = sub.add_parser("check")
    check.add_argument("backup_dir")
    check.add_argument("marker", nargs="?", default=".verified")
    args = parser.parse_args()
    backup_dir = Path(args.backup_dir)
    marker_path = Path(args.marker)
    if not marker_path.is_absolute():
        marker_path = backup_dir / marker_path
    try:
        if args.command == "write":
            write_marker(backup_dir, marker_path)
            print("verified marker written: %s" % marker_path)
        else:
            ok, message = validate(backup_dir, marker_path)
            print(("[verify-marker] " + ("OK: " if ok else "FAIL: ") + message))
            raise SystemExit(0 if ok else 1)
    except Exception as exc:
        print("[verify-marker] FAIL: %s" % exc, file=sys.stderr)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
