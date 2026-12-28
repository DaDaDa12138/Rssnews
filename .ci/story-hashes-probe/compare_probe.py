#!/usr/bin/env python3
"""Compare base and candidate story_hashes probe JSON outputs.

Usage:
    python3 compare_probe.py base-probe.json candidate-probe.json \
        [--out-json compare.json] [--out-markdown report.md] \
        [--contract branch-contract.json]

Checks:
  * every scenario and manual-unread priority output has identical sha256/count;
  * metrics fields match (duration_ms excluded);
  * call-layer command counts show the expected uU/zU/ZREVRANGE delta and the
    chunk pipeline stays identical;
  * server-side Redis INFO commandstats show the same expected delta and all
    other commands stay identical;
  * exact-key cleanup audit passes for both runs and network guard was active;
  * writes an archival JSON/markdown result including P50/P95 and limitations.
"""

import argparse
import json
import sys


LIMITATIONS = [
    "Synthetic fixture only (100 feeds, 40 manual-unread feeds, 30 stories/feed); fixed feed ids/timestamps/story hashes; no real user data.",
    "Only one sequential pass in one GitHub-hosted runner, base runs before candidate; order, warm-up and runner noise are not controlled. Latency P50/P95 are descriptive samples only, not a benchmark or speedup claim; no broad benchmark was added.",
    "Call-layer command counts count client-issued methods/queued pipeline commands; server-side commandstats are Redis INFO commandstats deltas around one call and include pipeline MULTI/EXEC overhead. Server comparison excludes infrastructure PING and INFO while keeping MULTI/EXEC and business commands; INFO snapshots are outside latency and the INFO command itself is excluded from deltas.",
    "Local no-service simulation is not part of the real Redis/PostgreSQL metrics.",
    "Temporary CI/probe increment must be dropped before merge; product diff remains the two whitelisted files.",
]

INFRA_COMMANDS = ("ping", "info")


def server_calls(server_commandstats):
    return {
        command: fields.get("calls")
        for command, fields in server_commandstats.items()
        if command not in INFRA_COMMANDS
    }


def load_json(path):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def compare_outputs(base, cand, errors):
    base_scenarios = {item["label"]: item for item in base["scenarios"]}
    cand_scenarios = {item["label"]: item for item in cand["scenarios"]}
    if set(base_scenarios) != set(cand_scenarios):
        errors.append("scenario labels differ: %s vs %s" % (sorted(base_scenarios), sorted(cand_scenarios)))
    scenario_rows = []
    for label in sorted(set(base_scenarios) & set(cand_scenarios)):
        b = base_scenarios[label]
        c = cand_scenarios[label]
        for field in ("count", "sha256", "sample_first", "sample_last"):
            if b.get(field) != c.get(field):
                errors.append("%s.%s differs: %r != %r" % (label, field, b.get(field), c.get(field)))
        scenario_rows.append(
            {
                "label": label,
                "base_count": b.get("count"),
                "candidate_count": c.get("count"),
                "base_sha256": b.get("sha256"),
                "candidate_sha256": c.get("sha256"),
                "output_equal": b.get("sha256") == c.get("sha256") and b.get("count") == c.get("count"),
            }
        )
    for field in ("input_count", "count", "sha256", "hashes"):
        if base["manual_unread_priority"].get(field) != cand["manual_unread_priority"].get(field):
            errors.append("manual_unread_priority.%s differs" % field)
    return scenario_rows


def compare_metrics(base, cand, errors):
    base_metrics = base.get("metrics", {}).get("parsed") or {}
    cand_metrics = cand.get("metrics", {}).get("parsed") or {}
    fields = ("source", "read_filter", "feeds", "rebuild", "cached", "dirty", "missing", "dirty_missing")
    for field in fields:
        if base_metrics.get(field) != cand_metrics.get(field):
            errors.append("metric %s differs: %r != %r" % (field, base_metrics.get(field), cand_metrics.get(field)))
    return {"base": {f: base_metrics.get(f) for f in fields}, "candidate": {f: cand_metrics.get(f) for f in fields}}


def compare_commands(base, cand, errors):
    base_commands = {item["label"]: item for item in base["commands"]}
    cand_commands = {item["label"]: item for item in cand["commands"]}
    if set(base_commands) != set(cand_commands):
        errors.append("command labels differ")
        return []
    rows = []
    for label in sorted(base_commands):
        b = base_commands[label]
        c = cand_commands[label]
        if b["output_sha256"] != c["output_sha256"] or b["output_count"] != c["output_count"]:
            errors.append("%s output differs" % label)
        b_call = b.get("call_layer_commands", {})
        c_call = c.get("call_layer_commands", {})
        b_server = b.get("server_commandstats", {})
        c_server = c.get("server_commandstats", {})
        if label == "manual_unread_priority":
            if b_call != c_call:
                errors.append("%s call-layer commands changed" % label)
            if server_calls(b_server) != server_calls(c_server):
                errors.append("%s server command calls changed" % label)
        else:
            expected_call = {
                "exists_uU": (100, 0),
                "exists_zU": (100, 100),
                "zrevrange_direct": (40, 0),
                "zrevrange_uU": (40, 0),
                "probe_read_commands": (240, 100),
            }
            for field, (want_base, want_cand) in expected_call.items():
                if b_call.get(field) != want_base:
                    errors.append("%s base call-layer %s=%r, expected %r" % (label, field, b_call.get(field), want_base))
                if c_call.get(field) != want_cand:
                    errors.append("%s cand call-layer %s=%r, expected %r" % (label, field, c_call.get(field), want_cand))
            base_by = dict(b_call.get("by_method", {}))
            cand_by = dict(c_call.get("by_method", {}))
            for method in set(base_by) | set(cand_by):
                if method in ("exists", "zrevrange"):
                    continue
                if base_by.get(method) != cand_by.get(method):
                    errors.append("%s call-layer by_method[%s] changed" % (label, method))
            if base_by.get("exists", 0) - cand_by.get("exists", 0) != 100:
                errors.append("%s call-layer exists delta is not 100" % label)
            if base_by.get("zrevrange", 0) - cand_by.get("zrevrange", 0) != 40:
                errors.append("%s call-layer zrevrange delta is not 40" % label)

            # Server-side INFO commandstats: actual Redis command calls, including
            # pipeline MULTI/EXEC; INFO itself was filtered by the probe.
            for command in set(b_server) | set(c_server):
                if command in ("exists", "zrevrange", *INFRA_COMMANDS):
                    continue
                if b_server.get(command, {}).get("calls") != c_server.get(command, {}).get("calls"):
                    errors.append(
                        "%s server command calls[%s] changed: %r != %r"
                        % (
                            label,
                            command,
                            b_server.get(command, {}).get("calls"),
                            c_server.get(command, {}).get("calls"),
                        )
                    )
            if b_server.get("exists", {}).get("calls") != 200:
                errors.append("%s base server exists calls=%r, expected 200" % (label, b_server.get("exists", {}).get("calls")))
            if c_server.get("exists", {}).get("calls") != 100:
                errors.append("%s cand server exists calls=%r, expected 100" % (label, c_server.get("exists", {}).get("calls")))
            if b_server.get("zrevrange", {}).get("calls") != 40:
                errors.append("%s base server zrevrange calls=%r, expected 40" % (label, b_server.get("zrevrange", {}).get("calls")))
            if c_server.get("zrevrange", {}).get("calls") not in (0, None):
                errors.append("%s cand server zrevrange calls=%r, expected 0" % (label, c_server.get("zrevrange", {}).get("calls")))
        rows.append(
            {
                "label": label,
                "base_call_layer": b_call,
                "candidate_call_layer": c_call,
                "base_server_commandstats": b_server,
                "candidate_server_commandstats": c_server,
            }
        )
    return rows


def compare_key_audit(base, cand, errors):
    audits = {}
    for name, probe in (("base", base), ("candidate", cand)):
        audit = probe.get("key_audit") or {}
        audits[name] = audit
        if audit.get("whitelist_size") != 442:
            errors.append("%s key_audit whitelist_size=%r, expected 442" % (name, audit.get("whitelist_size")))
        if audit.get("no_leftover_owned_keys") is not True:
            errors.append("%s key_audit no_leftover_owned_keys is not true" % name)
        if audit.get("preflight_absent") is not True:
            errors.append("%s key_audit preflight_absent is not true" % name)
        if audit.get("dbsize_before") != audit.get("dbsize_after_cleanup"):
            errors.append("%s key_audit dbsize before/after differ" % name)
    env = {}
    for name, probe in (("base", base), ("candidate", cand)):
        environment = probe.get("environment") or {}
        env[name] = environment
        if environment.get("network_guard") is not True:
            errors.append("%s probe network_guard is not true" % name)
    if env["base"].get("redis_version") != env["candidate"].get("redis_version"):
        errors.append("redis_version differs between base and candidate")
    return {"key_audit": audits, "environment": env}


def latency_table(base, cand):
    rows = []
    for label in ("cold_first_page", "cold_page2", "warm_first_page", "warm_page2"):
        b = base["latency"][label]["latency_ms"]
        c = cand["latency"][label]["latency_ms"]
        rows.append(
            {
                "label": label,
                "base_samples": b["samples"],
                "candidate_samples": c["samples"],
                "base_p50": b["p50"],
                "candidate_p50": c["p50"],
                "base_p95": b["p95"],
                "candidate_p95": c["p95"],
                "base_min": b["min"],
                "base_max": b["max"],
                "candidate_min": c["min"],
                "candidate_max": c["max"],
            }
        )
    return rows


def render_markdown(report):
    lines = []
    lines.append("# Story hashes probe report")
    lines.append("")
    lines.append("Result: **%s**" % ("PASS" if report["ok"] else "FAIL"))
    lines.append("")
    lines.append("## Source")
    lines.append("")
    contract = report.get("contract") or {}
    if contract:
        lines.append("- baseline commit: `%s`" % contract.get("baseline_commit"))
        lines.append("- candidate commit: `%s`" % contract.get("candidate_commit"))
        lines.append("- candidate tree: `%s`" % contract.get("candidate_tree"))
        lines.append("- product files: `%s`" % ", ".join(contract.get("product_files", [])))
    lines.append("")
    lines.append("## No regression (base vs candidate)")
    lines.append("")
    lines.append("| scenario | base count | candidate count | equal |")
    lines.append("|---|---:|---:|:---:|")
    for row in report["scenarios"]:
        lines.append(
            "| %s | %s | %s | %s |"
            % (row["label"], row["base_count"], row["candidate_count"], "YES" if row["output_equal"] else "NO")
        )
    lines.append("")
    lines.append("Manual-unread priority: `%s` (sha256 `%s`)" % (
        report["manual_unread_priority"]["count"],
        report["manual_unread_priority"]["sha256"],
    ))
    lines.append("")
    lines.append("## Redis command classification")
    lines.append("")
    lines.append("Call-layer counts are client-issued methods/pipeline commands. Server-side counts are Redis INFO commandstats deltas around one call (includes MULTI/EXEC; excludes INFO).")
    lines.append("")
    lines.append("| case | layer | exists_uU base→candidate | exists_zU base→candidate | zrevrange base→candidate | probe_read base→candidate |")
    lines.append("|---|---|---:|---:|---:|---|")
    for row in report["commands"]:
        if row["label"] == "manual_unread_priority":
            lines.append("| %s | call-layer | - | - | - | identical=%s |" % (row["label"], row["base_call_layer"] == row["candidate_call_layer"]))
            lines.append(
                "| %s | server | - | - | - | identical=%s |"
                % (
                    row["label"],
                    server_calls(row["base_server_commandstats"]) == server_calls(row["candidate_server_commandstats"]),
                )
            )
            continue
        bc = row["base_call_layer"]
        cc = row["candidate_call_layer"]
        bs = row["base_server_commandstats"]
        cs = row["candidate_server_commandstats"]
        lines.append(
            "| %s | call-layer | %s→%s | %s→%s | %s→%s | %s→%s |"
            % (
                row["label"],
                bc.get("exists_uU"),
                cc.get("exists_uU"),
                bc.get("exists_zU"),
                cc.get("exists_zU"),
                bc.get("zrevrange_direct"),
                cc.get("zrevrange_direct"),
                bc.get("probe_read_commands"),
                cc.get("probe_read_commands"),
            )
        )
        lines.append(
            "| %s | server | %s→%s | - | %s→%s | - |"
            % (
                row["label"],
                bs.get("exists", {}).get("calls"),
                cs.get("exists", {}).get("calls"),
                bs.get("zrevrange", {}).get("calls", 0),
                cs.get("zrevrange", {}).get("calls", 0),
            )
        )
    lines.append("")
    lines.append("## Latency (ms, descriptive only)")
    lines.append("")
    lines.append("| series | base P50 | candidate P50 | base P95 | candidate P95 | samples |")
    lines.append("|---|---:|---:|---:|---:|---|")
    for row in report["latency"]:
        lines.append(
            "| %s | %.3f | %.3f | %.3f | %.3f | %s/%s |"
            % (
                row["label"],
                row["base_p50"],
                row["candidate_p50"],
                row["base_p95"],
                row["candidate_p95"],
                row["base_samples"],
                row["candidate_samples"],
            )
        )
    lines.append("")
    lines.append("## Cleanup / environment audit")
    lines.append("")
    lines.append("- key whitelist size: `%s`; no leftover owned keys: `%s`; preflight absent: `%s`" % (
        report["key_audit"]["key_audit"].get("base", {}).get("whitelist_size"),
        report["key_audit"]["key_audit"].get("base", {}).get("no_leftover_owned_keys"),
        report["key_audit"]["key_audit"].get("base", {}).get("preflight_absent"),
    ))
    lines.append("- network guard: base=`%s` candidate=`%s`" % (
        report["key_audit"]["environment"].get("base", {}).get("network_guard"),
        report["key_audit"]["environment"].get("candidate", {}).get("network_guard"),
    ))
    lines.append("- redis version: `%s`" % report["key_audit"]["environment"].get("base", {}).get("redis_version"))
    lines.append("")
    lines.append("## Limitations")
    lines.append("")
    for item in report["limitations"]:
        lines.append("- %s" % item)
    lines.append("")
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("base")
    parser.add_argument("candidate")
    parser.add_argument("--out-json")
    parser.add_argument("--out-markdown")
    parser.add_argument("--contract")
    args = parser.parse_args(argv)
    base = load_json(args.base)
    cand = load_json(args.candidate)
    contract = load_json(args.contract) if args.contract else None

    errors = []
    scenarios = compare_outputs(base, cand, errors)
    metrics = compare_metrics(base, cand, errors)
    commands = compare_commands(base, cand, errors)
    key_audit = compare_key_audit(base, cand, errors)
    latency = latency_table(base, cand)
    report = {
        "ok": not errors,
        "errors": errors,
        "scenarios": scenarios,
        "manual_unread_priority": {
            "count": base["manual_unread_priority"].get("count"),
            "sha256": base["manual_unread_priority"].get("sha256"),
            "candidate_sha256": cand["manual_unread_priority"].get("sha256"),
        },
        "metrics": metrics,
        "commands": commands,
        "latency": latency,
        "key_audit": key_audit,
        "contract": contract,
        "limitations": LIMITATIONS,
    }
    if args.out_json:
        with open(args.out_json, "w", encoding="utf-8") as handle:
            json.dump(report, handle, indent=2, sort_keys=True)
            handle.write("\n")
    markdown = render_markdown(report)
    if args.out_markdown:
        with open(args.out_markdown, "w", encoding="utf-8") as handle:
            handle.write(markdown)
    if errors:
        for error in errors:
            print("FAIL: %s" % error, file=sys.stderr)
        print(markdown)
        return 1
    print("PASS: all scenario outputs, metrics, call-layer/server command counts and key audit match expectations")
    print(markdown)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
