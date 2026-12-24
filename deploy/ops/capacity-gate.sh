#!/usr/bin/env bash
# Refuse a deploy when the staged backup/restore peak would eat the safety
# reserve on any filesystem it touches.
#
#   deploy/ops/capacity-gate.sh [backup-dir]
#
# The gate is deliberately conservative and mount-aware: it estimates the
# staged full backup, isolated PG/Redis/media restore, candidate image and
# temporary staging, then aggregates them per device/mount.  Same-disk paths
# are added once; different mounts are gated separately.  It never deletes
# anything to make room.
set -euo pipefail

BACKUP_DIR="${1:-/srv/backups}"
CAP_HELPER_DIR="$(cd "$(dirname "$0")" && pwd)"
export CAP_BACKUP_DIR="$BACKUP_DIR"
export CAP_HELPER_DIR
exec python3 - <<'PY'
import json
import os
import subprocess
import sys
from pathlib import Path

MAX_BYTES = 8_000_000_000_000_000_000


def fail(message):
    print(f"[capacity] FAIL: {message}", file=sys.stderr)
    raise SystemExit(1)


def env_int(name, default):
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    if not raw.isdigit():
        fail(f"{name} is not a non-negative integer: {raw!r}")
    value = int(raw)
    if value > MAX_BYTES:
        fail(f"{name} exceeds the safe arithmetic limit: {raw}")
    return value


def existing_path(path):
    current = Path(path)
    if not current.is_absolute():
        fail(f"path must be absolute: {path}")
    while not current.exists():
        if current == current.parent:
            fail(f"no existing ancestor for {path}")
        current = current.parent
    return current


def df_row(path, fields):
    result = subprocess.run(
        ["df", f"--output={fields}", str(path)],
        text=True, capture_output=True,
    )
    if result.returncode != 0:
        fail(f"df failed for {path}: {result.stderr.strip()}")
    lines = [line for line in result.stdout.splitlines() if line.strip()]
    if len(lines) < 2:
        fail(f"df returned no data for {path}")
    return lines[-1].split(None, len(fields.split(",")) - 1)


def mount_info(path, label):
    existing = existing_path(path)
    size, used, avail, pcent, target = df_row(
        existing, "size,used,avail,pcent,target"
    )
    itotal, iused, iavail, ipcent = df_row(
        existing, "itotal,iused,iavail,ipcent"
    )
    try:
        size_kb = int(size)
        used_kb = int(used)
        avail_kb = int(avail)
        itotal_n = int(itotal)
        iused_n = int(iused)
        iavail_n = int(iavail)
    except ValueError:
        fail(f"df returned non-numeric values for {label} ({path})")
    if size_kb <= 0 or itotal_n <= 0:
        fail(f"df returned an empty filesystem for {label} ({path})")
    device = existing.stat().st_dev
    return {
        "device": device,
        "mount": target,
        "path": str(existing),
        "size": size_kb * 1024,
        "used": used_kb * 1024,
        "avail": avail_kb * 1024,
        "itotal": itotal_n,
        "iused": iused_n,
        "iavail": iavail_n,
        "current_use_pct": int(pcent.rstrip("%")),
        "current_inode_pct": int(ipcent.rstrip("%")),
    }


def numeric_size(path):
    try:
        return Path(path).stat().st_size
    except OSError:
        return 0


def verified_latest(backup_dir, helper_dir):
    candidates = []
    for entry in Path(backup_dir).glob("full-*"):
        if entry.is_symlink() or not entry.is_dir():
            continue
        marker = entry / ".verified"
        if not marker.is_file():
            continue
        candidates.append(entry)
    candidates.sort(key=lambda item: item.stat().st_mtime, reverse=True)
    for entry in candidates:
        check = subprocess.run(
            ["python3", str(Path(helper_dir) / "backup_verified.py"),
             "check", str(entry), str(entry / ".verified")],
            text=True, capture_output=True,
        )
        if check.returncode == 0:
            return entry
    return None


def latest_component(latest, name):
    if latest is None:
        return 0
    return numeric_size(latest / name)


def psql_database_bytes():
    result = subprocess.run(
        ["docker", "exec", "newsblur_db_postgres", "psql",
         "-U", "newsblur", "-d", "newsblur", "-Atc",
         "SELECT COALESCE(SUM(pg_database_size(datname)),0) "
         "FROM pg_database WHERE datallowconn"],
        text=True, capture_output=True,
    )
    if result.returncode != 0:
        return None
    try:
        value = int(result.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return None
    return value if value > 0 else None


backup_dir = os.environ["CAP_BACKUP_DIR"]
helper_dir = os.environ["CAP_HELPER_DIR"]
state_dir = os.environ.get("STATE_DIR", "/srv/newsblur")
tmp_dir = os.environ.get("TMP_DIR", "/tmp")
pg_data_dir = os.environ.get("PG_DATA_DIR", str(Path(state_dir) / "docker/volumes/postgres"))
backup_mode = os.environ.get("BACKUP_MODE", "full")
if backup_mode not in ("full", "db"):
    fail(f"BACKUP_MODE must be full or db: {backup_mode!r}")

for label, path in (
    ("backup", backup_dir),
    ("state", state_dir),
    ("tmp", tmp_dir),
    ("postgres data", pg_data_dir),
):
    if not Path(path).is_dir():
        fail(f"{label} directory does not exist: {path}")

docker_root = os.environ.get("DOCKER_ROOT", "")
if not docker_root:
    try:
        docker_root = subprocess.check_output(
            ["docker", "info", "--format", "{{.DockerRootDir}}"],
            text=True, stderr=subprocess.DEVNULL,
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        fail("docker info failed; refusing to guess the Docker root")
if not docker_root or not Path(docker_root).is_dir():
    fail(f"Docker root does not exist: {docker_root!r}")

min_free = env_int("MIN_FREE_BYTES", 10 * 1024 ** 3)
max_use = env_int("MAX_USE_PCT", 85)
max_inode = env_int("MAX_INODE_PCT", 90)
warn_free = env_int("WARN_FREE_BYTES", 15 * 1024 ** 3)
warn_use = env_int("WARN_USE_PCT", 75)
extra_peak = env_int("EXTRA_PEAK_BYTES", 2 * 1024 ** 3)
candidate_image = env_int("CANDIDATE_IMAGE_BYTES", 0)
candidate_archive = env_int("CANDIDATE_ARCHIVE_BYTES", 0)
default_full = env_int("DEFAULT_FULL_ESTIMATE_BYTES", 2 * 1024 ** 3)
require_candidate = os.environ.get("REQUIRE_CANDIDATE", "0") == "1"
inode_extra = env_int("INODE_PEAK_EXTRA", 10000)

if require_candidate and candidate_image <= 0:
    fail("candidate image size is unknown (REQUIRE_CANDIDATE=1)")
if max_use <= 0 or max_use > 100:
    fail(f"MAX_USE_PCT out of range: {max_use}")
if max_inode <= 0 or max_inode > 100:
    fail(f"MAX_INODE_PCT out of range: {max_inode}")

latest = verified_latest(backup_dir, helper_dir)
estimate = env_int("FULL_ESTIMATE_BYTES", 0)
if estimate == 0:
    if latest is not None:
        try:
            estimate = int(subprocess.check_output(
                ["du", "-sb", str(latest)], text=True
            ).split()[0])
        except (OSError, ValueError, subprocess.CalledProcessError):
            fail(f"cannot estimate the newest verified full backup: {latest}")
    elif backup_mode == "full":
        estimate = default_full
if backup_mode == "full" and estimate <= 0:
    fail("full backup estimate is unknown or zero")

pg_dump = env_int("PG_DUMP_BYTES", 0)
redis_rdb = env_int("REDIS_RDB_BYTES", 0)
media_tar = env_int("MEDIA_TAR_BYTES", 0)
if pg_dump == 0:
    pg_dump = latest_component(latest, "postgres.dump") or max(1, estimate // 2)
if redis_rdb == 0:
    redis_rdb = latest_component(latest, "redis.rdb") or max(1, estimate // 20)
if media_tar == 0:
    media_tar = latest_component(latest, "media.tar.gz") or max(1, estimate // 2)

pg_restore = env_int("PG_RESTORE_BYTES", 0)
if pg_restore == 0:
    actual_db = psql_database_bytes()
    if actual_db:
        pg_restore = actual_db
    else:
        pg_restore = pg_dump * 3
        print(
            "[capacity] WARN: could not read pg_database_size; "
            f"using 3x postgres.dump ({pg_restore} bytes)",
            file=sys.stderr,
        )

media_restore = env_int("MEDIA_RESTORE_BYTES", 0)
if media_restore == 0:
    manifest = None
    if latest is not None:
        try:
            manifest = json.loads((latest / "manifest.json").read_text())
        except (OSError, ValueError):
            manifest = None
    media_bytes = (manifest or {}).get("media", {}).get("bytes")
    if isinstance(media_bytes, int) and media_bytes > 0:
        media_restore = media_bytes
    else:
        media_restore = media_tar * 2

redis_scratch = env_int("REDIS_SCRATCH_BYTES", 0) or redis_rdb

mounts = {}
needs = {}
labels = {}


def add(label, path, amount):
    if amount < 0:
        fail(f"negative {label} budget: {amount}")
    info = mount_info(path, label)
    key = info["device"]
    if key not in mounts:
        mounts[key] = info
        needs[key] = 0
        labels[key] = []
    else:
        # Keep the first df view for a device; same-device paths share it.
        pass
    needs[key] += amount
    labels[key].append((label, amount, str(path)))


if backup_mode == "db":
    add("backup", backup_dir, pg_dump)
    add("docker", docker_root, candidate_image)
else:
    add("backup", backup_dir, estimate + extra_peak)
    add("postgres data", pg_data_dir, pg_restore)
    add("docker", docker_root, candidate_image + redis_scratch)
    add("tmp", tmp_dir, media_restore)

# A candidate archive is also downloaded before load when the caller supplies
# its size; it may share a mount with /tmp or the Docker root.
if candidate_archive:
    add("tmp", tmp_dir, candidate_archive)

failed = False
for key, info in mounts.items():
    need = needs[key]
    required = need + min_free
    projected_used = info["used"] + need
    projected_use_pct = (projected_used * 100.0) / info["size"] if info["size"] else 100.0
    projected_inode = info["iused"] + inode_extra
    projected_inode_pct = (projected_inode * 100.0) / info["itotal"] if info["itotal"] else 100.0
    label_text = ", ".join(f"{label}={amount}" for label, amount, _ in labels[key])
    if info["current_use_pct"] >= warn_use or info["avail"] < warn_free:
        print(
            f"[capacity] WARN: {info['mount']} use={info['current_use_pct']}% "
            f"free={info['avail']} (warn thresholds {warn_use}%/{warn_free})",
            file=sys.stderr,
        )
    if info["avail"] < required:
        print(
            f"[capacity] FAIL: backup mount={info['mount']} has "
            f"{info['avail']} bytes free; need {required} "
            f"(need={need} + reserve={min_free}; {label_text})",
            file=sys.stderr,
        )
        failed = True
        continue
    if projected_use_pct >= max_use:
        print(
            f"[capacity] FAIL: backup mount={info['mount']} used "
            f"{projected_use_pct:.2f}% after staging (limit {max_use}%; {label_text})",
            file=sys.stderr,
        )
        failed = True
        continue
    if projected_inode_pct >= max_inode:
        print(
            f"[capacity] FAIL: backup mount={info['mount']} inode used "
            f"{projected_inode_pct:.2f}% after staging (limit {max_inode}%)",
            file=sys.stderr,
        )
        failed = True
        continue
    print(
        f"[capacity] {info['mount']} use={info['current_use_pct']}% "
        f"projected_use={projected_use_pct:.2f}% inode={info['current_inode_pct']}% "
        f"free={info['avail']} required={required} need={need} OK "
        f"({label_text})"
    )

if failed:
    raise SystemExit(1)
print(
    f"[capacity] PASS: estimate={estimate} extra={extra_peak} "
    f"candidate={candidate_image} archive={candidate_archive} "
    f"pg_restore={pg_restore} media_restore={media_restore} "
    f"redis_scratch={redis_scratch} reserve={min_free} mounts={len(mounts)}"
)
PY
