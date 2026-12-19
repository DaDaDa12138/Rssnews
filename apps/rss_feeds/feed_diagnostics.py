"""Small, bounded feed diagnostics shared by the health list and the staff probe.

The probe result is stored in the cache (not the database) so the feed-health
detail keeps showing "the last test said X" after a page reload without adding
another migration. The cache key is scoped by feed id only: a probe result is
about the feed's *saved* server route, which is shared configuration, and every
reader of that feed sees the same outcome. Nothing in the stored value contains
the response body, raw headers, proxy hostnames or the feed's query string.
"""

import datetime
import time

from django.core.cache import cache

PROBE_CACHE_TTL = 30 * 24 * 60 * 60
PROBE_BODY_LIMIT = 64 * 1024
_STORE_KEY = "rss_feeds:feed_probe:%s"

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


def store_probe(feed_id, result):
    try:
        cache.set(probe_cache_key(feed_id), result, timeout=PROBE_CACHE_TTL)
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
    """Return scheme://host(:port)/path without query, fragment or credentials."""
    from urllib.parse import urlsplit

    try:
        parsed = urlsplit(address or "")
    except Exception:
        return ""
    host = parsed.hostname or ""
    if parsed.port and parsed.port not in (80, 443):
        host = "%s:%s" % (host, parsed.port)
    scheme = parsed.scheme or "https"
    path = parsed.path or "/"
    return "%s://%s%s" % (scheme, host, path)
