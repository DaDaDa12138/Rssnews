set -euo pipefail
MODE="$1"
TARGET_TAG="$2"
IMAGE_REPO="$3"
COMPOSE_FILE="$4"
BACKUP_DIR="$5"
ALLOW_IRREVERSIBLE_MIGRATIONS="${6:-0}"
ALLOW_FORWARD_SCHEMA_ROLLBACK="${7:-0}"
ALLOW_UNKNOWN_SCHEMA_ROLLBACK="${8:-0}"
ROLLBACK_REASON="${9:-}"
# ssh drops an empty argument, which would shift every later positional parameter.
# release.sh sends "-" for an absent reason; normalize it back to empty here.
[ "$ROLLBACK_REASON" = "-" ] && ROLLBACK_REASON=""
REMOTE_DIR="${10:-/srv/newsblur}"
BACKUP_MODE="${11:-full}"
CANDIDATE_IMAGE_BYTES="${12:-0}"
case "$CANDIDATE_IMAGE_BYTES" in ''|*[!0-9]*) CANDIDATE_IMAGE_BYTES=0 ;; esac
export CANDIDATE_IMAGE_BYTES
STATE_DIR="${STATE_DIR:-$REMOTE_DIR}"
TMP_DIR="${TMP_DIR:-$STATE_DIR}"
PG_DATA_DIR="${PG_DATA_DIR:-$STATE_DIR/docker/volumes/postgres}"
DOCKER_ROOT="${DOCKER_ROOT:-/var/lib/docker}"
REQUIRE_CANDIDATE=1
export STATE_DIR TMP_DIR TMPDIR="$TMP_DIR" PG_DATA_DIR DOCKER_ROOT REQUIRE_CANDIDATE
cd "$REMOTE_DIR"

STATE_FILE='.deploy-state'
SCHEMA_DIR='.deploy-history'
LOCK_DIR='.deploy.lock'
STAMP=$(date -u +%Y%m%d-%H%M%S)
DEPLOY_ID="$(hostname)-$$-$STAMP"
LOCK_OWNER=''

say()  { printf '[remote] %s\n' "$*"; }
fail() { printf '[remote] ERROR: %s\n' "$*" >&2; }

state_get() {
    [ -f "$STATE_FILE" ] || return 0
    sed -n "s/^$1=//p" "$STATE_FILE" | tail -1
}

write_state() {
    local phase="$1" current="$2" previous="$3" candidate="$4" detail="${5:-}"
    local tmp="$STATE_FILE.tmp.$$"
    {
        printf 'phase=%s\n' "$phase"
        printf 'current_tag=%s\n' "$current"
        printf 'previous_tag=%s\n' "$previous"
        printf 'candidate_tag=%s\n' "$candidate"
        printf 'stamp=%s\n' "$STAMP"
        printf 'updated_at=%s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
        printf 'phase_at=%s\n' "$(date +%s)"
        printf 'deploy_id=%s\n' "$DEPLOY_ID"
        if [ -n "$detail" ]; then printf 'detail=%s\n' "$detail"; fi
    } > "$tmp"
    mv "$tmp" "$STATE_FILE"
    sync
}

release_lock() {
    # Only the owner may release: an older process must not delete a newer
    # process's lock after a takeover.
    if [ -f "$LOCK_DIR/owner" ] && [ "$(sed -n 's/^id=//p' "$LOCK_DIR/owner" | tail -1)" = "$DEPLOY_ID" ]; then
        rm -rf "$LOCK_DIR"
    fi
}

write_lock_owner() {
    printf 'pid=%s\nhost=%s\nstarted=%s\nid=%s\n' "$$" "$(hostname)" "$(date +%s)" "$DEPLOY_ID" > "$LOCK_DIR/owner"
}

acquire_lock() {
    if mkdir "$LOCK_DIR" 2>/dev/null; then
        LOCK_OWNER="$DEPLOY_ID"
        write_lock_owner
        trap release_lock EXIT INT TERM
        return 0
    fi
    local owner_pid owner_host since age alive
    owner_pid=$(sed -n 's/^pid=//p' "$LOCK_DIR/owner" 2>/dev/null | tail -1)
    owner_host=$(sed -n 's/^host=//p' "$LOCK_DIR/owner" 2>/dev/null | tail -1)
    since=$(sed -n 's/^started=//p' "$LOCK_DIR/owner" 2>/dev/null | tail -1)
    age=$(( $(date +%s) - ${since:-0} ))
    alive=0
    if [ "$owner_host" = "$(hostname)" ] && [ -n "$owner_pid" ] && kill -0 "$owner_pid" 2>/dev/null; then
        alive=1
    fi
    # A dead local pid is safe to take over immediately. A live pid, or a lock
    # written by another host (pid cannot be checked), is only taken after six
    # hours, so a slow but healthy deploy is never double-run.
    if { [ "$owner_host" = "$(hostname)" ] && [ "$alive" = "0" ]; } || [ "$age" -gt 21600 ]; then
        say "stale deploy lock (pid ${owner_pid:-?} host ${owner_host:-?} ${age}s old); taking it over"
        rm -rf "$LOCK_DIR"
        mkdir "$LOCK_DIR"
        LOCK_OWNER="$DEPLOY_ID"
        write_lock_owner
        trap release_lock EXIT INT TERM
        return 0
    fi
    fail "another deploy holds $LOCK_DIR (pid $owner_pid host $owner_host, ${age}s old, still alive)"
    exit 75
}

backup_full() {
    local target="$BACKUP_DIR/full-$STAMP"
    local partial="$target.partial.$$"
    mkdir -p "$BACKUP_DIR"
    if ! BACKUP_MODE=full bash .r51-capacity-gate.sh "$BACKUP_DIR"; then
        fail "deploy capacity gate refused the full backup"
        return 1
    fi
    if [ -e "$target" ]; then
        fail "full backup target already exists: $target"
        return 1
    fi
    if [ -e "$partial" ]; then
        fail "full backup partial target already exists: $partial"
        return 1
    fi
    if ! bash .r12-backup-all.sh "$partial"; then
        fail "full backup failed (postgres + redis + media)"
        return 1
    fi
    if ! (cd "$partial" && sha256sum -c SHA256SUMS >/dev/null); then
        fail "full backup checksums did not verify"
        return 1
    fi
    if ! REDIS_DUMP="$partial/redis.rdb" MEDIA_TAR="$partial/media.tar.gz" MANIFEST="$partial/manifest.json" \
        bash .r12-verify-backup.sh "$partial/postgres.dump"; then
        fail "full backup did not restore cleanly into the isolated check"
        return 1
    fi
    # verify-backup.sh wrote a hash-bound .verified marker only after the
    # isolated PG/Redis/media restore passed; do not replace it with a
    # timestamp-only marker.
    python3 "$REMOTE_DIR/backup_verified.py" check "$partial" "$partial/.verified" \
        || { fail "verified marker is not hash-bound"; return 1; }
    mv "$partial" "$target"
    sync -f "$BACKUP_DIR" 2>/dev/null || sync
    local previous=""
    if [ -f .last-full-backup ]; then previous="$(cat .last-full-backup)"; fi
    if [ -n "$previous" ] && [ "$previous" != "$target" ]; then
        printf '%s\n' "$previous" > .previous-full-backup
    fi
    printf '%s\n' "$target" > .last-full-backup
    printf '%s\n' "$target/postgres.dump" > .last-backup
    BACKUP_FILE="$target"
    say "verified full backup: $target ($(du -sh "$target" | cut -f1))"
    return 0
}

backup_db() {
    local target="$BACKUP_DIR/newsblur-$STAMP.dump"
    local partial="$target.partial.$$"
    mkdir -p "$BACKUP_DIR"
    if ! BACKUP_MODE=db bash .r51-capacity-gate.sh "$BACKUP_DIR"; then
        fail "deploy capacity gate refused the database backup"
        return 1
    fi
    if [ -e "$target" ]; then
        fail "database backup target already exists: $target"
        return 1
    fi
    if [ -e "$partial" ]; then
        fail "database backup partial target already exists: $partial"
        return 1
    fi
    if ! docker exec newsblur_db_postgres pg_dump -U newsblur -Fc newsblur > "$partial"; then
        rm -f "$partial"
        fail "pg_dump failed"
        return 1
    fi
    if [ ! -s "$partial" ]; then
        rm -f "$partial"
        fail "pg_dump produced an empty file"
        return 1
    fi
    if ! docker exec -i newsblur_db_postgres pg_restore --list < "$partial" > /dev/null; then
        rm -f "$partial"
        fail "backup did not verify with pg_restore --list"
        return 1
    fi
    mv "$partial" "$target"
    printf '%s\n' "$target" > .last-backup
    say "verified db backup: $target ($(du -h "$target" | cut -f1))"
    BACKUP_FILE="$target"
    return 0
}

restore_config() {
    cp -a ".env.bak-$STAMP" .env
    cp -a "$COMPOSE_FILE.bak-$STAMP" "$COMPOSE_FILE"
    if [ -f "docker-compose.override.yml.bak-$STAMP" ]; then
        mv "docker-compose.override.yml.bak-$STAMP" docker-compose.override.yml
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

pending_counts() {
    # Strict: a missing, truncated, or non-numeric count is not zero.
    python3 -c '
import json
import sys
try:
    data = json.load(sys.stdin)
except Exception:
    sys.exit(1)
if not isinstance(data, dict):
    sys.exit(1)
pending = data.get("pending_count")
unacknowledged = data.get("unacknowledged_count")
if not isinstance(pending, int) or isinstance(pending, bool) or pending < 0:
    sys.exit(1)
if not isinstance(unacknowledged, int) or isinstance(unacknowledged, bool) or unacknowledged < 0:
    sys.exit(1)
if unacknowledged > pending:
    sys.exit(1)
print("%d %d" % (pending, unacknowledged))
'
}

schema_json() {
    local raw
    raw=$(docker compose -f "$COMPOSE_FILE" run --rm -T --no-deps --entrypoint python newsblur_web manage.py migration_audit --schema --json 2>/dev/null) || return 1
    printf '%s' "$raw" | schema_normalize
}

schema_hash() {
    # Hash of the canonical applied set, not the raw command output.
    local payload
    payload=$(schema_json) || return 1
    [ -n "$payload" ] || return 1
    printf '%s' "$payload" | sha256sum | cut -d' ' -f1
}

security_migration_ahead() {
    # $1 = target tag, $2 = current canonical schema JSON. Refuse to run old
    # code after an authentication-boundary migration the target never had.
    # This check is independent of ALLOW_FORWARD_SCHEMA_ROLLBACK.
    local target_json current_json marker
    target_json=$(schema_normalize < "$SCHEMA_DIR/$1.json" 2>/dev/null || true)
    current_json="$2"
    for marker in profile.0005_rotate_secret_tokens; do
        case "$current_json" in
            *"$marker"*)
                case "$target_json" in
                    *"$marker"*) ;;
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
    local target="$1" mode="$2" current target_hash target_json current_json
    current=$(schema_hash) || {
        fail "cannot read the applied migration set; refusing to restart $target"
        return 1
    }
    [ -n "$current" ] || { fail "empty schema result; refusing to restart $target"; return 1; }
    target_json=$(schema_normalize < "$SCHEMA_DIR/$target.json" 2>/dev/null || true)
    if [ -z "$target_json" ]; then
        if [ "$mode" = "auto" ] || [ "$ALLOW_UNKNOWN_SCHEMA_ROLLBACK" != "1" ] || [ -z "$ROLLBACK_REASON" ]; then
            fail "no recorded schema (missing or invalid) for $target; refusing to restart it"
            fail "set ROLLBACK_REASON and ALLOW_UNKNOWN_SCHEMA_ROLLBACK=1 only after checking showmigrations"
            return 1
        fi
        current_json=$(schema_json) || {
            fail "cannot read the current schema; unknown-schema rollback stays refused"
            return 1
        }
        if security_migration_ahead "$target" "$current_json"; then
            fail "the current database has the authentication-boundary migration and $target does not; refusing"
            fail "unknown-schema overrides do not bypass the authentication check"
            return 1
        fi
        say "ALLOW_UNKNOWN_SCHEMA_ROLLBACK=1 with a written reason: compatibility unknown, auth boundary checked"
        return 0
    fi
    target_hash=$(printf '%s' "$target_json" | sha256sum | cut -d' ' -f1)
    if [ "$current" = "$target_hash" ]; then
        return 0
    fi
    current_json=$(schema_json) || {
        fail "cannot read the current schema; refusing the old image"
        return 1
    }
    if security_migration_ahead "$target" "$current_json"; then
        fail "an authentication-boundary migration was applied after $target; refusing to restart it"
        fail "use a forward fix; this is not overridable by the generic forward-schema flag"
        return 1
    fi
    if [ "$mode" = "auto" ]; then
        fail "database schema changed after $target; automatic recovery refuses the old image"
        fail "leave the new image in place and fix forward, or run a manual rollback with a written reason"
        return 1
    fi
    if [ "$ALLOW_FORWARD_SCHEMA_ROLLBACK" != "1" ] || [ -z "$ROLLBACK_REASON" ]; then
        fail "database schema is ahead of $target; refusing the old image"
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
    local target="$1" expected actual
    expected="$IMAGE_REPO:$target"
    actual=$(docker inspect -f '{{.Config.Image}}' newsblur_web 2>/dev/null || true)
    expected_id=$(docker image inspect -f '{{.Id}}' "$expected" 2>/dev/null || true)
    actual_id=$(docker inspect -f '{{.Image}}' newsblur_web 2>/dev/null || true)
    if [ "$actual" != "$expected" ] || [ -z "$expected_id" ] || [ "$actual_id" != "$expected_id" ]; then
        fail "recovery verification: running '$actual' ($actual_id), expected '$expected' ($expected_id)"
        return 1
    fi
    if ! wait_for_health; then
        fail "recovery verification: the previous image is not healthy"
        return 1
    fi
    say "recovery verified: $expected is running and healthy"
    return 0
}

bring_back_previous() {
    local target="$1" mode="${2:-auto}"
    if ! rollback_is_compatible "$target" "$mode"; then
        return 1
    fi
    restore_config
    if ! docker compose -f "$COMPOSE_FILE" up -d; then
        fail "the previous image did not come back cleanly; inspect: docker compose -f $COMPOSE_FILE ps"
        return 1
    fi
    verify_recovered "$target"
}

http_code() {
    # $1 = path, accepts 200 only for health endpoints; /welcome also answers 301/302
    curl -s -o /dev/null -w '%{http_code}' -H "Host: $HC_HOST" "http://127.0.0.1:8080$1" || true
}

wait_for_health() {
    local status="" code wcode i
    for i in $(seq 1 40); do
        status=$(docker inspect -f '{{.State.Health.Status}}' newsblur_web 2>/dev/null || echo missing)
        [ "$status" = "healthy" ] && break
        sleep 3
    done
    say "container liveness: ${status:-unknown}"
    [ "$status" = "healthy" ] || return 1

    code=$(http_code /_health/ready)
    if [ "$code" = "404" ]; then
        say "readiness endpoint absent in this image; falling back to /welcome"
        code=$(http_code /welcome)
        case "$code" in 200|301|302) ;; *) say "readiness -> $code"; return 1 ;; esac
    elif [ "$code" != "200" ]; then
        say "readiness -> $code"
        return 1
    fi
    say "readiness -> $code"

    wcode="000"
    for i in $(seq 1 60); do
        wcode=$(http_code /_health/worker)
        [ "$wcode" = "200" ] && break
        [ "$wcode" = "404" ] && break
        sleep 3
    done
    if [ "$wcode" = "404" ]; then
        say "worker endpoint absent in this image; skipped"
    else
        say "worker heartbeat -> $wcode"
        [ "$wcode" = "200" ] || return 1
    fi
    return 0
}

record_schema() {
    local tag="$1" payload
    payload=$(schema_json || true)
    case "$payload" in
        *'"applied"'*|*'"migrations"'*) ;;
        *) say "WARNING: could not record the applied migration set for $tag"; return 1 ;;
    esac
    [ -n "$payload" ] || { say "WARNING: empty schema record for $tag"; return 1; }
    mkdir -p "$SCHEMA_DIR"
    printf '%s\n' "$payload" > "$SCHEMA_DIR/$tag.json"
    printf '%s' "$payload" | sha256sum | cut -d' ' -f1 > "$SCHEMA_DIR/$tag.sha256"
}

do_deploy() {
    local TAG="$TARGET_TAG" IMAGE PREV PREVIOUS IRREVERSIBLE=0 PENDING=0 MAINTENANCE=0 AUDIT_JSON=""
    IMAGE="$IMAGE_REPO:$TAG"
    [ -n "$TAG" ] || { fail "deploy needs a tag"; exit 1; }

    acquire_lock

    say "deploying $IMAGE"
    docker image inspect "$IMAGE" > /dev/null || { fail "image $IMAGE is missing on the host"; exit 1; }
    if [ "$CANDIDATE_IMAGE_BYTES" = "0" ]; then
        CANDIDATE_IMAGE_BYTES="$(docker image inspect -f '{{.Size}}' "$IMAGE" 2>/dev/null || echo 0)"
        case "$CANDIDATE_IMAGE_BYTES" in ''|*[!0-9]*) CANDIDATE_IMAGE_BYTES=0 ;; esac
    fi
    [ "$CANDIDATE_IMAGE_BYTES" -gt 0 ] || { fail "candidate image size is unknown; refusing to deploy"; exit 1; }
    [ -f .env ] || { fail ".env is missing"; exit 1; }
    docker inspect -f '{{.State.Running}}' newsblur_db_postgres 2>/dev/null | grep -q true \
        || { fail "newsblur_db_postgres is not running"; exit 1; }
    docker compose -f .docker-compose.yml.new config -q \
        || { fail "deploy/docker-compose.prod.yml does not validate against .env"; exit 1; }

    PREV=$(state_get current_tag)
    if [ -z "$PREV" ]; then
        PREV=$(grep -E '^RSSNEWS_IMAGE=' .env 2>/dev/null | cut -d= -f2- | sed 's/.*://' || true)
    fi
    PREVIOUS=$(state_get previous_tag)
    write_state "preflight" "${PREV:-}" "${PREVIOUS:-}" "$TAG"
    say "current: ${PREV:-<bind-mount stack>}  candidate: $TAG  previous: ${PREVIOUS:-<none>}"

    # 1. Verified backup before anything is rewritten.
    write_state "backup" "${PREV:-}" "${PREVIOUS:-}" "$TAG"
    if [ "$BACKUP_MODE" = "db" ]; then
        BACKUP_OK=0
        backup_db || BACKUP_OK=$?
    else
        BACKUP_OK=0
        backup_full || BACKUP_OK=$?
    fi
    if [ "$BACKUP_OK" != "0" ]; then
        write_state "backup_failed" "${PREV:-}" "${PREVIOUS:-}" "$TAG" "nothing was changed mode=$BACKUP_MODE"
        exit 1
    fi

    # 2. Snapshot the two files this deploy rewrites.
    cp -a .env ".env.bak-$STAMP"
    cp -a "$COMPOSE_FILE" "$COMPOSE_FILE.bak-$STAMP"
    if [ -f docker-compose.override.yml ]; then
        mv docker-compose.override.yml "docker-compose.override.yml.bak-$STAMP"
        say "disabled docker-compose.override.yml (kept as .bak-$STAMP)"
    fi
    mv .docker-compose.yml.new "$COMPOSE_FILE"
    printf '%s\n' "$TAG" > .candidate-tag

    if grep -qE '^RSSNEWS_IMAGE=' .env; then
        sed -i "s|^RSSNEWS_IMAGE=.*|RSSNEWS_IMAGE=$IMAGE|" .env
    else
        printf 'RSSNEWS_IMAGE=%s\n' "$IMAGE" >> .env
    fi
    if ! grep -qE '^HEALTHCHECK_HOST=' .env; then
        HC=$(sed -n 's|^NEWSBLUR_URL=[a-z]*://\([^/:]*\).*|\1|p' .env | tail -1)
        printf 'HEALTHCHECK_HOST=%s\n' "${HC:-localhost}" >> .env
    fi
    HC_HOST=$(sed -n 's/^HEALTHCHECK_HOST=//p' .env | tail -1)
    HC_HOST=${HC_HOST:-localhost}
    say "RSSNEWS_IMAGE=$IMAGE (Host header: $HC_HOST)"

    # 3. Refuse unacknowledged irreversible migrations before touching the schema.
    write_state "migrating" "${PREV:-}" "${PREVIOUS:-}" "$TAG"
    if ! AUDIT_JSON=$(docker compose -f "$COMPOSE_FILE" run --rm -T --no-deps --entrypoint python newsblur_web manage.py migration_audit --pending --json 2>/dev/null); then
        fail "could not audit pending migrations"
        bring_back_previous "${PREV:-}" auto || true
        write_state "migration_failed" "${PREV:-}" "${PREVIOUS:-}" "$TAG" "migration audit failed"
        exit 1
    fi
    if ! PENDING_COUNTS=$(printf '%s' "$AUDIT_JSON" | pending_counts); then
        fail "could not parse the pending migration audit; refusing to change the schema"
        exit 1
    fi
    read -r PENDING IRREVERSIBLE <<< "$PENDING_COUNTS"
    if [ "$IRREVERSIBLE" != "0" ]; then
        printf '%s\n' "$AUDIT_JSON"
        if [ "$ALLOW_IRREVERSIBLE_MIGRATIONS" != "1" ]; then
            fail "$IRREVERSIBLE pending migration(s) destroy data and are not acknowledged"
            fail "review the plan above, then re-run with ALLOW_IRREVERSIBLE_MIGRATIONS=1"
            fail "backup kept at: ${BACKUP_FILE:-none}"
            bring_back_previous "${PREV:-}" auto || true
            write_state "aborted_irreversible" "${PREV:-}" "${PREVIOUS:-}" "$TAG" "backup=${BACKUP_FILE:-none}"
            exit 1
        fi
        say "ALLOW_IRREVERSIBLE_MIGRATIONS=1: applying $IRREVERSIBLE acknowledged migration(s)"
    fi

    if [ "$PENDING" != "0" ]; then
        say "$PENDING pending migration(s): stopping web and workers before touching the schema"
        if ! docker compose -f "$COMPOSE_FILE" stop newsblur_web; then
            fail "could not enter maintenance mode; no migration was attempted"
            bring_back_previous "${PREV:-}" auto || true
            write_state "migration_failed" "${PREV:-}" "${PREVIOUS:-}" "$TAG" "backup=${BACKUP_FILE:-none} maintenance_failed=yes"
            exit 1
        fi
        MAINTENANCE=1
        write_state "migrating" "${PREV:-}" "${PREVIOUS:-}" "$TAG" "backup=${BACKUP_FILE:-none} maintenance=stopped pending=$PENDING"
    fi

    SCHEMA_BEFORE=$(schema_hash || true)
    if ! docker compose -f "$COMPOSE_FILE" run --rm -T --no-deps --entrypoint python newsblur_web manage.py migrate --noinput < /dev/null; then
        SCHEMA_AFTER=$(schema_hash || true)
        if [ "$MAINTENANCE" = "1" ]; then
            fail "migration failed; web and workers are stopped, so no incompatible old process is serving"
        else
            fail "migration failed; no schema-changing migration was pending, so the old container may still serve"
        fi
        fail "the database was NOT restored"
        fail "each Django migration is atomic on PostgreSQL, but earlier ones in this run may be applied"
        fail "inspect: docker compose -f $COMPOSE_FILE exec -T newsblur_web python manage.py showmigrations"
        fail "verified backup: ${BACKUP_FILE:-none} (manual restore only, see docs/DEPLOYMENT.md)"
        if [ -z "$SCHEMA_BEFORE" ] || [ -z "$SCHEMA_AFTER" ] || [ "$SCHEMA_BEFORE" != "$SCHEMA_AFTER" ]; then
            fail "the applied migration set changed or is unreadable; refusing automatic recovery"
            write_state "migration_failed_schema_changed" "${PREV:-}" "${PREVIOUS:-}" "$TAG" "backup=${BACKUP_FILE:-none} schema_changed=yes maintenance=${MAINTENANCE}"
            exit 1
        fi
        if bring_back_previous "${PREV:-}" auto; then
            write_state "migration_failed" "${PREV:-}" "${PREVIOUS:-}" "$TAG" "backup=${BACKUP_FILE:-none} schema_changed=no"
        else
            write_state "migration_failed_rollback_refused" "${PREV:-}" "${PREVIOUS:-}" "$TAG" "backup=${BACKUP_FILE:-none} schema_changed=no"
        fi
        exit 1
    fi
    record_schema "$TAG"

    # 4. Swap the containers.
    write_state "swapping" "${PREV:-}" "${PREVIOUS:-}" "$TAG"
    if ! docker compose -f "$COMPOSE_FILE" up -d; then
        fail "docker compose up -d failed; checking whether the previous image is safe to restore"
        if bring_back_previous "${PREV:-}" auto; then
            write_state "start_failed" "${PREV:-}" "${PREVIOUS:-}" "$TAG" "backup=${BACKUP_FILE:-none}"
        else
            write_state "start_failed_rollback_refused" "${PREV:-}" "${PREVIOUS:-}" "$TAG" "backup=${BACKUP_FILE:-none}"
        fi
        exit 1
    fi

    # 5. Liveness, readiness (postgres + redis) and the celery heartbeat.
    write_state "health_checking" "${PREV:-}" "${PREVIOUS:-}" "$TAG"
    if ! wait_for_health; then
        fail "health gate failed; checking whether the previous image is safe to restore"
        if bring_back_previous "${PREV:-}" auto; then
            write_state "rolled_back" "${PREV:-}" "${PREVIOUS:-}" "$TAG" "backup=${BACKUP_FILE:-none}"
        else
            write_state "health_failed_rollback_refused" "${PREV:-}" "${PREVIOUS:-}" "$TAG" "backup=${BACKUP_FILE:-none}"
        fi
        exit 1
    fi

    printf '%s\n' "$TAG" > .last-good-tag
    if [ -n "$PREV" ] && [ "$PREV" != "$TAG" ]; then
        printf '%s\n' "$PREV" > .previous-good-tag
    fi
    rm -f .candidate-tag
    printf '%s\n' "$STAMP" > .last-deploy-stamp
    write_state "succeeded" "$TAG" "${PREV:-}" "$TAG" "backup=${BACKUP_FILE:-none}"
    say "deployed $TAG (previous: ${PREV:-none})"
}

do_rollback() {
    local CURRENT TARGET CURRENT_SCHEMA TARGET_SCHEMA
    acquire_lock
    CURRENT=$(state_get current_tag)
    [ -n "$CURRENT" ] || CURRENT=$(cat .last-good-tag 2>/dev/null || true)
    TARGET="$TARGET_TAG"
    if [ -z "$TARGET" ]; then
        TARGET=$(state_get previous_tag)
        [ -n "$TARGET" ] || TARGET=$(cat .previous-good-tag 2>/dev/null || true)
    fi
    [ -n "$TARGET" ] || { fail "no rollback target: pass a tag or set .previous-good-tag"; exit 1; }
    [ "$TARGET" != "$CURRENT" ] || { fail "already running $TARGET"; exit 1; }
    docker image inspect "$IMAGE_REPO:$TARGET" > /dev/null || { fail "image $IMAGE_REPO:$TARGET is missing"; exit 1; }
    if [ "$CANDIDATE_IMAGE_BYTES" = "0" ]; then
        CANDIDATE_IMAGE_BYTES="$(docker image inspect -f '{{.Size}}' "$IMAGE_REPO:$TARGET" 2>/dev/null || echo 0)"
        case "$CANDIDATE_IMAGE_BYTES" in ''|*[!0-9]*) CANDIDATE_IMAGE_BYTES=0 ;; esac
    fi
    [ "$CANDIDATE_IMAGE_BYTES" -gt 0 ] || { fail "rollback image size is unknown"; exit 1; }

    if ! rollback_is_compatible "$TARGET" manual; then
        exit 1
    fi

    BACKUP_OK=0
    if [ "$BACKUP_MODE" = "db" ]; then
        backup_db || BACKUP_OK=$?
    else
        backup_full || BACKUP_OK=$?
    fi
    if [ "$BACKUP_OK" != "0" ]; then
        fail "backup failed; rollback was not attempted"
        exit 1
    fi
    cp -a .env ".env.rollback-$STAMP"
    cp -a "$COMPOSE_FILE" "$COMPOSE_FILE.rollback-$STAMP"
    sed -i "s|^RSSNEWS_IMAGE=.*|RSSNEWS_IMAGE=$IMAGE_REPO:$TARGET|" .env
    HC_HOST=$(sed -n 's/^HEALTHCHECK_HOST=//p' .env | tail -1)
    HC_HOST=${HC_HOST:-localhost}
    say "switching $CURRENT -> $TARGET"
    write_state "rollback_swapping" "$CURRENT" "$TARGET" "$TARGET" "backup=${BACKUP_FILE:-none}"

    if ! docker compose -f "$COMPOSE_FILE" up -d; then
        fail "rollback container start failed; restoring $CURRENT"
        cp -a ".env.rollback-$STAMP" .env
        cp -a "$COMPOSE_FILE.rollback-$STAMP" "$COMPOSE_FILE"
        docker compose -f "$COMPOSE_FILE" up -d || true
        write_state "rollback_failed" "$CURRENT" "$TARGET" "$TARGET"
        exit 1
    fi
    if ! wait_for_health; then
        fail "rollback health gate failed; restoring $CURRENT"
        cp -a ".env.rollback-$STAMP" .env
        cp -a "$COMPOSE_FILE.rollback-$STAMP" "$COMPOSE_FILE"
        docker compose -f "$COMPOSE_FILE" up -d || true
        write_state "rollback_failed" "$CURRENT" "$TARGET" "$TARGET"
        exit 1
    fi

    printf '%s\n' "$TARGET" > .last-good-tag
    printf '%s\n' "$CURRENT" > .previous-good-tag
    write_state "rolled_back" "$TARGET" "$CURRENT" "$TARGET" "backup=${BACKUP_FILE:-none}"
    say "rolled back to $TARGET (was $CURRENT)"
}

case "$MODE" in
    deploy)   do_deploy ;;
    rollback) do_rollback ;;
    *) fail "unknown mode $MODE"; exit 1 ;;
esac
