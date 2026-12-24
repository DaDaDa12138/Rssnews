#!/usr/bin/env bash
# R53 nightly PostgreSQL-only backup wrapper.
#
# The implementation is Python so that lock/deploy-activity checks, atomic
# commit, sidecar ownership and retention use the same exact file primitives
# as the full backup verifier.  Systemd's ExecStart still points at this path.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
exec python3 "$HERE/newsblur-backup.py" "$@"
