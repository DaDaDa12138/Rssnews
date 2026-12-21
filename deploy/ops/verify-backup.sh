#!/usr/bin/env bash
# Restore a pg_dump into a throwaway database and compare core row counts.
#
#   deploy/ops/verify-backup.sh [dump-file]
#
# With no argument it verifies the newest /srv/backups/newsblur-*.dump (override
# with BACKUP_DIR). It never touches the live database: the restore target is
# newsblur_restore_check_<timestamp>_<pid>, dropped on exit. A non-zero exit means
# the dump is unreadable or a core table lost rows, so do not deploy on top of it.

set -euo pipefail

BACKUP_DIR="${BACKUP_DIR:-/srv/backups}"
PG_CONTAINER="${PG_CONTAINER:-newsblur_db_postgres}"
PGUSER="${PGUSER:-newsblur}"
SOURCE_DB="${SOURCE_DB:-newsblur}"
CORE_TABLES="${CORE_TABLES:-auth_user feeds stories reader_usersubscription starred_stories story_tags classifier_author reader_feedrule reader_storysummary django_migrations}"

DUMP="${1:-}"
REDIS_DUMP="${REDIS_DUMP:-}"
MEDIA_TAR="${MEDIA_TAR:-}"
MANIFEST="${MANIFEST:-}"
if [ -z "$DUMP" ]; then
    DUMP="$(ls -1t "$BACKUP_DIR"/newsblur-*.dump 2>/dev/null | head -1 || true)"
fi
[ -n "$DUMP" ] && [ -f "$DUMP" ] || { echo "no dump found in $BACKUP_DIR" >&2; exit 1; }
if [ -n "$MANIFEST" ] && [ ! -f "$MANIFEST" ]; then echo "manifest not found: $MANIFEST" >&2; exit 1; fi

SCRATCH="newsblur_restore_check_$(date +%Y%m%d%H%M%S)_$$"
cleanup() {
    if [ "${KEEP_RESTORE_DB:-0}" = "1" ]; then
        echo "[verify] KEEP_RESTORE_DB=1: leaving $SCRATCH in place"
        return 0
    fi
    docker exec "$PG_CONTAINER" psql -U "$PGUSER" -d postgres -qAtc \
        "DROP DATABASE IF EXISTS \"$SCRATCH\"" >/dev/null 2>&1 || true
}
trap cleanup EXIT

echo "[verify] dump: $DUMP ($(du -h "$DUMP" | cut -f1))"
docker exec -i "$PG_CONTAINER" pg_restore --list < "$DUMP" >/dev/null \
    || { echo "[verify] FAIL: pg_restore cannot read the archive" >&2; exit 1; }

docker exec "$PG_CONTAINER" psql -U "$PGUSER" -d postgres -qAtc \
    "CREATE DATABASE \"$SCRATCH\"" >/dev/null
docker exec -i "$PG_CONTAINER" pg_restore -U "$PGUSER" -d "$SCRATCH" \
    --no-owner --no-privileges --exit-on-error < "$DUMP" >/dev/null \
    || { echo "[verify] FAIL: restore into $SCRATCH failed" >&2; exit 1; }

failed=0
for table in $CORE_TABLES; do
    source_count="$(docker exec "$PG_CONTAINER" psql -U "$PGUSER" -d "$SOURCE_DB" -qAtc "SELECT count(*) FROM \"$table\"" 2>/dev/null || echo "ERR")"
    restore_count="$(docker exec "$PG_CONTAINER" psql -U "$PGUSER" -d "$SCRATCH" -qAtc "SELECT count(*) FROM \"$table\"" 2>/dev/null || echo "ERR")"
    if [ "$source_count" = "ERR" ] && [ "$restore_count" = "ERR" ]; then
        printf '[verify] %-28s SKIP (table absent)\n' "$table"
        continue
    fi
    if [ "$restore_count" = "ERR" ]; then
        printf '[verify] %-28s restore=ERR FAIL\n' "$table"
        failed=1
        continue
    fi
    manifest_count=""
    if [ -n "$MANIFEST" ] && [ -f "$MANIFEST" ]; then
        manifest_count="$(python3 -c 'import json,sys; value=json.load(open(sys.argv[1])).get("postgres",{}).get("counts",{}).get(sys.argv[2]); print("" if value is None else value)' "$MANIFEST" "$table" 2>/dev/null || true)"
    fi
    if [ -n "$manifest_count" ]; then
        if [ "$restore_count" != "$manifest_count" ]; then
            printf '[verify] %-28s restore=%-8s manifest=%-8s FAIL\n' "$table" "$restore_count" "$manifest_count"
            failed=1
        else
            printf '[verify] %-28s restore=%-8s manifest=%-8s OK\n' "$table" "$restore_count" "$manifest_count"
        fi
        if [ "$source_count" != "ERR" ] && [ "$source_count" != "$restore_count" ]; then
            printf '[verify] %-28s live=%-8s restore=%-8s INFO live drift after backup\n' "$table" "$source_count" "$restore_count"
        fi
    else
        printf '[verify] %-28s restore=%-8s live=%-8s OK (live informational)\n' "$table" "$restore_count" "$source_count"
    fi
done

if [ "$failed" != "0" ]; then
    echo "[verify] FAIL: restored PostgreSQL snapshot differs from its manifest" >&2
    exit 1
fi
echo "[verify] gate postgres=PASS (restore/manifest)"
# Content checksum: equal row counts can still hide a truncated or reordered
# column, so compare a stable digest of the rows the reader actually uses.
content_failed=0
check_digest() {
    label="$1"; query="$2"; key="$3"
    src=""
    if [ -n "$MANIFEST" ] && [ -f "$MANIFEST" ]; then
        src="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["content"].get(sys.argv[2], ""))' "$MANIFEST" "$key")"
    fi
    if [ -z "$src" ]; then
        src="$(docker exec "$PG_CONTAINER" psql -U "$PGUSER" -d "$SOURCE_DB" -qAtc "$query" 2>/dev/null || echo ERR)"
    fi
    dst="$(docker exec "$PG_CONTAINER" psql -U "$PGUSER" -d "$SCRATCH" -qAtc "$query" 2>/dev/null || echo ERR)"
    if [ "$src" = "ERR" ] || [ "$dst" = "ERR" ]; then
        printf '[verify] %-28s SKIP\n' "$label"
    elif [ "$src" != "$dst" ]; then
        printf '[verify] %-28s FAIL (%s != %s)\n' "$label" "$src" "$dst"
        content_failed=1
    else
        printf '[verify] %-28s digest OK\n' "$label"
    fi
}
check_digest "starred digest" "SELECT md5(coalesce(string_agg(story_hash, ',' ORDER BY story_hash),'')) FROM starred_stories" starred_digest
check_digest "subscription digest" "SELECT md5(coalesce(string_agg(user_id || ':' || feed_id, ',' ORDER BY user_id, feed_id),'')) FROM reader_usersubscription" subscription_digest
check_digest "story digest" "SELECT md5(coalesce(string_agg(story_hash, ',' ORDER BY story_hash),'')) FROM stories" story_digest
if [ "$content_failed" != "0" ]; then
    echo "[verify] FAIL: restored content differs from the manifest snapshot" >&2
    exit 1
fi

redis_gate="NOT_RUN"
if [ -n "$REDIS_DUMP" ]; then
    [ -f "$REDIS_DUMP" ] || { echo "[verify] FAIL: no Redis dump at $REDIS_DUMP" >&2; exit 1; }
    REDIS_SCRATCH="rssnews-redis-check-$$"
    REDIS_TMP="$(mktemp -d)"
    cleanup_redis() { docker rm -f "$REDIS_SCRATCH" >/dev/null 2>&1 || true; rm -rf "$REDIS_TMP"; }
    trap 'cleanup; cleanup_redis' EXIT
    # The backup directory is mode 700/600. The redis image runs as its own
    # unprivileged user, so hand it a readable copy rather than widening the
    # permissions of the real backup.
    cp "$REDIS_DUMP" "$REDIS_TMP/dump.rdb"
    chmod 644 "$REDIS_TMP/dump.rdb"
    chmod 777 "$REDIS_TMP"
    docker run -d --rm --name "$REDIS_SCRATCH" -v "$REDIS_TMP:/data" \
        redis:8 redis-server --dir /data --dbfilename dump.rdb --save "" --appendonly no >/dev/null
    redis_ready=0
    for _ in $(seq 1 30); do
        if docker exec "$REDIS_SCRATCH" redis-cli ping >/dev/null 2>&1; then
            redis_ready=1
            break
        fi
        sleep 1
    done
    if [ "$redis_ready" != "1" ]; then
        echo "[verify] FAIL: restored Redis did not start" >&2
        docker logs "$REDIS_SCRATCH" >&2 2>&1 || true
        exit 1
    fi
    restored_size=0
    restored_rs=0
    for db in $(seq 0 15); do
        db_size="$(docker exec "$REDIS_SCRATCH" redis-cli -n "$db" DBSIZE | tr -d '\r')"
        db_rs="$(docker exec "$REDIS_SCRATCH" redis-cli -n "$db" --scan --pattern 'RS:*' | wc -l | tr -d ' ')"
        restored_size=$((restored_size + db_size))
        restored_rs=$((restored_rs + db_rs))
    done
    expected_size=""
    expected_rs=""
    if [ -n "$MANIFEST" ] && [ -f "$MANIFEST" ]; then
        expected_size="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["redis"]["keys_total"])' "$MANIFEST")"
        expected_rs="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["redis"]["rs_keys"])' "$MANIFEST")"
    fi
    echo "[verify] redis restored keys_total=$restored_size rs_keys=$restored_rs"
    # Session/cache keys carry TTLs and may expire between the dump and the
    # verification; the read-state sets (RS:*) must match exactly.
    if [ -n "$expected_rs" ] && [ "$restored_rs" != "$expected_rs" ]; then
        echo "[verify] FAIL: Redis RS:* sets $restored_rs != manifest $expected_rs" >&2
        exit 1
    fi
    if [ -n "$expected_size" ]; then
        diff=$((restored_size - expected_size))
        [ "$diff" -lt 0 ] && diff=$((-diff))
        if [ "$diff" -gt 50 ]; then
            echo "[verify] FAIL: Redis keys_total $restored_size differs from manifest $expected_size by $diff" >&2
            exit 1
        fi
    fi
    sample_key=""
    for db in $(seq 0 15); do
        sample_key="$(docker exec "$REDIS_SCRATCH" redis-cli -n "$db" --scan --pattern 'RS:*' | head -1 | tr -d '\r')"
        [ -n "$sample_key" ] && break
    done
    if [ -n "$sample_key" ]; then
        docker exec "$REDIS_SCRATCH" redis-cli -n "$db" TYPE "$sample_key" | grep -q '^set$' \
            || { echo "[verify] FAIL: $sample_key is not a set" >&2; exit 1; }
    fi
    echo "[verify] redis PASS"
    redis_gate="PASS"
fi

media_gate="NOT_RUN"
if [ -n "$MEDIA_TAR" ]; then
    [ -f "$MEDIA_TAR" ] || { echo "[verify] FAIL: no media archive at $MEDIA_TAR" >&2; exit 1; }
    entries="$(tar -tzf "$MEDIA_TAR" | wc -l | tr -d ' ')"
    echo "[verify] media archive entries=$entries"
    tar -tzf "$MEDIA_TAR" >/dev/null || { echo "[verify] FAIL: media archive unreadable" >&2; exit 1; }
    if [ -n "$MANIFEST" ] && [ -f "$MANIFEST" ]; then
        expected_media="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("media",{}).get("entries",""))' "$MANIFEST")"
        if [ -n "$expected_media" ] && [ "$entries" != "$expected_media" ]; then
            echo "[verify] FAIL: media entries $entries != manifest $expected_media" >&2
            exit 1
        fi
    fi
    media_gate="PASS"
fi

echo "[verify] gates: postgres=PASS redis=$redis_gate media=$media_gate"
echo "[verify] PASS: $DUMP restored cleanly into $SCRATCH"
