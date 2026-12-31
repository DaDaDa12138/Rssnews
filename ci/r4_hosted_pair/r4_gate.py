#!/usr/bin/env python3
"""Frozen identity gate for the R4 hosted paired verification entry.

This script is part of the verification-entry commit, not a tested product
object.  It only reads Git objects/worktrees and writes JSON evidence metadata.
It never runs Django, tests, Redis, PostgreSQL, containers, or network calls.
"""

import argparse
import ast
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

BASE_MAIN = "aaab1601649acf362bb2a1379eaae3912cb45d4d"
BASE_TREE = "4d3131f44a4409630e231a98a96d322a0c5ddf83"

OLD_CANDIDATE = "64dd4ab5a30f57c4e7604b84534b25154b297d84"
OLD_CANDIDATE_TREE = "44ff953b36035070d65d11157b314ebcc5efeb6d"
OLD_OVERLAY = "3b65526d02ccf3436ccc9735a0cd2ec665327cdb"
OLD_OVERLAY_TREE = "5d0b842c0a82d50ff5947be5edde203b1caabbc2"
OLD_TEST_BLOB = "2c49c8d09d9b556f82d1ed62b0b148faf9763913"

PREV_CANDIDATE = "c00ba270d49042017dc538ba0f35ba57304a444f"
PREV_CANDIDATE_TREE = "1fa7724cce4670d6edf20cf86af6a14d4449e313"
PREV_OVERLAY = "09357ca4eebc1ec2e3a1534bdcdce05fa0c3a9bb"
PREV_OVERLAY_TREE = "3daf1d0a484ed99bd97a79958c11ba1a4e2fd4f9"
PREV_TEST_BLOB = "59c444fe3f5a34eda888009f93dbfbace778dd08"

CANDIDATE = "0beff5f840afb0281bfb44d3125bc70283e29634"
CANDIDATE_TREE = "6bde2c77a5ed7df8e1abf79d370513c757265fcd"
CANDIDATE_PRODUCT_BLOB = "98b82bae63a6c9bbda619dc83ac9ac6e0619b9e4"
CANDIDATE_PRODUCT_SHA256 = (
    "ea988535597dee286da71808c77749116f0421bcbe31276b5dc751f04a841fa1"
)

OVERLAY = "29aa5b91dd9e501d640c205f1ea3a8c1be529d3c"
OVERLAY_TREE = "075f1954e3558eb571c07b2d0c4a1b8e6644f1d1"
OVERLAY_PRODUCT_BLOB = "b42db2fcd902a64ae09167273256b0b81f17eed7"
OVERLAY_PRODUCT_SHA256 = (
    "930ddfc634e4af312eb04dee75c9e917422a4bdf7fe5b7419587af77e870fcdf"
)

TEST_BLOB = "217f999dd0acc4ea5b6ee58e47027e9a5a837259"
TEST_SHA256 = "2ecbbb94894f8742332ac4941c528eca43bd9c82245108f9e2cea94eee2d4ae9"
TEST_LINES = 858

PRODUCT_PATH = "apps/reader/views/stories.py"
TEST_PATH = "apps/reader/tests_river_search_unread_scope.py"
TEST_CLASS = "RiverSearchUnreadScopeTests"

EXPECTED_METHODS = (
    "test_search_read_status_matrix_matches_legacy_semantics",
    "test_negative_count_feed_with_positive_peer_requires_include_hidden",
    "test_clean_stale_zU_is_used_without_zdiffstore_rebuild",
    "test_all_active_feeds_without_positive_counts_use_legacy_fallback",
    "test_page_zero_count_feeds_skip_scan_when_external_feed_is_positive",
    "test_search_scans_only_feeds_represented_on_page",
    "test_empty_and_invalid_search_skip_unread_scan",
    "test_search_order_pagination_and_read_state_unchanged",
    "test_query_read_filter_starred_initializes_from_global_rs",
    "test_legacy_500_cap_read_status_is_preserved_for_older_search_hit",
    "test_cleanup_only_deletes_exact_fixture_keys",
)

ASSERTION_LINES = {
    462: "self.assertTrue(",
    540: 'self.assertEqual(recording["commands"], [])',
    579: 'self.assertEqual(len(page_feed_ids), 12)',
    582: 'self.assertEqual(names.count("exists"), 12)',
    597: "self.assertTrue(",
    643: 'self.assertEqual(recording["commands"], [])',
}

ENTRY_PATHS = (
    ".github/workflows/r4-hosted-pair.yml",
    "ci/r4_hosted_pair/r4_gate.py",
    "ci/r4_hosted_pair/r4_focused.py",
    "ci/r4_hosted_pair/r4_focused_child.py",
    "ci/r4_hosted_pair/r4_run_logged.py",
    "ci/r4_hosted_pair/r4_finalize.py",
)
COMMIT_MARKER = "R4-HOSTED-PAIR-ENTRY: v1"

TREE_SPECS = {
    "overlay": {
        "commit": OVERLAY,
        "tree": OVERLAY_TREE,
        "parent": PREV_OVERLAY,
        "product_blob": OVERLAY_PRODUCT_BLOB,
        "product_sha256": OVERLAY_PRODUCT_SHA256,
        "test_blob": TEST_BLOB,
        "test_sha256": TEST_SHA256,
    },
    "candidate": {
        "commit": CANDIDATE,
        "tree": CANDIDATE_TREE,
        "parent": PREV_CANDIDATE,
        "product_blob": CANDIDATE_PRODUCT_BLOB,
        "product_sha256": CANDIDATE_PRODUCT_SHA256,
        "test_blob": TEST_BLOB,
        "test_sha256": TEST_SHA256,
    },
}


class GateError(RuntimeError):
    pass


def run_git(repo, *args, check=True):
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        text=True,
        capture_output=True,
    )
    if check and proc.returncode != 0:
        raise GateError(
            "git %s failed (rc=%s): %s"
            % (" ".join(args), proc.returncode, proc.stderr.strip())
        )
    return proc


def git_out(repo, *args):
    return run_git(repo, *args).stdout.strip()


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def raw_parents(repo, commit):
    text = git_out(repo, "cat-file", "-p", commit)
    return [line.split()[1] for line in text.splitlines() if line.startswith("parent ")]


def verify_fixed_commit(repo, label):
    spec = TREE_SPECS[label]
    commit = spec["commit"]
    if git_out(repo, "rev-parse", commit + "^{commit}") != commit:
        raise GateError("%s commit identity mismatch" % label)
    if git_out(repo, "rev-parse", commit + "^{tree}") != spec["tree"]:
        raise GateError("%s tree identity mismatch" % label)
    parents = raw_parents(repo, commit)
    if parents != [spec["parent"]]:
        raise GateError("%s parents mismatch: %r" % (label, parents))
    if git_out(repo, "rev-parse", commit + ":" + PRODUCT_PATH) != spec["product_blob"]:
        raise GateError("%s product blob mismatch" % label)
    if git_out(repo, "rev-parse", commit + ":" + TEST_PATH) != TEST_BLOB:
        raise GateError("%s test blob mismatch" % label)


def verify_base(repo):
    if git_out(repo, "rev-parse", BASE_MAIN + "^{commit}") != BASE_MAIN:
        raise GateError("base main commit identity mismatch")
    if git_out(repo, "rev-parse", BASE_MAIN + "^{tree}") != BASE_TREE:
        raise GateError("base main tree identity mismatch")
    if git_out(repo, "rev-parse", BASE_MAIN + ":" + PRODUCT_PATH) != OVERLAY_PRODUCT_BLOB:
        raise GateError("base main product blob mismatch")


def verify_old_commits(repo):
    for label, commit, tree, parent, product_blob, test_blob in (
        ("old_candidate", OLD_CANDIDATE, OLD_CANDIDATE_TREE, BASE_MAIN, CANDIDATE_PRODUCT_BLOB, OLD_TEST_BLOB),
        ("old_overlay", OLD_OVERLAY, OLD_OVERLAY_TREE, BASE_MAIN, OVERLAY_PRODUCT_BLOB, OLD_TEST_BLOB),
        ("prev_candidate", PREV_CANDIDATE, PREV_CANDIDATE_TREE, OLD_CANDIDATE, CANDIDATE_PRODUCT_BLOB, PREV_TEST_BLOB),
        ("prev_overlay", PREV_OVERLAY, PREV_OVERLAY_TREE, OLD_OVERLAY, OVERLAY_PRODUCT_BLOB, PREV_TEST_BLOB),
    ):
        if git_out(repo, "rev-parse", commit + "^{commit}") != commit:
            raise GateError("%s commit identity mismatch" % label)
        if git_out(repo, "rev-parse", commit + "^{tree}") != tree:
            raise GateError("%s tree identity mismatch" % label)
        if raw_parents(repo, commit) != [parent]:
            raise GateError("%s parent mismatch" % label)
        if git_out(repo, "rev-parse", commit + ":" + PRODUCT_PATH) != product_blob:
            raise GateError("%s product blob mismatch" % label)
        if git_out(repo, "rev-parse", commit + ":" + TEST_PATH) != test_blob:
            raise GateError("%s test blob mismatch" % label)


def parse_name_status(repo, left, right):
    out = git_out(repo, "diff", "--name-status", left, right)
    rows = []
    for line in out.splitlines():
        if not line.strip():
            continue
        parts = line.split("\t")
        rows.append((parts[0], parts[1] if len(parts) > 1 else ""))
    return rows


def verify_entry(entry, event_before=None):
    entry = Path(entry).resolve()
    head = git_out(entry, "rev-parse", "HEAD")
    github_sha = os.environ.get("GITHUB_SHA")
    if github_sha and head != github_sha:
        raise GateError("checkout HEAD %s != GITHUB_SHA %s" % (head, github_sha))
    if event_before is not None and event_before != "0" * 40:
        raise GateError("event.before is not the all-zero new-branch sentinel")

    parents = raw_parents(entry, head)
    if parents != [CANDIDATE, OVERLAY]:
        raise GateError("entry parents must be [candidate, overlay], got %r" % parents)

    commit_text = git_out(entry, "cat-file", "-p", head)
    if COMMIT_MARKER not in commit_text.splitlines():
        raise GateError("entry commit marker missing")

    verify_base(entry)
    verify_old_commits(entry)
    verify_fixed_commit(entry, "candidate")
    verify_fixed_commit(entry, "overlay")

    rows = parse_name_status(entry, CANDIDATE, head)
    expected = {("A", path) for path in ENTRY_PATHS}
    if len(rows) != len(ENTRY_PATHS) or set(rows) != expected:
        raise GateError(
            "entry diff vs candidate must add only allowed paths; got %r" % (rows,)
        )

    if parse_name_status(entry, PREV_CANDIDATE, CANDIDATE) != [("M", TEST_PATH)]:
        raise GateError("candidate must change only the shared test vs prev candidate")
    if parse_name_status(entry, PREV_OVERLAY, OVERLAY) != [("M", TEST_PATH)]:
        raise GateError("overlay must change only the shared test vs prev overlay")
    if set(parse_name_status(entry, BASE_MAIN, CANDIDATE)) != {
        ("M", PRODUCT_PATH),
        ("A", TEST_PATH),
    } or len(parse_name_status(entry, BASE_MAIN, CANDIDATE)) != 2:
        raise GateError("candidate diff vs base main is not the frozen two-path diff")
    if parse_name_status(entry, BASE_MAIN, OVERLAY) != [("A", TEST_PATH)]:
        raise GateError("overlay diff vs base main is not the frozen test-only diff")

    if git_out(entry, "rev-parse", "HEAD:" + PRODUCT_PATH) != CANDIDATE_PRODUCT_BLOB:
        raise GateError("entry product blob unexpectedly changed")
    if git_out(entry, "rev-parse", "HEAD:" + TEST_PATH) != TEST_BLOB:
        raise GateError("entry test blob unexpectedly changed")

    entry_files = []
    for path in ENTRY_PATHS:
        full = entry / path
        if not full.is_file():
            raise GateError("entry file missing: %s" % path)
        entry_files.append(
            {
                "path": path,
                "sha256": sha256_file(full),
                "size": full.stat().st_size,
            }
        )

    return {
        "schema": "r4-hosted-entry-identity-v1",
        "entry_commit": head,
        "entry_tree": git_out(entry, "rev-parse", "HEAD^{tree}"),
        "entry_parents": parents,
        "commit_marker": COMMIT_MARKER,
        "base_main": {"commit": BASE_MAIN, "tree": BASE_TREE},
        "old_candidate": {
            "commit": OLD_CANDIDATE,
            "tree": OLD_CANDIDATE_TREE,
            "parent": BASE_MAIN,
            "product_blob": CANDIDATE_PRODUCT_BLOB,
            "test_blob": OLD_TEST_BLOB,
        },
        "old_overlay": {
            "commit": OLD_OVERLAY,
            "tree": OLD_OVERLAY_TREE,
            "parent": BASE_MAIN,
            "product_blob": OVERLAY_PRODUCT_BLOB,
            "test_blob": OLD_TEST_BLOB,
        },
        "prev_candidate": {
            "commit": PREV_CANDIDATE,
            "tree": PREV_CANDIDATE_TREE,
            "parent": OLD_CANDIDATE,
            "product_blob": CANDIDATE_PRODUCT_BLOB,
            "test_blob": PREV_TEST_BLOB,
        },
        "prev_overlay": {
            "commit": PREV_OVERLAY,
            "tree": PREV_OVERLAY_TREE,
            "parent": OLD_OVERLAY,
            "product_blob": OVERLAY_PRODUCT_BLOB,
            "test_blob": PREV_TEST_BLOB,
        },
        "candidate": {
            "commit": CANDIDATE,
            "tree": CANDIDATE_TREE,
            "parent": PREV_CANDIDATE,
            "product_blob": CANDIDATE_PRODUCT_BLOB,
            "product_sha256": CANDIDATE_PRODUCT_SHA256,
            "test_blob": TEST_BLOB,
            "test_sha256": TEST_SHA256,
        },
        "overlay": {
            "commit": OVERLAY,
            "tree": OVERLAY_TREE,
            "parent": PREV_OVERLAY,
            "product_blob": OVERLAY_PRODUCT_BLOB,
            "product_sha256": OVERLAY_PRODUCT_SHA256,
            "test_blob": TEST_BLOB,
            "test_sha256": TEST_SHA256,
        },
        "entry_added_paths": list(ENTRY_PATHS),
        "entry_files": entry_files,
        "event_before": event_before,
        "event_name": "push",
        "tested_object_is_entry": False,
    }


def verify_test_shape(tree):
    test_file = Path(tree) / TEST_PATH
    text = test_file.read_text(encoding="utf-8")
    lines = text.splitlines()
    if len(lines) != TEST_LINES:
        raise GateError("test line count %d != %d" % (len(lines), TEST_LINES))
    module = ast.parse(text)
    classes = [
        node
        for node in module.body
        if isinstance(node, ast.ClassDef) and node.name == TEST_CLASS
    ]
    if len(classes) != 1:
        raise GateError("expected exactly one %s class" % TEST_CLASS)
    methods = [
        node.name
        for node in classes[0].body
        if isinstance(node, ast.FunctionDef) and node.name.startswith("test_")
    ]
    if len(methods) != 11 or set(methods) != set(EXPECTED_METHODS):
        raise GateError("test method set mismatch: %r" % (methods,))
    for line_number, expected_source in ASSERTION_LINES.items():
        actual_source = lines[line_number - 1].strip()
        if actual_source != expected_source:
            raise GateError(
                "test line %d mismatch: %r != %r"
                % (line_number, actual_source, expected_source)
            )
    return {
        "lines": len(lines),
        "method_count": len(methods),
        "methods_in_file_order": methods,
        "assertion_lines": {str(k): v for k, v in ASSERTION_LINES.items()},
    }


def verify_worktree(tree, label):
    tree = Path(tree).resolve()
    spec = TREE_SPECS[label]
    if git_out(tree, "rev-parse", "HEAD") != spec["commit"]:
        raise GateError("%s worktree HEAD mismatch" % label)
    if git_out(tree, "rev-parse", "HEAD^{tree}") != spec["tree"]:
        raise GateError("%s worktree tree mismatch" % label)
    parents = raw_parents(tree, "HEAD")
    if parents != [spec["parent"]]:
        raise GateError("%s worktree parent mismatch: %r" % (label, parents))

    product_blob = git_out(tree, "rev-parse", "HEAD:" + PRODUCT_PATH)
    test_blob = git_out(tree, "rev-parse", "HEAD:" + TEST_PATH)
    if product_blob != spec["product_blob"]:
        raise GateError("%s product blob mismatch" % label)
    if test_blob != spec["test_blob"]:
        raise GateError("%s test blob mismatch" % label)

    worktree_product_blob = git_out(tree, "hash-object", PRODUCT_PATH)
    worktree_test_blob = git_out(tree, "hash-object", TEST_PATH)
    if worktree_product_blob != spec["product_blob"]:
        raise GateError("%s working product file does not match HEAD blob" % label)
    if worktree_test_blob != TEST_BLOB:
        raise GateError("%s working test file does not match HEAD blob" % label)

    product_sha = sha256_file(tree / PRODUCT_PATH)
    test_sha = sha256_file(tree / TEST_PATH)
    if product_sha != spec["product_sha256"]:
        raise GateError("%s product SHA-256 mismatch" % label)
    if test_sha != TEST_SHA256:
        raise GateError("%s test SHA-256 mismatch" % label)

    status = run_git(
        tree, "status", "--porcelain=v1", "--untracked-files=all"
    ).stdout
    diff_rc = run_git(tree, "diff", "--quiet", "HEAD", "--", check=False).returncode
    cached_rc = run_git(tree, "diff", "--cached", "--quiet", check=False).returncode
    clean = status == "" and diff_rc == 0 and cached_rc == 0
    if not clean:
        raise GateError(
            "%s worktree is not clean: status=%r diff_rc=%s cached_rc=%s"
            % (label, status, diff_rc, cached_rc)
        )

    shape = verify_test_shape(tree)
    return {
        "schema": "r4-hosted-checkout-identity-v1",
        "label": label,
        "worktree": str(tree),
        "commit": spec["commit"],
        "tree": spec["tree"],
        "parents": parents,
        "product_blob": product_blob,
        "product_sha256": product_sha,
        "test_blob": test_blob,
        "test_sha256": test_sha,
        "clean": clean,
        "status_porcelain": status,
        "diff_rc": diff_rc,
        "cached_diff_rc": cached_rc,
        "test_shape": shape,
    }


def write_json(path, payload):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


def command_prepare(args):
    evidence = Path(args.evidence).resolve()
    trees = Path(args.trees).resolve()
    evidence.mkdir(parents=True, exist_ok=True)
    trees.mkdir(parents=True, exist_ok=True)

    entry_identity = verify_entry(args.entry, args.event_before)
    write_json(evidence / "00-entry" / "entry_identity.json", entry_identity)

    checkouts = {}
    for label in ("overlay", "candidate"):
        dest = trees / label
        if dest.exists():
            raise GateError("worktree destination already exists: %s" % dest)
        run_git(args.entry, "worktree", "add", "--detach", str(dest), TREE_SPECS[label]["commit"])
        checkouts[label] = verify_worktree(dest, label)

    write_json(evidence / "00-entry" / "checkout_identities.json", checkouts)
    print(json.dumps({"prepared": checkouts}, indent=2, sort_keys=True))
    return 0


def command_verify(args):
    evidence = Path(args.evidence).resolve()
    identity = verify_worktree(args.tree, args.label)
    identity["phase"] = args.phase
    out = evidence / "00-entry" / (
        "verify_%s_%s.json" % (args.label, args.phase.replace("-", "_"))
    )
    write_json(out, identity)
    print(json.dumps(identity, indent=2, sort_keys=True))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)

    prepare = sub.add_parser("prepare")
    prepare.add_argument("--entry", required=True)
    prepare.add_argument("--trees", required=True)
    prepare.add_argument("--evidence", required=True)
    prepare.add_argument("--event-before", required=True)
    prepare.set_defaults(func=command_prepare)

    verify = sub.add_parser("verify")
    verify.add_argument("--entry", required=True)
    verify.add_argument("--tree", required=True)
    verify.add_argument("--label", required=True, choices=sorted(TREE_SPECS))
    verify.add_argument("--phase", required=True)
    verify.add_argument("--evidence", required=True)
    verify.set_defaults(func=command_verify)

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except Exception as exc:
        print("R4_GATE_ERROR: %s: %s" % (type(exc).__name__, exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
