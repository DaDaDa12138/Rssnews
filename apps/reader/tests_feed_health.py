"""Feed health: the panel must describe this reader's subscriptions, not every feed."""

import json
from datetime import timedelta

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone

from apps.reader.models import UserSubscription
from apps.rss_feeds.models import Feed

BROWSER_UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)


class FeedHealthTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("health-owner", "h@example.com", "x")
        self.client.defaults["HTTP_USER_AGENT"] = BROWSER_UA
        self.client.force_login(self.user)

        self.good = Feed.objects.create(feed_address="http://good.example.com/feed", feed_title="Good")
        self.broken = Feed.objects.create(
            feed_address="http://broken.example.com/feed", feed_title="Broken", errors_since_good=4
        )
        for feed in (self.good, self.broken):
            UserSubscription.objects.create(user=self.user, feed=feed, active=True)

    def test_only_subscribed_feeds_are_counted(self):
        stranger = User.objects.create_user("health-stranger", "hs@example.com", "x")
        other = Feed.objects.create(feed_address="http://other.example.com/feed", feed_title="Other")
        UserSubscription.objects.create(user=stranger, feed=other, active=True)

        payload = json.loads(self.client.get("/reader/feed-health").content)
        self.assertEqual(payload["code"], 1)
        self.assertEqual(payload["total"], 2)
        self.assertNotIn("Other", json.dumps(payload))

    def test_inactive_subscriptions_are_left_out(self):
        UserSubscription.objects.filter(user=self.user, feed=self.good).update(active=False)
        payload = json.loads(self.client.get("/reader/feed-health").content)
        self.assertEqual(payload["total"], 1)

    def test_broken_feeds_are_ranked_first(self):
        self.good.last_story_date = timezone.now()
        self.good.save()
        payload = json.loads(self.client.get("/reader/feed-health").content)
        self.assertEqual(payload["error_count"], 1)
        self.assertEqual(payload["broken"][0]["feed_title"], "Broken")

    def test_quiet_feeds_are_marked_stale(self):
        self.good.last_story_date = timezone.now() - timedelta(days=45)
        self.good.save()
        payload = json.loads(self.client.get("/reader/feed-health").content)
        self.assertEqual(payload["stale_count"], 1)
