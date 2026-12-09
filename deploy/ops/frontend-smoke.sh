#!/usr/bin/env bash
# Run the frontend smoke test against a local or remote reader.
#
#   NB_URL=http://127.0.0.1:8080 NB_SESSION=<sessionid> ./deploy/ops/frontend-smoke.sh
#
# The session id is the value of the newsblur_sessionid cookie for a logged-in
# browser. Playwright's chromium lives in ~/.cache/ms-playwright; CHROME_PATH
# overrides it.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
TOOLS_DIR="${TOOLS_DIR:-$REPO_ROOT/../.tools}"

if [ ! -d "$TOOLS_DIR/node_modules/playwright-core" ]; then
    echo "[smoke] installing playwright-core into .tools"
    mkdir -p "$TOOLS_DIR"
    (cd "$TOOLS_DIR" && npm install --silent playwright-core@1.49.1)
fi

cd "$TOOLS_DIR"
NODE_PATH="$TOOLS_DIR/node_modules" node "$REPO_ROOT/deploy/tests/frontend-smoke.js"
