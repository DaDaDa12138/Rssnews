#!/usr/bin/env python3
"""Bounded, auditable production storage maintenance.

Default is a read-only report.  `--apply` is required to delete anything.  The
command only removes RSSnews-owned artifacts in canonical backup/state paths and
never touches containers, volumes, databases, live config, or other projects.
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
from pathlib import Path

SCHEMA = "newsblur.storage_maintenance.v1"
STAMP_RE = re.compile(r"bak-(?:push-)?(\d{8}-\d{6})$")
CONFIG_RE = re.compile(r"\.bak-(?:push-)?(\d{8}-\d{6})$")
FULL_RE = re.compile(r"^full-(\d{8}-\d{6})$")
PG_RE = re.compile(r"^newsblur-(\d{8}-\d{6})\.dump$")
STAGING_RE = re.compile(r"(?:\.partial|\.tmp|\.tar(?:\.gz)?)$")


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


def read_state(state_dir):
    values = {}
    path = state_dir / ".deploy-state"
    try:
        for line in path.read_text().splitlines():
            if "=" in line:
                key, value = line.split("=", 1)
                values[key] = value
    except Exception:
        pass
    return values


def read_pointer(path):
    try:
        return Path(path.read_text().strip()).resolve()
    except Exception:
        return None


def under(path, parent):
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except Exception:
        return False


def full_backup_info(path):
    manifest = load_json(path / "manifest.json", {})
    checksums = (path / "SHA256SUMS").is_file()
    manifest_version = manifest.get("manifest_version") if isinstance(manifest, dict) else None
    valid = bool(checksums and isinstance(manifest_version, int) and manifest_version >= 2
                 and (path / "postgres.dump").is_file() and (path / "redis.rdb").is_file()
                 and (path / "media.tar.gz").is_file())
    verified = (path / ".verified").is_file() and valid
    redis = manifest.get("redis", {}) if isinstance(manifest, dict) else {}
    snapshot_metrics = isinstance(redis, dict) and all(k in redis for k in
        ("keys_total", "rs_keys", "keys_with_ttl", "durable_keys", "durable_digest", "rs_digest", "rs_card_digest"))
    return {
        "name": path.name,
        "path": str(path),
        "bytes": sum(p.stat().st_size for p in path.rglob("*") if p.is_file()),
        "manifest_version": manifest_version,
        "checksums": checksums,
        "valid": valid,
        "verified": verified,
        "snapshot_metrics": snapshot_metrics,
    }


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


def docker_lines(args):
    try:
        out = subprocess.check_output(["docker"] + args, stderr=subprocess.DEVNULL)
    except Exception:
        return []
    return [line.strip() for line in out.decode().splitlines() if line.strip()]


def image_inventory(protected_tags):
    rows = docker_lines(["image", "ls", "--format", "{{.Repository}}:{{.Tag}} {{.ID}}"])
    tag_to_id = {}
    rss = []
    for row in rows:
        parts = row.rsplit(" ", 1)
        if len(parts) != 2:
            continue
        tag, image_id = parts
        if tag.startswith("rssnews/web:"):
            rss.append(tag)
            tag_to_id[tag] = image_id
    rss.sort()
    containers = docker_lines(["ps", "-a", "--format", "{{.Image}}"])
    protected = set(protected_tags) | set(containers)
    # A container may reference an image by ID or digest; protect every tag
    # that resolves to the same image ID.
    protected_ids = set()
    for ref in list(protected):
        if ref.startswith("rssnews/web:"):
            if ref in tag_to_id:
                protected_ids.add(tag_to_id[ref])
        else:
            protected_ids.add(ref.replace("sha256:", ""))
    delete = []
    for tag in rss:
        if tag in protected or tag_to_id.get(tag) in protected_ids:
            continue
        delete.append(tag)
    return {"all": rss, "protected": sorted(protected), "delete": delete}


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


def config_stamp(name):
    match = CONFIG_RE.search(name)
    if match:
        return match.group(1)
    if name.endswith(".bak-20261207"):
        return "20261207"
    return None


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
    if not backup_dir.is_dir() or not state_dir.is_dir():
        print("backup-dir and state-dir must exist", file=sys.stderr)
        return 2
    if backup_dir == Path("/") or state_dir == Path("/"):
        print("refusing root as storage root", file=sys.stderr)
        return 2

    lock = None
    if not args.no_lock:
        lock = open(state_dir / ".storage.lock", "w")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("another storage maintenance or backup holds .storage.lock", file=sys.stderr)
            return 75
    if (state_dir / ".deploy.lock").exists():
        print("deploy lock present; refusing storage maintenance", file=sys.stderr)
        return 75

    state = read_state(state_dir)
    last_full = read_pointer(state_dir / ".last-full-backup")
    previous_full = read_pointer(state_dir / ".previous-full-backup")
    last_backup = read_pointer(state_dir / ".last-backup")
    detail_backup = None
    if state.get("detail", "").startswith("backup="):
        try:
            detail_backup = Path(state["detail"].split("=", 1)[1]).resolve()
        except Exception:
            pass
    protected_full = {p for p in (last_full, previous_full, detail_backup) if p is not None}

    fulls = []
    for path in sorted(backup_dir.glob("full-*")):
        if path.is_symlink() or not path.is_dir():
            continue
        info = full_backup_info(path)
        fulls.append(info)
    fulls.sort(key=lambda row: row["name"], reverse=True)
    by_path = {Path(row["path"]).resolve(): row for row in fulls}
    verified_fulls = [row for row in fulls if row["verified"]]
    valid_fulls = [row for row in fulls if row["valid"]]
    # Current/previous/deploy-lineage pointers are never candidates for
    # deletion, even if their verification marker is missing.
    keep_full = [p for p in protected_full if p in by_path]
    # Prefer independently verified snapshots for the three-copy target.
    for row in verified_fulls:
        p = Path(row["path"]).resolve()
        if p not in keep_full and len(keep_full) < 3:
            keep_full.append(p)
    # Legacy backups without a marker may fill a shortfall, but never displace
    # a verified snapshot.
    for row in valid_fulls:
        p = Path(row["path"]).resolve()
        if p not in keep_full and len(keep_full) < 3:
            keep_full.append(p)
    # Never drop below two valid snapshots, even if the budget is tight.
    if len([p for p in keep_full if by_path.get(p, {}).get("valid")]) < 2:
        for row in valid_fulls:
            p = Path(row["path"]).resolve()
            if p not in keep_full:
                keep_full.append(p)
            if len([q for q in keep_full if by_path.get(q, {}).get("valid")]) >= 2:
                break
    # Soft 1 GiB / upper 2 GiB project backup budget.  Keep protected lineage
    # and never go below two full snapshots; drop oldest unprotected snapshots
    # first when over the upper bound.
    def full_bytes(paths):
        return sum(size_of(Path(p)) for p in paths)
    if full_bytes(keep_full) > 2 * 1024 * 1024 * 1024 and len(keep_full) > 2:
        ordered = sorted(keep_full, key=lambda p: p.name, reverse=True)
        for candidate in reversed(ordered):
            if len(keep_full) <= 2 or full_bytes(keep_full) <= 2 * 1024 * 1024 * 1024:
                break
            if candidate in protected_full:
                continue
            keep_full.remove(candidate)
    keep_full = set(keep_full)

    pg_dumps = []
    for path in sorted(backup_dir.glob("newsblur-*.dump")):
        if path.is_file() and not path.is_symlink():
            pg_dumps.append({"path": str(path), "name": path.name, "mtime": path.stat().st_mtime,
                             "bytes": path.stat().st_size})
    pg_dumps.sort(key=lambda row: row["mtime"], reverse=True)
    cutoff = time.time() - 7 * 86400
    keep_pg = set()
    if pg_dumps:
        keep_pg.add(pg_dumps[0]["path"])
        if last_backup and last_backup.is_file() and last_backup.parent == backup_dir:
            keep_pg.add(str(last_backup))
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
    keep_stamps.add(state.get("stamp", ""))
    keep_config = {row["path"] for row in config_files if row["stamp"] in keep_stamps}

    # Failed/partial samples: bound age and count; never count valid retained fulls.
    failed = []
    for path in backup_dir.glob("full-*"):
        if path.is_dir() and not path.is_symlink() and path.resolve() not in keep_full:
            info = full_backup_info(path)
            if not info["valid"] or ".partial" in path.name or ".failed" in path.name:
                failed.append(path)
    failed.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    keep_failed = set(failed[:5])
    for path in failed:
        if path.resolve() in protected_full:
            keep_failed.add(path)

    staging = []
    for path in state_dir.iterdir():
        if path.is_file() and not path.is_symlink() and STAGING_RE.search(path.name):
            staging.append({"path": str(path), "bytes": path.stat().st_size,
                            "mtime": path.stat().st_mtime, "name": path.name})
    staging.sort(key=lambda row: row["mtime"])
    staging_total = sum(row["bytes"] for row in staging)
    staging_delete = set()
    for row in staging:
        if staging_total <= 512 * 1024 * 1024:
            break
        staging_delete.add(row["path"])
        staging_total -= row["bytes"]

    # Config copies are small, but still report/apply their old generations.
    config_delete = [row for row in config_files if row["path"] not in keep_config]

    image_info = {"all": [], "protected": [], "delete": []}
    if not args.no_docker:
        protected_tags = set()
        for key in ("current_tag", "previous_tag", "candidate_tag"):
            value = state.get(key, "").strip()
            if value:
                protected_tags.add("rssnews/web:" + value)
        image_info = image_inventory(protected_tags)

    # Invalid/partial directories are handled by the failed-sample list; only
    # valid, non-retained snapshots belong to the full-backup rotation list.
    full_delete = [row for row in fulls if row["valid"] and Path(row["path"]).resolve() not in keep_full]
    failed_names = {p.name for p in keep_failed}
    failed_delete = [p for p in failed if p.name not in failed_names]

    delete = {
        "full_backups": [row["path"] for row in full_delete],
        "failed_backups": [str(p) for p in failed_delete],
        "pg_dumps": [row["path"] for row in pg_dumps if row["path"] not in keep_pg],
        "config_backups": [row["path"] for row in config_delete],
        "staging": sorted(staging_delete),
        "images": image_info.get("delete", []),
    }
    total_delete = (sum(size_of(Path(p)) for p in delete["full_backups"] + delete["failed_backups"])
                    + sum(Path(p).stat().st_size for p in delete["pg_dumps"] + delete["config_backups"])
                    + sum(Path(p).stat().st_size for p in delete["staging"]))
    report = {
        "schema": SCHEMA,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "mode": "apply" if args.apply else "dry-run",
        "roots": {"backup_dir": str(backup_dir), "state_dir": str(state_dir)},
        "disk": {"backup": disk_info(backup_dir), "state": disk_info(state_dir)},
        "full_backups": {"total": len(fulls), "valid": len(valid_fulls), "keep": sorted(str(p) for p in keep_full),
                          "delete": delete["full_backups"]},
        "pg_dumps": {"total": len(pg_dumps), "keep": sorted(keep_pg), "delete": delete["pg_dumps"]},
        "config_backups": {"total": len(config_files), "keep_stamps": sorted(keep_stamps),
                           "keep": len(keep_config), "delete": delete["config_backups"]},
        "failed_backups": {"total": len(failed), "keep": sorted(str(p) for p in keep_failed),
                           "delete": delete["failed_backups"]},
        "staging": {"total_bytes": sum(row["bytes"] for row in staging), "delete": delete["staging"]},
        "images": image_info,
        "delete": delete,
        "would_free_bytes": total_delete,
        "would_free_human": bytes_h(total_delete),
        "protected": {"last_full": str(last_full) if last_full else None,
                      "previous_full": str(previous_full) if previous_full else None,
                      "last_backup": str(last_backup) if last_backup else None,
                      "deploy_stamp": state.get("stamp", "")},
        "notes": [],
    }
    if any(row["snapshot_metrics"] is False for row in fulls if row["valid"]):
        report["notes"].append("some full backups use pre-R51 manifest (no snapshot-derived Redis metrics)")

    if args.apply:
        deleted = []
        # Re-read pointers immediately before deletion.  If they changed, abort
        # rather than delete a snapshot a concurrent deploy just protected.
        now_last = read_pointer(state_dir / ".last-full-backup")
        now_prev = read_pointer(state_dir / ".previous-full-backup")
        if now_last != last_full or now_prev != previous_full:
            print("protection pointers changed during maintenance; refusing apply", file=sys.stderr)
            return 75
        for path_s in delete["full_backups"] + delete["failed_backups"]:
            path = Path(path_s)
            if not under(path, backup_dir) or path.is_symlink():
                continue
            if path.resolve() in keep_full or path.resolve() in protected_full:
                continue
            if path.exists():
                before = size_of(path)
                shutil.rmtree(path)
                deleted.append({"path": path_s, "bytes": before})
        for path_s in delete["pg_dumps"]:
            path = Path(path_s)
            if not under(path, backup_dir) or path.is_symlink() or not path.is_file():
                continue
            if str(path) in keep_pg:
                continue
            path.unlink()
            deleted.append({"path": path_s, "bytes": 0})
        for path_s in delete["config_backups"]:
            path = Path(path_s)
            if not under(path, state_dir) or path.is_symlink() or not path.is_file():
                continue
            path.unlink()
            deleted.append({"path": path_s, "bytes": 0})
        for path_s in delete["staging"]:
            path = Path(path_s)
            if not under(path, state_dir) or path.is_symlink() or not path.is_file():
                continue
            path.unlink()
            deleted.append({"path": path_s, "bytes": 0})
        for tag in delete["images"]:
            if not tag.startswith("rssnews/web:"):
                continue
            subprocess.run(["docker", "image", "rm", tag], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, check=False)
            deleted.append({"image": tag})
        report["deleted"] = deleted

    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print("storage maintenance: %s" % report["mode"])
        print("disk: backup=%s%% free=%s | state=%s%% free=%s" % (
            report["disk"]["backup"]["used_pct"], bytes_h(report["disk"]["backup"]["free"]),
            report["disk"]["state"]["used_pct"], bytes_h(report["disk"]["state"]["free"])))
        print("full backups: total=%s valid=%s keep=%s delete=%s" % (
            len(fulls), len(valid_fulls), len(keep_full), len(delete["full_backups"])))
        print("pg dumps: total=%s keep=%s delete=%s" % (
            len(pg_dumps), len(keep_pg), len(delete["pg_dumps"])))
        print("config copies: total=%s keep=%s delete=%s" % (
            len(config_files), len(keep_config), len(delete["config_backups"])))
        print("failed samples: total=%s keep=%s delete=%s" % (
            len(failed), len(keep_failed), len(delete["failed_backups"])))
        print("images: all=%s delete=%s" % (len(image_info.get("all", [])), len(image_info.get("delete", []))))
        print("would free: %s" % report["would_free_human"])
        if args.apply:
            print("deleted entries: %s" % len(report.get("deleted", [])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
