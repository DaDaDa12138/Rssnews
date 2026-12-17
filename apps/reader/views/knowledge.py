"""Saved knowledge workspace: highlights, notes and tags in one owner-scoped list.

The reader already stores each story's highlights and article note on
MStarredStory, and tags in StoryTag.  This module only reads those tables and
offers a small note update; it does not introduce a second knowledge store.
"""

import datetime

from django.contrib.auth.decorators import login_required
from django.shortcuts import render
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_POST

from ._base import *  # noqa: F401,F403
from .starred import _highlight_payload, _normalize_highlight
from apps.reader.models import StoryTag
from apps.rss_feeds.models import Feed, MStarredStory


@login_required
@ensure_csrf_cookie
def knowledge_page(request):
    return render(request, "reader/knowledge.xhtml", {})


@ajax_login_required
@json.json_view
def knowledge_library(request):
    user = get_user(request)
    query = (request.GET.get("q") or "").strip()[:200].lower()
    tag = StoryTag.normalize(request.GET.get("tag") or "")
    limit = max(1, min(50, int_argument(request.GET, "limit", 20)))
    offset = max(0, int_argument(request.GET, "offset", 0))
    hashes = []
    for value in (request.GET.get("hashes") or "").split(","):
        value = value.strip()[:80]
        if value and value not in hashes:
            hashes.append(value)
        if len(hashes) >= 100:
            break

    if hashes:
        saved_by_hash = {
            row.story_hash: row
            for row in MStarredStory.objects.filter(user_id=user.pk, story_hash__in=hashes)
        }
        saved = [saved_by_hash[value] for value in hashes if value in saved_by_hash]
    else:
        saved = list(
            MStarredStory.objects.filter(user_id=user.pk)
            .order_by("-starred_date")[:500]
        )
    tag_rows = list(
        StoryTag.objects.filter(user_id=user.pk).values_list("story_hash", "tag")
    )
    tags_by_hash = {}
    for story_hash, row_tag in tag_rows:
        tags_by_hash.setdefault(story_hash, []).append(row_tag)

    feed_ids = {row.story_feed_id for row in saved if row.story_feed_id}
    feed_titles = dict(
        Feed.objects.filter(pk__in=feed_ids).values_list("pk", "feed_title")
    )

    items = []
    for row in saved:
        highlights = [_normalize_highlight(item) for item in (row.highlights or [])]
        note = row.user_notes or ""
        tags = sorted(
            set(tags_by_hash.get(row.story_hash, []))
            | {str(tag) for tag in (row.user_tags or []) if str(tag)}
        )
        if tag and tag not in tags:
            continue
        haystack = " ".join(
            [row.story_title or "", note]
            + [str(item.get("quote") or "") + " " + str(item.get("note") or "") for item in highlights]
        ).lower()
        if query and query not in haystack:
            continue
        anchored = any(
            item.get("content_hash") or item.get("start") is not None or item.get("end") is not None
            for item in highlights
            if not item.get("legacy")
        )
        items.append({
            "story_hash": row.story_hash,
            "story_title": row.story_title or "",
            "story_permalink": row.story_permalink or "",
            "feed_id": row.story_feed_id,
            "feed_title": feed_titles.get(row.story_feed_id, ""),
            "starred_date": row.starred_date.isoformat() if row.starred_date else "",
            "starred_updated": row.starred_updated.isoformat() if row.starred_updated else "",
            "note": note,
            "tags": tags,
            "highlights": highlights,
            "highlight_count": len(highlights),
            "anchored": anchored,
            "has_private": bool(highlights or note or tags),
        })

    counts = StoryTag.counts(user.pk)
    return {
        "code": 1,
        "total": len(items),
        "limit": limit,
        "offset": offset,
        "items": items[offset:offset + limit],
        "tags": [{"tag": row["tag"], "count": row["count"]} for row in counts],
        "has_more": offset + limit < len(items),
    }


@ajax_login_required
@require_POST
@json.json_view
def knowledge_story(request):
    """Update the article-level note without touching highlights or tags."""
    user = get_user(request)
    data = _highlight_payload(request)
    story_hash = (data.get("story_hash") or "").strip()
    if not story_hash:
        return {"code": -1, "message": gettext("A story is required.")}
    saved = MStarredStory.objects.filter(user_id=user.pk, story_hash=story_hash).limit(1)
    if not saved:
        return {"code": -1, "message": gettext("Saved story not found.")}
    row = saved[0]
    expected = data.get("expected_updated_at")
    if expected and row.starred_updated and expected != row.starred_updated.isoformat():
        return {
            "code": -1,
            "conflict": True,
            "message": gettext("This story changed elsewhere. Reload and try again."),
        }
    note = (data.get("note") or "").strip()
    if len(note) > 20000:
        return {"code": -1, "message": gettext("Note is too long.")}
    row.user_notes = note
    row.save()
    return {
        "code": 1,
        "story_hash": story_hash,
        "note": note,
        "starred_updated": row.starred_updated.isoformat(),
    }
