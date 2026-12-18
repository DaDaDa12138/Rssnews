"""Small atomic locks over the configured Django cache.

Production uses django-redis; tests sometimes use LocMem.  The Redis path uses
SET NX EX and compare-and-delete Lua so an expired owner can never release or
renew the lock that now belongs to another request.  The LocMem path keeps the
same ownership checks, though it cannot provide a cross-process guarantee.
"""

from __future__ import annotations


_RELEASE_SCRIPT = """
if redis.call('get', KEYS[1]) == ARGV[1] then
    return redis.call('del', KEYS[1])
end
return 0
"""

_RENEW_SCRIPT = """
if redis.call('get', KEYS[1]) == ARGV[1] then
    return redis.call('expire', KEYS[1], ARGV[2])
end
return 0
"""


def _redis_parts(cache):
    """Return (raw client, full key function) when the cache is Redis-backed."""
    try:
        backend = cache._connections[cache._alias]
    except Exception:
        backend = cache
    client_factory = getattr(backend, "client", None)
    make_key = getattr(backend, "make_key", None)
    if client_factory is None or make_key is None:
        return None
    try:
        raw = client_factory.get_client(write=True)
    except Exception:
        return None
    if raw is None or not hasattr(raw, "set"):
        return None
    return raw, make_key


def acquire(cache, key, token, timeout):
    """Try to take a lock once.  Never waits."""
    parts = _redis_parts(cache)
    if parts:
        raw, make_key = parts
        try:
            return bool(raw.set(make_key(key), token, nx=True, ex=int(timeout)))
        except Exception:
            return False
    try:
        return bool(cache.add(key, token, timeout=timeout))
    except Exception:
        return False


def peek(cache, key):
    """Read a lock token without assuming the Django cache serializer."""
    parts = _redis_parts(cache)
    if parts:
        raw, make_key = parts
        try:
            value = raw.get(make_key(key))
            if isinstance(value, bytes):
                value = value.decode("utf-8", "replace")
            return value
        except Exception:
            return None
    try:
        value = cache.get(key)
        if isinstance(value, bytes):
            value = value.decode("utf-8", "replace")
        return value
    except Exception:
        return None


def owned(cache, key, token):
    parts = _redis_parts(cache)
    if parts:
        raw, make_key = parts
        try:
            value = raw.get(make_key(key))
            if isinstance(value, bytes):
                value = value.decode("utf-8", "replace")
            return value == token
        except Exception:
            return False
    try:
        return cache.get(key) == token
    except Exception:
        return False


def renew(cache, key, token, timeout):
    """Extend only the current owner's lock; return False after ownership loss."""
    parts = _redis_parts(cache)
    if parts:
        raw, make_key = parts
        try:
            return bool(raw.eval(_RENEW_SCRIPT, 1, make_key(key), token, int(timeout)))
        except Exception:
            return False
    try:
        if cache.get(key) != token:
            return False
        cache.set(key, token, timeout=timeout)
        return True
    except Exception:
        return False


def release(cache, key, token):
    """Compare-and-delete; a stale owner must not remove a newer lock."""
    parts = _redis_parts(cache)
    if parts:
        raw, make_key = parts
        try:
            return bool(raw.eval(_RELEASE_SCRIPT, 1, make_key(key), token))
        except Exception:
            return False
    try:
        if cache.get(key) == token:
            cache.delete(key)
            return True
    except Exception:
        pass
    return False
