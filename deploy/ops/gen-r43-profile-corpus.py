#!/usr/bin/env python3
"""Generate deterministic synthetic profile-guided feed corpus for R43 (unique payloads).

No production bodies or URLs are used. Files are intentionally repetitive to
reach size cohorts; every entry has a unique id and realistic HTML payload.
"""
import argparse
import gzip
import hashlib
import json
import random
from pathlib import Path

TARGETS = [
    ("rss_16k.xml", 32768, "rss"),
    ("atom_16k.xml", 49152, "atom"),
    ("rss_64k.xml", 98304, "rss"),
    ("atom_64k.xml", 196608, "atom"),
    ("rss_256k.xml", 393216, "rss"),
    ("atom_256k.xml", 851968, "atom"),
    ("rss_1m.xml", 1572864, "rss"),
    ("atom_1m.xml", 3145728, "atom"),
    ("rss_4m.xml", 4718592, "rss"),
    ("atom_4m.xml", 5242880, "atom"),
    ("rss_overlimit.xml", 8912896, "rss"),
]

def item(i, fmt, pad=0):
    # Unique deterministic padding prevents two size buckets collapsing onto the
    # same payload hash while keeping the entry count bounded.
    pad = max(0, pad + (i * 37))
    body = ("<p>Profile body %d: <b>bold</b> <a href=\"/relative/%d\">link</a> "
            "<img src=\"https://example.invalid/img/%d.png\" width=\"320\" height=\"180\" /> "
            "中文段落与 <pre>  code  %d\n</pre></p>" % (i, i, i, i)) + ("<p>" + ("profile-padding " * 64) * max(0, pad // 1024) + "</p>")
    if fmt == "rss":
        return ("<item><title>Profile %d</title><link>https://example.invalid/p/%d</link>"
                "<guid>r42-profile-%d</guid><pubDate>Mon, 21 Dec 2026 12:00:00 GMT</pubDate>"
                "<description><![CDATA[%s]]></description>"
                "<content:encoded><![CDATA[%s]]></content:encoded>"
                "<media:content url=\"https://example.invalid/media/%d.mp4\" medium=\"video\" width=\"640\" height=\"360\" />"
                "</item>" % (i, i, i, body, body, i))
    return ("<entry><title>Profile %d</title><id>urn:r42:profile:%d</id>"
            "<updated>2026-12-21T12:00:00Z</updated>"
            "<link href=\"https://example.invalid/p/%d\"/>"
            "<summary type=\"html\"><![CDATA[%s]]></summary>"
            "<content type=\"html\"><![CDATA[%s]]></content>"
            "</entry>" % (i, i, i, body, body))

def build(fmt, target):
    if fmt == "rss":
        head = ('<?xml version="1.0" encoding="UTF-8"?>'
                '<rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/" '
                'xmlns:media="http://search.yahoo.com/mrss/"><channel>'
                '<title>R42 synthetic profile</title><link>https://example.invalid/</link>'
                '<description>deterministic synthetic corpus</description>')
        tail = '</channel></rss>'
    else:
        head = ('<?xml version="1.0" encoding="UTF-8"?>'
                '<feed xmlns="http://www.w3.org/2005/Atom" xml:base="https://example.invalid/">'
                '<title>R42 synthetic profile</title><id>urn:r42:feed</id>'
                '<link href="https://example.invalid/"/>'
                '<updated>2026-12-21T12:00:00Z</updated>')
        tail = '</feed>'
    parts = [head]
    size = len(head.encode())
    # Keep the entry count bounded well below the 500-entry parser limit while
    # reaching each production size cohort; large items carry the padding.
    count = 40
    pad = max(0, target // (2 * count) - 900)
    for i in range(1, count + 1):
        chunk = item(i, fmt, pad)
        parts.append(chunk)
        size += len(chunk.encode())
    parts.append(tail)
    return ''.join(parts).encode()

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    out = Path(args.out); out.mkdir(parents=True, exist_ok=True)
    meta = []
    for name, target, fmt in TARGETS:
        data = build(fmt, target)
        if name.endswith("_gzip.xml"):
            data = gzip.compress(data, compresslevel=6, mtime=0)
        (out / name).write_bytes(data)
        meta.append({"name": name, "bytes": len(data), "target": target, "sha256": hashlib.sha256(data).hexdigest(), "format": fmt})
    (out / "corpus-meta.json").write_text(json.dumps({"schema": "newsblur.r43.corpus.v1", "seed": 43, "files": meta}, indent=2, sort_keys=True) + "\n")
    print(json.dumps(meta, indent=2))

if __name__ == "__main__":
    main()
