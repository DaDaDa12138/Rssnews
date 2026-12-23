"""R49: one truthful contract for a saved full-text copy.

The database stores zlib-compressed bytes in ``MStory.original_text_z``.  A
non-NULL blob is not enough to call a copy readable: it can be corrupt, empty,
or an old widget shell.  Callers that are about to show, reconcile or delete
the copy use these helpers instead of ``bool(original_text_z)``.
"""
import hashlib
import zlib

from django.utils.encoding import smart_str


def as_bytes(value):
    if value is None:
        return None
    if isinstance(value, memoryview):
        return value.tobytes()
    if isinstance(value, (bytes, bytearray)):
        return bytes(value)
    if isinstance(value, str):
        return value.encode("utf-8")
    return bytes(value)


def decode_text(value):
    """Return the stored article text, or None when the blob is unreadable."""
    raw = as_bytes(value)
    if raw is None:
        return None
    try:
        return smart_str(zlib.decompress(raw))
    except Exception:
        return None


def text_revision(text):
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def state(original_text_z, meta=None, verify=True):
    """Describe the effective cache, optionally verifying the compressed bytes.

    ``verify=False`` is for list serialization where decompressing every saved
    body would be wasteful.  It still reports stored metadata honestly and
    never claims a revision the writer did not record.
    """
    meta = meta if isinstance(meta, dict) else {}
    if not original_text_z:
        return {
            "available": False,
            "valid": False,
            "reason": meta.get("reason") or "",
            "cache_revision": "",
            "content_sha256": "",
            "chars": 0,
        }
    if not verify:
        if meta.get("cache_valid") is False:
            return {
                "available": False,
                "valid": False,
                "reason": meta.get("reason") or "cache_invalid",
                "cache_revision": "",
                "content_sha256": "",
                "chars": 0,
            }
        return {
            "available": True,
            "valid": True,
            "reason": meta.get("reason") or "",
            "cache_revision": meta.get("cache_revision") or "",
            "content_sha256": meta.get("content_sha256") or "",
            "chars": meta.get("chars") or 0,
        }
    text = decode_text(original_text_z)
    if text is None:
        return {
            "available": False,
            "valid": False,
            "reason": "cache_unreadable",
            "cache_revision": "",
            "content_sha256": "",
            "chars": 0,
        }
    if not text.strip():
        return {
            "available": False,
            "valid": False,
            "reason": "cache_empty",
            "cache_revision": "",
            "content_sha256": "",
            "chars": 0,
        }
    digest = text_revision(text)
    return {
        "available": True,
        "valid": True,
        "reason": meta.get("reason") or "",
        "cache_revision": digest,
        "content_sha256": digest,
        "chars": len(text),
    }
