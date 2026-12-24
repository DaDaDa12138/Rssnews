"""Seed the isolated R54 browser-behavior fixture.

Only runs when R54_BROWSER_SEED=1.  The fixture has three stories with a saved
full-text copy (one of them sits in the middle of the grid, so the reader can
move to a previous and a next story) and one RSS-only story used as the layout
canvas for the table/long-URL fixtures.  CI never assumes a primary key: the
feed id and story guids are written to an env file.
"""

import datetime
import json
import os
import zlib

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.reader.models import UserSubscription, UserSubscriptionFolders
from apps.rss_feeds import fulltext_cache
from apps.rss_feeds.models import Feed, MStory


class Command(BaseCommand):
    help = "Create the R54 browser-behavior user, feed, stories and saved full texts."

    def add_arguments(self, parser):
        parser.add_argument("--username", default="r54reader")
        parser.add_argument("--password", default="r54-reader-password")
        parser.add_argument("--env-file", default="")

    def handle(self, *args, **options):
        if os.environ.get("R54_BROWSER_SEED") != "1":
            raise CommandError("R54_BROWSER_SEED=1 is required; refusing to seed outside the isolated test database.")
        username = options["username"]
        user, _ = User.objects.get_or_create(username=username, defaults={"email": "%s@example.invalid" % username})
        user.set_password(options["password"])
        user.save()
        profile = user.profile
        profile.preferences = json.dumps({"language": "en", "story_fulltext_preference": "cached"})
        profile.timezone = "Asia/Shanghai"
        profile.tutorial_finished = True
        profile.save()

        feed, _ = Feed.objects.get_or_create(
            feed_address="http://example.invalid/r54-browser.xml",
            defaults={"feed_title": "R54 Browser Feed", "feed_link": "http://example.invalid"},
        )
        feed.feed_title = "R54 Browser Feed"
        feed.last_update = timezone.now()
        feed.save()
        now = timezone.now()

        def upsert(guid, title, body, minutes_ago):
            story = MStory.objects.filter(story_guid=guid).first() or MStory()
            story.story_feed_id = feed.pk
            story.story_guid = guid
            story.story_title = title
            story.story_permalink = "https://example.invalid/%s" % guid
            story.story_content_z = zlib.compress(body.encode("utf-8"))
            story.story_date = now - datetime.timedelta(minutes=minutes_ago)
            story.save()
            return story

        # Newest first in the grid: A, B (identity), C, layout (RSS only).
        story_a = upsert("r54-cached-a", "R54 cached fulltext A", "<p>R54 A RSS body.</p>", 1)
        story_b = upsert("r54-cached-b", "R54 cached fulltext B", "<p>R54 B RSS body.</p>", 2)
        story_c = upsert("r54-cached-c", "R54 cached fulltext C", "<p>R54 C RSS body.</p>", 3)
        story_layout = upsert("r54-layout", "R54 RSS-only layout story", "<p>R54 layout RSS body.</p>", 4)

        for story in (story_a, story_b, story_c):
            text = (
                "<p>SAVED_FULLTEXT_%s: 这是已保存的全文段落，用于验证缓存全文请求不会被取消。</p>"
                "<p>Second paragraph with a long token ABCDEFGHIJKLMNOPQRSTUVWXYZABCDEFGHIJKLMNOPQRSTUVWXYZ.</p>"
            ) % story.story_hash
            revision = fulltext_cache.text_revision(text)
            story.original_text_z = zlib.compress(text.encode("utf-8"))
            story.original_text_meta = {
                "status": "saved",
                "reason": "quality_better",
                "candidate": {"chars": len(text), "score": 0.9, "paragraphs": 2},
                "fetched_at": now.isoformat(),
                "cache_revision": revision,
                "content_sha256": revision,
                "chars": len(text),
                "cache_valid": True,
                "cache_reason": "",
            }
            story.save()

        story_layout.original_text_z = None
        story_layout.original_text_meta = {}
        story_layout.save()

        UserSubscription.objects.update_or_create(
            user=user, feed=feed,
            defaults={"active": True, "unread_count_positive": 4,
                      "oldest_unread_story_date": now - datetime.timedelta(minutes=4)},
        )
        UserSubscriptionFolders.objects.update_or_create(
            user=user, defaults={"folders": json.dumps([feed.pk])}
        )

        lines = [
            "R54_FEED_ID=%s" % feed.pk,
            "R54_GUID_A=%s" % story_a.story_guid,
            "R54_GUID_B=%s" % story_b.story_guid,
            "R54_GUID_C=%s" % story_c.story_guid,
            "R54_GUID_LAYOUT=%s" % story_layout.story_guid,
            "R54_USERNAME=%s" % username,
            "R54_PASSWORD=%s" % options["password"],
        ]
        if options["env_file"]:
            with open(options["env_file"], "w", encoding="utf-8") as handle:
                handle.write("\n".join(lines) + "\n")
        self.stdout.write("\n".join(lines))
