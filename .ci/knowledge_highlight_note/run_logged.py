#!/usr/bin/env python3
"""Run one command, preserve its log/exit code, and write JSON metadata."""

import argparse
import datetime
import json
import pathlib
import subprocess
import sys
import time


def utc_now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--name", required=True)
    parser.add_argument("--cwd", required=True)
    parser.add_argument("--log", required=True)
    parser.add_argument("--meta", required=True)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = list(args.command)
    if command and command[0] == "--":
        command = command[1:]
    if not command:
        parser.error("a command is required after --")

    log_path = pathlib.Path(args.log)
    meta_path = pathlib.Path(args.meta)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    meta_path.parent.mkdir(parents=True, exist_ok=True)
    started = utc_now()
    t0 = time.monotonic()
    with log_path.open("w", encoding="utf-8") as log:
        process = subprocess.Popen(
            command,
            cwd=args.cwd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
        )
        assert process.stdout is not None
        for line in process.stdout:
            log.write(line)
            log.flush()
            sys.stdout.write(line)
            sys.stdout.flush()
        exit_code = process.wait()
    finished = utc_now()
    meta = {
        "schema": "kh-command-meta-v1",
        "name": args.name,
        "argv": command,
        "cwd": args.cwd,
        "exit_code": exit_code,
        "started_at": started,
        "finished_at": finished,
        "duration_seconds": round(time.monotonic() - t0, 3),
        "log": str(log_path),
    }
    meta_path.write_text(json.dumps(meta, indent=2) + "\n")
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
