#!/usr/bin/env python3
"""Validate paired hosted evidence and write summary/index/SHA256SUMS."""

import argparse
import datetime
import hashlib
import json
import pathlib
import re
import sys

BASELINE_COMMIT = "9abec4521ecede5f16e7c069a2b3382e8fd0bb9b"
CANDIDATE_COMMIT = "a8d82abcb4141a7352b329e7fa82a9d712e50162"
BASELINE_BLOB = "16182de2883ce13a257cb9404bb180154c8400c6"
CANDIDATE_BLOB = "bc81451717c9fd876e019c96740160a50b139cb4"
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
    "compat duplicate: synced first valid server version",
    "compat duplicate: synced first valid server note",
    "compat missing version: prior valid version kept",
    "compat missing target: prior valid version kept",
    "compat valid single: synced new server version",
    "compat missing current ID: prior valid version kept",
]
COMPAT_NAMES = [
    "duplicate_id_first_match",
    "target_without_version_preserves_prior",
    "target_absent_preserves_prior",
    "valid_single_target_syncs",
    "current_missing_id_preserves_prior",
]
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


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


def parse_django_test_log(text):
    """Parse unittest/Django verbosity-2 lines while tolerating interleaved app logs.

    Each test starts with 'test_method (full.test.id) ...'. When application
    logging runs during the test, status (ok/FAIL/...) appears on a later line by
    itself. Return (list of (id, status), declared_test_count, final_ok_summary).
    """
    parsed = []
    current = None
    ran = None

    def close_current():
        nonlocal current
        if current is not None:
            parsed.append((current["id"], current["status"]))
            current = None

    for raw in text.splitlines():
        line = ANSI_RE.sub("", raw)
        start = re.match(r"^(test_[A-Za-z0-9_]+) \(([^)]+)\) \.\.\.(.*)$", line)
        if start:
            close_current()
            test_id = start.group(2).strip()
            tail = start.group(3).strip()
            status = None
            if tail in ("ok", "FAIL", "ERROR", "expected failure", "unexpected success"):
                status = tail
            elif tail.startswith("skipped "):
                status = "skipped"
            current = {"id": test_id, "status": status}
            continue
        if current is not None and current["status"] is None:
            stripped = line.strip()
            if stripped in ("ok", "FAIL", "ERROR", "expected failure", "unexpected success"):
                current["status"] = stripped
                continue
            if stripped.startswith("skipped "):
                current["status"] = "skipped"
                continue
        count_match = re.match(r"^Ran (\d+) tests? in ", line.strip())
        if count_match:
            close_current()
            ran = int(count_match.group(1))
    close_current()
    final_ok = bool(re.search(r"(?m)^OK\s*$", ANSI_RE.sub("", text)))
    return parsed, ran, final_ok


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
        "schema": "kh-highlight-note-r2-cifix-hosted-summary-v1",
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

    # Entry and tested-tree identities.
    identity_path = evidence / "00-entry/entry-identity.json"
    if require(identity_path.is_file(), "missing 00-entry/entry-identity.json"):
        identity = load_json(identity_path)
        require(identity.get("ok") is True, "entry identity ok is not true")
        require(dig(identity, "baseline.commit") == args.baseline_commit, "entry baseline commit mismatch")
        require(dig(identity, "candidate.commit") == args.candidate_commit, "entry candidate commit mismatch")
        require(dig(identity, "candidate.target_blob") == CANDIDATE_BLOB, "entry candidate blob mismatch")
        summary["entry_identity"] = identity
    for label, commit, blob in (
        ("baseline", args.baseline_commit, BASELINE_BLOB),
        ("candidate", args.candidate_commit, CANDIDATE_BLOB),
    ):
        snaps = {}
        for phase in ("before", "after"):
            path = evidence / ("00-entry/%s-%s.json" % (label, phase))
            if require(path.is_file(), "missing %s-%s identity" % (label, phase)):
                snap = load_json(path)
                snaps[phase] = snap
                require(snap.get("ok") is True, "%s-%s identity ok is not true" % (label, phase))
                require(snap.get("commit") == commit, "%s-%s commit mismatch" % (label, phase))
                require(snap.get("target_blob") == blob, "%s-%s blob mismatch" % (label, phase))
                require(snap.get("clean") is True, "%s-%s worktree not clean" % (label, phase))
                require(snap.get("status_porcelain") == "", "%s-%s status not empty" % (label, phase))
        summary["%s_tree_identity" % label] = snaps

    # Existing related Django tests on both variants: exact per-test IDs and statuses.
    for label, group in (("baseline", "01-baseline-env"), ("candidate", "02-candidate-env")):
        static_meta = evidence / group / "static.json"
        if require(static_meta.is_file(), "missing %s static metadata" % label):
            meta = load_json(static_meta)
            require(meta.get("exit_code") == 0, "%s static preparation exit code is not 0" % label)
            summary["%s_static" % label] = meta
        test_meta = evidence / group / "existing-tests.json"
        test_log = evidence / group / "existing-tests.log"
        if require(test_meta.is_file() and test_log.is_file(), "missing %s existing tests evidence" % label):
            meta = load_json(test_meta)
            log = test_log.read_text(errors="replace")
            require(meta.get("exit_code") == 0, "%s existing tests exit code is not 0" % label)
            parsed, ran, final_ok = parse_django_test_log(log)
            found_ids = [test_id for test_id, _status in parsed]
            statuses = {test_id: status for test_id, status in parsed}
            require(ran == EXPECTED_TESTS, "%s Ran count is not %s: %r" % (label, EXPECTED_TESTS, ran))
            require(final_ok, "%s existing tests did not end with bare OK" % label)
            require(len(found_ids) == EXPECTED_TESTS, "%s parsed test count is not 22: %s" % (label, len(found_ids)))
            require(len(found_ids) == len(set(found_ids)), "%s duplicate test ids in log" % label)
            require(set(found_ids) == EXPECTED_TEST_SET,
                    "%s test id set mismatch: missing=%s extra=%s" % (
                        label, sorted(EXPECTED_TEST_SET - set(found_ids)), sorted(set(found_ids) - EXPECTED_TEST_SET)))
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
                require(key in fixture and isinstance(value, int) and not isinstance(value, bool) and value >= 0,
                        "%s fixture missing/invalid integer key %s" % (label, key))
            require(isinstance(fixture.get("start"), int) and isinstance(fixture.get("end"), int)
                    and fixture.get("end", 0) > fixture.get("start", 0),
                    "%s fixture start/end range invalid" % label)
            require(fixture.get("highlight_count") == 1, "%s fixture highlight_count is not 1" % label)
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
        if not require(result_path.is_file(), "missing %s browser result" % label):
            continue
        if require(browser_meta_path.is_file(), "missing %s browser metadata" % label):
            browser_meta = load_json(browser_meta_path)
            require(browser_meta.get("exit_code") == 0, "%s browser command exit code is not 0" % label)
        result = load_json(result_path)
        summary["%s_browser" % label] = result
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

        if label in fixtures and isinstance(result.get("fixture"), dict):
            result_fixture = result["fixture"]
            for result_key, manifest_key in RESULT_FIXTURE_MAP.items():
                require(result_key in result_fixture
                        and result_fixture.get(result_key) == fixtures[label].get(manifest_key),
                        "%s result.fixture.%s does not match manifest %s" % (label, result_key, manifest_key))
        else:
            require(False, "%s result.fixture or fixture manifest missing" % label)

        first = dig(result, "scenario1.first_save", {})
        require(dig(first, "request.expected_updated_at") == dig(fixtures.get(label), "initial_updated_at"),
                "%s first save did not use initial version" % label)
        require(dig(first, "response.status") == 200 and dig(first, "response.body.code") == 1,
                "%s first save response is not HTTP 200 + business code 1" % label)
        first_hl = None
        for item in dig(first, "response.body.highlights", []) or []:
            if item.get("id") == dig(fixtures.get(label), "highlight_id"):
                first_hl = item
                break
        require(first_hl is not None and first_hl.get("note") == dig(fixtures.get(label), "note_a"),
                "%s first save response target/note mismatch" % label)
        require(first_hl is not None and first_hl.get("updated_at") not in (None, "", dig(fixtures.get(label), "initial_updated_at")),
                "%s first save did not produce a new server version" % label)
        first_version = first_hl.get("updated_at") if first_hl else None
        require(dig(first, "feedback.text") == SUCCESS_MESSAGE and dig(first, "feedback.is_error") is False,
                "%s first save success feedback mismatch" % label)
        require(dig(first, "readback.note") == dig(fixtures.get(label), "note_a")
                and dig(first, "readback.updated_at") == first_version,
                "%s first save server readback mismatch" % label)

        second = dig(result, "scenario1.second_save", {})
        second_version = None
        require(dig(second, "feedback.fresh_node") is True
                and dig(second, "feedback.previous_node_removed") is True,
                "%s second save feedback is not proven fresh" % label)
        if label == "baseline":
            require(second.get("outcome") == "baseline_conflict", "baseline second save outcome is not baseline_conflict")
            require(dig(second, "request.expected_updated_at") == dig(fixtures.get("baseline"), "initial_updated_at"),
                    "baseline second request did not keep stale initial version")
            require(dig(second, "response.status") == 200 and dig(second, "response.body.code") == -1
                    and dig(second, "response.body.conflict") is True,
                    "baseline second response is not HTTP 200 + business conflict")
            require(dig(second, "response.body.message") == CONFLICT_MESSAGE,
                    "baseline second response message mismatch")
            require(dig(second, "feedback.text") == CONFLICT_MESSAGE and dig(second, "feedback.is_error") is True,
                    "baseline second save UI feedback mismatch")
            require(dig(second, "readback.note") == dig(fixtures.get("baseline"), "note_a")
                    and dig(second, "readback.updated_at") == first_version,
                    "baseline second save changed server note/version")
            require(dig(result, "scenario1.after_reload.note") == dig(fixtures.get("baseline"), "note_a"),
                    "baseline reload did not show first-save A")
            require(dig(result, "compatibility.status") == "not_applicable_baseline",
                    "baseline compatibility block status mismatch")
        else:
            require(second.get("outcome") == "candidate_success", "candidate second save outcome is not candidate_success")
            require(dig(second, "request.expected_updated_at") == first_version,
                    "candidate second request did not use first returned version")
            require(dig(second, "response.status") == 200 and dig(second, "response.body.code") == 1
                    and dig(second, "response.body.conflict") is not True,
                    "candidate second response is not HTTP 200 + business success")
            second_hl = None
            for item in dig(second, "response.body.highlights", []) or []:
                if item.get("id") == dig(fixtures.get("candidate"), "highlight_id"):
                    second_hl = item
                    break
            second_version = second_hl.get("updated_at") if second_hl else None
            require(second_hl is not None and second_hl.get("note") == dig(fixtures.get("candidate"), "note_b"),
                    "candidate second response target/note mismatch")
            require(second_version not in (None, "", first_version),
                    "candidate second server version did not change")
            require(dig(second, "feedback.text") == SUCCESS_MESSAGE and dig(second, "feedback.is_error") is False,
                    "candidate second save UI feedback mismatch")
            require(dig(second, "readback.note") == dig(fixtures.get("candidate"), "note_b")
                    and dig(second, "readback.updated_at") == second_version,
                    "candidate second save server readback mismatch")
            require(dig(result, "scenario1.after_reload.note") == dig(fixtures.get("candidate"), "note_b")
                    and dig(result, "scenario1.after_reload.page_memory_updated_at") == second_version,
                    "candidate reload did not show B with second server version")

        scenario_one_version = first_version if label == "baseline" else second_version
        other = dig(result, "scenario2.other_page_save", {})
        require(dig(other, "request.expected_updated_at") == scenario_one_version,
                "%s other page did not start from scenario-1 version" % label)
        require(dig(other, "response.status") == 200 and dig(other, "response.body.code") == 1,
                "%s other page response is not HTTP 200 + business success" % label)
        other_hl = None
        for item in dig(other, "response.body.highlights", []) or []:
            if item.get("id") == dig(fixtures.get(label), "highlight_id"):
                other_hl = item
                break
        other_version = other_hl.get("updated_at") if other_hl else None
        require(other_hl is not None and other_hl.get("note") == dig(fixtures.get(label), "note_c"),
                "%s other page response target/note mismatch" % label)
        require(other_version not in (None, "", scenario_one_version),
                "%s other page server version did not change" % label)
        stale = dig(result, "scenario2.stale_page_save", {})
        require(dig(stale, "request.expected_updated_at") == scenario_one_version
                and dig(stale, "request.expected_updated_at") != other_version,
                "%s old page request did not keep its stale loaded version" % label)
        require(dig(stale, "response.status") == 200 and dig(stale, "response.body.code") == -1
                and dig(stale, "response.body.conflict") is True
                and dig(stale, "response.body.message") == CONFLICT_MESSAGE,
                "%s old page did not return the exact conflict" % label)
        require(dig(stale, "feedback.text") == CONFLICT_MESSAGE and dig(stale, "feedback.is_error") is True,
                "%s old page conflict UI feedback mismatch" % label)
        require(dig(stale, "readback.note") == dig(fixtures.get(label), "note_c")
                and dig(stale, "readback.updated_at") == other_version,
                "%s rejected old-page save overwrote C/server version" % label)
        require(dig(result, "scenario2.export.status") == 200
                and dig(result, "scenario2.export.contains_note_c") is True
                and dig(result, "scenario2.export.contains_article_note") is True
                and dig(result, "scenario2.export.contains_note_d") is False,
                "%s private export verification mismatch" % label)
        require(dig(result, "scenario2.final_reload.note") == dig(fixtures.get(label), "note_c"),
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
            if all(name in by_name for name in COMPAT_NAMES):
                dup = by_name["duplicate_id_first_match"]
                require(dig(dup, "memory.updated_at") == "2031-01-01T00:00:00"
                        and dig(dup, "memory.note") == "KH_SYNTHETIC_FIRST"
                        and dig(dup, "memory.updated_at_defined") is True,
                        "compatibility duplicate-ID check did not keep the first valid row")
                miss_ver = by_name["target_without_version_preserves_prior"]
                require(dig(miss_ver, "request.expected_updated_at") == "2031-01-01T00:00:00"
                        and dig(miss_ver, "memory.updated_at") == "2031-01-01T00:00:00",
                        "compatibility missing-version check lost prior version")
                miss_target = by_name["target_absent_preserves_prior"]
                require(dig(miss_target, "request.expected_updated_at") == "2031-01-01T00:00:00"
                        and dig(miss_target, "memory.updated_at") == "2031-01-01T00:00:00"
                        and dig(miss_target, "memory.note") == "KH_SYNTHETIC_LOCAL_3",
                        "compatibility missing-target check lost prior version/local note")
                valid = by_name["valid_single_target_syncs"]
                require(dig(valid, "memory.updated_at") == "2034-01-01T00:00:00"
                        and dig(valid, "memory.note") == "KH_SYNTHETIC_GOOD",
                        "compatibility valid same-target response did not sync")
                miss_id = by_name["current_missing_id_preserves_prior"]
                require("id" not in dig(miss_id, "request", {})
                        and dig(miss_id, "request.expected_updated_at") == "2001-01-01T00:00:00"
                        and dig(miss_id, "memory.updated_at") == "2001-01-01T00:00:00"
                        and dig(miss_id, "memory.note") == "KH_SYNTHETIC_LOCAL_5",
                        "compatibility missing-current-ID check lost prior version/local note")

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
