#!/usr/bin/env python3
"""CI/local contract check for the story-hashes branch preparation.

Verifies:
  * the fixed baseline commit exists and candidate differs only by the two
    product files plus the temporary CI/probe increment;
  * models.py changes stay inside UserSubscription.story_hashes and remove the
    dead uU reads while keeping metrics/rebuild logic;
  * the probe's exact key whitelist covers every Redis key prefix used by
    story_hashes / unread_story_hashes_for_story_hashes and never uses SCAN or
    broad deletion patterns;
  * the new fake-Redis test exists and the temporary workflow is manual-only,
    read-only, GitHub-hosted, uses PG18/Redis8 and has no pull_request_target,
    secrets or write permissions;
  * records actual checkout hashes, file hashes, dependency hash and runner
    identity for the archival report.
"""

import argparse
import ast
import hashlib
import json
import os
import platform
import re
import subprocess
import sys
from pathlib import Path

EXPECTED_BASELINE = "5292cad6c5881af5cf9561df4f76f5e6983339e0"
PRODUCT_FILES = ["apps/reader/models.py", "apps/reader/tests_story_hashes_cache.py"]
TEMP_FILES = [
    ".github/workflows/story-hashes-probe.yml",
    ".ci/story-hashes-probe/probe_story_hashes.py",
    ".ci/story-hashes-probe/compare_probe.py",
    ".ci/story-hashes-probe/verify_branch_contract.py",
    ".ci/story-hashes-probe/sitecustomize.py",
]
EXPECTED_WHITELIST_SIZE = 442


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def run_git(repo, *args, check=True):
    result = subprocess.run(["git", "-C", str(repo), *args], text=True, capture_output=True)
    if check and result.returncode != 0:
        raise RuntimeError("git %s failed: %s" % (" ".join(args), result.stderr.strip()))
    return result


def function_span(source, class_name, function_name):
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == class_name:
            for child in node.body:
                if isinstance(child, ast.FunctionDef) and child.name == function_name:
                    return child.lineno, child.end_lineno, child
    raise RuntimeError("missing %s.%s" % (class_name, function_name))


def changed_line_numbers(repo, baseline, path):
    diff = run_git(repo, "diff", "--unified=0", baseline, "HEAD", "--", path).stdout
    old_lines = []
    new_lines = []
    old_no = new_no = None
    for line in diff.splitlines():
        if line.startswith("@@"):
            old_part, new_part = line.split("@@")[1].strip().split()
            old_no = int(old_part.split(",")[0][1:])
            new_no = int(new_part.split(",")[0][1:])
            continue
        if old_no is None:
            continue
        if line.startswith("-") and not line.startswith("---"):
            old_lines.append(old_no)
            old_no += 1
        elif line.startswith("+") and not line.startswith("+++"):
            new_lines.append(new_no)
            new_no += 1
    return old_lines, new_lines


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--baseline-commit", default=EXPECTED_BASELINE)
    parser.add_argument("--expected-sha")
    parser.add_argument("--repo", default=".")
    parser.add_argument("--out", required=True)
    parser.add_argument("--base-dir")
    parser.add_argument("--candidate-dir")
    parser.add_argument("--probe")
    args = parser.parse_args()

    repo = Path(args.repo).resolve()
    checks = []
    errors = []

    def check(name, condition, detail=""):
        checks.append({"name": name, "ok": bool(condition), "detail": str(detail)})
        if not condition:
            errors.append("%s: %s" % (name, detail))

    check("baseline commit fixed", args.baseline_commit == EXPECTED_BASELINE, args.baseline_commit)
    baseline_commit = run_git(repo, "rev-parse", args.baseline_commit).stdout.strip()
    candidate_commit = run_git(repo, "rev-parse", "HEAD").stdout.strip()
    baseline_tree = run_git(repo, "rev-parse", args.baseline_commit + "^{tree}").stdout.strip()
    candidate_tree = run_git(repo, "rev-parse", "HEAD^{tree}").stdout.strip()
    check("baseline commit resolves", baseline_commit == args.baseline_commit, baseline_commit)
    if args.expected_sha:
        check(
            "checkout matches pushed SHA",
            candidate_commit == args.expected_sha,
            "HEAD=%s GITHUB_SHA=%s" % (candidate_commit, args.expected_sha),
        )
    check("checkout clean", run_git(repo, "status", "--porcelain").stdout.strip() == "", "git status --porcelain must be empty")

    changed_paths = sorted(
        run_git(repo, "diff", "--name-only", args.baseline_commit, "HEAD").stdout.splitlines()
    )
    expected_paths = sorted(PRODUCT_FILES + TEMP_FILES)
    check("changed paths exact", changed_paths == expected_paths, changed_paths)

    baseline_models_bytes = run_git(repo, "show", "%s:apps/reader/models.py" % args.baseline_commit, check=True).stdout.encode()
    candidate_models = (repo / "apps/reader/models.py").read_text()
    candidate_test = (repo / "apps/reader/tests_story_hashes_cache.py").read_text()
    baseline_models = baseline_models_bytes.decode()

    base_start, base_end, _ = function_span(baseline_models, "UserSubscription", "story_hashes")
    cand_start, cand_end, cand_func = function_span(candidate_models, "UserSubscription", "story_hashes")
    old_changed, new_changed = changed_line_numbers(repo, args.baseline_commit, "apps/reader/models.py")
    check(
        "models.py diff inside story_hashes",
        all(base_start <= line <= base_end for line in old_changed)
        and all(cand_start <= line <= cand_end for line in new_changed),
        "base %s-%s candidate %s-%s changed=%s/%s" % (base_start, base_end, cand_start, cand_end, len(old_changed), len(new_changed)),
    )
    compile(candidate_models, "apps/reader/models.py", "exec")
    compile(candidate_test, "apps/reader/tests_story_hashes_cache.py", "exec")
    func_source = ast.get_source_segment(candidate_models, cand_func) or ""
    for removed in (
        "manual_unread_feed_oldest_date",
        "oldest_manual_unread",
        "manual_unread_pipeline",
        "user_manual_unread_stories_feed_key",
        "uU:",
    ):
        check("removed from story_hashes: %s" % removed, removed not in func_source)
    check("story_hashes has one EXISTS call", func_source.count(".exists(") == 1, func_source.count(".exists("))
    check(
        "story_hashes EXISTS is zU",
        'unread_cache_pipeline.exists(f"zU:{user_id}:{us.feed_id}")' in func_source,
    )
    check("story_hashes has no direct zrevrange", ".zrevrange(" not in func_source)
    check("story_hashes reads results[i]", "cache_exists = bool(results[i])" in func_source)

    base_metrics = baseline_models[
        baseline_models.index("        if not store_stories_key:\n            story_hashes_duration") :
        baseline_models.index("        chunk_count = 0", baseline_models.index("        if not store_stories_key:\n            story_hashes_duration"))
    ]
    cand_metrics = candidate_models[
        candidate_models.index("        if not store_stories_key:\n            story_hashes_duration") :
        candidate_models.index("        chunk_count = 0", candidate_models.index("        if not store_stories_key:\n            story_hashes_duration"))
    ]
    check("metrics log block unchanged", base_metrics == cand_metrics)
    base_loop = baseline_models[
        baseline_models.index("                max_score = current_time") :
        baseline_models.index("        if not store_stories_key:", baseline_models.index("                max_score = current_time"))
    ]
    cand_loop = candidate_models[
        candidate_models.index("                max_score = current_time") :
        candidate_models.index("        if not store_stories_key:", candidate_models.index("                max_score = current_time"))
    ]
    check("unread rebuild/read-filter loop unchanged", base_loop == cand_loop)

    probe_path = repo / ".ci/story-hashes-probe/probe_story_hashes.py"
    probe_source = probe_path.read_text()
    check("probe no SCAN/broad cleanup", "scan_iter" not in probe_source and "match=" not in probe_source and ".keys(" not in probe_source)
    check(
        "probe exact whitelist + preflight",
        "exact_fixture_keys" in probe_source
        and "_preflight_fixture_keys" in probe_source
        and "refusing to delete pre-existing Redis keys" in probe_source,
    )
    check(
        "probe isolated opt-in",
        "STORY_HASHES_PROBE_ISOLATED" in probe_source and "R02_TEST_ISOLATION" in probe_source,
    )
    for needle in (
        '"zF:%s" % feed_id',
        '"zU:%s:%s" % (self.user.pk, feed_id)',
        '"zT:%s:%s" % (self.user.pk, feed_id)',
        '"RS:%s:%s" % (self.user.pk, feed_id)',
        '"RS:%s" % self.user.pk',
        '"uU:%s:%s" % (self.user.pk, feed_id)',
        '"uU:%s" % self.user.pk',
    ):
        check("probe whitelist covers %s" % needle, needle in probe_source)
    check("probe does not use store_stories_key", "store_stories_key" not in probe_source)
    check(
        "probe records call-layer + server commandstats + key audit",
        all(token in probe_source for token in ("call_layer_commands", "server_commandstats", "key_audit", "parse_commandstats")),
    )

    unread_func_span = function_span(candidate_models, "UserSubscription", "unread_story_hashes_for_story_hashes")
    unread_source = ast.get_source_segment(candidate_models, unread_func_span[2]) or ""
    prefixes = set(re.findall(r"\b(zF|zU|zT|RS|uU):", func_source + "\n" + unread_source))
    check("story_hashes key prefixes are whitelisted", prefixes <= {"zF", "zU", "zT", "RS", "uU"}, sorted(prefixes))

    check(
        "new fake-Redis test present",
        "Test_StoryHashesUnreadCacheProbe" in candidate_test
        and "test_unread_probe_skips_manual_unread_keys_and_reads_zU_once_per_feed" in candidate_test
        and "test_all_filter_does_not_probe_unread_cache" in candidate_test
        and 'patch("apps.reader.models.redis.Redis"' in candidate_test,
    )
    check("new test no real zrevrange crash", 'return [("dummy-manual-unread", 0)]' in candidate_test)

    workflow_source = (repo / ".github/workflows/story-hashes-probe.yml").read_text()
    ci_source = (repo / ".github/workflows/ci.yml").read_text()
    top_level_env = workflow_source.split("jobs:", 1)[0]
    check(
        "workflow push-only exact temp branch",
        "push:" in workflow_source
        and "branches:" in workflow_source
        and "- ci/story-hashes-probe-temp" in workflow_source
        and "- main" not in workflow_source
        and "workflow_dispatch" not in workflow_source
        and "pull_request_target" not in workflow_source
        and "pull_request" not in workflow_source,
    )
    check(
        "workflow checkout pinned to pushed SHA",
        "ref: ${{ github.sha }}" in workflow_source and "--expected-sha" in workflow_source,
    )
    check("workflow no secrets", "secrets." not in workflow_source)
    check(
        "workflow read-only permissions",
        "permissions:\n  contents: read" in workflow_source and "contents: write" not in workflow_source,
    )
    check(
        "workflow GitHub-hosted PG18/Redis8",
        "runs-on: ubuntu-latest" in workflow_source
        and "image: postgres:18" in workflow_source
        and "image: redis:8" in workflow_source
        and "self-hosted" not in workflow_source,
    )
    check(
        "workflow no job-level proxy env",
        all(token not in workflow_source for token in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY")),
    )
    check(
        "netguard scoped to test steps",
        "STORY_HASHES_NETGUARD" not in top_level_env
        and workflow_source.count('STORY_HASHES_NETGUARD: "1"') >= 5,
        workflow_source.count('STORY_HASHES_NETGUARD: "1"'),
    )
    check(
        "workflow fail-fast + run-count assertion",
        "--failfast" in workflow_source and "Ran 2 tests" in workflow_source,
    )
    check(
        "candidate positive log has names, Ran 2 tests, OK, no skip",
        all(
            token in workflow_source
            for token in (
                'grep -Fq "Ran 2 tests"',
                'grep -qx "OK"',
                'grep -Fq "test_unread_probe_skips_manual_unread_keys_and_reads_zU_once_per_feed"',
                'grep -Fq "test_all_filter_does_not_probe_unread_cache"',
                '! grep -q "skipped="',
            )
        )
        and "grep -c ' \\.\\.\\. ok$'" not in workflow_source,
    )
    check(
        "probe commandstats supports mapping/string and validates errors",
        all(
            token in probe_source
            for token in (
                "from collections.abc import Mapping",
                "mapping missing required field",
                "string missing required field",
                "has unsupported type",
                "is not numeric",
            )
        ),
    )
    compare_source = (repo / ".ci/story-hashes-probe/compare_probe.py").read_text()
    check(
        "compare excludes infrastructure ping/info, keeps MULTI/EXEC",
        'INFRA_COMMANDS = ("ping", "info")' in compare_source
        and "server_calls" in compare_source
        and "MULTI/EXEC" in compare_source,
    )
    check(
        "negative control exact assertion/reason",
        all(
            token in workflow_source
            for token in (
                'if [ "$rc" -eq 124 ]',
                'if [ "$rc" -ne 1 ]',
                "FAIL: test_unread_probe_skips_manual_unread_keys_and_reads_zU_once_per_feed",
                "AssertionError: 200 != 100",
                "FAILED (failures=1)",
                "test_all_filter_does_not_probe_unread_cache",
                "ModuleNotFoundError",
                "ImproperlyConfigured",
            )
        ),
    )
    for token in (
        "pip install --require-hashes -r config/requirements.lock",
        'pip install "pywebpush>=2.0,<3"',
        'python-version: "3.13"',
        "image: postgres:18",
        "image: redis:8",
        "DJANGO_SETTINGS_MODULE: newsblur_web.settings_test",
        "R02_TEST_DB_NAME: newsblur",
        'AI_ENABLED: "False"',
        'PUSH_ENABLED: "False"',
        'TRANSLATE_ENABLED: "False"',
        "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1",
        "actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0",
    ):
        check(
            "workflow reuses ci.yml token: %s" % token,
            token in workflow_source and token in ci_source,
        )
    check(
        "workflow reuses existing isolation checks",
        "apps.reader.tests_isolation" in workflow_source
        and "manage.py check --settings=newsblur_web.settings_test" in workflow_source,
    )
    check(
        "workflow pinned upload-artifact matches repo pin",
        "actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9" in workflow_source,
    )

    exported = {}
    if args.candidate_dir:
        cdir = Path(args.candidate_dir)
        exported["candidate"] = {
            "models_sha256": sha256_bytes((cdir / "apps/reader/models.py").read_bytes()),
            "test_sha256": sha256_bytes((cdir / "apps/reader/tests_story_hashes_cache.py").read_bytes()),
            "probe_sha256": sha256_bytes((cdir / "apps/reader/tests_story_hashes_probe.py").read_bytes()),
        }
        check("exported candidate models hash", exported["candidate"]["models_sha256"] == sha256_bytes(candidate_models.encode()))
        check("exported candidate test hash", exported["candidate"]["test_sha256"] == sha256_bytes(candidate_test.encode()))
        check("exported candidate probe hash", exported["candidate"]["probe_sha256"] == sha256_bytes(probe_source.encode()))
    if args.base_dir:
        bdir = Path(args.base_dir)
        exported["base"] = {
            "models_sha256": sha256_bytes((bdir / "apps/reader/models.py").read_bytes()),
            "probe_sha256": sha256_bytes((bdir / "apps/reader/tests_story_hashes_probe.py").read_bytes()),
        }
        check("exported base models hash", exported["base"]["models_sha256"] == sha256_bytes(baseline_models_bytes))
        check("exported base probe hash", exported["base"]["probe_sha256"] == sha256_bytes(probe_source.encode()))

    try:
        pip_freeze = subprocess.check_output(
            [sys.executable, "-m", "pip", "freeze"], text=True, stderr=subprocess.DEVNULL
        )
    except Exception:
        pip_freeze = ""
    env_info = {
        "runner_name": os.environ.get("RUNNER_NAME"),
        "runner_os": os.environ.get("RUNNER_OS"),
        "runner_arch": os.environ.get("RUNNER_ARCH"),
        "github_sha": os.environ.get("GITHUB_SHA"),
        "github_ref": os.environ.get("GITHUB_REF"),
        "github_event_name": os.environ.get("GITHUB_EVENT_NAME"),
        "github_run_id": os.environ.get("GITHUB_RUN_ID"),
        "python_version": platform.python_version(),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "cpu_count": os.cpu_count(),
        "pip_freeze_sha256": sha256_bytes(pip_freeze.encode()),
    }
    source_hashes = {
        "baseline_models": sha256_bytes(baseline_models_bytes),
        "candidate_models": sha256_bytes(candidate_models.encode()),
        "candidate_test": sha256_bytes(candidate_test.encode()),
        "probe": sha256_bytes(probe_source.encode()),
        "workflow": sha256_bytes(workflow_source.encode()),
        "requirements_lock": sha256_bytes((repo / "config/requirements.lock").read_bytes()),
    }
    result = {
        "ok": not errors,
        "baseline_commit": baseline_commit,
        "baseline_tree": baseline_tree,
        "candidate_commit": candidate_commit,
        "candidate_tree": candidate_tree,
        "expected_sha": args.expected_sha,
        "checkout_matches_push_sha": (candidate_commit == args.expected_sha) if args.expected_sha else None,
        "changed_paths": changed_paths,
        "product_files": PRODUCT_FILES,
        "temp_files": TEMP_FILES,
        "source_hashes": source_hashes,
        "exported": exported,
        "environment": env_info,
        "checks": checks,
        "errors": errors,
        "expected_whitelist_size": EXPECTED_WHITELIST_SIZE,
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(json.dumps({"ok": result["ok"], "errors": errors, "checks": len(checks)}, indent=2))
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
