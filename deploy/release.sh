#!/usr/bin/env bash
# Build, ship and run the newsblur image on the host behind the "rssnews" ssh alias.
#
#   ./deploy/release.sh build            # base + app image, tag <sha>-<timestamp>
#   ./deploy/release.sh push  <tag>      # docker save | gzip | ssh docker load
#   ./deploy/release.sh deploy <tag>     # backup, audit, migrate, up -d, health gate
#   ./deploy/release.sh release          # build + push + deploy, one shot
#   ./deploy/release.sh rollback [tag]   # back to last_known_good (or explicit <tag>)
#   ./deploy/release.sh accept <tag> <evidence>   # promote the accepted runtime to last_known_good
#   ./deploy/release.sh reject <tag> <reason>     # record a known-bad image
#   ./deploy/release.sh status           # what runs there right now
#   ./deploy/release.sh pointer-check    # read-only: validate current/previous/last-known-good pointers
#
# The remote keeps exactly one compose file, /srv/newsblur/docker-compose.yml, and this
# script overwrites it from deploy/docker-compose.prod.yml on every deploy, so the file
# on the server is never a hand-edited variant of what is in the repo.
#
# Deploy state lives in /srv/newsblur/.deploy-state and distinguishes:
#   current_tag    what .env points at right now
#   previous_tag   what ran before the last successful deploy (summary only)
#   candidate_tag  what this run is trying to install
#   phase          preflight|backup|migrating|swapping|health_checking|succeeded|
#                  rolled_back|backup_failed|migration_failed|start_failed|failed
#
# Authoritative deployment lineage lives in .deploy-lineage.json:
#   current_runtime, immediate_previous, last_known_good, candidate, rejected[].
#   A deploy that passes health is NOT automatically accepted. Only
#   `accept <tag> <evidence>` promotes last_known_good, atomically, and updates the
#   compatibility files .last-good-tag/.previous-good-tag. Those two files are
#   legacy hints only, never acceptance evidence; .deploy-lineage.json is the
#   authority. accept validates the rollback image before writing
#   .previous-good-tag and skips the pointer (with a lineage event) when the
#   target image is missing, retired or rejected, so the pointer cannot dangle.
#   Rollback defaults to last_known_good; an explicit tag must pass the same
#   schema gate. `pointer-check` is read-only and reports dangling pointers with
#   the safe repair path.
#
# Safety rules this script enforces:
#   * one deploy at a time (.deploy.lock, stale after 30 min)
#   * the database dump is verified with pg_restore --list before anything changes
#   * a backup failure aborts before .env or the compose file is touched
#   * an unacknowledged irreversible migration aborts before migrate runs
#   * migration/start/health failures restore the previous image and compose file
#   * rollback never restores or downgrades the database; when the schema is ahead
#     of the target image it refuses unless ALLOW_FORWARD_SCHEMA_ROLLBACK=1
#
# Environment overrides: SSH_CONFIG, REMOTE, REMOTE_DIR, BACKUP_DIR, IMAGE_REPO,
# ALLOW_IRREVERSIBLE_MIGRATIONS=1, ALLOW_FORWARD_SCHEMA_ROLLBACK=1,
# ALLOW_UNKNOWN_SCHEMA_ROLLBACK=1, R12_BACKUP_MODE=full|db (default full).

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SSH_CONFIG="${SSH_CONFIG:-$REPO_ROOT/../.ssh_config}"
REMOTE="${REMOTE:-rssnews}"
REMOTE_DIR="${REMOTE_DIR:-/srv/newsblur}"
COMPOSE_FILE="docker-compose.yml"
BACKUP_DIR="${BACKUP_DIR:-/srv/backups}"
IMAGE_REPO="${IMAGE_REPO:-rssnews/web}"

log() { printf '\033[1;34m[release]\033[0m %s\n' "$*"; }
die() { printf '\033[1;31m[release] %s\033[0m\n' "$*" >&2; exit 1; }

HEAVY_LOCK_HELD=0
take_heavy_lock() {
    [ "$HEAVY_LOCK_HELD" = "1" ] && return 0
    exec 9>"${RSSNEWS_HEAVY_LOCK:-/tmp/rssnews-heavy.lock}"
    flock -n 9 || die "another build/deploy/drill is running (heavy lock)"
    HEAVY_LOCK_HELD=1
}

rssh() { ssh -F "$SSH_CONFIG" "$REMOTE" "$@"; }
rscp() { scp -F "$SSH_CONFIG" "$@"; }

new_tag() {
    printf '%s-%s' "$(git -C "$REPO_ROOT" rev-parse --short HEAD)" "$(date +%Y%m%d-%H%M)"
}

cmd_build() {
    take_heavy_lock
    "$REPO_ROOT/deploy/ops/resource-gate.sh" build
    local tag="${1:-$(new_tag)}"
    log "building newsblur/newsblur_python3:r44 (dependency image)"
    docker build -f "$REPO_ROOT/docker/newsblur_base_image.Dockerfile" -t newsblur/newsblur_python3:r44 "$REPO_ROOT"
    log "building $IMAGE_REPO:$tag (code, front-end bundle, static)"
    DOCKER_BUILDKIT=1 docker build -f "$REPO_ROOT/docker/app.Dockerfile" \
        --build-arg BASE_IMAGE=newsblur/newsblur_python3:r44 \
        --build-arg APP_VERSION="${APP_VERSION:-0.58.0-rc.1}" \
        --build-arg RUNTIME_COMMIT="$(git -C "$REPO_ROOT" rev-parse HEAD)" \
        -t "$IMAGE_REPO:$tag" "$REPO_ROOT"
    log "built $IMAGE_REPO:$tag ($(docker image inspect -f '{{.Size}}' "$IMAGE_REPO:$tag" | awk '{printf "%.0f MB", $1/1024/1024}'))"
    printf '%s\n' "$tag"
}

cmd_push() {
    take_heavy_lock
    local tag="${1:?usage: release.sh push <tag>}"
    docker image inspect "$IMAGE_REPO:$tag" >/dev/null 2>&1 || die "no local image $IMAGE_REPO:$tag"
    local image_bytes
    image_bytes="$(docker image inspect -f '{{.Size}}' "$IMAGE_REPO:$tag" 2>/dev/null || echo 0)"
    case "$image_bytes" in ''|*[!0-9]*) image_bytes=0 ;; esac
    [ "$image_bytes" -gt 0 ] || die "candidate image size is unknown; refusing to load"
    rscp "$REPO_ROOT/deploy/ops/capacity-gate.sh" "$REMOTE:$REMOTE_DIR/.r51-capacity-gate.sh"
    rscp "$REPO_ROOT/deploy/ops/backup_verified.py" "$REMOTE:$REMOTE_DIR/backup_verified.py"
    rssh "CANDIDATE_IMAGE_BYTES=$image_bytes REQUIRE_CANDIDATE=1 STATE_DIR=$REMOTE_DIR TMP_DIR=$REMOTE_DIR bash $REMOTE_DIR/.r51-capacity-gate.sh $BACKUP_DIR" \
        || die "remote capacity gate refused the image load"
    log "shipping $IMAGE_REPO:$tag over ssh (gzip -1, ~$(awk -v b="$image_bytes" 'BEGIN {printf "%.0f", b/1024/1024}') MB uncompressed)"
    docker save "$IMAGE_REPO:$tag" | gzip -1 | rssh "gunzip | docker load"
    rssh "docker image inspect $IMAGE_REPO:$tag >/dev/null && echo '[remote] image present'"
}

# One remote program for deploy and rollback so the lock, backup, health gate and
# state machine cannot drift between the two paths.
run_remote() {
    local mode="$1" tag="${2:-}" extra="${3:-}"
    local image_bytes="${CANDIDATE_IMAGE_BYTES:-0}"
    local lease_days="${LEASE_DAYS:-7}"
    local extra_b64=""
    if [ -n "$extra" ]; then
        extra_b64="$(printf '%s' "$extra" | base64 | tr -d '\n')"
    fi
    rscp "$REPO_ROOT/deploy/docker-compose.prod.yml" "$REMOTE:$REMOTE_DIR/.docker-compose.yml.new"
    rscp "$REPO_ROOT/deploy/ops/backup-all.sh" "$REMOTE:$REMOTE_DIR/.r12-backup-all.sh"
    rscp "$REPO_ROOT/deploy/ops/verify-backup.sh" "$REMOTE:$REMOTE_DIR/.r12-verify-backup.sh"
    rscp "$REPO_ROOT/deploy/ops/verify_media_members.py" "$REMOTE:$REMOTE_DIR/verify_media_members.py"
    rscp "$REPO_ROOT/deploy/ops/safe_extract_media.py" "$REMOTE:$REMOTE_DIR/safe_extract_media.py"
    rscp "$REPO_ROOT/deploy/ops/redis-rdb-metrics.py" "$REMOTE:$REMOTE_DIR/.r51-redis-rdb-metrics.py"
    rscp "$REPO_ROOT/deploy/ops/capacity-gate.sh" "$REMOTE:$REMOTE_DIR/.r51-capacity-gate.sh"
    rscp "$REPO_ROOT/deploy/ops/backup_verified.py" "$REMOTE:$REMOTE_DIR/backup_verified.py"
    rssh bash -s -- \
        "$mode" "$tag" "$IMAGE_REPO" "$COMPOSE_FILE" "$BACKUP_DIR" \
        "${ALLOW_IRREVERSIBLE_MIGRATIONS:-0}" "${ALLOW_FORWARD_SCHEMA_ROLLBACK:-0}" \
        "${ALLOW_UNKNOWN_SCHEMA_ROLLBACK:-0}" "${ROLLBACK_REASON:--}" "$REMOTE_DIR" \
        "${R12_BACKUP_MODE:-full}" \
        "$image_bytes" \
        "$lease_days" \
        "$extra_b64" \
        < "$REPO_ROOT/deploy/remote-release.sh"
}

cmd_deploy() {
    take_heavy_lock
    local tag="${1:?usage: release.sh deploy <tag>}"
    log "deploying $IMAGE_REPO:$tag on $REMOTE"
    run_remote deploy "$tag"
    log "deployed $IMAGE_REPO:$tag"
}

cmd_rollback() {
    local tag="${1:-}"
    log "rolling back${tag:+ to $tag}"
    run_remote rollback "$tag"
    log "rollback finished"
}

cmd_accept() {
    local tag="${1:?usage: release.sh accept <tag> <evidence>}"
    local evidence="${2:?usage: release.sh accept <tag> <evidence>}"
    log "accepting $IMAGE_REPO:$tag as last_known_good"
    run_remote accept "$tag" "$evidence"
    log "accepted $tag"
}

cmd_reject() {
    local tag="${1:?usage: release.sh reject <tag> <reason>}"
    local reason="${2:?usage: release.sh reject <tag> <reason>}"
    log "recording $IMAGE_REPO:$tag as rejected"
    run_remote reject "$tag" "$reason"
    log "rejected $tag"
}

cmd_pointer_check() {
    # Read-only: runs the lineage pointer-check on the remote without shipping
    # helpers or taking the deploy lock. It never writes state, lineage or
    # compatibility files. Output is JSON; "ok": false lists dangling pointers
    # and the safe repair commands.
    rssh bash -s -- \
        "pointer-check" "-" "$IMAGE_REPO" "$COMPOSE_FILE" "$BACKUP_DIR" \
        0 0 0 "-" "$REMOTE_DIR" full 0 "${LEASE_DAYS:-7}" "" \
        < "$REPO_ROOT/deploy/remote-release.sh"
}

cmd_status() {
    rssh "cd $REMOTE_DIR && echo '--- .deploy-state ---'; cat .deploy-state 2>/dev/null || echo '(none)'; echo '--- compatibility tags ---'; printf 'last-good-compat: %s\n' \"\$(cat .last-good-tag 2>/dev/null || echo none)\"; printf 'previous-good-compat: %s\n' \"\$(cat .previous-good-tag 2>/dev/null || echo none)\"; printf 'candidate-file: %s\n' \"\$(cat .candidate-tag 2>/dev/null || echo none)\"; printf 'backup:   %s\n' \"\$(cat .last-backup 2>/dev/null || echo none)\"; echo '--- containers ---'; docker compose -f $COMPOSE_FILE ps --format '{{.Name}}\t{{.Image}}\t{{.Status}}'; echo '--- probes ---'; HC=\$(sed -n 's/^HEALTHCHECK_HOST=//p' .env | tail -1); HC=\${HC:-localhost}; for p in /_health/live /_health/ready /_health/worker /welcome; do printf '%s -> ' \"\$p\"; curl -s -o /dev/null -w '%{http_code}\n' -H \"Host: \$HC\" http://127.0.0.1:8080\"\$p\" || true; done; echo '--- images ---'; docker image ls $IMAGE_REPO --format '{{.Repository}}:{{.Tag}} {{.Size}} {{.CreatedSince}}' | head -5"
    rssh "cd $REMOTE_DIR && python3 - <<'PY'
import json, os
p = '.deploy-lineage.json'
print('--- lineage ---')
if not os.path.exists(p):
    print('(no .deploy-lineage.json yet)')
else:
    with open(p) as fh:
        d = json.load(fh)
    for k in ('current_runtime', 'immediate_previous', 'last_known_good', 'candidate'):
        v = d.get(k) or {}
        print('%-17s tag=%s image=%s state=%s schema=%s' % (
            k + ':', v.get('tag') or 'none', v.get('image_id') or '-',
            v.get('runtime_state') or '-', v.get('schema_hash') or '-'))
    rej = ', '.join((row.get('tag') or '?') for row in d.get('rejected') or []) or 'none'
    print('rejected:         %s' % rej)
PY"
    printf '%s\n' '--- pointer-check ---'
    cmd_pointer_check
}

cmd_release() {
    local tag; tag="$(cmd_build | tail -1)"
    cmd_push "$tag"
    cmd_deploy "$tag"
}

case "${1:-}" in
    build)    cmd_build "${2:-}" ;;
    push)     cmd_push "${2:-}" ;;
    deploy)   cmd_deploy "${2:-}" ;;
    release)  cmd_release ;;
    rollback) cmd_rollback "${2:-}" ;;
    accept)   cmd_accept "${2:-}" "${3:-}" ;;
    reject)   cmd_reject "${2:-}" "${3:-}" ;;
    status)        cmd_status ;;
    pointer-check) cmd_pointer_check ;;
    *) sed -n '2,49p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 1 ;;
esac
