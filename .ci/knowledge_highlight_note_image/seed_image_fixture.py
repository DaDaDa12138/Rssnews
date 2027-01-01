#!/usr/bin/env python3
"""CI-only image-container synthetic fixture seed using production profile (DEBUG=False).

Adapted from formal-tree seed_fixture.py: same synthetic account/fixture schema and
MStarredStoryCounts/profile behavior, explicit isolated image-check network/db checks.
Never touches production or real data.
"""

import argparse
import datetime
import json
import os
import pathlib
import sys
import zlib

import django
from django.conf import settings
from django.utils import timezone

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "newsblur_web.settings_production")
django.setup()

from django.contrib.auth.models import User  # noqa: E402
from apps.reader.models import StoryTag  # noqa: E402
from apps.reader.views.starred import _ensure_starred_story  # noqa: E402
from apps.rss_feeds.models import Feed, MStory  # noqa: E402

USERNAME = "khregression"
PASSWORD = "kh-regression-only-pass"
STORY_TITLE = "KH Regression Saved Story"
QUOTE = "KH quote: useful passage for note regression."
HIGHLIGHT_ID = "khhl0000000000000000000000000001"
INITIAL_NOTE = "KH_FIXTURE_NOTE_INITIAL"
INITIAL_UPDATED_AT = "2000-01-01T00:00:00"
ARTICLE_NOTE = "KH_ARTICLE_NOTE_INITIAL"
TAG = "kh-tag"
NOTE_A = "KH_SAVE_A"
NOTE_B = "KH_SAVE_B"
NOTE_C = "KH_OTHER_PAGE_C"
NOTE_D = "KH_STALE_OLD_PAGE_D"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--variant", choices=("candidate",), required=True)
    parser.add_argument("--env-file", required=True)
    parser.add_argument("--manifest", required=True)
    args = parser.parse_args()
    if os.environ.get("KH_SEED_SYNTHETIC") != "1":
        raise SystemExit("KH_SEED_SYNTHETIC=1 is required")
    if os.environ.get("KH_IMAGE_ISOLATED_NETWORK") != "1":
        raise SystemExit("KH_IMAGE_ISOLATED_NETWORK=1 is required")
    if os.environ.get("KH_VARIANT") != args.variant:
        raise SystemExit("KH_VARIANT does not match --variant")
    if settings.DEBUG or getattr(settings, "DEBUG_ASSETS", True):
        raise SystemExit("production profile must have DEBUG=False and DEBUG_ASSETS=False")
    db_name = settings.DATABASES["default"]["NAME"]
    if db_name != "newsblur_candidate":
        raise SystemExit("unexpected isolated database name: %r" % db_name)
    db_host = settings.DATABASES["default"].get("HOST")
    if db_host not in ("khimg-pg", "127.0.0.1", "localhost"):
        raise SystemExit("database host is not isolated image-check service: %r" % db_host)
    redis_host = getattr(settings, "REDIS_HOST", "")
    if redis_host not in ("khimg-redis", "127.0.0.1", "localhost"):
        raise SystemExit("redis host is not isolated image-check service: %r" % redis_host)
    if settings.AI_ENABLED or settings.PUSH_ENABLED or settings.TRANSLATE_ENABLED:
        raise SystemExit("AI/PUSH/TRANSLATE must be disabled for synthetic fixture")
    if str(settings.MEDIA_ROOT) != "/srv/newsblur/media":
        raise SystemExit("MEDIA_ROOT does not match isolated media mount")

    user, _ = User.objects.get_or_create(username=USERNAME, defaults={"email": "%s@example.invalid" % USERNAME})
    user.set_password(PASSWORD)
    user.is_active = True
    user.save()
    profile = user.profile
    profile.preferences = json.dumps({"language": "en"})
    profile.timezone = "UTC"
    profile.tutorial_finished = True
    profile.save()

    feed, _ = Feed.objects.get_or_create(
        feed_address="http://example.invalid/kh-regression.xml",
        defaults={"feed_title": "KH Regression Feed", "feed_link": "http://example.invalid"},
    )
    feed.feed_title = "KH Regression Feed"
    feed.last_update = timezone.now()
    feed.save()
    now = timezone.now()
    story = MStory.objects.filter(story_guid="kh-regression-story").first() or MStory()
    story.story_feed_id = feed.pk
    story.story_guid = "kh-regression-story"
    story.story_title = STORY_TITLE
    story.story_permalink = "https://example.invalid/kh-regression-story"
    story.story_content_z = zlib.compress(("<p>%s</p>" % QUOTE).encode("utf-8"))
    story.story_date = now - datetime.timedelta(minutes=5)
    story.save()
    starred, _story = _ensure_starred_story(user, story.story_hash)
    if starred is None:
        raise SystemExit("could not create synthetic saved story")
    highlight = {
        "id": HIGHLIGHT_ID,
        "idempotency_key": "kh-fixture-highlight-1",
        "quote": QUOTE,
        "prefix": "",
        "suffix": "",
        "start": 3,
        "end": 3 + len(QUOTE),
        "content_hash": "kh-content-hash-1",
        "language": "en",
        "representation": "original",
        "note": INITIAL_NOTE,
        "created_at": INITIAL_UPDATED_AT,
        "updated_at": INITIAL_UPDATED_AT,
    }
    starred.story_title = STORY_TITLE
    starred.story_permalink = "https://example.invalid/kh-regression-story"
    starred.user_notes = ARTICLE_NOTE
    starred.user_tags = [TAG]
    starred.highlights = [highlight]
    starred.starred_date = now
    starred.save()
    StoryTag.add(user.pk, starred.story_hash, TAG)
    starred.refresh_from_db()

    env_lines = [
        "KH_USERNAME=%s" % USERNAME,
        "KH_PASSWORD=%s" % PASSWORD,
        "KH_STORY_HASH=%s" % starred.story_hash,
        "KH_HIGHLIGHT_ID=%s" % HIGHLIGHT_ID,
        "KH_INITIAL_NOTE=%s" % INITIAL_NOTE,
        "KH_INITIAL_UPDATED_AT=%s" % INITIAL_UPDATED_AT,
        "KH_ARTICLE_NOTE=%s" % ARTICLE_NOTE,
        "KH_TAG=%s" % TAG,
        "KH_NOTE_A=%s" % NOTE_A,
        "KH_NOTE_B=%s" % NOTE_B,
        "KH_NOTE_C=%s" % NOTE_C,
        "KH_NOTE_D=%s" % NOTE_D,
    ]
    pathlib.Path(args.env_file).write_text("\n".join(env_lines) + "\n")
    manifest = {
        "schema": "kh-fixture-manifest-v1",
        "variant": args.variant,
        "username": USERNAME,
        "db_name": db_name,
        "redis_port": os.environ.get("REDIS_PORT"),
        "feed_id": feed.pk,
        "feed_title": feed.feed_title,
        "story_guid": "kh-regression-story",
        "story_hash": starred.story_hash,
        "story_title": STORY_TITLE,
        "highlight_id": HIGHLIGHT_ID,
        "initial_note": INITIAL_NOTE,
        "initial_updated_at": INITIAL_UPDATED_AT,
        "article_note": ARTICLE_NOTE,
        "tag": TAG,
        "quote": QUOTE,
        "start": 3,
        "end": 3 + len(QUOTE),
        "content_hash": "kh-content-hash-1",
        "starred_updated_initial": starred.starred_updated.isoformat(),
        "note_a": NOTE_A,
        "note_b": NOTE_B,
        "note_c": NOTE_C,
        "note_d": NOTE_D,
        "highlight_count": len(starred.highlights),
    }
    pathlib.Path(args.manifest).write_text(json.dumps(manifest, indent=2) + "\n")
    print(json.dumps({"schema": manifest["schema"], "variant": manifest["variant"], "db_name": manifest["db_name"], "highlight_count": manifest["highlight_count"]}, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
