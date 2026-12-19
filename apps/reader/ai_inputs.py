"""The article set a digest was submitted with.

The job runs later, often after the reader has edited a topic, unsubscribed or
deleted a story. Recomputing the query at execution time would silently change
what the model reads. This module stores only story hashes and enough scope to
re-check permission, then rebuilds the groups from those hashes.
"""

import hashlib

from django.db.models import Q
from django.utils import timezone

MAX_MANIFEST_STORIES = 4000
MANIFEST_VERSION = 1


def _iso(value):
    return value.isoformat() if value else None


def _parse_datetime(value):
    from django.utils.dateparse import parse_datetime

    if not value:
        return None
    parsed = parse_datetime(value)
    if parsed is None:
        return None
    if timezone.is_naive(parsed):
        parsed = timezone.make_aware(parsed, timezone.get_current_timezone())
    return parsed


def content_fingerprint(story):
    """A cheap version marker for the exact title/body/date the model may see.

    The manifest deliberately stores no article body. This digest is enough to
    notice that the source changed between submission and execution without
    copying private text into the job row.
    """
    base = getattr(story, "_research_base", None)
    if base is not None:
        return content_fingerprint(base)
    digest = hashlib.sha256()
    digest.update((getattr(story, "story_title", "") or "").encode("utf-8", "ignore"))
    digest.update(b"\x00")
    content = getattr(story, "story_content_z", None)
    if content:
        try:
            digest.update(bytes(content))
        except (TypeError, ValueError):
            digest.update(str(content).encode("utf-8", "ignore"))
    else:
        digest.update((getattr(story, "story_content", "") or "").encode("utf-8", "ignore"))
    # The model prefers saved full text when it is readable. Include that exact
    # body in the version marker so preparing full text invalidates an older
    # preview/manifest instead of silently changing what a digest would read.
    fulltext = getattr(story, "original_text_z", None)
    digest.update(b"\x00fulltext\x00")
    if fulltext:
        try:
            digest.update(bytes(fulltext))
        except (TypeError, ValueError):
            digest.update(str(fulltext).encode("utf-8", "ignore"))
    digest.update(b"\x00")
    digest.update(str(getattr(story, "story_date", "") or "").encode("utf-8", "ignore"))
    return digest.hexdigest()[:32]


def _fingerprints(groups):
    return {
        getattr(story, "story_hash", ""): content_fingerprint(story)
        for group in groups
        for story in group["stories"]
        if getattr(story, "story_hash", "")
    }


def manifest_key(manifest):
    """Stable cache identity for the exact submitted article set and versions."""
    if not isinstance(manifest, dict):
        return ""
    payload = {
        "version": manifest.get("version"),
        "kind": manifest.get("kind"),
        "story_hashes": manifest.get("story_hashes") or [],
        "fingerprints": manifest.get("fingerprints") or {},
        "filters": manifest.get("filters") or {},
        "cluster_id": manifest.get("cluster_id"),
        "topic_id": manifest.get("topic_id"),
    }
    import json

    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()[:32]


def _hash_list(groups):
    seen = set()
    hashes = []
    for group in groups:
        for story in group["stories"]:
            story_hash = getattr(story, "story_hash", "")
            if story_hash and story_hash not in seen:
                seen.add(story_hash)
                hashes.append(story_hash)
    return hashes


def from_groups(
    kind,
    user,
    groups,
    since,
    until,
    filters=None,
    cluster_id=None,
    topic_id=None,
    matched_count=None,
    selection_limit=None,
):
    """Build a bounded manifest from already-authorized groups."""
    all_hashes = _hash_list(groups)
    hashes = all_hashes[:MAX_MANIFEST_STORIES]
    fingerprints = _fingerprints(groups)
    truncated = len(all_hashes) > MAX_MANIFEST_STORIES
    return {
        "version": MANIFEST_VERSION,
        "kind": kind,
        "user_id": user.pk,
        "since": _iso(since),
        "until": _iso(until),
        "feed_ids": list(dict.fromkeys(group["feed_id"] for group in groups)),
        "filters": filters or {},
        "cluster_id": cluster_id,
        "topic_id": topic_id,
        "story_hashes": hashes,
        "fingerprints": {key: fingerprints[key] for key in hashes if key in fingerprints},
        "count": len(hashes),
        "truncated": truncated,
        "selection": {
            "matched": matched_count if matched_count is not None else len(all_hashes),
            "returned": len(all_hashes),
            "limit": selection_limit,
            "bounded": bool(selection_limit),
            "truncated_reason": "manifest_limit" if truncated else ("selection_limit" if selection_limit and len(all_hashes) >= selection_limit else ""),
        },
    }


def allowed_feeds(user):
    from apps.reader.models import UserSubscription

    return set(
        UserSubscription.objects.filter(user=user, active=True).values_list("feed_id", flat=True)
    )


def _excluded_hashes(user, hashes, cluster_id=None):
    from apps.reader.models import EventClusterCorrection

    query = EventClusterCorrection.objects.filter(
        user=user, action=EventClusterCorrection.ACTION_EXCLUDE, story_hash__in=hashes
    )
    if cluster_id:
        query = query.filter(Q(cluster_id=cluster_id) | Q(cluster__isnull=True))
    return set(query.values_list("story_hash", flat=True))


def groups_from_manifest(manifest, user):
    """Return (groups, stats) using only stories still in the user's scope.

    ``stats`` is stored on the digest so the page can say how many of the
    submitted articles were dropped, instead of pretending the model saw them.
    """
    from apps.reader import ai_content
    from apps.rss_feeds.models import Feed, MStory

    if not isinstance(manifest, dict) or manifest.get("version") != MANIFEST_VERSION:
        return [], {"missing": 0, "excluded": 0, "reason": "bad manifest"}
    if manifest.get("user_id") != user.pk:
        return [], {"missing": 0, "excluded": 0, "reason": "manifest owner changed"}

    hashes = [h for h in (manifest.get("story_hashes") or []) if isinstance(h, str) and h]
    if not hashes:
        return [], {"missing": 0, "excluded": 0, "reason": "empty manifest"}

    feed_ids = allowed_feeds(user)
    if not feed_ids:
        return [], {"missing": len(hashes), "excluded": 0, "reason": "no subscriptions"}

    excluded = _excluded_hashes(user, hashes, manifest.get("cluster_id"))
    usable = [h for h in hashes if h not in excluded]
    rows = MStory.objects.filter(story_hash__in=usable, story_feed_id__in=feed_ids)
    since = _parse_datetime(manifest.get("since"))
    until = _parse_datetime(manifest.get("until"))
    if since:
        rows = rows.filter(story_date__gte=since)
    if until:
        rows = rows.filter(story_date__lte=until)
    rows = list(rows.order_by("-story_date"))
    by_hash = {story.story_hash: story for story in rows}
    expected = manifest.get("fingerprints") or {}
    changed = set()
    for story_hash, fingerprint in expected.items():
        story = by_hash.get(story_hash)
        if story is not None and fingerprint != content_fingerprint(story):
            changed.add(story_hash)
    if changed:
        usable = [h for h in usable if h not in changed]
        by_hash = {h: story for h, story in by_hash.items() if h not in changed}
    titles = dict(Feed.objects.filter(pk__in=feed_ids).values_list("pk", "feed_title"))

    groups = []
    missing = len(usable) - len(by_hash)
    for feed_id in manifest.get("feed_ids") or []:
        stories = [by_hash[h] for h in usable if getattr(by_hash.get(h), "story_feed_id", None) == feed_id]
        if stories:
            groups.append({
                "feed_id": feed_id,
                "title": titles.get(feed_id) or str(feed_id),
                "stories": stories,
            })
    groups, no_content = ai_content.filter_groups(groups)
    return groups, {
        "missing": missing,
        "excluded": len(excluded),
        "changed": len(changed),
        "no_content": no_content,
        "submitted": len(hashes),
        "used": sum(len(group["stories"]) for group in groups),
    }


def topic_story_hashes(saved, limit=MAX_MANIFEST_STORIES):
    """Resolve a topic once, at submission time, with the owner's permissions."""
    from apps.reader.views.saved_searches import _topic_feed_ids
    from apps.rss_feeds.models import Feed

    feed_ids = _topic_feed_ids(saved, saved.user)
    if not feed_ids:
        return [], []
    stories = Feed.find_feed_stories(
        list(feed_ids), saved.query, order="newest", offset=0, limit=limit, user=saved.user
    )
    hashes = [story.get("story_hash") for story in stories if story.get("story_hash")]
    return hashes, sorted(feed_ids)


def groups_from_hashes(user, hashes, feed_ids=None, cluster_id=None):
    """Rebuild groups from an arbitrary bounded hash list, re-checking access."""
    from apps.rss_feeds.models import Feed, MStory

    allowed = allowed_feeds(user)
    if feed_ids:
        allowed &= {int(feed_id) for feed_id in feed_ids}
    excluded = _excluded_hashes(user, hashes, cluster_id)
    usable = [h for h in hashes if h not in excluded]
    rows = list(
        MStory.objects.filter(story_hash__in=usable, story_feed_id__in=allowed).order_by("-story_date")
    )
    titles = dict(Feed.objects.filter(pk__in=allowed).values_list("pk", "feed_title"))
    groups = []
    by_feed = {}
    for story in rows:
        by_feed.setdefault(story.story_feed_id, []).append(story)
    for feed_id in sorted(by_feed):
        groups.append({
            "feed_id": feed_id,
            "title": titles.get(feed_id) or str(feed_id),
            "stories": by_feed[feed_id],
        })
    return groups, {
        "missing": len(usable) - len(rows),
        "excluded": len(excluded),
        "submitted": len(hashes),
        "used": len(rows),
    }
