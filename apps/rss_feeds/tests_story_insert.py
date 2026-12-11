"""Concurrency coverage for the story-hash insert path.

The production race is PostgreSQL-only: two fetchers can both decide a story is
new and one then loses the unique constraint.  The test uses a real test database
and two independent connections, so it exercises the advisory lock rather than a
single-threaded mock.
"""

from concurrent.futures import ThreadPoolExecutor

from django.db import close_old_connections, connection
from django.test import TransactionTestCase
from django.utils import timezone

from apps.rss_feeds.models import Feed, MStory


class StoryInsertRaceTests(TransactionTestCase):
    databases = {"default"}

    def setUp(self):
        self.feed = Feed.objects.create(
            feed_address="http://race.example/feed.xml",
            feed_title="Story race",
            feed_link="http://race.example/",
        )

    def _new_story(self):
        return MStory(
            story_feed_id=self.feed.pk,
            story_guid="race-guid-1",
            story_title="One story, two fetchers",
            story_content="<p>Only one row should survive.</p>",
            story_date=timezone.now(),
        )

    def _insert(self, barrier):
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            return MStory.insert_if_absent(self._new_story())
        finally:
            close_old_connections()

    def test_two_connections_inserting_same_hash_create_one_row(self):
        if connection.vendor != "postgresql":
            self.skipTest("advisory-lock path is PostgreSQL-specific")

        from threading import Barrier

        barrier = Barrier(2)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self._insert(barrier), range(2)))

        self.assertEqual(sorted(results), [False, True])
        self.assertEqual(MStory.objects.filter(story_feed_id=self.feed.pk).count(), 1)
