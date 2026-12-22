#!/usr/bin/env python3
"""Safely extract a media tar into an empty staging directory.

Rejects absolute/traversal paths, duplicate or colliding members, PAX path
overrides, hardlinks, devices/FIFOs, escaping or cyclic symlinks and symlink
parents. Files are created with O_NOFOLLOW|O_EXCL and never through extractall.
"""
import os
import posixpath
import stat
import sys
import tarfile


def die(message):
    raise SystemExit(message)


def safe_name(name):
    if not isinstance(name, str) or not name or name.startswith("/") or "\x00" in name:
        die("unsafe media path: %r" % (name,))
    norm = posixpath.normpath(name)
    if norm in ("..", ".") or norm.startswith("../") or "/../" in "/" + name + "/":
        die("unsafe media path: %r" % (name,))
    parts = norm.split("/")
    if any(part in ("", ".", "..") for part in parts):
        die("unsafe media path: %r" % (name,))
    return norm


def resolve_link(name, target, links):
    if not isinstance(target, str) or not target or target.startswith("/") or "\x00" in target:
        die("unsafe media symlink: %r -> %r" % (name, target))
    base = posixpath.dirname(name)
    resolved = posixpath.normpath(posixpath.join(base, target))
    if resolved in ("..", ".") or resolved.startswith("../") or "/../" in "/" + resolved + "/":
        die("unsafe media symlink: %r -> %r" % (name, target))
    # Follow every symlink in the target path and reject loops.
    seen = set()
    current = name
    pending = resolved
    while pending in links:
        if current in seen:
            die("media symlink loop: %r" % name)
        seen.add(current)
        current = pending
        pending = posixpath.normpath(posixpath.join(posixpath.dirname(pending), links[pending]))
        if pending.startswith("../") or pending.startswith("/") or pending in ("..", "."):
            die("unsafe media symlink target: %r -> %r" % (name, target))
    # A symlink whose resolved path passes through another symlink is ambiguous.
    parts = pending.split("/")
    prefix = ""
    for part in parts:
        prefix = posixpath.join(prefix, part) if prefix else part
        if prefix in links and prefix != pending:
            die("media symlink target traverses symlink: %r -> %r" % (name, target))
    return resolved


def main():
    if len(sys.argv) != 3:
        die("usage: safe_extract_media.py MEDIA_TAR EMPTY_DEST_DIR")
    tar_path, dest = sys.argv[1], sys.argv[2]
    if os.path.lexists(dest) and (not os.path.isdir(dest) or os.path.islink(dest) or os.listdir(dest)):
        die("destination must be an empty real directory: %r" % dest)
    os.makedirs(dest, exist_ok=True)
    root = os.path.realpath(dest)

    with tarfile.open(tar_path, "r:gz") as tf:
        members = []
        seen = set()
        links = {}
        for member in tf:
            if member.pax_headers:
                die("unsafe media PAX headers: %r" % member.name)
            name = safe_name(member.name)
            if name in seen:
                die("media archive duplicate name: %r" % name)
            seen.add(name)
            if member.isdir():
                members.append((member, name))
            elif member.isfile():
                members.append((member, name))
            elif member.issym():
                target = member.linkname
                links[name] = target
                members.append((member, name))
            else:
                die("unsafe media member type: %r" % member.name)
        # Validate parents: no member may have a regular file or symlink parent.
        file_like = {n for m, n in members if not m.isdir()}
        for _, name in members:
            parts = name.split("/")
            for i in range(1, len(parts)):
                parent = "/".join(parts[:i])
                if parent in file_like:
                    die("media member parent is not a directory: %r" % name)
        for name, target in links.items():
            resolve_link(name, target, links)

        # Create directories first, then files/symlinks, never following links.
        for member, name in members:
            if member.isdir():
                path = os.path.join(root, name)
                os.makedirs(path, mode=0o755, exist_ok=True)
                if os.path.islink(path) or not os.path.isdir(path):
                    die("media directory collision: %r" % name)
        for member, name in members:
            if member.isdir():
                continue
            path = os.path.join(root, name)
            parent = os.path.dirname(path)
            os.makedirs(parent, mode=0o755, exist_ok=True)
            # Ensure no component below root was replaced by a symlink.
            rel = os.path.relpath(parent, root)
            check = root
            if rel != ".":
                for part in rel.split(os.sep):
                    check = os.path.join(check, part)
                    if os.path.islink(check):
                        die("media extraction parent is a symlink: %r" % name)
            if os.path.lexists(path):
                die("media destination collision: %r" % name)
            if member.issym():
                os.symlink(member.linkname, path)
                continue
            stream = tf.extractfile(member)
            if stream is None:
                die("unreadable media file: %r" % name)
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
            fd = os.open(path, flags, 0o600)
            try:
                with os.fdopen(fd, "wb") as handle:
                    while True:
                        chunk = stream.read(1024 * 1024)
                        if not chunk:
                            break
                        handle.write(chunk)
            finally:
                stream.close()
            os.chmod(path, 0o600)
    print("[safe-extract] OK %d members" % len(members))


if __name__ == "__main__":
    main()
