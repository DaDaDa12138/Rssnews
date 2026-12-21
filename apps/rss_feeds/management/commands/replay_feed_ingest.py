"""Replay recorded feeds through the real FetchFeed/ProcessFeed path (R41).

R41 requires two physically separate test databases and Redis instances, exact
database names (``r41_replay_python``, ``r41_replay_rust`` and ``r41_replay_rust_first``), a local Redis
port explicitly selected by ``R41_REPLAY_REDIS_PORT`` and the test settings
module.  No publisher is contacted: ``safe_requests_get`` is stubbed inside
the refresh.  The payload records story content hashes, feed metadata, saved
and read state, DML write counters and parser attempt diagnostics so the two
runs can be compared without production access.
"""

import collections
import contextlib
import hashlib
import json
import os
import re

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.test.utils import CaptureQueriesContext

from apps.reader.models import RUserStory, UserSubscription, UserSubscriptionFolders
from apps.rss_feeds import feed_diagnostics
from apps.rss_feeds.models import Feed, MStarredStory, MStory
from utils.feed_fetcher import FetchFeed, ProcessFeed


class StubResponse:
    status_code = 200

    def __init__(self, address, content):
        self.url = address
        self.content = content
        content_type = (
            "application/atom+xml; charset=utf-8"
            if b"<feed" in content[:200] or b"<feed " in content[:200]
            else "application/rss+xml; charset=utf-8"
        )
        self.headers = {
            "Content-Type": content_type,
            "Content-Length": str(len(content)),
        }

    def __bool__(self):
        return True


def _table_from_sql(sql):
    """Return a stable table label for a DML statement, or unknown:<kind>."""
    text = sql.strip()
    if not text:
        return None
    first = text.split(None, 1)[0].upper()
    if first not in {"INSERT", "UPDATE", "DELETE"}:
        if first == "WITH":
            return "unknown:cte"
        return None
    match = re.match(
        r"^(?:INSERT|UPDATE|DELETE)\s+(?:INTO\s+|FROM\s+)?"
        r"(?:(?:\"?[A-Za-z0-9_]+\"?)\s*\.\s*)?\"?([A-Za-z0-9_]+)\"?",
        text,
        re.I,
    )
    if not match:
        return "unknown:%s" % first.lower()
    return match.group(1).lower()


def _write_counts(context):
    counts = collections.Counter()
    for query in context.captured_queries:
        table = _table_from_sql(query["sql"])
        if table:
            verb = query["sql"].strip().split(None, 1)[0].upper()
            if verb == "WITH":
                verb = "WITH"
            counts["%s:%s" % (verb, table)] += 1
    return dict(sorted(counts.items()))


def _content_hash(story):
    content = story.story_content_str or ""
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def _story_row(story):
    return {
        "story_hash": story.story_hash,
        "story_guid": story.story_guid,
        "story_feed_id": story.story_feed_id,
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


def _read_keys(user_id, feed_id):
    import redis

    client = redis.Redis(connection_pool=settings.REDIS_STORY_HASH_POOL)
    return sorted(client.smembers("RS:%s:%s" % (user_id, feed_id)))


class Command(BaseCommand):
    help = "Replay recorded feeds through FetchFeed/ProcessFeed for R41 ingest equivalence."

    def add_arguments(self, parser):
        parser.add_argument("--feed-file", action="append", required=True)
        parser.add_argument("--update-file")
        parser.add_argument("--mode", choices=["python", "rust_canary", "rust_first"], required=True)
        parser.add_argument("--output", required=True)
        parser.add_argument("--address", default="http://example.com/r41-replay/")
        parser.add_argument("--username", default="r41replay")

    def _check_isolation(self):
        if os.environ.get("R41_REPLAY") != "1":
            raise CommandError("R41_REPLAY=1 is required")
        if not getattr(settings, "R02_TEST_ISOLATION", False):
            raise CommandError("newsblur_web.settings_test isolation is required")
        db_name = connection.settings_dict.get("NAME", "")
        if not re.fullmatch(r"r41_replay_(?:python|rust|rust_first)", db_name):
            raise CommandError(
                "refusing replay outside exact test database r41_replay_python/rust/rust_first: %s" % db_name
            )
        redis_host = os.environ.get("REDIS_HOST", "")
        redis_port = os.environ.get("REDIS_PORT", "")
        selected_port = os.environ.get("R41_REPLAY_REDIS_PORT", "")
        if redis_host not in {"127.0.0.1", "localhost"} or redis_port != selected_port:
            raise CommandError("R41_REPLAY requires local REDIS_HOST and explicit matching R41_REPLAY_REDIS_PORT")
        if redis_port not in {"6379", "6380", "6381"}:
            raise CommandError("R41_REPLAY Redis port must be the isolated 6379/6380/6381 instance")
        return db_name

    def handle(self, *args, **options):
        db_name = self._check_isolation()
        base_address = options["address"].rstrip("/") + "/"
        files = options["feed_file"]
        update_file = options.get("update_file")
        raw_files = [open(path, "rb").read() for path in files]
        update_bytes = open(update_file, "rb").read() if update_file else None
        os.environ["RSSNEWS_FEED_PARSER_MODE"] = "rust_canary" if options["mode"] == "rust_first" else options["mode"]
        os.environ["RSSNEWS_FEED_PARSER_BINARY"] = os.environ.get(
            "RSSNEWS_FEED_PARSER_BINARY", "/srv/newsblur/rust/target/release/feed_core"
        )

        from utils import feed_parser_adapter as adapter
        original_canary_result = adapter._canary_result
        if options["mode"] == "rust_first":
            def rust_first_result(payload, python_result=None):
                if python_result is None:
                    return original_canary_result(payload)
                return adapter._rust_first_candidate(payload, getattr(python_result, "encoding", "utf-8") or "utf-8")
            adapter._canary_result = rust_first_result
        from django.contrib.auth.models import User

        if User.objects.filter(username=options["username"]).exists():
            raise CommandError(
                "replay requires an empty database; %s already exists" % options["username"]
            )
        user = User.objects.create_user(username=options["username"])
        feeds = []
        for index, raw in enumerate(raw_files):
            address = "%s%d.xml" % (base_address, index)
            feed, _ = Feed.objects.get_or_create(
                feed_address=address,
                defaults={"feed_title": "R41 replay feed %s" % index, "feed_link": "https://example.com/r41/"},
            )
            UserSubscription.objects.update_or_create(user=user, feed=feed, defaults={"active": True})
            feeds.append((feed, address, raw))
        UserSubscriptionFolders.objects.update_or_create(
            user=user, defaults={"folders": json.dumps([feed.pk for feed, _, _ in feeds])}
        )
        os.environ["RSSNEWS_FEED_PARSER_ALLOWLIST"] = ",".join(str(feed.pk) for feed, _, _ in feeds)

        calls = []

        def make_fake_get(address, content):
            def fake_get(url, **kwargs):
                calls.append(url)
                return StubResponse(address, content)

            return fake_get

        from unittest import mock

        from utils import feed_fetcher

        def one_refresh(feed, address, raw, lease_lost=False):
            def fake_get(url, **kwargs):
                calls.append(url)
                return StubResponse(address, raw)

            with CaptureQueriesContext(connection) as queries:
                with mock.patch.object(feed_fetcher, "safe_requests_get", side_effect=fake_get):
                    fetch = FetchFeed(feed.pk, {"force": True, "verbose": False, "updates_off": False})
                    lease_patch = (
                        mock.patch.object(Feed, "add_update_stories", autospec=True, side_effect=_lease_wrapper)
                        if lease_lost
                        else contextlib.nullcontext()
                    )
                    with lease_patch:
                        status, fpf = fetch.fetch()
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
                        "mismatches", "entries", "source", "attempt_id", "ingest",
                    )
                },
            }

        def _lease_wrapper(self, *args, **kwargs):
            original = _lease_wrapper.original
            ret_values = original(self, *args, **kwargs)
            ret_values = dict(ret_values)
            ret_values["lease_lost"] = True
            return ret_values

        from apps.rss_feeds.models import Feed as FeedModel

        _lease_wrapper.original = FeedModel.add_update_stories

        per_feed = []
        for index, (feed, address, raw) in enumerate(feeds):
            first = one_refresh(feed, address, raw)
            stories = list(MStory.objects.filter(story_feed_id=feed.pk).order_by("story_hash"))
            if not stories:
                raise CommandError("replay produced no stories for feed %s: %s" % (feed.pk, json.dumps(first, default=str)))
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
            RUserStory.mark_read(user.pk, feed.pk, saved.story_hash)
            read_after_first = _read_keys(user.pk, feed.pk)
            # Second refresh applies one representative update to the first feed.
            second_raw = update_bytes if (index == 0 and update_bytes is not None) else raw
            second = one_refresh(feed, address, second_raw)
            third = one_refresh(feed, address, raw, lease_lost=(index == 0))
            after = list(MStory.objects.filter(story_feed_id=feed.pk).order_by("story_hash"))
            feed.refresh_from_db()
            subscription = UserSubscription.objects.get(user=user, feed=feed)
            per_feed.append({
                "feed": {
                    "id": feed.pk,
                    "title": feed.feed_title,
                    "link": feed.feed_link,
                    "tagline": getattr(getattr(feed, "data", None), "feed_tagline", None),
                    "language": getattr(getattr(feed, "data", None), "feed_language", None),
                },
                "stories": [_story_row(story) for story in after],
                "subscription": {
                    "active": subscription.active,
                    "unread_positive": subscription.unread_count_positive,
                    "unread_neutral": subscription.unread_count_neutral,
                    "unread_negative": subscription.unread_count_negative,
                },
                "read_keys": read_after_first,
                "first": first,
                "second": second,
                "third_lease_lost": third,
            })

        stars = list(
            MStarredStory.objects.filter(user_id=user.pk).order_by("story_guid", "story_hash")
        )
        # Recompute story rows after the R41 sequence so the top-level payload is
        # self-contained for cross-run diffs.
        all_stories = list(MStory.objects.filter(story_feed_id__in=[f.pk for f, _, _ in feeds]).order_by("story_feed_id", "story_hash"))
        starred_rows = [
            {
                "story_guid": story.story_guid,
                "story_hash": story.story_hash,
                "title": story.story_title,
                "content_sha256": hashlib.sha256((story.story_content_str or "").encode("utf-8")).hexdigest(),
            }
            for story in stars
        ]
        sub_rows = []
        for feed, _, _ in feeds:
            sub = UserSubscription.objects.get(user=user, feed=feed)
            sub_rows.append({
                "feed_id": feed.pk,
                "active": sub.active,
                "unread_positive": sub.unread_count_positive,
                "unread_neutral": sub.unread_count_neutral,
                "unread_negative": sub.unread_count_negative,
            })
        payload = {
            "mode": options["mode"],
            "db": db_name,
            "redis_port": os.environ.get("REDIS_PORT"),
            "address": base_address,
            "feeds": per_feed,
            "stories": [_story_row(story) for story in all_stories],
            "subscriptions": sub_rows,
            "starred": starred_rows,
            "fetch_calls": len(calls),
        }
        with open(options["output"], "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, sort_keys=True)
        if options["mode"] == "rust_first":
            adapter._canary_result = original_canary_result
        self.stdout.write(json.dumps({"mode": options["mode"], "feeds": len(feeds), "stories": len(all_stories), "output": options["output"]}))
