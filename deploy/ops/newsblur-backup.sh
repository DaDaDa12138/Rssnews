#!/usr/bin/env bash
# Nightly Postgres dump for the RSSnews deployment.
#
# The dump is taken with pg_dump inside the running database container, so it is
# consistent without stopping the reader, then gzipped to /srv/backups. Retention
# keeps every dump from the last RETAIN_DAYS days and always the newest one, so a
# broken rotation can never leave the box with no backup at all.
set -euo pipefail

BACKUP_DIR="${BACKUP_DIR:-/srv/backups}"
STATE_DIR="${STATE_DIR:-/srv/newsblur}"
RETAIN_DAYS="${RETAIN_DAYS:-7}"
CONTAINER="${CONTAINER:-newsblur_db_postgres}"
DB_USER="${DB_USER:-newsblur}"
DB_NAME="${DB_NAME:-newsblur}"

# Never race a deploy or storage maintenance.  The nightly timer is allowed to
# skip a cycle; a skipped dump is safer than a dump made while files are being
# rotated.
if [ -e "$STATE_DIR/.deploy.lock" ]; then
    echo "backup skipped: deploy lock present" >&2
    exit 75
fi
exec 9>"$STATE_DIR/.storage.lock"
if ! flock -n 9; then
    echo "backup skipped: storage maintenance holds .storage.lock" >&2
    exit 75
fi

stamp="$(date +%Y%m%d-%H%M%S)"
target="$BACKUP_DIR/newsblur-$stamp.dump"

mkdir -p "$BACKUP_DIR"

if ! docker exec "$CONTAINER" pg_dump -U "$DB_USER" -Fc "$DB_NAME" > "$target"; then
    echo "backup failed: pg_dump returned non-zero" >&2
    rm -f "$target"
    exit 1
fi

if [ ! -s "$target" ]; then
    echo "backup failed: empty dump" >&2
    rm -f "$target"
    exit 1
fi

chmod 600 "$target"
echo "wrote $target ($(du -h "$target" | cut -f1))"

# Retention: drop dumps older than RETAIN_DAYS, then make sure at least one survives.
find "$BACKUP_DIR" -maxdepth 1 -name 'newsblur-*.dump' -type f -mtime "+$RETAIN_DAYS" -delete
newest="$(ls -1t "$BACKUP_DIR"/newsblur-*.dump 2>/dev/null | head -n 1 || true)"
if [ -z "$newest" ]; then
    echo "backup failed: no dump survived retention" >&2
    exit 1
fi

echo "kept $(find "$BACKUP_DIR" -maxdepth 1 -name 'newsblur-*.dump' -type f | wc -l) dump(s), newest $(basename "$newest")"
