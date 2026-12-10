"""R02-A2: prove the test suite cannot write to the development data stores.

These tests are cheap and run first in the isolated profile. They assert the
settings contract, then write a canary key through the normal Redis pool and
verify that database 0 (the reader's unread/read state) did not change.
"""

import os

import redis
from django.conf import settings
from django.test import SimpleTestCase, TestCase

from apps.reader.models import UserSubscription
from apps.rss_feeds.models import Feed


class TestSettingsIsolation(SimpleTestCase):
    def test_postgres_targets_a_test_database(self):
        test_name = settings.DATABASES["default"]["TEST"]["NAME"]
        self.assertIn("test", test_name)
        self.assertTrue(settings.R02_TEST_ISOLATION)

    def test_redis_uses_reserved_databases(self):
        self.assertGreaterEqual(settings.REDIS_POOL.connection_kwargs["db"], 11)
        self.assertLessEqual(settings.REDIS_POOL.connection_kwargs["db"], 15)
        self.assertGreaterEqual(settings.REDIS_STORY_HASH_POOL.connection_kwargs["db"], 11)
        self.assertGreaterEqual(settings.REDIS_SESSION_POOL.connection_kwargs["db"], 11)
        self.assertGreaterEqual(settings.CELERY_REDIS_DB_NUM, 11)
        cache_db = int(settings.CACHES["default"]["LOCATION"].rsplit("/", 1)[1])
        self.assertGreaterEqual(cache_db, 11)

    def test_debug_and_outbound_side_effects_are_off(self):
        self.assertFalse(settings.DEBUG)
        # The integration profile deliberately enables AI against the mock service;
        # every other outbound side effect stays off.
        self.assertEqual(settings.AI_ENABLED, os.environ.get("R02_TEST_AI_ENABLED") == "1")
        self.assertEqual(settings.PUSH_ENABLED, os.environ.get("R02_TEST_PUSH_ENABLED") == "1")
        self.assertFalse(settings.DEV_AUTOLOGIN_ENABLED)


class TestDevelopmentRedisUntouched(TestCase):
    def test_writing_through_the_test_pool_does_not_touch_db_zero(self):
        dev = redis.Redis(
            host=settings.REDIS_HOST,
            port=settings.REDIS_PORT,
            db=0,
            decode_responses=True,
        )
        before = dev.dbsize()

        pool = redis.Redis(connection_pool=settings.REDIS_POOL)
        pool.set("r02:isolation:canary", "1", ex=30)
        self.assertEqual(pool.get("r02:isolation:canary"), "1")

        self.assertEqual(dev.dbsize(), before)

    def test_test_database_is_not_the_development_database(self):
        self.assertNotEqual(
            settings.DATABASES["default"]["NAME"],
            os.environ.get("POSTGRES_DB", "newsblur"),
        )
        self.assertGreater(Feed.objects.count(), -1)
        self.assertGreater(UserSubscription.objects.count(), -1)
