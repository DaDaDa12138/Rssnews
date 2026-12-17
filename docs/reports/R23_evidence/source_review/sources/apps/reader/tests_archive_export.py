"""R23 personal archive export tests: privacy, ZIP integrity and ownership."""

import io
import json
import zipfile

from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import Client, TestCase

from apps.reader import archive_export
from apps.reader.models import AIDigest, UserSubscription
from apps.reader.tests_greader import make_feed, make_story
from apps.rss_feeds.models import MStarredStory


class ArchiveExportTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("archive1", "archive1@example.com", "archive-pass-123")
        self.other = User.objects.create_user("archive2", "archive2@example.com", "archive-pass-123")
        self.feed = make_feed(title="Archive Feed", address="http://example.com/archive.xml")
        self.story = make_story(
            self.feed, suffix="arch001", title="First archive story",
            body="<p>Public body for archive excerpt.</p>",
        )
        self.story2 = make_story(
            self.feed, suffix="arch002", title="Second archive story",
            body="<p>Another public body.</p>",
        )
        self.saved = self.make_saved(self.story, title="First archive story", notes="private note",
                                     highlights=[{"quote": "private quote", "note": "highlight note"}],
                                     tags=["private-tag"])
        self.saved2 = self.make_saved(self.story2, title="Second archive story")
        self.client.defaults["HTTP_USER_AGENT"] = "Mozilla/5.0 (X11; Linux x86_64) Chrome/126.0"
        self.client.force_login(self.user)

    def make_saved(self, story, title=None, notes="", highlights=None, tags=None):
        return MStarredStory.objects.create(
            user_id=self.user.pk,
            story_feed_id=self.feed.pk,
            story_guid=story.story_guid,
            story_title=title or story.story_title,
            story_content="<p>Saved story body for archive.</p>",
            story_permalink=story.story_permalink,
            story_date=story.story_date,
            user_notes=notes,
            highlights=highlights or [],
            user_tags=tags or [],
        )

    def preview(self, **params):
        response = self.client.get("/reader/archive/preview", params)
        self.assertEqual(response.status_code, 200, response.content[:300])
        return json.loads(response.content)

    def export(self, snapshot):
        return self.client.post(
            "/reader/archive/export",
            data=json.dumps({"snapshot": snapshot}),
            content_type="application/json",
        )

    def test_preview_defaults_to_metadata_and_export_requires_explicit_private(self):
        data = self.preview(hashes=self.saved.story_hash)
        self.assertEqual(data["code"], 1)
        self.assertEqual(data["count"], 1)
        self.assertTrue(data["private_available"])
        self.assertFalse(data["private_included"])
        self.assertIn("Private notes, highlights, and personal tags are excluded.", " ".join(data["omissions"]))
        self.assertNotIn("notes", data["fields"])
        response = self.export(data["snapshot"])
        self.assertEqual(response.status_code, 200)
        body = response.content.decode("utf-8")
        self.assertIn("# First archive story", body)
        self.assertIn("Original:", body)
        self.assertNotIn("private note", body)
        self.assertNotIn("private quote", body)
        self.assertNotIn("private-tag", body)
        self.assertIn("no-store", response["Cache-Control"])

        private = self.preview(hashes=self.saved.story_hash, include_private="1")
        self.assertTrue(private["private_included"])
        self.assertIn("notes", private["fields"])
        private_body = self.export(private["snapshot"]).content.decode("utf-8")
        self.assertIn("private note", private_body)
        self.assertIn("private quote", private_body)
        self.assertIn("private-tag", private_body)

        excerpt = self.preview(hashes=self.saved.story_hash, include_excerpt="1")
        excerpt_body = self.export(excerpt["snapshot"]).content.decode("utf-8")
        self.assertIn("Public excerpt", excerpt_body)
        self.assertIn("Saved story body for archive.", excerpt_body)

    def test_multiple_articles_build_a_consistent_unicode_zip(self):
        self.saved.story_title = "Same / 中文 😀"
        self.saved.save()
        self.saved2.story_title = "Same / 中文 😀"
        self.saved2.save()
        data = self.preview(hashes="%s,%s" % (self.saved.story_hash, self.saved2.story_hash))
        self.assertEqual(data["count"], 2)
        response = self.export(data["snapshot"])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/zip")
        archive = zipfile.ZipFile(io.BytesIO(response.content))
        names = archive.namelist()
        self.assertIn("index.md", names)
        self.assertIn("manifest.json", names)
        manifest = json.loads(archive.read("manifest.json").decode("utf-8"))
        self.assertEqual(manifest["schema_version"], 1)
        self.assertEqual(len(manifest["records"]), 2)
        self.assertEqual(len(set(record["file"] for record in manifest["records"])), 2)
        for record in manifest["records"]:
            self.assertIn(record["file"], names)
            self.assertTrue(record["file"].startswith("articles/"))
            self.assertNotIn("..", record["file"])
            self.assertEqual(
                manifest["hashes"][record["file"]],
                archive_export._file_sha256(archive.read(record["file"])),
            )
        self.assertIn("中文", archive.read("index.md").decode("utf-8"))
        self.assertNotIn("user_id", archive.read("manifest.json").decode("utf-8"))

    def test_selected_export_omits_unavailable_stories_and_marks_manifest(self):
        third = self.make_saved(
            make_story(self.feed, suffix="arch003", title="Third archive story"),
            title="Third archive story",
        )
        data = self.preview(hashes="%s,%s,%s" % (self.saved.story_hash, self.saved2.story_hash, third.story_hash))
        self.assertEqual(data["count"], 3)
        third.delete()
        response = self.export(data["snapshot"])
        self.assertEqual(response.status_code, 200)
        archive = zipfile.ZipFile(io.BytesIO(response.content))
        manifest = json.loads(archive.read("manifest.json").decode("utf-8"))
        self.assertEqual(len(manifest["records"]), 2)
        self.assertIn("unavailable", " ".join(manifest["omissions"]))

    def test_preview_and_download_are_owner_scoped(self):
        data = self.preview(hashes=self.saved.story_hash)
        token = data["snapshot"]
        self.client.force_login(self.other)
        other_preview = self.preview(hashes=self.saved.story_hash)
        self.assertEqual(other_preview["code"], -1)
        self.assertEqual(other_preview["count"] if "count" in other_preview else 0, 0)
        response = self.export(token)
        self.assertEqual(response.status_code, 410)
        self.assertEqual(self.client.get("/reader/knowledge/export", {"story_hash": self.saved.story_hash}).status_code, 404)

    def test_expired_snapshot_is_rejected(self):
        data = self.preview(hashes=self.saved.story_hash)
        token = data["snapshot"]
        cache.set(
            archive_export.SNAPSHOT_PREFIX + token,
            {**cache.get(archive_export.SNAPSHOT_PREFIX + token), "expires_at": 0},
            archive_export.SNAPSHOT_TTL,
        )
        response = self.export(token)
        self.assertEqual(response.status_code, 410)

    def test_export_post_requires_csrf(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        data = self.preview(hashes=self.saved.story_hash)
        response = client.post(
            "/reader/archive/export",
            data=json.dumps({"snapshot": data["snapshot"]}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 403)

    def test_research_and_brief_exports_preserve_sources_and_provenance(self):
        source = {
            "hash": self.story.story_hash,
            "title": "First archive story",
            "permalink": self.story.story_permalink,
            "date": "2026-10-01",
            "feed_id": self.feed.pk,
            "saved": True,
            "in_library": False,
            "notes": True,
        }
        research = AIDigest.objects.create(
            user=self.user,
            input_kind="research",
            options={"question": "What changed?", "include_notes": True, "context_notes_included": True},
            overview="The answer cites [1].",
            sections=[{"title": "Sources", "stories": [source]}],
            model_name="test-model",
            story_count=1,
        )
        data = self.preview(kind="digest", digest_id=research.pk)
        self.assertTrue(data["requires_private"])
        body = self.export(data["snapshot"]).content.decode("utf-8")
        self.assertIn("Research answer: What changed?", body)
        self.assertNotIn("The answer cites", body)
        self.assertIn("First archive story", body)
        self.assertIn("https://example.com/arch001", body)
        self.assertIn("no longer in library", body)
        self.assertIn("personal notes were in the saved context", body)
        private = self.preview(kind="digest", digest_id=research.pk, include_private="1")
        private_body = self.export(private["snapshot"]).content.decode("utf-8")
        self.assertIn("The answer cites [1].", private_body)

        brief = AIDigest.objects.create(
            user=self.user,
            input_kind="scheduled",
            options={"schedule_name": "Weekly brief", "context_notes_included": False},
            overview="Public brief overview.",
            bullets=[{"label": "Theme", "text": "Something changed.", "sources": [self.story.story_hash]}],
            sections=[{
                "title": "Stories",
                "line": "Read these.",
                "stories": [source],
                "citations": {self.story.story_hash: source},
            }],
            model_name="test-model",
            window_hours=24,
            story_count=1,
        )
        data = self.preview(kind="digest", digest_id=brief.pk)
        self.assertFalse(data["requires_private"])
        body = self.export(data["snapshot"]).content.decode("utf-8")
        self.assertIn("Public brief overview.", body)
        self.assertIn("Something changed.", body)
        self.assertIn("First archive story", body)

    def test_legacy_research_without_provenance_requires_explicit_private_opt_in(self):
        digest = AIDigest.objects.create(
            user=self.user,
            input_kind="research",
            options={"question": "Old answer"},
            overview="Legacy answer text.",
            sections=[],
            model_name="test-model",
        )
        data = self.preview(kind="digest", digest_id=digest.pk)
        self.assertTrue(data["requires_private"])
        body = self.export(data["snapshot"]).content.decode("utf-8")
        self.assertNotIn("Legacy answer text.", body)
        private = self.preview(kind="digest", digest_id=digest.pk, include_private="1")
        self.assertIn("Legacy answer text.", self.export(private["snapshot"]).content.decode("utf-8"))

    def test_unsafe_links_and_malicious_titles_are_sanitized(self):
        self.saved.story_title = "../[x](javascript:alert(1)) <img src=x onerror=alert(1)>"
        self.saved.story_permalink = "javascript:alert(1)"
        self.saved.user_notes = "private note [y](javascript:alert(2))"
        self.saved.save()
        data = self.preview(hashes=self.saved.story_hash, include_private="1")
        response = self.export(data["snapshot"])
        body = response.content.decode("utf-8")
        self.assertNotIn("<img", body)
        self.assertNotIn("javascript:", body)
        self.assertIn("link unavailable", body)
        self.assertNotIn("..", response["Content-Disposition"].split("filename=")[-1])

    def test_tag_range_is_explicitly_bounded(self):
        for index in range(101):
            story = make_story(self.feed, suffix="tag%04d" % index, title="Tagged %s" % index)
            self.make_saved(story, title="Tagged %s" % index, tags=["bulk-r23"])
        data = self.preview(range="tag", tag="bulk-r23")
        self.assertTrue(data["bounded"])
        self.assertLessEqual(data["count"], 100)
        self.assertIn("first 100 records", " ".join(data["omissions"]).lower())

    def test_search_all_does_not_double_count_saved_stories(self):
        data = self.preview(range="search", q="archive", scope="all")
        self.assertEqual(data["count"], 2)
