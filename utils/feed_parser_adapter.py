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
from html.parser import HTMLParser
from pathlib import Path

import feedparser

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


def reset_runtime_state():
    """Test hook; production code never needs to reset this state."""
    with _STATE_LOCK:
        _RUST_STATE["consecutive_failures"] = 0
        _RUST_STATE["cooldown_until"] = 0.0


def _cooldown_remaining():
    with _STATE_LOCK:
        return max(0.0, _RUST_STATE["cooldown_until"] - time.monotonic())


def _note_failure(error):
    with _STATE_LOCK:
        _RUST_STATE["consecutive_failures"] += 1
        if _RUST_STATE["consecutive_failures"] >= RUST_FAILURE_THRESHOLD:
            _RUST_STATE["cooldown_until"] = time.monotonic() + RUST_FAILURE_COOLDOWN_SECONDS


def _note_success():
    with _STATE_LOCK:
        _RUST_STATE["consecutive_failures"] = 0
        _RUST_STATE["cooldown_until"] = 0.0


def _is_int(value):
    return type(value) is int


def _is_str_or_none(value):
    return value is None or isinstance(value, str)


def _is_int_or_none(value):
    return value is None or _is_int(value)


def _strict_keys(obj, expected, where):
    if not isinstance(obj, dict):
        raise ValueError("%s_not_object" % where)
    keys = set(obj.keys())
    if keys != expected:
        missing = sorted(expected - keys)
        extra = sorted(keys - expected)
        raise ValueError("%s_keys_missing=%s extra=%s" % (where, missing, extra))


def _strict_json_loads(text):
    def reject_duplicates(pairs):
        out = {}
        for key, value in pairs:
            if key in out:
                raise ValueError("duplicate_json_key")
            out[key] = value
        return out

    def reject_constant(value):
        raise ValueError("invalid_json_constant:%s" % value)

    return json.loads(
        text,
        object_pairs_hook=reject_duplicates,
        parse_constant=reject_constant,
    )


def _validate_text(obj, where, allow_none=True):
    if obj is None and allow_none:
        return
    _strict_keys(obj, _TEXT_KEYS, where)
    if not isinstance(obj.get("type"), str) or not isinstance(obj.get("value"), str):
        raise ValueError("%s_type" % where)
    if not _is_str_or_none(obj.get("language")) or not _is_str_or_none(obj.get("base")):
        raise ValueError("%s_meta" % where)


def _validate_link(obj, where):
    _strict_keys(obj, _LINK_KEYS, where)
    if not isinstance(obj.get("href"), str):
        raise ValueError("%s_href" % where)
    for key in ("rel", "type", "title", "length", "href_lang"):
        if not _is_str_or_none(obj.get(key)):
            raise ValueError("%s_%s" % (where, key))


def _validate_person(obj, where, allow_none=True):
    if obj is None and allow_none:
        return
    _strict_keys(obj, _PERSON_KEYS, where)
    for key in _PERSON_KEYS:
        if not _is_str_or_none(obj.get(key)):
            raise ValueError("%s_%s" % (where, key))


def _validate_category(obj, where):
    _strict_keys(obj, _CATEGORY_KEYS, where)
    if not isinstance(obj.get("term"), str):
        raise ValueError("%s_term" % where)
    if not _is_str_or_none(obj.get("scheme")) or not _is_str_or_none(obj.get("label")):
        raise ValueError("%s_meta" % where)


def _validate_media(obj, where):
    _strict_keys(obj, _MEDIA_KEYS, where)
    if not isinstance(obj.get("url"), str):
        raise ValueError("%s_url" % where)
    for key in ("type", "medium"):
        if not _is_str_or_none(obj.get(key)):
            raise ValueError("%s_%s" % (where, key))
    for key in ("size", "width", "height"):
        if not _is_int_or_none(obj.get(key)):
            raise ValueError("%s_%s" % (where, key))


def _validate_enclosure(obj, where):
    _strict_keys(obj, _ENCLOSURE_KEYS, where)
    if not isinstance(obj.get("href"), str):
        raise ValueError("%s_href" % where)
    if not _is_str_or_none(obj.get("type")) or not _is_str_or_none(obj.get("length")):
        raise ValueError("%s_meta" % where)


def _validate_payload(payload, raw_len, stdout_len):
    if not isinstance(payload, dict):
        raise ValueError("payload_not_object")
    _strict_keys(payload, _TOP_KEYS, "top")
    if payload.get("schema") != SCHEMA:
        raise ValueError("schema_mismatch")
    if payload.get("protocol_version") != PROTOCOL_VERSION:
        raise ValueError("protocol_version_mismatch")
    if payload.get("ok") is not True:
        raise ValueError("ok_not_true")
    if payload.get("feed_type") not in {"rss1", "rss2", "atom"}:
        raise ValueError("feed_type_unsupported")
    _strict_keys(payload.get("feed"), _FEED_KEYS, "feed")
    _strict_keys(payload.get("stats"), _STATS_KEYS, "stats")
    stats = payload["stats"]
    for key in ("input_bytes", "decompressed_bytes", "output_bytes", "entries", "max_depth"):
        if not _is_int(stats.get(key)) or stats[key] < 0:
            raise ValueError("stats_%s" % key)
    if stats.get("entries_truncated") is not False:
        raise ValueError("entries_truncated")
    if stats["input_bytes"] != raw_len:
        raise ValueError("stats_input_bytes")
    if stats["output_bytes"] != stdout_len:
        raise ValueError("stats_output_bytes")
    feed = payload["feed"]
    for key in ("version",):
        if not isinstance(feed.get(key), str):
            raise ValueError("feed_%s" % key)
    for key in ("title", "link", "description", "language", "ttl", "updated", "published", "author", "icon", "logo"):
        if not _is_str_or_none(feed.get(key)):
            raise ValueError("feed_%s" % key)
    for key in ("updated_parsed", "published_parsed"):
        if not _is_int_or_none(feed.get(key)):
            raise ValueError("feed_%s" % key)
    _validate_text(feed.get("title_detail"), "feed.title_detail")
    _validate_text(feed.get("subtitle_detail"), "feed.subtitle_detail")
    _validate_person(feed.get("author_detail"), "feed.author_detail")
    for index, item in enumerate(feed.get("links") or []):
        _validate_link(item, "feed.links[%s]" % index)
    for index, item in enumerate(feed.get("authors") or []):
        _validate_person(item, "feed.authors[%s]" % index, allow_none=False)
    for index, item in enumerate(feed.get("tags") or []):
        _validate_category(item, "feed.tags[%s]" % index)
    entries = feed.get("entries")
    if not isinstance(entries, list) or stats["entries"] != len(entries):
        raise ValueError("entries_count")
    for index, entry in enumerate(entries):
        where = "entries[%s]" % index
        _strict_keys(entry, _ENTRY_KEYS, where)
        for key in ("id", "guid", "title"):
            if not isinstance(entry.get(key), str):
                raise ValueError("%s_%s" % (where, key))
        for key in ("link", "summary", "published", "updated", "author", "credit", "language", "base", "source", "rights"):
            if not _is_str_or_none(entry.get(key)):
                raise ValueError("%s_%s" % (where, key))
        for key in ("published_parsed", "updated_parsed"):
            if not _is_int_or_none(entry.get(key)):
                raise ValueError("%s_%s" % (where, key))
        _validate_text(entry.get("title_detail"), where + ".title_detail")
        _validate_text(entry.get("summary_detail"), where + ".summary_detail")
        for content_index, item in enumerate(entry.get("content") or []):
            _validate_text(item, "%s.content[%s]" % (where, content_index), allow_none=False)
        _validate_person(entry.get("author_detail"), where + ".author_detail")
        for key in ("authors", "contributors"):
            for person_index, item in enumerate(entry.get(key) or []):
                _validate_person(item, "%s.%s[%s]" % (where, key, person_index), allow_none=False)
        for link_index, item in enumerate(entry.get("links") or []):
            _validate_link(item, "%s.links[%s]" % (where, link_index))
        for tag_index, item in enumerate(entry.get("tags") or []):
            _validate_category(item, "%s.tags[%s]" % (where, tag_index))
        for enclosure_index, item in enumerate(entry.get("enclosures") or []):
            _validate_enclosure(item, "%s.enclosures[%s]" % (where, enclosure_index))
        for media_index, item in enumerate(entry.get("media_content") or []):
            _validate_media(item, "%s.media_content[%s]" % (where, media_index))


def _error_code_from_payload(payload):
    if not isinstance(payload, dict):
        return "invalid_error_json"
    if payload.get("schema") != SCHEMA or payload.get("protocol_version") != PROTOCOL_VERSION:
        return "invalid_error_schema"
    if payload.get("ok") is not False:
        return "invalid_error_ok"
    error = payload.get("error")
    if not isinstance(error, dict) or not isinstance(error.get("code"), str):
        return "invalid_error_shape"
    return error["code"][:80]


def _write_stdin(stream, raw):
    try:
        stream.write(raw)
        stream.flush()
    except (BrokenPipeError, OSError):
        pass
    finally:
        try:
            stream.close()
        except OSError:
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
    ]
    if base_url:
        args.extend(["--base-url", base_url])
    env = {
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "LANG": "C",
        "LC_ALL": "C",
        "RUST_BACKTRACE": "0",
    }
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
    except OSError as exc:
        return None, "exec_error:%s" % exc.__class__.__name__

    try:
        resource.prlimit(proc.pid, resource.RLIMIT_AS, (RUST_AS_LIMIT, RUST_AS_LIMIT))
    except (ValueError, OSError, AttributeError):
        pass
    try:
        resource.prlimit(proc.pid, resource.RLIMIT_CPU, (RUST_CPU_LIMIT, RUST_CPU_LIMIT))
    except (ValueError, OSError, AttributeError):
        pass

    writer = threading.Thread(target=_write_stdin, args=(proc.stdin, raw_bytes), daemon=True)
    writer.start()
    selector = selectors.DefaultSelector()
    stdout_fd = proc.stdout.fileno()
    stderr_fd = proc.stderr.fileno()
    os.set_blocking(stdout_fd, False)
    os.set_blocking(stderr_fd, False)
    selector.register(stdout_fd, selectors.EVENT_READ, "stdout")
    selector.register(stderr_fd, selectors.EVENT_READ, "stderr")
    out = bytearray()
    err = bytearray()
    deadline = time.monotonic() + (DEFAULT_TIMEOUT_MS / 1000.0) + 0.75
    error = None
    try:
        while selector.get_map():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                error = "timeout"
                break
            events = selector.select(timeout=min(0.1, remaining))
            if not events:
                if proc.poll() is not None and not writer.is_alive():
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
                    selector.unregister(key.fd)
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
    finally:
        selector.close()
        if error:
            _kill_process_group(proc)
        else:
            try:
                proc.wait(timeout=1)
            except subprocess.TimeoutExpired:
                _kill_process_group(proc)
                error = "timeout"
        if writer.is_alive():
            try:
                proc.stdin.close()
            except OSError:
                pass
            writer.join(timeout=0.2)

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
    except (ValueError, TypeError):
        return None, "invalid_json"
    if proc.returncode != 0:
        return None, _error_code_from_payload(payload)
    if not isinstance(payload, dict) or payload.get("ok") is not True:
        return None, _error_code_from_payload(payload)
    try:
        _validate_payload(payload, len(raw_bytes), len(stdout_bytes))
    except ValueError as exc:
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
        payload, error = _execute_rust(binary, raw_bytes, base_url=base_url)
        if error:
            _note_failure(error)
            return None, error
        _note_success()
        return payload, None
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

    def handle_starttag(self, tag, attrs):
        self.tokens.append(("start", tag.lower(), tuple(sorted((k.lower(), _attr_value(k, v)) for k, v in attrs))))

    def handle_startendtag(self, tag, attrs):
        tag = tag.lower()
        attrs = tuple(sorted((k.lower(), _attr_value(k, v)) for k, v in attrs))
        self.tokens.append(("start", tag, attrs))
        if tag not in HTML_VOID_ELEMENTS:
            self.tokens.append(("end", tag, ()))

    def handle_endtag(self, tag):
        self.tokens.append(("end", tag.lower(), ()))

    def handle_data(self, data):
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
    except Exception:
        return [("text", _text(text), ())]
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
    if _norm_type(media_type) == "html" or "<" in str(value):
        return _canon_html(value)
    return _text(value)


def _canon_text_detail(detail, value):
    if value is None and detail is None:
        return None
    if detail is None:
        detail = {}
    media_type = detail.get("type")
    return {
        "type": _norm_type(media_type),
        "value": _canon_value(value if value is not None else detail.get("value"), media_type),
    }


def _canon_title_detail(detail, value):
    # feedparser reports CDATA titles as text/html while Rust reports the same
    # title as text/plain. Titles are consumed as text; compare the value, not
    # that incidental MIME label.
    if value is None and detail is None:
        return None
    if detail is None:
        detail = {}
    return {
        "type": "text",
        "value": _canon_value(value if value is not None else detail.get("value"), detail.get("type")),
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


def _canon_media_item(item, is_enclosure=False):
    url = item.get("url") or item.get("href") or ""
    media_type = item.get("type") or item.get("medium") or ""
    return {
        "url": url,
        "type": _norm_type(media_type),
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


def _canonical_python(python_result):
    feed = getattr(python_result, "feed", None) or {}
    entries = list(getattr(python_result, "entries", None) or [])
    feed_data = {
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


def _canonical_rust(payload):
    feed = payload.get("feed") or {}
    feed_data = {
        "title": _canon_title_detail(feed.get("title_detail"), feed.get("title")),
        "title_text": _text(feed.get("title")) if feed.get("title") is not None else None,
        "link": feed.get("link"),
        "links": _canon_links(feed.get("links")),
        "description": _canon_text_detail(feed.get("subtitle_detail"), feed.get("description")),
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
                "summary": _canon_text_detail(entry.get("summary_detail"), entry.get("summary")),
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
        right = _canonical_rust(rust_payload)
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
        "source": str(source or "unknown")[:20],
        "eligible": bool(allowlisted and mode != MODE_PYTHON),
        "binary_sha256": None,
        **_runtime_identity(),
    }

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
    diagnostic["used"] = MODE_CANARY
    _record(feed_id, diagnostic)
    return canary
