"""Python-side adapter for the bounded Rust feed parser.

The Rust binary is a pure parser: it receives already-fetched bytes on stdin and
returns typed JSON on stdout. Python remains the single writer and the owner of
the normal feedparser result unless an explicitly allowlisted feed is running in
``rust_canary`` mode and the two parsers agree on the complete consumer-facing
contract.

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

import calendar
import contextlib
import fcntl
import hashlib
import html
import json
import logging
import os
import re
import resource
import selectors
import signal
import subprocess
import threading
import time
import uuid
from html.parser import HTMLParser
from pathlib import Path

import feedparser
from feedparser.sanitizer import _sanitize_html as _feedparser_sanitize_html
from feedparser.urls import resolve_relative_uris as _feedparser_resolve_uris

logger = logging.getLogger(__name__)

MODE_PYTHON = "python"
MODE_SHADOW = "shadow"
MODE_CANARY = "rust_canary"
VALID_MODES = {MODE_PYTHON, MODE_SHADOW, MODE_CANARY}
SCHEMA = "newsblur.feed_core.v2"
PROTOCOL_VERSION = 2
MAX_ALLOWLIST = 5
MAX_DIAGNOSTIC_MISMATCHES = 8
DEFAULT_TIMEOUT_MS = 2000
DEFAULT_MAX_INPUT_BYTES = 8 * 1024 * 1024
DEFAULT_MAX_OUTPUT_BYTES = 8 * 1024 * 1024
DEFAULT_MAX_ENTRIES = 500
DEFAULT_MAX_DEPTH = 64
MAX_JSON_DEPTH = 64
MAX_FIELD_CHARS = 8 * 1024 * 1024
MAX_STDERR_BYTES = 64 * 1024
MAX_CONCURRENT_RUST = 2
RUST_AS_LIMIT = 512 * 1024 * 1024
RUST_CPU_LIMIT = 3
RUST_FAILURE_COOLDOWN_SECONDS = 30
RUST_FAILURE_THRESHOLD = 3

_REPO_ROOT = Path(__file__).resolve().parent.parent
_TRUSTED_BINARIES = {
    Path("/usr/local/bin/feed_core").resolve(),
    (_REPO_ROOT / "rust" / "target" / "release" / "feed_core").resolve(),
    (_REPO_ROOT / "rust" / "target" / "debug" / "feed_core").resolve(),
}
_STATE_LOCK = threading.Lock()
_RUST_SEMAPHORE = threading.BoundedSemaphore(MAX_CONCURRENT_RUST)
_RUST_STATE = {"consecutive_failures": 0, "cooldown_until": 0.0}
_RUST_SLOTS_DEFAULT = "/tmp/newsblur-feed-core-slots"
_BINARY_HASH_CACHE = {}
_IDENTITY_LOCK = threading.Lock()

_FEED_KEYS = {
    "version",
    "title",
    "title_detail",
    "link",
    "links",
    "description",
    "subtitle_detail",
    "language",
    "ttl",
    "updated",
    "updated_parsed",
    "published",
    "published_parsed",
    "author",
    "author_detail",
    "authors",
    "tags",
    "icon",
    "logo",
    "entries",
}
_ENTRY_KEYS = {
    "id",
    "guid",
    "link",
    "links",
    "title",
    "title_detail",
    "summary",
    "summary_detail",
    "content",
    "published",
    "published_parsed",
    "updated",
    "updated_parsed",
    "author",
    "author_detail",
    "authors",
    "credit",
    "contributors",
    "tags",
    "enclosures",
    "media_content",
    "language",
    "base",
    "source",
    "rights",
}
_TEXT_KEYS = {"type", "value", "language", "base"}
_LINK_KEYS = {"rel", "type", "href", "title", "length", "href_lang"}
_PERSON_KEYS = {"name", "email", "uri"}
_CATEGORY_KEYS = {"term", "scheme", "label"}
_MEDIA_KEYS = {"url", "type", "medium", "size", "width", "height"}
_ENCLOSURE_KEYS = {"href", "type", "length"}
_STATS_KEYS = {
    "input_bytes",
    "decompressed_bytes",
    "output_bytes",
    "entries",
    "entries_truncated",
    "max_depth",
}
_TOP_KEYS = {"schema", "protocol_version", "ok", "feed_type", "feed", "stats"}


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


def _test_binary_allowed():
    return os.environ.get("RSSNEWS_FEED_PARSER_TEST_BINARY") == "1"


def _binary_candidates():
    env = os.environ.get("RSSNEWS_FEED_PARSER_BINARY")
    if env:
        candidate = Path(env)
        try:
            resolved = candidate.resolve()
        except OSError:
            resolved = candidate
        if _test_binary_allowed() or resolved in _TRUSTED_BINARIES:
            yield candidate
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


def _binary_sha256(binary):
    if not binary:
        return None
    try:
        path = str(Path(binary).resolve())
        stat = os.stat(path)
        key = (path, stat.st_mtime_ns, stat.st_size)
        with _IDENTITY_LOCK:
            cached = _BINARY_HASH_CACHE.get(key)
        if cached:
            return cached
        digest = hashlib.sha256()
        with open(path, "rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        value = digest.hexdigest()
        with _IDENTITY_LOCK:
            _BINARY_HASH_CACHE[key] = value
        return value
    except Exception:
        return None


def _runtime_identity():
    return {
        "runtime_commit": str(os.environ.get("RUNTIME_COMMIT") or "unknown")[:40],
        "app_version": str(os.environ.get("APP_VERSION") or "unknown")[:20],
    }


def _slot_dir():
    return Path(os.environ.get("RSSNEWS_FEED_PARSER_SLOT_DIR") or _RUST_SLOTS_DEFAULT)


def _clear_shared_state():
    try:
        base = _slot_dir()
        for name in ("state.json", "state.lock"):
            path = base / name
            if path.exists():
                path.unlink()
    except OSError:
        pass


@contextlib.contextmanager
def _shared_rust_slot():
    """A host/container-wide bounded slot via non-blocking flock files.

    Threads are bounded by ``_RUST_SEMAPHORE`` in this process; independent
    Gunicorn/Celery prefork workers share these files, so the aggregate number
    of concurrent Rust parses is also at most ``MAX_CONCURRENT_RUST``.
    """
    fd = None
    path = None
    try:
        base = _slot_dir()
        base.mkdir(mode=0o700, parents=True, exist_ok=True)
        for index in range(MAX_CONCURRENT_RUST):
            candidate = base / ("slot-%s.lock" % index)
            handle = os.open(candidate, os.O_CREAT | os.O_RDWR, 0o600)
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                os.close(handle)
                continue
            fd, path = handle, candidate
            break
    except OSError:
        fd = None
    try:
        yield fd is not None
    finally:
        if fd is not None:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            except OSError:
                pass
            try:
                os.close(fd)
            except OSError:
                pass


def _shared_state_remaining():
    try:
        import json as _json
        path = _slot_dir() / "state.json"
        if not path.exists():
            return 0.0
        data = _json.loads(path.read_text(encoding="utf-8"))
        return max(0.0, float(data.get("cooldown_until") or 0.0) - time.time())
    except (OSError, ValueError, TypeError):
        return 0.0


def _note_shared_failure():
    try:
        import json as _json
        base = _slot_dir()
        base.mkdir(mode=0o700, parents=True, exist_ok=True)
        lock_path = base / "state.lock"
        with open(lock_path, "a+", encoding="utf-8") as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            path = base / "state.json"
            try:
                data = _json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError, TypeError):
                data = {}
            data["failures"] = int(data.get("failures") or 0) + 1
            if data["failures"] >= RUST_FAILURE_THRESHOLD:
                data["cooldown_until"] = time.time() + RUST_FAILURE_COOLDOWN_SECONDS
            path.write_text(_json.dumps(data), encoding="utf-8")
            fcntl.flock(lock.fileno(), fcntl.LOCK_UN)
    except OSError:
        pass


def _note_shared_success():
    try:
        path = _slot_dir() / "state.json"
        if path.exists():
            path.unlink()
    except OSError:
        pass


def reset_runtime_state():
    """Test hook; production code never needs to reset this state."""
    with _STATE_LOCK:
        _RUST_STATE["consecutive_failures"] = 0
        _RUST_STATE["cooldown_until"] = 0.0
    _clear_shared_state()


def _cooldown_remaining():
    with _STATE_LOCK:
        local = max(0.0, _RUST_STATE["cooldown_until"] - time.monotonic())
    return max(local, _shared_state_remaining())


def _note_failure(error):
    with _STATE_LOCK:
        _RUST_STATE["consecutive_failures"] += 1
        if _RUST_STATE["consecutive_failures"] >= RUST_FAILURE_THRESHOLD:
            _RUST_STATE["cooldown_until"] = time.monotonic() + RUST_FAILURE_COOLDOWN_SECONDS
    _note_shared_failure()


def _note_success():
    with _STATE_LOCK:
        _RUST_STATE["consecutive_failures"] = 0
        _RUST_STATE["cooldown_until"] = 0.0
    _note_shared_success()


def _is_int(value):
    return type(value) is int


def _is_bool(value):
    return type(value) is bool


def _is_str_or_none(value):
    return value is None or isinstance(value, str)


def _is_int_or_none(value):
    return value is None or _is_int(value)


def _check_str(value, where, required=False, max_chars=MAX_FIELD_CHARS):
    if value is None:
        if required:
            raise ValueError("%s_required" % where)
        return
    if not isinstance(value, str):
        raise ValueError("%s_type" % where)
    if len(value) > max_chars:
        raise ValueError("%s_too_large" % where)


def _check_list(value, where):
    if not isinstance(value, list):
        raise ValueError("%s_not_list" % where)
    return value


def _check_epoch(value, where):
    if value is None:
        return
    if not _is_int(value):
        raise ValueError("%s_type" % where)
    if value < -62135596800 or value > 253402300799:
        raise ValueError("%s_range" % where)


def _check_nonneg(value, where, maximum):
    if not _is_int(value) or value < 0 or value > maximum:
        raise ValueError("%s_range" % where)


def _strict_keys(obj, expected, where):
    if not isinstance(obj, dict):
        raise ValueError("%s_not_object" % where)
    keys = set(obj.keys())
    if keys != expected:
        missing = sorted(expected - keys)
        extra = sorted(keys - expected)
        raise ValueError("%s_keys_missing=%s extra=%s" % (where, missing[:4], extra[:4]))


def _strict_json_loads(text, max_depth=MAX_JSON_DEPTH):
    """Strict JSON: duplicate keys, NaN/Infinity and excessive nesting are rejected."""
    depth = 0
    in_string = False
    escaped = False
    for char in text:
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char in "[{":
            depth += 1
            if depth > max_depth:
                raise ValueError("json_depth_exceeded")
        elif char in "]}":
            depth -= 1
            if depth < 0:
                raise ValueError("json_unbalanced")

    def reject_duplicates(pairs):
        out = {}
        for key, value in pairs:
            if key in out:
                raise ValueError("duplicate_json_key")
            out[key] = value
        return out

    def reject_constant(value):
        raise ValueError("invalid_json_constant")

    return json.loads(
        text,
        object_pairs_hook=reject_duplicates,
        parse_constant=reject_constant,
    )


def _validate_text(obj, where, allow_none=True):
    if obj is None and allow_none:
        return
    _strict_keys(obj, _TEXT_KEYS, where)
    _check_str(obj.get("type"), where + ".type", required=True, max_chars=256)
    _check_str(obj.get("value"), where + ".value", required=True)
    _check_str(obj.get("language"), where + ".language", max_chars=256)
    _check_str(obj.get("base"), where + ".base", max_chars=4096)


def _validate_link(obj, where):
    _strict_keys(obj, _LINK_KEYS, where)
    _check_str(obj.get("href"), where + ".href", required=True)
    _check_str(obj.get("rel"), where + ".rel", max_chars=256)
    _check_str(obj.get("type"), where + ".type", max_chars=256)
    _check_str(obj.get("title"), where + ".title")
    _check_str(obj.get("length"), where + ".length", max_chars=256)
    _check_str(obj.get("href_lang"), where + ".href_lang", max_chars=256)


def _validate_person(obj, where, allow_none=True):
    if obj is None and allow_none:
        return
    _strict_keys(obj, _PERSON_KEYS, where)
    for key in _PERSON_KEYS:
        _check_str(obj.get(key), where + "." + key, max_chars=4096)


def _validate_category(obj, where):
    _strict_keys(obj, _CATEGORY_KEYS, where)
    _check_str(obj.get("term"), where + ".term", required=True, max_chars=4096)
    _check_str(obj.get("scheme"), where + ".scheme", max_chars=4096)
    _check_str(obj.get("label"), where + ".label", max_chars=4096)


def _validate_media(obj, where):
    _strict_keys(obj, _MEDIA_KEYS, where)
    _check_str(obj.get("url"), where + ".url", required=True)
    _check_str(obj.get("type"), where + ".type", max_chars=256)
    _check_str(obj.get("medium"), where + ".medium", max_chars=256)
    for key in ("size", "width", "height"):
        value = obj.get(key)
        if value is not None:
            _check_nonneg(value, where + "." + key, 10**15)


def _validate_enclosure(obj, where):
    _strict_keys(obj, _ENCLOSURE_KEYS, where)
    _check_str(obj.get("href"), where + ".href", required=True)
    _check_str(obj.get("type"), where + ".type", max_chars=256)
    _check_str(obj.get("length"), where + ".length", max_chars=256)


def _validate_payload(payload, raw_len, stdout_len):
    if not isinstance(payload, dict):
        raise ValueError("payload_not_object")
    _strict_keys(payload, _TOP_KEYS, "top")
    if payload.get("schema") != SCHEMA:
        raise ValueError("schema_mismatch")
    if not _is_int(payload.get("protocol_version")) or payload.get("protocol_version") != PROTOCOL_VERSION:
        raise ValueError("protocol_version_mismatch")
    if payload.get("ok") is not True:
        raise ValueError("ok_not_true")
    if not isinstance(payload.get("feed_type"), str) or payload.get("feed_type") not in {"rss1", "rss2", "atom"}:
        raise ValueError("feed_type_unsupported")
    _strict_keys(payload.get("feed"), _FEED_KEYS, "feed")
    _strict_keys(payload.get("stats"), _STATS_KEYS, "stats")
    stats = payload["stats"]
    _check_nonneg(stats.get("input_bytes"), "stats.input_bytes", DEFAULT_MAX_INPUT_BYTES)
    _check_nonneg(stats.get("decompressed_bytes"), "stats.decompressed_bytes", DEFAULT_MAX_INPUT_BYTES)
    _check_nonneg(stats.get("output_bytes"), "stats.output_bytes", DEFAULT_MAX_OUTPUT_BYTES)
    _check_nonneg(stats.get("entries"), "stats.entries", DEFAULT_MAX_ENTRIES)
    _check_nonneg(stats.get("max_depth"), "stats.max_depth", DEFAULT_MAX_DEPTH)
    if stats.get("entries_truncated") is not False:
        raise ValueError("entries_truncated")
    if stats["input_bytes"] != raw_len:
        raise ValueError("stats_input_bytes")
    if stats["output_bytes"] != stdout_len:
        raise ValueError("stats_output_bytes")
    feed = payload["feed"]
    _check_str(feed.get("version"), "feed.version", required=True, max_chars=32)
    for key in ("title", "link", "description", "language", "ttl", "updated", "published", "author", "icon", "logo"):
        _check_str(feed.get(key), "feed." + key)
    for key in ("updated_parsed", "published_parsed"):
        _check_epoch(feed.get(key), "feed." + key)
    _validate_text(feed.get("title_detail"), "feed.title_detail")
    _validate_text(feed.get("subtitle_detail"), "feed.subtitle_detail")
    _validate_person(feed.get("author_detail"), "feed.author_detail")
    links = _check_list(feed.get("links"), "feed.links")
    authors = _check_list(feed.get("authors"), "feed.authors")
    tags = _check_list(feed.get("tags"), "feed.tags")
    for index, item in enumerate(links):
        _validate_link(item, "feed.links[%s]" % index)
    for index, item in enumerate(authors):
        _validate_person(item, "feed.authors[%s]" % index, allow_none=False)
    for index, item in enumerate(tags):
        _validate_category(item, "feed.tags[%s]" % index)
    entries = feed.get("entries")
    if not isinstance(entries, list) or stats["entries"] != len(entries):
        raise ValueError("entries_count")
    if len(entries) > DEFAULT_MAX_ENTRIES:
        raise ValueError("entries_limit")
    for index, entry in enumerate(entries):
        where = "entries[%s]" % index
        _strict_keys(entry, _ENTRY_KEYS, where)
        for key in ("id", "guid", "title"):
            _check_str(entry.get(key), where + "." + key, required=True)
        for key in ("link", "summary", "published", "updated", "author", "credit", "language", "base", "source", "rights"):
            _check_str(entry.get(key), where + "." + key)
        for key in ("published_parsed", "updated_parsed"):
            _check_epoch(entry.get(key), where + "." + key)
        _validate_text(entry.get("title_detail"), where + ".title_detail")
        _validate_text(entry.get("summary_detail"), where + ".summary_detail")
        content = _check_list(entry.get("content"), where + ".content")
        for content_index, item in enumerate(content):
            _validate_text(item, "%s.content[%s]" % (where, content_index), allow_none=False)
        _validate_person(entry.get("author_detail"), where + ".author_detail")
        for key in ("authors", "contributors", "links", "tags", "enclosures", "media_content"):
            _check_list(entry.get(key), where + "." + key)
        for person_index, item in enumerate(entry["authors"]):
            _validate_person(item, "%s.authors[%s]" % (where, person_index), allow_none=False)
        for person_index, item in enumerate(entry["contributors"]):
            _validate_person(item, "%s.contributors[%s]" % (where, person_index), allow_none=False)
        for link_index, item in enumerate(entry["links"]):
            _validate_link(item, "%s.links[%s]" % (where, link_index))
        for tag_index, item in enumerate(entry["tags"]):
            _validate_category(item, "%s.tags[%s]" % (where, tag_index))
        for enclosure_index, item in enumerate(entry["enclosures"]):
            _validate_enclosure(item, "%s.enclosures[%s]" % (where, enclosure_index))
        for media_index, item in enumerate(entry["media_content"]):
            _validate_media(item, "%s.media_content[%s]" % (where, media_index))


_ERROR_CODES = {
    "empty_input", "input_too_large", "decompressed_too_large", "unsupported_json",
    "unsupported_encoding", "unsupported_doctype", "unsupported_entity", "too_many_entries",
    "depth_exceeded", "gzip_error", "xml_error", "parse_error", "timeout", "serialize_error",
    "output_too_large", "stdin_error", "resource_limit_error",
}


def _error_code_from_payload(payload):
    if not isinstance(payload, dict):
        return "invalid_error_payload"
    if set(payload.keys()) != {"schema", "protocol_version", "ok", "error"}:
        return "invalid_error_payload"
    if payload.get("schema") != SCHEMA:
        return "invalid_error_payload"
    if not _is_int(payload.get("protocol_version")) or payload.get("protocol_version") != PROTOCOL_VERSION:
        return "invalid_error_payload"
    if payload.get("ok") is not False:
        return "invalid_error_payload"
    error = payload.get("error")
    if not isinstance(error, dict) or set(error.keys()) != {"code", "message"}:
        return "invalid_error_payload"
    code = error.get("code")
    message = error.get("message")
    if not isinstance(code, str) or not isinstance(message, str) or len(message) > 4096:
        return "invalid_error_payload"
    if code not in _ERROR_CODES:
        return "unrecognized_error_code"
    return code


def _write_stdin(stream, raw):
    try:
        stream.write(raw)
        stream.flush()
    except (BrokenPipeError, OSError, ValueError):
        pass
    finally:
        try:
            stream.close()
        except (OSError, ValueError):
            pass


def _kill_process_group(proc):
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError):
        try:
            proc.kill()
        except OSError:
            pass
    try:
        proc.wait(timeout=1)
    except Exception:
        pass


def _close_proc_pipes(proc):
    for stream in (proc.stdin, proc.stdout, proc.stderr):
        try:
            if stream is not None:
                stream.close()
        except (OSError, ValueError):
            pass


def _execute_rust(binary, raw_bytes, base_url=None):
    args = [
        str(binary),
        "--max-input-bytes",
        str(DEFAULT_MAX_INPUT_BYTES),
        "--max-output-bytes",
        str(DEFAULT_MAX_OUTPUT_BYTES),
        "--max-entries",
        str(DEFAULT_MAX_ENTRIES),
        "--max-depth",
        str(DEFAULT_MAX_DEPTH),
        "--timeout-ms",
        str(DEFAULT_TIMEOUT_MS),
        "--as-limit-bytes",
        str(RUST_AS_LIMIT),
        "--cpu-limit-seconds",
        str(RUST_CPU_LIMIT),
    ]
    if base_url:
        args.extend(["--base-url", base_url])
    env = {
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "LANG": "C",
        "LC_ALL": "C",
        "RUST_BACKTRACE": "0",
    }
    proc = None
    writer = None
    selector = None
    out = bytearray()
    err = bytearray()
    error = None
    try:
        try:
            proc = subprocess.Popen(
                args,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd="/",
                env=env,
                close_fds=True,
                start_new_session=True,
            )
        except FileNotFoundError:
            return None, "binary_not_found"
        except OSError:
            return None, "exec_error"
        try:
            writer = threading.Thread(target=_write_stdin, args=(proc.stdin, raw_bytes), daemon=True)
            writer.start()
            selector = selectors.DefaultSelector()
            stdout_fd = proc.stdout.fileno()
            stderr_fd = proc.stderr.fileno()
            os.set_blocking(stdout_fd, False)
            os.set_blocking(stderr_fd, False)
            selector.register(stdout_fd, selectors.EVENT_READ, "stdout")
            selector.register(stderr_fd, selectors.EVENT_READ, "stderr")
            deadline = time.monotonic() + (DEFAULT_TIMEOUT_MS / 1000.0) + 0.75
            while selector.get_map():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    error = "timeout"
                    break
                events = selector.select(timeout=min(0.1, remaining))
                if not events:
                    if proc.poll() is not None and writer is not None and not writer.is_alive():
                        break
                    continue
                for key, _ in events:
                    try:
                        chunk = os.read(key.fd, 65536)
                    except BlockingIOError:
                        continue
                    except OSError:
                        chunk = b""
                    if not chunk:
                        try:
                            selector.unregister(key.fd)
                        except Exception:
                            pass
                        continue
                    if key.data == "stdout":
                        out.extend(chunk)
                        if len(out) > DEFAULT_MAX_OUTPUT_BYTES:
                            error = "output_too_large"
                            break
                    else:
                        err.extend(chunk)
                        if len(err) > MAX_STDERR_BYTES:
                            error = "stderr_too_large"
                            break
                if error:
                    break
            if error is None:
                try:
                    proc.wait(timeout=0.5)
                except subprocess.TimeoutExpired:
                    error = "timeout"
        except Exception:
            error = "runtime_error"
            raise
        finally:
            try:
                if selector is not None:
                    selector.close()
            except Exception:
                pass
            if error:
                _kill_process_group(proc)
            else:
                try:
                    proc.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    _kill_process_group(proc)
                    error = "timeout"
            if writer is not None and writer.is_alive():
                try:
                    if proc.stdin is not None:
                        proc.stdin.close()
                except (OSError, ValueError):
                    pass
                writer.join(timeout=0.2)
            _close_proc_pipes(proc)
    except Exception:
        if proc is not None and proc.poll() is None:
            _kill_process_group(proc)
        if proc is not None:
            _close_proc_pipes(proc)
        return None, "runtime_error"
    if error:
        return None, error
    stdout_bytes = bytes(out).rstrip(b"\r\n")
    try:
        text = stdout_bytes.decode("utf-8")
    except UnicodeDecodeError:
        return None, "invalid_utf8"
    if not text:
        return None, "empty_output"
    try:
        payload = _strict_json_loads(text)
    except (ValueError, TypeError, RecursionError, OverflowError, MemoryError):
        return None, "invalid_json"
    if proc.returncode != 0:
        if isinstance(payload, dict) and payload.get("ok") is False:
            return None, _error_code_from_payload(payload)
        return None, "unexpected_exit"
    if not isinstance(payload, dict) or payload.get("ok") is not True:
        if isinstance(payload, dict) and payload.get("ok") is False:
            return None, _error_code_from_payload(payload)
        return None, "invalid_payload:ok_not_true"
    try:
        _validate_payload(payload, len(raw_bytes), len(stdout_bytes))
    except (ValueError, TypeError) as exc:
        return None, "invalid_payload:%s" % str(exc)[:60]
    return payload, None


def _run_rust(raw_bytes, base_url=None):
    binary = parser_binary()
    if binary is None:
        return None, "binary_not_found"
    if len(raw_bytes) > DEFAULT_MAX_INPUT_BYTES:
        return None, "input_too_large"
    if _cooldown_remaining() > 0:
        return None, "cooldown"
    if not _RUST_SEMAPHORE.acquire(blocking=False):
        return None, "busy"
    try:
        with _shared_rust_slot() as acquired:
            if not acquired:
                return None, "busy"
            payload, error = _execute_rust(binary, raw_bytes, base_url=base_url)
        if error:
            _note_failure(error)
            return None, error
        _note_success()
        return payload, None
    except Exception:
        _note_failure("adapter_error")
        return None, "adapter_error"
    finally:
        _RUST_SEMAPHORE.release()


def _text(value):
    if value is None:
        return ""
    text = html.unescape(str(value))
    text = re.sub(r"<[^>]*>", " ", text)
    return re.sub(r"\s+", " ", text).strip()


HTML_VOID_ELEMENTS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input", "link",
    "meta", "param", "source", "track", "wbr",
}


class _HTMLTokens(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tokens = []
        self.pre_depth = 0

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        self.tokens.append(("start", tag, tuple(sorted((k.lower(), _attr_value(k, v)) for k, v in attrs))))
        if tag == "pre":
            self.pre_depth += 1

    def handle_startendtag(self, tag, attrs):
        tag = tag.lower()
        attrs = tuple(sorted((k.lower(), _attr_value(k, v)) for k, v in attrs))
        self.tokens.append(("start", tag, attrs))
        if tag not in HTML_VOID_ELEMENTS:
            self.tokens.append(("end", tag, ()))

    def handle_endtag(self, tag):
        tag = tag.lower()
        self.tokens.append(("end", tag, ()))
        if tag == "pre" and self.pre_depth:
            self.pre_depth -= 1

    def handle_data(self, data):
        if self.pre_depth:
            value = data.replace("\r\n", "\n").replace("\r", "\n")
            if value:
                self.tokens.append(("pre", value, ()))
            return
        value = re.sub(r"\s+", " ", data).strip()
        if value:
            self.tokens.append(("text", value, ()))

    def handle_comment(self, data):
        return


def _attr_value(key, value):
    if value is None:
        return ""
    value = html.unescape(str(value))
    if key in {"href", "src", "action", "poster", "srcset", "xlink:href"}:
        return value.strip()
    return re.sub(r"\s+", " ", value).strip()


def _canon_html(value):
    if value is None:
        return None
    text = str(value)
    if "<" not in text:
        return [("text", _text(text), ())]
    parser = _HTMLTokens()
    try:
        parser.feed(text)
        parser.close()
    except Exception as exc:
        raise ValueError("html_parse_error") from exc
    return parser.tokens


def _norm_type(value):
    value = (value or "").split(";", 1)[0].strip().lower()
    if value in {"text/html", "application/xhtml+xml", "application/xml", "text/xml"}:
        return "html"
    if value in {"text/plain", ""}:
        return "text"
    return value


def _canon_value(value, media_type=None):
    if value is None:
        return None
    if _norm_type(media_type) == "html":
        return _canon_html(value)
    return _text(value)


def _sanitize_candidate_html(value, detail, encoding):
    if value is None:
        return None
    media_type = (detail or {}).get("type") or "text/html"
    if _norm_type(media_type) != "html":
        return value
    text = str(value)
    base = (detail or {}).get("base") or None
    try:
        if base:
            text = _feedparser_resolve_uris(text, base, encoding, media_type)
        return _feedparser_sanitize_html(text, encoding, media_type)
    except Exception as exc:
        raise ValueError("html_sanitize_error") from exc


def _canon_text_detail(detail, value, encoding=None):
    if value is None and detail is None:
        return None
    if detail is None:
        detail = {}
    media_type = detail.get("type")
    language = detail.get("language") or None
    base = detail.get("base") or None
    raw_value = value if value is not None else detail.get("value")
    if encoding is not None:
        raw_value = _sanitize_candidate_html(raw_value, detail, encoding)
    return {
        "type": _norm_type(media_type),
        "value": _canon_value(raw_value, media_type),
        "language": language,
        "base": base,
    }


def _canon_title_detail(detail, value):
    # feedparser reports CDATA titles as text/html while Rust reports the same
    # title as text/plain. Titles are consumed as their literal string; compare
    # that string, not the incidental MIME label or parsed HTML tokens.
    if value is None and detail is None:
        return None
    if detail is None:
        detail = {}
    raw_value = value if value is not None else detail.get("value")
    if raw_value is not None:
        raw_value = str(raw_value).strip()
    return {
        "type": "text",
        "value": raw_value,
        "language": detail.get("language") or None,
        "base": detail.get("base") or None,
    }


def _canon_person(person):
    if person is None:
        return None
    return {
        "name": person.get("name"),
        "email": person.get("email"),
        "uri": person.get("uri"),
    }


def _canon_people(people):
    return [_canon_person(person) for person in (people or [])]


def _canon_category(category):
    return {
        "term": category.get("term") or "",
        "scheme": category.get("scheme"),
        "label": category.get("label"),
    }


def _canon_categories(categories):
    return [_canon_category(category) for category in (categories or [])]


def _canon_link(link):
    rel = link.get("rel")
    rel = rel.lower() if isinstance(rel, str) else None
    return {
        "rel": rel,
        "type": _norm_type(link.get("type")),
        "href": link.get("href") or "",
        "title": link.get("title"),
        "length": str(link.get("length")) if link.get("length") is not None else None,
        "href_lang": link.get("href_lang"),
    }


def _canon_links(links):
    out = []
    for link in links or []:
        rel = (link.get("rel") or "").lower()
        if rel == "enclosure":
            continue
        out.append(_canon_link(link))
    return out


def _int_or_none(value):
    if value is None or value == "":
        return None
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return str(value)


def _canon_media_item(item, is_enclosure=False):
    url = item.get("url") or item.get("href") or ""
    media_type = item.get("type") or item.get("medium") or ""
    medium = item.get("medium")
    size = _int_or_none(item.get("size"))
    if is_enclosure and size is None:
        size = _int_or_none(item.get("length"))
    return {
        "url": url,
        "type": _norm_type(media_type),
        "medium": medium.lower() if isinstance(medium, str) else None,
        "size": size,
        "width": _int_or_none(item.get("width")),
        "height": _int_or_none(item.get("height")),
    }


def _canon_media(media_content, enclosures):
    out = [_canon_media_item(item) for item in (media_content or [])]
    out.extend(_canon_media_item(item, True) for item in (enclosures or []))
    return out


def _canon_enclosure(item):
    return {
        "href": item.get("href") or "",
        "type": _norm_type(item.get("type")),
        "length": str(item.get("length")) if item.get("length") is not None else None,
    }


def _canon_enclosures(enclosures):
    return [_canon_enclosure(item) for item in (enclosures or [])]


def _epoch_from_struct(value):
    if value is None:
        return None
    try:
        return calendar.timegm(tuple(value[:6]))
    except (TypeError, ValueError, OverflowError):
        return None


def _python_feed_logo(feed):
    logo = feed.get("logo")
    if logo:
        return logo
    image = feed.get("image") or {}
    if isinstance(image, dict):
        return image.get("href")
    return None


def _feed_family(value):
    value = str(value or "").strip().lower()
    if value.startswith("atom"):
        return "atom"
    if value.startswith(("rss", "rdf")):
        return "rss"
    return value


def _feed_encoding(value):
    value = str(value or "").strip().lower().replace("_", "-")
    if value in {"utf8", "utf-8", "ascii", "us-ascii", "utf-8-invalid-python-3"}:
        return "utf-8"
    return value


def _canonical_python(python_result):
    feed = getattr(python_result, "feed", None) or {}
    entries = list(getattr(python_result, "entries", None) or [])
    feed_data = {
        "family": _feed_family(getattr(python_result, "version", None)),
        "encoding": _feed_encoding(getattr(python_result, "encoding", None)),
        "title": _canon_title_detail(feed.get("title_detail"), feed.get("title")),
        "title_text": _text(feed.get("title")) if feed.get("title") is not None else None,
        "link": feed.get("link"),
        "links": _canon_links(feed.get("links")),
        "description": _canon_text_detail(feed.get("subtitle_detail"), feed.get("subtitle")),
        "description_text": _text(feed.get("subtitle")) if feed.get("subtitle") is not None else None,
        "language": feed.get("language"),
        "ttl": str(feed.get("ttl")) if feed.get("ttl") is not None else None,
        "updated_parsed": _epoch_from_struct(feed.get("updated_parsed")),
        "published_parsed": _epoch_from_struct(feed.get("published_parsed")),
        "author": _text(feed.get("author")) if feed.get("author") is not None else None,
        "author_detail": _canon_person(feed.get("author_detail")),
        "authors": _canon_people(feed.get("authors")),
        "tags": _canon_categories(feed.get("tags")),
        "icon": feed.get("icon"),
        "logo": _python_feed_logo(feed),
    }
    entry_data = []
    for entry in entries:
        content = [
            _canon_text_detail(item, item.get("value"))
            for item in (entry.get("content") or [])
        ]
        entry_data.append(
            {
                "id": entry.get("id") or "",
                "guid": entry.get("guid") or "",
                "link": entry.get("link"),
                "links": _canon_links(entry.get("links")),
                "title": _canon_title_detail(entry.get("title_detail"), entry.get("title")),
                "title_text": _text(entry.get("title")) if entry.get("title") is not None else None,
                "summary": _canon_text_detail(entry.get("summary_detail"), entry.get("summary")),
                "summary_text": _text(entry.get("summary")) if entry.get("summary") is not None else None,
                "content": content,
                "published_parsed": _epoch_from_struct(entry.get("published_parsed")),
                "updated_parsed": _epoch_from_struct(entry.get("updated_parsed")),
                "author": _text(entry.get("author")) if entry.get("author") is not None else None,
                "author_detail": _canon_person(entry.get("author_detail")),
                "authors": _canon_people(entry.get("authors")),
                "credit": _text(entry.get("credit")) if entry.get("credit") is not None else None,
                "contributors": _canon_people(entry.get("contributors")),
                "tags": _canon_categories(entry.get("tags")),
                "enclosures": _canon_enclosures(entry.get("enclosures")),
                "media_content": _canon_media(entry.get("media_content"), entry.get("enclosures")),
                "language": entry.get("language"),
                "base": entry.get("base"),
                "source": entry.get("source"),
                "rights": entry.get("rights"),
            }
        )
    return {"feed": feed_data, "entries": entry_data}


def _canonical_rust(payload, encoding="utf-8"):
    feed = payload.get("feed") or {}
    feed_data = {
        "family": _feed_family(payload.get("feed_type") or feed.get("version")),
        "encoding": "utf-8",
        "title": _canon_title_detail(feed.get("title_detail"), feed.get("title")),
        "title_text": _text(feed.get("title")) if feed.get("title") is not None else None,
        "link": feed.get("link"),
        "links": _canon_links(feed.get("links")),
        "description": _canon_text_detail(feed.get("subtitle_detail"), feed.get("description"), encoding),
        "description_text": _text(feed.get("description")) if feed.get("description") is not None else None,
        "language": feed.get("language"),
        "ttl": feed.get("ttl"),
        "updated_parsed": feed.get("updated_parsed"),
        "published_parsed": feed.get("published_parsed"),
        "author": _text(feed.get("author")) if feed.get("author") is not None else None,
        "author_detail": _canon_person(feed.get("author_detail")),
        "authors": _canon_people(feed.get("authors")),
        "tags": _canon_categories(feed.get("tags")),
        "icon": feed.get("icon"),
        "logo": feed.get("logo"),
    }
    entry_data = []
    for entry in feed.get("entries") or []:
        content = [
            _canon_text_detail(item, item.get("value"))
            for item in (entry.get("content") or [])
        ]
        entry_data.append(
            {
                "id": entry.get("id") or "",
                "guid": entry.get("guid") or "",
                "link": entry.get("link"),
                "links": _canon_links(entry.get("links")),
                "title": _canon_title_detail(entry.get("title_detail"), entry.get("title")),
                "title_text": _text(entry.get("title")) if entry.get("title") is not None else None,
                "summary": _canon_text_detail(entry.get("summary_detail"), entry.get("summary"), encoding),
                "summary_text": _text(entry.get("summary")) if entry.get("summary") is not None else None,
                "content": content,
                "published_parsed": entry.get("published_parsed"),
                "updated_parsed": entry.get("updated_parsed"),
                "author": _text(entry.get("author")) if entry.get("author") is not None else None,
                "author_detail": _canon_person(entry.get("author_detail")),
                "authors": _canon_people(entry.get("authors")),
                "credit": _text(entry.get("credit")) if entry.get("credit") is not None else None,
                "contributors": _canon_people(entry.get("contributors")),
                "tags": _canon_categories(entry.get("tags")),
                "enclosures": _canon_enclosures(entry.get("enclosures")),
                "media_content": _canon_media(entry.get("media_content"), None),
                "language": entry.get("language"),
                "base": entry.get("base"),
                "source": entry.get("source"),
                "rights": entry.get("rights"),
            }
        )
    return {"feed": feed_data, "entries": entry_data}


def _diff(left, right, path, mismatches):
    if len(mismatches) >= MAX_DIAGNOSTIC_MISMATCHES:
        return
    if isinstance(left, dict) and isinstance(right, dict):
        for key in sorted(set(left) | set(right)):
            if key not in left or key not in right:
                mismatches.append("%s.%s" % (path, key))
            else:
                _diff(left[key], right[key], "%s.%s" % (path, key), mismatches)
        return
    if isinstance(left, list) and isinstance(right, list):
        if len(left) != len(right):
            mismatches.append("%s.len" % path)
            return
        for index, (a, b) in enumerate(zip(left, right)):
            _diff(a, b, "%s[%s]" % (path, index), mismatches)
        return
    if left != right:
        mismatches.append(path)


def _compat_mismatches(python_result, rust_payload):
    mismatches = []
    if getattr(python_result, "bozo", False):
        mismatches.append("python_bozo")
        return mismatches
    try:
        left = _canonical_python(python_result)
        right = _canonical_rust(rust_payload, getattr(python_result, "encoding", None) or "utf-8")
    except Exception:
        return ["canonicalization_error"]
    _diff(left, right, "feed", mismatches)
    return mismatches[:MAX_DIAGNOSTIC_MISMATCHES]


def _as_feedparser_dict(value):
    if isinstance(value, dict):
        return feedparser.FeedParserDict({k: _as_feedparser_dict(v) for k, v in value.items()})
    if isinstance(value, list):
        return [_as_feedparser_dict(item) for item in value]
    return value


def _canary_result(rust_payload, python_result=None):
    feed = dict((rust_payload or {}).get("feed") or {})
    entries = feed.pop("entries", []) or []
    # feedparser exposes RSS/Atom descriptions as ``subtitle`` (and
    # ``tagline``); the Rust DTO calls the same field ``description``.
    if "subtitle" not in feed and "description" in feed:
        feed["subtitle"] = feed.get("description")
    if "subtitle_detail" not in feed and "description_detail" in feed:
        feed["subtitle_detail"] = feed.get("description_detail")
    python_entries = list(getattr(python_result, "entries", None) or [])
    for index, entry in enumerate(entries):
        # Python's sanitizer/canonicalizer remains authoritative for content
        # and summary serialization.  Rust still supplies the parsed structure,
        # links, dates, authors, tags and media; this keeps downstream story
        # bytes identical to the Python path when strict parity passed.
        if index < len(python_entries):
            py_entry = python_entries[index]
            for key in ("content", "summary", "summary_detail"):
                if key in py_entry:
                    entry[key] = py_entry.get(key)
        for key in ("published_parsed", "updated_parsed"):
            if entry.get(key) is not None:
                entry[key] = time.gmtime(int(entry[key]))
    for key in ("published_parsed", "updated_parsed"):
        if feed.get(key) is not None:
            feed[key] = time.gmtime(int(feed[key]))
    result = feedparser.FeedParserDict()
    result["bozo"] = False
    result["bozo_exception"] = None
    result["version"] = str(feed.get("version") or "")
    result["encoding"] = "utf-8"
    result["feed"] = _as_feedparser_dict(feed)
    result["entries"] = _as_feedparser_dict(entries)
    return result


def _rust_first_candidate(rust_payload, encoding="utf-8"):
    """Offline Rust-first candidate: Rust parse plus Python's authoritative
    sanitizer/URI/date/ID adaptation, without running feedparser.parse().

    This is intentionally *not* a production mode.  The benchmark uses it to
    price the full downstream candidate path rather than the raw JSON kernel.
    """
    result = _canary_result(rust_payload)
    feed = result.get("feed") or {}
    detail = feed.get("subtitle_detail")
    if feed.get("subtitle") is not None:
        feed["subtitle"] = _sanitize_candidate_html(feed.get("subtitle"), detail, encoding)
    if feed.get("description") is not None:
        feed["description"] = _sanitize_candidate_html(feed.get("description"), detail, encoding)
    for entry in result.get("entries") or []:
        summary = entry.get("summary")
        if summary is not None:
            entry["summary"] = _sanitize_candidate_html(summary, entry.get("summary_detail"), encoding)
        for item in entry.get("content") or []:
            if item.get("value") is not None:
                item["value"] = _sanitize_candidate_html(item.get("value"), item, encoding)
    return result


def parse_xml(raw_bytes, response_headers=None, feed_id=None, source="unknown"):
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
    feed_id_int = None
    try:
        feed_id_int = int(feed_id) if feed_id is not None else None
    except (TypeError, ValueError):
        feed_id_int = None
    allowlisted = feed_id_int is not None and feed_id_int in parser_allowlist()
    diagnostic = {
        "schema": SCHEMA,
        "protocol_version": PROTOCOL_VERSION,
        "mode": mode,
        "effective_mode": MODE_PYTHON,
        "feed_id": feed_id_int,
        "used": MODE_PYTHON,
        "rust_attempted": False,
        "rust_ok": False,
        "fallback": False,
        "error": None,
        "mismatches": [],
        "entries": len(getattr(python_result, "entries", None) or []),
        "checked_at": _now(),
        "attempt_id": uuid.uuid4().hex[:24],
        "source": str(source or "unknown")[:20],
        "eligible": bool(allowlisted and mode != MODE_PYTHON),
        "binary_sha256": None,
        **_runtime_identity(),
    }

    try:
        python_result._parser_attempt_id = diagnostic["attempt_id"]
    except Exception:
        pass
    if mode == MODE_PYTHON or not allowlisted:
        if mode != MODE_PYTHON and feed_id is not None:
            diagnostic["error"] = "not_allowlisted"
        _record(feed_id, diagnostic)
        return python_result

    base_url = None
    if response_headers:
        lower_headers = {str(k).lower(): v for k, v in response_headers.items()}
        base_url = lower_headers.get("content-location")
    diagnostic["rust_attempted"] = True
    diagnostic["binary_sha256"] = _binary_sha256(parser_binary())
    rust_payload, error = _run_rust(raw_bytes, base_url=base_url)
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

    try:
        canary = _canary_result(rust_payload, python_result)
    except Exception:
        diagnostic["error"] = "canary_build_error"
        diagnostic["fallback"] = True
        _record(feed_id, diagnostic)
        return python_result
    try:
        canary._parser_attempt_id = diagnostic["attempt_id"]
    except Exception:
        pass
    diagnostic["used"] = MODE_CANARY
    _record(feed_id, diagnostic)
    return canary
