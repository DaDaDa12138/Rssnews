#!/usr/bin/env python3
"""Compare two replay outputs as raw artifacts and as a stable consumer projection.

Raw SHA-256 identifies the exact JSON bytes; the projection hash identifies the
mode-independent consumer contract. They are deliberately separate: replay
diagnostics contain attempt ids/timestamps and must not be compared as raw
bytes, while consumer state must be identical.
"""
import argparse
import hashlib
import json
from pathlib import Path


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def feed_projection(feed):
    return {
        "feed": feed.get("feed"),
        "stories": [
            {k: row.get(k) for k in ("story_guid", "story_hash", "story_title", "story_content_sha256")}
            for row in feed.get("stories", [])
        ],
        "subscription": feed.get("subscription"),
        "read_keys": feed.get("read_keys"),
        "first": sequence_row(feed.get("first")),
        "second": sequence_row(feed.get("second")),
        "third_lease_lost": sequence_row(feed.get("third_lease_lost")),
    }


def sequence_row(row):
    if not isinstance(row, dict):
        return row
    diag = row.get("diagnostic") or {}
    ingest = diag.get("ingest") or {}
    process = row.get("process") or [None, {}]
    proc = process[1] if isinstance(process, list) and len(process) > 1 else {}
    return {
        "fetch_status": row.get("fetch_status"),
        "process": [process[0] if isinstance(process, list) and process else None, {
            k: proc.get(k) for k in ("new", "updated", "same", "error", "lease_lost", "new_story_hashes")
        }],
        "diagnostic": {
            "source": diag.get("source"),
            "fallback": diag.get("fallback"),
            "mismatches": diag.get("mismatches"),
            "entries": diag.get("entries"),
        },
        "ingest": {
            "ok": ingest.get("ok"),
            "new": ingest.get("new"),
            "updated": ingest.get("updated"),
            "same": ingest.get("same"),
            "error": ingest.get("error"),
            "lease_lost": ingest.get("lease_lost"),
            "attempt_matches": bool(ingest.get("attempt_id") and ingest.get("attempt_id") == diag.get("attempt_id")),
        },
    }


def projection(doc):
    return {
        "feeds": [feed_projection(f) for f in doc.get("feeds", [])],
        "stories": [
            {k: row.get(k) for k in ("story_guid", "story_hash", "story_title", "story_content_sha256", "story_feed_id")}
            for row in doc.get("stories", [])
        ],
        "subscriptions": doc.get("subscriptions"),
        "starred": doc.get("starred"),
    }


def diff(a, b, path=""):
    out = []
    if type(a) is not type(b):
        return [{"path": path, "python": a, "rust_first": b}]
    if isinstance(a, dict):
        for key in sorted(set(a) | set(b)):
            if key not in a or key not in b:
                out.append({"path": f"{path}.{key}", "python": a.get(key), "rust_first": b.get(key)})
            else:
                out.extend(diff(a[key], b[key], f"{path}.{key}"))
    elif isinstance(a, list):
        if len(a) != len(b):
            out.append({"path": path + ".length", "python": len(a), "rust_first": len(b)})
        for i, (x, y) in enumerate(zip(a, b)):
            out.extend(diff(x, y, f"{path}[{i}]"))
    elif a != b:
        out.append({"path": path, "python": a, "rust_first": b})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--python", required=True)
    ap.add_argument("--rust-first", required=True)
    ap.add_argument("--out-dir", required=True)
    args = ap.parse_args()
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    py_raw = Path(args.python).read_bytes()
    rf_raw = Path(args.rust_first).read_bytes()
    py_doc = json.loads(py_raw)
    rf_doc = json.loads(rf_raw)
    py_proj = projection(py_doc)
    rf_proj = projection(rf_doc)
    py_canon = canonical(py_proj)
    rf_canon = canonical(rf_proj)
    diffs = diff(py_proj, rf_proj)
    raw_hashes = {
        "schema": "newsblur.r45.replay_raw_hashes.v1",
        "note": "raw sha256 is over the complete JSON bytes; projection sha256 is over canonical consumer projection (mode/db/redis/timestamps/attempt ids/write_counts excluded)",
        "files": {
            "python": {"path": args.python, "bytes": len(py_raw), "sha256": sha256_bytes(py_raw)},
            "rust_first": {"path": args.rust_first, "bytes": len(rf_raw), "sha256": sha256_bytes(rf_raw)},
        },
        "projection": {
            "python_sha256": sha256_bytes(py_canon.encode()),
            "rust_first_sha256": sha256_bytes(rf_canon.encode()),
            "equal": not diffs,
            "bytes_python": len(py_canon.encode()),
            "bytes_rust_first": len(rf_canon.encode()),
        },
    }
    diff_doc = {
        "schema": "newsblur.r45.replay_projection_diff.v1",
        "equal": not diffs,
        "differences": diffs[:200],
        "difference_count": len(diffs),
        "consumer_fields": ["feeds.feed", "feeds.stories", "feeds.subscription", "feeds.read_keys", "feeds.first/second/third process+diagnostic+ingest", "top.stories", "top.subscriptions", "top.starred"],
        "excluded_fields": ["mode", "effective_mode", "used", "rust_attempted", "rust_ok", "db", "redis_port", "address", "fetch_calls", "write_counts", "attempt_id", "timestamps", "generation"],
        "rust_first_diagnostics": {
            "used": [((f.get("first") or {}).get("diagnostic") or {}).get("used") for f in rf_doc.get("feeds", [])],
            "rust_attempted": [((f.get("first") or {}).get("diagnostic") or {}).get("rust_attempted") for f in rf_doc.get("feeds", [])],
            "fallback": [((f.get("first") or {}).get("diagnostic") or {}).get("fallback") for f in rf_doc.get("feeds", [])],
        },
        "python_diagnostics": {
            "used": [((f.get("first") or {}).get("diagnostic") or {}).get("used") for f in py_doc.get("feeds", [])],
            "rust_attempted": [((f.get("first") or {}).get("diagnostic") or {}).get("rust_attempted") for f in py_doc.get("feeds", [])],
        },
    }
    (out / "raw-hashes.json").write_text(json.dumps(raw_hashes, indent=2, sort_keys=True) + "\n")
    (out / "projection-diff.json").write_text(json.dumps(diff_doc, indent=2, sort_keys=True) + "\n")
    print(json.dumps({"equal": not diffs, "difference_count": len(diffs), "raw_sha256": raw_hashes["files"], "projection_sha256": raw_hashes["projection"]}))


if __name__ == "__main__":
    main()
