#!/usr/bin/env python3
"""Offline verifier for the final release-image evidence chain (revised).

Validates the real producer/consumer contract without executing project code or
Docker:
- separate GitHub run_id vs run_number (build-manifest.workflow_run vs image tag);
- bounded archive SHA + manifest.json + raw Config member hash binding (no layer extraction);
- nested behavior receipt result.scenario1.second_save.outcome and finalizer-depth
  scenario/compatibility/fixture/failure/checks validation;
- actual page resource receipt (served URL/status/bytes/hash vs container files,
  manifest-resolved fingerprinted common.js, exact service-worker cache version/settings).
"""

import argparse
import gzip
import hashlib
import io
import json
import pathlib
import re
import shutil
import sys
import tarfile
import zipfile

PWA_PRECACHE_ASSETS = ("css/common.css", "js/common_vendor.js", "js/common.js", "css/pwa-offline.css")
R2_COMPAT_NAMES = [
    "duplicate_id_first_match",
    "target_without_version_preserves_prior",
    "target_absent_preserves_prior",
    "valid_single_target_syncs",
    "current_missing_id_preserves_prior",
]
CONFLICT_MESSAGE = "Highlight changed elsewhere. Reload and try again."
SUCCESS_MESSAGE = "Highlight note saved."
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
FIXTURE_STRING_KEYS = [
    "username", "feed_title", "story_guid", "story_hash", "story_title", "highlight_id",
    "initial_note", "initial_updated_at", "article_note", "tag", "quote", "content_hash",
    "note_a", "note_b", "note_c", "note_d",
]
FIXTURE_INT_KEYS = ["start", "end", "highlight_count"]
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
ARCHIVE_LIMITS = {
    "max_archive_bytes": 512 * 1024 * 1024,
    "max_tar_stream_bytes": 2 * 1024 * 1024 * 1024,
    "max_members": 512,
    "max_manifest_bytes": 1024 * 1024,
    "max_index_bytes": 1024 * 1024,
    "max_config_bytes": 2 * 1024 * 1024,
    "min_layers": 1,
    "max_layers": 64,
}
RESOURCE_LIMITS = {
    "staticfiles": 2 * 1024 * 1024,
    "common": 8 * 1024 * 1024,
    "service_worker": 1 * 1024 * 1024,
}


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def load_json(path):
    return json.loads(pathlib.Path(path).read_text())


def strict_int(value, expected=None):
    return isinstance(value, int) and not isinstance(value, bool) and (expected is None or value == expected)


def dig(obj, path, default=None):
    current = obj
    for key in path.split("."):
        if isinstance(current, dict) and key in current:
            current = current[key]
        else:
            return default
    return current


def derive_cache_version(static_url_prefix, paths, pwa_cache_version):
    digest = hashlib.sha256()
    for key in PWA_PRECACHE_ASSETS:
        mapped = paths[key]
        url = static_url_prefix.rstrip("/") + "/" + mapped
        digest.update(url.encode())
    return f"{pwa_cache_version}-{digest.hexdigest()[:12]}"


def normalize_archive_path(raw):
    if not isinstance(raw, str) or not raw:
        raise ValueError("empty archive member name")
    if raw.startswith("./"):
        raw = raw[2:]
    if raw.startswith("/") or "\x00" in raw or ".." in raw.split("/"):
        raise ValueError("unsafe archive member path: %r" % raw)
    return raw


class CountingReader(io.RawIOBase):
    def __init__(self, inner, limit):
        self.inner = inner
        self.limit = limit
        self.total = 0

    def readable(self):
        return True

    def read(self, size=-1):
        data = self.inner.read(size)
        self.total += len(data)
        if self.total > self.limit:
            raise ValueError("tar stream exceeded bound %d bytes" % self.limit)
        return data


def scan_tar_members(archive_path, wanted, limits):
    """Stream tar.gz once; read only wanted small regular files; never extract layers."""
    found = {}
    seen = set()
    member_count = 0
    with gzip.open(archive_path, "rb") as gz:
        reader = CountingReader(gz, limits["max_tar_stream_bytes"])
        with tarfile.open(fileobj=reader, mode="r|") as tar:
            for member in tar:
                member_count += 1
                if member_count > limits["max_members"]:
                    raise ValueError("archive member count exceeds %d" % limits["max_members"])
                name = normalize_archive_path(member.name)
                if member.isdir():
                    continue
                if not member.isreg():
                    raise ValueError("non-regular archive member rejected: %s" % name)
                if name in seen:
                    raise ValueError("duplicate archive member: %s" % name)
                seen.add(name)
                if member.pax_headers:
                    raise ValueError("PAX extended headers rejected: %s" % name)
                if name in wanted:
                    limit = limits["max_manifest_bytes"] if name in ("manifest.json",) else (
                        limits["max_index_bytes"] if name == "index.json" else limits["max_config_bytes"]
                    )
                    if member.size > limit:
                        raise ValueError("member %s exceeds %d bytes" % (name, limit))
                    handle = tar.extractfile(member)
                    if handle is None:
                        raise ValueError("cannot read member %s" % name)
                    data = handle.read(limit + 1)
                    if len(data) > limit:
                        raise ValueError("member %s exceeds bound" % name)
                    found[name] = data
    return found, member_count


def inspect_archive(archive_path, expected_tag, expected_config_id, expected_build_id, expected_arch, expected_os, audit):
    """Bounded archive verification: archive SHA, manifest.json, exact Config raw SHA-256."""
    info = {}
    path = pathlib.Path(archive_path)
    try:
        size = path.stat().st_size
        audit.check("archive size within bound", 0 < size <= ARCHIVE_LIMITS["max_archive_bytes"], size)
        archive_sha = sha256_file(path)
        info["archive_sha256"] = archive_sha
        audit.check("archive SHA-256 computed from bytes", bool(re.fullmatch(r"[0-9a-f]{64}", archive_sha)), archive_sha)
        first, member_count = scan_tar_members(path, {"manifest.json", "index.json"}, ARCHIVE_LIMITS)
        info["member_count"] = member_count
        audit.check("archive contains manifest.json", "manifest.json" in first, sorted(first))
        if "manifest.json" not in first:
            return info
        manifest_doc = json.loads(first["manifest.json"].decode("utf-8"))
        audit.check("archive manifest.json is single-image list", isinstance(manifest_doc, list) and len(manifest_doc) == 1, type(manifest_doc).__name__)
        entry = manifest_doc[0] if isinstance(manifest_doc, list) and len(manifest_doc) == 1 and isinstance(manifest_doc[0], dict) else {}
        repo_tags = entry.get("RepoTags")
        audit.check("archive RepoTags contains expected exact tag", isinstance(repo_tags, list) and expected_tag in repo_tags, repo_tags)
        layers = entry.get("Layers")
        audit.check("archive Layers list bounded and non-empty", isinstance(layers, list) and ARCHIVE_LIMITS["min_layers"] <= len(layers) <= ARCHIVE_LIMITS["max_layers"], len(layers) if isinstance(layers, list) else layers)
        info["layer_count"] = len(layers) if isinstance(layers, list) else None
        config_path_raw = entry.get("Config")
        config_path = None
        path_digest = None
        if isinstance(config_path_raw, str) and config_path_raw:
            try:
                config_path = normalize_archive_path(config_path_raw)
                base = config_path.rsplit("/", 1)[-1]
                if base.startswith("sha256:"):
                    base = base[len("sha256:"):]
                if base.endswith(".json"):
                    base = base[:-5]
                if re.fullmatch(r"[0-9a-f]{64}", base):
                    path_digest = "sha256:" + base
            except ValueError as exc:
                audit.check("archive Config path safe", False, str(exc))
        audit.check("archive Config path is safe and carries 64-hex digest", bool(config_path and path_digest), config_path_raw)
        if config_path and path_digest:
            second, member_count2 = scan_tar_members(path, {config_path}, ARCHIVE_LIMITS)
            audit.check("archive exact Config member exists once", config_path in second, sorted(second))
            if config_path in second:
                raw_config = second[config_path]
                config_sha = "sha256:" + sha256_bytes(raw_config)
                info["config_path"] = config_path
                info["config_digest_from_bytes"] = config_sha
                info["config_digest_from_path"] = path_digest
                audit.check("archive raw Config SHA-256 == Config path digest", config_sha == path_digest, {"bytes": config_sha, "path": path_digest})
                audit.check("archive raw Config SHA-256 == build-manifest image_id/expected config id", config_sha == expected_config_id, {"bytes": config_sha, "expected": expected_config_id})
                try:
                    config_doc = json.loads(raw_config.decode("utf-8"))
                    audit.check("archive Config JSON architecture/os exact", config_doc.get("architecture") == expected_arch and config_doc.get("os") == expected_os, [config_doc.get("architecture"), config_doc.get("os")])
                    inner = config_doc.get("config") if isinstance(config_doc.get("config"), dict) else {}
                    labels = inner.get("Labels") if isinstance(inner.get("Labels"), dict) else {}
                    env_list = inner.get("Env") if isinstance(inner.get("Env"), list) else []
                    env_map = {}
                    for item in env_list:
                        if isinstance(item, str) and "=" in item:
                            k, v = item.split("=", 1)
                            env_map[k] = v
                    info["config_labels"] = labels
                    info["config_env"] = env_map
                    info["config_architecture"] = config_doc.get("architecture")
                    info["config_os"] = config_doc.get("os")
                    audit.check("archive Config labels present", bool(labels), sorted(labels)[:5])
                    audit.check("archive Config Env present", bool(env_map), sorted(env_map)[:5])
                except Exception as exc:  # noqa: BLE001
                    audit.check("archive Config JSON parses", False, str(exc))
        if "index.json" in first:
            try:
                idx = json.loads(first["index.json"].decode("utf-8"))
                manifests = idx.get("manifests") if isinstance(idx, dict) else None
                idx_digest = manifests[0].get("digest") if isinstance(manifests, list) and len(manifests) == 1 and isinstance(manifests[0], dict) else None
                info["index_digest"] = idx_digest
                audit.check("archive index.json single manifest digest bound to build inspect ID", idx_digest == expected_build_id, {"index": idx_digest, "build_inspect_id": expected_build_id})
            except Exception as exc:  # noqa: BLE001
                audit.check("archive index.json parses", False, str(exc))
        else:
            info["index_digest"] = None
    except Exception as exc:  # noqa: BLE001
        audit.check("archive bounded inspection completed", False, str(exc))
    return info


def dict_diff_summary(external, internal):
    """Key-only diff summary; never includes values."""
    ek = set(external.keys()) if isinstance(external, dict) else set()
    ik = set(internal.keys()) if isinstance(internal, dict) else set()
    mismatch = sorted(k for k in (ek & ik) if external.get(k) != internal.get(k))
    return {
        "external_keys": sorted(ek),
        "internal_keys": sorted(ik),
        "only_external": sorted(ek - ik),
        "only_internal": sorted(ik - ek),
        "value_mismatch_keys": mismatch,
    }


def inspect_outer_zip(outer_path, tag_suffix, audit):
    """Bounded outer Actions ZIP: exact 3 members, metadata read, inner tar SHA streamed."""
    info = {}
    path = pathlib.Path(outer_path)
    try:
        size = path.stat().st_size
        audit.check("outer ZIP size within bound", 0 < size <= ARCHIVE_LIMITS["max_archive_bytes"], size)
        info["outer_size"] = size
        outer_sha = sha256_file(path)
        info["outer_sha256"] = outer_sha
        expected_inner = "rssnews-web-" + tag_suffix + ".tar.gz"
        info["expected_inner_name"] = expected_inner
        with zipfile.ZipFile(path) as zf:
            names = zf.namelist()
            audit.check("outer ZIP exact three root members", sorted(names) == sorted(["build-manifest.json", "SHA256SUMS", expected_inner]), names)
            audit.check("outer ZIP no directory entries", all(not n.endswith("/") for n in names), names)
            for name in ["build-manifest.json", "SHA256SUMS"]:
                if name in names:
                    zi = zf.getinfo(name)
                    audit.check("outer ZIP %s bounded" % name, 0 < zi.file_size <= 64 * 1024, zi.file_size)
                    data = zf.read(name)
                    info[name] = data
            if "build-manifest.json" in info:
                try:
                    info["build_manifest"] = json.loads(info["build-manifest.json"].decode("utf-8"))
                except Exception as exc:  # noqa: BLE001
                    audit.check("outer ZIP build-manifest.json parses", False, str(exc))
            if "SHA256SUMS" in info:
                info["sums_text"] = info["SHA256SUMS"].decode("utf-8", "replace")
            if expected_inner in names:
                zi = zf.getinfo(expected_inner)
                audit.check("outer ZIP inner archive size bounded", 0 < zi.file_size <= ARCHIVE_LIMITS["max_archive_bytes"], zi.file_size)
                h = hashlib.sha256()
                total = 0
                with zf.open(zi) as fh:
                    for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                        h.update(chunk)
                        total += len(chunk)
                        if total > ARCHIVE_LIMITS["max_archive_bytes"]:
                            raise ValueError("inner archive exceeds bound while streaming")
                info["inner_member_sha256"] = h.hexdigest()
                info["inner_member_size"] = total
    except Exception as exc:  # noqa: BLE001
        audit.check("outer ZIP bounded inspection completed", False, str(exc))
    return info


def validate_run_metadata(run, expected, audit):
    repo = expected["repo"]
    repo_id = expected["repo_id"]
    audit.check("run metadata is object", isinstance(run, dict), type(run).__name__)
    if not isinstance(run, dict):
        return
    audit.check("run id == expected run_id", str(run.get("id")) == str(expected["run_id"]), run.get("id"))
    audit.check("run run_number == expected run_number", str(run.get("run_number")) == str(expected["run_number"]), run.get("run_number"))
    audit.check("run run_attempt == expected run_attempt", str(run.get("run_attempt")) == str(expected["run_attempt"]), run.get("run_attempt"))
    audit.check("run event workflow_dispatch", run.get("event") == "workflow_dispatch", run.get("event"))
    audit.check("run path release-image workflow", run.get("path") == ".github/workflows/release-image.yml", run.get("path"))
    audit.check("run head_sha == expected commit", run.get("head_sha") == expected["commit"], run.get("head_sha"))
    audit.check("run head_branch == expected branch", run.get("head_branch") == expected["branch"], run.get("head_branch"))
    audit.check("run status completed", run.get("status") == "completed", run.get("status"))
    audit.check("run conclusion success", run.get("conclusion") == "success", run.get("conclusion"))
    r = run.get("repository") if isinstance(run.get("repository"), dict) else {}
    hr = run.get("head_repository") if isinstance(run.get("head_repository"), dict) else {}
    audit.check("run repository full_name exact", r.get("full_name") == repo, r.get("full_name"))
    audit.check("run repository id exact", r.get("id") == repo_id, r.get("id"))
    audit.check("run head_repository full_name exact", hr.get("full_name") == repo, hr.get("full_name"))
    audit.check("run head_repository id exact", hr.get("id") == repo_id, hr.get("id"))
    hc = run.get("head_commit") if isinstance(run.get("head_commit"), dict) else {}
    audit.check("run head_commit.id == expected commit", hc.get("id") == expected["commit"], hc.get("id"))
    audit.check("run head_commit.tree_id == expected tree", hc.get("tree_id") == expected["tree"], hc.get("tree_id"))


def validate_artifact_metadata(artifact, expected, audit):
    audit.check("artifact metadata required object", isinstance(artifact, dict), type(artifact).__name__)
    if not isinstance(artifact, dict):
        return
    wr = artifact.get("workflow_run")
    audit.check("artifact workflow_run is object not scalar", isinstance(wr, dict), type(wr).__name__)
    if isinstance(wr, dict):
        audit.check("artifact workflow_run.id == run_id", str(wr.get("id")) == str(expected["run_id"]), wr.get("id"))
        audit.check("artifact workflow_run.head_sha == expected commit", wr.get("head_sha") == expected["commit"], wr.get("head_sha"))
        audit.check("artifact workflow_run.head_branch == expected branch", wr.get("head_branch") == expected["branch"], wr.get("head_branch"))
        audit.check("artifact workflow_run.repository_id exact", wr.get("repository_id") == expected["repo_id"], wr.get("repository_id"))
        audit.check("artifact workflow_run.head_repository_id exact", wr.get("head_repository_id") == expected["repo_id"], wr.get("head_repository_id"))
    audit.check("artifact id exact", str(artifact.get("id")) == str(expected["artifact_id"]), artifact.get("id"))
    audit.check("artifact name exact", artifact.get("name") == expected["artifact_name"], artifact.get("name"))
    audit.check("artifact not expired", artifact.get("expired") is False, artifact.get("expired"))
    audit.check("artifact size exact frozen value", strict_int(artifact.get("size_in_bytes"), expected["artifact_size"]), artifact.get("size_in_bytes"))
    audit.check("artifact digest exact frozen outer digest", artifact.get("digest") == expected["artifact_digest"], artifact.get("digest"))
    audit.check("artifact digest is sha256 digest", bool(re.fullmatch(r"sha256:[0-9a-f]{64}", str(artifact.get("digest", "")))), artifact.get("digest"))
    audit.check("artifact outer digest distinct from inner archive sha", artifact.get("digest") != "sha256:" + str(expected["archive_sha256"]), artifact.get("digest"))
    bad_keys = [k for k in artifact.keys() if any(tok in str(k).lower() for tok in ("token", "signed", "authorization", "password", "location"))]
    audit.check("artifact metadata has no token/signed URL/location fields", not bad_keys, bad_keys)



class Audit:
    def __init__(self):
        self.checks = []
        self.errors = []

    def check(self, name, cond, detail=None):
        self.checks.append({"name": name, "ok": bool(cond), "detail": detail})
        if not cond:
            self.errors.append(name)


def real_request_body(step):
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


def validate_fixture(fixture, audit, label="fixture"):
    audit.check(label + " schema", fixture.get("schema") == "kh-fixture-manifest-v1", fixture.get("schema"))
    audit.check(label + " variant candidate", fixture.get("variant") == "candidate", fixture.get("variant"))
    audit.check(label + " username synthetic", fixture.get("username") == "khregression", fixture.get("username"))
    audit.check(label + " db_name isolated", fixture.get("db_name") == "newsblur_candidate", fixture.get("db_name"))
    for key in FIXTURE_STRING_KEYS:
        val = fixture.get(key)
        audit.check("%s string key %s" % (label, key), isinstance(val, str) and len(val.strip()) > 0, val)
    for key in FIXTURE_INT_KEYS:
        val = fixture.get(key)
        audit.check("%s int key %s" % (label, key), strict_int(val) and val >= 0, val)
    audit.check(label + " start/end range valid", strict_int(fixture.get("start")) and strict_int(fixture.get("end")) and fixture.get("end", 0) > fixture.get("start", 0), [fixture.get("start"), fixture.get("end")])
    audit.check(label + " highlight_count == 1", strict_int(fixture.get("highlight_count"), 1), fixture.get("highlight_count"))
    notes = [fixture.get(k) for k in ("initial_note", "note_a", "note_b", "note_c", "note_d")]
    audit.check(label + " notes distinct", len(set(notes)) == len(notes), notes)


def validate_behavior_result(result, fixture, audit, expected_base_url=None):
    """Finalizer-depth candidate result validation; nested second_save.outcome only."""
    audit.check("behavior schema", result.get("schema") == "kh-highlight-note-browser-v1", result.get("schema"))
    audit.check("behavior variant candidate", result.get("variant") == "candidate", result.get("variant"))
    audit.check("behavior expected outcome candidate_success", result.get("expected_second_save_outcome") == "candidate_success", result.get("expected_second_save_outcome"))
    audit.check("behavior status passed", result.get("status") == "passed", result.get("status"))
    audit.check("behavior failure is None", result.get("failure") is None, result.get("failure"))
    audit.check("behavior page_errors empty", result.get("page_errors") == [], result.get("page_errors"))
    audit.check("behavior rejects fictitious top-level second_save_outcome", "second_save_outcome" not in result, result.get("second_save_outcome"))
    if expected_base_url is not None:
        audit.check("behavior base_url matches expected isolated URL", result.get("base_url") == expected_base_url, result.get("base_url"))
    else:
        audit.check("behavior base_url loopback", isinstance(result.get("base_url"), str) and result.get("base_url", "").startswith("http://127.0.0.1:"), result.get("base_url"))

    checks = result.get("checks")
    audit.check("behavior checks non-empty list", isinstance(checks, list) and len(checks) > 0, len(checks) if isinstance(checks, list) else None)
    check_names = []
    if isinstance(checks, list):
        for idx, check in enumerate(checks):
            audit.check("behavior check[%s] ok" % idx, isinstance(check, dict) and isinstance(check.get("name"), str) and bool(check.get("name").strip()) and check.get("ok") is True, check if not (isinstance(check, dict) and check.get("ok") is True) else None)
            if isinstance(check, dict) and isinstance(check.get("name"), str):
                check_names.append(check.get("name"))
    required = REQUIRED_COMMON_CHECKS + REQUIRED_CANDIDATE_CHECKS
    missing = [name for name in required if name not in check_names]
    audit.check("behavior required named checks all present", not missing, missing)
    duplicates = [name for name in required if check_names.count(name) != 1]
    audit.check("behavior required named checks exactly once", not duplicates, duplicates)

    rf = result.get("fixture")
    audit.check("behavior result fixture object", isinstance(rf, dict), type(rf).__name__)
    if isinstance(rf, dict):
        for result_key, manifest_key in RESULT_FIXTURE_MAP.items():
            audit.check("behavior fixture %s matches manifest" % result_key, result_key in rf and rf.get(result_key) == fixture.get(manifest_key), [rf.get(result_key), fixture.get(manifest_key)])

    def get_real_body(step, label, expected_note, expected_version):
        body, error = real_request_body(step)
        audit.check(label + " real request shape", error is None, error)
        if error is None:
            for body_error in real_update_body_errors(body, fixture, expected_note, expected_version):
                audit.check(label + " body " + body_error, False, None)
        return body

    first = dig(result, "scenario1.first_save", {})
    first_body = get_real_body(first, "first_save", fixture.get("note_a"), fixture.get("initial_updated_at"))
    audit.check("first save HTTP 200 + business code 1", strict_int(dig(first, "response.status"), 200) and strict_int(dig(first, "response.body.code"), 1), [dig(first, "response.status"), dig(first, "response.body.code")])
    first_hl = None
    for item in dig(first, "response.body.highlights", []) or []:
        if isinstance(item, dict) and item.get("id") == fixture.get("highlight_id"):
            first_hl = item
            break
    audit.check("first save response target/note A", first_hl is not None and first_hl.get("note") == fixture.get("note_a"), first_hl)
    first_version = first_hl.get("updated_at") if isinstance(first_hl, dict) else None
    audit.check("first save produced new server version", isinstance(first_version, str) and first_version not in ("", fixture.get("initial_updated_at")), first_version)
    audit.check("first save success feedback", dig(first, "feedback.text") == SUCCESS_MESSAGE and dig(first, "feedback.is_error") is False, dig(first, "feedback"))
    audit.check("first save readback", dig(first, "readback.note") == fixture.get("note_a") and dig(first, "readback.updated_at") == first_version, dig(first, "readback"))

    second = dig(result, "scenario1.second_save", {})
    audit.check("nested second_save outcome candidate_success", dig(second, "outcome") == "candidate_success", dig(second, "outcome"))
    audit.check("nested second_save fresh feedback", dig(second, "feedback.fresh_node") is True and dig(second, "feedback.previous_node_removed") is True, dig(second, "feedback"))
    second_body = get_real_body(second, "candidate second_save", fixture.get("note_b"), first_version)
    audit.check("candidate second response HTTP 200 + code 1 + no conflict", strict_int(dig(second, "response.status"), 200) and strict_int(dig(second, "response.body.code"), 1) and dig(second, "response.body.conflict") is not True, [dig(second, "response.status"), dig(second, "response.body.code"), dig(second, "response.body.conflict")])
    second_hl = None
    for item in dig(second, "response.body.highlights", []) or []:
        if isinstance(item, dict) and item.get("id") == fixture.get("highlight_id"):
            second_hl = item
            break
    second_version = second_hl.get("updated_at") if isinstance(second_hl, dict) else None
    audit.check("candidate second response target/note B", second_hl is not None and second_hl.get("note") == fixture.get("note_b"), second_hl)
    audit.check("candidate second server version changed", isinstance(second_version, str) and second_version not in ("", first_version), second_version)
    audit.check("candidate second success feedback", dig(second, "feedback.text") == SUCCESS_MESSAGE and dig(second, "feedback.is_error") is False, dig(second, "feedback"))
    audit.check("candidate second readback", dig(second, "readback.note") == fixture.get("note_b") and dig(second, "readback.updated_at") == second_version, dig(second, "readback"))
    audit.check("candidate reload shows B/version", dig(result, "scenario1.after_reload.note") == fixture.get("note_b") and dig(result, "scenario1.after_reload.page_memory_updated_at") == second_version, dig(result, "scenario1.after_reload"))

    other = dig(result, "scenario2.other_page_save", {})
    other_body = get_real_body(other, "other_page_save", fixture.get("note_c"), second_version)
    audit.check("other page HTTP 200 + code 1", strict_int(dig(other, "response.status"), 200) and strict_int(dig(other, "response.body.code"), 1), [dig(other, "response.status"), dig(other, "response.body.code")])
    other_hl = None
    for item in dig(other, "response.body.highlights", []) or []:
        if isinstance(item, dict) and item.get("id") == fixture.get("highlight_id"):
            other_hl = item
            break
    other_version = other_hl.get("updated_at") if isinstance(other_hl, dict) else None
    audit.check("other page target/note C", other_hl is not None and other_hl.get("note") == fixture.get("note_c"), other_hl)
    audit.check("other page new version", isinstance(other_version, str) and other_version not in ("", second_version), other_version)
    audit.check("other page success feedback", dig(other, "feedback.text") == SUCCESS_MESSAGE and dig(other, "feedback.is_error") is False, dig(other, "feedback"))
    audit.check("other page readback C", dig(other, "readback.note") == fixture.get("note_c") and dig(other, "readback.updated_at") == other_version, dig(other, "readback"))

    stale = dig(result, "scenario2.stale_page_save", {})
    stale_body = get_real_body(stale, "stale_page_save", fixture.get("note_d"), second_version)
    audit.check("old page request keeps stale loaded version", isinstance(stale_body, dict) and stale_body.get("expected_updated_at") != other_version, stale_body)
    audit.check("old page exact conflict response", strict_int(dig(stale, "response.status"), 200) and strict_int(dig(stale, "response.body.code"), -1) and dig(stale, "response.body.conflict") is True and dig(stale, "response.body.message") == CONFLICT_MESSAGE, [dig(stale, "response.status"), dig(stale, "response.body.code"), dig(stale, "response.body.conflict"), dig(stale, "response.body.message")])
    audit.check("old page conflict feedback", dig(stale, "feedback.text") == CONFLICT_MESSAGE and dig(stale, "feedback.is_error") is True, dig(stale, "feedback"))
    audit.check("old page readback still C/other version", dig(stale, "readback.note") == fixture.get("note_c") and dig(stale, "readback.updated_at") == other_version, dig(stale, "readback"))
    audit.check("private export verification", strict_int(dig(result, "scenario2.export.status"), 200) and dig(result, "scenario2.export.contains_note_c") is True and dig(result, "scenario2.export.contains_article_note") is True and dig(result, "scenario2.export.contains_note_d") is False, dig(result, "scenario2.export"))
    audit.check("private export attachment", "attachment" in str(dig(result, "scenario2.export.content_disposition", "")).lower(), dig(result, "scenario2.export.content_disposition"))
    audit.check("final reload shows C", dig(result, "scenario2.final_reload.note") == fixture.get("note_c") and dig(result, "scenario2.final_reload.page_memory_note") == fixture.get("note_c"), dig(result, "scenario2.final_reload"))

    compat = result.get("compatibility") or {}
    audit.check("compatibility status passed", compat.get("status") == "passed", compat.get("status"))
    rows = compat.get("checks") if isinstance(compat.get("checks"), list) else []
    by_name = {}
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("name"), str):
            audit.check("compatibility row well-formed", False, row)
            continue
        audit.check("compatibility row %s no duplicate" % row.get("name"), row.get("name") not in by_name, row.get("name"))
        by_name[row.get("name")] = row.get("result", {})
        audit.check("compatibility row %s ok true" % row.get("name"), row.get("ok") is True, row.get("ok"))
        audit.check("compatibility row %s fresh success feedback" % row.get("name"), isinstance(row.get("result"), dict) and dig(row, "result.feedback.fresh_node") is True and dig(row, "result.feedback.previous_node_removed") is True and dig(row, "result.feedback.text") == SUCCESS_MESSAGE and dig(row, "result.feedback.is_error") is False, dig(row, "result.feedback"))
    audit.check("compatibility names exact order", list(by_name.keys()) == R2_COMPAT_NAMES, list(by_name.keys()))
    for name in R2_COMPAT_NAMES:
        audit.check("compatibility has %s" % name, name in by_name, name)
    prereq = compat.get("prerequisite") or {}
    receipt = prereq.get("verified_c_receipt") or {}
    server_current = prereq.get("server_current") or {}
    page_loaded = prereq.get("page_loaded") or {}
    after_synthetic = compat.get("server_after_synthetic") or {}
    audit.check("compat prerequisite C receipt exact", strict_int(receipt.get("status"), 200) and strict_int(receipt.get("code"), 1) and receipt.get("target_id") == fixture.get("highlight_id") and receipt.get("note") == fixture.get("note_c") and receipt.get("updated_at") == other_version and receipt.get("previous_version") == second_version and receipt.get("request_expected_updated_at") == second_version, receipt)
    audit.check("compat prerequisite server current C", server_current.get("id") == fixture.get("highlight_id") and server_current.get("note") == fixture.get("note_c") and server_current.get("updated_at") == other_version, server_current)
    audit.check("compat prerequisite page loaded C", page_loaded.get("path") == "/saved/knowledge" and strict_int(page_loaded.get("item_count"), 1) and strict_int(page_loaded.get("highlight_block_count"), 1) and page_loaded.get("id") == fixture.get("highlight_id") and page_loaded.get("note") == fixture.get("note_c") and page_loaded.get("updated_at") == other_version and page_loaded.get("textarea_note") == fixture.get("note_c") and page_loaded.get("item_note") == fixture.get("article_note") and page_loaded.get("tags") == [fixture.get("tag")] and strict_int(page_loaded.get("highlight_count"), 1), page_loaded)
    audit.check("compat server after synthetic unchanged C", after_synthetic.get("id") == fixture.get("highlight_id") and after_synthetic.get("note") == fixture.get("note_c") and after_synthetic.get("updated_at") == other_version, after_synthetic)

    for name in R2_COMPAT_NAMES:
        spec = COMPAT_CASES[name]
        row = by_name.get(name)
        prefix = "compat %s: " % name
        audit.check(prefix + "internal name", isinstance(row, dict) and row.get("name") == spec["internal_name"], row.get("name") if isinstance(row, dict) else row)
        old_state = row.get("old_state") if isinstance(row, dict) else None
        expected_old_id = fixture.get("highlight_id") if spec["old_id_defined"] else None
        audit.check(prefix + "old_state exact", isinstance(old_state, dict) and old_state.get("delete_id") is spec["old_delete_id"] and old_state.get("id_defined") is spec["old_id_defined"] and old_state.get("id") == expected_old_id and old_state.get("note") == spec["old_note"] and old_state.get("updated_at") == spec["old_updated_at"] and old_state.get("updated_at_defined") is True and old_state.get("same_object_as_block") is True, old_state)
        req, req_error = synthetic_request_body(row)
        expected_keys = {"action", "story_hash", "note", "expected_updated_at"}
        if spec["request_id_present"]:
            expected_keys.add("id")
        audit.check(prefix + "request shape", req_error is None and isinstance(req, dict) and set(req.keys()) == expected_keys, req_error or (sorted(req.keys()) if isinstance(req, dict) else req))
        if isinstance(req, dict):
            audit.check(prefix + "request action", req.get("action") == "update", req.get("action"))
            audit.check(prefix + "request story_hash", req.get("story_hash") == fixture.get("story_hash"), req.get("story_hash"))
            audit.check(prefix + "request note", req.get("note") == spec["local_note"], req.get("note"))
            audit.check(prefix + "request prior version", req.get("expected_updated_at") == spec["old_updated_at"], req.get("expected_updated_at"))
            if spec["request_id_present"]:
                audit.check(prefix + "request id", req.get("id") == fixture.get("highlight_id"), req.get("id"))
            else:
                audit.check(prefix + "request omits id", "id" not in req, req.get("id"))
        payload = row.get("fulfilled_response") if isinstance(row, dict) else None
        audit.check(prefix + "fulfilled_response code 1", isinstance(payload, dict) and strict_int(payload.get("code"), 1), payload)
        hl_rows = payload.get("highlights") if isinstance(payload, dict) else None
        audit.check(prefix + "fulfilled_response highlights list", isinstance(hl_rows, list), hl_rows)
        if isinstance(hl_rows, list):
            if name == "duplicate_id_first_match":
                audit.check(prefix + "duplicate payload exact", len(hl_rows) == 2 and hl_rows[0].get("id") == fixture.get("highlight_id") and hl_rows[0].get("note") == "KH_SYNTHETIC_FIRST" and hl_rows[0].get("updated_at") == "2031-01-01T00:00:00" and hl_rows[1].get("id") == fixture.get("highlight_id") and "note" not in hl_rows[1] and "updated_at" not in hl_rows[1], hl_rows)
            elif name == "target_without_version_preserves_prior":
                audit.check(prefix + "missing-version payload exact", len(hl_rows) == 1 and hl_rows[0].get("id") == fixture.get("highlight_id") and hl_rows[0].get("note") == "KH_SYNTHETIC_NO_VERSION" and "updated_at" not in hl_rows[0], hl_rows)
            elif name == "target_absent_preserves_prior":
                audit.check(prefix + "missing-target payload exact", len(hl_rows) == 1 and hl_rows[0].get("id") == "other-highlight-id" and hl_rows[0].get("note") == "KH_SYNTHETIC_OTHER" and hl_rows[0].get("updated_at") == "2032-01-01T00:00:00", hl_rows)
            elif name == "valid_single_target_syncs":
                audit.check(prefix + "valid-single payload exact", len(hl_rows) == 1 and hl_rows[0].get("id") == fixture.get("highlight_id") and hl_rows[0].get("note") == "KH_SYNTHETIC_GOOD" and hl_rows[0].get("updated_at") == "2034-01-01T00:00:00", hl_rows)
            else:
                audit.check(prefix + "missing-current-ID payload exact", len(hl_rows) == 1 and "id" not in hl_rows[0] and hl_rows[0].get("note") == "KH_SYNTHETIC_IDLESS" and hl_rows[0].get("updated_at") == "2033-01-01T00:00:00", hl_rows)
        audit.check(prefix + "response status 200", strict_int(row.get("response_status") if isinstance(row, dict) else None, 200), row.get("response_status") if isinstance(row, dict) else None)
        memory = row.get("memory") if isinstance(row, dict) else None
        expected_mem_id = fixture.get("highlight_id") if spec["memory_id"] == "fixture" else spec["memory_id"]
        audit.check(prefix + "memory exact", isinstance(memory, dict) and memory.get("id_defined") is spec["memory_id_defined"] and memory.get("id") == expected_mem_id and memory.get("note") == spec["memory_note"] and memory.get("updated_at") == spec["memory_updated_at"] and memory.get("updated_at_defined") is True and memory.get("same_object_as_block") is True, memory)


def validate_resource_receipt(resource_receipt, base_dir, binding, manifest, expected_base_url, expected_static_url_prefix, expected_pwa_cache_version, image_settings, audit):
    audit.check("resource receipt schema", resource_receipt.get("schema") == "kh-image-resource-receipt-v1", resource_receipt.get("schema"))
    audit.check("resource receipt status passed", resource_receipt.get("status") == "passed", resource_receipt.get("status"))
    audit.check("resource receipt execution_mode real_browser", resource_receipt.get("execution_mode") == "real_browser", resource_receipt.get("execution_mode"))
    audit.check("resource receipt failure is None", resource_receipt.get("failure") is None, resource_receipt.get("failure"))
    for key, expected in binding.items():
        audit.check("resource receipt binding %s" % key, resource_receipt.get(key) == expected, [resource_receipt.get(key), expected])
    audit.check("resource receipt base_url", resource_receipt.get("base_url") == expected_base_url, resource_receipt.get("base_url"))
    audit.check("resource receipt capture service worker policy block", resource_receipt.get("capture_service_worker_policy") == "block", resource_receipt.get("capture_service_worker_policy"))
    for key in (
        "context_service_worker_controlled_before",
        "context_service_worker_controlled_after_load",
        "context_service_worker_controlled_after_requests",
    ):
        audit.check("resource receipt %s is false" % key, resource_receipt.get(key) is False, resource_receipt.get(key))
    resources = resource_receipt.get("resources")
    audit.check("resource receipt resources list", isinstance(resources, list) and len(resources) == 3, len(resources) if isinstance(resources, list) else None)
    by_kind = {}
    receipt_dir = pathlib.Path(resource_receipt.get("_path", base_dir)).parent
    expected_acq = {
        "staticfiles_manifest": "explicit_same_origin_get",
        "common_bundle": "page_natural_response",
        "service_worker": "explicit_same_origin_get",
    }
    if isinstance(resources, list):
        for item in resources:
            if not isinstance(item, dict) or not isinstance(item.get("kind"), str):
                audit.check("resource entry well-formed", False, item)
                continue
            kind = item.get("kind")
            audit.check("resource kind allowed and unique: %s" % kind, kind in ("staticfiles_manifest", "common_bundle", "service_worker") and kind not in by_kind, kind)
            audit.check("resource %s acquisition exact" % kind, item.get("acquisition") == expected_acq.get(kind), [item.get("acquisition"), expected_acq.get(kind)])
            audit.check("resource %s from_service_worker false" % kind, item.get("from_service_worker") is False, item.get("from_service_worker"))
            body_file = item.get("body_file")
            safe = isinstance(body_file, str) and body_file and not body_file.startswith("/") and ".." not in body_file.split("/")
            audit.check("resource %s body_file safe relative" % kind, safe, body_file)
            if not safe:
                continue
            body_path = (receipt_dir / body_file).resolve()
            try:
                body_path.relative_to(receipt_dir.resolve())
            except ValueError:
                audit.check("resource %s body_file inside receipt dir" % kind, False, body_file)
                continue
            audit.check("resource %s body file exists" % kind, body_path.is_file(), body_file)
            if not body_path.is_file():
                continue
            data = body_path.read_bytes()
            limit = RESOURCE_LIMITS["common"] if kind == "common_bundle" else (RESOURCE_LIMITS["service_worker"] if kind == "service_worker" else RESOURCE_LIMITS["staticfiles"])
            audit.check("resource %s bytes bounded" % kind, 0 < len(data) <= limit, len(data))
            audit.check("resource %s receipt bytes == body bytes" % kind, strict_int(item.get("bytes"), len(data)), [item.get("bytes"), len(data)])
            computed = sha256_bytes(data)
            audit.check("resource %s receipt sha256 == body sha256" % kind, item.get("sha256") == computed, [item.get("sha256"), computed])
            audit.check("resource %s status 200" % kind, strict_int(item.get("status"), 200), item.get("status"))
            audit.check("resource %s url_path is pathname only" % kind, isinstance(item.get("url_path"), str) and item.get("url_path", "").startswith("/") and "?" not in item.get("url_path", "") and "://" not in item.get("url_path", ""), item.get("url_path"))
            audit.check("resource %s no headers/cookies fields" % kind, not any(k in item for k in ("headers", "request_headers", "cookies", "authorization", "set_cookie")), sorted(item.keys()))
            by_kind[kind] = {"data": data, "item": item}
    audit.check("resource kinds exact set", set(by_kind.keys()) == {"staticfiles_manifest", "common_bundle", "service_worker"}, sorted(by_kind.keys()))
    if set(by_kind.keys()) != {"staticfiles_manifest", "common_bundle", "service_worker"}:
        return None, None, None
    static_bytes = by_kind["staticfiles_manifest"]["data"]
    static_sha = sha256_bytes(static_bytes)
    audit.check("served staticfiles.json sha256 == manifest staticfiles_manifest_sha256", static_sha == manifest.get("staticfiles_manifest_sha256"), static_sha)
    try:
        static_doc = json.loads(static_bytes.decode("utf-8"))
        paths = static_doc.get("paths") if isinstance(static_doc, dict) else None
        audit.check("served staticfiles.json paths object", isinstance(paths, dict) and bool(paths), type(paths).__name__)
    except Exception as exc:  # noqa: BLE001
        paths = None
        audit.check("served staticfiles.json parses", False, str(exc))
    if not isinstance(paths, dict):
        return None, None, None
    audit.check("served staticfiles paths contains PWA precache assets", all(k in paths for k in PWA_PRECACHE_ASSETS), sorted(paths)[:10])
    mapped = paths.get("js/common.js")
    audit.check("manifest maps js/common.js to fingerprinted js/common.<12hex>.js", isinstance(mapped, str) and bool(re.fullmatch(r"js/common\.[0-9a-f]{12}\.js", mapped)), mapped)
    expected_static_prefix = expected_static_url_prefix.rstrip("/")
    expected_staticfiles_path = expected_static_prefix + "/staticfiles.json"
    expected_common_path = expected_static_prefix + "/" + mapped if isinstance(mapped, str) else None
    audit.check("resource staticfiles url_path exact", by_kind["staticfiles_manifest"]["item"].get("url_path") == expected_staticfiles_path, [by_kind["staticfiles_manifest"]["item"].get("url_path"), expected_staticfiles_path])
    audit.check("resource common url_path equals manifest-resolved fingerprinted path", by_kind["common_bundle"]["item"].get("url_path") == expected_common_path, [by_kind["common_bundle"]["item"].get("url_path"), expected_common_path])
    audit.check("resource service worker url_path exact", by_kind["service_worker"]["item"].get("url_path") == "/service-worker.js", by_kind["service_worker"]["item"].get("url_path"))

    audit.check("image settings DEBUG_ASSETS false", image_settings.get("DEBUG_ASSETS") is False, image_settings.get("DEBUG_ASSETS"))
    audit.check("image settings STATIC_URL matches frozen expected", image_settings.get("STATIC_URL") == expected_static_url_prefix, [image_settings.get("STATIC_URL"), expected_static_url_prefix])
    audit.check("image settings PWA_CACHE_VERSION matches frozen expected", image_settings.get("PWA_CACHE_VERSION") == expected_pwa_cache_version, [image_settings.get("PWA_CACHE_VERSION"), expected_pwa_cache_version])
    derived = derive_cache_version(expected_static_url_prefix, paths, expected_pwa_cache_version)
    sw_text = by_kind["service_worker"]["data"].decode("utf-8", "replace")
    cache_names = re.findall(r'const\s+CACHE_NAME\s*=\s*"([^"]+)"', sw_text)
    audit.check("service worker CACHE_NAME exact full cache_version", cache_names == ["newsblur-shell-" + derived], cache_names)
    v_values = re.findall(r"\?v=([0-9A-Za-z._-]+)", sw_text)
    audit.check("service worker precache cache_version exact", bool(v_values) and set(v_values) == {derived}, v_values)
    for key in PWA_PRECACHE_ASSETS:
        url = expected_static_prefix + "/" + paths.get(key, "")
        if key == "css/pwa-offline.css":
            audit.check("service worker precache %s exact" % key, '"' + url + "?v=" + derived + '"' in sw_text, url)
        else:
            audit.check("service worker precache %s exact" % key, '"' + url + '"' in sw_text, url)
    version_like = re.findall(r"newsblur-shell-([0-9A-Za-z][0-9A-Za-z._-]*)", sw_text)
    audit.check("service worker version-like cache names all equal derived (prefix literal indexOf allowed)", bool(version_like) and set(version_like) == {derived}, version_like)
    audit.check("service worker actual template prefix indexOf accepted", 'newsblur-shell-' in sw_text and not re.search(r"newsblur-shell-[0-9A-Za-z][0-9A-Za-z._-]*", sw_text.replace("newsblur-shell-" + derived, "")), None)
    return static_bytes, by_kind["common_bundle"]["data"], derived


def verify_chain(data, base_dir, expected_static_cli=None):
    audit = Audit()
    manifest = data["manifest"]
    expected_commit = data["expected_commit"]
    expected_tree = data["expected_tree"]
    expected_run_id = str(data["expected_run_id"])
    expected_run_number = str(data["expected_run_number"])
    expected_run_attempt = str(data.get("expected_run_attempt", "1"))
    expected_branch = data.get("expected_branch", "main")
    expected_repo = data.get("expected_repo", "DaDaDa12138/Rssnews")
    expected_repo_id = data.get("expected_repo_id", 1461060992)
    expected_version = data.get("expected_version", "0.58.0-rc.1")
    expected_arch = data.get("expected_arch", "amd64")
    expected_os = data.get("expected_os", "linux")
    expected_static_url_prefix = data.get("expected_static_url_prefix", "/static/")
    expected_pwa_cache_version = data.get("expected_pwa_cache_version", "2026-11-05-1")
    expected_base_url = data.get("expected_base_url", "http://127.0.0.1:18091")
    frozen_expected_static = data.get("expected_static_manifest_sha256")
    frozen_static_valid = isinstance(frozen_expected_static, str) and bool(re.fullmatch(r"[0-9a-f]{64}", frozen_expected_static))
    audit.check("expected_static_manifest_sha256 is bare 64-hex", frozen_static_valid, frozen_expected_static)
    effective_expected_static = frozen_expected_static if frozen_static_valid else None
    if expected_static_cli is not None:
        cli_static_valid = isinstance(expected_static_cli, str) and bool(re.fullmatch(r"[0-9a-f]{64}", expected_static_cli))
        audit.check("CLI expected_static_manifest_sha256 is bare 64-hex", cli_static_valid, expected_static_cli)
        audit.check("chain input expected_static_manifest_sha256 == CLI frozen expected", frozen_expected_static == expected_static_cli, [frozen_expected_static, expected_static_cli])
        effective_expected_static = expected_static_cli if cli_static_valid else None
    image_tag = manifest.get("image", "")
    expected_tag = f"rssnews/web:{expected_commit}-ci-{expected_run_number}"
    tag_suffix = expected_tag.split(":", 1)[1]

    audit.check("manifest commit exact", manifest.get("commit") == expected_commit, manifest.get("commit"))
    audit.check("manifest tree exact", manifest.get("tree") == expected_tree, manifest.get("tree"))
    audit.check("manifest app_version exact", manifest.get("app_version") == expected_version, manifest.get("app_version"))
    audit.check("manifest workflow_run == GitHub run_id", str(manifest.get("workflow_run")) == expected_run_id, {"manifest": manifest.get("workflow_run"), "run_id": expected_run_id})
    audit.check("image tag uses GitHub run_number not run_id", image_tag == expected_tag, {"image": image_tag, "expected": expected_tag, "run_id": expected_run_id, "run_number": expected_run_number})
    audit.check("run_id and run_number independently distinct in fixture", expected_run_id != expected_run_number, [expected_run_id, expected_run_number])
    audit.check("manifest platform amd64/linux", manifest.get("architecture") == expected_arch and manifest.get("os") == expected_os, [manifest.get("architecture"), manifest.get("os")])
    audit.check("manifest image_id is sha256 digest", bool(re.fullmatch(r"sha256:[0-9a-f]{64}", manifest.get("image_id", ""))), manifest.get("image_id"))
    audit.check("manifest docker_inspect_id is sha256 digest", bool(re.fullmatch(r"sha256:[0-9a-f]{64}", manifest.get("docker_inspect_id", ""))), manifest.get("docker_inspect_id"))
    audit.check("manifest archive_sha256 is bare 64-hex", bool(re.fullmatch(r"[0-9a-f]{64}", str(manifest.get("archive_sha256", "")))), manifest.get("archive_sha256"))
    audit.check("manifest staticfiles_manifest_sha256 is bare 64-hex", bool(re.fullmatch(r"[0-9a-f]{64}", str(manifest.get("staticfiles_manifest_sha256", "")))), manifest.get("staticfiles_manifest_sha256"))
    audit.check("manifest staticfiles_manifest_sha256 == frozen expected static manifest sha", effective_expected_static is not None and manifest.get("staticfiles_manifest_sha256") == effective_expected_static, [manifest.get("staticfiles_manifest_sha256"), effective_expected_static])
    if data.get("expected_archive_sha256"):
        audit.check("expected archive_sha256 is bare 64-hex", bool(re.fullmatch(r"[0-9a-f]{64}", str(data["expected_archive_sha256"]))), None)
    audit.check("manifest manifest_digest local archive marker", manifest.get("manifest_digest") == "N/A (local docker archive; no registry manifest)", manifest.get("manifest_digest"))
    if data.get("expected_config_id"):
        audit.check("manifest image_id == frozen expected config id", manifest.get("image_id") == data["expected_config_id"], manifest.get("image_id"))
    if data.get("expected_build_inspect_id"):
        audit.check("manifest docker_inspect_id == frozen expected build inspect id", manifest.get("docker_inspect_id") == data["expected_build_inspect_id"], manifest.get("docker_inspect_id"))
    if data.get("expected_archive_sha256"):
        audit.check("manifest archive_sha256 == frozen expected archive sha", manifest.get("archive_sha256") == data["expected_archive_sha256"], manifest.get("archive_sha256"))

    expected_meta = {
        "repo": expected_repo, "repo_id": expected_repo_id,
        "run_id": expected_run_id, "run_number": expected_run_number, "run_attempt": expected_run_attempt,
        "branch": expected_branch, "commit": expected_commit, "tree": expected_tree,
        "artifact_id": data.get("expected_artifact_id"),
        "artifact_name": data.get("expected_artifact_name") or ("rssnews-web-" + tag_suffix),
        "artifact_size": data.get("expected_artifact_size"),
        "artifact_digest": data.get("expected_artifact_digest"),
        "archive_sha256": data.get("expected_archive_sha256") or manifest.get("archive_sha256"),
    }
    validate_run_metadata(data.get("run"), expected_meta, audit)
    validate_artifact_metadata(data.get("artifact"), expected_meta, audit)

    outer_info = {}
    if data.get("outer_zip_path"):
        outer_info = inspect_outer_zip(base_dir / data["outer_zip_path"], tag_suffix, audit)
        audit.check("outer ZIP size == artifact size_in_bytes", outer_info.get("outer_size") == data["artifact"].get("size_in_bytes") if isinstance(data.get("artifact"), dict) else False, outer_info.get("outer_size"))
        audit.check("outer ZIP size == frozen expected artifact size", outer_info.get("outer_size") == expected_meta["artifact_size"], outer_info.get("outer_size"))
        audit.check("outer ZIP SHA-256 == artifact digest without prefix", "sha256:" + str(outer_info.get("outer_sha256")) == (data.get("artifact") or {}).get("digest"), outer_info.get("outer_sha256"))
        audit.check("outer ZIP SHA-256 == frozen expected outer digest", "sha256:" + str(outer_info.get("outer_sha256")) == expected_meta["artifact_digest"], outer_info.get("outer_sha256"))
        audit.check("outer ZIP build-manifest.json equals chain build-manifest", outer_info.get("build_manifest") == manifest, None)
        audit.check("outer ZIP build-manifest bytes staticfiles sha == frozen expected", (outer_info.get("build_manifest") or {}).get("staticfiles_manifest_sha256") == effective_expected_static, (outer_info.get("build_manifest") or {}).get("staticfiles_manifest_sha256"))
        expected_sums = "%s  %s\n" % (manifest.get("archive_sha256"), outer_info.get("expected_inner_name"))
        audit.check("outer ZIP SHA256SUMS exact single inner line", outer_info.get("sums_text") == expected_sums, outer_info.get("sums_text"))
        audit.check("outer ZIP inner member SHA-256 == build-manifest archive_sha256", outer_info.get("inner_member_sha256") == manifest.get("archive_sha256"), outer_info.get("inner_member_sha256"))
    else:
        audit.check("outer ZIP path provided", False, "missing outer_zip_path")

    archive_path = data.get("archive_path")
    archive_info = {}
    if archive_path:
        audit.check("extracted inner archive exists", (base_dir / archive_path).is_file(), archive_path)
        if (base_dir / archive_path).is_file():
            audit.check("extracted inner archive sha256 == outer ZIP inner member sha256", sha256_file(base_dir / archive_path) == outer_info.get("inner_member_sha256"), sha256_file(base_dir / archive_path))
        archive_info = inspect_archive(base_dir / archive_path, expected_tag, manifest.get("image_id"), manifest.get("docker_inspect_id"), expected_arch, expected_os, audit)
        audit.check("archive sha256 == manifest archive_sha256", archive_info.get("archive_sha256") == manifest.get("archive_sha256"), archive_info.get("archive_sha256"))
        if data.get("expected_archive_sha256"):
            audit.check("archive sha256 == frozen expected archive sha", archive_info.get("archive_sha256") == data["expected_archive_sha256"], archive_info.get("archive_sha256"))
    else:
        audit.check("archive path provided", False, "missing archive")

    loaded_id = data.get("loaded_image_id")
    container_image_id = data.get("container_image_id")
    allow_config_load = bool(data.get("allow_loaded_id_equals_config_digest", False))
    if loaded_id == manifest.get("docker_inspect_id"):
        load_mode = "build_inspect_id"
        audit.check("loaded image ID == build manifest docker_inspect_id", True, loaded_id)
    elif allow_config_load and loaded_id == manifest.get("image_id"):
        load_mode = "config_digest_explicitly_allowed"
        audit.check("loaded image ID == manifest image_id with explicit config-store allowance", True, loaded_id)
    else:
        load_mode = "mismatch"
        audit.check("loaded image ID matches build inspect ID or explicitly allowed config digest", False, {"loaded": loaded_id, "docker_inspect_id": manifest.get("docker_inspect_id"), "image_id": manifest.get("image_id")})
    audit.check("container .Image == actual loaded image ID", container_image_id == loaded_id, [container_image_id, loaded_id])

    labels = data.get("labels") if isinstance(data.get("labels"), dict) else {}
    env = data.get("env") if isinstance(data.get("env"), dict) else {}
    config_labels = archive_info.get("config_labels") if isinstance(archive_info.get("config_labels"), dict) else {}
    config_env = archive_info.get("config_env") if isinstance(archive_info.get("config_env"), dict) else {}
    audit.check("external labels match archive Config labels (full dict, key-only detail)", bool(labels) and labels == config_labels, dict_diff_summary(labels, config_labels))
    audit.check("external env match archive Config Env (full dict, key-only detail)", bool(env) and env == config_env, dict_diff_summary(env, config_env))
    audit.check("label revision == expected commit", labels.get("org.opencontainers.image.revision") == expected_commit and config_labels.get("org.opencontainers.image.revision") == expected_commit, labels.get("org.opencontainers.image.revision"))
    audit.check("label version == expected version", labels.get("org.opencontainers.image.version") == expected_version and config_labels.get("org.opencontainers.image.version") == expected_version, labels.get("org.opencontainers.image.version"))
    audit.check("label tag == expected image tag suffix", labels.get("org.opencontainers.image.tag") == tag_suffix and config_labels.get("org.opencontainers.image.tag") == tag_suffix, labels.get("org.opencontainers.image.tag"))
    audit.check("container ENV RUNTIME_COMMIT == expected commit", env.get("RUNTIME_COMMIT") == expected_commit and config_env.get("RUNTIME_COMMIT") == expected_commit, env.get("RUNTIME_COMMIT"))
    audit.check("container ENV APP_VERSION == expected version", env.get("APP_VERSION") == expected_version and config_env.get("APP_VERSION") == expected_version, env.get("APP_VERSION"))

    build_info = data.get("build_info") if isinstance(data.get("build_info"), dict) else {}
    audit.check("build-info runtime_commit == expected commit", build_info.get("runtime_commit") == expected_commit, build_info.get("runtime_commit"))
    audit.check("build-info app_version == expected version", build_info.get("app_version") == expected_version, build_info.get("app_version"))
    audit.check("build-info static_manifest_sha256 == manifest staticfiles_manifest_sha256", build_info.get("static_manifest_sha256") == manifest.get("staticfiles_manifest_sha256"), build_info.get("static_manifest_sha256"))
    audit.check("build-info static_manifest_sha256 == frozen expected static manifest sha", effective_expected_static is not None and build_info.get("static_manifest_sha256") == effective_expected_static, [build_info.get("static_manifest_sha256"), effective_expected_static])

    container_static = base_dir / data["container_staticfiles_path"] if data.get("container_staticfiles_path") else None
    container_common = base_dir / data["container_common_path"] if data.get("container_common_path") else None
    audit.check("container staticfiles.json provided", bool(container_static and container_static.is_file()), data.get("container_staticfiles_path"))
    audit.check("container common bundle provided", bool(container_common and container_common.is_file()), data.get("container_common_path"))
    container_static_bytes = container_static.read_bytes() if container_static and container_static.is_file() else b""
    container_common_bytes = container_common.read_bytes() if container_common and container_common.is_file() else b""
    audit.check("container staticfiles.json sha256 == manifest staticfiles_manifest_sha256", sha256_bytes(container_static_bytes) == manifest.get("staticfiles_manifest_sha256"), sha256_bytes(container_static_bytes))
    audit.check("container staticfiles.json sha256 == frozen expected static manifest sha", effective_expected_static is not None and sha256_bytes(container_static_bytes) == effective_expected_static, [sha256_bytes(container_static_bytes), effective_expected_static])

    image_settings = data.get("image_settings") if isinstance(data.get("image_settings"), dict) else {}
    resource_receipt_path = data.get("resource_receipt_path")
    derived_cache = ""
    if resource_receipt_path:
        rr_path = (base_dir / resource_receipt_path).resolve()
        audit.check("resource receipt file exists", rr_path.is_file(), resource_receipt_path)
        if rr_path.is_file():
            rr = load_json(rr_path)
            rr["_path"] = str(rr_path)
            binding = {
                "commit": expected_commit,
                "tree": expected_tree,
                "archive_sha256": manifest.get("archive_sha256"),
                "config_image_id": manifest.get("image_id"),
                "build_inspect_id": manifest.get("docker_inspect_id"),
                "loaded_image_id": loaded_id,
                "container_image_id": container_image_id,
            }
            served_static, served_common, derived_cache = validate_resource_receipt(
                rr, base_dir, binding, manifest, expected_base_url, expected_static_url_prefix,
                expected_pwa_cache_version, image_settings, audit
            )
            if served_static is not None:
                audit.check("served staticfiles.json bytes == container staticfiles.json bytes", served_static == container_static_bytes, {"served": sha256_bytes(served_static), "container": sha256_bytes(container_static_bytes)})
            if served_common is not None:
                audit.check("served common bundle sha256 == container common bundle sha256", sha256_bytes(served_common) == sha256_bytes(container_common_bytes), {"served": sha256_bytes(served_common), "container": sha256_bytes(container_common_bytes)})
    else:
        audit.check("resource receipt path provided", False, "missing resource_receipt_path")

    behavior_receipt_path = data.get("behavior_receipt_path")
    if behavior_receipt_path:
        br_path = (base_dir / behavior_receipt_path).resolve()
        audit.check("behavior receipt file exists", br_path.is_file(), behavior_receipt_path)
        if br_path.is_file():
            br = load_json(br_path)
            for key, expected in {
                "commit": expected_commit, "tree": expected_tree, "archive_sha256": manifest.get("archive_sha256"),
                "config_image_id": manifest.get("image_id"), "build_inspect_id": manifest.get("docker_inspect_id"),
                "loaded_image_id": loaded_id, "container_image_id": container_image_id,
            }.items():
                audit.check("behavior receipt binding %s" % key, br.get(key) == expected, [br.get(key), expected])
            fixture_path = data.get("fixture_path")
            fixture = load_json(base_dir / fixture_path) if fixture_path and (base_dir / fixture_path).is_file() else data.get("fixture")
            audit.check("fixture manifest provided", isinstance(fixture, dict), type(fixture).__name__)
            if isinstance(fixture, dict):
                validate_fixture(fixture, audit, "fixture")
                validate_behavior_result(br.get("result") or {}, fixture, audit, expected_base_url)
    else:
        audit.check("behavior receipt path provided", False, "missing behavior_receipt_path")

    return {
        "ok": not audit.errors,
        "errors": audit.errors,
        "checks": audit.checks,
        "identity_mapping": {
            "commit": expected_commit,
            "tree": expected_tree,
            "run_id": expected_run_id,
            "run_number": expected_run_number,
            "run_attempt": expected_run_attempt,
            "image_tag": image_tag,
            "outer_zip_sha256": outer_info.get("outer_sha256"),
            "outer_zip_size": outer_info.get("outer_size"),
            "artifact_outer_digest": (data.get("artifact") or {}).get("digest") if isinstance(data.get("artifact"), dict) else None,
            "inner_archive_sha256": archive_info.get("archive_sha256"),
            "archive_config_path": archive_info.get("config_path"),
            "archive_config_digest_from_bytes": archive_info.get("config_digest_from_bytes"),
            "archive_layer_count": archive_info.get("layer_count"),
            "archive_index_digest": archive_info.get("index_digest"),
            "config_image_id": manifest.get("image_id"),
            "build_inspect_id": manifest.get("docker_inspect_id"),
            "loaded_image_id": loaded_id,
            "container_image_id": container_image_id,
            "load_mode": load_mode,
            "staticfiles_manifest_sha256": manifest.get("staticfiles_manifest_sha256"),
            "expected_static_manifest_sha256": frozen_expected_static,
            "cli_expected_static_manifest_sha256": expected_static_cli,
            "pwa_cache_version_derived": derived_cache,
        },
    }


def make_fixture(tmp):
    commit = "e729135b954f4200e40862a6f81c9a9c116ea98b"
    tree = "f1e492925f5d6e1705e2ac97435f0f23a28bb598"
    run_id = "52900000001"
    run_number = "165"  # deliberately != run_id
    tag_suffix = f"{commit}-ci-{run_number}"
    tag = f"rssnews/web:{tag_suffix}"
    version = "0.58.0-rc.1"
    # Minimal valid archive with manifest.json + Config member + one fake layer.
    config_labels = {
        "org.opencontainers.image.revision": commit,
        "org.opencontainers.image.version": version,
        "org.opencontainers.image.tag": tag_suffix,
    }
    config_env = {"RUNTIME_COMMIT": commit, "APP_VERSION": version}
    config_doc = {
        "architecture": "amd64",
        "os": "linux",
        "config": {
            "Env": [f"RUNTIME_COMMIT={commit}", f"APP_VERSION={version}"],
            "Labels": config_labels,
        },
        "rootfs": {"type": "layers", "diff_ids": ["sha256:" + "a" * 64]},
    }
    config_raw = (json.dumps(config_doc, sort_keys=True) + "\n").encode()
    config_digest = "sha256:" + sha256_bytes(config_raw)
    layer_raw = b"fake-layer-bytes-not-read-or-expanded\n"
    layer_digest = "sha256:" + sha256_bytes(layer_raw)
    build_inspect_id = "sha256:" + "2" * 64
    (tmp / "config.raw").write_bytes(config_raw)
    archive_manifest = [{
        "Config": "blobs/sha256/" + config_digest.split(":", 1)[1],
        "RepoTags": [tag],
        "Layers": ["blobs/sha256/" + layer_digest.split(":", 1)[1]],
    }]
    index_doc = {"schemaVersion": 2, "manifests": [{"mediaType": "application/vnd.oci.image.manifest.v1+json", "digest": build_inspect_id, "size": 123}]}
    archive = tmp / f"rssnews-web-{tag_suffix}.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        def add(name, data):
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = 0o644
            tar.addfile(info, io.BytesIO(data))
        add("oci-layout", b'{"imageLayoutVersion":"1.0.0"}\n')
        add("index.json", json.dumps(index_doc).encode() + b"\n")
        add("blobs/sha256/" + layer_digest.split(":", 1)[1], layer_raw)
        add("blobs/sha256/" + config_digest.split(":", 1)[1], config_raw)
        add("manifest.json", json.dumps(archive_manifest).encode() + b"\n")
    archive_sha = sha256_file(archive)
    paths = {
        "css/common.css": "css/common.aaaaaaaaaaaa.css",
        "js/common_vendor.js": "js/common_vendor.bbbbbbbbbbbb.js",
        "js/common.js": "js/common.cccccccccccc.js",
        "css/pwa-offline.css": "css/pwa-offline.dddddddddddd.css",
    }
    static_doc = {"paths": paths, "version": "1", "hash": "x"}
    static_bytes = (json.dumps(static_doc, sort_keys=True) + "\n").encode()
    static_sha = sha256_bytes(static_bytes)
    container_static = tmp / "container-staticfiles.json"
    container_static.write_bytes(static_bytes)
    common = tmp / "container-common.cccccccccccc.js"
    common.write_bytes(b"/* synthetic common bundle */\n")
    pwa_cache_version = "2026-11-05-1"
    derived_cache = derive_cache_version("/static/", paths, pwa_cache_version)
    sw_text = (
        f'const CACHE_NAME = "newsblur-shell-{derived_cache}";\n'
        'const PRECACHE_URLS = [\n'
        f'  "/static/{paths["css/common.css"]}",\n'
        f'  "/static/{paths["js/common_vendor.js"]}",\n'
        f'  "/static/{paths["js/common.js"]}",\n'
        f'  "/static/{paths["css/pwa-offline.css"]}?v={derived_cache}",\n'
        '];\n'
        'names.filter(function (name) {\n'
        '  return name.indexOf("newsblur-shell-") === 0 && name !== CACHE_NAME;\n'
        '});\n'
    )
    sw_bytes = sw_text.encode()
    res_dir = tmp / "resources"
    res_dir.mkdir()
    (res_dir / "resource-staticfiles.json").write_bytes(static_bytes)
    (res_dir / "resource-common.js").write_bytes(common.read_bytes())
    (res_dir / "resource-service-worker.js").write_bytes(sw_bytes)
    resource_receipt = {
        "schema": "kh-image-resource-receipt-v1",
        "status": "passed",
        "execution_mode": "real_browser",
        "commit": commit,
        "tree": tree,
        "archive_sha256": archive_sha,
        "config_image_id": config_digest,
        "build_inspect_id": build_inspect_id,
        "loaded_image_id": build_inspect_id,
        "container_image_id": build_inspect_id,
        "base_url": "http://127.0.0.1:18091",
        "capture_service_worker_policy": "block",
        "context_service_worker_controlled_before": False,
        "context_service_worker_controlled_after_load": False,
        "context_service_worker_controlled_after_requests": False,
        "resources": [
            {"kind": "staticfiles_manifest", "acquisition": "explicit_same_origin_get", "from_service_worker": False, "url_path": "/static/staticfiles.json", "status": 200, "bytes": len(static_bytes), "sha256": static_sha, "body_file": "resources/resource-staticfiles.json"},
            {"kind": "common_bundle", "acquisition": "page_natural_response", "from_service_worker": False, "url_path": "/static/" + paths["js/common.js"], "status": 200, "bytes": len(common.read_bytes()), "sha256": sha256_bytes(common.read_bytes()), "body_file": "resources/resource-common.js"},
            {"kind": "service_worker", "acquisition": "explicit_same_origin_get", "from_service_worker": False, "url_path": "/service-worker.js", "status": 200, "bytes": len(sw_bytes), "sha256": sha256_bytes(sw_bytes), "body_file": "resources/resource-service-worker.js"},
        ],
    }
    (tmp / "resource-receipt.json").write_text(json.dumps(resource_receipt, indent=2) + "\n")

    fixture = {
        "schema": "kh-fixture-manifest-v1",
        "variant": "candidate",
        "username": "khregression",
        "db_name": "newsblur_candidate",
        "redis_port": "16379",
        "feed_id": 1,
        "feed_title": "KH Regression Saved Story",
        "story_guid": "kh-regression-story",
        "story_hash": "1:75e667",
        "story_title": "KH Regression Saved Story",
        "highlight_id": "khhl0000000000000000000000000001",
        "initial_note": "KH_FIXTURE_NOTE_INITIAL",
        "initial_updated_at": "2000-01-01T00:00:00",
        "article_note": "KH_ARTICLE_NOTE_INITIAL",
        "tag": "kh-tag",
        "quote": "KH quote: useful passage for note regression.",
        "start": 3,
        "end": 3 + len("KH quote: useful passage for note regression."),
        "content_hash": "kh-content-hash-1",
        "starred_updated_initial": "2026-12-31T04:00:00+00:00",
        "note_a": "KH_SAVE_A",
        "note_b": "KH_SAVE_B",
        "note_c": "KH_OTHER_PAGE_C",
        "note_d": "KH_STALE_OLD_PAGE_D",
        "highlight_count": 1,
    }
    (tmp / "fixture.json").write_text(json.dumps(fixture, indent=2) + "\n")

    first_version = "2026-12-31T04:01:00"
    second_version = "2026-12-31T04:01:02"
    other_version = "2026-12-31T04:01:04"
    hid = fixture["highlight_id"]
    def req_body(note, expected, include_id=True):
        body = {"action": "update", "story_hash": fixture["story_hash"], "note": note, "expected_updated_at": expected}
        if include_id:
            body["id"] = hid
        return {"method": "POST", "path": "/reader/knowledge/highlights", "body": body}
    def hl(note, version):
        return {"id": hid, "quote": fixture["quote"], "note": note, "updated_at": version}
    def resp(note, version, code=1, conflict=False, message=None):
        body = {"code": code, "highlights": [hl(note, version)]}
        if conflict:
            body["conflict"] = True
            body["message"] = message
        return {"status": 200, "body": body}
    checks = [{"name": name, "ok": True} for name in (REQUIRED_COMMON_CHECKS + REQUIRED_CANDIDATE_CHECKS)]
    checks.append({"name": "private export is an attachment", "ok": True})
    compat_rows = []
    payloads = {
        "duplicate_id_first_match": {"code": 1, "highlights": [{"id": hid, "quote": "synthetic", "note": "KH_SYNTHETIC_FIRST", "updated_at": "2031-01-01T00:00:00"}, {"id": hid, "quote": "synthetic duplicate"}]},
        "target_without_version_preserves_prior": {"code": 1, "highlights": [{"id": hid, "quote": "synthetic", "note": "KH_SYNTHETIC_NO_VERSION"}]},
        "target_absent_preserves_prior": {"code": 1, "highlights": [{"id": "other-highlight-id", "quote": "other", "note": "KH_SYNTHETIC_OTHER", "updated_at": "2032-01-01T00:00:00"}]},
        "valid_single_target_syncs": {"code": 1, "highlights": [{"id": hid, "quote": "synthetic", "note": "KH_SYNTHETIC_GOOD", "updated_at": "2034-01-01T00:00:00"}]},
        "current_missing_id_preserves_prior": {"code": 1, "highlights": [{"quote": "synthetic idless", "note": "KH_SYNTHETIC_IDLESS", "updated_at": "2033-01-01T00:00:00"}]},
    }
    for name in R2_COMPAT_NAMES:
        spec = COMPAT_CASES[name]
        req = {"action": "update", "story_hash": fixture["story_hash"], "note": spec["local_note"], "expected_updated_at": spec["old_updated_at"]}
        if spec["request_id_present"]:
            req["id"] = hid
        old_state = {
            "delete_id": spec["old_delete_id"],
            "id_defined": spec["old_id_defined"],
            "id": hid if spec["old_id_defined"] else None,
            "note": spec["old_note"],
            "updated_at": spec["old_updated_at"],
            "updated_at_defined": True,
            "same_object_as_block": True,
        }
        mem_id = hid if spec["memory_id"] == "fixture" else spec["memory_id"]
        memory = {
            "id_defined": spec["memory_id_defined"],
            "id": mem_id,
            "id_type": "string" if spec["memory_id_defined"] else "undefined",
            "note": spec["memory_note"],
            "updated_at": spec["memory_updated_at"],
            "updated_at_defined": True,
            "same_object_as_block": True,
            "summary": fixture["article_note"],
        }
        compat_rows.append({
            "name": name,
            "ok": True,
            "result": {
                "name": spec["internal_name"],
                "old_state": old_state,
                "request": req,
                "fulfilled_response": payloads[name],
                "response_status": 200,
                "feedback": {"text": SUCCESS_MESSAGE, "is_error": False, "fresh_node": True, "previous_node_removed": True},
                "memory": memory,
            },
        })
    result = {
        "schema": "kh-highlight-note-browser-v1",
        "variant": "candidate",
        "expected_second_save_outcome": "candidate_success",
        "base_url": "http://127.0.0.1:18091",
        "chrome_path": "/synthetic/chrome",
        "started_at": "2026-12-31T04:00:00.000Z",
        "finished_at": "2026-12-31T04:00:10.000Z",
        "status": "passed",
        "fixture": {k: fixture[v] for k, v in RESULT_FIXTURE_MAP.items()},
        "checks": checks,
        "scenario1": {
            "initial": {"highlight": {"id": hid, "quote": fixture["quote"], "prefix": "", "suffix": "", "start": fixture["start"], "end": fixture["end"], "content_hash": fixture["content_hash"], "language": "en", "representation": "original"}, "note": fixture["initial_note"], "updated_at": fixture["initial_updated_at"], "item": {"story_hash": fixture["story_hash"], "note": fixture["article_note"], "tags": [fixture["tag"]], "highlight_count": 1, "anchored": True}},
            "first_save": {
                "request": req_body(fixture["note_a"], fixture["initial_updated_at"]),
                "response": resp(fixture["note_a"], first_version),
                "feedback": {"text": SUCCESS_MESSAGE, "is_error": False},
                "readback": {"note": fixture["note_a"], "updated_at": first_version},
            },
            "second_save": {
                "outcome": "candidate_success",
                "request": req_body(fixture["note_b"], first_version),
                "response": resp(fixture["note_b"], second_version),
                "feedback": {"text": SUCCESS_MESSAGE, "is_error": False, "fresh_node": True, "previous_node_removed": True},
                "readback": {"note": fixture["note_b"], "updated_at": second_version},
                "version_relations": {"initial": fixture["initial_updated_at"], "first": first_version, "second": second_version},
            },
            "after_reload": {"note": fixture["note_b"], "expected_note": fixture["note_b"], "page_memory_updated_at": second_version, "server_updated_at": second_version},
        },
        "scenario2": {
            "other_page_save": {
                "request": req_body(fixture["note_c"], second_version),
                "response": resp(fixture["note_c"], other_version),
                "feedback": {"text": SUCCESS_MESSAGE, "is_error": False},
                "readback": {"note": fixture["note_c"], "updated_at": other_version},
            },
            "stale_page_save": {
                "request": req_body(fixture["note_d"], second_version),
                "response": resp(fixture["note_c"], other_version, code=-1, conflict=True, message=CONFLICT_MESSAGE),
                "feedback": {"text": CONFLICT_MESSAGE, "is_error": True},
                "readback": {"note": fixture["note_c"], "updated_at": other_version},
            },
            "export": {"status": 200, "content_type": "text/markdown; charset=utf-8", "content_disposition": 'attachment; filename="saved-1-75e667.md"', "contains_note_c": True, "contains_article_note": True, "contains_note_d": False, "body_length": 444},
            "final_reload": {"note": fixture["note_c"], "expected_note": fixture["note_c"], "page_memory_note": fixture["note_c"], "summary": fixture["article_note"]},
        },
        "compatibility": {
            "status": "passed",
            "detail": "synthetic compatibility contract fixture",
            "prerequisite": {
                "verified_c_receipt": {"status": 200, "code": 1, "request_expected_updated_at": second_version, "target_id": hid, "note": fixture["note_c"], "updated_at": other_version, "previous_version": second_version},
                "server_current": {"id": hid, "note": fixture["note_c"], "updated_at": other_version},
                "page_loaded": {"path": "/saved/knowledge", "item_count": 1, "highlight_block_count": 1, "id": hid, "note": fixture["note_c"], "updated_at": other_version, "textarea_note": fixture["note_c"], "item_note": fixture["article_note"], "tags": [fixture["tag"]], "highlight_count": 1},
            },
            "server_after_synthetic": {"id": hid, "note": fixture["note_c"], "updated_at": other_version},
            "checks": compat_rows,
        },
        "page_errors": [],
        "failure": None,
    }
    behavior_receipt = {
        "commit": commit,
        "tree": tree,
        "archive_sha256": archive_sha,
        "config_image_id": config_digest,
        "build_inspect_id": build_inspect_id,
        "loaded_image_id": build_inspect_id,
        "container_image_id": build_inspect_id,
        "result": result,
    }
    (tmp / "behavior-receipt.json").write_text(json.dumps(behavior_receipt, indent=2) + "\n")
    manifest = {
        "commit": commit,
        "tree": tree,
        "image": tag,
        "app_version": version,
        "image_id": config_digest,
        "docker_inspect_id": build_inspect_id,
        "manifest_digest": "N/A (local docker archive; no registry manifest)",
        "archive_sha256": archive_sha,
        "staticfiles_manifest_sha256": static_sha,
        "size_bytes": 156782783,
        "architecture": "amd64",
        "os": "linux",
        "workflow_run": run_id,
        "workflow_job": "image",
        "runner": "GitHub Actions synthetic",
        "built_at_utc": "2026-12-31T04:00:00Z",
    }
    inner_name = archive.name
    (tmp / "build-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    sums_text = "%s  %s\n" % (archive_sha, inner_name)
    (tmp / "SHA256SUMS").write_text(sums_text)
    outer_zip = tmp / "artifact.zip"
    with zipfile.ZipFile(outer_zip, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.write(tmp / "build-manifest.json", "build-manifest.json")
        zf.writestr("SHA256SUMS", sums_text)
        zf.write(archive, inner_name)
    outer_sha = sha256_file(outer_zip)
    outer_size = outer_zip.stat().st_size
    artifact_digest = "sha256:" + outer_sha
    artifact_id = "99999999999"
    artifact_name = "rssnews-web-" + tag_suffix
    run = {
        "id": int(run_id),
        "run_number": int(run_number),
        "run_attempt": 2,
        "event": "workflow_dispatch",
        "path": ".github/workflows/release-image.yml",
        "head_sha": commit,
        "head_branch": "main",
        "status": "completed",
        "conclusion": "success",
        "repository": {"id": 1461060992, "full_name": "DaDaDa12138/Rssnews", "name": "Rssnews"},
        "head_repository": {"id": 1461060992, "full_name": "DaDaDa12138/Rssnews", "name": "Rssnews"},
        "head_commit": {"id": commit, "tree_id": tree},
    }
    artifact = {
        "id": int(artifact_id),
        "name": artifact_name,
        "size_in_bytes": outer_size,
        "digest": artifact_digest,
        "expired": False,
        "archive_download_url": "https://api.github.com/repos/DaDaDa12138/Rssnews/actions/artifacts/%s/zip" % artifact_id,
        "workflow_run": {
            "id": int(run_id),
            "head_sha": commit,
            "head_branch": "main",
            "repository_id": 1461060992,
            "head_repository_id": 1461060992,
        },
    }
    data = {
        "manifest": manifest,
        "expected_commit": commit,
        "expected_tree": tree,
        "expected_version": version,
        "expected_arch": "amd64",
        "expected_os": "linux",
        "expected_run_id": run_id,
        "expected_run_number": run_number,
        "expected_run_attempt": "2",
        "expected_branch": "main",
        "expected_repo": "DaDaDa12138/Rssnews",
        "expected_repo_id": 1461060992,
        "expected_artifact_id": artifact_id,
        "expected_artifact_name": artifact_name,
        "expected_artifact_size": outer_size,
        "expected_artifact_digest": artifact_digest,
        "expected_archive_sha256": archive_sha,
        "expected_static_manifest_sha256": static_sha,
        "expected_config_id": config_digest,
        "expected_build_inspect_id": build_inspect_id,
        "run": run,
        "artifact": artifact,
        "outer_zip_path": outer_zip.name,
        "archive_path": inner_name,
        "loaded_image_id": build_inspect_id,
        "container_image_id": build_inspect_id,
        "allow_loaded_id_equals_config_digest": False,
        "labels": config_labels,
        "env": config_env,
        "build_info": {"app_version": version, "runtime_commit": commit, "static_manifest_sha256": static_sha},
        "container_staticfiles_path": container_static.name,
        "container_common_path": common.name,
        "image_settings": {"DEBUG_ASSETS": False, "STATIC_URL": "/static/", "PWA_CACHE_VERSION": pwa_cache_version},
        "expected_static_url_prefix": "/static/",
        "expected_pwa_cache_version": pwa_cache_version,
        "expected_base_url": "http://127.0.0.1:18091",
        "resource_receipt_path": "resource-receipt.json",
        "behavior_receipt_path": "behavior-receipt.json",
        "fixture_path": "fixture.json",
    }
    return data


def _inner_name(data):
    return "rssnews-web-" + data["manifest"]["image"].split(":", 1)[1] + ".tar.gz"


def refresh_outer_zip(tmp, data, transform=None):
    """Rebuild artifact.zip from current manifest/inner archive; update outer bindings."""
    inner_name = _inner_name(data)
    inner_path = tmp / data["archive_path"]
    if inner_path.name != inner_name:
        target = tmp / inner_name
        target.write_bytes(inner_path.read_bytes())
        data["archive_path"] = inner_name
        inner_path = target
    manifest = data["manifest"]
    sums = "%s  %s\n" % (manifest["archive_sha256"], inner_name)
    members = {
        "build-manifest.json": (json.dumps(manifest, indent=2) + "\n").encode(),
        "SHA256SUMS": sums.encode(),
        inner_name: inner_path.read_bytes(),
    }
    if transform is not None:
        transform(members, inner_name)
    outer = tmp / "artifact.zip"
    with zipfile.ZipFile(outer, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, payload in members.items():
            zf.writestr(name, payload)
    outer_sha = sha256_file(outer)
    outer_size = outer.stat().st_size
    data["outer_zip_path"] = outer.name
    data["expected_artifact_digest"] = "sha256:" + outer_sha
    data["expected_artifact_size"] = outer_size
    artifact = data["artifact"]
    artifact["digest"] = "sha256:" + outer_sha
    artifact["size_in_bytes"] = outer_size
    artifact["name"] = "rssnews-web-" + data["manifest"]["image"].split(":", 1)[1]
    data["expected_artifact_name"] = artifact["name"]
    for p in [tmp / "resource-receipt.json", tmp / "behavior-receipt.json"]:
        doc = json.loads(p.read_text())
        doc["archive_sha256"] = manifest["archive_sha256"]
        doc["config_image_id"] = manifest["image_id"]
        p.write_text(json.dumps(doc, indent=2) + "\n")
    return outer


def rewrite_archive_config(tmp, data, mutate_config_bytes=None, mutate_manifest=None, mutate_index=None):
    """Helper for negative tests: rebuild minimal inner archive and outer ZIP with selected mutation."""
    inner_name = _inner_name(data)
    manifest_doc = [{
        "Config": "blobs/sha256/" + data["manifest"]["image_id"].split(":", 1)[1],
        "RepoTags": [data["manifest"]["image"]],
        "Layers": ["blobs/sha256/" + "b" * 64],
    }]
    config_raw = (tmp / "config.raw").read_bytes() if (tmp / "config.raw").is_file() else b"{}"
    if mutate_config_bytes is not None:
        config_raw = mutate_config_bytes
    if mutate_manifest is not None:
        mutate_manifest(manifest_doc)
    index_doc = {"schemaVersion": 2, "manifests": [{"digest": data["expected_build_inspect_id"], "size": 123}]}
    if mutate_index is not None:
        mutate_index(index_doc)
    path = tmp / inner_name
    with tarfile.open(path, "w:gz") as tar:
        def add(name, data_bytes):
            info = tarfile.TarInfo(name)
            info.size = len(data_bytes)
            info.mode = 0o644
            tar.addfile(info, io.BytesIO(data_bytes))
        add("index.json", json.dumps(index_doc).encode() + b"\n")
        add("blobs/sha256/" + "b" * 64, b"fake-layer\n")
        add("blobs/sha256/" + data["manifest"]["image_id"].split(":", 1)[1], config_raw)
        add("manifest.json", json.dumps(manifest_doc).encode() + b"\n")
    new_sha = sha256_file(path)
    data["archive_path"] = inner_name
    data["manifest"]["archive_sha256"] = new_sha
    data["expected_archive_sha256"] = new_sha
    refresh_outer_zip(tmp, data)
    return path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", help="JSON file with chain input paths/values")
    parser.add_argument("--out", default="")
    parser.add_argument("--expected-static-manifest-sha256", default="")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    if args.self_test:
        tmp = pathlib.Path(__file__).resolve().parents[1] / ".tmp-image-chain"
        if tmp.exists():
            shutil.rmtree(tmp)
        tmp.mkdir()
        try:
            base = make_fixture(tmp)
            pos = verify_chain(base, tmp)
            neg_results = []
            mutations = [
                ("top_level_fake_second_save_outcome", lambda d, t: _mutate_behavior(t, lambda b: b["result"].__setitem__("second_save_outcome", "candidate_success"))),
                ("run_mixup_workflow_run_uses_run_number", lambda d, t: (d["manifest"].__setitem__("workflow_run", d["expected_run_number"]), refresh_outer_zip(t, d))),
                ("run_mixup_tag_uses_run_id", lambda d, t: (d["manifest"].__setitem__("image", f"rssnews/web:{d['expected_commit']}-ci-{d['expected_run_id']}"), refresh_outer_zip(t, d))),
                ("archive_config_bytes_mismatch", lambda d, t: rewrite_archive_config(t, d, mutate_config_bytes=b'{"architecture":"amd64","os":"linux","tampered":true}\n')),
                ("archive_manifest_tag_wrong", lambda d, t: rewrite_archive_config(t, d, mutate_manifest=lambda m: m[0].__setitem__("RepoTags", ["rssnews/web:wrong"]))),
                ("archive_index_digest_wrong", lambda d, t: rewrite_archive_config(t, d, mutate_index=lambda i: i["manifests"][0].__setitem__("digest", "sha256:" + "9" * 64))),
                ("wrong_archive_sha", lambda d, t: (d["manifest"].__setitem__("archive_sha256", "0" * 64), refresh_outer_zip(t, d))),
                ("wrong_commit", lambda d, t: d.__setitem__("expected_commit", "0" * 40)),
                ("wrong_tree", lambda d, t: d.__setitem__("expected_tree", "0" * 40)),
                ("wrong_loaded_id", lambda d, t: d.__setitem__("loaded_image_id", "sha256:" + "3" * 64)),
                ("wrong_container_image_id", lambda d, t: d.__setitem__("container_image_id", "sha256:" + "3" * 64)),
                ("wrong_label_tag", lambda d, t: (d["labels"].__setitem__("org.opencontainers.image.tag", "bad"), _mutate_archive_labels(t, d))),
                ("wrong_env_commit", lambda d, t: (d["env"].__setitem__("RUNTIME_COMMIT", "0" * 40), _mutate_archive_labels(t, d))),
                ("wrong_build_info_static_sha", lambda d, t: d["build_info"].__setitem__("static_manifest_sha256", "0" * 64)),
                ("network_common_body_tamper", lambda d, t: (t / "resources/resource-common.js").write_bytes(b"tampered served common")),
                ("network_staticfiles_url_wrong", lambda d, t: _mutate_resource(t, "staticfiles_manifest", lambda r: r.__setitem__("url_path", "/static/other.json"))),
                ("network_common_url_unfingerprinted", lambda d, t: _mutate_resource(t, "common_bundle", lambda r: r.__setitem__("url_path", "/static/js/common.js"))),
                ("network_response_status_500", lambda d, t: _mutate_resource(t, "common_bundle", lambda r: r.__setitem__("status", 500))),
                ("network_resource_receipt_wrong_loaded_id", lambda d, t: _mutate_resource_receipt(t, lambda r: r.__setitem__("loaded_image_id", "sha256:" + "4" * 64))),
                ("resource_common_acquisition_explicit", lambda d, t: _mutate_resource(t, "common_bundle", lambda r: r.__setitem__("acquisition", "explicit_same_origin_get"))),
                ("resource_staticfiles_acquisition_natural", lambda d, t: _mutate_resource(t, "staticfiles_manifest", lambda r: r.__setitem__("acquisition", "page_natural_response"))),
                ("resource_from_service_worker_true", lambda d, t: _mutate_resource(t, "common_bundle", lambda r: r.__setitem__("from_service_worker", True))),
                ("resource_context_service_worker_controlled_true", lambda d, t: _mutate_resource_receipt(t, lambda r: r.__setitem__("context_service_worker_controlled_before", True))),
                ("resource_sw_policy_missing", lambda d, t: _mutate_resource_receipt(t, lambda r: r.pop("capture_service_worker_policy", None))),
                ("resource_sw_policy_allow", lambda d, t: _mutate_resource_receipt(t, lambda r: r.__setitem__("capture_service_worker_policy", "allow"))),
                ("resource_sw_controlled_after_load_true", lambda d, t: _mutate_resource_receipt(t, lambda r: r.__setitem__("context_service_worker_controlled_after_load", True))),
                ("resource_sw_controlled_after_requests_true", lambda d, t: _mutate_resource_receipt(t, lambda r: r.__setitem__("context_service_worker_controlled_after_requests", True))),
                ("resource_sw_controlled_before_missing", lambda d, t: _mutate_resource_receipt(t, lambda r: r.pop("context_service_worker_controlled_before", None))),
                ("resource_execution_mode_missing", lambda d, t: _mutate_resource_receipt(t, lambda r: r.pop("execution_mode", None))),
                ("resource_execution_mode_synthetic", lambda d, t: _mutate_resource_receipt(t, lambda r: r.__setitem__("execution_mode", "synthetic_test"))),
                ("resource_failure_non_null", lambda d, t: _mutate_resource_receipt(t, lambda r: r.__setitem__("failure", {"stage": "x", "message": "failed"}))),
                ("static_manifest_prefixed_format", lambda d, t: (d["manifest"].__setitem__("staticfiles_manifest_sha256", "sha256:" + d["manifest"]["staticfiles_manifest_sha256"]), refresh_outer_zip(t, d))),
                ("expected_static_manifest_missing", lambda d, t: d.pop("expected_static_manifest_sha256", None)),
                ("expected_static_manifest_prefixed_format", lambda d, t: d.__setitem__("expected_static_manifest_sha256", "sha256:" + d["expected_static_manifest_sha256"])),
                ("expected_static_manifest_dynamic_equal_but_frozen_diff", lambda d, t: d.__setitem__("expected_static_manifest_sha256", "0" * 64)),
                ("service_worker_cache_version_wrong", lambda d, t: _mutate_resource_body(t, "service_worker", b'const CACHE_NAME = "newsblur-shell-wrong";\n')),
                ("service_worker_precache_url_wrong", lambda d, t: _mutate_service_worker(t, lambda s: s.replace("/static/js/common.cccccccccccc.js", "/static/js/common.ffffffffffff.js"))),
                ("service_worker_version_param_wrong", lambda d, t: _mutate_service_worker(t, lambda s: s.replace("?v=2026-11-05-1-", "?v=2026-11-05-1-deadbeef0000").replace("?v=2026-11-05-1-", "?v=2026-11-05-1-deadbeef0000"))),
                ("image_settings_pwa_version_wrong", lambda d, t: d["image_settings"].__setitem__("PWA_CACHE_VERSION", "2026-01-01-1")),
                ("behavior_status_failed", lambda d, t: _mutate_behavior(t, lambda b: b["result"].__setitem__("status", "failed"))),
                ("behavior_failure_not_null", lambda d, t: _mutate_behavior(t, lambda b: b["result"].__setitem__("failure", {"message": "x"}))),
                ("behavior_missing_required_check", lambda d, t: _mutate_behavior(t, lambda b: b["result"]["checks"].pop(0))),
                ("behavior_second_save_outcome_wrong", lambda d, t: _mutate_behavior(t, lambda b: b["result"]["scenario1"]["second_save"].__setitem__("outcome", "baseline_conflict"))),
                ("behavior_second_save_outcome_missing", lambda d, t: _mutate_behavior(t, lambda b: b["result"]["scenario1"]["second_save"].pop("outcome"))),
                ("compat_prerequisite_receipt_wrong", lambda d, t: _mutate_behavior(t, lambda b: b["result"]["compatibility"]["prerequisite"]["verified_c_receipt"].__setitem__("updated_at", "2020-01-01T00:00:00"))),
                ("compat_fulfilled_response_tampered", lambda d, t: _mutate_behavior(t, lambda b: b["result"]["compatibility"]["checks"][0]["result"]["fulfilled_response"]["highlights"][0].__setitem__("note", "WRONG"))),
                ("compat_feedback_not_fresh", lambda d, t: _mutate_behavior(t, lambda b: b["result"]["compatibility"]["checks"][0]["result"]["feedback"].__setitem__("fresh_node", False))),
                ("compat_memory_tampered", lambda d, t: _mutate_behavior(t, lambda b: b["result"]["compatibility"]["checks"][2]["result"]["memory"].__setitem__("updated_at", "1999-01-01T00:00:00"))),
                ("compat_server_after_synthetic_changed", lambda d, t: _mutate_behavior(t, lambda b: b["result"]["compatibility"]["server_after_synthetic"].__setitem__("note", "CHANGED"))),
                ("compat_missing_row", lambda d, t: _mutate_behavior(t, lambda b: b["result"]["compatibility"]["checks"].pop())),
                ("fixture_mismatch", lambda d, t: _mutate_behavior(t, lambda b: b["result"]["fixture"].__setitem__("note_b", "WRONG"))),
                ("artifact_missing", lambda d, t: d.pop("artifact", None)),
                ("artifact_workflow_run_scalar", lambda d, t: d["artifact"].__setitem__("workflow_run", int(d["expected_run_id"]))),
                ("artifact_workflow_run_id_wrong", lambda d, t: d["artifact"]["workflow_run"].__setitem__("id", 1)),
                ("artifact_id_wrong", lambda d, t: d["artifact"].__setitem__("id", 1)),
                ("artifact_name_wrong", lambda d, t: d["artifact"].__setitem__("name", "wrong-name")),
                ("artifact_expired_true", lambda d, t: d["artifact"].__setitem__("expired", True)),
                ("artifact_size_wrong", lambda d, t: d["artifact"].__setitem__("size_in_bytes", d["artifact"]["size_in_bytes"] + 1)),
                ("artifact_digest_wrong", lambda d, t: d["artifact"].__setitem__("digest", "sha256:" + "8" * 64)),
                ("run_attempt_wrong", lambda d, t: d["run"].__setitem__("run_attempt", 3)),
                ("run_event_push", lambda d, t: d["run"].__setitem__("event", "push")),
                ("run_path_wrong", lambda d, t: d["run"].__setitem__("path", ".github/workflows/other.yml")),
                ("run_head_branch_wrong", lambda d, t: d["run"].__setitem__("head_branch", "dev")),
                ("run_repository_wrong", lambda d, t: d["run"]["repository"].__setitem__("full_name", "other/repo")),
                ("run_conclusion_failure", lambda d, t: d["run"].__setitem__("conclusion", "failure")),
                ("outer_zip_size_mismatch", lambda d, t: d.__setitem__("expected_artifact_size", d["expected_artifact_size"] + 1)),
                ("outer_zip_sha_mismatch", lambda d, t: d.__setitem__("expected_artifact_digest", "sha256:" + "7" * 64)),
                ("outer_zip_extra_member", lambda d, t: refresh_outer_zip(t, d, lambda m, n: m.__setitem__("extra.txt", b"extra\n"))),
                ("outer_zip_missing_member", lambda d, t: refresh_outer_zip(t, d, lambda m, n: m.pop("build-manifest.json"))),
                ("sha256sums_wrong", lambda d, t: refresh_outer_zip(t, d, lambda m, n: m.__setitem__("SHA256SUMS", b"0" * 64 + b"  " + n.encode() + b"\n"))),
                ("outer_zip_inner_sha_mismatch", lambda d, t: refresh_outer_zip(t, d, lambda m, n: m.__setitem__(n, m[n] + b"tampered"))),
                ("build_manifest_member_mismatch", lambda d, t: refresh_outer_zip(t, d, lambda m, n: m.__setitem__("build-manifest.json", json.dumps({**d["manifest"], "runner": "other"}).encode()))),
            ]
            for name, mutate in mutations:
                shutil.rmtree(tmp)
                tmp.mkdir()
                d = make_fixture(tmp)
                mutate(d, tmp)
                res = verify_chain(d, tmp)
                neg_results.append({"name": name, "expect": "reject", "passed": (not res["ok"]), "errors": res["errors"][:5]})
            payload = {
                "schema": "kh-image-chain-offline-selftest-v4",
                "dynamic_status": "NOT_RUN",
                "positive": {"ok": pos["ok"], "checks_total": len(pos["checks"]), "checks_failed": len(pos["errors"]), "identity_mapping": pos["identity_mapping"]},
                "negative_total": len(neg_results),
                "negative_passed": sum(1 for x in neg_results if x["passed"]),
                "negative": neg_results,
                "all_passed": pos["ok"] and all(x["passed"] for x in neg_results),
            }
            out = pathlib.Path(args.out) if args.out else pathlib.Path(__file__).resolve().parent / "offline-check.json"
            out.write_text(json.dumps(payload, indent=2) + "\n")
            print("IMAGE_CHAIN_SELFTEST positive=%s checks=%d negative=%d/%d" % (pos["ok"], len(pos["checks"]), payload["negative_passed"], len(neg_results)))
            for item in neg_results:
                if not item["passed"]:
                    print("NEG_FAIL", item)
            return 0 if payload["all_passed"] else 1
        finally:
            if tmp.exists():
                shutil.rmtree(tmp)
    if not args.input:
        parser.error("--input or --self-test required")
    data = load_json(args.input)
    base_dir = pathlib.Path(args.input).resolve().parent
    cli_static = args.expected_static_manifest_sha256
    if not re.fullmatch(r"[0-9a-f]{64}", cli_static):
        result = {
            "ok": False,
            "errors": ["--expected-static-manifest-sha256 must be bare 64-hex"],
            "checks": [{"name": "CLI expected_static_manifest_sha256 is bare 64-hex", "ok": False, "detail": cli_static}],
            "identity_mapping": {},
        }
    else:
        result = verify_chain(data, base_dir, expected_static_cli=cli_static)
    text = json.dumps(result, indent=2) + "\n"
    if args.out:
        pathlib.Path(args.out).write_text(text)
    print(text)
    return 0 if result["ok"] else 1


def _mutate_behavior(tmp, fn):
    p = tmp / "behavior-receipt.json"
    doc = json.loads(p.read_text())
    fn(doc)
    p.write_text(json.dumps(doc, indent=2) + "\n")


def _mutate_resource(tmp, kind, fn):
    p = tmp / "resource-receipt.json"
    doc = json.loads(p.read_text())
    for row in doc["resources"]:
        if row["kind"] == kind:
            fn(row)
    p.write_text(json.dumps(doc, indent=2) + "\n")


def _mutate_resource_receipt(tmp, fn):
    p = tmp / "resource-receipt.json"
    doc = json.loads(p.read_text())
    fn(doc)
    p.write_text(json.dumps(doc, indent=2) + "\n")


def _mutate_resource_body(tmp, kind, data):
    p = tmp / "resource-receipt.json"
    doc = json.loads(p.read_text())
    for row in doc["resources"]:
        if row["kind"] == kind:
            body = tmp / row["body_file"]
            body.write_bytes(data)
            row["bytes"] = len(data)
            row["sha256"] = sha256_bytes(data)
    p.write_text(json.dumps(doc, indent=2) + "\n")


def _mutate_service_worker(tmp, fn):
    p = tmp / "resource-receipt.json"
    doc = json.loads(p.read_text())
    for row in doc["resources"]:
        if row["kind"] == "service_worker":
            body = tmp / row["body_file"]
            data = fn(body.read_text()).encode()
            body.write_bytes(data)
            row["bytes"] = len(data)
            row["sha256"] = sha256_bytes(data)
    p.write_text(json.dumps(doc, indent=2) + "\n")


def _mutate_archive_labels(tmp, data):
    # Rebuild archive with mutated config labels/env and keep raw config hash binding consistent,
    # so the external-vs-archive mismatch is exercised.
    old = tmp / data["archive_path"]
    manifest_doc = [{
        "Config": "blobs/sha256/" + data["manifest"]["image_id"].split(":", 1)[1],
        "RepoTags": [data["manifest"]["image"]],
        "Layers": ["blobs/sha256/" + "b" * 64],
    }]
    config_doc = {
        "architecture": "amd64",
        "os": "linux",
        "config": {
            "Env": [f"RUNTIME_COMMIT={data['env']['RUNTIME_COMMIT']}", f"APP_VERSION={data['env']['APP_VERSION']}"],
            "Labels": data["labels"],
        },
    }
    raw = (json.dumps(config_doc, sort_keys=True) + "\n").encode()
    new_config = "sha256:" + sha256_bytes(raw)
    manifest_doc[0]["Config"] = "blobs/sha256/" + new_config.split(":", 1)[1]
    data["manifest"]["image_id"] = new_config
    data["expected_config_id"] = new_config
    index_doc = {"schemaVersion": 2, "manifests": [{"digest": data["expected_build_inspect_id"], "size": 123}]}
    inner_name = _inner_name(data)
    path = tmp / inner_name
    with tarfile.open(path, "w:gz") as tar:
        def add(name, b):
            info = tarfile.TarInfo(name)
            info.size = len(b)
            info.mode = 0o644
            tar.addfile(info, io.BytesIO(b))
        add("index.json", json.dumps(index_doc).encode() + b"\n")
        add("blobs/sha256/" + "b" * 64, b"fake-layer\n")
        add("blobs/sha256/" + new_config.split(":", 1)[1], raw)
        add("manifest.json", json.dumps(manifest_doc).encode() + b"\n")
    new_sha = sha256_file(path)
    data["archive_path"] = inner_name
    data["manifest"]["archive_sha256"] = new_sha
    data["expected_archive_sha256"] = new_sha
    refresh_outer_zip(tmp, data)


if __name__ == "__main__":
    sys.exit(main())
