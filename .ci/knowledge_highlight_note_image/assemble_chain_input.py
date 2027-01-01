#!/usr/bin/env python3
"""Assemble private chain-input JSON from collected evidence (template implementation)."""

import argparse
import json
import pathlib
import re
import sys


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True)
    parser.add_argument("--artifact-dir", required=True)
    parser.add_argument("--evidence-dir", required=True)
    parser.add_argument("--private-dir", required=True)
    parser.add_argument("--expected-commit", required=True)
    parser.add_argument("--expected-tree", required=True)
    parser.add_argument("--expected-version", required=True)
    parser.add_argument("--expected-run-id", required=True)
    parser.add_argument("--expected-run-number", required=True)
    parser.add_argument("--expected-run-attempt", required=True)
    parser.add_argument("--expected-branch", required=True)
    parser.add_argument("--expected-repo", required=True)
    parser.add_argument("--expected-repo-id", type=int, required=True)
    parser.add_argument("--expected-artifact-id", required=True)
    parser.add_argument("--expected-artifact-name", required=True)
    parser.add_argument("--expected-artifact-size", type=int, required=True)
    parser.add_argument("--expected-artifact-digest", required=True)
    parser.add_argument("--expected-archive-sha256", required=True)
    parser.add_argument("--expected-config-id", required=True)
    parser.add_argument("--expected-build-id", required=True)
    parser.add_argument("--expected-static-sha", required=True)
    parser.add_argument("--expected-pwa-cache-version", required=True)
    parser.add_argument("--expected-static-url-prefix", required=True)
    parser.add_argument("--expected-base-url", required=True)
    args = parser.parse_args()
    artifact_dir = pathlib.Path(args.artifact_dir)
    evidence_dir = pathlib.Path(args.evidence_dir)
    private_dir = pathlib.Path(args.private_dir)
    if not re.fullmatch(r"[0-9a-f]{64}", args.expected_static_sha):
        raise SystemExit("--expected-static-sha must be bare 64-hex producer format")
    manifest = json.loads((artifact_dir / "build-manifest.json").read_text())
    if manifest.get("staticfiles_manifest_sha256") != args.expected_static_sha:
        raise SystemExit("build-manifest staticfiles_manifest_sha256 != frozen --expected-static-sha")
    run = json.loads((evidence_dir / "run.json").read_text())
    artifact = json.loads((evidence_dir / "artifact.json").read_text())
    loaded = json.loads((evidence_dir / "loaded-image.json").read_text())
    image_config = json.loads((private_dir / "image-config.json").read_text())
    build_info = json.loads((evidence_dir / "container/build-info.json").read_text())
    settings = json.loads((evidence_dir / "image-settings.json").read_text())
    container_image_id = (private_dir / "container-image-id.txt").read_text().strip()
    tag_suffix = loaded["image_tag"].split(":", 1)[1]
    inner_name = "rssnews-web-" + tag_suffix + ".tar.gz"
    chain = {
        "manifest": manifest,
        "expected_commit": args.expected_commit,
        "expected_tree": args.expected_tree,
        "expected_version": args.expected_version,
        "expected_arch": "amd64",
        "expected_os": "linux",
        "expected_run_id": args.expected_run_id,
        "expected_run_number": args.expected_run_number,
        "expected_run_attempt": args.expected_run_attempt,
        "expected_branch": args.expected_branch,
        "expected_repo": args.expected_repo,
        "expected_repo_id": args.expected_repo_id,
        "expected_artifact_id": args.expected_artifact_id,
        "expected_artifact_name": args.expected_artifact_name,
        "expected_artifact_size": args.expected_artifact_size,
        "expected_artifact_digest": args.expected_artifact_digest,
        "expected_archive_sha256": args.expected_archive_sha256,
        "expected_static_manifest_sha256": args.expected_static_sha,
        "expected_config_id": args.expected_config_id,
        "expected_build_inspect_id": args.expected_build_id,
        "run": run,
        "artifact": artifact,
        "outer_zip_path": "../artifact/artifact.zip",
        "archive_path": "../artifact/" + inner_name,
        "loaded_image_id": loaded["loaded_id"],
        "container_image_id": container_image_id,
        "allow_loaded_id_equals_config_digest": False,
        "labels": image_config["labels"],
        "env": image_config["env"],
        "build_info": build_info,
        "container_staticfiles_path": "../evidence/container/staticfiles.json",
        "container_common_path": "../evidence/container/common.js",
        "image_settings": settings,
        "expected_static_url_prefix": args.expected_static_url_prefix,
        "expected_pwa_cache_version": args.expected_pwa_cache_version,
        "expected_base_url": args.expected_base_url,
        "resource_receipt_path": "../evidence/resource-receipt.json",
        "behavior_receipt_path": "../evidence/behavior-receipt.json",
        "fixture_path": "../evidence/fixture.json",
    }
    pathlib.Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    pathlib.Path(args.out).write_text(json.dumps(chain, indent=2) + "\n")
    print("CHAIN_INPUT_WRITTEN")
    return 0


if __name__ == "__main__":
    sys.exit(main())
