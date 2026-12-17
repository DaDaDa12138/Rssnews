"""Owner-scoped personal archive export for R23.

The exporter deliberately reads only rows the requesting reader can already see:
their saved stories, stories in their active subscriptions, and their own AI
digests.  Private material (notes, highlights, personal tags, and research
answers whose provenance may include notes) is excluded unless the caller
explicitly opts in.  Everything is rendered locally; no AI provider is called.
"""

from __future__ import annotations

import hashlib
import html
import io
import ipaddress
import json
import re
import secrets
import zipfile
import zlib
from datetime import datetime
from urllib.parse import quote, urlparse

from django.core.cache import cache
from django.db.models import Q
from django.utils import timezone
from django.utils.html import strip_tags
from django.utils.translation import gettext

from apps.reader.models import AIDigest, StoryTag, UserSubscription
from apps.rss_feeds.models import Feed, MStarredStory, MStory

MAX_ARCHIVE_ITEMS = 100
MAX_MARKDOWN_CHARS = 60000
MAX_EXCERPT_CHARS = 1200
SNAPSHOT_TTL = 900
SNAPSHOT_PREFIX = "r23:archive:snapshot:"
MAX_HASH_LENGTH = 80


class ArchiveError(Exception):
    pass


def bool_arg(value):
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in ("1", "true", "yes", "on")


def parse_hashes(raw):
    values = []
    if isinstance(raw, (list, tuple)):
        raw = ",".join(str(item) for item in raw)
    for value in str(raw or "").split(","):
        value = value.strip()[:MAX_HASH_LENGTH]
        if value and value not in values:
            values.append(value)
        if len(values) >= MAX_ARCHIVE_ITEMS:
            break
    return values


def _iso(value):
    if not value:
        return ""
    try:
        return value.isoformat()
    except AttributeError:
        return str(value)


def _one_line(value, limit=None):
    text = str(value or "").replace("\x00", " ")
    text = re.sub(r"(?is)<(script|style).*?</\1>", " ", text)
    text = strip_tags(text)
    text = html.unescape(text)
    text = re.sub(r"\s+", " ", text).strip()
    if limit and len(text) > limit:
        text = text[:limit] + "…"
    return text


def _clean_lines(value, limit=MAX_MARKDOWN_CHARS):
    text = str(value or "").replace("\x00", " ")
    text = re.sub(r"(?is)<(script|style).*?</\1>", " ", text)
    text = strip_tags(text)
    text = html.unescape(text)
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    text = "\n".join(lines).strip()
    if len(text) > limit:
        text = text[:limit] + "\n\n…"
    return text


def _md_text(value, limit=None):
    return html.escape(_one_line(value, limit=limit), quote=False)


def _md_label(value):
    return _md_text(value).replace("[", "\\[").replace("]", "\\]")


def _safe_url(value):
    value = str(value or "").strip()
    if not value:
        return ""
    try:
        parsed = urlparse(value)
    except ValueError:
        return ""
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return ""
    if parsed.username or parsed.password:
        return ""
    host = (parsed.hostname or "").lower()
    if not host:
        return ""
    if host in ("localhost", "localhost.localdomain") or host.endswith((".local", ".internal")):
        return ""
    try:
        address = ipaddress.ip_address(host)
        if address.is_private or address.is_loopback or address.is_link_local or address.is_reserved:
            return ""
    except ValueError:
        pass
    return value


def _md_link(title, url):
    url = _safe_url(url)
    if url:
        return "[%s](%s)" % (_md_label(title), url)
    return "%s (link unavailable)" % _md_label(title)


def _sanitize_markdown(value, limit=MAX_MARKDOWN_CHARS):
    """Keep plain Markdown text, but never raw HTML, images or unsafe links."""
    text = str(value or "").replace("\x00", " ")
    text = re.sub(r"(?is)<(script|style).*?</\1>", " ", text)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    text = html.unescape(text)
    text = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", text)

    def replace_link(match):
        label = match.group(1)
        url = match.group(2).strip().strip("<>")
        safe = _safe_url(url)
        if safe:
            return "[%s](%s)" % (label, safe)
        return "%s (link unavailable)" % label

    text = re.sub(r"\[([^\]]*)\]\(([^)]+)\)", replace_link, text)
    text = text.replace("<", "&lt;").replace(">", "&gt;")
    # Code fences are data, never an instruction to execute anything.
    text = text.replace("```", "`` `")
    text = text.strip()
    if len(text) > limit:
        text = text[:limit] + "\n\n…"
    return text


def _decompress(row):
    content = getattr(row, "story_content", "") or ""
    compressed = getattr(row, "story_content_z", None)
    if compressed:
        try:
            content = zlib.decompress(bytes(compressed)).decode("utf-8", "replace")
        except (TypeError, ValueError, zlib.error):
            content = ""
    return content


def _plain_body(row):
    body = _decompress(row)
    if not body:
        body = getattr(row, "story_text", "") or ""
    return _one_line(body)


def _normalize_highlight(item):
    if isinstance(item, dict):
        return item
    return {"quote": str(item), "legacy": True}


def _article_tags(user, row, saved):
    tags = set()
    if saved:
        tags.update(str(tag) for tag in (row.user_tags or []) if str(tag))
    tags.update(StoryTag.for_story(user.pk, row.story_hash))
    return sorted(tags)


def _article_record(user, row, feed_titles, saved, include_private, include_excerpt):
    tags = _article_tags(user, row, saved)
    highlights = [_normalize_highlight(item) for item in (row.highlights or [])] if saved else []
    note = (row.user_notes or "") if saved else ""
    body = _plain_body(row)
    return {
        "story_hash": row.story_hash,
        "title": _sanitize_markdown(row.story_title) or "Untitled story",
        "permalink": _safe_url(row.story_permalink),
        "feed_id": row.story_feed_id,
        "feed_title": feed_titles.get(row.story_feed_id, ""),
        "date": _iso(getattr(row, "story_date", None) or getattr(row, "starred_date", None)),
        "saved": bool(saved),
        "saved_date": _iso(getattr(row, "starred_date", None)) if saved else "",
        "note": _clean_lines(note) if include_private else "",
        "highlights": [
            {
                "quote": _clean_lines(item.get("quote") or "", limit=4000),
                "note": _clean_lines(item.get("note") or "", limit=4000),
            }
            for item in highlights
        ] if include_private else [],
        "tags": tags if include_private else [],
        "excerpt": _one_line(body, limit=MAX_EXCERPT_CHARS) if include_excerpt else "",
        "has_private": bool(note or highlights or tags),
        "has_excerpt": bool(body),
        "scope": "saved" if saved else "subscribed",
    }


def _feed_titles(rows):
    ids = {row.story_feed_id for row in rows if getattr(row, "story_feed_id", None)}
    if not ids:
        return {}
    return dict(Feed.objects.filter(pk__in=ids).values_list("pk", "feed_title"))


def _saved_hashes_for_tag(user, tag):
    tag = StoryTag.normalize(tag)
    if not tag:
        return []
    hashes = []
    for story_hash in StoryTag.story_hashes(user.pk, tag):
        if story_hash not in hashes:
            hashes.append(story_hash)
        if len(hashes) >= MAX_ARCHIVE_ITEMS:
            break
    if len(hashes) < MAX_ARCHIVE_ITEMS:
        for story_hash in MStarredStory.objects.filter(
            user_id=user.pk, search_tags__contains=[tag]
        ).values_list("story_hash", flat=True)[:MAX_ARCHIVE_ITEMS + 1]:
            if story_hash not in hashes:
                hashes.append(story_hash)
            if len(hashes) >= MAX_ARCHIVE_ITEMS:
                break
    return hashes


def _resolve_selected(user, hashes):
    """Resolve explicit hashes to saved rows or rows in active subscriptions."""
    if not hashes:
        return [], []
    saved_rows = {
        row.story_hash: row
        for row in MStarredStory.objects.filter(user_id=user.pk, story_hash__in=hashes)
    }
    missing = [story_hash for story_hash in hashes if story_hash not in saved_rows]
    subscribed_rows = {}
    if missing:
        feed_ids = list(
            UserSubscription.objects.filter(user_id=user.pk)
            .values_list("feed_id", flat=True)
        )
        if feed_ids:
            subscribed_rows = {
                row.story_hash: row
                for row in MStory.objects.filter(
                    story_hash__in=missing, story_feed_id__in=feed_ids
                )
            }
    rows = []
    for story_hash in hashes:
        if story_hash in saved_rows:
            rows.append((saved_rows[story_hash], True))
        elif story_hash in subscribed_rows:
            rows.append((subscribed_rows[story_hash], False))
    return rows, [story_hash for story_hash in hashes if story_hash not in saved_rows and story_hash not in subscribed_rows]


def _search_terms(raw):
    raw = (raw or "").strip()[:200]
    terms = []
    for match in re.finditer(r'"([^"]+)"|(\S+)', raw):
        term = (match.group(1) or match.group(2) or "").strip()
        if term and term.lower() not in [item.lower() for item in terms]:
            terms.append(term[:80])
        if len(terms) >= 8:
            break
    return terms


def _parse_search_query(raw):
    """Pull a leading tag: term out of the plain search text."""
    tag = ""
    text = raw or ""
    match = re.search(r"(?:^|\s)tag:([^\s]+)", text)
    if match:
        tag = StoryTag.normalize(match.group(1))
        text = (text[:match.start()] + " " + text[match.end():]).strip()
    return text, tag


def _resolve_range(user, range_type, q="", tag="", scope="saved", source=None):
    """Resolve a bounded, server-authorised range.  Returns rows + meta."""
    limit = MAX_ARCHIVE_ITEMS
    rows = []
    bounded = False
    total_available = 0
    scope_note = ""
    if range_type == "tag":
        tag = StoryTag.normalize(tag)
        if not tag:
            raise ArchiveError(gettext("A tag is required for a tag range."))
        hashes = _saved_hashes_for_tag(user, tag)
        bounded = len(hashes) >= limit
        selected = hashes[:limit]
        rows, _missing = _resolve_selected(user, selected)
        total_available = len(hashes)
        scope_note = gettext("Personal tags are reader-owned; the archive includes only stories you can already read (bounded to 100).")
    elif range_type == "search":
        text, embedded_tag = _parse_search_query(q)
        tag = tag or embedded_tag
        terms = _search_terms(text)
        if not terms and not tag:
            raise ArchiveError(gettext("A search query is required for a search range."))
        if scope not in ("saved", "notes", "all"):
            scope = "saved"
        saved_qs = MStarredStory.objects.filter(user_id=user.pk)
        if tag:
            tag_hashes = _saved_hashes_for_tag(user, tag)
            saved_qs = saved_qs.filter(
                Q(search_tags__contains=[tag]) | Q(story_hash__in=tag_hashes)
            )
        if source:
            saved_qs = saved_qs.filter(story_feed_id=source)
        if scope == "notes":
            saved_qs = saved_qs.filter(
                (~Q(user_notes="") & Q(user_notes__isnull=False)) | ~Q(highlights=[])
            )
        for term in terms:
            field = "search_notes__icontains" if scope == "notes" else "search_text__icontains"
            saved_qs = saved_qs.filter(**{field: term})
        saved_total = saved_qs.count()
        saved_rows = list(saved_qs.order_by("-starred_date", "story_hash")[:limit + 1])
        rows = [(row, True) for row in saved_rows]
        total_available = saved_total
        if scope == "all":
            feed_ids = list(
                UserSubscription.objects.filter(user_id=user.pk).values_list("feed_id", flat=True)
            )
            if source:
                feed_ids = [feed_id for feed_id in feed_ids if feed_id == source]
            article_qs = MStory.objects.filter(story_feed_id__in=feed_ids or [-1])
            # Saved rows already cover these hashes; excluding them keeps the
            # preview total from counting the same story twice.
            article_qs = article_qs.exclude(
                story_hash__in=MStarredStory.objects.filter(user_id=user.pk).values("story_hash")
            )
            if tag:
                tag_hashes = _saved_hashes_for_tag(user, tag)
                article_qs = article_qs.filter(story_hash__in=tag_hashes or ["-"])
            for term in terms:
                article_qs = article_qs.filter(
                    Q(story_title__icontains=term) | Q(story_text__icontains=term)
                )
            article_total = article_qs.count()
            article_rows = list(article_qs.order_by("-story_date", "story_hash")[:limit + 1])
            seen = {row.story_hash for row, _saved in rows}
            for row in article_rows:
                if row.story_hash not in seen:
                    rows.append((row, False))
                    seen.add(row.story_hash)
            total_available += article_total
        bounded = len(rows) > limit or total_available > limit
        rows = rows[:limit]
        scope_note = gettext("Search range uses the same owner-scoped saved/subscribed stories as the workspace; the preview shows the exact bounded snapshot.")
    else:
        raise ArchiveError(gettext("Choose selected stories, a search range, or a tag range."))
    return rows, {
        "requested_count": len(rows),
        "total_available": total_available,
        "bounded": bounded,
        "scope_note": scope_note,
    }


def _build_article_preview(user, hashes=None, range_type=None, q="", tag="", scope="saved", source=None, include_private=False, include_excerpt=False):
    if hashes:
        rows, missing = _resolve_selected(user, hashes)
        meta = {
            "requested_count": len(hashes),
            "total_available": len(rows),
            "bounded": False,
            "scope_note": gettext("Only stories saved by you or present in your active subscriptions are included."),
            "omitted_count": len(missing),
        }
    else:
        rows, meta = _resolve_range(user, range_type, q=q, tag=tag, scope=scope, source=source)
        meta.setdefault("omitted_count", 0)
    feed_titles = _feed_titles([row for row, _saved in rows])
    records = [
        _article_record(user, row, feed_titles, saved, include_private, include_excerpt)
        for row, saved in rows
    ]
    private_available = any(record["has_private"] for record in records)
    excerpt_available = any(record["has_excerpt"] for record in records)
    fields = ["title", "original_url", "source", "published", "saved_date"]
    if include_excerpt:
        fields.append("public_excerpt")
    if include_private:
        fields.extend(["notes", "highlights", "personal_tags"])
    omissions = []
    if meta.get("omitted_count"):
        omissions.append("%s selected stories were unavailable or not yours." % meta["omitted_count"])
    if meta.get("bounded"):
        omissions.append(gettext("Only the first %s records are included; narrow the range for a complete export.") % MAX_ARCHIVE_ITEMS)
    if not include_private and private_available:
        omissions.append(gettext("Private notes, highlights, and personal tags are excluded."))
    if not include_excerpt and excerpt_available:
        omissions.append(gettext("Article bodies are not included; public excerpts are optional."))
    return {
        "kind": "articles",
        "count": len(records),
        "records": records,
        "fields": fields,
        "omissions": omissions,
        "private_available": private_available,
        "private_included": bool(include_private),
        "excerpt_available": excerpt_available,
        "excerpt_included": bool(include_excerpt),
        "requires_private": False,
        "provenance_warning": "",
        "total_available": meta.get("total_available", len(records)),
        "requested_count": meta.get("requested_count", len(records)),
        "bounded": bool(meta.get("bounded")),
        "omitted_count": meta.get("omitted_count", 0),
        "scope_note": meta.get("scope_note", ""),
        "limit": MAX_ARCHIVE_ITEMS,
    }


def _digest_requires_private(digest):
    options = digest.options or {}
    if "context_notes_included" in options:
        return bool(options.get("context_notes_included"))
    if "include_notes" in options:
        return bool(options.get("include_notes"))
    # Older records may predate the provenance flag.  Be conservative.
    return True


def _digest_kind(digest):
    return "research" if digest.input_kind == "research" else "brief"


def _digest_sources(digest):
    sources = []
    for section in digest.sections or []:
        for story in (section.get("stories") or []):
            if isinstance(story, dict):
                sources.append(story)
    return sources


def _digest_title(digest):
    options = digest.options or {}
    if _digest_kind(digest) == "research":
        return _one_line(options.get("question")) or "Research answer"
    return _one_line(options.get("schedule_name")) or "AI brief"


def _build_digest_preview(user, digest_id, include_private=False):
    try:
        digest = AIDigest.objects.get(pk=digest_id, user=user)
    except (AIDigest.DoesNotExist, TypeError, ValueError):
        return None
    requires_private = _digest_requires_private(digest)
    kind = _digest_kind(digest)
    fields = ["title", "generated_at", "sources", "citations"]
    if not (requires_private and not include_private):
        fields.insert(2, "answer_or_summary")
    omissions = []
    if requires_private and not include_private:
        omissions.append(gettext("The answer or summary may contain private notes; it is omitted unless you explicitly include private material."))
    if not include_private:
        omissions.append(gettext("Private notes and highlights are excluded."))
    if requires_private:
        provenance = gettext("This answer may include private notes or highlights; explicit permission is required to export its content.")
    else:
        provenance = gettext("The record explicitly says its provider context did not include notes.")
    return {
        "kind": kind,
        "digest_id": digest.pk,
        "count": 1,
        "title": _digest_title(digest),
        "fields": fields,
        "omissions": omissions,
        "private_available": requires_private,
        "private_included": bool(include_private),
        "requires_private": bool(requires_private and not include_private),
        "provenance_warning": provenance,
        "total_available": 1,
        "requested_count": 1,
        "bounded": False,
        "scope_note": gettext("Only your own digest is exported; source links are metadata, not fetched content."),
        "limit": 1,
    }


def preview(user, kind="articles", **kwargs):
    if kind == "digest":
        digest_id = kwargs.get("digest_id")
        info = _build_digest_preview(user, digest_id, include_private=kwargs.get("include_private", False))
        if info is None:
            raise ArchiveError(gettext("That digest is not available."))
        info["snapshot_payload"] = {
            "kind": "digest",
            "digest_id": info["digest_id"],
            "include_private": bool(kwargs.get("include_private", False)),
        }
        return info
    info = _build_article_preview(
        user,
        hashes=kwargs.get("hashes"),
        range_type=kwargs.get("range_type"),
        q=kwargs.get("q", ""),
        tag=kwargs.get("tag", ""),
        scope=kwargs.get("scope", "saved"),
        source=kwargs.get("source"),
        include_private=kwargs.get("include_private", False),
        include_excerpt=kwargs.get("include_excerpt", False),
    )
    if not info["records"]:
        raise ArchiveError(gettext("No authorized stories match this archive selection."))
    info["snapshot_payload"] = {
        "kind": "articles",
        "hashes": [record["story_hash"] for record in info["records"]],
        "include_private": bool(kwargs.get("include_private", False)),
        "include_excerpt": bool(kwargs.get("include_excerpt", False)),
    }
    return info


def store_snapshot(user, payload):
    token = secrets.token_urlsafe(24)
    now = timezone.now()
    data = dict(payload)
    data["user_id"] = user.pk
    data["created_at"] = now.timestamp()
    data["expires_at"] = now.timestamp() + SNAPSHOT_TTL
    cache.set(SNAPSHOT_PREFIX + token, data, SNAPSHOT_TTL)
    return token


def load_snapshot(user, token):
    token = str(token or "").strip()
    if not token or len(token) > 200:
        return None
    data = cache.get(SNAPSHOT_PREFIX + token)
    if not isinstance(data, dict) or data.get("user_id") != user.pk:
        return None
    if float(data.get("expires_at") or 0) < timezone.now().timestamp():
        cache.delete(SNAPSHOT_PREFIX + token)
        return None
    return data


def _render_article_markdown(record):
    lines = ["# %s" % _sanitize_markdown(record["title"]), ""]
    if record.get("feed_title"):
        lines.append("- Source: %s" % _sanitize_markdown(record["feed_title"]))
    if record.get("date"):
        lines.append("- Published: %s" % _sanitize_markdown(record["date"]))
    if record.get("saved_date"):
        lines.append("- Saved: %s" % _sanitize_markdown(record["saved_date"]))
    lines.append("- Original: %s" % _md_link(record["title"], record.get("permalink")))
    lines.append("")
    if record.get("excerpt"):
        lines += ["## Public excerpt", "", _sanitize_markdown(record["excerpt"]), ""]
    if record.get("note"):
        lines += ["## Personal note (explicitly included)", "", _sanitize_markdown(record["note"]), ""]
    if record.get("highlights"):
        lines += ["## Highlights (explicitly included)", ""]
        for highlight in record["highlights"]:
            quote = highlight.get("quote") or ""
            if quote:
                lines += ["> %s" % _sanitize_markdown(quote).replace("\n", "\n> "), ""]
            if highlight.get("note"):
                lines += ["Note: %s" % _sanitize_markdown(highlight["note"]), ""]
    if record.get("tags"):
        lines += ["## Personal tags (explicitly included)", ""]
        lines.append("- " + ", ".join("#" + _sanitize_markdown(tag) for tag in record["tags"]))
        lines.append("")
    return "\n".join(lines).strip() + "\n"


def _render_sources_markdown(sources):
    lines = ["## Sources", ""]
    for index, source in enumerate(sources, 1):
        title = _one_line(source.get("title")) or gettext("Source %s (title unavailable)") % index
        permalink = _safe_url(source.get("permalink"))
        line = "%s. %s" % (index, _md_link(title, permalink))
        feed_id = source.get("feed_id")
        if feed_id:
            line += " — feed %s" % _md_text(feed_id)
        if source.get("date"):
            line += " — %s" % _md_text(source["date"])
        if not permalink:
            line += " — original link unavailable in this saved record"
        flags = []
        if source.get("saved"):
            flags.append("saved")
        if source.get("in_library") is False:
            flags.append("no longer in library")
        elif source.get("in_library"):
            flags.append("in library")
        if source.get("notes"):
            flags.append("personal notes were in the saved context")
        if flags:
            line += " — " + ", ".join(flags)
        lines.append(line)
    if not sources:
        lines.append(gettext("No source metadata was saved with this record."))
    lines.append("")
    return lines


def _render_research_markdown(digest, include_private):
    options = digest.options or {}
    question = _one_line(options.get("question")) or gettext("Research question unavailable")
    requires_private = _digest_requires_private(digest)
    lines = [
        "# Research answer: %s" % _sanitize_markdown(question),
        "",
        "- Generated: %s" % _md_text(_iso(digest.created_at)),
        "- Model: %s" % _md_text(digest.model_name or "unknown"),
        "- Input kind: research",
        "- Provenance: %s" % ("private material explicitly included" if include_private and requires_private else ("public context" if not requires_private else "unknown; answer omitted")),
        "",
        "## Question",
        "",
        _sanitize_markdown(question),
        "",
    ]
    if requires_private and not include_private:
        lines += [
            "## Answer",
            "",
            "> Answer omitted: this saved research record may contain private notes or highlights.",
            "> Request an export with private material explicitly included if you want the answer.",
            "",
        ]
    else:
        answer = _sanitize_markdown(digest.overview)
        lines += ["## Answer", "", answer or "_No answer text was saved._", ""]
    lines += _render_sources_markdown(_digest_sources(digest))
    return "\n".join(lines).strip() + "\n"


def _brief_sections(digest):
    sections = []
    for section in digest.sections or []:
        if isinstance(section, dict):
            sections.append(section)
    return sections


def _brief_themes(digest):
    story_index = {}
    for section in _brief_sections(digest):
        for story_hash, cited in (section.get("citations") or {}).items():
            if isinstance(cited, dict):
                story_index[story_hash] = cited
    themes = []
    for bullet in digest.bullets or []:
        if isinstance(bullet, str):
            themes.append({"label": "", "text": bullet, "sources": []})
            continue
        if not isinstance(bullet, dict):
            continue
        sources = []
        for index, story_hash in enumerate(bullet.get("sources") or []):
            story = story_index.get(story_hash)
            if story:
                sources.append({
                    "label": index + 1,
                    "title": story.get("title") or "",
                    "permalink": story.get("permalink") or "",
                })
        themes.append({
            "label": bullet.get("label") or "",
            "text": bullet.get("text") or "",
            "sources": sources,
        })
    return themes


def _render_brief_markdown(digest, include_private):
    requires_private = _digest_requires_private(digest)
    title = _digest_title(digest)
    lines = [
        "# AI brief: %s" % _sanitize_markdown(title),
        "",
        "- Generated: %s" % _md_text(_iso(digest.created_at)),
        "- Model: %s" % _md_text(digest.model_name or "unknown"),
        "- Window: %s hours" % _md_text(digest.window_hours),
        "- Stories read: %s" % _md_text(digest.story_count),
        "- Provenance: %s" % ("private material explicitly included" if include_private and requires_private else ("public context" if not requires_private else "unknown; summary omitted")),
        "",
    ]
    if requires_private and not include_private:
        lines += [
            "## Summary",
            "",
            "> Summary omitted: this saved brief has unknown note provenance.",
            "> Request an export with private material explicitly included to include its content.",
            "",
        ]
    else:
        if digest.overview:
            lines += ["## Overview", "", _sanitize_markdown(digest.overview), ""]
        themes = _brief_themes(digest)
        if themes:
            lines += ["## What changed", ""]
            for theme in themes:
                label = _one_line(theme.get("label"))
                text = _sanitize_markdown(theme.get("text"))
                line = "- "
                if label:
                    line += "**%s** — " % _md_text(label)
                line += text
                if theme.get("sources"):
                    line += " " + " ".join("[%s]" % source.get("label") for source in theme["sources"])
                lines.append(line)
            lines.append("")
    for section in _brief_sections(digest):
        section_title = _one_line(section.get("title")) or "Stories"
        lines += ["## %s" % _sanitize_markdown(section_title), ""]
        line = _sanitize_markdown(section.get("line") or "")
        if line:
            lines += [line, ""]
        stories = section.get("stories") or []
        if stories:
            for story in stories:
                if isinstance(story, dict):
                    title = _one_line(story.get("title")) or "Untitled story"
                    permalink = _safe_url(story.get("permalink"))
                    lines.append("- " + _md_link(title, permalink))
            lines.append("")
    lines += _render_sources_markdown(_digest_sources(digest))
    return "\n".join(lines).strip() + "\n"


def _safe_filename(title, index, suffix=".md"):
    value = _one_line(title)
    value = re.sub(r"[\\/:*?\"<>|\x00-\x1f]", "", value)
    value = re.sub(r"\s+", "-", value).strip(".-")[:60] or "record"
    return "%03d-%s%s" % (index, value, suffix)


def _file_sha256(data):
    return hashlib.sha256(data).hexdigest()


def _build_index_markdown(records, generated_at, title="Personal archive"):
    lines = ["# %s" % _md_text(title), "", "- Generated: %s" % _md_text(generated_at), ""]
    for record in records:
        lines.append("- [%s](%s)" % (_md_label(record["title"]), record["file"]))
    lines.append("")
    return "\n".join(lines)


def _manifest_base(export_type, generated_at):
    return {
        "schema_version": 1,
        "generated_at": generated_at,
        "export_type": export_type,
        "record_order": [],
        "records": [],
        "scope": "owner-scoped",
        "omissions": [],
        "hashes": {},
    }


def _render_zip(export_type, title, records, generated_at):
    manifest = _manifest_base(export_type, generated_at)
    files = {}
    for index, record in enumerate(records, 1):
        if export_type == "articles":
            filename = "articles/" + _safe_filename(record["title"], index)
            content = _render_article_markdown(record).encode("utf-8")
            record_type = "article"
            refs = [record["story_hash"]]
            scope = record.get("scope") or "saved"
        else:
            prefix = "research" if record["kind"] == "research" else "briefs"
            filename = prefix + "/" + _safe_filename(record["title"], index)
            content = record["markdown"].encode("utf-8")
            record_type = record["kind"]
            refs = [source.get("hash") for source in record.get("sources") or [] if source.get("hash")]
            scope = "digest"
        files[filename] = content
        manifest["records"].append({
            "type": record_type,
            "id": record.get("id") or record.get("story_hash") or "",
            "title": record["title"],
            "file": filename,
            "refs": refs,
            "scope": scope,
            "privacy": {
                "private_included": bool(record.get("private_included")),
                "excerpt_included": bool(record.get("excerpt_included")),
            },
        })
        manifest["record_order"].append(manifest["records"][-1]["id"])
        manifest["hashes"][filename] = _file_sha256(content)
    index = _build_index_markdown(manifest["records"], generated_at, title=title)
    manifest["hashes"]["index.md"] = _file_sha256(index.encode("utf-8"))
    omissions = []
    for record in records:
        for item in record.get("omissions", []):
            if item not in omissions:
                omissions.append(item)
    manifest["omissions"] = omissions
    files["index.md"] = index.encode("utf-8")
    files["manifest.json"] = json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True).encode("utf-8")
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in ["index.md", "manifest.json"] + [record["file"] for record in manifest["records"]]:
            archive.writestr(name, files[name])
    return output.getvalue()


def _single_markdown(export_type, title, record, generated_at):
    if export_type == "articles":
        return _render_article_markdown(record), "saved-%s.md" % record["story_hash"].replace(":", "-")
    prefix = "research" if record["kind"] == "research" else "brief"
    return record["markdown"], "%s-%s.md" % (prefix, record.get("id") or "export")


def build_export(user, snapshot):
    if not snapshot or snapshot.get("user_id") != user.pk:
        raise ArchiveError(gettext("The archive preview is no longer available. Preview it again."))
    kind = snapshot.get("kind")
    generated_at = timezone.now().isoformat()
    if kind == "digest":
        digest_id = snapshot.get("digest_id")
        try:
            digest = AIDigest.objects.get(pk=digest_id, user=user)
        except (AIDigest.DoesNotExist, TypeError, ValueError):
            raise ArchiveError(gettext("That digest is no longer available."))
        include_private = bool(snapshot.get("include_private"))
        digest_kind = _digest_kind(digest)
        markdown = _render_research_markdown(digest, include_private) if digest_kind == "research" else _render_brief_markdown(digest, include_private)
        sources = _digest_sources(digest)
        title = _digest_title(digest)
        record = {
            "kind": digest_kind,
            "id": digest.pk,
            "title": title,
            "markdown": markdown,
            "sources": sources,
            "private_included": include_private,
            "excerpt_included": False,
            "omissions": [],
        }
        content, filename = _single_markdown("digest", title, record, generated_at)
        return filename, "text/markdown; charset=utf-8", content.encode("utf-8")
    hashes = snapshot.get("hashes") or []
    include_private = bool(snapshot.get("include_private"))
    include_excerpt = bool(snapshot.get("include_excerpt"))
    rows, missing = _resolve_selected(user, hashes)
    if not rows:
        raise ArchiveError(gettext("The selected stories are no longer available."))
    feed_titles = _feed_titles([row for row, _saved in rows])
    records = [
        _article_record(user, row, feed_titles, saved, include_private, include_excerpt)
        for row, saved in rows
    ]
    omission_note = ""
    if missing:
        omission_note = "%s selected stories were unavailable or no longer yours." % len(missing)
    for record in records:
        record["private_included"] = include_private
        record["excerpt_included"] = include_excerpt
        omissions = []
        if omission_note:
            omissions.append(omission_note)
        if record.get("has_private") and not include_private:
            omissions.append(gettext("Private notes, highlights, and personal tags are excluded."))
        if record.get("has_excerpt") and not include_excerpt:
            omissions.append(gettext("Article bodies are not included; public excerpts are optional."))
        record["omissions"] = omissions
    if len(records) == 1:
        content, filename = _single_markdown("articles", records[0]["title"], records[0], generated_at)
        for item in records[0].get("omissions", []):
            content += "\n> Omitted: %s\n" % item
        return filename, "text/markdown; charset=utf-8", content.encode("utf-8")
    title = "Personal archive"
    data = _render_zip("articles", title, records, generated_at)
    return "newsblur-archive-%s.zip" % timezone.now().strftime("%Y%m%d-%H%M%S"), "application/zip", data


def export_single_saved(user, story_hash, include_private=False, include_excerpt=False):
    rows, missing = _resolve_selected(user, [story_hash])
    if not rows:
        raise ArchiveError(gettext("Story not found"))
    row, saved = rows[0]
    if not saved:
        raise ArchiveError(gettext("Story not found"))
    feed_titles = _feed_titles([row])
    record = _article_record(user, row, feed_titles, True, include_private, include_excerpt)
    content, filename = _single_markdown("articles", record["title"], record, timezone.now().isoformat())
    return filename, "text/markdown; charset=utf-8", content.encode("utf-8")
