#!/usr/bin/env python3
"""Load the exact artifact image and collect sanitized/private evidence (template implementation)."""

import argparse
import hashlib
import json
import pathlib
import re
import subprocess
import sys


def run(cmd, check=True, stdout_bytes=False):
    result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if check and result.returncode != 0:
        raise RuntimeError("command failed (%s): %s" % (cmd[0], result.stderr.decode("utf-8", "replace")[:300]))
    return result.stdout if stdout_bytes else result.stdout.decode("utf-8", "replace")


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def parse_staticfiles_common(static_bytes):
    doc = json.loads(static_bytes.decode("utf-8"))
    paths = doc.get("paths") if isinstance(doc, dict) else None
    if not isinstance(paths, dict) or "js/common.js" not in paths:
        raise ValueError("staticfiles.json lacks js/common.js mapping")
    mapped = paths["js/common.js"]
    if not isinstance(mapped, str) or not re.fullmatch(r"js/common\.[0-9a-f]{12}\.js", mapped):
        raise ValueError("js/common.js mapping is not fingerprinted")
    return mapped


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--image-tag", required=True)
    parser.add_argument("--artifact-dir", required=True)
    parser.add_argument("--evidence-dir", required=True)
    parser.add_argument("--private-dir", required=True)
    parser.add_argument("--expected-commit", required=True)
    parser.add_argument("--expected-tree", required=True)
    parser.add_argument("--expected-app-version", required=True)
    parser.add_argument("--expected-config-id", required=True)
    parser.add_argument("--expected-build-id", required=True)
    parser.add_argument("--expected-static-sha", required=True)
    args = parser.parse_args()
    artifact_dir = pathlib.Path(args.artifact_dir)
    evidence_dir = pathlib.Path(args.evidence_dir)
    private_dir = pathlib.Path(args.private_dir)
    container_dir = evidence_dir / "container"
    container_dir.mkdir(parents=True, exist_ok=True)
    private_dir.mkdir(parents=True, exist_ok=True)
    tag_suffix = args.image_tag.split(":", 1)[1]
    inner_name = "rssnews-web-" + tag_suffix + ".tar.gz"
    inner_path = artifact_dir / inner_name
    if not inner_path.is_file():
        raise SystemExit("inner archive missing: " + inner_name)
    run(["docker", "load", "-i", str(inner_path)])
    inspect = json.loads(run(["docker", "image", "inspect", args.image_tag]))[0]
    loaded_id = inspect.get("Id")
    if loaded_id != args.expected_build_id:
        raise SystemExit("loaded image .Id does not equal frozen build inspect ID")
    if inspect.get("Architecture") != "amd64" or inspect.get("Os") != "linux":
        raise SystemExit("loaded image platform is not linux/amd64")
    config = inspect.get("Config") if isinstance(inspect.get("Config"), dict) else {}
    labels = config.get("Labels") if isinstance(config.get("Labels"), dict) else {}
    env_list = config.get("Env") if isinstance(config.get("Env"), list) else []
    env = {}
    for item in env_list:
        if isinstance(item, str) and "=" in item:
            k, v = item.split("=", 1)
            env[k] = v
    if labels.get("org.opencontainers.image.revision") != args.expected_commit:
        raise SystemExit("label revision mismatch")
    if labels.get("org.opencontainers.image.version") != args.expected_app_version:
        raise SystemExit("label version mismatch")
    if labels.get("org.opencontainers.image.tag") != tag_suffix:
        raise SystemExit("label tag mismatch")
    if env.get("RUNTIME_COMMIT") != args.expected_commit or env.get("APP_VERSION") != args.expected_app_version:
        raise SystemExit("image ENV RUNTIME_COMMIT/APP_VERSION mismatch")
    (private_dir / "image-config.json").write_text(json.dumps({"labels": labels, "env": env}, indent=2) + "\n")
    (evidence_dir / "loaded-image.json").write_text(json.dumps({
        "image_tag": args.image_tag,
        "loaded_id": loaded_id,
        "expected_build_inspect_id": args.expected_build_id,
        "expected_config_image_id": args.expected_config_id,
        "architecture": inspect.get("Architecture"),
        "os": inspect.get("Os"),
        "label_revision": labels.get("org.opencontainers.image.revision"),
        "label_version": labels.get("org.opencontainers.image.version"),
        "label_tag": labels.get("org.opencontainers.image.tag"),
        "env_runtime_commit": env.get("RUNTIME_COMMIT"),
        "env_app_version": env.get("APP_VERSION"),
    }, indent=2) + "\n")

    build_info = run(["docker", "run", "--rm", "--entrypoint", "cat", args.image_tag, "/srv/newsblur/build-info.json"], stdout_bytes=True)
    (container_dir / "build-info.json").write_bytes(build_info)
    build_doc = json.loads(build_info.decode("utf-8"))
    if build_doc.get("runtime_commit") != args.expected_commit or build_doc.get("app_version") != args.expected_app_version:
        raise SystemExit("build-info.json identity mismatch")
    if build_doc.get("static_manifest_sha256") != args.expected_static_sha:
        raise SystemExit("build-info.json static manifest sha mismatch")

    static_bytes = run(["docker", "run", "--rm", "--entrypoint", "cat", args.image_tag, "/srv/newsblur/static/staticfiles.json"], stdout_bytes=True)
    if sha256_bytes(static_bytes) != args.expected_static_sha:
        raise SystemExit("container staticfiles.json sha mismatch")
    (container_dir / "staticfiles.json").write_bytes(static_bytes)
    mapped = parse_staticfiles_common(static_bytes)
    common_bytes = run(["docker", "run", "--rm", "--entrypoint", "cat", args.image_tag, "/srv/newsblur/static/" + mapped], stdout_bytes=True)
    (container_dir / "common.js").write_bytes(common_bytes)
    (evidence_dir / "container-file-hashes.json").write_text(json.dumps({
        "staticfiles_json": {"path": "/srv/newsblur/static/staticfiles.json", "sha256": sha256_bytes(static_bytes), "bytes": len(static_bytes)},
        "common_bundle": {"mapped": mapped, "path": "/srv/newsblur/static/" + mapped, "sha256": sha256_bytes(common_bytes), "bytes": len(common_bytes)},
    }, indent=2) + "\n")

    settings_code = (
        "import json,os; os.environ.setdefault('DJANGO_SETTINGS_MODULE','newsblur_web.settings_production'); "
        "import django; django.setup(); from django.conf import settings; "
        "print(json.dumps({'DEBUG_ASSETS': bool(settings.DEBUG_ASSETS), 'STATIC_URL': settings.STATIC_URL, "
        "'PWA_CACHE_VERSION': settings.PWA_CACHE_VERSION}))"
    )
    settings_out = run([
        "docker", "run", "--rm",
        "-e", "SECRET_KEY=image-check-placeholder-not-for-production",
        "-e", "ALLOWED_HOSTS=127.0.0.1,localhost",
        "-e", "NEWSBLUR_URL=http://127.0.0.1:18091",
        args.image_tag, "python", "-c", settings_code,
    ])
    settings_doc = json.loads(settings_out.strip().splitlines()[-1])
    (evidence_dir / "image-settings.json").write_text(json.dumps(settings_doc, indent=2) + "\n")
    print("COLLECT_IMAGE_EVIDENCE_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
