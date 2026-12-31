#!/usr/bin/env python3
"""Validate paired hosted evidence and write summary/index/SHA256SUMS."""

import argparse
import datetime
import hashlib
import json
import pathlib
import re
import subprocess
import sys

BASELINE_COMMIT = "aaab1601649acf362bb2a1379eaae3912cb45d4d"
BASELINE_TREE = "4d3131f44a4409630e231a98a96d322a0c5ddf83"
BASELINE_PARENTS = [
    "5292cad6c5881af5cf9561df4f76f5e6983339e0",
    "010660a339b3554459c4d43213160808fe8b3147",
]
BASELINE_PARENT = BASELINE_PARENTS[0]
BASELINE_BLOB = "16182de2883ce13a257cb9404bb180154c8400c6"
BASELINE_TARGET_SHA256 = "a8072e484f9236b2b25fbc667cc908e2d4759934d541d0fa5c73a344a6d67611"
CANDIDATE_COMMIT = "e729135b954f4200e40862a6f81c9a9c116ea98b"
CANDIDATE_TREE = "f1e492925f5d6e1705e2ac97435f0f23a28bb598"
CANDIDATE_BLOB = "bc81451717c9fd876e019c96740160a50b139cb4"
CANDIDATE_TARGET_SHA256 = "a36a03e41862cd342c53271759f03cde7bf0d568c9faf6d76eee742630154544"
ENTRY_REF = "refs/heads/ci/knowledge-highlight-note-release-check-fix-temp"
CONFLICT_MESSAGE = "Highlight changed elsewhere. Reload and try again."
SUCCESS_MESSAGE = "Highlight note saved."
EXPECTED_TESTS = 22
EXPECTED_TEST_IDS = [
    "apps.reader.tests_knowledge.KnowledgeHighlightTests.test_create_is_idempotent_and_saves_the_story",
    "apps.reader.tests_knowledge.KnowledgeHighlightTests.test_note_update_and_export_are_owner_scoped",
    "apps.reader.tests_knowledge.KnowledgeHighlightTests.test_delete_keeps_the_saved_story",
    "apps.reader.tests_knowledge.KnowledgeHighlightTests.test_legacy_mark_accepts_object_highlights",
    "apps.reader.tests_knowledge.KnowledgeHighlightTests.test_article_note_and_legacy_string_highlights_survive",
    "apps.reader.tests_knowledge.KnowledgeHighlightTests.test_export_is_owner_scoped",
    "apps.reader.tests_knowledge.KnowledgeWorkspaceTests.test_page_and_library_are_owner_scoped",
    "apps.reader.tests_knowledge.KnowledgeWorkspaceTests.test_search_and_tag_filter",
    "apps.reader.tests_knowledge.KnowledgeWorkspaceTests.test_article_note_update_keeps_highlights_and_tags",
    "apps.reader.tests_knowledge.KnowledgeWorkspaceTests.test_article_note_conflict_and_owner_scope",
    "apps.reader.tests_knowledge.OrphanedStarredCleanupTests.test_deleting_a_user_removes_only_their_starred_rows",
    "apps.reader.tests_tags.Test_StoryTag.test_normalize",
    "apps.reader.tests_tags.Test_StoryTag.test_add_is_idempotent",
    "apps.reader.tests_tags.Test_StoryTag.test_remove",
    "apps.reader.tests_tags.Test_StoryTag.test_for_story_is_sorted",
    "apps.reader.tests_tags.Test_StoryTag.test_counts",
    "apps.reader.tests_tags.Test_StoryTag.test_tags_are_per_reader",
    "apps.reader.tests_tags.Test_TagViews.test_add_and_load",
    "apps.reader.tests_tags.Test_TagViews.test_add_rejects_an_unknown_story",
    "apps.reader.tests_tags.Test_TagViews.test_add_needs_a_tag",
    "apps.reader.tests_tags.Test_TagViews.test_remove",
    "apps.reader.tests_tags.Test_TagViews.test_anonymous_is_rejected",
]
EXPECTED_TEST_SET = set(EXPECTED_TEST_IDS)
EXPECTED_TEST_ORDER = sorted(EXPECTED_TEST_SET)
FIXTURE_STRING_KEYS = [
    "username", "feed_title", "story_guid", "story_hash", "story_title", "highlight_id",
    "initial_note", "initial_updated_at", "article_note", "tag", "quote", "content_hash",
    "note_a", "note_b", "note_c", "note_d",
]
FIXTURE_INT_KEYS = ["start", "end", "highlight_count"]
FIXTURE_PARITY_KEYS = FIXTURE_STRING_KEYS + FIXTURE_INT_KEYS
RESULT_FIXTURE_MAP = {
    "username": "username",
    "story_hash": "story_hash",
    "highlight_id": "highlight_id",
    "initial_note": "initial_note",
    "initial_updated_at": "initial_updated_at",
    "article_note": "article_note",
    "tag": "tag",
    "note_a": "note_a",
    "note_b": "note_b",
    "note_c": "note_c",
    "note_d": "note_d",
}
REQUIRED_COMMON_CHECKS = [
    "initial highlight server note",
    "first request expected initial server version",
    "first response code",
    "first response server version changed",
    "after first server version matches response",
    "second save: first feedback node is present before click",
    "second save: feedback is a fresh node from the second response",
    "reload shows persisted scenario-1 note",
    "reloaded page memory has current server version",
    "other page response code",
    "server after other page note C",
    "old page conflict response code",
    "old page conflict flag",
    "old page exact conflict message",
    "stale old-page save does not overwrite C",
    "private export HTTP",
    "private export contains current highlight note C",
    "private export contains article note",
    "private export excludes rejected old-page note D",
    "reload after rejected save shows C",
    "no uncaught page errors",
]
REQUIRED_BASELINE_CHECKS = [
    "baseline second request still carries stale initial version",
    "baseline second response conflict flag",
    "baseline second response exact conflict message",
    "baseline after conflict server note remains first-save A",
    "baseline after conflict server version remains first-save version",
]
REQUIRED_CANDIDATE_CHECKS = [
    "candidate second request uses first returned version",
    "candidate second response HTTP",
    "candidate second response code",
    "candidate second response note B",
    "candidate second response has a new server version",
    "candidate after second server note B",
    "compatibility prerequisite: verified C success receipt and server readback agree",
    "compat prerequisite: verified C receipt, server readback and loaded page agree",
    "compat prerequisite: C version differs from initial and scenario-1",
    "compat duplicate: synced first valid server version",
    "compat duplicate: synced first valid server note",
    "compat missing version: prior valid version kept",
    "compat missing target: prior valid version kept",
    "compat valid single: synced new server version",
    "compat missing current ID: prior valid version kept",
    "compat synthetic receipts did not alter server state",
]
COMPAT_NAMES = [
    "duplicate_id_first_match",
    "target_without_version_preserves_prior",
    "target_absent_preserves_prior",
    "valid_single_target_syncs",
    "current_missing_id_preserves_prior",
]
COMPAT_CASES = {
    "duplicate_id_first_match": {
        "internal_name": "duplicate_first_valid_second_incomplete",
        "old_delete_id": False, "old_id_defined": True,
        "old_note": "KH_SYNTHETIC_OLD_1", "old_updated_at": "2030-01-01T00:00:00",
        "local_note": "KH_SYNTHETIC_LOCAL_1",
        "request_id_present": True,
        "memory_id_defined": True, "memory_id": "fixture",
        "memory_note": "KH_SYNTHETIC_FIRST", "memory_updated_at": "2031-01-01T00:00:00",
    },
    "target_without_version_preserves_prior": {
        "internal_name": "target_without_usable_version",
        "old_delete_id": False, "old_id_defined": True,
        "old_note": "KH_SYNTHETIC_OLD_2", "old_updated_at": "2031-01-01T00:00:00",
        "local_note": "KH_SYNTHETIC_LOCAL_2",
        "request_id_present": True,
        "memory_id_defined": True, "memory_id": "fixture",
        "memory_note": "KH_SYNTHETIC_NO_VERSION", "memory_updated_at": "2031-01-01T00:00:00",
    },
    "target_absent_preserves_prior": {
        "internal_name": "target_absent",
        "old_delete_id": False, "old_id_defined": True,
        "old_note": "KH_SYNTHETIC_OLD_3", "old_updated_at": "2031-01-01T00:00:00",
        "local_note": "KH_SYNTHETIC_LOCAL_3",
        "request_id_present": True,
        "memory_id_defined": True, "memory_id": "fixture",
        "memory_note": "KH_SYNTHETIC_LOCAL_3", "memory_updated_at": "2031-01-01T00:00:00",
    },
    "valid_single_target_syncs": {
        "internal_name": "valid_single_target",
        "old_delete_id": False, "old_id_defined": True,
        "old_note": "KH_SYNTHETIC_OLD_4", "old_updated_at": "2031-01-01T00:00:00",
        "local_note": "KH_SYNTHETIC_LOCAL_4",
        "request_id_present": True,
        "memory_id_defined": True, "memory_id": "fixture",
        "memory_note": "KH_SYNTHETIC_GOOD", "memory_updated_at": "2034-01-01T00:00:00",
    },
    "current_missing_id_preserves_prior": {
        "internal_name": "current_row_without_id",
        "old_delete_id": True, "old_id_defined": False,
        "old_note": "KH_SYNTHETIC_OLD_5", "old_updated_at": "2001-01-01T00:00:00",
        "local_note": "KH_SYNTHETIC_LOCAL_5",
        "request_id_present": False,
        "memory_id_defined": False, "memory_id": None,
        "memory_note": "KH_SYNTHETIC_LOCAL_5", "memory_updated_at": "2001-01-01T00:00:00",
    },
}
REQUIRED_EVIDENCE_FILES = [
    "00-entry/entry-identity.json",
    "00-entry/baseline-before.json", "00-entry/baseline-after.json",
    "00-entry/candidate-before.json", "00-entry/candidate-after.json",
    "01-baseline-env/static.json", "01-baseline-env/static.log",
    "01-baseline-env/existing-tests.json", "01-baseline-env/existing-tests.log",
    "02-candidate-env/static.json", "02-candidate-env/static.log",
    "02-candidate-env/existing-tests.json", "02-candidate-env/existing-tests.log",
    "03-baseline-browser/fixture.json", "03-baseline-browser/result.json",
    "03-baseline-browser/browser.json", "03-baseline-browser/browser.log",
    "03-baseline-browser/web.log",
    "04-candidate-browser/fixture.json", "04-candidate-browser/result.json",
    "04-candidate-browser/browser.json", "04-candidate-browser/browser.log",
    "04-candidate-browser/web.log",
]
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
TEST_START_RE = re.compile(
    r"^\s*(?:Applying\s+[A-Za-z0-9_]+\.[0-9]+_[A-Za-z0-9_]+\.\.\.\s*)?"
    r"(test_[A-Za-z0-9_]+) \(([^)]+)\) \.\.\.(.*)$"
)
STATUS_TOKENS = ("ok", "FAIL", "ERROR", "expected failure", "unexpected success")


def utc_now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z")


def load_json(path):
    return json.loads(pathlib.Path(path).read_text())


def sha256(path):
    return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()


def dig(obj, path, default=None):
    current = obj
    for key in path.split("."):
        if isinstance(current, dict) and key in current:
            current = current[key]
        else:
            return default
    return current


def strict_int(value, expected=None):
    return isinstance(value, int) and not isinstance(value, bool) and (expected is None or value == expected)


def git_value(workspace, *args):
    result = subprocess.run(
        ["git", "--no-replace-objects", "-C", str(workspace), *args],
        text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    return result.stdout.strip() if result.returncode == 0 else None


def real_request_body(step):
    """Return (body, error) for a real captureSave request shape only."""
    req = dig(step, "request")
    if not isinstance(req, dict):
        return None, "request missing"
    body = req.get("body")
    if not isinstance(body, dict):
        return None, "request.body missing"
    if set(req.keys()) != {"method", "path", "body"}:
        return None, "request shape is not real captureSave shape"
    if req.get("method") != "POST" or req.get("path") != "/reader/knowledge/highlights":
        return None, "request method/path mismatch"
    return body, None


def synthetic_request_body(row):
    """Return (direct_body, error) for a syntheticSave row; no wrapper fallback."""
    req = row.get("request") if isinstance(row, dict) else None
    if not isinstance(req, dict):
        return None, "synthetic request missing"
    if "body" in req:
        return None, "synthetic request must be direct body without wrapper"
    return req, None


def real_update_body_errors(body, fixture, expected_note, expected_version):
    errors = []
    if not isinstance(body, dict):
        return ["request.body missing"]
    if set(body.keys()) != {"action", "story_hash", "id", "note", "expected_updated_at"}:
        errors.append("request body keys mismatch")
    if body.get("action") != "update":
        errors.append("request action mismatch")
    if body.get("story_hash") != fixture.get("story_hash"):
        errors.append("request story hash mismatch")
    if body.get("id") != fixture.get("highlight_id"):
        errors.append("request target id mismatch")
    if body.get("note") != expected_note:
        errors.append("request note mismatch")
    if body.get("expected_updated_at") != expected_version:
        errors.append("request expected version mismatch")
    return errors


def status_from_text(text):
    stripped = text.strip()
    if stripped in STATUS_TOKENS:
        return stripped
    if stripped.startswith("skipped "):
        return "skipped"
    return None


def parse_django_test_log(text):
    """Parse Django/unittest verbose-2 output.

    Only a line start with optional Django migration prefix
    'Applying <app>.<migration>...' followed by test_method (full.test.id) ...
    is accepted as a test start. Application logging may interleave before a
    later standalone status token. Return (parsed, ran, final_ok, errors).
    """
    parsed = []
    current = None
    ran = None
    errors = []
    after_summary = False

    def close_current():
        nonlocal current
        if current is not None:
            parsed.append((current["id"], current["status"]))
            current = None

    for raw in text.splitlines():
        line = ANSI_RE.sub("", raw)
        start = TEST_START_RE.match(line)
        if start:
            if after_summary:
                errors.append("test start after Ran summary: %s" % start.group(2))
            close_current()
            method, test_id, tail = start.group(1), start.group(2).strip(), start.group(3)
            if test_id.rsplit(".", 1)[-1] != method:
                errors.append("test method/id mismatch: %s / %s" % (method, test_id))
            current = {"id": test_id, "status": status_from_text(tail)}
            continue
        if current is not None and current["status"] is None:
            token = status_from_text(line)
            if token:
                current["status"] = token
                continue
        count_match = re.match(r"^Ran (\d+) tests? in ", line.strip())
        if count_match:
            if ran is not None:
                errors.append("duplicate Ran summary")
            close_current()
            ran = int(count_match.group(1))
            after_summary = True
    close_current()
    final_ok = bool(re.search(r"(?m)^OK\s*$", ANSI_RE.sub("", text)))
    return parsed, ran, final_ok, errors


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--evidence", required=True)
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--baseline-commit", default=BASELINE_COMMIT)
    parser.add_argument("--candidate-commit", default=CANDIDATE_COMMIT)
    args = parser.parse_args()
    evidence = pathlib.Path(args.evidence)
    reasons = []
    summary = {
        "schema": "kh-highlight-note-r2-evidence-fix-hosted-summary-v1",
        "dynamic_status": "EXECUTED_IN_HOSTED_RUN_ONLY",
        "finalized_at": utc_now(),
        "baseline_commit": args.baseline_commit,
        "candidate_commit": args.candidate_commit,
        "expected_baseline_blob": BASELINE_BLOB,
        "expected_candidate_blob": CANDIDATE_BLOB,
        "overall_accepted": False,
        "reasons": reasons,
    }

    def require(condition, message):
        if not condition:
            reasons.append(message)
        return bool(condition)

    # Complete input artifact set (all expected files must exist and be non-empty).
    for rel in REQUIRED_EVIDENCE_FILES:
        path = evidence / rel
        require(path.is_file() and path.stat().st_size > 0, "missing or empty evidence file: %s" % rel)

    # Entry and tested-tree identities.
    identity_path = evidence / "00-entry/entry-identity.json"
    if require(identity_path.is_file(), "missing 00-entry/entry-identity.json"):
        identity = load_json(identity_path)
        require(identity.get("ok") is True, "entry identity ok is not true")
        require(identity.get("entry_commit") == git_value(args.workspace, "rev-parse", "HEAD"),
                "entry identity commit does not match workspace HEAD")
        require(identity.get("entry_tree") == git_value(args.workspace, "rev-parse", "HEAD^{tree}"),
                "entry identity tree does not match workspace HEAD tree")
        require(identity.get("entry_parents") == [args.candidate_commit], "entry identity parents mismatch")
        require(identity.get("event_before") == "0" * 40, "entry identity event_before is not first push")
        require(identity.get("event_ref") == ENTRY_REF, "entry identity event_ref mismatch")
        require(identity.get("run_attempt") == "1", "entry identity run_attempt is not 1")
        require(identity.get("tested_object_is_entry") is False, "entry identity tested_object_is_entry is not false")
        require(dig(identity, "baseline.commit") == args.baseline_commit
                and dig(identity, "baseline.tree") == BASELINE_TREE
                and dig(identity, "baseline.parent") == BASELINE_PARENTS[0]
                and dig(identity, "baseline.parents") == BASELINE_PARENTS
                and dig(identity, "baseline.target_blob") == BASELINE_BLOB
                and dig(identity, "baseline.target_sha256") == BASELINE_TARGET_SHA256,
                "entry baseline identity block mismatch")
        require(dig(identity, "candidate.commit") == args.candidate_commit
                and dig(identity, "candidate.tree") == CANDIDATE_TREE
                and dig(identity, "candidate.parent") == args.baseline_commit
                and dig(identity, "candidate.target_blob") == CANDIDATE_BLOB
                and dig(identity, "candidate.target_sha256") == CANDIDATE_TARGET_SHA256,
                "entry candidate identity block mismatch")
        summary["entry_identity"] = identity
    for label, commit, tree, parents, blob, target_sha in (
        ("baseline", args.baseline_commit, BASELINE_TREE, BASELINE_PARENTS, BASELINE_BLOB, BASELINE_TARGET_SHA256),
        ("candidate", args.candidate_commit, CANDIDATE_TREE, [args.baseline_commit], CANDIDATE_BLOB, CANDIDATE_TARGET_SHA256),
    ):
        snaps = {}
        for phase in ("before", "after"):
            path = evidence / ("00-entry/%s-%s.json" % (label, phase))
            if require(path.is_file(), "missing %s-%s identity" % (label, phase)):
                snap = load_json(path)
                snaps[phase] = snap
                require(snap.get("ok") is True, "%s-%s identity ok is not true" % (label, phase))
                require(snap.get("label") == label, "%s-%s label mismatch" % (label, phase))
                require(snap.get("commit") == commit, "%s-%s commit mismatch" % (label, phase))
                require(snap.get("tree") == tree, "%s-%s tree mismatch" % (label, phase))
                require(snap.get("parents") == parents, "%s-%s parents mismatch" % (label, phase))
                require(snap.get("target_blob") == blob and snap.get("commit_target_blob") == blob,
                        "%s-%s target blob mismatch" % (label, phase))
                require(snap.get("target_sha256") == target_sha, "%s-%s target sha256 mismatch" % (label, phase))
                require(snap.get("clean") is True, "%s-%s worktree not clean" % (label, phase))
                require(snap.get("status_porcelain") == "", "%s-%s status not empty" % (label, phase))
        summary["%s_tree_identity" % label] = snaps

    # Existing related Django tests on both variants: exact IDs, order, statuses.
    for label, group in (("baseline", "01-baseline-env"), ("candidate", "02-candidate-env")):
        static_meta = evidence / group / "static.json"
        static_log = evidence / group / "static.log"
        if require(static_meta.is_file(), "missing %s static metadata" % label):
            meta = load_json(static_meta)
            require(strict_int(meta.get("exit_code"), 0), "%s static preparation exit code is not 0" % label)
            require(static_log.is_file() and static_log.stat().st_size > 0, "%s static log missing or empty" % label)
            summary["%s_static" % label] = meta
        test_meta = evidence / group / "existing-tests.json"
        test_log = evidence / group / "existing-tests.log"
        if require(test_meta.is_file() and test_log.is_file(), "missing %s existing tests evidence" % label):
            meta = load_json(test_meta)
            log = test_log.read_text(errors="replace")
            require(strict_int(meta.get("exit_code"), 0), "%s existing tests exit code is not 0" % label)
            parsed, ran, final_ok, parse_errors = parse_django_test_log(log)
            found_ids = [test_id for test_id, _status in parsed]
            statuses = {test_id: status for test_id, status in parsed}
            require(not parse_errors, "%s test log parse errors: %s" % (label, parse_errors))
            require(strict_int(ran, EXPECTED_TESTS), "%s Ran count is not %s: %r" % (label, EXPECTED_TESTS, ran))
            require(final_ok, "%s existing tests did not end with bare OK" % label)
            require(len(found_ids) == EXPECTED_TESTS, "%s parsed test count is not 22: %s" % (label, len(found_ids)))
            require(len(found_ids) == len(set(found_ids)), "%s duplicate test ids in log" % label)
            require(set(found_ids) == EXPECTED_TEST_SET,
                    "%s test id set mismatch: missing=%s extra=%s" % (
                        label, sorted(EXPECTED_TEST_SET - set(found_ids)), sorted(set(found_ids) - EXPECTED_TEST_SET)))
            require(found_ids == EXPECTED_TEST_ORDER,
                    "%s test order mismatch: %s" % (label, found_ids))
            require(all(statuses.get(test_id) == "ok" for test_id in EXPECTED_TEST_IDS),
                    "%s not every expected test has status ok: %s" % (
                        label, {test_id: statuses.get(test_id) for test_id in EXPECTED_TEST_IDS if statuses.get(test_id) != "ok"}))
            require("FAILED (" not in log, "%s log contains FAILED summary" % label)
            summary["%s_existing_tests" % label] = {
                "exit_code": meta.get("exit_code"),
                "ran": ran,
                "final_ok": final_ok,
                "parsed_count": len(found_ids),
                "ids_and_statuses": parsed,
                "log": str(test_log.relative_to(evidence)),
            }

    # Fixture manifest presence/type/parity and result.fixture cross-check.
    fixtures = {}
    for label, group in (("baseline", "03-baseline-browser"), ("candidate", "04-candidate-browser")):
        path = evidence / group / "fixture.json"
        if require(path.is_file(), "missing %s fixture manifest" % label):
            fixture = load_json(path)
            fixtures[label] = fixture
            require(fixture.get("variant") == label, "%s fixture variant mismatch" % label)
            require(fixture.get("db_name") == "newsblur_%s" % label, "%s fixture db_name mismatch" % label)
            for key in FIXTURE_STRING_KEYS:
                value = fixture.get(key)
                require(key in fixture and isinstance(value, str) and len(value.strip()) > 0,
                        "%s fixture missing/empty string key %s" % (label, key))
            for key in FIXTURE_INT_KEYS:
                value = fixture.get(key)
                require(key in fixture and strict_int(value) and value >= 0,
                        "%s fixture missing/invalid integer key %s" % (label, key))
            require(strict_int(fixture.get("start")) and strict_int(fixture.get("end"))
                    and fixture.get("end", 0) > fixture.get("start", 0),
                    "%s fixture start/end range invalid" % label)
            require(strict_int(fixture.get("highlight_count"), 1), "%s fixture highlight_count is not 1" % label)
            notes = [fixture.get(key) for key in ("initial_note", "note_a", "note_b", "note_c", "note_d")]
            require(len(set(notes)) == len(notes), "%s fixture notes are not distinct" % label)
    if len(fixtures) == 2:
        mismatches = [key for key in FIXTURE_PARITY_KEYS if fixtures["baseline"].get(key) != fixtures["candidate"].get(key)]
        require(not mismatches, "fixture parity mismatch: %s" % mismatches)
        summary["fixture_parity"] = {
            "matched": not mismatches,
            "mismatches": mismatches,
            "keys": FIXTURE_PARITY_KEYS,
        }

    # Browser results.
    for label, group in (("baseline", "03-baseline-browser"), ("candidate", "04-candidate-browser")):
        result_path = evidence / group / "result.json"
        browser_meta_path = evidence / group / "browser.json"
        browser_log_path = evidence / group / "browser.log"
        if not require(result_path.is_file(), "missing %s browser result" % label):
            continue
        if require(browser_meta_path.is_file(), "missing %s browser metadata" % label):
            browser_meta = load_json(browser_meta_path)
            require(strict_int(browser_meta.get("exit_code"), 0), "%s browser command exit code is not 0" % label)
        if require(browser_log_path.is_file(), "missing %s browser log" % label):
            browser_log = browser_log_path.read_text(errors="replace")
            expected_outcome = "baseline_conflict" if label == "baseline" else "candidate_success"
            require(("KH_BROWSER_PASSED variant=%s " % label) in browser_log,
                    "%s browser log lacks passing variant marker" % label)
            require(("second_save_outcome=%s" % expected_outcome) in browser_log,
                    "%s browser log lacks expected second-save outcome" % label)
        result = load_json(result_path)
        summary["%s_browser" % label] = result
        fixture = fixtures.get(label) or {}
        require(result.get("schema") == "kh-highlight-note-browser-v1", "%s browser schema mismatch" % label)
        require(result.get("variant") == label, "%s browser variant mismatch" % label)
        require(result.get("status") == "passed", "%s browser result is not passed" % label)
        require(result.get("failure") is None, "%s browser failure is present" % label)
        require(result.get("page_errors") == [], "%s browser page errors present" % label)

        checks = result.get("checks")
        require(isinstance(checks, list) and len(checks) > 0, "%s browser checks missing or empty" % label)
        check_names = []
        if isinstance(checks, list):
            for index, check in enumerate(checks):
                require(isinstance(check, dict) and isinstance(check.get("name"), str)
                        and len(check.get("name").strip()) > 0 and check.get("ok") is True,
                        "%s browser check[%s] invalid or not ok" % (label, index))
                if isinstance(check, dict) and isinstance(check.get("name"), str):
                    check_names.append(check.get("name"))
        required_checks = list(REQUIRED_COMMON_CHECKS)
        required_checks += REQUIRED_BASELINE_CHECKS if label == "baseline" else REQUIRED_CANDIDATE_CHECKS
        missing_checks = [name for name in required_checks if name not in check_names]
        require(not missing_checks, "%s browser missing required named checks: %s" % (label, missing_checks))
        duplicate_required = [name for name in required_checks if check_names.count(name) != 1]
        require(not duplicate_required,
                "%s browser required named checks not present exactly once: %s" % (label, duplicate_required))

        if label in fixtures and isinstance(result.get("fixture"), dict):
            result_fixture = result["fixture"]
            for result_key, manifest_key in RESULT_FIXTURE_MAP.items():
                require(result_key in result_fixture
                        and result_fixture.get(result_key) == fixtures[label].get(manifest_key),
                        "%s result.fixture.%s does not match manifest %s" % (label, result_key, manifest_key))
        else:
            require(False, "%s result.fixture or fixture manifest missing" % label)

        # Real scenario requests use captureSave's {method, path, body} shape only.
        def get_real_body(step, step_label, expected_note, expected_version):
            body, error = real_request_body(step)
            require(error is None, "%s %s" % (step_label, error))
            if error is None:
                for body_error in real_update_body_errors(body, fixture, expected_note, expected_version):
                    require(False, "%s %s" % (step_label, body_error))
            return body

        first = dig(result, "scenario1.first_save", {})
        first_body = get_real_body(first, label + " first_save", fixture.get("note_a"), fixture.get("initial_updated_at"))
        require(strict_int(dig(first, "response.status"), 200) and strict_int(dig(first, "response.body.code"), 1),
                "%s first save response is not HTTP 200 + business code 1" % label)
        first_hl = None
        for item in dig(first, "response.body.highlights", []) or []:
            if item.get("id") == fixture.get("highlight_id"):
                first_hl = item
                break
        require(first_hl is not None and first_hl.get("note") == fixture.get("note_a"),
                "%s first save response target/note mismatch" % label)
        first_version = first_hl.get("updated_at") if first_hl else None
        require(isinstance(first_version, str) and first_version not in ("", fixture.get("initial_updated_at")),
                "%s first save did not produce a new server version" % label)
        require(dig(first, "feedback.text") == SUCCESS_MESSAGE and dig(first, "feedback.is_error") is False,
                "%s first save success feedback mismatch" % label)
        require(dig(first, "readback.note") == fixture.get("note_a")
                and dig(first, "readback.updated_at") == first_version,
                "%s first save server readback mismatch" % label)

        second = dig(result, "scenario1.second_save", {})
        second_body = None
        second_version = None
        require(dig(second, "feedback.fresh_node") is True
                and dig(second, "feedback.previous_node_removed") is True,
                "%s second save feedback is not proven fresh" % label)
        if label == "baseline":
            second_body = get_real_body(second, "baseline second_save", fixture.get("note_b"), fixture.get("initial_updated_at"))
            require(second.get("outcome") == "baseline_conflict", "baseline second save outcome is not baseline_conflict")
            require(strict_int(dig(second, "response.status"), 200)
                    and strict_int(dig(second, "response.body.code"), -1)
                    and dig(second, "response.body.conflict") is True,
                    "baseline second response is not HTTP 200 + business conflict")
            require(dig(second, "response.body.message") == CONFLICT_MESSAGE,
                    "baseline second response message mismatch")
            require(dig(second, "feedback.text") == CONFLICT_MESSAGE and dig(second, "feedback.is_error") is True,
                    "baseline second save UI feedback mismatch")
            require(dig(second, "readback.note") == fixture.get("note_a")
                    and dig(second, "readback.updated_at") == first_version,
                    "baseline second save changed server note/version")
            require(dig(result, "scenario1.after_reload.note") == fixture.get("note_a"),
                    "baseline reload did not show first-save A")
            require(dig(result, "compatibility.status") == "not_applicable_baseline",
                    "baseline compatibility block status mismatch")
        else:
            second_body = get_real_body(second, "candidate second_save", fixture.get("note_b"), first_version)
            require(second.get("outcome") == "candidate_success", "candidate second save outcome is not candidate_success")
            require(strict_int(dig(second, "response.status"), 200)
                    and strict_int(dig(second, "response.body.code"), 1)
                    and dig(second, "response.body.conflict") is not True,
                    "candidate second response is not HTTP 200 + business success")
            second_hl = None
            for item in dig(second, "response.body.highlights", []) or []:
                if item.get("id") == fixture.get("highlight_id"):
                    second_hl = item
                    break
            second_version = second_hl.get("updated_at") if second_hl else None
            require(second_hl is not None and second_hl.get("note") == fixture.get("note_b"),
                    "candidate second response target/note mismatch")
            require(isinstance(second_version, str) and second_version not in ("", first_version),
                    "candidate second server version did not change")
            require(dig(second, "feedback.text") == SUCCESS_MESSAGE and dig(second, "feedback.is_error") is False,
                    "candidate second save UI feedback mismatch")
            require(dig(second, "readback.note") == fixture.get("note_b")
                    and dig(second, "readback.updated_at") == second_version,
                    "candidate second save server readback mismatch")
            require(dig(result, "scenario1.after_reload.note") == fixture.get("note_b")
                    and dig(result, "scenario1.after_reload.page_memory_updated_at") == second_version,
                    "candidate reload did not show B with second server version")

        scenario_one_version = first_version if label == "baseline" else second_version
        other = dig(result, "scenario2.other_page_save", {})
        other_body = get_real_body(other, label + " other_page_save", fixture.get("note_c"), scenario_one_version)
        require(strict_int(dig(other, "response.status"), 200) and strict_int(dig(other, "response.body.code"), 1),
                "%s other page response is not HTTP 200 + business success" % label)
        other_hl = None
        for item in dig(other, "response.body.highlights", []) or []:
            if item.get("id") == fixture.get("highlight_id"):
                other_hl = item
                break
        other_version = other_hl.get("updated_at") if other_hl else None
        require(other_hl is not None and other_hl.get("note") == fixture.get("note_c"),
                "%s other page response target/note mismatch" % label)
        require(isinstance(other_version, str) and other_version not in ("", scenario_one_version),
                "%s other page server version did not change" % label)
        require(dig(other, "feedback.text") == SUCCESS_MESSAGE and dig(other, "feedback.is_error") is False,
                "%s other page success feedback mismatch" % label)
        stale = dig(result, "scenario2.stale_page_save", {})
        stale_body = get_real_body(stale, label + " stale_page_save", fixture.get("note_d"), scenario_one_version)
        require(isinstance(stale_body, dict) and stale_body.get("expected_updated_at") != other_version,
                "%s old page request did not keep its stale loaded version" % label)
        require(strict_int(dig(stale, "response.status"), 200)
                and strict_int(dig(stale, "response.body.code"), -1)
                and dig(stale, "response.body.conflict") is True
                and dig(stale, "response.body.message") == CONFLICT_MESSAGE,
                "%s old page did not return the exact conflict" % label)
        require(dig(stale, "feedback.text") == CONFLICT_MESSAGE and dig(stale, "feedback.is_error") is True,
                "%s old page conflict UI feedback mismatch" % label)
        require(dig(stale, "readback.note") == fixture.get("note_c")
                and dig(stale, "readback.updated_at") == other_version,
                "%s rejected old-page save overwrote C/server version" % label)
        require(strict_int(dig(result, "scenario2.export.status"), 200)
                and dig(result, "scenario2.export.contains_note_c") is True
                and dig(result, "scenario2.export.contains_article_note") is True
                and dig(result, "scenario2.export.contains_note_d") is False,
                "%s private export verification mismatch" % label)
        require(dig(result, "scenario2.final_reload.note") == fixture.get("note_c"),
                "%s final reload did not show C" % label)

        if label == "candidate":
            compat = result.get("compatibility") or {}
            require(compat.get("status") == "passed", "candidate compatibility block is not passed")
            rows = compat.get("checks") if isinstance(compat.get("checks"), list) else []
            by_name = {}
            for row in rows:
                if not isinstance(row, dict) or not isinstance(row.get("name"), str):
                    require(False, "candidate compatibility row is malformed")
                    continue
                require(row.get("name") not in by_name, "candidate duplicate compatibility check %s" % row.get("name"))
                by_name[row.get("name")] = row.get("result", {})
                require(isinstance(row.get("result"), dict)
                        and dig(row, "result.feedback.fresh_node") is True
                        and dig(row, "result.feedback.previous_node_removed") is True
                        and dig(row, "result.feedback.text") == SUCCESS_MESSAGE
                        and dig(row, "result.feedback.is_error") is False,
                        "candidate compatibility check %s lacks fresh success feedback" % row.get("name"))
            require(list(by_name.keys()) == COMPAT_NAMES,
                    "candidate compatibility check names/order mismatch: %s" % list(by_name.keys()))
            for name in COMPAT_NAMES:
                require(name in by_name, "candidate missing compatibility check %s" % name)

            prereq = compat.get("prerequisite") or {}
            receipt = prereq.get("verified_c_receipt") or {}
            server_current = prereq.get("server_current") or {}
            page_loaded = prereq.get("page_loaded") or {}
            after_synthetic = compat.get("server_after_synthetic") or {}
            require(strict_int(receipt.get("status"), 200) and strict_int(receipt.get("code"), 1)
                    and receipt.get("target_id") == fixture.get("highlight_id")
                    and receipt.get("note") == fixture.get("note_c")
                    and receipt.get("updated_at") == other_version
                    and receipt.get("previous_version") == second_version
                    and receipt.get("request_expected_updated_at") == second_version,
                    "candidate compatibility prerequisite C receipt mismatch")
            require(server_current.get("id") == fixture.get("highlight_id")
                    and server_current.get("note") == fixture.get("note_c")
                    and server_current.get("updated_at") == other_version,
                    "candidate compatibility prerequisite server current state mismatch")
            require(page_loaded.get("path") == "/saved/knowledge"
                    and strict_int(page_loaded.get("item_count"), 1)
                    and strict_int(page_loaded.get("highlight_block_count"), 1)
                    and page_loaded.get("id") == fixture.get("highlight_id")
                    and page_loaded.get("note") == fixture.get("note_c")
                    and page_loaded.get("updated_at") == other_version
                    and page_loaded.get("textarea_note") == fixture.get("note_c")
                    and page_loaded.get("item_note") == fixture.get("article_note")
                    and page_loaded.get("tags") == [fixture.get("tag")]
                    and strict_int(page_loaded.get("highlight_count"), 1),
                    "candidate compatibility prerequisite loaded page state mismatch")
            require(after_synthetic.get("id") == fixture.get("highlight_id")
                    and after_synthetic.get("note") == fixture.get("note_c")
                    and after_synthetic.get("updated_at") == other_version,
                    "candidate compatibility synthetic responses altered server state")

            if all(name in by_name for name in COMPAT_NAMES):
                for name in COMPAT_NAMES:
                    spec = COMPAT_CASES[name]
                    row = by_name[name]
                    prefix = "candidate compatibility %s: " % name
                    require(isinstance(row, dict) and row.get("name") == spec["internal_name"],
                            prefix + "internal case name mismatch")
                    old_state = row.get("old_state") if isinstance(row, dict) else None
                    expected_old_id = fixture.get("highlight_id") if spec["old_id_defined"] else None
                    require(isinstance(old_state, dict)
                            and old_state.get("delete_id") is spec["old_delete_id"]
                            and old_state.get("id_defined") is spec["old_id_defined"]
                            and old_state.get("id") == expected_old_id
                            and old_state.get("note") == spec["old_note"]
                            and old_state.get("updated_at") == spec["old_updated_at"]
                            and old_state.get("updated_at_defined") is True
                            and old_state.get("same_object_as_block") is True,
                            prefix + "old_state mismatch")
                    req, req_error = synthetic_request_body(row)
                    expected_keys = {"action", "story_hash", "note", "expected_updated_at"}
                    if spec["request_id_present"]:
                        expected_keys.add("id")
                    require(req_error is None, prefix + req_error if req_error else prefix + "synthetic request error")
                    require(isinstance(req, dict) and set(req.keys()) == expected_keys,
                            prefix + "synthetic request keys mismatch")
                    if isinstance(req, dict):
                        require(req.get("action") == "update", prefix + "request action mismatch")
                        require(req.get("story_hash") == fixture.get("story_hash"), prefix + "request story hash mismatch")
                        require(req.get("note") == spec["local_note"], prefix + "request note mismatch")
                        require(req.get("expected_updated_at") == spec["old_updated_at"],
                                prefix + "request did not carry case prior valid version")
                        if spec["request_id_present"]:
                            require(req.get("id") == fixture.get("highlight_id"), prefix + "request target id mismatch")
                        else:
                            require("id" not in req, prefix + "request unexpectedly included id")
                    payload = row.get("fulfilled_response") if isinstance(row, dict) else None
                    require(isinstance(payload, dict) and strict_int(payload.get("code"), 1),
                            prefix + "synthetic response shape mismatch")
                    hl_rows = payload.get("highlights") if isinstance(payload, dict) else None
                    require(isinstance(hl_rows, list), prefix + "synthetic highlights missing")
                    if isinstance(hl_rows, list):
                        if name == "duplicate_id_first_match":
                            require(len(hl_rows) == 2
                                    and hl_rows[0].get("id") == fixture.get("highlight_id")
                                    and hl_rows[0].get("note") == "KH_SYNTHETIC_FIRST"
                                    and hl_rows[0].get("updated_at") == "2031-01-01T00:00:00"
                                    and hl_rows[1].get("id") == fixture.get("highlight_id")
                                    and "note" not in hl_rows[1] and "updated_at" not in hl_rows[1],
                                    prefix + "duplicate payload target/shape mismatch")
                        elif name == "target_without_version_preserves_prior":
                            require(len(hl_rows) == 1
                                    and hl_rows[0].get("id") == fixture.get("highlight_id")
                                    and hl_rows[0].get("note") == "KH_SYNTHETIC_NO_VERSION"
                                    and "updated_at" not in hl_rows[0],
                                    prefix + "missing-version payload mismatch")
                        elif name == "target_absent_preserves_prior":
                            require(len(hl_rows) == 1
                                    and hl_rows[0].get("id") == "other-highlight-id"
                                    and hl_rows[0].get("note") == "KH_SYNTHETIC_OTHER"
                                    and hl_rows[0].get("updated_at") == "2032-01-01T00:00:00",
                                    prefix + "missing-target payload mismatch")
                        elif name == "valid_single_target_syncs":
                            require(len(hl_rows) == 1
                                    and hl_rows[0].get("id") == fixture.get("highlight_id")
                                    and hl_rows[0].get("note") == "KH_SYNTHETIC_GOOD"
                                    and hl_rows[0].get("updated_at") == "2034-01-01T00:00:00",
                                    prefix + "valid-single payload mismatch")
                        else:
                            require(len(hl_rows) == 1
                                    and "id" not in hl_rows[0]
                                    and hl_rows[0].get("note") == "KH_SYNTHETIC_IDLESS"
                                    and hl_rows[0].get("updated_at") == "2033-01-01T00:00:00",
                                    prefix + "missing-current-ID payload mismatch")
                    require(strict_int(row.get("response_status"), 200), prefix + "response HTTP mismatch")
                    memory = row.get("memory") if isinstance(row, dict) else None
                    expected_mem_id = fixture.get("highlight_id") if spec["memory_id"] == "fixture" else spec["memory_id"]
                    require(isinstance(memory, dict)
                            and memory.get("id_defined") is spec["memory_id_defined"]
                            and memory.get("id") == expected_mem_id
                            and memory.get("note") == spec["memory_note"]
                            and memory.get("updated_at") == spec["memory_updated_at"]
                            and memory.get("updated_at_defined") is True
                            and memory.get("same_object_as_block") is True,
                            prefix + "memory state mismatch")

    summary["overall_accepted"] = not reasons
    summary["reasons"] = reasons
    summary_path = evidence / "run_summary.json"
    summary_path.write_text(json.dumps(summary, indent=2) + "\n")

    files = sorted(
        path for path in evidence.rglob("*")
        if path.is_file() and path.name not in ("index.json", "SHA256SUMS")
    )
    index = {
        "schema": "kh-evidence-index-v1",
        "generated_at": utc_now(),
        "files": [
            {
                "path": str(path.relative_to(evidence)),
                "size": path.stat().st_size,
                "sha256": sha256(path),
            }
            for path in files
        ],
    }
    (evidence / "index.json").write_text(json.dumps(index, indent=2) + "\n")
    sums_files = sorted(path for path in evidence.rglob("*") if path.is_file() and path.name != "SHA256SUMS")
    (evidence / "SHA256SUMS").write_text(
        "".join("%s  %s\n" % (sha256(path), path.relative_to(evidence)) for path in sums_files)
    )
    if reasons:
        print("EVIDENCE_REJECTED")
        for reason in reasons:
            print(" - " + reason)
        return 1
    print("EVIDENCE_ACCEPTED files=%s" % len(files))
    return 0


if __name__ == "__main__":
    sys.exit(main())
