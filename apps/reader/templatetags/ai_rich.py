"""Safe rendering for model prose with the existing [[entity]] convention."""

import html
import re

from django import template
from django.utils.safestring import mark_safe

register = template.Library()

ENTITY_RE = re.compile(r"\[\[([^\[\]]{1,80})\]\]")


def render_ai_text(value):
    escaped = html.escape(str(value or ""), quote=False)

    def replace(match):
        inner = match.group(1)
        if inner.startswith("#"):
            # A citation that was not resolved to an authorized story must not
            # masquerade as a visible source marker.
            return ""
        css = "NB-ai-entity"
        if re.search(r"\d", inner):
            css += " NB-ai-entity-num"
        return f'<mark class="{css}">{inner}</mark>'

    rendered = ENTITY_RE.sub(replace, escaped)
    return mark_safe(rendered.replace("\n", "<br>"))


@register.filter(name="ai_rich")
def ai_rich(value):
    return render_ai_text(value)
