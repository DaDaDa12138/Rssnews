"""Generate a digest payload with the real Python parser for the JS contract check."""
import json
import os
import sys

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "newsblur_web.settings_test")
import django
django.setup()

from apps.reader.ai_summary import parse_digest

allowed = {"h1", "h2", "h900"}
text = "\n".join([
    "• 政策：[[日本央行]] 调整利率，影响 [[503亿美元]]。 [[#h1]]",
    "• 多源：[[城市巡检]] 与 [[能源价格]] 相互影响 [[#h2,#h900]]",
    "• 旧格式：[[h1]] 保留原文，不伪造引用 [[#missing]]",
])
bullets, lines = parse_digest(text, ["Source"], allowed)
stories = [
    {"hash": "h1", "title": "Story one", "permalink": "https://example.test/1"},
    {"hash": "h2", "title": "Story two", "permalink": "https://example.test/2"},
    {"hash": "h900", "title": "Beyond the visible 400", "permalink": "https://example.test/900"},
]
payload = {
    "id": 28,
    "status": "done",
    "model": "real-parser-fixture",
    "window_hours": 168,
    "feed_count": 1,
    "story_count": 3,
    "options": {"coverage": {"sent": 3, "picked": 3}, "depth": "detailed", "length": "brief"},
    "bullets": bullets,
    "overview": "Hidden overview [[#h1,#h2]] [[日本央行]]",
    "sections": [{
        "feed_id": 1,
        "title": "Source",
        "count": 3,
        "line": lines.get("Source", ""),
        "stories": stories[:2],
        "citations": {s["hash"]: s for s in stories},
    }],
}
json.dump(payload, sys.stdout, ensure_ascii=False)
