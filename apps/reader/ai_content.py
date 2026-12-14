"""Decide whether a story has enough readable text for an AI request.

Feeds routinely contain image-only posts, tracking pixels, soft-hyphen titles and
compressed bodies that are not text at all. Sending those to a paid provider
produces a useless answer and a real bill, so the decision belongs before the
HTTP request rather than in the model prompt.
"""

import html
import re
import zlib

from django.utils.translation import gettext as _

TAG_RE = re.compile(r"</?[A-Za-z][^>]*>")
SCRIPT_RE = re.compile(r"(?is)<(script|style)\b.*?</\1>")
SPACE_RE = re.compile(r"\s+")

RICH_HASH_RE = re.compile(r"\[\[#[^\]]+\]\]")
RICH_ENTITY_RE = re.compile(r"\[\[([^\[\]]+)\]\]")


def strip_rich_markers(text):
    """Turn the model's [[entity]]/[[#hash]] markers into plain notification text."""
    text = RICH_HASH_RE.sub("", text or "")
    return RICH_ENTITY_RE.sub(r"\1", text)
PLACEHOLDER_RE = re.compile(
    r"\[(?:image|img|photo|picture|video|图片|图像|照片|视频)\]|"
    r"\b(?:image|photo|picture)\s+(?:only|credit)\b",
    re.IGNORECASE,
)
URL_RE = re.compile(r"(?i)\b(?:https?://|www\.)\S+")
ZERO_WIDTH_RE = re.compile("[\u200b-\u200f\u202a-\u202e\u2060\ufeff]")
CONTROL_RE = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
REPLACEMENT_RE = re.compile("\ufffd")

NO_CONTENT = "no_content"
INSUFFICIENT = "insufficient_text"
TITLE_ONLY = "title_only"
OK = "ok"

NO_NEW = "no_new"
ONE_VALID_STORY = "one_valid_story"
NORMAL_MULTI = "normal_multi"


def decode_body(story):
    """Return the body as text, decompressing the legacy ``story_content_z``."""
    raw = getattr(story, "story_content", None)
    if not raw:
        compressed = getattr(story, "story_content_z", None)
        if compressed:
            try:
                raw = zlib.decompress(compressed)
            except (zlib.error, TypeError):
                raw = None
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8", "ignore")
    return raw or ""


def normalize_text(raw):
    """Strip markup and invisible formatting while preserving real prose."""
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8", "ignore")
    text = SCRIPT_RE.sub(" ", raw or "")
    text = TAG_RE.sub(" ", text)
    text = html.unescape(text)
    text = text.replace("\u00ad", "")
    text = ZERO_WIDTH_RE.sub("", text)
    text = CONTROL_RE.sub(" ", text)
    return SPACE_RE.sub(" ", text).strip()


def readable_body(story):
    """Return normalized body text and a stable quality status.

    The thresholds are deliberately about *readable* characters, not bytes. A
    Chinese title of a few characters is still a title, not a body, so callers
    that need an article body must not silently treat it as one.
    """
    text = normalize_text(decode_body(story))
    if not text:
        return "", NO_CONTENT
    without_placeholders = PLACEHOLDER_RE.sub(" ", text)
    without_urls = URL_RE.sub(" ", without_placeholders)
    without_urls = SPACE_RE.sub(" ", without_urls).strip()
    if not without_urls:
        return "", NO_CONTENT
    meaningful = sum(1 for char in without_urls if char.isalnum())
    if meaningful < 8 or len(without_urls) < 20:
        return without_urls, INSUFFICIENT
    replacement_ratio = len(REPLACEMENT_RE.findall(without_urls)) / max(1, len(without_urls))
    if replacement_ratio > 0.15:
        return without_urls, INSUFFICIENT
    return without_urls, OK


def story_quality(story):
    return readable_body(story)[1]


def is_title_only(story):
    """A body that merely repeats the headline is not article prose.

    Some feeds copy the title into ``story_content`` and nothing else. The text is
    long enough to pass a character check, so compare it to the title explicitly.
    """
    body = normalize_text(decode_body(story))
    title = normalize_text(getattr(story, "story_title", "") or "")
    if not body or not title:
        return False
    if body == title:
        return True
    # Feed exports sometimes append the source or a separator to the copied title.
    return len(body) <= len(title) + 24 and title in body


def classify_selection(groups):
    """Return (kept_groups, counts, state) without calling a provider.

    ``counts`` separates an empty window from a window whose stories exist but
    carry no usable body. The distinction reaches the UI so a reader is not told
    "no stories" when the feeds did publish, just not anything summarisable.
    """
    counts = {"picked": 0, "readable": 0, OK: 0, NO_CONTENT: 0, INSUFFICIENT: 0, TITLE_ONLY: 0}
    kept = []
    for group in groups:
        stories = []
        for story in group.get("stories") or []:
            counts["picked"] += 1
            quality = story_quality(story)
            if quality == OK and is_title_only(story):
                quality = TITLE_ONLY
            counts[quality] = counts.get(quality, 0) + 1
            if quality == OK:
                stories.append(story)
        if stories:
            kept.append({**group, "stories": stories})
    counts["readable"] = sum(len(group["stories"]) for group in kept)
    if counts["picked"] == 0:
        state = NO_NEW
    elif counts["readable"] == 0:
        state = TITLE_ONLY if counts[TITLE_ONLY] == counts["picked"] else NO_CONTENT
    elif counts["readable"] == 1:
        state = ONE_VALID_STORY
    else:
        state = NORMAL_MULTI
    return kept, counts, state


def filter_groups(groups):
    """Drop stories with no usable body; keep source groups that still have one."""
    kept, counts, _state = classify_selection(groups)
    return kept, counts[NO_CONTENT] + counts[INSUFFICIENT] + counts[TITLE_ONLY]


def availability_message(state, counts=None):
    counts = counts or {}
    if state == NO_NEW:
        return _("No new stories were published in this window.")
    if state == TITLE_ONLY:
        return _("The stories in this window only have titles, with no readable article text.")
    if state == NO_CONTENT:
        return _("The stories in this window have no readable article text.")
    if state == ONE_VALID_STORY:
        return _("Only one story has enough readable text; the brief will be thin.")
    return ""


def no_content_message(status):
    if status == INSUFFICIENT:
        return _("This story does not contain enough readable text to summarize.")
    return _("This story has no readable text to summarize.")


BLOCK_RE = re.compile(r"(?is)</?(?:p|div|section|article|li|blockquote|h[1-6]|tr|br)\b[^>]*>")


def paragraphs(story):
    """Readable paragraphs with boundaries, for translation.

    ``normalize_text`` deliberately collapses whitespace so summaries do not pay for
    layout. Translation needs the opposite: keep paragraph boundaries so the reader
    sees the same structure as the original article.
    """
    raw = decode_body(story)
    raw = SCRIPT_RE.sub(" ", raw)
    raw = re.sub(r"(?i)<br\s*/?>", "\n", raw)
    raw = BLOCK_RE.sub("\n\n", raw)
    raw = TAG_RE.sub(" ", raw)
    raw = html.unescape(raw).replace("\u00ad", "")
    raw = ZERO_WIDTH_RE.sub("", raw)
    raw = CONTROL_RE.sub(" ", raw)
    out = []
    for block in re.split(r"\n\s*\n+", raw):
        text = SPACE_RE.sub(" ", block).strip()
        if text and len(text) >= 2:
            out.append(text)
    return out
