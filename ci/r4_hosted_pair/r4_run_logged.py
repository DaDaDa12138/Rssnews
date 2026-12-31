#!/usr/bin/env python3
"""Run one verification command, stream/archive its log, preserve exit status."""

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def write_json(path, payload):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--name", required=True)
    parser.add_argument("--cwd", required=True)
    parser.add_argument("--log", required=True)
    parser.add_argument("--meta", required=True)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)

    command = list(args.command)
    if command and command[0] == "--":
        command = command[1:]
    if not command:
        parser.error("missing command after --")

    log_path = Path(args.log).resolve()
    meta_path = Path(args.meta).resolve()
    log_path.parent.mkdir(parents=True, exist_ok=True)
    meta_path.parent.mkdir(parents=True, exist_ok=True)

    meta = {
        "schema": "r4-hosted-command-result-v1",
        "name": args.name,
        "argv": command,
        "cwd": str(Path(args.cwd).resolve()),
        "started_at": utc_now(),
        "exit_code": None,
        "log": str(log_path),
        "meta": str(meta_path),
    }

    exit_code = 1
    try:
        with open(log_path, "w", encoding="utf-8") as log_stream:
            process = subprocess.Popen(
                command,
                cwd=args.cwd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
            )
            assert process.stdout is not None
            for line in process.stdout:
                log_stream.write(line)
                log_stream.flush()
                sys.stdout.write(line)
                sys.stdout.flush()
            exit_code = process.wait()
    except Exception as exc:
        meta["runner_exception"] = "%s: %s" % (type(exc).__name__, exc)
        print("R4_LOGGED_RUNNER_ERROR: %s" % meta["runner_exception"], file=sys.stderr)
        exit_code = 1
    finally:
        meta["exit_code"] = exit_code
        meta["finished_at"] = utc_now()
        write_json(meta_path, meta)

    print("R4_LOGGED_COMMAND name=%s exit_code=%s" % (args.name, exit_code))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
