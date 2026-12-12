"""On-demand article translation through the same AI queue, budget and ledger.

The legacy DeepLX/Bing path translated whatever happened to be visible, in
batches, into a hardcoded target. This module translates one article, keeps the
paragraph structure, and records the provider attempt like every other AI call.
"""

import hashlib
import json
import re

from django.core.cache import cache

from apps.reader import ai_budget, ai_content, ai_language, ai_summary
from apps.reader.models import TranslationCache

TRANSLATION_VERSION = "r13-2026-12-12"
MAX_PARAGRAPHS = 80
MAX_INPUT_CHARS = 12000
MAX_OUTPUT_TOKENS = 8000


def _config(input_chars=0):
    base = ai_summary.get_config()
    if not base.usable:
        raise ai_summary.AISummaryError(-1, "AI translation is not configured")
    # A translated article needs roughly as many output tokens as the source
    # text, not the 400-token budget of a short summary. Cap it so one very
    # long article cannot turn into an unbounded request.
    needed = 1200 + max(0, int(input_chars)) // 2
    max_tokens = max(1600, min(MAX_OUTPUT_TOKENS, needed))
    return ai_summary.AIConfig(
        base.enabled, base.base_url, base.api_key, base.model, base.timeout,
        max_tokens, base.max_input_chars, base.source,
    )


def _prompt(title, paragraphs, target):
    name = ai_language.language_name(target)
    numbered = "\n".join("%d. %s" % (index + 1, text) for index, text in enumerate(paragraphs))
    return (
        "Translate this news article into %s (%s). Return ONLY valid JSON with keys "
        '"title" (string) and "paragraphs" (array of strings). Keep exactly one output '
        "paragraph per input paragraph, in the same order. Preserve names, numbers, "
        "code, URLs and direct quotations; do not add facts, commentary or markdown "
        "fences. If a paragraph is already in %s, keep it unchanged.\n\n"
        "Title: %s\n\nParagraphs:\n%s"
    ) % (name, target, name, title, numbered)


def _parse(text, fallback_title, fallback_paragraphs):
    raw = (text or "").strip()
    raw = re.sub(r"^```(?:json)?\s*", "", raw)
    raw = re.sub(r"\s*```$", "", raw)
    if not raw:
        raise ai_summary.AISummaryError(-1, "the translation response was empty")
    start, end = raw.find("{"), raw.rfind("}")
    if start >= 0 and end > start:
        raw = raw[start:end + 1]
    try:
        data = json.loads(raw)
    except ValueError:
        raise ai_summary.AISummaryError(-1, "the translation response was not valid JSON")
    if not isinstance(data, dict):
        raise ai_summary.AISummaryError(-1, "the translation response was not valid JSON")
    title = data.get("title")
    paragraphs = data.get("paragraphs")
    if not isinstance(title, str) or not title.strip():
        title = fallback_title
    if not isinstance(paragraphs, list):
        paragraphs = fallback_paragraphs
    clean = []
    for index, item in enumerate(paragraphs[:len(fallback_paragraphs)]):
        if isinstance(item, str) and item.strip():
            clean.append(item.strip())
        else:
            clean.append(fallback_paragraphs[index])
    if len(clean) < len(fallback_paragraphs):
        clean.extend(fallback_paragraphs[len(clean):])
    return title.strip(), clean


def translate_story(story, target_language=None, refresh=False):
    target = ai_language.normalize(target_language) or ai_language.current()
    title = (story.story_title or "").strip()
    _body, quality = ai_content.readable_body(story)
    if quality != ai_content.OK:
        raise ai_summary.AISummaryError(-1, ai_content.no_content_message(quality))
    paragraphs = ai_content.paragraphs(story)
    if not paragraphs:
        raise ai_summary.AISummaryError(-1, ai_content.no_content_message(ai_content.NO_CONTENT))
    paragraphs = paragraphs[:MAX_PARAGRAPHS]
    selected = []
    input_chars = 0
    for paragraph in paragraphs:
        if selected and input_chars + len(paragraph) > MAX_INPUT_CHARS:
            break
        selected.append(paragraph)
        input_chars += len(paragraph)
    paragraphs = selected
    body = "\n\n".join(paragraphs)
    digest = hashlib.sha256(
        ("%s\x00%s\x00%s" % (story.story_hash, TRANSLATION_VERSION, body)).encode("utf-8")
    ).hexdigest()
    cache_key = "ai:" + target
    cached = TranslationCache.objects.filter(text_hash=digest, target_lang=cache_key).first()
    if cached and not refresh:
        try:
            data = json.loads(cached.translation)
            return {
                "title": data.get("title") or title,
                "paragraphs": data.get("paragraphs") or paragraphs,
                "target_language": target,
                "source_language": cached.source_lang,
                "cached": True,
                "model": data.get("model") or "",
            }
        except ValueError:
            pass

    config = _config(len(body))
    source_language = ai_language.guess_language(title + " " + body) or "unknown"
    token = ai_language.set_output_language(target)
    try:
        text = ai_summary.call_model(
            _prompt(title, paragraphs, target),
            system=(
                "You are a precise news translator. Translate faithfully; never summarize, "
                "editorialize or omit a paragraph. Return only the requested JSON."
            ),
            config=config,
            style="translate",
        )
    finally:
        ai_language.reset_output_language(token)
    translated_title, translated = _parse(text, title, paragraphs)
    payload = json.dumps(
        {"title": translated_title, "paragraphs": translated, "model": config.model},
        ensure_ascii=False,
    )
    TranslationCache.objects.update_or_create(
        text_hash=digest,
        target_lang=cache_key,
        defaults={"source_lang": source_language[:16], "translation": payload},
    )
    cache.set("ai-translation:%s:%s" % (story.story_hash, target), True, 60)
    return {
        "title": translated_title,
        "paragraphs": translated,
        "target_language": target,
        "source_language": source_language,
        "cached": False,
        "model": config.model,
    }
