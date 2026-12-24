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
import json, os, sys

args = sys.argv[1:]
state_dir = os.environ["FAKE_STATE_DIR"]
log_path = os.path.join(state_dir, "docker.log")

def log():
    with open(log_path, "a", encoding="utf-8") as handle:
        handle.write(" ".join(args) + "\n")

def flag(name, default="0"):
    return os.environ.get(name, default)

def compose_run_command():
    # compose -f FILE run --rm -T --no-deps --entrypoint python newsblur_web manage.py ...
    if "manage.py" in args:
        return args[args.index("manage.py") + 1:]
    return []

log()

if args[:1] == ["image"]:
    if args[1] == "inspect":
        tag = args[-1]
        if "missing" in tag:
            sys.exit(1)
        template = args[args.index("-f") + 1] if "-f" in args else ""
        if "{{.Size}}" in template:
            print("1048576")
        else:
            print("sha256:id-old-1" if "{{.Id}}" in template else "{}")
        sys.exit(0)
    if args[1] == "ls":
        print("rssnews/web:old-1 1GB now")
        sys.exit(0)

if args[:1] == ["inspect"]:
    template = args[args.index("-f") + 1] if "-f" in args else ""
    if "Health.Status" in template:
        print(flag("FAKE_HEALTH", "healthy"))
    elif "State.Running" in template:
        print("true")
    elif template == "{{.Image}}":
        print("sha256:id-old-1")
    elif "Config.Image" in template:
        env_path = os.path.join(os.environ.get("REMOTE_DIR", "."), ".env")
        image = "rssnews/web:old-1"
        try:
            with open(env_path, encoding="utf-8") as handle:
                for line in handle:
                    if line.startswith("RSSNEWS_IMAGE="):
                        image = line.split("=", 1)[1].strip()
        except OSError:
            pass
        print(image)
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
        env_path = os.path.join(os.environ.get("REMOTE_DIR", "."), ".env")
        try:
            with open(env_path, encoding="utf-8") as handle:
                image = next((line.split("=", 1)[1].strip() for line in handle if line.startswith("RSSNEWS_IMAGE=")), "")
        except OSError:
            image = ""
        if image.endswith(":old-1"):
            open(os.path.join(state_dir, "recovered"), "w").close()
        marker = os.path.join(state_dir, "up-failed-once")
        if flag("FAKE_UP_EXIT") == "1" and not os.path.exists(marker):
            open(marker, "w").close()
            sys.exit(1)
        sys.exit(0)
    if "ps" in args:
        print("newsblur_web rssnews/web:old-1 Up")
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
        self.assertEqual((self.remote / ".last-good-tag").read_text().strip(), "new-1")
        self.assertEqual((self.remote / ".previous-good-tag").read_text().strip(), "old-1")
        self.assertIn("RSSNEWS_IMAGE=rssnews/web:new-1", self.env_text())
        self.assertTrue(list(self.backups.glob("*.dump")))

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
        result = self.run_release("rollback", FAKE_SCHEMA=schema)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("RSSNEWS_IMAGE=rssnews/web:old-1", self.env_text())
        self.assertEqual((self.remote / ".last-good-tag").read_text().strip(), "old-1")
        self.assertEqual((self.remote / ".previous-good-tag").read_text().strip(), "new-1")
        self.assertEqual(self.state()["phase"], "rolled_back")

    def test_rollback_refuses_when_schema_is_ahead(self):
        schema = '{"applied":["a.1"]}'
        self.record_schema("old-1", schema)
        (self.remote / ".deploy-state").write_text(
            "phase=succeeded\ncurrent_tag=new-1\nprevious_tag=old-1\n"
        )
        self.set_current_env("new-1")
        self.record_schema("old-1", schema)
        result = self.run_release("rollback", FAKE_SCHEMA='{"migrations":["a.1","b.2"]}')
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
        result = self.run_release("rollback", FAKE_SCHEMA="")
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
        result = self.run_release("rollback", ALLOW_UNKNOWN_SCHEMA_ROLLBACK="1")
        self.assertEqual(result.returncode, 1)
        self.assertIn("no recorded schema", result.stderr)


if __name__ == "__main__":
    unittest.main()
