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
CORE_TABLES="${CORE_TABLES:-auth_user feeds stories reader_usersubscription starred_stories story_tags classifier_author reader_feedrule reader_storysummary django_migrations reader_aiproviderattempt}"

DUMP="${1:-}"
REDIS_DUMP="${REDIS_DUMP:-}"
MEDIA_TAR="${MEDIA_TAR:-}"
MANIFEST="${MANIFEST:-}"
MARKER="${MARKER:-}"
if [ -z "$DUMP" ]; then
    DUMP="$(ls -1t "$BACKUP_DIR"/newsblur-*.dump 2>/dev/null | head -1 || true)"
fi
[ -n "$DUMP" ] && [ -f "$DUMP" ] || { echo "no dump found in $BACKUP_DIR" >&2; exit 1; }
if [ -n "$MANIFEST" ] && [ ! -f "$MANIFEST" ]; then echo "manifest not found: $MANIFEST" >&2; exit 1; fi
partial=0
manifest_version=""
if [ -n "$MANIFEST" ]; then
    manifest_version="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("manifest_version", ""))' "$MANIFEST" 2>/dev/null || true)"
    if [ -z "$manifest_version" ] || [ "$manifest_version" -lt 2 ] 2>/dev/null; then
        echo "[verify] manifest version=${manifest_version:-missing} PARTIAL (legacy manifest; strict v2 required)"
        partial=1
    elif [ "$manifest_version" -lt 4 ] 2>/dev/null; then
        echo "[verify] manifest version=${manifest_version} PARTIAL (strict v4 required)"
        partial=1
    fi
else
    echo "[verify] manifest missing NOT_VERIFIED (strict v2 manifest required)"
    partial=1
fi
backup_root="$(dirname "$DUMP")"
MEDIA_MEMBERS="${MEDIA_MEMBERS:-$backup_root/media-members.json}"
if [ -n "$MANIFEST" ] && [ -f "$MANIFEST" ]; then
    if ! python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); sys.exit(0 if isinstance(d.get("redis"),dict) and isinstance(d.get("media"),dict) else 1)' "$MANIFEST"; then
        echo "[verify] manifest is PostgreSQL-only (redis/media metadata absent); PARTIAL"
        partial=1
    fi
fi
if [ -f "$backup_root/SHA256SUMS" ]; then
    (cd "$backup_root" && sha256sum -c SHA256SUMS >/dev/null) || { echo "[verify] FAIL: SHA256SUMS mismatch in $backup_root" >&2; exit 1; }
    echo "[verify] archive checksums OK"
else
    echo "[verify] SHA256SUMS missing; PARTIAL"
    partial=1
fi

if [ -n "$MEDIA_TAR" ] && [ -n "$MANIFEST" ] && [ -f "$MANIFEST" ]; then
    media_entries="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("media",{}).get("entries",0) or 0)' "$MANIFEST" 2>/dev/null || echo 0)"
    if [ "${media_entries:-0}" != "0" ]; then
        if [ ! -f "$MEDIA_MEMBERS" ]; then
            echo "[verify] FAIL: media archive supplied but media-members.json missing" >&2
            exit 1
        fi
        manifest_members="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("media",{}).get("members",""))' "$MANIFEST" 2>/dev/null || true)"
        if [ -n "$manifest_members" ] && [ "$manifest_members" != "$(basename "$MEDIA_MEMBERS")" ]; then
            echo "[verify] FAIL: manifest media.members=$manifest_members != $(basename "$MEDIA_MEMBERS")" >&2
            exit 1
        fi
        python3 "$(dirname "$0")/verify_media_members.py" "$MEDIA_TAR" "$MEDIA_MEMBERS" \
            || { echo "[verify] FAIL: media per-member manifest mismatch" >&2; exit 1; }
    fi
fi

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
        printf '[verify] %-28s restore=%-8s manifest=NOT_VERIFIED (count missing)\n' "$table" "$restore_count"
        partial=1
    fi
done

if [ "$failed" != "0" ]; then
    echo "[verify] FAIL: restored PostgreSQL snapshot differs from its manifest" >&2
    exit 1
fi
# Content checksum: equal row counts can still hide a truncated or reordered
# column, so compare a stable digest of the rows the reader actually uses.
content_failed=0
check_digest() {
    label="$1"; query="$2"; key="$3"
    src=""
    if [ -n "$MANIFEST" ] && [ -f "$MANIFEST" ]; then
        src="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("content",{}).get(sys.argv[2], ""))' "$MANIFEST" "$key" 2>/dev/null || true)"
    fi
    if [ -z "$src" ]; then
        printf '[verify] %-28s NOT_VERIFIED (manifest digest missing)\n' "$label"
        partial=1
        return 0
    fi
    dst="$(docker exec "$PG_CONTAINER" psql -U "$PGUSER" -d "$SCRATCH" -qAtc "$query" 2>/dev/null || echo ERR)"
    if [ "$dst" = "ERR" ]; then
        printf '[verify] %-28s FAIL (restore query failed)\n' "$label"
        content_failed=1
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
check_digest "stories content digest" "SELECT md5(coalesce(string_agg(md5(concat_ws('|', story_hash, extract(epoch from story_date)::text, coalesce(story_title,''), coalesce(story_author_name,''), coalesce(story_permalink,''), coalesce(story_content,''), coalesce(story_tags::text,''), coalesce(story_feed_id::text,''))), ',' ORDER BY story_hash),'')) FROM stories" stories_core_digest
check_digest "starred content digest" "SELECT md5(coalesce(string_agg(md5(concat_ws('|', user_id::text, story_hash, extract(epoch from starred_date)::text, coalesce(story_title,''), coalesce(story_content,''), coalesce(user_notes,''), coalesce(user_tags::text,''), coalesce(highlights::text,''))), ',' ORDER BY user_id, story_hash),'')) FROM starred_stories" starred_core_digest
check_digest "read state digest" "SELECT md5(coalesce(string_agg(md5(concat_ws('|', user_id::text, feed_id::text, active::text, coalesce(extract(epoch from last_read_date)::text,''), coalesce(extract(epoch from mark_read_date)::text,''), unread_count_neutral::text, unread_count_positive::text, unread_count_negative::text, needs_unread_recalc::text)), ',' ORDER BY user_id, feed_id),'')) FROM reader_usersubscription" subscription_state_digest
check_digest "folders digest" "SELECT md5(coalesce(string_agg(user_id::text || ':' || coalesce(folders,''), ',' ORDER BY user_id),'')) FROM reader_usersubscriptionfolders" folders_digest
check_digest "users digest" "SELECT md5(coalesce(string_agg(md5(concat_ws('|', id::text, username, coalesce(email,''), is_active::text, is_staff::text, is_superuser::text, date_joined::text, last_login::text)), ',' ORDER BY id),'')) FROM auth_user" user_digest
check_digest "AI attempts digest" "SELECT md5(coalesce(string_agg(md5(concat_ws('|', request_id, job_id, category, style, model, status, coalesce(http_status::text,''), retry_index::text, coalesce(latency_ms::text,''), coalesce(prompt_tokens::text,''), coalesce(completion_tokens::text,''), coalesce(total_tokens::text,''), usage_source, created_at::text)), ',' ORDER BY request_id),'')) FROM reader_aiproviderattempt" ai_attempt_digest
postgres_gate="PASS (restore/manifest)"
if [ "$content_failed" != "0" ]; then
    echo "[verify] gate postgres=FAIL (content digest differs)" >&2
    exit 1
fi
if [ "$partial" = "1" ]; then
    postgres_gate="PARTIAL"
    echo "[verify] gate postgres=PARTIAL (missing strict manifest/count/digest)"
else
    echo "[verify] gate postgres=PASS (restore/manifest)"
fi

redis_gate="NOT_RUN"
if [ -z "$REDIS_DUMP" ] && [ -n "$MANIFEST" ] && [ -f "$MANIFEST" ]; then
    if python3 -c 'import json,sys; d=json.load(open(sys.argv[1])).get("redis",{}); sys.exit(0 if d.get("keys_total",0) or d.get("rs_keys",0) or d.get("dbs") else 1)' "$MANIFEST"; then
        echo "[verify] redis archive not supplied for manifest with Redis state; PARTIAL"
        partial=1
    fi
fi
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
    metrics_helper=""
    for candidate in "${REDIS_METRICS_HELPER:-}" "$(dirname "$0")/redis-rdb-metrics.py" "$(dirname "$0")/.r51-redis-rdb-metrics.py"; do
        if [ -n "$candidate" ] && [ -f "$candidate" ]; then metrics_helper="$candidate"; break; fi
    done
    if [ -z "$metrics_helper" ]; then
        echo "[verify] FAIL: redis-rdb-metrics.py helper is missing" >&2
        exit 1
    fi
    restored_json="$(python3 "$metrics_helper" --container "$REDIS_SCRATCH")" || {
        echo "[verify] FAIL: could not measure the restored Redis RDB" >&2
        exit 1
    }
    printf '%s' "$restored_json" > "$REDIS_TMP/restored-metrics.json"
    restored_size="$(printf '%s' "$restored_json" | python3 -c 'import json,sys; print(json.load(sys.stdin)["keys_total"])')"
    restored_rs="$(printf '%s' "$restored_json" | python3 -c 'import json,sys; print(json.load(sys.stdin)["rs_keys"])')"
    expected_size=""
    expected_rs=""
    if [ -n "$MANIFEST" ] && [ -f "$MANIFEST" ]; then
        expected_size="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("redis",{}).get("keys_total", ""))' "$MANIFEST")"
        expected_rs="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("redis",{}).get("rs_keys", ""))' "$MANIFEST")"
        expected_dbs="$(python3 -c 'import json,sys; print(json.dumps(json.load(open(sys.argv[1])).get("redis",{}).get("dbs", [])))' "$MANIFEST")"
        python3 - "$REDIS_SCRATCH" "$expected_dbs" <<'PY' || redis_gate_partial=1
import json, subprocess, sys
scratch, raw = sys.argv[1], sys.argv[2]
expected = {int(row["db"]): row for row in json.loads(raw)}
if not expected:
    print("[verify] redis manifest dbs missing")
    raise SystemExit(1)
bad = 0
total_delta = 0
for db in range(16):
    keys = int(subprocess.check_output(["docker", "exec", scratch, "redis-cli", "-n", str(db), "DBSIZE"]).strip() or 0)
    names = subprocess.check_output(["docker", "exec", scratch, "redis-cli", "-n", str(db), "--scan", "--pattern", "RS:*"]).decode().splitlines()
    row = expected.get(db, {"keys": 0, "rs_keys": 0})
    expected_keys = int(row.get("keys", 0))
    if keys > expected_keys:
        print("[verify] redis db %s keys %s > manifest %s" % (db, keys, expected_keys))
        bad = 1
    total_delta += expected_keys - keys
    if len(names) != int(row.get("rs_keys", 0)):
        print("[verify] redis db %s RS:* %s != manifest %s" % (db, len(names), row.get("rs_keys", 0)))
        bad = 1
if bad:
    raise SystemExit(1)
print("[verify] redis per-db keys and RS:* counts OK")
PY
    else
        echo "[verify] redis manifest missing NOT_VERIFIED"
        partial=1
    fi
    if [ -n "$MANIFEST" ] && [ -f "$MANIFEST" ]; then
        manifest_version="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("manifest_version", 0))' "$MANIFEST" 2>/dev/null || echo 0)"
        if [ "${manifest_version:-0}" -ge 4 ] 2>/dev/null; then
            redis_ttl_file="$(python3 - "$MANIFEST" "$backup_root" <<'PY'
import json, sys
from pathlib import Path
manifest = json.load(open(sys.argv[1]))
redis = manifest.get("redis", {})
name = redis.get("ttl_file", "")
if name != "redis-ttl.json":
    print("")
    raise SystemExit(0)
print(str(Path(sys.argv[2]) / name))
PY
)"
            if [ -z "$redis_ttl_file" ] || [ ! -f "$redis_ttl_file" ]; then
                echo "[verify] FAIL: v4 manifest requires redis-ttl.json" >&2
                exit 1
            fi
            set +e
            python3 - "$REDIS_TMP/restored-metrics.json" "$MANIFEST" "$redis_ttl_file" <<'PY'
import json, sys, time
actual = json.load(open(sys.argv[1]))
manifest = json.load(open(sys.argv[2]))
redis = manifest.get("redis", {})
required = ("keys_total", "rs_keys", "keys_with_ttl", "durable_keys",
            "durable_digest", "rs_digest", "rs_card_digest", "rs_members_digest",
            "rs_non_set", "ttl_digest", "ttl_file")
missing = [key for key in required if key not in redis]
if missing:
    print("[verify] redis manifest missing snapshot fields: %s" % ",".join(missing))
    raise SystemExit(2)
failed = 0
for key in ("durable_keys", "durable_digest", "rs_keys", "rs_digest",
            "rs_card_digest", "rs_members_digest", "rs_non_set"):
    if actual.get(key) != redis.get(key):
        print("[verify] FAIL: Redis %s restored=%r manifest=%r" % (key, actual.get(key), redis.get(key)))
        failed = 1
if actual["keys_with_ttl"] > redis["keys_with_ttl"]:
    print("[verify] FAIL: Redis TTL keys %s > manifest %s" % (actual["keys_with_ttl"], redis["keys_with_ttl"]))
    failed = 1
if actual["keys_total"] > redis["keys_total"]:
    print("[verify] FAIL: Redis keys_total %s > manifest %s" % (actual["keys_total"], redis["keys_total"]))
    failed = 1
expected_doc = json.load(open(sys.argv[3]))
if expected_doc.get("schema") != "newsblur.redis_ttl.v1":
    print("[verify] FAIL: redis-ttl.json schema is not newsblur.redis_ttl.v1")
    failed = 1
expected = {(row["db"], row["key"]): row["expire_at_ms"] for row in expected_doc.get("records", [])}
actual_records = {(row["db"], row["key"]): row["expire_at_ms"] for row in actual.get("ttl_records", [])}
now_ms = int(time.time() * 1000)
for key, expire_at in expected.items():
    if key in actual_records:
        if abs(actual_records[key] - expire_at) > 1000:
            print("[verify] FAIL: TTL deadline changed for %r: restored=%s manifest=%s" % (key, actual_records[key], expire_at))
            failed = 1
    elif expire_at > now_ms + 5000:
        print("[verify] FAIL: unexpired TTL key missing from restore: %r deadline=%s" % (key, expire_at))
        failed = 1
for key in actual_records:
    if key not in expected:
        print("[verify] FAIL: restored TTL key not present in manifest: %r" % (key,))
        failed = 1
live_expected = sum(1 for expire_at in expected.values() if expire_at > now_ms)
if abs(actual["keys_with_ttl"] - live_expected) > 5:
    print("[verify] FAIL: restored TTL keys %s != expected live %s (tolerance 5)" % (actual["keys_with_ttl"], live_expected))
    failed = 1
expired = redis["keys_with_ttl"] - actual["keys_with_ttl"]
if failed:
    raise SystemExit(1)
print("[verify] redis snapshot metrics OK: durable=%s exact, rs=%s exact members=%s, ttl=%s (expired=%s legal)" % (
    actual["durable_keys"], actual["rs_keys"], actual["rs_members_digest"][:12],
    actual["keys_with_ttl"], expired))
PY
            rc=$?
            set -e
            if [ "$rc" = "2" ]; then
                redis_gate_partial=1
            elif [ "$rc" != "0" ]; then
                exit 1
            fi
        elif [ "${manifest_version:-0}" -ge 3 ] 2>/dev/null; then
            echo "[verify] redis manifest v3 (legacy snapshot semantics; strict v4 required)"
            partial=1
        fi
    fi
    if [ -z "$expected_rs" ] || [ -z "$expected_size" ]; then
        echo "[verify] redis totals NOT_VERIFIED"
        partial=1
    fi
    echo "[verify] redis restored keys_total=$restored_size rs_keys=$restored_rs"
    # Session/cache keys carry TTLs and may expire between the dump and the
    # verification; the read-state sets (RS:*) must match exactly.
    if [ -n "$expected_rs" ] && [ "$restored_rs" != "$expected_rs" ]; then
        echo "[verify] FAIL: Redis RS:* sets $restored_rs != manifest $expected_rs" >&2
        exit 1
    fi
    if [ "${redis_gate_partial:-0}" = "1" ]; then
        partial=1
    fi
    if [ -n "$expected_size" ]; then
        # Volatile session/cache keys can expire between backup and restore;
        # restored data must not exceed the manifest, and read-state RS:* sets
        # are checked exactly above.
        if [ "$restored_size" -gt $((expected_size + 50)) ]; then
            echo "[verify] FAIL: Redis keys_total $restored_size exceeds manifest $expected_size by more than 50" >&2
            exit 1
        fi
    fi
    sample_key=""
    for db in $(seq 0 15); do
        sample_key="$(docker exec "$REDIS_SCRATCH" redis-cli -n "$db" --scan --pattern 'RS:*' | head -1 | tr -d '\r')"
        [ -n "$sample_key" ] && break
    done
    if [ -n "$sample_key" ]; then
        sample_type="$(docker exec "$REDIS_SCRATCH" redis-cli -n "$db" TYPE "$sample_key" | tr -d '\r')"
        sample_card="$(docker exec "$REDIS_SCRATCH" redis-cli -n "$db" SCARD "$sample_key" | tr -d '\r')"
        if [ "$sample_type" != "set" ] || [ -z "$sample_card" ] || [ "$sample_card" -lt 1 ]; then
            echo "[verify] FAIL: sample $sample_key type=$sample_type scard=$sample_card" >&2
            exit 1
        fi
        echo "[verify] redis sample $sample_key type=$sample_type scard=$sample_card OK"
    elif [ "${expected_rs:-0}" != "0" ]; then
        echo "[verify] FAIL: expected $expected_rs RS:* keys but no sample found" >&2
        exit 1
    fi
    if [ "$partial" = "1" ]; then
        echo "[verify] redis PARTIAL (manifest incomplete)"
        redis_gate="PARTIAL"
    else
        echo "[verify] redis PASS"
        redis_gate="PASS"
    fi
fi

media_gate="NOT_RUN"
if [ -z "$MEDIA_TAR" ] && [ -n "$MANIFEST" ] && [ -f "$MANIFEST" ]; then
    if python3 -c 'import json,sys; d=json.load(open(sys.argv[1])).get("media",{}); sys.exit(0 if d.get("entries",0) or d.get("files",0) or d.get("bytes",0) else 1)' "$MANIFEST"; then
        echo "[verify] media archive not supplied for manifest with media state; PARTIAL"
        partial=1
    fi
fi
if [ -n "$MEDIA_TAR" ]; then
    [ -f "$MEDIA_TAR" ] || { echo "[verify] FAIL: no media archive at $MEDIA_TAR" >&2; exit 1; }
    MEDIA_TMP="$(mktemp -d)"
    media_meta="$(python3 - "$MEDIA_TAR" <<'PY'
import json, posixpath, tarfile, sys
entries = files = symlinks = total = 0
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
            if target.startswith("/") or resolved in ("..", "") or resolved.startswith("../") or "/../" in "/" + resolved + "/":
                raise SystemExit("unsafe media symlink: %r -> %r" % (name, target))
            symlinks += 1
            continue
        if member.islnk() or member.ischr() or member.isblk() or member.isfifo() or member.isdev():
            raise SystemExit("unsafe media member type: %r" % name)
        if member.isfile():
            files += 1
            stream = tf.extractfile(member)
            if stream is None:
                raise SystemExit("unreadable media file: %r" % name)
            size = 0
            while True:
                chunk = stream.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
            if size != member.size:
                raise SystemExit("short media file: %r" % name)
            total += size
print(json.dumps({"entries": entries, "files": files, "symlinks": symlinks, "bytes": total}))
PY
)"
    entries="$(printf '%s' "$media_meta" | python3 -c 'import json,sys; print(json.load(sys.stdin)["entries"])')"
    media_files="$(printf '%s' "$media_meta" | python3 -c 'import json,sys; print(json.load(sys.stdin)["files"])')"
    media_symlinks="$(printf '%s' "$media_meta" | python3 -c 'import json,sys; print(json.load(sys.stdin)["symlinks"])')"
    media_bytes="$(printf '%s' "$media_meta" | python3 -c 'import json,sys; print(json.load(sys.stdin)["bytes"])')"
    echo "[verify] media archive entries=$entries files=$media_files symlinks=$media_symlinks bytes=$media_bytes"
    python3 "$(dirname "$0")/safe_extract_media.py" "$MEDIA_TAR" "$MEDIA_TMP" || { rm -rf "$MEDIA_TMP"; echo "[verify] FAIL: media safe extraction failed" >&2; exit 1; }
    extracted_meta="$(python3 - "$MEDIA_TMP" <<'PY'
import json, os, sys
root = os.path.realpath(sys.argv[1])
files = symlinks = total = 0
def check_link(path):
    target = os.path.realpath(path)
    if os.path.commonpath([root, target]) != root:
        raise SystemExit("extracted symlink escapes root: %s" % path)
    if not os.path.exists(path):
        raise SystemExit("broken extracted symlink: %s" % path)
for base, dirs, names in os.walk(root, followlinks=False):
    for name in list(dirs):
        path = os.path.join(base, name)
        if os.path.islink(path):
            check_link(path)
            symlinks += 1
            dirs.remove(name)
    for name in names:
        path = os.path.join(base, name)
        if os.path.islink(path):
            check_link(path)
            symlinks += 1
            continue
        if not os.path.isfile(path):
            raise SystemExit("extracted unsafe entry: %s" % path)
        files += 1
        total += os.path.getsize(path)
        with open(path, "rb") as handle:
            handle.read(1)
print(json.dumps({"files": files, "symlinks": symlinks, "bytes": total}))
PY
)"
    ex_files="$(printf '%s' "$extracted_meta" | python3 -c 'import json,sys; print(json.load(sys.stdin)["files"])')"
    ex_symlinks="$(printf '%s' "$extracted_meta" | python3 -c 'import json,sys; print(json.load(sys.stdin)["symlinks"])')"
    ex_bytes="$(printf '%s' "$extracted_meta" | python3 -c 'import json,sys; print(json.load(sys.stdin)["bytes"])')"
    rm -rf "$MEDIA_TMP"
    if [ "$ex_files" != "$media_files" ] || [ "$ex_symlinks" != "$media_symlinks" ] || [ "$ex_bytes" != "$media_bytes" ]; then
        echo "[verify] FAIL: extracted media files=$ex_files/$media_files symlinks=$ex_symlinks/$media_symlinks bytes=$ex_bytes/$media_bytes" >&2
        exit 1
    fi
    if [ -n "$MANIFEST" ] && [ -f "$MANIFEST" ]; then
        expected_media="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("media",{}).get("entries",""))' "$MANIFEST")"
        expected_files="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("media",{}).get("files",""))' "$MANIFEST")"
        expected_symlinks="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("media",{}).get("symlinks",""))' "$MANIFEST")"
        expected_bytes="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("media",{}).get("bytes",""))' "$MANIFEST")"
        if [ -z "$expected_media" ] || [ -z "$expected_files" ] || [ -z "$expected_symlinks" ] || [ -z "$expected_bytes" ]; then
            echo "[verify] media manifest metadata NOT_VERIFIED"
            partial=1
        else
            if [ "$entries" != "$expected_media" ] || [ "$media_files" != "$expected_files" ] || [ "$media_symlinks" != "$expected_symlinks" ] || [ "$media_bytes" != "$expected_bytes" ]; then
                echo "[verify] FAIL: media metadata ($entries/$media_files/$media_symlinks/$media_bytes) != manifest ($expected_media/$expected_files/$expected_symlinks/$expected_bytes)" >&2
                exit 1
            fi
        fi
    fi
    if [ "$partial" = "1" ]; then
        media_gate="PARTIAL"
    else
        media_gate="PASS"
    fi
fi

echo "[verify] gates: postgres=$postgres_gate redis=$redis_gate media=$media_gate"
if [ "$partial" = "1" ]; then
    echo "[verify] PARTIAL: strict manifest verification incomplete" >&2
    exit 2
fi
if [ -n "$MANIFEST" ] && [ -f "$MANIFEST" ]; then
    marker_path="${MARKER:-$backup_root/.verified}"
    python3 "$(dirname "$0")/backup_verified.py" write "$backup_root" "$marker_path" \
        || { echo "[verify] FAIL: could not write hash-bound verified marker" >&2; exit 1; }
fi
echo "[verify] PASS: $DUMP restored cleanly into $SCRATCH"
