"""R49/R50: one truthful contract for a saved full-text copy.

The database stores zlib-compressed bytes in ``MStory.original_text_z``.  A
non-NULL blob is not enough to call a copy readable: it can be corrupt, empty,
or an old widget shell.  A stored blob without a fingerprint is also not a
verified copy.  Callers that are about to show, reconcile or delete the copy use
these helpers instead of ``bool(original_text_z)``.

R50 distinguishes:

* ``available`` — stored bytes exist and are not known to be invalid;
* ``valid`` — True (usable), False (authoritatively invalid), None (legacy bytes
  whose contents have not been verified yet);
* ``verification`` — ``verified``, ``metadata_only``, ``unverified_legacy``,
  ``invalid`` or ``unavailable``.

``verify=False`` is for list/health serialization and never claims a copy was
verified just because a blob exists.  ``verify=True`` bounds decompression and
compares the actual SHA-256 with the fingerprint recorded by the writer.
"""
import hashlib
import zlib

from django.utils.encoding import smart_str

# A publisher can produce a large article, but an unbounded decompressor is a
# trivial memory exhaustion vector.  These limits are deliberately generous
# for real articles and still small enough to fail closed.
MAX_COMPRESSED_BYTES = 8 * 1024 * 1024
MAX_UNCOMPRESSED_BYTES = 12 * 1024 * 1024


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


def _decode_with_reason(value):
    """Return ``(text, reason)``; reason is None on success."""
    raw = as_bytes(value)
    if raw is None:
        return None, "cache_missing"
    if not raw:
        return None, "cache_empty"
    if len(raw) > MAX_COMPRESSED_BYTES:
        return None, "cache_too_large"
    try:
        decompressor = zlib.decompressobj()
        payload = decompressor.decompress(raw, MAX_UNCOMPRESSED_BYTES + 1)
        if len(payload) > MAX_UNCOMPRESSED_BYTES or decompressor.unconsumed_tail:
            return None, "cache_too_large"
        payload += decompressor.flush()
        if not decompressor.eof or decompressor.unused_data:
            return None, "cache_unreadable"
    except Exception:
        return None, "cache_unreadable"
    if len(payload) > MAX_UNCOMPRESSED_BYTES:
        return None, "cache_too_large"
    return smart_str(payload), None


def decode_text(value):
    """Return the stored article text, or None when the blob is unreadable."""
    text, reason = _decode_with_reason(value)
    return text if reason is None else None


def text_revision(text):
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def _expected_revision(meta):
    return meta.get("cache_revision") or meta.get("content_sha256") or ""


def _result(available, valid, verification, reason="", *, cache_revision="",
            content_sha256="", expected_sha256="", chars=0, meta=None):
    return {
        "available": bool(available),
        "valid": valid,
        "verification": verification,
        "reason": reason or "",
        "cache_revision": cache_revision or "",
        "content_sha256": content_sha256 or "",
        "expected_sha256": expected_sha256 or "",
        "chars": chars or 0,
        "cache_valid": valid,
    }


def state(original_text_z, meta=None, verify=True):
    """Describe the effective cache, optionally verifying the compressed bytes."""
    meta = meta if isinstance(meta, dict) else {}
    expected = _expected_revision(meta)
    reason = meta.get("cache_reason") or meta.get("reason") or ""

    if not original_text_z:
        return _result(False, False, "unavailable", reason, expected_sha256=expected, meta=meta)

    if meta.get("cache_valid") is False:
        return _result(
            False, False, "invalid", meta.get("cache_reason") or "cache_invalid",
            expected_sha256=expected, meta=meta,
        )

    if not verify:
        if expected:
            # The writer recorded a fingerprint.  The blob has not been read in
            # this call, so this is metadata-only, never "verified".
            return _result(
                True, True, "metadata_only", reason,
                cache_revision=expected, content_sha256=expected,
                expected_sha256=expected, chars=meta.get("chars") or 0, meta=meta,
            )
        return _result(
            True, None, "unverified_legacy", reason,
            chars=meta.get("chars") or 0, meta=meta,
        )

    text, decode_reason = _decode_with_reason(original_text_z)
    if decode_reason:
        return _result(
            False, False, "invalid", decode_reason, expected_sha256=expected, meta=meta,
        )
    if not text.strip():
        return _result(
            False, False, "invalid", "cache_empty", expected_sha256=expected, meta=meta,
        )

    digest = text_revision(text)
    if expected and digest != expected:
        return _result(
            False, False, "invalid", "cache_digest_mismatch",
            expected_sha256=expected, content_sha256=digest,
            chars=len(text), meta=meta,
        )
    return _result(
        True, True, "verified" if expected else "unverified_legacy", reason,
        cache_revision=digest, content_sha256=digest,
        expected_sha256=expected, chars=len(text), meta=meta,
    )


def with_verified_meta(meta, cache_state, verified_at=""):
    """Return a copy of ``meta`` that records a just-verified cache fingerprint."""
    out = dict(meta or {})
    digest = cache_state.get("content_sha256") or cache_state.get("cache_revision") or ""
    if not digest:
        return out
    out["cache_revision"] = digest
    out["content_sha256"] = digest
    out["chars"] = cache_state.get("chars") or 0
    out["cache_valid"] = True
    out["cache_reason"] = ""
    if verified_at:
        out["verified_at"] = verified_at
    return out
