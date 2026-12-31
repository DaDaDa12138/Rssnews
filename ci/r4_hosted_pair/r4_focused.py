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
        "line": 540,
        "assertion_source": 'self.assertEqual(recording["commands"], [])',
        "business_assertion_last_line": 539,
        "predicted_total_commands": 4,
        "predicted_write_commands": 2,
        "predicted_per_request": "4 commands / 2 writes",
    },
    "test_search_scans_only_feeds_represented_on_page": {
        "line": 582,
        "assertion_source": 'self.assertEqual(names.count("exists"), 12)',
        "business_assertion_last_line": 579,
        "predicted_total_commands": 180,
        "predicted_write_commands": 90,
        "predicted_per_request": "180 commands / 90 writes",
    },
    "test_empty_and_invalid_search_skip_unread_scan": {
        "line": 643,
        "assertion_source": 'self.assertEqual(recording["commands"], [])',
        "business_assertion_last_line": 642,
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

# Exact allowlisted Django migration prefix observed glued to the first
# related-module test in the fixed R3/R4 evidence.  Do not generalize this to
# arbitrary "Applying ..." text: unknown migration prefixes and ordinary log
# lines must not be able to masquerade as unittest start tokens.
ALLOWED_TEST_START_PREFIXES = (
    "  Applying sites.0002_alter_domain_unique...",
)
START_LINE = re.compile(
    r"^(?:"
    + "|".join(re.escape(prefix) for prefix in ALLOWED_TEST_START_PREFIXES)
    + r")?(test_[A-Za-z0-9_]+) \(([^)]+)\) \.\.\.(?: |$)"
)
MIGRATION_TEST_LINE = re.compile(
    r"^\s*Applying\s+[A-Za-z0-9_]+\.[0-9]+_[A-Za-z0-9_]+\.\.\.test_[A-Za-z0-9_]+ \("
)
STATUS_TOKEN = re.compile(
    r"^(ok|FAIL|ERROR|skipped(?: .*)?|expected failure|unexpected success)$"
)
FAIL_HEADER = re.compile(r"^(FAIL|ERROR): (test_[A-Za-z0-9_]+) \(([^)]+)\)$")
FAIL_LIKE = re.compile(r"^(FAIL|ERROR):")
FOUND_LINE = re.compile(r"^Found (\d+) test\(s\)\.$")
RAN_LINE = re.compile(r"^Ran (\d+) tests? in [0-9.]+s$")
SUMMARY_LINE = re.compile(r"^(?:OK(?: \(.*\))?|FAILED(?: \(.*\))?)$")
SEPARATOR = "=" * 70


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def normalize_test_id(method, raw_test_id):
    return (
        raw_test_id
        if raw_test_id.endswith("." + method)
        else raw_test_id + "." + method
    )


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
    """Parse unittest verbosity-2 output even when application logs interleave.

    The unittest runner writes ``<method> (<id>) ... `` without a newline and
    later writes its status token on a new line when application logging has
    interleaved.  Runner tokens are paired as a small state machine: only an
    exact test-start token and an exact standalone status token count; all
    other lines are treated as application/system output.  Ambiguous,
    duplicate, stray, truncated, or malformed runner tokens are reported as
    format errors and are rejected by the controller (never silently ignored).
    """
    lines = text.splitlines()
    results = []
    format_errors = []
    seen_ids = set()
    pending = None
    in_results_phase = True

    for line_no, raw_line in enumerate(lines, 1):
        line = raw_line.rstrip("\r")
        stripped = line.strip()
        if stripped == SEPARATOR:
            if pending is not None:
                format_errors.append(
                    "separator before status for pending test %s (started line %d)"
                    % (pending[1], pending[2])
                )
                pending = None
            in_results_phase = False
            continue
        if not in_results_phase:
            continue

        start = START_LINE.match(line)
        if start is None and MIGRATION_TEST_LINE.match(line):
            format_errors.append(
                "unrecognized migration/test start prefix at line %d: %r"
                % (line_no, line[:160])
            )
            continue
        if start:
            if pending is not None:
                format_errors.append(
                    "new test start before previous status: %s at line %d while %s pending from line %d"
                    % (start.group(1), line_no, pending[1], pending[2])
                )
            method = start.group(1)
            test_id = normalize_test_id(method, start.group(2))
            remainder = line[start.end() :].strip()
            if remainder and STATUS_TOKEN.match(remainder):
                if test_id in seen_ids:
                    format_errors.append(
                        "duplicate stdout result for %s at line %d" % (test_id, line_no)
                    )
                seen_ids.add(test_id)
                results.append(
                    {
                        "method": method,
                        "test_id": test_id,
                        "outcome": normalize_stdout_status(remainder),
                        "line": line_no,
                    }
                )
                pending = None
            else:
                # The runner wrote the start token, then application output
                # interleaved before the status line.
                pending = (method, test_id, line_no)
            continue

        status = STATUS_TOKEN.match(stripped)
        if status:
            if pending is None:
                format_errors.append(
                    "status token %r without pending test at line %d"
                    % (stripped, line_no)
                )
                continue
            method, test_id, start_line = pending
            if test_id in seen_ids:
                format_errors.append(
                    "duplicate stdout result for %s at line %d" % (test_id, line_no)
                )
            seen_ids.add(test_id)
            results.append(
                {
                    "method": method,
                    "test_id": test_id,
                    "outcome": normalize_stdout_status(stripped),
                    "line": line_no,
                }
            )
            pending = None
            continue

        # Any other line is application/system output (migrations, logging,
        # tracebacks, etc.) and is not a runner token.

    if pending is not None:
        format_errors.append(
            "truncated runner output: missing status for %s (started line %d)"
            % (pending[1], pending[2])
        )

    failure_blocks = {}
    index = 0
    while index < len(lines):
        stripped = lines[index].strip()
        if stripped != SEPARATOR:
            if FAIL_LIKE.match(stripped):
                format_errors.append(
                    "malformed failure/error header at line %d: %r"
                    % (index + 1, stripped)
                )
            index += 1
            continue
        if index + 1 >= len(lines):
            format_errors.append(
                "truncated failure block after separator at line %d" % (index + 1)
            )
            break
        header_line = lines[index + 1].strip()
        header = FAIL_HEADER.match(header_line)
        if not header:
            if FAIL_LIKE.match(header_line):
                format_errors.append(
                    "malformed failure/error header at line %d: %r"
                    % (index + 2, header_line)
                )
            index += 1
            continue
        kind, method, raw_test_id = header.groups()
        test_id = normalize_test_id(method, raw_test_id)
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
        if test_id in failure_blocks:
            format_errors.append("duplicate failure block for %s" % test_id)
        failure_blocks[test_id] = {
            "kind": kind,
            "method": method,
            "file": file_path,
            "line": file_line,
            "exception_type": exception_type,
            "block": block_text,
        }
        index = cursor

    results_by_id = {item["test_id"]: item for item in results}
    for test_id, block in failure_blocks.items():
        result = results_by_id.get(test_id)
        if result is None:
            format_errors.append("failure block for unknown/unreported test %s" % test_id)
        elif block["kind"] == "FAIL" and result["outcome"] != "FAIL":
            format_errors.append(
                "FAIL block disagrees with status %s for %s"
                % (result["outcome"], test_id)
            )
        elif block["kind"] == "ERROR" and result["outcome"] != "ERROR":
            format_errors.append(
                "ERROR block disagrees with status %s for %s"
                % (result["outcome"], test_id)
            )

    found_matches = []
    ran_matches = []
    summary_matches = []
    for line_no, line in enumerate(lines, 1):
        found_match = FOUND_LINE.match(line)
        if found_match:
            found_matches.append((int(found_match.group(1)), line_no))
        ran_match = RAN_LINE.match(line)
        if ran_match:
            ran_matches.append((int(ran_match.group(1)), line_no))
        # Column-zero only: a leading-space " OK" after database teardown is
        # management/system-check output, never a second unittest summary.
        if SUMMARY_LINE.match(line):
            summary_matches.append((line, line_no))

    if len(found_matches) != 1:
        format_errors.append(
            "expected exactly one 'Found N test(s).' line; got %r" % (found_matches,)
        )
    if len(ran_matches) != 1:
        format_errors.append(
            "expected exactly one 'Ran N tests' line; got %r" % (ran_matches,)
        )
    if len(summary_matches) != 1:
        format_errors.append(
            "expected exactly one final OK/FAILED summary line; got %r"
            % (summary_matches,)
        )

    return {
        "results": results,
        "failure_blocks": failure_blocks,
        "found": found_matches[0][0] if len(found_matches) == 1 else None,
        "ran": ran_matches[0][0] if len(ran_matches) == 1 else None,
        "summary": summary_matches[0][0] if len(summary_matches) == 1 else None,
        "format_errors": format_errors,
    }


def _is_nonnegative_int(value):
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def validate_pipeline_lifecycle(pipe):
    """Return reasons a final pipeline lifecycle record is invalid.

    A pipeline is valid iff it is either:
      * completely unused: never queued, never execute-attempted, no pending,
        no executed commands, executed False; or
      * fully executed exactly once: execute_attempts == 1, no failed execute,
        no pending commands, executed True, and queued_count equals the
        executed command count.
    Queue conservation (queued == executed + pending) is enforced in all
    cases, so queued-then-discarded commands cannot masquerade as unused.
    """
    reasons = []
    if not isinstance(pipe, dict):
        return ["pipeline record is not an object"]
    executed = pipe.get("executed")
    if not isinstance(executed, bool):
        reasons.append("executed is not bool")
    for field in (
        "execute_attempts",
        "execute_failures",
        "queued_count",
        "pending_count",
        "executed_commands_count",
    ):
        if not _is_nonnegative_int(pipe.get(field)):
            reasons.append("%s missing or not a nonnegative int" % field)
    pending = pipe.get("pending_commands")
    if not isinstance(pending, list):
        reasons.append("pending_commands missing or not a list")
    elif _is_nonnegative_int(pipe.get("pending_count")) and len(pending) != pipe["pending_count"]:
        reasons.append("pending_count != len(pending_commands)")

    counts_ok = all(
        _is_nonnegative_int(pipe.get(field))
        for field in (
            "execute_attempts",
            "execute_failures",
            "queued_count",
            "pending_count",
            "executed_commands_count",
        )
    )
    if counts_ok:
        if pipe["queued_count"] != pipe["executed_commands_count"] + pipe["pending_count"]:
            reasons.append("queued_count != executed_commands_count + pending_count")
        if executed is True:
            if pipe["execute_attempts"] != 1:
                reasons.append("executed pipeline execute_attempts != 1")
            if pipe["execute_failures"] != 0:
                reasons.append("executed pipeline execute_failures != 0")
            if pipe["pending_count"] != 0:
                reasons.append("executed pipeline has leftover pending commands")
            if pipe["queued_count"] != pipe["executed_commands_count"]:
                reasons.append("executed pipeline queued_count != executed_commands_count")
            if pipe["queued_count"] <= 0 or pipe["executed_commands_count"] <= 0:
                reasons.append("executed pipeline has zero successful commands")
        elif executed is False:
            if pipe["execute_attempts"] != 0:
                reasons.append("unexecuted pipeline had execute_attempts")
            if pipe["execute_failures"] != 0:
                reasons.append("unexecuted pipeline had execute_failures")
            if pipe["queued_count"] != 0:
                reasons.append("unexecuted pipeline had queued commands")
            if pipe["pending_count"] != 0:
                reasons.append("unexecuted pipeline has pending commands")
            if pipe["executed_commands_count"] != 0:
                reasons.append("unexecuted pipeline had executed commands")
    return reasons


def _is_valid_pipeline_id(value):
    return isinstance(value, str) and bool(value.strip())


def _validate_command_record(command):
    if not isinstance(command, dict):
        return False, "command record is not an object"
    name = command.get("name")
    if not isinstance(name, str) or not name.strip():
        return False, "command name missing or empty"
    if not isinstance(command.get("args"), list):
        return False, "command args missing or not a list"
    if not isinstance(command.get("kwargs"), dict):
        return False, "command kwargs missing or not an object"
    return True, None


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
    command_exit_events = []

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
            if not isinstance(rid, str) or not rid.strip():
                errors.append("recording_created invalid recording_id: %r" % rid)
                continue
            if rid in sessions:
                errors.append("duplicate recording_id %s" % rid)
            sessions[rid] = {
                "recording_id": rid,
                "test_id": test_id,
                "executed_commands": [],
                "pipeline_executed_commands": [],
                "direct_commands": [],
                "pipeline_events": [],
                "pipeline_created": 0,
                "created_pipeline_ids": [],
                "success_events_by_pipeline": {},
                "failed_pipeline_events": [],
                "pipeline_success_events_total": 0,
                "pipeline_success_command_total": 0,
                "pipeline_failed_events_total": 0,
                "direct_events_total": 0,
                "direct_command_total": 0,
                "finalize": None,
            }
        elif kind == "pipeline_created":
            rid = event.get("recording_id")
            if rid not in sessions:
                errors.append("pipeline_created before recording_created: %r" % rid)
                continue
            session = sessions[rid]
            pid = event.get("pipeline_id")
            if not _is_valid_pipeline_id(pid):
                errors.append(
                    "pipeline_created invalid pipeline_id under recording %r" % rid
                )
            elif pid in session["created_pipeline_ids"]:
                errors.append(
                    "pipeline_created duplicate pipeline_id %s under recording %r"
                    % (pid, rid)
                )
            else:
                session["created_pipeline_ids"].append(pid)
            for field in (
                "pending_count",
                "queued_count",
                "execute_attempts",
                "execute_failures",
            ):
                if not (_is_nonnegative_int(event.get(field)) and event.get(field) == 0):
                    errors.append(
                        "pipeline_created invalid initial %s=%r for %r"
                        % (field, event.get(field), rid)
                    )
            session["pipeline_created"] += 1
        elif kind == "pipeline_execute_failed":
            rid = event.get("recording_id")
            pid = event.get("pipeline_id")
            if rid not in sessions:
                errors.append("pipeline_execute_failed without recording: %r" % rid)
            else:
                sessions[rid]["pipeline_failed_events_total"] += 1
                sessions[rid]["failed_pipeline_events"].append(
                    {
                        "pipeline_id": pid,
                        "exception_type": event.get("exception_type"),
                        "message": event.get("message"),
                    }
                )
            if not _is_valid_pipeline_id(pid):
                errors.append(
                    "pipeline_execute_failed invalid pipeline_id %r under %r"
                    % (pid, rid)
                )
            for field in (
                "pending_count",
                "queued_count",
                "execute_attempts",
                "execute_failures",
            ):
                if not _is_nonnegative_int(event.get(field)):
                    errors.append(
                        "pipeline_execute_failed missing/invalid %s for %r" % (field, rid)
                    )
            errors.append(
                "failed pipeline execute for %s/%s: %s: %s"
                % (
                    rid,
                    pid,
                    event.get("exception_type"),
                    event.get("message"),
                )
            )
        elif kind == "pipeline_executed":
            rid = event.get("recording_id")
            if rid not in sessions:
                errors.append("pipeline_executed without recording: %r" % rid)
                continue
            session = sessions[rid]
            pid = event.get("pipeline_id")
            if not _is_valid_pipeline_id(pid):
                errors.append(
                    "pipeline_executed missing/invalid pipeline_id for %r" % rid
                )
            elif pid not in session["created_pipeline_ids"]:
                errors.append(
                    "pipeline_executed unknown pipeline_id %r for %r" % (pid, rid)
                )
            raw_commands = event.get("commands")
            if not isinstance(raw_commands, list):
                errors.append(
                    "pipeline_executed commands missing/not a list for %r" % rid
                )
                raw_commands = []
            elif len(raw_commands) == 0:
                errors.append("pipeline_executed has zero commands for %r" % rid)
            command_records = []
            for command_index, command in enumerate(raw_commands):
                valid_command, issue = _validate_command_record(command)
                if not valid_command:
                    errors.append(
                        "pipeline_executed invalid command[%d] for %r: %s"
                        % (command_index, rid, issue)
                    )
                else:
                    command_records.append(command)
            for field in (
                "pending_count",
                "executed_count",
                "queued_count",
                "execute_attempts",
                "execute_failures",
            ):
                if not _is_nonnegative_int(event.get(field)):
                    errors.append(
                        "pipeline_executed missing/invalid %s for %r" % (field, rid)
                    )
            if event.get("executed") is not True:
                errors.append("pipeline_executed marked not executed: %r" % rid)
            if event.get("pending_count") != len(raw_commands):
                errors.append(
                    "pipeline_executed pending/commands count mismatch: %r" % rid
                )
            if event.get("executed_count") != len(raw_commands):
                errors.append(
                    "pipeline_executed executed_count/commands mismatch: %r" % rid
                )
            if _is_nonnegative_int(event.get("pending_count")) and event.get("pending_count") <= 0:
                errors.append("pipeline_executed pending_count is zero for %r" % rid)
            if _is_nonnegative_int(event.get("executed_count")) and event.get("executed_count") <= 0:
                errors.append("pipeline_executed executed_count is zero for %r" % rid)
            if event.get("execute_attempts") != 1:
                errors.append("pipeline_executed execute_attempts != 1 for %r" % rid)
            if event.get("execute_failures") != 0:
                errors.append("pipeline_executed execute_failures != 0 for %r" % rid)
            if event.get("queued_count") != len(raw_commands):
                errors.append(
                    "pipeline_executed queued_count != command count for %r" % rid
                )
            event_summary = {
                "pipeline_id": pid,
                "pending_count": event.get("pending_count"),
                "executed_count": event.get("executed_count"),
                "queued_count": event.get("queued_count"),
                "execute_attempts": event.get("execute_attempts"),
                "execute_failures": event.get("execute_failures"),
                "commands": len(command_records),
                "raw_commands": len(raw_commands),
            }
            session["pipeline_success_events_total"] += 1
            session["pipeline_success_command_total"] += len(command_records)
            session["pipeline_events"].append(event_summary)
            if _is_valid_pipeline_id(pid):
                session["success_events_by_pipeline"].setdefault(pid, []).append(
                    event_summary
                )
            session["pipeline_executed_commands"].extend(command_records)
            session["executed_commands"].extend(command_records)
        elif kind == "redis_direct_executed":
            rid = event.get("recording_id")
            if rid not in sessions:
                errors.append("redis_direct_executed without recording: %r" % rid)
                continue
            session = sessions[rid]
            session["direct_events_total"] += 1
            command = event.get("command")
            valid_command, issue = _validate_command_record(command)
            if not valid_command:
                errors.append(
                    "invalid redis_direct_executed command for %s: %s" % (rid, issue)
                )
                continue
            session["direct_command_total"] += 1
            session["direct_commands"].append(command)
            session["executed_commands"].append(command)
        elif kind == "recording_finalize":
            rid = event.get("recording_id")
            if rid not in sessions:
                errors.append("recording_finalize without recording: %r" % rid)
                continue
            if sessions[rid]["finalize"] is not None:
                errors.append("duplicate recording_finalize: %r" % rid)
            sessions[rid]["finalize"] = event
        elif kind == "command_exit":
            command_exit_events.append(event)
        elif kind == "command_exception":
            errors.append("child command exception: %r" % event)
        else:
            errors.append("unknown event kind: %r" % kind)

    for rid, session in sessions.items():
        if session["finalize"] is None:
            errors.append("missing recording_finalize for %s" % rid)

    for index, event in enumerate(command_exit_events):
        code = event.get("exit_code")
        if type(code) is not int or code not in (0, 1):
            errors.append(
                "command_exit invalid exit_code at index %d: %r" % (index, code)
            )
    if len(command_exit_events) != 1:
        errors.append(
            "expected exactly one command_exit event; got %d"
            % len(command_exit_events)
        )
    if len(command_exit_events) == 1:
        only_event = command_exit_events[0]
        only_code = only_event.get("exit_code")
        if type(only_code) is int and only_code in (0, 1):
            command_exit = only_event

    return {
        "events": events,
        "test_order": test_order,
        "test_results": test_results,
        "sessions": sessions,
        "command_exit": command_exit,
        "command_exit_events": command_exit_events,
        "errors": errors,
    }


def validate_command_exit(parsed_events, actual_exit_code):
    """Validate the single command_exit event against the real child rc."""
    reasons = []
    events = parsed_events.get("command_exit_events") or []
    if len(events) != 1:
        reasons.append(
            "expected exactly one command_exit event; got %d" % len(events)
        )
    if type(actual_exit_code) is not int:
        reasons.append(
            "actual child return code is not an exact non-bool int: %r"
            % (actual_exit_code,)
        )
    event = parsed_events.get("command_exit")
    if event is None:
        reasons.append("missing or invalid command_exit event")
    else:
        code = event.get("exit_code")
        if type(code) is not int or isinstance(code, bool):
            reasons.append(
                "command_exit exit_code is not an exact non-bool int: %r" % (code,)
            )
        elif code != actual_exit_code:
            reasons.append(
                "command_exit exit_code %r != actual child return code %r"
                % (code, actual_exit_code)
            )
    return reasons


def summarize_sessions(parsed):
    errors = []
    per_test = {test_id: [] for test_id in EXPECTED_IDS}
    for rid, session in parsed["sessions"].items():
        test_id = session["test_id"]
        if test_id not in per_test:
            errors.append("session outside expected tests: %r" % test_id)
            continue

        commands = list(session["executed_commands"])
        invalid_command_records = []
        for command_index, command in enumerate(commands):
            valid_command, issue = _validate_command_record(command)
            if not valid_command:
                invalid_command_records.append(
                    {"index": command_index, "issue": issue, "command": command}
                )
                errors.append(
                    "invalid executed command[%d] in session %s: %s"
                    % (command_index, rid, issue)
                )
        if invalid_command_records:
            # Do not filter invalid records out of the evidence; report them
            # explicitly and still compute type-safe metrics for diagnostics.
            pass

        names = []
        key_counter = Counter()
        for command in commands:
            if isinstance(command, dict):
                raw_name = command.get("name")
                names.append(raw_name.lower() if isinstance(raw_name, str) else "")
                raw_args = command.get("args")
                if (
                    isinstance(raw_args, list)
                    and raw_args
                    and isinstance(raw_args[0], str)
                ):
                    key_counter[raw_args[0]] += 1
            else:
                names.append("")
        name_counter = Counter(names)
        write_count = sum(
            count for name, count in name_counter.items() if name in WRITE_COMMANDS
        )

        finalize = session["finalize"] if isinstance(session["finalize"], dict) else {}
        pipelines = finalize.get("pipelines")
        if not isinstance(pipelines, list):
            errors.append("recording_finalize pipelines missing/not list for %s" % rid)
            pipelines = []
        raw_len = finalize.get("raw_commands_len")
        raw_len_valid = _is_nonnegative_int(raw_len)
        if not raw_len_valid:
            errors.append(
                "recording_finalize raw_commands_len missing/invalid for %s: %r"
                % (rid, raw_len)
            )

        created_ids = list(session["created_pipeline_ids"])
        if len(created_ids) != len(set(created_ids)):
            errors.append("duplicate created pipeline_id for %s" % rid)
        created_id_set = set(created_ids)
        finalize_ids = []
        seen_finalize_ids = set()
        invalid_pipelines = []
        executed_pipelines = 0
        unused_empty_pipelines = 0
        finalize_executed_commands_total = 0
        finalize_queued_total = 0
        finalize_attempts_total = 0
        finalize_failures_total = 0
        finalize_pending_total = 0

        for index, pipe in enumerate(pipelines):
            reasons = []
            pid = None
            if not isinstance(pipe, dict):
                reasons.append("pipeline record is not an object")
            else:
                pid = pipe.get("pipeline_id")
                if not _is_valid_pipeline_id(pid):
                    reasons.append("pipeline_id missing or invalid")
                    pid = None
                else:
                    if pid in seen_finalize_ids:
                        reasons.append("duplicate finalize pipeline_id")
                    else:
                        seen_finalize_ids.add(pid)
                        finalize_ids.append(pid)
                    if pid not in created_id_set:
                        reasons.append("finalize pipeline_id was not created")

                reasons.extend(validate_pipeline_lifecycle(pipe))
                successes = (
                    session["success_events_by_pipeline"].get(pid, []) if pid else []
                )
                failed_for_pid = [
                    item
                    for item in session["failed_pipeline_events"]
                    if pid is not None and item.get("pipeline_id") == pid
                ]
                executed = pipe.get("executed")
                if executed is True:
                    executed_pipelines += 1
                    if len(successes) != 1:
                        reasons.append(
                            "executed pipeline must have exactly one success event, got %d"
                            % len(successes)
                        )
                    if failed_for_pid:
                        reasons.append("executed pipeline has failed execute event")
                    if len(successes) == 1:
                        success = successes[0]
                        comparisons = (
                            ("commands", "executed_commands_count"),
                            ("pending_count", "executed_commands_count"),
                            ("queued_count", "queued_count"),
                            ("execute_attempts", "execute_attempts"),
                            ("execute_failures", "execute_failures"),
                        )
                        for event_field, pipe_field in comparisons:
                            if success.get(event_field) != pipe.get(pipe_field):
                                reasons.append(
                                    "success event %s=%r != finalize %s=%r"
                                    % (
                                        event_field,
                                        success.get(event_field),
                                        pipe_field,
                                        pipe.get(pipe_field),
                                    )
                                )
                elif executed is False:
                    unused_empty_pipelines += 1
                    if successes:
                        reasons.append("unused pipeline has success event(s)")
                    if failed_for_pid:
                        reasons.append("unused pipeline has failed execute event")
                else:
                    reasons.append("executed missing or not bool")

                for field, current in (
                    ("executed_commands_count", finalize_executed_commands_total),
                    ("queued_count", finalize_queued_total),
                    ("execute_attempts", finalize_attempts_total),
                    ("execute_failures", finalize_failures_total),
                    ("pending_count", finalize_pending_total),
                ):
                    if _is_nonnegative_int(pipe.get(field)):
                        if field == "executed_commands_count":
                            finalize_executed_commands_total += pipe[field]
                        elif field == "queued_count":
                            finalize_queued_total += pipe[field]
                        elif field == "execute_attempts":
                            finalize_attempts_total += pipe[field]
                        elif field == "execute_failures":
                            finalize_failures_total += pipe[field]
                        elif field == "pending_count":
                            finalize_pending_total += pipe[field]

            if reasons:
                invalid_pipelines.append(
                    {
                        "index": index,
                        "pipeline_id": pid,
                        "reasons": reasons,
                        "pipeline": pipe,
                    }
                )

        if len(created_ids) != len(pipelines) or session["pipeline_created"] != len(pipelines):
            errors.append(
                "pipeline creation count mismatch for %s: created=%d events=%d finalize=%d"
                % (
                    rid,
                    len(created_ids),
                    session["pipeline_created"],
                    len(pipelines),
                )
            )
        if len(finalize_ids) != len(pipelines) or set(finalize_ids) != created_id_set:
            errors.append(
                "pipeline identity mismatch for %s: created=%r finalize=%r"
                % (rid, created_ids, finalize_ids)
            )
        for pid in session["success_events_by_pipeline"]:
            if pid not in created_id_set or pid not in seen_finalize_ids:
                errors.append(
                    "success event for unknown/unfinalized pipeline_id %r in %s"
                    % (pid, rid)
                )

        all_pipelines_valid = not invalid_pipelines
        if not all_pipelines_valid:
            errors.append(
                "invalid pipeline lifecycle for %s: %r"
                % (rid, [item["reasons"] for item in invalid_pipelines])
            )

        success_event_count = session["pipeline_success_events_total"]
        success_command_total = session["pipeline_success_command_total"]
        failed_event_count = session["pipeline_failed_events_total"]
        direct_event_count = session["direct_events_total"]
        direct_command_total = session["direct_command_total"]
        pipeline_conservation_reasons = []
        if success_event_count != executed_pipelines:
            pipeline_conservation_reasons.append(
                "pipeline_executed events %d != executed pipelines %d"
                % (success_event_count, executed_pipelines)
            )
        if failed_event_count != 0:
            pipeline_conservation_reasons.append(
                "pipeline_execute_failed events %d != 0" % failed_event_count
            )
        if success_command_total != finalize_executed_commands_total:
            pipeline_conservation_reasons.append(
                "success event commands %d != finalize executed_commands total %d"
                % (success_command_total, finalize_executed_commands_total)
            )
        if finalize_queued_total != success_command_total:
            pipeline_conservation_reasons.append(
                "finalize queued total %d != success event commands %d"
                % (finalize_queued_total, success_command_total)
            )
        if finalize_attempts_total != executed_pipelines:
            pipeline_conservation_reasons.append(
                "finalize execute attempts total %d != executed pipelines %d"
                % (finalize_attempts_total, executed_pipelines)
            )
        if finalize_failures_total != 0:
            pipeline_conservation_reasons.append(
                "finalize execute failures total %d != 0" % finalize_failures_total
            )
        if finalize_pending_total != 0:
            pipeline_conservation_reasons.append(
                "finalize pending total %d != 0" % finalize_pending_total
            )
        if success_command_total != len(session["pipeline_executed_commands"]):
            pipeline_conservation_reasons.append(
                "success command total %d != stored pipeline command count %d"
                % (success_command_total, len(session["pipeline_executed_commands"]))
            )
        if pipeline_conservation_reasons:
            pipeline_conservation_valid = False
            errors.extend(
                "pipeline conservation error for %s: %s" % (rid, item)
                for item in pipeline_conservation_reasons
            )
        else:
            pipeline_conservation_valid = True

        boundary_reasons = []
        if direct_event_count != direct_command_total:
            boundary_reasons.append(
                "direct events %d != valid direct commands %d"
                % (direct_event_count, direct_command_total)
            )
        if direct_command_total != len(session["direct_commands"]):
            boundary_reasons.append(
                "valid direct command total %d != stored direct commands %d"
                % (direct_command_total, len(session["direct_commands"]))
            )
        expected_total = success_command_total + direct_command_total
        if len(commands) != expected_total:
            boundary_reasons.append(
                "executed commands total %d != pipeline %d + direct %d"
                % (len(commands), success_command_total, direct_command_total)
            )
        raw_matches = (
            raw_len_valid
            and raw_len == expected_total
            and raw_len == len(commands)
            and len(commands) == expected_total
        )
        if not raw_matches:
            boundary_reasons.append(
                "raw recording length %r != pipeline %d + direct %d (executed total %d)"
                % (raw_len, success_command_total, direct_command_total, len(commands))
            )
        if boundary_reasons:
            raw_boundaries_valid = False
            errors.extend(
                "command boundary error for %s: %s" % (rid, item)
                for item in boundary_reasons
            )
        else:
            raw_boundaries_valid = True

        summary = {
            "recording_id": rid,
            "total_commands": len(commands),
            "write_commands": write_count,
            "read_commands": len(commands) - write_count,
            "command_counts": dict(sorted(name_counter.items())),
            "unique_keys": len(key_counter),
            "key_counts": dict(sorted(key_counter.items())),
            "pipelines_created": session["pipeline_created"],
            "executed_pipelines": executed_pipelines,
            "unused_empty_pipelines": unused_empty_pipelines,
            "pipeline_execute_events": success_event_count,
            "pipeline_success_events": success_event_count,
            "pipeline_success_command_total": success_command_total,
            "finalize_executed_commands_total": finalize_executed_commands_total,
            "finalize_queued_total": finalize_queued_total,
            "finalize_attempts_total": finalize_attempts_total,
            "finalize_failures_total": finalize_failures_total,
            "finalize_pending_total": finalize_pending_total,
            "pipeline_conservation_valid": pipeline_conservation_valid,
            "direct_events": direct_event_count,
            "direct_command_total": direct_command_total,
            "raw_boundaries_valid": raw_boundaries_valid,
            "raw_commands_len": raw_len,
            "raw_matches_executed_events": raw_matches,
            "all_pipelines_lifecycle_valid": all_pipelines_valid,
            "invalid_pipelines": invalid_pipelines,
            "invalid_command_records": invalid_command_records,
            "pipeline_conservation_reasons": pipeline_conservation_reasons,
            "boundary_reasons": boundary_reasons,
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
            "executed_pipelines": sum(item["executed_pipelines"] for item in sessions),
            "unused_empty_pipelines": sum(
                item["unused_empty_pipelines"] for item in sessions
            ),
            "pipeline_success_events": sum(
                item["pipeline_success_events"] for item in sessions
            ),
            "pipeline_success_command_total": sum(
                item["pipeline_success_command_total"] for item in sessions
            ),
            "direct_events": sum(item["direct_events"] for item in sessions),
            "direct_command_total": sum(
                item["direct_command_total"] for item in sessions
            ),
            "all_pipelines_lifecycle_valid": all(
                item["all_pipelines_lifecycle_valid"] for item in sessions
            ),
            "pipeline_conservation_valid": all(
                item["pipeline_conservation_valid"] for item in sessions
            ),
            "raw_boundaries_valid": all(
                item["raw_boundaries_valid"] for item in sessions
            ),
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
        "schema": "r4-hosted-focused-result-v3",
        "parser": "r4-focused-controlled-interleaved-v3",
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
            "found": stdout_parse["found"],
            "ran": stdout_parse["ran"],
            "summary": stdout_parse["summary"],
            "results": stdout_parse["results"],
            "format_errors": stdout_parse["format_errors"],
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
        reasons.extend(
            "stdout format error: %s" % item
            for item in stdout_parse["format_errors"]
        )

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
        if stdout_parse["found"] != 11:
            reasons.append(
                "stdout Found count is not 11: %r" % stdout_parse["found"]
            )
        if stdout_parse["ran"] != 11:
            reasons.append("stdout Ran count is not 11: %r" % stdout_parse["ran"])
        reasons.extend(validate_command_exit(parsed_events, exit_code))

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
