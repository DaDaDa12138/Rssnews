#!/usr/bin/env bash
# Nightly Postgres dump for the RSSnews deployment (R52).
#
# The dump is written to a unique partial file, checked with pg_restore --list,
# fsynced, and only then atomically renamed into place.  Retention is a bounded
# project-specific rotation, never `find -delete`, and never removes the newest
# dump or the .last-backup pointer target.
set -euo pipefail
umask 077

BACKUP_DIR="${BACKUP_DIR:-/srv/backups}"
STATE_DIR="${STATE_DIR:-/srv/newsblur}"
RETAIN_DAYS="${RETAIN_DAYS:-7}"
CONTAINER="${CONTAINER:-newsblur_db_postgres}"
DB_USER="${DB_USER:-newsblur}"
DB_NAME="${DB_NAME:-newsblur}"

# One lock order everywhere: .storage.lock first, then observe .deploy.lock.
# A skipped nightly cycle is safer than racing a deploy or maintenance.
exec 9>"$STATE_DIR/.storage.lock"
if ! flock -n 9; then
    echo "backup skipped: storage maintenance holds .storage.lock" >&2
    exit 75
fi
if [ -e "$STATE_DIR/.deploy.lock" ]; then
    echo "backup skipped: deploy lock present" >&2
    exit 75
fi

mkdir -p "$BACKUP_DIR"
stamp="$(date -u +%Y%m%d-%H%M%S)"
target="$BACKUP_DIR/newsblur-$stamp.dump"
partial="$target.partial.$$"
cleanup() { rm -f "$partial"; }
trap cleanup EXIT INT TERM

if [ -e "$target" ] || [ -e "$partial" ]; then
    echo "backup failed: target already exists: $target" >&2
    exit 1
fi

if ! docker exec "$CONTAINER" pg_dump -U "$DB_USER" -Fc "$DB_NAME" > "$partial"; then
    echo "backup failed: pg_dump returned non-zero" >&2
    exit 1
fi
if [ ! -s "$partial" ]; then
    echo "backup failed: empty dump" >&2
    exit 1
fi
if ! docker exec -i "$CONTAINER" pg_restore --list < "$partial" > /dev/null; then
    echo "backup failed: pg_restore --list rejected the dump" >&2
    exit 1
fi
chmod 600 "$partial"
sync "$partial"
mv -n "$partial" "$target"
sync "$BACKUP_DIR"
printf '%s\n' "$target" > "$STATE_DIR/.last-backup.tmp.$$"
sync "$STATE_DIR/.last-backup.tmp.$$"
mv -f "$STATE_DIR/.last-backup.tmp.$$" "$STATE_DIR/.last-backup"
echo "wrote $target ($(du -h "$target" | cut -f1))"

# Project-only rotation: keep the newest, the pointer target and anything
# within RETAIN_DAYS.  Python unlink is intentional; no find -delete.
python3 - "$BACKUP_DIR" "$STATE_DIR/.last-backup" "$RETAIN_DAYS" <<'PY'
import os, re, sys, time
from pathlib import Path
backup_dir = Path(sys.argv[1])
pointer_file = Path(sys.argv[2])
retain_days = int(sys.argv[3])
pattern = re.compile(r"^newsblur-\d{8}-\d{6}\.dump$")
files = sorted((p for p in backup_dir.iterdir() if p.is_file() and not p.is_symlink() and pattern.match(p.name)),
               key=lambda p: (p.stat().st_mtime, p.name), reverse=True)
if not files:
    raise SystemExit("no dump survived")
keep = {files[0].resolve()}
if pointer_file.is_file():
    try:
        keep.add(Path(pointer_file.read_text().strip()).resolve())
    except Exception:
        pass
cutoff = time.time() - retain_days * 86400
for path in files:
    if path.stat().st_mtime >= cutoff:
        keep.add(path.resolve())
deleted = 0
for path in files:
    if path.resolve() in keep:
        continue
    try:
        path.unlink()
        deleted += 1
    except FileNotFoundError:
        pass
print("kept %d dump(s), deleted %d old dump(s), newest %s" % (len(keep), deleted, files[0].name))
PY
