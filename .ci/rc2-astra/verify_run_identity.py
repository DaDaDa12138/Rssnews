#!/usr/bin/env python3
"""Verify the actual GitHub push run identity and exact changed file bytes.

Checks the event SHA/ref, checkout HEAD, actual origin/main object, unique parent
(expected main object), parent tree, exact changed-path whitelist, every changed
file's bytes against expected-files.sha256, clean worktree, and the actual
GITHUB_RUN_ID/GITHUB_RUN_ATTEMPT.  An optional browser result must match the same
run id, run attempt, event SHA and ref.
"""
import argparse
import hashlib
import json
import os
import pathlib
import subprocess

EXPECTED_BASE = "953f7a84faedf76fe336c4947062be81501ee177"
EXPECTED_BASE_TREE = "f1e492925f5d6e1705e2ac97435f0f23a28bb598"
EXPECTED_REF = "refs/heads/ci/rc2-astra-mobile-reader-temp-r9w"
MANIFEST_PATH = ".ci/rc2-astra/expected-files.sha256"
PRODUCT_PATHS = [
    "media/css/reader/README.md",
    "media/css/reader/r59-rc2-reader.css",
    "media/js/newsblur/common/assetmodel.js",
    "media/js/newsblur/common/story_tools.js",
    "media/js/newsblur/models/stories.js",
    "media/js/newsblur/reader/reader.js",
    "media/js/newsblur/reader/reader_taskbar_info.js",
    "media/js/newsblur/views/grid_reader_view.js",
    "media/js/newsblur/views/story_detail_view.js",
    "media/js/newsblur/views/story_title_view.js",
    "media/js/newsblur/views/story_titles_view.js",
    "newsblur_web/assets.yml",
    "templates/reader/_app_rail.xhtml",
    "templates/reader/feeds_skeleton.xhtml",
]
CI_PATHS = [
    ".ci/rc2-astra/expected-files.sha256",
    ".ci/rc2-astra/isolation_check.py",
    ".ci/rc2-astra/rc2_astra_mobile_reader_behavior.mjs",
    ".ci/rc2-astra/run_isolated_boundary.sh",
    ".ci/rc2-astra/sanitize_logs.py",
    ".ci/rc2-astra/verify_evidence.py",
    ".ci/rc2-astra/verify_run_identity.py",
    ".github/workflows/rc2-astra-mobile-reader.yml",
    "apps/reader/management/commands/seed_rc2_astra_browser.py",
]
EXPECTED_PATHS = sorted(PRODUCT_PATHS + CI_PATHS)


def git(*args, binary=False):
    if binary:
        return subprocess.check_output(["git", *args])
    return subprocess.check_output(["git", *args], text=True).strip()


def read_expected_manifest():
    path = pathlib.Path(MANIFEST_PATH)
    if not path.exists():
        raise AssertionError("expected-files.sha256 is missing")
    expected = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        digest, rel = line.split("  ", 1)
        if rel in expected:
            raise AssertionError('duplicate manifest entry')
        expected[rel] = digest
    return expected


def build_identity(expected_base, expected_ref, browser_result=""):
    checks = []

    def check(name, cond, detail=""):
        checks.append({"name": name, "pass": bool(cond), "detail": detail})
        if not cond:
            raise AssertionError("%s: %s" % (name, detail))

    sha = os.environ.get("GITHUB_SHA", "")
    ref = os.environ.get("GITHUB_REF", "")
    event_path = os.environ.get("GITHUB_EVENT_PATH", "")
    run_id = os.environ.get("GITHUB_RUN_ID", "")
    run_attempt = os.environ.get("GITHUB_RUN_ATTEMPT", "")
    repository = os.environ.get("GITHUB_REPOSITORY", "")
    server_url = os.environ.get("GITHUB_SERVER_URL", "")
    workflow = os.environ.get("GITHUB_WORKFLOW", "")
    event_name = os.environ.get("GITHUB_EVENT_NAME", "")
    event = json.loads(pathlib.Path(event_path).read_text(encoding="utf-8"))
    head = git("rev-parse", "HEAD")
    parents_line = git("rev-list", "--parents", "-n", "1", "HEAD").split()
    parent = parents_line[1] if len(parents_line) >= 2 else ""
    parent_tree = git("rev-parse", parent + "^{tree}") if parent else ""
    try:
        origin_main = git("rev-parse", "--verify", "refs/remotes/origin/main")
    except subprocess.CalledProcessError:
        origin_main = ""
    origin_main_tree = git("rev-parse", origin_main + "^{tree}") if origin_main else ""
    changed = sorted(x for x in git("diff", "--name-only", "HEAD^", "HEAD").splitlines() if x)
    status_lines = [x for x in git("status", "--porcelain").splitlines() if x.strip()]
    base_type = git("cat-file", "-t", expected_base)
    base_tree = git("rev-parse", expected_base + "^{tree}")
    head_tree = git('rev-parse', 'HEAD^{tree}')
    manifest_bytes = git('show', 'HEAD:' + MANIFEST_PATH, binary=True)
    manifest_digest = hashlib.sha256(manifest_bytes).hexdigest()
    check('externally_reviewed_head', head == os.environ.get('RC2_REVIEW_HEAD'))
    check('externally_reviewed_tree', head_tree == os.environ.get('RC2_REVIEW_TREE'))
    check('externally_reviewed_manifest', manifest_digest == os.environ.get('RC2_REVIEW_MANIFEST') and
          pathlib.Path(MANIFEST_PATH).read_bytes() == manifest_bytes)
    expected_hashes = read_expected_manifest()
    actual_hashes = {}
    for rel in sorted(expected_hashes):
        try:
            actual_hashes[rel] = hashlib.sha256(git("show", "HEAD:" + rel, binary=True)).hexdigest()
        except subprocess.CalledProcessError:
            actual_hashes[rel] = "MISSING"
    expected_files = sorted(expected_hashes)
    changed_without_manifest = sorted(x for x in changed if x != MANIFEST_PATH)
    hash_mismatches = [rel for rel in expected_files if actual_hashes.get(rel) != expected_hashes[rel]]
    event_ref = event.get("ref", "")
    event_after = event.get("after", "")
    event_before = event.get("before", "")
    event_head = (event.get("head_commit") or {}).get("id", "")
    event_repo = (event.get("repository") or {}).get("full_name", "")

    check('hosted_runner', os.environ.get('RUNNER_ENVIRONMENT') == 'github-hosted')
    check('fixed_base_and_branch', expected_ref == EXPECTED_REF and expected_base == EXPECTED_BASE)
    check('regular_file_modes', all(git('ls-tree', 'HEAD', '--', p).startswith('100644 blob ') for p in EXPECTED_PATHS))
    check("run_id_present", bool(run_id), run_id)
    check("run_attempt_present", bool(run_attempt), run_attempt)
    check("event_name_is_push", event_name == "push", event_name)
    check('new_ref_only', event_before == '0' * 40 and event.get('created') is True and event.get('deleted') is False)
    check("exact_ref", ref == expected_ref and event_ref == expected_ref,
          {"GITHUB_REF": ref, "event_ref": event_ref, "expected": expected_ref})
    check("checkout_head_matches_event_sha", head == sha and event_after == sha and event_head == sha,
          {"head": head, "GITHUB_SHA": sha, "event_after": event_after, "event_head": event_head})
    check("base_main_object_is_commit", base_type == "commit", base_type)
    check("base_main_tree_matches_expected", base_tree == EXPECTED_BASE_TREE,
          {"base_tree": base_tree, "expected": EXPECTED_BASE_TREE})
    check("actual_origin_main_matches_expected_base", origin_main == expected_base,
          {"origin_main": origin_main, "expected": expected_base})
    check("actual_origin_main_tree_matches_expected", origin_main_tree == EXPECTED_BASE_TREE,
          {"origin_main_tree": origin_main_tree, "expected": EXPECTED_BASE_TREE})
    check("unique_parent_is_expected_main",
          len(parents_line) == 2 and parents_line[0] == head and parents_line[1] == expected_base,
          {"parents_line": parents_line, "head": head, "expected_parent": expected_base})
    check("parent_is_expected_base", parent == expected_base, {"parent": parent, "expected": expected_base})
    check("parent_tree_is_expected_base_tree", parent_tree == EXPECTED_BASE_TREE,
          {"parent_tree": parent_tree, "expected": EXPECTED_BASE_TREE})
    check("repository_matches", (not repository) or event_repo == repository,
          {"GITHUB_REPOSITORY": repository, "event_repo": event_repo})
    check("exact_changed_path_whitelist", changed == EXPECTED_PATHS,
          {"actual": changed, "expected": EXPECTED_PATHS,
           "missing": sorted(set(EXPECTED_PATHS) - set(changed)),
           "extra": sorted(set(changed) - set(EXPECTED_PATHS))})
    check("manifest_covers_all_other_changed_files", changed_without_manifest == expected_files,
          {"changed_without_manifest": changed_without_manifest, "manifest_files": expected_files})
    check("all_changed_file_bytes_match", not hash_mismatches,
          {"mismatches": hash_mismatches, "count": len(expected_files)})
    check("worktree_clean", not status_lines, status_lines)
    generated_paths = {
        "static": pathlib.Path("static").exists(),
        "media_js_build": pathlib.Path("media/js/build").exists(),
        "tools_dot_dir": pathlib.Path(".tools").exists(),
        "evidence_in_checkout": pathlib.Path("rc2-astra-evidence").exists(),
    }
    check("no_generated_outputs_or_tools_in_checkout", not any(generated_paths.values()), generated_paths)

    identity = {
        "schema": "rc2-astra.run_identity.v1",
        "ok": True,
        "run_id": run_id,
        "run_attempt": run_attempt,
        "run_url": "%s/%s/actions/runs/%s" % (server_url, repository, run_id) if server_url and repository else "",
        "workflow": workflow,
        "repository": repository,
        "event_name": event_name,
        "event_sha": sha,
        "event_before": event_before,
        "event_after": event_after,
        "head_sha": head,
        "head_tree": head_tree,
        "manifest_sha256": manifest_digest,
        "parent_sha": parent,
        "parent_tree": parent_tree,
        "origin_main_sha": origin_main,
        "origin_main_tree": origin_main_tree,
        "base_commit": expected_base,
        "base_tree": base_tree,
        "ref": ref,
        "expected_ref": expected_ref,
        "expected_base": expected_base,
        "changed_paths": changed,
        "expected_paths": EXPECTED_PATHS,
        "product_paths": PRODUCT_PATHS,
        "ci_paths": CI_PATHS,
        "manifest_path": MANIFEST_PATH,
        "verified_file_bytes": len(expected_files),
        "file_hashes": actual_hashes,
        "generated_paths_in_checkout": generated_paths,
        "checks": checks,
    }

    if browser_result:
        # Immutable bytes, taken before check() can append to identity['checks'].
        entrance = json.dumps(identity, sort_keys=True).encode()
        result_path = pathlib.Path(browser_result)
        if not result_path.is_file():
            raise AssertionError('missing browser result')
        result = json.loads(result_path.read_text(encoding="utf-8"))
        nested = result.get("run_identity") or {}
        matches = json.dumps(nested, sort_keys=True).encode() == entrance
        check('complete_nested_identity', matches and result.get('parent_sha') == expected_base)
        check('browser_result_exists', True, str(result_path))
        check("browser_result_schema", result.get("schema") == "rc2-astra.mobile_reader_behavior.v1",
              result.get("schema"))
        check("browser_result_run_id_matches_actual",
              str(result.get("run_id", "")) == run_id and str(nested.get("run_id", "")) == run_id,
              {"result": result.get("run_id"), "nested": nested.get("run_id"), "actual": run_id})
        check("browser_result_run_attempt_matches_actual",
              str(result.get("run_attempt", "")) == run_attempt and
              str(nested.get("run_attempt", "")) == run_attempt,
              {"result": result.get("run_attempt"), "nested": nested.get("run_attempt"), "actual": run_attempt})
        check("browser_result_event_sha_matches_actual",
              result.get("event_sha") == sha and nested.get("event_sha") == sha,
              {"result": result.get("event_sha"), "nested": nested.get("event_sha"), "actual": sha})
        check("browser_result_ref_matches_actual",
              result.get("ref") == ref and nested.get("ref") == ref,
              {"result": result.get("ref"), "nested": nested.get("ref"), "actual": ref})
        check("browser_result_parent_matches_actual",
              nested.get("parent_sha") == expected_base,
              {"nested_parent": nested.get("parent_sha"), "expected": expected_base})
        identity["browser_result"] = {
            "path": str(result_path),
            "run_id": result.get("run_id"),
            "run_attempt": result.get("run_attempt"),
            "event_sha": result.get("event_sha"),
            "ref": result.get("ref"),
            "passed": result.get("passed"),
            "failed": result.get("failed"),
        }
    return identity


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--expected-base", default=EXPECTED_BASE)
    parser.add_argument("--expected-ref", default=EXPECTED_REF)
    parser.add_argument("--output", default="rc2-astra-evidence/run-identity.json")
    parser.add_argument("--check-existing", default="")
    parser.add_argument("--browser-result", default="")
    args = parser.parse_args()
    out = pathlib.Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    try:
        identity = build_identity(args.expected_base, args.expected_ref, args.browser_result)
        if args.check_existing:
            existing = json.loads(pathlib.Path(args.check_existing).read_text(encoding="utf-8"))
            if args.browser_result and existing != json.loads(pathlib.Path(args.browser_result).read_text())['run_identity']:
                raise AssertionError('entry snapshot changed')
            for key in identity.keys() - {'browser_result', 'checks'}:
                if existing.get(key) != identity.get(key):
                    raise AssertionError("existing evidence mismatch for %s: %r != %r" % (key, existing.get(key), identity.get(key)))
            if not existing.get('ok') or not existing.get('checks') or not all(c['pass'] is True for c in existing['checks']):
                raise AssertionError('invalid original identity checks')
            identity["checked_existing"] = args.check_existing
        out.write_text(json.dumps(identity, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"ok": True, "run_id": identity["run_id"], "run_attempt": identity["run_attempt"],
                          "head_sha": identity["head_sha"], "parent_sha": identity["parent_sha"],
                          "origin_main_sha": identity["origin_main_sha"], "ref": identity["ref"],
                          "paths": len(identity["changed_paths"]),
                          "file_bytes": identity["verified_file_bytes"]}, sort_keys=True))
    except Exception as error:  # noqa: BLE001
        failure = {
            "schema": "rc2-astra.run_identity.v1",
            "ok": False,
            "error": "%s: %s" % (type(error).__name__, error),
            "run_id": os.environ.get("GITHUB_RUN_ID", ""),
            "run_attempt": os.environ.get("GITHUB_RUN_ATTEMPT", ""),
            "event_sha": os.environ.get("GITHUB_SHA", ""),
            "ref": os.environ.get("GITHUB_REF", ""),
            "expected_ref": args.expected_ref,
            "expected_base": args.expected_base,
            "browser_result": args.browser_result,
            "checks": [],
        }
        out.write_text(json.dumps(failure, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(failure, sort_keys=True))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
