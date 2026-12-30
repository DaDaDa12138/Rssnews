#!/usr/bin/env bash
# Runs inside `unshare -n` (loopback-only network namespace) on the
# GitHub-hosted runner.  The root process only brings up loopback and then
# drops every application/test process to the rc2net uid through the explicit
# environment whitelist wrapper.  No external route exists in this namespace.
set -euo pipefail

# This pure formatter is also the only entry point used by the offline contract.
startup_record() {
  printf 'ok=%s\nstage=%s\nhealth=%s\npid=%s\nexit_code=%s\ntest_rc=%s\n' "$1" "$2" "$3" "$4" "$5" "$6"
}
if [[ ${1:-} == --format-startup ]]; then
  shift
  [[ $# == 6 ]] || exit 2
  startup_record "$@"
  exit
fi

# Only the job-created account may be signalled. A failed pgrep is not proof
# of zero processes unless its exit status is exactly 1 (no matches).
reclaim() {
  local phase=$1 prepare=${2:-success} boundary=${3:-running} bad=0 count=null uid rc path remaining=0 pids
  local state=unknown scope=${RC2_SCOPE:-} tool=/tmp/rc2-astra-tools marker=/run/rc2-astra.uid
  local -a paths=(/tmp/rc2-astra-{pg,redis,media,build,static} /tmp/rc2-astra.env /tmp/rc2-astra-{env,run-as-net}.sh)
  # Missing marker alone cannot prove absence (useradd might have succeeded).
  if [[ ! $scope =~ ^[1-9][0-9]*-[1-9][0-9]*$ ]]; then
    bad=1
  elif [[ $phase == host && $prepare == skipped && $boundary == skipped && ! -e $marker && ! -L $marker ]]; then
    if getent passwd rc2net >/dev/null; then
      bad=1
    else
      rc=$?
      if [[ $rc == 2 ]]; then state=not_created; else bad=1; fi
    fi
  elif [[ $prepare != skipped && -f $marker && ! -L $marker && $(stat -c %u "$marker") == 0 ]] &&
       uid=$(id -u rc2net) && [[ $uid =~ ^[1-9][0-9]*$ && $(cat "$marker") == "$uid:$scope" ]]; then
    for sig in TERM KILL; do
      pkill -"$sig" -u "$uid" || { rc=$?; [[ $rc == 1 ]] || bad=1; }
      for _ in {1..20}; do
        if pids=$(pgrep -u "$uid"); then
          count=$(wc -l <<<"$pids")
          sleep .25
        else
          rc=$?
          if [[ $rc == 1 ]]; then count=0; else bad=1; count=null; fi
          break
        fi
      done
      if [[ $count == 0 ]]; then break; fi
    done
    if [[ $count == 0 ]]; then
      rm -rf -- "${paths[@]}" || bad=1
      state=cleaned
    else
      bad=1
    fi
  else
    bad=1
  fi
  if [[ $phase == host ]]; then
    paths+=("$tool")
    if [[ -e $tool || -L $tool ]]; then
      if [[ $state != unknown && -d $tool && ! -L $tool && -f $tool/.owner && ! -L $tool/.owner && $(cat "$tool/.owner") == "$scope" ]]; then
        rm -rf -- "$tool" || bad=1
      else
        bad=1
      fi
    fi
  fi
  for path in "${paths[@]}"; do
    if [[ -e $path || -L $path ]]; then remaining=$((remaining+1)); bad=1; fi
  done
  if [[ $bad != 0 ]]; then state=unknown; fi
  printf '{"phase":"%s","state":"%s","rc2net_processes_after":%s,"remaining_paths":%d,"checked_paths":%d,"errors":%d}\n' \
    "$phase" "$state" "$count" "$remaining" "${#paths[@]}" "$bad" > "/tmp/rc2-astra-evidence/$phase-cleanup.json" || return 1
  return "$bad"
}
if [[ ${1:-} == --host-cleanup ]]; then reclaim host "${2:-unknown}" "${3:-unknown}"; exit; fi
[[ $# == 0 && $(readlink /proc/self/ns/net) != "$(readlink /proc/1/ns/net)" ]] || exit 2

WORKDIR="${GITHUB_WORKSPACE:-$PWD}"
EVID="${RC2_ASTRA_EVIDENCE_DIR:-/tmp/rc2-astra-evidence}"
STATUS=/tmp/rc2-astra-startup-status
PREP_LOG=/tmp/rc2-astra-prep.log
TEST_OUT=/tmp/rc2-astra-test.out
SERVER_LOG=/tmp/rc2-astra-web.log
RUN_AS_NET=/tmp/rc2-astra-run-as-net.sh

DJANGO_PID=0
startup_record 0 boundary 0 0 1 -1 > "$STATUS"
cleanup() {
  local rc=$?
  trap - EXIT
  reclaim boundary || rc=1
  exit "$rc"
}
trap cleanup EXIT
cd "$WORKDIR"
STATIC_ROOT="${RC2_ASTRA_STATIC_ROOT:-/tmp/rc2-astra-static}"
BUILD_MEDIA_ROOT="${RC2_ASTRA_BUILD_MEDIA_ROOT:-/tmp/rc2-astra-build/media}"
MODULES_OUTPUT="${RC2_ASTRA_MODULES_OUTPUT:-$BUILD_MEDIA_ROOT/js/build/modules.js}"
mkdir -p "$EVID" /tmp/rc2-astra-logs /tmp/rc2-astra-media "$STATIC_ROOT" "$(dirname "$MODULES_OUTPUT")"
chown -R rc2net:rc2net "$EVID" /tmp/rc2-astra-logs /tmp/rc2-astra-media "$STATIC_ROOT" "$BUILD_MEDIA_ROOT"

as_net() {
  runuser -u rc2net -- "$RUN_AS_NET" "$@"
}

fail_stage() {
  local stage="$1" code="${2:-1}"
  startup_record 0 "$stage" 0 "$DJANGO_PID" "$code" -1 > "$STATUS"
  exit "$code"
}

# Bring up loopback only; unshare -n gives no other interfaces or default route.
ip link set lo up || fail_stage loopback 1

# Boundary and environment checks BEFORE collectstatic, candidate startup or
# any database write (including initdb).  This also verifies the log directory
# exists before Django initializes.
as_net python .ci/rc2-astra/isolation_check.py --phase preflight \
  --output "$EVID/isolation-preflight.json" >> "$PREP_LOG" 2>&1 || fail_stage preflight 1

# Candidate static build happens inside the verified boundary, but writes only
# to the external build/static directories (never into the checkout).
as_net python -c 'import os, utils.build_modules as b; b.OUTPUT = os.environ.get("RC2_ASTRA_MODULES_OUTPUT", "/tmp/rc2-astra-build/media/js/build/modules.js"); raise SystemExit(0 if b.build(force=True) else 1)' \
  >> "$PREP_LOG" 2>&1 || fail_stage build_modules 1
as_net python manage.py collectstatic --noinput --pythonpath=/tmp/rc2-astra-tools --settings=rc2_astra_settings_test \
  >> "$PREP_LOG" 2>&1 || fail_stage collectstatic 1

# Synthetic PostgreSQL and Redis inside the same namespace/uid.
[[ -x ${PG_BIN:?}/initdb ]] || fail_stage postgres_bin 1
mkdir -p /tmp/rc2-astra-redis
chown rc2net:rc2net /tmp/rc2-astra-redis
as_net "$PG_BIN/initdb" -D /tmp/rc2-astra-pg -U newsblur --auth=trust --no-locale -E UTF8 \
  >> "$PREP_LOG" 2>&1 || fail_stage initdb 1
as_net "$PG_BIN/pg_ctl" -D /tmp/rc2-astra-pg -l /tmp/rc2-astra-logs/postgres.log \
  -o "-c listen_addresses=127.0.0.1 -c port=5432 -c unix_socket_directories=/tmp/rc2-astra-pg" \
  -w start >> "$PREP_LOG" 2>&1 || fail_stage postgres_start 1
PG_READY=0
for _ in $(seq 1 30); do
  if as_net "$PG_BIN/pg_isready" -h 127.0.0.1 -p 5432 -U newsblur >/dev/null 2>&1; then PG_READY=1; break; fi
  sleep 0.5
done
[ "$PG_READY" -eq 1 ] || fail_stage postgres_ready 1
as_net "$PG_BIN/createdb" -h 127.0.0.1 -p 5432 -U newsblur newsblur >> "$PREP_LOG" 2>&1 || fail_stage createdb 1

as_net env LD_LIBRARY_PATH="$REDIS_LIB" "$REDIS_SERVER" --bind 127.0.0.1 --port 6379 --save "" --appendonly no --dir /tmp/rc2-astra-redis \
  > /tmp/rc2-astra-logs/redis.log 2>&1 &
REDIS_PID=$!
REDIS_READY=0
for _ in $(seq 1 30); do
  if as_net env LD_LIBRARY_PATH="$REDIS_LIB" "$REDIS_CLI" -h 127.0.0.1 -p 6379 ping 2>/dev/null | grep -qx PONG; then REDIS_READY=1; break; fi
  sleep 0.5
done
[ "$REDIS_READY" -eq 1 ] || fail_stage redis_ready 1

# First database writes happen only after boundary/environment checks.
as_net bash -c 'set -euo pipefail
  python manage.py migrate --noinput --settings=newsblur_web.settings_test
  python manage.py test_env_init --settings=newsblur_web.settings_test
  python manage.py test_env_verify --settings=newsblur_web.settings_test
  python manage.py seed_rc2_astra_browser --settings=newsblur_web.settings_test --env-file /tmp/rc2-astra.env
' >> "$PREP_LOG" 2>&1 || fail_stage prep 1

# Add the synthetic fixture identifiers to the whitelisted env.
cat /tmp/rc2-astra.env >> /tmp/rc2-astra-env.sh || fail_stage fixture_env 1

as_net python manage.py runserver 127.0.0.1:18090 --noreload --nostatic \
  --pythonpath=/tmp/rc2-astra-tools --settings=rc2_astra_settings_browser > "$SERVER_LOG" 2>&1 &
DJANGO_PID=$!
HEALTHY=0
for _ in $(seq 1 60); do
  if as_net python .ci/rc2-astra/isolation_check.py --startup-health; then HEALTHY=1; break; fi
  if ! kill -0 "$DJANGO_PID" 2>/dev/null; then break; fi
  sleep 1
done
if [ "$HEALTHY" -ne 1 ]; then
  fail_stage health 1
fi
startup_record 1 health 1 "$DJANGO_PID" 0 -1 > "$STATUS"

# Local allowed endpoint check (127.0.0.1 only; no external probe).
as_net python .ci/rc2-astra/isolation_check.py --phase endpoints \
  --output "$EVID/isolation-endpoints.json" >> "$PREP_LOG" 2>&1 || fail_stage endpoints 1

TEST_RC=0
as_net node .ci/rc2-astra/rc2_astra_mobile_reader_behavior.mjs > "$TEST_OUT" 2>&1 || TEST_RC=$?
startup_record 1 health 1 "$DJANGO_PID" 0 "$TEST_RC" > "$STATUS"
exit "$TEST_RC"
