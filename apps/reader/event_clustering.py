"""Lightweight event clustering: link reports of the same event, never merge them.

The implementation deliberately stays inside Postgres: a bounded time window, a
bounded candidate list, title normalisation, token overlap, and pg_trgm
similarity. There is no embedding service, no vector database, and no full-table
pairwise comparison. A story is only ever linked to another story; read state,
starred stories, subscriptions, and article bodies are untouched.

Version 2 adds cheap, explainable conflict checks (versions, dates, numbers,
event types, entities, locations) and an event-level consistency check before a
story joins an existing group. It still compares titles, not facts: a link means
"these headlines look like the same event", never "this claim is true".
"""

import datetime
import difflib
import html
import re
import unicodedata

from django.conf import settings
from django.contrib.postgres.search import TrigramSimilarity
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from apps.reader.models import EventCluster, EventClusterCorrection, EventClusterMember
from apps.rss_feeds.models import MStory

ALGORITHM_VERSION = "v2"
MAX_CONSISTENCY_MEMBERS = 8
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
    "lift": "release", "lifts": "releases", "lifted": "released",
    "acquire": "acquisition", "acquires": "acquisition", "acquired": "acquisition",
    "explode": "explosion", "explodes": "explosion", "exploded": "explosion",
}
PHRASE_SYNONYMS = (
    ("中国人民银行", "央行"),
    ("下调利率", "降息"),
    ("下调基准利率", "降息"),
    ("发生地震", "地震"),
)

# Explicit dates and product versions are the highest-value conflicts: two
# headlines about the same product line but different releases are usually
# different events, and a story dated 12 January is not the one dated 13 January.
DATE_PATTERNS = (
    re.compile(r"\b20\d{2}[-/.]\d{1,2}[-/.]\d{1,2}\b"),
    re.compile(r"\b\d{1,2}[-/.]\d{1,2}[-/.]20\d{2}\b"),
    re.compile(r"\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s+\d{1,2}(?:,\s*20\d{2})?\b"),
    re.compile(r"\d{1,2}月\d{1,2}日"),
    re.compile(r"\b20\d{2}\b"),
)
VERSION_RE = re.compile(r"\b(?:v(?:ersion)?\s*)?(\d+(?:\.\d+){1,3})\b")
PRODUCT_VERSION_RE = re.compile(
    r"\b(iphone|ipad|galaxy|pixel|gpt|gemini|claude|model|series|watch|ios|android|macos|windows)"
    r"\s*[- ]?(\d+(?:\.\d+){0,3})\b"
)
NUMBER_RE = re.compile(r"\b\d+(?:[.,]\d+)?\s*(?:%|percent|million|billion|万|亿|元|美元|人)?\b")
ENTITY_RE = re.compile(r"\b[A-Z][A-Za-z0-9&.'-]{1,}\b")
LATIN_LOCATION_RE = re.compile(r"\b(?:in|at|near|from|across|outside)\s+([a-z][a-z .'-]{2,30})")
CJK_LOCATION_RE = re.compile(r"([\u4e00-\u9fff]{2,6})(?:市|省|县|国|地区|州)")
ENTITY_STOPWORDS = {
    "the", "a", "an", "this", "that", "these", "those", "new", "how", "why",
    "what", "when", "where", "who", "after", "before", "update", "live",
    "breaking", "exclusive", "opinion", "analysis", "video", "photos",
}
KNOWN_LOCATIONS = {
    "日本", "中国", "美国", "英国", "法国", "德国", "印度", "俄罗斯", "乌克兰",
    "以色列", "伊朗", "韩国", "朝鲜", "澳大利亚", "加拿大", "巴西", "墨西哥",
    "台湾", "香港", "北京", "上海", "东京", "华盛顿", "伦敦", "巴黎", "柏林",
    "莫斯科", "基辅", "纽约", "加州", "欧洲", "亚洲", "非洲",
}
# Opposite outcomes are different events even when the rest of the headline is
# nearly identical. This is deliberately a small, explicit list: a broad
# antonym dictionary would reject legitimate follow-ups ("delayed" then
# "rescheduled") without an explainable reason.
CONFLICT_PAIRS = (
    ("delayed", "announced"),
    ("delayed", "held"),
    ("cuts", "raises"),
    ("cut", "raised"),
    ("approved", "rejected"),
    ("wins", "loses"),
    ("resigns", "returns"),
    ("opens", "closes"),
    ("expands", "shrinks"),
    ("review", "launch"),
    ("review", "release"),
)
EVENT_TYPE_WORDS = {
    "earthquake": {"earthquake", "quake", "地震", "余震"},
    "storm": {"storm", "hurricane", "typhoon", "cyclone", "flood", "台风", "飓风", "暴雨", "洪水"},
    "election": {"election", "vote", "poll", "选举", "大选", "投票"},
    "earnings": {"earnings", "revenue", "profit", "quarter", "财报", "营收", "利润"},
    "launch": {"release", "releases", "released", "announce", "announces", "announced", "unveil", "发布", "推出", "上市"},
    "recall": {"recall", "recalls", "recalled", "召回"},
    "acquisition": {"acquisition", "acquire", "acquires", "merger", "merge", "收购", "并购"},
    "lawsuit": {"lawsuit", "sue", "sues", "court", "诉讼", "起诉", "判决"},
    "rate": {"rate cut", "rate hike", "降息", "加息", "利率"},
    "price": {"price", "prices", "pricing", "cut prices", "涨价", "降价", "价格"},
    "factory": {"factory", "plant", "manufacturing", "工厂", "建厂", "生产线"},
}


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


def _versions(text):
    found = {match.group(1) for match in VERSION_RE.finditer(text)}
    for match in PRODUCT_VERSION_RE.finditer(text):
        found.add("%s-%s" % (match.group(1), match.group(2)))
    return found


def _dates(text):
    full = set()
    years = set()
    for pattern in DATE_PATTERNS:
        for match in pattern.finditer(text):
            value = match.group(0).strip()
            if re.fullmatch(r"20\d{2}", value):
                years.add(value)
            else:
                full.add(value)
    # A full date already carries its year; adding the bare year back would make
    # two different days look compatible through the shared "2026".
    return full or years


def _numbers(text):
    values = set()
    for match in NUMBER_RE.finditer(text):
        value = re.sub(r"\s+", "", match.group(0))
        # A bare year is handled by _dates; keeping it here would make every
        # "2026" headline conflict with every "2025" headline twice.
        if re.fullmatch(r"20\d{2}", value):
            continue
        values.add(value)
    return values


def _entities(raw_title):
    found = set()
    for word in ENTITY_RE.findall(raw_title or ""):
        key = word.lower().strip(".'-")
        if len(key) > 1 and key not in ENTITY_STOPWORDS:
            found.add(key)
    for match in CJK_LOCATION_RE.finditer(raw_title or ""):
        found.add(match.group(1))
    return found


def _locations(raw_title, normalized):
    found = set()
    for match in LATIN_LOCATION_RE.finditer(normalized):
        value = match.group(1).strip(" .'-")
        if value:
            found.add(value)
    for name in KNOWN_LOCATIONS:
        if name in (raw_title or ""):
            found.add(name)
    return found


def _event_types(normalized):
    found = set()
    for name, words in EVENT_TYPE_WORDS.items():
        if any(word in normalized for word in words):
            found.add(name)
    return found


def _features(raw_title):
    normalized = normalize_title(raw_title)
    return {
        "versions": _versions(normalized),
        "dates": _dates(normalized),
        "numbers": _numbers(normalized),
        "entities": _entities(raw_title),
        "locations": _locations(raw_title, normalized),
        "event_types": _event_types(normalized),
    }


def _conflict(left_raw, right_raw, jaccard):
    left = _features(left_raw)
    right = _features(right_raw)
    for name in ("versions", "dates", "event_types", "locations", "entities"):
        a, b = left[name], right[name]
        if not a or not b or a & b:
            continue
        # A shared sentence subject is common; a wholly disjoint entity set with
        # otherwise similar wording is the dangerous case (OpenAI vs Google).
        if name == "entities" and jaccard >= 0.6:
            continue
        return {
            "reason": "conflict:%s" % name,
            "conflict": name,
            "left": sorted(a)[:6],
            "right": sorted(b)[:6],
        }
    left_words = set(normalize_title(left_raw).split())
    right_words = set(normalize_title(right_raw).split())
    for first, second in CONFLICT_PAIRS:
        if (first in left_words and second in right_words) or (second in left_words and first in right_words):
            return {
                "reason": "conflict:status",
                "conflict": "status",
                "left": [first if first in left_words else second],
                "right": [second if second in right_words else first],
            }
    if left["numbers"] and right["numbers"] and not (left["numbers"] & right["numbers"]) and jaccard < 0.5:
        # Updated casualty counts or prices are legitimate follow-ups, so only
        # reject when the rest of the headline is also not strongly overlapping.
        return {
            "reason": "conflict:numbers",
            "conflict": "numbers",
            "left": sorted(left["numbers"])[:6],
            "right": sorted(right["numbers"])[:6],
        }
    return None


def compare_titles(left, right):
    """Return (accepted, score, reason) for two titles.

    The score is intentionally explainable: token Jaccard, sequence ratio, and
    containment of the shorter title. A high sequence ratio alone is enough for
    near-identical headlines; otherwise both token overlap and sequence ratio
    have to agree. A hard conflict (different version, date, event type, entity
    set, or location) rejects an otherwise similar pair.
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

    details = {
        "jaccard": round(jaccard, 4),
        "containment": round(containment, 4),
        "ratio": round(ratio, 4),
        "tokens": sorted(ta & tb)[:12],
    }
    conflict = _conflict(left, right, jaccard)
    if conflict:
        details.update(conflict)
        details["reason"] = conflict["reason"]
        return False, round(score, 4), details
    details["reason"] = reason or "below-threshold"
    return accepted, round(score, 4), details


def candidate_stories(story, hours=None, limit=None):
    hours = hours or int(getattr(settings, "EVENT_CLUSTERING_WINDOW_HOURS", 72))
    limit = limit or int(getattr(settings, "EVENT_CLUSTERING_CANDIDATES", 200))
    since = timezone.now() - datetime.timedelta(hours=hours)
    title = story.story_title or ""
    if not normalize_title(title):
        return []
    queryset = (
        MStory.objects.filter(story_date__gte=since, story_feed_id__isnull=False)
        .exclude(story_feed_id=story.story_feed_id)
        .exclude(story_hash=story.story_hash)
        .exclude(story_title__isnull=True)
        .exclude(story_title="")
    )
    queryset = queryset.annotate(title_similarity=TrigramSimilarity("story_title", title)).filter(
        title_similarity__gte=0.2
    )
    # Only the fields the comparison needs. Loading story_content for 200 rows
    # would make the candidate stage much more expensive than the comparison.
    return list(
        queryset.only("story_hash", "story_title", "story_feed_id", "story_date").order_by(
            "-title_similarity", "-story_date"
        )[:limit]
    )


def _repair_cluster(cluster):
    """Keep a cluster's representative a real member, or delete an empty cluster."""
    first = cluster.members.order_by("added_at").only("story_hash").first()
    if first is None:
        cluster.delete()
        return None
    if not cluster.members.filter(story_hash=cluster.representative_story_hash).exists():
        cluster.representative_story_hash = first.story_hash
        cluster.save(update_fields=["representative_story_hash", "updated_at"])
    return cluster


def _cluster_conflict(story, cluster):
    """Reject a join that would transitively merge two conflicting events.

    Comparing only the best local candidate can merge A-B and B-C when A and C
    are clearly different. A bounded check against the representative and up to
    MAX_CONSISTENCY_MEMBERS members catches that without an unbounded pairwise
    scan.
    """
    hashes = list(
        cluster.members.order_by("added_at").values_list("story_hash", flat=True)[:MAX_CONSISTENCY_MEMBERS]
    )
    if not hashes:
        return None
    stories = {
        item.story_hash: item
        for item in MStory.objects.filter(story_hash__in=hashes).only("story_hash", "story_title")
    }
    for story_hash in hashes:
        other = stories.get(story_hash)
        if other is None or other.story_hash == story.story_hash:
            continue
        _, _, reason = compare_titles(story.story_title, other.story_title)
        if str(reason.get("reason", "")).startswith("conflict:"):
            return reason
    return None


def _member_row(story_hash):
    return EventClusterMember.objects.filter(story_hash=story_hash).select_related("cluster").first()


def _ensure_member(story_hash, feed_id, cluster, score, reason):
    """Create one membership, tolerating a concurrent winner.

    ``get_or_create`` is not enough under READ COMMITTED: two workers can both
    miss the row, then one INSERT wins the unique constraint and the other raises
    IntegrityError. The loser must re-read and return the winner's cluster; it
    must not move the story to a different cluster or retry blindly.
    """
    member = _member_row(story_hash)
    if member is not None:
        return member, False
    try:
        with transaction.atomic():
            member = EventClusterMember.objects.create(
                story_hash=story_hash,
                cluster=cluster,
                story_feed_id=feed_id,
                similarity=score,
                match_reason=reason,
            )
            return member, True
    except IntegrityError:
        member = _member_row(story_hash)
        if member is None:
            raise
        return member, False


def _attach(story, best, score, reason):
    with transaction.atomic():
        member = _member_row(best.story_hash)
        if member is not None:
            cluster = member.cluster
        else:
            try:
                with transaction.atomic():
                    cluster, _ = EventCluster.objects.get_or_create(
                        representative_story_hash=best.story_hash,
                        defaults={
                            "algorithm_version": ALGORITHM_VERSION,
                            "confidence": score,
                            "match_reason": reason,
                        },
                    )
            except IntegrityError:
                cluster = EventCluster.objects.get(representative_story_hash=best.story_hash)
            representative, _ = _ensure_member(
                best.story_hash, best.story_feed_id, cluster, score, reason
            )
            cluster = representative.cluster
        member, created = _ensure_member(
            story.story_hash, story.story_feed_id, cluster, score, reason
        )
        # A concurrent worker may already have attached this story to another
        # cluster. Keep that membership: moving it here would silently change the
        # event a reader sees, and the unique constraint is the source of truth.
        if member.cluster_id != cluster.pk:
            return member.cluster, False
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
    if story.story_feed_id is None:
        # A story row without a feed cannot be attributed to a source, and the
        # member table requires a non-null feed id. Leave it unclustered rather
        # than failing the whole batch.
        MStory.objects.filter(pk=story.pk).update(cluster_checked=True)
        return {"status": "missing_feed", "story_hash": story_hash}

    existing = EventClusterMember.objects.filter(story_hash=story_hash).first()
    if existing is not None and not force:
        MStory.objects.filter(pk=story.pk).update(cluster_checked=True)
        return {"status": "already_clustered", "cluster_id": existing.cluster_id}

    if force and existing is not None:
        cluster = existing.cluster
        existing.delete()
        _repair_cluster(cluster)

    candidates = candidate_stories(story)
    candidate_hashes = [candidate.story_hash for candidate in candidates]
    memberships = {
        member.story_hash: member
        for member in EventClusterMember.objects.filter(story_hash__in=candidate_hashes).select_related("cluster")
    }

    best = None
    best_score = 0.0
    best_reason = {}
    for candidate in candidates:
        accepted, score, reason = compare_titles(story.story_title, candidate.story_title)
        if not accepted:
            continue
        member = memberships.get(candidate.story_hash)
        if member is not None:
            conflict = _cluster_conflict(story, member.cluster)
            if conflict is not None:
                continue
        if score > best_score:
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


def cleanup_orphans(hours=None):
    """Remove links whose story no longer exists, bounded to the active window."""
    hours = hours or int(getattr(settings, "EVENT_CLUSTERING_WINDOW_HOURS", 72))
    since = timezone.now() - datetime.timedelta(hours=hours)
    members = list(
        EventClusterMember.objects.filter(added_at__gte=since).only("id", "story_hash", "cluster_id")
    )
    if not members:
        return {"checked": 0, "removed": 0}
    hashes = [member.story_hash for member in members]
    existing = set(MStory.objects.filter(story_hash__in=hashes).values_list("story_hash", flat=True))
    removed = 0
    touched = set()
    for member in members:
        if member.story_hash in existing:
            continue
        touched.add(member.cluster_id)
        member.delete()
        removed += 1
    for cluster_id in touched:
        cluster = EventCluster.objects.filter(pk=cluster_id).first()
        if cluster is not None:
            _repair_cluster(cluster)
    return {"checked": len(members), "removed": removed}


def on_story_title_changed(story_hash):
    """Drop a stale link and mark the story for re-clustering after a title edit."""
    member = EventClusterMember.objects.filter(story_hash=story_hash).select_related("cluster").first()
    if member is not None:
        cluster = member.cluster
        member.delete()
        _repair_cluster(cluster)
    MStory.objects.filter(story_hash=story_hash).update(cluster_checked=False)


def on_story_deleted(story_hash):
    """Remove a deleted story from its cluster and repair the representative."""
    member = EventClusterMember.objects.filter(story_hash=story_hash).select_related("cluster").first()
    if member is None:
        return
    cluster = member.cluster
    member.delete()
    _repair_cluster(cluster)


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
    cleaned = cleanup_orphans(hours=hours)
    return {
        "checked": len(stories),
        "clustered": sum(1 for result in results if result["status"] == "clustered"),
        "no_match": sum(1 for result in results if result["status"] == "no_match"),
        "already": sum(1 for result in results if result["status"] == "already_clustered"),
        "orphans_removed": cleaned["removed"],
    }


def corrections_for(user, cluster):
    """Return the user's exclusions and preferred representative for one cluster."""
    corrections = EventClusterCorrection.objects.filter(
        Q(user=user), Q(cluster=cluster) | Q(cluster__isnull=True)
    )
    excluded = {item.story_hash for item in corrections if item.action == EventClusterCorrection.ACTION_EXCLUDE}
    preferred = next(
        (
            item.story_hash
            for item in corrections
            if item.action == EventClusterCorrection.ACTION_REPRESENTATIVE
        ),
        None,
    )
    return excluded, preferred
