"""Small, bounded feed diagnostics shared by the health list and the staff probe.

The probe result is stored in the cache (not the database) so the feed-health
detail keeps showing "the last test said X" after a page reload without adding
another migration. The cache key is scoped by feed id only: a probe result is
about the feed's *saved* server route, which is shared configuration, and every
reader of that feed sees the same outcome. Nothing in the stored value contains
the response body, raw headers, proxy hostnames or the feed's query string.
"""

import contextlib
import datetime
import hashlib
import json
import re
import time
import uuid

from django.core.cache import cache
from urllib.parse import urlparse

PROBE_CACHE_TTL = 30 * 24 * 60 * 60
PROBE_BODY_LIMIT = 64 * 1024
_STORE_KEY = "rss_feeds:feed_probe:%s"
_LAST_SUCCESS_KEY = "rss_feeds:feed_last_success:%s"
_PARSER_KEY = "rss_feeds:feed_parser:%s"
_PARSER_PROBE_KEY = "rss_feeds:feed_parser_probe:%s"
_PARSER_GEN_KEY = "rss_feeds:feed_parser_gen:%s"
_PARSER_GEN_STATE_KEY = "rss_feeds:feed_parser_gen_state:%s"
_PARSER_GEN_LOCK_KEY = "rss_feeds:feed_parser_gen_lock:%s"
_PARSER_LOCK_KEY = "rss_feeds:feed_parser_lock:%s"

_STATE_VALID = "valid"
_STATE_VALID_EMPTY = "valid_empty"
_STATE_INVALID = "invalid"
_STATE_INCOMPLETE = "incomplete"
_STATE_NOT_ATTEMPTED = "not_attempted"


def probe_cache_key(feed_id):
    return _STORE_KEY % int(feed_id)


def load_probe(feed_id):
    try:
        value = cache.get(probe_cache_key(feed_id))
    except Exception:
        return None
    if isinstance(value, dict):
        return value
    return None


def binding_for_feed(feed, route=None):
    """A non-secret fingerprint of the target and the route it was tested with.

    Probes are shared by every reader of a feed, so they are only evidence for
    the exact address + route revision that produced them. The address itself
    never enters the cache value; only a short hash does.
    """
    if route is None:
        try:
            route = feed.route_status()
        except Exception:
            route = {}
    address = getattr(feed, "feed_address", "") or ""
    return {
        "address_hash": hashlib.sha256(address.encode("utf-8", "ignore")).hexdigest()[:16],
        "route_mode": route.get("mode") or "direct",
        "route_profile_id": route.get("profile_id"),
        "route_revision": str(route.get("revision") or ""),
    }


def probe_matches(probe, feed, route=None):
    if not isinstance(probe, dict):
        return False
    binding = probe.get("binding")
    if not isinstance(binding, dict):
        # Results written before R33 cannot prove which address/route they used.
        return False
    return binding == binding_for_feed(feed, route)


def last_success_cache_key(feed_id):
    return _LAST_SUCCESS_KEY % int(feed_id)


def store_last_success(feed, when=None):
    """Record the last successful fetch for this exact address/route.

    Scheduled fetches and health refreshes both go through Feed.update(); only a
    fetch that ended without a feed exception/error may call this. The value is
    bound like a probe so an address or route change cannot make an old success
    look current.
    """
    try:
        when = when or datetime.datetime.now(datetime.timezone.utc)
        if isinstance(when, str):
            tested_at = when
        elif getattr(when, "isoformat", None):
            tested_at = when.isoformat()
        else:
            tested_at = datetime.datetime.now(datetime.timezone.utc).isoformat()
        cache.set(last_success_cache_key(feed.pk), {
            "tested_at": tested_at,
            "binding": binding_for_feed(feed),
        }, timeout=PROBE_CACHE_TTL)
    except Exception:
        pass


def load_last_success(feed_id):
    try:
        value = cache.get(last_success_cache_key(feed_id))
    except Exception:
        return None
    return value if isinstance(value, dict) else None


def parser_cache_key(feed_id):
    return _PARSER_KEY % int(feed_id)


@contextlib.contextmanager
def _parser_lock(feed_id):
    """Serialize diagnostic updates; yield the held lock or None.

    ``acquire()`` returning False (or a backend without lock support) is not a
    licence to write. Callers must skip the diagnostic write instead.
    """
    lock = None
    acquired = False
    try:
        lock = cache.lock(_PARSER_LOCK_KEY % int(feed_id), timeout=5, blocking_timeout=0.5)
        acquired = bool(lock.acquire(blocking=True))
    except Exception:
        acquired = False
    try:
        yield lock if acquired else None
    finally:
        if acquired and lock is not None:
            try:
                lock.release()
            except Exception:
                pass


def _lock_still_owned(lock):
    if lock is None:
        return False
    try:
        owned = getattr(lock, "owned", None)
        if callable(owned):
            return bool(owned())
        if owned is not None:
            return bool(owned)
    except Exception:
        return False
    return True


def _set_parser_result(feed_id, value):
    cache.set(parser_cache_key(feed_id), value, timeout=PROBE_CACHE_TTL)


_UNSET = object()


def _atomic_parser_write(lock, key, value, expected=_UNSET):
    """Write one diagnostic only while this process still owns the Redis lock.

    The lock token and the target value are both WATCHed. If the lease expires,
    another writer wins, or the target changed after the caller read it, EXEC
    aborts and the diagnostic is skipped; the feed refresh itself is untouched.
    """
    if lock is None or not _lock_still_owned(lock):
        return False
    try:
        token = getattr(getattr(lock, "local", None), "token", None)
        if not token:
            return False
        client = getattr(lock, "redis", None)
        if client is None:
            return False
        cache_key = cache.make_key(key)
        encoded = cache.client.encode(value)
        pipe = client.pipeline(transaction=True)
        try:
            pipe.watch(lock.name, cache_key)
            if pipe.get(lock.name) != token:
                pipe.unwatch()
                return False
            if expected is not _UNSET:
                current_raw = pipe.get(cache_key)
                if expected is None:
                    if current_raw is not None:
                        pipe.unwatch()
                        return False
                elif current_raw != cache.client.encode(expected):
                    pipe.unwatch()
                    return False
            pipe.multi()
            pipe.set(cache_key, encoded, ex=PROBE_CACHE_TTL)
            pipe.execute()
            return True
        except Exception:
            try:
                pipe.unwatch()
            except Exception:
                pass
            return False
    except Exception:
        return False

def parser_probe_cache_key(feed_id):
    return _PARSER_PROBE_KEY % int(feed_id)


def allocate_parser_generation(feed_id):
    """Allocate a fencing token before the parse starts.

    The epoch survives counter TTL/eviction/restart in the value itself: if
    the counter state disappears, a new random epoch is created and old
    diagnostics from the previous epoch can no longer overwrite it. The state
    key has no expiry; the lock is bounded and failure returns ``(None, None)``
    so diagnostics are skipped rather than blocking the feed refresh.
    """
    try:
        lock = cache.lock(_PARSER_GEN_LOCK_KEY % int(feed_id), timeout=2, blocking_timeout=0.5)
        if not bool(lock.acquire(blocking=True)):
            return None, None
        try:
            state_key = _PARSER_GEN_STATE_KEY % int(feed_id)
            state = cache.get(state_key)
            if isinstance(state, dict) and isinstance(state.get("epoch"), str) and state.get("epoch"):
                epoch = state["epoch"]
                generation = state.get("generation")
                if isinstance(generation, bool) or not isinstance(generation, int) or generation < 0:
                    generation = 0
            else:
                epoch = uuid.uuid4().hex[:16]
                generation = 0
            generation += 1
            cache.set(state_key, {"epoch": epoch, "generation": generation}, timeout=None)
            return generation, epoch
        finally:
            try:
                lock.release()
            except Exception:
                pass
    except Exception:
        return None, None


def next_parser_generation(feed_id):
    """Compatibility helper returning just the allocated generation."""
    generation, _ = allocate_parser_generation(feed_id)
    return generation


def _generation_allowed(current, incoming):
    if not isinstance(incoming, dict):
        return False
    incoming_gen = incoming.get("generation")
    if isinstance(incoming_gen, bool) or not isinstance(incoming_gen, int):
        return False
    if not isinstance(current, dict):
        return True
    current_gen = current.get("generation")
    if isinstance(current_gen, bool) or not isinstance(current_gen, int):
        return True
    incoming_epoch = incoming.get("generation_epoch")
    current_epoch = current.get("generation_epoch")
    if incoming_epoch and current_epoch and incoming_epoch != current_epoch:
        return False
    if incoming_gen < current_gen:
        return False
    if incoming_gen == current_gen:
        # Same generation is not enough: a different attempt may overwrite a
        # valid diagnostic and then steal/misattach ingest. Only an exact
        # duplicate (same attempt) is idempotently rejected below.
        return False
    return True

def store_parser_result(feed_id, result):
    """Remember the last adapter decision for feed-health detail.

    Probe results use a separate key and never overwrite a real refresh result.
    A late older generation, a different attempt in the same generation, or an
    old epoch cannot replace a newer result. The target value is read and
    WATCHed under the parser lock; if the lock expires or the target changes,
    the write is skipped and business data is never blocked.
    """
    try:
        value = dict(result or {})
        source = str(value.get("source") or "unknown")[:20]
        with _parser_lock(feed_id) as lock:
            if lock is None:
                return False
            if source == "probe":
                current = cache.get(parser_probe_cache_key(feed_id))
                if not _generation_allowed(current, value):
                    return False
                return _atomic_parser_write(lock, parser_probe_cache_key(feed_id), value, expected=current)
            current = cache.get(parser_cache_key(feed_id))
            if not _generation_allowed(current, value):
                return False
            return _atomic_parser_write(lock, parser_cache_key(feed_id), value, expected=current)
    except Exception:
        return False

def record_parser_ingest(feed_id, ret_values, story_hashes=None, lease_lost=False, attempt_id=None):
    """Attach ingest outcome only to the exact parser attempt that produced it.

    Updates are serialized with parser-result writes. A late worker that
    finishes after a newer refresh cannot attach its counts to the newer
    diagnostic.
    """
    if not attempt_id:
        return False
    try:
        with _parser_lock(feed_id) as lock:
            if lock is None:
                return False
            value = cache.get(parser_cache_key(feed_id))
            if not isinstance(value, dict) or value.get("attempt_id") != attempt_id:
                return False
            if value.get("source") == "probe":
                return False
            existing = value.get("ingest")
            if isinstance(existing, dict) and existing.get("attempt_id") == attempt_id:
                return False
            expected = value
            result = ret_values if isinstance(ret_values, dict) else {}
            value = dict(value)
            value["ingest"] = {
                "ok": not bool(result.get("error")) and not bool(lease_lost),
                "lease_lost": bool(lease_lost),
                "new": int(result.get("new") or 0),
                "updated": int(result.get("updated") or 0),
                "same": int(result.get("same") or 0),
                "error": int(result.get("error") or 0),
                "stories": len(story_hashes or []),
                "attempt_id": attempt_id,
                "generation": value.get("generation"),
                "at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            }
            written = _atomic_parser_write(lock, parser_cache_key(feed_id), value, expected=expected)
            if written:
                try:
                    from apps.rss_feeds.parser_telemetry import record_ingest_attempt
                    record_ingest_attempt(feed_id, value, value["ingest"].get("ok"))
                except Exception:
                    pass
            return written
    except Exception:
        return False


def load_parser_probe_result(feed_id):
    try:
        value = cache.get(parser_probe_cache_key(feed_id))
    except Exception:
        return None
    return value if isinstance(value, dict) else None

def load_parser_result(feed_id):
    try:
        value = cache.get(parser_cache_key(feed_id))
    except Exception:
        return None
    return value if isinstance(value, dict) else None


def store_probe(feed_id, result, binding=None):
    value = dict(result or {})
    if binding is not None:
        value["binding"] = binding
    try:
        cache.set(probe_cache_key(feed_id), value, timeout=PROBE_CACHE_TTL)
    except Exception:
        pass


def parse_rss_body(body, truncated=False):
    """Parse a bounded response body with feedparser and classify it.

    Returns only a small summary; the raw XML never leaves this function. A
    single malformed character does not turn a feed with entries into an invalid
    one, but a document with no feed version and no entries is reported as
    invalid instead of pretending it is a valid empty feed.
    """
    if body is None:
        return {
            "state": _STATE_NOT_ATTEMPTED,
            "reason": "body_not_read",
            "items": 0,
            "title": "",
        }
    if isinstance(body, str):
        raw = body.encode("utf-8", "replace")
    else:
        raw = bytes(body)
    if not raw.strip():
        return {
            "state": _STATE_INVALID,
            "reason": "empty_response",
            "items": 0,
            "title": "",
        }

    # JSON Feed is a first-class subscription format, but feedparser only
    # understands XML. Parse it here and return the same small summary shape so
    # callers never mistake a healthy JSON feed for an invalid XML document.
    data = None
    try:
        json_text = raw.decode("utf-8", "replace").lstrip("\ufeff \t\r\n")
        if json_text.startswith("{"):
            data = json.loads(json_text)
    except (ValueError, TypeError):
        data = None
    if isinstance(data, dict) and (
        str(data.get("version") or "").startswith(("https://jsonfeed.org/version/", "http://jsonfeed.org/version/"))
        or ("items" in data and ("home_page_url" in data or "feed_url" in data))
    ):
        items = data.get("items")
        if not isinstance(items, list):
            return {"state": _STATE_INVALID, "reason": "not_a_feed", "items": 0, "title": ""}
        title = str(data.get("title") or "")[:200]
        if items:
            return {
                "state": _STATE_INCOMPLETE if truncated else _STATE_VALID,
                "reason": "truncated_body" if truncated else "",
                "items": len(items),
                "title": title,
                "format": "json_feed",
            }
        return {
            "state": _STATE_VALID_EMPTY,
            "reason": "feed_has_no_items",
            "items": 0,
            "title": title,
            "format": "json_feed",
        }

    try:
        import feedparser
    except Exception:
        return {
            "state": _STATE_NOT_ATTEMPTED,
            "reason": "parser_unavailable",
            "items": 0,
            "title": "",
        }

    try:
        parsed = feedparser.parse(
            raw,
            resolve_relative_uris=False,
            sanitize_html=True,
        )
    except Exception:
        return {
            "state": _STATE_INVALID,
            "reason": "parser_error",
            "items": 0,
            "title": "",
        }

    entries = getattr(parsed, "entries", None) or []
    version = getattr(parsed, "version", "") or ""
    bozo = bool(getattr(parsed, "bozo", False))
    bozo_exception = getattr(parsed, "bozo_exception", None)
    feed_meta = getattr(parsed, "feed", None) or {}
    title = str(feed_meta.get("title") or "")[:200]

    if entries:
        # A partial document that still yielded entries is not a healthy feed:
        # callers must be able to tell it apart from a clean parse.
        if truncated or bozo:
            return {
                "state": _STATE_INCOMPLETE,
                "reason": "truncated_body" if truncated else "bozo_but_entries",
                "items": len(entries),
                "title": title,
            }
        return {
            "state": _STATE_VALID,
            "reason": "",
            "items": len(entries),
            "title": title,
        }
    if version and not bozo:
        return {
            "state": _STATE_VALID_EMPTY,
            "reason": "feed_has_no_items",
            "items": 0,
            "title": title,
        }
    if bozo_exception is not None:
        return {
            "state": _STATE_INVALID,
            "reason": "invalid_xml",
            "items": 0,
            "title": title,
        }
    return {
        "state": _STATE_INVALID,
        "reason": "not_a_feed",
        "items": 0,
        "title": title,
    }


def classify_network_error(exc):
    """Map a fetch exception to a small stable reason code."""
    import requests

    if isinstance(exc, requests.Timeout):
        return "timeout"
    if isinstance(exc, requests.SSLError):
        return "tls_error"
    if isinstance(exc, requests.ConnectionError):
        return "connection_error"
    if isinstance(exc, ValueError):
        return "blocked_url"
    return "network_error"


def classify_http_status(status):
    if status == 403:
        return "http_403"
    if status == 429:
        return "http_429"
    if 300 <= status < 400:
        return "http_redirect"
    if status >= 500:
        return "http_5xx"
    if status >= 400:
        return "http_error"
    return ""


def mask_feed_address(address):
    """Origin-only view of a subscription address, safe for the health UI.

    Query strings, fragments, credentials and path segments that look like
    tokens are never displayed. A malformed address returns a fixed label.
    """
    try:
        parsed = urlparse(address or "")
        scheme = parsed.scheme if parsed.scheme in ("http", "https", "ftp") else "feed"
        host = parsed.hostname or ""
        if not host:
            return "feed://[unparseable]"
        try:
            port = parsed.port
        except ValueError:
            port = None
        origin = "%s://%s" % (scheme, host)
        if port:
            origin += ":%s" % port
        path = parsed.path or ""
        segments = [segment for segment in path.split("/") if segment]
        secretish = re.compile(r"(token|key|secret|passw|auth|signature|session|uuid|^[A-Za-z0-9_-]{20,}$)", re.I)
        if any(secretish.search(segment) for segment in segments):
            return origin + "/[redacted]"
        return origin + (path if path and path != "/" else "")
    except Exception:
        return "feed://[unparseable]"
