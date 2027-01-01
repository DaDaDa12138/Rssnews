#!/usr/bin/env python3
"""Final job gate: fail unless sanitized summary proves every stage, chain and cleanup passed."""

import argparse
import json
import pathlib
import sys


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--evidence-dir", required=True)
    args = parser.parse_args()
    evidence = pathlib.Path(args.evidence_dir)
    summary_path = evidence / "job-summary.json"
    reasons = []
    summary = None
    if not summary_path.is_file():
        reasons.append("job_summary_missing")
    else:
        try:
            summary = json.loads(summary_path.read_text())
        except Exception:
            reasons.append("job_summary_invalid_json")
    if isinstance(summary, dict):
        if summary.get("overall_ok") is not True:
            reasons.append("overall_ok_not_true")
        if summary.get("stages_missing") not in ([], None):
            reasons.append("stages_missing")
        if summary.get("chain_ok") is not True:
            reasons.append("chain_failed")
        if summary.get("cleanup_ok") is not True:
            reasons.append("cleanup_failed")
        stages = summary.get("stages") if isinstance(summary.get("stages"), dict) else {}
        if not stages or any(not isinstance(v, dict) or v.get("ok") is not True for v in stages.values()):
            reasons.append("stage_failed")
    ok = not reasons
    payload = {
        "schema": "kh-image-check-final-gate-v1",
        "ok": ok,
        "reasons": reasons,
        "failed_stage": summary.get("failed_stage") if isinstance(summary, dict) else "summary",
        "failure_category": summary.get("failure_category") if isinstance(summary, dict) else "summary_missing_or_invalid",
    }
    (evidence / "final-gate.json").write_text(json.dumps(payload, indent=2) + "\n")
    print("FINAL_GATE_" + ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
