#!/usr/bin/env python3
"""Cleanup only this job's owned containers/network/volume/temp dirs.

Fail-closed rules:
- Every inspect/delete is type-qualified and uses the exact recorded id/name.
- Docker CLI exit 1 is never treated as ABSENT by itself: ABSENT requires the
  exact type-specific "not found" daemon message for that exact object.
- Daemon/permission/unknown query failures, ownership/id mismatches and failed
  post-delete re-inspection are UNKNOWN and make cleanup return non-zero.
- Only this job-owned named volume, network, containers and private dir are
  considered; no global prune, no broad prefix deletion and no chmod.
"""

import argparse
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys

OWNER = "rssnews-image-check"
CONTAINERS = [("khimg-nginx", "nginx"), ("khimg-web", "web"), ("khimg-pg", "pg"), ("khimg-redis", "redis")]
NETWORK_NAME = "khimg-net"
NETWORK_ROLE = "net"
VOLUME_PREFIX = "khimg-media-"
VOLUME_ROLE = "media"
MARKER_NAME = ".khimg-owner"
JOB_ID_RE = re.compile(r"^[0-9]+-[0-9]+$")


class DockerResult:
    def __init__(self, returncode, stdout="", stderr=""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


def run_docker(args):
    try:
        result = subprocess.run(
            ["docker"] + args,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        return DockerResult(result.returncode, result.stdout or "", result.stderr or "")
    except OSError as exc:
        return DockerResult(127, "", str(exc))


def not_found_messages(kind, ident):
    esc = re.escape(ident)
    if kind == "container":
        return {
            "Error response from daemon: No such container: " + ident,
            "Error: No such container: " + ident,
        }
    if kind == "network":
        return {
            "Error response from daemon: network %s not found" % ident,
            "Error response from daemon: No such network: " + ident,
            "Error: No such network: " + ident,
            "Error: network %s not found" % ident,
        }
    if kind == "volume":
        return {
            "Error response from daemon: get %s: no such volume" % ident,
            "Error response from daemon: No such volume: " + ident,
            "Error: No such volume: " + ident,
            "Error: get %s: no such volume" % ident,
        }
    raise ValueError("unsupported kind: %s" % kind)


def is_explicit_not_found(kind, ident, result):
    if result.returncode == 0:
        return False
    message = (result.stderr or "").strip()
    if not message:
        return False
    return any(message == allowed for allowed in not_found_messages(kind, ident))


def inspect_resource(kind, ident):
    result = run_docker([kind, "inspect", "--format", "{{json .}}", ident])
    if is_explicit_not_found(kind, ident, result):
        return {"state": "ABSENT", "reason": "inspect_explicit_not_found"}
    if result.returncode != 0:
        return {"state": "UNKNOWN", "reason": "inspect_failed_rc_%d" % result.returncode}
    try:
        obj = json.loads(result.stdout)
    except Exception:
        return {"state": "UNKNOWN", "reason": "inspect_invalid_json"}
    if not isinstance(obj, dict):
        return {"state": "UNKNOWN", "reason": "inspect_not_object"}
    if kind == "container":
        labels = ((obj.get("Config") or {}).get("Labels") or {})
        return {
            "state": "PRESENT",
            "id": obj.get("Id"),
            "name": str(obj.get("Name") or "").lstrip("/"),
            "labels": labels if isinstance(labels, dict) else {},
        }
    if kind == "network":
        labels = obj.get("Labels") or {}
        return {
            "state": "PRESENT",
            "id": obj.get("Id"),
            "name": obj.get("Name"),
            "labels": labels if isinstance(labels, dict) else {},
        }
    if kind == "volume":
        labels = obj.get("Labels") or {}
        return {
            "state": "PRESENT",
            "name": obj.get("Name"),
            "labels": labels if isinstance(labels, dict) else {},
        }
    return {"state": "UNKNOWN", "reason": "unsupported_kind"}


def identity_ok(kind, expected, actual, job_id):
    if actual.get("state") != "PRESENT":
        return False
    if kind in ("container", "network"):
        if not expected.get("id") or actual.get("id") != expected.get("id"):
            return False
    if kind == "volume":
        if not expected.get("name") or actual.get("name") != expected.get("name"):
            return False
    if kind == "container":
        expected_name = expected.get("name")
        if expected_name and actual.get("name") != expected_name:
            return False
    labels = actual.get("labels") if isinstance(actual.get("labels"), dict) else {}
    if labels.get("khimg.owner") != OWNER or labels.get("khimg.job") != job_id:
        return False
    expected_role = expected.get("role")
    if expected_role and labels.get("khimg.role") != expected_role:
        return False
    return True


def delete_and_recheck(kind, ident, expected, job_id, item):
    before = inspect_resource(kind, ident)
    if before.get("state") == "ABSENT":
        item.update({"state": "ABSENT", "verified_absent": True, "reason": before.get("reason")})
        return True, item
    if before.get("state") != "PRESENT":
        item.update({"state": "UNKNOWN", "verified_absent": False, "reason": before.get("reason", "inspect_unknown")})
        return False, item
    if not identity_ok(kind, expected, before, job_id):
        item.update({"state": "UNKNOWN", "verified_absent": False, "reason": "ownership_or_id_mismatch"})
        return False, item
    if kind == "container":
        delete = run_docker(["container", "rm", "-f", ident])
    elif kind == "network":
        delete = run_docker(["network", "rm", ident])
    elif kind == "volume":
        delete = run_docker(["volume", "rm", ident])
    else:
        item.update({"state": "UNKNOWN", "verified_absent": False, "reason": "unsupported_kind"})
        return False, item
    if delete.returncode != 0:
        item.update({"state": "UNKNOWN", "verified_absent": False, "reason": "delete_failed_rc_%d" % delete.returncode})
        return False, item
    after = inspect_resource(kind, ident)
    if after.get("state") == "ABSENT":
        item.update({"state": "REMOVED", "verified_absent": True, "reason": "deleted_reinspect_explicit_not_found"})
        return True, item
    if after.get("state") == "PRESENT":
        item.update({"state": "UNKNOWN", "verified_absent": False, "reason": "still_present_after_delete"})
    else:
        item.update({"state": "UNKNOWN", "verified_absent": False, "reason": "recheck_" + str(after.get("reason", "unknown"))})
    return False, item


def clean_private_dir(private_dir, job_id, results, is_last=False):
    item = {"kind": "directory", "name": "private", "state": "UNKNOWN", "verified_absent": False, "reason": "not_checked"}
    if not private_dir:
        item.update({"state": "ABSENT", "verified_absent": True, "reason": "not_provided"})
        results.append(item)
        return True
    path = pathlib.Path(private_dir)
    if not path.exists() and not path.is_symlink():
        item.update({"state": "ABSENT", "verified_absent": True, "reason": "directory_absent"})
        results.append(item)
        return True
    if path.is_symlink() or not path.is_dir():
        item.update({"state": "UNKNOWN", "reason": "private_dir_not_owned_directory"})
        results.append(item)
        return False
    marker = path / MARKER_NAME
    if marker.is_symlink() or not marker.is_file():
        item.update({"state": "UNKNOWN", "reason": "ownership_marker_missing"})
        results.append(item)
        return False
    try:
        marker_value = marker.read_text().strip()
    except Exception:
        item.update({"state": "UNKNOWN", "reason": "ownership_marker_unreadable"})
        results.append(item)
        return False
    if marker_value != job_id:
        item.update({"state": "UNKNOWN", "reason": "ownership_marker_mismatch"})
        results.append(item)
        return False
    try:
        shutil.rmtree(path)
    except Exception:
        item.update({"state": "UNKNOWN", "reason": "rmtree_failed"})
        results.append(item)
        return False
    if os.path.lexists(path):
        item.update({"state": "UNKNOWN", "reason": "still_present_after_rmtree"})
        results.append(item)
        return False
    item.update({"state": "REMOVED", "verified_absent": True, "reason": "removed_and_rechecked_absent"})
    results.append(item)
    return True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--evidence-dir", required=True)
    parser.add_argument("--private-dir", required=False, default="")
    parser.add_argument("--job-id", required=True)
    args = parser.parse_args()
    if not JOB_ID_RE.fullmatch(args.job_id):
        print("CLEANUP_FAILED invalid job id", file=sys.stderr)
        return 2
    evidence = pathlib.Path(args.evidence_dir)
    evidence.mkdir(parents=True, exist_ok=True)
    results = []
    ok = True
    ledger_path = evidence / "resource-ownership.json"
    ledger = {}
    ledger_status = "absent"
    if ledger_path.exists():
        try:
            ledger = json.loads(ledger_path.read_text())
            if not isinstance(ledger, dict) or ledger.get("schema") != "kh-image-resource-ownership-v1" or ledger.get("owner") != OWNER or ledger.get("job_id") != args.job_id:
                raise ValueError("ledger schema/owner/job mismatch")
            ledger_status = "valid"
        except Exception:
            ledger = {}
            ledger_status = "invalid"
            ok = False
    ledger_containers = ledger.get("containers") if isinstance(ledger.get("containers"), dict) else {}
    ledger_network = ledger.get("network") if isinstance(ledger.get("network"), dict) else {}
    ledger_volume = ledger.get("volume") if isinstance(ledger.get("volume"), dict) else {}

    for name, role in CONTAINERS:
        expected = ledger_containers.get(name) if isinstance(ledger_containers.get(name), dict) else None
        item = {"kind": "container", "name": name, "role": role, "id": expected.get("id") if expected else None}
        if expected is None:
            query = inspect_resource("container", name)
            if query.get("state") == "ABSENT":
                item.update({"state": "ABSENT", "verified_absent": True, "reason": "inspect_explicit_not_found_unrecorded"})
            elif query.get("state") == "UNKNOWN":
                item.update({"state": "UNKNOWN", "verified_absent": False, "reason": query.get("reason")})
                ok = False
            else:
                item.update({"state": "UNKNOWN", "verified_absent": False, "reason": "existing_unrecorded_object"})
                ok = False
        else:
            expected = dict(expected, role=role, name=name)
            ident = expected.get("id")
            if not ident:
                item.update({"state": "UNKNOWN", "verified_absent": False, "reason": "recorded_id_missing"})
                ok = False
            else:
                good, item = delete_and_recheck("container", ident, expected, args.job_id, item)
                ok = ok and good
        results.append(item)

    net_name = ledger_network.get("name") if isinstance(ledger_network, dict) else None
    expected_net = dict(ledger_network, role=NETWORK_ROLE, name=net_name or NETWORK_NAME) if ledger_network else None
    net_item = {"kind": "network", "name": NETWORK_NAME, "role": NETWORK_ROLE, "id": expected_net.get("id") if expected_net else None}
    if expected_net is None or not expected_net.get("id"):
        query = inspect_resource("network", NETWORK_NAME)
        if query.get("state") == "ABSENT":
            net_item.update({"state": "ABSENT", "verified_absent": True, "reason": "inspect_explicit_not_found_unrecorded"})
        elif query.get("state") == "UNKNOWN":
            net_item.update({"state": "UNKNOWN", "verified_absent": False, "reason": query.get("reason")})
            ok = False
        else:
            net_item.update({"state": "UNKNOWN", "verified_absent": False, "reason": "existing_unrecorded_object"})
            ok = False
    else:
        good, net_item = delete_and_recheck("network", expected_net["id"], expected_net, args.job_id, net_item)
        ok = ok and good
    results.append(net_item)

    volume_name = VOLUME_PREFIX + args.job_id
    expected_vol = dict(ledger_volume, role=VOLUME_ROLE, name=volume_name) if ledger_volume else None
    vol_item = {"kind": "volume", "name": volume_name, "role": VOLUME_ROLE, "id": volume_name}
    if expected_vol is None or not expected_vol.get("name"):
        query = inspect_resource("volume", volume_name)
        if query.get("state") == "ABSENT":
            vol_item.update({"state": "ABSENT", "verified_absent": True, "reason": "inspect_explicit_not_found_unrecorded"})
        elif query.get("state") == "UNKNOWN":
            vol_item.update({"state": "UNKNOWN", "verified_absent": False, "reason": query.get("reason")})
            ok = False
        else:
            vol_item.update({"state": "UNKNOWN", "verified_absent": False, "reason": "existing_unrecorded_object"})
            ok = False
    else:
        if expected_vol.get("name") != volume_name:
            vol_item.update({"state": "UNKNOWN", "verified_absent": False, "reason": "recorded_volume_name_mismatch"})
            ok = False
        else:
            good, vol_item = delete_and_recheck("volume", volume_name, expected_vol, args.job_id, vol_item)
            ok = ok and good
    results.append(vol_item)

    priv_ok = clean_private_dir(args.private_dir, args.job_id, results)
    ok = ok and priv_ok
    receipt = {
        "schema": "kh-image-check-cleanup-v1",
        "owner": OWNER,
        "job_id": args.job_id,
        "ledger_status": ledger_status,
        "ok": ok,
        "failure_category": None if ok else "cleanup_incomplete",
        "resources": results,
        "global_prune": False,
        "production_access": False,
    }
    (evidence / "cleanup-receipt.json").write_text(json.dumps(receipt, indent=2) + "\n")
    print("CLEANUP_" + ("OK" if ok else "FAILED"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
