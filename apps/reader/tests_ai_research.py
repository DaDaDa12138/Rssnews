"""Selected-document research: scope, streaming, citations and owner isolation."""

import json
import time
from datetime import timedelta
from unittest.mock import MagicMock, patch

import redis
from django.conf import settings
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone

from apps.reader import ai_summary, ai_inputs, research
from apps.reader.models import AIDigest, UserSubscription
from apps.rss_feeds.models import Feed, MStarredStory, MStory

LOCO = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
BROWSER = "Mozilla/5.0 (X11; Linux x86_64) Chrome/131.0.0.0 Safari/537.36"


def sse_events(response):
    body = b"".join(response.streaming_content).decode("utf-8")
    events = []
    for block in body.split("\n\n"):
        for line in block.split("\n"):
            if line.startswith("data: "):
                events.append(json.loads(line[len("data: "):]))
    return events


@override_settings(
    AI_ENABLED=True,
    AI_SCOPE_BACKGROUND=False,
    AI_ALLOW_UNBOUNDED_BUDGET=True,
    AI_BASE_URL="http://ai.invalid/v1",
    AI_API_KEY="k",
    AI_MODEL="test-model",
    CACHES=LOCO,
)
class ResearchTests(TestCase):
    def setUp(self):
        cache.clear()
        self.redis = redis.Redis(connection_pool=settings.REDIS_POOL)
        self.redis.set(settings.AI_WORKER_HEARTBEAT_KEY, "idle:%s" % time.time(), ex=180)
        self.user = User.objects.create_user("research-owner", "research@example.com", "x")
        self.other = User.objects.create_user("research-other", "other@example.com", "x")
        self.client.defaults["HTTP_USER_AGENT"] = BROWSER
        self.client.force_login(self.user)
        self.feed = Feed.objects.create(feed_address="http://research.example.com/feed", feed_title="Research Feed")
        UserSubscription.objects.create(user=self.user, feed=self.feed, active=True)
        self.stories = []
        for index in range(3):
            self.stories.append(
                MStory.objects.create(
                    story_hash="%s:research%s" % (self.feed.pk, index),
                    story_guid="research-%s" % index,
                    story_feed_id=self.feed.pk,
                    story_title="Grid report %s" % index,
                    story_content="<p>Substantive grid report %s with enough readable text for research.</p>" % index,
                    story_date=timezone.now() - timedelta(hours=1),
                )
            )

    def tearDown(self):
        self.redis.delete(settings.AI_WORKER_HEARTBEAT_KEY)

    def stream_model(self, pieces):
        def fake(prompt, system=None, config=None, style="brief", **kwargs):
            for piece in pieces:
                yield piece
        return fake

    def post_stream(self, payload):
        response = self.client.post(
            "/reader/ai/research/stream",
            data=json.dumps(payload), content_type="application/json",
        )
        return sse_events(response)

    def clear_cooldown(self):
        cache.delete("ai-research-cooldown:%s" % self.user.pk)

    @override_settings(AI_MAX_TOKENS=512)
    def test_research_streams_and_persists_a_cited_answer(self):
        target = self.stories[0].story_hash
        pieces = ["The grid ", "held [[#%s]]." % target]
        with patch.object(ai_summary, "stream_model", MagicMock(side_effect=self.stream_model(pieces))) as model:
            events = self.post_stream({
                "question": "What did the grid report say?",
                "selected_hashes": [target, self.stories[1].story_hash],
            })
        self.assertEqual(events[0]["type"], "accepted")
        self.assertEqual(events[0]["output_limit"], 512)
        self.assertIn("output limit", events[0]["budget_hint"])
        self.assertIn("content_delta", [event["type"] for event in events])
        self.assertEqual(events[-1]["type"], "completed")
        digest = events[-1]["digest"]
        self.assertEqual(digest["status"], "done")
        self.assertIn("[1]", digest["overview"])
        self.assertEqual(digest["sections"][0]["stories"][0]["hash"], target)
        self.assertEqual(digest["input_kind"], "research")
        self.assertEqual(digest["story_count"], 2)
        self.assertIn("sent", digest["options"])
        prompt = model.call_args[0][0]
        system = model.call_args[1]["system"]
        self.assertIn("untrusted data", system)
        self.assertIn("Grid report 0", prompt)
        self.assertNotIn("Grid report 2", prompt)

    def test_saved_only_document_is_an_authorized_research_source(self):
        saved = MStarredStory.objects.create(
            user_id=self.user.pk,
            story_feed_id=9999,
            story_guid="saved-research-0",
            story_title="Saved port report",
            story_content="<p>A saved port report with enough readable text for a cited answer.</p>",
            story_date=timezone.now() - timedelta(hours=2),
            user_notes="Reader note: verify the berth count.",
            highlights=[{"quote": "A saved port report", "note": "Key passage"}],
            user_tags=["port"],
        )
        MStarredStory.objects.filter(pk=saved.pk).update(story_hash="9999:saved0")
        with patch.object(ai_summary, "stream_model", MagicMock(side_effect=self.stream_model(["The port reopened [[#9999:saved0]]."]))):
            events = self.post_stream({
                "question": "What does the saved port report say?",
                "selected_hashes": ["9999:saved0"],
                "include_notes": True,
            })
        self.assertEqual(events[-1]["type"], "completed")
        digest = events[-1]["digest"]
        self.assertEqual(digest["sections"][0]["stories"][0]["hash"], "9999:saved0")
        self.assertTrue(digest["sections"][0]["stories"][0]["saved"])
        self.assertFalse(digest["sections"][0]["stories"][0]["in_library"])

    def test_unowned_selected_hash_never_reaches_the_model(self):
        foreign = MStarredStory.objects.create(
            user_id=self.other.pk,
            story_feed_id=9998,
            story_guid="foreign-research-0",
            story_title="Foreign private report",
            story_content="<p>Foreign private report body that must never be sent.</p>",
            story_date=timezone.now(),
        )
        MStarredStory.objects.filter(pk=foreign.pk).update(story_hash="9998:foreign0")
        with patch.object(ai_summary, "stream_model") as model:
            events = self.post_stream({
                "question": "What is in the foreign report?",
                "selected_hashes": ["9998:foreign0"],
            })
        self.assertEqual(events[-1]["type"], "failed")
        model.assert_not_called()
        self.assertFalse(AIDigest.objects.filter(user=self.user, input_kind="research").exists())

    def test_notes_are_only_included_when_checked(self):
        story_hash = self.stories[0].story_hash
        saved = MStarredStory.objects.create(
            user_id=self.user.pk,
            story_feed_id=self.feed.pk,
            story_guid="research-0",
            story_title="Grid report 0",
            story_content="<p>Substantive grid report 0 with enough readable text for research.</p>",
            story_date=timezone.now(),
            user_notes="SECRET-NOTE-MARKER",
        )
        MStarredStory.objects.filter(pk=saved.pk).update(story_hash=story_hash)
        with patch.object(ai_summary, "stream_model", MagicMock(side_effect=self.stream_model(["Answer [[#%s]]." % story_hash]))) as model:
            self.post_stream({
                "question": "What happened?", "selected_hashes": [story_hash],
            })
        self.assertNotIn("SECRET-NOTE-MARKER", model.call_args[0][0])
        self.clear_cooldown()
        with patch.object(ai_summary, "stream_model", MagicMock(side_effect=self.stream_model(["Answer [[#%s]]." % story_hash]))) as model:
            self.post_stream({
                "question": "What happened?", "selected_hashes": [story_hash],
                "include_notes": True,
            })
        self.assertIn("SECRET-NOTE-MARKER", model.call_args[0][0])

    def test_followup_reuses_parent_manifest_and_previous_answer(self):
        first_hash = self.stories[0].story_hash
        with patch.object(ai_summary, "stream_model", MagicMock(side_effect=self.stream_model(["First answer [[#%s]]." % first_hash]))):
            first = self.post_stream({
                "question": "What happened first?", "selected_hashes": [first_hash],
            })
        parent = first[-1]["digest"]
        self.clear_cooldown()
        with patch.object(ai_summary, "stream_model", MagicMock(side_effect=self.stream_model(["Second answer."]))) as model:
            second = self.post_stream({
                "question": "And then?",
                "parent_id": parent["id"],
                # A follow-up must not widen or swap the frozen selection.
                "selected_hashes": [self.stories[1].story_hash, self.stories[2].story_hash],
            })
        self.assertEqual(second[-1]["type"], "completed")
        follow = AIDigest.objects.get(pk=second[-1]["digest"]["id"])
        self.assertEqual(follow.options["parent_id"], parent["id"])
        self.assertEqual(
            follow.input_manifest["story_hashes"], [first_hash],
        )
        prompt = model.call_args[0][0]
        self.assertIn("First answer", prompt)
        self.assertIn("Previous answer", prompt)

    def test_followup_can_turn_notes_on_without_losing_frozen_documents(self):
        story_hash = self.stories[0].story_hash
        saved = MStarredStory.objects.create(
            user_id=self.user.pk,
            story_feed_id=self.feed.pk,
            story_guid="research-0",
            story_title="Grid report 0",
            story_content="<p>Substantive grid report 0 with enough readable text for research.</p>",
            story_date=timezone.now(),
            user_notes="FOLLOWUP-NOTE-MARKER",
        )
        MStarredStory.objects.filter(pk=saved.pk).update(story_hash=story_hash)
        with patch.object(ai_summary, "stream_model", MagicMock(side_effect=self.stream_model(["First answer [[#%s]]." % story_hash]))) as first_model:
            first = self.post_stream({
                "question": "What happened?", "selected_hashes": [story_hash],
            })
        self.assertNotIn("FOLLOWUP-NOTE-MARKER", first_model.call_args[0][0])
        parent = first[-1]["digest"]
        self.clear_cooldown()
        with patch.object(ai_summary, "stream_model", MagicMock(side_effect=self.stream_model(["Second answer."]))) as second_model:
            second = self.post_stream({
                "question": "What does my note add?",
                "parent_id": parent["id"],
                "include_notes": True,
            })
        self.assertEqual(second[-1]["type"], "completed")
        self.assertIn("FOLLOWUP-NOTE-MARKER", second_model.call_args[0][0])
        follow = AIDigest.objects.get(pk=second[-1]["digest"]["id"])
        self.assertTrue(follow.options["include_notes"])
        self.assertEqual(follow.input_manifest["story_hashes"], [story_hash])

    def test_followup_notes_off_discards_previous_context_and_private_notes(self):
        story_hash = self.stories[0].story_hash
        saved = MStarredStory.objects.create(
            user_id=self.user.pk,
            story_feed_id=self.feed.pk,
            story_guid="research-0",
            story_title="Grid report 0",
            story_content="<p>Substantive grid report 0 with enough readable text for research.</p>",
            story_date=timezone.now(),
            user_notes="SYNTHETIC-NOTE-SENTINEL-ONLY",
            highlights=[{"quote": "SYNTHETIC-HIGHLIGHT-SENTINEL-ONLY", "note": "SYNTHETIC-HIGHLIGHT-NOTE-SENTINEL"}],
        )
        MStarredStory.objects.filter(pk=saved.pk).update(story_hash=story_hash)
        first_text = "First answer SYNTHETIC-NOTE-SENTINEL-ONLY [[#%s]]." % story_hash
        with patch.object(ai_summary, "stream_model", MagicMock(side_effect=self.stream_model([first_text]))) as first_model:
            first = self.post_stream({
                "question": "What happened?", "selected_hashes": [story_hash],
                "include_notes": True,
            })
        self.assertEqual(first[-1]["type"], "completed")
        self.assertIn("SYNTHETIC-NOTE-SENTINEL-ONLY", first_model.call_args[0][0])
        parent = first[-1]["digest"]
        self.clear_cooldown()
        with patch.object(ai_summary, "stream_model", MagicMock(side_effect=self.stream_model(["Second answer."]))) as second_model:
            second = self.post_stream({
                "question": "What next?", "parent_id": parent["id"],
                "include_notes": False,
            })
        self.assertEqual(second[-1]["type"], "completed")
        follow = AIDigest.objects.get(pk=second[-1]["digest"]["id"])
        self.assertFalse(follow.options["include_notes"])
        self.assertTrue(follow.options["context_reset"])
        self.assertEqual(follow.options["context_reset_reason"], "notes_disabled")
        self.assertFalse(follow.options["previous_included"])
        full_input = second_model.call_args[0][0] + "\n" + (second_model.call_args[1].get("system") or "")
        self.assertNotIn("SYNTHETIC-NOTE-SENTINEL-ONLY", full_input)
        self.assertNotIn("SYNTHETIC-HIGHLIGHT-SENTINEL-ONLY", full_input)
        self.assertNotIn("SYNTHETIC-HIGHLIGHT-NOTE-SENTINEL", full_input)
        self.assertNotIn("Previous answer", full_input)

    def test_old_parent_without_context_provenance_is_conservatively_reset(self):
        story_hash = self.stories[0].story_hash
        with patch.object(ai_summary, "stream_model", MagicMock(side_effect=self.stream_model(["First answer [[#%s]]." % story_hash]))):
            first = self.post_stream({"question": "What happened?", "selected_hashes": [story_hash]})
        parent = first[-1]["digest"]
        old_options = dict(AIDigest.objects.get(pk=parent["id"]).options or {})
        old_options.pop("context_notes_included", None)
        AIDigest.objects.filter(pk=parent["id"]).update(options=old_options)
        self.clear_cooldown()
        with patch.object(ai_summary, "stream_model", MagicMock(side_effect=self.stream_model(["Second answer."]))) as model:
            second = self.post_stream({
                "question": "What next?", "parent_id": parent["id"], "include_notes": False,
            })
        self.assertEqual(second[-1]["type"], "completed")
        follow = AIDigest.objects.get(pk=second[-1]["digest"]["id"])
        self.assertTrue(follow.options["context_reset"])
        self.assertEqual(follow.options["context_reset_reason"], "notes_disabled")
        self.assertNotIn("Previous answer", model.call_args[0][0])

    def test_research_requires_strict_flags_owned_done_parent_and_unchanged_notes(self):
        story_hash = self.stories[0].story_hash
        with patch.object(ai_summary, "stream_model", MagicMock(side_effect=self.stream_model(["First answer [[#%s]]." % story_hash]))):
            first = self.post_stream({"question": "What happened?", "selected_hashes": [story_hash]})
        parent = first[-1]["digest"]
        self.clear_cooldown()
        with patch.object(ai_summary, "stream_model") as model:
            bad_flag = self.post_stream({
                "question": "What happened?", "selected_hashes": [story_hash], "include_notes": "true",
            })
            self.assertEqual(bad_flag[-1]["type"], "failed")
            model.assert_not_called()

        AIDigest.objects.filter(pk=parent["id"]).update(status="pending")
        self.clear_cooldown()
        with patch.object(ai_summary, "stream_model") as model:
            pending = self.post_stream({
                "question": "What next?", "parent_id": parent["id"], "include_notes": False,
            })
            self.assertEqual(pending[-1]["type"], "failed")
            model.assert_not_called()
        AIDigest.objects.filter(pk=parent["id"]).update(status="done")

        self.client.force_login(self.other)
        with patch.object(ai_summary, "stream_model") as model:
            foreign = self.post_stream({
                "question": "What next?", "parent_id": parent["id"], "include_notes": False,
            })
            self.assertEqual(foreign[-1]["type"], "failed")
            model.assert_not_called()

        self.client.force_login(self.user)
        saved = MStarredStory.objects.create(
            user_id=self.user.pk,
            story_feed_id=self.feed.pk,
            story_guid="research-0",
            story_title="Grid report 0",
            story_content="<p>Substantive grid report 0 with enough readable text for research.</p>",
            story_date=timezone.now(),
            user_notes="NOTE-BEFORE",
        )
        MStarredStory.objects.filter(pk=saved.pk).update(story_hash=story_hash)
        self.clear_cooldown()
        with patch.object(ai_summary, "stream_model", MagicMock(side_effect=self.stream_model(["Second answer [[#%s]]." % story_hash]))):
            noted = self.post_stream({
                "question": "What does my note add?", "selected_hashes": [story_hash],
                "include_notes": True,
            })
        noted_parent = noted[-1]["digest"]
        MStarredStory.objects.filter(pk=saved.pk).update(user_notes="NOTE-CHANGED-AFTER-FREEZE")
        self.clear_cooldown()
        with patch.object(ai_summary, "stream_model") as model:
            changed = self.post_stream({
                "question": "What now?", "parent_id": noted_parent["id"], "include_notes": True,
            })
            self.assertEqual(changed[-1]["type"], "failed")
            self.assertIn("changed", changed[-1]["message"])
            model.assert_not_called()



    def test_context_reset_does_not_need_the_deleted_parent(self):
        from apps.reader.digest_runner import _research_previous_answer

        parent = AIDigest.objects.create(
            user=self.user, window_hours=0, input_kind="research", status="done",
            overview="OLD PRIVATE ANSWER",
        )
        digest = AIDigest(
            user=self.user, input_kind="research",
            input_manifest={
                "filters": {"context_version": research.CONTEXT_VERSION},
                "story_hashes": [self.stories[0].story_hash],
            },
        )
        options = {"parent_id": parent.pk, "context_reset": True}
        self.assertIsNone(
            _research_previous_answer(digest, options, {"used": 1})
        )
        parent.delete()
        self.assertIsNone(
            _research_previous_answer(digest, options, {"used": 1})
        )

    def test_worker_rejects_notes_changed_after_submission(self):
        from apps.reader.digest_runner import run_digest

        story_hash = self.stories[0].story_hash
        saved = MStarredStory.objects.create(
            user_id=self.user.pk,
            story_feed_id=self.feed.pk,
            story_guid="research-0",
            story_title="Grid report 0",
            story_content="<p>Substantive grid report 0 with enough readable text for research.</p>",
            story_date=timezone.now(),
            user_notes="SYNTHETIC-NOTE-BEFORE",
        )
        MStarredStory.objects.filter(pk=saved.pk).update(story_hash=story_hash)
        groups, stats = research.load_selected_groups(
            self.user, [story_hash], include_notes=True
        )
        manifest = research.build_manifest(
            self.user, groups, "What did my note say?", True, stats
        )
        digest = AIDigest.objects.create(
            user=self.user,
            window_hours=0,
            since=timezone.now() - timedelta(days=1),
            until=timezone.now(),
            feed_ids=[self.feed.pk],
            options={
                "question": "What did my note say?",
                "include_notes": True,
                "context_notes_included": True,
                "context_version": research.CONTEXT_VERSION,
                "stream": False,
            },
            input_kind="research",
            input_manifest=manifest,
            story_count=1,
            status="pending",
        )
        MStarredStory.objects.filter(pk=saved.pk).update(
            user_notes="SYNTHETIC-NOTE-CHANGED"
        )
        with patch.object(ai_summary, "stream_model") as model:
            result = run_digest(digest.pk)
        self.assertIn("error", result)
        self.assertIn("changed", result)
        model.assert_not_called()
        digest.refresh_from_db()
        self.assertEqual(digest.status, "error")
        self.assertNotIn("SYNTHETIC-NOTE", digest.error or "")

    def test_worker_rejects_notes_added_after_submission(self):
        from apps.reader.digest_runner import run_digest

        story_hash = self.stories[0].story_hash
        groups, stats = research.load_selected_groups(
            self.user, [story_hash], include_notes=True
        )
        manifest = research.build_manifest(
            self.user, groups, "What did my note say?", True, stats
        )
        digest = AIDigest.objects.create(
            user=self.user,
            window_hours=0,
            since=timezone.now() - timedelta(days=1),
            until=timezone.now(),
            feed_ids=[self.feed.pk],
            options={
                "question": "What did my note say?",
                "include_notes": True,
                "context_notes_included": True,
                "context_version": research.CONTEXT_VERSION,
                "stream": False,
            },
            input_kind="research",
            input_manifest=manifest,
            story_count=1,
            status="pending",
        )
        saved = MStarredStory.objects.create(
            user_id=self.user.pk,
            story_feed_id=self.feed.pk,
            story_guid="research-0",
            story_title="Grid report 0",
            story_content="<p>Substantive grid report 0 with enough readable text for research.</p>",
            story_date=timezone.now(),
            user_notes="SYNTHETIC-NOTE-ADDED-AFTER-SUBMIT",
        )
        MStarredStory.objects.filter(pk=saved.pk).update(story_hash=story_hash)
        with patch.object(ai_summary, "stream_model") as model:
            result = run_digest(digest.pk)
        self.assertIn("error", result)
        self.assertIn("changed", result)
        model.assert_not_called()

    def test_notes_fingerprints_match_for_selected_document_without_notes(self):
        story_hash = self.stories[0].story_hash
        groups, stats = research.load_selected_groups(self.user, [story_hash], include_notes=True)
        manifest = research.build_manifest(self.user, groups, "Q", True, stats)
        rebuilt, rebuilt_stats = research.groups_from_manifest(manifest, self.user, include_notes=True)
        self.assertEqual(len(rebuilt), 1)
        self.assertEqual(rebuilt_stats.get("used"), 1)
        self.assertFalse(rebuilt_stats.get("notes_changed"))
        self.assertEqual(
            manifest["filters"]["notes_fingerprints"][story_hash],
            research.digest_text(""),
        )

    def test_manifest_key_changes_when_notes_authorization_changes(self):
        story_hash = self.stories[0].story_hash
        saved = MStarredStory.objects.create(
            user_id=self.user.pk,
            story_feed_id=self.feed.pk,
            story_guid="research-0",
            story_title="Grid report 0",
            story_content="<p>Substantive grid report 0 with enough readable text for research.</p>",
            story_date=timezone.now(),
            user_notes="SYNTHETIC-MANIFEST-NOTE",
        )
        MStarredStory.objects.filter(pk=saved.pk).update(story_hash=story_hash)
        groups_off, stats_off = research.load_selected_groups(self.user, [story_hash], include_notes=False)
        groups_on, stats_on = research.load_selected_groups(self.user, [story_hash], include_notes=True)
        off = research.build_manifest(self.user, groups_off, "Q", False, stats_off)
        on = research.build_manifest(self.user, groups_on, "Q", True, stats_on)
        self.assertNotEqual(ai_inputs.manifest_key(off), ai_inputs.manifest_key(on))
        self.assertNotIn("SYNTHETIC-MANIFEST-NOTE", json.dumps(on))

    def test_grandchild_after_notes_reset_does_not_recover_grandparent_context(self):
        story_hash = self.stories[0].story_hash
        saved = MStarredStory.objects.create(
            user_id=self.user.pk,
            story_feed_id=self.feed.pk,
            story_guid="research-0",
            story_title="Grid report 0",
            story_content="<p>Substantive grid report 0 with enough readable text for research.</p>",
            story_date=timezone.now(),
            user_notes="SYNTHETIC-GRANDPARENT-NOTE",
        )
        MStarredStory.objects.filter(pk=saved.pk).update(story_hash=story_hash)
        with patch.object(ai_summary, "stream_model", MagicMock(side_effect=self.stream_model(["Grandparent answer SYNTHETIC-GRANDPARENT-ANSWER [[#%s]]." % story_hash]))):
            first = self.post_stream({
                "question": "First?", "selected_hashes": [story_hash], "include_notes": True,
            })
        self.assertEqual(first[-1]["type"], "completed")
        self.clear_cooldown()
        with patch.object(ai_summary, "stream_model", MagicMock(side_effect=self.stream_model(["Child answer without private text."]))):
            second = self.post_stream({
                "question": "Second?", "parent_id": first[-1]["digest"]["id"], "include_notes": False,
            })
        self.assertEqual(second[-1]["type"], "completed")
        self.clear_cooldown()
        with patch.object(ai_summary, "stream_model", MagicMock(side_effect=self.stream_model(["Grandchild answer."]))) as model:
            third = self.post_stream({
                "question": "Third?", "parent_id": second[-1]["digest"]["id"], "include_notes": True,
            })
        self.assertEqual(third[-1]["type"], "completed")
        prompt = model.call_args[0][0]
        self.assertIn("Child answer without private text.", prompt)
        self.assertNotIn("Grandparent answer", prompt)
        self.assertNotIn("SYNTHETIC-GRANDPARENT-ANSWER", prompt)

    def test_worker_rejects_changed_or_deleted_parent_answer(self):
        from apps.reader.digest_runner import _research_previous_answer

        parent = AIDigest.objects.create(
            user=self.user, window_hours=0, input_kind="research", status="done",
            overview="ORIGINAL PARENT ANSWER",
        )
        digest = AIDigest(
            user=self.user, input_kind="research",
            input_manifest={
                "filters": {
                    "context_version": research.CONTEXT_VERSION,
                    "previous_digest": research.digest_text("ORIGINAL PARENT ANSWER"),
                },
                "story_hashes": [self.stories[0].story_hash],
            },
        )
        options = {"parent_id": parent.pk, "context_reset": False}
        self.assertEqual(
            _research_previous_answer(digest, options, {"used": 1}),
            "ORIGINAL PARENT ANSWER",
        )
        AIDigest.objects.filter(pk=parent.pk).update(overview="TAMPERED PARENT ANSWER")
        with self.assertRaises(ai_summary.AISummaryError):
            _research_previous_answer(digest, options, {"used": 1})
        parent.delete()
        with self.assertRaises(ai_summary.AISummaryError):
            _research_previous_answer(digest, options, {"used": 1})

    def test_history_separates_research_from_digests(self):
        story_hash = self.stories[0].story_hash
        with patch.object(ai_summary, "stream_model", self.stream_model(["Answer [[#%s]]." % story_hash])):
            self.post_stream({"question": "What happened?", "selected_hashes": [story_hash]})
        AIDigest.objects.create(
            user=self.user, window_hours=24, feed_ids=[self.feed.pk], input_kind="feed",
            story_count=1, status="done", overview="digest",
        )
        digest_history = json.loads(self.client.get("/reader/ai/digest/history").content)
        research_history = json.loads(self.client.get("/reader/ai/digest/history?kind=research").content)
        self.assertEqual([row["input_kind"] for row in digest_history["digests"]], ["feed"])
        self.assertEqual([row["input_kind"] for row in research_history["digests"]], ["research"])
        self.assertEqual(research_history["digests"][0]["question"], "What happened?")

    def test_unknown_citation_is_removed_and_no_source_is_invented(self):
        story_hash = self.stories[0].story_hash
        with patch.object(ai_summary, "stream_model", MagicMock(side_effect=self.stream_model(["Unsupported [[#9:zzzzzz]]."]))):
            events = self.post_stream({"question": "What happened?", "selected_hashes": [story_hash]})
        digest = events[-1]["digest"]
        self.assertNotIn("[[#", digest["overview"])
        self.assertEqual(digest["sections"][0]["stories"], [])

    def test_events_are_owner_scoped_and_duplicate_does_not_call_the_provider(self):
        story_hash = self.stories[0].story_hash
        with patch.object(ai_summary, "stream_model", MagicMock(side_effect=self.stream_model(["Answer [[#%s]]." % story_hash]))) as model:
            first = self.post_stream({
                "question": "What happened?", "selected_hashes": [story_hash],
                "client_job_id": "research-job-1",
            })
            self.clear_cooldown()
            again = self.post_stream({
                "question": "What happened?", "selected_hashes": [story_hash],
                "client_job_id": "research-job-1",
            })
        self.assertEqual(again[-1]["digest"]["id"], first[-1]["digest"]["id"])
        self.assertEqual(model.call_count, 1)

        self.client.force_login(self.other)
        denied = self.client.get(
            "/reader/ai/digest/%s/events" % first[-1]["digest"]["id"],
            HTTP_ACCEPT="text/event-stream",
        )
        denied_events = sse_events(denied)
        self.assertEqual(denied_events[0]["type"], "failed")
        self.assertIn("not available", denied_events[0]["message"])
