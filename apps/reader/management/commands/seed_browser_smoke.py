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

from apps.reader.models import AIDigest, SavedSearch, StoryTag, UserSubscription, UserSubscriptionFolders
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
        story = MStory.objects.filter(story_guid="r18-smoke-guid").first()
        if story is None:
            story = MStory()
        story.story_feed_id = feed.pk
        story.story_guid = "r18-smoke-guid"
        story.story_title = "Grid stable after the storm, operator says"
        story.story_permalink = "https://example.invalid/r18-smoke"
        story.story_content_z = zlib.compress(body.encode("utf-8"))
        story.story_date = now - datetime.timedelta(hours=1)
        story.save()
        story_hash = story.story_hash
        UserSubscription.objects.update_or_create(
            user=user, feed=feed,
            defaults={"active": True, "unread_count_positive": 1, "oldest_unread_story_date": story.story_date},
        )
        world, _ = Feed.objects.get_or_create(
            feed_address="http://example.invalid/r20-smoke.xml",
            defaults={"feed_title": "R20 Smoke World", "feed_link": "http://example.invalid"},
        )
        world.feed_title = "R20 Smoke World"
        world.last_update = timezone.now()
        world.save()
        UserSubscription.objects.update_or_create(
            user=user, feed=world,
            defaults={"active": True, "unread_count_positive": 1, "oldest_unread_story_date": now - datetime.timedelta(hours=2)},
        )
        UserSubscriptionFolders.objects.update_or_create(
            user=user, defaults={"folders": json.dumps([feed.pk, world.pk])}
        )
        for index in range(28):
            extra = MStory.objects.filter(story_guid="r20-smoke-%02d" % index).first() or MStory()
            extra.story_feed_id = feed.pk
            extra.story_guid = "r20-smoke-%02d" % index
            extra.story_title = "Regional grid update %02d" % index
            extra.story_permalink = "https://example.invalid/r20-smoke-%02d" % index
            extra.story_content_z = zlib.compress(
                ("<p>Grid operators published update %02d after the storm.</p>" % index).encode("utf-8")
            )
            extra.story_date = now - datetime.timedelta(hours=3 + index)
            extra.save()
        zh_story = MStory.objects.filter(story_guid="r20-smoke-zh").first() or MStory()
        zh_story.story_feed_id = world.pk
        zh_story.story_guid = "r20-smoke-zh"
        zh_story.story_title = "港口恢复通航"
        zh_story.story_permalink = "https://example.invalid/r20-smoke-zh"
        zh_story.story_content_z = zlib.compress(
            "<p>检查人员完成码头检查，货船开始进港，港口恢复通航。</p>".encode("utf-8")
        )
        zh_story.story_date = now - datetime.timedelta(hours=2)
        zh_story.save()
        zh_saved = MStarredStory.objects.filter(user_id=user.pk, story_guid=zh_story.story_guid).first() or MStarredStory(
            user_id=user.pk, story_guid=zh_story.story_guid
        )
        zh_saved.starred_date = now - datetime.timedelta(days=1)
        zh_saved.starred_updated = now - datetime.timedelta(days=1)
        zh_saved.story_feed_id = world.pk
        zh_saved.story_date = zh_story.story_date
        zh_saved.story_title = zh_story.story_title
        zh_saved.story_permalink = zh_story.story_permalink
        zh_saved.story_hash = zh_story.story_hash
        zh_saved.story_content_z = zh_story.story_content_z
        zh_saved.story_original_content_z = zh_story.story_content_z
        zh_text = "检查人员完成码头检查，货船开始进港，港口恢复通航。"
        zh_start = zh_text.find("货船开始进港")
        zh_saved.user_notes = "中文笔记：核对港口检查结果。"
        zh_saved.highlights = [{
            "id": "r20-smoke-zh-highlight",
            "quote": "货船开始进港",
            "prefix": "，",
            "suffix": "，港口恢复通航",
            "start": zh_start,
            "end": zh_start + len("货船开始进港"),
            "content_hash": "r20-smoke-zh",
            "language": "zh-Hans",
            "representation": "original",
            "note": "核对港口检查结果",
        }, {
            "id": "r20-smoke-orphan",
            "quote": "This sentence was removed from the article.",
            "prefix": "",
            "suffix": "",
            "start": 0,
            "end": 0,
            "content_hash": "r20-smoke-orphan",
            "language": "en",
            "representation": "original",
            "note": "Kept after the article changed.",
        }]
        zh_saved.save()
        StoryTag.objects.update_or_create(
            user_id=user.pk, story_hash=zh_story.story_hash, tag="港口", defaults={}
        )
        starred = MStarredStory.objects.filter(user_id=user.pk, story_guid=story.story_guid).first()
        if starred is None:
            starred = MStarredStory(user_id=user.pk, story_guid=story.story_guid)
        starred.starred_date = now
        starred.starred_updated = now
        starred.story_feed_id = feed.pk
        starred.story_date = story.story_date
        starred.story_title = story.story_title
        starred.story_permalink = story.story_permalink
        starred.story_hash = story_hash
        starred.highlights = [{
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
        }]
        starred.save()

        # R23 browser coverage: a topic with one article past its cursor, so the
        # new-count bar, snapshot-bound mark-seen and archive jump can be driven
        # in the final image without creating rows from the browser.
        topic, _ = SavedSearch.objects.update_or_create(
            user=user,
            name="Smoke R23 topic",
            defaults={
                "query": "grid",
                "kind": SavedSearch.KIND_TOPIC,
                "scope": SavedSearch.SCOPE_ALL,
                "order": "newest",
                "active": True,
            },
        )
        from apps.reader.views.saved_searches import (
            _topic_feed_ids,
            _topic_max_id,
            _topic_overlap_hashes,
            _topic_version,
        )
        topic_feed_ids = _topic_feed_ids(topic, user)
        max_id = _topic_max_id(topic, user, topic_feed_ids)
        topic.cursor_story_id = max(int(max_id) - 1, 0)
        topic.query_version = _topic_version(topic, topic_feed_ids)
        topic.baseline_at = now
        topic.seen_overlap = _topic_overlap_hashes(
            topic, user, topic_feed_ids, topic.cursor_story_id
        )
        topic.save(update_fields=[
            "cursor_story_id", "query_version", "baseline_at", "seen_overlap", "updated"
        ])
        source = {
            "hash": story_hash,
            "title": story.story_title,
            "permalink": story.story_permalink,
            "date": story.story_date.isoformat(),
            "feed_id": feed.pk,
            "saved": True,
            "in_library": True,
            "notes": "",
        }
        research = AIDigest.objects.filter(
            user=user, input_kind="research", options__question="What changed on the grid?"
        ).first()
        if research is None:
            research = AIDigest(user=user, input_kind="research")
        research.window_hours = 24
        research.since = now - datetime.timedelta(hours=24)
        research.until = now
        research.feed_ids = [feed.pk]
        research.options = {
            "question": "What changed on the grid?",
            "include_notes": True,
            "context_notes_included": True,
            "selection": {"hashes": [story_hash], "count": 1},
        }
        research.input_manifest = {"story_hashes": [story_hash]}
        research.overview = (
            "The regional grid remained stable after the storm, and two substations were restored before dawn. [1]"
        )
        research.sections = [{"title": "Sources", "stories": [source]}]
        research.story_count = 1
        research.model_name = "synthetic-r23-smoke"
        research.bullets = []
        research.status = "done"
        research.save()
        brief = AIDigest.objects.filter(
            user=user, input_kind="scheduled", options__title="Smoke R23 brief"
        ).first()
        if brief is None:
            brief = AIDigest(user=user, input_kind="scheduled")
        brief.window_hours = 24
        brief.since = now - datetime.timedelta(hours=24)
        brief.until = now
        brief.feed_ids = [feed.pk]
        brief.options = {"title": "Smoke R23 brief", "context_notes_included": False, "include_notes": False}
        brief.input_manifest = {"story_hashes": [story_hash]}
        brief.overview = "The grid stayed stable after the storm. [1]"
        brief.sections = [{
            "title": "Grid",
            "line": "Two substations were restored before dawn. [1]",
            "stories": [{
                "title": story.story_title,
                "permalink": story.story_permalink,
                "feed_title": feed.feed_title,
            }],
            "citations": {story_hash: {
                "title": story.story_title,
                "permalink": story.story_permalink,
            }},
        }]
        brief.story_count = 1
        brief.model_name = "synthetic-r23-smoke"
        brief.bullets = [{"label": "Grid", "text": "The grid stayed stable.", "sources": [story_hash]}]
        brief.status = "done"
        brief.save()
        self.stdout.write("seeded %s with feed %s and story %s" % (username, feed.pk, story_hash))
