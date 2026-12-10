"""Assert that the synthetic restore fixture survived a backup/restore intact."""

import json
import pathlib

import redis
from django.conf import settings
from django.contrib.auth.models import User
from django.core.management.base import BaseCommand

from apps.reader.models import AIDigest, FeedRule, StorySummary, StoryTag, UserSubscription, UserSubscriptionFolders
from apps.rss_feeds.models import Feed, MStarredStory, MStory


class Command(BaseCommand):
    help = "Verify the restore-drill fixture end to end; exit 1 on any missing relation."

    def add_arguments(self, parser):
        parser.add_argument("--json", action="store_true", help="Emit a JSON object instead of text.")

    def handle(self, *args, **options):
        checks = {}
        user = User.objects.filter(username="restore_probe").first()
        checks["user"] = bool(user) and user.check_password("restore-pass-123")
        feed = Feed.objects.filter(feed_address="https://example.com/restore-fixture.xml").first()
        checks["feed"] = bool(feed)
        checks["subscription"] = bool(
            user and feed and UserSubscription.objects.filter(user=user, feed=feed, active=True).exists()
        )
        layout = UserSubscriptionFolders.objects.filter(user=user).first() if user else None
        checks["folder_layout"] = bool(layout and feed and str(feed.pk) in (layout.folders or ""))
        story = MStory.objects.filter(story_guid="restore-story-1").first()
        checks["story"] = bool(
            story
            and story.story_title == "Restore fixture story"
            and "must survive" in story.story_content_str
        )
        checks["starred"] = bool(
            user
            and MStarredStory.objects.filter(user_id=user.pk, story_guid="restore-story-1").exists()
        )
        checks["tag"] = bool(
            user
            and StoryTag.objects.filter(user=user, story_hash=story.story_hash if story else "", tag="restore").exists()
        )
        checks["rule"] = bool(
            user and FeedRule.objects.filter(user=user, feed_id=feed.pk if feed else 0, value="fixture").exists()
        )
        checks["summary"] = bool(
            story
            and StorySummary.objects.filter(
                story_hash=story.story_hash, fingerprint="restore-fixture"
            ).exists()
        )
        digest = AIDigest.objects.filter(user=user, overview="Fixture overview.").first() if user else None
        checks["digest_sources"] = bool(
            digest
            and digest.sections
            and digest.sections[0]["stories"][0]["sources"] == [story.story_hash if story else ""]
        )
        client = redis.Redis(connection_pool=settings.REDIS_POOL)
        checks["read_state"] = bool(
            user and story and client.sismember("RS:%s" % user.pk, story.story_hash)
        )
        marker = pathlib.Path(settings.MEDIA_ROOT) / "restore-fixture" / "marker.txt"
        checks["media"] = marker.exists() and marker.read_text(encoding="utf-8").strip() == "restore-fixture-media"

        ok = all(checks.values())
        payload = {"ok": ok, "checks": checks, "database": settings.DATABASES["default"]["NAME"]}
        if options["json"]:
            self.stdout.write(json.dumps(payload, ensure_ascii=False, sort_keys=True))
        else:
            for name, value in checks.items():
                self.stdout.write("%-16s %s" % (name, "OK" if value else "MISSING"))
        if not ok:
            raise SystemExit(1)
