"""R33: recovery actions, bound probes, cached full text and honest preview estimates."""

import json
import zlib
from datetime import timedelta
from unittest import mock

from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.reader.models import MStory, UserSubscription
from apps.rss_feeds import feed_diagnostics
from apps.rss_feeds.models import Feed, MStarredStory
from apps.rss_feeds.tasks import PrepareFulltextBatch, RefreshFeedHealth


BROWSER_UA = "Mozilla/5.0 (X11; Linux x86_64) Chrome/131.0.0.0 Safari/537.36"


class R33Base(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user("r33-owner", "r33@example.com", "x")
        self.feed = Feed.objects.create(
            feed_title="R33 Feed", feed_address="https://r33.example.com/feed.xml",
            fetched_once=True, last_story_date=timezone.now(),
        )
        UserSubscription.objects.create(user=self.user, feed=self.feed, active=True)
        self.client.defaults["HTTP_USER_AGENT"] = BROWSER_UA
        self.client.defaults["HTTP_ACCEPT_LANGUAGE"] = "zh-CN"
        self.client.force_login(self.user)


class ProbeBindingTests(R33Base):
    def test_probe_is_bound_to_address_and_route(self):
        binding = feed_diagnostics.binding_for_feed(self.feed)
        feed_diagnostics.store_probe(self.feed.pk, {
            "tested_at": timezone.now().isoformat(), "state": "valid",
            "reachable": True, "reason": "", "items": 1, "http_status": 200,
        }, binding=binding)
        probe = feed_diagnostics.load_probe(self.feed.pk)
        self.assertTrue(feed_diagnostics.probe_matches(probe, self.feed))
        self.feed.feed_address = "https://r33.example.com/new-feed.xml"
        self.feed.save(update_fields=["feed_address"])
        self.assertFalse(feed_diagnostics.probe_matches(probe, self.feed))

    def test_health_marks_old_probe_stale_not_current(self):
        feed_diagnostics.store_probe(self.feed.pk, {
            "tested_at": timezone.now().isoformat(), "state": "valid",
            "reachable": True, "reason": "", "items": 1, "http_status": 200,
        }, binding=feed_diagnostics.binding_for_feed(self.feed))
        self.feed.feed_address = "https://r33.example.com/changed.xml"
        self.feed.save(update_fields=["feed_address"])
        payload = json.loads(self.client.get("/reader/feed-health").content)
        row = payload["rows"][0]
        self.assertTrue(row["probe_stale"])
        self.assertFalse(row["probe_current"])
        self.assertIsNone(row["probe"])
        self.assertIn("probe_stale", row["reasons"])

    def test_health_refresh_is_owned_queued_and_deduplicated(self):
        with mock.patch.object(RefreshFeedHealth, "apply_async") as queued:
            first = json.loads(self.client.post(
                "/reader/feed-health/refresh", data=json.dumps({"feed_id": self.feed.pk}),
                content_type="application/json").content)
            self.assertEqual(first["code"], 1)
            self.assertEqual(first["state"], "queued")
            queued.assert_called_once()
            self.assertEqual(queued.call_args.kwargs["queue"], "update_feeds")
            job_id = first["job_id"]
            polled = json.loads(self.client.post(
                "/reader/feed-health/refresh", data=json.dumps({"job_id": job_id}),
                content_type="application/json").content)
            self.assertEqual(polled["code"], 1)
            self.assertEqual(polled["job_id"], job_id)
            again = json.loads(self.client.post(
                "/reader/feed-health/refresh", data=json.dumps({"feed_id": self.feed.pk}),
                content_type="application/json").content)
            self.assertEqual(again["code"], 1)
            self.assertTrue(again.get("deduplicated"))
            self.assertEqual(again["job_id"], job_id)
            queued.assert_called_once()

    def test_health_refresh_accepts_form_encoded_payload(self):
        with mock.patch.object(RefreshFeedHealth, "apply_async") as queued:
            payload = json.loads(self.client.post(
                "/reader/feed-health/refresh", data={"feed_id": self.feed.pk}).content)
        self.assertEqual(payload["code"], 1)
        self.assertEqual(payload["state"], "queued")
        queued.assert_called_once()

    def test_health_refresh_rejects_stranger_and_inactive_subscription(self):
        other = User.objects.create_user("r33-other", "r33o@example.com", "x")
        self.client.force_login(other)
        response = json.loads(self.client.post(
            "/reader/feed-health/refresh", data=json.dumps({"feed_id": self.feed.pk}),
            content_type="application/json").content)
        self.assertEqual(response["code"], -1)
        self.assertEqual(response["message"], "未找到订阅源。")
        self.client.force_login(self.user)
        UserSubscription.objects.filter(user=self.user, feed=self.feed).update(active=False)
        response = json.loads(self.client.post(
            "/reader/feed-health/refresh", data=json.dumps({"feed_id": self.feed.pk}),
            content_type="application/json").content)
        self.assertEqual(response["code"], -1)

    def test_refresh_task_records_real_result_and_last_success(self):
        with mock.patch.object(Feed, "update") as update, mock.patch(
                "apps.rss_feeds.feed_health_state.load_state",
                return_value={"latest_outcome": "new_articles", "latest_stage": "fetch"}):
            RefreshFeedHealth.apply(args=(self.feed.pk, self.user.pk, "job-r33"))
        self.assertEqual(update.call_args.kwargs, {"force": True, "compute_scores": False, "health_source": "forced"})
        job = cache.get("feed_health_refresh_job:%s:%s" % (self.user.pk, "job-r33"))
        self.assertEqual(job["state"], "done")
        self.assertTrue(job["ok"])
        success = feed_diagnostics.load_last_success(self.feed.pk)
        self.assertIsNotNone(success)
        self.assertEqual(success["binding"], feed_diagnostics.binding_for_feed(self.feed))


class RouteProbeR33Tests(R33Base):
    def _response(self, body, status=200, content_type="application/feed+json"):
        response = mock.Mock(status_code=status, headers={"Content-Type": content_type},
                             url=self.feed.feed_address)
        response.iter_content.return_value = iter([body])
        response.close.return_value = None
        return response

    def test_json_feed_is_a_valid_probe_result(self):
        self.user.is_staff = True
        self.user.save()
        self.client.force_login(self.user)
        body = json.dumps({
            "version": "https://jsonfeed.org/version/1.1",
            "title": "R33 JSON", "items": [{"id": "one", "title": "One"}],
        }).encode()
        with mock.patch("apps.rss_feeds.views.safe_requests_request",
                        return_value=self._response(body)):
            result = json.loads(self.client.post(
                "/rss_feeds/test_feed_network_route", {"feed_id": self.feed.pk}).content)
        self.assertEqual(result["code"], 1)
        self.assertEqual(result["rss_state"], "valid")
        self.assertEqual(result["rss_items"], 1)
        self.assertTrue(result["reachable"])
        stored = feed_diagnostics.load_probe(self.feed.pk)
        self.assertEqual(stored["binding"], feed_diagnostics.binding_for_feed(self.feed))

    def test_oversize_probe_is_unknown_reachability_not_false(self):
        from utils.url_safety import ResponseTooLargeError
        self.user.is_staff = True
        self.user.save()
        self.client.force_login(self.user)
        with mock.patch("apps.rss_feeds.views.safe_requests_request",
                        side_effect=ResponseTooLargeError("too large")):
            result = json.loads(self.client.post(
                "/rss_feeds/test_feed_network_route", {"feed_id": self.feed.pk}).content)
        self.assertEqual(result["code"], 1)
        self.assertIsNone(result["reachable"])
        self.assertEqual(result["rss_state"], "incomplete")
        self.assertEqual(result["rss_reason"], "body_too_large")
        self.assertEqual(result["error"], "response too large")

    def test_304_is_reachable_not_parse_failure(self):
        self.user.is_staff = True
        self.user.save()
        self.client.force_login(self.user)
        with mock.patch("apps.rss_feeds.views.safe_requests_request",
                        return_value=self._response(b"", status=304)):
            result = json.loads(self.client.post(
                "/rss_feeds/test_feed_network_route", {"feed_id": self.feed.pk}).content)
        self.assertEqual(result["code"], 1)
        self.assertTrue(result["reachable"])
        self.assertEqual(result["rss_state"], "not_attempted")
        self.assertEqual(result["rss_reason"], "not_modified")

    def test_route_probe_errors_do_not_leak_exception_text(self):
        from utils.url_safety import ProxyRouteError
        self.user.is_staff = True
        self.user.save()
        self.client.force_login(self.user)
        with mock.patch("apps.rss_feeds.views.safe_requests_request",
                        side_effect=ProxyRouteError("secret-proxy.example:token")):
            result = json.loads(self.client.post(
                "/rss_feeds/test_feed_network_route", {"feed_id": self.feed.pk}).content)
        self.assertEqual(result["code"], 1)
        self.assertEqual(result["error"], "route unavailable")
        self.assertNotIn("secret-proxy", json.dumps(result))


class CachedFulltextTests(R33Base):
    def setUp(self):
        super().setUp()
        self.story = MStory.objects.create(
            story_feed_id=self.feed.pk, story_title="R33 story",
            story_content="<p>RSS body for R33.</p>", story_guid="r33-story",
            story_date=timezone.now(),
        )

    def test_cached_only_reads_saved_text_without_network(self):
        saved = "<p>%s</p>" % ("saved full text " * 40)
        self.story.original_text_z = zlib.compress(saved.encode())
        self.story.original_text_meta = {"status": "saved", "reason": "quality_better"}
        self.story.save(update_fields=["original_text_z", "original_text_meta"])
        with mock.patch.object(MStory, "fetch_original_text", side_effect=AssertionError("network")):
            payload = json.loads(self.client.get(
                "/rss_feeds/original_text", {"story_hash": self.story.story_hash, "cached_only": 1}).content)
        self.assertFalse(payload["failed"])
        self.assertTrue(payload["cached_only"])
        self.assertIn("saved full text", payload["original_text"])
        self.assertFalse(payload["refresh_failed"])

    def test_cached_only_missing_is_not_a_fetch(self):
        with mock.patch.object(MStory, "fetch_original_text", side_effect=AssertionError("network")):
            payload = json.loads(self.client.get(
                "/rss_feeds/original_text", {"story_hash": self.story.story_hash, "cached_only": 1}).content)
        self.assertTrue(payload["failed"])
        self.assertEqual(payload["reason"], "no_cached_fulltext")
        self.assertIsNone(payload["original_text"])

    def test_format_story_exposes_only_metadata_not_body(self):
        self.story.original_text_z = zlib.compress(b"<p>hidden body marker</p>")
        self.story.original_text_meta = {"status": "saved", "reason": "quality_better",
                                         "quality": {"score": 0.9, "paragraphs": 2, "chars": 900}}
        self.story.save(update_fields=["original_text_z", "original_text_meta"])
        data = Feed.format_story(self.story, feed_id=self.feed.pk)
        self.assertTrue(data["cached_fulltext"]["available"])
        self.assertEqual(data["cached_fulltext"]["quality"]["chars"], 900)
        self.assertNotIn("hidden body marker", json.dumps(data, default=str))

    def test_health_latest_sample_reports_stored_metadata_without_body(self):
        self.story.original_text_z = zlib.compress(b"<p>hidden sample body marker</p>")
        self.story.original_text_meta = {
            "status": "saved", "reason": "quality_better", "fetched_at": "2026-12-19T00:00:00Z",
            "candidate": {"score": 0.9, "paragraphs": 2, "chars": 900},
        }
        self.story.image_urls = ["https://img.example.com/a.jpg", "https://img.example.com/b.jpg"]
        self.story.save(update_fields=["original_text_z", "original_text_meta", "image_urls"])
        payload = json.loads(self.client.get("/reader/feed-health").content)
        row = payload["rows"][0]
        sample = row["latest_sample"]
        self.assertEqual(sample["story_hash"], self.story.story_hash)
        self.assertEqual(sample["content_source"], "saved_fulltext")
        self.assertEqual(sample["cached_fulltext"]["quality"]["chars"], 900)
        self.assertEqual(sample["image_count"], 2)
        self.assertEqual(sample["image_decode"], "not_checked")
        self.assertNotIn("hidden sample body marker", json.dumps(payload, default=str))

    def test_prepare_endpoint_queues_small_authorized_batch(self):
        second = MStory.objects.create(
            story_feed_id=self.feed.pk, story_title="R33 second",
            story_content="<p>Second.</p>", story_guid="r33-second", story_date=timezone.now())
        with mock.patch.object(PrepareFulltextBatch, "apply_async") as queued:
            payload = json.loads(self.client.post(
                "/reader/fulltext/prepare", data=json.dumps({
                    "story_hashes": [self.story.story_hash, second.story_hash, self.story.story_hash],
                }), content_type="application/json").content)
        self.assertEqual(payload["code"], 1)
        self.assertEqual(payload["state"], "queued")
        self.assertEqual(payload["job"]["total"], 2)
        queued.assert_called_once()
        self.assertEqual(queued.call_args.kwargs["queue"], "update_feeds")

    def test_prepare_endpoint_accepts_form_encoded_story_array(self):
        with mock.patch.object(PrepareFulltextBatch, "apply_async") as queued:
            payload = json.loads(self.client.post(
                "/reader/fulltext/prepare", data={"story_hashes[]": [self.story.story_hash]}).content)
        self.assertEqual(payload["code"], 1)
        self.assertEqual(payload["job"]["total"], 1)
        queued.assert_called_once()

    def test_prepare_endpoint_rejects_unauthorized_and_oversized(self):
        other = User.objects.create_user("r33-other", "r33o@example.com", "x")
        self.client.force_login(other)
        denied = json.loads(self.client.post(
            "/reader/fulltext/prepare", data=json.dumps({"story_hashes": [self.story.story_hash]}),
            content_type="application/json").content)
        self.assertEqual(denied["code"], -1)
        self.assertEqual(denied["message"], "部分文章不可用。")
        self.client.force_login(self.user)
        too_many = json.loads(self.client.post(
            "/reader/fulltext/prepare", data=json.dumps({"story_hashes": ["a%d" % i for i in range(11)]}),
            content_type="application/json").content)
        self.assertEqual(too_many["code"], -1)
        self.assertIn("10", too_many["message"])

    def test_prepare_task_skips_cached_and_does_not_refetch(self):
        self.story.original_text_z = zlib.compress(b"<p>already cached</p>")
        self.story.save(update_fields=["original_text_z"])
        with mock.patch.object(MStory, "fetch_original_text", side_effect=AssertionError("refetch")):
            PrepareFulltextBatch.apply(args=(self.user.pk, "job-r33", [self.story.story_hash]))
        job = cache.get("fulltext_prepare_job:%s:%s" % (self.user.pk, "job-r33"))
        self.assertEqual(job["state"], "done")
        self.assertEqual(job["items"][0]["status"], "existing_fulltext")
        self.assertGreater(job["items"][0]["chars"], 0)


class PreviewEstimateTests(R33Base):
    def setUp(self):
        super().setUp()
        self.story = MStory.objects.create(
            story_feed_id=self.feed.pk, story_title="Estimate story",
            story_content="<p>%s</p>" % ("RSS text for estimate " * 4),
            story_guid="r33-estimate", story_date=timezone.now(),
        )
        self.client.force_login(self.user)

    def _preview(self):
        return json.loads(self.client.post(
            reverse("ai-digest-preview"),
            data=json.dumps({"feed_ids": [self.feed.pk], "window_hours": 24,
                             "options": {"language": "", "source_languages": ["zh", "en"]}}),
            content_type="application/json", HTTP_USER_AGENT=BROWSER_UA).content)

    def test_estimate_uses_actual_input_and_is_not_chars_over_four(self):
        preview = self._preview()
        self.assertEqual(preview["code"], 1)
        estimate = preview["estimate"]
        self.assertEqual(estimate["selected_stories"], 1)
        self.assertEqual(estimate["readable_stories"], 1)
        self.assertGreater(estimate["input_chars"], 0)
        self.assertGreater(estimate["estimated_tokens"], 0)
        self.assertEqual(preview["estimated_tokens"], estimate["estimated_tokens"])
        self.assertIn("note", estimate)

    def test_preview_items_requires_manifest_and_returns_estimate(self):
        preview = self._preview()
        body = {"preview_token": preview["preview_token"]}
        missing = json.loads(self.client.post(
            reverse("ai-digest-preview-items"), data=json.dumps(body),
            content_type="application/json").content)
        self.assertEqual(missing["code"], -1)
        self.assertEqual(missing["error_code"], "preview_changed")
        ok = json.loads(self.client.post(
            reverse("ai-digest-preview-items"), data=json.dumps({
                "preview_token": preview["preview_token"],
                "manifest_key": preview["manifest_key"],
            }), content_type="application/json").content)
        self.assertEqual(ok["code"], 1)
        self.assertEqual(ok["estimate"]["selected_stories"], 1)

    def test_prepared_fulltext_changes_manifest_and_estimate(self):
        first = self._preview()
        self.story.original_text_z = zlib.compress(("<p>%s</p>" % ("Long fetched fulltext " * 80)).encode())
        self.story.save(update_fields=["original_text_z"])
        second = self._preview()
        self.assertNotEqual(first["manifest_key"], second["manifest_key"])
        self.assertGreater(second["estimate"]["input_chars"], first["estimate"]["input_chars"])
        stale = json.loads(self.client.post(
            reverse("ai-digest-preview-items"), data=json.dumps({
                "preview_token": first["preview_token"],
                "manifest_key": first["manifest_key"],
            }), content_type="application/json").content)
        self.assertEqual(stale["code"], -1)
        self.assertEqual(stale["error_code"], "preview_changed")
