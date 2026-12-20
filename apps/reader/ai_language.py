"""One output-language contract for every AI surface.

The UI locale is the default.  A caller may override it explicitly (a scheduled
brief, a translation target, a query parameter), but an article's own language
never silently becomes the answer language.  The context variable keeps the
contract identical for request handlers and Celery workers without threading a
new argument through every prompt builder.
"""

import contextvars
import re

from django.utils import translation

from utils.languages import match_language

FOLLOW_UI = "FOLLOW_UI"
FIXED = "FIXED"

LANGUAGE_NAMES = {
    "en": "English",
    "zh-Hans": "Simplified Chinese",
    "zh-Hant": "Traditional Chinese",
    "ja": "Japanese",
    "ko": "Korean",
    "fr": "French",
    "de": "German",
    "es": "Spanish",
    "pt-BR": "Brazilian Portuguese",
    "ru": "Russian",
    "ar": "Arabic",
    "it": "Italian",
    "nl": "Dutch",
    "tr": "Turkish",
    "pl": "Polish",
    "vi": "Vietnamese",
    "th": "Thai",
    "id": "Indonesian",
}
ALIASES = {
    "zh": "zh-Hans",
    "zh-cn": "zh-Hans",
    "zh-sg": "zh-Hans",
    "zh-tw": "zh-Hant",
    "zh-hk": "zh-Hant",
    "pt": "pt-BR",
}

_current = contextvars.ContextVar("ai_output_language", default=None)


def normalize(value):
    if not isinstance(value, str):
        return None
    value = value.strip().replace("_", "-")
    if not value or value.lower() == "auto":
        return None
    lowered = value.lower()
    if lowered in ALIASES:
        return ALIASES[lowered]
    matched = match_language(value)
    if matched and matched != "auto":
        return matched
    # Translation targets are not limited to the two UI catalogs.  Accept a
    # well-formed BCP-47-ish tag only when it is one of the names we can instruct.
    primary = lowered.split("-")[0]
    for code in LANGUAGE_NAMES:
        if code.lower() == lowered or code.lower().split("-")[0] == primary:
            return code
    return None


def ui_locale(request=None):
    if request is not None:
        code = getattr(request, "LANGUAGE_CODE", None)
        if code:
            return normalize(code) or "en"
    return normalize(translation.get_language()) or "en"


def resolve(request=None, explicit=None, fallback="en"):
    chosen = normalize(explicit)
    if chosen:
        return chosen
    return ui_locale(request) or normalize(fallback) or "en"


def policy(explicit=None):
    return FIXED if normalize(explicit) else FOLLOW_UI


def set_output_language(value):
    return _current.set(normalize(value) or "en")


def reset_output_language(token):
    _current.reset(token)


def current():
    return _current.get() or normalize(translation.get_language()) or "en"


def language_name(code=None):
    code = normalize(code) or current()
    return LANGUAGE_NAMES.get(code, code)


def instruction(code=None):
    code = normalize(code) or current()
    name = language_name(code)
    return (
        " OUTPUT LANGUAGE CONTRACT: Write the entire answer in %s (%s), even when "
        "the source articles, titles or quoted material are in another language. "
        "Do not answer in the article's language unless it is also %s. Preserve "
        "proper names, numbers, code, URLs and direct quotations accurately; "
        "translate quoted titles only when needed for readability."
    ) % (name, code, name)


def with_instruction(system, code=None):
    """Append the output contract for ``code`` (explicit wins over context)."""
    base = (system or "").strip()
    return (base + instruction(code)).strip()


# A deliberately small heuristic for the independent source-language filter.
# It is not a language detector: it separates the scripts this deployment
# actually receives, and returns None for mixed/unknown text.
_SCRIPTS = (
    ("zh", re.compile(r"[\u4e00-\u9fff]")),
    ("ja", re.compile(r"[\u3040-\u30ff]")),
    ("ko", re.compile(r"[\uac00-\ud7af]")),
    ("ru", re.compile(r"[\u0400-\u04ff]")),
    ("ar", re.compile(r"[\u0600-\u06ff]")),
)


def assess_output(text, expected):
    """Return a conservative consistency signal, never a rejection decision.

    Short text, code, proper nouns and mixed-language quotations are common and
    are deliberately marked uncertain instead of failed. This is a warning for
    the reader, not a reason to discard or automatically re-bill a summary.
    """
    expected = normalize(expected)
    text = text or ""
    if len(text.strip()) < 30:
        return "uncertain"
    cjk = len(re.findall(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]", text))
    latin = len(re.findall(r"[A-Za-z]", text))
    if expected in ("zh", "zh-Hans", "zh-Hant"):
        if cjk >= 10 and cjk >= max(3, latin * 0.25):
            return "consistent"
        if latin >= 40 and cjk < 3:
            return "warning"
        return "uncertain"
    if expected == "en":
        if latin >= 40 and cjk < 3:
            return "consistent"
        if cjk >= 10 and cjk >= max(3, latin * 0.5):
            return "warning"
        return "uncertain"
    return "uncertain"


def audit_items(items, expected):
    """Annotate item dicts with language_status and return aggregate counts."""
    counts = {"consistent": 0, "warning": 0, "uncertain": 0}
    for item in items or []:
        if not isinstance(item, dict):
            continue
        status = assess_output(item.get("ai_summary") or "", expected)
        item["language_status"] = status
        counts[status] += 1
    return counts


def guess_language(text):
    text = text or ""
    counts = [(code, len(pattern.findall(text))) for code, pattern in _SCRIPTS]
    code, count = max(counts, key=lambda item: item[1])
    if count >= 4:
        return code
    letters = len(re.findall(r"[A-Za-z]", text))
    if letters >= 20:
        return "en"
    return None


SOURCE_LANGUAGE_ALIASES = {
    "zh": "zh",
    "zh-hans": "zh",
    "zh-hant": "zh",
    "cn": "zh",
    "en": "en",
    "ja": "ja",
    "jp": "ja",
    "ko": "ko",
    "kr": "ko",
    "ru": "ru",
    "ar": "ar",
}


def normalize_source(value):
    """Normalize a source-language filter without collapsing zh-Hans/zh-Hant.

    The heuristic returns the script family (``zh``), while the output contract
    uses BCP-47 (``zh-Hans``). A source filter must compare like with like.
    """
    if not isinstance(value, str):
        return None
    lowered = value.strip().lower().replace("_", "-")
    if not lowered or lowered == "all":
        return None
    if lowered in SOURCE_LANGUAGE_ALIASES:
        return SOURCE_LANGUAGE_ALIASES[lowered]
    primary = lowered.split("-")[0]
    return SOURCE_LANGUAGE_ALIASES.get(primary)


def normalize_languages(value):
    """Accept one legacy value or a list, preserve order, drop duplicates."""
    if value is None or value == "all":
        return []
    values = value if isinstance(value, (list, tuple, set)) else [value]
    out = []
    for item in values:
        code = normalize_source(item)
        if code and code not in out:
            out.append(code)
    return out


def matches_source_languages(story, wanted):
    codes = normalize_languages(wanted)
    if not codes:
        return True
    title = getattr(story, "story_title", "") or ""
    body = getattr(story, "story_content", "") or ""
    if not body:
        compressed = getattr(story, "story_content_z", None)
        if compressed:
            try:
                import zlib
                body = zlib.decompress(compressed).decode("utf-8", "ignore")
            except Exception:
                body = ""
    found = guess_language((title or "") + " " + (body or "")[:2000])
    return found in codes


def matches_source_language(story, wanted):
    return matches_source_languages(story, [wanted] if wanted else [])
