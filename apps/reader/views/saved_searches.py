"""Saved searches: a named query the reader re-runs from the sidebar.

The query is the same search syntax the toolbar accepts (apps/rss_feeds/search.py),
so a saved search keeps working as the syntax grows. share_token exposes a
read-only JSON feed of the newest matches without a login.
"""

from django.db.models import Count
from django.views.decorators.http import require_POST

from ._base import *
from apps.reader.models import EventClusterMember, SavedSearch, UserSubscription, UserSubscriptionFolders
from apps.rss_feeds import search as story_search
from apps.rss_feeds.models import Feed


def serialize_search(saved):
    return {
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
        "updated": saved.updated.isoformat() if saved.updated else None,
    }


def _subscription_feed_ids(user):
    return set(UserSubscription.objects.filter(user=user).values_list("feed_id", flat=True))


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
    if not story_hashes:
        return {}
    allowed = set(feed_ids) if feed_ids is not None else _subscription_feed_ids(user)
    rows = list(
        EventClusterMember.objects.filter(story_hash__in=story_hashes)
        .only("story_hash", "cluster_id")
    )
    cluster_ids = {row.cluster_id for row in rows}
    if not cluster_ids:
        return {}
    counts = {
        item["cluster_id"]: item
        for item in EventClusterMember.objects.filter(
            cluster_id__in=cluster_ids, story_feed_id__in=allowed
        )
        .values("cluster_id")
        .annotate(story_count=Count("id"), source_count=Count("story_feed_id", distinct=True))
    }
    by_hash = {}
    for row in rows:
        stats = counts.get(row.cluster_id)
        if stats:
            by_hash[row.story_hash] = {
                "id": row.cluster_id,
                "story_count": stats["story_count"],
                "source_count": stats["source_count"],
            }
    return by_hash


@ajax_login_required
@json.json_view
def load_saved_searches(request):
    user = get_user(request)
    searches = SavedSearch.objects.filter(user=user).order_by("name")
    return {"code": 0, "searches": [serialize_search(saved) for saved in searches]}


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
    return {
        "code": 0,
        "search": serialize_search(saved),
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
    token = saved.ensure_share_token()
    return {
        "code": 0,
        "search": serialize_search(saved),
        "url": request.build_absolute_uri(reverse("saved-search-shared", args=[token])),
    }


@json.json_view
def saved_search_shared(request, token):
    saved = SavedSearch.objects.filter(share_token=token).select_related("user").first()
    if not saved:
        return {"code": -1, "message": gettext("That shared search no longer exists.")}
    if saved.kind == SavedSearch.KIND_TOPIC:
        feed_ids = _topic_feed_ids(saved, saved.user)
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
    return {"code": 0, "search": serialize_search(saved)}


@ajax_login_required
@json.json_view
def saved_search_results(request):
    """Run a topic on demand and attach authorized event counts.

    A topic is a saved query plus a subscription scope; it never copies story
    bodies and does not create a per-topic periodic task. Results are computed
    for the current request and bounded by the same search limit.
    """
    user = get_user(request)
    saved = SavedSearch.objects.filter(
        user=user, pk=request.GET.get("id"), kind=SavedSearch.KIND_TOPIC
    ).first()
    if not saved:
        raise Http404("Topic not found")
    if not saved.active:
        return {"code": 0, "topic": serialize_search(saved), "stories": [], "has_more": False}

    try:
        offset = max(int(request.GET.get("offset", 0)), 0)
        limit = min(max(int(request.GET.get("limit", 30)), 1), 50)
    except (TypeError, ValueError):
        offset, limit = 0, 30

    feed_ids = _topic_feed_ids(saved, user)
    if not feed_ids:
        return {"code": 0, "topic": serialize_search(saved), "stories": [], "has_more": False}

    stories = Feed.find_feed_stories(
        feed_ids, saved.query, order=saved.order, offset=offset, limit=limit + 1, user=user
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
        payload.append(
            {
                "story_hash": story["story_hash"],
                "story_title": story.get("story_title") or "",
                "story_permalink": permalink,
                "story_feed_id": story.get("story_feed_id"),
                "story_date": story["story_date"].isoformat() if story.get("story_date") else None,
                "event": event_map.get(story["story_hash"]),
            }
        )
    return {
        "code": 0,
        "topic": serialize_search(saved),
        "stories": payload,
        "has_more": has_more,
    }
