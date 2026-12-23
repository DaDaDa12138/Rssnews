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
CORE_TABLES="${CORE_TABLES:-auth_user feeds stories reader_usersubscription starred_stories story_tags classifier_author reader_feedrule reader_storysummary django_migrations reader_aiproviderattempt}"
MEDIA_PATH="${MEDIA_PATH:-/srv/newsblur/media}"
REDIS_PORT="${REDIS_PORT:-6579}"
REDIS_CLI=(redis-cli -p "$REDIS_PORT")

mkdir -p "$OUT"
chmod 700 "$OUT"

retry() {
    local label="$1"; shift
    local attempt=1
    while [ "$attempt" -le 3 ]; do
        if "$@"; then
            return 0
        fi
        echo "[backup] retry $attempt/3: $label" >&2
        attempt=$((attempt + 1))
        sleep 2
    done
    echo "[backup] FAIL: $label after 3 attempts" >&2
    return 1
}

dump_postgres() {
    docker exec "$PG_CONTAINER" pg_dump -U "$PGUSER" -Fc --serializable-deferrable "$PGDATABASE" > "$OUT/postgres.dump.tmp" || return 1
    docker exec -i "$PG_CONTAINER" pg_restore --list < "$OUT/postgres.dump.tmp" > /dev/null || return 1
    mv "$OUT/postgres.dump.tmp" "$OUT/postgres.dump"
}

dump_redis() {
    docker exec "$REDIS_CONTAINER" "${REDIS_CLI[@]}" --rdb /tmp/rssnews-backup.rdb > /dev/null || return 1
    docker cp "$REDIS_CONTAINER:/tmp/rssnews-backup.rdb" "$OUT/redis.rdb.tmp" > /dev/null || return 1
    docker exec "$REDIS_CONTAINER" rm -f /tmp/rssnews-backup.rdb > /dev/null || true
    mv "$OUT/redis.rdb.tmp" "$OUT/redis.rdb"
}

archive_media() {
    docker exec "$WEB_CONTAINER" test -d "$MEDIA_PATH" || return 1
    docker exec "$WEB_CONTAINER" tar -C "$(dirname "$MEDIA_PATH")" -czf /tmp/rssnews-media.tar.gz "$(basename "$MEDIA_PATH")" || return 1
    docker cp "$WEB_CONTAINER:/tmp/rssnews-media.tar.gz" "$OUT/media.tar.gz.tmp" > /dev/null || return 1
    docker exec "$WEB_CONTAINER" rm -f /tmp/rssnews-media.tar.gz > /dev/null || true
    python3 -c 'import sys,tarfile; t=tarfile.open(sys.argv[1],"r:gz"); [m for m in t]; t.close()' "$OUT/media.tar.gz.tmp" || return 1
    mv "$OUT/media.tar.gz.tmp" "$OUT/media.tar.gz"
}

echo "[backup] postgres -> $OUT/postgres.dump"
retry "postgres snapshot" dump_postgres || { echo "[backup] FAIL: pg_dump archive is unreadable" >&2; exit 1; }

echo "[backup] redis -> $OUT/redis.rdb"
retry "redis snapshot" dump_redis || { echo "[backup] FAIL: redis snapshot failed" >&2; exit 1; }

echo "[backup] media -> $OUT/media.tar.gz"
retry "media archive" archive_media || { echo "[backup] FAIL: $MEDIA_PATH archive failed in $WEB_CONTAINER" >&2; exit 1; }
# Validate the archive before it can become a backup: no absolute/.. paths,
# symlinks/hardlinks/devices, FIFOs or unreadable member bodies.
media_meta="$(python3 - "$OUT/media.tar.gz" <<'PY'
import hashlib, json, posixpath, tarfile, sys, zlib
entries = files = symlinks = total = 0
members = []
with tarfile.open(sys.argv[1], "r:gz") as tf:
    for member in tf:
        entries += 1
        name = member.name
        norm = posixpath.normpath(name)
        if name.startswith("/") or norm in ("..", "") or norm.startswith("../") or "/../" in "/" + name + "/":
            raise SystemExit("unsafe media path: %r" % name)
        if member.issym():
            target = member.linkname
            resolved = posixpath.normpath(posixpath.join(posixpath.dirname(norm), target))
            if target.startswith("/") or resolved in ("..", "") or resolved.startswith("../") or "/../" in "/" + resolved + "/" or resolved == "..":
                raise SystemExit("unsafe media symlink: %r -> %r" % (name, target))
            symlinks += 1
            members.append({"name": norm, "type": "symlink", "target": target})
            continue
        if member.islnk() or member.ischr() or member.isblk() or member.isfifo() or member.isdev():
            raise SystemExit("unsafe media member type: %r" % name)
        if member.isfile():
            files += 1
            stream = tf.extractfile(member)
            if stream is None:
                raise SystemExit("unreadable media file: %r" % name)
            size = 0
            sha = hashlib.sha256()
            crc = 0
            while True:
                chunk = stream.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                sha.update(chunk)
                crc = zlib.crc32(chunk, crc)
            if size != member.size:
                raise SystemExit("short media file: %r" % name)
            total += size
            members.append({"name": norm, "type": "file", "size": size, "sha256": sha.hexdigest(), "crc32": "%08x" % (crc & 0xffffffff)})
print(json.dumps({"entries": entries, "files": files, "symlinks": symlinks, "bytes": total, "members": members}, sort_keys=True))
PY
)"
media_files="$(printf '%s' "$media_meta" | python3 -c 'import json,sys; print(json.load(sys.stdin)["entries"])')"
media_regular_files="$(printf '%s' "$media_meta" | python3 -c 'import json,sys; print(json.load(sys.stdin)["files"])')"
media_symlinks="$(printf '%s' "$media_meta" | python3 -c 'import json,sys; print(json.load(sys.stdin)["symlinks"])')"
media_bytes="$(printf '%s' "$media_meta" | python3 -c 'import json,sys; print(json.load(sys.stdin)["bytes"])')"
printf '%s' "$media_meta" | python3 -c 'import json,sys; d=json.load(sys.stdin); open(sys.argv[1],"w").write(json.dumps({"schema":"newsblur.media_members.v1","members":d["members"]}, sort_keys=True)+"\n")' "$OUT/media-members.json"

# Derive Redis manifest metrics from the frozen RDB, never from live Redis.
# Volatile session/cache keys can expire between the snapshot and the count;
# counting the live server was the R50 manifest race.
redis_metrics_helper=""
for candidate in "${REDIS_METRICS_HELPER:-}" "$(dirname "$0")/redis-rdb-metrics.py" "$(dirname "$0")/.r51-redis-rdb-metrics.py"; do
    if [ -n "$candidate" ] && [ -f "$candidate" ]; then redis_metrics_helper="$candidate"; break; fi
done
if [ -z "$redis_metrics_helper" ]; then
    echo "[backup] FAIL: redis-rdb-metrics.py helper is missing" >&2
    exit 1
fi
redis_metrics_json="$(python3 "$redis_metrics_helper" --rdb "$OUT/redis.rdb")" || {
    echo "[backup] FAIL: could not derive Redis metrics from redis.rdb" >&2
    exit 1
}
printf '%s' "$redis_metrics_json" > "$OUT/redis-dbs.json"
printf '%s' "$redis_metrics_json" | python3 -c '
import json, sys, time
data = json.load(sys.stdin)
out = {"schema": "newsblur.redis_ttl.v1",
       "captured_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
       "records": data.get("ttl_records", [])}
with open(sys.argv[1], "w") as handle:
    json.dump(out, handle, sort_keys=True, separators=(",", ":"))
    handle.write("\n")
' "$OUT/redis-ttl.json"
printf '%s' "$redis_metrics_json" | python3 -c '
import json, sys
data = json.load(sys.stdin)
with open(sys.argv[1], "w") as handle:
    for row in data["dbs"]:
        handle.write("%s %s %s\n" % (row["db"], row["keys"], row["rs_keys"]))
' "$OUT/redis-dbs.txt"
redis_size="$(printf '%s' "$redis_metrics_json" | python3 -c 'import json,sys; print(json.load(sys.stdin)["keys_total"])')"
redis_keys="$(printf '%s' "$redis_metrics_json" | python3 -c 'import json,sys; print(json.load(sys.stdin)["rs_keys"])')"
redis_ttl="$(printf '%s' "$redis_metrics_json" | python3 -c 'import json,sys; print(json.load(sys.stdin)["keys_with_ttl"])')"
redis_durable="$(printf '%s' "$redis_metrics_json" | python3 -c 'import json,sys; print(json.load(sys.stdin)["durable_keys"])')"
redis_durable_digest="$(printf '%s' "$redis_metrics_json" | python3 -c 'import json,sys; print(json.load(sys.stdin)["durable_digest"])')"
redis_rs_digest="$(printf '%s' "$redis_metrics_json" | python3 -c 'import json,sys; print(json.load(sys.stdin)["rs_digest"])')"
redis_rs_card_digest="$(printf '%s' "$redis_metrics_json" | python3 -c 'import json,sys; print(json.load(sys.stdin)["rs_card_digest"])')"
redis_rs_non_set="$(printf '%s' "$redis_metrics_json" | python3 -c 'import json,sys; print(json.load(sys.stdin)["rs_non_set"])')"
redis_rs_members_digest="$(printf '%s' "$redis_metrics_json" | python3 -c 'import json,sys; print(json.load(sys.stdin)["rs_members_digest"])')"
redis_ttl_digest="$(printf '%s' "$redis_metrics_json" | python3 -c 'import json,sys; print(json.load(sys.stdin)["ttl_digest"])')"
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
pg_tables="$(docker exec "$PG_CONTAINER" psql -U "$PGUSER" -d "$scratch" -qAtc \
    "SELECT count(*) FROM information_schema.tables WHERE table_schema='public'")"
digest() {
    docker exec "$PG_CONTAINER" psql -U "$PGUSER" -d "$scratch" -qAtc "$1" | tr -d '\r'
}
starred_digest="$(digest "SELECT md5(coalesce(string_agg(story_hash, ',' ORDER BY story_hash),'')) FROM starred_stories")"
subscription_digest="$(digest "SELECT md5(coalesce(string_agg(user_id || ':' || feed_id, ',' ORDER BY user_id, feed_id),'')) FROM reader_usersubscription")"
story_digest="$(digest "SELECT md5(coalesce(string_agg(story_hash, ',' ORDER BY story_hash),'')) FROM stories")"
stories_core_digest="$(digest "SELECT md5(coalesce(string_agg(md5(concat_ws('|', story_hash, extract(epoch from story_date)::text, coalesce(story_title,''), coalesce(story_author_name,''), coalesce(story_permalink,''), coalesce(story_content,''), coalesce(story_tags::text,''), coalesce(story_feed_id::text,''))), ',' ORDER BY story_hash),'')) FROM stories")"
starred_core_digest="$(digest "SELECT md5(coalesce(string_agg(md5(concat_ws('|', user_id::text, story_hash, extract(epoch from starred_date)::text, coalesce(story_title,''), coalesce(story_content,''), coalesce(user_notes,''), coalesce(user_tags::text,''), coalesce(highlights::text,''))), ',' ORDER BY user_id, story_hash),'')) FROM starred_stories")"
subscription_state_digest="$(digest "SELECT md5(coalesce(string_agg(md5(concat_ws('|', user_id::text, feed_id::text, active::text, coalesce(extract(epoch from last_read_date)::text,''), coalesce(extract(epoch from mark_read_date)::text,''), unread_count_neutral::text, unread_count_positive::text, unread_count_negative::text, needs_unread_recalc::text)), ',' ORDER BY user_id, feed_id),'')) FROM reader_usersubscription")"
folders_digest="$(digest "SELECT md5(coalesce(string_agg(user_id::text || ':' || coalesce(folders,''), ',' ORDER BY user_id),'')) FROM reader_usersubscriptionfolders")"
user_digest="$(digest "SELECT md5(coalesce(string_agg(md5(concat_ws('|', id::text, username, coalesce(email,''), is_active::text, is_staff::text, is_superuser::text, date_joined::text, last_login::text)), ',' ORDER BY id),'')) FROM auth_user")"
ai_attempt_digest="$(digest "SELECT md5(coalesce(string_agg(md5(concat_ws('|', request_id, job_id, category, style, model, status, coalesce(http_status::text,''), retry_index::text, coalesce(latency_ms::text,''), coalesce(prompt_tokens::text,''), coalesce(completion_tokens::text,''), coalesce(total_tokens::text,''), usage_source, created_at::text)), ',' ORDER BY request_id),'')) FROM reader_aiproviderattempt")"
redis_dbs_json="$(printf '%s' "$redis_metrics_json" | python3 -c 'import json,sys; print(json.dumps(json.load(sys.stdin)["dbs"]))')"
runtime_commit="$(docker exec "$WEB_CONTAINER" printenv RUNTIME_COMMIT 2>/dev/null | tr -d '\r' || true)"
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
  "manifest_version": 4,
  "created_at": "$(date -u +%Y-%m-%dT%H:%M:%SZ)",
  "source": {"database": "$PGDATABASE", "runtime_commit": "$runtime_commit", "script": "deploy/ops/backup-all.sh"},
  "postgres": {"database": "$PGDATABASE", "tables": $pg_tables, "counts": $counts_json},
  "redis": {"keys_total": $redis_size, "rs_keys": $redis_keys, "keys_with_ttl": $redis_ttl, "durable_keys": $redis_durable, "durable_digest": "$redis_durable_digest", "rs_digest": "$redis_rs_digest", "rs_card_digest": "$redis_rs_card_digest", "rs_members_digest": "$redis_rs_members_digest", "rs_non_set": $redis_rs_non_set, "ttl_digest": "$redis_ttl_digest", "ttl_file": "redis-ttl.json", "snapshot": "redis.rdb", "databases": "redis-dbs.txt", "dbs": $redis_dbs_json},
  "media": {"path": "$MEDIA_PATH", "entries": $media_files, "files": $media_regular_files, "symlinks": $media_symlinks, "bytes": $media_bytes, "members": "media-members.json"},
  "content": {
    "starred_digest": "$starred_digest",
    "subscription_digest": "$subscription_digest",
    "story_digest": "$story_digest",
    "stories_core_digest": "$stories_core_digest",
    "starred_core_digest": "$starred_core_digest",
    "subscription_state_digest": "$subscription_state_digest",
    "folders_digest": "$folders_digest",
    "user_digest": "$user_digest",
    "ai_attempt_digest": "$ai_attempt_digest"
  }
}
EOF

(cd "$OUT" && sha256sum postgres.dump redis.rdb media.tar.gz manifest.json redis-dbs.txt redis-dbs.json redis-ttl.json media-members.json > SHA256SUMS)
chmod 600 "$OUT"/*

echo "[backup] postgres tables=$pg_tables redis keys_total=$redis_size rs_keys=$redis_keys media entries=$media_files files=$media_regular_files symlinks=$media_symlinks bytes=$media_bytes"
echo "[backup] PASS: $OUT"
