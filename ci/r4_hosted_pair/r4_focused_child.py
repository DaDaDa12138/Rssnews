#!/usr/bin/env python3
"""Out-of-tree observer + standard Django test command for one R4 checkout.

The script lives in the verification-entry commit, outside the tested tree.
It imports Django/project modules from R4_TESTED_TREE, installs read-only
observation wrappers around the test module's existing RecordingRedis /
RecordingPipeline classes and unittest.TestCase.run, then invokes Django's
standard ``test`` management command for the focused test module.

It never changes a product or test file and never catches/replaces test
exceptions.  Redis events are written only after the underlying real redis-py
call/pipeline.execute() returns successfully.
"""

import json
import os
import re
import sys
import unittest
from pathlib import Path

TEST_MODULE = "apps.reader.tests_river_search_unread_scope"
TEST_CLASS = "RiverSearchUnreadScopeTests"
TEST_REL_PATH = "apps/reader/tests_river_search_unread_scope.py"
TEST_LABEL = TEST_MODULE


def _safe(value):
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, bytes):
        return value.decode("utf-8", "backslashreplace")
    return repr(value)


def _command(name, args, kwargs):
    return {
        "name": str(name),
        "args": [_safe(item) for item in args],
        "kwargs": {str(key): _safe(value) for key, value in kwargs.items()},
    }


def main():
    tree = Path(os.environ["R4_TESTED_TREE"]).resolve()
    events_path = Path(os.environ["R4_EVENTS_PATH"]).resolve()
    events_path.parent.mkdir(parents=True, exist_ok=True)

    # The script directory is the entry's ci/r4_hosted_pair directory.  Put
    # the tested checkout first so every project import comes from that tree.
    sys.path.insert(0, str(tree))
    os.chdir(tree)
    os.environ["DJANGO_SETTINGS_MODULE"] = "newsblur_web.settings_test"

    events_stream = open(events_path, "a", encoding="utf-8")

    def emit(event, **fields):
        payload = {"event": event, **fields}
        events_stream.write(
            json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str) + "\n"
        )
        events_stream.flush()

    import django

    django.setup()

    settings_module = sys.modules.get("newsblur_web.settings_test")
    if settings_module is None or not getattr(settings_module, "__file__", None):
        raise RuntimeError("settings_test module was not imported")
    settings_file = Path(settings_module.__file__).resolve()
    if tree not in settings_file.parents:
        raise RuntimeError("settings_test loaded outside tested tree: %s" % settings_file)

    test_module = __import__(TEST_MODULE, fromlist=["*"])
    test_file = Path(test_module.__file__).resolve()
    expected_test_file = (tree / TEST_REL_PATH).resolve()
    if test_file != expected_test_file:
        raise RuntimeError("test module loaded outside tested tree: %s" % test_file)

    RecordingRedis = test_module.RecordingRedis
    RecordingPipeline = test_module.RecordingPipeline

    state = {
        "test_id": None,
        "recording_counter": 0,
        "recordings": {},
        "list_to_rid": {},
    }

    def parse_failure(tb):
        lines = tb.splitlines()
        failure_file = None
        failure_line = None
        failure_function = None
        for match in re.finditer(r'File "([^"]+)", line (\d+), in ([^\n]+)', tb):
            candidate_file = match.group(1)
            if candidate_file.endswith(TEST_REL_PATH):
                failure_file = candidate_file
                failure_line = int(match.group(2))
                failure_function = match.group(3)
        exception_type = None
        exception_message = ""
        for index, raw in enumerate(lines):
            if not raw or raw[0].isspace():
                continue
            match = re.match(
                r"^([A-Za-z_][A-Za-z0-9_.]*(?:Error|Exception|Failure|Exit|Interrupt))(?::\s?(.*))?$",
                raw,
            )
            if match:
                exception_type = match.group(1)
                rest = [match.group(2) or ""] + lines[index + 1 :]
                exception_message = "\n".join(rest).strip()
                break
        source_line = None
        if failure_file and failure_line:
            try:
                source_lines = Path(failure_file).read_text(encoding="utf-8").splitlines()
                source_line = source_lines[failure_line - 1].strip()
            except (OSError, IndexError):
                source_line = None
        return {
            "file": failure_file,
            "line": failure_line,
            "function": failure_function,
            "exception_type": exception_type,
            "exception_message": exception_message,
            "assertion_source": source_line,
            "traceback": tb,
        }

    def find_entry(entries, test_id):
        for test, detail in entries:
            if test.id() == test_id:
                return detail
        return None

    # ---- observers (no test behavior is replaced) -------------------------

    original_redis_init = RecordingRedis.__init__

    def traced_redis_init(self, client, recording):
        original_redis_init(self, client, recording)
        test_id = state["test_id"] or "<outside-test>"
        state["recording_counter"] += 1
        rid = "%s#%d" % (test_id, state["recording_counter"])
        self._r4_recording_id = rid
        state["recordings"][rid] = {
            "test_id": test_id,
            "recording": recording,
            "pipelines": [],
            "pipeline_counter": 0,
        }
        state["list_to_rid"][id(recording["commands"])] = rid
        emit("recording_created", test_id=test_id, recording_id=rid)

    RecordingRedis.__init__ = traced_redis_init

    original_pipeline_init = RecordingPipeline.__init__

    def traced_pipeline_init(self, pipeline, commands, pipelines):
        original_pipeline_init(self, pipeline, commands, pipelines)
        rid = state["list_to_rid"].get(id(commands))
        self._r4_recording_id = rid
        pid = None
        if rid in state["recordings"]:
            recording_state = state["recordings"][rid]
            recording_state["pipeline_counter"] += 1
            pid = "%s#p%d" % (rid, recording_state["pipeline_counter"])
            self._r4_pipeline_id = pid
            recording_state["pipelines"].append(self)
        emit(
            "pipeline_created",
            test_id=state["test_id"],
            recording_id=rid,
            pipeline_id=pid,
            pending_count=len(self.pending_commands),
            queued_count=getattr(self, "queued_count", None),
            execute_attempts=getattr(self, "execute_attempts", None),
            execute_failures=getattr(self, "execute_failures", None),
        )

    RecordingPipeline.__init__ = traced_pipeline_init

    original_redis_getattr = RecordingRedis.__getattr__

    def traced_redis_getattr(self, name):
        attr = original_redis_getattr(self, name)
        if not callable(attr):
            return attr
        rid = getattr(self, "_r4_recording_id", None)

        def record(*args, **kwargs):
            result = attr(*args, **kwargs)
            emit(
                "redis_direct_executed",
                test_id=state["test_id"],
                recording_id=rid,
                command=_command(name, args, kwargs),
            )
            return result

        return record

    RecordingRedis.__getattr__ = traced_redis_getattr

    original_pipeline_getattr = RecordingPipeline.__getattr__

    def traced_pipeline_getattr(self, name):
        attr = original_pipeline_getattr(self, name)
        if name != "execute" or not callable(attr):
            return attr

        def execute(*args, **kwargs):
            pending = list(self.pending_commands)
            before = len(self.executed_commands)
            rid = getattr(self, "_r4_recording_id", None)
            pid = getattr(self, "_r4_pipeline_id", None)
            try:
                result = attr(*args, **kwargs)
            except BaseException as exc:
                emit(
                    "pipeline_execute_failed",
                    test_id=state["test_id"],
                    recording_id=rid,
                    pipeline_id=pid,
                    pending_count=len(self.pending_commands),
                    queued_count=getattr(self, "queued_count", None),
                    execute_attempts=getattr(self, "execute_attempts", None),
                    execute_failures=getattr(self, "execute_failures", None),
                    exception_type=type(exc).__name__,
                    message=str(exc),
                )
                raise
            newly_executed = list(self.executed_commands[before:])
            emit(
                "pipeline_executed",
                test_id=state["test_id"],
                recording_id=rid,
                pipeline_id=pid,
                pending_count=len(pending),
                executed_count=len(newly_executed),
                executed=True,
                queued_count=getattr(self, "queued_count", None),
                execute_attempts=getattr(self, "execute_attempts", None),
                execute_failures=getattr(self, "execute_failures", None),
                commands=[
                    _command(cmd_name, cmd_args, cmd_kwargs)
                    for cmd_name, cmd_args, cmd_kwargs in newly_executed
                ],
            )
            return result

        return execute

    RecordingPipeline.__getattr__ = traced_pipeline_getattr

    original_testcase_run = unittest.TestCase.run

    def traced_testcase_run(self, result=None):
        test_id = self.id()
        previous_test_id = state["test_id"]
        state["test_id"] = test_id
        emit("test_start", test_id=test_id)
        try:
            try:
                return_value = original_testcase_run(self, result)
            except BaseException as exc:
                emit(
                    "test_abnormal",
                    test_id=test_id,
                    exception_type=type(exc).__name__,
                    message=str(exc),
                )
                raise
            else:
                for rid, recording_state in list(state["recordings"].items()):
                    if recording_state["test_id"] != test_id:
                        continue
                    pipelines = []
                    for pipeline in recording_state["pipelines"]:
                        pipelines.append(
                            {
                                "pipeline_id": getattr(pipeline, "_r4_pipeline_id", None),
                                "executed": bool(pipeline.executed),
                                "execute_attempts": getattr(pipeline, "execute_attempts", None),
                                "execute_failures": getattr(pipeline, "execute_failures", None),
                                "queued_count": getattr(pipeline, "queued_count", None),
                                "pending_count": len(pipeline.pending_commands),
                                "pending_commands": [
                                    str(item[0]) for item in pipeline.pending_commands
                                ],
                                "executed_commands_count": len(pipeline.executed_commands),
                            }
                        )
                    emit(
                        "recording_finalize",
                        test_id=test_id,
                        recording_id=rid,
                        raw_commands_len=len(recording_state["recording"].get("commands", [])),
                        pipelines=pipelines,
                    )
                if result is None:
                    emit("test_result", test_id=test_id, outcome="UNOBSERVED", failure=None)
                else:
                    failure_tb = find_entry(result.failures, test_id)
                    error_tb = find_entry(result.errors, test_id)
                    skipped_reason = find_entry(result.skipped, test_id)
                    expected_tb = find_entry(result.expectedFailures, test_id)
                    unexpected = any(
                        test.id() == test_id for test in result.unexpectedSuccesses
                    )
                    failure = None
                    if skipped_reason is not None:
                        outcome = "SKIP"
                    elif failure_tb is not None:
                        outcome = "FAIL"
                        failure = parse_failure(failure_tb)
                    elif error_tb is not None:
                        outcome = "ERROR"
                        failure = parse_failure(error_tb)
                    elif expected_tb is not None:
                        outcome = "EXPECTED_FAILURE"
                        failure = parse_failure(expected_tb)
                    elif unexpected:
                        outcome = "UNEXPECTED_SUCCESS"
                    else:
                        outcome = "PASS"
                    emit(
                        "test_result",
                        test_id=test_id,
                        outcome=outcome,
                        failure=failure,
                    )
                return return_value
        finally:
            state["test_id"] = previous_test_id

    unittest.TestCase.run = traced_testcase_run

    from django.core.management import call_command

    exit_code = 1
    try:
        command_result = call_command(
            "test",
            TEST_LABEL,
            "--noinput",
            "--verbosity",
            "2",
        )
    except SystemExit as exc:
        code = exc.code
        exit_code = 0 if code in (0, None, False) else 1
    except BaseException as exc:
        emit(
            "command_exception",
            exception_type=type(exc).__name__,
            message=str(exc),
        )
        raise
    else:
        exit_code = 1 if isinstance(command_result, int) and command_result else 0
    finally:
        emit("command_exit", exit_code=exit_code)
        events_stream.flush()
        events_stream.close()

    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
