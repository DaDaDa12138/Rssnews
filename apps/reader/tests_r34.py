"""R34: bounded full-text jobs and explicit digest scope."""

import json
import time
from datetime import timedelta
from unittest.mock import patch

import redis
from django.conf import settings
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.reader import ai_summary
from apps.reader.digest_runner import run_digest
from apps.reader.models import AIDigest, AIProviderAttempt, UserSubscription
from apps.rss_feeds.models import Feed, MStory

LOCO = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"


@override_settings(CACHES=LOCO)
class FulltextPrepareR34Tests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user("r34-fulltext", "r34f@example.com", "x")
        self.other = User.objects.create_user("r34-other", "r34o@example.com", "x")
        self.feed = Feed.objects.create(feed_title="R34", feed_address="http://r34.example.invalid/feed")
        UserSubscription.objects.create(user=self.user, feed=self.feed, active=True)
        self.hashes = []
        for index in range(12):
            story_hash = "%s:%06d" % (self.feed.pk, index)
            story = MStory.objects.create(
                story_hash=story_hash, story_guid="r34-%s" % index,
                story_feed_id=self.feed.pk, story_title="R34 story %s" % index,
                story_content="<p>Substantive body for a full-text job test.</p>",
                story_date=timezone.now(),
            )
            self.hashes.append(story.story_hash)
        self.client.defaults["HTTP_USER_AGENT"] = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        self.client.force_login(self.user)

    def post_form(self, data):
        return json.loads(self.client.post(
            reverse("fulltext-prepare"), data=data,
        ).content)

    def test_json_and_repeated_form_are_equivalent(self):
        with patch("apps.reader.views.fulltext_prepare.PrepareFulltextBatch.apply_async") as queue:
            response = json.loads(self.client.post(
                reverse("fulltext-prepare"),
                data=json.dumps({"story_hashes": self.hashes[:2]}),
                content_type="application/json", HTTP_USER_AGENT=UA,
            ).content)
        self.assertEqual(response["code"], 1)
        self.assertEqual(response["job"]["total"], 2)
        self.assertEqual(queue.call_args.kwargs["queue"], "update_feeds")
        cache.clear()
        with patch("apps.reader.views.fulltext_prepare.PrepareFulltextBatch.apply_async"):
            form = self.post_form({"story_hashes": self.hashes[:2]})
        self.assertEqual(form["code"], 1)
        self.assertEqual(form["job"]["total"], 2)

    def test_bracket_form_and_conflict_are_handled(self):
        with patch("apps.reader.views.fulltext_prepare.PrepareFulltextBatch.apply_async"):
            ok = self.post_form({"story_hashes[]": self.hashes[:2]})
        self.assertEqual(ok["code"], 1)
        cache.clear()
        conflict = self.post_form({
            "story_hashes": [self.hashes[0]],
            "story_hashes[]": [self.hashes[1]],
        })
        self.assertEqual(conflict["code"], -1)
        self.assertEqual(conflict["error_code"], "conflicting_story_hashes")

    def test_same_set_dedupes_and_different_set_is_busy(self):
        with patch("apps.reader.views.fulltext_prepare.PrepareFulltextBatch.apply_async") as queue:
            first = self.post_form({"story_hashes": self.hashes[:2]})
            same = self.post_form({"story_hashes": list(reversed(self.hashes[:2]))})
            other = self.post_form({"story_hashes": self.hashes[2:4]})
        self.assertEqual(first["code"], 1)
        self.assertEqual(same["code"], 1)
        self.assertTrue(same.get("deduplicated"))
        self.assertEqual(same["job_id"], first["job_id"])
        self.assertEqual(other["code"], -1)
        self.assertEqual(other["error_code"], "batch_busy")
        self.assertEqual(queue.call_count, 1)

    def test_recent_job_is_owner_only(self):
        with patch("apps.reader.views.fulltext_prepare.PrepareFulltextBatch.apply_async"):
            created = self.post_form({"story_hashes": self.hashes[:2]})
        recent = json.loads(self.client.post(
            reverse("fulltext-prepare"), data=json.dumps({"recent": True}),
            content_type="application/json", HTTP_USER_AGENT=UA,
        ).content)
        self.assertEqual(recent["job_id"], created["job_id"])
        self.client.force_login(self.other)
        foreign = json.loads(self.client.post(
            reverse("fulltext-prepare"), data=json.dumps({"recent": True}),
            content_type="application/json", HTTP_USER_AGENT=UA,
        ).content)
        self.assertIsNone(foreign.get("job"))

    def test_queue_failure_is_terminal_and_clears_lease(self):
        with patch("apps.reader.views.fulltext_prepare.PrepareFulltextBatch.apply_async",
                   side_effect=RuntimeError("queue down")):
            failed = self.post_form({"story_hashes": self.hashes[:2]})
        self.assertEqual(failed["code"], -1)
        self.assertEqual(failed["error_code"], "queue_unavailable")
        self.assertEqual(failed["state"], "failed")
        self.assertIsNone(cache.get("fulltext_prepare_running:%s" % self.user.pk))


    def test_more_than_ten_stories_is_rejected(self):
        response = self.post_form({"story_hashes": self.hashes[:11]})
        self.assertEqual(response["code"], -1)
        self.assertEqual(response["error_code"], "too_many")

    def test_stale_worker_cannot_overwrite_another_job(self):
        from apps.rss_feeds.tasks import PrepareFulltextBatch
        with patch("apps.reader.views.fulltext_prepare.PrepareFulltextBatch.apply_async"):
            created = self.post_form({"story_hashes": self.hashes[:2]})
        job_id = created["job_id"]
        lease_key = "fulltext_prepare_running:%s" % self.user.pk
        lease = cache.get(lease_key)
        self.assertTrue(lease)
        cache.set(lease_key, {"job_id": job_id, "lease_token": "replacement"})
        before = cache.get("fulltext_prepare_job:%s:%s" % (self.user.pk, job_id))
        PrepareFulltextBatch.apply(args=(self.user.pk, job_id, self.hashes[:2], lease["lease_token"]))
        after = cache.get("fulltext_prepare_job:%s:%s" % (self.user.pk, job_id))
        self.assertEqual(before.get("state"), after.get("state"))
        self.assertEqual(before.get("updated_at"), after.get("updated_at"))

    def test_worker_marks_unauthorized_items_not_attempted(self):
        from apps.rss_feeds.tasks import PrepareFulltextBatch
        with patch("apps.reader.views.fulltext_prepare.PrepareFulltextBatch.apply_async"):
            created = self.post_form({"story_hashes": self.hashes[:2]})
        job_id = created["job_id"]
        lease = cache.get("fulltext_prepare_running:%s" % self.user.pk)
        UserSubscription.objects.filter(user=self.user, feed=self.feed).delete()
        PrepareFulltextBatch.apply(args=(self.user.pk, job_id, self.hashes[:2], lease["lease_token"]))
        job = cache.get("fulltext_prepare_job:%s:%s" % (self.user.pk, job_id))
        self.assertEqual(job["state"], "done")
        self.assertEqual(job["completed"], 2)
        self.assertEqual([item["status"] for item in job["items"]], ["not_attempted", "not_attempted"])
        self.assertEqual({item["reason"] for item in job["items"]}, {"not_authorized"})
        self.assertIsNone(cache.get("fulltext_prepare_running:%s" % self.user.pk))

    def test_worker_timeout_marks_tail_not_attempted(self):
        from apps.rss_feeds.tasks import PrepareFulltextBatch
        with patch("apps.reader.views.fulltext_prepare.PrepareFulltextBatch.apply_async"):
            created = self.post_form({"story_hashes": self.hashes[:2]})
        job_id = created["job_id"]
        lease = cache.get("fulltext_prepare_running:%s" % self.user.pk)
        with patch("apps.rss_feeds.tasks.FULLTEXT_PREPARE_SECONDS", -1):
            PrepareFulltextBatch.apply(args=(self.user.pk, job_id, self.hashes[:2], lease["lease_token"]))
        job = cache.get("fulltext_prepare_job:%s:%s" % (self.user.pk, job_id))
        self.assertEqual(job["state"], "done")
        self.assertEqual(job["error_code"], "batch_time_limit")
        self.assertEqual(job["completed"], 2)
        self.assertEqual([item["status"] for item in job["items"]], ["not_attempted", "not_attempted"])
        self.assertEqual({item["reason"] for item in job["items"]}, {"batch_time_limit"})

@override_settings(
    AI_ENABLED=True,
    AI_SCOPE_BACKGROUND=False,
    AI_ALLOW_UNBOUNDED_BUDGET=True,
    AI_BASE_URL="http://ai.invalid/v1",
    AI_API_KEY="k",
    AI_MODEL="test-model",
    CACHES=LOCO,
)
class DigestScopeR34Tests(TestCase):
    def setUp(self):
        cache.clear()
        self.redis = redis.Redis(connection_pool=settings.REDIS_POOL)
        self.redis.set(settings.AI_WORKER_HEARTBEAT_KEY, "idle:%s" % time.time(), ex=180)
        self.user = User.objects.create_user("r34-digest", "r34d@example.com", "x")
        self.feed = Feed.objects.create(feed_title="R34 News", feed_address="http://r34news.example.invalid/feed")
        UserSubscription.objects.create(user=self.user, feed=self.feed, active=True)
        self.stories = []
        for index in range(130):
            story = MStory.objects.create(
                story_hash="%s:%06d" % (self.feed.pk, index),
                story_guid="r34-digest-%s" % index,
                story_feed_id=self.feed.pk,
                story_title="Story %03d" % index,
                story_content="<p>This is a substantive article body for story %03d with enough context for a useful summary and more words.</p>" % index,
                story_date=timezone.now(),
            )
            self.stories.append(story)
        self.client.defaults["HTTP_USER_AGENT"] = UA
        self.client.force_login(self.user)

    def tearDown(self):
        self.redis.delete(settings.AI_WORKER_HEARTBEAT_KEY)

    def post(self, path, payload):
        return json.loads(self.client.post(
            path, data=json.dumps(payload), content_type="application/json",
        ).content)

    def preview(self, scope="all", selected=None):
        options = {"language": "en", "depth": "standard", "scope": scope}
        if selected is not None:
            options["selected_story_hashes"] = selected
        return self.post(reverse("ai-digest-preview"), {
            "feed_ids": [self.feed.pk], "window_hours": 24, "options": options,
        })

    def test_selected_preview_is_a_different_manifest_and_smaller_list(self):
        selected = [story.story_hash for story in self.stories[:7]]
        all_preview = self.preview("all")
        selected_preview = self.preview("selected", selected)
        self.assertEqual(all_preview["code"], 1, all_preview)
        self.assertEqual(selected_preview["code"], 1, selected_preview)
        self.assertEqual(all_preview["content"]["picked"], 130)
        self.assertEqual(selected_preview["content"]["picked"], 7)
        self.assertEqual(selected_preview["content"]["window_matched"], 130)
        self.assertNotEqual(all_preview["preview_manifest_key"], selected_preview["preview_manifest_key"])
        items = self.post(reverse("ai-digest-preview-items"), {
            "preview_token": selected_preview["preview_token"],
            "manifest_key": selected_preview["preview_manifest_key"],
            "page": 1, "per_page": 25,
        })
        self.assertEqual(items["code"], 1)
        self.assertEqual(items["total"], 7)
        self.assertEqual(AIProviderAttempt.objects.count(), 0)

    def _generate(self, preview, selected_scope):
        cache.delete("ai-digest-cooldown:%s" % self.user.pk)
        options = {"language": "en", "depth": "standard", "scope": "selected" if selected_scope else "all"}
        if selected_scope:
            options["selected_story_hashes"] = [story.story_hash for story in self.stories[:7]]
        with patch("apps.reader.views.ai_digest.SYNC_STORY_LIMIT", 1):
            with patch("apps.reader.tasks.TaskAIDigest.delay"):
                created = self.post("/reader/ai/digest", {
                    "feed_ids": [self.feed.pk], "window_hours": 24,
                    "options": options, "preview_token": preview["preview_token"],
                })
        self.assertEqual(created["code"], 1, created)
        self.assertEqual(created["status"], "pending")
        with patch.object(ai_summary, "call_model", return_value="• One\nStory: line") as call:
            self.assertEqual(run_digest(created["digest_id"]), "done")
        prompts = "\n".join(str(call_args.args[0]) for call_args in call.call_args_list)
        return AIDigest.objects.get(pk=created["digest_id"]), prompts

    def test_selected_worker_reads_only_seven_and_all_worker_reads_130(self):
        selected = [story.story_hash for story in self.stories[:7]]
        all_preview = self.preview("all")
        selected_preview = self.preview("selected", selected)
        all_row, all_prompts = self._generate(all_preview, False)
        selected_row, selected_prompts = self._generate(selected_preview, True)
        self.assertEqual(all_row.input_manifest["count"], 130)
        self.assertEqual(selected_row.input_manifest["count"], 7)
        self.assertIn("Story 129", all_prompts)
        self.assertIn("Story 006", selected_prompts)
        self.assertNotIn("Story 007", selected_prompts)
        self.assertEqual(selected_row.options.get("scope"), "selected")
        self.assertEqual(selected_row.options.get("selected_requested"), 7)

    def test_estimate_is_consistent_across_modes_and_scope(self):
        selected = [story.story_hash for story in self.stories[:7]]
        for depth in ("fast", "standard", "detailed"):
            options = {"language": "en", "depth": depth, "scope": "all"}
            all_preview = self.post(reverse("ai-digest-preview"), {
                "feed_ids": [self.feed.pk], "window_hours": 24, "options": options,
            })
            self.assertEqual(all_preview["code"], 1, all_preview)
            estimate = all_preview["estimate"]
            self.assertEqual(estimate["depth"], depth)
            if depth == "fast":
                self.assertEqual(estimate["selected_stories"], all_preview["content"]["fast_limit"]["selected_stories"])
            else:
                self.assertEqual(estimate["selected_stories"], 130)
            self.assertGreater(estimate["input_tokens"], 0)
            self.assertGreater(estimate["estimated_tokens"], estimate["input_tokens"])
            options = {"language": "en", "depth": depth, "scope": "selected",
                       "selected_story_hashes": selected}
            selected_preview = self.post(reverse("ai-digest-preview"), {
                "feed_ids": [self.feed.pk], "window_hours": 24, "options": options,
            })
            self.assertEqual(selected_preview["code"], 1, selected_preview)
            self.assertEqual(selected_preview["estimate"]["selected_stories"], 7)
            self.assertNotEqual(
                all_preview["preview_manifest_key"],
                selected_preview["preview_manifest_key"],
            )

    def test_estimate_prompt_tokens_handles_cjk(self):
        from apps.reader import ai_budget
        chinese = "这是一段用于估算模型输入的中文文章内容。" * 20
        english = "This is an English article used to estimate model input. " * 20
        self.assertGreaterEqual(ai_budget.estimate_prompt_tokens(chinese), int(len(chinese) * 0.9))
        self.assertLess(ai_budget.estimate_prompt_tokens(english), len(english) // 2)

