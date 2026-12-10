"""Lightweight event clustering: link reports of the same event, never merge them.

The first version deliberately stays inside Postgres: a bounded time window, a
bounded candidate list, title normalisation, token overlap, and pg_trgm
similarity. There is no embedding service, no vector database, and no full-table
pairwise comparison. A story is only ever linked to another story; read state,
starred stories, subscriptions, and article bodies are untouched.
"""

import datetime
import difflib
import html
import re
import unicodedata

from django.conf import settings
from django.contrib.postgres.search import TrigramSimilarity
from django.db import transaction
from django.utils import timezone

from apps.reader.models import EventCluster, EventClusterMember
from apps.rss_feeds.models import MStory

ALGORITHM_VERSION = "v1"
CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
LATIN_RE = re.compile(r"[a-z0-9]+")
SPACE_RE = re.compile(r"\s+")
# A trailing " - Site Name" is usually the publisher, not the event. Keep the
# cut conservative: only a short tail after a spaced dash.
SITE_SUFFIX_RE = re.compile(r"\s+[-|–—]\s+[^-|–—]{2,32}$")
STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "has",
    "have", "in", "is", "it", "its", "of", "on", "or", "that", "the", "to",
    "was", "were", "will", "with", "after", "before", "over", "under", "new",
    "says", "said", "report", "reports", "update", "updates", "live",
}
CJK_STOPWORDS = {"的", "了", "在", "是", "和", "与", "及", "对", "为", "将", "已", "被", "从", "到"}
# A small, explicit synonym map is cheaper and more predictable than lowering the
# similarity threshold until unrelated stories start merging. It covers the verbs
# and finance terms that differ between wire copy and a rewrite.
WORD_SYNONYMS = {
    "unveil": "announce", "unveils": "announces", "unveiled": "announced",
    "launch": "release", "launches": "releases", "launched": "released",
    "announce": "announces", "announced": "announces", "announcing": "announces",
    "reveals": "announces", "revealed": "announced",
}
PHRASE_SYNONYMS = (
    ("中国人民银行", "央行"),
    ("下调利率", "降息"),
    ("下调基准利率", "降息"),
    ("发生地震", "地震"),
)


def normalize_title(title):
    text = html.unescape(title or "")
    text = re.sub(r"<[^>]+>", " ", text)
    text = unicodedata.normalize("NFKC", text).lower()
    text = SITE_SUFFIX_RE.sub("", text)
    for phrase, canonical in PHRASE_SYNONYMS:
        text = text.replace(phrase, canonical)
    text = SPACE_RE.sub(" ", text).strip()
    return text


def _tokenize(text):
    tokens = set()
    for word in LATIN_RE.findall(text):
        word = WORD_SYNONYMS.get(word, word)
        if len(word) > 1 and word not in STOPWORDS:
            tokens.add(word)
    for run in re.findall(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]+", text):
        chars = [char for char in run if char not in CJK_STOPWORDS]
        if len(chars) == 1:
            tokens.add(chars[0])
        else:
            tokens.update("".join(pair) for pair in zip(chars, chars[1:]))
    return tokens


def compare_titles(left, right):
    """Return (accepted, score, reason) for two titles.

    The score is intentionally explainable: token Jaccard, sequence ratio, and
    containment of the shorter title. A high sequence ratio alone is enough for
    near-identical headlines; otherwise both token overlap and sequence ratio
    have to agree.
    """
    a = normalize_title(left)
    b = normalize_title(right)
    if not a or not b:
        return False, 0.0, {"reason": "empty"}
    if a == b:
        return True, 1.0, {"reason": "exact", "jaccard": 1.0, "ratio": 1.0}

    ta, tb = _tokenize(a), _tokenize(b)
    union = ta | tb
    jaccard = len(ta & tb) / len(union) if union else 0.0
    containment = len(ta & tb) / min(len(ta), len(tb)) if ta and tb else 0.0
    ratio = difflib.SequenceMatcher(None, a, b).ratio()
    score = max(jaccard, ratio * 0.9, containment * 0.95)

    accepted = False
    reason = ""
    if jaccard >= 0.55 and ratio >= 0.55:
        accepted, reason = True, "tokens+sequence"
    elif ratio >= 0.82:
        accepted, reason = True, "sequence"
    elif containment >= 0.8 and min(len(ta), len(tb)) >= 3:
        accepted, reason = True, "containment"

    return accepted, round(score, 4), {
        "reason": reason or "below-threshold",
        "jaccard": round(jaccard, 4),
        "containment": round(containment, 4),
        "ratio": round(ratio, 4),
        "tokens": sorted(ta & tb)[:12],
    }


def candidate_stories(story, hours=None, limit=None):
    hours = hours or int(getattr(settings, "EVENT_CLUSTERING_WINDOW_HOURS", 72))
    limit = limit or int(getattr(settings, "EVENT_CLUSTERING_CANDIDATES", 200))
    since = timezone.now() - datetime.timedelta(hours=hours)
    title = story.story_title or ""
    if not normalize_title(title):
        return []
    queryset = (
        MStory.objects.filter(story_date__gte=since)
        .exclude(story_feed_id=story.story_feed_id)
        .exclude(story_hash=story.story_hash)
        .exclude(story_title__isnull=True)
        .exclude(story_title="")
    )
    if normalize_title(title):
        queryset = queryset.annotate(title_similarity=TrigramSimilarity("story_title", title)).filter(
            title_similarity__gte=0.2
        )
    return list(queryset.order_by("-title_similarity", "-story_date")[:limit])


def _attach(story, best, score, reason):
    with transaction.atomic():
        member = EventClusterMember.objects.filter(story_hash=best.story_hash).select_related("cluster").first()
        if member is not None:
            cluster = member.cluster
        else:
            # get_or_create keeps two workers that picked the same representative
            # from creating duplicate clusters; the unique story hash does the
            # same for the member row.
            cluster, _ = EventCluster.objects.get_or_create(
                representative_story_hash=best.story_hash,
                defaults={
                    "algorithm_version": ALGORITHM_VERSION,
                    "confidence": score,
                    "match_reason": reason,
                },
            )
            EventClusterMember.objects.get_or_create(
                story_hash=best.story_hash,
                defaults={
                    "cluster": cluster,
                    "story_feed_id": best.story_feed_id,
                    "similarity": score,
                    "match_reason": reason,
                },
            )
        _, created = EventClusterMember.objects.get_or_create(
            story_hash=story.story_hash,
            defaults={
                "cluster": cluster,
                "story_feed_id": story.story_feed_id,
                "similarity": score,
                "match_reason": reason,
            },
        )
        if created and score > cluster.confidence:
            cluster.confidence = score
            cluster.match_reason = reason
            cluster.save(update_fields=["confidence", "match_reason", "updated_at"])
        return cluster, created


def cluster_story(story_hash, force=False):
    """Link one story to the best matching recent story, idempotently.

    No match leaves the story unclustered: a singleton event has no reader value
    and creating one per story would only grow the table.
    """
    if not getattr(settings, "EVENT_CLUSTERING_ENABLED", True):
        return {"status": "disabled", "story_hash": story_hash}

    story = MStory.objects.filter(story_hash=story_hash).first()
    if story is None:
        return {"status": "missing", "story_hash": story_hash}

    existing = EventClusterMember.objects.filter(story_hash=story_hash).first()
    if existing is not None and not force:
        MStory.objects.filter(pk=story.pk).update(cluster_checked=True)
        return {"status": "already_clustered", "cluster_id": existing.cluster_id}

    if force and existing is not None:
        cluster = existing.cluster
        existing.delete()
        if not cluster.members.exists():
            cluster.delete()

    best = None
    best_score = 0.0
    best_reason = {}
    for candidate in candidate_stories(story):
        accepted, score, reason = compare_titles(story.story_title, candidate.story_title)
        if accepted and score > best_score:
            best, best_score, best_reason = candidate, score, reason

    if best is None:
        MStory.objects.filter(pk=story.pk).update(cluster_checked=True)
        return {"status": "no_match", "story_hash": story_hash}

    cluster, created = _attach(story, best, best_score, best_reason)
    MStory.objects.filter(pk=story.pk).update(cluster_checked=True)
    return {
        "status": "clustered" if created else "already_clustered",
        "story_hash": story_hash,
        "cluster_id": cluster.pk,
        "matched_hash": best.story_hash,
        "score": best_score,
    }


def cluster_recent(hours=None, limit=None):
    hours = hours or int(getattr(settings, "EVENT_CLUSTERING_WINDOW_HOURS", 72))
    limit = limit or int(getattr(settings, "EVENT_CLUSTERING_BATCH", 300))
    since = timezone.now() - datetime.timedelta(hours=hours)
    stories = list(
        MStory.objects.filter(story_date__gte=since, cluster_checked=False)
        .only("story_hash", "story_title", "story_feed_id", "story_date")
        .order_by("-story_date")[:limit]
    )
    results = [cluster_story(story.story_hash) for story in stories]
    return {
        "checked": len(stories),
        "clustered": sum(1 for result in results if result["status"] == "clustered"),
        "no_match": sum(1 for result in results if result["status"] == "no_match"),
        "already": sum(1 for result in results if result["status"] == "already_clustered"),
    }
