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
_PARSER_GEN_MAX = (1 << 53) - 1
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


def _atomic_parser_write(lock, key, value, expected=_UNSET, auth_key=None, auth_epoch=None, auth_generation=None):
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
            if auth_key:
                pipe.watch(cache.make_key(auth_key))
            if pipe.get(lock.name) != token:
                pipe.unwatch()
                return False
            if auth_key:
                auth_raw = pipe.get(cache.make_key(auth_key))
                try:
                    auth_state = json.loads(auth_raw.decode() if isinstance(auth_raw, bytes) else auth_raw) if auth_raw else None
                except Exception:
                    auth_state = None
                auth_gen = None
                if isinstance(auth_state, dict):
                    try:
                        auth_gen = int(auth_state.get("generation"))
                    except (TypeError, ValueError):
                        auth_gen = None
                if (not isinstance(auth_state, dict)
                        or auth_state.get("epoch") != auth_epoch
                        or auth_gen != auth_generation):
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


def _generation_state_key(feed_id, probe=False):
    base = _PARSER_GEN_STATE_KEY % int(feed_id)
    return base + (":probe" if probe else "")


def _authoritative_state(feed_id, probe=False):
    """Read the authoritative epoch/generation fence for one feed.

    This state is intentionally written without a TTL and is the only source of
    truth for accepting diagnostics. Missing, malformed, or partially evicted
    state is unavailable; a caller must allocate a new token instead of guessing.
    """
    try:
        client = cache.client.get_client()
        if client is None:
            return None
        raw = client.get(cache.make_key(_generation_state_key(feed_id, probe=probe)))
        if not raw:
            return None
        state = json.loads(raw.decode() if isinstance(raw, bytes) else raw)
    except Exception:
        return None
    if not isinstance(state, dict):
        return None
    epoch = state.get("epoch")
    generation = state.get("generation")
    if not isinstance(epoch, str) or not epoch:
        return None
    if isinstance(generation, str) and generation.isdigit():
        generation = int(generation)
    if isinstance(generation, bool) or not isinstance(generation, int):
        return None
    if generation < 1 or generation > _PARSER_GEN_MAX:
        return None
    return {"epoch": epoch, "generation": generation}


_GENERATION_ALLOCATE_LUA = """
local current = redis.call('GET', KEYS[1])
local epoch = ARGV[1]
local generation = 1
local max_generation = tonumber(ARGV[2])
if current then
  local ok, state = pcall(cjson.decode, current)
  if ok and type(state) == 'table' and type(state.epoch) == 'string' and state.epoch ~= '' then
    local previous = tonumber(state.generation)
    if previous and previous >= 1 and previous == math.floor(previous) then
      if previous >= max_generation then
        return {'', '0'}
      end
      epoch = state.epoch
      generation = previous + 1
    end
  end
end
-- Generations are encoded as decimal strings: cjson encodes large JSON
-- numbers in scientific notation, which would make the authority unreadable
-- near 2^53 even though the value is still an integer.
redis.call('SET', KEYS[1], cjson.encode({epoch = epoch, generation = tostring(generation)}))
return {epoch, tostring(generation)}
"""


def allocate_parser_generation(feed_id, probe=False):
    """Atomically allocate the next fencing token before parsing starts.

    The state key has no TTL. A missing/evicted key creates a fresh random epoch
    at generation 1, so old diagnostics from the previous epoch are fenced out.
    Allocation is one Redis Lua operation: no lock lease can expire between the
    read and the increment, and failure returns ``(None, None)`` so diagnostics
    are skipped rather than blocking the feed refresh.
    """
    try:
        client = cache.client.get_client()
        if client is None:
            return None, None
        state_key = _generation_state_key(feed_id, probe=probe)
        epoch = uuid.uuid4().hex[:16]
        result = client.eval(
            _GENERATION_ALLOCATE_LUA,
            1,
            cache.make_key(state_key),
            epoch,
            str(_PARSER_GEN_MAX),
        )
        if not isinstance(result, (list, tuple)) or len(result) != 2:
            return None, None
        returned_epoch = result[0].decode() if isinstance(result[0], bytes) else str(result[0])
        returned_generation = int(result[1])
        if not returned_epoch or returned_generation < 1 or returned_generation > _PARSER_GEN_MAX:
            return None, None
        return returned_generation, returned_epoch
    except Exception:
        return None, None

def next_parser_generation(feed_id, probe=False):
    """Compatibility helper returning just the allocated generation."""
    generation, _ = allocate_parser_generation(feed_id, probe=probe)
    return generation


def _generation_allowed(current, incoming, authoritative):
    if not isinstance(incoming, dict) or not isinstance(authoritative, dict):
        return False
    incoming_gen = incoming.get("generation")
    incoming_epoch = incoming.get("generation_epoch")
    incoming_attempt = incoming.get("attempt_id")
    if isinstance(incoming_gen, bool) or not isinstance(incoming_gen, int) or incoming_gen < 1:
        return False
    if not isinstance(incoming_epoch, str) or not incoming_epoch:
        return False
    if not isinstance(incoming_attempt, str) or not incoming_attempt:
        return False
    if incoming_epoch != authoritative.get("epoch"):
        return False
    if incoming_gen != authoritative.get("generation"):
        return False
    if not isinstance(current, dict):
        return True
    current_gen = current.get("generation")
    current_epoch = current.get("generation_epoch")
    if isinstance(current_gen, bool) or not isinstance(current_gen, int):
        return True
    if current_epoch != incoming_epoch:
        # A missing epoch is a pre-fence diagnostic (or state was evicted and
        # the authority restarted at generation 1).  The new epoch is
        # authoritative; the old generation counter must not block it.
        return True
    if current_gen > incoming_gen:
        return False
    if current_gen == incoming_gen:
        # Exact duplicate or a different attempt in the same generation is not
        # allowed to overwrite an existing diagnostic or steal its ingest.
        return False
    return True

def store_parser_result(feed_id, result):
    """Remember the last adapter decision for feed-health detail.

    Probe and real refresh fences are separate. The authoritative epoch and
    generation must match exactly; a newer parse start invalidates an older
    in-flight result. The target and authority keys are WATCHed together under
    the parser lock, so a lease loss or newer allocation aborts the write.
    """
    try:
        value = dict(result or {})
        source = str(value.get("source") or "unknown")[:20]
        is_probe = source == "probe"
        authoritative = _authoritative_state(feed_id, probe=is_probe)
        key = parser_probe_cache_key(feed_id) if is_probe else parser_cache_key(feed_id)
        with _parser_lock(feed_id) as lock:
            if lock is None:
                return False
            current = cache.get(key)
            if not _generation_allowed(current, value, authoritative):
                return False
            return _atomic_parser_write(
                lock, key, value, expected=current,
                auth_key=_generation_state_key(feed_id, probe=is_probe),
                auth_epoch=authoritative["epoch"],
                auth_generation=authoritative["generation"],
            )
    except Exception:
        return False


def record_parser_ingest(feed_id, ret_values, story_hashes=None, lease_lost=False, attempt_id=None, refresh_id=None, refresh_source=None, db_readback=None):
    """Attach ingest outcome only to the exact parser attempt that produced it.

    A newer allocation fences a late ingest even when the older diagnostic is
    still the latest completed value. The authoritative state is WATCHed with
    the diagnostic, so a late worker cannot attach counts after a newer parse
    has started.
    """
    def _telemetry(result, ok, stored, skip_reason=None):
        try:
            from apps.rss_feeds.parser_telemetry import record_ingest_attempt
            payload = dict(result or {})
            if db_readback:
                payload["db_readback"] = db_readback
            if refresh_source:
                payload["refresh_source"] = refresh_source
            record_ingest_attempt(
                feed_id, payload, bool(ok), lease_lost=bool(lease_lost),
                diag_stored=bool(stored), skip_reason=skip_reason,
            )
        except Exception:
            pass

    if not attempt_id:
        _telemetry({"source": refresh_source or "unknown"}, False, False, "missing_attempt")
        return False
    try:
        authoritative = _authoritative_state(feed_id, probe=False)
        if authoritative is None:
            _telemetry({"source": refresh_source or "unknown"}, False, False, "no_authority")
            return False
        with _parser_lock(feed_id) as lock:
            if lock is None:
                _telemetry({"source": refresh_source or "unknown"}, False, False, "no_lock")
                return False
            value = cache.get(parser_cache_key(feed_id))
            if not isinstance(value, dict) or value.get("attempt_id") != attempt_id:
                _telemetry({"source": refresh_source or "unknown"}, False, False, "attempt_mismatch")
                return False
            if value.get("source") == "probe":
                _telemetry(value, False, False, "probe")
                return False
            if value.get("generation_epoch") != authoritative["epoch"] or value.get("generation") != authoritative["generation"]:
                _telemetry(value, False, False, "late")
                return False
            existing = value.get("ingest")
            if isinstance(existing, dict) and existing.get("attempt_id") == attempt_id:
                _telemetry(value, False, True, "duplicate")
                return False
            expected = value
            result = ret_values if isinstance(ret_values, dict) else {}
            value = dict(value)
            if db_readback:
                value["db_readback"] = db_readback
            value["ingest"] = {
                "ok": not bool(result.get("error")) and not bool(lease_lost),
                "db_readback": db_readback,
                "lease_lost": bool(lease_lost),
                "new": int(result.get("new") or 0),
                "updated": int(result.get("updated") or 0),
                "same": int(result.get("same") or 0),
                "error": int(result.get("error") or 0),
                "stories": len(story_hashes or []),
                "new_story_hashes": list(result.get("new_story_hashes") or [])[:50],
                "updated_story_hashes": list(result.get("updated_story_hashes") or [])[:50],
                "attempt_id": attempt_id,
                "generation": value.get("generation"),
                "at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            }
            written = _atomic_parser_write(
                lock, parser_cache_key(feed_id), value, expected=expected,
                auth_key=_generation_state_key(feed_id, probe=False),
                auth_epoch=authoritative["epoch"],
                auth_generation=authoritative["generation"],
            )
            if written:
                _telemetry(value, value["ingest"].get("ok"), True)
            else:
                _telemetry(value, value["ingest"].get("ok"), False, "diag_not_stored")
            return written
    except Exception:
        _telemetry({"source": refresh_source or "unknown"}, False, False, "error")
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
