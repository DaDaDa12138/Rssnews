"""UserSubscription.story_hashes unread-cache probe (apps/reader/models.py).

The unread cache check needs one EXISTS per feed, for zU only. Manual-unread
keys (uU) are not consulted by story_hashes, and their oldest timestamp used to
be fetched and discarded.
"""

import datetime
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase

from apps.reader.models import UserSubscription


class RecordingPipeline:
    def __init__(self, client):
        self.client = client
        self.results = []

    def exists(self, key):
        self.client.commands.append(("exists", key))
        self.results.append(1 if key in self.client.existing_keys else 0)
        return self

    def zdiffstore(self, dest, keys):
        self.client.commands.append(("zdiffstore", dest, tuple(keys)))
        self.results.append(1)
        return self

    def expire(self, key, seconds):
        self.client.commands.append(("expire", key, seconds))
        self.results.append(True)
        return self

    def zremrangebyscore(self, key, min_score, max_score):
        self.client.commands.append(("zremrangebyscore", key, min_score, max_score))
        self.results.append(0)
        return self

    def _range(self, name, key, min_score, max_score):
        self.client.commands.append((name, key, min_score, max_score))
        self.results.append(list(self.client.range_results.get(key, [])))
        return self

    def zrangebyscore(self, key, min_score, max_score, **kwargs):
        return self._range("zrangebyscore", key, min_score, max_score)

    def zrevrangebyscore(self, key, min_score, max_score, **kwargs):
        return self._range("zrevrangebyscore", key, min_score, max_score)

    def execute(self):
        return self.results


class RecordingRedis:
    def __init__(self, existing_keys=(), range_results=None):
        self.existing_keys = set(existing_keys)
        self.range_results = dict(range_results or {})
        self.commands = []
        self.pipelines = []

    def pipeline(self):
        pipeline = RecordingPipeline(self)
        self.pipelines.append(pipeline)
        return pipeline

    def zrevrange(self, *args, **kwargs):
        self.commands.append(("zrevrange",) + args)
        # The candidate must never call this; return a plausible row so a
        # regression on baseline fails on the command assertions, not IndexError.
        return [("dummy-manual-unread", 0)]


class Test_StoryHashesUnreadCacheProbe(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("shprobe", "shprobe@example.com", "pw")
        self.now = datetime.datetime(2026, 12, 28, 0, 0, 0)
        self.cutoff = self.now - datetime.timedelta(days=10)

    def build_fixture(self):
        feeds = []
        existing = set()
        ranges = {}
        for feed_id in range(1, 101):
            if feed_id <= 25:
                state = "cached"
            elif feed_id <= 50:
                state = "dirty"
            elif feed_id <= 75:
                state = "missing"
            else:
                state = "dirty_missing"
            needs = state in ("dirty", "dirty_missing")
            cache_exists = state in ("cached", "dirty")
            feeds.append(
                SimpleNamespace(
                    feed_id=feed_id,
                    mark_read_date=self.now - datetime.timedelta(days=30),
                    needs_unread_recalc=needs,
                    unread_count_neutral=1,
                    unread_count_positive=0,
                )
            )
            zU_key = "zU:%s:%s" % (self.user.pk, feed_id)
            if cache_exists:
                existing.add(zU_key)
            ranges[zU_key] = ["%s:a" % feed_id, "%s:b" % feed_id]
        manual_unread_keys = ["uU:%s:%s" % (self.user.pk, feed_id) for feed_id in range(1, 41)]
        existing.update(manual_unread_keys)
        return feeds, existing, ranges, manual_unread_keys

    def test_unread_probe_skips_manual_unread_keys_and_reads_zU_once_per_feed(self):
        feeds, existing, ranges, manual_unread_keys = self.build_fixture()
        client = RecordingRedis(existing_keys=existing, range_results=ranges)
        expected = []
        for feed_id in range(1, 101):
            expected.extend(["%s:a" % feed_id, "%s:b" % feed_id])

        with patch("apps.reader.models.redis.Redis", return_value=client), patch(
            "apps.reader.models.logging.info"
        ) as log_info:
            hashes = UserSubscription.story_hashes(
                self.user.pk,
                usersubs=feeds,
                read_filter="unread",
                cutoff_date=self.cutoff,
            )

        self.assertEqual(hashes, expected)
        exists_keys = [command[1] for command in client.commands if command[0] == "exists"]
        self.assertEqual(len(exists_keys), 100)
        self.assertTrue(all(key.startswith("zU:%s:" % self.user.pk) for key in exists_keys))
        self.assertFalse(any("uU:" in str(command) for command in client.commands))
        self.assertNotIn("zrevrange", [command[0] for command in client.commands])
        for key in manual_unread_keys:
            self.assertNotIn(key, exists_keys)
        log_info.assert_called_once()
        message = log_info.call_args[0][0]
        self.assertIn("feeds=100 rebuild=75 cached=25 dirty=25 missing=25 dirty_missing=25", message)

    def test_all_filter_does_not_probe_unread_cache(self):
        feeds, existing, ranges, _ = self.build_fixture()
        all_ranges = {"zF:%s" % feed_id: ["%s:a" % feed_id] for feed_id in range(1, 101)}
        client = RecordingRedis(existing_keys=existing, range_results=all_ranges)

        with patch("apps.reader.models.redis.Redis", return_value=client):
            hashes = UserSubscription.story_hashes(
                self.user.pk,
                feed_ids=list(range(1, 101)),
                usersubs=feeds,
                read_filter="all",
                cutoff_date=self.cutoff,
            )

        self.assertEqual(hashes, ["%s:a" % feed_id for feed_id in range(1, 101)])
        self.assertFalse(any(command[0] == "exists" for command in client.commands))
        self.assertFalse(any("uU:" in str(command) for command in client.commands))
