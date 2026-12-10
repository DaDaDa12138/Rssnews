#!/usr/bin/env bash
# Serialize heavy local work (image builds, test stacks, drills) across shells.
# The resource gate checks headroom; this lock closes the race between two
# commands that both pass the check and then build at the same time.
set -euo pipefail

LOCK="${RSSNEWS_HEAVY_LOCK:-/tmp/rssnews-heavy.lock}"
exec 9>"$LOCK"
if ! flock -n 9; then
    echo "heavy-lock: another build/test/drill holds $LOCK; refusing to run concurrently" >&2
    exit 75
fi
exec "$@"
