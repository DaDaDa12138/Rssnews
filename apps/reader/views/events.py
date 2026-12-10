"""Event cluster API: read-only links between stories covering the same event."""

import urllib.parse

from django.conf import settings
from django.db.models import Count, Q
from django.http import Http404
from django.views.decorators.http import require_POST

from apps.reader.event_visibility import (
    allowed_feed_ids,
    browse_clusters,
    event_counts,
    parse_hours,
    visible_clusters,
)
from apps.reader.models import EventClusterCorrection, EventClusterMember, UserSubscription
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
    """Attach authorized event stats to a page of stories.

    The shared visibility service applies subscriptions, missing stories, this
    reader's exclusions, and the representative choice. The client only shows the
    Event affordance when at least two reports from two sources are visible.
    """
    if not stories or not getattr(settings, "EVENT_CLUSTERING_ENABLED", True):
        return stories
    counts = event_counts(
        user, [story.get("story_hash") for story in stories if story.get("story_hash")]
    )
    for story in stories:
        story["event"] = counts.get(story.get("story_hash"))
        story["event_count"] = story["event"]["story_count"] if story.get("event") else 0
    return stories

@ajax_login_required
@json.json_view
def event_cluster(request, story_hash):
    """Return the event around one story, limited to reports this user may read."""
    if not getattr(settings, "EVENT_CLUSTERING_ENABLED", True):
        raise Http404("Event clustering is disabled")

    feed_ids = allowed_feed_ids(request.user)
    member = (
        EventClusterMember.objects.filter(story_hash=story_hash)
        .select_related("cluster")
        .first()
    )
    if member is None or member.story_feed_id not in feed_ids:
        return {"cluster": None}

    hours = parse_hours(request.GET.get("hours"), 72)
    visible = visible_clusters(request.user, [member.cluster], hours=hours, feed_ids=feed_ids)
    event = visible.get(member.cluster.pk)
    if event is None:
        return {"cluster": None}

    feed_titles = dict(
        Feed.objects.filter(pk__in={pair[1].story_feed_id for pair in event["items"]}).values_list(
            "pk", "feed_title"
        )
    )
    payload = [_story_payload(story, feed_titles) for _, story in event["items"]]
    representative_story = event["representative"][1]
    representative_payload = next(
        item for item in payload if item["story_hash"] == representative_story.story_hash
    )
    return {
        "cluster": {
            "id": member.cluster.pk,
            "algorithm_version": member.cluster.algorithm_version,
            "confidence": member.cluster.confidence,
            "hours": hours,
            "story_count": len(payload),
            "source_count": event["source_count"],
            "latest_story_date": event["latest_story_date"].isoformat()
            if event["latest_story_date"]
            else None,
            "representative": representative_payload,
            "members": payload,
            "timeline": payload,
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
        UserSubscription.objects.filter(user=request.user, active=True).values_list("feed_id", flat=True)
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

    same_story = Q(cluster=cluster) | Q(cluster__isnull=True)
    if action == "restore":
        EventClusterCorrection.objects.filter(
            same_story,
            user=request.user,
            story_hash=target_hash,
            action=EventClusterCorrection.ACTION_EXCLUDE,
        ).delete()
    elif action == EventClusterCorrection.ACTION_EXCLUDE:
        # The unique key is (user, story_hash, action): a cluster deletion must
        # not prevent the reader from excluding the same report again.
        EventClusterCorrection.objects.update_or_create(
            user=request.user,
            story_hash=target_hash,
            action=EventClusterCorrection.ACTION_EXCLUDE,
            defaults={"cluster": cluster},
        )
    else:
        EventClusterCorrection.objects.filter(
            same_story,
            user=request.user,
            action=EventClusterCorrection.ACTION_REPRESENTATIVE,
        ).delete()
        EventClusterCorrection.objects.update_or_create(
            user=request.user,
            story_hash=target_hash,
            action=EventClusterCorrection.ACTION_REPRESENTATIVE,
            defaults={"cluster": cluster},
        )
    return {"ok": True, "action": action, "story_hash": target_hash}


@ajax_login_required
@json.json_view
def event_clusters(request):
    """List multi-source events visible to the reader, newest visible report first."""
    if not getattr(settings, "EVENT_CLUSTERING_ENABLED", True):
        raise Http404("Event clustering is disabled")

    feed_ids = allowed_feed_ids(request.user)
    if not feed_ids:
        return {"clusters": [], "has_more": False, "hours": 72}

    try:
        offset = max(int(request.GET.get("offset", 0)), 0)
        limit = min(max(int(request.GET.get("limit", 20)), 1), 50)
    except (TypeError, ValueError):
        offset, limit = 0, 20
    hours = parse_hours(request.GET.get("hours"), 72)

    events, has_more = browse_clusters(
        request.user, hours=hours, offset=offset, limit=limit, feed_ids=feed_ids
    )
    feed_titles = dict(
        Feed.objects.filter(
            pk__in={pair[1].story_feed_id for event in events for pair in event["items"]}
        ).values_list("pk", "feed_title")
    )
    payload = []
    for event in events:
        cluster = event["cluster"]
        representative_story = event["representative"][1]
        payload.append(
            {
                "id": cluster.pk,
                "algorithm_version": cluster.algorithm_version,
                "story_count": len(event["items"]),
                "source_count": event["source_count"],
                "latest_story_date": event["latest_story_date"].isoformat()
                if event["latest_story_date"]
                else None,
                "representative": _story_payload(representative_story, feed_titles),
            }
        )
    return {"clusters": payload, "has_more": has_more, "hours": hours}