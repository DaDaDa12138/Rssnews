"""Python-side adapter for the bounded Rust feed parser.

The Rust binary is a pure parser: it receives already-fetched bytes on stdin and
returns typed JSON on stdout. Python remains the single writer and the owner of
the normal feedparser result unless an explicitly allowlisted feed is running in
``rust_canary`` mode and the two parsers agree.

Modes (``RSSNEWS_FEED_PARSER_MODE``):

* ``python``       - feedparser only (default, safe rollback).
* ``shadow``       - feedparser is used; Rust parses the same bytes and records
                     agreement/errors in feed-health diagnostics.
* ``rust_canary``  - allowlisted feeds use the Rust result when it is compatible
                     with feedparser; otherwise Python is used and the fallback
                     is recorded.

Only feed ids listed in ``RSSNEWS_FEED_PARSER_ALLOWLIST`` (comma-separated,
capped at five) ever invoke Rust.  The adapter never fetches a URL, never
changes the feed's scheduling, and never writes to the database.
"""

from __future__ import annotations

import html
import json
import logging
import os
import re
import subprocess
import time
from pathlib import Path

import feedparser

logger = logging.getLogger(__name__)

MODE_PYTHON = "python"
MODE_SHADOW = "shadow"
MODE_CANARY = "rust_canary"
VALID_MODES = {MODE_PYTHON, MODE_SHADOW, MODE_CANARY}
MAX_ALLOWLIST = 5
MAX_DIAGNOSTIC_MISMATCHES = 5
DEFAULT_TIMEOUT_MS = 2000
DEFAULT_MAX_INPUT_BYTES = 8 * 1024 * 1024
DEFAULT_MAX_ENTRIES = 500

_REPO_ROOT = Path(__file__).resolve().parent.parent


def parser_mode():
    mode = (os.environ.get("RSSNEWS_FEED_PARSER_MODE") or MODE_PYTHON).strip().lower()
    return mode if mode in VALID_MODES else MODE_PYTHON


def parser_allowlist():
    raw = os.environ.get("RSSNEWS_FEED_PARSER_ALLOWLIST") or ""
    ids = []
    for part in re.split(r"[,\s]+", raw.strip()):
        if not part:
            continue
        try:
            value = int(part)
        except (TypeError, ValueError):
            continue
        if value > 0 and value not in ids:
            ids.append(value)
        if len(ids) >= MAX_ALLOWLIST:
            break
    return ids


def _binary_candidates():
    env = os.environ.get("RSSNEWS_FEED_PARSER_BINARY")
    if env:
        yield Path(env)
    yield Path("/usr/local/bin/feed_core")
    yield _REPO_ROOT / "rust" / "target" / "release" / "feed_core"
    yield _REPO_ROOT / "rust" / "target" / "debug" / "feed_core"


def parser_binary():
    for candidate in _binary_candidates():
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return candidate
    return None


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _record(feed_id, result):
    if not feed_id:
        return
    try:
        from apps.rss_feeds.feed_diagnostics import store_parser_result

        store_parser_result(feed_id, result)
    except Exception:
        logger.debug("could not store feed parser diagnostic", exc_info=True)


def _run_rust(raw_bytes):
    binary = parser_binary()
    if binary is None:
        return None, "binary_not_found"
    if len(raw_bytes) > DEFAULT_MAX_INPUT_BYTES:
        return None, "input_too_large"
    env = dict(os.environ)
    env.setdefault("RUST_BACKTRACE", "0")
    try:
        completed = subprocess.run(
            [
                str(binary),
                "--max-input-bytes",
                str(DEFAULT_MAX_INPUT_BYTES),
                "--max-entries",
                str(DEFAULT_MAX_ENTRIES),
                "--timeout-ms",
                str(DEFAULT_TIMEOUT_MS),
            ],
            input=raw_bytes,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=(DEFAULT_TIMEOUT_MS / 1000.0) + 1.5,
            check=False,
            env=env,
        )
    except FileNotFoundError:
        return None, "binary_not_found"
    except subprocess.TimeoutExpired:
        return None, "timeout"
    except OSError as exc:
        return None, "exec_error:%s" % exc.__class__.__name__
    if completed.returncode != 0:
        try:
            payload = json.loads(completed.stdout.decode("utf-8", "replace"))
            code = (payload.get("error") or {}).get("code") or "exit_%s" % completed.returncode
        except (ValueError, UnicodeError):
            code = "exit_%s" % completed.returncode
        return None, str(code)[:80]
    try:
        payload = json.loads(completed.stdout.decode("utf-8", "replace"))
    except (ValueError, UnicodeError):
        return None, "invalid_json"
    if not payload.get("ok"):
        code = (payload.get("error") or {}).get("code") or "parse_error"
        return None, str(code)[:80]
    return payload, None


def _text(value):
    if value is None:
        return ""
    text = html.unescape(str(value))
    text = re.sub(r"<[^>]*>", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _entry_key(entry):
    if hasattr(entry, "get"):
        return str(entry.get("id") or entry.get("guid") or "")
    return ""


def _entry_link(entry):
    if hasattr(entry, "get"):
        link = entry.get("link")
        if not link:
            links = entry.get("links") or []
            if links:
                link = links[0].get("href") if hasattr(links[0], "get") else None
        return str(link or "")
    return ""


def _python_entries(python_result):
    return list(getattr(python_result, "entries", None) or [])


def _compat_mismatches(python_result, rust_payload):
    mismatches = []
    python_entries = _python_entries(python_result)
    rust_feed = (rust_payload or {}).get("feed") or {}
    rust_entries = rust_feed.get("entries") or []
    if len(python_entries) != len(rust_entries):
        mismatches.append("entry_count:%s!=%s" % (len(python_entries), len(rust_entries)))
    python_feed = getattr(python_result, "feed", None) or {}
    if _text(python_feed.get("title")) != _text(rust_feed.get("title")):
        mismatches.append("feed_title")
    for index, (left, right) in enumerate(zip(python_entries, rust_entries)):
        if _entry_key(left) != _entry_key(right):
            mismatches.append("entry[%s].id" % index)
        if _entry_link(left) != _entry_link(right):
            mismatches.append("entry[%s].link" % index)
        if _text(left.get("title")) != _text(right.get("title")):
            mismatches.append("entry[%s].title" % index)
        left_summary = _text(left.get("summary"))
        right_summary = _text(right.get("summary"))
        if left_summary != right_summary:
            mismatches.append("entry[%s].summary" % index)
        if len(mismatches) >= MAX_DIAGNOSTIC_MISMATCHES:
            break
    return mismatches[:MAX_DIAGNOSTIC_MISMATCHES]


def _as_feedparser_dict(value):
    if isinstance(value, dict):
        return feedparser.FeedParserDict({k: _as_feedparser_dict(v) for k, v in value.items()})
    if isinstance(value, list):
        return [_as_feedparser_dict(item) for item in value]
    return value


def _canary_result(rust_payload):
    feed = _as_feedparser_dict((rust_payload or {}).get("feed") or {})
    result = feedparser.FeedParserDict()
    result["bozo"] = False
    result["bozo_exception"] = None
    result["version"] = str(feed.get("version") or "")
    result["encoding"] = "utf-8"
    result["feed"] = feed
    result["entries"] = _as_feedparser_dict(feed.get("entries") or [])
    return result


def parse_xml(raw_bytes, response_headers=None, feed_id=None):
    """Parse XML bytes through the selected parser mode.

    ``response_headers`` is passed to feedparser exactly as before.  Rust always
    receives the same bytes Python parsed, so shadow comparisons are meaningful.
    """

    if isinstance(raw_bytes, str):
        raw_bytes = raw_bytes.encode("utf-8", "replace")
    else:
        raw_bytes = bytes(raw_bytes or b"")

    python_result = feedparser.parse(raw_bytes, response_headers=response_headers)
    mode = parser_mode()
    allowlisted = feed_id is not None and int(feed_id) in parser_allowlist()
    diagnostic = {
        "mode": mode,
        "effective_mode": MODE_PYTHON,
        "feed_id": int(feed_id) if feed_id is not None else None,
        "used": MODE_PYTHON,
        "rust_attempted": False,
        "rust_ok": False,
        "fallback": False,
        "error": None,
        "mismatches": [],
        "entries": len(_python_entries(python_result)),
        "checked_at": _now(),
    }

    if mode == MODE_PYTHON or not allowlisted:
        if mode != MODE_PYTHON and feed_id is not None:
            diagnostic["error"] = "not_allowlisted"
        _record(feed_id, diagnostic)
        return python_result

    diagnostic["rust_attempted"] = True
    rust_payload, error = _run_rust(raw_bytes)
    if error:
        diagnostic["error"] = error
        diagnostic["fallback"] = True
        _record(feed_id, diagnostic)
        return python_result

    mismatches = _compat_mismatches(python_result, rust_payload)
    diagnostic["rust_ok"] = True
    diagnostic["mismatches"] = mismatches
    diagnostic["effective_mode"] = mode

    if mode == MODE_SHADOW:
        diagnostic["used"] = MODE_PYTHON
        _record(feed_id, diagnostic)
        return python_result

    if mismatches:
        diagnostic["error"] = "compatibility_mismatch"
        diagnostic["fallback"] = True
        _record(feed_id, diagnostic)
        return python_result

    diagnostic["used"] = MODE_CANARY
    _record(feed_id, diagnostic)
    return _canary_result(rust_payload)
