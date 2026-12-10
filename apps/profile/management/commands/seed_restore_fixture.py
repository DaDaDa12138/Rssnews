"""Create a deterministic, synthetic data set for restore and upgrade drills.

The fixture never touches real subscriptions: it owns one user, one feed and one
story, all with a ``restore-fixture`` prefix, so a drill database can be checked
end to end (login, subscription, read state, star, tag, rule, AI summary and digest)
without copying personal data into a report.
"""

import datetime
import pathlib

import redis
from django.conf import settings
from django.contrib.auth.models import User
from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.reader.models import AIDigest, FeedRule, StoryTag, UserSubscription, UserSubscriptionFolders
from apps.reader.models import StorySummary
from apps.rss_feeds.models import Feed, MStarredStory, MStory

USERNAME = "restore_probe"
PASSWORD = "restore-pass-123"
FEED_HASH = "restorefixture01"
STORY_HASH = "restorefixture01:restore-story-1"
FOLDER = "Restore Folder"


class Command(BaseCommand):
    help = "Seed the synthetic restore-drill fixture (idempotent)."

    def handle(self, *args, **options):
        user, _ = User.objects.get_or_create(username=USERNAME)
        user.set_password(PASSWORD)
        user.email = "restore-probe@example.invalid"
        user.save()

        now = timezone.now()
        feed = Feed.objects.filter(feed_address="https://example.com/restore-fixture.xml").first()
        if feed is None:
            feed = Feed(
                feed_address="https://example.com/restore-fixture.xml",
                feed_link="https://example.com/restore-fixture",
                feed_title="Restore Fixture Feed",
                last_update=now,
                next_scheduled_update=now + datetime.timedelta(hours=1),
                last_story_date=now,
                active=True,
                known_good=True,
            )
            feed.save()

        story_hash = MStory.feed_guid_hash_unsaved(feed.pk, "restore-story-1")
        MStory.objects.filter(story_guid="restore-story-1").delete()
        MStory.objects.create(
            story_hash=story_hash,
            story_feed_id=feed.pk,
            story_title="Restore fixture story",
            story_content="<p>Body that must survive the restore.</p>",
            story_permalink="https://example.com/restore-fixture/story",
            story_guid="restore-story-1",
            story_date=now,
            story_text="Body that must survive the restore.",
        )

        sub, _ = UserSubscription.objects.get_or_create(user=user, feed=feed)
        sub.active = True
        sub.save()
        layout, _ = UserSubscriptionFolders.objects.get_or_create(user=user)
        layout.folders = '[{"%s": [%s]}]' % (FOLDER, feed.pk)
        layout.save()

        MStarredStory.objects.update_or_create(
            user_id=user.pk,
            story_guid="restore-story-1",
            defaults={
                "story_feed_id": feed.pk,
                "story_guid": "restore-story-1",
                "story_date": now,
                "story_title": "Restore fixture story",
                "story_permalink": "https://example.com/restore-fixture/story",
            },
        )
        StoryTag.objects.get_or_create(user=user, story_hash=story_hash, tag="restore")
        FeedRule.objects.get_or_create(
            user=user,
            feed_id=feed.pk,
            field="title",
            operator="contains",
            value="fixture",
            defaults={"action": "mark_read"},
        )
        StorySummary.objects.update_or_create(
            story_hash=story_hash,
            style="brief",
            defaults={"summary": "Fixture summary survives.", "fingerprint": "restore-fixture"},
        )
        AIDigest.objects.update_or_create(
            user=user,
            window_hours=24,
            defaults={
                "status": "done",
                "overview": "Fixture overview.",
                "sections": [
                    {
                        "title": "Restore Fixture Feed",
                        "stories": [
                            {
                                "hash": story_hash,
                                "title": "Restore fixture story",
                                "sources": [story_hash],
                            }
                        ],
                    }
                ],
                "story_count": 1,
            },
        )

        client = redis.Redis(connection_pool=settings.REDIS_POOL)
        client.sadd("RS:%s" % user.pk, story_hash)

        media_dir = pathlib.Path(settings.MEDIA_ROOT) / "restore-fixture"
        media_dir.mkdir(parents=True, exist_ok=True)
        (media_dir / "marker.txt").write_text("restore-fixture-media\n", encoding="utf-8")

        self.stdout.write(
            self.style.SUCCESS(
                "seeded user=%s feed=%s story=%s media=%s" % (USERNAME, feed.pk, story_hash, media_dir)
            )
        )
