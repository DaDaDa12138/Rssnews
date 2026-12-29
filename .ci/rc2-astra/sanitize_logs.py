#!/usr/bin/env python3
"""Copy CI diagnostics into evidence with secrets/emails redacted.

Runs in an if: always() step.  Only sanitized text is written to evidence;
raw logs are never copied.  Missing critical logs, malformed startup key/value
lines, or sanitization failures make this step fail (exit 1).
"""
import json
import os
import pathlib
import re
import subprocess
import sys

EVIDENCE = pathlib.Path(os.environ.get("RC2_ASTRA_EVIDENCE_DIR", "/tmp/rc2-astra-evidence"))
SECRET_KEYS = [
    "R02_TEST_ENV_TOKEN", "POSTGRES_PASSWORD", "SECRET_KEY", "AI_API_KEY",
    "RC2_ASTRA_PASSWORD", "RC2_ASTRA_RTL_PASSWORD", "EMAIL_HOST_PASSWORD",
]
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
SENSITIVE_RE = re.compile(r"(?i)(password|token|secret|cookie|authorization|sessionid)(\s*[:=]\s*)([^\s,;\"']+)")
STATUS_FIELDS = {
    'ok': '[01]', 'stage': '[a-z][a-z_]{0,40}', 'health': '[01]',
    'pid': '0|[1-9][0-9]*', 'exit_code': '0|[1-9][0-9]{0,2}',
    'test_rc': '-1|0|[1-9][0-9]{0,2}',
}
LOG_SPECS = [
    ("server.log", "/tmp/rc2-astra-web.log"),
    ("app.log", "/tmp/rc2-astra-logs/test.log"),
    ("prep.log", "/tmp/rc2-astra-prep.log"),
    ("boundary.log", "/tmp/rc2-astra-boundary.out"),
    ("postgres.log", "/tmp/rc2-astra-logs/postgres.log"),
    ("redis.log", "/tmp/rc2-astra-logs/redis.log"),
]
TEST_STDOUT = ("test-stdout.log", "/tmp/rc2-astra-test.out")


def sanitize_text(text, secrets):
    redactions = 0
    for secret in secrets:
        if secret and secret in text:
            redactions += text.count(secret)
            text = text.replace(secret, "[REDACTED]")
    text, count = SENSITIVE_RE.subn(lambda m: m.group(1) + m.group(2) + "[REDACTED]", text)
    redactions += count
    text, count = EMAIL_RE.subn("[EMAIL]", text)
    redactions += count
    return text, redactions


def copy_log(src, dst, secrets, max_bytes=300000):
    src = pathlib.Path(src)
    dst = pathlib.Path(dst)
    if not src.exists():
        return {"source": str(src), "output": str(dst), "present": False, "bytes": 0, "redactions": 0, "error": "missing"}
    try:
        raw = src.read_bytes()
        if len(raw) > max_bytes:
            raw = raw[-max_bytes:]
        text, redactions = sanitize_text(raw.decode("utf-8", "replace"), secrets)
        if any(secret and secret in text for secret in secrets):
            raise RuntimeError("secret_remained_after_redaction")
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(text, encoding="utf-8")
        return {"source": str(src), "output": str(dst), "present": True, "bytes": len(text.encode("utf-8")), "redactions": redactions, "error": ""}
    except Exception as error:  # noqa: BLE001
        return {"source": str(src), "output": str(dst), "present": False, "bytes": 0, "redactions": 0, "error": "%s:%s" % (type(error).__name__, str(error)[:120])}


def parse_record(text):
    values = {}
    errors = []
    for lineno, line in enumerate(text.splitlines(), 1):
        key, sep, value = line.partition('=')
        if not sep or key not in STATUS_FIELDS or not re.fullmatch(STATUS_FIELDS[key], value):
            errors.append('invalid_field:%d' % lineno)
        elif key in values:
            errors.append('duplicate_field:%d' % lineno)
        else:
            values[key] = value
    if set(values) != set(STATUS_FIELDS):
        errors.append('incomplete_record')
    elif values['ok'] == '1':
        if (values['stage'], values['health'], values['exit_code']) != ('health', '1', '0') or values['pid'] == '0':
            errors.append('inconsistent_success')
    elif values['health'] != '0' or values['exit_code'] == '0' or values['test_rc'] != '-1':
        errors.append('inconsistent_failure')
    return values, errors


def parse_status_lines(path):
    try:
        return parse_record(path.read_text(encoding='utf-8'))
    except (OSError, UnicodeError) as error:
        return {}, ['status_read_%s' % type(error).__name__]


def startup_ok(values, errors):
    return not errors and values.get('ok') == '1'


def format_contract():
    writer = pathlib.Path(__file__).with_name('run_isolated_boundary.sh')
    cases = {}
    for name, fields in {
        'initial': '0 boundary 0 0 1 -1', 'preflight': '0 preflight 0 0 1 -1',
        'failed_health': '0 health 0 123 1 -1', 'failed_endpoint': '0 endpoints 0 123 1 -1',
        'started': '1 health 1 123 0 -1', 'test_failed': '1 health 1 123 0 1',
        'success': '1 health 1 123 0 0',
    }.items():
        args = fields.split()
        raw = subprocess.check_output(['/bin/bash', str(writer), '--format-startup', *args],
                                      text=True, timeout=3, env={'PATH': '/usr/bin:/bin'})
        data, errors = parse_record(raw)
        if errors or data != dict(zip(STATUS_FIELDS, args)) or startup_ok(data, errors) != (args[0] == '1'):
            raise ValueError(name)
        cases[name] = {'startup_ok': startup_ok(data, errors), 'fields': data}
    rejected = []
    for name, malformed in {'packed': 'ok=1 stage=health health=1 pid=123\ntest_rc=0\n',
                            'duplicate': raw + 'ok=1\n', 'unknown': raw + 'extra=0\n',
                            'missing': raw.replace('health=1\n', ''), 'empty': '',
                            'bad_pid': raw.replace('pid=123', 'pid=0'),
                            'inconsistent': raw.replace('health=1', 'health=0')}.items():
        data, errors = parse_record(malformed)
        if not errors or startup_ok(data, errors):
            raise ValueError(name)
        rejected.append(name)
    print(json.dumps({'ok': True, 'cases': cases, 'rejected': rejected}, sort_keys=True))


def main():
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    secrets = [os.environ.get(k, "") for k in SECRET_KEYS if os.environ.get(k)]
    failures = []
    summary = {
        "schema": "rc2-astra.log_sanitization.v1",
        "run_id": os.environ.get("GITHUB_RUN_ID") or os.environ.get("RC2_ASTRA_RUN_ID", ""),
        "run_attempt": os.environ.get("GITHUB_RUN_ATTEMPT") or os.environ.get("RC2_ASTRA_RUN_ATTEMPT", ""),
        "ok": False,
        "failures": failures,
        "logs": [],
        "startup": None,
        "test_stdout": None,
    }
    for name, src in LOG_SPECS:
        entry = copy_log(src, EVIDENCE / name, secrets)
        summary["logs"].append(entry)
        if not entry["present"]:
            failures.append("missing_or_failed_log:%s:%s" % (name, entry["error"]))
    test_entry = copy_log(TEST_STDOUT[1], EVIDENCE / TEST_STDOUT[0], secrets)
    summary["test_stdout"] = test_entry
    if not test_entry["present"]:
        failures.append("missing_or_failed_log:%s:%s" % (TEST_STDOUT[0], test_entry["error"]))

    status_path = pathlib.Path("/tmp/rc2-astra-startup-status")
    status_lines, status_errors = parse_status_lines(status_path)
    failures.extend("startup_status:%s" % error for error in status_errors)
    server_log = pathlib.Path("/tmp/rc2-astra-web.log")
    tail = ""
    if server_log.exists():
        try:
            raw = server_log.read_text(encoding="utf-8", errors="replace")[-4000:]
            tail, _ = sanitize_text(raw, secrets)
        except OSError as error:
            failures.append("server_tail_%s" % type(error).__name__)
    startup = {
        "schema": "rc2-astra.server_startup.v1",
        "run_id": os.environ.get("GITHUB_RUN_ID") or os.environ.get("RC2_ASTRA_RUN_ID", ""),
        "ok": startup_ok(status_lines, status_errors),
        "stage": status_lines.get("stage", "unknown"),
        "health": status_lines.get("health", ""),
        "exit_code": status_lines.get("exit_code", ""),
        "pid": status_lines.get("pid", ""),
        "test_rc": status_lines.get("test_rc", ""),
        "status_keys": sorted(status_lines),
        "status_parse_errors": status_errors,
        "log_present": server_log.exists(),
        "log_tail": tail,
    }
    (EVIDENCE / "server-startup.json").write_text(json.dumps(startup, indent=2) + "\n", encoding="utf-8")
    summary["startup"] = {"ok": startup["ok"], "stage": startup["stage"], "log_present": startup["log_present"], "status_parse_errors": status_errors}
    summary["ok"] = not failures
    (EVIDENCE / "log-sanitization.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, sort_keys=True))
    return 0 if summary["ok"] else 1


if __name__ == "__main__":
    if sys.argv[1:] == ['--format-contract']:
        format_contract()
        raise SystemExit(0)
    try:
        raise SystemExit(main())
    except Exception as error:  # noqa: BLE001
        EVIDENCE.mkdir(parents=True, exist_ok=True)
        (EVIDENCE / "log-sanitization-error.json").write_text(
            json.dumps({"ok": False, "error": "%s: %s" % (type(error).__name__, error)}) + "\n",
            encoding="utf-8",
        )
        raise SystemExit(1)
