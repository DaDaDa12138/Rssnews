"""Exercise deploy/release.sh end to end against fake ssh/docker/curl binaries.

The point is not to test Docker. It is to test the deploy state machine that has
already caused real incidents: rollback reading the tag it just wrote, `set -e`
skipping the rollback branch, and a deploy reporting success before celery came
up. Every scenario below runs the real script, in a temporary "remote" directory,
with PATH stubs that record what it asked the host to do.

Run:  python3 -m unittest discover -s deploy/tests -p 'test_*.py' -v
"""

import hashlib
import json
import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
RELEASE = REPO_ROOT / "deploy" / "release.sh"

FAKE_SSH = """#!/usr/bin/env bash
shift 2          # -F <config>
shift            # host
exec "$@"
"""

FAKE_SCP = """#!/usr/bin/env bash
shift 2          # -F <config>
src="$1"; dst="$2"
dst="${dst#*:}"
cp "$src" "$dst"
"""

FAKE_SLEEP = """#!/usr/bin/env bash
exit 0
"""

# A deploy stamp has one-second resolution. Tests that deploy more than once
# in a row need distinct backup names without sleeping, so only the stamp
# format advances; every other date query goes to the real binary.
FAKE_DATE = r'''#!/usr/bin/env python3
import datetime, os, subprocess, sys

args = sys.argv[1:]
if args == ["-u", "+%Y%m%d-%H%M%S"]:
    counter = os.path.join(os.environ["FAKE_STATE_DIR"], "stamp-counter")
    try:
        value = int(open(counter, encoding="utf-8").read().strip())
    except Exception:
        value = 0
    value += 1
    with open(counter, "w", encoding="utf-8") as handle:
        handle.write(str(value))
    base = int(subprocess.check_output(["/usr/bin/date", "-u", "+%s"], text=True).strip())
    stamp = datetime.datetime.fromtimestamp(
        base + value, datetime.timezone.utc
    ).strftime("%Y%m%d-%H%M%S")
    sys.stdout.write(stamp + "\n")
    sys.exit(0)
os.execv("/usr/bin/date", ["date"] + args)
'''

FAKE_CURL = """#!/usr/bin/env python3
import os, sys
args = sys.argv[1:]
url = args[-1]
code = "200"
if url.endswith("/_health/ready"):
    code = os.environ.get("FAKE_READY_CODE", "200")
elif url.endswith("/_health/worker"):
    code = os.environ.get("FAKE_WORKER_CODE", "200")
elif url.endswith("/welcome"):
    code = os.environ.get("FAKE_WELCOME_CODE", "200")
if os.path.exists(os.path.join(os.environ.get("FAKE_STATE_DIR", ""), "recovered")):
    if url.endswith("/_health/ready"):
        code = os.environ.get("FAKE_RECOVERY_READY_CODE", "200")
    elif url.endswith("/_health/worker"):
        code = os.environ.get("FAKE_RECOVERY_WORKER_CODE", "200")
elif url.endswith("/_health/live"):
    code = os.environ.get("FAKE_LIVE_CODE", "200")
sys.stdout.write(code)
"""

FAKE_DOCKER = r'''#!/usr/bin/env python3
import hashlib, json, os, sys

args = sys.argv[1:]
state_dir = os.environ["FAKE_STATE_DIR"]
log_path = os.path.join(state_dir, "docker.log")

def log():
    with open(log_path, "a", encoding="utf-8") as handle:
        handle.write(" ".join(args) + "\n")

def flag(name, default="0"):
    return os.environ.get(name, default)

def load_json_file(name, default):
    try:
        with open(os.path.join(state_dir, name), encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else default
    except Exception:
        return default

def tag_of(ref):
    return ref.rsplit(":", 1)[-1] if ":" in ref else ref

def image_id_for(tag):
    overrides = load_json_file("tag_ids.json", {})
    raw = os.environ.get("FAKE_TAG_IDS")
    if raw:
        try:
            overrides.update(json.loads(raw))
        except Exception:
            pass
    if tag in overrides:
        return overrides[tag]
    return "sha256:" + hashlib.sha256(("image:" + tag).encode()).hexdigest()

def tag_missing(tag):
    if "missing" in tag:
        return True
    names = [x.strip() for x in os.environ.get("FAKE_MISSING_IMAGES", "").split(",") if x.strip()]
    return tag in names

def env_image_tag():
    env_path = os.path.join(os.environ.get("REMOTE_DIR", "."), ".env")
    image = "rssnews/web:old-1"
    try:
        with open(env_path, encoding="utf-8") as handle:
            for line in handle:
                if line.startswith("RSSNEWS_IMAGE="):
                    image = line.split("=", 1)[1].strip()
    except OSError:
        pass
    return tag_of(image)

def running_container():
    data = load_json_file("container.json", {})
    if data.get("tag"):
        tag = str(data["tag"])
        return tag, data.get("image_id") or image_id_for(tag)
    tag = env_image_tag()
    return tag, image_id_for(tag)

def container_env(tag):
    commit = hashlib.sha1(("commit:" + tag).encode()).hexdigest()
    return ["RUNTIME_COMMIT=" + commit, "APP_VERSION=0.53.0"]

def compose_run_command():
    # compose -f FILE run --rm -T --no-deps --entrypoint python newsblur_web manage.py ...
    if "manage.py" in args:
        return args[args.index("manage.py") + 1:]
    return []

log()

if args[:1] == ["image"]:
    if args[1] == "inspect":
        ref = args[-1]
        tag = tag_of(ref)
        if tag_missing(tag):
            sys.exit(1)
        template = args[args.index("-f") + 1] if "-f" in args else ""
        if "{{.Size}}" in template:
            print("1048576")
        elif "{{.Id}}" in template:
            print(image_id_for(tag))
        elif "Config.Env" in template:
            print("\n".join(container_env(tag)))
        else:
            print("[]")
        sys.exit(0)
    if args[1] == "ls":
        print("rssnews/web:old-1 1GB now")
        sys.exit(0)

if args[:1] == ["inspect"]:
    template = args[args.index("-f") + 1] if "-f" in args else ""
    tag, image_id = running_container()
    if "Health.Status" in template:
        print(flag("FAKE_HEALTH", "healthy"))
    elif "State.Running" in template:
        print("true")
    elif template == "{{.Image}}":
        print(image_id)
    elif "Config.Image" in template:
        print("rssnews/web:" + tag)
    else:
        print("{}")
    sys.exit(0)

if args[:1] == ["exec"]:
    if "pg_dump" in args:
        if flag("FAKE_BACKUP_FAIL") == "1":
            sys.exit(1)
        sys.stdout.write("PGDMPfake-backup-bytes")
        sys.exit(0)
    if "pg_restore" in args:
        sys.exit(1 if flag("FAKE_BACKUP_VERIFY_FAIL") == "1" else 0)
    if "migration_audit" in args:
        print(os.environ.get("FAKE_SCHEMA", '{"applied":["a.1"]}'))
        sys.exit(0)
    sys.exit(0)

if args[:1] == ["compose"]:
    command = compose_run_command()
    if "migration_audit" in command and "--schema" in command:
        after = os.environ.get("FAKE_SCHEMA_AFTER")
        marker = os.path.join(state_dir, "migrate-attempted")
        print(after if after and os.path.exists(marker) else os.environ.get("FAKE_SCHEMA", '{"applied":["a.1"]}'))
        sys.exit(0)
    if "migration_audit" in command:
        print(os.environ.get("FAKE_AUDIT_JSON", '{"pending_count":0,"unacknowledged_count":0}'))
        sys.exit(0)
    if "migrate" in command:
        open(os.path.join(state_dir, "migrate-attempted"), "w").close()
        sys.exit(int(flag("FAKE_MIGRATE_EXIT")))
    if "up" in args:
        tag = env_image_tag()
        data = load_json_file("container.json", {})
        data["tag"] = tag
        data["image_id"] = image_id_for(tag)
        with open(os.path.join(state_dir, "container.json"), "w", encoding="utf-8") as handle:
            json.dump(data, handle)
        if tag == "old-1":
            open(os.path.join(state_dir, "recovered"), "w").close()
        marker = os.path.join(state_dir, "up-failed-once")
        if flag("FAKE_UP_EXIT") == "1" and not os.path.exists(marker):
            open(marker, "w").close()
            sys.exit(1)
        sys.exit(0)
    if "ps" in args:
        tag, _ = running_container()
        print("newsblur_web rssnews/web:%s Up" % tag)
        sys.exit(0)

sys.exit(0)
'''


class ReleaseScriptTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="r01-release-"))
        self.remote = self.tmp / "remote"
        self.backups = self.tmp / "backups"
        self.bin = self.tmp / "bin"
        self.state_dir = self.tmp / "state"
        for path in (self.remote, self.backups, self.bin, self.state_dir):
            path.mkdir(parents=True)

        self._write_executable("ssh", FAKE_SSH)
        self._write_executable("scp", FAKE_SCP)
        self._write_executable("sleep", FAKE_SLEEP)
        self._write_executable("date", FAKE_DATE)
        self._write_executable("curl", FAKE_CURL)
        self._write_executable("docker", FAKE_DOCKER)

        (self.remote / "docker-compose.yml").write_text("services: {}\n")
        (self.remote / "docker" / "volumes" / "postgres").mkdir(parents=True)
        (self.remote / ".env").write_text(
            "RSSNEWS_IMAGE=rssnews/web:old-1\nNEWSBLUR_URL=http://localhost:8080\n"
        )
        (self.remote / ".last-good-tag").write_text("old-1\n")
        (self.remote / ".previous-good-tag").write_text("older-0\n")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _write_executable(self, name, content):
        path = self.bin / name
        path.write_text(content)
        path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    def run_release(self, *args, **env):
        environment = {
            "PATH": f"{self.bin}:{os.environ['PATH']}",
            "HOME": os.environ.get("HOME", "/tmp"),
            "SSH_CONFIG": "/dev/null",
            "REMOTE": "rssnews",
            "REMOTE_DIR": str(self.remote),
            "BACKUP_DIR": str(self.backups),
            "IMAGE_REPO": "rssnews/web",
            "FAKE_STATE_DIR": str(self.state_dir),
            "DOCKER_ROOT": str(self.remote / "docker"),
            "R12_BACKUP_MODE": "db",
            # The fake host runs on the test runner's filesystem; the real
            # capacity gate is exercised separately against temporary mounts.
            "MIN_FREE_BYTES": "0",
            "EXTRA_PEAK_BYTES": "0",
            "DEFAULT_FULL_ESTIMATE_BYTES": "0",
            "MAX_USE_PCT": "100",
            "MAX_INODE_PCT": "100",
        }
        environment.update({key: str(value) for key, value in env.items()})
        return subprocess.run(
            ["bash", str(RELEASE), *args],
            cwd=str(REPO_ROOT),
            env=environment,
            capture_output=True,
            text=True,
            timeout=60,
        )

    def state(self):
        path = self.remote / ".deploy-state"
        if not path.exists():
            return {}
        result = {}
        for line in path.read_text().splitlines():
            if "=" in line:
                key, value = line.split("=", 1)
                result[key] = value
        return result

    def env_text(self):
        return (self.remote / ".env").read_text()

    def set_current_env(self, tag):
        (self.remote / ".env").write_text(
            "RSSNEWS_IMAGE=rssnews/web:%s\nNEWSBLUR_URL=http://localhost:8080\n" % tag
        )
        (self.state_dir / "container.json").write_text(json.dumps({
            "tag": tag,
            "image_id": "sha256:" + hashlib.sha256(("image:" + tag).encode()).hexdigest(),
        }))

    def lineage(self):
        path = self.remote / ".deploy-lineage.json"
        if not path.exists():
            return {}
        return json.loads(path.read_text())

    def record_schema(self, tag, payload='{"applied":["a.1"]}'):
        history = self.remote / ".deploy-history"
        history.mkdir(exist_ok=True)
        digest = hashlib.sha256(payload.encode()).hexdigest()
        (history / (tag + ".sha256")).write_text(digest + "\n")
        (history / (tag + ".json")).write_text(payload + "\n")
        return digest

    def test_pending_migration_stops_web_before_migrate(self):
        self.record_schema("old-1")
        audit = json.dumps({"unacknowledged_count": 0, "pending_count": 2, "migrations": []})
        result = self.run_release("deploy", "new-1", FAKE_AUDIT_JSON=audit)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        log = (self.state_dir / "docker.log").read_text()
        stop_at = log.index("stop newsblur_web")
        migrate_at = log.index("manage.py migrate")
        self.assertLess(stop_at, migrate_at)

    def test_malformed_pending_audit_is_not_treated_as_zero(self):
        self.record_schema("old-1")
        result = self.run_release(
            "deploy", "new-1", FAKE_AUDIT_JSON='{"unacknowledged_count": 0}'
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("could not parse the pending migration audit", result.stderr)
        log = (self.state_dir / "docker.log").read_text()
        self.assertNotIn("manage.py migrate", log)

    def test_remote_program_is_a_file_not_an_expanding_heredoc(self):
        release = RELEASE.read_text()
        remote = (REPO_ROOT / "deploy" / "remote-release.sh").read_text()
        self.assertNotIn("<<REMOTE_SCRIPT", release)
        self.assertIn("deploy/remote-release.sh", release)
        self.assertIn('MODE="$1"', remote)
        self.assertIn("{{.Id}}", remote)
    def test_no_pending_migration_keeps_web_serving(self):
        self.record_schema("old-1")
        audit = json.dumps({"unacknowledged_count": 0, "pending_count": 0, "migrations": []})
        result = self.run_release("deploy", "new-1", FAKE_AUDIT_JSON=audit)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        log = (self.state_dir / "docker.log").read_text()
        self.assertNotIn("stop newsblur_web", log)

    def test_changed_schema_failure_does_not_restart_old_image(self):
        self.record_schema("old-1")
        audit = json.dumps({"unacknowledged_count": 0, "pending_count": 1, "migrations": []})
        result = self.run_release(
            "deploy",
            "new-1",
            FAKE_AUDIT_JSON=audit,
            FAKE_MIGRATE_EXIT="1",
            FAKE_SCHEMA_AFTER='{"migrations":["a.1","b.2"]}',
        )
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.state()["phase"], "migration_failed_schema_changed")
        log = (self.state_dir / "docker.log").read_text()
        self.assertEqual(log.count("compose -f docker-compose.yml up"), 0)
        self.assertIn("RSSNEWS_IMAGE=rssnews/web:new-1", self.env_text())

    def test_malformed_schema_is_not_a_known_state(self):
        self.record_schema("old-1")
        (self.remote / ".deploy-state").write_text(
            "phase=succeeded\ncurrent_tag=new-1\nprevious_tag=old-1\n"
        )
        self.set_current_env("new-1")
        result = self.run_release(
            "rollback",
            "old-1",
            FAKE_SCHEMA='{"applied":["a.1","a.1"]}',
            ALLOW_FORWARD_SCHEMA_ROLLBACK="1",
            ROLLBACK_REASON="test",
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("cannot read the applied migration set", result.stderr)
        self.assertIn("RSSNEWS_IMAGE=rssnews/web:new-1", self.env_text())

    def test_unknown_schema_override_still_refuses_auth_migration(self):
        (self.remote / ".deploy-state").write_text(
            "phase=succeeded\ncurrent_tag=new-1\nprevious_tag=old-1\n"
        )
        self.set_current_env("new-1")
        result = self.run_release(
            "rollback",
            "old-1",
            FAKE_SCHEMA='{"migrations":["a.1","profile.0005_rotate_secret_tokens"]}',
            ALLOW_UNKNOWN_SCHEMA_ROLLBACK="1",
            ROLLBACK_REASON="test",
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("unknown-schema overrides do not bypass", result.stderr)
        self.assertIn("RSSNEWS_IMAGE=rssnews/web:new-1", self.env_text())

    def test_recovery_must_pass_health_before_rolled_back(self):
        self.record_schema("old-1")
        result = self.run_release(
            "deploy", "new-1", FAKE_READY_CODE="503", FAKE_RECOVERY_READY_CODE="503"
        )
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.state()["phase"], "health_failed_rollback_refused")
        self.assertIn("recovery verification", result.stderr)

    def test_success_records_current_and_previous(self):
        result = self.run_release("deploy", "new-1")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        state = self.state()
        self.assertEqual(state["phase"], "succeeded")
        self.assertEqual(state["current_tag"], "new-1")
        self.assertEqual(state["previous_tag"], "old-1")
        # Health-gated deploy is not acceptance: legacy compatibility files
        # stay legacy until an explicit accept promotes the runtime.
        self.assertEqual((self.remote / ".last-good-tag").read_text().strip(), "old-1")
        self.assertEqual((self.remote / ".previous-good-tag").read_text().strip(), "older-0")
        lineage = self.lineage()
        self.assertEqual(lineage["current_runtime"]["tag"], "new-1")
        self.assertIsNone(lineage["last_known_good"])
        self.assertEqual(lineage["immediate_previous"]["tag"], "old-1")
        self.assertEqual(lineage["immediate_previous"]["quality"], "unverified")
        self.assertIsNone(lineage["candidate"])
        self.assertIn("RSSNEWS_IMAGE=rssnews/web:new-1", self.env_text())
        self.assertTrue(list(self.backups.glob("*.dump")))

    def test_accept_promotes_only_after_verification(self):
        result = self.run_release("deploy", "new-1")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        result = self.run_release("accept", "new-1", "verified by operator: smoke + worker")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        lineage = self.lineage()
        self.assertEqual(lineage["last_known_good"]["tag"], "new-1")
        self.assertEqual(lineage["last_known_good"]["acceptance_evidence"],
                         "verified by operator: smoke + worker")
        self.assertEqual(lineage["last_known_good"]["image_id"],
                         lineage["current_runtime"]["image_id"])
        self.assertTrue(lineage["last_known_good"]["schema_hash"])
        self.assertEqual((self.remote / ".last-good-tag").read_text().strip(), "new-1")
        self.assertFalse((self.remote / ".previous-good-tag").exists())

    def test_accept_requires_evidence(self):
        result = self.run_release("deploy", "new-1")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        result = self.run_release("accept", "new-1", "")
        self.assertEqual(result.returncode, 1)
        self.assertIn("usage: release.sh accept", result.stderr)
        self.assertIsNone(self.lineage()["last_known_good"])

    def _write_lock(self, pid, host, started):
        lock = self.remote / ".deploy.lock"
        lock.mkdir()
        (lock / "owner").write_text(
            "pid=%s\nhost=%s\nstarted=%s\nid=other-deploy\n" % (pid, host, started)
        )

    def test_dead_lock_owner_is_taken_over(self):
        import socket
        import time

        self._write_lock(999999, socket.gethostname(), int(time.time()))
        result = self.run_release("deploy", "new-1")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse((self.remote / ".deploy.lock").exists())

    def test_live_lock_owner_blocks_a_second_deploy(self):
        import socket
        import time

        self._write_lock(os.getpid(), socket.gethostname(), int(time.time()))
        result = self.run_release("deploy", "new-1")
        self.assertEqual(result.returncode, 75)
        self.assertIn("still alive", result.stderr)
        self.assertEqual(self.env_text(), (self.remote / ".env").read_text())
        self.assertFalse((self.state_dir / "docker.log").exists())

    def test_recent_lock_from_another_host_is_not_stolen(self):
        import time

        self._write_lock(1234, "another-host", int(time.time()))
        result = self.run_release("deploy", "new-1")
        self.assertEqual(result.returncode, 75)

    def test_backup_failure_changes_nothing(self):
        result = self.run_release("deploy", "new-1", FAKE_BACKUP_FAIL="1")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.state()["phase"], "backup_failed")
        self.assertIn("RSSNEWS_IMAGE=rssnews/web:old-1", self.env_text())
        self.assertFalse(list(self.remote.glob(".env.bak-*")))
        self.assertFalse(list(self.backups.glob("*.dump")))

    def test_full_backup_gate_refuses_when_the_backup_fails(self):
        result = self.run_release(
            "deploy", "new-1", FAKE_BACKUP_FAIL="1", R12_BACKUP_MODE="full"
        )
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.state()["phase"], "backup_failed")
        self.assertIn("nothing was changed", self.state()["detail"])
        self.assertIn("RSSNEWS_IMAGE=rssnews/web:old-1", self.env_text())

    def test_migration_failure_restores_env_and_compose(self):
        self.record_schema("old-1")
        result = self.run_release("deploy", "new-1", FAKE_MIGRATE_EXIT="1")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.state()["phase"], "migration_failed")
        self.assertIn("RSSNEWS_IMAGE=rssnews/web:old-1", self.env_text())
        self.assertEqual((self.remote / "docker-compose.yml").read_text(), "services: {}\n")

    def test_migration_failure_that_changed_schema_is_flagged(self):
        self.record_schema("old-1")
        result = self.run_release(
            "deploy",
            "new-1",
            FAKE_MIGRATE_EXIT="1",
            FAKE_SCHEMA_AFTER='{"migrations":["a.1","b.2"]}',
        )
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.state()["phase"], "migration_failed_schema_changed")
        self.assertIn("refusing automatic recovery", result.stderr)

    def test_unacknowledged_irreversible_migration_aborts(self):
        self.record_schema("old-1")
        audit = json.dumps({"pending_count": 2, "unacknowledged_count": 2, "migrations": []})
        result = self.run_release("deploy", "new-1", FAKE_AUDIT_JSON=audit)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.state()["phase"], "aborted_irreversible")
        self.assertIn("RSSNEWS_IMAGE=rssnews/web:old-1", self.env_text())
        log = (self.state_dir / "docker.log").read_text()
        self.assertNotIn("manage.py migrate", log)

    def test_acknowledged_irreversible_migration_proceeds(self):
        audit = json.dumps({"pending_count": 1, "unacknowledged_count": 1})
        result = self.run_release(
            "deploy", "new-1", FAKE_AUDIT_JSON=audit, ALLOW_IRREVERSIBLE_MIGRATIONS="1"
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.state()["phase"], "succeeded")

    def test_container_start_failure_rolls_back(self):
        self.record_schema("old-1")
        result = self.run_release("deploy", "new-1", FAKE_UP_EXIT="1")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.state()["phase"], "start_failed")
        self.assertIn("RSSNEWS_IMAGE=rssnews/web:old-1", self.env_text())

    def test_readiness_failure_rolls_back(self):
        self.record_schema("old-1")
        result = self.run_release("deploy", "new-1", FAKE_READY_CODE="503")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.state()["phase"], "rolled_back")
        self.assertIn("RSSNEWS_IMAGE=rssnews/web:old-1", self.env_text())

    def test_worker_failure_rolls_back(self):
        self.record_schema("old-1")
        result = self.run_release("deploy", "new-1", FAKE_WORKER_CODE="503")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.state()["phase"], "rolled_back")

    def test_rollback_moves_to_previous_tag(self):
        schema = '{"applied":["a.1"]}'
        self.record_schema("old-1", schema)
        (self.remote / ".deploy-state").write_text(
            "phase=succeeded\ncurrent_tag=new-1\nprevious_tag=old-1\n"
        )
        self.set_current_env("new-1")
        self.record_schema("old-1", schema)
        result = self.run_release("rollback", "old-1", FAKE_SCHEMA=schema)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("RSSNEWS_IMAGE=rssnews/web:old-1", self.env_text())
        # Rollback changes the runtime, not the acceptance identity.
        self.assertEqual((self.remote / ".last-good-tag").read_text().strip(), "old-1")
        self.assertEqual((self.remote / ".previous-good-tag").read_text().strip(), "older-0")
        self.assertEqual(self.state()["phase"], "rolled_back")
        lineage = self.lineage()
        self.assertEqual(lineage["current_runtime"]["tag"], "old-1")
        self.assertEqual(lineage["immediate_previous"]["tag"], "new-1")
        self.assertIsNone(lineage["last_known_good"])

    def test_rollback_refuses_when_schema_is_ahead(self):
        schema = '{"applied":["a.1"]}'
        self.record_schema("old-1", schema)
        (self.remote / ".deploy-state").write_text(
            "phase=succeeded\ncurrent_tag=new-1\nprevious_tag=old-1\n"
        )
        self.set_current_env("new-1")
        self.record_schema("old-1", schema)
        result = self.run_release("rollback", "old-1", FAKE_SCHEMA='{"migrations":["a.1","b.2"]}')
        self.assertEqual(result.returncode, 1)
        self.assertIn("RSSNEWS_IMAGE=rssnews/web:new-1", self.env_text())

    def test_rollback_allows_forward_schema_with_flag(self):
        schema = '{"applied":["a.1"]}'
        self.record_schema("old-1", schema)
        (self.remote / ".deploy-state").write_text(
            "phase=succeeded\ncurrent_tag=new-1\nprevious_tag=old-1\n"
        )
        self.set_current_env("new-1")
        self.record_schema("old-1", schema)
        result = self.run_release(
            "rollback",
            "old-1",
            FAKE_SCHEMA='{"migrations":["a.1","b.2"]}',
            ALLOW_FORWARD_SCHEMA_ROLLBACK="1",
            ROLLBACK_REASON="test reviewed showmigrations",
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("RSSNEWS_IMAGE=rssnews/web:old-1", self.env_text())

    def test_automatic_recovery_refuses_schema_change(self):
        self.record_schema("old-1")
        result = self.run_release(
            "deploy",
            "new-1",
            FAKE_READY_CODE="503",
            FAKE_SCHEMA_AFTER='{"migrations":["a.1","b.2"]}',
        )
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.state()["phase"], "health_failed_rollback_refused")
        self.assertIn("RSSNEWS_IMAGE=rssnews/web:new-1", self.env_text())
        self.assertIn("automatic recovery refuses", result.stderr)

    def test_manual_rollback_refuses_unreadable_schema(self):
        self.record_schema("old-1")
        (self.remote / ".deploy-state").write_text(
            "phase=succeeded\ncurrent_tag=new-1\nprevious_tag=old-1\n"
        )
        self.set_current_env("new-1")
        result = self.run_release("rollback", "old-1", FAKE_SCHEMA="")
        self.assertEqual(result.returncode, 1)
        self.assertIn("cannot read the applied migration set", result.stderr)
        self.assertIn("RSSNEWS_IMAGE=rssnews/web:new-1", self.env_text())

    def test_manual_rollback_refuses_security_migration_even_with_forward_flag(self):
        schema = '{"applied":["a.1"]}'
        self.record_schema("old-1", schema)
        (self.remote / ".deploy-state").write_text(
            "phase=succeeded\ncurrent_tag=new-1\nprevious_tag=old-1\n"
        )
        self.set_current_env("new-1")
        result = self.run_release(
            "rollback",
            "old-1",
            FAKE_SCHEMA='{"migrations":["a.1","profile.0005_rotate_secret_tokens"]}',
            ALLOW_FORWARD_SCHEMA_ROLLBACK="1",
            ROLLBACK_REASON="test",
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("authentication-boundary migration", result.stderr)
        self.assertIn("RSSNEWS_IMAGE=rssnews/web:new-1", self.env_text())

    def test_manual_rollback_refuses_unknown_schema_without_reason(self):
        (self.remote / ".deploy-state").write_text(
            "phase=succeeded\ncurrent_tag=new-1\nprevious_tag=old-1\n"
        )
        self.set_current_env("new-1")
        result = self.run_release("rollback", "old-1", ALLOW_UNKNOWN_SCHEMA_ROLLBACK="1")
        self.assertEqual(result.returncode, 1)
        self.assertIn("no recorded schema", result.stderr)

    def test_two_switches_rollback_uses_last_known_good(self):
        self.record_schema("old-1")
        result = self.run_release("accept", "old-1", "baseline smoke verified")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        result = self.run_release("deploy", "new-1")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        result = self.run_release("accept", "new-1", "smoke and worker verified")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        result = self.run_release("deploy", "newer-2")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        lineage = self.lineage()
        self.assertEqual(lineage["current_runtime"]["tag"], "newer-2")
        self.assertEqual(lineage["last_known_good"]["tag"], "new-1")
        self.assertEqual(lineage["immediate_previous"]["tag"], "new-1")
        self.assertIn("old-1", [row["tag"] for row in lineage["retired"]])
        result = self.run_release("rollback")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("RSSNEWS_IMAGE=rssnews/web:new-1", self.env_text())
        lineage = self.lineage()
        self.assertEqual(lineage["current_runtime"]["tag"], "new-1")
        self.assertEqual(lineage["last_known_good"]["tag"], "new-1")
        self.assertEqual(lineage["immediate_previous"]["tag"], "newer-2")
        self.assertEqual(self.state()["phase"], "rolled_back")
        self.assertEqual((self.remote / ".last-good-tag").read_text().strip(), "new-1")
        self.assertEqual((self.remote / ".previous-good-tag").read_text().strip(), "old-1")

    def _two_switch_lineage(self):
        self.record_schema("old-1")
        for tag, evidence in (("old-1", "baseline smoke verified"),
                              ("new-1", "smoke and worker verified")):
            if tag != "old-1":
                result = self.run_release("deploy", tag)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            result = self.run_release("accept", tag, evidence)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_pointer_check_reports_valid_lineage_and_compat_pointers(self):
        self._two_switch_lineage()
        lineage_before = (self.remote / ".deploy-lineage.json").read_bytes()
        compat_before = ((self.remote / ".last-good-tag").read_text(),
                         (self.remote / ".previous-good-tag").read_text())
        result = self.run_release("pointer-check")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertTrue(report["ok"], report["issues"])
        self.assertEqual(report["dangling"], [])
        self.assertEqual(report["issues"], [])
        self.assertEqual(report["warnings"], [])
        self.assertTrue(report["current_runtime"]["valid"])
        self.assertEqual(report["current_runtime"]["tag"], "new-1")
        self.assertEqual(report["last_known_good"]["tag"], "new-1")
        self.assertTrue(report["last_known_good"]["valid"])
        self.assertEqual(report["immediate_previous"]["tag"], "old-1")
        self.assertTrue(report["immediate_previous"]["valid"])
        self.assertFalse(report["immediate_previous"]["lease_expired"])
        compat = report["compat_pointers"]
        self.assertTrue(compat[".last-good-tag"]["valid"])
        self.assertTrue(compat[".last-good-tag"]["matches_lineage"])
        self.assertTrue(compat[".previous-good-tag"]["valid"])
        self.assertTrue(compat[".previous-good-tag"]["matches_lineage"])
        self.assertIn("not acceptance evidence", report["legacy_note"])
        # Read-only: no lock, no lineage or compat rewrite.
        self.assertFalse((self.remote / ".deploy.lock").exists())
        self.assertEqual((self.remote / ".deploy-lineage.json").read_bytes(), lineage_before)
        self.assertEqual(((self.remote / ".last-good-tag").read_text(),
                          (self.remote / ".previous-good-tag").read_text()), compat_before)

    def test_pointer_check_reports_dangling_previous_pointer_and_repair(self):
        self._two_switch_lineage()
        result = self.run_release("pointer-check", FAKE_MISSING_IMAGES="old-1")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertFalse(report["ok"])
        dangling = {(row["pointer"], row["tag"]) for row in report["dangling"]}
        self.assertIn(("immediate_previous", "old-1"), dangling)
        self.assertIn((".previous-good-tag", "old-1"), dangling)
        self.assertFalse(report["compat_pointers"][".previous-good-tag"]["valid"])
        self.assertTrue(report["compat_pointers"][".last-good-tag"]["valid"])
        self.assertTrue(any(
            "rm -f %s/.previous-good-tag" % self.remote in line
            for line in report["repair"]))
        self.assertTrue(any("restore or retag the image" in line for line in report["repair"]))
        self.assertIn("not acceptance evidence", report["legacy_note"])
        # A dangling pointer is a diagnostic, not a write.
        self.assertFalse((self.remote / ".deploy.lock").exists())
        self.assertEqual((self.remote / ".previous-good-tag").read_text().strip(), "old-1")

    def test_accept_skips_previous_pointer_when_the_target_image_is_missing(self):
        self.record_schema("old-1")
        result = self.run_release("accept", "old-1", "baseline smoke verified")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        result = self.run_release("deploy", "new-1")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        result = self.run_release("rollback")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        # Simulate the lease having expired: the pointer target image is gone.
        lineage = self.lineage()
        lineage["immediate_previous"]["lease_until"] = "2000-01-01T00:00:00Z"
        (self.remote / ".deploy-lineage.json").write_text(json.dumps(lineage, indent=2) + "\n")
        (self.remote / ".previous-good-tag").write_text("new-1\n")
        result = self.run_release(
            "accept", "old-1", "re-accepted after rollback",
            FAKE_MISSING_IMAGES="new-1")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("previous-good pointer not written for new-1", result.stdout)
        self.assertFalse((self.remote / ".previous-good-tag").exists())
        self.assertEqual((self.remote / ".last-good-tag").read_text().strip(), "old-1")
        lineage = self.lineage()
        self.assertEqual(lineage["last_known_good"]["tag"], "old-1")
        skipped = [e for e in lineage["events"] if e["event"] == "previous_pointer_skipped"]
        self.assertTrue(skipped)
        self.assertEqual(skipped[-1]["tag"], "new-1")
        self.assertIn("missing", skipped[-1]["reason"])

    def test_same_digest_with_multiple_tags_is_recorded(self):
        old_image = "sha256:" + hashlib.sha256(b"image:old-1").hexdigest()
        result = self.run_release(
            "deploy", "new-1", FAKE_TAG_IDS=json.dumps({"new-1": old_image})
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        lineage = self.lineage()
        self.assertEqual(lineage["current_runtime"]["tag"], "new-1")
        self.assertEqual(lineage["current_runtime"]["image_id"], old_image)
        self.assertEqual(lineage["immediate_previous"]["tag"], "old-1")
        self.assertEqual(lineage["immediate_previous"]["image_id"], old_image)
        self.assertEqual(lineage["image_tags"][old_image], ["new-1", "old-1"])

    def test_missing_compat_pointer_does_not_hide_last_known_good(self):
        self.record_schema("old-1")
        result = self.run_release("accept", "old-1", "baseline smoke verified")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        result = self.run_release("deploy", "new-1")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        result = self.run_release("accept", "new-1", "smoke and worker verified")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        result = self.run_release("deploy", "newer-2")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        (self.remote / ".last-good-tag").unlink()
        (self.remote / ".previous-good-tag").unlink()
        result = self.run_release("rollback")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("RSSNEWS_IMAGE=rssnews/web:new-1", self.env_text())
        lineage = self.lineage()
        self.assertEqual(lineage["current_runtime"]["tag"], "new-1")
        self.assertEqual(lineage["last_known_good"]["tag"], "new-1")

    def test_aliased_compat_pointer_does_not_override_last_known_good(self):
        self.record_schema("old-1")
        result = self.run_release("accept", "old-1", "baseline smoke verified")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        result = self.run_release("deploy", "new-1")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        result = self.run_release("accept", "new-1", "smoke and worker verified")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        result = self.run_release("deploy", "newer-2")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        (self.remote / ".last-good-tag").write_text("b5f8ba1\n")
        (self.remote / ".previous-good-tag").write_text("old-1\n")
        result = self.run_release("rollback")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("RSSNEWS_IMAGE=rssnews/web:new-1", self.env_text())
        lineage = self.lineage()
        self.assertEqual(lineage["current_runtime"]["tag"], "new-1")
        self.assertEqual(lineage["last_known_good"]["tag"], "new-1")
        self.assertEqual((self.remote / ".last-good-tag").read_text().strip(), "b5f8ba1")

    def test_failed_candidate_is_rejected_without_moving_last_known_good(self):
        self.record_schema("old-1")
        result = self.run_release("accept", "old-1", "baseline smoke verified")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        result = self.run_release("deploy", "new-1", FAKE_READY_CODE="503")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.state()["phase"], "rolled_back")
        lineage = self.lineage()
        self.assertEqual(lineage["current_runtime"]["tag"], "old-1")
        self.assertEqual(lineage["last_known_good"]["tag"], "old-1")
        self.assertIsNone(lineage["candidate"])
        rejected = {row["tag"]: row for row in lineage["rejected"]}
        self.assertEqual(rejected["new-1"]["reason"], "health_gate_failed")

    def test_legacy_last_good_tag_is_not_acceptance_evidence(self):
        self.record_schema("new-1")
        (self.remote / ".deploy-state").write_text(
            "phase=succeeded\ncurrent_tag=new-1\nprevious_tag=b5f8ba1\n"
        )
        self.set_current_env("new-1")
        (self.remote / ".last-good-tag").write_text("b5f8ba1\n")
        (self.remote / ".previous-good-tag").write_text("old-1\n")
        result = self.run_release("rollback")
        self.assertEqual(result.returncode, 1)
        self.assertIn("no last_known_good has been accepted", result.stderr)
        lineage = self.lineage()
        self.assertIsNone(lineage["last_known_good"])
        self.assertFalse(lineage["legacy"]["last_good_accepted"])
        self.assertEqual(lineage["legacy"]["last_good_tag"], "b5f8ba1")
        self.assertEqual(lineage["immediate_previous"]["tag"], "b5f8ba1")
        self.assertEqual((self.remote / ".last-good-tag").read_text().strip(), "b5f8ba1")

    def test_last_known_good_alias_is_refused(self):
        self.record_schema("old-1")
        self.set_current_env("old-1")
        result = self.run_release("accept", "old-1", "baseline smoke verified")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        result = self.run_release("deploy", "new-1")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        alternate = "sha256:" + "a" * 64
        result = self.run_release(
            "deploy", "newer-2", FAKE_TAG_IDS=json.dumps({"old-1": alternate})
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("last_known_good tag old-1 now resolves", result.stderr)
        self.assertIn("RSSNEWS_IMAGE=rssnews/web:new-1", self.env_text())
        self.assertEqual(self.lineage()["last_known_good"]["tag"], "old-1")

    def test_last_known_good_image_missing_is_refused(self):
        self.record_schema("old-1")
        self.set_current_env("old-1")
        result = self.run_release("accept", "old-1", "baseline smoke verified")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        result = self.run_release("deploy", "new-1")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        result = self.run_release(
            "deploy", "newer-2", FAKE_MISSING_IMAGES="old-1"
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("last_known_good tag old-1 now resolves to None", result.stderr)
        self.assertEqual(self.state()["phase"], "succeeded")
        self.assertEqual(self.state()["current_tag"], "new-1")
        self.assertIn("RSSNEWS_IMAGE=rssnews/web:new-1", self.env_text())

    def test_tag_reuse_after_retirement_is_refused(self):
        self.record_schema("old-1")
        result = self.run_release("accept", "old-1", "baseline smoke verified")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        result = self.run_release("deploy", "new-1")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        result = self.run_release("accept", "new-1", "smoke and worker verified")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        result = self.run_release("deploy", "newer-2")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        alternate = "sha256:" + "b" * 64
        result = self.run_release(
            "rollback", "old-1", FAKE_TAG_IDS=json.dumps({"old-1": alternate})
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("tag reuse", result.stderr)
        self.assertEqual(self.state()["phase"], "succeeded")
        self.assertEqual(self.state()["current_tag"], "newer-2")
        self.assertIn("RSSNEWS_IMAGE=rssnews/web:newer-2", self.env_text())

    def test_manual_rollback_health_failure_is_recorded(self):
        self.record_schema("old-1")
        result = self.run_release("accept", "old-1", "baseline smoke verified")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        result = self.run_release("deploy", "new-1")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        result = self.run_release(
            "rollback", "old-1", FAKE_RECOVERY_READY_CODE="503"
        )
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.state()["phase"], "rollback_failed")
        self.assertIn("RSSNEWS_IMAGE=rssnews/web:new-1", self.env_text())
        lineage = self.lineage()
        self.assertEqual(lineage["current_runtime"]["tag"], "new-1")
        self.assertEqual(lineage["last_known_good"]["tag"], "old-1")
        failures = [e for e in lineage["events"] if e["event"] == "rollback_failed"]
        self.assertEqual(failures[-1]["target"], "old-1")
        self.assertEqual(failures[-1]["reason"], "rollback_health_failed")

    def test_interrupted_lineage_write_is_refused_and_recoverable(self):
        self.record_schema("old-1")
        result = self.run_release("accept", "old-1", "baseline smoke verified")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        path = self.remote / ".deploy-lineage.json"
        good = path.read_text()
        path.write_text(good[: len(good) // 2])
        result = self.run_release("deploy", "new-1")
        self.assertEqual(result.returncode, 1)
        self.assertIn("deploy lineage is unreadable", result.stderr)
        self.assertIn("RSSNEWS_IMAGE=rssnews/web:old-1", self.env_text())
        self.assertFalse((self.remote / ".deploy-state").exists())
        path.write_text(good)
        (self.remote / ".deploy-lineage.json.tmp.999").write_text("{broken")
        result = self.run_release("deploy", "new-1")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.lineage()["current_runtime"]["tag"], "new-1")

    def test_accept_refuses_schema_mismatch(self):
        result = self.run_release("deploy", "new-1")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        result = self.run_release(
            "accept", "new-1", "smoke verified", FAKE_SCHEMA='{"applied":["a.1","b.2"]}'
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("does not match recorded schema", result.stderr)
        self.assertIsNone(self.lineage()["last_known_good"])

    def test_missing_candidate_image_is_refused(self):
        self.record_schema("old-1")
        self.set_current_env("old-1")
        result = self.run_release("accept", "old-1", "baseline smoke verified")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        result = self.run_release(
            "deploy", "new-1", FAKE_MISSING_IMAGES="new-1"
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("image rssnews/web:new-1 is missing", result.stderr)
        self.assertEqual(self.lineage()["last_known_good"]["tag"], "old-1")
        self.assertIn("RSSNEWS_IMAGE=rssnews/web:old-1", self.env_text())

    def test_reject_requires_reason_and_protects_last_known_good(self):
        self.record_schema("old-1")
        result = self.run_release("accept", "old-1", "baseline smoke verified")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        result = self.run_release("reject", "old-1", "bad runtime")
        self.assertEqual(result.returncode, 1)
        self.assertIn("refusing to reject last_known_good", result.stderr)
        result = self.run_release("reject", "new-1", "failed smoke on staging")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        rejected = {row["tag"]: row for row in self.lineage()["rejected"]}
        self.assertEqual(rejected["new-1"]["reason"], "failed smoke on staging")
        result = self.run_release("deploy", "new-1")
        self.assertEqual(result.returncode, 1)
        self.assertIn("tag new-1 is rejected", result.stderr)

    def test_migration_failure_enters_recovery_and_restores_bytes_modes(self):
        self.record_schema("old-1")
        env_path = self.remote / ".env"
        compose_path = self.remote / "docker-compose.yml"
        env_payload = (
            b"RSSNEWS_IMAGE=rssnews/web:old-1\n"
            b"NEWSBLUR_URL=http://localhost:8080\n"
            b"ATTACK_BAN_ENABLED=true\n"
            b"RC1_ENV_SNAPSHOT_MARKER=keep\n"
        )
        compose_payload = b"services: {}\n# RC1_REMOTE_COMPOSE_SNAPSHOT=keep\n"
        env_path.write_bytes(env_payload)
        env_path.chmod(0o600)
        compose_path.write_bytes(compose_payload)
        compose_path.chmod(0o640)
        env_mode = stat.S_IMODE(env_path.stat().st_mode)
        compose_mode = stat.S_IMODE(compose_path.stat().st_mode)

        result = self.run_release("deploy", "new-1", FAKE_MIGRATE_EXIT="1")

        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.state()["phase"], "migration_failed")
        self.assertIn("recovery verified", result.stdout + result.stderr)
        # Recovery restores the pre-deploy-start snapshot byte-for-byte and mode.
        self.assertEqual(env_path.read_bytes(), env_payload)
        self.assertEqual(stat.S_IMODE(env_path.stat().st_mode), env_mode)
        self.assertEqual(compose_path.read_bytes(), compose_payload)
        self.assertEqual(stat.S_IMODE(compose_path.stat().st_mode), compose_mode)
        # The snapshot is the remote files as they were at deploy start
        # (including any operator pre-edit), not the candidate repo compose.
        stamp = self.state()["stamp"]
        env_backup = self.remote / (".env.bak-" + stamp)
        compose_backup = self.remote / ("docker-compose.yml.bak-" + stamp)
        self.assertEqual(env_backup.read_bytes(), env_payload)
        self.assertEqual(stat.S_IMODE(env_backup.stat().st_mode), env_mode)
        self.assertEqual(compose_backup.read_bytes(), compose_payload)
        self.assertEqual(stat.S_IMODE(compose_backup.stat().st_mode), compose_mode)
        # The recovery branch really ran compose up with the restored env and
        # left the old image running, not just rewrote files.
        log = (self.state_dir / "docker.log").read_text()
        self.assertIn("compose -f docker-compose.yml up", log)
        container = json.loads((self.state_dir / "container.json").read_text())
        self.assertEqual(container["tag"], "old-1")
        self.assertTrue((self.state_dir / "recovered").exists())

    def assert_backup_failure_did_not_switch(self, mode, **extra_env):
        env_path = self.remote / ".env"
        compose_path = self.remote / "docker-compose.yml"
        env_payload = (
            b"RSSNEWS_IMAGE=rssnews/web:old-1\n"
            b"NEWSBLUR_URL=http://localhost:8080\n"
            b"RC1_KEEP=1\n"
        )
        compose_payload = b"services: {}\n# RC1_KEEP_COMPOSE=1\n"
        env_path.write_bytes(env_payload)
        env_path.chmod(0o600)
        compose_path.write_bytes(compose_payload)
        compose_path.chmod(0o640)
        env_mode = stat.S_IMODE(env_path.stat().st_mode)
        compose_mode = stat.S_IMODE(compose_path.stat().st_mode)

        result = self.run_release(
            "deploy", "new-1", FAKE_BACKUP_FAIL="1", R12_BACKUP_MODE=mode, **extra_env
        )

        self.assertEqual(result.returncode, 1)
        state = self.state()
        self.assertEqual(state["phase"], "backup_failed")
        self.assertEqual(state["current_tag"], "old-1")
        self.assertIn("nothing was changed", state["detail"])
        output = result.stdout + result.stderr
        self.assertIn("[capacity] PASS:", output)
        self.assertNotIn("[capacity] FAIL:", output)
        self.assertEqual(env_path.read_bytes(), env_payload)
        self.assertEqual(stat.S_IMODE(env_path.stat().st_mode), env_mode)
        self.assertEqual(compose_path.read_bytes(), compose_payload)
        self.assertEqual(stat.S_IMODE(compose_path.stat().st_mode), compose_mode)
        self.assertFalse(list(self.remote.glob(".env.bak-*")))
        self.assertFalse(list(self.remote.glob("docker-compose.yml.bak-*")))
        log = (self.state_dir / "docker.log").read_text()
        self.assertNotIn("compose -f docker-compose.yml up", log)
        pg_dump_lines = [line for line in log.splitlines() if "pg_dump" in line]
        expected_pg_dump_calls = 1 if mode == "db" else 3
        self.assertEqual(len(pg_dump_lines), expected_pg_dump_calls)
        for line in pg_dump_lines:
            self.assertIn("exec newsblur_db_postgres pg_dump -U newsblur -Fc", line)

    def test_db_backup_failure_does_not_switch_or_touch_env_and_compose(self):
        # FAKE_BACKUP_FAIL=1 makes the fake docker exec pg_dump fail inside
        # backup_db. This is the db-mode substitute only, not real full backup.
        self.assert_backup_failure_did_not_switch("db")

    def test_full_backup_failure_does_not_switch_or_touch_env_and_compose(self):
        # Full mode runs backup-all.sh through the fake docker; pg_dump fails at
        # the postgres snapshot after the capacity gate. capacity-gate.sh reads
        # FULL_ESTIMATE_BYTES first (line 205); a positive value skips the
        # latest/default fallback, whereas run_release sets
        # DEFAULT_FULL_ESTIMATE_BYTES=0. Supply a bounded positive estimate so
        # the capacity gate really passes before the fake pg_dump retries.
        # This is the full-mode failure substitute only, not real full backup
        # success or restore.
        self.assert_backup_failure_did_not_switch(
            "full", FULL_ESTIMATE_BYTES="4096"
        )

    def test_explicit_ci417_rollback_uses_different_tag_and_keeps_config(self):
        ci417 = "9abec4521ecede5f16e7c069a2b3382e8fd0bb9b-ci-417"
        schema = '{"applied":["a.1"]}'
        self.record_schema(ci417, schema)
        (self.remote / ".deploy-state").write_text(
            "phase=succeeded\ncurrent_tag=new-1\nprevious_tag=%s\n" % ci417
        )
        self.set_current_env("new-1")
        env_path = self.remote / ".env"
        env_payload = (
            b"RSSNEWS_IMAGE=rssnews/web:new-1\n"
            b"NEWSBLUR_URL=http://localhost:8080\n"
            b"ATTACK_BAN_ENABLED=true\n"
            b"RC1_ENV_KEEP=1\n"
        )
        env_path.write_bytes(env_payload)
        env_path.chmod(0o600)
        compose_path = self.remote / "docker-compose.yml"
        compose_payload = b"services: {}\n# RC1_COMPOSE_KEEP=1\n"
        compose_path.write_bytes(compose_payload)
        compose_path.chmod(0o640)
        compose_mode = stat.S_IMODE(compose_path.stat().st_mode)

        result = self.run_release("rollback", ci417, FAKE_SCHEMA=schema)

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("RSSNEWS_IMAGE=rssnews/web:%s" % ci417, self.env_text())
        self.assertIn("ATTACK_BAN_ENABLED=true", self.env_text())
        self.assertIn("RC1_ENV_KEEP=1", self.env_text())
        self.assertEqual(compose_path.read_bytes(), compose_payload)
        self.assertEqual(stat.S_IMODE(compose_path.stat().st_mode), compose_mode)
        self.assertEqual(self.state()["phase"], "rolled_back")
        self.assertEqual(self.lineage()["current_runtime"]["tag"], ci417)


if __name__ == "__main__":
    unittest.main()
