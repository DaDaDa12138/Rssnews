"""One visibility model for events, story badges, topics, and AI inputs.

Every caller must start from the same facts: the reader's subscribed feeds, the
stories that still exist, that reader's exclusions, the chosen representative,
and an optional publication-time window. Keeping this in one module prevents an
event from showing two reports on a story page and one report in a topic.
"""

from datetime import timedelta

from django.conf import settings
from django.db.models import Q
from django.utils import timezone

from apps.reader.models import EventCluster, EventClusterCorrection, EventClusterMember, UserSubscription
from apps.rss_feeds.models import MStory

# A page is filtered after loading candidates, so the scan must be bounded but
# large enough that a page of 50 visible events is not artificially short.
MAX_SCAN = 500


def allowed_feed_ids(user):
    return set(UserSubscription.objects.filter(user=user, active=True).values_list("feed_id", flat=True))


def parse_hours(value, default=72):
    try:
        hours = int(value)
    except (TypeError, ValueError):
        hours = default
    return 24 if hours == 24 else 72


def _corrections(user, cluster_ids=None):
    corrections = EventClusterCorrection.objects.filter(user=user)
    if cluster_ids is not None:
        corrections = corrections.filter(Q(cluster_id__in=cluster_ids) | Q(cluster__isnull=True))
    excluded = {}
    global_excluded = set()
    preferred = {}
    for correction in corrections.only("cluster_id", "story_hash", "action"):
        if correction.action == EventClusterCorrection.ACTION_EXCLUDE:
            if correction.cluster_id is None:
                # A cluster can be re-clustered or deleted; a correction made
                # against its old id must keep hiding the story for this user.
                global_excluded.add(correction.story_hash)
            else:
                excluded.setdefault(correction.cluster_id, set()).add(correction.story_hash)
        elif correction.action == EventClusterCorrection.ACTION_REPRESENTATIVE:
            if correction.cluster_id is not None:
                preferred[correction.cluster_id] = correction.story_hash
    return excluded, global_excluded, preferred


def _story_map(hashes):
    return {
        story.story_hash: story
        for story in MStory.objects.filter(story_hash__in=hashes).only(
            "story_hash", "story_title", "story_permalink", "story_feed_id", "story_date"
        )
    }


def visible_clusters(user, clusters, hours=None, feed_ids=None):
    """Return cluster_id -> visible members for the reader.

    ``hours`` is optional. When set, a report is visible only when its own
    publication time falls inside the window. The event's latest time is the
    maximum publication time among those visible reports, not the cluster's
    bookkeeping timestamp.
    """
    clusters = list(clusters)
    if not clusters:
        return {}
    feed_ids = set(feed_ids) if feed_ids is not None else allowed_feed_ids(user)
    if not feed_ids:
        return {}
    cluster_ids = [cluster.pk for cluster in clusters]
    members = list(
        EventClusterMember.objects.filter(
            cluster_id__in=cluster_ids, story_feed_id__in=feed_ids
        ).only("id", "cluster_id", "story_hash", "story_feed_id", "added_at")
    )
    if not members:
        return {}
    stories = _story_map({member.story_hash for member in members})
    excluded, global_excluded, preferred = _corrections(user, cluster_ids)
    cutoff = timezone.now() - timedelta(hours=hours) if hours else None
    by_cluster = {}
    for member in members:
        cluster_id = member.cluster_id
        if member.story_hash in global_excluded or member.story_hash in excluded.get(cluster_id, set()):
            continue
        story = stories.get(member.story_hash)
        if story is None:
            continue
        if cutoff is not None and (story.story_date is None or story.story_date < cutoff):
            continue
        by_cluster.setdefault(cluster_id, []).append((member, story))
    result = {}
    for cluster in clusters:
        items = by_cluster.get(cluster.pk, [])
        if not items:
            continue
        items.sort(key=lambda pair: (pair[1].story_date or pair[0].added_at, pair[0].added_at))
        chosen_hash = preferred.get(cluster.pk)
        representative = next(
            (pair for pair in items if pair[0].story_hash == chosen_hash), None
        ) or next(
            (pair for pair in items if pair[0].story_hash == cluster.representative_story_hash),
            items[0],
        )
        result[cluster.pk] = {
            "cluster": cluster,
            "items": items,
            "representative": representative,
            "latest_story_date": max(pair[1].story_date for pair in items if pair[1].story_date)
            if any(pair[1].story_date for pair in items)
            else None,
            "source_count": len({pair[1].story_feed_id for pair in items}),
        }
    return result


def browse_clusters(user, hours, offset, limit, feed_ids=None):
    """Filter first, then sort and paginate, so no page is emptied by corrections."""
    feed_ids = set(feed_ids) if feed_ids is not None else allowed_feed_ids(user)
    if not feed_ids:
        return [], False
    candidates = list(EventCluster.objects.order_by("-updated_at")[:MAX_SCAN])
    visibility = visible_clusters(user, candidates, hours=hours, feed_ids=feed_ids)
    events = []
    for cluster in candidates:
        visible = visibility.get(cluster.pk)
        if visible is None or len(visible["items"]) < 2 or visible["source_count"] < 2:
            continue
        events.append(visible)
    events.sort(
        key=lambda item: (item["latest_story_date"] or item["cluster"].updated_at),
        reverse=True,
    )
    page = events[offset : offset + limit]
    return page, len(events) > offset + limit


def event_counts(user, story_hashes, feed_ids=None):
    """Map story_hash -> authorized event stats, with corrections applied."""
    story_hashes = [value for value in story_hashes if value]
    if not story_hashes:
        return {}
    feed_ids = set(feed_ids) if feed_ids is not None else allowed_feed_ids(user)
    if not feed_ids:
        return {}
    memberships = list(
        EventClusterMember.objects.filter(story_hash__in=story_hashes).only(
            "story_hash", "cluster_id"
        )
    )
    cluster_ids = {member.cluster_id for member in memberships}
    if not cluster_ids:
        return {}
    clusters = list(EventCluster.objects.filter(pk__in=cluster_ids))
    visibility = visible_clusters(user, clusters, feed_ids=feed_ids)
    by_cluster = {}
    for cluster_id, visible in visibility.items():
        count = len(visible["items"])
        if count >= 2 and visible["source_count"] >= 2:
            by_cluster[cluster_id] = {
                "id": cluster_id,
                "story_count": count,
                "source_count": visible["source_count"],
                "latest_story_date": visible["latest_story_date"].isoformat()
                if visible["latest_story_date"]
                else None,
            }
    result = {}
    for membership in memberships:
        stats = by_cluster.get(membership.cluster_id)
        if stats:
            result[membership.story_hash] = stats
    return result
