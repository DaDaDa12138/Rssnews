#!/usr/bin/env bash
# Complete backup: PostgreSQL (custom format), Redis (consistent RDB via SYNC),
# and the media directory, plus a checksummed manifest.
#
#   deploy/ops/backup-all.sh [output-dir]
#
# The Redis dump is produced with `redis-cli --rdb`, which asks the server for a
# consistent snapshot instead of copying appendonlydir while it is being
# rewritten. PostgreSQL uses pg_dump -Fc. Media is copied out of the web
# container, because the production compose file mounts it as a bind directory.
#
# Restore verification is separate: deploy/ops/verify-backup.sh --redis ... --media ...

set -euo pipefail

OUT="${1:-backups/$(date +%Y%m%d-%H%M%S)}"
PG_CONTAINER="${PG_CONTAINER:-newsblur_db_postgres}"
REDIS_CONTAINER="${REDIS_CONTAINER:-newsblur_db_redis}"
WEB_CONTAINER="${WEB_CONTAINER:-newsblur_web}"
PGUSER="${PGUSER:-newsblur}"
PGDATABASE="${PGDATABASE:-newsblur}"
CORE_TABLES="${CORE_TABLES:-auth_user feeds stories reader_usersubscription starred_stories story_tags classifier_author reader_feedrule reader_storysummary django_migrations}"
MEDIA_PATH="${MEDIA_PATH:-/srv/newsblur/media}"
REDIS_PORT="${REDIS_PORT:-6579}"
REDIS_CLI=(redis-cli -p "$REDIS_PORT")

mkdir -p "$OUT"
chmod 700 "$OUT"

echo "[backup] postgres -> $OUT/postgres.dump"
docker exec "$PG_CONTAINER" pg_dump -U "$PGUSER" -Fc "$PGDATABASE" > "$OUT/postgres.dump"
docker exec -i "$PG_CONTAINER" pg_restore --list < "$OUT/postgres.dump" > /dev/null \
    || { echo "[backup] FAIL: pg_dump archive is unreadable" >&2; exit 1; }

echo "[backup] redis -> $OUT/redis.rdb"
docker exec "$REDIS_CONTAINER" "${REDIS_CLI[@]}" --rdb /tmp/rssnews-backup.rdb > /dev/null
docker cp "$REDIS_CONTAINER:/tmp/rssnews-backup.rdb" "$OUT/redis.rdb" > /dev/null
docker exec "$REDIS_CONTAINER" rm -f /tmp/rssnews-backup.rdb > /dev/null

echo "[backup] media -> $OUT/media.tar.gz"
docker exec "$WEB_CONTAINER" test -d "$MEDIA_PATH" \
    || { echo "[backup] FAIL: $MEDIA_PATH missing in $WEB_CONTAINER" >&2; exit 1; }
docker exec "$WEB_CONTAINER" tar -C "$(dirname "$MEDIA_PATH")" -czf /tmp/rssnews-media.tar.gz "$(basename "$MEDIA_PATH")"
docker cp "$WEB_CONTAINER:/tmp/rssnews-media.tar.gz" "$OUT/media.tar.gz" > /dev/null
docker exec "$WEB_CONTAINER" rm -f /tmp/rssnews-media.tar.gz > /dev/null

redis_size=0
redis_keys=0
: > "$OUT/redis-dbs.txt"
for db in $(seq 0 15); do
    db_size="$(docker exec "$REDIS_CONTAINER" "${REDIS_CLI[@]}" -n "$db" DBSIZE | tr -d '\r')"
    db_rs="$(docker exec "$REDIS_CONTAINER" "${REDIS_CLI[@]}" -n "$db" --scan --pattern 'RS:*' | wc -l | tr -d ' ')"
    printf '%s %s %s\n' "$db" "$db_size" "$db_rs" >> "$OUT/redis-dbs.txt"
    redis_size=$((redis_size + db_size))
    redis_keys=$((redis_keys + db_rs))
done
pg_tables="$(docker exec "$PG_CONTAINER" psql -U "$PGUSER" -d "$PGDATABASE" -qAtc \
    "SELECT count(*) FROM information_schema.tables WHERE table_schema='public'")"
media_files="$(tar -tzf "$OUT/media.tar.gz" | wc -l | tr -d ' ')"
# Content digests must describe the dump, not the live database: feed updates
# can add or replace stories while pg_dump and this script are running. Restore
# the dump into a scratch database and compute the digests there so the backup
# manifest and the later restore check compare the same snapshot.
scratch="newsblur_backup_digest_$(date +%Y%m%d%H%M%S)_$$"
cleanup_scratch() {
    docker exec "$PG_CONTAINER" psql -U "$PGUSER" -d postgres -qAtc \
        "DROP DATABASE IF EXISTS \"$scratch\"" >/dev/null 2>&1 || true
}
trap cleanup_scratch EXIT
docker exec "$PG_CONTAINER" psql -U "$PGUSER" -d postgres -qAtc \
    "CREATE DATABASE \"$scratch\"" >/dev/null
docker exec -i "$PG_CONTAINER" pg_restore -U "$PGUSER" -d "$scratch" \
    --no-owner --no-privileges --exit-on-error < "$OUT/postgres.dump" >/dev/null
digest() {
    docker exec "$PG_CONTAINER" psql -U "$PGUSER" -d "$scratch" -qAtc "$1" | tr -d '\r'
}
starred_digest="$(digest "SELECT md5(coalesce(string_agg(story_hash, ',' ORDER BY story_hash),'')) FROM starred_stories")"
subscription_digest="$(digest "SELECT md5(coalesce(string_agg(user_id || ':' || feed_id, ',' ORDER BY user_id, feed_id),'')) FROM reader_usersubscription")"
story_digest="$(digest "SELECT md5(coalesce(string_agg(story_hash, ',' ORDER BY story_hash),'')) FROM stories")"
counts_json="{"
for table in $CORE_TABLES; do
    count="$(docker exec "$PG_CONTAINER" psql -U "$PGUSER" -d "$scratch" -qAtc "SELECT count(*) FROM \"$table\"" 2>/dev/null || echo null)"
    counts_json="$counts_json\"$table\": $count,"
done
counts_json="${counts_json%,}}"
cleanup_scratch
trap - EXIT

cat > "$OUT/manifest.json" <<EOF
{
  "created_at": "$(date -u +%Y-%m-%dT%H:%M:%SZ)",
  "postgres": {"database": "$PGDATABASE", "tables": $pg_tables, "counts": $counts_json},
  "redis": {"keys_total": $redis_size, "rs_keys": $redis_keys, "databases": "redis-dbs.txt"},
  "media": {"path": "$MEDIA_PATH", "entries": $media_files},
  "content": {
    "starred_digest": "$starred_digest",
    "subscription_digest": "$subscription_digest",
    "story_digest": "$story_digest"
  }
}
EOF

(cd "$OUT" && sha256sum postgres.dump redis.rdb media.tar.gz manifest.json redis-dbs.txt > SHA256SUMS)
chmod 600 "$OUT"/*

echo "[backup] postgres tables=$pg_tables redis keys_total=$redis_size rs_keys=$redis_keys media entries=$media_files"
echo "[backup] PASS: $OUT"
