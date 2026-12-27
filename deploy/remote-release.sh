set -euo pipefail
MODE="$1"
TARGET_TAG="$2"
IMAGE_REPO="$3"
COMPOSE_FILE="$4"
BACKUP_DIR="$5"
ALLOW_IRREVERSIBLE_MIGRATIONS="${6:-0}"
ALLOW_FORWARD_SCHEMA_ROLLBACK="${7:-0}"
ALLOW_UNKNOWN_SCHEMA_ROLLBACK="${8:-0}"
ROLLBACK_REASON="${9:-}"
# ssh drops an empty argument, which would shift every later positional parameter.
# release.sh sends "-" for an absent reason; normalize it back to empty here.
[ "$ROLLBACK_REASON" = "-" ] && ROLLBACK_REASON=""
REMOTE_DIR="${10:-/srv/newsblur}"
BACKUP_MODE="${11:-full}"
CANDIDATE_IMAGE_BYTES="${12:-0}"
case "$CANDIDATE_IMAGE_BYTES" in ''|*[!0-9]*) CANDIDATE_IMAGE_BYTES=0 ;; esac
LEASE_DAYS="${13:-7}"
case "$LEASE_DAYS" in ''|*[!0-9]*) LEASE_DAYS=7 ;; esac
[ "$LEASE_DAYS" -ge 1 ] || LEASE_DAYS=7
EXTRA_B64="${14:-}"
EXTRA_ARG=''
export CANDIDATE_IMAGE_BYTES LEASE_DAYS
STATE_DIR="${STATE_DIR:-$REMOTE_DIR}"
TMP_DIR="${TMP_DIR:-$STATE_DIR}"
PG_DATA_DIR="${PG_DATA_DIR:-$STATE_DIR/docker/volumes/postgres}"
DOCKER_ROOT="${DOCKER_ROOT:-/var/lib/docker}"
REQUIRE_CANDIDATE=1
export STATE_DIR TMP_DIR TMPDIR="$TMP_DIR" PG_DATA_DIR DOCKER_ROOT REQUIRE_CANDIDATE
cd "$REMOTE_DIR"

STATE_FILE='.deploy-state'
SCHEMA_DIR='.deploy-history'
LOCK_DIR='.deploy.lock'
STAMP=$(date -u +%Y%m%d-%H%M%S)
DEPLOY_ID="$(hostname)-$$-$STAMP"
LOCK_OWNER=''

say()  { printf '[remote] %s\n' "$*"; }
fail() { printf '[remote] ERROR: %s\n' "$*" >&2; }

if [ -n "$EXTRA_B64" ]; then
    EXTRA_ARG=$(printf '%s' "$EXTRA_B64" | base64 -d 2>/dev/null) || { fail "invalid base64 payload for $MODE"; exit 1; }
fi

lineage_tool() {
    python3 - "$@" <<'PYLINEAGE'
import fcntl
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone

SCHEMA = "newsblur.deploy_lineage.v1"
IMAGE_ID_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
COMMIT_RE = re.compile(r"^[0-9a-f]{40}$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
TAG_RE = re.compile(r"^[A-Za-z0-9_.-]+$")
MAX_EVENTS = 80
MAX_REJECTED = 40
MAX_RETIRED = 40


class LineageError(Exception):
    pass


def now_utc():
    return datetime.now(timezone.utc)


def iso(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def fail(message, code=1):
    sys.stderr.write("[lineage] ERROR: %s\n" % message)
    sys.exit(code)


def read_text(path):
    try:
        return path.read_text().strip()
    except Exception:
        return ""


def read_kv(path):
    values = {}
    try:
        lines = path.read_text().splitlines()
    except Exception:
        return values
    for line in lines:
        if "=" in line and not line.lstrip().startswith("#"):
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip()
    return values


def docker(args, timeout=60):
    try:
        return subprocess.run(["docker"] + args, text=True, capture_output=True, timeout=timeout)
    except Exception as exc:
        return subprocess.CompletedProcess(["docker"] + args, 127, "", str(exc))


def docker_out(args):
    proc = docker(args)
    if proc.returncode != 0:
        return None
    return proc.stdout


def parse_iso(value):
    try:
        text = str(value).strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        dt = datetime.fromisoformat(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


def image_id(ref):
    out = docker_out(["image", "inspect", "-f", "{{.Id}}", ref])
    if out is None:
        return None
    value = out.strip()
    return value if IMAGE_ID_RE.match(value) else None


def image_env(ref):
    out = docker_out(["image", "inspect", "-f", "{{range .Config.Env}}{{println .}}{{end}}", ref])
    if out is None:
        return None
    env = {}
    for line in out.splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            env[key] = value
    return env


def container_raw():
    ref = docker_out(["inspect", "-f", "{{.Config.Image}}", "newsblur_web"])
    img = docker_out(["inspect", "-f", "{{.Image}}", "newsblur_web"])
    running = docker_out(["inspect", "-f", "{{.State.Running}}", "newsblur_web"])
    if ref is None or img is None:
        raise LineageError("cannot inspect the running newsblur_web container")
    return ref.strip(), img.strip(), (running or "").strip() == "true"


def container_identity(repo):
    ref, img, running = container_raw()
    if not ref.startswith(repo + ":"):
        raise LineageError("container image %s is not in repository %s" % (ref, repo))
    tag = ref[len(repo) + 1:]
    if not TAG_RE.match(tag):
        raise LineageError("container image tag is invalid: %s" % tag)
    if not IMAGE_ID_RE.match(img):
        raise LineageError("container image id is not a full sha256: %s" % img)
    return {"tag": tag, "image_id": img, "running": running}


def resolve_identity(tag, repo, require_complete=True):
    if not tag or not TAG_RE.match(tag):
        raise LineageError("invalid image tag: %r" % (tag,))
    ref = repo + ":" + tag
    image = image_id(ref)
    if image is None:
        raise LineageError("image %s is missing or has no full sha256 id" % ref)
    env = image_env(ref) or {}
    commit = env.get("RUNTIME_COMMIT", "")
    release = env.get("APP_VERSION", "")
    complete = bool(COMMIT_RE.match(commit) and release.strip())
    if require_complete and not complete:
        raise LineageError("image %s has no full RUNTIME_COMMIT/APP_VERSION identity" % ref)
    return {
        "tag": tag,
        "image_id": image,
        "commit": commit,
        "release": release,
        "identity_complete": complete,
    }


def canonical_schema(text):
    data = json.loads(text)
    if not isinstance(data, dict):
        raise LineageError("schema record is not an object")
    items = data.get("applied")
    if items is None:
        items = data.get("migrations")
    if not isinstance(items, list) or not items:
        raise LineageError("schema record has no applied migrations")
    if any(not isinstance(item, str) or not item for item in items):
        raise LineageError("schema record has a non-string migration")
    if len(set(items)) != len(items):
        raise LineageError("schema record has duplicate migrations")
    return json.dumps({"applied": sorted(items)}, sort_keys=True, separators=(",", ":"))


def optional_schema(state_dir, tag):
    directory = state_dir / ".deploy-history"
    json_path = directory / (tag + ".json")
    sha_path = directory / (tag + ".sha256")
    json_exists = json_path.exists()
    sha_exists = sha_path.exists()
    if not json_exists and not sha_exists:
        return None
    if not json_exists or not sha_exists:
        raise LineageError("schema record for %s is incomplete" % tag)
    if json_path.is_symlink() or sha_path.is_symlink():
        raise LineageError("schema record for %s is a symlink" % tag)
    try:
        payload = canonical_schema(json_path.read_text())
        recorded = sha_path.read_text().strip()
    except LineageError:
        raise
    except Exception as exc:
        raise LineageError("schema record for %s is unreadable: %s" % (tag, exc))
    digest = hashlib.sha256(payload.encode()).hexdigest()
    if recorded != digest:
        raise LineageError("schema record hash for %s does not match its payload" % tag)
    return digest


def require_schema_record(state_dir, tag):
    digest = optional_schema(state_dir, tag)
    if digest is None:
        raise LineageError("schema record for %s is missing" % tag)
    return digest


def lineage_path(state_dir):
    return state_dir / ".deploy-lineage.json"


def load(state_dir):
    path = lineage_path(state_dir)
    if not path.exists():
        return None
    if path.is_symlink() or not path.is_file():
        raise LineageError("deploy lineage is not a regular file")
    try:
        data = json.loads(path.read_text())
    except Exception as exc:
        raise LineageError("deploy lineage is unreadable: %s" % exc)
    if not isinstance(data, dict) or data.get("schema") != SCHEMA:
        raise LineageError("deploy lineage schema is not %s" % SCHEMA)
    for key in ("current_runtime", "immediate_previous", "last_known_good", "candidate"):
        if key not in data:
            raise LineageError("deploy lineage is missing %s" % key)
    if not isinstance(data["current_runtime"], dict):
        raise LineageError("deploy lineage current_runtime is not an object")
    if not isinstance(data.get("events", []), list):
        raise LineageError("deploy lineage events is not a list")
    return data


def refresh_image_tags(data):
    groups = {}
    entries = []
    for key in ("current_runtime", "immediate_previous", "last_known_good", "candidate"):
        ident = data.get(key)
        if isinstance(ident, dict):
            entries.append(ident)
    for key in ("rejected", "retired"):
        rows = data.get(key)
        if isinstance(rows, list):
            entries.extend(row for row in rows if isinstance(row, dict))
    for ident in entries:
        tag = ident.get("tag")
        image = ident.get("image_id")
        if isinstance(tag, str) and tag and isinstance(image, str) and IMAGE_ID_RE.match(image):
            groups.setdefault(image, set()).add(tag)
    data["image_tags"] = {image: sorted(tags) for image, tags in sorted(groups.items())}


def save(state_dir, data):
    refresh_image_tags(data)
    data["updated_at"] = iso(now_utc())
    path = lineage_path(state_dir)
    fd, tmp_name = tempfile.mkstemp(dir=str(state_dir), prefix=".deploy-lineage.json.tmp.")
    try:
        with os.fdopen(fd, "w") as handle:
            json.dump(data, handle, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp_name, 0o600)
        os.replace(tmp_name, path)
    finally:
        try:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
        except OSError:
            pass
    try:
        dir_fd = os.open(str(state_dir), os.O_RDONLY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
    except OSError:
        pass


class Lock:
    def __init__(self, state_dir):
        self.path = state_dir / ".deploy-lineage.lock"
        self.handle = None

    def __enter__(self):
        self.handle = open(self.path, "a+")
        fcntl.flock(self.handle, fcntl.LOCK_EX)
        return self

    def __exit__(self, exc_type, exc, tb):
        try:
            fcntl.flock(self.handle, fcntl.LOCK_UN)
        finally:
            self.handle.close()
        return False


def add_event(data, name, **fields):
    event = {"at": iso(now_utc()), "event": name}
    event.update(fields)
    events = data.setdefault("events", [])
    events.append(event)
    del events[:-MAX_EVENTS]


def identity_fields(ident):
    return {key: ident.get(key) for key in ("tag", "image_id", "commit", "release", "identity_complete")}


def retire(data, ident, reason):
    if not ident or not ident.get("tag"):
        return
    entry = identity_fields(ident)
    entry["retired_at"] = iso(now_utc())
    entry["reason"] = reason
    retired = [row for row in data.get("retired", [])
               if not (row.get("tag") == entry["tag"] and row.get("image_id") == entry["image_id"])]
    retired.append(entry)
    data["retired"] = retired[-MAX_RETIRED:]


def add_rejected(data, entry):
    rejected = [row for row in data.get("rejected", [])
                if not (row.get("tag") == entry.get("tag") and row.get("image_id") == entry.get("image_id"))]
    rejected.append(entry)
    data["rejected"] = rejected[-MAX_REJECTED:]


def check_tag_alias(data, tag, repo):
    seen = []
    for key in ("current_runtime", "last_known_good", "immediate_previous", "candidate"):
        ident = data.get(key)
        if ident and ident.get("tag") == tag:
            seen.append((key, ident.get("image_id")))
    for collection in ("rejected", "retired"):
        for ident in data.get(collection, []) or []:
            if ident.get("tag") == tag:
                seen.append((collection, ident.get("image_id")))
    if not seen:
        return
    image = image_id(repo + ":" + tag)
    if image is None:
        raise LineageError("tag %s is recorded in lineage but its image is missing" % tag)
    for source, recorded in seen:
        if recorded and image != recorded:
            raise LineageError("tag reuse: %s now resolves to %s, lineage records %s for %s" %
                               (tag, image, recorded, source))


def bootstrap(state_dir, repo, lease_days):
    now = now_utc()
    state = read_kv(state_dir / ".deploy-state")
    env_image = read_kv(state_dir / ".env").get("RSSNEWS_IMAGE", "")
    actual = container_identity(repo)
    if not actual["running"]:
        raise LineageError("newsblur_web is not running; cannot establish current_runtime")
    cur = resolve_identity(actual["tag"], repo, require_complete=True)
    if cur["image_id"] != actual["image_id"]:
        raise LineageError("running container image id %s does not match tag %s (%s)" %
                           (actual["image_id"], cur["tag"], cur["image_id"]))
    schema_hash = optional_schema(state_dir, cur["tag"])
    cur.update({
        "schema_hash": schema_hash or "",
        "schema_compatible": True if schema_hash else None,
        "runtime_state": "legacy",
        "recorded_at": iso(now),
        "evidence": "bootstrap from actual running container; image id verified",
    })
    legacy_last = read_text(state_dir / ".last-good-tag")
    legacy_prev = read_text(state_dir / ".previous-good-tag")
    prev_tag = state.get("previous_tag") or legacy_prev
    immediate = None
    notes = []
    if prev_tag and prev_tag != cur["tag"]:
        try:
            prev = resolve_identity(prev_tag, repo, require_complete=False)
            prev.update({
                "lease_until": iso(now + timedelta(days=lease_days)),
                "quality": "unverified",
                "evidence": "legacy previous pointer; not an acceptance",
            })
            immediate = prev
        except LineageError as exc:
            notes.append("legacy previous %s not admitted: %s" % (prev_tag, exc))
    data = {
        "schema": SCHEMA,
        "created_at": iso(now),
        "updated_at": iso(now),
        "current_runtime": cur,
        "immediate_previous": immediate,
        "last_known_good": None,
        "candidate": None,
        "rejected": [],
        "retired": [],
        "events": [],
        "legacy": {
            "state_current_tag": state.get("current_tag", ""),
            "state_previous_tag": state.get("previous_tag", ""),
            "last_good_tag": legacy_last,
            "previous_good_tag": legacy_prev,
            "env_image": env_image,
            "last_good_accepted": False,
            "note": "legacy .last-good-tag/.previous-good-tag are not acceptance evidence",
        },
    }
    add_event(data, "bootstrap",
              current=cur["tag"], image_id=cur["image_id"],
              immediate_previous=immediate["tag"] if immediate else None,
              legacy_last_good=legacy_last or None, legacy_previous_good=legacy_prev or None,
              notes=notes)
    return data


def load_or_bootstrap(state_dir, repo, lease_days):
    data = load(state_dir)
    if data is None:
        data = bootstrap(state_dir, repo, lease_days)
        save(state_dir, data)
    return data


def validate(data, state_dir, repo, mode):
    cur = data.get("current_runtime")
    if not isinstance(cur, dict) or not cur.get("tag") or not cur.get("image_id"):
        raise LineageError("lineage has no current_runtime identity")
    if not IMAGE_ID_RE.match(cur.get("image_id", "")):
        raise LineageError("current_runtime image_id is not a full sha256")
    # deploy_success/rollback_success run *after* the container switch; those
    # commands verify the new target explicitly.  Here the recorded current
    # runtime is still the pre-switch one and no longer matches the container.
    require_runtime = mode in ("prepare", "accept", "rollback")
    if require_runtime:
        actual = container_identity(repo)
        if not actual["running"]:
            raise LineageError("newsblur_web is not running")
        if actual["tag"] != cur["tag"] or actual["image_id"] != cur["image_id"]:
            raise LineageError("current_runtime %s (%s) does not match running container %s (%s)" %
                               (cur["tag"], cur["image_id"], actual["tag"], actual["image_id"]))
    ref_image = image_id(repo + ":" + cur["tag"])
    if ref_image != cur["image_id"]:
        raise LineageError("current_runtime tag %s now resolves to %s, recorded %s" %
                           (cur["tag"], ref_image, cur["image_id"]))
    if mode in ("prepare", "accept"):
        env_image = read_kv(state_dir / ".env").get("RSSNEWS_IMAGE", "")
        if env_image != repo + ":" + cur["tag"]:
            raise LineageError(".env points to %s but the running container is %s" %
                               (env_image or "<missing>", repo + ":" + cur["tag"]))
        if mode == "prepare" and data.get("candidate") is not None:
            candidate = data["candidate"]
            raise LineageError("candidate %s is still in flight; resolve it with reject before deploying" %
                               candidate.get("tag", "?"))
    lkg = data.get("last_known_good")
    if lkg is not None:
        if not isinstance(lkg, dict) or not lkg.get("tag") or not lkg.get("image_id"):
            raise LineageError("last_known_good identity is incomplete")
        if not lkg.get("identity_complete"):
            raise LineageError("last_known_good has no full SHA/release identity")
        ref_image = image_id(repo + ":" + lkg["tag"])
        if ref_image != lkg["image_id"]:
            raise LineageError("last_known_good tag %s now resolves to %s, recorded %s" %
                               (lkg["tag"], ref_image, lkg["image_id"]))
    prev = data.get("immediate_previous")
    if prev is not None:
        if not isinstance(prev, dict) or not prev.get("tag") or not prev.get("image_id"):
            raise LineageError("immediate_previous identity is incomplete")
        lease = parse_iso(prev.get("lease_until"))
        if lease is None:
            raise LineageError("immediate_previous has no readable lease_until")
        if lease > now_utc():
            ref_image = image_id(repo + ":" + prev["tag"])
            if ref_image != prev["image_id"]:
                raise LineageError("immediate_previous tag %s now resolves to %s, recorded %s" %
                                   (prev["tag"], ref_image, prev["image_id"]))
    candidate = data.get("candidate")
    if candidate is not None:
        if not isinstance(candidate, dict) or not candidate.get("tag") or not candidate.get("image_id"):
            raise LineageError("candidate identity is incomplete")
        ref_image = image_id(repo + ":" + candidate["tag"])
        if ref_image != candidate["image_id"]:
            raise LineageError("candidate tag %s now resolves to %s, recorded %s" %
                               (candidate["tag"], ref_image, candidate["image_id"]))
    if mode == "accept" and candidate is not None:
        raise LineageError("candidate %s is still in flight; cannot accept yet" % candidate.get("tag"))


def cmd_prepare(tag, repo, state_dir, deploy_id, lease_days):
    with Lock(state_dir):
        data = load_or_bootstrap(state_dir, repo, lease_days)
        validate(data, state_dir, repo, "prepare")
        if data.get("candidate") is not None:
            raise LineageError("candidate %s is still in flight" % data["candidate"].get("tag"))
        if tag == data["current_runtime"]["tag"]:
            raise LineageError("tag %s is already the running runtime" % tag)
        if any(row.get("tag") == tag for row in data.get("rejected", [])):
            raise LineageError("tag %s is rejected; deploy a new tag" % tag)
        if any(row.get("tag") == tag for row in data.get("retired", [])):
            raise LineageError("tag %s is retired; deploy a new tag" % tag)
        for key in ("last_known_good", "immediate_previous"):
            ident = data.get(key)
            if ident and ident.get("tag") == tag:
                raise LineageError("tag %s is the %s runtime; use rollback instead of redeploying it" % (tag, key))
        check_tag_alias(data, tag, repo)
        cand = resolve_identity(tag, repo, require_complete=True)
        now = now_utc()
        cand.update({
            "requested_at": iso(now),
            "deploy_id": deploy_id,
            "lease_until": iso(now + timedelta(days=1)),
            "schema_hash": "",
            "evidence": "candidate preflight identity verified by local image inspect",
        })
        data["candidate"] = cand
        add_event(data, "candidate_prepared", tag=tag, image_id=cand["image_id"],
                  commit=cand["commit"], release=cand["release"], deploy_id=deploy_id)
        save(state_dir, data)
        print(data["current_runtime"]["tag"])


def cmd_record_schema(tag, state_dir):
    with Lock(state_dir):
        data = load(state_dir)
        if data is None:
            raise LineageError("deploy lineage is missing")
        candidate = data.get("candidate")
        if not candidate or candidate.get("tag") != tag:
            raise LineageError("no candidate %s is in flight" % tag)
        digest = require_schema_record(state_dir, tag)
        candidate["schema_hash"] = digest
        candidate["schema_record"] = ".deploy-history/%s.json" % tag
        add_event(data, "schema_recorded", tag=tag, schema_hash=digest)
        save(state_dir, data)


def cmd_deploy_success(tag, repo, state_dir, lease_days):
    with Lock(state_dir):
        data = load(state_dir)
        if data is None:
            raise LineageError("deploy lineage is missing")
        validate(data, state_dir, repo, "deploy_success")
        candidate = data.get("candidate")
        if not candidate or candidate.get("tag") != tag:
            raise LineageError("no candidate %s is in flight" % tag)
        digest = require_schema_record(state_dir, tag)
        if candidate.get("schema_hash") != digest:
            raise LineageError("candidate schema hash %s does not match record %s" %
                               (candidate.get("schema_hash"), digest))
        actual = container_identity(repo)
        if actual["tag"] != tag or actual["image_id"] != candidate.get("image_id"):
            raise LineageError("running container %s (%s) is not the candidate %s (%s)" %
                               (actual["tag"], actual["image_id"], tag, candidate.get("image_id")))
        if image_id(repo + ":" + tag) != candidate["image_id"]:
            raise LineageError("candidate tag %s no longer resolves to its recorded image id" % tag)
        now = now_utc()
        old = data["current_runtime"]
        new = identity_fields(candidate)
        new.update({
            "schema_hash": digest,
            "schema_compatible": True,
            "runtime_state": "running",
            "recorded_at": iso(now),
            "evidence": "deploy health gate passed; acceptance pending",
        })
        data["current_runtime"] = new
        if old.get("tag") != tag:
            prev = identity_fields(old)
            prev.update({
                "lease_until": iso(now + timedelta(days=lease_days)),
                "quality": "unverified",
                "evidence": "runtime before deploy %s; not an acceptance" % tag,
            })
            old_prev = data.get("immediate_previous")
            if old_prev and old_prev.get("tag") not in (tag, old.get("tag")):
                retire(data, old_prev, "superseded by a newer immediate_previous")
            data["immediate_previous"] = prev
        data["candidate"] = None
        add_event(data, "deploy_succeeded", tag=tag, image_id=new["image_id"],
                  previous=old.get("tag"), schema_hash=digest)
        save(state_dir, data)


def record_candidate_rejected(data, repo, state_dir, tag, reason, source):
    candidate = data.get("candidate")
    if candidate and candidate.get("tag") == tag:
        entry = dict(candidate)
        data["candidate"] = None
    else:
        try:
            entry = resolve_identity(tag, repo, require_complete=False)
        except Exception:
            entry = {"tag": tag, "image_id": "", "commit": "", "release": "",
                     "identity_complete": False}
    entry.update({
        "reason": reason,
        "rejected_at": iso(now_utc()),
        "source": source,
    })
    add_rejected(data, entry)


def reconcile_failed_runtime(data, repo, state_dir, tag, reason, lease_days, runtime_state):
    try:
        actual = container_identity(repo)
    except LineageError as exc:
        add_event(data, "runtime_unverified", reason=str(exc))
        return
    cur = data["current_runtime"]
    if actual["tag"] == cur["tag"] and actual["image_id"] == cur["image_id"]:
        return
    if actual["tag"] == tag:
        old = cur
        new = resolve_identity(tag, repo, require_complete=True)
        schema_hash = optional_schema(state_dir, tag)
        new.update({
            "schema_hash": schema_hash or "",
            "schema_compatible": True if schema_hash else None,
            "runtime_state": runtime_state,
            "recorded_at": iso(now_utc()),
            "evidence": reason,
        })
        data["current_runtime"] = new
        if old.get("tag") != new["tag"]:
            prev = identity_fields(old)
            prev.update({
                "lease_until": iso(now_utc() + timedelta(days=lease_days)),
                "quality": "unverified",
                "evidence": "runtime before %s; not an acceptance" % runtime_state,
            })
            old_prev = data.get("immediate_previous")
            if old_prev and old_prev.get("tag") not in (new["tag"], old.get("tag")):
                retire(data, old_prev, "superseded by a newer immediate_previous")
            data["immediate_previous"] = prev
        return
    add_event(data, "runtime_mismatch", expected=cur.get("tag"), actual=actual["tag"],
              actual_image_id=actual["image_id"])


def cmd_deploy_failed(tag, reason, repo, state_dir, lease_days):
    with Lock(state_dir):
        data = load(state_dir)
        if data is None:
            raise LineageError("deploy lineage is missing")
        record_candidate_rejected(data, repo, state_dir, tag, reason or "deploy failed", "candidate")
        reconcile_failed_runtime(data, repo, state_dir, tag, reason or "deploy failed", lease_days,
                                 "failed_candidate_running")
        add_event(data, "deploy_failed", tag=tag, reason=reason or "deploy failed")
        save(state_dir, data)


def cmd_rollback_plan(explicit, repo, state_dir, lease_days):
    with Lock(state_dir):
        data = load_or_bootstrap(state_dir, repo, lease_days)
        validate(data, state_dir, repo, "rollback")
        if data.get("candidate") is not None:
            raise LineageError("candidate %s is still in flight; resolve it before rollback" %
                               data["candidate"].get("tag"))
        cur = data["current_runtime"]
        lkg = data.get("last_known_good")
        if explicit and explicit != "-":
            target = explicit
        else:
            if not lkg:
                raise LineageError("no last_known_good has been accepted; pass an explicit tag or accept a verified runtime first")
            target = lkg["tag"]
        if target == cur["tag"]:
            raise LineageError("already running %s" % target)
        if any(row.get("tag") == target for row in data.get("rejected", [])):
            raise LineageError("rollback target %s is rejected" % target)
        check_tag_alias(data, target, repo)
        ident = resolve_identity(target, repo, require_complete=True)
        if lkg and target == lkg.get("tag") and ident["image_id"] != lkg.get("image_id"):
            raise LineageError("last_known_good tag %s no longer resolves to its recorded image id" % target)
        print("%s\t%s" % (cur["tag"], target))


def cmd_rollback_success(target, repo, state_dir, lease_days, schema_hash):
    with Lock(state_dir):
        data = load(state_dir)
        if data is None:
            raise LineageError("deploy lineage is missing")
        validate(data, state_dir, repo, "rollback_success")
        actual = container_identity(repo)
        if actual["tag"] != target:
            raise LineageError("running container is %s, not rollback target %s" % (actual["tag"], target))
        ident = resolve_identity(target, repo, require_complete=True)
        if ident["image_id"] != actual["image_id"]:
            raise LineageError("rollback target tag %s no longer resolves to the running image id" % target)
        lkg = data.get("last_known_good")
        if lkg and target == lkg.get("tag") and ident["image_id"] != lkg.get("image_id"):
            raise LineageError("last_known_good tag %s no longer resolves to its recorded image id" % target)
        record = optional_schema(state_dir, target)
        compatible = True if (record and schema_hash and record == schema_hash) else (
            False if record and schema_hash else None)
        now = now_utc()
        old = data["current_runtime"]
        new = identity_fields(ident)
        new.update({
            "schema_hash": schema_hash or "",
            "schema_compatible": compatible,
            "runtime_state": "running",
            "recorded_at": iso(now),
            "evidence": "rollback health gate passed; acceptance state unchanged",
        })
        data["current_runtime"] = new
        if old.get("tag") != target:
            prev = identity_fields(old)
            prev.update({
                "lease_until": iso(now + timedelta(days=lease_days)),
                "quality": "unverified",
                "evidence": "runtime before rollback to %s; not an acceptance" % target,
            })
            old_prev = data.get("immediate_previous")
            if old_prev and old_prev.get("tag") not in (target, old.get("tag")):
                retire(data, old_prev, "superseded by a newer immediate_previous")
            data["immediate_previous"] = prev
        data["candidate"] = None
        add_event(data, "rollback_succeeded", target=target, previous=old.get("tag"),
                  schema_hash=schema_hash or "", schema_compatible=compatible)
        save(state_dir, data)


def cmd_rollback_failed(target, reason, repo, state_dir, lease_days):
    with Lock(state_dir):
        data = load(state_dir)
        if data is None:
            raise LineageError("deploy lineage is missing")
        add_event(data, "rollback_failed", target=target, reason=reason or "rollback failed")
        reconcile_failed_runtime(data, repo, state_dir, target, reason or "rollback failed", lease_days,
                                 "failed_rollback_running")
        save(state_dir, data)


def write_atomic(path, text):
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".tmp.")
    try:
        with os.fdopen(fd, "w") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp_name, 0o644)
        os.replace(tmp_name, path)
    finally:
        try:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
        except OSError:
            pass


def pointer_target_issue(tag, image, repo, data):
    """Return why a compatibility-pointer target is not a usable rollback image.

    A pointer is a durable hint, so the target must survive storage pruning:
    rejected and retired tags are deletion candidates for storage maintenance
    even while their image is still present, so they are refused up front.
    """
    if not tag or not TAG_RE.match(tag):
        return "invalid tag %r" % (tag,)
    rows = data or {}
    if any(row.get("tag") == tag for row in rows.get("rejected", [])):
        return "tag %s is rejected" % tag
    if any(row.get("tag") == tag for row in rows.get("retired", [])):
        return "tag %s is retired" % tag
    try:
        ident = resolve_identity(tag, repo, require_complete=True)
    except LineageError as exc:
        return str(exc)
    if image and ident["image_id"] != image:
        return "tag %s now resolves to %s, recorded %s" % (tag, ident["image_id"], image)
    return None


def pointer_report(tag, image, repo):
    item = {
        "tag": tag or None,
        "recorded_image_id": image or None,
        "valid": False,
        "reason": "",
        "source": "lineage",
    }
    if not tag:
        item["reason"] = "not recorded"
        return item
    if not TAG_RE.match(tag):
        item["reason"] = "invalid tag"
        return item
    actual = image_id(repo + ":" + tag)
    item["local_image_id"] = actual
    if actual is None:
        item["reason"] = "image %s:%s is missing locally" % (repo, tag)
        return item
    if image and actual != image:
        item["reason"] = "tag now resolves to %s, recorded %s" % (actual, image)
        return item
    try:
        ident = resolve_identity(tag, repo, require_complete=True)
    except LineageError as exc:
        item["reason"] = str(exc)
        return item
    item["commit"] = ident["commit"]
    item["release"] = ident["release"]
    item["valid"] = True
    item["reason"] = "ok"
    return item


def cmd_pointer_check(repo, state_dir):
    """Read-only validation of the lineage and compatibility pointers."""
    report = {
        "schema": "newsblur.deploy_pointers.v1",
        "generated_at": iso(now_utc()),
        "state_dir": str(state_dir),
        "authority": ".deploy-lineage.json",
        "legacy_note": ".last-good-tag/.previous-good-tag are compatibility hints only; "
                       "they are not acceptance evidence and cannot replace accept",
        "ok": True,
        "lineage_present": False,
        "lineage_error": "",
        "current_runtime": None,
        "last_known_good": None,
        "immediate_previous": None,
        "compat_pointers": {},
        "dangling": [],
        "issues": [],
        "warnings": [],
        "repair": [],
    }
    data = None
    try:
        data = load(state_dir)
    except LineageError as exc:
        report["lineage_error"] = str(exc)
    report["lineage_present"] = data is not None
    state = read_kv(state_dir / ".deploy-state")
    last_good_hint = read_text(state_dir / ".last-good-tag")
    previous_good_hint = read_text(state_dir / ".previous-good-tag")
    initialized = bool(data is not None or report["lineage_error"] or state
                       or last_good_hint or previous_good_hint)

    container = {"running": False, "tag": None, "image_id": None, "error": ""}
    try:
        actual = container_identity(repo)
        container.update({"running": actual["running"], "tag": actual["tag"],
                          "image_id": actual["image_id"]})
    except LineageError as exc:
        container["error"] = str(exc)

    if data is not None:
        cur = data.get("current_runtime") or {}
        item = pointer_report(cur.get("tag"), cur.get("image_id"), repo)
        item["container"] = container
        if item["valid"]:
            if not container["running"]:
                item["valid"] = False
                item["reason"] = container["error"] or "newsblur_web is not running"
            elif container["tag"] != cur.get("tag") or container["image_id"] != cur.get("image_id"):
                item["valid"] = False
                item["reason"] = "running container is %s (%s), recorded %s (%s)" % (
                    container["tag"], container["image_id"], cur.get("tag"), cur.get("image_id"))
        report["current_runtime"] = item

        lkg = data.get("last_known_good")
        if isinstance(lkg, dict) and lkg.get("tag"):
            item = pointer_report(lkg.get("tag"), lkg.get("image_id"), repo)
            item["accepted_at"] = lkg.get("accepted_at")
            item["identity_complete"] = bool(lkg.get("identity_complete"))
            report["last_known_good"] = item
        else:
            report["last_known_good"] = {"tag": None, "valid": False, "source": "lineage",
                                         "reason": "no accepted last_known_good yet"}

        prev = data.get("immediate_previous")
        if isinstance(prev, dict) and prev.get("tag"):
            item = pointer_report(prev.get("tag"), prev.get("image_id"), repo)
            lease = parse_iso(prev.get("lease_until"))
            item["lease_until"] = prev.get("lease_until")
            item["lease_expired"] = bool(lease is None or lease <= now_utc())
            report["immediate_previous"] = item
        else:
            report["immediate_previous"] = {"tag": None, "valid": False, "source": "lineage",
                                            "reason": "no immediate_previous"}
    else:
        cur_tag = state.get("current_tag", "")
        item = pointer_report(cur_tag, "", repo)
        item["source"] = "legacy .deploy-state"
        item["container"] = container
        if item["valid"] and (not container["running"] or container["tag"] != cur_tag):
            item["valid"] = False
            item["reason"] = ("newsblur_web is not running" if not container["running"]
                              else "running container is %s, .deploy-state says %s" % (
                                  container["tag"], cur_tag))
        report["current_runtime"] = item
        report["last_known_good"] = {"tag": None, "valid": False, "source": "lineage",
                                     "reason": "no lineage; legacy .last-good-tag is not acceptance evidence"}
        report["immediate_previous"] = {"tag": None, "valid": False, "source": "lineage",
                                        "reason": "no lineage; legacy .previous-good-tag is not acceptance evidence"}
        if report["lineage_error"]:
            report["issues"].append("deploy lineage is invalid: %s" % report["lineage_error"])
        elif initialized:
            report["issues"].append("no .deploy-lineage.json; legacy pointers are hints only")
            report["repair"].append("run release.sh accept <verified-tag> <evidence> to create authoritative lineage")
        else:
            report["note"] = "state directory is not initialized; nothing to validate"

    compat = {}
    for name, raw in ((".last-good-tag", last_good_hint), (".previous-good-tag", previous_good_hint)):
        if not raw:
            compat[name] = {"tag": None, "valid": True, "reason": "absent",
                            "matches_lineage": None, "source": "compat file"}
            continue
        item = pointer_report(raw, "", repo)
        item["source"] = "compat file"
        lineage_tag = None
        if data is not None:
            if name == ".last-good-tag":
                lineage_tag = (data.get("last_known_good") or {}).get("tag")
            else:
                lineage_tag = (data.get("immediate_previous") or {}).get("tag") or \
                              (data.get("legacy") or {}).get("previous_good_tag")
        item["matches_lineage"] = (raw == lineage_tag) if lineage_tag else None
        compat[name] = item
    report["compat_pointers"] = compat

    for label in ("current_runtime", "last_known_good", "immediate_previous"):
        item = report.get(label) or {}
        if item.get("tag") and not item.get("valid"):
            report["issues"].append("%s %s is not usable: %s" % (label, item.get("tag"), item.get("reason")))
            report["dangling"].append({"pointer": label, "tag": item.get("tag"), "reason": item.get("reason")})
    for name in (".last-good-tag", ".previous-good-tag"):
        item = compat[name]
        if item.get("tag") and not item.get("valid"):
            report["issues"].append("compat pointer %s -> %s is dangling: %s" % (name, item.get("tag"), item.get("reason")))
            report["dangling"].append({"pointer": name, "tag": item.get("tag"), "reason": item.get("reason")})
        elif item.get("tag") and item.get("matches_lineage") is False:
            report["warnings"].append("compat pointer %s -> %s does not match lineage; lineage is authoritative" % (name, item.get("tag")))

    if compat[".previous-good-tag"].get("tag") and not compat[".previous-good-tag"].get("valid"):
        report["repair"].append("rm -f %s/.previous-good-tag  # legacy hint only; the next accept rewrites it from lineage" % state_dir)
    if compat[".last-good-tag"].get("tag") and not compat[".last-good-tag"].get("valid"):
        report["repair"].append("rm -f %s/.last-good-tag  # regenerated by the next accept" % state_dir)
    if data is not None:
        for label in ("current_runtime", "last_known_good", "immediate_previous"):
            item = report[label]
            if item.get("tag") and not item.get("valid"):
                report["repair"].append(
                    "manual review: restore or retag the image for %s %s, then re-run pointer-check; "
                    "accept a verified runtime to refresh lineage; do not hand-edit .deploy-lineage.json" % (
                        label, item.get("tag")))
    report["ok"] = not report["issues"]
    print(json.dumps(report, indent=2, sort_keys=True))


def cmd_accept(tag, repo, state_dir, evidence, schema_hash, lease_days):
    with Lock(state_dir):
        data = load_or_bootstrap(state_dir, repo, lease_days)
        validate(data, state_dir, repo, "accept")
        if not evidence.strip():
            raise LineageError("acceptance evidence is required")
        cur = data["current_runtime"]
        if cur.get("tag") != tag:
            raise LineageError("current runtime is %s, not %s" % (cur.get("tag"), tag))
        if any(row.get("tag") == tag for row in data.get("rejected", [])):
            raise LineageError("rejected tag %s cannot be accepted; use a new tag" % tag)
        if not HEX64_RE.match(schema_hash or ""):
            raise LineageError("accept requires a readable current schema hash")
        record = require_schema_record(state_dir, tag)
        if record != schema_hash:
            raise LineageError("current schema %s does not match recorded schema %s for %s; refusing acceptance" %
                               (schema_hash, record, tag))
        if cur.get("schema_hash") != record:
            raise LineageError("current_runtime schema hash %s does not match the recorded schema %s" %
                               (cur.get("schema_hash"), record))
        actual = container_identity(repo)
        if not actual["running"] or actual["tag"] != tag or actual["image_id"] != cur.get("image_id"):
            raise LineageError("running container is not the recorded current runtime")
        health = docker_out(["inspect", "-f", "{{.State.Health.Status}}", "newsblur_web"])
        if health is None or health.strip() != "healthy":
            raise LineageError("container health is %s; refusing acceptance" % (health or "unknown").strip())
        old_lkg = data.get("last_known_good")
        if old_lkg and old_lkg.get("tag") == tag and old_lkg.get("image_id") == cur.get("image_id"):
            write_atomic(state_dir / ".last-good-tag", tag + "\n")
            prev = data.get("immediate_previous") or {}
            prev_tag = prev.get("tag") if prev.get("tag") != tag else ""
            prev_image = prev.get("image_id", "") if prev_tag else ""
            if not prev_tag:
                legacy_prev = (data.get("legacy") or {}).get("previous_good_tag", "")
                if legacy_prev and legacy_prev != tag:
                    prev_tag, prev_image = legacy_prev, ""
            issue = pointer_target_issue(prev_tag, prev_image, repo, data) if prev_tag else None
            if prev_tag and not issue:
                write_atomic(state_dir / ".previous-good-tag", prev_tag + "\n")
            else:
                try:
                    (state_dir / ".previous-good-tag").unlink()
                except FileNotFoundError:
                    pass
            if issue:
                add_event(data, "previous_pointer_skipped", tag=prev_tag, reason=issue)
                save(state_dir, data)
                print("previous-good pointer not written for %s: %s" % (prev_tag, issue))
            print("last_known_good already %s" % tag)
            return
        previous_tag = ""
        if old_lkg and old_lkg.get("tag") and old_lkg.get("tag") != tag:
            previous_tag = old_lkg["tag"]
        new_lkg = identity_fields(cur)
        new_lkg.update({
            "accepted_at": iso(now_utc()),
            "acceptance_evidence": evidence.strip(),
            "schema_hash": record,
            "schema_compatible": True,
        })
        data["last_known_good"] = new_lkg
        if old_lkg and old_lkg.get("tag") not in (tag, cur.get("tag"),
                                                  (data.get("immediate_previous") or {}).get("tag")):
            retire(data, old_lkg, "replaced as last_known_good")
        previous_issue = None
        if previous_tag:
            previous_issue = pointer_target_issue(previous_tag, old_lkg.get("image_id", ""), repo, data)
        add_event(data, "accepted", tag=tag, image_id=new_lkg["image_id"],
                  commit=new_lkg["commit"], release=new_lkg["release"],
                  evidence=evidence.strip(), replaced=old_lkg.get("tag") if old_lkg else None)
        if previous_issue:
            add_event(data, "previous_pointer_skipped", tag=previous_tag, reason=previous_issue)
        # The lineage save is the atomic promotion.  Compatibility pointers are
        # derived afterwards so they can never claim a good runtime that the
        # authoritative lineage has not accepted yet.
        save(state_dir, data)
        write_atomic(state_dir / ".last-good-tag", tag + "\n")
        if previous_tag and not previous_issue:
            write_atomic(state_dir / ".previous-good-tag", previous_tag + "\n")
        else:
            try:
                (state_dir / ".previous-good-tag").unlink()
            except FileNotFoundError:
                pass
        if previous_issue:
            print("previous-good pointer not written for %s: %s" % (previous_tag, previous_issue))
        print("accepted %s as last_known_good" % tag)


def cmd_reject(tag, reason, repo, state_dir, deploy_id, lease_days):
    with Lock(state_dir):
        data = load_or_bootstrap(state_dir, repo, lease_days)
        validate(data, state_dir, repo, "reject")
        if not reason.strip():
            raise LineageError("a rejection reason is required")
        lkg = data.get("last_known_good")
        if lkg and lkg.get("tag") == tag:
            raise LineageError("refusing to reject last_known_good %s; accept a replacement first" % tag)
        candidate = data.get("candidate")
        if candidate and candidate.get("tag") == tag:
            entry = dict(candidate)
            data["candidate"] = None
        else:
            existing = next((row for row in data.get("rejected", []) if row.get("tag") == tag), None)
            if existing:
                entry = dict(existing)
            else:
                try:
                    entry = resolve_identity(tag, repo, require_complete=False)
                except LineageError:
                    entry = {"tag": tag, "image_id": "", "commit": "", "release": "",
                             "identity_complete": False}
        entry.update({
            "reason": reason.strip(),
            "rejected_at": iso(now_utc()),
            "source": "manual",
            "deploy_id": deploy_id,
        })
        add_rejected(data, entry)
        prev = data.get("immediate_previous")
        if prev and prev.get("tag") == tag:
            data["immediate_previous"] = None
        if data["current_runtime"].get("tag") == tag:
            data["current_runtime"]["rejected"] = True
            data["current_runtime"]["rejection_reason"] = reason.strip()
        add_event(data, "rejected", tag=tag, reason=reason.strip(),
                  image_id=entry.get("image_id", ""), deploy_id=deploy_id)
        save(state_dir, data)


def main():
    if len(sys.argv) < 2:
        fail("usage: lineage_tool <command> ...")
    cmd = sys.argv[1]
    args = sys.argv[2:]
    try:
        if cmd == "prepare":
            tag, repo, state_dir, deploy_id, lease_days = args
            cmd_prepare(tag, repo, path(state_dir), deploy_id, int(lease_days))
        elif cmd == "record-schema":
            tag, state_dir = args
            cmd_record_schema(tag, path(state_dir))
        elif cmd == "deploy-success":
            tag, repo, state_dir, lease_days = args
            cmd_deploy_success(tag, repo, path(state_dir), int(lease_days))
        elif cmd == "deploy-failed":
            tag, reason, repo, state_dir, lease_days = args
            cmd_deploy_failed(tag, reason, repo, path(state_dir), int(lease_days))
        elif cmd == "rollback-plan":
            explicit, repo, state_dir, lease_days = args
            cmd_rollback_plan(explicit, repo, path(state_dir), int(lease_days))
        elif cmd == "rollback-success":
            target, repo, state_dir, lease_days, schema_hash = args
            cmd_rollback_success(target, repo, path(state_dir), int(lease_days), schema_hash)
        elif cmd == "rollback-failed":
            target, reason, repo, state_dir, lease_days = args
            cmd_rollback_failed(target, reason, repo, path(state_dir), int(lease_days))
        elif cmd == "accept":
            tag, repo, state_dir, evidence, schema_hash, lease_days = args
            cmd_accept(tag, repo, path(state_dir), evidence, schema_hash, int(lease_days))
        elif cmd == "reject":
            tag, reason, repo, state_dir, deploy_id, lease_days = args
            cmd_reject(tag, reason, repo, path(state_dir), deploy_id, int(lease_days))
        elif cmd == "pointer-check":
            repo, state_dir = args
            cmd_pointer_check(repo, path(state_dir))
        else:
            fail("unknown lineage command: %s" % cmd)
    except LineageError as exc:
        fail(str(exc))
    except ValueError as exc:
        fail("invalid lineage argument: %s" % exc)


def path(value):
    from pathlib import Path
    return Path(value)


if __name__ == "__main__":
    main()
PYLINEAGE
}

state_get() {
    [ -f "$STATE_FILE" ] || return 0
    sed -n "s/^$1=//p" "$STATE_FILE" | tail -1
}

write_state() {
    local phase="$1" current="$2" previous="$3" candidate="$4" detail="${5:-}"
    local tmp="$STATE_FILE.tmp.$$"
    {
        printf 'phase=%s\n' "$phase"
        printf 'current_tag=%s\n' "$current"
        printf 'previous_tag=%s\n' "$previous"
        printf 'candidate_tag=%s\n' "$candidate"
        printf 'stamp=%s\n' "$STAMP"
        printf 'updated_at=%s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
        printf 'phase_at=%s\n' "$(date +%s)"
        printf 'deploy_id=%s\n' "$DEPLOY_ID"
        if [ -n "$detail" ]; then printf 'detail=%s\n' "$detail"; fi
    } > "$tmp"
    mv "$tmp" "$STATE_FILE"
    sync
}

release_lock() {
    # Only the owner may release: an older process must not delete a newer
    # process's lock after a takeover.
    if [ -f "$LOCK_DIR/owner" ] && [ "$(sed -n 's/^id=//p' "$LOCK_DIR/owner" | tail -1)" = "$DEPLOY_ID" ]; then
        rm -rf "$LOCK_DIR"
    fi
}

write_lock_owner() {
    printf 'pid=%s\nhost=%s\nstarted=%s\nid=%s\n' "$$" "$(hostname)" "$(date +%s)" "$DEPLOY_ID" > "$LOCK_DIR/owner"
}

acquire_lock() {
    if mkdir "$LOCK_DIR" 2>/dev/null; then
        LOCK_OWNER="$DEPLOY_ID"
        write_lock_owner
        trap release_lock EXIT INT TERM
        return 0
    fi
    local owner_pid owner_host since age alive
    owner_pid=$(sed -n 's/^pid=//p' "$LOCK_DIR/owner" 2>/dev/null | tail -1)
    owner_host=$(sed -n 's/^host=//p' "$LOCK_DIR/owner" 2>/dev/null | tail -1)
    since=$(sed -n 's/^started=//p' "$LOCK_DIR/owner" 2>/dev/null | tail -1)
    age=$(( $(date +%s) - ${since:-0} ))
    alive=0
    if [ "$owner_host" = "$(hostname)" ] && [ -n "$owner_pid" ] && kill -0 "$owner_pid" 2>/dev/null; then
        alive=1
    fi
    # A dead local pid is safe to take over immediately. A live pid, or a lock
    # written by another host (pid cannot be checked), is only taken after six
    # hours, so a slow but healthy deploy is never double-run.
    if { [ "$owner_host" = "$(hostname)" ] && [ "$alive" = "0" ]; } || [ "$age" -gt 21600 ]; then
        say "stale deploy lock (pid ${owner_pid:-?} host ${owner_host:-?} ${age}s old); taking it over"
        rm -rf "$LOCK_DIR"
        mkdir "$LOCK_DIR"
        LOCK_OWNER="$DEPLOY_ID"
        write_lock_owner
        trap release_lock EXIT INT TERM
        return 0
    fi
    fail "another deploy holds $LOCK_DIR (pid $owner_pid host $owner_host, ${age}s old, still alive)"
    exit 75
}

backup_full() {
    local target="$BACKUP_DIR/full-$STAMP"
    local partial="$target.partial.$$"
    local marker_rc=0 previous="" readback=""
    if ! mkdir -p "$BACKUP_DIR"; then
        fail "could not create backup directory: $BACKUP_DIR"
        return 1
    fi
    if ! BACKUP_MODE=full bash .r51-capacity-gate.sh "$BACKUP_DIR"; then
        fail "deploy capacity gate refused the full backup"
        return 1
    fi
    if [ -e "$target" ]; then
        fail "full backup target already exists: $target"
        return 1
    fi
    if [ -e "$partial" ]; then
        fail "full backup partial target already exists: $partial"
        return 1
    fi
    if ! bash .r12-backup-all.sh "$partial"; then
        fail "full backup failed (postgres + redis + media)"
        return 1
    fi
    if ! (cd "$partial" && sha256sum -c SHA256SUMS >/dev/null); then
        fail "full backup checksums did not verify"
        return 1
    fi
    if ! REDIS_DUMP="$partial/redis.rdb" MEDIA_TAR="$partial/media.tar.gz" MANIFEST="$partial/manifest.json" \
        bash .r12-verify-backup.sh "$partial/postgres.dump"; then
        fail "full backup did not restore cleanly into the isolated check"
        return 1
    fi
    # verify-backup.sh wrote a hash-bound .verified marker only after the
    # isolated PG/Redis/media restore passed; do not replace it with a
    # timestamp-only marker.
    python3 "$REMOTE_DIR/backup_verified.py" check "$partial" "$partial/.verified" || marker_rc=$?
    if [ "$marker_rc" -ne 0 ]; then
        fail "verified marker is not hash-bound (exit $marker_rc)"
        return 1
    fi
    if ! mv -T "$partial" "$target"; then
        fail "could not publish full backup: $partial -> $target"
        return 1
    fi
    if ! sync -f "$BACKUP_DIR"; then
        fail "could not sync backup filesystem: $BACKUP_DIR"
        return 1
    fi
    if [ ! -f "$target/.verified" ] || [ -L "$target/.verified" ]; then
        fail "published full backup has no in-directory .verified marker: $target"
        return 1
    fi
    marker_rc=0
    python3 "$REMOTE_DIR/backup_verified.py" check "$target" "$target/.verified" || marker_rc=$?
    if [ "$marker_rc" -ne 0 ]; then
        fail "published verified marker is invalid (exit $marker_rc)"
        return 1
    fi
    if [ -f .last-full-backup ]; then
        if ! previous="$(cat .last-full-backup 2>/dev/null)"; then
            fail "could not read .last-full-backup"
            return 1
        fi
        previous="$(printf '%s' "$previous" | tr -d '\r\n')"
    fi
    if [ -n "$previous" ] && [ "$previous" != "$target" ]; then
        if ! printf '%s\n' "$previous" > .previous-full-backup; then
            fail "could not write .previous-full-backup"
            return 1
        fi
        if ! readback="$(cat .previous-full-backup 2>/dev/null)"; then
            fail "could not read back .previous-full-backup"
            return 1
        fi
        if [ "$(printf '%s' "$readback" | tr -d '\r\n')" != "$previous" ]; then
            fail ".previous-full-backup readback mismatch"
            return 1
        fi
    fi
    if ! printf '%s\n' "$target" > .last-full-backup; then
        fail "could not write .last-full-backup"
        return 1
    fi
    if ! readback="$(cat .last-full-backup 2>/dev/null)"; then
        fail "could not read back .last-full-backup"
        return 1
    fi
    if [ "$(printf '%s' "$readback" | tr -d '\r\n')" != "$target" ]; then
        fail ".last-full-backup readback mismatch"
        return 1
    fi
    if ! printf '%s\n' "$target/postgres.dump" > .last-backup; then
        fail "could not write .last-backup"
        return 1
    fi
    if ! readback="$(cat .last-backup 2>/dev/null)"; then
        fail "could not read back .last-backup"
        return 1
    fi
    if [ "$(printf '%s' "$readback" | tr -d '\r\n')" != "$target/postgres.dump" ]; then
        fail ".last-backup readback mismatch"
        return 1
    fi
    if ! sync -f "$REMOTE_DIR"; then
        fail "could not sync backup state directory: $REMOTE_DIR"
        return 1
    fi
    BACKUP_FILE="$target"
    say "verified full backup: $target ($(du -sh "$target" | cut -f1))"
    return 0
}

backup_db() {
    local target="$BACKUP_DIR/newsblur-$STAMP.dump"
    local partial="$target.partial.$$"
    mkdir -p "$BACKUP_DIR"
    if ! BACKUP_MODE=db bash .r51-capacity-gate.sh "$BACKUP_DIR"; then
        fail "deploy capacity gate refused the database backup"
        return 1
    fi
    if [ -e "$target" ]; then
        fail "database backup target already exists: $target"
        return 1
    fi
    if [ -e "$partial" ]; then
        fail "database backup partial target already exists: $partial"
        return 1
    fi
    if ! docker exec newsblur_db_postgres pg_dump -U newsblur -Fc newsblur > "$partial"; then
        rm -f "$partial"
        fail "pg_dump failed"
        return 1
    fi
    if [ ! -s "$partial" ]; then
        rm -f "$partial"
        fail "pg_dump produced an empty file"
        return 1
    fi
    if ! docker exec -i newsblur_db_postgres pg_restore --list < "$partial" > /dev/null; then
        rm -f "$partial"
        fail "backup did not verify with pg_restore --list"
        return 1
    fi
    mv "$partial" "$target"
    printf '%s\n' "$target" > .last-backup
    say "verified db backup: $target ($(du -h "$target" | cut -f1))"
    BACKUP_FILE="$target"
    return 0
}

restore_config() {
    cp -a ".env.bak-$STAMP" .env
    cp -a "$COMPOSE_FILE.bak-$STAMP" "$COMPOSE_FILE"
    if [ -f "docker-compose.override.yml.bak-$STAMP" ]; then
        mv "docker-compose.override.yml.bak-$STAMP" docker-compose.override.yml
    fi
}

schema_normalize() {
    # Strictly validate and canonicalise the migration_audit JSON. A truncated
    # payload, a missing list, a non-string entry, or a duplicate must never be
    # treated as a known schema.
    python3 -c '
import json
import sys
try:
    data = json.load(sys.stdin)
except Exception:
    sys.exit(1)
if not isinstance(data, dict):
    sys.exit(1)
items = data.get("applied")
if items is None:
    items = data.get("migrations")
if not isinstance(items, list) or not items:
    sys.exit(1)
if any(not isinstance(item, str) or not item for item in items):
    sys.exit(1)
if len(set(items)) != len(items):
    sys.exit(1)
print(json.dumps({"applied": sorted(items)}, sort_keys=True, separators=(",", ":")))
'
}

pending_counts() {
    # Strict: a missing, truncated, or non-numeric count is not zero.
    python3 -c '
import json
import sys
try:
    data = json.load(sys.stdin)
except Exception:
    sys.exit(1)
if not isinstance(data, dict):
    sys.exit(1)
pending = data.get("pending_count")
unacknowledged = data.get("unacknowledged_count")
if not isinstance(pending, int) or isinstance(pending, bool) or pending < 0:
    sys.exit(1)
if not isinstance(unacknowledged, int) or isinstance(unacknowledged, bool) or unacknowledged < 0:
    sys.exit(1)
if unacknowledged > pending:
    sys.exit(1)
print("%d %d" % (pending, unacknowledged))
'
}

schema_json() {
    local raw
    raw=$(docker compose -f "$COMPOSE_FILE" run --rm -T --no-deps --entrypoint python newsblur_web manage.py migration_audit --schema --json 2>/dev/null) || return 1
    printf '%s' "$raw" | schema_normalize
}

schema_hash() {
    # Hash of the canonical applied set, not the raw command output.
    local payload
    payload=$(schema_json) || return 1
    [ -n "$payload" ] || return 1
    printf '%s' "$payload" | sha256sum | cut -d' ' -f1
}

security_migration_ahead() {
    # $1 = target tag, $2 = current canonical schema JSON. Refuse to run old
    # code after an authentication-boundary migration the target never had.
    # This check is independent of ALLOW_FORWARD_SCHEMA_ROLLBACK.
    local target_json current_json marker
    target_json=$(schema_normalize < "$SCHEMA_DIR/$1.json" 2>/dev/null || true)
    current_json="$2"
    for marker in profile.0005_rotate_secret_tokens; do
        case "$current_json" in
            *"$marker"*)
                case "$target_json" in
                    *"$marker"*) ;;
                    *) return 0 ;;
                esac
                ;;
        esac
    done
    return 1
}

rollback_is_compatible() {
    # Single decision entry for automatic recovery and manual rollback.
    # mode=auto never accepts an unknown or changed schema.
    local target="$1" mode="$2" current target_hash target_json current_json
    current=$(schema_hash) || {
        fail "cannot read the applied migration set; refusing to restart $target"
        return 1
    }
    [ -n "$current" ] || { fail "empty schema result; refusing to restart $target"; return 1; }
    target_json=$(schema_normalize < "$SCHEMA_DIR/$target.json" 2>/dev/null || true)
    if [ -z "$target_json" ]; then
        if [ "$mode" = "auto" ] || [ "$ALLOW_UNKNOWN_SCHEMA_ROLLBACK" != "1" ] || [ -z "$ROLLBACK_REASON" ]; then
            fail "no recorded schema (missing or invalid) for $target; refusing to restart it"
            fail "set ROLLBACK_REASON and ALLOW_UNKNOWN_SCHEMA_ROLLBACK=1 only after checking showmigrations"
            return 1
        fi
        current_json=$(schema_json) || {
            fail "cannot read the current schema; unknown-schema rollback stays refused"
            return 1
        }
        if security_migration_ahead "$target" "$current_json"; then
            fail "the current database has the authentication-boundary migration and $target does not; refusing"
            fail "unknown-schema overrides do not bypass the authentication check"
            return 1
        fi
        say "ALLOW_UNKNOWN_SCHEMA_ROLLBACK=1 with a written reason: compatibility unknown, auth boundary checked"
        return 0
    fi
    target_hash=$(printf '%s' "$target_json" | sha256sum | cut -d' ' -f1)
    if [ "$current" = "$target_hash" ]; then
        return 0
    fi
    current_json=$(schema_json) || {
        fail "cannot read the current schema; refusing the old image"
        return 1
    }
    if security_migration_ahead "$target" "$current_json"; then
        fail "an authentication-boundary migration was applied after $target; refusing to restart it"
        fail "use a forward fix; this is not overridable by the generic forward-schema flag"
        return 1
    fi
    if [ "$mode" = "auto" ]; then
        fail "database schema changed after $target; automatic recovery refuses the old image"
        fail "leave the new image in place and fix forward, or run a manual rollback with a written reason"
        return 1
    fi
    if [ "$ALLOW_FORWARD_SCHEMA_ROLLBACK" != "1" ] || [ -z "$ROLLBACK_REASON" ]; then
        fail "database schema is ahead of $target; refusing the old image"
        fail "set ROLLBACK_REASON and ALLOW_FORWARD_SCHEMA_ROLLBACK=1 only after reviewing showmigrations"
        return 1
    fi
    say "ALLOW_FORWARD_SCHEMA_ROLLBACK=1 with a written reason: old code against a newer schema, no DB restore"
    return 0
}

verify_recovered() {
    # The old image is only "back" when the container really runs that image and
    # passes the same liveness/readiness gate as a deploy. A successful
    # `compose up` is not enough.
    local target="$1" expected actual
    expected="$IMAGE_REPO:$target"
    actual=$(docker inspect -f '{{.Config.Image}}' newsblur_web 2>/dev/null || true)
    expected_id=$(docker image inspect -f '{{.Id}}' "$expected" 2>/dev/null || true)
    actual_id=$(docker inspect -f '{{.Image}}' newsblur_web 2>/dev/null || true)
    if [ "$actual" != "$expected" ] || [ -z "$expected_id" ] || [ "$actual_id" != "$expected_id" ]; then
        fail "recovery verification: running '$actual' ($actual_id), expected '$expected' ($expected_id)"
        return 1
    fi
    if ! wait_for_health; then
        fail "recovery verification: the previous image is not healthy"
        return 1
    fi
    say "recovery verified: $expected is running and healthy"
    return 0
}

bring_back_previous() {
    local target="$1" mode="${2:-auto}"
    if ! rollback_is_compatible "$target" "$mode"; then
        return 1
    fi
    restore_config
    if ! docker compose -f "$COMPOSE_FILE" up -d; then
        fail "the previous image did not come back cleanly; inspect: docker compose -f $COMPOSE_FILE ps"
        return 1
    fi
    verify_recovered "$target"
}

http_code() {
    # $1 = path, accepts 200 only for health endpoints; /welcome also answers 301/302
    curl -s -o /dev/null -w '%{http_code}' -H "Host: $HC_HOST" "http://127.0.0.1:8080$1" || true
}

wait_for_health() {
    local status="" code wcode i
    for i in $(seq 1 40); do
        status=$(docker inspect -f '{{.State.Health.Status}}' newsblur_web 2>/dev/null || echo missing)
        [ "$status" = "healthy" ] && break
        sleep 3
    done
    say "container liveness: ${status:-unknown}"
    [ "$status" = "healthy" ] || return 1

    code=$(http_code /_health/ready)
    if [ "$code" = "404" ]; then
        say "readiness endpoint absent in this image; falling back to /welcome"
        code=$(http_code /welcome)
        case "$code" in 200|301|302) ;; *) say "readiness -> $code"; return 1 ;; esac
    elif [ "$code" != "200" ]; then
        say "readiness -> $code"
        return 1
    fi
    say "readiness -> $code"

    wcode="000"
    for i in $(seq 1 60); do
        wcode=$(http_code /_health/worker)
        [ "$wcode" = "200" ] && break
        [ "$wcode" = "404" ] && break
        sleep 3
    done
    if [ "$wcode" = "404" ]; then
        say "worker endpoint absent in this image; skipped"
    else
        say "worker heartbeat -> $wcode"
        [ "$wcode" = "200" ] || return 1
    fi
    return 0
}

record_schema() {
    local tag="$1" payload
    payload=$(schema_json || true)
    case "$payload" in
        *'"applied"'*|*'"migrations"'*) ;;
        *) say "WARNING: could not record the applied migration set for $tag"; return 1 ;;
    esac
    [ -n "$payload" ] || { say "WARNING: empty schema record for $tag"; return 1; }
    mkdir -p "$SCHEMA_DIR"
    printf '%s\n' "$payload" > "$SCHEMA_DIR/$tag.json"
    printf '%s' "$payload" | sha256sum | cut -d' ' -f1 > "$SCHEMA_DIR/$tag.sha256"
}

lineage_deploy_failed() {
    local reason="$1"
    lineage_tool deploy-failed "$TARGET_TAG" "$reason" "$IMAGE_REPO" "$STATE_DIR" "$LEASE_DAYS" \
        || say "WARNING: could not record the failed candidate in deploy lineage"
}

lineage_rollback_failed() {
    local target="$1" reason="$2"
    lineage_tool rollback-failed "$target" "$reason" "$IMAGE_REPO" "$STATE_DIR" "$LEASE_DAYS" \
        || say "WARNING: could not record the failed rollback in deploy lineage"
}

do_deploy() {
    local TAG="$TARGET_TAG" IMAGE PREV PREVIOUS IRREVERSIBLE=0 PENDING=0 MAINTENANCE=0 AUDIT_JSON=""
    IMAGE="$IMAGE_REPO:$TAG"
    [ -n "$TAG" ] || { fail "deploy needs a tag"; exit 1; }

    acquire_lock

    say "deploying $IMAGE"
    docker image inspect "$IMAGE" > /dev/null || { fail "image $IMAGE is missing on the host"; exit 1; }
    if [ "$CANDIDATE_IMAGE_BYTES" = "0" ]; then
        CANDIDATE_IMAGE_BYTES="$(docker image inspect -f '{{.Size}}' "$IMAGE" 2>/dev/null || echo 0)"
        case "$CANDIDATE_IMAGE_BYTES" in ''|*[!0-9]*) CANDIDATE_IMAGE_BYTES=0 ;; esac
    fi
    [ "$CANDIDATE_IMAGE_BYTES" -gt 0 ] || { fail "candidate image size is unknown; refusing to deploy"; exit 1; }
    [ -f .env ] || { fail ".env is missing"; exit 1; }
    docker inspect -f '{{.State.Running}}' newsblur_db_postgres 2>/dev/null | grep -q true \
        || { fail "newsblur_db_postgres is not running"; exit 1; }
    docker compose -f .docker-compose.yml.new config -q \
        || { fail "deploy/docker-compose.prod.yml does not validate against .env"; exit 1; }

    if ! lineage_tool prepare "$TAG" "$IMAGE_REPO" "$STATE_DIR" "$DEPLOY_ID" "$LEASE_DAYS" >/dev/null; then
        fail "deploy lineage refused candidate $TAG; nothing was changed"
        exit 1
    fi

    PREV=$(state_get current_tag)
    if [ -z "$PREV" ]; then
        PREV=$(grep -E '^RSSNEWS_IMAGE=' .env 2>/dev/null | cut -d= -f2- | sed 's/.*://' || true)
    fi
    PREVIOUS=$(state_get previous_tag)
    write_state "preflight" "${PREV:-}" "${PREVIOUS:-}" "$TAG"
    say "current: ${PREV:-<bind-mount stack>}  candidate: $TAG  previous: ${PREVIOUS:-<none>}"

    # 1. Verified backup before anything is rewritten.
    write_state "backup" "${PREV:-}" "${PREVIOUS:-}" "$TAG"
    if [ "$BACKUP_MODE" = "db" ]; then
        BACKUP_OK=0
        backup_db || BACKUP_OK=$?
    else
        BACKUP_OK=0
        backup_full || BACKUP_OK=$?
    fi
    if [ "$BACKUP_OK" != "0" ]; then
        write_state "backup_failed" "${PREV:-}" "${PREVIOUS:-}" "$TAG" "nothing was changed mode=$BACKUP_MODE"
        lineage_deploy_failed "backup_failed mode=$BACKUP_MODE"
        exit 1
    fi

    # 2. Snapshot the two files this deploy rewrites.
    cp -a .env ".env.bak-$STAMP"
    cp -a "$COMPOSE_FILE" "$COMPOSE_FILE.bak-$STAMP"
    if [ -f docker-compose.override.yml ]; then
        mv docker-compose.override.yml "docker-compose.override.yml.bak-$STAMP"
        say "disabled docker-compose.override.yml (kept as .bak-$STAMP)"
    fi
    mv .docker-compose.yml.new "$COMPOSE_FILE"
    printf '%s\n' "$TAG" > .candidate-tag

    if grep -qE '^RSSNEWS_IMAGE=' .env; then
        sed -i "s|^RSSNEWS_IMAGE=.*|RSSNEWS_IMAGE=$IMAGE|" .env
    else
        printf 'RSSNEWS_IMAGE=%s\n' "$IMAGE" >> .env
    fi
    if ! grep -qE '^HEALTHCHECK_HOST=' .env; then
        HC=$(sed -n 's|^NEWSBLUR_URL=[a-z]*://\([^/:]*\).*|\1|p' .env | tail -1)
        printf 'HEALTHCHECK_HOST=%s\n' "${HC:-localhost}" >> .env
    fi
    HC_HOST=$(sed -n 's/^HEALTHCHECK_HOST=//p' .env | tail -1)
    HC_HOST=${HC_HOST:-localhost}
    say "RSSNEWS_IMAGE=$IMAGE (Host header: $HC_HOST)"

    # 3. Refuse unacknowledged irreversible migrations before touching the schema.
    write_state "migrating" "${PREV:-}" "${PREVIOUS:-}" "$TAG"
    if ! AUDIT_JSON=$(docker compose -f "$COMPOSE_FILE" run --rm -T --no-deps --entrypoint python newsblur_web manage.py migration_audit --pending --json 2>/dev/null); then
        fail "could not audit pending migrations"
        bring_back_previous "${PREV:-}" auto || true
        write_state "migration_failed" "${PREV:-}" "${PREVIOUS:-}" "$TAG" "migration audit failed"
        lineage_deploy_failed "migration_audit_failed"
        exit 1
    fi
    if ! PENDING_COUNTS=$(printf '%s' "$AUDIT_JSON" | pending_counts); then
        fail "could not parse the pending migration audit; refusing to change the schema"
        lineage_deploy_failed "pending_migration_audit_unparsed"
        exit 1
    fi
    read -r PENDING IRREVERSIBLE <<< "$PENDING_COUNTS"
    if [ "$IRREVERSIBLE" != "0" ]; then
        printf '%s\n' "$AUDIT_JSON"
        if [ "$ALLOW_IRREVERSIBLE_MIGRATIONS" != "1" ]; then
            fail "$IRREVERSIBLE pending migration(s) destroy data and are not acknowledged"
            fail "review the plan above, then re-run with ALLOW_IRREVERSIBLE_MIGRATIONS=1"
            fail "backup kept at: ${BACKUP_FILE:-none}"
            bring_back_previous "${PREV:-}" auto || true
            write_state "aborted_irreversible" "${PREV:-}" "${PREVIOUS:-}" "$TAG" "backup=${BACKUP_FILE:-none}"
            lineage_deploy_failed "aborted_irreversible"
            exit 1
        fi
        say "ALLOW_IRREVERSIBLE_MIGRATIONS=1: applying $IRREVERSIBLE acknowledged migration(s)"
    fi

    if [ "$PENDING" != "0" ]; then
        say "$PENDING pending migration(s): stopping web and workers before touching the schema"
        if ! docker compose -f "$COMPOSE_FILE" stop newsblur_web; then
            fail "could not enter maintenance mode; no migration was attempted"
            bring_back_previous "${PREV:-}" auto || true
            write_state "migration_failed" "${PREV:-}" "${PREVIOUS:-}" "$TAG" "backup=${BACKUP_FILE:-none} maintenance_failed=yes"
            lineage_deploy_failed "maintenance_stop_failed"
            exit 1
        fi
        MAINTENANCE=1
        write_state "migrating" "${PREV:-}" "${PREVIOUS:-}" "$TAG" "backup=${BACKUP_FILE:-none} maintenance=stopped pending=$PENDING"
    fi

    SCHEMA_BEFORE=$(schema_hash || true)
    if ! docker compose -f "$COMPOSE_FILE" run --rm -T --no-deps --entrypoint python newsblur_web manage.py migrate --noinput < /dev/null; then
        SCHEMA_AFTER=$(schema_hash || true)
        if [ "$MAINTENANCE" = "1" ]; then
            fail "migration failed; web and workers are stopped, so no incompatible old process is serving"
        else
            fail "migration failed; no schema-changing migration was pending, so the old container may still serve"
        fi
        fail "the database was NOT restored"
        fail "each Django migration is atomic on PostgreSQL, but earlier ones in this run may be applied"
        fail "inspect: docker compose -f $COMPOSE_FILE exec -T newsblur_web python manage.py showmigrations"
        fail "verified backup: ${BACKUP_FILE:-none} (manual restore only, see docs/DEPLOYMENT.md)"
        if [ -z "$SCHEMA_BEFORE" ] || [ -z "$SCHEMA_AFTER" ] || [ "$SCHEMA_BEFORE" != "$SCHEMA_AFTER" ]; then
            fail "the applied migration set changed or is unreadable; refusing automatic recovery"
            write_state "migration_failed_schema_changed" "${PREV:-}" "${PREVIOUS:-}" "$TAG" "backup=${BACKUP_FILE:-none} schema_changed=yes maintenance=${MAINTENANCE}"
            lineage_deploy_failed "migration_failed_schema_changed"
            exit 1
        fi
        if bring_back_previous "${PREV:-}" auto; then
            write_state "migration_failed" "${PREV:-}" "${PREVIOUS:-}" "$TAG" "backup=${BACKUP_FILE:-none} schema_changed=no"
            lineage_deploy_failed "migration_failed"
        else
            write_state "migration_failed_rollback_refused" "${PREV:-}" "${PREVIOUS:-}" "$TAG" "backup=${BACKUP_FILE:-none} schema_changed=no"
            lineage_deploy_failed "migration_failed_rollback_refused"
        fi
        exit 1
    fi
    if ! record_schema "$TAG"; then
        fail "could not record the applied migration set for $TAG"
        lineage_deploy_failed "schema_record_failed"
        exit 1
    fi
    if ! lineage_tool record-schema "$TAG" "$STATE_DIR"; then
        fail "could not record the candidate schema hash in deploy lineage"
        lineage_deploy_failed "lineage_schema_record_failed"
        exit 1
    fi

    # 4. Swap the containers.
    write_state "swapping" "${PREV:-}" "${PREVIOUS:-}" "$TAG"
    if ! docker compose -f "$COMPOSE_FILE" up -d; then
        fail "docker compose up -d failed; checking whether the previous image is safe to restore"
        if bring_back_previous "${PREV:-}" auto; then
            write_state "start_failed" "${PREV:-}" "${PREVIOUS:-}" "$TAG" "backup=${BACKUP_FILE:-none}"
            lineage_deploy_failed "compose_up_failed"
        else
            write_state "start_failed_rollback_refused" "${PREV:-}" "${PREVIOUS:-}" "$TAG" "backup=${BACKUP_FILE:-none}"
            lineage_deploy_failed "compose_up_failed_rollback_refused"
        fi
        exit 1
    fi

    # 5. Liveness, readiness (postgres + redis) and the celery heartbeat.
    write_state "health_checking" "${PREV:-}" "${PREVIOUS:-}" "$TAG"
    if ! wait_for_health; then
        fail "health gate failed; checking whether the previous image is safe to restore"
        if bring_back_previous "${PREV:-}" auto; then
            write_state "rolled_back" "${PREV:-}" "${PREVIOUS:-}" "$TAG" "backup=${BACKUP_FILE:-none}"
            lineage_deploy_failed "health_gate_failed"
        else
            write_state "health_failed_rollback_refused" "${PREV:-}" "${PREVIOUS:-}" "$TAG" "backup=${BACKUP_FILE:-none}"
            lineage_deploy_failed "health_gate_failed_rollback_refused"
        fi
        exit 1
    fi

    if ! lineage_tool deploy-success "$TAG" "$IMAGE_REPO" "$STATE_DIR" "$LEASE_DAYS"; then
        fail "health gate passed but deploy lineage could not record the new runtime"
        lineage_deploy_failed "lineage_deploy_success_failed"
        write_state "lineage_failed" "$TAG" "${PREV:-}" "$TAG" "runtime_health_passed=yes lineage_failed=yes"
        exit 1
    fi
    rm -f .candidate-tag
    printf '%s\n' "$STAMP" > .last-deploy-stamp
    write_state "succeeded" "$TAG" "${PREV:-}" "$TAG" "backup=${BACKUP_FILE:-none}"
    say "deployed $TAG (previous: ${PREV:-none}); acceptance is still pending"
}

do_rollback() {
    local CURRENT TARGET CURRENT_SCHEMA TARGET_SCHEMA PLAN ROLLBACK_SCHEMA
    acquire_lock
    if ! PLAN=$(lineage_tool rollback-plan "${TARGET_TAG:--}" "$IMAGE_REPO" "$STATE_DIR" "$LEASE_DAYS"); then
        fail "deploy lineage refused the rollback; nothing was changed"
        exit 1
    fi
    IFS=$'\t' read -r CURRENT TARGET <<< "$PLAN"
    [ -n "$TARGET" ] || { fail "no rollback target from deploy lineage"; exit 1; }
    docker image inspect "$IMAGE_REPO:$TARGET" > /dev/null || { fail "image $IMAGE_REPO:$TARGET is missing"; exit 1; }
    if [ "$CANDIDATE_IMAGE_BYTES" = "0" ]; then
        CANDIDATE_IMAGE_BYTES="$(docker image inspect -f '{{.Size}}' "$IMAGE_REPO:$TARGET" 2>/dev/null || echo 0)"
        case "$CANDIDATE_IMAGE_BYTES" in ''|*[!0-9]*) CANDIDATE_IMAGE_BYTES=0 ;; esac
    fi
    [ "$CANDIDATE_IMAGE_BYTES" -gt 0 ] || { fail "rollback image size is unknown"; exit 1; }

    if ! rollback_is_compatible "$TARGET" manual; then
        exit 1
    fi

    BACKUP_OK=0
    if [ "$BACKUP_MODE" = "db" ]; then
        backup_db || BACKUP_OK=$?
    else
        backup_full || BACKUP_OK=$?
    fi
    if [ "$BACKUP_OK" != "0" ]; then
        fail "backup failed; rollback was not attempted"
        exit 1
    fi
    cp -a .env ".env.rollback-$STAMP"
    cp -a "$COMPOSE_FILE" "$COMPOSE_FILE.rollback-$STAMP"
    sed -i "s|^RSSNEWS_IMAGE=.*|RSSNEWS_IMAGE=$IMAGE_REPO:$TARGET|" .env
    HC_HOST=$(sed -n 's/^HEALTHCHECK_HOST=//p' .env | tail -1)
    HC_HOST=${HC_HOST:-localhost}
    say "switching $CURRENT -> $TARGET"
    write_state "rollback_swapping" "$CURRENT" "$TARGET" "$TARGET" "backup=${BACKUP_FILE:-none}"

    if ! docker compose -f "$COMPOSE_FILE" up -d; then
        fail "rollback container start failed; restoring $CURRENT"
        cp -a ".env.rollback-$STAMP" .env
        cp -a "$COMPOSE_FILE.rollback-$STAMP" "$COMPOSE_FILE"
        docker compose -f "$COMPOSE_FILE" up -d || true
        write_state "rollback_failed" "$CURRENT" "$TARGET" "$TARGET"
        lineage_rollback_failed "$TARGET" "rollback_start_failed"
        exit 1
    fi
    if ! wait_for_health; then
        fail "rollback health gate failed; restoring $CURRENT"
        cp -a ".env.rollback-$STAMP" .env
        cp -a "$COMPOSE_FILE.rollback-$STAMP" "$COMPOSE_FILE"
        docker compose -f "$COMPOSE_FILE" up -d || true
        write_state "rollback_failed" "$CURRENT" "$TARGET" "$TARGET"
        lineage_rollback_failed "$TARGET" "rollback_health_failed"
        exit 1
    fi

    ROLLBACK_SCHEMA=$(schema_hash || true)
    if [ -z "$ROLLBACK_SCHEMA" ]; then
        fail "cannot read the applied schema after rollback; refusing to record success"
        lineage_rollback_failed "$TARGET" "rollback_schema_unreadable"
        write_state "rollback_lineage_failed" "$TARGET" "$CURRENT" "$TARGET" "schema_unreadable=yes"
        exit 1
    fi
    if ! lineage_tool rollback-success "$TARGET" "$IMAGE_REPO" "$STATE_DIR" "$LEASE_DAYS" "$ROLLBACK_SCHEMA"; then
        fail "rollback health gate passed but deploy lineage could not record it"
        lineage_rollback_failed "$TARGET" "lineage_rollback_success_failed"
        write_state "rollback_lineage_failed" "$TARGET" "$CURRENT" "$TARGET" "runtime_health_passed=yes lineage_failed=yes"
        exit 1
    fi
    write_state "rolled_back" "$TARGET" "$CURRENT" "$TARGET" "backup=${BACKUP_FILE:-none}"
    say "rolled back to $TARGET (was $CURRENT); acceptance state unchanged"
}

do_accept() {
    local SCHEMA
    acquire_lock
    [ -n "$TARGET_TAG" ] || { fail "accept requires a tag"; exit 1; }
    SCHEMA=$(schema_hash || true)
    if [ -z "$SCHEMA" ]; then
        fail "cannot read the current schema hash; acceptance of $TARGET_TAG refused"
        exit 1
    fi
    if ! lineage_tool accept "$TARGET_TAG" "$IMAGE_REPO" "$STATE_DIR" "$EXTRA_ARG" "$SCHEMA" "$LEASE_DAYS"; then
        fail "acceptance of $TARGET_TAG was refused"
        exit 1
    fi
    say "accepted $TARGET_TAG as last_known_good"
}

do_reject() {
    acquire_lock
    [ -n "$TARGET_TAG" ] || { fail "reject requires a tag"; exit 1; }
    if ! lineage_tool reject "$TARGET_TAG" "$EXTRA_ARG" "$IMAGE_REPO" "$STATE_DIR" "$DEPLOY_ID" "$LEASE_DAYS"; then
        fail "rejection of $TARGET_TAG was refused"
        exit 1
    fi
    say "recorded $TARGET_TAG as rejected"
}

do_pointer_check() {
    # Read-only: no lock, no backup, no state or lineage write.
    lineage_tool pointer-check "$IMAGE_REPO" "$STATE_DIR"
}

case "$MODE" in
    deploy)        do_deploy ;;
    rollback)      do_rollback ;;
    accept)        do_accept ;;
    reject)        do_reject ;;
    pointer-check) do_pointer_check ;;
    *) fail "unknown mode $MODE"; exit 1 ;;
esac
