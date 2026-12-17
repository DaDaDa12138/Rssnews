"""Tests for saved searches (apps/reader/views/saved_searches.py)."""

import datetime
import json
import zlib

from django.contrib.auth.models import User
from django.test import TestCase

from apps.reader.models import SavedSearch, UserSubscription
from apps.rss_feeds.models import Feed, MStory


def make_story(feed, suffix, title):
    return MStory.objects.create(
        story_feed_id=feed.pk,
        story_hash="%s:%s" % (feed.pk, suffix),
        story_guid="guid-%s" % suffix,
        story_title=title,
        story_permalink="https://example.com/%s" % suffix,
        story_content_z=zlib.compress(b"<p>body</p>"),
        story_date=datetime.datetime.utcnow(),
    )


def body_of(response):
    return json.loads(response.content)


class Test_SavedSearchViews(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("reader", "reader@example.com", "pw")
        self.feed = Feed.objects.create(
            feed_address="http://example.com/feed", feed_title="Example", feed_link="http://example.com"
        )
        UserSubscription.objects.create(user=self.user, feed=self.feed, active=True)
        make_story(self.feed, "aaa111", "Python 3.14 released")
        make_story(self.feed, "bbb222", "Rust 2.0 released")
        self.client.defaults["HTTP_USER_AGENT"] = "Mozilla/5.0 (X11; Linux x86_64) Chrome/126.0"
        self.client.force_login(self.user)

    def save(self, name="Python", query="title:python"):
        return body_of(self.client.post("/reader/save_saved_search", {"name": name, "query": query}))

    def test_save_and_load(self):
        payload = self.save()
        self.assertEqual(payload["code"], 0)
        self.assertTrue(payload["created"])
        loaded = body_of(self.client.get("/reader/saved_searches"))
        self.assertEqual([search["name"] for search in loaded["searches"]], ["Python"])

    def test_saving_the_same_name_updates_it(self):
        self.save()
        payload = self.save(query="title:rust")
        self.assertFalse(payload["created"])
        self.assertEqual(SavedSearch.objects.filter(user=self.user).count(), 1)
        self.assertEqual(SavedSearch.objects.get(user=self.user).query, "title:rust")

    def test_name_and_query_are_required(self):
        self.assertEqual(self.save(name="")["code"], -1)
        self.assertEqual(self.save(query="")["code"], -1)

    def test_bad_syntax_is_rejected(self):
        self.assertEqual(self.save(query="star:maybe")["code"], -1)

    def test_delete(self):
        saved_id = self.save()["search"]["id"]
        self.assertEqual(body_of(self.client.post("/reader/delete_saved_search", {"id": saved_id}))["code"], 0)
        self.assertEqual(SavedSearch.objects.count(), 0)

    def test_share_returns_a_token_url(self):
        saved_id = self.save()["search"]["id"]
        payload = body_of(self.client.post("/reader/share_saved_search", {"id": saved_id}))
        self.assertEqual(payload["code"], 0)
        self.assertIn("/reader/shared_search/", payload["url"])
        self.assertEqual(len(payload["search"]["share_token"]), 32)

    def test_shared_search_is_public(self):
        saved_id = self.save()["search"]["id"]
        token = body_of(self.client.post("/reader/share_saved_search", {"id": saved_id}))["search"][
            "share_token"
        ]
        self.client.logout()
        payload = body_of(self.client.get("/reader/shared_search/%s" % token))
        self.assertEqual(payload["code"], 0)
        self.assertEqual([story["story_title"] for story in payload["stories"]], ["Python 3.14 released"])

    def test_unknown_token(self):
        payload = body_of(self.client.get("/reader/shared_search/%s" % ("0" * 32)))
        self.assertEqual(payload["code"], -1)

class Test_TopicTracking(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("topic-reader", "topic@example.com", "pw")
        self.feed = Feed.objects.create(
            feed_address="http://example.com/topic-feed", feed_title="Topic", feed_link="http://example.com"
        )
        self.other_feed = Feed.objects.create(
            feed_address="http://example.com/other-feed", feed_title="Other", feed_link="http://example.com"
        )
        UserSubscription.objects.create(user=self.user, feed=self.feed, active=True)
        UserSubscription.objects.create(user=self.user, feed=self.other_feed, active=True)
        self.python = make_story(self.feed, "topic111", "Python 3.14 released")
        self.rust = make_story(self.other_feed, "topic222", "Rust 2.0 released")
        self.client.defaults["HTTP_USER_AGENT"] = "Mozilla/5.0 (X11; Linux x86_64) Chrome/126.0"
        self.client.force_login(self.user)

    def save_topic(self, **overrides):
        payload = {
            "name": "Python releases",
            "query": "title:python date:24h",
            "kind": "topic",
            "scope": "feeds",
            "feed_ids": str(self.feed.pk),
            "active": "1",
        }
        payload.update(overrides)
        return body_of(self.client.post("/reader/save_saved_search", payload))

    def test_topic_is_private_and_scoped(self):
        payload = self.save_topic()
        self.assertEqual(payload["code"], 0)
        self.assertEqual(payload["search"]["kind"], "topic")
        self.assertEqual(payload["search"]["feed_ids"], [self.feed.pk])
        self.assertEqual(payload["search"]["share_token"], "")

        results = body_of(
            self.client.get("/reader/saved_search_results", {"id": payload["search"]["id"]})
        )
        self.assertEqual(results["code"], 0)
        self.assertEqual([story["story_title"] for story in results["stories"]], ["Python 3.14 released"])

    def test_topic_rejects_a_feed_the_user_does_not_own(self):
        stranger_feed = Feed.objects.create(feed_address="http://example.com/stranger", feed_title="Stranger")
        payload = self.save_topic(feed_ids=str(stranger_feed.pk))
        self.assertEqual(payload["code"], -1)

    def test_topic_scope_all_and_exclusion(self):
        payload = self.save_topic(
            name="All releases", query="released -rust", scope="all", feed_ids=""
        )
        self.assertEqual(payload["code"], 0)
        results = body_of(
            self.client.get("/reader/saved_search_results", {"id": payload["search"]["id"]})
        )
        self.assertEqual([story["story_title"] for story in results["stories"]], ["Python 3.14 released"])

    def test_topic_date_window_excludes_old_stories(self):
        old = make_story(self.feed, "topic333", "Python 3.13 released")
        old.story_date = datetime.datetime.utcnow() - datetime.timedelta(days=3)
        old.save(update_fields=["story_date"])
        payload = self.save_topic()
        results = body_of(
            self.client.get("/reader/saved_search_results", {"id": payload["search"]["id"]})
        )
        self.assertEqual([story["story_title"] for story in results["stories"]], ["Python 3.14 released"])

    def test_topic_new_count_baseline_and_mark_seen_are_per_user(self):
        payload = self.save_topic(name="Follow Python", query="title:python")
        topic = payload["search"]
        self.assertTrue(topic["has_baseline"])
        self.assertEqual(topic["new_count"], 0)

        new_story = make_story(self.feed, "topic555", "Python 3.15 released")
        results = body_of(self.client.get("/reader/saved_search_results", {"id": topic["id"]}))
        self.assertEqual(results["new_count"], 1)
        self.assertEqual(results["new_source_count"], 1)
        fresh = next(story for story in results["stories"] if story["story_hash"] == new_story.story_hash)
        self.assertTrue(fresh["is_new"])

        # A refresh before the user marks the topic seen keeps the same new item.
        again = body_of(self.client.get("/reader/saved_search_results", {"id": topic["id"]}))
        self.assertEqual(again["new_count"], 1)

        snapshot = results["snapshot"]
        marked = body_of(self.client.post("/reader/saved_search_mark_seen", {
            "id": topic["id"], "up_to_id": snapshot["cap_story_id"],
            "snapshot_token": snapshot["token"],
            "query_version": snapshot["query_version"],
        }))
        self.assertEqual(marked["code"], 0)
        self.assertEqual(marked["search"]["new_count"], 0)
        after = body_of(self.client.get("/reader/saved_search_results", {"id": topic["id"]}))
        self.assertEqual(after["new_count"], 0)
        self.assertFalse(next(story for story in after["stories"] if story["story_hash"] == new_story.story_hash)["is_new"])

        other = User.objects.create_user("topic-marker-other", "marker-other@example.com", "pw")
        self.client.force_login(other)
        denied = body_of(self.client.post("/reader/saved_search_mark_seen", {"id": topic["id"]}))
        self.assertEqual(denied["code"], -1)
        self.assertEqual(SavedSearch.objects.get(pk=topic["id"]).cursor_story_id, marked["cursor_story_id"])

    def test_topic_mark_seen_requires_snapshot_and_does_not_mark_by_default(self):
        payload = self.save_topic(name="Snapshot Python", query="title:python")
        results = body_of(self.client.get("/reader/saved_search_results", {"id": payload["search"]["id"]}))
        missing = body_of(self.client.post("/reader/saved_search_mark_seen", {
            "id": payload["search"]["id"], "up_to_id": results["max_story_id"],
        }))
        self.assertEqual(missing["code"], -2)
        self.assertTrue(missing.get("stale"))
        after = body_of(self.client.get("/reader/saved_search_results", {"id": payload["search"]["id"]}))
        self.assertEqual(after["cursor_story_id"], results["cursor_story_id"])

    def test_topic_stale_tab_after_query_change_cannot_advance_cursor(self):
        payload = self.save_topic(name="Stale tab", query="title:python")
        topic_id = payload["search"]["id"]
        results = body_of(self.client.get("/reader/saved_search_results", {"id": topic_id}))
        snapshot = results["snapshot"]
        late = make_story(self.feed, "topic559", "Python 3.18 released")
        edited = self.save_topic(id=topic_id, name="Stale tab", query="title:python date:72h")
        current_cursor = edited["search"]["cursor_story_id"]
        self.assertGreaterEqual(current_cursor, late.pk)
        stale = body_of(self.client.post("/reader/saved_search_mark_seen", {
            "id": topic_id, "up_to_id": snapshot["cap_story_id"],
            "snapshot_token": snapshot["token"],
            "query_version": snapshot["query_version"],
        }))
        self.assertEqual(stale["code"], -2)
        self.assertTrue(stale.get("stale"))
        current = body_of(self.client.get("/reader/saved_search_results", {"id": topic_id}))
        self.assertEqual(current["cursor_story_id"], current_cursor)

    def test_topic_snapshot_cap_hides_late_fetch_from_unread_count(self):
        payload = self.save_topic(name="Cap Python", query="title:python")
        topic_id = payload["search"]["id"]
        first = body_of(self.client.get("/reader/saved_search_results", {"id": topic_id}))
        cap = first["snapshot"]["cap_story_id"]
        late = make_story(self.feed, "topic558", "Python 3.17 released")
        # The old snapshot cannot mark the late story seen; refreshing exposes it.
        too_new = body_of(self.client.post("/reader/saved_search_mark_seen", {
            "id": topic_id, "up_to_id": late.pk,
            "snapshot_token": first["snapshot"]["token"],
            "query_version": first["snapshot"]["query_version"],
        }))
        self.assertEqual(too_new["code"], -2)
        second = body_of(self.client.get("/reader/saved_search_results", {"id": topic_id}))
        self.assertEqual(second["new_count"], 1)
        self.assertGreater(second["snapshot"]["cap_story_id"], cap)

    def test_topic_new_count_truncates_at_200(self):
        payload = self.save_topic(name="Many Python", query="title:python")
        for index in range(205):
            make_story(self.feed, "bulk%03d" % index, "Python bulk %03d" % index)
        results = body_of(self.client.get("/reader/saved_search_results", {"id": payload["search"]["id"]}))
        self.assertEqual(results["new_count"], 200)
        self.assertTrue(results["new_count_truncated"])

    def test_topic_overlap_counts_late_commit_below_the_cursor(self):
        # A row committed after the high-water mark can carry an older id.
        # The bounded overlap window must expose it once, then mark it seen.
        MStory.objects.create(
            pk=999999, story_feed_id=self.feed.pk, story_hash="%s:topic999999" % self.feed.pk,
            story_guid="guid-topic999999", story_title="Python 3.30 released",
            story_permalink="https://example.com/topic999999",
            story_content_z=zlib.compress(b"<p>body</p>"), story_date=datetime.datetime.utcnow(),
        )
        payload = self.save_topic(name="Overlap Python", query="title:python")
        topic_id = payload["search"]["id"]
        first = body_of(self.client.get("/reader/saved_search_results", {"id": topic_id}))
        self.assertEqual(first["new_count"], 0)
        MStory.objects.create(
            pk=999998, story_feed_id=self.feed.pk, story_hash="%s:topic999998" % self.feed.pk,
            story_guid="guid-topic999998", story_title="Python 3.31 released",
            story_permalink="https://example.com/topic999998",
            story_content_z=zlib.compress(b"<p>body</p>"), story_date=datetime.datetime.utcnow(),
        )
        second = body_of(self.client.get("/reader/saved_search_results", {"id": topic_id}))
        self.assertEqual(second["new_count"], 1)
        late = next(story for story in second["stories"] if story["story_db_id"] == 999998)
        self.assertTrue(late["is_new"])
        snapshot = second["snapshot"]
        marked = body_of(self.client.post("/reader/saved_search_mark_seen", {
            "id": topic_id, "up_to_id": snapshot["cap_story_id"],
            "snapshot_token": snapshot["token"], "query_version": snapshot["query_version"],
        }))
        self.assertEqual(marked["code"], 0)
        after = body_of(self.client.get("/reader/saved_search_results", {"id": topic_id}))
        self.assertEqual(after["new_count"], 0)

    def test_topic_backfills_overlap_for_legacy_topic(self):
        payload = self.save_topic(name="Legacy Python", query="title:python")
        topic_id = payload["search"]["id"]
        first = body_of(self.client.get("/reader/saved_search_results", {"id": topic_id}))
        self.assertEqual(first["new_count"], 0)
        legacy = SavedSearch.objects.get(pk=topic_id)
        legacy.seen_overlap = []
        legacy.save(update_fields=["seen_overlap"])
        second = body_of(self.client.get("/reader/saved_search_results", {"id": topic_id}))
        self.assertEqual(second["new_count"], 0)
        self.assertTrue(SavedSearch.objects.get(pk=topic_id).seen_overlap)

    def test_topic_query_version_change_resets_baseline(self):
        payload = self.save_topic(name="Versioned Python", query="title:python")
        topic_id = payload["search"]["id"]
        make_story(self.feed, "topic556", "Python 3.16 released")
        before = body_of(self.client.get("/reader/saved_search_results", {"id": topic_id}))
        self.assertEqual(before["new_count"], 1)

        edited = self.save_topic(id=topic_id, name="Versioned Python", query="title:python date:72h")
        self.assertEqual(edited["code"], 0)
        self.assertTrue(edited["search"]["has_baseline"])
        self.assertEqual(edited["search"]["new_count"], 0)
        after = body_of(self.client.get("/reader/saved_search_results", {"id": topic_id}))
        self.assertEqual(after["new_count"], 0)

    def test_topic_new_count_reports_events_and_sources(self):
        from apps.reader.event_clustering import cluster_story

        payload = self.save_topic(name="Event follow", query="title:python", scope="all", feed_ids="")
        second = make_story(self.other_feed, "topic557", "Python 3.14 released today")
        cluster_story(self.python.story_hash)
        cluster_story(second.story_hash)
        results = body_of(self.client.get("/reader/saved_search_results", {"id": payload["search"]["id"]}))
        self.assertGreaterEqual(results["new_count"], 1)
        self.assertGreaterEqual(results["new_source_count"], 1)
        self.assertGreaterEqual(results["new_event_count"], 1)

    def test_topic_returns_authorized_event_counts(self):
        from apps.reader.event_clustering import cluster_story

        second = make_story(self.other_feed, "topic444", "Python 3.14 released today")
        cluster_story(self.python.story_hash)
        cluster_story(second.story_hash)
        payload = self.save_topic(name="Event topic", query="title:python", scope="all", feed_ids="")
        results = body_of(
            self.client.get("/reader/saved_search_results", {"id": payload["search"]["id"]})
        )
        event = next(story["event"] for story in results["stories"] if story["story_hash"] == self.python.story_hash)
        self.assertIsNotNone(event)
        self.assertGreaterEqual(event["story_count"], 2)
        self.assertGreaterEqual(event["source_count"], 2)

    def test_topic_edit_by_id_updates_in_place(self):
        payload = self.save_topic()
        topic_id = payload["search"]["id"]
        edited = self.save_topic(id=topic_id, name="Python releases renamed", query="title:python date:72h")
        self.assertEqual(edited["code"], 0)
        self.assertEqual(edited["search"]["id"], topic_id)
        saved = SavedSearch.objects.get(pk=topic_id)
        self.assertEqual(saved.name, "Python releases renamed")
        self.assertEqual(saved.query, "title:python date:72h")
        self.assertEqual(SavedSearch.objects.filter(user=self.user, kind="topic").count(), 1)

    def test_topic_edit_rejects_another_users_topic(self):
        payload = self.save_topic()
        other = User.objects.create_user("topic-editor-other", "editor-other@example.com", "pw")
        self.client.force_login(other)
        edited = self.save_topic(id=payload["search"]["id"], name="Stolen")
        self.assertEqual(edited["code"], -1)

    def test_topic_toggle_and_ownership(self):
        payload = self.save_topic()
        topic_id = payload["search"]["id"]
        toggled = body_of(self.client.post("/reader/toggle_saved_search", {"id": topic_id, "active": "0"}))
        self.assertEqual(toggled["code"], 0)
        self.assertFalse(SavedSearch.objects.get(pk=topic_id).active)
        inactive = body_of(self.client.get("/reader/saved_search_results", {"id": topic_id}))
        self.assertEqual(inactive["stories"], [])

        other = User.objects.create_user("topic-other", "other@example.com", "pw")
        self.client.force_login(other)
        self.assertEqual(self.client.get("/reader/saved_search_results", {"id": topic_id}).status_code, 404)
        self.assertEqual(
            body_of(self.client.post("/reader/toggle_saved_search", {"id": topic_id, "active": "1"}))["code"], -1
        )

    def test_paused_topic_stops_public_sharing_and_cannot_issue_new_link(self):
        payload = self.save_topic()
        topic_id = payload["search"]["id"]
        shared = body_of(self.client.post("/reader/share_saved_search", {"id": topic_id}))
        self.assertEqual(shared["code"], 0)
        token = shared["search"]["share_token"]
        body_of(self.client.post("/reader/toggle_saved_search", {"id": topic_id, "active": "0"}))
        self.client.logout()
        self.assertEqual(self.client.get("/reader/shared_search/%s" % token).status_code, 404)
        self.client.force_login(self.user)
        refused = body_of(self.client.post("/reader/share_saved_search", {"id": topic_id}))
        self.assertEqual(refused["code"], -1)

    def test_revoke_invalidates_token_and_reshare_uses_a_new_one(self):
        payload = self.save_topic()
        topic_id = payload["search"]["id"]
        first = body_of(self.client.post("/reader/share_saved_search", {"id": topic_id}))["search"]["share_token"]
        revoked = body_of(self.client.post("/reader/revoke_saved_search", {"id": topic_id}))
        self.assertEqual(revoked["code"], 0)
        self.assertEqual(revoked["search"]["share_token"], "")
        self.client.logout()
        self.assertEqual(body_of(self.client.get("/reader/shared_search/%s" % first))["code"], -1)
        self.client.force_login(self.user)
        second = body_of(self.client.post("/reader/share_saved_search", {"id": topic_id}))["search"]["share_token"]
        self.assertNotEqual(first, second)
        self.client.logout()
        shared = body_of(self.client.get("/reader/shared_search/%s" % second))
        self.assertEqual(shared["code"], 0)
