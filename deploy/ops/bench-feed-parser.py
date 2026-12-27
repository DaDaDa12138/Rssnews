#!/usr/bin/env python3
"""Fair multi-corpus feed parser benchmark.

Each worker is a fresh Python process.  It measures wall time, parent CPU
(user+sys), Rust child CPU, parent peak RSS, child peak RSS, errors/fallback,
the actual parser used, and entry counts.  Diagnostics cache writes are
disabled so the benchmark has no feed/Redis side effect.  ``rust_only`` is an
offline candidate only; it is not a production adapter mode.

Example:
  /venv/bin/python deploy/ops/bench-feed-parser.py \
      --corpus-dir tests/fixtures/r40/bench --iterations 100 \
      --out r40-evidence/logs/bench-rust.json
"""
from __future__ import annotations

import argparse
import json
import os
import random
import resource
import shutil
import statistics
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

MODES = ["python", "shadow", "rust_canary", "rust_only", "raw"]


def percentile(values, pct):
    values = sorted(values)
    if not values:
        return 0.0
    index = max(0, min(len(values) - 1, int(round((pct / 100.0) * (len(values) - 1)))))
    return values[index]


def _cpu():
    self_usage = resource.getrusage(resource.RUSAGE_SELF)
    child_usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    return {
        "self_s": self_usage.ru_utime + self_usage.ru_stime,
        "child_s": child_usage.ru_utime + child_usage.ru_stime,
        "self_maxrss_kb": self_usage.ru_maxrss,
        "child_maxrss_kb": child_usage.ru_maxrss,
    }


def _entries(result):
    return len(getattr(result, "entries", None) or [])


def _preprocess(result):
    from utils.story_functions import pre_process_story

    count = 0
    for entry in getattr(result, "entries", None) or []:
        pre_process_story(entry, "utf-8")
        count += 1
    return count


def _run_raw(raw, binary):
    args = [
        str(binary),
        "--max-input-bytes", str(8 * 1024 * 1024),
        "--max-entries", "500",
        "--timeout-ms", "2000",
    ]
    proc = subprocess.run(args, input=raw, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
    if proc.returncode != 0:
        raise RuntimeError("raw_exit_%s" % proc.returncode)
    payload = json.loads(proc.stdout.decode("utf-8"))
    if payload.get("ok") is not True:
        raise RuntimeError("raw_not_ok")
    return len(payload.get("feed", {}).get("entries") or [])


def worker(args):
    from utils import feed_parser_adapter as adapter

    raw = Path(args.input).read_bytes()
    last_diagnostic = {}

    def _capture(feed_id, diagnostic):
        last_diagnostic.clear()
        last_diagnostic.update(diagnostic or {})

    adapter._record = _capture
    mode = args.worker
    binary = Path(args.binary) if args.binary else adapter.parser_binary()
    os.environ["RSSNEWS_FEED_PARSER_MODE"] = "python" if mode == "python" else (
        "shadow" if mode == "shadow" else "rust_canary"
    )
    os.environ["RSSNEWS_FEED_PARSER_ALLOWLIST"] = "1"
    if binary:
        os.environ["RSSNEWS_FEED_PARSER_BINARY"] = str(binary)
    if os.environ.get("RSSNEWS_FEED_PARSER_TEST_BINARY") == "1":
        pass
    adapter.reset_runtime_state()

    def once():
        if mode == "raw":
            return _run_raw(raw, binary), "rust_raw", False, None
        if mode == "rust_only":
            payload, error = adapter._run_rust(raw)
            if error:
                raise RuntimeError(error)
            result = adapter._rust_first_candidate(payload)
            _preprocess(result)
            return _entries(result), "rust_candidate", False, None
        result = adapter.parse_xml(raw, feed_id=1)
        _preprocess(result)
        diagnostic = last_diagnostic
        used = diagnostic.get("used", "python")
        fallback = bool(diagnostic.get("fallback"))
        error = diagnostic.get("error")
        return _entries(result), used, fallback, error

    # Cold start (no warmup), then two warmups.
    started = time.perf_counter()
    try:
        entries, used, fallback, error = once()
        cold_ms = (time.perf_counter() - started) * 1000.0
        cold_error = error
    except Exception as exc:
        entries, used, fallback, error = 0, "error", True, str(exc)[:80]
        cold_ms, cold_error = 0.0, str(exc)[:80]
    for _ in range(2):
        try:
            once()
        except Exception:
            pass

    before = _cpu()
    walls = []
    errors = []
    fallbacks = 0
    used_set = set()
    entries_seen = set()
    for _ in range(args.iterations):
        started = time.perf_counter()
        try:
            count, actual, fell_back, err = once()
            entries_seen.add(count)
            used_set.add(actual)
            if fell_back:
                fallbacks += 1
            if err:
                errors.append(str(err)[:80])
        except Exception as exc:
            errors.append(str(exc)[:80])
        walls.append((time.perf_counter() - started) * 1000.0)
    after = _cpu()
    self_cpu = after["self_s"] - before["self_s"]
    child_cpu = after["child_s"] - before["child_s"]
    total = sum(walls)
    return {
        "mode": mode,
        "corpus": Path(args.input).name,
        "input_bytes": len(raw),
        "input_sha256": __import__("hashlib").sha256(raw).hexdigest(),
        "iterations": args.iterations,
        "entries": sorted(entries_seen),
        "actual_used": sorted(used_set),
        "fallback_count": fallbacks,
        "errors": errors[:10],
        "cold_wall_ms": round(cold_ms, 3),
        "cold_error": cold_error,
        "p50_ms": round(statistics.median(walls), 3),
        "p95_ms": round(percentile(walls, 95), 3),
        "mean_ms": round(statistics.mean(walls), 3),
        "throughput_entries_per_s": round(sum(entries_seen) * args.iterations / (total / 1000.0), 1) if total else 0,
        "parent_cpu_ms_per_parse": round(self_cpu * 1000.0 / args.iterations, 4),
        "child_cpu_ms_per_parse": round(child_cpu * 1000.0 / args.iterations, 4),
        "total_cpu_ms_per_parse": round((self_cpu + child_cpu) * 1000.0 / args.iterations, 4),
        "parent_peak_rss_kb": after["self_maxrss_kb"],
        "child_peak_rss_kb": after["child_maxrss_kb"],
        "peak_rss_upper_bound_kb": after["self_maxrss_kb"] + after["child_maxrss_kb"],
        "wall_samples_ms": [round(x, 4) for x in walls],
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input")
    parser.add_argument("--worker", choices=MODES)
    parser.add_argument("--binary")
    parser.add_argument("--corpus-dir", default="tests/fixtures/r40/bench")
    parser.add_argument("--iterations", type=int, default=100)
    parser.add_argument("--seed", type=int, default=40)
    parser.add_argument("--out")
    args = parser.parse_args()
    if args.worker:
        print(json.dumps(worker(args), sort_keys=True))
        return

    corpus = sorted(Path(args.corpus_dir).glob("*.xml"))
    if len(corpus) < 10:
        raise SystemExit("need at least 10 corpus files, found %s" % len(corpus))
    binary = args.binary or os.environ.get("RSSNEWS_FEED_PARSER_BINARY") or str(ROOT / "rust/target/release/feed_core")
    rng = random.Random(args.seed)
    pairs = [(path, mode) for path in corpus for mode in MODES]
    rng.shuffle(pairs)
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT)
    env.setdefault("RSSNEWS_FEED_PARSER_TEST_BINARY", "1")
    env.setdefault("RSSNEWS_FEED_PARSER_BINARY", binary)
    if not env.get("RUNTIME_COMMIT"):
        try:
            env["RUNTIME_COMMIT"] = subprocess.check_output(["git", "-C", str(ROOT), "rev-parse", "HEAD"], text=True).strip()
        except Exception:
            env["RUNTIME_COMMIT"] = "unknown"
    env.setdefault("APP_VERSION", "0.58.0-rc.1")
    rows = []
    for index, (path, mode) in enumerate(pairs, 1):
        command = [
            sys.executable, str(Path(__file__).resolve()), "--worker", mode,
            "--input", str(path), "--iterations", str(args.iterations), "--binary", binary,
        ]
        proc = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
        if proc.returncode != 0:
            rows.append({"mode": mode, "corpus": path.name, "error": proc.stderr[-500:]})
            continue
        rows.append(json.loads(proc.stdout.strip().splitlines()[-1]))
        if index % 12 == 0:
            print("completed %s/%s" % (index, len(pairs)), file=sys.stderr)
    summary = {}
    for mode in MODES:
        selected = [row for row in rows if row.get("mode") == mode and "error" not in row]
        walls = [x for row in selected for x in row.get("wall_samples_ms", [])]
        summary[mode] = {
            "samples": len(walls),
            "corpora": len(selected),
            "p50_ms": round(statistics.median(walls), 3) if walls else 0,
            "p95_ms": round(percentile(walls, 95), 3) if walls else 0,
            "mean_ms": round(statistics.mean(walls), 3) if walls else 0,
            "mean_parent_cpu_ms_per_parse": round(statistics.mean([r["parent_cpu_ms_per_parse"] for r in selected]), 4) if selected else 0,
            "mean_child_cpu_ms_per_parse": round(statistics.mean([r["child_cpu_ms_per_parse"] for r in selected]), 4) if selected else 0,
            "mean_total_cpu_ms_per_parse": round(statistics.mean([r["total_cpu_ms_per_parse"] for r in selected]), 4) if selected else 0,
            "max_parent_peak_rss_kb": max([r["parent_peak_rss_kb"] for r in selected], default=0),
            "max_child_peak_rss_kb": max([r["child_peak_rss_kb"] for r in selected], default=0),
            "max_peak_rss_upper_bound_kb": max([r["peak_rss_upper_bound_kb"] for r in selected], default=0),
            "fallback_count": sum(r.get("fallback_count", 0) for r in selected),
            "error_count": sum(len(r.get("errors", [])) for r in selected) + sum(1 for row in rows if row.get("mode") == mode and "error" in row),
            "actual_used": sorted({u for row in selected for u in row.get("actual_used", [])}),
        }
    report = {
        "schema": "newsblur.feed_bench.v1",
        "iterations_per_corpus": args.iterations,
        "corpus_count": len(corpus),
        "corpus": [{"name": p.name, "bytes": p.stat().st_size} for p in corpus],
        "binary": binary,
        "binary_size": Path(binary).stat().st_size if Path(binary).exists() else None,
        "order": "seeded shuffle (seed=%s), fresh worker per corpus+mode" % args.seed,
        "warmup": 2,
        "diagnostics_cache_writes": False,
        "note": "rust_only is an offline candidate; production modes remain python/shadow/rust_canary. Parent RSS is worker peak; child RSS is RUSAGE_CHILDREN high-water; upper bound is their sum.",
        "summary": summary,
        "rows": rows,
    }
    text = json.dumps(report, indent=2, sort_keys=True)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(text + "\n")
    print(json.dumps({"summary": summary, "out": args.out}, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
