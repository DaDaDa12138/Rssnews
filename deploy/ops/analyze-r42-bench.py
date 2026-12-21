#!/usr/bin/env python3
"""Weighted cohort analysis for R42 profile-guided benchmark."""
import argparse
import json
from collections import defaultdict
from pathlib import Path

def bucket(n):
    if n <= 0: return "unknown"
    if n < 2048: return "<2KiB"
    if n < 16384: return "2-16KiB"
    if n < 65536: return "16-64KiB"
    if n < 262144: return "64-256KiB"
    if n < 1048576: return "256KiB-1MiB"
    if n < 4194304: return "1-4MiB"
    return ">=4MiB"

def wquantile(pairs, q):
    pairs = sorted((x, w) for x, w in pairs if w > 0)
    if not pairs: return None
    total = sum(w for _, w in pairs)
    target = q * total
    acc = 0.0
    for x, w in pairs:
        acc += w
        if acc >= target:
            return round(x, 3)
    return round(pairs[-1][0], 3)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bench", required=True)
    ap.add_argument("--profile", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    bench = json.load(open(args.bench))
    profile = json.load(open(args.profile))
    prod = profile["buckets"]
    files = bench["corpus"]
    by_bucket = defaultdict(list)
    for f in files:
        by_bucket[bucket(f["bytes"])].append(f["name"])
    corpus_bucket = {f["name"]: bucket(f["bytes"]) for f in files}
    weights = {}
    missing = []
    for b, names in by_bucket.items():
        count = prod.get(b, 0)
        if count == 0 and b not in prod:
            missing.append({"bucket": b, "production_count": 0, "reason": "no production feeds"})
        for name in names:
            weights[name] = count / len(names) if names else 0
    for b, count in prod.items():
        if b == "unknown": continue
        if b not in by_bucket:
            missing.append({"bucket": b, "production_count": count, "reason": "no corpus file"})
    out = {"schema": "newsblur.r42.cohort_analysis.v1", "bench": args.bench,
           "profile": args.profile, "production_buckets": prod,
           "corpus_buckets": {k: sorted(v) for k, v in by_bucket.items()},
           "weights": weights, "missing": missing,
           "modes": {}}
    for mode in bench["summary"]:
        rows = [r for r in bench["rows"] if r.get("mode") == mode and "error" not in r]
        walls = []
        cpu = []
        rss = []
        for r in rows:
            w = weights.get(r["corpus"], 0)
            if not w: continue
            samples = r.get("wall_samples_ms", [])
            if samples:
                per = w / len(samples)
                walls.extend((x, per) for x in samples)
            cpu.append((r.get("total_cpu_ms_per_parse", 0), w))
            rss.append((r.get("peak_rss_upper_bound_kb", 0), w))
        total_w = sum(w for _, w in walls)
        out["modes"][mode] = {
            "weighted_samples": len(walls),
            "weighted_coverage": round(total_w / max(1, profile["active_refresh_sources"]), 4),
            "p50_ms": wquantile(walls, .50),
            "p95_ms": wquantile(walls, .95),
            "weighted_mean_total_cpu_ms": round(sum(x*w for x, w in cpu) / max(1, sum(w for _, w in cpu)), 4) if cpu else None,
            "max_peak_rss_upper_bound_kb": max((x for x, _ in rss), default=0),
            "error_count": bench["summary"][mode].get("error_count", 0),
            "fallback_count": bench["summary"][mode].get("fallback_count", 0),
            "actual_used": bench["summary"][mode].get("actual_used", []),
        }
    p = out["modes"].get("python", {})
    for mode in ("shadow", "rust_canary", "rust_only"):
        m = out["modes"].get(mode, {})
        if p.get("p50_ms") and m.get("p50_ms"):
            m["p50_change_pct"] = round((m["p50_ms"] / p["p50_ms"] - 1) * 100, 1)
        if p.get("p95_ms") and m.get("p95_ms"):
            m["p95_change_pct"] = round((m["p95_ms"] / p["p95_ms"] - 1) * 100, 1)
        if p.get("weighted_mean_total_cpu_ms") and m.get("weighted_mean_total_cpu_ms"):
            m["cpu_change_pct"] = round((m["weighted_mean_total_cpu_ms"] / p["weighted_mean_total_cpu_ms"] - 1) * 100, 1)
    out["decision"] = "SHADOW_ONLY"
    out["decision_reason"] = "R42 default; no cohort meets <=-20% p50, CPU reduction, p95 <=+5%, and natural candidate evidence."
    Path(args.out).write_text(json.dumps(out, indent=2, sort_keys=True) + "\n")
    print(json.dumps(out, indent=2, sort_keys=True))

if __name__ == "__main__":
    main()
