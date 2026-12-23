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
# R52: account for the staged full backup, isolated PG/Redis/media restore,
# and the candidate OCI image.  A bare 512 MiB allowance was not a peak budget.
EXTRA_PEAK_BYTES="${EXTRA_PEAK_BYTES:-2147483648}" # 2 GiB scratch/restore headroom
CANDIDATE_IMAGE_BYTES="${CANDIDATE_IMAGE_BYTES:-0}"
DEFAULT_FULL_ESTIMATE_BYTES="${DEFAULT_FULL_ESTIMATE_BYTES:-2147483648}"
WARN_FREE_BYTES="${WARN_FREE_BYTES:-16106127360}"  # 15 GiB
WARN_USE_PCT="${WARN_USE_PCT:-75}"

if [ ! -d "$BACKUP_DIR" ]; then
    echo "[capacity] FAIL: backup directory does not exist: $BACKUP_DIR" >&2
    exit 1
fi

# Prefer the newest snapshot whose hash-bound marker still validates.  A
# partial, failed, or tampered directory is not evidence for a smaller peak.
HELPER_DIR="$(cd "$(dirname "$0")" && pwd)"
latest=""
while IFS= read -r candidate; do
    [ -d "$candidate" ] || continue
    if [ -f "$candidate/.verified" ] && python3 "$HELPER_DIR/backup_verified.py" check "$candidate" "$candidate/.verified" >/dev/null 2>&1; then
        latest="$candidate"
        break
    fi
done < <(ls -1dt "$BACKUP_DIR"/full-* 2>/dev/null | grep -v '[.]partial[.]' || true)
estimate=0
if [ -n "$latest" ]; then
    estimate="$(du -sb "$latest" | awk '{print $1}')"
fi
if [ "$estimate" -le 0 ]; then
    # Unknown is not zero: without a verified/complete snapshot use a
    # conservative floor so a fresh host cannot pass by having no history.
    estimate="$DEFAULT_FULL_ESTIMATE_BYTES"
    echo "[capacity] no complete full backup found; using conservative estimate ${estimate}" >&2
fi
# A full backup stages a second copy, then restore verification needs PG,
# Redis and media scratch space.  Three times the snapshot is the conservative
# same-device peak; candidate image bytes cover docker load.
required=$(( estimate * 3 + EXTRA_PEAK_BYTES + CANDIDATE_IMAGE_BYTES + MIN_FREE_BYTES ))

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
    if [ "$use_pct" -ge "$WARN_USE_PCT" ] || [ "$avail_bytes" -lt "$WARN_FREE_BYTES" ]; then
        echo "[capacity] WARN: $label use=${use_pct}% free=${avail_bytes} (warn thresholds ${WARN_USE_PCT}%/${WARN_FREE_BYTES})" >&2
    fi
    if [ "$use_pct" -ge "$MAX_USE_PCT" ]; then
        echo "[capacity] FAIL: $label is ${use_pct}% used (limit ${MAX_USE_PCT}%)" >&2
        return 1
    fi
    if [ "$inode_pct" -ge "$MAX_INODE_PCT" ]; then
        echo "[capacity] FAIL: $label inode use ${inode_pct}% (limit ${MAX_INODE_PCT}%)" >&2
        return 1
    fi
    if [ "$avail_bytes" -lt "$required" ]; then
        echo "[capacity] FAIL: $label has ${avail_bytes} bytes free; need ${required} (estimate*3 ${estimate} + extra ${EXTRA_PEAK_BYTES} + image ${CANDIDATE_IMAGE_BYTES} + reserve ${MIN_FREE_BYTES})" >&2
        return 1
    fi
    echo "[capacity] $label use=${use_pct}% inode=${inode_pct}% free=${avail_bytes} required=${required} OK"
}

check_path backup "$BACKUP_DIR"
check_path docker "$docker_root"
echo "[capacity] PASS: estimate=${estimate} extra=${EXTRA_PEAK_BYTES} image=${CANDIDATE_IMAGE_BYTES} reserve=${MIN_FREE_BYTES} required=${required}"
