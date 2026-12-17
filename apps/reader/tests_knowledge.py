"""R18 personal knowledge: anchored highlights, notes and export."""

import json

from django.contrib.auth.models import User
from django.test import TestCase

from apps.reader.tests_greader import make_feed, make_story
from apps.reader.models import StoryTag
from apps.rss_feeds.models import MStarredStory


class KnowledgeHighlightTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("know1", "know1@example.com", "know-pass-123")
        self.other = User.objects.create_user("know2", "know2@example.com", "know-pass-123")
        self.feed = make_feed(address="http://example.com/knowledge.xml")
        self.story = make_story(self.feed, suffix="know111", title="Knowledge story", body="<p>A useful passage for notes.</p>")
        self.client.defaults["HTTP_USER_AGENT"] = "Mozilla/5.0 (X11; Linux x86_64) Chrome/126.0"
        self.client.force_login(self.user)

    def post(self, data):
        response = self.client.post("/reader/knowledge/highlights", data)
        self.assertEqual(response.status_code, 200, response.content[:300])
        return json.loads(response.content)

    def test_create_is_idempotent_and_saves_the_story(self):
        payload = {
            "story_hash": self.story.story_hash,
            "action": "create",
            "quote": "useful passage",
            "prefix": "A ",
            "suffix": " for notes.",
            "start": 2,
            "end": 16,
            "note": "first thought",
            "idempotency_key": "key-1",
        }
        first = self.post(payload)
        second = self.post(payload)
        self.assertEqual(first["code"], 1)
        self.assertEqual(first["highlight"]["id"], second["highlight"]["id"])
        saved = MStarredStory.objects.get(user_id=self.user.pk, story_hash=self.story.story_hash)
        self.assertEqual(len(saved.highlights), 1)
        self.assertEqual(saved.highlights[0]["quote"], "useful passage")
        self.assertEqual(saved.highlights[0]["note"], "first thought")

    def test_note_update_and_export_are_owner_scoped(self):
        created = self.post({
            "story_hash": self.story.story_hash,
            "action": "create",
            "quote": "useful passage",
            "idempotency_key": "key-2",
        })
        highlight_id = created["highlight"]["id"]
        updated = self.post({
            "story_hash": self.story.story_hash,
            "action": "update",
            "id": highlight_id,
            "note": "updated note",
        })
        self.assertEqual(updated["code"], 1)
        self.assertEqual(updated["highlights"][0]["note"], "updated note")
        export = self.client.get("/reader/knowledge/export", {"story_hash": self.story.story_hash})
        self.assertEqual(export.status_code, 200)
        self.assertNotIn(b"updated note", export.content)
        self.assertNotIn(b"> useful passage", export.content)
        private_export = self.client.get("/reader/knowledge/export", {
            "story_hash": self.story.story_hash, "include_private": "1",
        })
        self.assertIn(b"updated note", private_export.content)
        self.assertIn(b"> useful passage", private_export.content)

        self.client.force_login(self.other)
        other_update = self.post({
            "story_hash": self.story.story_hash,
            "action": "update",
            "id": highlight_id,
            "note": "not mine",
        })
        self.assertEqual(other_update["code"], -1)
        listing = self.client.get("/reader/knowledge/highlights", {"story_hash": self.story.story_hash})
        self.assertEqual(json.loads(listing.content)["highlights"], [])

    def test_delete_keeps_the_saved_story(self):
        created = self.post({
            "story_hash": self.story.story_hash,
            "action": "create",
            "quote": "useful passage",
        })
        deleted = self.post({
            "story_hash": self.story.story_hash,
            "action": "delete",
            "id": created["highlight"]["id"],
        })
        self.assertEqual(deleted["code"], 1)
        self.assertEqual(deleted["highlights"], [])
        self.assertTrue(MStarredStory.objects.filter(user_id=self.user.pk, story_hash=self.story.story_hash).exists())

    def test_legacy_mark_accepts_object_highlights(self):
        highlights = [{"id": "hl-1", "quote": "useful passage", "note": "legacy client"}]
        response = self.client.post("/reader/mark_story_hash_as_starred", {
            "story_hash": self.story.story_hash,
            "highlights_json": json.dumps(highlights),
        })
        self.assertEqual(response.status_code, 200)
        saved = MStarredStory.objects.get(user_id=self.user.pk, story_hash=self.story.story_hash)
        self.assertEqual(saved.highlights[0]["id"], "hl-1")

    def test_article_note_and_legacy_string_highlights_survive(self):
        response = self.client.post("/reader/mark_story_hash_as_starred", {
            "story_hash": self.story.story_hash,
            "user_notes": "article level note",
            "highlights": ["legacy quote"],
        })
        self.assertEqual(response.status_code, 200)
        saved = MStarredStory.objects.get(user_id=self.user.pk, story_hash=self.story.story_hash)
        self.assertEqual(saved.user_notes, "article level note")
        self.assertEqual(saved.highlights, ["legacy quote"])
        export = self.client.get("/reader/knowledge/export", {"story_hash": self.story.story_hash})
        self.assertNotIn(b"article level note", export.content)
        self.assertNotIn(b"> legacy quote", export.content)
        private_export = self.client.get("/reader/knowledge/export", {
            "story_hash": self.story.story_hash, "include_private": "1",
        })
        self.assertIn(b"article level note", private_export.content)
        self.assertIn(b"> legacy quote", private_export.content)
        created = self.post({
            "story_hash": self.story.story_hash,
            "action": "create",
            "quote": "another quote",
        })
        self.assertEqual(created["code"], 1)
        saved.refresh_from_db()
        self.assertEqual(saved.user_notes, "article level note")
        self.assertEqual(len(saved.highlights), 2)

    def test_export_is_owner_scoped(self):
        self.client.force_login(self.other)
        response = self.client.get("/reader/knowledge/export", {"story_hash": self.story.story_hash})
        self.assertEqual(response.status_code, 404)


class KnowledgeWorkspaceTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("know3", "know3@example.com", "know-pass-123")
        self.other = User.objects.create_user("know4", "know4@example.com", "know-pass-123")
        self.feed = make_feed(address="http://example.com/knowledge-workspace.xml")
        self.story = make_story(self.feed, suffix="know222", title="Knowledge workspace story", body="<p>A useful passage for notes.</p>")
        self.client.defaults["HTTP_USER_AGENT"] = "Mozilla/5.0 (X11; Linux x86_64) Chrome/126.0"
        self.client.force_login(self.user)
        self.post({
            "story_hash": self.story.story_hash,
            "action": "create",
            "quote": "useful passage",
            "note": "workspace quote note",
            "prefix": "A ",
            "suffix": " for notes.",
            "start": 2,
            "end": 16,
            "content_hash": "hash-1",
        })
        self.client.post("/reader/add_story_tag", {
            "story_hash": self.story.story_hash,
            "tag": "research",
        })

    def post(self, data):
        response = self.client.post("/reader/knowledge/highlights", data)
        self.assertEqual(response.status_code, 200, response.content[:300])
        return json.loads(response.content)

    def library(self, **params):
        response = self.client.get("/reader/knowledge/library", params)
        self.assertEqual(response.status_code, 200)
        return json.loads(response.content)

    def test_page_and_library_are_owner_scoped(self):
        page = self.client.get("/saved/knowledge")
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "NB-knowledge")
        data = self.library()
        self.assertEqual(data["code"], 1)
        self.assertEqual(data["total"], 1)
        item = data["items"][0]
        self.assertEqual(item["story_hash"], self.story.story_hash)
        self.assertEqual(item["tags"], ["research"])
        self.assertTrue(item["anchored"])
        self.assertEqual(item["highlights"][0]["quote"], "useful passage")
        self.client.force_login(self.other)
        self.assertEqual(self.library()["total"], 0)

    def test_search_and_tag_filter(self):
        self.assertEqual(self.library(q="workspace quote")["total"], 1)
        self.assertEqual(self.library(q="nothing-here")["total"], 0)
        self.assertEqual(self.library(tag="research")["total"], 1)
        self.assertEqual(self.library(tag="other")["total"], 0)

    def test_article_note_update_keeps_highlights_and_tags(self):
        before = MStarredStory.objects.get(user_id=self.user.pk, story_hash=self.story.story_hash)
        response = self.client.post("/reader/knowledge/story", json.dumps({
            "story_hash": self.story.story_hash,
            "note": "my article note",
            "expected_updated_at": before.starred_updated.isoformat(),
        }), content_type="application/json")
        data = json.loads(response.content)
        self.assertEqual(data["code"], 1)
        after = MStarredStory.objects.get(user_id=self.user.pk, story_hash=self.story.story_hash)
        self.assertEqual(after.user_notes, "my article note")
        self.assertEqual(len(after.highlights), 1)
        self.assertEqual(StoryTag.for_story(self.user.pk, self.story.story_hash), ["research"])

    def test_article_note_conflict_and_owner_scope(self):
        before = MStarredStory.objects.get(user_id=self.user.pk, story_hash=self.story.story_hash)
        response = self.client.post("/reader/knowledge/story", json.dumps({
            "story_hash": self.story.story_hash,
            "note": "stale",
            "expected_updated_at": "2000-01-01T00:00:00",
        }), content_type="application/json")
        self.assertEqual(json.loads(response.content)["conflict"], True)
        self.client.force_login(self.other)
        response = self.client.post("/reader/knowledge/story", json.dumps({
            "story_hash": self.story.story_hash,
            "note": "not mine",
        }), content_type="application/json")
        self.assertEqual(json.loads(response.content)["code"], -1)


class OrphanedStarredCleanupTests(TestCase):
    def test_deleting_a_user_removes_only_their_starred_rows(self):
        from apps.rss_feeds.models import MStarredStoryCounts

        owner = User.objects.create_user("orphan-owner", "orphan@example.com", "x")
        other = User.objects.create_user("orphan-other", "other@example.com", "x")
        for user in (owner, other):
            MStarredStory.objects.create(
                user_id=user.pk,
                story_feed_id=9999,
                story_guid="orphan-%s" % user.pk,
                story_title="Orphan candidate",
                story_content="<p>Saved body.</p>",
            )
            MStarredStoryCounts.objects.create(user_id=user.pk, feed_id=9999, count=1)

        owner.delete()

        self.assertFalse(MStarredStory.objects.filter(user_id=owner.pk).exists())
        self.assertFalse(MStarredStoryCounts.objects.filter(user_id=owner.pk).exists())
        self.assertTrue(MStarredStory.objects.filter(user_id=other.pk).exists())
        self.assertTrue(MStarredStoryCounts.objects.filter(user_id=other.pk).exists())
