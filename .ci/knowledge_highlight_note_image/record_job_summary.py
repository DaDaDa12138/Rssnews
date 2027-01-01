#!/usr/bin/env python3
"""Validate actual stage status/structure, write sanitized summary, fail closed if not overall ok."""

import argparse
import json
import pathlib
import sys


def load(path):
    try:
        return json.loads(path.read_text())
    except Exception:
        return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--evidence-dir", required=True)
    args = parser.parse_args()
    evidence = pathlib.Path(args.evidence_dir)
    evidence.mkdir(parents=True, exist_ok=True)
    stages = {}

    def stage(name, path, validator):
        if not path.is_file():
            stages[name] = {"ok": False, "category": "missing"}
            return None
        doc = load(path)
        if doc is None:
            stages[name] = {"ok": False, "category": "invalid_json"}
            return None
        try:
            ok = bool(validator(doc))
        except Exception:
            ok = False
        stages[name] = {"ok": ok, "category": None if ok else "structure_or_status_invalid"}
        return doc

    stage("entry_identity", evidence / "entry-identity.json", lambda d: d.get("ok") is True and d.get("errors") == [] and d.get("entry_commit") == d.get("trusted_event_sha") and isinstance(d.get("entry_tree"), str) and len(d.get("entry_tree", "")) == 40)
    stage("run_metadata", evidence / "run.json", lambda d: all(k in d for k in ("id", "run_number", "run_attempt", "event", "path", "head_sha", "head_branch", "status", "conclusion", "repository", "head_repository", "head_commit")) and d.get("status") == "completed" and d.get("conclusion") == "success")
    stage("artifact_metadata", evidence / "artifact.json", lambda d: isinstance(d.get("workflow_run"), dict) and d.get("expired") is False and isinstance(d.get("id"), int) and isinstance(d.get("size_in_bytes"), int) and str(d.get("digest", "")).startswith("sha256:"))
    stage("artifact_download", evidence / "artifact-download-check.json", lambda d: d.get("match") is True and d.get("bytes", 0) > 0 and isinstance(d.get("sha256"), str) and len(d.get("sha256", "")) == 64 and isinstance(d.get("inner_sha256"), str) and len(d.get("inner_sha256", "")) == 64)
    stage("loaded_image", evidence / "loaded-image.json", lambda d: d.get("loaded_id") == d.get("expected_build_inspect_id") and d.get("architecture") == "amd64" and d.get("os") == "linux" and d.get("env_runtime_commit") and d.get("env_app_version"))
    stage("container_files", evidence / "container-file-hashes.json", lambda d: isinstance(d.get("staticfiles_json", {}).get("sha256"), str) and len(d.get("staticfiles_json", {}).get("sha256", "")) == 64 and isinstance(d.get("common_bundle", {}).get("sha256"), str) and len(d.get("common_bundle", {}).get("sha256", "")) == 64)
    stage("image_settings", evidence / "image-settings.json", lambda d: d.get("DEBUG_ASSETS") is False and isinstance(d.get("STATIC_URL"), str) and isinstance(d.get("PWA_CACHE_VERSION"), str) and bool(d.get("PWA_CACHE_VERSION")))
    stage("stack_and_fixture", evidence / "stack.json", lambda d: d.get("schema") == "kh-image-stack-v2" and d.get("base_url") == "http://127.0.0.1:18091" and d.get("debug") is False and d.get("media_root") == "/srv/newsblur/media" and d.get("media_source") == "docker_named_volume" and str(d.get("media_volume", "")).startswith("khimg-media-") and d.get("resource_ownership_path") == "resource-ownership.json" and bool(d.get("container_image_id")))
    stage("fixture", evidence / "fixture.json", lambda d: d.get("schema") == "kh-fixture-manifest-v1" and d.get("variant") == "candidate" and d.get("db_name") == "newsblur_candidate" and d.get("highlight_count") == 1)
    stage("behavior_result", evidence / "behavior/result.json", lambda d: d.get("schema") == "kh-highlight-note-browser-v1" and d.get("variant") == "candidate" and d.get("status") == "passed" and d.get("failure") is None and d.get("page_errors") == [] and isinstance(d.get("checks"), list) and len(d.get("checks", [])) > 0 and all(isinstance(c, dict) and c.get("ok") is True for c in d.get("checks", [])) and d.get("scenario1", {}).get("second_save", {}).get("outcome") == "candidate_success" and d.get("compatibility", {}).get("status") == "passed" and [c.get("name") for c in d.get("compatibility", {}).get("checks", []) if isinstance(c, dict)] == ["duplicate_id_first_match", "target_without_version_preserves_prior", "target_absent_preserves_prior", "valid_single_target_syncs", "current_missing_id_preserves_prior"])
    stage("behavior_receipt", evidence / "behavior-receipt.json", lambda d: all(d.get(k) for k in ("commit", "tree", "archive_sha256", "config_image_id", "build_inspect_id", "loaded_image_id", "container_image_id")) and isinstance(d.get("result"), dict) and d.get("result", {}).get("status") == "passed" and d.get("result", {}).get("failure") is None)
    def valid_resource_receipt(d):
        acq = {
            "staticfiles_manifest": "explicit_same_origin_get",
            "common_bundle": "page_natural_response",
            "service_worker": "explicit_same_origin_get",
        }
        rows = d.get("resources")
        return (
            d.get("schema") == "kh-image-resource-receipt-v1"
            and d.get("status") == "passed"
            and d.get("execution_mode") == "real_browser"
            and d.get("failure") is None
            and d.get("capture_service_worker_policy") == "block"
            and d.get("context_service_worker_controlled_before") is False
            and d.get("context_service_worker_controlled_after_load") is False
            and d.get("context_service_worker_controlled_after_requests") is False
            and isinstance(rows, list)
            and len(rows) == 3
            and {r.get("kind") for r in rows if isinstance(r, dict)} == set(acq)
            and all(
                isinstance(r, dict)
                and r.get("status") == 200
                and r.get("from_service_worker") is False
                and r.get("acquisition") == acq.get(r.get("kind"))
                for r in rows
            )
        )

    stage("resource_receipt", evidence / "resource-receipt.json", valid_resource_receipt)
    chain_doc = stage("chain_result", evidence / "image-chain-result.json", lambda d: d.get("ok") is True and d.get("errors") == [] and isinstance(d.get("checks"), list) and len(d.get("checks", [])) > 0 and all(isinstance(c, dict) and c.get("ok") is True for c in d.get("checks", [])))
    def valid_cleanup(d):
        rows = d.get("resources")
        return (
            d.get("schema") == "kh-image-check-cleanup-v1"
            and d.get("owner") == "rssnews-image-check"
            and isinstance(d.get("job_id"), str)
            and bool(d.get("job_id"))
            and d.get("ledger_status") in ("valid", "absent")
            and d.get("ok") is True
            and d.get("failure_category") is None
            and d.get("global_prune") is False
            and d.get("production_access") is False
            and isinstance(rows, list)
            and bool(rows)
            and all(
                isinstance(r, dict)
                and r.get("state") in ("ABSENT", "REMOVED")
                and r.get("verified_absent") is True
                for r in rows
            )
        )

    cleanup_doc = stage("cleanup", evidence / "cleanup-receipt.json", valid_cleanup)
    if (evidence / "fetch-errors.json").exists():
        stages["fetch_errors_present"] = {"ok": False, "category": "fetch_failed"}
    missing = [name for name, item in stages.items() if item.get("category") == "missing"]
    failed = [name for name, item in stages.items() if not item.get("ok")]
    chain_ok = bool(stages.get("chain_result", {}).get("ok"))
    cleanup_ok = bool(stages.get("cleanup", {}).get("ok"))
    overall_ok = bool(not failed and not missing and chain_ok and cleanup_ok)
    failed_stage = failed[0] if failed else None
    failure_category = stages[failed_stage]["category"] if failed_stage else None
    summary = {
        "schema": "kh-image-check-job-summary-v2",
        "overall_ok": overall_ok,
        "stages": stages,
        "stages_missing": missing,
        "failed_stage": failed_stage,
        "failure_category": failure_category,
        "chain_ok": chain_ok,
        "cleanup_ok": cleanup_ok,
        "dynamic_status": "EXECUTED_IN_HOSTED_IMAGE_CHECK_ONLY" if overall_ok else "FAILED_OR_INCOMPLETE_HOSTED_IMAGE_CHECK",
    }
    (evidence / "job-summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print("JOB_SUMMARY " + ("OK" if overall_ok else "FAILED"))
    return 0 if overall_ok else 1


if __name__ == "__main__":
    sys.exit(main())
