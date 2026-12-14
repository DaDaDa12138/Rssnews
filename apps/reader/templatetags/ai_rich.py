"""Safe rendering for model prose with the existing [[entity]] convention."""

import html
import re

from django import template
from django.utils.safestring import mark_safe
from django.utils.translation import gettext as _

register = template.Library()

ENTITY_RE = re.compile(r"\[\[([^\[\]]{1,80})\]\]")


def render_ai_text(value, citations=None):
    """Escape model prose and resolve only server-validated citations.

    ``citations`` maps a story hash to ``{"title": ..., "permalink": ...}``.
    A model can emit any hash it likes; a hash absent from that map is dropped
    instead of becoming a link to a story the digest did not read.
    """
    citations = citations or {}
    escaped = html.escape(str(value or ""), quote=False)
    order = {}

    def replace(match):
        inner = match.group(1)
        if inner.startswith("#"):
            citation = citations.get(inner[1:])
            if not citation:
                return ""
            permalink = citation.get("permalink") or ""
            if not permalink:
                return ""
            if inner not in order:
                order[inner] = len(order) + 1
            number = order[inner]
            title = html.escape(citation.get("title") or "", quote=True)
            href = html.escape(permalink, quote=True)
            return (
                f'<a class="NB-ai-citation" href="{href}" target="_blank" '
                f'rel="noopener noreferrer" title="{title}">[{number}]</a>'
            )
        css = "NB-ai-entity"
        if re.search(r"\d", inner):
            css += " NB-ai-entity-num"
        return f'<mark class="{css}">{inner}</mark>'

    rendered = ENTITY_RE.sub(replace, escaped)
    return mark_safe(rendered.replace("\n", "<br>"))


@register.filter(name="ai_rich")
def ai_rich(value, citations=None):
    return render_ai_text(value, citations)


LANGUAGE_LABELS = {
    "en": _("English"),
    "zh-Hans": _("Simplified Chinese"),
    "zh-Hant": _("Traditional Chinese"),
    "ja": _("Japanese"),
    "ko": _("Korean"),
    "fr": _("French"),
    "de": _("German"),
    "es": _("Spanish"),
    "pt-BR": _("Brazilian Portuguese"),
    "ru": _("Russian"),
    "ar": _("Arabic"),
    "it": _("Italian"),
    "nl": _("Dutch"),
    "tr": _("Turkish"),
    "pl": _("Polish"),
    "vi": _("Vietnamese"),
    "th": _("Thai"),
    "id": _("Indonesian"),
    "unknown": _("Unknown"),
    "auto": _("Follow interface"),
}


STATUS_LABELS = {
    "done": _("Done"),
    "running": _("Running"),
    "pending": _("Queued"),
    "queued": _("Queued"),
    "dispatched": _("Dispatched"),
    "no_new_content": _("No new stories"),
    "budget_blocked": _("Budget blocked"),
    "worker_blocked": _("Worker unavailable"),
    "failed": _("Failed"),
    "error": _("Failed"),
    "cancelled": _("Cancelled"),
    "active": _("Active"),
    "paused": _("Paused"),
}


@register.filter
def ai_status(value):
    """Translate persisted status codes instead of leaking model choices."""
    return STATUS_LABELS.get(str(value or "").lower(), value)


@register.filter
def ai_language_label(value):
    """Localized name for a stored language code; keep unknown codes explicit."""
    code = str(value or "")
    return LANGUAGE_LABELS.get(code, code)
