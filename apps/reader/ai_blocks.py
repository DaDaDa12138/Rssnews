"""Structured article blocks for translation and bilingual reading.

The old translation path treated the article as a flat list of paragraphs.  That
lost headings, list items, quotes, code and tables, and it made a partial model
answer indistinguishable from a complete one.  This parser keeps a stable block
id and a small type vocabulary; the model only returns ``id -> text`` and the
renderer decides the HTML element.

It deliberately uses the standard library: the deployment does not need another
HTML parser dependency, and the input is untrusted feed HTML, so unknown tags are
flattened to text rather than copied into the response.
"""

import html
import re
from html.parser import HTMLParser

BLOCK_TAGS = {
    "p": "paragraph",
    "div": "paragraph",
    "section": "paragraph",
    "article": "paragraph",
    "main": "paragraph",
    "li": "list_item",
    "blockquote": "quote",
    "pre": "code",
    "tr": "table_row",
}
HEADING_TAGS = {"h1": 1, "h2": 2, "h3": 3, "h4": 4, "h5": 5, "h6": 6}
SKIP_TAGS = {"script", "style", "noscript", "svg", "canvas", "form", "button"}
SPACE_RE = re.compile(r"[ \t\r\f\v]+")
NEWLINE_RE = re.compile(r"\n{3,}")


class _BlockParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks = []
        self._kind = None
        self._level = None
        self._parts = []
        self._hrefs = []
        self._images = []
        self._skip = 0
        self._pre = 0
        self._row_cells = []
        self._cell_parts = None

    def _flush(self):
        text = "".join(self._parts)
        text = NEWLINE_RE.sub("\n\n", text)
        text = "\n".join(SPACE_RE.sub(" ", line).strip() for line in text.splitlines())
        text = text.strip()
        if self._kind and text:
            block = {"type": self._kind, "text": text}
            if self._level:
                block["level"] = self._level
            if self._hrefs:
                block["links"] = self._hrefs[:20]
            if self._images:
                block["images"] = self._images[:8]
            self.blocks.append(block)
        self._kind = None
        self._level = None
        self._parts = []
        self._hrefs = []
        self._images = []

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        attrs = dict(attrs)
        if tag in SKIP_TAGS:
            self._skip += 1
            return
        if self._skip:
            return
        if tag in HEADING_TAGS:
            self._flush()
            self._kind = "heading"
            self._level = HEADING_TAGS[tag]
            return
        if tag == "table":
            self._flush()
            return
        if tag in BLOCK_TAGS:
            self._flush()
            self._kind = BLOCK_TAGS[tag]
            if tag == "pre":
                self._pre += 1
            if tag == "tr":
                self._row_cells = []
            return
        if tag in ("td", "th"):
            self._cell_parts = []
            return
        if tag == "br":
            if self._kind:
                self._parts.append("\n")
            return
        if tag == "img":
            src = (attrs.get("src") or "").strip()
            alt = (attrs.get("alt") or "").strip()
            if src.startswith(("http://", "https://", "/")):
                self._images.append({"src": src, "alt": alt[:200]})
            return
        if tag == "a":
            href = (attrs.get("href") or "").strip()
            if href.startswith(("http://", "https://", "/")):
                self._hrefs.append({"href": href, "text": ""})

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in SKIP_TAGS:
            if self._skip:
                self._skip -= 1
            return
        if self._skip:
            return
        if tag in ("td", "th") and self._cell_parts is not None:
            cell = SPACE_RE.sub(" ", "".join(self._cell_parts)).strip()
            if cell:
                self._row_cells.append(cell)
            self._cell_parts = None
            return
        if tag == "tr":
            if self._row_cells:
                self.blocks.append({"type": "table_row", "cells": self._row_cells[:12]})
            self._row_cells = []
            self._kind = None
            return
        if tag == "pre":
            self._pre = max(0, self._pre - 1)
        if tag in HEADING_TAGS or tag in BLOCK_TAGS:
            self._flush()

    def handle_data(self, data):
        if self._skip:
            return
        if self._cell_parts is not None:
            self._cell_parts.append(data)
        if self._kind:
            self._parts.append(data)
            if self._hrefs and self._hrefs[-1].get("text") == "":
                self._hrefs[-1]["text"] = data.strip()[:120]

    def close(self):
        super().close()
        self._flush()


def parse_blocks(story):
    """Return stable, ordered blocks from a story body.

    ``text`` is what the model may translate.  ``code`` blocks are kept verbatim;
    images and table cells are structure, not prose.  Empty/placeholder-only
    blocks are dropped so the model cannot invent content around them.
    """
    from apps.reader import ai_content

    raw = ai_content.decode_body(story)
    parser = _BlockParser()
    try:
        parser.feed(raw or "")
        parser.close()
    except Exception:
        # Feed HTML can be truncated. Fall back to the paragraph splitter rather
        # than failing a paid translation job on one malformed tag.
        return [
            {"id": "b%d" % (index + 1), "type": "paragraph", "text": text}
            for index, text in enumerate(ai_content.paragraphs(story))
            if text.strip()
        ]

    out = []
    for block in parser.blocks:
        if block["type"] == "table_row":
            text = " | ".join(block["cells"])
            if not text.strip():
                continue
        else:
            text = block.get("text") or ""
            if not text.strip():
                continue
            if block["type"] != "code":
                normalized = ai_content.normalize_text(text)
                if not normalized:
                    continue
        block["id"] = "b%d" % (len(out) + 1)
        out.append(block)
    return out


def translatable(blocks):
    """Blocks whose text must be sent to the model (code/images are structure)."""
    return [block for block in blocks if block["type"] not in ("code",) and (block.get("text") or "").strip()]


def estimate_chars(blocks):
    return sum(len(block.get("text") or "") for block in translatable(blocks))


def safe_href(value):
    value = (value or "").strip()
    return value if value.startswith(("http://", "https://", "/")) else ""
