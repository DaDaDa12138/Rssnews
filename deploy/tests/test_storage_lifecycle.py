"""Storage maintenance and deploy capacity gates (R51)."""

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MAINT = ROOT / "deploy" / "ops" / "storage-maintenance.py"
GATE = ROOT / "deploy" / "ops" / "capacity-gate.sh"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


LINEAGE_SCHEMA = "newsblur.deploy_lineage.v1"


def image_id(tag):
    return "sha256:" + hashlib.sha256(("image:" + tag).encode()).hexdigest()


def lineage_identity(tag, image=None, complete=True, **extra):
    row = {
        "tag": tag,
        "image_id": image or image_id(tag),
        "commit": "c" * 40,
        "release": "0.53.0",
        "identity_complete": complete,
    }
    row.update(extra)
    return row


def write_lineage(state_dir, current="cur", previous="prev", lkg="cur",
                  candidate=None, rejected=None, retired=None,
                  lease_until="2099-01-01T00:00:00Z",
                  current_image=None, previous_image=None, lkg_image=None):
    document = {
        "schema": LINEAGE_SCHEMA,
        "current_runtime": lineage_identity(current, current_image),
        "immediate_previous": (
            lineage_identity(previous, previous_image, lease_until=lease_until,
                             quality="unverified") if previous else None
        ),
        "last_known_good": (
            lineage_identity(lkg, lkg_image, accepted_at="2026-12-01T00:00:00Z")
            if lkg else None
        ),
        "candidate": lineage_identity(candidate) if candidate else None,
        "rejected": rejected or [],
        "retired": retired or [],
        "events": [],
    }
    (Path(state_dir) / ".deploy-lineage.json").write_text(json.dumps(document, indent=2) + "\n")


def write_full(path, stamp, valid=True):
    path.mkdir(parents=True)
    created = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - stamp * 86400))
    (path / "manifest.json").write_text(json.dumps({
        "manifest_version": 4 if valid else 3,
        "created_at": created,
        "redis": {
            "keys_total": 1, "rs_keys": 0, "keys_with_ttl": 0,
            "durable_keys": 1, "durable_digest": "0" * 64, "rs_digest": "0" * 64,
            "rs_card_digest": "0" * 64, "rs_members_digest": "0" * 64,
            "rs_non_set": 0, "ttl_digest": "0" * 64, "ttl_file": "redis-ttl.json",
        },
    }))
    for name in ("postgres.dump", "redis.rdb", "media.tar.gz", "redis-dbs.json",
                 "redis-dbs.txt", "redis-ttl.json", "media-members.json"):
        (path / name).write_text("fixture-" + name + "\n")
    lines = ["%s  %s" % (sha(path / name), name) for name in (
        "postgres.dump", "redis.rdb", "media.tar.gz", "redis-dbs.json",
        "redis-dbs.txt", "redis-ttl.json", "media-members.json", "manifest.json")]
    (path / "SHA256SUMS").write_text("\n".join(lines) + "\n")
    if valid:
        subprocess.run(["python3", str(ROOT / "deploy" / "ops" / "backup_verified.py"),
                        "write", str(path)], check=True, capture_output=True)
    os.utime(path, (time.time() - stamp * 86400, time.time() - stamp * 86400))


class StorageMaintenanceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.backups = self.root / "backups"
        self.state = self.root / "state"
        self.backups.mkdir()
        self.state.mkdir()
        for i in range(6):
            write_full(self.backups / ("full-202612%02d-010000" % (18 + i)), 5 - i)
        for i in range(8):
            path = self.backups / ("newsblur-202612%02d-010000.dump" % (10 + i))
            path.write_text("x")
            os.utime(path, (time.time() - i * 86400, time.time() - i * 86400))
        for i in range(5):
            for name in (".env", "docker-compose.yml"):
                (self.state / ("%s.bak-202612%02d-010000" % (name, 10 + i))).write_text("x")
        (self.state / ".deploy-state").write_text(
            "phase=succeeded\ncurrent_tag=cur\nprevious_tag=prev\ncandidate_tag=cur\nstamp=20261223-010000\n"
        )
        write_lineage(self.state)
        (self.state / ".last-full-backup").write_text(
            str(self.backups / "full-20261223-010000") + "\n"
        )
        (self.backups / "newsblur-20261223-010000.dump").write_text("x")
        (self.state / ".last-backup").write_text(
            str(self.backups / "newsblur-20261223-010000.dump") + "\n"
        )

    def run_maint(self, *args):
        return subprocess.run(
            ["python3", str(MAINT), "--backup-dir", str(self.backups),
             "--state-dir", str(self.state), "--no-docker", "--json", *args],
            text=True, capture_output=True, timeout=60,
        )

    def test_dry_run_is_read_only_and_apply_is_idempotent(self):
        before = sorted(p.name for p in self.backups.iterdir())
        dry = self.run_maint()
        self.assertEqual(dry.returncode, 0, dry.stderr)
        report = json.loads(dry.stdout)
        self.assertEqual(report["mode"], "dry-run")
        self.assertEqual(sorted(p.name for p in self.backups.iterdir()), before)
        self.assertEqual(len(report["full_backups"]["keep"]), 3)
        self.assertGreater(len(report["full_backups"]["delete"]), 0)
        self.assertFalse(set(report["full_backups"]["delete"]) & set(report["failed_backups"]["delete"]))
        applied = self.run_maint("--apply")
        self.assertEqual(applied.returncode, 0, applied.stderr)
        after = sorted(p.name for p in self.backups.glob("full-*"))
        self.assertEqual(len(after), 3)
        again = self.run_maint("--apply")
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertEqual(json.loads(again.stdout)["delete"]["full_backups"], [])
        # 7 days of daily dumps plus the protected pointer/newest dump.
        self.assertEqual(len(list(self.backups.glob("newsblur-*.dump"))), 8)

    def test_invalid_partial_samples_are_bounded_not_kept_as_full(self):
        for i in range(7):
            bad = self.backups / ("full-202612%02d-020000.partial.%d" % (10 + i, i))
            bad.mkdir()
            (bad / "manifest.json").write_text("{}")
            os.utime(bad, (time.time() - i * 86400, time.time() - i * 86400))
        report = json.loads(self.run_maint().stdout)
        self.assertLessEqual(len(report["failed_backups"]["keep"]), 5)
        self.assertGreater(len(report["failed_backups"]["delete"]), 0)

    def test_legacy_full_is_kept_and_not_mislabeled_as_failed(self):
        legacy = self.backups / "full-20261224-010000"
        write_full(legacy, 0, valid=False)
        report = json.loads(self.run_maint().stdout)
        self.assertGreaterEqual(report["legacy_backups"]["total"], 1)
        self.assertIn(str(legacy.resolve()), report["legacy_backups"]["keep"])
        self.assertNotIn(str(legacy.resolve()), report["failed_backups"]["keep"])
        self.assertNotIn(str(legacy.resolve()), report["failed_backups"]["delete"])
        self.assertIn(str(legacy.resolve()), report["full_backups"]["keep"])

    def test_r56_summary_verified_comes_from_classification_not_keep(self):
        # R56 reported storage.full_verified=6 by copying full_backups.keep
        # (3 verified + 3 legacy), while only 3 fulls were actually verified.
        for stamp in ("20261218", "20261219", "20261220"):
            path = self.backups / ("full-%s-010000" % stamp)
            shutil.rmtree(path)
            write_full(path, 5, valid=False)
        for i in range(3):
            bad = self.backups / ("full-202612%02d-020000.partial.%d" % (10 + i, i))
            bad.mkdir()
            (bad / "manifest.json").write_text("{}")
            os.utime(bad, (time.time() - i * 86400, time.time() - i * 86400))
        report = json.loads(self.run_maint().stdout)
        summary = report["summary"]
        self.assertEqual(summary["full_total"], 9)
        self.assertEqual(summary["full_verified"], 3)
        self.assertEqual(summary["full_legacy_valid"], 3)
        self.assertEqual(summary["full_failed"], 3)
        self.assertEqual(summary["full_keep"], 6)
        self.assertNotEqual(summary["full_verified"], summary["full_keep"])
        full = report["classification"]["full_backups"]
        self.assertEqual(full["total"], 9)
        self.assertEqual(full["quality"], {"verified": 3, "legacy_valid": 3, "unverified": 0,
                                           "failed": 3, "unknown": 0})
        self.assertEqual(sum(full["quality"].values()), 9)
        self.assertEqual(sum(full["retention"].values()), 9)
        self.assertEqual(len(full["items"]), 9)
        self.assertEqual(report["full_backups"]["verified"], 3)
        self.assertEqual(report["full_backups"]["valid"], 3)
        self.assertEqual(report["legacy_backups"]["total"], 3)
        self.assertEqual(report["failed_backups"]["total"], 3)
        # quality and retention are independent: every item is in exactly one of each.
        for item in full["items"]:
            self.assertIn(item["quality"], full["quality"])
            self.assertIn(item["retention"], full["retention"])

    def test_deploy_pointer_is_protected(self):
        pointer = self.backups / "full-20261218-010000"
        (self.state / ".previous-full-backup").write_text(str(pointer) + "\n")
        report = json.loads(self.run_maint().stdout)
        self.assertIn(str(pointer.resolve()), report["full_backups"]["keep"])

    def test_deploy_detail_directory_is_protected(self):
        pointer = self.backups / "full-20261218-010000"
        state = (self.state / ".deploy-state").read_text()
        state += "detail=backup=%s\n" % pointer
        (self.state / ".deploy-state").write_text(state)
        report = self.run_maint()
        self.assertEqual(report.returncode, 0, report.stderr)
        data = json.loads(report.stdout)
        self.assertIn(str(pointer.resolve()), data["full_backups"]["keep"])

    def test_deploy_lock_refuses_apply(self):
        (self.state / ".deploy.lock").write_text("lock\n")
        result = self.run_maint("--apply")
        self.assertEqual(result.returncode, 75)

    def test_apply_refuses_when_verified_floor_is_missing(self):
        fulls = sorted(self.backups.glob("full-*"))
        for path in fulls[1:]:
            (path / ".verified").unlink()
        result = self.run_maint("--apply")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(len(list(self.backups.glob("full-*"))), len(fulls))

    @unittest.skipUnless(os.geteuid() == 0, "root operator only")
    def test_root_operator_allows_app_owned_state_dir(self):
        os.chown(self.state, 1000, 1000)
        report = self.run_maint()
        self.assertEqual(report.returncode, 0, report.stderr)

    def test_invalid_pointer_target_is_still_protected(self):
        pointer = self.backups / "full-20261218-010000"
        (pointer / ".verified").unlink()
        (self.state / ".previous-full-backup").write_text(str(pointer) + "\n")
        report = json.loads(self.run_maint().stdout)
        self.assertIn(str(pointer.resolve()), report["full_backups"]["keep"])

    def test_unknown_full_name_is_reported_but_never_deleted(self):
        unknown = self.backups / "full-20261225-010000.unrelated"
        unknown.mkdir()
        (unknown / "random.txt").write_text("other project\n")
        report = self.run_maint("--apply")
        self.assertEqual(report.returncode, 0, report.stderr)
        data = json.loads(report.stdout)
        self.assertIn(str(unknown), data["unknown_backups"]["full"])
        self.assertNotIn(str(unknown), data["failed_backups"]["delete"])
        self.assertTrue(unknown.exists())

    def test_member_pointer_protects_parent_full(self):
        pointer = self.backups / "full-20261218-010000" / "postgres.dump"
        (self.state / ".last-backup").write_text(str(pointer) + "\n")
        report = json.loads(self.run_maint().stdout)
        self.assertIn(str(pointer.parent.resolve()), report["full_backups"]["keep"])

    def test_recent_staging_file_is_active_and_not_deleted(self):
        staging = self.state / "staging"
        staging.mkdir()
        active = staging / "upload.bin"
        with open(active, "wb") as handle:
            handle.truncate(600 * 1024 * 1024)
        report = json.loads(self.run_maint().stdout)
        self.assertEqual(report["staging"]["active"], 1)
        self.assertEqual(report["staging"]["delete"], [])
        self.assertTrue(active.exists())

    def test_unknown_pg_name_is_reported_but_never_deleted(self):
        unknown = self.backups / "newsblur-odd.dump"
        unknown.write_text("other project\n")
        report = self.run_maint("--apply")
        self.assertEqual(report.returncode, 0, report.stderr)
        data = json.loads(report.stdout)
        self.assertIn(str(unknown), data["unknown_backups"]["pg"])
        self.assertTrue(unknown.exists())

    def test_full_symlink_is_not_followed_or_deleted(self):
        outside = self.root / "outside-full"
        outside.mkdir()
        (outside / "keep.txt").write_text("not a backup\n")
        link = self.backups / "full-20261225-020000"
        link.symlink_to(outside)
        report = self.run_maint("--apply")
        self.assertEqual(report.returncode, 0, report.stderr)
        self.assertTrue(link.is_symlink())
        self.assertTrue((outside / "keep.txt").exists())


class DockerTruthTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.backups = self.root / "backups"
        self.state = self.root / "state"
        self.bin = self.root / "bin"
        self.backups.mkdir()
        self.state.mkdir()
        self.bin.mkdir()
        for i in range(6):
            write_full(self.backups / ("full-202612%02d-010000" % (18 + i)), 5 - i)
        (self.state / ".deploy-state").write_text(
            "phase=succeeded\ncurrent_tag=cur\nprevious_tag=prev\nstamp=20261223-010000\n"
        )
        old_id = image_id("old")
        write_lineage(
            self.state,
            rejected=[lineage_identity("old", old_id)],
            retired=[lineage_identity("old2", old_id)],
        )
        (self.state / ".last-full-backup").write_text(
            str(self.backups / "full-20261223-010000") + "\n"
        )
        self.image_state = self.root / "docker-state.json"
        self.image_state.write_text(json.dumps({
            "tags": {
                "rssnews/web:cur": image_id("cur"),
                "rssnews/web:prev": image_id("prev"),
                "rssnews/web:shared": image_id("cur"),
                "rssnews/web:old": old_id,
                "rssnews/web:old2": old_id,
            },
            "images": [image_id("cur"), image_id("prev"), old_id],
            "containers": [],
        }))
        fake = self.bin / "docker"
        fake.write_text(
            "#!/usr/bin/env python3\n"
            "import json, os, sys\n"
            "from pathlib import Path\n"
            "state = json.loads(Path(os.environ['FAKE_DOCKER_STATE']).read_text())\n"
            "mode = os.environ.get('FAKE_DOCKER_MODE', 'normal')\n"
            "args = sys.argv[1:]\n"
            "def save(): Path(os.environ['FAKE_DOCKER_STATE']).write_text(json.dumps(state))\n"
            "if mode == 'inventory_fail':\n"
            "    print('Cannot connect to the Docker daemon', file=sys.stderr); raise SystemExit(1)\n"
            "if args[:2] == ['image', 'ls']:\n"
            "    for tag, image_id in sorted(state['tags'].items()):\n"
            "        print(f'{tag}|{image_id}')\n"
            "    raise SystemExit(0)\n"
            "if args[:2] == ['image', 'rm']:\n"
            "    if mode == 'fail':\n"
            "        print('permission denied', file=sys.stderr); raise SystemExit(1)\n"
            "    tag = args[2]\n"
            "    if mode == 'stuck':\n"
            "        raise SystemExit(0)\n"
            "    image_id = state['tags'].pop(tag, None)\n"
            "    if image_id is None:\n"
            "        print('No such image: ' + tag, file=sys.stderr); raise SystemExit(1)\n"
            "    if not any(v == image_id for v in state['tags'].values()):\n"
            "        state['images'] = [i for i in state['images'] if i != image_id]\n"
            "    save(); print('Untagged: ' + tag); raise SystemExit(0)\n"
            "if args[:2] == ['image', 'inspect']:\n"
            "    ref = args[2]\n"
            "    exists = ref in state['images'] if ref.startswith('sha256:') else ref in state['tags']\n"
            "    if not exists:\n"
            "        print('Error response from daemon: No such image: ' + ref, file=sys.stderr); raise SystemExit(1)\n"
            "    print('[]'); raise SystemExit(0)\n"
            "if args[:1] == ['ps']:\n"
            "    for container in state.get('containers', []):\n"
            "        print(container['Id'])\n"
            "    raise SystemExit(0)\n"
            "if args[:2] == ['inspect', '--format'] and args[2] == '{{.Image}}':\n"
            "    mapping = {c['Id']: c['Image'] for c in state.get('containers', [])}\n"
            "    for container_id in args[3:]:\n"
            "        print(mapping.get(container_id, 'sha256:' + '0' * 64))\n"
            "    raise SystemExit(0)\n"
            "print('unsupported fake docker args: ' + repr(args), file=sys.stderr); raise SystemExit(2)\n"
        )
        fake.chmod(0o755)
        self.env = os.environ.copy()
        self.env.update({
            "PATH": str(self.bin) + os.pathsep + self.env.get("PATH", ""),
            "FAKE_DOCKER_STATE": str(self.image_state),
        })

    def run_maint(self, *args, mode="normal"):
        env = self.env.copy()
        env["FAKE_DOCKER_MODE"] = mode
        return subprocess.run(
            ["python3", str(MAINT), "--backup-dir", str(self.backups),
             "--state-dir", str(self.state), "--json", *args],
            env=env, text=True, capture_output=True, timeout=60,
        )

    def run_apply(self, mode="normal"):
        return self.run_maint("--apply", mode=mode)

    def run_report(self, mode="normal"):
        return self.run_maint(mode=mode)

    def lineage_path(self):
        return self.state / ".deploy-lineage.json"

    def test_untag_then_image_remove_is_reported_truthfully(self):
        result = self.run_apply()
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        rows = {row["tag"]: row for row in data["deleted"] if row["kind"] == "image"}
        self.assertEqual(rows["rssnews/web:old"]["status"], "untagged")
        self.assertFalse(rows["rssnews/web:old"]["image_removed"])
        self.assertEqual(rows["rssnews/web:old2"]["status"], "removed")
        self.assertTrue(rows["rssnews/web:old2"]["image_removed"])
        self.assertNotIn("rssnews/web:shared", data["images"]["delete"])
        self.assertIn("rssnews/web:shared", json.loads(self.image_state.read_text())["tags"])
        self.assertEqual(
            data["images"]["tag_groups"][image_id("cur")],
            ["rssnews/web:cur", "rssnews/web:shared"],
        )

    def test_failed_rm_is_not_reported_as_deleted(self):
        result = self.run_apply("fail")
        self.assertEqual(result.returncode, 1)
        data = json.loads(result.stdout)
        self.assertEqual([row for row in data["deleted"] if row["kind"] == "image"], [])
        self.assertTrue(any(row["kind"] == "image" for row in data["failed"]))
        self.assertIn("rssnews/web:old", json.loads(self.image_state.read_text())["tags"])

    def test_tag_still_present_after_rm_is_a_failure(self):
        result = self.run_apply("stuck")
        self.assertEqual(result.returncode, 1)
        data = json.loads(result.stdout)
        self.assertTrue(any("still present" in row.get("error", "")
                            for row in data["failed"] if row["kind"] == "image"))
        self.assertEqual([row for row in data["deleted"] if row["kind"] == "image"], [])

    def test_lineage_missing_blocks_apply_but_report_still_renders(self):
        self.lineage_path().unlink()
        report = self.run_report()
        self.assertEqual(report.returncode, 0, report.stderr)
        data = json.loads(report.stdout)
        self.assertTrue(data["apply_blocked"])
        self.assertTrue(any("deploy lineage is missing" in error
                            for error in data["state"]["errors"]))
        self.assertEqual(data["images"]["delete"], [])
        applied = self.run_apply()
        self.assertEqual(applied.returncode, 2)
        data = json.loads(applied.stdout)
        self.assertTrue(data["apply_blocked"])
        self.assertEqual(data["delete"]["images"], [])
        self.assertIn("rssnews/web:old", json.loads(self.image_state.read_text())["tags"])

    def test_lineage_current_mismatch_blocks_apply(self):
        (self.state / ".deploy-state").write_text(
            "phase=succeeded\ncurrent_tag=other\nprevious_tag=prev\nstamp=20261223-010000\n"
        )
        result = self.run_apply()
        self.assertEqual(result.returncode, 2)
        data = json.loads(result.stdout)
        self.assertTrue(any("does not match lineage current_runtime" in error
                            for error in data["state"]["errors"]))
        self.assertEqual(data["delete"]["images"], [])

    def test_lineage_tag_alias_blocks_apply(self):
        state = json.loads(self.image_state.read_text())
        moved = image_id("prev-moved")
        state["tags"]["rssnews/web:prev"] = moved
        state["images"].append(moved)
        self.image_state.write_text(json.dumps(state))
        result = self.run_apply()
        self.assertEqual(result.returncode, 2)
        data = json.loads(result.stdout)
        self.assertTrue(any("now resolves" in error for error in data["state"]["errors"]))
        self.assertEqual(data["delete"]["images"], [])

    def test_lineage_missing_image_blocks_apply(self):
        state = json.loads(self.image_state.read_text())
        state["tags"].pop("rssnews/web:prev")
        self.image_state.write_text(json.dumps(state))
        result = self.run_apply()
        self.assertEqual(result.returncode, 2)
        data = json.loads(result.stdout)
        self.assertTrue(any("is missing" in error for error in data["state"]["errors"]))
        self.assertEqual(data["delete"]["images"], [])

    def test_running_container_image_is_protected(self):
        old_id = image_id("old")
        state = json.loads(self.image_state.read_text())
        state["containers"] = [{"Id": "c-running", "Image": old_id}]
        self.image_state.write_text(json.dumps(state))
        result = self.run_apply()
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertIn(old_id, data["images"]["container_refs"])
        self.assertEqual(data["images"]["delete"], [])
        tags = json.loads(self.image_state.read_text())["tags"]
        self.assertIn("rssnews/web:old", tags)
        self.assertIn("rssnews/web:old2", tags)

    def test_last_known_good_is_never_retired(self):
        (self.state / ".deploy-state").write_text(
            "phase=succeeded\ncurrent_tag=cur\nstamp=20261223-010000\n"
        )
        write_lineage(self.state, previous=None, lkg="prev",
                      retired=[lineage_identity("prev")])
        result = self.run_apply()
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertIn("rssnews/web:prev", data["images"]["protected"])
        self.assertEqual(data["images"]["delete"], [])
        self.assertIn("rssnews/web:prev", json.loads(self.image_state.read_text())["tags"])

    def test_unmanaged_rssnews_tag_is_reported_and_kept(self):
        state = json.loads(self.image_state.read_text())
        extra = image_id("unmanaged")
        state["tags"]["rssnews/web:unmanaged"] = extra
        state["images"].append(extra)
        self.image_state.write_text(json.dumps(state))
        result = self.run_apply()
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertIn("rssnews/web:unmanaged", data["images"]["unmanaged"])
        self.assertNotIn("rssnews/web:unmanaged", data["images"]["delete"])
        self.assertIn("rssnews/web:unmanaged", json.loads(self.image_state.read_text())["tags"])

    def test_expired_immediate_previous_is_retired_when_unreferenced(self):
        (self.state / ".deploy-state").write_text(
            "phase=succeeded\ncurrent_tag=cur\nstamp=20261223-010000\n"
        )
        write_lineage(self.state, lease_until="2000-01-01T00:00:00Z")
        result = self.run_apply()
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertIn("rssnews/web:prev", data["images"]["delete"])
        self.assertNotIn("rssnews/web:prev", json.loads(self.image_state.read_text())["tags"])

    def test_docker_daemon_error_refuses_apply(self):
        result = self.run_apply("inventory_fail")
        self.assertEqual(result.returncode, 2)
        data = json.loads(result.stdout)
        self.assertTrue(any("Docker daemon" in error for error in data["state"]["errors"]))
        self.assertEqual(data["delete"]["images"], [])


class CapacityGateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.backups = self.root / "backups"
        self.docker = self.root / "docker"
        self.state = self.root / "state"
        self.pgdata = self.state / "docker" / "volumes" / "postgres"
        self.tmpdir = self.root / "tmp"
        (self.backups / "full-20261223-010000").mkdir(parents=True)
        self.docker.mkdir()
        self.pgdata.mkdir(parents=True)
        self.tmpdir.mkdir()

    def run_gate(self, **env):
        environment = os.environ.copy()
        environment.update({
            "DOCKER_ROOT": str(self.docker),
            "STATE_DIR": str(self.state),
            "TMP_DIR": str(self.tmpdir),
            "PG_DATA_DIR": str(self.pgdata),
            "MIN_FREE_BYTES": "0",
            "EXTRA_PEAK_BYTES": "0",
            "MAX_USE_PCT": "100",
            "MAX_INODE_PCT": "100",
            "DEFAULT_FULL_ESTIMATE_BYTES": str(1024 * 1024),
        })
        environment.update(env)
        return subprocess.run(["bash", str(GATE), str(self.backups)],
                              env=environment, text=True, capture_output=True, timeout=60)

    def test_gate_passes_with_fixture_roots(self):
        result = self.run_gate()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("[capacity] PASS", result.stdout)

    def test_gate_refuses_insufficient_reserve(self):
        result = self.run_gate(MIN_FREE_BYTES=str(10 * 1024 * 1024 * 1024 * 1024))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("FAIL: backup", result.stderr)

    def test_gate_refuses_high_usage_percentage(self):
        result = self.run_gate(MAX_USE_PCT="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("used", result.stderr)

    def test_gate_refuses_projected_peak_usage(self):
        usage = shutil.disk_usage(self.root)
        used_pct = int((usage.total - usage.free) * 100 / usage.total)
        candidate = int(usage.free * 0.80)
        result = self.run_gate(
            MAX_USE_PCT=str(used_pct), CANDIDATE_IMAGE_BYTES=str(candidate)
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("after staging", result.stderr)

    def test_gate_refuses_unknown_candidate_when_required(self):
        result = self.run_gate(REQUIRE_CANDIDATE="1", CANDIDATE_IMAGE_BYTES="0")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("candidate image size is unknown", result.stderr)

    def test_gate_refuses_huge_arithmetic_input(self):
        result = self.run_gate(CANDIDATE_IMAGE_BYTES="99999999999999999999")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("safe arithmetic limit", result.stderr)

    def test_gate_refuses_projected_inode_exhaustion(self):
        result = self.run_gate(MAX_INODE_PCT="90", INODE_PEAK_EXTRA="1000000000000")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("inode used", result.stderr)

    def test_same_mount_is_aggregated_once(self):
        result = self.run_gate(CANDIDATE_IMAGE_BYTES="1048576")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("mounts=1", result.stdout)

    def test_different_mount_is_gated_separately_when_available(self):
        shm = Path("/dev/shm")
        if not shm.is_dir() or shm.stat().st_dev == self.root.stat().st_dev:
            self.skipTest("no separate /dev/shm filesystem in this fixture")
        result = self.run_gate(TMP_DIR=str(shm))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("mounts=2", result.stdout)


if __name__ == "__main__":
    unittest.main()
