"""Replay one recorded feed through the real FetchFeed/ProcessFeed path.

R40 runs this command twice against independent PostgreSQL databases and Redis
instances, once with ``python`` and once with ``rust_canary``.  It intentionally
uses a stub HTTP response: the publisher is never contacted, while parsing,
story hashing, feed metadata, unread state, saved-story state and idempotent
replay all use the production code paths.
"""

import collections
import hashlib
import json
import os
import re

from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.test.utils import CaptureQueriesContext

from apps.reader.models import UserSubscription, UserSubscriptionFolders
from apps.rss_feeds import feed_diagnostics
from apps.rss_feeds.models import Feed, MStarredStory, MStory
from utils.feed_fetcher import FetchFeed, ProcessFeed


class StubResponse:
    status_code = 200

    def __init__(self, address, content):
        self.url = address
        self.content = content
        self.headers = {
            "Content-Type": "application/rss+xml; charset=utf-8",
            "Content-Length": str(len(content)),
        }

    def __bool__(self):
        return True


def _write_counts(context):
    counts = collections.Counter()
    for query in context.captured_queries:
        match = re.match(r"\s*(INSERT|UPDATE|DELETE)\s+(?:INTO\s+|FROM\s+)?([A-Za-z0-9_]+)", query["sql"], re.I)
        if match:
            counts["%s:%s" % (match.group(1).upper(), match.group(2).lower())] += 1
    return dict(sorted(counts.items()))


def _content_hash(story):
    content = story.story_content_str or ""
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def _story_row(story):
    return {
        "story_hash": story.story_hash,
        "story_guid": story.story_guid,
        "title": story.story_title,
        "permalink": story.story_permalink,
        "date": story.story_date.isoformat() if story.story_date else None,
        "author": story.story_author_name,
        "tags": story.story_tags,
        "content_type": story.story_content_type,
        "content_sha256": _content_hash(story),
        "content_bytes": len(story.story_content_str or ""),
        "image_urls": story.image_urls,
    }


class Command(BaseCommand):
    help = "Replay a recorded feed through FetchFeed/ProcessFeed for R40 ingest equivalence."

    def add_arguments(self, parser):
        parser.add_argument("--feed-file", required=True)
        parser.add_argument("--mode", choices=["python", "rust_canary"], required=True)
        parser.add_argument("--output", required=True)
        parser.add_argument("--address", default="http://example.com/r40-replay.xml")
        parser.add_argument("--username", default="r40replay")

    def handle(self, *args, **options):
        if os.environ.get("R40_REPLAY") != "1":
            raise CommandError("R40_REPLAY=1 is required")
        db_name = connection.settings_dict.get("NAME", "")
        if "r40_replay" not in db_name:
            raise CommandError("refusing replay outside an r40_replay database: %s" % db_name)

        raw = open(options["feed_file"], "rb").read()
        address = options["address"]
        os.environ["RSSNEWS_FEED_PARSER_MODE"] = options["mode"]
        os.environ["RSSNEWS_FEED_PARSER_BINARY"] = os.environ.get(
            "RSSNEWS_FEED_PARSER_BINARY", "/srv/newsblur/rust/target/release/feed_core"
        )

        from django.contrib.auth.models import User

        user, _ = User.objects.get_or_create(username=options["username"])
        feed, _ = Feed.objects.get_or_create(
            feed_address=address,
            defaults={"feed_title": "R40 replay feed", "feed_link": "https://example.com/"},
        )
        UserSubscription.objects.update_or_create(
            user=user, feed=feed, defaults={"active": True}
        )
        UserSubscriptionFolders.objects.update_or_create(
            user=user, defaults={"folders": json.dumps([feed.pk])}
        )
        os.environ["RSSNEWS_FEED_PARSER_ALLOWLIST"] = str(feed.pk)

        calls = []

        def fake_get(url, **kwargs):
            calls.append(url)
            return StubResponse(address, raw)

        from unittest import mock

        from utils import feed_fetcher

        def one_refresh():
            with CaptureQueriesContext(connection) as queries:
                with mock.patch.object(feed_fetcher, "safe_requests_get", side_effect=fake_get):
                    status, fpf = FetchFeed(feed.pk, {"force": True, "verbose": False, "updates_off": False}).fetch()
                    if not fpf:
                        raise CommandError("FetchFeed returned no parsed feed: %s" % status)
                    ret_values = ProcessFeed(
                        feed.pk, fpf, {"force": True, "verbose": False, "updates_off": False}
                    ).process()
            diagnostic = feed_diagnostics.load_parser_result(feed.pk) or {}
            return {
                "fetch_status": status,
                "process": ret_values,
                "write_counts": _write_counts(queries),
                "diagnostic": {
                    key: diagnostic.get(key)
                    for key in (
                        "schema", "protocol_version", "mode", "effective_mode",
                        "used", "rust_attempted", "rust_ok", "fallback", "error",
                        "mismatches", "entries",
                    )
                },
            }

        first = one_refresh()
        stories = list(MStory.objects.filter(story_feed_id=feed.pk).order_by("story_guid"))
        if not stories:
            raise CommandError("replay produced no stories")
        # Seed one saved story between refreshes; the second refresh must not overwrite it.
        saved = stories[0]
        MStarredStory.objects.update_or_create(
            user_id=user.pk,
            story_guid=saved.story_guid,
            defaults={
                "starred_date": saved.story_date,
                "story_feed_id": feed.pk,
                "story_date": saved.story_date,
                "story_title": saved.story_title,
                "story_content_z": saved.story_content_z,
                "story_guid": saved.story_guid,
                "story_hash": saved.story_hash,
                "story_permalink": saved.story_permalink,
                "story_author_name": saved.story_author_name,
                "story_tags": saved.story_tags,
            },
        )
        second = one_refresh()
        stories = list(MStory.objects.filter(story_feed_id=feed.pk).order_by("story_guid"))
        feed.refresh_from_db()
        subscription = UserSubscription.objects.get(user=user, feed=feed)
        starred = list(MStarredStory.objects.filter(user_id=user.pk).order_by("story_guid"))

        payload = {
            "mode": options["mode"],
            "db": db_name,
            "address": address,
            "feed": {
                "id": feed.pk,
                "title": feed.feed_title,
                "link": feed.feed_link,
                "tagline": getattr(getattr(feed, "data", None), "feed_tagline", None),
                "language": getattr(feed, "feed_language", None),
            },
            "stories": [_story_row(story) for story in stories],
            "subscription": {
                "active": subscription.active,
                "unread_positive": subscription.unread_count_positive,
                "unread_neutral": subscription.unread_count_neutral,
                "unread_negative": subscription.unread_count_negative,
            },
            "starred": [
                {"story_guid": story.story_guid, "story_hash": story.story_hash, "title": story.story_title}
                for story in starred
            ],
            "fetch_calls": len(calls),
            "first": first,
            "second": second,
        }
        with open(options["output"], "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, sort_keys=True)
        self.stdout.write(json.dumps({"mode": options["mode"], "stories": len(stories), "output": options["output"]}))
