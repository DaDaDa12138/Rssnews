#!/usr/bin/env python3
"""Isolated post-build entry identity verifier bound to trusted GitHub event SHA (no self-reference)."""

import argparse
import json
import pathlib
import subprocess
import sys

ALLOWED_ADDED = [
    ".ci/knowledge_highlight_note_image/assemble_chain_input.py",
    ".ci/knowledge_highlight_note_image/capture_static_resources.mjs",
    ".ci/knowledge_highlight_note_image/cleanup_image_check.py",
    ".ci/knowledge_highlight_note_image/collect_image_evidence.py",
    ".ci/knowledge_highlight_note_image/fetch_artifact.py",
    ".ci/knowledge_highlight_note_image/final_gate.py",
    ".ci/knowledge_highlight_note_image/knowledge_highlight_note_behavior.mjs",
    ".ci/knowledge_highlight_note_image/make_behavior_receipt.py",
    ".ci/knowledge_highlight_note_image/record_job_summary.py",
    ".ci/knowledge_highlight_note_image/seed_image_fixture.py",
    ".ci/knowledge_highlight_note_image/start_image_stack.py",
    ".ci/knowledge_highlight_note_image/validate_identity_inputs.py",
    ".ci/knowledge_highlight_note_image/verify_entry_identity.py",
    ".ci/knowledge_highlight_note_image/verify_image_chain.py",
    ".github/workflows/knowledge-highlight-note-image-check.yml",
]
KNOWLEDGE_BLOB = "bc81451717c9fd876e019c96740160a50b139cb4"


def git(repo, *args):
    result = subprocess.run(["git", "--no-replace-objects", "-C", repo, *args], text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if result.returncode != 0:
        raise RuntimeError("git %s failed: %s" % (" ".join(args), result.stderr.strip()))
    return result.stdout.strip()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--event-before", required=True)
    parser.add_argument("--event-ref", required=True)
    parser.add_argument("--event-sha", required=True)
    parser.add_argument("--run-attempt", required=True)
    parser.add_argument("--expected-release-commit", required=True)
    parser.add_argument("--expected-release-tree", required=True)
    parser.add_argument("--expected-branch-ref", required=True)
    parser.add_argument("--expected-release-workflow-blob", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    errors = []
    workspace = str(pathlib.Path(args.workspace).resolve())
    if args.event_before != "0" * 40:
        errors.append("event.before is not all-zero first push")
    if args.event_ref != args.expected_branch_ref:
        errors.append("event ref mismatch")
    if str(args.run_attempt) != "1":
        errors.append("post-build entry run_attempt is not 1")
    head = head_tree = parents = None
    try:
        head = git(workspace, "rev-parse", "HEAD")
        head_tree = git(workspace, "rev-parse", "HEAD^{tree}")
        parents = git(workspace, "rev-list", "--parents", "-n", "1", "HEAD").split()[1:]
        if head != args.event_sha:
            errors.append("checkout HEAD does not equal trusted github event SHA")
        if parents != [args.expected_release_commit]:
            errors.append("entry parent is not exact frozen release commit: %r" % parents)
        release_commit = git(workspace, "rev-parse", args.expected_release_commit + "^{commit}")
        release_tree = git(workspace, "rev-parse", args.expected_release_commit + "^{tree}")
        if release_commit != args.expected_release_commit or release_tree != args.expected_release_tree:
            errors.append("release commit/tree mismatch")
        if git(workspace, "rev-parse", args.expected_release_commit + ":media/js/newsblur/views/knowledge_view.js") != KNOWLEDGE_BLOB:
            errors.append("release target knowledge blob mismatch")
        if git(workspace, "rev-parse", args.expected_release_commit + ":.github/workflows/release-image.yml") != args.expected_release_workflow_blob:
            errors.append("release-image workflow blob mismatch")
        raw_diff = git(workspace, "diff", "--name-status", "--no-renames", args.expected_release_commit, head)
        diff = [line.split("\t", 1) for line in raw_diff.splitlines() if line.strip()]
        expected = [["A", p] for p in sorted(ALLOWED_ADDED)]
        if sorted(diff) != sorted(expected):
            errors.append("entry diff is not exactly allowed added CI paths: %r" % diff)
        status = git(workspace, "status", "--porcelain=v1", "--untracked-files=all")
        if status:
            errors.append("entry checkout is not clean")
    except Exception as exc:  # noqa: BLE001
        errors.append(str(exc))
    payload = {
        "schema": "kh-image-entry-identity-v2",
        "ok": not errors,
        "errors": errors,
        "entry_commit": head,
        "entry_tree": head_tree,
        "entry_parent": args.expected_release_commit,
        "trusted_event_sha": args.event_sha,
        "release_commit": args.expected_release_commit,
        "release_tree": args.expected_release_tree,
        "branch_ref": args.expected_branch_ref,
        "event_before": args.event_before,
        "run_attempt": str(args.run_attempt),
        "tested_object_is_entry": False,
        "allowed_added_paths": ALLOWED_ADDED,
    }
    pathlib.Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    pathlib.Path(args.out).write_text(json.dumps(payload, indent=2) + "\n")
    print("ENTRY_IDENTITY_OK" if not errors else "ENTRY_IDENTITY_FAILED")
    return 0 if not errors else 1


if __name__ == "__main__":
    sys.exit(main())
