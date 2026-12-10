#!/usr/bin/env bash
# Disposable integration environment for R02.1.
#
#   deploy/ops/test-env.sh up        build (if needed), start, migrate, stamp identity
#   deploy/ops/test-env.sh verify    prove the app is on the test stores, not dev
#   deploy/ops/test-env.sh test ...  verify, then run manage.py test inside the env
#   deploy/ops/test-env.sh run ...   verify, then run an arbitrary command
#   deploy/ops/test-env.sh ps|logs|down
#   deploy/ops/test-env.sh identity  print the store identities of dev and test
#
# Isolation is proven, not assumed: the script compares the PostgreSQL
# system_identifier and the Redis run_id of the development and test instances
# before it lets anything run. `down` removes only the rssnews_test project's
# own containers and volumes.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"

COMPOSE=(docker compose -p rssnews_test -f deploy/docker-compose.test.yml)
TOKEN_FILE="$ROOT/.r02-test-env"
IMAGE="${RSSNEWS_TEST_IMAGE:-rssnews/web:r02.1-test}"
DEV_PG="${DEV_PG_CONTAINER:-newsblur_db_postgres}"
DEV_REDIS="${DEV_REDIS_CONTAINER:-newsblur_db_redis}"

die() { echo "test-env: $*" >&2; exit 1; }

token() {
    if [[ ! -f "$TOKEN_FILE" ]]; then
        umask 077
        openssl rand -hex 16 > "$TOKEN_FILE"
    fi
    chmod 600 "$TOKEN_FILE"
    cat "$TOKEN_FILE"
}

compose() { "${COMPOSE[@]}" "$@"; }

pg_system_id() { # $1 = container
    docker exec "$1" psql -U newsblur -d newsblur -Atqc \
        "SELECT system_identifier FROM pg_control_system()" 2>/dev/null || true
}

test_pg_system_id() {
    docker exec rssnews_test-test_db-1 psql -U rssnews -d rssnews_test -Atqc \
        "SELECT system_identifier FROM pg_control_system()" 2>/dev/null || true
}

redis_run_id() { # $1 = container, $2 = port (the dev instance listens on 6579)
    docker exec "$1" redis-cli -p "${2:-6379}" INFO server 2>/dev/null | tr -d '\r' | awk -F: '/^run_id:/{print $2}' || true
}

wait_healthy() {
    local service="$1" tries="${2:-60}"
    for _ in $(seq 1 "$tries"); do
        local status
        status="$(docker inspect -f '{{.State.Health.Status}}' "rssnews_test-${service}-1" 2>/dev/null || true)"
        [[ "$status" == "healthy" ]] && return 0
        sleep 2
    done
    compose ps
    die "$service did not become healthy"
}

build_image() {
    if [[ "${RSSNEWS_TEST_REBUILD:-0}" == "1" ]] || ! docker image inspect "$IMAGE" >/dev/null 2>&1; then
        echo "test-env: building $IMAGE"
        docker build -f docker/app.Dockerfile -t "$IMAGE" .
    fi
}

assert_distinct_stores() {
    local dev_pg test_pg dev_redis test_redis
    dev_pg="$(pg_system_id "$DEV_PG")"
    test_pg="$(test_pg_system_id)"
    if [[ -n "$dev_pg" && -n "$test_pg" && "$dev_pg" == "$test_pg" ]]; then
        die "test PostgreSQL is the development cluster (system_identifier $dev_pg)"
    fi
    dev_redis="$(redis_run_id "$DEV_REDIS" 6579)"
    test_redis="$(redis_run_id rssnews_test-test_redis-1 6379)"
    if [[ -n "$dev_redis" && -n "$test_redis" && "$dev_redis" == "$test_redis" ]]; then
        die "test Redis is the development instance (run_id $dev_redis)"
    fi
    [[ -n "$test_pg" && -n "$test_redis" ]] || die "could not read test store identities"
}

cmd_identity() {
    echo "dev  postgres system_identifier: $(pg_system_id "$DEV_PG")"
    echo "test postgres system_identifier: $(test_pg_system_id)"
    echo "dev  redis run_id: $(redis_run_id "$DEV_REDIS" 6579)"
    echo "test redis run_id: $(redis_run_id rssnews_test-test_redis-1 6379)"
}

cmd_up() {
    "$ROOT/deploy/ops/resource-gate.sh" stack
    exec 8>"${RSSNEWS_HEAVY_LOCK:-/tmp/rssnews-heavy.lock}"
    flock -n 8 || { echo "test-env: another heavy task is running" >&2; return 1; }
    build_image
    export R02_TEST_ENV_TOKEN="$(token)"
    compose up -d test_db test_redis mock_ai mock_receiver
    wait_healthy test_db 60
    wait_healthy test_redis 60
    assert_distinct_stores
    echo "test-env: migrating"
    compose run --rm --entrypoint python test_web manage.py migrate --noinput
    echo "test-env: stamping identity"
    compose run --rm --entrypoint python test_web manage.py test_env_init
    compose up -d test_web test_core_worker test_ai_worker test_beat
    for _ in $(seq 1 60); do
        if curl -fsS -H 'Host: 127.0.0.1' http://127.0.0.1:8091/_health/live >/dev/null 2>&1; then
            break
        fi
        sleep 2
    done
    cmd_verify
    compose ps
}

cmd_verify() {
    export R02_TEST_ENV_TOKEN="$(token)"
    assert_distinct_stores
    compose exec -T test_web python manage.py test_env_verify
}

cmd_test() {
    cmd_verify
    export R02_TEST_ENV_TOKEN="$(token)"
    compose exec -T test_web python manage.py test "$@"
}

cmd_run() {
    cmd_verify
    export R02_TEST_ENV_TOKEN="$(token)"
    compose exec -T test_web "$@"
}

cmd_down() {
    compose down -v --remove-orphans
    rm -f "$TOKEN_FILE"
}

case "${1:-}" in
    up) shift; cmd_up "$@" ;;
    verify) shift; cmd_verify "$@" ;;
    test) shift; cmd_test "$@" ;;
    run) shift; cmd_run "$@" ;;
    ps) compose ps ;;
    logs) shift; compose logs --tail=200 "$@" ;;
    identity) cmd_identity ;;
    down) cmd_down ;;
    *) echo "usage: $0 {up|verify|test|run|ps|logs|identity|down}" >&2; exit 2 ;;
esac
