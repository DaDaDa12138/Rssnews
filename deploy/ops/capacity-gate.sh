#!/usr/bin/env bash
# Refuse a deploy when its backup/restore peak would eat the safety reserve.
#
#   deploy/ops/capacity-gate.sh [backup-dir]
#
# The gate is deliberately conservative: it estimates a full backup from the
# newest existing one and requires the reserve on both the backup filesystem
# and Docker's root filesystem.  It never deletes anything to make room.
set -euo pipefail

BACKUP_DIR="${1:-/srv/backups}"
MIN_FREE_BYTES="${MIN_FREE_BYTES:-10737418240}"   # 10 GiB safety reserve
MAX_USE_PCT="${MAX_USE_PCT:-85}"
MAX_INODE_PCT="${MAX_INODE_PCT:-90}"
EXTRA_PEAK_BYTES="${EXTRA_PEAK_BYTES:-536870912}" # 512 MiB restore/scratch headroom

if [ ! -d "$BACKUP_DIR" ]; then
    echo "[capacity] FAIL: backup directory does not exist: $BACKUP_DIR" >&2
    exit 1
fi

latest="$(ls -1dt "$BACKUP_DIR"/full-* 2>/dev/null | grep -v '[.]partial[.]' | head -1 || true)"
estimate=0
if [ -n "$latest" ] && [ -d "$latest" ]; then
    estimate="$(du -sb "$latest" | awk '{print $1}')"
fi
required=$(( estimate + EXTRA_PEAK_BYTES + MIN_FREE_BYTES ))

if [ -n "${DOCKER_ROOT:-}" ]; then
    docker_root="$DOCKER_ROOT"
elif command -v docker >/dev/null 2>&1; then
    docker_root="$(docker info --format '{{.DockerRootDir}}' 2>/dev/null || true)"
    [ -n "$docker_root" ] || docker_root="/var/lib/docker"
else
    docker_root="/var/lib/docker"
fi

check_path() {
    local label="$1" path="$2"
    [ -e "$path" ] || { echo "[capacity] FAIL: $label path missing: $path" >&2; return 1; }
    local avail_kb use_pct inode_pct
    avail_kb="$(df -Pk "$path" | awk 'NR==2 {print $4}')"
    use_pct="$(df -Pk "$path" | awk 'NR==2 {gsub(/%/,"",$5); print $5}')"
    inode_pct="$(df -Pi "$path" | awk 'NR==2 {gsub(/%/,"",$5); print $5}')"
    local avail_bytes=$(( avail_kb * 1024 ))
    if [ "$use_pct" -ge "$MAX_USE_PCT" ]; then
        echo "[capacity] FAIL: $label is ${use_pct}% used (limit ${MAX_USE_PCT}%)" >&2
        return 1
    fi
    if [ "$inode_pct" -ge "$MAX_INODE_PCT" ]; then
        echo "[capacity] FAIL: $label inode use ${inode_pct}% (limit ${MAX_INODE_PCT}%)" >&2
        return 1
    fi
    if [ "$avail_bytes" -lt "$required" ]; then
        echo "[capacity] FAIL: $label has ${avail_bytes} bytes free; need ${required} (estimate ${estimate} + extra ${EXTRA_PEAK_BYTES} + reserve ${MIN_FREE_BYTES})" >&2
        return 1
    fi
    echo "[capacity] $label use=${use_pct}% inode=${inode_pct}% free=${avail_bytes} required=${required} OK"
}

check_path backup "$BACKUP_DIR"
check_path docker "$docker_root"
echo "[capacity] PASS: estimate=${estimate} extra=${EXTRA_PEAK_BYTES} reserve=${MIN_FREE_BYTES}"
