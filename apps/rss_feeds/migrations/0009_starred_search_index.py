"""Store normalized search material for saved stories.

Saved story bodies live compressed in ``story_content_z`` while the SQL search
path only looked at the empty ``story_content`` column.  These owner-only fields
are derived from the same source values that the reader sees; the migration
backfills old rows in bounded batches so matching, counting and pagination use
one predicate.
"""

import html as html_module
import re
import zlib

from django.db import migrations, models


def _plain(raw):
    text = re.sub(r"(?is)<(script|style).*?</\1>", " ", raw or "")
    text = html_module.unescape(re.sub(r"(?s)<[^>]+>", " ", text))
    return re.sub(r"\s+", " ", text).strip().lower()


def _values(row):
    raw = row.story_content or ""
    if row.story_content_z:
        try:
            raw = zlib.decompress(bytes(row.story_content_z)).decode("utf-8", "replace")
        except (TypeError, ValueError, zlib.error):
            raw = ""
    body = _plain(raw)
    notes = []
    if (row.user_notes or "").strip():
        notes.append(row.user_notes.strip())
    for highlight in row.highlights or []:
        if not isinstance(highlight, dict):
            continue
        quote = str(highlight.get("quote") or "").strip()
        note = str(highlight.get("note") or "").strip()
        if quote:
            notes.append(quote)
        if note:
            notes.append(note)
    notes_text = re.sub(r"\s+", " ", " ".join(notes)).strip().lower()
    tags = sorted({
        str(tag).strip().lower()[:64]
        for tag in (row.user_tags or [])
        if str(tag).strip()
    })
    title = re.sub(r"\s+", " ", row.story_title or "").strip().lower()
    text = " ".join(piece for piece in (title, body, notes_text, " ".join(tags)) if piece)
    return text, notes_text, tags


def backfill(apps, schema_editor):
    SavedStory = apps.get_model("rss_feeds", "MStarredStory")
    batch = []
    queryset = SavedStory.objects.all().only(
        "pk", "story_title", "story_content", "story_content_z",
        "user_notes", "highlights", "user_tags",
    )
    for row in queryset.iterator(chunk_size=1000):
        row.search_text, row.search_notes, row.search_tags = _values(row)
        batch.append(row)
        if len(batch) >= 200:
            SavedStory.objects.bulk_update(
                batch, ["search_text", "search_notes", "search_tags"], batch_size=200
            )
            batch = []
    if batch:
        SavedStory.objects.bulk_update(
            batch, ["search_text", "search_notes", "search_tags"], batch_size=200
        )


class Migration(migrations.Migration):
    # Search fields are derived from the saved story and can be rebuilt by
    # re-running the backfill; no user note or story content is deleted.
    ALLOW_IRREVERSIBLE = True

    dependencies = [
        ("rss_feeds", "0008_story_cluster_indexes"),
    ]
    operations = [
        migrations.AddField(
            model_name="mstarredstory",
            name="search_text",
            field=models.TextField(blank=True, default=""),
        ),
        migrations.AddField(
            model_name="mstarredstory",
            name="search_notes",
            field=models.TextField(blank=True, default=""),
        ),
        migrations.AddField(
            model_name="mstarredstory",
            name="search_tags",
            field=models.JSONField(blank=True, default=list),
        ),
        migrations.RunPython(backfill, migrations.RunPython.noop),
    ]
