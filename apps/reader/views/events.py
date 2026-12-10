"""Event cluster API: read-only links between stories covering the same event."""

import urllib.parse

from django.conf import settings
from django.http import Http404

from apps.reader.models import EventClusterMember, UserSubscription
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

    members = list(
        EventClusterMember.objects.filter(cluster=member.cluster, story_feed_id__in=feed_ids).order_by(
            "added_at"
        )
    )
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
