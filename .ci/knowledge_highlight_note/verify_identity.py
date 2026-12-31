#!/usr/bin/env python3
"""Fixed-object identity checks for the knowledge highlight note hosted entry."""

import argparse
import json
import pathlib
import subprocess
import sys

BASELINE_COMMIT = "aaab1601649acf362bb2a1379eaae3912cb45d4d"
BASELINE_PARENTS = [
    "5292cad6c5881af5cf9561df4f76f5e6983339e0",
    "010660a339b3554459c4d43213160808fe8b3147",
]
BASELINE_TREE = "4d3131f44a4409630e231a98a96d322a0c5ddf83"
CANDIDATE_COMMIT = "e729135b954f4200e40862a6f81c9a9c116ea98b"
CANDIDATE_TREE = "f1e492925f5d6e1705e2ac97435f0f23a28bb598"
TARGET_PATH = "media/js/newsblur/views/knowledge_view.js"
BASELINE_BLOB = "16182de2883ce13a257cb9404bb180154c8400c6"
BASELINE_SHA256 = "a8072e484f9236b2b25fbc667cc908e2d4759934d541d0fa5c73a344a6d67611"
CANDIDATE_BLOB = "bc81451717c9fd876e019c96740160a50b139cb4"
CANDIDATE_SHA256 = "a36a03e41862cd342c53271759f03cde7bf0d568c9faf6d76eee742630154544"
EXPECTED_REF = "refs/heads/ci/knowledge-highlight-note-release-check-fix-temp"
ENTRY_ADDED_PATHS = [
    ".github/workflows/knowledge-highlight-note-release-check.yml",
    ".ci/knowledge_highlight_note/finalize_evidence.py",
    ".ci/knowledge_highlight_note/knowledge_highlight_note_behavior.mjs",
    ".ci/knowledge_highlight_note/run_logged.py",
    ".ci/knowledge_highlight_note/seed_fixture.py",
    ".ci/knowledge_highlight_note/verify_identity.py",
]


def git(repo, *args, check=True):
    result = subprocess.run(
        ["git", "--no-replace-objects", "-C", repo, *args],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if check and result.returncode != 0:
        raise RuntimeError("git %s failed: %s" % (" ".join(args), result.stderr.strip()))
    return result.stdout.strip()


def changelog(repo, old, new):
    raw = git(repo, "diff", "--name-status", "--no-renames", old, new)
    return [line.split("\t", 1) for line in raw.splitlines() if line.strip()]


def sha256(path):
    import hashlib

    return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()


def fail(errors, out):
    payload = {"schema": "kh-hosted-identity-v1", "ok": False, "errors": errors}
    if out:
        pathlib.Path(out).parent.mkdir(parents=True, exist_ok=True)
        pathlib.Path(out).write_text(json.dumps(payload, indent=2) + "\n")
    print(json.dumps(payload, indent=2))
    return 1


def check_entry(args):
    errors = []
    workspace = str(pathlib.Path(args.workspace).resolve())
    if args.event_before != "0" * 40:
        errors.append("event.before is not the all-zero first-push value")
    if args.event_ref != EXPECTED_REF:
        errors.append("event ref mismatch")
    if str(args.run_attempt) != "1":
        errors.append("run_attempt is not 1")

    def rev(spec):
        return git(workspace, "rev-parse", spec)

    head = rev("HEAD")
    head_tree = rev("HEAD^{tree}")
    head_parents = git(workspace, "rev-list", "--parents", "-n", "1", "HEAD").split()[1:]
    candidate = rev(CANDIDATE_COMMIT + "^{commit}")
    candidate_tree = rev(CANDIDATE_COMMIT + "^{tree}")
    candidate_parents = git(workspace, "rev-list", "--parents", "-n", "1", CANDIDATE_COMMIT).split()[1:]
    baseline = rev(BASELINE_COMMIT + "^{commit}")
    baseline_tree = rev(BASELINE_COMMIT + "^{tree}")
    baseline_parents = git(workspace, "rev-list", "--parents", "-n", "1", BASELINE_COMMIT).split()[1:]

    if candidate != CANDIDATE_COMMIT:
        errors.append("candidate commit mismatch")
    if candidate_tree != CANDIDATE_TREE:
        errors.append("candidate tree mismatch")
    if candidate_parents != [BASELINE_COMMIT]:
        errors.append("candidate parent mismatch: %r" % candidate_parents)
    if baseline != BASELINE_COMMIT or baseline_tree != BASELINE_TREE or baseline_parents != BASELINE_PARENTS:
        errors.append("baseline commit/tree/parents mismatch: %r" % baseline_parents)
    if head_parents != [CANDIDATE_COMMIT]:
        errors.append("entry commit parent mismatch: %r" % head_parents)

    candidate_diff = changelog(workspace, BASELINE_COMMIT, CANDIDATE_COMMIT)
    if candidate_diff != [["M", TARGET_PATH]]:
        errors.append("candidate diff is not exactly the target file modification: %r" % candidate_diff)
    entry_diff = changelog(workspace, CANDIDATE_COMMIT, head)
    if sorted(entry_diff) != sorted([["A", path] for path in ENTRY_ADDED_PATHS]):
        errors.append("entry diff is not exactly the allowed added paths: %r" % entry_diff)

    baseline_blob = rev(BASELINE_COMMIT + ":" + TARGET_PATH)
    candidate_blob = rev(CANDIDATE_COMMIT + ":" + TARGET_PATH)
    if baseline_blob != BASELINE_BLOB:
        errors.append("baseline target blob mismatch")
    if candidate_blob != CANDIDATE_BLOB:
        errors.append("candidate target blob mismatch")

    status = git(workspace, "status", "--porcelain=v1", "--untracked-files=all")
    if status:
        errors.append("entry checkout is not clean")

    payload = {
        "schema": "kh-hosted-entry-identity-v1",
        "ok": not errors,
        "errors": errors,
        "entry_commit": head,
        "entry_tree": head_tree,
        "entry_parents": head_parents,
        "event_before": args.event_before,
        "event_ref": args.event_ref,
        "run_attempt": str(args.run_attempt),
        "tested_object_is_entry": False,
        "baseline": {
            "commit": BASELINE_COMMIT,
            "tree": BASELINE_TREE,
            "parent": BASELINE_PARENTS[0],
            "parents": BASELINE_PARENTS,
            "target_blob": BASELINE_BLOB,
            "target_sha256": BASELINE_SHA256,
        },
        "candidate": {
            "commit": CANDIDATE_COMMIT,
            "tree": CANDIDATE_TREE,
            "parent": BASELINE_COMMIT,
            "target_blob": CANDIDATE_BLOB,
            "target_sha256": CANDIDATE_SHA256,
        },
        "target_path": TARGET_PATH,
        "entry_added_paths": [path for _, path in entry_diff],
        "candidate_diff": [{"status": status_, "path": path} for status_, path in candidate_diff],
    }
    if not errors and args.out:
        out = pathlib.Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(payload, indent=2) + "\n")
    if errors:
        return fail(errors, args.out)
    print("IDENTITY_OK entry=%s entry_tree=%s" % (head, head_tree))
    return 0


def check_tree(args):
    errors = []
    tree_path = str(pathlib.Path(args.path).resolve())
    expected_commit = BASELINE_COMMIT if args.label == "baseline" else CANDIDATE_COMMIT
    expected_tree = BASELINE_TREE if args.label == "baseline" else CANDIDATE_TREE
    expected_parents = BASELINE_PARENTS if args.label == "baseline" else [BASELINE_COMMIT]
    expected_blob = BASELINE_BLOB if args.label == "baseline" else CANDIDATE_BLOB
    expected_sha = BASELINE_SHA256 if args.label == "baseline" else CANDIDATE_SHA256
    try:
        head = git(tree_path, "rev-parse", "HEAD")
        tree = git(tree_path, "rev-parse", "HEAD^{tree}")
        parents = git(tree_path, "rev-list", "--parents", "-n", "1", "HEAD").split()[1:]
        commit_blob = git(tree_path, "rev-parse", "HEAD:" + TARGET_PATH)
        worktree_blob = git(tree_path, "hash-object", TARGET_PATH)
        worktree_sha = sha256(pathlib.Path(tree_path) / TARGET_PATH)
        status = git(tree_path, "status", "--porcelain=v1", "--untracked-files=all")
        diff = git(tree_path, "diff", "--quiet", "HEAD", check=False)
        cached = git(tree_path, "diff", "--cached", "--quiet", "HEAD", check=False)
    except Exception as error:  # noqa: BLE001
        return fail([str(error)], args.out)

    if head != expected_commit:
        errors.append("tree HEAD mismatch: %s" % head)
    if tree != expected_tree:
        errors.append("tree object mismatch: %s" % tree)
    if parents != expected_parents:
        errors.append("tree parents mismatch: %r" % parents)
    if commit_blob != expected_blob or worktree_blob != expected_blob:
        errors.append("target blob mismatch: commit=%s worktree=%s" % (commit_blob, worktree_blob))
    if worktree_sha != expected_sha:
        errors.append("target sha256 mismatch: %s" % worktree_sha)
    if status:
        errors.append("tested worktree is not clean: %s" % status)

    payload = {
        "schema": "kh-hosted-tree-identity-v1",
        "ok": not errors,
        "errors": errors,
        "label": args.label,
        "path": tree_path,
        "commit": head,
        "tree": tree,
        "parents": parents,
        "parent": parents[0] if parents else None,
        "target_path": TARGET_PATH,
        "target_blob": worktree_blob,
        "commit_target_blob": commit_blob,
        "target_sha256": worktree_sha,
        "clean": not status,
        "status_porcelain": status,
    }
    if errors:
        return fail(errors, args.out)
    if args.out:
        out = pathlib.Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(payload, indent=2) + "\n")
    print("TREE_OK label=%s commit=%s blob=%s clean=%s" % (args.label, head, worktree_blob, not status))
    return 0


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    entry = sub.add_parser("entry")
    entry.add_argument("--workspace", required=True)
    entry.add_argument("--event-before", required=True)
    entry.add_argument("--event-ref", required=True)
    entry.add_argument("--run-attempt", required=True)
    entry.add_argument("--out", default="")
    tree = sub.add_parser("tree")
    tree.add_argument("--label", choices=("baseline", "candidate"), required=True)
    tree.add_argument("--path", required=True)
    tree.add_argument("--out", default="")
    args = parser.parse_args()
    return check_entry(args) if args.command == "entry" else check_tree(args)


if __name__ == "__main__":
    sys.exit(main())
