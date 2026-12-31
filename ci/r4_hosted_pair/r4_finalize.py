#!/usr/bin/env python3
"""Validate the complete evidence set and write its summary/index/checksums."""

import argparse
import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

RELATED_MODULES = (
    "apps.reader.tests_story_hashes_cache",
    "apps.reader.tests_read_hashes",
    "apps.reader.tests_unified_search",
    "apps.reader.tests_auto_mark_read",
)

ENTRY_PATHS = (
    ".github/workflows/r4-hosted-pair.yml",
    "ci/r4_hosted_pair/r4_gate.py",
    "ci/r4_hosted_pair/r4_focused.py",
    "ci/r4_hosted_pair/r4_focused_child.py",
    "ci/r4_hosted_pair/r4_run_logged.py",
    "ci/r4_hosted_pair/r4_finalize.py",
)

FOCUSED_FILES = (
    "focused.log",
    "events.jsonl",
    "identity_before.json",
    "identity_after.json",
    "result.json",
)

COMMAND_FILES = {
    "overlay_collectstatic": (
        "03-env/overlay_collectstatic.log",
        "03-env/overlay_collectstatic.json",
    ),
    "candidate_collectstatic": (
        "03-env/candidate_collectstatic.log",
        "03-env/candidate_collectstatic.json",
    ),
    "django_check": (
        "04-candidate-checks/django_check.log",
        "04-candidate-checks/django_check.json",
    ),
    "makemigrations_check": (
        "04-candidate-checks/makemigrations_check.log",
        "04-candidate-checks/makemigrations_check.json",
    ),
    "related_modules": (
        "05-candidate-related/related_modules.log",
        "05-candidate-related/related_modules.json",
    ),
    "full_suite": (
        "06-candidate-full/full_suite.log",
        "06-candidate-full/full_suite.json",
    ),
}


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_json(path):
    with open(path, "r", encoding="utf-8") as stream:
        return json.load(stream)


def write_json(path, payload):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


def require_file(path, label, errors):
    if not path.is_file():
        errors.append("missing %s: %s" % (label, path))
        return False
    return True


def parse_related_log(path):
    """Parse verbosity-2 related-module output with interleaved app logs."""
    from r4_focused import parse_stdout

    text = Path(path).read_text(encoding="utf-8", errors="replace")
    parsed = parse_stdout(text)
    return {
        "results": parsed["results"],
        "ran": parsed["ran"],
        "summary": parsed["summary"],
        "found": parsed["found"],
        "format_errors": parsed["format_errors"],
    }


def parse_full_summary_log(path):
    """Parse summary-only output from the existing full-suite verbosity-1 command."""
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    ran = None
    summary = None
    for line in text.splitlines():
        stripped = line.strip()
        ran_match = re.match(r"^Ran (\d+) tests? in [0-9.]+s$", stripped)
        if ran_match:
            ran = int(ran_match.group(1))
        if stripped == "OK" or stripped.startswith("OK ("):
            summary = stripped
        elif stripped == "FAILED" or stripped.startswith("FAILED ("):
            summary = stripped
    return {"results": [], "ran": ran, "summary": summary}


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--evidence", required=True)
    parser.add_argument("--entry", required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--run-attempt", required=True)
    parser.add_argument("--sha", required=True)
    parser.add_argument("--ref", required=True)
    args = parser.parse_args(argv)

    evidence = Path(args.evidence).resolve()
    entry = Path(args.entry).resolve()
    errors = []

    entry_identity_path = evidence / "00-entry" / "entry_identity.json"
    checkout_path = evidence / "00-entry" / "checkout_identities.json"
    verify_before = evidence / "00-entry" / "verify_candidate_before_checks.json"
    verify_after = evidence / "00-entry" / "verify_candidate_after_tests.json"
    for path, label in (
        (entry_identity_path, "entry identity"),
        (checkout_path, "checkout identities"),
        (verify_before, "candidate before-checks identity"),
        (verify_after, "candidate after-tests identity"),
    ):
        require_file(path, label, errors)

    entry_identity = load_json(entry_identity_path) if entry_identity_path.is_file() else {}
    checkout_identities = load_json(checkout_path) if checkout_path.is_file() else {}
    verify_before_data = load_json(verify_before) if verify_before.is_file() else {}
    verify_after_data = load_json(verify_after) if verify_after.is_file() else {}

    if entry_identity.get("entry_commit") != args.sha:
        errors.append("entry_identity.entry_commit does not match github.sha")
    if entry_identity.get("event_before") != "0" * 40:
        errors.append("entry_identity.event_before is not the new-branch sentinel")
    if entry_identity.get("tested_object_is_entry") is not False:
        errors.append("entry is marked as tested object")

    manifest = entry_identity.get("entry_files") or []
    manifest_by_path = {item.get("path"): item for item in manifest}
    for path in ENTRY_PATHS:
        full = entry / path
        item = manifest_by_path.get(path)
        if item is None:
            errors.append("entry manifest missing %s" % path)
            continue
        if not full.is_file():
            errors.append("entry file missing at finalize: %s" % path)
            continue
        if sha256_file(full) != item.get("sha256"):
            errors.append("entry file changed during run: %s" % path)

    for label in ("overlay", "candidate"):
        data = checkout_identities.get(label) or {}
        if data.get("clean") is not True:
            errors.append("initial checkout %s not clean" % label)
        if data.get("label") != label:
            errors.append("initial checkout label mismatch: %s" % label)
    if verify_before_data.get("clean") is not True or verify_after_data.get("clean") is not True:
        errors.append("candidate worktree not clean before/after checks")
    for key in ("commit", "tree", "product_blob", "test_blob", "product_sha256", "test_sha256"):
        if verify_before_data.get(key) != verify_after_data.get(key):
            errors.append("candidate identity drifted during checks/tests: %s" % key)

    focused = {}
    for label, directory in (("overlay", "01-overlay-focused"), ("candidate", "02-candidate-focused")):
        base = evidence / directory
        for filename in FOCUSED_FILES:
            require_file(base / filename, "%s focused %s" % (label, filename), errors)
        result_path = base / "result.json"
        if result_path.is_file():
            result = load_json(result_path)
            focused[label] = result
            if result.get("acceptance", {}).get("accepted") is not True:
                errors.append("%s focused evidence was not accepted" % label)
            if result.get("dynamic_status") != "EXECUTED":
                errors.append("%s focused result dynamic_status is not EXECUTED" % label)
            if result.get("label") != label:
                errors.append("%s focused result label mismatch" % label)
            if result.get("discovered", {}).get("count") != 11:
                errors.append("%s focused discovery count is not 11" % label)
            if result.get("order") is None or len(result.get("order", [])) != 11:
                errors.append("%s focused actual order is not 11 methods" % label)

    commands = {}
    for name, (log_rel, meta_rel) in COMMAND_FILES.items():
        log_path = evidence / log_rel
        meta_path = evidence / meta_rel
        require_file(log_path, "%s log" % name, errors)
        require_file(meta_path, "%s meta" % name, errors)
        if meta_path.is_file():
            meta = load_json(meta_path)
            commands[name] = {
                "name": meta.get("name"),
                "argv": meta.get("argv"),
                "exit_code": meta.get("exit_code"),
                "log": log_rel,
                "meta": meta_rel,
            }
            if meta.get("name") != name:
                errors.append("%s meta name mismatch" % name)
            if meta.get("exit_code") != 0:
                errors.append("%s exit_code is not 0: %r" % (name, meta.get("exit_code")))

    related_parsed = None
    full_parsed = None
    related_log = evidence / COMMAND_FILES["related_modules"][0]
    full_log = evidence / COMMAND_FILES["full_suite"][0]
    if related_log.is_file():
        related_parsed = parse_related_log(related_log)
        if related_parsed["format_errors"]:
            errors.extend(
                "related stdout format error: %s" % item
                for item in related_parsed["format_errors"]
            )
        related_counts = {module: 0 for module in RELATED_MODULES}
        for item in related_parsed["results"]:
            test_id = item["test_id"]
            for module in RELATED_MODULES:
                if test_id.startswith(module + "."):
                    related_counts[module] += 1
                    break
        related_parsed["counts_by_module"] = related_counts
        for module, count in related_counts.items():
            if count < 1:
                errors.append("related module discovered no tests: %s" % module)
        if not (related_parsed["summary"] or "").startswith("OK"):
            errors.append("related modules summary is not OK: %r" % related_parsed["summary"])
        if related_parsed["ran"] != len(related_parsed["results"]):
            errors.append(
                "related modules Ran %r != discovered result lines %d"
                % (related_parsed["ran"], len(related_parsed["results"]))
            )
    if full_log.is_file():
        full_parsed = parse_full_summary_log(full_log)
        if full_parsed["ran"] is None or full_parsed["ran"] < 1:
            errors.append("full suite did not report a positive Ran count")
        if not (full_parsed["summary"] or "").startswith("OK"):
            errors.append("full suite summary is not OK: %r" % full_parsed["summary"])

    if errors:
        print("R4_FINALIZE_REJECTED:")
        for error in errors:
            print(" - %s" % error)
        return 1

    summary = {
        "schema": "r4-hosted-pair-summary-v1",
        "dynamic_status": "EXECUTED",
        "finalized_at": utc_now(),
        "run_id": args.run_id,
        "run_attempt": args.run_attempt,
        "github_sha": args.sha,
        "github_ref": args.ref,
        "entry": {
            "entry_commit": entry_identity.get("entry_commit"),
            "entry_tree": entry_identity.get("entry_tree"),
            "entry_parents": entry_identity.get("entry_parents"),
            "tested_object_is_entry": False,
        },
        "tested_objects": {
            "overlay": checkout_identities.get("overlay"),
            "candidate": checkout_identities.get("candidate"),
        },
        "focused": {
            label: {
                "accepted": result.get("acceptance", {}).get("accepted"),
                "exit_code": result.get("exit_code"),
                "stdout_summary": (result.get("stdout_parse") or {}).get("summary"),
                "discovered_count": result.get("discovered", {}).get("count"),
                "methods_in_actual_order": result.get("discovered", {}).get(
                    "methods_in_actual_order"
                ),
                "results": {
                    method: detail.get("outcome")
                    for method, detail in sorted((result.get("results") or {}).items())
                },
                "expected_failures": result.get("acceptance", {}).get(
                    "expected_failures", []
                ),
                "static_prediction": result.get("static_prediction", {}),
                "evidence": result.get("evidence", {}),
            }
            for label, result in focused.items()
        },
        "commands": commands,
        "related_modules_actual": related_parsed,
        "full_suite_actual": full_parsed,
        "overall_accepted": True,
    }
    write_json(evidence / "run_summary.json", summary)

    index_entries = []
    for path in sorted(evidence.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(evidence).as_posix()
        if rel in ("index.json", "SHA256SUMS"):
            continue
        index_entries.append(
            {"path": rel, "size": path.stat().st_size, "sha256": sha256_file(path)}
        )
    write_json(
        evidence / "index.json",
        {
            "schema": "r4-hosted-evidence-index-v1",
            "generated_at": utc_now(),
            "files": index_entries,
            "checksum_file": "SHA256SUMS",
        },
    )

    checksum_paths = []
    for path in sorted(evidence.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(evidence).as_posix()
        if rel == "SHA256SUMS":
            continue
        checksum_paths.append(path)
    with open(evidence / "SHA256SUMS", "w", encoding="utf-8") as stream:
        for path in checksum_paths:
            rel = path.relative_to(evidence).as_posix()
            stream.write("%s  %s\n" % (sha256_file(path), rel))

    print("R4_FINALIZE_OK overall_accepted=true files=%d" % len(checksum_paths))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as exc:
        print("R4_FINALIZE_ERROR: %s: %s" % (type(exc).__name__, exc), file=sys.stderr)
        raise SystemExit(1)
