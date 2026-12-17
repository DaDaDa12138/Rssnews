"""Saved searches: a named query the reader re-runs from the sidebar.

The query is the same search syntax the toolbar accepts (apps/rss_feeds/search.py),
so a saved search keeps working as the syntax grows. share_token exposes a
read-only JSON feed of the newest matches without a login.
"""

import hashlib
import hmac
import json

from django.conf import settings
from django.db import transaction
from django.http import Http404
from django.utils import timezone
from django.views.decorators.http import require_POST

from ._base import *
import json as stdlib_json
from apps.reader.event_visibility import event_counts
from apps.reader.models import SavedSearch, UserSubscription, UserSubscriptionFolders
from apps.rss_feeds import search as story_search
from apps.rss_feeds.models import Feed, MStory

# A bounded id window catches rows committed after the high-water mark was
# read. The hashes already seen in that window are stored on the topic.
TOPIC_OVERLAP = 200


def serialize_search(saved, user=None, with_new=False):
    data = {
        "id": saved.pk,
        "name": saved.name,
        "query": saved.query,
        "order": saved.order,
        "share_token": saved.share_token,
        "shared": bool(saved.share_token),
        "kind": saved.kind,
        "scope": saved.scope,
        "feed_ids": saved.feed_ids or [],
        "folder": saved.folder,
        "active": saved.active,
        "cursor_story_id": saved.cursor_story_id,
        "baseline_at": saved.baseline_at.isoformat() if saved.baseline_at else None,
        "last_viewed_at": saved.last_viewed_at.isoformat() if saved.last_viewed_at else None,
        "query_version": saved.query_version,
        "has_baseline": saved.cursor_story_id is not None,
        "updated": saved.updated.isoformat() if saved.updated else None,
    }
    if with_new and user is not None and saved.kind == SavedSearch.KIND_TOPIC:
        feed_ids = _topic_feed_ids(saved, user)
        if saved.active and feed_ids:
            _topic_ensure_baseline(saved, user, feed_ids)
            stats = _topic_new_stats(saved, user, feed_ids, saved.cursor_story_id or 0)
            data.update({
                "cursor_story_id": saved.cursor_story_id,
                "baseline_at": saved.baseline_at.isoformat() if saved.baseline_at else None,
                "query_version": saved.query_version,
                "new_count": stats["count"],
                "new_source_count": stats["sources"],
                "new_event_count": stats["events"],
                "new_count_truncated": stats["truncated"],
            })
        else:
            data.update({
                "new_count": 0,
                "new_source_count": 0,
                "new_event_count": 0,
                "new_count_truncated": False,
            })
    return data


def _subscription_feed_ids(user):
    return set(UserSubscription.objects.filter(user=user, active=True).values_list("feed_id", flat=True))


def _folder_feed_ids(user, folder):
    try:
        folders = UserSubscriptionFolders.objects.get(user=user)
    except UserSubscriptionFolders.DoesNotExist:
        return set()
    for title, feed_ids in folders.flatten_folders().items():
        if (title or "").strip().lower() == (folder or "").strip().lower():
            return set(feed_ids)
    return set()


def _topic_feed_ids(saved, user):
    allowed = _subscription_feed_ids(user)
    if saved.scope == SavedSearch.SCOPE_FEEDS:
        return allowed & {int(feed_id) for feed_id in (saved.feed_ids or [])}
    if saved.scope == SavedSearch.SCOPE_FOLDER:
        return allowed & _folder_feed_ids(user, saved.folder)
    return allowed


def _parse_feed_ids(values):
    feed_ids = []
    for value in values:
        for part in str(value).split(","):
            part = part.strip()
            if part.isdigit():
                feed_ids.append(int(part))
    return sorted(set(feed_ids))


def _topic_event_map(user, story_hashes, feed_ids=None):
    return event_counts(user, story_hashes, feed_ids=feed_ids)


def _topic_version(saved, feed_ids):
    raw = stdlib_json.dumps(
        {
            "query": saved.query,
            "order": saved.order,
            "scope": saved.scope,
            "folder": saved.folder,
            "feeds": sorted(int(feed_id) for feed_id in feed_ids),
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


def _topic_queryset(saved, user, feed_ids, after_id=None, cap_id=None):
    """Build the same SQL predicate used for listing, counting and cursors."""
    parsed = story_search.parse(saved.query)
    if parsed.errors:
        return None, parsed
    queryset = MStory.objects.filter(story_feed_id__in=list(feed_ids))
    if after_id is not None:
        queryset = queryset.filter(pk__gt=after_id)
    if cap_id is not None:
        queryset = queryset.filter(pk__lte=cap_id)
    if parsed and user is not None:
        queryset = story_search.build_queryset(queryset, parsed, user)
    return queryset, parsed


def _topic_count_rows(parsed, queryset, user, limit=200):
    """Count and return at most ``limit`` rows, respecting read/star filters."""
    if parsed.has_post_filters:
        results = story_search.filter_story_queryset(
            queryset, parsed, user, "-id", offset=0, limit=limit
        )
        rows = list(results)
        return rows, bool(getattr(results, "truncated", False)) or len(rows) >= limit
    rows = list(queryset.order_by("-id")[:limit])
    return rows, queryset.count() > limit


def _topic_overlap_hashes(saved, user, feed_ids, cursor):
    """Return the hashes already present in the bounded overlap window."""
    if not cursor:
        return []
    lower = max(int(cursor) - TOPIC_OVERLAP, 0)
    queryset, parsed = _topic_queryset(
        saved, user, feed_ids, after_id=lower, cap_id=cursor
    )
    if queryset is None:
        return []
    rows, _truncated = _topic_count_rows(parsed, queryset, user, limit=TOPIC_OVERLAP)
    return [row.story_hash for row in rows if row.story_hash][:TOPIC_OVERLAP]


def _topic_new_stats(saved, user, feed_ids, cursor, cap_id=None):
    queryset, parsed = _topic_queryset(saved, user, feed_ids, after_id=cursor or 0, cap_id=cap_id)
    if queryset is None:
        return {"count": 0, "sources": 0, "events": 0, "truncated": False, "hashes": []}
    rows, truncated = _topic_count_rows(parsed, queryset, user, limit=200)
    seen = set(saved.seen_overlap or [])
    overlap_rows = []
    if cursor:
        overlap_qs, overlap_parsed = _topic_queryset(
            saved, user, feed_ids,
            after_id=max(int(cursor) - TOPIC_OVERLAP, 0),
            cap_id=cursor,
        )
        if overlap_qs is not None:
            candidate_rows, overlap_truncated = _topic_count_rows(
                overlap_parsed, overlap_qs, user, limit=TOPIC_OVERLAP
            )
            overlap_rows = [
                row for row in candidate_rows if row.story_hash not in seen
            ]
            truncated = truncated or overlap_truncated
    combined = rows + overlap_rows
    if len(combined) > 200:
        combined = combined[:200]
        truncated = True
    hashes = [row.story_hash for row in combined if row.story_hash]
    event_map = _topic_event_map(user, hashes, feed_ids=list(feed_ids))
    event_ids = {event["id"] for event in event_map.values() if event.get("id")}
    return {
        "count": len(combined),
        "sources": len({row.story_feed_id for row in combined if row.story_feed_id}),
        "events": len(event_ids),
        "truncated": truncated,
        "hashes": hashes,
    }


def _topic_max_id(saved, user, feed_ids, cap_id=None):
    queryset, parsed = _topic_queryset(saved, user, feed_ids, cap_id=cap_id)
    if queryset is None:
        return 0
    if parsed.has_post_filters:
        rows = story_search.filter_story_queryset(queryset, parsed, user, "-id", offset=0, limit=1)
        return rows[0].pk if rows else 0
    return queryset.order_by("-id").values_list("id", flat=True).first() or 0


def _topic_ensure_baseline(saved, user, feed_ids):
    """Set an explicit first-view baseline and reset when scope/query changes."""
    version = _topic_version(saved, feed_ids)
    if saved.cursor_story_id is None or saved.query_version != version:
        saved.cursor_story_id = _topic_max_id(saved, user, feed_ids)
        saved.query_version = version
        saved.baseline_at = timezone.now()
        saved.seen_overlap = _topic_overlap_hashes(
            saved, user, feed_ids, saved.cursor_story_id
        )
        saved.save(update_fields=[
            "cursor_story_id", "query_version", "baseline_at", "seen_overlap", "updated",
        ])
    elif saved.cursor_story_id and not saved.seen_overlap:
        # Topics created before the overlap field existed have a cursor but
        # no hash window. Backfill it so already-seen rows are not reported
        # as late commits on their first R23 view.
        overlap = _topic_overlap_hashes(saved, user, feed_ids, saved.cursor_story_id)
        if overlap:
            saved.seen_overlap = overlap
            saved.save(update_fields=["seen_overlap", "updated"])
    return version


def _topic_snapshot_token(saved, version, cursor, cap_id):
    """Signed snapshot identity; the client cannot substitute a newer cap."""
    base = "%s:%s:%s:%s" % (saved.pk, version, int(cursor or 0), int(cap_id or 0))
    signature = hmac.new(
        settings.SECRET_KEY.encode("utf-8"), base.encode("utf-8"), hashlib.sha256
    ).hexdigest()[:24]
    return base + ":" + signature


def _parse_topic_snapshot(token):
    parts = str(token or "").split(":")
    if len(parts) != 5:
        return None
    try:
        topic_id, version, cursor, cap_id, signature = parts
        topic_id, cursor, cap_id = int(topic_id), int(cursor), int(cap_id)
    except (TypeError, ValueError):
        return None
    base = "%s:%s:%s:%s" % (topic_id, version, cursor, cap_id)
    expected = hmac.new(
        settings.SECRET_KEY.encode("utf-8"), base.encode("utf-8"), hashlib.sha256
    ).hexdigest()[:24]
    if not hmac.compare_digest(expected, signature):
        return None
    return {"topic_id": topic_id, "query_version": version, "cursor_story_id": cursor, "cap_story_id": cap_id}


def _topic_snapshot_payload(saved, version, cursor, cap_id):
    return {
        "query_version": version,
        "cursor_story_id": int(cursor or 0),
        "cap_story_id": int(cap_id or 0),
        "token": _topic_snapshot_token(saved, version, cursor, cap_id),
    }


@ajax_login_required
@json.json_view
def load_saved_searches(request):
    user = get_user(request)
    searches = SavedSearch.objects.filter(user=user).order_by("name")
    return {
        "code": 0,
        "searches": [serialize_search(saved, user=user, with_new=True) for saved in searches],
    }


@ajax_login_required
@require_POST
@json.json_view
def save_saved_search(request):
    user = get_user(request)
    name = (request.POST.get("name") or "").strip()
    query = (request.POST.get("query") or "").strip()
    order = request.POST.get("order", "newest")
    kind = request.POST.get("kind", SavedSearch.KIND_SEARCH)
    scope = request.POST.get("scope", SavedSearch.SCOPE_ALL)
    folder = (request.POST.get("folder") or "").strip()[:128]
    active = request.POST.get("active", "1") in {"1", "true", "on", "yes"}
    feed_ids = _parse_feed_ids(request.POST.getlist("feed_ids"))
    if kind not in {SavedSearch.KIND_SEARCH, SavedSearch.KIND_TOPIC}:
        return {"code": -1, "message": gettext("Unknown saved search type.")}
    if scope not in {SavedSearch.SCOPE_ALL, SavedSearch.SCOPE_FEEDS, SavedSearch.SCOPE_FOLDER}:
        return {"code": -1, "message": gettext("Unknown topic scope.")}
    if not name:
        return {"code": -1, "message": gettext("Give the search a name.")}
    if not query:
        return {"code": -1, "message": gettext("A saved search needs a query.")}
    parsed = story_search.parse(query)
    if parsed.errors:
        return {"code": -1, "message": parsed.errors[0]}
    allowed_feeds = _subscription_feed_ids(user)
    if kind == SavedSearch.KIND_TOPIC:
        if scope == SavedSearch.SCOPE_FEEDS:
            if not feed_ids:
                return {"code": -1, "message": gettext("Choose at least one feed.")}
            if not set(feed_ids).issubset(allowed_feeds):
                return {"code": -1, "message": gettext("One of those feeds is not in your subscriptions.")}
        if scope == SavedSearch.SCOPE_FOLDER:
            if not folder:
                return {"code": -1, "message": gettext("Choose a folder.")}
            if not _folder_feed_ids(user, folder):
                return {"code": -1, "message": gettext("That folder has no subscribed feeds.")}
    saved = None
    if request.POST.get("id"):
        saved = SavedSearch.objects.filter(user=user, pk=request.POST.get("id")).first()
        if saved is None:
            return {"code": -1, "message": gettext("That saved search no longer exists.")}
    fields = {
        "name": name[:128],
        "query": query[:512],
        "order": order,
        "kind": kind,
        "scope": scope,
        "feed_ids": feed_ids if kind == SavedSearch.KIND_TOPIC else [],
        "folder": folder if kind == SavedSearch.KIND_TOPIC else "",
        "active": active,
    }
    if saved is None:
        saved, created = SavedSearch.objects.update_or_create(user=user, name=name[:128], defaults=fields)
    else:
        for key, value in fields.items():
            setattr(saved, key, value)
        saved.save()
        created = False
    if saved.kind == SavedSearch.KIND_TOPIC:
        _topic_ensure_baseline(saved, user, _topic_feed_ids(saved, user))
    return {
        "code": 0,
        "search": serialize_search(saved, user=user, with_new=True),
        "created": created,
        "message": gettext("Search saved."),
    }


@ajax_login_required
@require_POST
@json.json_view
def delete_saved_search(request):
    user = get_user(request)
    saved = SavedSearch.objects.filter(user=user, pk=request.POST.get("id")).first()
    if not saved:
        return {"code": -1, "message": gettext("That saved search no longer exists.")}
    saved.delete()
    return {"code": 0, "message": gettext("Saved search deleted.")}


@ajax_login_required
@require_POST
@json.json_view
def share_saved_search(request):
    user = get_user(request)
    saved = SavedSearch.objects.filter(user=user, pk=request.POST.get("id")).first()
    if not saved:
        return {"code": -1, "message": gettext("That saved search no longer exists.")}
    if saved.kind == SavedSearch.KIND_TOPIC and not saved.active:
        return {"code": -1, "message": gettext("Activate this topic before sharing it.")}
    token = saved.ensure_share_token()
    return {
        "code": 0,
        "search": serialize_search(saved),
        "url": request.build_absolute_uri(reverse("saved-search-shared", args=[token])),
    }


@ajax_login_required
@require_POST
@json.json_view
def revoke_saved_search(request):
    user = get_user(request)
    saved = SavedSearch.objects.filter(user=user, pk=request.POST.get("id")).first()
    if not saved:
        return {"code": -1, "message": gettext("That saved search no longer exists.")}
    saved.share_token = ""
    saved.save(update_fields=["share_token", "updated"])
    return {"code": 0, "search": serialize_search(saved), "message": gettext("Sharing revoked.")}


@json.json_view
def saved_search_shared(request, token):
    saved = SavedSearch.objects.filter(share_token=token).select_related("user").first()
    if not saved:
        return {"code": -1, "message": gettext("That shared search no longer exists.")}
    if saved.kind == SavedSearch.KIND_TOPIC:
        if not saved.active:
            raise Http404("That shared topic is paused")
        feed_ids = _topic_feed_ids(saved, saved.user)
        if not feed_ids:
            return {"code": 0, "name": saved.name, "query": saved.query, "stories": []}
    else:
        feed_ids = _subscription_feed_ids(saved.user)
    stories = Feed.find_feed_stories(
        list(feed_ids), saved.query, order=saved.order, offset=0, limit=50, user=saved.user
    )
    return {
        "code": 0,
        "name": saved.name,
        "query": saved.query,
        "stories": [
            {
                "story_title": story["story_title"],
                "story_permalink": story["story_permalink"],
                "story_date": story["story_date"].isoformat(),
                "story_feed_id": story["story_feed_id"],
            }
            for story in stories
        ],
    }


@ajax_login_required
@require_POST
@json.json_view
def toggle_saved_search(request):
    user = get_user(request)
    saved = SavedSearch.objects.filter(user=user, pk=request.POST.get("id")).first()
    if not saved:
        return {"code": -1, "message": gettext("That saved search no longer exists.")}
    saved.active = request.POST.get("active", "1") in {"1", "true", "on", "yes"}
    saved.save(update_fields=["active", "updated"])
    return {"code": 0, "search": serialize_search(saved, user=user, with_new=True)}


@ajax_login_required
@json.json_view
def saved_search_results(request):
    """Run a topic on demand, attach authorized event counts and a seen cursor.

    ``new_count`` is computed against the user's cursor, not against the page.
    A missing cursor is the explicit first-view baseline: old matching stories
    are not presented as new. The cursor is only advanced by mark_saved_search_seen.
    """
    user = get_user(request)
    saved = SavedSearch.objects.filter(
        user=user, pk=request.GET.get("id"), kind=SavedSearch.KIND_TOPIC
    ).first()
    if not saved:
        raise Http404("Topic not found")
    if not saved.active:
        return {
            "code": 0,
            "topic": serialize_search(saved, user=user, with_new=True),
            "stories": [],
            "has_more": False,
            "new_count": 0,
            "new_source_count": 0,
            "new_event_count": 0,
            "new_count_truncated": False,
        }

    try:
        offset = max(int(request.GET.get("offset", 0)), 0)
        limit = min(max(int(request.GET.get("limit", 30)), 1), 50)
    except (TypeError, ValueError):
        offset, limit = 0, 30

    feed_ids = _topic_feed_ids(saved, user)
    if not feed_ids:
        return {
            "code": 0,
            "topic": serialize_search(saved, user=user, with_new=True),
            "stories": [],
            "has_more": False,
            "new_count": 0,
            "new_source_count": 0,
            "new_event_count": 0,
            "new_count_truncated": False,
        }

    _topic_ensure_baseline(saved, user, feed_ids)
    version = saved.query_version
    cursor = saved.cursor_story_id or 0
    # Freeze the high-water mark before counting and listing. A fetch that
    # commits after this point must stay unread until the next refresh.
    cap_id = _topic_max_id(saved, user, feed_ids)
    stats = _topic_new_stats(saved, user, feed_ids, cursor, cap_id=cap_id)
    new_hashes = set(stats.get("hashes", []))
    stories = Feed.find_feed_stories(
        feed_ids, saved.query, order=saved.order, offset=offset, limit=limit + 1,
        user=user, max_story_id=cap_id
    )
    has_more = len(stories) > limit
    stories = stories[:limit]
    event_map = _topic_event_map(
        user, [story["story_hash"] for story in stories], feed_ids=feed_ids
    )
    payload = []
    for story in stories:
        permalink = (story.get("story_permalink") or "").strip()
        if not (permalink.startswith("http://") or permalink.startswith("https://")):
            permalink = ""
        story_db_id = story.get("story_db_id") or 0
        payload.append(
            {
                "story_hash": story["story_hash"],
                "story_title": story.get("story_title") or "",
                "story_permalink": permalink,
                "story_feed_id": story.get("story_feed_id"),
                "story_db_id": story_db_id,
                "is_new": story_db_id > cursor or story["story_hash"] in new_hashes,
                "story_date": story["story_date"].isoformat() if story.get("story_date") else None,
                "event": event_map.get(story["story_hash"]),
            }
        )
    topic_data = serialize_search(saved, user=user, with_new=False)
    topic_data.update({
        "cursor_story_id": cursor,
        "baseline_at": saved.baseline_at.isoformat() if saved.baseline_at else None,
        "query_version": version,
        "new_count": stats["count"],
        "new_source_count": stats["sources"],
        "new_event_count": stats["events"],
        "new_count_truncated": stats["truncated"],
    })
    snapshot = _topic_snapshot_payload(saved, version, cursor, cap_id)
    return {
        "code": 0,
        "topic": topic_data,
        "stories": payload,
        "has_more": has_more,
        "new_count": stats["count"],
        "new_source_count": stats["sources"],
        "new_event_count": stats["events"],
        "new_count_truncated": stats["truncated"],
        "cursor_story_id": cursor,
        "max_story_id": cap_id,
        "snapshot": snapshot,
    }


@ajax_login_required
@require_POST
@json.json_view
def mark_saved_search_seen(request):
    """Advance only this user's topic cursor, using one frozen snapshot.

    A stale tab (query/scope changed, or another tab already marked) gets a
    refresh prompt and cannot advance the cursor.  The caller must send the
    signed snapshot and an explicit cap; there is no default mark-all.
    """
    user = get_user(request)
    saved = SavedSearch.objects.filter(
        user=user, pk=request.POST.get("id"), kind=SavedSearch.KIND_TOPIC
    ).first()
    if not saved:
        return {"code": -1, "message": gettext("That topic no longer exists.")}
    if not saved.active:
        return {"code": -1, "message": gettext("Activate this topic before marking it seen.")}
    feed_ids = _topic_feed_ids(saved, user)
    if not feed_ids:
        return {"code": 0, "search": serialize_search(saved, user=user, with_new=False)}

    version = _topic_version(saved, feed_ids)
    snapshot = _parse_topic_snapshot(request.POST.get("snapshot_token"))
    expected_version = request.POST.get("query_version") or ""
    try:
        up_to_id = int(request.POST.get("up_to_id"))
    except (TypeError, ValueError):
        up_to_id = None
    stale_message = gettext("This topic changed or was updated elsewhere. Refresh before marking it seen.")
    if (
        snapshot is None
        or up_to_id is None
        or snapshot["topic_id"] != saved.pk
        or snapshot["query_version"] != version
        or expected_version != version
        or up_to_id < 0
        or up_to_id > snapshot["cap_story_id"]
    ):
        return {"code": -2, "message": stale_message, "stale": True}

    with transaction.atomic():
        locked = SavedSearch.objects.select_for_update().filter(
            pk=saved.pk, user=user, kind=SavedSearch.KIND_TOPIC
        ).first()
        if locked is None:
            return {"code": -1, "message": gettext("That topic no longer exists.")}
        if (
            locked.query_version != version
            or (locked.cursor_story_id or 0) != snapshot["cursor_story_id"]
        ):
            return {"code": -2, "message": stale_message, "stale": True}
        current_cursor = locked.cursor_story_id or 0
        marked = _topic_new_stats(
            locked, user, feed_ids, current_cursor, cap_id=up_to_id
        )
        cursor = max(current_cursor, up_to_id)
        locked.cursor_story_id = cursor
        locked.seen_overlap = _topic_overlap_hashes(locked, user, feed_ids, cursor)
        locked.last_viewed_at = timezone.now()
        locked.save(update_fields=[
            "cursor_story_id", "seen_overlap", "last_viewed_at", "updated",
        ])
        remaining = _topic_new_stats(
            locked, user, feed_ids, cursor, cap_id=snapshot["cap_story_id"]
        )
        search = serialize_search(locked, user=user, with_new=False)
        search.update({
            "cursor_story_id": cursor,
            "query_version": version,
            "new_count": remaining["count"],
            "new_source_count": remaining["sources"],
            "new_event_count": remaining["events"],
            "new_count_truncated": remaining["truncated"],
        })
    return {
        "code": 0,
        "search": search,
        "cursor_story_id": cursor,
        "marked_count": marked["count"],
        "marked_truncated": marked["truncated"],
        "snapshot": _topic_snapshot_payload(locked, version, cursor, snapshot["cap_story_id"]),
        "message": gettext("Topic marked as seen."),
    }
