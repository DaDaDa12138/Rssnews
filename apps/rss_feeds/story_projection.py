"""R49: canonical projection for a story mutation and its DB readback.

The readback must compare what this fetch actually wrote with what an
independent read sees, not merely count story hashes.  Keep this projection
small, deterministic and free of request/session/attempt fields: those change
between two reads of the same committed row and would create false mismatches.
"""
import hashlib
import json

from django.utils.encoding import smart_str


def _date_text(value):
    if value is None:
        return ""
    isoformat = getattr(value, "isoformat", None)
    return isoformat() if isoformat else str(value)


def projection(story_hash, story_feed_id, story_date, story_title, story_permalink,
               story_content, story_author_name="", story_guid="",
               story_latest_content=""):
    payload = {
        "story_hash": smart_str(story_hash or ""),
        "story_feed_id": int(story_feed_id or 0),
        "story_date": _date_text(story_date),
        "story_title": smart_str(story_title or ""),
        "story_permalink": smart_str(story_permalink or ""),
        "story_content_sha256": hashlib.sha256(
            smart_str(story_content or "").encode("utf-8")
        ).hexdigest(),
        "story_latest_content_sha256": hashlib.sha256(
            smart_str(story_latest_content or "").encode("utf-8")
        ).hexdigest(),
        "story_author_name": smart_str(story_author_name or ""),
        "story_guid": smart_str(story_guid or ""),
    }
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return payload, hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _stored_text(story, field, compressed_field):
    value = getattr(story, field, None)
    if value:
        return value
    from apps.rss_feeds import fulltext_cache
    return fulltext_cache.decode_text(getattr(story, compressed_field, None)) or ""


def from_story(story):
    return projection(
        getattr(story, "story_hash", ""),
        getattr(story, "story_feed_id", 0),
        getattr(story, "story_date", None),
        getattr(story, "story_title", ""),
        getattr(story, "story_permalink", ""),
        _stored_text(story, "story_content", "story_content_z"),
        getattr(story, "story_author_name", ""),
        getattr(story, "story_guid", ""),
        _stored_text(story, "story_latest_content", "story_latest_content_z"),
    )


def entry_from_story(story):
    payload, digest = from_story(story)
    return {"payload": payload, "digest": digest, "story_hash": payload["story_hash"]}
