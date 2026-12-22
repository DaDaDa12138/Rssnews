#!/usr/bin/env python3
"""Profile-weighted cohort decision for the feed parser benchmark.

The analyzer is deliberately conservative: a cohort is marked ELIGIBLE only
when the measured candidate has no errors/fallbacks, covers enough production
weight, and improves p50/CPU without regressing p95. The deployment decision
stays SHADOW_ONLY unless the operator explicitly passes --allow-adoption.
"""
import argparse
import hashlib
import json
import math
from collections import defaultdict
from pathlib import Path


def finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def bucket(n):
    if not finite(n) or n <= 0:
        return "unknown"
    if n < 2048:
        return "<2KiB"
    if n < 16384:
        return "2-16KiB"
    if n < 65536:
        return "16-64KiB"
    if n < 262144:
        return "64-256KiB"
    if n < 1048576:
        return "256KiB-1MiB"
    if n < 4194304:
        return "1-4MiB"
    return ">=4MiB"


def wquantile(pairs, q):
    pairs = sorted((x, w) for x, w in pairs if finite(x) and finite(w) and w > 0)
    if not pairs:
        return None
    total = sum(w for _, w in pairs)
    target = q * total
    acc = 0.0
    for x, w in pairs:
        acc += w
        if acc >= target:
            return round(x, 3)
    return round(pairs[-1][0], 3)


def weighted(pairs):
    pairs = [(x, w) for x, w in pairs if finite(x) and finite(w) and w > 0]
    if not pairs:
        return None
    return round(sum(x * w for x, w in pairs) / sum(w for _, w in pairs), 4)


def summarize(rows):
    walls, cpu, rss = [], [], []
    errors = fallbacks = 0
    used = set()
    for row, weight in rows:
        if row.get("error") is not None or row.get("errors"):
            errors += 1
            continue
        for sample in row.get("wall_samples_ms") or []:
            if finite(sample) and sample > 0:
                walls.append((sample, weight / max(1, len(row["wall_samples_ms"]))))
        if finite(row.get("total_cpu_ms_per_parse")):
            cpu.append((row["total_cpu_ms_per_parse"], weight))
        if finite(row.get("peak_rss_upper_bound_kb")):
            rss.append((row["peak_rss_upper_bound_kb"], weight))
        fallbacks += int(row.get("fallback_count") or 0)
        used.update(row.get("actual_used") or [])
    return {
        "samples": len(walls),
        "p50_ms": wquantile(walls, 0.50),
        "p95_ms": wquantile(walls, 0.95),
        "weighted_mean_total_cpu_ms": weighted(cpu),
        "max_peak_rss_upper_bound_kb": max((x for x, _ in rss), default=0),
        "error_count": errors,
        "fallback_count": fallbacks,
        "actual_used": sorted(used),
    }


def pct(value, base):
    if not finite(value) or not finite(base) or base == 0:
        return None
    return round((value / base - 1.0) * 100.0, 1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bench", required=True)
    ap.add_argument("--profile", required=True)
    ap.add_argument("--corpus-dir", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--min-samples", type=int, default=30)
    ap.add_argument("--min-coverage", type=float, default=0.80)
    ap.add_argument("--allow-adoption", action="store_true")
    args = ap.parse_args()

    bench = json.load(open(args.bench))
    profile = json.load(open(args.profile))
    prod = profile.get("buckets") or {}
    if not isinstance(prod, dict) or not prod:
        raise SystemExit("profile has no buckets")
    active = int(profile.get("active_refresh_sources") or 0)
    if active <= 0:
        raise SystemExit("profile has no active refresh sources")

    files = sorted(Path(args.corpus_dir).glob("*.xml"))
    by_hash = defaultdict(list)
    for path in files:
        by_hash[hashlib.sha256(path.read_bytes()).hexdigest()].append(path.name)
    duplicates = [names for names in by_hash.values() if len(names) > 1]
    if duplicates:
        raise SystemExit("duplicate corpus payloads: %s" % duplicates)
    corpus_bytes = {path.name: path.stat().st_size for path in files}
    by_bucket = defaultdict(list)
    for name, size in corpus_bytes.items():
        by_bucket[bucket(size)].append(name)

    rows_by_mode = defaultdict(list)
    seen_rows = set()
    for row in bench.get("rows") or []:
        if not isinstance(row, dict):
            raise SystemExit("bench row is not an object")
        if row.get("corpus") not in corpus_bytes:
            raise SystemExit("bench row corpus not in --corpus-dir: %s" % row.get("corpus"))
        mode = row.get("mode")
        if mode not in ("python", "shadow", "rust_canary", "rust_only", "raw"):
            raise SystemExit("unknown bench mode: %r" % (mode,))
        key = (row.get("corpus"), mode)
        if key in seen_rows:
            raise SystemExit("duplicate bench row: %s/%s" % key)
        seen_rows.add(key)
        if row.get("errors") and not isinstance(row.get("errors"), list):
            raise SystemExit("bench errors must be a list: %s/%s" % key)
        if row.get("cold_error") not in (None, ""):
            raise SystemExit("bench cold_error must be empty: %s/%s" % key)
        if not isinstance(row.get("input_bytes"), int) or isinstance(row.get("input_bytes"), bool) or row["input_bytes"] <= 0:
            raise SystemExit("bench input_bytes missing/invalid: %s/%s" % key)
        if row["input_bytes"] != corpus_bytes[row["corpus"]]:
            raise SystemExit("bench input_bytes does not match corpus: %s/%s" % key)
        used = row.get("actual_used")
        expected_used = {
            "python": ["python"], "shadow": ["python"],
            "rust_canary": ["rust_canary"], "rust_only": ["rust_candidate"],
            "raw": ["rust_raw"],
        }[mode]
        if not isinstance(used, list) or sorted(used) != sorted(expected_used):
            raise SystemExit("bench actual_used mixed/unknown for %s/%s: %r" % (key[0], key[1], used))
        if not isinstance(row.get("iterations"), int) or isinstance(row.get("iterations"), bool) or row["iterations"] <= 0:
            raise SystemExit("bench iterations missing/invalid: %s/%s" % key)
        for field in ("fallback_count", "error_count"):
            value = row.get(field, 0)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise SystemExit("invalid %s: %s/%s" % (field, key[0], key[1]))
        rows_by_mode[mode].append(row)
    for mode in ("python", "shadow", "rust_canary", "rust_only", "raw"):
        have = {r["corpus"] for r in rows_by_mode.get(mode, [])}
        missing_rows = sorted(set(corpus_bytes) - have)
        if missing_rows:
            raise SystemExit("bench missing %s rows for: %s" % (mode, missing_rows[:5]))

    cohorts = {}
    missing = []
    all_buckets = sorted(set(by_bucket) | set(prod))
    for cohort in all_buckets:
        names = by_bucket.get(cohort, [])
        production_count = int(prod.get(cohort, 0) or 0)
        if production_count <= 0:
            missing.append({"cohort": cohort, "reason": "no production feeds"})
            continue
        if not names:
            missing.append({"cohort": cohort, "reason": "no corpus files"})
            continue
        weight = production_count / len(names)
        rows_for_names = {
            mode: {r["corpus"] for r in rows_by_mode.get(mode, []) if r.get("corpus") in names}
            for mode in ("python", "shadow", "rust_canary", "rust_only", "raw")
        }
        covered_names = set.intersection(*rows_for_names.values()) if rows_for_names else set()
        coverage = round(len(covered_names) / len(names), 4)
        modes = {}
        for mode in ("python", "shadow", "rust_canary", "rust_only", "raw"):
            selected = [(r, weight) for r in rows_by_mode.get(mode, []) if r.get("corpus") in names]
            if not selected:
                modes[mode] = {"samples": 0, "error_count": 1, "reason": "missing rows", "eligible": False}
                continue
            modes[mode] = summarize(selected)
            if modes[mode]["samples"] == 0:
                modes[mode]["eligible"] = False
        python = modes.get("python", {})
        for mode in ("shadow", "rust_canary", "rust_only"):
            m = modes.get(mode, {})
            m["p50_change_pct"] = pct(m.get("p50_ms"), python.get("p50_ms"))
            m["p95_change_pct"] = pct(m.get("p95_ms"), python.get("p95_ms"))
            m["cpu_change_pct"] = pct(m.get("weighted_mean_total_cpu_ms"), python.get("weighted_mean_total_cpu_ms"))
            reasons = []
            if m.get("samples", 0) < args.min_samples:
                reasons.append("insufficient_samples")
            if coverage < args.min_coverage:
                reasons.append("cohort_coverage_below_min")
            if m.get("error_count", 1) != 0:
                reasons.append("errors")
            if m.get("fallback_count", 1) != 0:
                reasons.append("fallbacks")
            if mode == "rust_only" and "rust_candidate" not in (m.get("actual_used") or []):
                reasons.append("not_rust_candidate")
            if m.get("p50_change_pct") is None or m["p50_change_pct"] > -20:
                reasons.append("p50_reduction_below_20pct")
            if m.get("p95_change_pct") is None or m["p95_change_pct"] > 5:
                reasons.append("p95_regression_over_5pct")
            if m.get("cpu_change_pct") is None or m["cpu_change_pct"] >= 0:
                reasons.append("cpu_not_reduced")
            m["gate_reasons"] = reasons
            m["eligible"] = not reasons
        cohorts[cohort] = {
            "production_feeds": production_count,
            "weight_per_file": round(weight, 6),
            "weight_share": round(production_count / active, 4),
            "coverage": round(coverage, 4),
            "files": names,
            "modes": modes,
        }

    covered_weight = sum(c["production_feeds"] for c in cohorts.values())
    profile_coverage = round(min(1.0, covered_weight / active), 4)
    # A cohort contributes to benchmark coverage only when all required modes
    # ran and its rust_only samples meet the sample floor. Profile coverage is
    # reported separately so a complete profile cannot mask missing rows.
    benchmark_weight = sum(
        c["production_feeds"] for c in cohorts.values()
        if all(c["modes"].get(mode, {}).get("samples", 0) >= args.min_samples
               for mode in ("python", "shadow", "rust_canary", "rust_only", "raw"))
    )
    benchmark_coverage = round(min(1.0, benchmark_weight / active), 4)
    eligible = [
        name for name, c in cohorts.items()
        if c["modes"].get("rust_only", {}).get("eligible")
    ]
    all_eligible = bool(cohorts) and len(eligible) == len(cohorts)
    raw_hashes = {
        "bench_sha256": hashlib.sha256(Path(args.bench).read_bytes()).hexdigest(),
        "profile_sha256": hashlib.sha256(Path(args.profile).read_bytes()).hexdigest(),
        "corpus_sha256": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in files},
    }
    out = {
        "schema": "newsblur.r44.cohort_analysis.v1",
        "bench": args.bench,
        "profile": args.profile,
        "corpus_dir": args.corpus_dir,
        "raw_hashes": raw_hashes,
        "unique_corpus_files": len(files),
        "duplicates": duplicates,
        "production_buckets": prod,
        "active_refresh_sources": active,
        "covered_production_feeds": covered_weight,
        "coverage": profile_coverage,
        "profile_coverage": profile_coverage,
        "benchmark_coverage": benchmark_coverage,
        "min_samples": args.min_samples,
        "min_coverage": args.min_coverage,
        "missing_cohorts": missing,
        "cohorts": cohorts,
        "decision": "SHADOW_ONLY",
        "adoption_allowed": False,
        "production_promotion_allowed": False,
        "decision_reason": "Default remains SHADOW_ONLY; production promotion requires a separate reviewed change.",
    }
    if args.allow_adoption:
        # This is a review signal, never a production switch. Promotion is a
        # separate code/config change with its own canary and rollback.
        out["review_eligible"] = bool(all_eligible and benchmark_coverage >= args.min_coverage)
        out["eligible_cohorts"] = eligible
        out["decision"] = "ELIGIBLE_FOR_REVIEW" if out["review_eligible"] else "SHADOW_ONLY"
    Path(args.out).write_text(json.dumps(out, indent=2, sort_keys=True) + "\n")
    print(json.dumps(out, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
