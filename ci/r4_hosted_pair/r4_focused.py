#!/usr/bin/env python3
"""Run and validate one focused R4 hosted test pass with out-of-tree evidence.

The child process invokes Django's standard ``test`` management command.  This
controller validates identity, exact test discovery, per-method outcomes,
allowed baseline assertion failures, candidate 11/11 pass, and independently
recorded successful Redis executions before accepting the evidence.
"""

import argparse
import json
import os
import re
import subprocess
import sys
import traceback
from collections import Counter, OrderedDict
from datetime import datetime, timezone
from pathlib import Path

import r4_gate

TEST_MODULE = "apps.reader.tests_river_search_unread_scope"
TEST_CLASS = "RiverSearchUnreadScopeTests"
TEST_REL_PATH = "apps/reader/tests_river_search_unread_scope.py"
TEST_ID_PREFIX = TEST_MODULE + "." + TEST_CLASS + "."
EXPECTED_METHODS = tuple(r4_gate.EXPECTED_METHODS)
EXPECTED_IDS = {TEST_ID_PREFIX + method: method for method in EXPECTED_METHODS}

ALLOWED_OVERLAY_FAILURES = {
    "test_page_zero_count_feeds_skip_scan_when_external_feed_is_positive": {
        "line": 516,
        "assertion_source": 'self.assertEqual(recording["commands"], [])',
        "business_assertion_last_line": 515,
        "predicted_total_commands": 4,
        "predicted_write_commands": 2,
        "predicted_per_request": "4 commands / 2 writes",
    },
    "test_search_scans_only_feeds_represented_on_page": {
        "line": 558,
        "assertion_source": 'self.assertEqual(names.count("exists"), 12)',
        "business_assertion_last_line": 555,
        "predicted_total_commands": 180,
        "predicted_write_commands": 90,
        "predicted_per_request": "180 commands / 90 writes",
    },
    "test_empty_and_invalid_search_skip_unread_scan": {
        "line": 604,
        "assertion_source": 'self.assertEqual(recording["commands"], [])',
        "business_assertion_last_line": 603,
        "predicted_total_commands": 80,
        "predicted_write_commands": 40,
        "predicted_per_request": "80 commands / 40 writes (first request; second request not reached)",
    },
}

WRITE_COMMANDS = {
    "append",
    "decr",
    "decrby",
    "del",
    "delete",
    "expire",
    "hdel",
    "hincrby",
    "hset",
    "incr",
    "incrby",
    "lpop",
    "lpush",
    "lrem",
    "lset",
    "ltrim",
    "persist",
    "rpop",
    "rpush",
    "sadd",
    "sdiffstore",
    "set",
    "setex",
    "setnx",
    "sinterstore",
    "smove",
    "srem",
    "sunionstore",
    "unlink",
    "zadd",
    "zcardstore",
    "zdiffstore",
    "zincrby",
    "zinterstore",
    "zrem",
    "zremrangebyrank",
    "zremrangebyscore",
    "zunionstore",
}

STATUS_LINE = re.compile(
    r"^(test_[A-Za-z0-9_]+) \(([^)]+)\) \.\.\. "
    r"(ok|FAIL|ERROR|skipped(?: .*)?|expected failure|unexpected success)$"
)
FAIL_HEADER = re.compile(r"^(FAIL|ERROR): (test_[A-Za-z0-9_]+) \(([^)]+)\)$")
SEPARATOR = "=" * 70


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def normalize_stdout_status(status):
    if status == "ok":
        return "PASS"
    if status == "FAIL":
        return "FAIL"
    if status == "ERROR":
        return "ERROR"
    if status.startswith("skipped"):
        return "SKIP"
    if status == "expected failure":
        return "EXPECTED_FAILURE"
    if status == "unexpected success":
        return "UNEXPECTED_SUCCESS"
    return status


def parse_stdout(text):
    lines = text.splitlines()
    results = []
    for line in lines:
        match = STATUS_LINE.match(line.strip())
        if not match:
            continue
        method = match.group(1)
        raw_test_id = match.group(2)
        test_id = (
            raw_test_id
            if raw_test_id.endswith("." + method)
            else raw_test_id + "." + method
        )
        outcome = normalize_stdout_status(match.group(3))
        results.append({"method": method, "test_id": test_id, "outcome": outcome})

    failure_blocks = {}
    index = 0
    while index < len(lines):
        if lines[index].strip() != SEPARATOR:
            index += 1
            continue
        if index + 1 >= len(lines):
            break
        header = FAIL_HEADER.match(lines[index + 1].strip())
        if not header:
            index += 1
            continue
        kind, method, raw_test_id = header.groups()
        test_id = (
            raw_test_id
            if raw_test_id.endswith("." + method)
            else raw_test_id + "." + method
        )
        block_lines = [lines[index + 1]]
        cursor = index + 2
        while cursor < len(lines) and lines[cursor].strip() != SEPARATOR:
            block_lines.append(lines[cursor])
            cursor += 1
        block_text = "\n".join(block_lines)
        file_line = None
        file_path = None
        for match in re.finditer(r'File "([^"]+)", line (\d+), in ([^\n]+)', block_text):
            if match.group(1).endswith(TEST_REL_PATH):
                file_path = match.group(1)
                file_line = int(match.group(2))
        exception_type = None
        for raw in block_lines:
            if raw and not raw[0].isspace():
                match = re.match(
                    r"^([A-Za-z_][A-Za-z0-9_.]*(?:Error|Exception|Failure|Exit|Interrupt))(?::|$)",
                    raw,
                )
                if match:
                    exception_type = match.group(1)
                    break
        failure_blocks[test_id] = {
            "kind": kind,
            "method": method,
            "file": file_path,
            "line": file_line,
            "exception_type": exception_type,
            "block": block_text,
        }
        index = cursor

    ran = None
    summary = None
    for line in lines:
        match = re.match(r"^Ran (\d+) tests? in ", line.strip())
        if match:
            ran = int(match.group(1))
        if line.strip() == "OK" or line.strip().startswith("OK ("):
            summary = line.strip()
        elif line.strip() == "FAILED" or line.strip().startswith("FAILED ("):
            summary = line.strip()

    return {
        "results": results,
        "failure_blocks": failure_blocks,
        "ran": ran,
        "summary": summary,
    }


def parse_events(path):
    events = []
    with open(path, "r", encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, 1):
            if not line.strip():
                continue
            try:
                events.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise ValueError("malformed events line %d: %s" % (line_number, exc))

    test_order = []
    test_results = {}
    sessions = OrderedDict()
    errors = []
    command_exit = None

    for event in events:
        kind = event.get("event")
        test_id = event.get("test_id")
        if test_id is not None and test_id not in EXPECTED_IDS:
            errors.append("unknown test identity in event: %r" % test_id)
        if kind == "test_start":
            test_order.append(test_id)
        elif kind == "test_result":
            if test_id in test_results:
                errors.append("duplicate test_result event for %s" % test_id)
            test_results[test_id] = event
        elif kind == "test_abnormal":
            errors.append("abnormal test exit for %s: %s" % (test_id, event))
        elif kind == "recording_created":
            rid = event.get("recording_id")
            if rid in sessions:
                errors.append("duplicate recording_id %s" % rid)
            sessions[rid] = {
                "recording_id": rid,
                "test_id": test_id,
                "executed_commands": [],
                "pipeline_events": [],
                "pipeline_created": 0,
                "finalize": None,
            }
        elif kind == "pipeline_created":
            rid = event.get("recording_id")
            if rid not in sessions:
                errors.append("pipeline_created before recording_created: %r" % rid)
            else:
                sessions[rid]["pipeline_created"] += 1
        elif kind == "pipeline_executed":
            rid = event.get("recording_id")
            if rid not in sessions:
                errors.append("pipeline_executed without recording: %r" % rid)
                continue
            commands = event.get("commands") or []
            if not event.get("executed"):
                errors.append("pipeline_executed marked not executed: %r" % rid)
            if event.get("pending_count") != len(commands):
                errors.append(
                    "pipeline_executed pending/executed count mismatch: %r" % rid
                )
            sessions[rid]["executed_commands"].extend(commands)
            sessions[rid]["pipeline_events"].append(
                {
                    "pending_count": event.get("pending_count"),
                    "executed_count": event.get("executed_count"),
                    "commands": len(commands),
                }
            )
        elif kind == "redis_direct_executed":
            rid = event.get("recording_id")
            if rid not in sessions:
                errors.append("redis_direct_executed without recording: %r" % rid)
                continue
            sessions[rid]["executed_commands"].append(event.get("command"))
        elif kind == "recording_finalize":
            rid = event.get("recording_id")
            if rid not in sessions:
                errors.append("recording_finalize without recording: %r" % rid)
                continue
            if sessions[rid]["finalize"] is not None:
                errors.append("duplicate recording_finalize: %r" % rid)
            sessions[rid]["finalize"] = event
        elif kind == "command_exit":
            command_exit = event
        elif kind == "command_exception":
            errors.append("child command exception: %r" % event)

    for rid, session in sessions.items():
        if session["finalize"] is None:
            errors.append("missing recording_finalize for %s" % rid)

    return {
        "events": events,
        "test_order": test_order,
        "test_results": test_results,
        "sessions": sessions,
        "command_exit": command_exit,
        "errors": errors,
    }


def summarize_sessions(parsed):
    errors = []
    per_test = {test_id: [] for test_id in EXPECTED_IDS}
    for rid, session in parsed["sessions"].items():
        test_id = session["test_id"]
        if test_id not in per_test:
            errors.append("session outside expected tests: %r" % test_id)
            continue
        commands = [cmd for cmd in session["executed_commands"] if cmd is not None]
        names = [str(cmd.get("name", "")).lower() for cmd in commands]
        key_counter = Counter()
        for cmd in commands:
            args = cmd.get("args") or []
            if args and isinstance(args[0], str):
                key_counter[args[0]] += 1
        name_counter = Counter(names)
        write_count = sum(count for name, count in name_counter.items() if name in WRITE_COMMANDS)
        finalize = session["finalize"] or {}
        pipelines = finalize.get("pipelines") or []
        all_pipelines_ok = all(
            bool(pipe.get("executed")) and pipe.get("pending_count") == 0
            for pipe in pipelines
        )
        raw_len = finalize.get("raw_commands_len")
        raw_matches = raw_len == len(commands)
        if session["pipeline_created"] != len(pipelines):
            errors.append("pipeline count mismatch for %s" % rid)
        if not all_pipelines_ok:
            errors.append("unexecuted or non-empty pipeline for %s" % rid)
        if not raw_matches:
            errors.append(
                "raw recording length %r != executed event count %d for %s"
                % (raw_len, len(commands), rid)
            )
        for pipeline_event in session["pipeline_events"]:
            if pipeline_event["executed_count"] != pipeline_event["commands"]:
                errors.append("pipeline executed_count mismatch for %s" % rid)
        summary = {
            "recording_id": rid,
            "total_commands": len(commands),
            "write_commands": write_count,
            "read_commands": len(commands) - write_count,
            "command_counts": dict(sorted(name_counter.items())),
            "unique_keys": len(key_counter),
            "key_counts": dict(sorted(key_counter.items())),
            "pipelines_created": session["pipeline_created"],
            "pipeline_execute_events": len(session["pipeline_events"]),
            "raw_commands_len": raw_len,
            "raw_matches_executed_events": raw_matches,
            "all_pipelines_executed_and_empty": all_pipelines_ok,
            "pipelines": pipelines,
        }
        per_test[test_id].append(summary)

    per_test_summary = {}
    for test_id in EXPECTED_IDS:
        sessions = per_test[test_id]
        total = sum(item["total_commands"] for item in sessions)
        writes = sum(item["write_commands"] for item in sessions)
        command_counts = Counter()
        key_counts = Counter()
        for item in sessions:
            command_counts.update(item["command_counts"])
            key_counts.update(item["key_counts"])
        per_test_summary[test_id] = {
            "recording_sessions": len(sessions),
            "total_commands": total,
            "write_commands": writes,
            "read_commands": total - writes,
            "command_counts": dict(sorted(command_counts.items())),
            "unique_keys": len(key_counts),
            "key_counts": dict(sorted(key_counts.items())),
            "requests": sessions,
        }
    return per_test_summary, errors


def write_json(path, payload):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--label", required=True, choices=("overlay", "candidate"))
    parser.add_argument("--entry", required=True)
    parser.add_argument("--tree", required=True)
    parser.add_argument("--out-dir", required=True)
    args = parser.parse_args(argv)

    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    tree = Path(args.tree).resolve()
    entry = Path(args.entry).resolve()
    log_path = out_dir / "focused.log"
    events_path = out_dir / "events.jsonl"
    result_path = out_dir / "result.json"
    if events_path.exists():
        events_path.unlink()

    result = {
        "schema": "r4-hosted-focused-result-v1",
        "label": args.label,
        "started_at": utc_now(),
        "dynamic_status": "EXECUTED",
        "tested": None,
        "command": {
            "logical_argv": [
                "python",
                "manage.py",
                "test",
                TEST_MODULE,
                "--noinput",
                "--settings=newsblur_web.settings_test",
                "--verbosity",
                "2",
            ],
            "child_invocation": "django.core.management.call_command('test', %r, '--noinput', '--verbosity', '2')" % TEST_MODULE,
            "settings": "newsblur_web.settings_test",
        },
        "exit_code": None,
        "stdout_parse": None,
        "discovered": None,
        "order": [],
        "results": {},
        "evidence": {},
        "acceptance": {"accepted": False, "reasons": [], "expected_failures": []},
        "static_prediction": {},
        "identity_before": None,
        "identity_after": None,
    }

    try:
        identity_before = r4_gate.verify_worktree(tree, args.label)
        result["identity_before"] = identity_before
        write_json(out_dir / "identity_before.json", identity_before)

        child_env = os.environ.copy()
        child_env["R4_TESTED_TREE"] = str(tree)
        child_env["R4_EVENTS_PATH"] = str(events_path)
        child_env["DJANGO_SETTINGS_MODULE"] = "newsblur_web.settings_test"
        child_env["PYTHONUNBUFFERED"] = "1"
        child_script = entry / "ci" / "r4_hosted_pair" / "r4_focused_child.py"
        output_lines = []
        with open(log_path, "w", encoding="utf-8") as log_stream:
            process = subprocess.Popen(
                [sys.executable, str(child_script)],
                cwd=str(tree),
                env=child_env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
            )
            assert process.stdout is not None
            for line in process.stdout:
                output_lines.append(line)
                log_stream.write(line)
                log_stream.flush()
                sys.stdout.write(line)
                sys.stdout.flush()
            exit_code = process.wait()
        result["exit_code"] = exit_code
        stdout_text = "".join(output_lines)
        stdout_parse = parse_stdout(stdout_text)
        result["stdout_parse"] = {
            "ran": stdout_parse["ran"],
            "summary": stdout_parse["summary"],
            "results": stdout_parse["results"],
            "failure_blocks": {
                key: {
                    "kind": value["kind"],
                    "method": value["method"],
                    "file": value["file"],
                    "line": value["line"],
                    "exception_type": value["exception_type"],
                }
                for key, value in stdout_parse["failure_blocks"].items()
            },
        }

        identity_after = r4_gate.verify_worktree(tree, args.label)
        result["identity_after"] = identity_after
        write_json(out_dir / "identity_after.json", identity_after)

        parsed_events = parse_events(events_path)
        evidence_summary, evidence_errors = summarize_sessions(parsed_events)
        result["evidence"] = evidence_summary

        reasons = []
        reasons.extend(parsed_events["errors"])
        reasons.extend(evidence_errors)

        if identity_before.get("clean") is not True or identity_after.get("clean") is not True:
            reasons.append("tested worktree was not clean before/after")
        for key in ("commit", "tree", "product_blob", "test_blob", "product_sha256", "test_sha256"):
            if identity_before.get(key) != identity_after.get(key):
                reasons.append("identity changed during run: %s" % key)

        stdout_results = stdout_parse["results"]
        stdout_order_ids = [item["test_id"] for item in stdout_results]
        event_order_ids = parsed_events["test_order"]
        test_result_order = [
            event["test_id"]
            for event in parsed_events["events"]
            if event.get("event") == "test_result"
        ]
        result["order"] = test_result_order
        result["discovered"] = {
            "count": len(test_result_order),
            "stdout_count": len(stdout_results),
            "test_ids": test_result_order,
            "stdout_test_ids": stdout_order_ids,
            "methods_in_actual_order": [
                EXPECTED_IDS.get(test_id, test_id) for test_id in test_result_order
            ],
        }

        if len(test_result_order) != 11 or set(test_result_order) != set(EXPECTED_IDS):
            reasons.append("structured discovery is not exactly the 11 expected methods")
        if len(stdout_results) != 11 or set(stdout_order_ids) != set(EXPECTED_IDS):
            reasons.append("stdout discovery is not exactly the 11 expected methods")
        if stdout_order_ids != test_result_order:
            reasons.append("stdout test order does not match structured event order")
        if event_order_ids != test_result_order:
            reasons.append("test_start order does not match test_result order")
        if stdout_parse["ran"] != 11:
            reasons.append("stdout Ran count is not 11: %r" % stdout_parse["ran"])
        if parsed_events["command_exit"] is None:
            reasons.append("missing command_exit event")
        elif parsed_events["command_exit"].get("exit_code") != exit_code:
            reasons.append("command_exit event does not match child return code")

        stdout_by_id = {item["test_id"]: item for item in stdout_results}
        for test_id, method in EXPECTED_IDS.items():
            event = parsed_events["test_results"].get(test_id)
            if event is None:
                reasons.append("missing test_result for %s" % test_id)
                continue
            outcome = event.get("outcome")
            failure = event.get("failure")
            stdout_item = stdout_by_id.get(test_id)
            if stdout_item is None:
                reasons.append("missing stdout result line for %s" % test_id)
            elif stdout_item["outcome"] != outcome:
                reasons.append(
                    "stdout outcome %r != structured outcome %r for %s"
                    % (stdout_item["outcome"], outcome, test_id)
                )
            result["results"][method] = {
                "test_id": test_id,
                "outcome": outcome,
                "failure": failure,
            }

        if args.label == "candidate":
            if exit_code != 0:
                reasons.append("candidate exit code %r != 0" % exit_code)
            if stdout_parse["summary"] != "OK":
                reasons.append("candidate stdout summary is not exact OK: %r" % stdout_parse["summary"])
            for test_id, method in EXPECTED_IDS.items():
                if result["results"].get(method, {}).get("outcome") != "PASS":
                    reasons.append("candidate method is not PASS: %s" % method)
            if stdout_parse["failure_blocks"]:
                reasons.append("candidate produced failure/error blocks")
            candidate_expected = {
                "test_page_zero_count_feeds_skip_scan_when_external_feed_is_positive": {
                    "total_commands": 0,
                    "write_commands": 0,
                },
                "test_search_scans_only_feeds_represented_on_page": {
                    "total_commands": 48,
                    "write_commands": 24,
                    "unique_keys": 12,
                    "command_counts": {
                        "exists": 12,
                        "zremrangebyscore": 24,
                        "zrevrangebyscore": 12,
                    },
                },
                "test_empty_and_invalid_search_skip_unread_scan": {
                    "total_commands": 0,
                    "write_commands": 0,
                },
            }
            for method, expected in candidate_expected.items():
                actual = evidence_summary[TEST_ID_PREFIX + method]
                result["static_prediction"][method] = expected
                for key, value in expected.items():
                    if actual.get(key) != value:
                        reasons.append(
                            "candidate evidence %s.%s=%r != %r"
                            % (method, key, actual.get(key), value)
                        )
        else:
            if exit_code != 1:
                reasons.append("overlay exit code %r != 1" % exit_code)
            if stdout_parse["summary"] != "FAILED (failures=3)":
                reasons.append(
                    "overlay stdout summary is not exact FAILED (failures=3): %r"
                    % stdout_parse["summary"]
                )
            actual_failures = {
                method
                for method, detail in result["results"].items()
                if detail.get("outcome") == "FAIL"
            }
            if actual_failures != set(ALLOWED_OVERLAY_FAILURES):
                reasons.append(
                    "overlay failure set %r != allowed %r"
                    % (sorted(actual_failures), sorted(ALLOWED_OVERLAY_FAILURES))
                )
            for method, detail in result["results"].items():
                if method in ALLOWED_OVERLAY_FAILURES:
                    continue
                if detail.get("outcome") != "PASS":
                    reasons.append("overlay non-allowed method is not PASS: %s" % method)
            if set(stdout_parse["failure_blocks"]) != set(
                TEST_ID_PREFIX + method for method in ALLOWED_OVERLAY_FAILURES
            ):
                reasons.append("overlay stdout failure blocks do not match allowed methods")
            if stdout_parse["failure_blocks"]:
                for test_id, block in stdout_parse["failure_blocks"].items():
                    if block["kind"] != "FAIL":
                        reasons.append("overlay failure block is not FAIL: %s" % test_id)

            for method, rule in ALLOWED_OVERLAY_FAILURES.items():
                test_id = TEST_ID_PREFIX + method
                detail = result["results"].get(method, {})
                failure = detail.get("failure") or {}
                expected_file = str((tree / TEST_REL_PATH).resolve())
                block = stdout_parse["failure_blocks"].get(test_id)
                result["static_prediction"][method] = {
                    "total_commands": rule["predicted_total_commands"],
                    "write_commands": rule["predicted_write_commands"],
                    "per_request": rule["predicted_per_request"],
                }
                if detail.get("outcome") != "FAIL":
                    reasons.append("overlay allowed method did not FAIL: %s" % method)
                    continue
                if failure.get("exception_type") != "AssertionError":
                    reasons.append(
                        "overlay %s exception type %r != AssertionError"
                        % (method, failure.get("exception_type"))
                    )
                if failure.get("file") is None or (
                    Path(failure["file"]).resolve() != Path(expected_file)
                ):
                    reasons.append(
                        "overlay %s failure file %r != tested file"
                        % (method, failure.get("file"))
                    )
                if failure.get("line") != rule["line"]:
                    reasons.append(
                        "overlay %s failure line %r != allowed %d"
                        % (method, failure.get("line"), rule["line"])
                    )
                if failure.get("assertion_source") != rule["assertion_source"]:
                    reasons.append(
                        "overlay %s assertion source %r != %r"
                        % (method, failure.get("assertion_source"), rule["assertion_source"])
                    )
                if not (failure.get("line") or 0) > rule["business_assertion_last_line"]:
                    reasons.append(
                        "overlay %s failure is not after the business response assertion"
                        % method
                    )
                if block is None:
                    reasons.append("overlay %s missing stdout failure block" % method)
                else:
                    if block["line"] != rule["line"]:
                        reasons.append(
                            "overlay %s stdout line %r != %d"
                            % (method, block["line"], rule["line"])
                        )
                    if block["exception_type"] != "AssertionError":
                        reasons.append(
                            "overlay %s stdout exception %r != AssertionError"
                            % (method, block["exception_type"])
                        )
                actual = evidence_summary[test_id]
                if actual["recording_sessions"] < 1 or actual["total_commands"] < 1:
                    reasons.append(
                        "overlay %s has no observed executed Redis recording" % method
                    )
                if actual["total_commands"] != rule["predicted_total_commands"]:
                    reasons.append(
                        "overlay %s actual total commands %r != static prediction %d"
                        % (method, actual["total_commands"], rule["predicted_total_commands"])
                    )
                if actual["write_commands"] != rule["predicted_write_commands"]:
                    reasons.append(
                        "overlay %s actual write commands %r != static prediction %d"
                        % (method, actual["write_commands"], rule["predicted_write_commands"])
                    )
                result["acceptance"]["expected_failures"].append(
                    {
                        "method": method,
                        "test_id": test_id,
                        "failure_line": failure.get("line"),
                        "assertion_source": failure.get("assertion_source"),
                        "exception_type": failure.get("exception_type"),
                        "actual_total_commands": actual["total_commands"],
                        "actual_write_commands": actual["write_commands"],
                        "static_prediction": result["static_prediction"][method],
                    }
                )

        if not reasons:
            result["acceptance"]["accepted"] = True
        else:
            result["acceptance"]["reasons"] = reasons
        result["finished_at"] = utc_now()
        write_json(result_path, result)
        print(
            "R4_FOCUSED_RESULT label=%s accepted=%s exit_code=%r reasons=%r"
            % (args.label, result["acceptance"]["accepted"], exit_code, reasons)
        )
        return 0 if result["acceptance"]["accepted"] else 1

    except Exception as exc:
        result["acceptance"]["accepted"] = False
        result["acceptance"]["reasons"].append(
            "controller exception: %s: %s" % (type(exc).__name__, exc)
        )
        result["controller_traceback"] = traceback.format_exc()
        result["finished_at"] = utc_now()
        write_json(result_path, result)
        print(
            "R4_FOCUSED_ERROR label=%s %s: %s" % (args.label, type(exc).__name__, exc),
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
