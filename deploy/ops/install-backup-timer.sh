#!/usr/bin/env bash
# Install the nightly backup timer on the remote host.
#
#   ./deploy/ops/install-backup-timer.sh            # install and enable
#   ./deploy/ops/install-backup-timer.sh --dry-run  # show what would change
#
# Idempotent: copying the same files and restarting the timer twice is harmless.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SSH_CONFIG="${SSH_CONFIG:-$REPO_ROOT/../.ssh_config}"
REMOTE="${REMOTE:-rssnews}"
REMOTE_DIR="${REMOTE_DIR:-/srv/newsblur}"
OPS_DIR="$REPO_ROOT/deploy/ops"

DRY_RUN=""
if [ "${1:-}" = "--dry-run" ]; then DRY_RUN="echo"; fi

echo "[backup] installing timer on $REMOTE"

scp -F "$SSH_CONFIG" "$OPS_DIR/newsblur-backup.sh" "$REMOTE:/tmp/newsblur-backup.sh"
scp -F "$SSH_CONFIG" "$OPS_DIR/newsblur-backup.py" "$REMOTE:/tmp/newsblur-backup.py"
scp -F "$SSH_CONFIG" "$OPS_DIR/newsblur-backup.service" "$REMOTE:/tmp/newsblur-backup.service"
scp -F "$SSH_CONFIG" "$OPS_DIR/newsblur-backup.timer" "$REMOTE:/tmp/newsblur-backup.timer"

ssh -F "$SSH_CONFIG" "$REMOTE" bash -s <<REMOTE_SCRIPT
set -euo pipefail
$DRY_RUN install -m 755 /tmp/newsblur-backup.sh "$REMOTE_DIR/newsblur-backup.sh"
$DRY_RUN install -m 755 /tmp/newsblur-backup.py "$REMOTE_DIR/newsblur-backup.py"
$DRY_RUN install -m 644 /tmp/newsblur-backup.service /etc/systemd/system/newsblur-backup.service
$DRY_RUN install -m 644 /tmp/newsblur-backup.timer /etc/systemd/system/newsblur-backup.timer
$DRY_RUN systemctl daemon-reload
$DRY_RUN systemctl enable --now newsblur-backup.timer
$DRY_RUN systemctl list-timers newsblur-backup.timer --no-pager || true
rm -f /tmp/newsblur-backup.sh /tmp/newsblur-backup.py /tmp/newsblur-backup.service /tmp/newsblur-backup.timer
REMOTE_SCRIPT

echo "[backup] done"
