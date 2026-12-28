"""SQL, isolation and response contracts for the decorated refresh view."""

import datetime
import json
from unittest.mock import patch

from django.contrib.auth.models import User
from django.db import connection
from django.test import RequestFactory, TestCase, override_settings

from apps.reader.models import UserSubscription
from apps.reader.views.feeds import refresh_feeds
from apps.rss_feeds.models import DuplicateFeed, Feed, MFeedIcon


class RefreshFixture:
    def seed(self, n):
        self.user = User.objects.create_user(f"refresh-owner-{n}")
        other = User.objects.create_user(f"refresh-other-{n}")
        self.user.profile  # Warm the same profile before either view runs.
        now = datetime.datetime.now()
        feeds = Feed.objects.bulk_create([
            Feed(
                feed_address=f"https://refresh.example.invalid/{n}/{i}",
                hash_address_and_link=f"refresh-{n}-{i}",
                last_update=now, next_scheduled_update=now, fetched_once=True,
            )
            for i in range(n + 2)
        ])
        self.ids = [feed.pk for feed in feeds[:n]]
        self.first, self.muted, self.foreign = self.ids[0], feeds[-2].pk, feeds[-1].pk
        self.moved = 2_000_000_000 + n
        UserSubscription.objects.bulk_create([
            UserSubscription(user=self.user, feed_id=pk, active=True, unread_count_neutral=i)
            for i, pk in enumerate(self.ids, 1)
        ] + [
            UserSubscription(user=self.user, feed_id=self.muted, active=False, unread_count_neutral=23),
            UserSubscription(user=other, feed_id=self.foreign, active=True, unread_count_neutral=42),
            UserSubscription(user=other, feed_id=self.first, active=True, unread_count_neutral=99),
        ])
        self.rows = UserSubscription.objects.filter(user__in=[self.user, other]).order_by("pk")
        MFeedIcon.objects.create(feed_id=self.first, data="icon", color="112233")
        DuplicateFeed.objects.create(
            duplicate_address=f"https://old.example.invalid/{n}",
            duplicate_feed_id=str(self.moved), feed_id=self.first,
        )

    def cases(self):
        one = {"feed_id": self.first}
        icons = {"favicons_fetching[]": [self.first, self.moved]}
        # Parameters, requires all active IDs, number of primary subscription rows.
        return {
            "all": ({}, False, len(self.ids)),
            "one": (one, False, 1),
            "empty": ({"favicons_fetching": [""], "check_fetch_status": ""}, False, len(self.ids)),
            "mixed": ({"feed_id[]": [self.first, self.muted, self.foreign]}, False, 1),
            "excluded": ({"feed_id": [self.muted, self.foreign]}, False, 0),
            "icons": ({**one, **icons}, True, 1),
            "status": ({"feed_id[]": [self.first, self.moved], "check_fetch_status": "false"}, True, 1),
            "both": ({**one, **icons, "check_fetch_status": "0"}, True, 1),
        }

    def request(self, data):
        request = RequestFactory().post("/reader/refresh_feeds", data)
        request.user = self.user
        return request

    def payload(self, response):
        self.assertEqual(response.status_code, 200)
        body = json.loads(response.content)
        self.assertEqual(body["result"], "ok")
        self.assertIs(body["authenticated"], True)
        self.assertEqual(body["user_id"], self.user.pk)
        return body

    def probe(self, view, data, *, scan, primary):
        target = UserSubscription.objects.filter(user=self.user, active=True).only("feed")
        target_sql, target_params = target.query.sql_with_params()
        statements, materialized, deferred = [], [], []
        original = UserSubscription.from_db

        def record(execute, sql, params, many, context):
            statements.append((sql, tuple(params or ())))
            return execute(sql, params, many, context)

        def load(db, field_names, values):
            obj = original(db, field_names, values)
            materialized.append(obj.pk)
            if set(field_names) == {"id", "feed_id"}:
                deferred.append(obj.feed_id)
            return obj

        before = list(self.rows.values())
        request = self.request(data)
        with connection.execute_wrapper(record), patch.object(UserSubscription, "from_db", staticmethod(load)):
            response = view(request)
        body = self.payload(response)
        self.assertEqual(list(self.rows.values()), before)
        scans = statements.count((target_sql, tuple(target_params)))
        self.assertEqual(scans, int(scan))
        self.assertCountEqual(deferred, self.ids if scan else [])
        self.assertEqual(len(materialized), primary + len(deferred))
        return body, (len(statements), scans, len(materialized))


@override_settings(RATE_LIMITING_ENABLED=False)
class RefreshQueries(RefreshFixture, TestCase):
    def setUp(self):
        self.seed(3)

    def test_refresh(self):
        for name, (data, special, primary) in self.cases().items():
            with self.subTest(name=name):
                body, _ = self.probe(refresh_feeds, data, scan=special, primary=primary)
                feeds = body["feeds"]
                expected = {str(pk) for pk in self.ids[:primary]}
                if special:
                    expected.add(str(self.moved))
                self.assertEqual(set(feeds), expected)
                for i, pk in enumerate(self.ids[:primary], 1):
                    entry = feeds[str(pk)]
                    self.assertEqual((entry["id"], entry["nt"], entry["ng"], entry["ps"]), (pk, i, 0, 0))
                    self.assertEqual("fetched_once" in entry, name in ("status", "both"))
                if name in ("icons", "both"):
                    moved = feeds[str(self.moved)]
                    self.assertEqual(moved, feeds[str(self.first)])
                    self.assertEqual(moved["dupe_feed_id"], self.first)
                    self.assertEqual((moved["favicon"], moved["favicon_color"]), ("icon", "112233"))
                if name == "status":
                    self.assertEqual(feeds[str(self.moved)], {"id": self.first})

    def test_recount_and_mark_read_during_recount(self):
        row = self.rows.filter(user=self.user, feed_id=self.first)
        for race in (False, True):
            row.update(needs_unread_recalc=True, unread_count_neutral=7)
            now = datetime.datetime.now()

            def sample(**kwargs):
                if race:
                    row.update(last_read_date=now, unread_count_neutral=0)
                return [("synthetic", now.timestamp())]

            with patch.object(UserSubscription, "story_hashes", side_effect=sample), patch.object(
                UserSubscription, "trim_read_stories"
            ):
                body = self.payload(refresh_feeds(self.request({"feed_id": self.first})))
            self.assertEqual(body["feeds"][str(self.first)]["nt"], 1)
            sub = row.get()
            self.assertEqual(sub.unread_count_neutral, 0 if race else 1)
            self.assertEqual(sub.needs_unread_recalc, race)
