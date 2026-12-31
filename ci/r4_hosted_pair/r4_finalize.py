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
EXPECTED_RELATED_COUNTS = {
    "apps.reader.tests_story_hashes_cache": 2,
    "apps.reader.tests_read_hashes": 6,
    "apps.reader.tests_unified_search": 17,
    "apps.reader.tests_auto_mark_read": 6,
}
# Frozen from the two fixed source trees and cross-checked against the real R3
# related_modules.log: module order, class source order, alphabetical method
# order.  This is an exact ordered identity contract, not "whatever log we got".
EXPECTED_RELATED_TEST_IDS = (
    "apps.reader.tests_story_hashes_cache.Test_StoryHashesUnreadCacheProbe.test_all_filter_does_not_probe_unread_cache",
    "apps.reader.tests_story_hashes_cache.Test_StoryHashesUnreadCacheProbe.test_unread_probe_skips_manual_unread_keys_and_reads_zU_once_per_feed",
    "apps.reader.tests_read_hashes.Test_ReadStoryHashes.test_a_raw_story_id_with_a_feed_becomes_a_real_hash",
    "apps.reader.tests_read_hashes.Test_ReadStoryHashes.test_a_raw_story_id_without_a_feed_writes_nothing",
    "apps.reader.tests_read_hashes.Test_ReadStoryHashes.test_a_real_hash_lands_in_both_sets",
    "apps.reader.tests_read_hashes.Test_ReadStoryHashes.test_iter_read_story_hashes_pages_through_the_unbounded_set",
    "apps.reader.tests_read_hashes.Test_ReadStoryHashes.test_mark_unread_ignores_an_unattributable_hash",
    "apps.reader.tests_read_hashes.Test_ReadStorySearch.test_search_reads_past_the_lrs_cap",
    "apps.reader.tests_unified_search.UnifiedSearchTests.test_bulk_create_prepares_search_fields",
    "apps.reader.tests_unified_search.UnifiedSearchTests.test_empty_query_and_special_characters",
    "apps.reader.tests_unified_search.UnifiedSearchTests.test_explicit_hash_selection_limits_mixed_and_saved_results",
    "apps.reader.tests_unified_search.UnifiedSearchTests.test_legacy_saved_tags_are_filterable",
    "apps.reader.tests_unified_search.UnifiedSearchTests.test_other_user_sees_only_their_saved_records",
    "apps.reader.tests_unified_search.UnifiedSearchTests.test_page_and_article_search_are_owner_scoped",
    "apps.reader.tests_unified_search.UnifiedSearchTests.test_pagination_is_stable_and_bounded",
    "apps.reader.tests_unified_search.UnifiedSearchTests.test_rebuild_starred_search_index_command",
    "apps.reader.tests_unified_search.UnifiedSearchTests.test_saved_highlight_anchor_status_and_library_flag",
    "apps.reader.tests_unified_search.UnifiedSearchTests.test_saved_highlights_notes_and_tags_are_searchable",
    "apps.reader.tests_unified_search.UnifiedSearchTests.test_saved_scope_keeps_saved_story_outside_article_subscriptions",
    "apps.reader.tests_unified_search.UnifiedSearchTests.test_saved_search_finds_old_rows_beyond_200_and_paginates_stably",
    "apps.reader.tests_unified_search.UnifiedSearchTests.test_saved_search_handles_more_than_1000_compressed_rows_with_exact_count",
    "apps.reader.tests_unified_search.UnifiedSearchTests.test_saved_search_reads_compressed_body_and_ignores_json_structure",
    "apps.reader.tests_unified_search.UnifiedSearchTests.test_saved_search_terms_are_and_across_title_body_and_notes",
    "apps.reader.tests_unified_search.UnifiedSearchTests.test_search_index_stays_synced_for_queryset_writes",
    "apps.reader.tests_unified_search.UnifiedSearchTests.test_source_date_and_sort_filters",
    "apps.reader.tests_auto_mark_read.Test_SaveFolderAutoMarkRead.test_keeps_zero_as_never_rather_than_inherit",
    "apps.reader.tests_auto_mark_read.Test_SaveFolderAutoMarkRead.test_rejects_a_value_past_a_year",
    "apps.reader.tests_auto_mark_read.Test_SaveFolderAutoMarkRead.test_rejects_a_value_that_is_not_a_number",
    "apps.reader.tests_auto_mark_read.Test_SaveFolderAutoMarkRead.test_requires_a_folder_title",
    "apps.reader.tests_auto_mark_read.Test_SaveFolderAutoMarkRead.test_resetting_reports_null_and_drops_the_row",
    "apps.reader.tests_auto_mark_read.Test_SaveFolderAutoMarkRead.test_saves_a_day_count",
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
        "failure_blocks": parsed["failure_blocks"],
        "ran": parsed["ran"],
        "summary": parsed["summary"],
        "found": parsed["found"],
        "format_errors": parsed["format_errors"],
    }


def parse_full_summary_log(path):
    """Parse summary-only output from the existing full-suite verbosity-1 command.

    Full-suite threshold remains the original one: positive Ran, summary
    starting with OK (so existing OK (skipped=N) is preserved), exit 0.
    Found may appear after the summary because of buffered stdout; it is not
    required or ordered, and the strict related-module contract is not applied.
    """
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    ran = None
    summary = None
    for line in text.splitlines():
        ran_match = re.match(r"^Ran (\d+) tests? in [0-9.]+s$", line)
        if ran_match:
            ran = int(ran_match.group(1))
        # Column-zero summary only; trailing " OK" from management/system
        # checks is not a unittest summary.
        if line == "OK" or line.startswith("OK ("):
            summary = line
        elif line == "FAILED" or line.startswith("FAILED ("):
            summary = line
    return {"results": [], "ran": ran, "summary": summary}


def validate_related_parsed(related_parsed):
    """Strict ordered 31-ID related-module contract (no relaxed counts)."""
    errors = []
    if related_parsed["format_errors"]:
        errors.extend(
            "related stdout format error: %s" % item
            for item in related_parsed["format_errors"]
        )
    if related_parsed.get("failure_blocks"):
        errors.append(
            "related modules produced failure/error blocks: %r"
            % sorted(related_parsed["failure_blocks"])
        )
    if related_parsed.get("found") != len(EXPECTED_RELATED_TEST_IDS):
        errors.append(
            "related modules Found count %r != %d"
            % (related_parsed.get("found"), len(EXPECTED_RELATED_TEST_IDS))
        )
    if related_parsed.get("ran") != len(EXPECTED_RELATED_TEST_IDS):
        errors.append(
            "related modules Ran count %r != %d"
            % (related_parsed.get("ran"), len(EXPECTED_RELATED_TEST_IDS))
        )
    results = related_parsed.get("results") or []
    actual_ids = [item.get("test_id") for item in results]
    if len(results) != len(EXPECTED_RELATED_TEST_IDS):
        errors.append(
            "related modules result count %d != %d"
            % (len(results), len(EXPECTED_RELATED_TEST_IDS))
        )
    if actual_ids != list(EXPECTED_RELATED_TEST_IDS):
        missing = [
            test_id
            for test_id in EXPECTED_RELATED_TEST_IDS
            if test_id not in set(actual_ids)
        ]
        extra = [
            test_id
            for test_id in actual_ids
            if test_id not in set(EXPECTED_RELATED_TEST_IDS)
        ]
        errors.append(
            "related modules exact test ID/order mismatch: missing=%r extra=%r"
            % (missing, extra)
        )
    if len(set(actual_ids)) != len(actual_ids):
        errors.append("related modules contain duplicate test IDs")
    bad_outcomes = [
        {"test_id": item.get("test_id"), "outcome": item.get("outcome")}
        for item in results
        if item.get("outcome") != "PASS"
    ]
    if bad_outcomes:
        errors.append(
            "related modules contain non-PASS outcomes: %r" % bad_outcomes
        )
    if related_parsed.get("summary") != "OK":
        errors.append(
            "related modules summary is not exact bare OK: %r"
            % related_parsed.get("summary")
        )
    related_counts = {module: 0 for module in RELATED_MODULES}
    for test_id in actual_ids:
        for module in RELATED_MODULES:
            if isinstance(test_id, str) and test_id.startswith(module + "."):
                related_counts[module] += 1
                break
    if related_counts != EXPECTED_RELATED_COUNTS:
        errors.append(
            "related module counts %r != expected %r"
            % (related_counts, EXPECTED_RELATED_COUNTS)
        )
    return errors, related_counts


def validate_full_parsed(full_parsed):
    """Original full-suite threshold: positive Ran and OK summary (skips kept)."""
    errors = []
    if full_parsed.get("ran") is None or full_parsed.get("ran") < 1:
        errors.append("full suite did not report a positive Ran count")
    if not (full_parsed.get("summary") or "").startswith("OK"):
        errors.append(
            "full suite summary is not OK: %r" % full_parsed.get("summary")
        )
    return errors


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
        related_errors, related_counts = validate_related_parsed(related_parsed)
        errors.extend(related_errors)
        related_parsed["counts_by_module"] = related_counts
    if full_log.is_file():
        full_parsed = parse_full_summary_log(full_log)
        errors.extend(validate_full_parsed(full_parsed))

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
