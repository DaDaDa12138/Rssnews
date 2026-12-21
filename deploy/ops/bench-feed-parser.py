#!/usr/bin/env python3
"""Benchmark the Python/Rust feed parser adapter on one already-fetched XML file.

Usage: /venv/bin/python deploy/ops/bench-feed-parser.py --input /tmp/feed.xml \
          --iterations 20 --feed-id 1 > bench.json

The script never fetches a URL and never writes a feed. It measures the public
adapter in python/shadow/rust_canary modes plus a raw feed_core subprocess.
"""
from __future__ import annotations

import argparse
import json
import os
import resource
import statistics
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from utils import feed_parser_adapter as adapter  # noqa: E402


def percentile(values, pct):
    values = sorted(values)
    if not values:
        return 0.0
    index = max(0, min(len(values) - 1, int(round((pct / 100.0) * (len(values) - 1)))))
    return values[index]


def cpu_seconds():
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    return usage.ru_utime + usage.ru_stime, usage.ru_maxrss


def measure_adapter(raw, mode, iterations, feed_id):
    os.environ["RSSNEWS_FEED_PARSER_MODE"] = mode
    os.environ["RSSNEWS_FEED_PARSER_ALLOWLIST"] = str(feed_id)
    os.environ["RSSNEWS_FEED_PARSER_BINARY"] = os.environ.get(
        "RSSNEWS_FEED_PARSER_BINARY", "/usr/local/bin/feed_core"
    )
    for _ in range(2):
        adapter.parse_xml(raw, feed_id=feed_id)
    walls = []
    cpu_before, rss_before = cpu_seconds()
    result = None
    for _ in range(iterations):
        started = time.perf_counter()
        result = adapter.parse_xml(raw, feed_id=feed_id)
        walls.append(time.perf_counter() - started)
    cpu_after, rss_after = cpu_seconds()
    entries = len(getattr(result, "entries", []) or [])
    total = sum(walls)
    return {
        "mode": mode,
        "iterations": iterations,
        "entries": entries,
        "p50_ms": round(statistics.median(walls) * 1000, 3),
        "p95_ms": round(percentile(walls, 95) * 1000, 3),
        "mean_ms": round(statistics.mean(walls) * 1000, 3),
        "throughput_entries_per_s": round(entries * iterations / total, 1) if total else 0,
        "child_cpu_s_per_parse": round((cpu_after - cpu_before) / iterations, 4),
        "child_max_rss_kb": max(rss_before, rss_after),
    }


def measure_raw(raw, iterations):
    binary = adapter.parser_binary()
    if not binary:
        return {"error": "binary_not_found"}
    args = [
        str(binary),
        "--max-input-bytes", str(adapter.DEFAULT_MAX_INPUT_BYTES),
        "--max-entries", str(adapter.DEFAULT_MAX_ENTRIES),
        "--timeout-ms", str(adapter.DEFAULT_TIMEOUT_MS),
    ]
    for _ in range(2):
        subprocess.run(args, input=raw, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    walls = []
    cpu_before, rss_before = cpu_seconds()
    for _ in range(iterations):
        started = time.perf_counter()
        subprocess.run(args, input=raw, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        walls.append(time.perf_counter() - started)
    cpu_after, rss_after = cpu_seconds()
    return {
        "mode": "raw_binary",
        "binary": str(binary),
        "iterations": iterations,
        "p50_ms": round(statistics.median(walls) * 1000, 3),
        "p95_ms": round(percentile(walls, 95) * 1000, 3),
        "mean_ms": round(statistics.mean(walls) * 1000, 3),
        "child_cpu_s_per_parse": round((cpu_after - cpu_before) / iterations, 4),
        "child_max_rss_kb": max(rss_before, rss_after),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--iterations", type=int, default=20)
    parser.add_argument("--feed-id", type=int, default=1)
    args = parser.parse_args()
    raw = Path(args.input).read_bytes()
    report = {
        "input": args.input,
        "input_bytes": len(raw),
        "feed_id": args.feed_id,
        "iterations": args.iterations,
        "python": measure_adapter(raw, "python", args.iterations, args.feed_id),
        "shadow": measure_adapter(raw, "shadow", args.iterations, args.feed_id),
        "rust_canary": measure_adapter(raw, "rust_canary", args.iterations, args.feed_id),
        "raw_binary": measure_raw(raw, args.iterations),
        "parser_binary": str(adapter.parser_binary() or ""),
    }
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
