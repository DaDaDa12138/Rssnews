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

    def test_parser_cache_timestamp_does_not_break_health_rows(self):
        from django.core.cache import cache
        from apps.rss_feeds import feed_diagnostics

        cache.set(feed_diagnostics.parser_cache_key(self.good.pk), {
            "checked_at": timezone.now().strftime("%Y-%m-%dT%H:%M:%SZ"),
            "used": "python", "mode": "shadow", "eligible": True,
            "mismatches": [], "ingest": {"ok": True},
        }, timeout=60)
        payload = json.loads(self.client.get("/reader/feed-health").content)
        self.assertEqual(payload["code"], 1)
        row = next(r for r in payload["rows"] if r["feed_id"] == self.good.pk)
        self.assertIsNotNone(row["last_attempt"])
        self.good.last_update = timezone.now()
        self.good.fetched_once = True
        self.good.save()
        payload = json.loads(self.client.get("/reader/feed-health").content)
        row = next(r for r in payload["rows"] if r["feed_id"] == self.good.pk)
        self.assertTrue(row["last_success"].endswith("+00:00"), row["last_success"])

    def test_quiet_feeds_are_marked_stale(self):
        self.good.last_story_date = timezone.now() - timedelta(days=45)
        self.good.save()
        payload = json.loads(self.client.get("/reader/feed-health").content)
        self.assertEqual(payload["stale_count"], 1)

    def test_old_runtime_parser_diagnostic_is_not_the_current_result(self):
        from django.core.cache import cache
        from apps.rss_feeds import feed_diagnostics
        from utils.feed_parser_adapter import PROTOCOL_VERSION, SCHEMA

        cache.set(feed_diagnostics.parser_cache_key(self.good.pk), {
            "checked_at": timezone.now().strftime("%Y-%m-%dT%H:%M:%SZ"),
            "used": "python", "mode": "rust_first", "eligible": True,
            "error": "old-runtime failure", "runtime_commit": "old",
            "schema": SCHEMA, "protocol_version": PROTOCOL_VERSION,
            "mismatches": [], "ingest": {"ok": True},
        }, timeout=60)
        old_env = __import__("os").environ.get("RUNTIME_COMMIT")
        __import__("os").environ["RUNTIME_COMMIT"] = "new"
        try:
            payload = json.loads(self.client.get("/reader/feed-health").content)
            row = next(r for r in payload["rows"] if r["feed_id"] == self.good.pk)
            self.assertFalse(row["parser"]["current"])
            self.assertNotEqual(row["current_result"], "parser_error")
            cache.set(feed_diagnostics.parser_cache_key(self.good.pk), {
                "checked_at": timezone.now().strftime("%Y-%m-%dT%H:%M:%SZ"),
                "used": "python", "mode": "rust_first", "eligible": True,
                "error": "new-runtime failure", "runtime_commit": "new",
                "schema": SCHEMA, "protocol_version": PROTOCOL_VERSION,
                "mismatches": [], "ingest": {"ok": True},
            }, timeout=60)
            payload = json.loads(self.client.get("/reader/feed-health").content)
            row = next(r for r in payload["rows"] if r["feed_id"] == self.good.pk)
            self.assertTrue(row["parser"]["current"])
            self.assertEqual(row["current_result"], "parser_error")
        finally:
            if old_env is None:
                __import__("os").environ.pop("RUNTIME_COMMIT", None)
            else:
                __import__("os").environ["RUNTIME_COMMIT"] = old_env


class FeedHealthFilterTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("health-filter", "hf@example.com", "x")
        self.client.defaults["HTTP_USER_AGENT"] = BROWSER_UA
        self.client.force_login(self.user)
        self.ok = Feed.objects.create(feed_address="http://ok.example.com/feed?a=1", feed_title="OK feed",
                                      last_story_date=timezone.now(), fetched_once=True)
        self.bad = Feed.objects.create(feed_address="http://bad.example.com/feed", feed_title="Bad feed",
                                       errors_since_good=2, fetched_once=True)
        self.quiet = Feed.objects.create(feed_address="http://quiet.example.com/feed", feed_title="Quiet feed",
                                         last_story_date=timezone.now() - timedelta(days=70), fetched_once=True)
        for feed in (self.ok, self.bad, self.quiet):
            UserSubscription.objects.create(user=self.user, feed=feed, active=True)

    def test_status_filter_pagination_and_masked_address(self):
        payload = json.loads(self.client.get("/reader/feed-health?filter=issues&per_page=1&page=1").content)
        self.assertEqual(payload["code"], 1)
        self.assertEqual(payload["filtered_total"], 1)
        self.assertEqual(payload["rows"][0]["feed_title"], "Bad feed")
        self.assertEqual(payload["rows"][0]["status"], "error")
        self.assertEqual(payload["page_count"], 1)
        self.assertIn("fetch_errors", payload["rows"][0]["reasons"])
        self.assertNotIn("?a=1", payload["rows"][0]["feed_address"])
        self.assertEqual(payload["summary"]["total"], 3)

        quiet = json.loads(self.client.get("/reader/feed-health?filter=quiet").content)
        self.assertEqual([row["feed_title"] for row in quiet["rows"]], ["Quiet feed"])
        self.assertIn("quiet_60d", quiet["rows"][0]["reasons"])
        ok = json.loads(self.client.get("/reader/feed-health?filter=ok").content)
        self.assertEqual(ok["rows"][0]["status"], "ok")

    def test_staff_probe_button_needs_staff_and_route_test_parses_valid_rss(self):
        from unittest import mock
        from apps.rss_feeds import feed_diagnostics

        self.user.is_staff = True
        self.user.save()
        self.client.force_login(self.user)
        body = (
            b'<?xml version="1.0"?><rss version="2.0"><channel><title>OK</title>'
            b'<item><title>One</title><link>http://ok.example.com/1</link>'
            b'<description>Text</description></item></channel></rss>'
        )
        response = mock.Mock(status_code=200, headers={"Content-Type": "application/rss+xml"}, url=self.ok.feed_address)
        response.iter_content.return_value = iter([body])
        response.close.return_value = None
        with mock.patch("apps.rss_feeds.views.safe_requests_request", return_value=response):
            result = json.loads(self.client.post("/rss_feeds/test_feed_network_route",
                                                 {"feed_id": self.ok.pk}).content)
        self.assertEqual(result["code"], 1)
        self.assertEqual(result["rss_state"], "valid")
        self.assertEqual(result["http_status"], 200)
        self.assertEqual(result["rss_items"], 1)
        self.assertTrue(result["reachable"])
        self.assertEqual(feed_diagnostics.load_probe(self.ok.pk)["state"], "valid")
