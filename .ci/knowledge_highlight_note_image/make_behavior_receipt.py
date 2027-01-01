#!/usr/bin/env python3
"""Wrap the fixed R2 behavior result with image/artifact bindings (template implementation)."""

import argparse
import json
import pathlib
import sys


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--result", required=True)
    parser.add_argument("--fixture", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--tree", required=True)
    parser.add_argument("--archive-sha256", required=True)
    parser.add_argument("--config-image-id", required=True)
    parser.add_argument("--build-inspect-id", required=True)
    parser.add_argument("--loaded-image-id", required=True)
    parser.add_argument("--container-image-id", required=True)
    args = parser.parse_args()
    result = json.loads(pathlib.Path(args.result).read_text())
    fixture = json.loads(pathlib.Path(args.fixture).read_text())
    if not isinstance(result, dict) or not isinstance(fixture, dict):
        raise SystemExit("result/fixture must be JSON objects")
    receipt = {
        "commit": args.commit,
        "tree": args.tree,
        "archive_sha256": args.archive_sha256,
        "config_image_id": args.config_image_id,
        "build_inspect_id": args.build_inspect_id,
        "loaded_image_id": args.loaded_image_id,
        "container_image_id": args.container_image_id,
        "result": result,
    }
    pathlib.Path(args.out).write_text(json.dumps(receipt, indent=2) + "\n")
    print("BEHAVIOR_RECEIPT_WRITTEN")
    return 0


if __name__ == "__main__":
    sys.exit(main())
