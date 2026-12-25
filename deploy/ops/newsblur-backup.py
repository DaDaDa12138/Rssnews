#!/usr/bin/env python3
"""R53 nightly PostgreSQL-only backup.

The nightly job is deliberately smaller than the full v4 backup: it writes one
PostgreSQL custom-format dump, validates its TOC, and never claims to be a
full PG+Redis+media snapshot.  It shares the storage lock protocol with deploy
and storage maintenance, fails closed on an unknown deploy lock or capacity,
and only rotates dumps it can prove it created (a matching sidecar metadata
file whose SHA-256 still matches the dump).
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import re
import socket
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = "newsblur.nightly_backup.v1"
DUMP_RE = re.compile(r"^newsblur-(\d{8}-\d{6})\.dump$")
PARTIAL_RE = re.compile(r"^newsblur-\d{8}-\d{6}\.dump\.partial\.(\d+)$")
RESULT_FILE = ".last-nightly-backup.json"
DEFAULT_RESERVE = 10 * 1024 ** 3
DEFAULT_WARN_FREE = 15 * 1024 ** 3
MAX_USE_PCT = 85
WARN_USE_PCT = 75
MAX_INODE_PCT = 90


def utcnow():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def script_sha():
    try:
        return sha256_file(Path(__file__).resolve())
    except Exception:
        return ""


def read_json(path, default=None):
    try:
        with open(path) as handle:
            return json.load(handle)
    except Exception:
        return default


def write_json_atomic(path, data):
    tmp = path.with_name(path.name + ".tmp.%d" % os.getpid())
    with open(tmp, "w") as handle:
        json.dump(data, handle, indent=2, sort_keys=True)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)
    fsync_dir(path.parent)


def fsync_dir(path):
    try:
        fd = os.open(str(path), os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    except Exception:
        return
    try:
        os.fsync(fd)
    except Exception:
        pass
    finally:
        os.close(fd)


def df(path):
    st = os.statvfs(path)
    total = st.f_blocks * st.f_frsize
    free = st.f_bavail * st.f_frsize
    used = total - free
    pct = (used * 100.0 / total) if total else 0.0
    files = st.f_files
    free_files = st.f_favail
    ipct = ((files - free_files) * 100.0 / files) if files else 0.0
    return {
        "path": str(path),
        "device": os.stat(path).st_dev,
        "total": total,
        "free": free,
        "used_pct": round(pct, 2),
        "inode_used_pct": round(ipct, 2),
        "files": files,
        "free_files": free_files,
    }


def deploy_lock_state(state_dir):
    lock = state_dir / ".deploy.lock"
    if not lock.exists():
        return {"present": False, "state": "absent", "reason": ""}
    owner = {}
    try:
        for line in (lock / "owner").read_text().splitlines():
            if "=" in line:
                key, value = line.split("=", 1)
                owner[key] = value
    except Exception:
        pass
    pid = owner.get("pid", "")
    host = owner.get("host", "")
    started = owner.get("started", "")
    alive = False
    if host == socket.gethostname() and pid.isdigit():
        try:
            os.kill(int(pid), 0)
            alive = True
        except Exception:
            alive = False
    age = None
    if started.isdigit():
        age = int(time.time()) - int(started)
    if alive:
        state = "active"
        reason = "deploy lock owner pid %s is alive on this host" % pid
    elif age is not None and age > 21600:
        state = "stale"
        reason = "deploy lock is older than 6h; operator review required"
    else:
        state = "unknown"
        reason = "deploy lock owner cannot be proven inactive"
    return {"present": True, "state": state, "reason": reason,
            "owner": {"pid": pid, "host": host, "started": started, "age_seconds": age}}


def query_db_size(container, db_user, db_name, timeout=60):
    cmd = ["docker", "exec", container, "psql", "-U", db_user, "-d", db_name,
           "-Atc", "SELECT pg_database_size(current_database())"]
    proc = subprocess.run(cmd, text=True, capture_output=True, timeout=timeout)
    if proc.returncode != 0:
        raise RuntimeError("pg_database_size failed: %s" % (proc.stderr or proc.stdout).strip()[:300])
    try:
        return int(proc.stdout.strip().splitlines()[-1])
    except Exception:
        raise RuntimeError("pg_database_size returned invalid output")


def capacity_check(backup_dir, state_dir, db_size, reserve, warn_free):
    if not backup_dir.is_dir():
        raise RuntimeError("backup directory does not exist: %s" % backup_dir)
    # A custom-format dump is normally smaller than the database; 1.5x plus
    # 512 MiB covers the dump plus TOC work and is a deliberately low-cost
    # model for a nightly job.  The 10 GiB reserve is not part of the peak.
    peak = int(db_size * 1.5) + 512 * 1024 ** 2
    state_peak = 64 * 1024 ** 2
    info = df(backup_dir)
    state_df = df(state_dir)
    backup_info = info
    mounts = {
        info["device"]: {"info": info, "need": peak, "state": False},
    }
    if state_df["device"] == info["device"]:
        mounts[info["device"]]["need"] += state_peak
        mounts[info["device"]]["state"] = True
    else:
        mounts[state_df["device"]] = {"info": state_df, "need": state_peak, "state": True}
    warnings = []
    for mount in mounts.values():
        info = mount["info"]
        need = mount["need"]
        required = need + reserve
        used = info["total"] - info["free"]
        projected = ((used + need) * 100.0 / info["total"]) if info["total"] else 100.0
        inode_used = info["files"] - info["free_files"]
        projected_inode = ((inode_used + 1000) * 100.0 / info["files"]) if info["files"] else 100.0
        if info["used_pct"] >= MAX_USE_PCT or projected >= MAX_USE_PCT:
            raise RuntimeError(
                "backup filesystem %s used %.2f%% projected %.2f%% (limit %s%%)" % (
                    info["path"], info["used_pct"], projected, MAX_USE_PCT))
        if info["inode_used_pct"] >= MAX_INODE_PCT or projected_inode >= MAX_INODE_PCT:
            raise RuntimeError(
                "backup filesystem %s inode use %.2f%% projected %.2f%% (limit %s%%)" % (
                    info["path"], info["inode_used_pct"], projected_inode, MAX_INODE_PCT))
        if info["free"] < required:
            raise RuntimeError(
                "backup filesystem %s has %d bytes free; need %d (peak %d + reserve %d)" % (
                    info["path"], info["free"], required, need, reserve))
        if info["used_pct"] >= WARN_USE_PCT or info["free"] < warn_free:
            warnings.append("capacity warning: %s use=%.2f%% free=%d" % (
                info["path"], info["used_pct"], info["free"]))
    return {"db_bytes": db_size, "peak_bytes": peak, "state_peak_bytes": state_peak,
            "required_bytes": peak + state_peak + reserve, "reserve_bytes": reserve,
            "df": backup_info, "state_df": state_df, "warnings": warnings}


def read_pointer(path):
    try:
        return path.read_text().strip()
    except Exception:
        return ""


def sidecar_path(dump):
    return dump.with_name(dump.name + ".meta.json")


def owned_dump(dump):
    meta = read_json(sidecar_path(dump), None)
    if not isinstance(meta, dict) or meta.get("schema") != SCHEMA:
        return False, "missing-or-invalid-sidecar"
    try:
        if int(meta.get("size", -1)) != dump.stat().st_size:
            return False, "sidecar-size-mismatch"
        if meta.get("sha256") != sha256_file(dump):
            return False, "sidecar-sha256-mismatch"
    except Exception as exc:
        return False, "sidecar-check-failed: %s" % exc
    return True, "owned"


def rotate(backup_dir, pointer_file, retain_days, max_generations):
    pointer = read_pointer(pointer_file)
    try:
        pointer_target = Path(pointer).resolve() if pointer else None
    except Exception:
        pointer_target = None
    rows = []
    for path in backup_dir.iterdir():
        if path.is_symlink() or not path.is_file() or not DUMP_RE.match(path.name):
            continue
        owned, reason = owned_dump(path)
        rows.append({"path": path, "name": path.name, "mtime": path.stat().st_mtime,
                     "size": path.stat().st_size, "owned": owned, "reason": reason})
    rows.sort(key=lambda row: (row["mtime"], row["name"]), reverse=True)
    keep = set()
    protected = set()
    if rows:
        keep.add(rows[0]["path"])
        protected.add(rows[0]["path"])
    if pointer_target and pointer_target in {row["path"] for row in rows}:
        keep.add(pointer_target)
        protected.add(pointer_target)
    cutoff = time.time() - retain_days * 86400
    for row in rows:
        if row["mtime"] >= cutoff:
            keep.add(row["path"])
    owned_rows = [row for row in rows if row["owned"]]
    remaining_owned = len(owned_rows)
    deleted = []
    # A hard generation cap for dumps whose sidecar proves project ownership.
    # Legacy dumps without a sidecar are reported and left alone: an unproven
    # name is not ownership.  The newest dump and the live pointer are never
    # removed, even if that leaves the cap one over during an active run.
    for row in sorted(owned_rows, key=lambda r: (r["mtime"], r["name"])):
        if remaining_owned <= max_generations:
            break
        if row["path"] in protected:
            continue
        try:
            size = row["size"]
            row["path"].unlink()
            sidecar_removed = False
            try:
                sidecar_path(row["path"]).unlink(missing_ok=True)
                sidecar_removed = True
            except Exception as sidecar_exc:
                deleted.append({"name": sidecar_path(row["path"]).name,
                                "error": str(sidecar_exc)})
            deleted.append({"name": row["name"], "bytes": size,
                            "sidecar_removed": sidecar_removed})
            remaining_owned -= 1
        except Exception as exc:
            deleted.append({"name": row["name"], "error": str(exc)})
    legacy = [row["name"] for row in rows if not row["owned"] and row["reason"] == "missing-or-invalid-sidecar"]
    unknown = [{"name": row["name"], "reason": row["reason"]} for row in rows
               if not row["owned"] and row["reason"] != "missing-or-invalid-sidecar"]
    return {
        "total": len(rows),
        "kept": sorted(str(row["path"]) for row in rows if row["path"].exists()),
        "owned": len(owned_rows),
        "legacy_without_sidecar": legacy,
        "unknown": unknown,
        "deleted": deleted,
        "pointer_before": pointer,
        "pointer_after": read_pointer(pointer_file),
        "max_generations": max_generations,
        "retain_days": retain_days,
    }


def run_docker(cmd, timeout=600, stdout=None, stdin=None):
    return subprocess.run(cmd, text=False, stdout=stdout, stdin=stdin,
                          stderr=subprocess.PIPE, timeout=timeout)


def resolve_runtime_commit(web_container):
    """Resolve RUNTIME_COMMIT: env first, then the running web container.

    The systemd unit does not set RUNTIME_COMMIT, so a nightly run that only
    read the environment used to record an empty string.  Fall back to the
    same source backup-all.sh uses (docker exec <web> printenv RUNTIME_COMMIT)
    and record the literal "UNKNOWN" when neither source yields a value.
    Returns (value, source) where source is env|container|unavailable|empty.
    """
    value = (os.environ.get("RUNTIME_COMMIT") or "").strip()
    if value:
        return value, "env"
    try:
        proc = run_docker(["docker", "exec", web_container, "printenv", "RUNTIME_COMMIT"],
                          timeout=30, stdout=subprocess.PIPE)
    except Exception:
        return "UNKNOWN", "unavailable"
    if proc.returncode != 0:
        return "UNKNOWN", "unavailable"
    value = (proc.stdout or b"").decode("utf-8", "replace").strip()
    if not value:
        return "UNKNOWN", "empty"
    return value, "container"


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--backup-dir", default=os.environ.get("BACKUP_DIR", "/srv/backups"))
    parser.add_argument("--state-dir", default=os.environ.get("STATE_DIR", "/srv/newsblur"))
    parser.add_argument("--retain-days", type=int, default=int(os.environ.get("RETAIN_DAYS", "7")))
    parser.add_argument("--max-generations", type=int, default=int(os.environ.get("MAX_GENERATIONS", "7")))
    parser.add_argument("--container", default=os.environ.get("CONTAINER", "newsblur_db_postgres"))
    parser.add_argument("--web-container", default=os.environ.get("WEB_CONTAINER", "newsblur_web"))
    parser.add_argument("--db-user", default=os.environ.get("DB_USER", "newsblur"))
    parser.add_argument("--db-name", default=os.environ.get("DB_NAME", "newsblur"))
    parser.add_argument("--reserve-bytes", type=int, default=int(os.environ.get("CAPACITY_RESERVE_BYTES", str(DEFAULT_RESERVE))))
    parser.add_argument("--warn-free-bytes", type=int, default=int(os.environ.get("WARN_FREE_BYTES", str(DEFAULT_WARN_FREE))))
    args = parser.parse_args(argv)

    backup_dir = Path(args.backup_dir).resolve()
    state_dir = Path(args.state_dir).resolve()
    result_path = state_dir / RESULT_FILE
    runtime_commit, runtime_commit_source = resolve_runtime_commit(args.web_container)
    result = {
        "schema": SCHEMA,
        "status": "failed",
        "reason": "",
        "started_at": utcnow(),
        "ended_at": None,
        "script_sha256": script_sha(),
        "invocation_id": os.environ.get("INVOCATION_ID", ""),
        "runtime_commit": runtime_commit,
        "runtime_commit_source": runtime_commit_source,
        "backup_dir": str(backup_dir),
        "state_dir": str(state_dir),
    }
    lock = None
    partial = None
    started_epoch = time.time()
    try:
        if not backup_dir.is_dir():
            raise RuntimeError("backup directory does not exist: %s" % backup_dir)
        if not state_dir.is_dir():
            raise RuntimeError("state directory does not exist: %s" % state_dir)
        lock = open(state_dir / ".storage.lock", "a+")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            result["status"] = "skipped"
            result["reason"] = "storage lock is held by another backup/maintenance process"
            result["ended_at"] = utcnow()
            write_json_atomic(result_path, result)
            print(json.dumps(result, sort_keys=True), file=sys.stderr)
            return 75
        lock_state = deploy_lock_state(state_dir)
        result["deploy_lock"] = lock_state
        if lock_state["present"]:
            result["status"] = "skipped"
            result["reason"] = "deploy activity: %s" % lock_state["reason"]
            result["ended_at"] = utcnow()
            write_json_atomic(result_path, result)
            print(json.dumps(result, sort_keys=True), file=sys.stderr)
            return 75
        if args.retain_days < 1 or args.max_generations < 1:
            raise RuntimeError("retention values must be positive")

        db_size = query_db_size(args.container, args.db_user, args.db_name)
        result["capacity"] = capacity_check(backup_dir, state_dir, db_size,
                                            args.reserve_bytes, args.warn_free_bytes)
        result["df_before"] = df(backup_dir)
        result["pointer_before"] = read_pointer(state_dir / ".last-backup")

        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        target = backup_dir / ("newsblur-%s.dump" % stamp)
        partial = backup_dir / ("newsblur-%s.dump.partial.%d" % (stamp, os.getpid()))
        if target.exists() or partial.exists():
            raise RuntimeError("target or partial already exists: %s" % target)
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        fd = os.open(partial, flags, 0o600)
        try:
            with os.fdopen(fd, "wb") as out:
                proc = subprocess.run(
                    ["docker", "exec", args.container, "pg_dump", "-U", args.db_user, "-Fc", args.db_name],
                    stdout=out, stderr=subprocess.PIPE, timeout=1800)
                out.flush()
                os.fsync(out.fileno())
            if proc.returncode != 0:
                raise RuntimeError("pg_dump failed: %s" % (proc.stderr or b"").decode(errors="replace").strip()[:300])
        except Exception:
            try:
                partial.unlink()
            except Exception:
                pass
            raise
        if partial.stat().st_size <= 0:
            raise RuntimeError("pg_dump produced an empty file")
        with open(partial, "rb") as toc_in:
            toc = subprocess.run(
                ["docker", "exec", "-i", args.container, "pg_restore", "--list"],
                stdin=toc_in, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=600)
        toc_text = toc.stdout.decode(errors="replace")
        toc_entries = sum(1 for line in toc_text.splitlines() if line and not line.startswith(";"))
        table_count = sum(1 for line in toc_text.splitlines()
                          if re.match(r"^\d+;\s+\d+\s+\d+\s+TABLE\s+(?!DATA\s)", line))
        result["pg_restore"] = {"exit": toc.returncode, "toc_entries": toc_entries,
                                "table_count": table_count}
        if toc.returncode != 0:
            raise RuntimeError("pg_restore --list failed: %s" % (toc.stderr or b"").decode(errors="replace").strip()[:300])
        if toc_entries <= 0 or table_count <= 0:
            raise RuntimeError("pg_restore TOC has no tables: entries=%d tables=%d" % (toc_entries, table_count))
        size = partial.stat().st_size
        digest = sha256_file(partial)
        # Hard-link is atomic no-clobber and keeps the exact inode we fsynced.
        try:
            os.link(partial, target)
        except FileExistsError:
            raise RuntimeError("target appeared before commit: %s" % target)
        os.unlink(partial)
        fsync_dir(backup_dir)
        if target.stat().st_size != size or sha256_file(target) != digest:
            raise RuntimeError("target identity changed during commit")
        result["dump"] = {"path": str(target), "size": size, "sha256": digest}

        meta = {
            "schema": SCHEMA,
            "created_at": utcnow(),
            "dump": target.name,
            "size": size,
            "sha256": digest,
            "script_sha256": result["script_sha256"],
            "invocation_id": result["invocation_id"],
            "runtime_commit": result["runtime_commit"],
            "runtime_commit_source": result["runtime_commit_source"],
            "pg_restore": result["pg_restore"],
            "toc_table_count": table_count,
        }
        write_json_atomic(sidecar_path(target), meta)
        pointer = state_dir / ".last-backup"
        tmp = state_dir / (".last-backup.tmp.%d" % os.getpid())
        with open(tmp, "w") as handle:
            handle.write(str(target) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, pointer)
        fsync_dir(state_dir)
        result["pointer_after"] = read_pointer(pointer)
        if result["pointer_after"] != str(target):
            raise RuntimeError("pointer did not update to the new dump")
        result["retention"] = rotate(backup_dir, pointer, args.retain_days, args.max_generations)
        result["df_after"] = df(backup_dir)
        result["status"] = "success"
        result["reason"] = "ok"
        result["ended_at"] = utcnow()
        result["duration_seconds"] = round(time.time() - started_epoch, 3)
        write_json_atomic(result_path, result)
        print(json.dumps(result, sort_keys=True))
        return 0
    except Exception as exc:
        result["status"] = "failed"
        result["reason"] = str(exc)
        result["ended_at"] = utcnow()
        result["duration_seconds"] = round(time.time() - started_epoch, 3)
        if partial is not None:
            try:
                if partial.exists():
                    partial.unlink()
            except Exception:
                pass
        try:
            write_json_atomic(result_path, result)
        except Exception:
            pass
        print(json.dumps(result, sort_keys=True), file=sys.stderr)
        return 1
    finally:
        if lock is not None:
            try:
                fcntl.flock(lock, fcntl.LOCK_UN)
                lock.close()
            except Exception:
                pass


if __name__ == "__main__":
    sys.exit(main())
