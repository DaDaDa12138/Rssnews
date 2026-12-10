"""Event cluster API: read-only links between stories covering the same event."""

import urllib.parse

from django.conf import settings
from django.db.models import Count, Q
from django.http import Http404
from django.views.decorators.http import require_POST

from apps.reader.event_clustering import corrections_for
from apps.reader.models import EventCluster, EventClusterCorrection, EventClusterMember, UserSubscription
from apps.rss_feeds.models import Feed, MStory
from utils import json_functions as json
from utils.user_functions import ajax_login_required

from ._base import *  # noqa: F401,F403


def _safe_http_url(value):
    value = (value or "").strip()
    parsed = urllib.parse.urlparse(value)
    if parsed.scheme in ("http", "https") and parsed.netloc:
        return value
    return ""


def _story_payload(story, feed_titles):
    return {
        "story_hash": story.story_hash,
        "story_title": story.story_title or "",
        "story_permalink": _safe_http_url(story.story_permalink),
        "story_feed_id": story.story_feed_id,
        "feed_title": feed_titles.get(story.story_feed_id, ""),
        "story_date": story.story_date.isoformat() if story.story_date else None,
    }


def attach_event_counts(user, stories):
    """Attach a bounded ``event_count`` to a page of stories.

    One query resolves story -> cluster, one counts visible members per cluster.
    The count only includes feeds this user subscribes to, so it never reveals
    an unsubscribed source. The client uses it to decide whether to show the
    Event affordance without requesting every story.
    """
    if not stories or not getattr(settings, "EVENT_CLUSTERING_ENABLED", True):
        return stories
    feed_ids = set(
        UserSubscription.objects.filter(user=user).values_list("feed_id", flat=True)
    )
    if not feed_ids:
        return stories
    hashes = [story.get("story_hash") for story in stories if story.get("story_hash")]
    if not hashes:
        return stories
    memberships = dict(
        EventClusterMember.objects.filter(story_hash__in=hashes).values_list(
            "story_hash", "cluster_id"
        )
    )
    cluster_ids = set(memberships.values())
    if not cluster_ids:
        return stories
    counts = {}
    for cluster_id in EventClusterMember.objects.filter(
        cluster_id__in=cluster_ids, story_feed_id__in=feed_ids
    ).values_list("cluster_id", flat=True):
        counts[cluster_id] = counts.get(cluster_id, 0) + 1
    for story in stories:
        count = counts.get(memberships.get(story.get("story_hash")), 0)
        story["event_count"] = count if count >= 2 else 0
    return stories


@ajax_login_required
@json.json_view
def event_cluster(request, story_hash):
    """Return the event around one story, limited to feeds this user may read.

    A cluster can contain a story from a feed the user does not subscribe to
    (another reader's public feed, say). Those members are filtered out before
    counting or rendering, so the endpoint cannot disclose an unauthorized
    headline or permalink.
    """
    if not getattr(settings, "EVENT_CLUSTERING_ENABLED", True):
        raise Http404("Event clustering is disabled")

    feed_ids = set(
        UserSubscription.objects.filter(user=request.user).values_list("feed_id", flat=True)
    )
    member = (
        EventClusterMember.objects.filter(story_hash=story_hash)
        .select_related("cluster")
        .first()
    )
    if member is None or member.story_feed_id not in feed_ids:
        return {"cluster": None}

    excluded, preferred_hash = corrections_for(request.user, member.cluster)
    members = [
        item
        for item in EventClusterMember.objects.filter(
            cluster=member.cluster, story_feed_id__in=feed_ids
        ).order_by("added_at")
        if item.story_hash not in excluded
    ]
    stories = MStory.objects.filter(story_hash__in=[item.story_hash for item in members])
    by_hash = {story.story_hash: story for story in stories}
    members = [item for item in members if item.story_hash in by_hash]
    if not members:
        return {"cluster": None}

    feed_titles = dict(
        Feed.objects.filter(pk__in={item.story_feed_id for item in members}).values_list(
            "pk", "feed_title"
        )
    )
    # Prefer the stored representative when it is visible to this user; otherwise
    # the oldest visible report is a stable substitute.
    representative = next(
        (item for item in members if item.story_hash == preferred_hash),
        None,
    ) or next(
        (item for item in members if item.story_hash == member.cluster.representative_story_hash),
        members[0],
    )
    payload = [_story_payload(by_hash[item.story_hash], feed_titles) for item in members]
    representative_payload = next(
        item for item in payload if item["story_hash"] == representative.story_hash
    )
    dates = [story.story_date for story in by_hash.values() if story.story_date]
    return {
        "cluster": {
            "id": member.cluster.pk,
            "algorithm_version": member.cluster.algorithm_version,
            "confidence": member.cluster.confidence,
            "story_count": len(payload),
            "source_count": len({item["story_feed_id"] for item in payload}),
            "latest_story_date": max(dates).isoformat() if dates else None,
            "representative": representative_payload,
            "members": payload,
        }
    }


@ajax_login_required
@json.json_view
@require_POST
def event_cluster_correct(request):
    """Persist one user's correction without rewriting the shared cluster.

    Corrections are scoped to the requesting user and to feeds they subscribe
    to. Excluding a report hides it from this user's event panel; it does not
    delete the story, alter read/star/subscription state, or affect other
    readers. The cluster task may still link the story globally, but the
    correction survives and is applied on every read.
    """
    if not getattr(settings, "EVENT_CLUSTERING_ENABLED", True):
        raise Http404("Event clustering is disabled")

    action = (request.POST.get("action") or "").strip()
    story_hash = (request.POST.get("story_hash") or "").strip()
    target_hash = (request.POST.get("target_hash") or story_hash).strip()
    if action not in {
        EventClusterCorrection.ACTION_EXCLUDE,
        EventClusterCorrection.ACTION_REPRESENTATIVE,
        "restore",
    }:
        return {"error": "unknown action"}

    feed_ids = set(
        UserSubscription.objects.filter(user=request.user).values_list("feed_id", flat=True)
    )
    member = (
        EventClusterMember.objects.filter(story_hash=story_hash).select_related("cluster").first()
    )
    if member is None or member.story_feed_id not in feed_ids:
        raise Http404("Story is not in a visible event")

    cluster = member.cluster
    target = EventClusterMember.objects.filter(cluster=cluster, story_hash=target_hash).first()
    if target is None or target.story_feed_id not in feed_ids:
        raise Http404("Report is not in this event")

    if action == "restore":
        EventClusterCorrection.objects.filter(
            user=request.user,
            cluster=cluster,
            story_hash=target_hash,
            action=EventClusterCorrection.ACTION_EXCLUDE,
        ).delete()
    elif action == EventClusterCorrection.ACTION_EXCLUDE:
        EventClusterCorrection.objects.get_or_create(
            user=request.user,
            cluster=cluster,
            story_hash=target_hash,
            action=EventClusterCorrection.ACTION_EXCLUDE,
        )
    else:
        EventClusterCorrection.objects.filter(
            user=request.user,
            cluster=cluster,
            action=EventClusterCorrection.ACTION_REPRESENTATIVE,
        ).delete()
        EventClusterCorrection.objects.create(
            user=request.user,
            cluster=cluster,
            story_hash=target_hash,
            action=EventClusterCorrection.ACTION_REPRESENTATIVE,
        )
    return {"ok": True, "action": action, "story_hash": target_hash}


@ajax_login_required
@json.json_view
def event_clusters(request):
    """List multi-source events visible to the reader, newest first.

    Counts are computed with the reader's subscriptions in the filter, so a
    cluster that is large globally but has only one visible report does not
    disclose the existence of the other sources.
    """
    if not getattr(settings, "EVENT_CLUSTERING_ENABLED", True):
        raise Http404("Event clustering is disabled")

    feed_ids = set(
        UserSubscription.objects.filter(user=request.user).values_list("feed_id", flat=True)
    )
    if not feed_ids:
        return {"clusters": [], "has_more": False}

    try:
        hours = int(request.GET.get("hours", 72))
        offset = max(int(request.GET.get("offset", 0)), 0)
        limit = min(max(int(request.GET.get("limit", 20)), 1), 50)
    except (TypeError, ValueError):
        hours, offset, limit = 72, 0, 20
    hours = 24 if hours == 24 else 72

    visible = Q(members__story_feed_id__in=feed_ids)
    clusters = list(
        EventCluster.objects.filter(visible)
        .annotate(
            visible_count=Count("members", filter=visible, distinct=True),
            source_count=Count("members__story_feed_id", filter=visible, distinct=True),
        )
        .filter(visible_count__gte=2, source_count__gte=2)
        .order_by("-updated_at")[offset : offset + limit + 1]
    )
    has_more = len(clusters) > limit
    clusters = clusters[:limit]
    if not clusters:
        return {"clusters": [], "has_more": False}

    members = list(
        EventClusterMember.objects.filter(
            cluster_id__in=[cluster.pk for cluster in clusters], story_feed_id__in=feed_ids
        ).only("cluster_id", "story_hash", "story_feed_id", "added_at")
    )
    excluded_by_cluster = {}
    preferred_by_cluster = {}
    for correction in EventClusterCorrection.objects.filter(
        user=request.user, cluster_id__in=[cluster.pk for cluster in clusters]
    ).only("cluster_id", "story_hash", "action"):
        if correction.action == EventClusterCorrection.ACTION_EXCLUDE:
            excluded_by_cluster.setdefault(correction.cluster_id, set()).add(correction.story_hash)
        elif correction.action == EventClusterCorrection.ACTION_REPRESENTATIVE:
            preferred_by_cluster[correction.cluster_id] = correction.story_hash
    hashes = [member.story_hash for member in members]
    stories = {
        story.story_hash: story
        for story in MStory.objects.filter(story_hash__in=hashes).only(
            "story_hash", "story_title", "story_permalink", "story_feed_id", "story_date"
        )
    }
    by_cluster = {}
    for member in members:
        if member.story_hash in excluded_by_cluster.get(member.cluster_id, set()):
            continue
        if member.story_hash in stories:
            by_cluster.setdefault(member.cluster_id, []).append(member)

    feed_titles = dict(
        Feed.objects.filter(pk__in={member.story_feed_id for member in members}).values_list(
            "pk", "feed_title"
        )
    )
    payload = []
    for cluster in clusters:
        items = by_cluster.get(cluster.pk, [])
        if len(items) < 2:
            continue
        items.sort(key=lambda item: item.added_at)
        representative = next(
            (item for item in items if item.story_hash == preferred_by_cluster.get(cluster.pk)),
            None,
        ) or next(
            (item for item in items if item.story_hash == cluster.representative_story_hash),
            items[0],
        )
        story = stories[representative.story_hash]
        dates = [stories[item.story_hash].story_date for item in items if stories[item.story_hash].story_date]
        payload.append(
            {
                "id": cluster.pk,
                "algorithm_version": cluster.algorithm_version,
                "story_count": len(items),
                "source_count": len({item.story_feed_id for item in items}),
                "latest_story_date": max(dates).isoformat() if dates else None,
                "representative": _story_payload(story, feed_titles),
            }
        )
    return {"clusters": payload, "has_more": has_more}
