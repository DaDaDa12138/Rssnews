#!/usr/bin/env bash
# Run the R41 replay command inside the exact shipped image, with one clean
# database and isolated Redis port per mode. No production host or data.
set -euo pipefail
IMAGE="${1:?usage: replay-same-oci.sh IMAGE_TAG [OUT_DIR]}"
OUT_DIR="${2:-r45-evidence/replay}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
mkdir -p "$OUT_DIR"
PG_CONTAINER="${PG_CONTAINER:-rssnews_test-test_db-1}"
for spec in "python:6379:r41_replay_python" "rust_first:6381:r41_replay_rust_first"; do
    mode="${spec%%:*}"; rest="${spec#*:}"; port="${rest%%:*}"; db="${rest#*:}"
    docker exec "$PG_CONTAINER" psql -U rssnews -d postgres -v ON_ERROR_STOP=1 -c "DROP DATABASE IF EXISTS $db" >/dev/null
    docker exec "$PG_CONTAINER" psql -U rssnews -d postgres -v ON_ERROR_STOP=1 -c "CREATE DATABASE $db OWNER rssnews" >/dev/null
    docker run --rm --network host \
        -v "$ROOT/tests/fixtures/r41:/fixtures:ro" -v "$ROOT/$OUT_DIR:/out" \
        -e R41_REPLAY=1 -e R02_TEST_ISOLATION=1 \
        -e POSTGRES_HOST=127.0.0.1 -e POSTGRES_PORT=55432 \
        -e POSTGRES_USER="${POSTGRES_USER:-rssnews}" -e POSTGRES_PASSWORD="${POSTGRES_PASSWORD:-rssnews-test-only}" \
        -e POSTGRES_DB="$db" -e R02_TEST_DB_NAME="$db" \
        -e REDIS_HOST=127.0.0.1 -e REDIS_PORT="$port" -e R41_REPLAY_REDIS_PORT="$port" \
        -e RSSNEWS_FEED_PARSER_MODE="$mode" \
        -e RSSNEWS_FEED_PARSER_BINARY=/srv/newsblur/rust/target/release/feed_core \
        -e RSSNEWS_FEED_PARSER_ALLOWLIST= \
        -w /srv/newsblur "$IMAGE" \
        sh -lc "/venv/bin/python manage.py migrate --settings=newsblur_web.settings_test --noinput >/tmp/migrate.log && /venv/bin/python manage.py replay_feed_ingest --settings=newsblur_web.settings_test --feed-file /fixtures/replay_atom.xml --feed-file /fixtures/replay_rss.xml --feed-file /fixtures/replay_dtd.xml --update-file /fixtures/replay_rss_update.xml --mode $mode --address http://93.184.216.34/r45-replay --output /out/$mode.json" \
        > "$OUT_DIR/$mode.run.log" 2>&1
    echo "$mode complete"
done
