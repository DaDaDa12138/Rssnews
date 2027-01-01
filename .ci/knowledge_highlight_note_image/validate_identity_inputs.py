#!/usr/bin/env python3
"""Workflow preflight: validate frozen identity inputs and producer-native formats."""

import os
import re
import sys

REQUIRED = [
    "EXPECTED_BRANCH_REF", "EXPECTED_RELEASE_RUN_ID", "EXPECTED_RELEASE_RUN_NUMBER",
    "EXPECTED_RELEASE_RUN_ATTEMPT", "EXPECTED_RELEASE_HEAD_BRANCH", "EXPECTED_COMMIT",
    "EXPECTED_TREE", "EXPECTED_APP_VERSION", "EXPECTED_IMAGE_TAG",
    "EXPECTED_RELEASE_WORKFLOW_BLOB", "EXPECTED_ARTIFACT_ID",
    "EXPECTED_ARTIFACT_NAME", "EXPECTED_ARTIFACT_SIZE", "EXPECTED_ARTIFACT_DIGEST",
    "EXPECTED_ARCHIVE_SHA256", "EXPECTED_CONFIG_IMAGE_ID", "EXPECTED_BUILD_INSPECT_ID",
    "EXPECTED_STATIC_MANIFEST_SHA256", "EXPECTED_PWA_CACHE_VERSION",
    "EXPECTED_STATIC_URL_PREFIX", "EXPECTED_BASE_URL",
]


def validate(env):
    errors = []
    for key in REQUIRED:
        if not env.get(key) or "__" in env.get(key, ""):
            errors.append("unfilled placeholder: " + key)
    if errors:
        return errors
    for key in ("EXPECTED_COMMIT", "EXPECTED_TREE", "EXPECTED_RELEASE_WORKFLOW_BLOB"):
        if not re.fullmatch(r"[0-9a-f]{40}", env[key]):
            errors.append(key + " must be 40-hex Git object id")
    for key in ("EXPECTED_ARCHIVE_SHA256", "EXPECTED_STATIC_MANIFEST_SHA256"):
        if not re.fullmatch(r"[0-9a-f]{64}", env[key]):
            errors.append(key + " must be bare 64-hex producer format")
    for key in ("EXPECTED_CONFIG_IMAGE_ID", "EXPECTED_BUILD_INSPECT_ID", "EXPECTED_ARTIFACT_DIGEST"):
        if not re.fullmatch(r"sha256:[0-9a-f]{64}", env[key]):
            errors.append(key + " must be sha256: + 64-hex")
    if env.get("EXPECTED_ARTIFACT_DIGEST") == "sha256:" + env.get("EXPECTED_ARCHIVE_SHA256", ""):
        errors.append("outer artifact digest must differ from inner archive sha")
    if not env.get("EXPECTED_RELEASE_RUN_ID", "").isdigit() or not env.get("EXPECTED_RELEASE_RUN_NUMBER", "").isdigit():
        errors.append("release run id/number must be decimal integers")
    if env.get("EXPECTED_RELEASE_RUN_ID") == env.get("EXPECTED_RELEASE_RUN_NUMBER"):
        errors.append("release run_id must not equal run_number")
    if not re.fullmatch(r"[1-9][0-9]*", env.get("EXPECTED_RELEASE_RUN_ATTEMPT", "")):
        errors.append("release run attempt must be a frozen positive integer")
    if not env.get("EXPECTED_ARTIFACT_ID", "").isdigit() or not env.get("EXPECTED_ARTIFACT_SIZE", "").isdigit():
        errors.append("artifact id/size must be decimal integers")
    expected_tag = f"rssnews/web:{env.get('EXPECTED_COMMIT')}-ci-{env.get('EXPECTED_RELEASE_RUN_NUMBER')}"
    if env.get("EXPECTED_IMAGE_TAG") != expected_tag:
        errors.append("image tag must be rssnews/web:<commit>-ci-<run_number>")
    if env.get("EXPECTED_ARTIFACT_NAME") != f"rssnews-web-{env.get('EXPECTED_COMMIT')}-ci-{env.get('EXPECTED_RELEASE_RUN_NUMBER')}":
        errors.append("artifact name must be rssnews-web-<commit>-ci-<run_number>")
    if env.get("EXPECTED_STATIC_URL_PREFIX") != "/static/":
        errors.append("frozen STATIC_URL prefix must be official /static/ (or explicitly re-reviewed)")
    if env.get("EXPECTED_BASE_URL") != "http://127.0.0.1:18091":
        errors.append("isolated base URL must equal fixed http://127.0.0.1:18091")
    return errors


def main():
    errors = validate(dict(os.environ))
    if errors:
        for error in errors:
            print("IDENTITY_INPUT_ERROR " + error)
        return 1
    print("FROZEN_IDENTITY_INPUTS_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
