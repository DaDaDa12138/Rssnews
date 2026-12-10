#!/usr/bin/env bash
# Fail fast when the development host cannot safely run the next task.
#
#   deploy/ops/resource-gate.sh test     # unit/integration tests in the dev container
#   deploy/ops/resource-gate.sh stack    # a temporary Compose test stack
#   deploy/ops/resource-gate.sh build    # a production image build
#   deploy/ops/resource-gate.sh drill    # restore/upgrade drill
#
# The thresholds follow AGENTS.md. "test" is deliberately lighter: it runs inside
# the already-running development container and does not start a new stack. Heavy
# modes require 2 GiB available RAM, 10 GiB free disk, and at most 50% CPU load.
set -euo pipefail

MODE="${1:-test}"
MIN_MEM_MB=1024
MIN_DISK_GB=5
MAX_LOAD_PCT=75
case "$MODE" in
    test) ;;
    stack|build|drill)
        MIN_MEM_MB=2048
        MIN_DISK_GB=10
        MAX_LOAD_PCT=50
        ;;
    *) echo "resource-gate: unknown mode '$MODE' (test|stack|build|drill)" >&2; exit 2 ;;
esac

mem_available_mb() {
    awk '/^MemAvailable:/ {printf "%d", $2/1024}' /proc/meminfo
}

disk_available_gb() {
    df -Pk "${1:-.}" | awk 'NR==2 {printf "%d", $4/1024/1024}'
}

mem_mb="$(mem_available_mb)"
disk_gb="$(disk_available_gb .)"
cores="$(nproc)"
load1="$(awk '{print $1}' /proc/loadavg)"
load_pct="$(awk -v l="$load1" -v c="$cores" 'BEGIN {printf "%d", (l/c)*100}')"

printf 'resource-gate: mode=%s mem_available=%sMiB disk_available=%sGiB load=%s%% cores=%s\n' \
    "$MODE" "$mem_mb" "$disk_gb" "$load_pct" "$cores"

if [ "$mem_mb" -lt "$MIN_MEM_MB" ]; then
    cat >&2 <<MSG
resource-gate: refusing $MODE: ${mem_mb} MiB available, need ${MIN_MEM_MB} MiB.
  Stop round-owned test containers or use GitHub Actions; do not stop other projects.
MSG
    exit 1
fi
if [ "$disk_gb" -lt "$MIN_DISK_GB" ]; then
    echo "resource-gate: refusing $MODE: ${disk_gb} GiB free, need ${MIN_DISK_GB} GiB." >&2
    exit 1
fi
if [ "$load_pct" -gt "$MAX_LOAD_PCT" ]; then
    echo "resource-gate: refusing $MODE: load ${load_pct}% exceeds ${MAX_LOAD_PCT}%." >&2
    exit 1
fi
