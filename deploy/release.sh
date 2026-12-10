#!/usr/bin/env bash
# Build, ship and run the newsblur image on the host behind the "rssnews" ssh alias.
#
#   ./deploy/release.sh build            # base + app image, tag <sha>-<timestamp>
#   ./deploy/release.sh push  <tag>      # docker save | gzip | ssh docker load
#   ./deploy/release.sh deploy <tag>     # backup, audit, migrate, up -d, health gate
#   ./deploy/release.sh release          # build + push + deploy, one shot
#   ./deploy/release.sh rollback [tag]   # back to the previous good tag (or <tag>)
#   ./deploy/release.sh status           # what runs there right now
#
# The remote keeps exactly one compose file, /srv/newsblur/docker-compose.yml, and this
# script overwrites it from deploy/docker-compose.prod.yml on every deploy, so the file
# on the server is never a hand-edited variant of what is in the repo.
#
# Deploy state lives in /srv/newsblur/.deploy-state and distinguishes:
#   current_tag    what .env points at right now
#   previous_tag   what ran before the last successful deploy (rollback target)
#   candidate_tag  what this run is trying to install
#   phase          preflight|backup|migrating|swapping|health_checking|succeeded|
#                  rolled_back|backup_failed|migration_failed|start_failed|failed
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
# ALLOW_UNKNOWN_SCHEMA_ROLLBACK=1.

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

rssh() { ssh -F "$SSH_CONFIG" "$REMOTE" "$@"; }
rscp() { scp -F "$SSH_CONFIG" "$@"; }

new_tag() {
    printf '%s-%s' "$(git -C "$REPO_ROOT" rev-parse --short HEAD)" "$(date +%Y%m%d-%H%M)"
}

cmd_build() {
    local tag="${1:-$(new_tag)}"
    log "building newsblur/newsblur_python3:latest (dependency image)"
    docker build -f "$REPO_ROOT/docker/newsblur_base_image.Dockerfile" -t newsblur/newsblur_python3:latest "$REPO_ROOT"
    log "building $IMAGE_REPO:$tag (code, front-end bundle, static)"
    DOCKER_BUILDKIT=1 docker build -f "$REPO_ROOT/docker/app.Dockerfile" \
        --build-arg BASE_IMAGE=newsblur/newsblur_python3:latest \
        -t "$IMAGE_REPO:$tag" "$REPO_ROOT"
    log "built $IMAGE_REPO:$tag ($(docker image inspect -f '{{.Size}}' "$IMAGE_REPO:$tag" | awk '{printf "%.0f MB", $1/1024/1024}'))"
    printf '%s\n' "$tag"
}

cmd_push() {
    local tag="${1:?usage: release.sh push <tag>}"
    docker image inspect "$IMAGE_REPO:$tag" >/dev/null 2>&1 || die "no local image $IMAGE_REPO:$tag"
    log "shipping $IMAGE_REPO:$tag over ssh (gzip -1, ~$(docker image inspect -f '{{.Size}}' "$IMAGE_REPO:$tag" | awk '{printf "%.0f MB", $1/1024/1024}') uncompressed)"
    docker save "$IMAGE_REPO:$tag" | gzip -1 | rssh "gunzip | docker load"
    rssh "docker image inspect $IMAGE_REPO:$tag >/dev/null && echo '[remote] image present'"
}

# One remote program for deploy and rollback so the lock, backup, health gate and
# state machine cannot drift between the two paths.
run_remote() {
    local mode="$1" tag="${2:-}"
    rscp "$REPO_ROOT/deploy/docker-compose.prod.yml" "$REMOTE:$REMOTE_DIR/.docker-compose.yml.new"
    rssh "bash -s" <<REMOTE_SCRIPT
set -euo pipefail
cd $REMOTE_DIR

MODE='$mode'
TARGET_TAG='$tag'
IMAGE_REPO='$IMAGE_REPO'
COMPOSE_FILE='$COMPOSE_FILE'
BACKUP_DIR='$BACKUP_DIR'
STATE_FILE='.deploy-state'
SCHEMA_DIR='.deploy-history'
LOCK_DIR='.deploy.lock'
ALLOW_IRREVERSIBLE_MIGRATIONS='${ALLOW_IRREVERSIBLE_MIGRATIONS:-0}'
ALLOW_FORWARD_SCHEMA_ROLLBACK='${ALLOW_FORWARD_SCHEMA_ROLLBACK:-0}'
ALLOW_UNKNOWN_SCHEMA_ROLLBACK='${ALLOW_UNKNOWN_SCHEMA_ROLLBACK:-0}'
ROLLBACK_REASON='${ROLLBACK_REASON:-}'
STAMP=\$(date +%Y%m%d-%H%M%S)
DEPLOY_ID="\$(hostname)-\$\$-\$STAMP"
LOCK_OWNER=''

say()  { printf '[remote] %s\n' "\$*"; }
fail() { printf '[remote] ERROR: %s\n' "\$*" >&2; }

state_get() {
    [ -f "\$STATE_FILE" ] || return 0
    sed -n "s/^\$1=//p" "\$STATE_FILE" | tail -1
}

write_state() {
    local phase="\$1" current="\$2" previous="\$3" candidate="\$4" detail="\${5:-}"
    local tmp="\$STATE_FILE.tmp.\$\$"
    {
        printf 'phase=%s\n' "\$phase"
        printf 'current_tag=%s\n' "\$current"
        printf 'previous_tag=%s\n' "\$previous"
        printf 'candidate_tag=%s\n' "\$candidate"
        printf 'stamp=%s\n' "\$STAMP"
        printf 'updated_at=%s\n' "\$(date -u +%Y-%m-%dT%H:%M:%SZ)"
        printf 'phase_at=%s\n' "\$(date +%s)"
        printf 'deploy_id=%s\n' "\$DEPLOY_ID"
        if [ -n "\$detail" ]; then printf 'detail=%s\n' "\$detail"; fi
    } > "\$tmp"
    mv "\$tmp" "\$STATE_FILE"
    sync
}

release_lock() {
    # Only the owner may release: an older process must not delete a newer
    # process's lock after a takeover.
    if [ -f "\$LOCK_DIR/owner" ] && [ "\$(sed -n 's/^id=//p' "\$LOCK_DIR/owner" | tail -1)" = "\$DEPLOY_ID" ]; then
        rm -rf "\$LOCK_DIR"
    fi
}

write_lock_owner() {
    printf 'pid=%s\nhost=%s\nstarted=%s\nid=%s\n' "\$\$" "\$(hostname)" "\$(date +%s)" "\$DEPLOY_ID" > "\$LOCK_DIR/owner"
}

acquire_lock() {
    if mkdir "\$LOCK_DIR" 2>/dev/null; then
        LOCK_OWNER="\$DEPLOY_ID"
        write_lock_owner
        trap release_lock EXIT INT TERM
        return 0
    fi
    local owner_pid owner_host since age alive
    owner_pid=\$(sed -n 's/^pid=//p' "\$LOCK_DIR/owner" 2>/dev/null | tail -1)
    owner_host=\$(sed -n 's/^host=//p' "\$LOCK_DIR/owner" 2>/dev/null | tail -1)
    since=\$(sed -n 's/^started=//p' "\$LOCK_DIR/owner" 2>/dev/null | tail -1)
    age=\$(( \$(date +%s) - \${since:-0} ))
    alive=0
    if [ "\$owner_host" = "\$(hostname)" ] && [ -n "\$owner_pid" ] && kill -0 "\$owner_pid" 2>/dev/null; then
        alive=1
    fi
    # A dead local pid is safe to take over immediately. A live pid, or a lock
    # written by another host (pid cannot be checked), is only taken after six
    # hours, so a slow but healthy deploy is never double-run.
    if { [ "\$owner_host" = "\$(hostname)" ] && [ "\$alive" = "0" ]; } || [ "\$age" -gt 21600 ]; then
        say "stale deploy lock (pid \${owner_pid:-?} host \${owner_host:-?} \${age}s old); taking it over"
        rm -rf "\$LOCK_DIR"
        mkdir "\$LOCK_DIR"
        LOCK_OWNER="\$DEPLOY_ID"
        write_lock_owner
        trap release_lock EXIT INT TERM
        return 0
    fi
    fail "another deploy holds \$LOCK_DIR (pid \$owner_pid host \$owner_host, \${age}s old, still alive)"
    exit 75
}

backup_db() {
    local target="\$BACKUP_DIR/newsblur-\$STAMP.dump"
    local partial="\$target.partial"
    mkdir -p "\$BACKUP_DIR"
    local avail
    avail=\$(df -Pk "\$BACKUP_DIR" | awk 'NR==2 {print \$4}')
    if [ "\${avail:-0}" -lt 524288 ]; then
        fail "less than 512 MB free in \$BACKUP_DIR; refusing to deploy"
        return 1
    fi
    rm -f "\$partial"
    if ! docker exec newsblur_db_postgres pg_dump -U newsblur -Fc newsblur > "\$partial"; then
        rm -f "\$partial"
        fail "pg_dump failed"
        return 1
    fi
    if [ ! -s "\$partial" ]; then
        rm -f "\$partial"
        fail "pg_dump produced an empty file"
        return 1
    fi
    if ! docker exec -i newsblur_db_postgres pg_restore --list < "\$partial" > /dev/null; then
        rm -f "\$partial"
        fail "backup did not verify with pg_restore --list"
        return 1
    fi
    mv "\$partial" "\$target"
    printf '%s\n' "\$target" > .last-backup
    say "verified db backup: \$target (\$(du -h "\$target" | cut -f1))"
    BACKUP_FILE="\$target"
    return 0
}

restore_config() {
    cp -a ".env.bak-\$STAMP" .env
    cp -a "\$COMPOSE_FILE.bak-\$STAMP" "\$COMPOSE_FILE"
    if [ -f "docker-compose.override.yml.bak-\$STAMP" ]; then
        mv "docker-compose.override.yml.bak-\$STAMP" docker-compose.override.yml
    fi
}

schema_normalize() {
    # Strictly validate and canonicalise the migration_audit JSON. A truncated
    # payload, a missing list, a non-string entry, or a duplicate must never be
    # treated as a known schema.
    python3 -c '
import json
import sys
try:
    data = json.load(sys.stdin)
except Exception:
    sys.exit(1)
if not isinstance(data, dict):
    sys.exit(1)
items = data.get("applied")
if items is None:
    items = data.get("migrations")
if not isinstance(items, list) or not items:
    sys.exit(1)
if any(not isinstance(item, str) or not item for item in items):
    sys.exit(1)
if len(set(items)) != len(items):
    sys.exit(1)
print(json.dumps({"applied": sorted(items)}, sort_keys=True, separators=(",", ":")))
'
}

schema_json() {
    local raw
    raw=\$(docker compose -f "\$COMPOSE_FILE" run --rm -T --no-deps --entrypoint python newsblur_web manage.py migration_audit --schema --json 2>/dev/null) || return 1
    printf '%s' "\$raw" | schema_normalize
}

schema_hash() {
    # Hash of the canonical applied set, not the raw command output.
    local payload
    payload=\$(schema_json) || return 1
    [ -n "\$payload" ] || return 1
    printf '%s' "\$payload" | sha256sum | cut -d' ' -f1
}

security_migration_ahead() {
    # \$1 = target tag, \$2 = current canonical schema JSON. Refuse to run old
    # code after an authentication-boundary migration the target never had.
    # This check is independent of ALLOW_FORWARD_SCHEMA_ROLLBACK.
    local target_json current_json marker
    target_json=\$(schema_normalize < "\$SCHEMA_DIR/\$1.json" 2>/dev/null || true)
    current_json="\$2"
    for marker in profile.0005_rotate_secret_tokens; do
        case "\$current_json" in
            *"\$marker"*)
                case "\$target_json" in
                    *"\$marker"*) ;;
                    *) return 0 ;;
                esac
                ;;
        esac
    done
    return 1
}

rollback_is_compatible() {
    # Single decision entry for automatic recovery and manual rollback.
    # mode=auto never accepts an unknown or changed schema.
    local target="\$1" mode="\$2" current target_hash target_json current_json
    current=\$(schema_hash) || {
        fail "cannot read the applied migration set; refusing to restart \$target"
        return 1
    }
    [ -n "\$current" ] || { fail "empty schema result; refusing to restart \$target"; return 1; }
    target_json=\$(schema_normalize < "\$SCHEMA_DIR/\$target.json" 2>/dev/null || true)
    if [ -z "\$target_json" ]; then
        if [ "\$mode" = "auto" ] || [ "\$ALLOW_UNKNOWN_SCHEMA_ROLLBACK" != "1" ] || [ -z "\$ROLLBACK_REASON" ]; then
            fail "no recorded schema (missing or invalid) for \$target; refusing to restart it"
            fail "set ROLLBACK_REASON and ALLOW_UNKNOWN_SCHEMA_ROLLBACK=1 only after checking showmigrations"
            return 1
        fi
        current_json=\$(schema_json) || {
            fail "cannot read the current schema; unknown-schema rollback stays refused"
            return 1
        }
        if security_migration_ahead "\$target" "\$current_json"; then
            fail "the current database has the authentication-boundary migration and \$target does not; refusing"
            fail "unknown-schema overrides do not bypass the authentication check"
            return 1
        fi
        say "ALLOW_UNKNOWN_SCHEMA_ROLLBACK=1 with a written reason: compatibility unknown, auth boundary checked"
        return 0
    fi
    target_hash=\$(printf '%s' "\$target_json" | sha256sum | cut -d' ' -f1)
    if [ "\$current" = "\$target_hash" ]; then
        return 0
    fi
    current_json=\$(schema_json) || {
        fail "cannot read the current schema; refusing the old image"
        return 1
    }
    if security_migration_ahead "\$target" "\$current_json"; then
        fail "an authentication-boundary migration was applied after \$target; refusing to restart it"
        fail "use a forward fix; this is not overridable by the generic forward-schema flag"
        return 1
    fi
    if [ "\$mode" = "auto" ]; then
        fail "database schema changed after \$target; automatic recovery refuses the old image"
        fail "leave the new image in place and fix forward, or run a manual rollback with a written reason"
        return 1
    fi
    if [ "\$ALLOW_FORWARD_SCHEMA_ROLLBACK" != "1" ] || [ -z "\$ROLLBACK_REASON" ]; then
        fail "database schema is ahead of \$target; refusing the old image"
        fail "set ROLLBACK_REASON and ALLOW_FORWARD_SCHEMA_ROLLBACK=1 only after reviewing showmigrations"
        return 1
    fi
    say "ALLOW_FORWARD_SCHEMA_ROLLBACK=1 with a written reason: old code against a newer schema, no DB restore"
    return 0
}

verify_recovered() {
    # The old image is only "back" when the container really runs that image and
    # passes the same liveness/readiness gate as a deploy. A successful
    # `compose up` is not enough.
    local target="\$1" expected actual
    expected="\$IMAGE_REPO:\$target"
    actual=\$(docker inspect -f '{{.Config.Image}}' newsblur_web 2>/dev/null || true)
    if [ "\$actual" != "\$expected" ]; then
        fail "recovery verification: running image is '\${actual:-missing}', expected '\$expected'"
        return 1
    fi
    if ! wait_for_health; then
        fail "recovery verification: the previous image is not healthy"
        return 1
    fi
    say "recovery verified: \$expected is running and healthy"
    return 0
}

bring_back_previous() {
    local target="\$1" mode="\${2:-auto}"
    if ! rollback_is_compatible "\$target" "\$mode"; then
        return 1
    fi
    restore_config
    if ! docker compose -f "\$COMPOSE_FILE" up -d; then
        fail "the previous image did not come back cleanly; inspect: docker compose -f \$COMPOSE_FILE ps"
        return 1
    fi
    verify_recovered "\$target"
}

http_code() {
    # \$1 = path, accepts 200 only for health endpoints; /welcome also answers 301/302
    curl -s -o /dev/null -w '%{http_code}' -H "Host: \$HC_HOST" "http://127.0.0.1:8080\$1" || true
}

wait_for_health() {
    local status="" code wcode i
    for i in \$(seq 1 40); do
        status=\$(docker inspect -f '{{.State.Health.Status}}' newsblur_web 2>/dev/null || echo missing)
        [ "\$status" = "healthy" ] && break
        sleep 3
    done
    say "container liveness: \${status:-unknown}"
    [ "\$status" = "healthy" ] || return 1

    code=\$(http_code /_health/ready)
    if [ "\$code" = "404" ]; then
        say "readiness endpoint absent in this image; falling back to /welcome"
        code=\$(http_code /welcome)
        case "\$code" in 200|301|302) ;; *) say "readiness -> \$code"; return 1 ;; esac
    elif [ "\$code" != "200" ]; then
        say "readiness -> \$code"
        return 1
    fi
    say "readiness -> \$code"

    wcode="000"
    for i in \$(seq 1 60); do
        wcode=\$(http_code /_health/worker)
        [ "\$wcode" = "200" ] && break
        [ "\$wcode" = "404" ] && break
        sleep 3
    done
    if [ "\$wcode" = "404" ]; then
        say "worker endpoint absent in this image; skipped"
    else
        say "worker heartbeat -> \$wcode"
        [ "\$wcode" = "200" ] || return 1
    fi
    return 0
}

record_schema() {
    local tag="\$1" payload
    payload=\$(schema_json || true)
    case "\$payload" in
        *'"applied"'*|*'"migrations"'*) ;;
        *) say "WARNING: could not record the applied migration set for \$tag"; return 1 ;;
    esac
    [ -n "\$payload" ] || { say "WARNING: empty schema record for \$tag"; return 1; }
    mkdir -p "\$SCHEMA_DIR"
    printf '%s\n' "\$payload" > "\$SCHEMA_DIR/\$tag.json"
    printf '%s' "\$payload" | sha256sum | cut -d' ' -f1 > "\$SCHEMA_DIR/\$tag.sha256"
}

do_deploy() {
    local TAG="\$TARGET_TAG" IMAGE PREV PREVIOUS IRREVERSIBLE=0 PENDING=0 MAINTENANCE=0 AUDIT_JSON=""
    IMAGE="\$IMAGE_REPO:\$TAG"
    [ -n "\$TAG" ] || { fail "deploy needs a tag"; exit 1; }

    acquire_lock

    say "deploying \$IMAGE"
    docker image inspect "\$IMAGE" > /dev/null || { fail "image \$IMAGE is missing on the host"; exit 1; }
    [ -f .env ] || { fail ".env is missing"; exit 1; }
    docker inspect -f '{{.State.Running}}' newsblur_db_postgres 2>/dev/null | grep -q true \
        || { fail "newsblur_db_postgres is not running"; exit 1; }
    docker compose -f .docker-compose.yml.new config -q \
        || { fail "deploy/docker-compose.prod.yml does not validate against .env"; exit 1; }

    PREV=\$(state_get current_tag)
    if [ -z "\$PREV" ]; then
        PREV=\$(grep -E '^RSSNEWS_IMAGE=' .env 2>/dev/null | cut -d= -f2- | sed 's/.*://' || true)
    fi
    PREVIOUS=\$(state_get previous_tag)
    write_state "preflight" "\${PREV:-}" "\${PREVIOUS:-}" "\$TAG"
    say "current: \${PREV:-<bind-mount stack>}  candidate: \$TAG  previous: \${PREVIOUS:-<none>}"

    # 1. Verified backup before anything is rewritten.
    write_state "backup" "\${PREV:-}" "\${PREVIOUS:-}" "\$TAG"
    if ! backup_db; then
        write_state "backup_failed" "\${PREV:-}" "\${PREVIOUS:-}" "\$TAG" "nothing was changed"
        exit 1
    fi

    # 2. Snapshot the two files this deploy rewrites.
    cp -a .env ".env.bak-\$STAMP"
    cp -a "\$COMPOSE_FILE" "\$COMPOSE_FILE.bak-\$STAMP"
    if [ -f docker-compose.override.yml ]; then
        mv docker-compose.override.yml "docker-compose.override.yml.bak-\$STAMP"
        say "disabled docker-compose.override.yml (kept as .bak-\$STAMP)"
    fi
    mv .docker-compose.yml.new "\$COMPOSE_FILE"
    printf '%s\n' "\$TAG" > .candidate-tag

    if grep -qE '^RSSNEWS_IMAGE=' .env; then
        sed -i "s|^RSSNEWS_IMAGE=.*|RSSNEWS_IMAGE=\$IMAGE|" .env
    else
        printf 'RSSNEWS_IMAGE=%s\n' "\$IMAGE" >> .env
    fi
    if ! grep -qE '^HEALTHCHECK_HOST=' .env; then
        HC=\$(sed -n 's|^NEWSBLUR_URL=[a-z]*://\([^/:]*\).*|\1|p' .env | tail -1)
        printf 'HEALTHCHECK_HOST=%s\n' "\${HC:-localhost}" >> .env
    fi
    HC_HOST=\$(sed -n 's/^HEALTHCHECK_HOST=//p' .env | tail -1)
    HC_HOST=\${HC_HOST:-localhost}
    say "RSSNEWS_IMAGE=\$IMAGE (Host header: \$HC_HOST)"

    # 3. Refuse unacknowledged irreversible migrations before touching the schema.
    write_state "migrating" "\${PREV:-}" "\${PREVIOUS:-}" "\$TAG"
    if ! AUDIT_JSON=\$(docker compose -f "\$COMPOSE_FILE" run --rm -T --no-deps --entrypoint python newsblur_web manage.py migration_audit --pending --json 2>/dev/null); then
        fail "could not audit pending migrations"
        bring_back_previous "\${PREV:-}" auto || true
        write_state "migration_failed" "\${PREV:-}" "\${PREVIOUS:-}" "\$TAG" "migration audit failed"
        exit 1
    fi
    IRREVERSIBLE=\$(printf '%s' "\$AUDIT_JSON" | sed -n 's/.*"unacknowledged_count": *\([0-9][0-9]*\).*/\1/p')
    IRREVERSIBLE=\${IRREVERSIBLE:-0}
    PENDING=\$(printf '%s' "\$AUDIT_JSON" | sed -n 's/.*"pending_count": *\([0-9][0-9]*\).*/\1/p')
    PENDING=\${PENDING:-0}
    if [ "\$IRREVERSIBLE" != "0" ]; then
        printf '%s\n' "\$AUDIT_JSON"
        if [ "\$ALLOW_IRREVERSIBLE_MIGRATIONS" != "1" ]; then
            fail "\$IRREVERSIBLE pending migration(s) destroy data and are not acknowledged"
            fail "review the plan above, then re-run with ALLOW_IRREVERSIBLE_MIGRATIONS=1"
            fail "backup kept at: \${BACKUP_FILE:-none}"
            bring_back_previous "\${PREV:-}" auto || true
            write_state "aborted_irreversible" "\${PREV:-}" "\${PREVIOUS:-}" "\$TAG" "backup=\${BACKUP_FILE:-none}"
            exit 1
        fi
        say "ALLOW_IRREVERSIBLE_MIGRATIONS=1: applying \$IRREVERSIBLE acknowledged migration(s)"
    fi

    if [ "\$PENDING" != "0" ]; then
        say "\$PENDING pending migration(s): stopping web and workers before touching the schema"
        if ! docker compose -f "\$COMPOSE_FILE" stop newsblur_web; then
            fail "could not enter maintenance mode; no migration was attempted"
            bring_back_previous "\${PREV:-}" auto || true
            write_state "migration_failed" "\${PREV:-}" "\${PREVIOUS:-}" "\$TAG" "backup=\${BACKUP_FILE:-none} maintenance_failed=yes"
            exit 1
        fi
        MAINTENANCE=1
        write_state "migrating" "\${PREV:-}" "\${PREVIOUS:-}" "\$TAG" "backup=\${BACKUP_FILE:-none} maintenance=stopped pending=\$PENDING"
    fi

    SCHEMA_BEFORE=\$(schema_hash || true)
    if ! docker compose -f "\$COMPOSE_FILE" run --rm -T --no-deps --entrypoint python newsblur_web manage.py migrate --noinput < /dev/null; then
        SCHEMA_AFTER=\$(schema_hash || true)
        if [ "\$MAINTENANCE" = "1" ]; then
            fail "migration failed; web and workers are stopped, so no incompatible old process is serving"
        else
            fail "migration failed; no schema-changing migration was pending, so the old container may still serve"
        fi
        fail "the database was NOT restored"
        fail "each Django migration is atomic on PostgreSQL, but earlier ones in this run may be applied"
        fail "inspect: docker compose -f \$COMPOSE_FILE exec -T newsblur_web python manage.py showmigrations"
        fail "verified backup: \${BACKUP_FILE:-none} (manual restore only, see docs/DEPLOYMENT.md)"
        if [ -z "\$SCHEMA_BEFORE" ] || [ -z "\$SCHEMA_AFTER" ] || [ "\$SCHEMA_BEFORE" != "\$SCHEMA_AFTER" ]; then
            fail "the applied migration set changed or is unreadable; refusing automatic recovery"
            write_state "migration_failed_schema_changed" "\${PREV:-}" "\${PREVIOUS:-}" "\$TAG" "backup=\${BACKUP_FILE:-none} schema_changed=yes maintenance=\${MAINTENANCE}"
            exit 1
        fi
        if bring_back_previous "\${PREV:-}" auto; then
            write_state "migration_failed" "\${PREV:-}" "\${PREVIOUS:-}" "\$TAG" "backup=\${BACKUP_FILE:-none} schema_changed=no"
        else
            write_state "migration_failed_rollback_refused" "\${PREV:-}" "\${PREVIOUS:-}" "\$TAG" "backup=\${BACKUP_FILE:-none} schema_changed=no"
        fi
        exit 1
    fi
    record_schema "\$TAG"

    # 4. Swap the containers.
    write_state "swapping" "\${PREV:-}" "\${PREVIOUS:-}" "\$TAG"
    if ! docker compose -f "\$COMPOSE_FILE" up -d; then
        fail "docker compose up -d failed; checking whether the previous image is safe to restore"
        if bring_back_previous "\${PREV:-}" auto; then
            write_state "start_failed" "\${PREV:-}" "\${PREVIOUS:-}" "\$TAG" "backup=\${BACKUP_FILE:-none}"
        else
            write_state "start_failed_rollback_refused" "\${PREV:-}" "\${PREVIOUS:-}" "\$TAG" "backup=\${BACKUP_FILE:-none}"
        fi
        exit 1
    fi

    # 5. Liveness, readiness (postgres + redis) and the celery heartbeat.
    write_state "health_checking" "\${PREV:-}" "\${PREVIOUS:-}" "\$TAG"
    if ! wait_for_health; then
        fail "health gate failed; checking whether the previous image is safe to restore"
        if bring_back_previous "\${PREV:-}" auto; then
            write_state "rolled_back" "\${PREV:-}" "\${PREVIOUS:-}" "\$TAG" "backup=\${BACKUP_FILE:-none}"
        else
            write_state "health_failed_rollback_refused" "\${PREV:-}" "\${PREVIOUS:-}" "\$TAG" "backup=\${BACKUP_FILE:-none}"
        fi
        exit 1
    fi

    printf '%s\n' "\$TAG" > .last-good-tag
    if [ -n "\$PREV" ] && [ "\$PREV" != "\$TAG" ]; then
        printf '%s\n' "\$PREV" > .previous-good-tag
    fi
    rm -f .candidate-tag
    printf '%s\n' "\$STAMP" > .last-deploy-stamp
    write_state "succeeded" "\$TAG" "\${PREV:-}" "\$TAG" "backup=\${BACKUP_FILE:-none}"
    say "deployed \$TAG (previous: \${PREV:-none})"
}

do_rollback() {
    local CURRENT TARGET CURRENT_SCHEMA TARGET_SCHEMA
    acquire_lock
    CURRENT=\$(state_get current_tag)
    [ -n "\$CURRENT" ] || CURRENT=\$(cat .last-good-tag 2>/dev/null || true)
    TARGET="\$TARGET_TAG"
    if [ -z "\$TARGET" ]; then
        TARGET=\$(state_get previous_tag)
        [ -n "\$TARGET" ] || TARGET=\$(cat .previous-good-tag 2>/dev/null || true)
    fi
    [ -n "\$TARGET" ] || { fail "no rollback target: pass a tag or set .previous-good-tag"; exit 1; }
    [ "\$TARGET" != "\$CURRENT" ] || { fail "already running \$TARGET"; exit 1; }
    docker image inspect "\$IMAGE_REPO:\$TARGET" > /dev/null || { fail "image \$IMAGE_REPO:\$TARGET is missing"; exit 1; }

    if ! rollback_is_compatible "\$TARGET" manual; then
        exit 1
    fi

    if ! backup_db; then
        fail "backup failed; rollback was not attempted"
        exit 1
    fi
    cp -a .env ".env.rollback-\$STAMP"
    cp -a "\$COMPOSE_FILE" "\$COMPOSE_FILE.rollback-\$STAMP"
    sed -i "s|^RSSNEWS_IMAGE=.*|RSSNEWS_IMAGE=\$IMAGE_REPO:\$TARGET|" .env
    HC_HOST=\$(sed -n 's/^HEALTHCHECK_HOST=//p' .env | tail -1)
    HC_HOST=\${HC_HOST:-localhost}
    say "switching \$CURRENT -> \$TARGET"
    write_state "rollback_swapping" "\$CURRENT" "\$TARGET" "\$TARGET" "backup=\${BACKUP_FILE:-none}"

    if ! docker compose -f "\$COMPOSE_FILE" up -d; then
        fail "rollback container start failed; restoring \$CURRENT"
        cp -a ".env.rollback-\$STAMP" .env
        cp -a "\$COMPOSE_FILE.rollback-\$STAMP" "\$COMPOSE_FILE"
        docker compose -f "\$COMPOSE_FILE" up -d || true
        write_state "rollback_failed" "\$CURRENT" "\$TARGET" "\$TARGET"
        exit 1
    fi
    if ! wait_for_health; then
        fail "rollback health gate failed; restoring \$CURRENT"
        cp -a ".env.rollback-\$STAMP" .env
        cp -a "\$COMPOSE_FILE.rollback-\$STAMP" "\$COMPOSE_FILE"
        docker compose -f "\$COMPOSE_FILE" up -d || true
        write_state "rollback_failed" "\$CURRENT" "\$TARGET" "\$TARGET"
        exit 1
    fi

    printf '%s\n' "\$TARGET" > .last-good-tag
    printf '%s\n' "\$CURRENT" > .previous-good-tag
    write_state "rolled_back" "\$TARGET" "\$CURRENT" "\$TARGET" "backup=\${BACKUP_FILE:-none}"
    say "rolled back to \$TARGET (was \$CURRENT)"
}

case "\$MODE" in
    deploy)   do_deploy ;;
    rollback) do_rollback ;;
    *) fail "unknown mode \$MODE"; exit 1 ;;
esac
REMOTE_SCRIPT
}

cmd_deploy() {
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

cmd_status() {
    rssh "cd $REMOTE_DIR && echo '--- .deploy-state ---'; cat .deploy-state 2>/dev/null || echo '(none)'; echo '--- tags ---'; printf 'current:  %s\n' \"\$(cat .last-good-tag 2>/dev/null || echo none)\"; printf 'previous: %s\n' \"\$(cat .previous-good-tag 2>/dev/null || echo none)\"; printf 'candidate: %s\n' \"\$(cat .candidate-tag 2>/dev/null || echo none)\"; printf 'backup:   %s\n' \"\$(cat .last-backup 2>/dev/null || echo none)\"; echo '--- containers ---'; docker compose -f $COMPOSE_FILE ps --format '{{.Name}}\t{{.Image}}\t{{.Status}}'; echo '--- probes ---'; HC=\$(sed -n 's/^HEALTHCHECK_HOST=//p' .env | tail -1); HC=\${HC:-localhost}; for p in /_health/live /_health/ready /_health/worker /welcome; do printf '%s -> ' \"\$p\"; curl -s -o /dev/null -w '%{http_code}\n' -H \"Host: \$HC\" http://127.0.0.1:8080\"\$p\" || true; done; echo '--- images ---'; docker image ls $IMAGE_REPO --format '{{.Repository}}:{{.Tag}} {{.Size}} {{.CreatedSince}}' | head -5"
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
    status)   cmd_status ;;
    *) sed -n '2,36p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 1 ;;
esac
