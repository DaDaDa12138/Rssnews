"""Seed a disposable account for the candidate-image browser smoke.

Only runs when R18_SMOKE_SEED=1. The token is supplied by CI and the account is
created inside the isolated smoke database, never against production.
"""

import datetime
import json
import os
import zlib

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.reader.models import UserSubscription
from apps.rss_feeds.models import Feed, MStarredStory, MStory


class Command(BaseCommand):
    help = "Create the R18 browser-smoke user, feed, story and one anchored highlight."

    def add_arguments(self, parser):
        parser.add_argument("--username", default="smoke_r18")
        parser.add_argument("--token", required=True)

    def handle(self, *args, **options):
        if os.environ.get("R18_SMOKE_SEED") != "1":
            raise CommandError("R18_SMOKE_SEED=1 is required; refusing to seed outside the isolated smoke database.")
        username = options["username"]
        token = options["token"]
        user, _ = User.objects.get_or_create(username=username, defaults={"email": "%s@example.invalid" % username})
        user.set_password("smoke-only-password")
        user.save()
        profile = user.profile
        profile.preferences = json.dumps({"language": "zh-hans"})
        profile.timezone = "Asia/Shanghai"
        profile.secret_token = token
        profile.tutorial_finished = True
        profile.save()
        feed, _ = Feed.objects.get_or_create(
            feed_address="http://example.invalid/r18-smoke.xml",
            defaults={"feed_title": "R18 Smoke Feed", "feed_link": "http://example.invalid"},
        )
        feed.feed_title = "R18 Smoke Feed"
        feed.last_update = timezone.now()
        feed.save()
        now = timezone.now()
        body = (
            "<p>The regional power operator said the grid remains stable after the storm. "
            "Engineers restored two substations before dawn.</p>"
            "<p>Residents were asked to report downed lines and avoid damaged equipment.</p>"
        )
        story_hash = "%s:r18smoke" % feed.pk
        story, _ = MStory.objects.update_or_create(
            story_hash=story_hash,
            defaults={
                "story_feed_id": feed.pk,
                "story_guid": "r18-smoke-guid",
                "story_title": "Grid stable after the storm, operator says",
                "story_permalink": "https://example.invalid/r18-smoke",
                "story_content_z": zlib.compress(body.encode("utf-8")),
                "story_date": now - datetime.timedelta(hours=1),
            },
        )
        UserSubscription.objects.update_or_create(
            user=user, feed=feed,
            defaults={"active": True, "unread_count_positive": 1, "oldest_unread_story_date": story.story_date},
        )
        MStarredStory.objects.update_or_create(
            user_id=user.pk,
            story_guid=story.story_guid,
            defaults={
                "starred_date": now,
                "starred_updated": now,
                "story_feed_id": feed.pk,
                "story_date": story.story_date,
                "story_title": story.story_title,
                "story_permalink": story.story_permalink,
                "story_hash": story_hash,
                "highlights": [{
                    "id": "r18-smoke-highlight",
                    "quote": "Engineers restored two substations before dawn.",
                    "prefix": " ",
                    "suffix": " Residents were asked",
                    "start": 87,
                    "end": 138,
                    "content_hash": "r18-smoke",
                    "language": "en",
                    "representation": "original",
                    "note": "Check the substation count later.",
                    "created_at": now.isoformat(),
                    "updated_at": now.isoformat(),
                }],
            },
        )
        self.stdout.write("seeded %s with feed %s and story %s" % (username, feed.pk, story_hash))
