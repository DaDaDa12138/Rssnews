"""Owner-scoped unified search across readable stories and personal annotations.

The reader already has a PostgreSQL substring search for feed stories and a
small saved-story table with notes, highlights and tags.  This module joins the
two result sets for the search workspace without copying content, adding a
vector store, or calling an AI provider.
"""

from __future__ import annotations

import datetime
import html
import re
import time
import zlib

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.db.models import Case, IntegerField, Q, Value, When
from django.shortcuts import render
from django.utils.html import strip_tags
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_GET

from ._base import *  # noqa: F401,F403
from .starred import _normalize_highlight
from apps.reader.ai_language import guess_language
from apps.reader.models import SavedSearch, StoryTag, UserSubscription
from apps.rss_feeds.models import Feed, MStarredStory, MStory, normalize_search_text
from .saved_searches import serialize_search

SEARCH_SCOPES = ("all", "articles", "saved", "notes")
MAX_QUERY = 200
MAX_TERMS = 8
MAX_ARTICLES = 120
MAX_SAVED_CANDIDATES = 200
MAX_PAGE_SIZE = 20
SNIPPET_CHARS = 220


@login_required
@ensure_csrf_cookie
def unified_search_page(request):
    show_topics = request.GET.get("topics") == "1"
    topics = []
    if show_topics:
        rows = list(
            SavedSearch.objects.filter(
                user=request.user, kind=SavedSearch.KIND_TOPIC, active=True
            ).order_by("name")[:8]
        )
        topics = [serialize_search(topic, user=request.user, with_new=True) for topic in rows]
    return render(
        request,
        "reader/search_workspace.xhtml",
        {"show_topics": show_topics, "topics": topics},
    )


def _terms(raw):
    """Return bounded plain-text terms, keeping quoted phrases together."""
    raw = (raw or "").strip()[:MAX_QUERY]
    terms = []
    for match in re.finditer(r'"([^"]+)"|(\S+)', raw):
        term = normalize_search_text(match.group(1) or match.group(2) or "")[:80]
        if term and term not in terms:
            terms.append(term)
        if len(terms) >= MAX_TERMS:
            break
    return terms


def _date_bounds(request):
    def parse(value, end=False):
        value = (value or "").strip()
        if not value:
            return None
        try:
            day = datetime.datetime.strptime(value, "%Y-%m-%d").date()
        except ValueError:
            return None
        if end:
            day += datetime.timedelta(days=1)
        return datetime.datetime.combine(day, datetime.time.min)

    return parse(request.GET.get("date_from")), parse(request.GET.get("date_to", ""), end=True)


def _feed_titles(ids):
    ids = {int(i) for i in ids if i}
    if not ids:
        return {}
    return dict(Feed.objects.filter(pk__in=ids).values_list("pk", "feed_title"))


def _norm_space(value):
    return re.sub(r"\s+", " ", value or "").strip()


def _norm_search(value):
    return normalize_search_text(value)


def _plain_content(row):
    """Plain text for a saved story; saved rows store zlib-compressed HTML."""
    content = row.story_content or ""
    if row.story_content_z:
        try:
            content = zlib.decompress(bytes(row.story_content_z)).decode("utf-8", "replace")
        except (TypeError, ValueError, zlib.error):
            content = ""
    if not content:
        return ""
    return _norm_space(html.unescape(strip_tags(content)))


def _find_snippet(text, terms, limit=SNIPPET_CHARS):
    text = _norm_space(text)
    if not text:
        return ""
    lowered = text.lower()
    positions = [lowered.find(term.lower()) for term in terms if term and lowered.find(term.lower()) >= 0]
    if not positions:
        return text[:limit] + ("…" if len(text) > limit else "")
    pos = min(positions)
    start = max(0, pos - 80)
    end = min(len(text), pos + limit - 80)
    prefix = "…" if start else ""
    suffix = "…" if end < len(text) else ""
    return prefix + text[start:end].strip() + suffix


def _contains_all(haystack, terms):
    lowered = (haystack or "").lower()
    return all(term.lower() in lowered for term in terms)


def _highlight_status(highlight, story_text):
    """Classify a saved quote without ever inventing a destination position.

    ``anchored`` means the exact quote can be found once, or has a unique
    prefix/suffix context.  ``orphaned`` means the reader changed before the
    quoted passage.  ``ambiguous`` means more than one occurrence remains and
    the stored context cannot choose the original one.
    """
    quote = (highlight.get("quote") or "").strip()
    if not quote:
        return "orphaned"
    representation = (highlight.get("representation") or "").strip().lower()
    if representation and representation != "original":
        return "translated"
    text = story_text or ""
    positions = []
    start = 0
    while True:
        pos = text.find(quote, start)
        if pos < 0:
            break
        positions.append(pos)
        start = pos + max(1, len(quote))
        if len(positions) > 4:
            break
    if not positions:
        return "orphaned"
    if len(positions) == 1:
        return "anchored"
    prefix = highlight.get("prefix") or ""
    suffix = highlight.get("suffix") or ""
    if prefix or suffix:
        matches = 0
        for pos in positions:
            before = text[max(0, pos - len(prefix)):pos] if prefix else ""
            after = text[pos + len(quote):pos + len(quote) + len(suffix)] if suffix else ""
            if (not prefix or before.endswith(prefix)) and (not suffix or after.startswith(suffix)):
                matches += 1
        if matches == 1:
            return "anchored"
    return "ambiguous"


def _language(title, text):
    return guess_language((title or "") + " " + (text or "")) or ""


def _score(text, terms, weight):
    if not text or not terms:
        return 0
    lowered = text.lower()
    return sum(weight * lowered.count(term.lower()) for term in terms)


def _saved_tags(row, tags_by_hash):
    tags = set(tags_by_hash.get(row.story_hash) or [])
    tags.update(tag for tag in (row.user_tags or []) if isinstance(tag, str) and tag)
    return sorted(tags)


def _saved_evidence(row, terms, story_text, extra_tags=None):
    """Evidence for one saved article, separated into readable match kinds."""
    evidence = []
    if terms:
        title = _norm_search(row.story_title)
        if any(term.lower() in title for term in terms):
            evidence.append({"field": "title", "label": "Title", "text": row.story_title or ""})
        for highlight in (_normalize_highlight(item) for item in (row.highlights or [])):
            quote = highlight.get("quote") or ""
            if any(term.lower() in _norm_search(quote) for term in terms):
                evidence.append({
                    "field": "highlight",
                    "label": "Highlight",
                    "text": _find_snippet(quote, terms, 180),
                    "highlight_id": highlight.get("id") or "",
                    "anchor_status": _highlight_status(highlight, story_text),
                })
            note = highlight.get("note") or ""
            if note and any(term.lower() in _norm_search(note) for term in terms):
                evidence.append({
                    "field": "highlight_note",
                    "label": "My highlight note",
                    "text": _find_snippet(note, terms, 180),
                    "highlight_id": highlight.get("id") or "",
                    "anchor_status": _highlight_status(highlight, story_text),
                })
        if row.user_notes and any(term.lower() in _norm_search(row.user_notes) for term in terms):
            evidence.append({
                "field": "note",
                "label": "My note",
                "text": _find_snippet(row.user_notes, terms, 180),
            })
        if any(term.lower() in _norm_search(story_text) for term in terms):
            evidence.append({"field": "body", "label": "Article text", "text": _find_snippet(story_text, terms)})
        tags = sorted(set([tag for tag in (row.user_tags or []) if isinstance(tag, str)] + list(extra_tags or [])))
        if tags and any(term.lower() in _norm_search(" ".join(tags)) for term in terms):
            evidence.append({"field": "tag", "label": "Tag", "text": ", ".join(tags)})
    # Keep match kinds in priority order and cap the payload per article.
    order = {"note": 0, "highlight_note": 1, "highlight": 2, "title": 3, "body": 4, "tag": 5}
    evidence.sort(key=lambda item: order.get(item["field"], 9))
    return evidence[:4]


def _saved_result(row, terms, feed_titles, tags_by_hash, story_text, evidence=None):
    highlights = [_normalize_highlight(item) for item in (row.highlights or [])]
    if evidence is None:
        evidence = _saved_evidence(row, terms, story_text, tags_by_hash.get(row.story_hash))
    return {
        "story_hash": row.story_hash,
        "title": row.story_title or "",
        "permalink": row.story_permalink or "",
        "source": feed_titles.get(row.story_feed_id, ""),
        "feed_id": row.story_feed_id,
        "date": row.story_date.isoformat() if row.story_date else (row.starred_date.isoformat() if row.starred_date else ""),
        "language": _language(row.story_title, story_text),
        "starred_date": row.starred_date.isoformat() if row.starred_date else "",
        "saved": True,
        "tags": _saved_tags(row, tags_by_hash),
        "highlights": highlights[:8],
        "highlight_count": len(highlights),
        "notes": row.user_notes or "",
        "evidence": evidence,
        "score": sum(_score(item["text"], terms, 4 if item["field"] in ("note", "highlight", "highlight_note") else 2) for item in evidence),
    }


def _mark_articles(rows, terms, saved_by_hash, feed_titles, tags_by_hash):
    results = []
    for row in rows:
        saved = saved_by_hash.get(row.story_hash)
        text = row.story_text or ""
        title = row.story_title or ""
        score = _score(title, terms, 6) + _score(text, terms, 2)
        evidence = []
        if terms and any(term.lower() in title.lower() for term in terms):
            evidence.append({"field": "title", "label": "Title", "text": title})
        if terms and any(term.lower() in text.lower() for term in terms):
            evidence.append({"field": "body", "label": "Article text", "text": _find_snippet(text, terms)})
        if saved:
            saved_evidence = _saved_evidence(saved, terms, text, tags_by_hash.get(saved.story_hash))
            evidence.extend(saved_evidence)
            saved_tags = _saved_tags(saved, tags_by_hash)
            saved_highlights = [_normalize_highlight(item) for item in (saved.highlights or [])]
            score += sum(_score(item["text"], terms, 4 if item["field"] in ("note", "highlight", "highlight_note") else 2) for item in saved_evidence)
        else:
            saved_tags = []
            saved_highlights = []
        # preserve first-seen order while avoiding duplicate kinds for the same article
        seen = set()
        unique_evidence = []
        for item in evidence:
            key = (item.get("field"), item.get("text"), item.get("highlight_id"))
            if key not in seen:
                seen.add(key)
                unique_evidence.append(item)
        results.append({
            "story_hash": row.story_hash,
            "title": title,
            "permalink": row.story_permalink or "",
            "source": feed_titles.get(row.story_feed_id, ""),
            "feed_id": row.story_feed_id,
            "date": row.story_date.isoformat() if row.story_date else "",
            "language": _language(title, text),
            "saved": bool(saved),
            "tags": saved_tags,
            "highlights": saved_highlights[:8],
            "highlight_count": len(saved_highlights),
            "notes": (saved.user_notes if saved else "") or "",
            "evidence": unique_evidence[:4],
            "score": score,
            "saved_sort_date": saved.starred_date.isoformat() if saved and saved.starred_date else "",
        })
    return results


def _parse_int(value, default=None):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


@require_GET
@ratelimit(minutes=5, requests=120, use_path=True)
@ajax_login_required
@json.json_view
def unified_search(request):
    user = get_user(request)
    started = time.monotonic()
    raw_query = (request.GET.get("q") or "").strip()[:MAX_QUERY]
    terms = _terms(raw_query)
    scope = (request.GET.get("scope") or "all").strip().lower()
    if scope not in SEARCH_SCOPES:
        scope = "all"
    sort = (request.GET.get("sort") or "relevance").strip().lower()
    if sort not in ("relevance", "recent"):
        sort = "relevance"
    page = max(1, _parse_int(request.GET.get("page"), 1) or 1)
    page_size = max(1, min(MAX_PAGE_SIZE, _parse_int(request.GET.get("page_size"), 20) or 20))
    source = _parse_int(request.GET.get("source"))
    date_from, date_to = _date_bounds(request)
    tag = StoryTag.normalize(request.GET.get("tag") or "")
    hashes = []
    for value in (request.GET.get("hashes") or "").split(","):
        value = value.strip()
        if value and len(value) <= 80 and value not in hashes:
            hashes.append(value)
        if len(hashes) >= 20:
            break
    bounded = False

    tag_rows = list(StoryTag.objects.filter(user_id=user.pk).values_list("story_hash", "tag"))
    tags_by_hash = {}
    for story_hash, row_tag in tag_rows:
        tags_by_hash.setdefault(story_hash, []).append(row_tag)
    tagged_hashes = None
    story_tag_hashes = set()
    if tag:
        story_tag_hashes = {story_hash for story_hash, values in tags_by_hash.items() if tag in values}
        tagged_hashes = set(story_tag_hashes)
        tagged_hashes.update(
            MStarredStory.objects.filter(
                user_id=user.pk, search_tags__contains=[tag]
            ).values_list("story_hash", flat=True)
        )

    titles = {}
    articles = []
    saved_rows = []
    saved_by_hash = {}

    if scope in ("all", "articles"):
        feed_ids = set(UserSubscription.objects.filter(user_id=user.pk).values_list("feed_id", flat=True))
        if source:
            feed_ids = {source} if source in feed_ids else set()
        qs = MStory.objects.filter(story_feed_id__in=feed_ids or [-1])
        if hashes:
            qs = qs.filter(story_hash__in=hashes)
        if date_from:
            qs = qs.filter(story_date__gte=date_from)
        if date_to:
            qs = qs.filter(story_date__lt=date_to)
        if tagged_hashes is not None:
            if tagged_hashes:
                qs = qs.filter(story_hash__in=tagged_hashes)
            else:
                qs = qs.none()
        for term in terms:
            qs = qs.filter(Q(story_title__icontains=term) | Q(story_text__icontains=term))
        # Bounded candidate window; exact result totals are deliberately not claimed.
        rows = list(qs.order_by("-story_date").only(
            "story_hash", "story_title", "story_text", "story_feed_id", "story_date", "story_permalink"
        )[:MAX_ARTICLES + 1])
        if len(rows) > MAX_ARTICLES:
            bounded = True
            rows = rows[:MAX_ARTICLES]
        articles = rows

    saved_total = None
    saved_offset = 0
    if scope in ("all", "saved", "notes"):
        qs = MStarredStory.objects.filter(user_id=user.pk)
        if hashes:
            qs = qs.filter(story_hash__in=hashes)
        if source:
            qs = qs.filter(story_feed_id=source)
        if date_from:
            qs = qs.filter(story_date__gte=date_from)
        if date_to:
            qs = qs.filter(story_date__lt=date_to)
        if tag:
            # Owner-scoped exact tag match.  search_tags is the normalized
            # JSON list derived by save(); StoryTag preserves tags added to a
            # saved story without rewriting the row.
            qs = qs.filter(
                Q(search_tags__contains=[tag])
                | Q(story_hash__in=story_tag_hashes)
            )
        if scope == "notes":
            qs = qs.filter(
                Q(user_notes__isnull=False) & ~Q(user_notes="")
                | ~Q(highlights=[])
            )
        # One precomputed predicate covers compressed bodies, titles, notes,
        # highlights and tags.  Matching, counting, ordering and paging all use
        # the same rows, so post-query evidence filtering cannot remove a row
        # after the count or page was taken.
        if scope == "notes":
            for term in terms:
                qs = qs.filter(search_notes__icontains=term)
        else:
            for term in terms:
                qs = qs.filter(search_text__icontains=term)
        relevance = Value(0, output_field=IntegerField())
        for term in terms:
            if scope == "notes":
                relevance = relevance + Case(
                    When(search_notes__icontains=term, then=Value(4)),
                    default=Value(0), output_field=IntegerField(),
                )
            else:
                relevance = relevance + Case(
                    When(story_title__icontains=term, then=Value(2)),
                    default=Value(0), output_field=IntegerField(),
                )
                relevance = relevance + Case(
                    When(search_text__icontains=term, then=Value(2)),
                    default=Value(0), output_field=IntegerField(),
                )
                relevance = relevance + Case(
                    When(user_notes__icontains=term, then=Value(4)),
                    default=Value(0), output_field=IntegerField(),
                )
        qs = qs.annotate(_relevance=relevance)

        # Stable ordering with a unique tie-breaker.  Saved-only searches are
        # paginated in SQL with an exact count; the mixed scope keeps a bounded
        # candidate window and labels itself bounded.
        if sort == "relevance":
            saved_qs = qs.order_by("-_relevance", "-starred_date", "-id")
        else:
            saved_qs = qs.order_by("-starred_date", "-id")
        if scope in ("saved", "notes"):
            saved_total = saved_qs.count()
            saved_offset = (page - 1) * page_size
            saved_rows = list(saved_qs[saved_offset:saved_offset + page_size])
        else:
            saved_rows = list(saved_qs[:MAX_SAVED_CANDIDATES + 1])
            if len(saved_rows) > MAX_SAVED_CANDIDATES:
                bounded = True
                saved_rows = saved_rows[:MAX_SAVED_CANDIDATES]

    # Load saved metadata for article results even when the saved scope is not active.
    saved_lookup_hashes = [row.story_hash for row in articles]
    if saved_lookup_hashes:
        for row in MStarredStory.objects.filter(user_id=user.pk, story_hash__in=saved_lookup_hashes):
            saved_by_hash[row.story_hash] = row

    all_feed_ids = {row.story_feed_id for row in articles} | {row.story_feed_id for row in saved_rows} | set(UserSubscription.objects.filter(user_id=user.pk).values_list("feed_id", flat=True))
    titles = _feed_titles(all_feed_ids)

    saved_results = []
    for row in saved_rows:
        text = _plain_content(row)
        if row.highlights or row.user_notes:
            text_for_status = text
        else:
            text_for_status = text
        evidence = _saved_evidence(row, terms, text_for_status, tags_by_hash.get(row.story_hash)) if terms else []
        # SQL matched search_text/search_notes; never drop a row after the
        # count and page were taken.  Evidence may be empty for unusual
        # Unicode/HTML input, but the row and count still agree.
        saved_results.append((row, text, evidence))

    saved_by_hash = {row.story_hash: row for row in saved_rows} | saved_by_hash
    saved_only = scope in ("saved", "notes")

    if saved_only:
        results = [
            _saved_result(row, terms, titles, tags_by_hash, text, evidence)
            for row, text, evidence in saved_results
        ]
        total_candidates = saved_total if saved_total is not None else len(results)
        start = saved_offset
        page_results = results
    else:
        results = _mark_articles(articles, terms, saved_by_hash, titles, tags_by_hash)
        results_by_hash = {item["story_hash"]: item for item in results}
        for row, text, evidence in saved_results:
            if row.story_hash in results_by_hash:
                item = results_by_hash[row.story_hash]
                item["saved"] = True
                if evidence:
                    seen = {(e.get("field"), e.get("text"), e.get("highlight_id")) for e in item["evidence"]}
                    for e in evidence:
                        key = (e.get("field"), e.get("text"), e.get("highlight_id"))
                        if key not in seen:
                            item["evidence"].append(e)
                    item["evidence"] = item["evidence"][:4]
                item["tags"] = _saved_tags(row, tags_by_hash)
                item["highlights"] = [_normalize_highlight(h) for h in (row.highlights or [])][:8]
                item["highlight_count"] = len(row.highlights or [])
                item["notes"] = row.user_notes or ""
                item["score"] = max(item.get("score", 0), sum(_score(e["text"], terms, 4) for e in evidence))
                continue
            item = _saved_result(row, terms, titles, tags_by_hash, text, evidence)
            results_by_hash[row.story_hash] = item
            results.append(item)
            saved_by_hash[row.story_hash] = row

        for item in results:
            item["_sort_date"] = item.get("date") or item.get("starred_date") or ""
            item["_score"] = item.get("score", 0)
        if sort == "recent":
            results.sort(key=lambda item: (item.get("_sort_date") or "", item.get("_score", 0)), reverse=True)
        else:
            results.sort(key=lambda item: (item.get("_score", 0), item.get("_sort_date") or ""), reverse=True)

        total_candidates = len(results)
        start = (page - 1) * page_size
        page_results = results[start:start + page_size]
        for item in results:
            item.pop("_sort_date", None)
            item.pop("_score", None)

    page_hashes = [item["story_hash"] for item in page_results]
    subscribed_feeds = set(UserSubscription.objects.filter(user_id=user.pk).values_list("feed_id", flat=True))
    unread_hashes = set(UserSubscription.unread_story_hashes_for_story_hashes(user.pk, page_hashes)) if page_hashes else set()
    for item in page_results:
        if item.get("feed_id") in subscribed_feeds:
            item["read"] = item["story_hash"] not in unread_hashes
            item["read_state"] = "read" if item["read"] else "unread"
            item["in_library"] = True
        else:
            item["read"] = None
            item["read_state"] = "unknown"
            item["in_library"] = False
        item["starred"] = bool(item.get("saved"))

    # Filter choices are owner-scoped and intentionally small.
    all_saved_feeds = set(MStarredStory.objects.filter(user_id=user.pk).values_list("story_feed_id", flat=True))
    source_ids = set(UserSubscription.objects.filter(user_id=user.pk).values_list("feed_id", flat=True)) | all_saved_feeds
    source_titles = _feed_titles(source_ids)
    sources = [{"id": feed_id, "title": source_titles.get(feed_id, str(feed_id))} for feed_id in sorted(source_ids) if feed_id]
    tag_counts = {}
    for story_hash, row_tag in tag_rows:
        tag_counts.setdefault(row_tag, set()).add(story_hash)
    for story_hash, user_tags in MStarredStory.objects.filter(user_id=user.pk).values_list("story_hash", "user_tags"):
        for user_tag in (user_tags or []):
            if isinstance(user_tag, str) and user_tag:
                tag_counts.setdefault(user_tag, set()).add(story_hash)
    tags = [
        {"tag": name, "count": len(hashes)}
        for name, hashes in sorted(tag_counts.items(), key=lambda item: (-len(item[1]), item[0].lower()))
    ]
    if tag and not any(row["tag"] == tag for row in tags):
        tags.append({"tag": tag, "count": 0})

    return {
        "code": 1,
        "query": raw_query,
        "terms": terms,
        "scope": scope,
        "sort": sort,
        "page": page,
        "page_size": page_size,
        "shown": len(page_results),
        "candidate_count": total_candidates,
        "bounded": bounded,
        "total_is_bounded": not saved_only,
        "has_more": (saved_offset + len(page_results) < total_candidates) if saved_only else (start + page_size < total_candidates),
        "results": page_results,
        "sources": sources,
        "tags": tags,
        "filters": {"source": source, "date_from": request.GET.get("date_from", ""), "date_to": request.GET.get("date_to", ""), "tag": tag, "hashes": hashes},
        "took_ms": int((time.monotonic() - started) * 1000),
        "ai_calls": 0,
    }
