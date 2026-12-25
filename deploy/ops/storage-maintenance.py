#!/usr/bin/env python3
"""Bounded, auditable RSSnews storage maintenance (R52).

Default is a read-only report.  `--apply` deletes only artifacts that belong to
the RSSnews project, have passed ownership/path checks, and are not protected by
the live deploy/rollback chain.  It never touches containers, volumes,
databases, live config, user media, or another project's files.

R52 makes the safety boundary explicit:
  * a full backup is "verified" only when its hash-bound `.verified` marker
    matches manifest.json, SHA256SUMS and every archive hash;
  * two real verified full backups are a hard floor (three is the target);
  * every deploy/rollback pointer is protected even when invalid, and an
    unreadable state/pointer refuses deletion instead of being treated as empty;
  * images are compared by full sha256 ID, including every container reference;
  * a failed `docker image rm` is never reported as deleted.
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import backup_verified  # noqa: E402

SCHEMA = "newsblur.storage_maintenance.v2"
STAMP_RE = re.compile(r"bak-(?:push-)?(\d{8}-\d{6})$")
CONFIG_RE = re.compile(r"\.bak-(?:push-)?(\d{8}-\d{6})$")
FULL_RE = re.compile(r"^full-(\d{8}-\d{6})(?:\.partial\.\d+|\.failed.*)?$")
PG_RE = re.compile(r"^newsblur-(\d{8}-\d{6})\.dump$")
FAILED_RE = re.compile(r"^full-\d{8}-\d{6}\.(?:partial\.\d+|failed.*)$")
SOFT_BUDGET = 1024 ** 3
UPPER_BUDGET = 2 * 1024 ** 3
STAGING_LIMIT = 512 * 1024 ** 2
STAGING_MIN_AGE = 3600
FAILED_LIMIT = 1024 ** 3
MAX_FAILED = 5
PG_DAYS = 7
LINEAGE_SCHEMA = "newsblur.deploy_lineage.v1"
IMAGE_ID_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
TAG_RE = re.compile(r"^[A-Za-z0-9_.-]+$")


def bytes_h(n):
    if n is None:
        return "0B"
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if n < 1024 or unit == "TiB":
            return "%.1f%s" % (n, unit)
        n /= 1024.0
    return "%.1fTiB" % n


def load_json(path, default=None):
    try:
        with open(path) as handle:
            return json.load(handle)
    except Exception:
        return default


def load_json_strict(path):
    with open(path) as handle:
        return json.load(handle)


def read_state(state_dir):
    path = state_dir / ".deploy-state"
    if not path.exists():
        return {}, "deploy state is missing"
    if path.is_symlink() or not path.is_file():
        return {}, "deploy state is not a regular file"
    try:
        values = {}
        for line in path.read_text().splitlines():
            if "=" in line:
                key, value = line.split("=", 1)
                values[key] = value
        if not values.get("current_tag") and not values.get("phase"):
            return values, "deploy state has no phase/current_tag"
        return values, None
    except Exception as exc:
        return {}, "deploy state unreadable: %s" % exc


def pointer_info(path, label, backup_dir):
    info = {"label": label, "file": str(path), "present": False, "valid": False,
            "raw": "", "resolved": None, "target": None, "reason": ""}
    if label == "deploy_detail":
        # .deploy-state stores the backup path directly, not a pointer file.
        info["present"] = True
        raw = str(path)
        candidate = path
        if not candidate.is_absolute():
            info["reason"] = "deploy detail is not absolute"
            return info
        if not candidate.exists():
            info["reason"] = "deploy detail target does not exist"
            return info
        if not candidate.is_dir():
            info["reason"] = "deploy detail target is not a backup directory"
            return info
    else:
        if not path.exists():
            return info
        info["present"] = True
        try:
            raw = path.read_text().strip()
        except Exception as exc:
            info["reason"] = "pointer unreadable: %s" % exc
            return info
        if not raw:
            info["reason"] = "pointer is empty"
            return info
        candidate = Path(raw)
        if not candidate.is_absolute():
            info["reason"] = "pointer is not absolute"
            return info
    info["raw"] = raw
    try:
        if candidate.exists():
            info["target"] = str(candidate.resolve(strict=False))
    except Exception:
        pass
    if candidate.is_symlink():
        info["reason"] = "pointer is a symlink"
        return info
    try:
        resolved = candidate.resolve(strict=True)
    except Exception as exc:
        info["reason"] = "pointer target does not exist: %s" % exc
        return info
    if not under(resolved, backup_dir):
        info["reason"] = "pointer escapes backup root"
        return info
    if resolved.is_symlink():
        info["reason"] = "pointer target is a symlink"
        return info
    info["resolved"] = str(resolved)
    info["valid"] = True
    return info


def under(path, parent):
    try:
        Path(path).resolve().relative_to(Path(parent).resolve())
        return True
    except Exception:
        return False


def size_of(path):
    if path.is_file() or path.is_symlink():
        try:
            return path.stat().st_size
        except Exception:
            return 0
    total = 0
    for p in path.rglob("*"):
        if p.is_file() and not p.is_symlink():
            try:
                total += p.stat().st_size
            except Exception:
                pass
    return total


def allocated_of(path):
    if path.is_file() or path.is_symlink():
        try:
            return path.stat().st_blocks * 512
        except Exception:
            return 0
    total = 0
    for p in path.rglob("*"):
        if p.is_file() and not p.is_symlink():
            try:
                total += p.stat().st_blocks * 512
            except Exception:
                pass
    return total


def disk_info(path):
    st = os.statvfs(path)
    total = st.f_blocks * st.f_frsize
    free = st.f_bavail * st.f_frsize
    used = total - free
    pct = (used * 100.0 / total) if total else 0
    files = st.f_files
    free_files = st.f_favail
    ipct = ((files - free_files) * 100.0 / files) if files else 0
    return {"path": str(path), "total": total, "free": free, "used_pct": round(pct, 2),
            "inode_used_pct": round(ipct, 2)}


def parse_utc(value):
    if not value:
        return 0.0
    try:
        text = str(value).strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        dt = datetime.fromisoformat(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except Exception:
        return 0.0


def full_backup_info(path):
    manifest = load_json(path / "manifest.json", {})
    if not isinstance(manifest, dict):
        manifest = {}
    manifest_version = manifest.get("manifest_version")
    checksums = (path / "SHA256SUMS").is_file()
    files = all((path / name).is_file() for name in ("postgres.dump", "redis.rdb", "media.tar.gz"))
    redis = manifest.get("redis", {}) if isinstance(manifest.get("redis"), dict) else {}
    snapshot_metrics = all(k in redis for k in (
        "keys_total", "rs_keys", "keys_with_ttl", "durable_keys", "durable_digest",
        "rs_digest", "rs_card_digest", "rs_members_digest", "rs_non_set", "ttl_digest",
        "ttl_file"))
    # A v4 manifest plus checksums and files is "valid"; only a marker whose
    # hashes still match is "verified".  Older manifests are legacy, never
    # counted toward the two-copy verified floor.
    valid = bool(checksums and files and isinstance(manifest_version, int)
                 and manifest_version >= 4 and snapshot_metrics)
    legacy = bool(checksums and files and isinstance(manifest_version, int)
                  and manifest_version < 4)
    verified = False
    marker_reason = "not checked"
    if valid:
        try:
            verified, marker_reason = backup_verified.validate(path, path / ".verified")
        except Exception as exc:
            verified, marker_reason = False, "marker check failed: %s" % exc
    elif not legacy:
        marker_reason = "manifest is not a complete v4 backup"
    created_at = manifest.get("created_at") or ""
    created_ts = parse_utc(created_at)
    if not created_ts:
        try:
            created_ts = path.stat().st_mtime
        except Exception:
            created_ts = 0.0
    project_files = any((path / name).exists() for name in (
        "manifest.json", "SHA256SUMS", "postgres.dump", "redis.rdb", "media.tar.gz"))
    manifest_ok = bool(manifest and (manifest.get("manifest_version") is not None
                                     or manifest.get("created_at")))
    owned_failed = bool(project_files and (manifest_ok or FAILED_RE.match(path.name)))
    return {
        "name": path.name,
        "path": str(path),
        "bytes": size_of(path),
        "allocated": allocated_of(path),
        "manifest_version": manifest_version,
        "created_at": created_at,
        "created_ts": created_ts,
        "checksums": checksums,
        "valid": valid,
        "legacy": legacy,
        "verified": verified,
        "marker": marker_reason,
        "snapshot_metrics": snapshot_metrics,
        "project_evidence": project_files,
        "owned_failed": owned_failed,
    }


class DockerError(RuntimeError):
    pass


def docker_run(args):
    try:
        proc = subprocess.run(["docker"] + args, text=True, capture_output=True, timeout=60)
    except Exception as exc:
        raise DockerError("docker unavailable: %s" % exc)
    if proc.returncode != 0:
        raise DockerError("docker %s failed: %s" % (" ".join(args[:3]), (proc.stderr or proc.stdout).strip()[:300]))
    return proc.stdout


def docker_missing(proc):
    text = (proc.stderr or proc.stdout or "")
    return proc.returncode != 0 and ("No such image" in text or "No such object" in text)


def docker_lines(args):
    return [line.strip() for line in docker_run(args).splitlines() if line.strip()]


def image_inventory(protected_tags):
    rows = docker_lines(["image", "ls", "--no-trunc", "--format", "{{.Repository}}:{{.Tag}}|{{.ID}}"])
    tag_to_id = {}
    rss = []
    for row in rows:
        if "|" not in row:
            continue
        tag, image_id = row.rsplit("|", 1)
        if tag.startswith("rssnews/web:") and "<none>" not in tag:
            rss.append(tag)
            tag_to_id[tag] = image_id if image_id.startswith("sha256:") else "sha256:" + image_id
    rss.sort()
    container_ids = []
    container_refs = []
    ids = docker_lines(["ps", "-aq", "--no-trunc"])
    if ids:
        out = docker_run(["inspect", "--format", "{{.Image}}", *ids])
        for line in out.splitlines():
            value = line.strip()
            if value:
                container_refs.append(value)
                container_ids.append(value if value.startswith("sha256:") else "sha256:" + value)
    protected = set(protected_tags) | set(container_refs)
    protected_ids = set(container_ids)
    for ref in protected_tags:
        if ref in tag_to_id:
            protected_ids.add(tag_to_id[ref])
    delete = []
    for tag in rss:
        if tag in protected:
            continue
        if tag_to_id.get(tag) in protected_ids:
            continue
        delete.append(tag)
    tag_groups = {}
    for tag, image in tag_to_id.items():
        tag_groups.setdefault(image, []).append(tag)
    return {"available": True, "all": rss, "protected": sorted(protected),
            "protected_ids": sorted(protected_ids), "container_refs": sorted(set(container_refs)),
            "delete": delete, "tag_to_id": tag_to_id,
            "tag_groups": {image: sorted(tags) for image, tags in sorted(tag_groups.items())}}


def config_stamp(name):
    match = CONFIG_RE.search(name)
    return match.group(1) if match else None


def root_safe(path, label):
    if path.is_symlink() or not path.is_dir():
        return "%s is not a regular directory" % label
    if path == Path("/"):
        return "%s is the filesystem root" % label
    st = path.stat()
    # Root is the production operator and may manage the app-owned state
    # directory; non-root must own the path or use a root-owned path.
    if os.geteuid() != 0 and st.st_uid not in (os.geteuid(), 0):
        return "%s owner uid=%s is not current uid=%s" % (label, st.st_uid, os.geteuid())
    if st.st_mode & 0o002:
        return "%s is world-writable" % label
    return None


def snapshot_paths(paths):
    result = []
    for path in paths:
        try:
            st = path.lstat()
            result.append({"path": str(path), "dev": st.st_dev, "ino": st.st_ino,
                           "size": st.st_size, "mtime_ns": st.st_mtime_ns})
        except Exception:
            result.append({"path": str(path), "missing": True})
    return result


def read_lineage(state_dir):
    path = state_dir / ".deploy-lineage.json"
    if not path.exists():
        return None, "deploy lineage is missing"
    if path.is_symlink() or not path.is_file():
        return None, "deploy lineage is not a regular file"
    try:
        data = load_json_strict(path)
    except Exception as exc:
        return None, "deploy lineage is unreadable: %s" % exc
    if not isinstance(data, dict) or data.get("schema") != LINEAGE_SCHEMA:
        return None, "deploy lineage schema is not %s" % LINEAGE_SCHEMA
    for key in ("current_runtime", "immediate_previous", "last_known_good", "candidate"):
        if key not in data:
            return None, "deploy lineage is missing %s" % key
    if not isinstance(data.get("current_runtime"), dict):
        return None, "deploy lineage current_runtime is not an object"
    for key in ("immediate_previous", "last_known_good", "candidate"):
        if data.get(key) is not None and not isinstance(data.get(key), dict):
            return None, "deploy lineage %s is not an object" % key
    for key in ("rejected", "retired", "events"):
        if not isinstance(data.get(key, []), list):
            return None, "deploy lineage %s is not a list" % key
    return data, None


def lineage_plan(data, now=None):
    now = time.time() if now is None else float(now)
    required = []
    retirable = []
    tags = set()
    errors = []

    def identity(row, label, need_complete=False):
        if not isinstance(row, dict) or not row.get("tag") or not IMAGE_ID_RE.match(str(row.get("image_id") or "")):
            errors.append("deploy lineage %s identity is incomplete" % label)
            return None
        if not TAG_RE.match(str(row["tag"])):
            errors.append("deploy lineage %s tag is invalid" % label)
            return None
        if need_complete and not row.get("identity_complete"):
            errors.append("deploy lineage %s has no full SHA/release identity" % label)
            return None
        tags.add(row["tag"])
        return {"label": label, "tag": row["tag"], "image_id": row["image_id"]}

    cur = identity(data.get("current_runtime"), "current_runtime", need_complete=True)
    if cur:
        required.append(cur)
    lkg = data.get("last_known_good")
    if lkg is not None:
        item = identity(lkg, "last_known_good", need_complete=True)
        if item:
            required.append(item)
    cand = data.get("candidate")
    if cand is not None:
        item = identity(cand, "candidate", need_complete=True)
        if item:
            required.append(item)
    prev = data.get("immediate_previous")
    if prev is not None:
        item = identity(prev, "immediate_previous")
        if item:
            lease = parse_utc(prev.get("lease_until"))
            if lease <= 0:
                errors.append("deploy lineage immediate_previous has no readable lease_until")
            elif lease > now:
                required.append(item)
            else:
                retirable.append({"source": "expired_immediate_previous", "tag": item["tag"],
                                  "image_id": item["image_id"]})

    def add_retirable(collection, source):
        rows = data.get(collection, [])
        if not isinstance(rows, list):
            errors.append("deploy lineage %s is not a list" % collection)
            return
        for row in rows:
            if not isinstance(row, dict):
                continue
            tag = row.get("tag")
            image_id = row.get("image_id")
            if not tag or not image_id:
                continue
            if not TAG_RE.match(str(tag)) or not IMAGE_ID_RE.match(str(image_id)):
                continue
            tags.add(tag)
            if row.get("identity_complete") is not True:
                continue
            retirable.append({"source": source, "tag": tag, "image_id": image_id})

    add_retirable("rejected", "rejected")
    add_retirable("retired", "retired")
    return {"required": required, "retirable": retirable, "tags": sorted(tags), "errors": errors}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--backup-dir", default="/srv/backups")
    parser.add_argument("--state-dir", default="/srv/newsblur")
    parser.add_argument("--docker-root", default=None)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--no-docker", action="store_true")
    parser.add_argument("--no-lock", action="store_true")
    args = parser.parse_args()

    backup_dir = Path(args.backup_dir).resolve()
    state_dir = Path(args.state_dir).resolve()
    errors = []
    for path, label in ((backup_dir, "backup-dir"), (state_dir, "state-dir")):
        problem = root_safe(path, label)
        if problem:
            errors.append(problem)
    if errors:
        print("; ".join(errors), file=sys.stderr)
        return 2

    if args.no_lock and (str(backup_dir).startswith("/srv/") or str(state_dir).startswith("/srv/")):
        print("--no-lock is only allowed on test fixtures, not production roots", file=sys.stderr)
        return 2

    lock = None
    if not args.no_lock:
        lock = open(state_dir / ".storage.lock", "w")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("another storage maintenance or backup holds .storage.lock", file=sys.stderr)
            return 75
    # Same order everywhere: storage lock first, then observe the deploy lock.
    if (state_dir / ".deploy.lock").exists():
        print("deploy lock present; refusing storage maintenance", file=sys.stderr)
        return 75

    state, state_error = read_state(state_dir)
    if state_error:
        errors.append(state_error)
    pointers = [
        pointer_info(state_dir / ".last-full-backup", "last_full", backup_dir),
        pointer_info(state_dir / ".previous-full-backup", "previous_full", backup_dir),
        pointer_info(state_dir / ".last-backup", "last_backup", backup_dir),
    ]
    detail = state.get("detail", "")
    if detail.startswith("backup="):
        detail_path = detail.split("=", 1)[1].strip()
        pointers.append(pointer_info(Path(detail_path), "deploy_detail", backup_dir))
    for p in pointers:
        if p["present"] and not p["valid"]:
            errors.append("%s pointer invalid: %s" % (p["label"], p["reason"]))

    lineage_path = state_dir / ".deploy-lineage.json"
    lineage, lineage_error = read_lineage(state_dir)
    lineage_identity = snapshot_paths([lineage_path])[0]
    lineage_view = {"path": str(lineage_path), "present": lineage_path.exists(),
                    "valid": lineage is not None, "error": lineage_error,
                    "protected": [], "retirable": [], "unknown": []}
    lineage_protected = []
    lineage_retirable = []
    lineage_tags = set()
    lineage_plan_errors = []
    if lineage_error:
        errors.append(lineage_error)
    if lineage is not None:
        plan = lineage_plan(lineage)
        lineage_plan_errors = plan["errors"]
        errors.extend(lineage_plan_errors)
        lineage_protected = plan["required"]
        lineage_retirable = plan["retirable"]
        lineage_tags = set(plan["tags"])
        lineage_view["protected"] = list(lineage_protected)
        state_cur = (state.get("current_tag") or "").strip()
        lineage_cur = (lineage.get("current_runtime") or {}).get("tag")
        if state_cur and state_cur != lineage_cur:
            errors.append("deploy state current_tag %s does not match lineage current_runtime %s" %
                          (state_cur, lineage_cur))

    protected_candidates = {Path(p["resolved"]) for p in pointers if p["valid"] and p["resolved"]}
    # A present-but-invalid pointer target that still exists must also be kept.
    for p in pointers:
        if p["present"] and p["resolved"]:
            protected_candidates.add(Path(p["resolved"]))

    fulls = []
    unknown_fulls = []
    for path in sorted(backup_dir.iterdir()):
        if path.is_symlink() or not path.is_dir():
            continue
        if not FULL_RE.match(path.name):
            if path.name.startswith("full-"):
                unknown_fulls.append(str(path))
            continue
        fulls.append(full_backup_info(path))
    fulls.sort(key=lambda row: (row["created_ts"], row["name"]), reverse=True)
    by_path = {Path(row["path"]).resolve(): row for row in fulls}

    def parent_full(path):
        try:
            candidate = Path(path).resolve(strict=False)
        except Exception:
            return None
        for row in fulls:
            full_path = Path(row["path"]).resolve()
            if candidate == full_path or full_path in candidate.parents:
                return full_path
        return None

    # Protect every full backup that contains any pointer target.  This covers
    # .last-full-backup / .previous-full-backup, the deploy detail directory,
    # and a member pointer such as .last-backup pointing at postgres.dump
    # inside a full snapshot.  A present-but-invalid target that still exists
    # is protected too; unknown state already blocks apply.
    protected_full = set()
    for p in pointers:
        for candidate in (p.get("target"), p.get("resolved")):
            if not candidate:
                continue
            full_path = parent_full(candidate)
            if full_path:
                protected_full.add(full_path)
    for candidate in protected_candidates:
        full_path = parent_full(candidate)
        if full_path:
            protected_full.add(full_path)
    verified_fulls = [row for row in fulls if row["verified"]]
    valid_fulls = [row for row in fulls if row["valid"]]
    legacy_fulls = [row for row in fulls if row["legacy"]]

    keep_full = set(protected_full)
    # Legacy v3 snapshots are not verified for the R52 floor, but they are
    # still known project backups: keep them out of the "failed sample" bucket
    # until an operator migrates or explicitly retires them.  Corrupt or
    # incomplete full directories remain failed samples.
    keep_full |= {Path(row["path"]).resolve() for row in legacy_fulls}
    verified_kept = [p for p in keep_full if by_path.get(p, {}).get("verified")]
    for row in verified_fulls:
        p = Path(row["path"]).resolve()
        if len(verified_kept) >= 3:
            break
        if p not in keep_full:
            keep_full.add(p)
            verified_kept.append(p)
    # Hard floor: never use a legacy/corrupt directory to pretend the floor is
    # met.  If fewer than two verified snapshots exist, keep every full.
    verified_floor_ok = len(verified_kept) >= 2
    if not verified_floor_ok:
        keep_full |= {Path(row["path"]).resolve() for row in fulls}

    # Soft 1 GiB / upper 2 GiB budget.  Protected snapshots are never dropped,
    # and the last two verified snapshots are never dropped either.
    def full_bytes(paths):
        return sum(size_of(Path(p)) for p in paths)

    pg_dumps = []
    unknown_pg = []
    for path in sorted(backup_dir.iterdir()):
        if not path.is_file() or path.is_symlink():
            continue
        if not PG_RE.match(path.name):
            if path.name.startswith("newsblur-") and path.name.endswith(".dump"):
                unknown_pg.append(str(path))
            continue
        pg_dumps.append({"path": str(path), "name": path.name, "mtime": path.stat().st_mtime,
                         "bytes": path.stat().st_size, "allocated": path.stat().st_blocks * 512})
    pg_dumps.sort(key=lambda row: row["mtime"], reverse=True)
    cutoff = time.time() - PG_DAYS * 86400
    keep_pg = set()
    if pg_dumps:
        keep_pg.add(pg_dumps[0]["path"])
        last_backup = next((p for p in pointers if p["label"] == "last_backup" and p["present"]), None)
        if last_backup:
            for candidate in (last_backup.get("resolved"), last_backup.get("target")):
                if candidate and Path(candidate).is_file() and under(candidate, backup_dir):
                    keep_pg.add(str(Path(candidate).resolve()))
        for row in pg_dumps:
            if row["mtime"] >= cutoff:
                keep_pg.add(row["path"])

    config_files = []
    for path in state_dir.iterdir():
        if path.is_file() and not path.is_symlink():
            stamp = config_stamp(path.name)
            if stamp:
                config_files.append({"path": str(path), "name": path.name, "stamp": stamp,
                                     "bytes": path.stat().st_size})
    stamps = sorted({row["stamp"] for row in config_files}, reverse=True)
    keep_stamps = set(stamps[:3])
    if state.get("stamp"):
        keep_stamps.add(state["stamp"])
    keep_config = {row["path"] for row in config_files if row["stamp"] in keep_stamps}

    failed = []
    for row in fulls:
        path = Path(row["path"])
        if path.resolve() in keep_full or row["legacy"] or row["valid"]:
            continue
        if row["owned_failed"]:
            failed.append(path)
        else:
            unknown_fulls.append(str(path))
    failed.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    keep_failed = set()
    failed_bytes = 0
    failed_cutoff = time.time() - 7 * 86400
    for path in failed:
        if len(keep_failed) >= MAX_FAILED or path.stat().st_mtime < failed_cutoff:
            continue
        size = size_of(path)
        if failed_bytes + size > FAILED_LIMIT and keep_failed:
            continue
        keep_failed.add(path)
        failed_bytes += size
    for path in failed:
        if path.resolve() in protected_full:
            keep_failed.add(path)

    # Only the dedicated staging root is eligible.  Arbitrary *.tmp/*.tar files
    # in the state root are unknown project data and are never deleted.
    staging_root = state_dir / "staging"
    staging = []
    if staging_root.is_dir() and not staging_root.is_symlink():
        for path in staging_root.iterdir():
            if path.is_symlink() or not path.is_file():
                continue
            if os.geteuid() != 0 and path.stat().st_uid not in (os.geteuid(), 0):
                continue
            staging.append({"path": str(path), "bytes": path.stat().st_size,
                            "mtime": path.stat().st_mtime, "name": path.name})
    staging.sort(key=lambda row: row["mtime"])
    now = time.time()
    # A recent file may be an in-flight transfer.  Only completed staging
    # files older than the grace period are eligible; unknown activity stays.
    eligible_staging = [row for row in staging if now - row["mtime"] >= STAGING_MIN_AGE]
    active_staging = [row for row in staging if now - row["mtime"] < STAGING_MIN_AGE]
    staging_total = sum(row["bytes"] for row in staging)
    staging_delete = set()
    for row in eligible_staging:
        if staging_total <= STAGING_LIMIT:
            break
        staging_delete.add(row["path"])
        staging_total -= row["bytes"]

    # Snapshot every candidate before the plan is finalized.  Apply compares
    # against this earlier identity, not a snapshot taken immediately before
    # deletion, so a replacement during the planning window is visible.
    initial_identity = {}
    for row in fulls:
        path = Path(row["path"])
        initial_identity[str(path.resolve())] = snapshot_paths([path])[0]
    for row in pg_dumps:
        path = Path(row["path"])
        initial_identity[str(path.resolve())] = snapshot_paths([path])[0]
    for row in config_files:
        path = Path(row["path"])
        initial_identity[str(path.resolve())] = snapshot_paths([path])[0]
    for row in staging:
        path = Path(row["path"])
        initial_identity[str(path.resolve())] = snapshot_paths([path])[0]

    # R52-A07: the 1 GiB / 2 GiB project budget covers retained full backups,
    # failed samples, PG dumps, config generations and staging, not only the
    # verified full set.  Trim only non-protected, non-floor items.
    def retained_bytes():
        return (full_bytes(keep_full)
                + sum(size_of(p) for p in keep_failed)
                + sum(Path(row["path"]).stat().st_size for row in pg_dumps if row["path"] in keep_pg)
                + sum(row["bytes"] for row in config_files if row["path"] in keep_config)
                + sum(row["bytes"] for row in staging if row["path"] not in staging_delete))

    over_budget = retained_bytes() > UPPER_BUDGET
    if over_budget:
        # Failed samples have the least recovery value.
        for path in sorted(keep_failed, key=lambda p: p.stat().st_mtime):
            if retained_bytes() <= UPPER_BUDGET:
                break
            if path.resolve() in protected_full:
                continue
            keep_failed.discard(path)
        # Keep the newest PG dump and the pointer target; trim older dumps.
        protected_pg = {pg_dumps[0]["path"]} if pg_dumps else set()
        for p in pointers:
            if p["label"] == "last_backup" and p["valid"] and p["resolved"]:
                protected_pg.add(p["resolved"])
        for row in sorted(pg_dumps, key=lambda r: r["mtime"]):
            if retained_bytes() <= UPPER_BUDGET:
                break
            if row["path"] in protected_pg:
                continue
            keep_pg.discard(row["path"])
        # Keep the current state stamp and the newest config generation.
        protected_config = {row["path"] for row in config_files if row["stamp"] == state.get("stamp")}
        newest_stamp = max((row["stamp"] for row in config_files), default="")
        protected_config |= {row["path"] for row in config_files if row["stamp"] == newest_stamp}
        for row in sorted(config_files, key=lambda r: r["stamp"]):
            if retained_bytes() <= UPPER_BUDGET:
                break
            if row["path"] in protected_config:
                continue
            keep_config.discard(row["path"])
        # Fulls: drop only non-protected verified copies beyond the hard floor.
        for candidate in sorted(keep_full, key=lambda p: (by_path.get(p, {}).get("created_ts", 0), p.name)):
            if retained_bytes() <= UPPER_BUDGET:
                break
            if candidate in protected_full:
                continue
            verified_in_keep = [p for p in keep_full if by_path.get(p, {}).get("verified")]
            if by_path.get(candidate, {}).get("verified") and len(verified_in_keep) <= 2:
                continue
            keep_full.discard(candidate)
        # Staging older than grace is next; protected/active staging stays.
        for row in eligible_staging:
            if retained_bytes() <= UPPER_BUDGET:
                break
            if row["path"] not in staging_delete:
                staging_delete.add(row["path"])

    image_info = {"available": False, "all": [], "protected": [], "delete": [], "unmanaged": []}
    docker_error = None
    if not args.no_docker:
        protected_tags = set()
        for key in ("current_tag", "previous_tag", "candidate_tag"):
            value = state.get(key, "").strip()
            if value:
                protected_tags.add("rssnews/web:" + value)
        for item in lineage_protected:
            protected_tags.add("rssnews/web:" + item["tag"])
        # Protect every tag named in an otherwise malformed lineage too; apply is
        # already blocked by the lineage error, but a report must not imply the
        # image is disposable.  A valid lineage uses its lease-aware plan instead:
        # expired immediate_previous/rejected/retired entries are retirable.
        if lineage is not None and lineage_plan_errors:
            for key in ("current_runtime", "last_known_good", "candidate", "immediate_previous"):
                ident = lineage.get(key)
                if isinstance(ident, dict) and ident.get("tag"):
                    protected_tags.add("rssnews/web:" + str(ident["tag"]))
        try:
            image_info = image_inventory(protected_tags)
        except DockerError as exc:
            docker_error = str(exc)
            errors.append(docker_error)
            image_info = {"available": False, "all": [], "protected": [], "delete": [],
                          "unmanaged": [], "error": docker_error}
        if image_info.get("available"):
            all_tags = set(image_info.get("all", []))
            known_refs = {"rssnews/web:" + tag for tag in lineage_tags} | protected_tags
            image_info["unmanaged"] = sorted(tag for tag in all_tags if tag not in known_refs)
            if lineage is not None:
                tag_to_id = image_info.get("tag_to_id", {})
                for item in lineage_protected:
                    ref = "rssnews/web:" + item["tag"]
                    actual = tag_to_id.get(ref)
                    if actual is None:
                        errors.append("lineage %s image %s is missing" % (item["label"], ref))
                    elif actual != item["image_id"]:
                        errors.append("lineage %s tag %s now resolves to %s, recorded %s" %
                                      (item["label"], ref, actual, item["image_id"]))
                allowed = []
                protected_ids = set(image_info.get("protected_ids", []))
                for item in lineage_retirable:
                    ref = "rssnews/web:" + item["tag"]
                    if tag_to_id.get(ref) != item["image_id"]:
                        lineage_view["unknown"].append(
                            {"source": item["source"], "tag": item["tag"],
                             "reason": "tag no longer resolves to the recorded image id"})
                        continue
                    if ref in protected_tags or item["image_id"] in protected_ids:
                        continue
                    allowed.append(ref)
                image_info["delete"] = sorted(set(allowed))
                lineage_view["retirable"] = [
                    {"source": row["source"], "tag": row["tag"], "image_id": row["image_id"]}
                    for row in lineage_retirable if "rssnews/web:" + row["tag"] in allowed]
            else:
                image_info["delete"] = []
    else:
        lineage_view["unknown"].append({"source": "lineage", "tag": "*",
                                        "reason": "--no-docker; image identity not verified"})
    lineage_view["unmanaged_images"] = image_info.get("unmanaged", [])

    full_delete = []
    if verified_floor_ok and not errors:
        full_delete = [row["path"] for row in valid_fulls
                       if Path(row["path"]).resolve() not in keep_full
                       and str(Path(row["path"]).resolve()) not in {str(p) for p in keep_failed}]
    failed_delete = [str(p) for p in failed if p not in keep_failed] if not errors else []
    pg_delete = [row["path"] for row in pg_dumps if row["path"] not in keep_pg] if not errors else []
    config_delete = [row for row in config_files if row["path"] not in keep_config] if not errors else []
    staging_delete = staging_delete if not errors else set()
    image_delete = image_info.get("delete", []) if not errors else []

    block_apply = bool(errors) or not verified_floor_ok
    planned = []
    for path_s in full_delete:
        planned.append({"kind": "full_backup", "path": path_s, "reason": "unprotected and over retention"})
    for path_s in failed_delete:
        planned.append({"kind": "failed_backup", "path": path_s, "reason": "failed sample beyond retention"})
    for path_s in pg_delete:
        planned.append({"kind": "pg_dump", "path": path_s, "reason": "older than 7 days and unprotected"})
    for row in config_delete:
        planned.append({"kind": "config_backup", "path": row["path"], "reason": "outside newest 3 config generations"})
    for path_s in sorted(staging_delete):
        planned.append({"kind": "staging", "path": path_s, "reason": "dedicated staging root over 512 MiB"})
    for tag in image_delete:
        planned.append({"kind": "image", "tag": tag,
                        "reason": "lineage-owned image with no remaining protected reference"})

    total_delete = (sum(size_of(Path(p)) for p in full_delete + failed_delete)
                    + sum(Path(p).stat().st_size for p in pg_delete)
                    + sum(row["bytes"] for row in config_delete)
                    + sum(Path(p).stat().st_size for p in staging_delete))

    # Every full backup directory gets exactly one quality label and exactly
    # one retention label.  The two dimensions are independent partitions of
    # the same total; summary fields are derived from them and never from a
    # "keep" count.  R56 reported verified=6 because it copied keep=6 while
    # only 3 snapshots had a valid hash-bound .verified marker.
    def _resolved(value):
        return str(Path(value).resolve())

    full_delete_set = {_resolved(p) for p in full_delete}
    failed_delete_set = {_resolved(p) for p in failed_delete}
    full_protected_set = {_resolved(p) for p in protected_full}
    quality_counts = {"verified": 0, "legacy_valid": 0, "unverified": 0,
                      "failed": 0, "unknown": 0}
    retention_counts = {"protected": 0, "retained": 0, "deleted": 0}
    classified_fulls = []
    for row in fulls:
        if row["verified"]:
            quality = "verified"
        elif row["legacy"]:
            quality = "legacy_valid"
        elif row["valid"]:
            quality = "unverified"
        elif row["owned_failed"]:
            quality = "failed"
        else:
            quality = "unknown"
        resolved = _resolved(row["path"])
        if resolved in full_protected_set:
            retention = "protected"
        elif resolved in full_delete_set or resolved in failed_delete_set:
            retention = "deleted"
        else:
            retention = "retained"
        quality_counts[quality] += 1
        retention_counts[retention] += 1
        classified_fulls.append({
            "name": row["name"],
            "path": row["path"],
            "quality": quality,
            "retention": retention,
            "valid": row["valid"],
            "legacy": row["legacy"],
            "verified": row["verified"],
            "owned_failed": row["owned_failed"],
        })
    if (sum(quality_counts.values()) != len(fulls)
            or sum(retention_counts.values()) != len(fulls)):
        raise RuntimeError("internal error: full backup classification is not a partition")
    good_quality = ("verified", "legacy_valid", "unverified")
    full_keep_classified = [item["path"] for item in classified_fulls
                            if item["quality"] in good_quality
                            and item["retention"] != "deleted"]
    full_kept_good = sum(1 for item in classified_fulls
                         if item["quality"] in good_quality and item["retention"] != "deleted")
    report = {
        "schema": SCHEMA,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "mode": "apply" if args.apply else "dry-run",
        "roots": {"backup_dir": str(backup_dir), "state_dir": str(state_dir)},
        "disk": {"backup": disk_info(backup_dir), "state": disk_info(state_dir)},
        "state": {"errors": errors, "deploy_state": state, "pointers": pointers},
        "lineage": lineage_view,
        "classification": {
            "full_backups": {
                "total": sum(quality_counts.values()),
                "quality": quality_counts,
                "retention": retention_counts,
                "items": classified_fulls,
                "note": "quality and retention are independent partitions of the same total; "
                        "do not sum across dimensions.  retention.deleted counts both policy "
                        "deletions (full_backups.delete) and failed-sample deletions "
                        "(failed_backups.delete); deleted means selected by this run "
                        "(planned in dry-run, executed in apply).  full_backups.keep and "
                        "summary.full_keep count usable fulls only (verified, legacy_valid, "
                        "unverified); kept failed samples are in failed_backups.keep.",
            },
        },
        "summary": {
            "full_total": sum(quality_counts.values()),
            "full_verified": quality_counts["verified"],
            "full_legacy_valid": quality_counts["legacy_valid"],
            "full_unverified": quality_counts["unverified"],
            "full_failed": quality_counts["failed"],
            "full_unknown": quality_counts["unknown"],
            "full_protected": retention_counts["protected"],
            "full_retained": retention_counts["retained"],
            "full_deleted": retention_counts["deleted"],
            "full_keep": full_kept_good,
            "full_failed_kept": sum(1 for item in classified_fulls
                                    if item["quality"] == "failed" and item["retention"] != "deleted"),
            "full_keep_verified": sum(1 for item in classified_fulls
                                      if item["verified"] and item["retention"] != "deleted"),
        },
        "full_backups": {
            "total": sum(quality_counts.values()),
            "valid": quality_counts["verified"] + quality_counts["unverified"],
            "verified": quality_counts["verified"],
            "keep": sorted(full_keep_classified),
            "delete": full_delete,
            "verified_floor": {"required": 2, "found": len(verified_kept), "satisfied": verified_floor_ok},
        },
        "legacy_backups": {
            "total": quality_counts["legacy_valid"],
            "keep": sorted(_resolved(item["path"]) for item in classified_fulls
                           if item["quality"] == "legacy_valid" and item["retention"] != "deleted"),
            "delete": [],
        },
        "unknown_backups": {"full": sorted(set(unknown_fulls)), "pg": sorted(set(unknown_pg)),
                            "note": "unknown names are reported and never deleted"},
        "pg_dumps": {"total": len(pg_dumps), "keep": sorted(keep_pg), "delete": pg_delete},
        "config_backups": {"total": len(config_files), "keep_stamps": sorted(keep_stamps),
                           "keep": len(keep_config), "delete": [row["path"] for row in config_delete]},
        "failed_backups": {
            "total": sum(1 for item in classified_fulls if item["quality"] == "failed"
                         and item["retention"] != "protected"),
            "keep": sorted(_resolved(item["path"]) for item in classified_fulls
                           if item["quality"] == "failed" and item["retention"] == "retained"),
            "delete": failed_delete,
            "protected": sorted(_resolved(item["path"]) for item in classified_fulls
                                if item["quality"] == "failed" and item["retention"] == "protected"),
        },
        "staging": {"root": str(staging_root), "total_bytes": sum(row["bytes"] for row in staging),
                    "active": len(active_staging), "active_bytes": sum(row["bytes"] for row in active_staging),
                    "delete": sorted(staging_delete)},
        "images": image_info,
        "protected": {"full": sorted(str(p) for p in protected_full)},
        "over_budget": {
            "soft": SOFT_BUDGET, "upper": UPPER_BUDGET,
            "retained_bytes": retained_bytes(),
            "retained_full_bytes": full_bytes(keep_full),
            "status": "OVER_BUDGET_PROTECTED" if over_budget else "OK",
        },
        "planned": planned,
        "delete": {
            "full_backups": full_delete, "failed_backups": failed_delete,
            "pg_dumps": pg_delete, "config_backups": [row["path"] for row in config_delete],
            "staging": sorted(staging_delete), "images": image_delete,
        },
        "would_free_bytes": total_delete,
        "would_free_human": bytes_h(total_delete),
        "apply_blocked": block_apply,
        "notes": [],
    }
    if not verified_floor_ok:
        report["notes"].append("verified floor not met; refusing to delete any full backup")
    if over_budget:
        report["notes"].append("retained verified snapshots exceed the 2 GiB upper budget; protected, not deleted")
    if args.no_docker:
        report["notes"].append("docker inventory skipped by --no-docker; no image deletion")
    if lineage_error:
        report["notes"].append("deploy lineage invalid: %s; apply blocked" % lineage_error)
    report["notes"].append("only lineage-owned rejected/retired/expired images without "
                           "protected or container references are retired; other rssnews/web "
                           "tags are reported as unmanaged and kept")

    if args.apply:
        if block_apply:
            print("refusing apply: %s" % ("; ".join(errors) if errors else "verified floor not met"),
                  file=sys.stderr)
            if args.json:
                print(json.dumps(report, indent=2, sort_keys=True))
            return 2
        # Re-read all protection pointers in the same held lock before deleting.
        now_state, now_error = read_state(state_dir)
        now_pointers = [
            pointer_info(state_dir / ".last-full-backup", "last_full", backup_dir),
            pointer_info(state_dir / ".previous-full-backup", "previous_full", backup_dir),
            pointer_info(state_dir / ".last-backup", "last_backup", backup_dir),
        ]
        detail_now = now_state.get("detail", "")
        if detail_now.startswith("backup="):
            now_pointers.append(pointer_info(Path(detail_now.split("=", 1)[1].strip()),
                                             "deploy_detail", backup_dir))
        if now_error or now_state.get("stamp") != state.get("stamp") or detail_now != detail:
            print("deploy state changed during maintenance; refusing apply", file=sys.stderr)
            return 75
        for p in now_pointers:
            old = next((q for q in pointers if q["label"] == p["label"]), None)
            if old is None:
                print("protection pointer set changed during maintenance; refusing apply", file=sys.stderr)
                return 75
            if p["present"] != old["present"]:
                print("protection pointer changed during maintenance; refusing apply", file=sys.stderr)
                return 75
            if p["present"] and (p["resolved"] != old["resolved"] or p["target"] != old["target"]):
                print("protection pointer target changed during maintenance; refusing apply", file=sys.stderr)
                return 75
        # The lineage is the authority for which images may be retired.  It
        # must be byte-for-byte the plan's copy before anything is removed.
        now_lineage, now_lineage_error = read_lineage(state_dir)
        now_lineage_identity = snapshot_paths([lineage_path])[0]
        if (now_lineage_error or now_lineage is None or now_lineage != lineage
                or now_lineage_identity != lineage_identity):
            print("deploy lineage changed during maintenance; refusing apply", file=sys.stderr)
            return 75
        # Confirm every planned deletion is the same inode/dev observed before
        # the plan was built, so a replacement cannot be swept away.
        planned_paths = ([Path(p) for p in full_delete + failed_delete]
                         + [Path(p) for p in pg_delete]
                         + [Path(row["path"]) for row in config_delete]
                         + [Path(p) for p in staging_delete])
        for path in planned_paths:
            key = str(path.resolve())
            initial = initial_identity.get(key)
            current = snapshot_paths([path])[0]
            if initial is None:
                print("planned path was not in the initial snapshot: %s" % path, file=sys.stderr)
                return 75
            if (initial.get("missing") or current.get("missing")
                    or current.get("dev") != initial.get("dev")
                    or current.get("ino") != initial.get("ino")):
                print("planned path changed before apply: %s" % path, file=sys.stderr)
                return 75

        deleted = []
        failed_actions = []
        for path_s in full_delete + failed_delete:
            path = Path(path_s)
            if not under(path, backup_dir) or path.is_symlink():
                failed_actions.append({"kind": "full_backup", "path": path_s,
                                       "error": "path escaped or became symlink"})
                continue
            if path.resolve() in keep_full or path.resolve() in protected_full:
                continue
            if not path.exists():
                continue
            try:
                before = size_of(path)
                alloc = allocated_of(path)
                shutil.rmtree(path)
                deleted.append({"kind": "full_backup", "path": path_s, "bytes": before, "allocated": alloc})
            except Exception as exc:
                failed_actions.append({"kind": "full_backup", "path": path_s, "error": str(exc)})
        for path_s in pg_delete:
            path = Path(path_s)
            if not under(path, backup_dir) or path.is_symlink() or not path.is_file():
                continue
            if str(path) in keep_pg:
                continue
            try:
                before = path.stat().st_size
                alloc = path.stat().st_blocks * 512
                path.unlink()
                deleted.append({"kind": "pg_dump", "path": path_s, "bytes": before, "allocated": alloc})
            except Exception as exc:
                failed_actions.append({"kind": "pg_dump", "path": path_s, "error": str(exc)})
        for row in config_delete:
            path = Path(row["path"])
            if not under(path, state_dir) or path.is_symlink() or not path.is_file():
                continue
            try:
                before = row["bytes"]
                path.unlink()
                deleted.append({"kind": "config_backup", "path": row["path"], "bytes": before, "allocated": 0})
            except Exception as exc:
                failed_actions.append({"kind": "config_backup", "path": row["path"], "error": str(exc)})
        for path_s in sorted(staging_delete):
            path = Path(path_s)
            if not under(path, staging_root) or path.is_symlink() or not path.is_file():
                continue
            try:
                before = path.stat().st_size
                path.unlink()
                deleted.append({"kind": "staging", "path": path_s, "bytes": before, "allocated": 0})
            except Exception as exc:
                failed_actions.append({"kind": "staging", "path": path_s, "error": str(exc)})
        fresh_images = None
        if image_delete:
            if args.no_docker:
                print("image deletion planned without docker; refusing apply", file=sys.stderr)
                return 75
            try:
                fresh_images = image_inventory(set(protected_tags))
            except DockerError as exc:
                print("docker inventory failed before image deletion: %s; refusing apply" % exc,
                      file=sys.stderr)
                return 75
        for tag in image_delete:
            if not tag.startswith("rssnews/web:"):
                continue
            image_id = image_info.get("tag_to_id", {}).get(tag)
            fresh_id = fresh_images.get("tag_to_id", {}).get(tag)
            if fresh_id != image_id:
                failed_actions.append({"kind": "image", "tag": tag, "image_id": image_id,
                                       "error": "tag identity changed before rm"})
                continue
            if (tag in set(fresh_images.get("protected", []))
                    or image_id in set(fresh_images.get("protected_ids", []))
                    or image_id in set(fresh_images.get("container_refs", []))):
                failed_actions.append({"kind": "image", "tag": tag, "image_id": image_id,
                                       "error": "image became referenced before rm"})
                continue
            proc = subprocess.run(["docker", "image", "rm", tag], text=True, capture_output=True)
            if proc.returncode != 0:
                failed_actions.append({"kind": "image", "tag": tag,
                                       "error": (proc.stderr or proc.stdout).strip()[:300]})
                continue
            tag_check = subprocess.run(["docker", "image", "inspect", tag], text=True, capture_output=True)
            if tag_check.returncode == 0:
                failed_actions.append({"kind": "image", "tag": tag,
                                       "error": "tag still present after rm"})
                continue
            if not docker_missing(tag_check):
                failed_actions.append({"kind": "image", "tag": tag,
                                       "error": "tag inspect after rm failed: %s" %
                                                (tag_check.stderr or tag_check.stdout).strip()[:300]})
                continue
            image_removed = None
            if image_id:
                image_check = subprocess.run(["docker", "image", "inspect", image_id],
                                             text=True, capture_output=True)
                if image_check.returncode == 0:
                    image_removed = False
                elif docker_missing(image_check):
                    image_removed = True
                else:
                    failed_actions.append({"kind": "image", "tag": tag, "image_id": image_id,
                                           "error": "image inspect after rm failed: %s" %
                                                    (image_check.stderr or image_check.stdout).strip()[:300]})
                    continue
            deleted.append({"kind": "image", "tag": tag, "image_id": image_id,
                            "image_removed": image_removed,
                            "status": "removed" if image_removed else "untagged"})
        report["deleted"] = deleted
        report["failed"] = failed_actions
        report["remaining"] = {
            "full_backups": len([p for p in backup_dir.iterdir()
                                 if p.is_dir() and not p.is_symlink() and FULL_RE.match(p.name)]),
            "pg_dumps": len([p for p in backup_dir.iterdir()
                             if p.is_file() and not p.is_symlink() and PG_RE.match(p.name)]),
            "config_backups": len([p for p in state_dir.iterdir() if p.is_file() and config_stamp(p.name)]),
            "images": len(image_inventory(set()).get("all", [])) if not args.no_docker and not docker_error else None,
        }
        if failed_actions:
            report["notes"].append("some planned deletions failed; see failed[]")

    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print("storage maintenance: %s" % report["mode"])
        print("disk: backup=%s%% free=%s | state=%s%% free=%s" % (
            report["disk"]["backup"]["used_pct"], bytes_h(report["disk"]["backup"]["free"]),
            report["disk"]["state"]["used_pct"], bytes_h(report["disk"]["state"]["free"])))
        print("full backups: total=%s verified=%s keep=%s delete=%s floor=%s" % (
            report["summary"]["full_total"], report["summary"]["full_verified"],
            report["summary"]["full_keep"], len(full_delete), verified_floor_ok))
        print("full backups classification: verified=%s legacy_valid=%s unverified=%s "
              "failed=%s unknown=%s | protected=%s retained=%s deleted=%s" % (
                  quality_counts["verified"], quality_counts["legacy_valid"],
                  quality_counts["unverified"], quality_counts["failed"],
                  quality_counts["unknown"], retention_counts["protected"],
                  retention_counts["retained"], retention_counts["deleted"]))
        print("pg dumps: total=%s keep=%s delete=%s" % (len(pg_dumps), len(keep_pg), len(pg_delete)))
        print("config copies: total=%s keep=%s delete=%s" % (
            len(config_files), len(keep_config), len(config_delete)))
        print("failed samples: total=%s keep=%s delete=%s" % (
            len(failed), len(keep_failed), len(failed_delete)))
        print("images: all=%s delete=%s unmanaged=%s" % (
            len(image_info.get("all", [])), len(image_delete),
            len(image_info.get("unmanaged", []))))
        print("lineage: valid=%s protected=%s retirable=%s" % (
            lineage_view.get("valid"), len(lineage_view.get("protected", [])),
            len(lineage_view.get("retirable", []))))
        print("would free: %s" % report["would_free_human"])
        if args.apply:
            print("deleted entries: %s" % len(report.get("deleted", [])))
        if report["apply_blocked"]:
            print("apply blocked: %s" % ("; ".join(errors) if errors else "verified floor not met"))
    if args.apply and report.get("failed"):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
