"""Synthetic regression for legacy river search unread-status scoping.

The search branch in apps/reader/views/stories.py must keep the legacy
per-feed unread membership semantics (including the 500-per-feed cap, the
subscription unread-count feed selection, and the clean-zU fast path) while
scanning only feeds that actually appear on the returned page.

All fixtures use only their own synthetic user/feed objects. Redis cleanup is
exact-key only; no prefix wildcard scans or database-wide flushes are used.
"""

import datetime
import json
import zlib
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth.models import User
from django.test import TestCase
import redis

from apps.analyzer.models import MClassifierFeed
from apps.reader.models import RUserStory, UserSubscription
from apps.rss_feeds.models import Feed, MStory


UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/126.0 Safari/537.36"


class RecordingPipeline:
    """Proxy a real redis-py pipeline and record commands only after execute()."""

    def __init__(self, pipeline, commands, pipelines):
        self._pipeline = pipeline
        self._commands = commands
        self._pending = []
        self.executed = False
        self.executed_commands = []
        self.queued_count = 0
        self.execute_attempts = 0
        self.execute_failures = 0
        pipelines.append(self)

    @property
    def pending_commands(self):
        return tuple(self._pending)

    def __getattr__(self, name):
        attr = getattr(self._pipeline, name)
        if not callable(attr):
            return attr
        if name == "execute":
            def execute(*args, **kwargs):
                self.execute_attempts += 1
                try:
                    result = attr(*args, **kwargs)
                except BaseException:
                    self.execute_failures += 1
                    raise
                self._commands.extend(self._pending)
                self.executed_commands.extend(self._pending)
                self._pending = []
                self.executed = True
                return result

            return execute

        def record(*args, **kwargs):
            attr(*args, **kwargs)
            self._pending.append((name, args, kwargs))
            self.queued_count += 1
            return self

        return record


class RecordingRedis:
    """Proxy a real Redis client for the story-hash pool only."""

    def __init__(self, client, recording):
        self._client = client
        self._commands = recording["commands"]
        self._pipelines = recording["pipelines"]

    def pipeline(self, *args, **kwargs):
        return RecordingPipeline(
            self._client.pipeline(*args, **kwargs), self._commands, self._pipelines
        )

    def __getattr__(self, name):
        attr = getattr(self._client, name)
        if not callable(attr):
            return attr

        def record(*args, **kwargs):
            result = attr(*args, **kwargs)
            self._commands.append((name, args, kwargs))
            return result

        return record


class RiverSearchUnreadScopeTests(TestCase):
    def setUp(self):
        self.r = redis.Redis(connection_pool=settings.REDIS_STORY_HASH_POOL)
        self._fixture_redis_keys = set()
        self.addCleanup(self.cleanup_redis)
        self.user = User.objects.create_user(
            "river-scope-r2", "river-scope-r2@example.com", "river-scope-pass"
        )
        self._own_redis_keys(
            "RS:%s" % self.user.pk,
            "uU:%s" % self.user.pk,
            "lRS:%s" % self.user.pk,
        )
        profile = self.user.profile
        profile.days_of_unread = 30
        profile.timezone = "UTC"
        profile.save()
        self.client.defaults["HTTP_USER_AGENT"] = UA
        self.client.force_login(self.user)
        self.feed_ids = []
        self.now = datetime.datetime.utcnow().replace(microsecond=0)
        self.base_date = self.now - datetime.timedelta(days=2)

    def _own_redis_keys(self, *keys):
        if not keys:
            return
        self._fixture_redis_keys.update(keys)
        self.r.delete(*keys)

    def cleanup_redis(self):
        keys = sorted(getattr(self, "_fixture_redis_keys", ()))
        if keys:
            self.r.delete(*keys)

    @staticmethod
    def score(date):
        return int(date.strftime("%s"))

    @staticmethod
    def projection(stories):
        return [
            (
                story["story_hash"],
                story["story_feed_id"],
                story["story_title"],
                story["read_status"],
            )
            for story in stories
        ]

    def make_feed(self, label):
        feed = Feed.objects.create(
            feed_address="http://river-scope-r2.example/%s.xml" % label,
            feed_title="River Scope R2 %s" % label,
            feed_link="http://river-scope-r2.example/%s" % label,
        )
        self.feed_ids.append(feed.pk)
        # MStory.save() calls sync_redis(), which creates F:<feed_id> and
        # zF:<feed_id>; register both before any story save so cleanup owns them
        # even if setup fails midway.
        self._own_redis_keys(
            "F:%s" % feed.pk,
            "RS:%s:%s" % (self.user.pk, feed.pk),
            "uU:%s:%s" % (self.user.pk, feed.pk),
            "zU:%s:%s" % (self.user.pk, feed.pk),
            "zF:%s" % feed.pk,
        )
        return feed

    def subscribe(self, feed, positive=1, neutral=0, negative=0, is_trained=False):
        return UserSubscription.objects.create(
            user=self.user,
            feed=feed,
            active=True,
            unread_count_positive=positive,
            unread_count_neutral=neutral,
            unread_count_negative=negative,
            is_trained=is_trained,
            mark_read_date=self.now - datetime.timedelta(days=60),
            needs_unread_recalc=False,
        )

    def make_story(self, feed, guid, title, date):
        return MStory.objects.create(
            story_feed_id=feed.pk,
            story_guid=guid,
            story_title=title,
            story_content_z=zlib.compress(b"<p>Body</p>"),
            story_date=date,
            story_permalink="https://river-scope-r2.example/%s" % guid,
        )

    def bulk_stories(self, feed, specs):
        rows = []
        for guid, title, date in specs:
            rows.append(
                MStory(
                    story_feed_id=feed.pk,
                    story_guid=guid,
                    story_hash=MStory.feed_guid_hash_unsaved(feed.pk, guid),
                    story_title=title,
                    story_content_z=zlib.compress(b"<p>Body</p>"),
                    story_text="body",
                    story_date=date,
                    story_permalink="https://river-scope-r2.example/%s" % guid,
                )
            )
        MStory.objects.bulk_create(rows, batch_size=200)
        return rows

    def seed_feed(
        self,
        feed,
        stories,
        read_feed=(),
        read_global=(),
        manual_unread=(),
        manual_unread_global=True,
        create_zU=False,
        zU_stories=None,
    ):
        zf = {story.story_hash: self.score(story.story_date) for story in stories}
        if zf:
            self.r.zadd("zF:%s" % feed.pk, zf)
        if read_feed:
            self.r.sadd("RS:%s:%s" % (self.user.pk, feed.pk), *read_feed)
        if read_global:
            self.r.sadd("RS:%s" % self.user.pk, *read_global)
        if manual_unread:
            wanted = set(manual_unread)
            scores = {
                story.story_hash: self.score(story.story_date)
                for story in stories
                if story.story_hash in wanted
            }
            self.r.zadd("uU:%s:%s" % (self.user.pk, feed.pk), scores)
            if manual_unread_global:
                self.r.zadd("uU:%s" % self.user.pk, scores)
        if create_zU:
            target_stories = stories if zU_stories is None else zU_stories
            zU_scores = {
                story.story_hash: self.score(story.story_date)
                for story in target_stories
            }
            if zU_scores:
                self.r.zadd("zU:%s:%s" % (self.user.pk, feed.pk), zU_scores)

    def read_state_snapshot(self):
        keys = [
            "RS:%s" % self.user.pk,
            "lRS:%s" % self.user.pk,
            "uU:%s" % self.user.pk,
        ]
        keys.extend("RS:%s:%s" % (self.user.pk, feed_id) for feed_id in self.feed_ids)
        keys.extend("uU:%s:%s" % (self.user.pk, feed_id) for feed_id in self.feed_ids)
        keys.extend("zF:%s" % feed_id for feed_id in self.feed_ids)
        snapshot = {}
        for key in keys:
            kind = self.r.type(key)
            if kind == "set":
                snapshot[key] = sorted(self.r.smembers(key))
            elif kind == "zset":
                snapshot[key] = sorted(
                    (member, float(score))
                    for member, score in self.r.zrange(key, 0, -1, withscores=True)
                )
            elif kind == "list":
                snapshot[key] = list(self.r.lrange(key, 0, -1))
            else:
                snapshot[key] = None
        return snapshot

    def derived_cache_snapshot(self):
        snapshot = {}
        for feed_id in self.feed_ids:
            key = "zU:%s:%s" % (self.user.pk, feed_id)
            if self.r.exists(key):
                snapshot[key] = sorted(
                    (member, float(score))
                    for member, score in self.r.zrange(key, 0, -1, withscores=True)
                )
            else:
                snapshot[key] = None
        return snapshot

    def search(self, recording=None, **params):
        params.setdefault("query", "needle")
        if recording is None:
            response = self.client.get("/reader/river_stories", params)
        else:
            recording.setdefault("commands", [])
            recording.setdefault("pipelines", [])
            original_redis = redis.Redis

            def factory(*args, **kwargs):
                client = original_redis(*args, **kwargs)
                if kwargs.get("connection_pool") is settings.REDIS_STORY_HASH_POOL:
                    return RecordingRedis(client, recording)
                return client

            with patch("apps.reader.models.redis.Redis", new=factory):
                response = self.client.get("/reader/river_stories", params)
        self.assertEqual(response.status_code, 200, response.content[:500])
        return json.loads(response.content)

    def test_search_read_status_matrix_matches_legacy_semantics(self):
        feed_a = self.make_feed("matrix-a")
        feed_b = self.make_feed("matrix-b")
        feed_c = self.make_feed("matrix-c")
        feed_d = self.make_feed("matrix-d")
        self.subscribe(feed_a, positive=10)
        self.subscribe(feed_b, positive=10)
        # Stale zero counts: the legacy subscription filter excludes this feed
        # while any other requested feed has positive unread counts.
        self.subscribe(feed_c, positive=0, neutral=0)
        UserSubscription.objects.create(
            user=self.user,
            feed=feed_d,
            active=False,
            unread_count_positive=10,
            mark_read_date=self.now - datetime.timedelta(days=60),
        )

        old_date = self.now - datetime.timedelta(days=60)
        future_date = self.now + datetime.timedelta(hours=48)
        a1 = self.make_story(feed_a, "m-a1", "Needle unread", self.base_date)
        a2 = self.make_story(
            feed_a, "m-a2", "Needle read both", self.base_date + datetime.timedelta(minutes=1)
        )
        a3 = self.make_story(
            feed_a, "m-a3", "Needle global only", self.base_date + datetime.timedelta(minutes=2)
        )
        a5 = self.make_story(
            feed_a, "m-a5", "Needle legacy uU inside", self.base_date + datetime.timedelta(minutes=3)
        )
        a6 = self.make_story(
            feed_a, "m-a6", "Needle legacy uU beyond", self.base_date + datetime.timedelta(minutes=4)
        )
        a7 = self.make_story(
            feed_a, "m-a7", "Needle legacy uU read", self.base_date + datetime.timedelta(minutes=5)
        )
        a8 = self.make_story(
            feed_a, "m-a8", "Needle beyond cutoff", self.base_date + datetime.timedelta(minutes=6)
        )
        a9 = self.make_story(
            feed_a, "m-a9", "Needle future score", self.base_date + datetime.timedelta(minutes=7)
        )
        b1 = self.make_story(
            feed_b, "m-b1", "Needle second feed", self.base_date + datetime.timedelta(minutes=8)
        )
        c1 = self.make_story(
            feed_c, "m-c1", "Needle stale zero feed", self.base_date + datetime.timedelta(minutes=9)
        )
        d1 = self.make_story(
            feed_d, "m-d1", "Needle inactive feed", self.base_date + datetime.timedelta(minutes=10)
        )

        MStory.objects.filter(pk=a6.pk).update(story_date=old_date)
        MStory.objects.filter(pk=a8.pk).update(story_date=old_date)
        MStory.objects.filter(pk=a9.pk).update(story_date=future_date)
        for story in (a6, a8, a9):
            story.refresh_from_db()

        self.seed_feed(
            feed_a,
            [a1, a2, a3, a5, a6, a7, a8, a9],
            read_feed=[a2.story_hash, a7.story_hash],
            read_global=[a2.story_hash, a3.story_hash, a7.story_hash],
            manual_unread=[a5.story_hash, a6.story_hash, a7.story_hash],
        )
        self.seed_feed(feed_b, [b1])
        self.seed_feed(feed_c, [c1])
        self.seed_feed(feed_d, [d1])
        before = self.read_state_snapshot()

        data = self.search(query="needle", limit="50", page="1", order="newest")
        statuses = {story["story_hash"]: story["read_status"] for story in data["stories"]}
        expected = {
            a1.story_hash: 0,
            a2.story_hash: 1,
            a3.story_hash: 0,  # legacy membership uses the per-feed read set only
            a5.story_hash: 0,
            a6.story_hash: 1,  # cutoff wins over legacy manual-unread for old stories
            a7.story_hash: 1,  # per-feed read set wins over legacy manual-unread
            a8.story_hash: 1,
            a9.story_hash: 1,  # legacy zU range has a now+24h upper bound
            b1.story_hash: 0,
            c1.story_hash: 1,  # legacy feed selection excludes stale-zero counts
        }
        self.assertEqual(statuses, expected)
        self.assertNotIn(d1.story_hash, statuses)
        self.assertEqual(self.read_state_snapshot(), before)

    def test_negative_count_feed_with_positive_peer_requires_include_hidden(self):
        feed_negative = self.make_feed("negative")
        feed_positive = self.make_feed("positive")
        self.subscribe(
            feed_negative, positive=0, neutral=0, negative=1, is_trained=True
        )
        self.subscribe(feed_positive, positive=1)
        MClassifierFeed.objects.create(
            user_id=self.user.pk,
            feed_id=feed_negative.pk,
            social_user_id=0,
            score=-1,
        )
        hidden_story = self.make_story(
            feed_negative, "neg-1", "Needle negative hidden", self.base_date
        )
        positive_story = self.make_story(
            feed_positive,
            "pos-1",
            "Needle positive peer",
            self.base_date + datetime.timedelta(minutes=1),
        )
        self.seed_feed(feed_negative, [hidden_story], create_zU=True)
        self.seed_feed(feed_positive, [positive_story], create_zU=True)

        visible = self.search(query="needle", limit="50", page="1", include_hidden="1")
        statuses = {story["story_hash"]: story["read_status"] for story in visible["stories"]}
        self.assertIn(hidden_story.story_hash, statuses)
        self.assertEqual(statuses[hidden_story.story_hash], 1)
        self.assertIn(positive_story.story_hash, statuses)
        self.assertEqual(statuses[positive_story.story_hash], 0)

        default = self.search(query="needle", limit="50", page="1", include_hidden="0")
        default_hashes = {story["story_hash"] for story in default["stories"]}
        self.assertNotIn(hidden_story.story_hash, default_hashes)
        self.assertIn(positive_story.story_hash, default_hashes)

    def test_clean_stale_zU_is_used_without_zdiffstore_rebuild(self):
        feed = self.make_feed("clean-zU")
        self.subscribe(feed, positive=1)
        story = self.make_story(feed, "clean-zU-1", "Needle clean zU", self.base_date)
        self.seed_feed(
            feed,
            [story],
            read_feed=[story.story_hash],
            create_zU=True,
            zU_stories=[story],
        )
        self.assertFalse(
            UserSubscription.objects.get(user=self.user, feed=feed).needs_unread_recalc
        )
        before = self.read_state_snapshot()
        recording = {"commands": [], "pipelines": []}

        data = self.search(recording=recording, query="needle", limit="12", page="1")

        self.assertEqual(
            self.projection(data["stories"]),
            [(story.story_hash, feed.pk, story.story_title, 0)],
        )
        self.assertEqual(self.read_state_snapshot(), before)
        names = [name for name, _args, _kwargs in recording["commands"]]
        self.assertIn("exists", names)
        self.assertNotIn("zdiffstore", names)
        self.assertNotIn("expire", names)
        self.assertTrue(recording["pipelines"])
        self.assertTrue(
            all(
                (
                    pipeline.executed
                    and pipeline.execute_attempts == 1
                    and pipeline.execute_failures == 0
                    and not pipeline.pending_commands
                    and pipeline.queued_count > 0
                    and pipeline.queued_count == len(pipeline.executed_commands)
                )
                or (
                    not pipeline.executed
                    and pipeline.execute_attempts == 0
                    and pipeline.execute_failures == 0
                    and pipeline.queued_count == 0
                    and not pipeline.pending_commands
                    and not pipeline.executed_commands
                )
                for pipeline in recording["pipelines"]
            )
        )
        self.assertIsNotNone(
            self.r.zscore("zU:%s:%s" % (self.user.pk, feed.pk), story.story_hash)
        )

    def test_all_active_feeds_without_positive_counts_use_legacy_fallback(self):
        feed_a = self.make_feed("fallback-a")
        feed_b = self.make_feed("fallback-b")
        self.subscribe(feed_a, positive=0, neutral=0)
        self.subscribe(feed_b, positive=0, neutral=0)
        story_a = self.make_story(
            feed_a, "fallback-a-1", "Needle fallback A", self.base_date
        )
        story_b = self.make_story(
            feed_b,
            "fallback-b-1",
            "Needle fallback B",
            self.base_date + datetime.timedelta(minutes=1),
        )
        self.seed_feed(feed_a, [story_a], create_zU=True)
        self.seed_feed(feed_b, [story_b], create_zU=True)
        before = self.read_state_snapshot()

        data = self.search(query="needle", limit="50", page="1")
        statuses = {story["story_hash"]: story["read_status"] for story in data["stories"]}

        self.assertEqual(
            statuses,
            {story_a.story_hash: 0, story_b.story_hash: 0},
        )
        self.assertEqual(self.read_state_snapshot(), before)

    def test_page_zero_count_feeds_skip_scan_when_external_feed_is_positive(self):
        feed_page = self.make_feed("intersection-page")
        feed_external = self.make_feed("intersection-external")
        self.subscribe(feed_page, positive=0, neutral=0)
        self.subscribe(feed_external, positive=1)
        page_story = self.make_story(
            feed_page, "intersect-page-1", "Needle page story", self.base_date
        )
        external_story = self.make_story(
            feed_external,
            "intersect-external-1",
            "Unrelated outside story",
            self.base_date + datetime.timedelta(minutes=1),
        )
        self.seed_feed(feed_page, [page_story], create_zU=True)
        self.seed_feed(feed_external, [external_story], create_zU=True)
        before_read = self.read_state_snapshot()
        before_cache = self.derived_cache_snapshot()
        recording = {"commands": [], "pipelines": []}

        data = self.search(recording=recording, query="needle", limit="12", page="1")

        self.assertEqual(
            self.projection(data["stories"]),
            [(page_story.story_hash, feed_page.pk, page_story.story_title, 1)],
        )
        self.assertEqual(recording["commands"], [])
        self.assertEqual(recording["pipelines"], [])
        self.assertEqual(self.read_state_snapshot(), before_read)
        self.assertEqual(self.derived_cache_snapshot(), before_cache)

    def test_search_scans_only_feeds_represented_on_page(self):
        feeds = []
        stories = []
        for index in range(45):
            feed = self.make_feed("scope-%02d" % index)
            self.subscribe(feed, positive=1)
            story = self.make_story(
                feed,
                "scope-%02d" % index,
                "Needle source %02d" % index,
                self.base_date + datetime.timedelta(minutes=index),
            )
            self.seed_feed(feed, [story], create_zU=True)
            feeds.append(feed)
            stories.append(story)

        before_read = self.read_state_snapshot()
        before_cache = self.derived_cache_snapshot()
        recording = {"commands": [], "pipelines": []}
        data = self.search(
            recording=recording, query="needle", limit="12", page="1", order="newest"
        )

        expected_stories = sorted(
            stories, key=lambda story: (story.story_date, story.pk), reverse=True
        )[:12]
        self.assertEqual(
            self.projection(data["stories"]),
            [
                (story.story_hash, story.story_feed_id, story.story_title, 0)
                for story in expected_stories
            ],
        )
        page_feed_ids = {story["story_feed_id"] for story in data["stories"]}
        self.assertEqual(len(page_feed_ids), 12)
        commands = recording["commands"]
        names = [name for name, _args, _kwargs in commands]
        self.assertEqual(names.count("exists"), 12)
        self.assertEqual(names.count("zremrangebyscore"), 24)
        self.assertEqual(names.count("zrevrangebyscore"), 12)
        self.assertEqual(len(commands), 48)
        self.assertEqual(
            {args[0] for _name, args, _kwargs in commands if args},
            {"zU:%s:%s" % (self.user.pk, feed_id) for feed_id in page_feed_ids},
        )
        self.assertFalse(
            any(
                name in {"zdiffstore", "expire", "zadd", "sadd", "srem", "zrem", "delete"}
                for name in names
            )
        )
        self.assertTrue(recording["pipelines"])
        self.assertTrue(
            all(
                (
                    pipeline.executed
                    and pipeline.execute_attempts == 1
                    and pipeline.execute_failures == 0
                    and not pipeline.pending_commands
                    and pipeline.queued_count > 0
                    and pipeline.queued_count == len(pipeline.executed_commands)
                )
                or (
                    not pipeline.executed
                    and pipeline.execute_attempts == 0
                    and pipeline.execute_failures == 0
                    and pipeline.queued_count == 0
                    and not pipeline.pending_commands
                    and not pipeline.executed_commands
                )
                for pipeline in recording["pipelines"]
            )
        )
        self.assertEqual(self.read_state_snapshot(), before_read)
        after_cache = self.derived_cache_snapshot()
        for feed_id in set(self.feed_ids) - page_feed_ids:
            key = "zU:%s:%s" % (self.user.pk, feed_id)
            self.assertEqual(after_cache[key], before_cache[key])

    def test_empty_and_invalid_search_skip_unread_scan(self):
        for index in range(20):
            feed = self.make_feed("empty-%02d" % index)
            self.subscribe(feed, positive=1)
            story = self.make_story(
                feed,
                "empty-%02d" % index,
                "Unrelated source %02d" % index,
                self.base_date + datetime.timedelta(minutes=index),
            )
            self.seed_feed(feed, [story], create_zU=True)
        before_read = self.read_state_snapshot()
        before_cache = self.derived_cache_snapshot()

        recording = {"commands": [], "pipelines": []}
        data = self.search(
            recording=recording, query="nomatch", limit="12", page="1"
        )
        self.assertEqual(data["stories"], [])
        self.assertEqual(recording["commands"], [])
        self.assertEqual(recording["pipelines"], [])
        self.assertEqual(self.read_state_snapshot(), before_read)
        self.assertEqual(self.derived_cache_snapshot(), before_cache)

        recording = {"commands": [], "pipelines": []}
        data = self.search(
            recording=recording, query="title:", limit="12", page="1"
        )
        self.assertEqual(data["stories"], [])
        self.assertEqual(data["message"], '"title:" needs a value.')
        self.assertEqual(recording["commands"], [])
        self.assertEqual(recording["pipelines"], [])
        self.assertEqual(self.read_state_snapshot(), before_read)
        self.assertEqual(self.derived_cache_snapshot(), before_cache)

    def test_search_order_pagination_and_read_state_unchanged(self):
        feed_a = self.make_feed("page-a")
        feed_b = self.make_feed("page-b")
        self.subscribe(feed_a, positive=10)
        self.subscribe(feed_b, positive=10)
        stories = []
        for index in range(8):
            feed = feed_a if index % 2 == 0 else feed_b
            stories.append(
                self.make_story(
                    feed,
                    "page-%02d" % index,
                    "Needle page %02d" % index,
                    self.base_date + datetime.timedelta(minutes=index),
                )
            )
        self.seed_feed(feed_a, [story for story in stories if story.story_feed_id == feed_a.pk])
        self.seed_feed(feed_b, [story for story in stories if story.story_feed_id == feed_b.pk])

        read_hashes = {stories[0].story_hash, stories[2].story_hash}
        RUserStory.mark_read(self.user.pk, stories[0].story_feed_id, stories[0].story_hash)
        RUserStory.mark_read(self.user.pk, stories[2].story_feed_id, stories[2].story_hash)
        # Current manual-unread state removes the story from both read sets.
        RUserStory.mark_read(self.user.pk, stories[3].story_feed_id, stories[3].story_hash)
        RUserStory.mark_unread(self.user.pk, stories[3].story_feed_id, stories[3].story_hash)
        before = self.read_state_snapshot()

        for order in ("newest", "oldest"):
            for page in ("1", "2", "3"):
                data = self.search(query="needle", limit="3", page=page, order=order)
                expected = sorted(
                    stories,
                    key=lambda story: (story.story_date, story.pk),
                    reverse=(order == "newest"),
                )
                offset = (int(page) - 1) * 3
                expected_page = expected[offset : offset + 3]
                self.assertEqual(
                    self.projection(data["stories"]),
                    [
                        (
                            story.story_hash,
                            story.story_feed_id,
                            story.story_title,
                            1 if story.story_hash in read_hashes else 0,
                        )
                        for story in expected_page
                    ],
                )
                self.assertEqual(self.read_state_snapshot(), before)

        data = self.search(
            query="needle", limit="3", page="1", order="newest", read_filter="all"
        )
        expected = sorted(
            stories, key=lambda story: (story.story_date, story.pk), reverse=True
        )[:3]
        self.assertEqual(
            self.projection(data["stories"]),
            [
                (
                    story.story_hash,
                    story.story_feed_id,
                    story.story_title,
                    1 if story.story_hash in read_hashes else 0,
                )
                for story in expected
            ],
        )
        self.assertEqual(self.read_state_snapshot(), before)

    def test_query_read_filter_starred_initializes_from_global_rs(self):
        feed = self.make_feed("starred-init")
        self.subscribe(feed, positive=10)
        plain = self.make_story(
            feed, "star-plain", "Needle plain", self.base_date
        )
        global_only = self.make_story(
            feed,
            "star-global",
            "Needle global only",
            self.base_date + datetime.timedelta(minutes=1),
        )
        both = self.make_story(
            feed,
            "star-both",
            "Needle both",
            self.base_date + datetime.timedelta(minutes=2),
        )
        feed_only = self.make_story(
            feed,
            "star-feed",
            "Needle feed only",
            self.base_date + datetime.timedelta(minutes=3),
        )
        self.seed_feed(
            feed,
            [plain, global_only, both, feed_only],
            read_feed=[both.story_hash, feed_only.story_hash],
            read_global=[global_only.story_hash, both.story_hash],
        )
        before = self.read_state_snapshot()

        data = self.search(
            query="needle", limit="50", page="1", read_filter="starred"
        )
        statuses = {story["story_hash"]: story["read_status"] for story in data["stories"]}

        self.assertEqual(
            statuses,
            {
                plain.story_hash: 0,
                global_only.story_hash: 1,
                both.story_hash: 1,
                feed_only.story_hash: 1,
            },
        )
        self.assertEqual(self.read_state_snapshot(), before)

    def test_legacy_500_cap_read_status_is_preserved_for_older_search_hit(self):
        feed = self.make_feed("boundary")
        self.subscribe(feed, positive=501)
        specs = [("boundary-000", "Needle oldest boundary hit", self.base_date)]
        for index in range(1, 501):
            specs.append(
                (
                    "boundary-%03d" % index,
                    "Filler story %03d" % index,
                    self.base_date + datetime.timedelta(minutes=index),
                )
            )
        rows = self.bulk_stories(feed, specs)
        oldest = rows[0]
        self.seed_feed(feed, rows)
        before = self.read_state_snapshot()

        data = self.search(query="needle", limit="12", page="1", order="newest")
        self.assertEqual([story["story_hash"] for story in data["stories"]], [oldest.story_hash])
        self.assertEqual(data["stories"][0]["read_status"], 1)
        self.assertEqual(self.read_state_snapshot(), before)

    def test_cleanup_only_deletes_exact_fixture_keys(self):
        feed = self.make_feed("cleanup")
        story = self.make_story(
            feed, "cleanup-1", "Needle cleanup fixture", self.base_date
        )
        self.seed_feed(
            feed,
            [story],
            read_feed=[story.story_hash],
            read_global=[story.story_hash],
            manual_unread=[story.story_hash],
            create_zU=True,
            zU_stories=[story],
        )
        RUserStory.mark_read(self.user.pk, feed.pk, story.story_hash)
        fixture_keys = [
            "F:%s" % feed.pk,
            "RS:%s" % self.user.pk,
            "RS:%s:%s" % (self.user.pk, feed.pk),
            "uU:%s" % self.user.pk,
            "uU:%s:%s" % (self.user.pk, feed.pk),
            "lRS:%s" % self.user.pk,
            "zU:%s:%s" % (self.user.pk, feed.pk),
            "zF:%s" % feed.pk,
        ]
        for key in fixture_keys:
            self.assertTrue(self.r.exists(key), key)
        self.assertTrue(self.r.sismember("F:%s" % feed.pk, story.story_hash))
        self.assertIsNotNone(self.r.zscore("zF:%s" % feed.pk, story.story_hash))
        self.assertIn(
            story.story_hash, self.r.lrange("lRS:%s" % self.user.pk, 0, -1)
        )

        sentinel_keys = [
            "RS:%s:sentinel" % self.user.pk,
            "RS:%s0" % self.user.pk,
            "uU:%s:sentinel" % self.user.pk,
            "uU:%s0" % self.user.pk,
            "zU:%s:999999999" % self.user.pk,
            "F:999999999",
            "zF:999999999",
        ]
        for key in sentinel_keys:
            self.r.set(key, "sentinel")
        self.addCleanup(self.r.delete, *sentinel_keys)

        self.cleanup_redis()

        for key in fixture_keys:
            self.assertFalse(self.r.exists(key), key)
        for key in sentinel_keys:
            self.assertTrue(self.r.exists(key), key)

        # A second cleanup call and the addCleanup teardown are idempotent.
        self.cleanup_redis()
        for key in fixture_keys:
            self.assertFalse(self.r.exists(key), key)
        for key in sentinel_keys:
            self.assertTrue(self.r.exists(key), key)
