#!/usr/bin/env python3
"""Strict profile-weighted cohort analysis for the feed parser benchmark.

This tool is an offline review aid.  It validates the complete benchmark
matrix before computing any statistic, binds every row to the bytes on disk,
and never mutates production configuration.  A valid benchmark can make a
cohort *eligible for offline review*; it cannot promote production parsing.
"""
import argparse
import datetime
import hashlib
import json
import math
from collections import defaultdict
from pathlib import Path

MODES = ("python", "shadow", "rust_canary", "rust_only", "raw")
EXPECTED_USED = {
    "python": ["python"],
    "shadow": ["python"],
    "rust_canary": ["rust_canary"],
    "rust_only": ["rust_candidate"],
    "raw": ["rust_raw"],
}
BUCKET_NAMES = (
    "<2KiB", "2-16KiB", "16-64KiB", "64-256KiB",
    "256KiB-1MiB", "1-4MiB", ">=4MiB", "unknown",
)
ANALYZER_SCHEMA = "newsblur.r45.cohort_analysis.v1"
BENCH_SCHEMAS = ("newsblur.feed_bench.v1",)
PROFILE_SCHEMAS = ("newsblur.feed_workload_profile.v1",)
PROFILE_MAX_AGE_DAYS = 7


def finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def integer(value):
    return isinstance(value, int) and not isinstance(value, bool)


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


def pct(value, base):
    if not finite(value) or not finite(base) or base == 0:
        return None
    return round((value / base - 1.0) * 100.0, 1)


def summarize(rows, weight_per_file):
    walls, cpu, rss = [], [], []
    errors = fallbacks = 0
    used = set()
    valid_rows = 0
    for row in rows:
        errors += int(row["_error_count"])
        fallbacks += int(row["fallback_count"])
        used.update(row["actual_used"])
        if row["_error_count"] or row["fallback_count"]:
            continue
        valid_rows += 1
        samples = row["wall_samples_ms"]
        per_sample = weight_per_file / max(1, len(samples))
        for sample in samples:
            walls.append((sample, per_sample))
        if finite(row.get("total_cpu_ms_per_parse")):
            cpu.append((row["total_cpu_ms_per_parse"], weight_per_file))
        if finite(row.get("peak_rss_upper_bound_kb")):
            rss.append((row["peak_rss_upper_bound_kb"], weight_per_file))
    return {
        "rows": len(rows),
        "valid_rows": valid_rows,
        "samples": len(walls),
        "p50_ms": wquantile(walls, 0.50),
        "p95_ms": wquantile(walls, 0.95),
        "weighted_mean_total_cpu_ms": weighted(cpu),
        "max_peak_rss_upper_bound_kb": max((x for x, _ in rss), default=0),
        "error_count": errors,
        "fallback_count": fallbacks,
        "actual_used": sorted(used),
    }


def load_json(path):
    try:
        return json.loads(Path(path).read_text())
    except Exception as exc:
        raise ValueError("cannot read JSON %s: %s" % (path, exc))


def validate_row(row, corpus_bytes, corpus_hashes, key, errors):
    where = "%s/%s" % key
    mode = row.get("mode")
    if mode not in MODES:
        errors.append("unknown bench mode: %r" % (mode,))
        return False
    name = row.get("corpus")
    if name not in corpus_bytes:
        errors.append("bench row corpus not in --corpus-dir: %s" % name)
        return False
    if not integer(row.get("iterations")) or row["iterations"] <= 0:
        errors.append("bench iterations missing/invalid: %s" % where)
        return False
    samples = row.get("wall_samples_ms")
    if not isinstance(samples, list) or len(samples) != row["iterations"]:
        errors.append("wall_samples length must equal iterations: %s" % where)
        return False
    if any(not finite(x) or x <= 0 for x in samples):
        errors.append("wall_samples must be finite and > 0: %s" % where)
        return False
    if not integer(row.get("input_bytes")) or row["input_bytes"] <= 0:
        errors.append("bench input_bytes missing/invalid: %s" % where)
        return False
    if row["input_bytes"] != corpus_bytes[name]:
        errors.append("bench input_bytes does not match corpus: %s" % where)
        return False
    if "input_sha256" in row and row["input_sha256"] != corpus_hashes[name]:
        errors.append("bench input_sha256 does not match corpus: %s" % where)
        return False
    if "corpus_sha256" in row and row["corpus_sha256"] != corpus_hashes[name]:
        errors.append("bench corpus_sha256 does not match corpus: %s" % where)
        return False
    used = row.get("actual_used")
    if not isinstance(used, list) or sorted(used) != sorted(EXPECTED_USED[mode]):
        errors.append("actual_used mixed/unknown for %s: %r" % (where, used))
        return False
    errs = row.get("errors", [])
    if not isinstance(errs, list):
        errors.append("bench errors must be a list: %s" % where)
        return False
    error_count = row.get("error_count", len(errs))
    if not integer(error_count) or error_count < 0:
        errors.append("invalid error_count: %s" % where)
        return False
    if error_count != len(errs):
        errors.append("error_count does not match errors length: %s" % where)
        return False
    if row.get("error") not in (None, "") and not errs:
        errors.append("error field without errors entry: %s" % where)
        return False
    if row.get("cold_error") not in (None, ""):
        errors.append("bench cold_error must be empty: %s" % where)
        return False
    if "cold_wall_ms" in row and (not finite(row["cold_wall_ms"]) or row["cold_wall_ms"] < 0):
        errors.append("cold_wall_ms invalid: %s" % where)
        return False
    if not integer(row.get("fallback_count")) or row["fallback_count"] < 0:
        errors.append("invalid fallback_count: %s" % where)
        return False
    for field in ("total_cpu_ms_per_parse", "parent_cpu_ms_per_parse", "child_cpu_ms_per_parse"):
        if field in row and (not finite(row[field]) or row[field] < 0):
            errors.append("%s must be finite and >= 0: %s" % (field, where))
            return False
    if "total_cpu_ms_per_parse" not in row:
        errors.append("missing total_cpu_ms_per_parse: %s" % where)
        return False
    if mode == "python" and not (row["total_cpu_ms_per_parse"] > 0):
        errors.append("python baseline CPU must be positive: %s" % where)
        return False
    if not finite(row.get("peak_rss_upper_bound_kb")) or row["peak_rss_upper_bound_kb"] <= 0:
        errors.append("peak_rss_upper_bound_kb must be positive: %s" % where)
        return False
    entries = row.get("entries")
    if entries is not None and (not isinstance(entries, list) or any(not integer(x) or x < 0 for x in entries)):
        errors.append("entries must be non-negative integers: %s" % where)
        return False
    row["_error_count"] = error_count
    row["_corpus_sha256"] = corpus_hashes[name]
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bench", required=True)
    ap.add_argument("--profile", required=True)
    ap.add_argument("--corpus-dir", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--min-samples", type=int, default=30)
    ap.add_argument("--min-coverage", type=float, default=0.80)
    ap.add_argument("--allow-adoption", action="store_true")
    ap.add_argument("--e2e-evidence", default=None)
    args = ap.parse_args()

    errors = []
    if args.min_samples <= 0:
        errors.append("min-samples must be positive")
    if not (0 < args.min_coverage <= 1):
        errors.append("min-coverage must be in (0, 1]")

    bench = load_json(args.bench)
    profile = load_json(args.profile)
    if not isinstance(bench, dict):
        raise SystemExit("bench must be a JSON object")
    if not isinstance(profile, dict):
        raise SystemExit("profile must be a JSON object")

    rows = bench.get("rows")
    if not isinstance(rows, list) or not rows:
        errors.append("bench rows missing/empty")

    files = sorted(Path(args.corpus_dir).glob("*.xml"))
    if not files:
        errors.append("corpus directory has no XML files")
    by_hash = defaultdict(list)
    corpus_bytes = {}
    corpus_hashes = {}
    for path in files:
        data = path.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        by_hash[digest].append(path.name)
        corpus_bytes[path.name] = len(data)
        corpus_hashes[path.name] = digest
    duplicates = [names for names in by_hash.values() if len(names) > 1]
    if duplicates:
        errors.append("duplicate corpus payloads: %s" % duplicates)

    bench_schema = bench.get("schema")
    bench_legacy = bench_schema is None
    if bench_schema is not None and bench_schema not in BENCH_SCHEMAS:
        errors.append("unsupported bench schema: %r" % (bench_schema,))
    if isinstance(bench.get("corpus"), list):
        declared = {}
        for item in bench["corpus"]:
            if not isinstance(item, dict) or not isinstance(item.get("name"), str):
                errors.append("invalid bench corpus declaration")
                continue
            declared[item["name"]] = item
        if set(declared) != set(corpus_bytes):
            errors.append("bench corpus declaration does not match --corpus-dir")
        for name, item in declared.items():
            if name in corpus_bytes and item.get("bytes") != corpus_bytes[name]:
                errors.append("bench corpus bytes do not match file: %s" % name)
            if "sha256" in item and item["sha256"] != corpus_hashes.get(name):
                errors.append("bench corpus sha256 does not match file: %s" % name)
    if "iterations_per_corpus" in bench and isinstance(rows, list):
        declared_iterations = bench["iterations_per_corpus"]
        if not integer(declared_iterations) or declared_iterations <= 0:
            errors.append("iterations_per_corpus invalid")
        elif any(r.get("iterations") != declared_iterations for r in rows if isinstance(r, dict)):
            errors.append("row iterations do not match iterations_per_corpus")

    profile_schema = profile.get("schema")
    profile_legacy = profile_schema is None
    if profile_schema is not None and profile_schema not in PROFILE_SCHEMAS:
        errors.append("unsupported profile schema: %r" % (profile_schema,))
    prod = profile.get("buckets")
    if not isinstance(prod, dict) or not prod:
        errors.append("profile has no buckets")
        prod = {}
    active = profile.get("active_refresh_sources")
    if not integer(active) or active <= 0:
        errors.append("profile has no active refresh sources")
        active = 0
    for name, count in prod.items():
        if name not in BUCKET_NAMES:
            errors.append("profile has unknown bucket: %r" % (name,))
        if not integer(count) or count < 0:
            errors.append("profile bucket count invalid: %r" % (name,))
    bucket_sum = sum(c for c in prod.values() if integer(c))
    if active and bucket_sum != active:
        errors.append("profile bucket sum %s != active_refresh_sources %s" % (bucket_sum, active))

    generated_at = profile.get("generated_at")
    profile_age_days = None
    profile_stale = False
    if generated_at is not None:
        try:
            stamp = datetime.datetime.fromisoformat(str(generated_at).replace("Z", "+00:00"))
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=datetime.timezone.utc)
            age = datetime.datetime.now(datetime.timezone.utc) - stamp.astimezone(datetime.timezone.utc)
            profile_age_days = round(age.total_seconds() / 86400.0, 3)
            profile_stale = age.total_seconds() > PROFILE_MAX_AGE_DAYS * 86400
            if age.total_seconds() < 0:
                errors.append("profile generated_at is in the future")
        except Exception:
            errors.append("profile generated_at is invalid")

    rows_by_mode = defaultdict(list)
    seen_rows = set()
    if isinstance(rows, list):
        for row in rows:
            if not isinstance(row, dict):
                errors.append("bench row is not an object")
                continue
            name = row.get("corpus")
            mode = row.get("mode")
            key = (name, mode)
            if key in seen_rows:
                errors.append("duplicate bench row: %s/%s" % key)
                continue
            seen_rows.add(key)
            if validate_row(row, corpus_bytes, corpus_hashes, key, errors):
                rows_by_mode[mode].append(row)
    for mode in MODES:
        have = {r["corpus"] for r in rows_by_mode.get(mode, [])}
        missing_rows = sorted(set(corpus_bytes) - have)
        if missing_rows:
            errors.append("missing %s rows for: %s" % (mode, missing_rows[:5]))

    if errors:
        raise SystemExit("; ".join(errors))

    by_bucket = defaultdict(list)
    for name, size in corpus_bytes.items():
        by_bucket[bucket(size)].append(name)

    cohorts = {}
    missing = []
    for cohort in sorted(set(by_bucket) | set(prod)):
        names = sorted(by_bucket.get(cohort, []))
        production_count = int(prod.get(cohort, 0) or 0)
        if production_count <= 0:
            missing.append({"cohort": cohort, "reason": "no production feeds"})
            continue
        if not names:
            missing.append({"cohort": cohort, "reason": "no corpus files"})
            continue
        weight = production_count / len(names)
        modes = {}
        for mode in MODES:
            selected = [r for r in rows_by_mode.get(mode, []) if r.get("corpus") in names]
            modes[mode] = summarize(selected, weight)
            modes[mode]["input_sha256"] = {r["corpus"]: r["_corpus_sha256"] for r in selected}
        python = modes["python"]
        for mode in ("shadow", "rust_canary", "rust_only"):
            m = modes[mode]
            m["p50_change_pct"] = pct(m.get("p50_ms"), python.get("p50_ms"))
            m["p95_change_pct"] = pct(m.get("p95_ms"), python.get("p95_ms"))
            m["cpu_change_pct"] = pct(m.get("weighted_mean_total_cpu_ms"), python.get("weighted_mean_total_cpu_ms"))
            reasons = []
            if python["error_count"] or python["fallback_count"]:
                reasons.append("baseline_invalid")
            if python["samples"] < args.min_samples:
                reasons.append("baseline_insufficient_samples")
            if m["samples"] < args.min_samples:
                reasons.append("insufficient_samples")
            if m["error_count"]:
                reasons.append("errors")
            if m["fallback_count"]:
                reasons.append("fallbacks")
            if mode == "rust_only" and "rust_candidate" not in m["actual_used"]:
                reasons.append("not_rust_candidate")
            if m.get("p50_change_pct") is None or m["p50_change_pct"] > -20:
                reasons.append("p50_reduction_below_20pct")
            if m.get("p95_change_pct") is None or m["p95_change_pct"] > 5:
                reasons.append("p95_regression_over_5pct")
            if m.get("cpu_change_pct") is None or m["cpu_change_pct"] >= 0:
                reasons.append("cpu_not_reduced")
            m["gate_reasons"] = reasons
            m["eligible"] = not reasons
            m["offline_perf_eligible"] = not reasons
        cohorts[cohort] = {
            "production_feeds": production_count,
            "weight_per_file": round(weight, 6),
            "weight_share": round(production_count / active, 4),
            "files": names,
            "modes": modes,
        }

    covered_weight = sum(c["production_feeds"] for c in cohorts.values())
    profile_coverage = round(covered_weight / active, 4) if active else 0.0
    benchmark_weight = 0.0
    for c in cohorts.values():
        valid = all(
            c["modes"].get(mode, {}).get("samples", 0) >= args.min_samples
            and c["modes"].get(mode, {}).get("error_count", 0) == 0
            for mode in MODES
        )
        if valid:
            benchmark_weight += c["production_feeds"]
    benchmark_coverage = round(benchmark_weight / active, 4) if active else 0.0
    eligible = sorted(name for name, c in cohorts.items() if c["modes"]["rust_only"]["eligible"])
    all_eligible = bool(cohorts) and len(eligible) == len(cohorts)
    production_prerequisites_met = bool(
        all_eligible and profile_coverage == 1.0 and benchmark_coverage == 1.0
        and not profile_stale and not bench_legacy and not profile_legacy
    )
    e2e_verified = False
    if args.e2e_evidence:
        try:
            e2e = load_json(args.e2e_evidence)
            e2e_verified = bool(e2e.get("same_oci") and e2e.get("rust_first") and e2e.get("python"))
        except Exception as exc:
            errors.append("cannot read e2e evidence: %s" % exc)
    if errors:
        raise SystemExit("; ".join(errors))
    production_prerequisites_met = bool(production_prerequisites_met and e2e_verified)

    raw_hashes = {
        "bench_sha256": hashlib.sha256(Path(args.bench).read_bytes()).hexdigest(),
        "profile_sha256": hashlib.sha256(Path(args.profile).read_bytes()).hexdigest(),
        "corpus_sha256": corpus_hashes,
        "e2e_sha256": hashlib.sha256(Path(args.e2e_evidence).read_bytes()).hexdigest() if args.e2e_evidence else None,
    }
    out = {
        "schema": ANALYZER_SCHEMA,
        "data_valid": True,
        "validation_errors": [],
        "bench": args.bench,
        "profile": args.profile,
        "corpus_dir": args.corpus_dir,
        "raw_hashes": raw_hashes,
        "inputs": {
            "bench_schema": bench_schema,
            "profile_schema": profile_schema,
            "legacy_inputs": bool(bench_legacy or profile_legacy),
            "profile_generated_at": generated_at,
            "profile_age_days": profile_age_days,
            "profile_stale": profile_stale,
            "row_input_binding": "corpus filename+bytes; optional row input_sha256 verified",
        },
        "unique_corpus_files": len(files),
        "duplicates": duplicates,
        "production_buckets": prod,
        "profile_denominator": {
            "active_refresh_sources": active,
            "bucket_sum": bucket_sum,
            "unknown": int(prod.get("unknown", 0) or 0),
            "matches_active": bucket_sum == active,
        },
        "active_refresh_sources": active,
        "covered_production_feeds": covered_weight,
        "coverage": profile_coverage,
        "profile_coverage": profile_coverage,
        "benchmark_coverage": benchmark_coverage,
        "min_samples": args.min_samples,
        "min_coverage": args.min_coverage,
        "missing_cohorts": missing,
        "cohorts": cohorts,
        "offline_perf_eligible": eligible,
        "priority_eligible": sorted(set(eligible) & {"64-256KiB", "16-64KiB", "256KiB-1MiB"}),
        "adoption_priority": [
            {"cohort": "64-256KiB", "action": "first"},
            {"cohort": "16-64KiB", "action": "second"},
            {"cohort": "256KiB-1MiB", "action": "second"},
            {"cohort": "2-16KiB", "action": "keep_python"},
            {"cohort": "1-4MiB", "action": "not_prioritized"},
            {"cohort": ">=4MiB", "action": "no"},
            {"cohort": "unknown", "action": "no"},
        ],
        "production_prerequisites_met": production_prerequisites_met,
        "e2e_verified": e2e_verified,
        "operator_review": False,
        "decision": "SHADOW_ONLY",
        "adoption_allowed": False,
        "production_promotion_allowed": False,
        "decision_reason": "Default remains SHADOW_ONLY; production promotion requires a separate reviewed change.",
    }
    if args.allow_adoption:
        # Review signal only.  This flag can never promote or mutate config.
        out["review_eligible"] = bool(
            all_eligible and benchmark_coverage >= args.min_coverage and profile_coverage >= args.min_coverage
        )
        out["eligible_cohorts"] = eligible
        out["decision"] = "ELIGIBLE_FOR_REVIEW" if out["review_eligible"] else "SHADOW_ONLY"
    Path(args.out).write_text(json.dumps(out, indent=2, sort_keys=True) + "\n")
    print(json.dumps(out, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
