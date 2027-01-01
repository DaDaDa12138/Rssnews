#!/usr/bin/env python3
"""Restricted read-only GitHub run/artifact metadata fetch + artifact download/verification.

Template implementation: no token or signed redirect URL is written to evidence or logs.
"""

import argparse
import hashlib
import json
import pathlib
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import zipfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from verify_image_chain import (  # noqa: E402
    ARCHIVE_LIMITS,
    Audit,
    inspect_outer_zip,
    sha256_bytes,
    sha256_file,
    validate_artifact_metadata,
    validate_run_metadata,
)

API_BASE = "https://api.github.com"
ALLOWED_REDIRECT_SUFFIXES = ("pipelines.actions.githubusercontent.com", ".blob.core.windows.net")
MAX_JSON_BYTES = 4 * 1024 * 1024


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


HOST_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$")


def validate_redirect_url(location):
    parsed = urllib.parse.urlparse(location)
    if parsed.scheme != "https" or not parsed.hostname:
        raise ValueError("artifact redirect must be https")
    if parsed.username or parsed.password:
        raise ValueError("artifact redirect must not contain userinfo")
    if parsed.port not in (None, 443):
        raise ValueError("artifact redirect must use default https port")
    host = parsed.hostname.lower()
    if not HOST_RE.fullmatch(host):
        raise ValueError("artifact redirect host format invalid")
    allowed = host == "pipelines.actions.githubusercontent.com" or host.endswith(".blob.core.windows.net")
    if not allowed:
        raise ValueError("artifact redirect host not allowlisted")
    return location


def http_get_json(url, token):
    req = urllib.request.Request(url, headers={
        "Authorization": "Bearer " + token,
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "rssnews-image-check",
    })
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = resp.read(MAX_JSON_BYTES + 1)
        if len(data) > MAX_JSON_BYTES:
            raise ValueError("JSON response exceeds bound")
        return json.loads(data.decode("utf-8"))


def download_artifact_zip(url, token, out_path, max_bytes):
    opener = urllib.request.build_opener(NoRedirect())
    req = urllib.request.Request(url, headers={
        "Authorization": "Bearer " + token,
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "rssnews-image-check",
    })
    try:
        resp = opener.open(req, timeout=120)
        status = resp.status
        location = None
    except urllib.error.HTTPError as exc:
        if exc.code in (301, 302, 303, 307, 308):
            status = exc.code
            location = exc.headers.get("Location")
            resp = None
        else:
            raise ValueError("artifact download HTTP %s" % exc.code) from None
    if status in (301, 302, 303, 307, 308):
        if not location:
            raise ValueError("artifact redirect missing Location")
        safe_url = validate_redirect_url(location)
        second = urllib.request.Request(safe_url, headers={"User-Agent": "rssnews-image-check"})
        opener2 = urllib.request.build_opener(NoRedirect())
        try:
            resp = opener2.open(second, timeout=300)
        except urllib.error.HTTPError as exc:
            raise ValueError("artifact redirect fetch HTTP %s" % exc.code) from None
        if resp.status != 200:
            raise ValueError("artifact redirect fetch status %s" % resp.status)
    elif status != 200:
        raise ValueError("artifact download status %s" % status)
    total = 0
    h = hashlib.sha256()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "wb") as fh:
        while True:
            chunk = resp.read(1024 * 1024)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise ValueError("downloaded artifact exceeds bound")
            h.update(chunk)
            fh.write(chunk)
    return total, h.hexdigest()


def extract_outer_zip(outer_path, out_dir, tag_suffix, audit):
    info = inspect_outer_zip(outer_path, tag_suffix, audit)
    inner_name = "rssnews-web-" + tag_suffix + ".tar.gz"
    out_dir.mkdir(parents=True, exist_ok=True)
    if "build-manifest.json" in info:
        (out_dir / "build-manifest.json").write_bytes(info["build-manifest.json"])
    if "SHA256SUMS" in info:
        (out_dir / "SHA256SUMS").write_bytes(info["SHA256SUMS"])
    with zipfile.ZipFile(outer_path) as zf:
        if inner_name in zf.namelist():
            with zf.open(inner_name) as src, open(out_dir / inner_name, "wb") as dst:
                while True:
                    chunk = src.read(1024 * 1024)
                    if not chunk:
                        break
                    dst.write(chunk)
    return info



def sanitize_run(run):
    return {
        "id": run.get("id"),
        "run_number": run.get("run_number"),
        "run_attempt": run.get("run_attempt"),
        "event": run.get("event"),
        "path": run.get("path"),
        "head_sha": run.get("head_sha"),
        "head_branch": run.get("head_branch"),
        "status": run.get("status"),
        "conclusion": run.get("conclusion"),
        "repository": {
            "id": (run.get("repository") or {}).get("id"),
            "full_name": (run.get("repository") or {}).get("full_name"),
        },
        "head_repository": {
            "id": (run.get("head_repository") or {}).get("id"),
            "full_name": (run.get("head_repository") or {}).get("full_name"),
        },
        "head_commit": {
            "id": (run.get("head_commit") or {}).get("id"),
            "tree_id": (run.get("head_commit") or {}).get("tree_id"),
        },
    }


def sanitize_artifact(artifact):
    return {k: artifact.get(k) for k in ("id", "name", "size_in_bytes", "digest", "expired", "workflow_run")}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", required=True)
    parser.add_argument("--repo-id", type=int, required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--run-number", required=True)
    parser.add_argument("--run-attempt", required=True)
    parser.add_argument("--workflow-path", required=True)
    parser.add_argument("--head-branch", required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--tree", required=True)
    parser.add_argument("--artifact-id", required=True)
    parser.add_argument("--artifact-name", required=True)
    parser.add_argument("--artifact-size", type=int, required=True)
    parser.add_argument("--artifact-digest", required=True)
    parser.add_argument("--expected-image-tag", required=True)
    parser.add_argument("--expected-archive-sha256", required=True)
    parser.add_argument("--expected-app-version", required=True)
    parser.add_argument("--expected-config-image-id", required=True)
    parser.add_argument("--expected-build-inspect-id", required=True)
    parser.add_argument("--expected-static-manifest-sha256", required=True)
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--evidence-dir", required=True)
    args = parser.parse_args()
    if not re.fullmatch(r"[0-9a-f]{64}", args.expected_static_manifest_sha256):
        raise SystemExit("expected static manifest sha must be bare 64-hex")
    if not re.fullmatch(r"[0-9a-f]{64}", args.expected_archive_sha256):
        raise SystemExit("expected archive sha must be bare 64-hex")
    token = __import__("os").environ.get("GITHUB_TOKEN", "")
    if not token:
        raise SystemExit("GITHUB_TOKEN is required")
    out_dir = pathlib.Path(args.out_dir)
    evidence_dir = pathlib.Path(args.evidence_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    evidence_dir.mkdir(parents=True, exist_ok=True)

    run = http_get_json(f"{API_BASE}/repos/{args.repo}/actions/runs/{args.run_id}", token)
    artifact = http_get_json(f"{API_BASE}/repos/{args.repo}/actions/artifacts/{args.artifact_id}", token)
    audit = Audit()
    expected_meta = {
        "repo": args.repo, "repo_id": args.repo_id,
        "run_id": args.run_id, "run_number": args.run_number, "run_attempt": args.run_attempt,
        "branch": args.head_branch, "commit": args.commit, "tree": args.tree,
        "artifact_id": args.artifact_id, "artifact_name": args.artifact_name,
        "artifact_size": args.artifact_size, "artifact_digest": args.artifact_digest,
        "archive_sha256": args.expected_archive_sha256,
    }
    validate_run_metadata(run, expected_meta, audit)
    # run path must match the frozen release workflow path
    audit.check("run path frozen release-image workflow", run.get("path") == args.workflow_path, run.get("path"))
    validate_artifact_metadata(artifact, expected_meta, audit)
    if audit.errors:
        (evidence_dir / "fetch-errors.json").write_text(json.dumps({"ok": False, "errors": audit.errors}, indent=2) + "\n")
        raise SystemExit("run/artifact metadata validation failed: %s" % audit.errors)

    download_url = artifact.get("archive_download_url") or f"{API_BASE}/repos/{args.repo}/actions/artifacts/{args.artifact_id}/zip"
    outer_path = out_dir / "artifact.zip"
    size, outer_sha = download_artifact_zip(download_url, token, outer_path, ARCHIVE_LIMITS["max_archive_bytes"])
    audit.check("downloaded outer ZIP size == artifact size", size == args.artifact_size, size)
    audit.check("downloaded outer ZIP sha256 == artifact digest", "sha256:" + outer_sha == args.artifact_digest, outer_sha)
    tag_suffix = args.expected_image_tag.split(":", 1)[1] if ":" in args.expected_image_tag else args.expected_image_tag
    info = extract_outer_zip(outer_path, out_dir, tag_suffix, audit)
    manifest = info.get("build_manifest") if isinstance(info.get("build_manifest"), dict) else {}
    audit.check("outer build-manifest commit exact", manifest.get("commit") == args.commit, manifest.get("commit"))
    audit.check("outer build-manifest tree exact", manifest.get("tree") == args.tree, manifest.get("tree"))
    audit.check("outer build-manifest image tag exact", manifest.get("image") == args.expected_image_tag, manifest.get("image"))
    audit.check("outer build-manifest app_version exact", manifest.get("app_version") == args.expected_app_version, manifest.get("app_version"))
    audit.check("outer build-manifest workflow_run == run_id", str(manifest.get("workflow_run")) == args.run_id, manifest.get("workflow_run"))
    audit.check("outer build-manifest archive_sha256 exact", manifest.get("archive_sha256") == args.expected_archive_sha256, manifest.get("archive_sha256"))
    audit.check("outer build-manifest image_id exact", manifest.get("image_id") == args.expected_config_image_id, manifest.get("image_id"))
    audit.check("outer build-manifest docker_inspect_id exact", manifest.get("docker_inspect_id") == args.expected_build_inspect_id, manifest.get("docker_inspect_id"))
    audit.check("outer build-manifest staticfiles sha exact", manifest.get("staticfiles_manifest_sha256") == args.expected_static_manifest_sha256, manifest.get("staticfiles_manifest_sha256"))
    audit.check("outer build-manifest platform amd64/linux", manifest.get("architecture") == "amd64" and manifest.get("os") == "linux", [manifest.get("architecture"), manifest.get("os")])
    inner_name = "rssnews-web-" + tag_suffix + ".tar.gz"
    inner_path = out_dir / inner_name
    audit.check("extracted inner archive exists", inner_path.is_file(), inner_name)
    if inner_path.is_file():
        audit.check("extracted inner archive sha exact", sha256_file(inner_path) == args.expected_archive_sha256, sha256_file(inner_path))
    sanitized_artifact = sanitize_artifact(artifact)
    sanitized_run = sanitize_run(run)
    (evidence_dir / "run.json").write_text(json.dumps(sanitized_run, indent=2) + "\n")
    (evidence_dir / "artifact.json").write_text(json.dumps(sanitized_artifact, indent=2) + "\n")
    (evidence_dir / "artifact-download-check.json").write_text(json.dumps({
        "bytes": size,
        "sha256": outer_sha,
        "declared_digest": artifact.get("digest"),
        "match": "sha256:" + outer_sha == artifact.get("digest"),
        "inner_name": inner_name,
        "inner_sha256": args.expected_archive_sha256,
        "members": sorted([n for n in zipfile.ZipFile(outer_path).namelist()]),
    }, indent=2) + "\n")
    if audit.errors:
        (evidence_dir / "fetch-errors.json").write_text(json.dumps({"ok": False, "errors": audit.errors}, indent=2) + "\n")
        raise SystemExit("artifact verification failed: %s" % audit.errors)
    print("FETCH_ARTIFACT_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
