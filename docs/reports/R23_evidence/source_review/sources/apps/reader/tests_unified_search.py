"""R20 owner-scoped unified search across articles, saved stories and notes."""

import datetime
import io
import json
import zlib

from django.core.management import call_command

from django.contrib.auth.models import User
from django.test import TestCase

from apps.reader.models import StoryTag, UserSubscription
from apps.rss_feeds.models import MStarredStory
from apps.reader.tests_greader import make_feed, make_story


class UnifiedSearchTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("search1", "search1@example.com", "search-pass-123")
        self.other = User.objects.create_user("search2", "search2@example.com", "search-pass-123")
        self.feed = make_feed(title="Signal Desk", address="http://example.com/search-feed.xml")
        self.other_feed = make_feed(title="Private Desk", address="http://example.com/private-feed.xml")
        self.sub = UserSubscription.objects.create(user=self.user, feed=self.feed)
        self.other_sub = UserSubscription.objects.create(user=self.other, feed=self.other_feed)
        self.client.defaults["HTTP_USER_AGENT"] = "Mozilla/5.0 (X11; Linux x86_64) Chrome/126.0"
        self.client.force_login(self.user)

        self.story = self.make_search_story(
            self.feed, "search-a", "Grid operators restore power",
            "Engineers restored two substations after the storm. Grid operators expect full service today.",
            datetime.datetime(2026, 10, 3, 9, 0, 0),
        )
        self.second = self.make_search_story(
            self.feed, "search-b", "Harbor reopening delayed",
            "Cargo ships wait outside the harbor while inspectors check the pier.",
            datetime.datetime(2026, 10, 5, 9, 0, 0),
        )
        self.private_story = self.make_search_story(
            self.other_feed, "search-private", "Private grid memo",
            "Grid operators private notes must never appear for another reader.",
            datetime.datetime(2026, 10, 4, 9, 0, 0),
        )

    def make_search_story(self, feed, suffix, title, text, date):
        story = make_story(feed, suffix=suffix, title=title, body="<p>%s</p>" % text)
        story.story_text = text
        story.story_date = date
        story.save()
        return story

    def search(self, **params):
        response = self.client.get("/reader/search/", params)
        self.assertEqual(response.status_code, 200, response.content[:300])
        return json.loads(response.content)

    def save(self, story, quote="two substations", note="follow up with the grid desk"):
        response = self.client.post("/reader/mark_story_hash_as_starred", {
            "story_hash": story.story_hash,
            "user_notes": "article note about substations",
            "highlights_json": json.dumps([{
                "id": "hl-search-1",
                "quote": quote,
                "note": note,
                "start": story.story_text.find(quote),
                "end": story.story_text.find(quote) + len(quote),
                "content_hash": "hash-search-1",
            }]),
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(json.loads(response.content)["code"], 1)

    def test_page_and_article_search_are_owner_scoped(self):
        page = self.client.get("/search/")
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "NB-search-app")
        data = self.search(q="substations")
        self.assertEqual(data["code"], 1)
        self.assertEqual(data["ai_calls"], 0)
        hashes = [item["story_hash"] for item in data["results"]]
        self.assertIn(self.story.story_hash, hashes)
        self.assertNotIn(self.private_story.story_hash, hashes)
        item = [row for row in data["results"] if row["story_hash"] == self.story.story_hash][0]
        self.assertEqual(item["source"], "Signal Desk")
        self.assertFalse(item["saved"])
        self.assertIn(item["read_state"], ("read", "unread"))
        self.assertTrue(item["evidence"])
        self.assertIn("substations", item["evidence"][0]["text"].lower())

    def test_saved_highlights_notes_and_tags_are_searchable(self):
        self.save(self.story)
        self.client.post("/reader/add_story_tag", {"story_hash": self.story.story_hash, "tag": "energy"})
        data = self.search(q="grid desk", scope="notes")
        self.assertEqual(data["code"], 1)
        item = data["results"][0]
        self.assertTrue(item["saved"])
        self.assertEqual(item["tags"], ["energy"])
        fields = {entry["field"] for entry in item["evidence"]}
        self.assertIn("highlight_note", fields)
        self.assertEqual(item["evidence"][0]["highlight_id"], "hl-search-1")
        self.assertEqual(item["language"], "en")

        tagged = self.search(q="substations", tag="energy")
        self.assertIn(self.story.story_hash, [row["story_hash"] for row in tagged["results"]])
        empty = self.search(q="substations", tag="missing")
        self.assertEqual(empty["results"], [])

    def test_saved_scope_keeps_saved_story_outside_article_subscriptions(self):
        self.save(self.private_story, quote="private notes")
        data = self.search(q="private notes", scope="saved")
        self.assertEqual(data["code"], 1)
        self.assertEqual(len(data["results"]), 1)
        self.assertEqual(data["results"][0]["story_hash"], self.private_story.story_hash)
        article = self.search(q="private notes", scope="articles")
        self.assertEqual(article["results"], [])

    def test_source_date_and_sort_filters(self):
        data = self.search(q="grid", source=self.feed.pk)
        self.assertTrue(all(item["feed_id"] == self.feed.pk for item in data["results"]))
        data = self.search(q="grid", date_from="2026-10-03", date_to="2026-10-03")
        self.assertEqual([row["story_hash"] for row in data["results"]], [self.story.story_hash])
        data = self.search(q="grid", date_from="2026-10-06")
        self.assertEqual(data["results"], [])
        recent = self.search(scope="articles", sort="recent")
        dates = [item["date"] for item in recent["results"]]
        self.assertEqual(dates, sorted(dates, reverse=True))

    def test_pagination_is_stable_and_bounded(self):
        for index in range(12):
            self.make_search_story(
                self.feed, "page-%02d" % index, "Paging result %02d" % index,
                "Common keyword pagination body %02d" % index,
                datetime.datetime(2026, 9, 1 + index, 9, 0, 0),
            )
        first = self.search(q="Common keyword", page_size=5, page=1)
        second = self.search(q="Common keyword", page_size=5, page=2)
        third = self.search(q="Common keyword", page_size=5, page=3)
        self.assertEqual(len(first["results"]), 5)
        self.assertEqual(len(second["results"]), 5)
        self.assertEqual(len(third["results"]), 2)
        hashes = [item["story_hash"] for item in first["results"] + second["results"] + third["results"]]
        self.assertEqual(len(hashes), len(set(hashes)))
        self.assertTrue(first["has_more"])
        self.assertTrue(first["total_is_bounded"])
        self.assertEqual(third["page"], 3)

    def test_empty_query_and_special_characters(self):
        data = self.search(scope="articles")
        self.assertEqual(data["code"], 1)
        self.assertTrue(data["results"])
        special = self.search(q="'; DROP TABLE stories; -- <script>alert(1)</script>")
        self.assertEqual(special["code"], 1)
        self.assertEqual(special["results"], [])


    def test_saved_highlight_anchor_status_and_library_flag(self):
        self.save(self.story)
        anchored = self.search(q="two substations", scope="saved")["results"][0]
        self.assertTrue(anchored["in_library"])
        self.assertEqual(next(e for e in anchored["evidence"] if e["field"] == "highlight")["anchor_status"], "anchored")

        self.client.post("/reader/mark_story_hash_as_starred", {
            "story_hash": self.second.story_hash,
            "highlights_json": json.dumps([{
                "id": "hl-orphan",
                "quote": "This sentence is gone.",
                "note": "keep this quote",
                "start": 0,
                "end": 0,
                "content_hash": "hash-orphan",
            }]),
        })
        orphan = self.search(q="sentence is gone", scope="saved")["results"][0]
        self.assertEqual(orphan["story_hash"], self.second.story_hash)
        self.assertEqual(next(e for e in orphan["evidence"] if e["field"] == "highlight")["anchor_status"], "orphaned")

        self.client.post("/reader/mark_story_hash_as_starred", {
            "story_hash": self.private_story.story_hash,
            "highlights_json": json.dumps([{
                "id": "hl-ambiguous",
                "quote": "e",
                "note": "ambiguous quote",
                "start": 0,
                "end": 1,
                "content_hash": "hash-ambiguous",
            }]),
        })
        private = self.search(q="ambiguous quote", scope="saved")["results"][0]
        self.assertEqual(private["story_hash"], self.private_story.story_hash)
        self.assertFalse(private["in_library"])
        self.assertEqual(next(e for e in private["evidence"] if e["field"] == "highlight_note")["anchor_status"], "ambiguous")

        self.client.post("/reader/mark_story_hash_as_starred", {
            "story_hash": self.second.story_hash,
            "highlights_json": json.dumps([{
                "id": "hl-translated",
                "quote": "Cargo ships",
                "note": "translated quote",
                "representation": "translated",
                "content_hash": "hash-translated",
            }]),
        })
        translated = self.search(q="translated quote", scope="saved")["results"][0]
        self.assertEqual(translated["story_hash"], self.second.story_hash)
        self.assertEqual(next(e for e in translated["evidence"] if e["field"] == "highlight_note")["anchor_status"], "translated")

    def test_saved_search_finds_old_rows_beyond_200_and_paginates_stably(self):
        rows = []
        base = datetime.datetime(2025, 1, 1, 9, 0, 0)
        for index in range(205):
            guid = "old-saved-%03d" % index
            rows.append(MStarredStory(
                user_id=self.user.pk,
                starred_date=base + datetime.timedelta(days=index),
                story_feed_id=self.feed.pk,
                story_date=base + datetime.timedelta(days=index),
                story_title="Archived item %03d" % index,
                story_content="Common archived body %03d." % index,
                story_guid=guid,
                story_hash="old:%03d" % index,
                user_notes="unique-old-needle" if index == 0 else "",
                highlights=[],
                search_text=(
                    "Archived item %03d Common archived body %03d. %s"
                    % (index, index, "unique-old-needle" if index == 0 else "")
                ).lower(),
                search_notes="unique-old-needle" if index == 0 else "",
            ))
        MStarredStory.objects.bulk_create(rows)

        old = self.search(q="unique-old-needle", scope="saved")
        self.assertEqual(old["candidate_count"], 1)
        self.assertEqual([row["story_hash"] for row in old["results"]], ["old:000"])

        first = self.search(q="common", scope="saved", page_size=20, page=1)
        second = self.search(q="common", scope="saved", page_size=20, page=2)
        self.assertEqual(first["candidate_count"], 205)
        self.assertEqual(len(first["results"]), 20)
        self.assertEqual(len(second["results"]), 20)
        hashes = [row["story_hash"] for row in first["results"] + second["results"]]
        self.assertEqual(len(hashes), len(set(hashes)))
        self.assertTrue(first["has_more"])
        self.assertEqual(first["results"][0]["story_hash"], "old:204")

    def test_saved_search_handles_more_than_1000_compressed_rows_with_exact_count(self):
        rows = []
        base = datetime.datetime(2024, 1, 1, 9, 0, 0)
        for index in range(1100):
            body = "Bulkneedle compressed body %04d." % index
            rows.append(MStarredStory(
                user_id=self.user.pk,
                starred_date=base + datetime.timedelta(minutes=index),
                story_feed_id=self.feed.pk,
                story_date=base + datetime.timedelta(minutes=index),
                story_title="Bulk saved %04d" % index,
                story_guid="bulk-%04d" % index,
                story_hash="bulk:%04d" % index,
                story_content_z=zlib.compress(body.encode("utf-8")),
                story_content=None,
                user_notes="bulk-unique-needle" if index == 0 else "",
                highlights=[],
                search_text=("Bulk saved %04d %s %s" % (
                    index, body, "bulk-unique-needle" if index == 0 else ""
                )).lower(),
                search_notes="bulk-unique-needle" if index == 0 else "",
            ))
        MStarredStory.objects.bulk_create(rows, batch_size=200)

        unique = self.search(q="bulk-unique-needle", scope="saved")
        self.assertEqual(unique["candidate_count"], 1)
        self.assertEqual([row["story_hash"] for row in unique["results"]], ["bulk:0000"])
        last = self.search(q="bulkneedle", scope="saved", page_size=20, page=55)
        self.assertEqual(last["candidate_count"], 1100)
        self.assertEqual(len(last["results"]), 20)
        self.assertFalse(last["has_more"])
        self.assertTrue(last["total_is_bounded"] is False)

    def test_legacy_saved_tags_are_filterable(self):
        self.save(self.story)
        MStarredStory.objects.filter(user_id=self.user.pk, story_hash=self.story.story_hash).update(user_tags=["legacy-tag"])
        MStarredStory.objects.get(user_id=self.user.pk, story_hash=self.story.story_hash).save()
        data = self.search(q="substations", tag="legacy-tag")
        self.assertIn(self.story.story_hash, [row["story_hash"] for row in data["results"]])
        self.assertIn("legacy-tag", [row["tag"] for row in data["tags"]])

    def test_other_user_sees_only_their_saved_records(self):
        self.save(self.story)
        self.client.force_login(self.other)
        data = self.search(q="substations", scope="all")
        self.assertEqual(data["results"], [])
        own = self.search(q="private", scope="all")
        self.assertEqual([row["story_hash"] for row in own["results"]], [self.private_story.story_hash])
    def test_saved_search_reads_compressed_body_and_ignores_json_structure(self):
        story = MStarredStory.objects.create(
            user_id=self.user.pk,
            story_feed_id=self.feed.pk,
            story_date=datetime.datetime(2026, 8, 1, 9, 0, 0),
            story_title="Compressed saved item",
            story_guid="compressed-saved-1",
            story_content="<p>Compressed-body-needle lives only in zlib storage.</p>",
            user_tags=["opaque"],
            user_notes="",
            highlights=[],
        )
        story.story_hash = "compressed:0001"
        story.save()
        self.assertIsNone(story.story_content)
        self.assertTrue(story.story_content_z)
        found = self.search(q="compressed-body-needle", scope="saved")
        self.assertEqual(found["candidate_count"], 1)
        self.assertEqual([row["story_hash"] for row in found["results"]], [story.story_hash])
        self.assertNotIn("user_tags", found["results"][0]["evidence"][0]["text"])
        structure = self.search(q="user_tags", scope="saved")
        self.assertEqual(structure["results"], [])
        self.assertEqual(structure["candidate_count"], 0)

    def test_saved_search_terms_are_and_across_title_body_and_notes(self):
        self.save(self.story)
        found = self.search(q="Grid substations follow", scope="saved")
        self.assertEqual(found["candidate_count"], 1)
        self.assertEqual(found["results"][0]["story_hash"], self.story.story_hash)
        missing = self.search(q="Grid substations absentterm", scope="saved")
        self.assertEqual(missing["candidate_count"], 0)
        self.assertEqual(missing["results"], [])

    def test_search_index_stays_synced_for_queryset_writes(self):
        self.save(self.story)
        row = MStarredStory.objects.get(user_id=self.user.pk, story_hash=self.story.story_hash)
        MStarredStory.objects.filter(pk=row.pk).update(
            user_notes="updated needle", story_content="<p>fresh body needle</p>"
        )
        row.refresh_from_db()
        self.assertIn("updated needle", row.search_notes)
        self.assertIn("fresh body needle", row.search_text)
        found = self.search(q="fresh body needle", scope="saved")
        self.assertIn(self.story.story_hash, [item["story_hash"] for item in found["results"]])

        row.user_notes = "bulk needle"
        MStarredStory.objects.filter(pk=row.pk).bulk_update([row], ["user_notes"])
        row.refresh_from_db()
        self.assertIn("bulk needle", row.search_notes)
        self.assertIn("bulk needle", self.search(q="bulk needle", scope="saved")["results"][0]["evidence"][0]["text"])

        MStarredStory.objects.filter(pk=row.pk).update(user_notes="", highlights=[])
        row.refresh_from_db()
        self.assertEqual(row.search_notes, "")
        self.assertEqual(self.search(q="bulk needle", scope="saved")["results"], [])

        MStarredStory.objects.filter(pk=row.pk).update(story_content="")
        row.refresh_from_db()
        self.assertNotIn("fresh body needle", row.search_text)
        self.assertEqual(self.search(q="fresh body needle", scope="saved")["results"], [])

    def test_bulk_create_prepares_search_fields(self):
        now = datetime.datetime(2026, 10, 6, 9, 0, 0)
        row = MStarredStory(
            user_id=self.user.pk, story_feed_id=self.feed.pk,
            story_guid="bulk-create-1", story_hash="bulk-create-1",
            story_title="Bulk create title", story_content="<p>bulk create needle</p>",
            starred_date=now, story_date=now,
        )
        MStarredStory.objects.bulk_create([row])
        found = self.search(q="bulk create needle", scope="saved")
        self.assertEqual([item["story_hash"] for item in found["results"]], ["bulk-create-1"])

    def test_rebuild_starred_search_index_command(self):
        self.save(self.story)
        row = MStarredStory.objects.get(user_id=self.user.pk, story_hash=self.story.story_hash)
        MStarredStory.objects.filter(pk=row.pk).update(
            search_text="stale", search_notes="stale", search_tags=[]
        )
        dry = io.StringIO()
        call_command("rebuild_starred_search_index", batch_size=5, dry_run=True, stdout=dry)
        self.assertIn("dry_run=True", dry.getvalue())
        row.refresh_from_db()
        self.assertEqual(row.search_text, "stale")

        out = io.StringIO()
        call_command("rebuild_starred_search_index", batch_size=5, stdout=out)
        self.assertIn("updated=1", out.getvalue())
        row.refresh_from_db()
        self.assertIn("article note about substations", row.search_notes)
        found = self.search(q="article note about substations", scope="notes")
        self.assertIn(self.story.story_hash, [item["story_hash"] for item in found["results"]])

    def test_explicit_hash_selection_limits_mixed_and_saved_results(self):
        self.save(self.story)
        selected = self.search(hashes=self.second.story_hash, scope="all")
        self.assertEqual([row["story_hash"] for row in selected["results"]], [self.second.story_hash])
        self.assertEqual(selected["filters"]["hashes"], [self.second.story_hash])
        saved_selected = self.search(hashes=self.story.story_hash, scope="saved")
        self.assertEqual([row["story_hash"] for row in saved_selected["results"]], [self.story.story_hash])
        other_saved = self.search(hashes=self.second.story_hash, scope="saved")
        self.assertEqual(other_saved["results"], [])
        self.assertEqual(other_saved["candidate_count"], 0)
