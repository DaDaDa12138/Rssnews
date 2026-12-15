"""Scheduled briefs: local time, dedupe, incremental selection and notifications."""

import datetime
import json
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone

from apps.reader import ai_inputs, scheduling
from apps.reader.models import (
    AIDigest,
    ReaderNotification,
    SavedSearch,
    ScheduledDigest,
    ScheduledDigestRun,
    UserSubscription,
    UserSubscriptionFolders,
)
from apps.rss_feeds.models import Feed, MStory


class ScheduleTimeTests(TestCase):
    def test_daily_next_occurrence_is_utc_and_uses_the_reader_zone(self):
        schedule = ScheduledDigest(
            timezone="Asia/Shanghai", cadence="daily", local_time=datetime.time(9, 0)
        )
        after = datetime.datetime(2026, 3, 7, 12, 0, tzinfo=datetime.timezone.utc)
        self.assertEqual(
            scheduling.next_occurrence(schedule, after),
            datetime.datetime(2026, 3, 8, 1, 0, tzinfo=datetime.timezone.utc),
        )

    def test_spring_forward_skips_a_nonexistent_wall_time_once(self):
        schedule = ScheduledDigest(
            timezone="America/New_York", cadence="daily", local_time=datetime.time(2, 30)
        )
        after = datetime.datetime(2026, 3, 8, 0, 0, tzinfo=datetime.timezone.utc)
        occurrence = scheduling.next_occurrence(schedule, after)
        self.assertEqual(occurrence, datetime.datetime(2026, 3, 8, 7, 0, tzinfo=datetime.timezone.utc))
        self.assertEqual(occurrence.astimezone(scheduling._zone("America/New_York")).hour, 3)

    def test_fall_back_ambiguous_hour_is_emitted_once(self):
        schedule = ScheduledDigest(
            timezone="America/New_York", cadence="daily", local_time=datetime.time(1, 30)
        )
        after = datetime.datetime(2026, 11, 1, 0, 0, tzinfo=datetime.timezone.utc)
        occurrence = scheduling.next_occurrence(schedule, after)
        self.assertEqual(occurrence, datetime.datetime(2026, 11, 1, 5, 30, tzinfo=datetime.timezone.utc))
        following = scheduling.next_occurrence(schedule, occurrence)
        self.assertEqual(following, datetime.datetime(2026, 11, 2, 6, 30, tzinfo=datetime.timezone.utc))

    def test_weekly_schedule_uses_monday_zero(self):
        schedule = ScheduledDigest(
            timezone="UTC", cadence="weekly", weekday=2, local_time=datetime.time(8, 0)
        )
        after = datetime.datetime(2026, 3, 9, 12, 0, tzinfo=datetime.timezone.utc)  # Monday
        self.assertEqual(
            scheduling.next_occurrence(schedule, after),
            datetime.datetime(2026, 3, 11, 8, 0, tzinfo=datetime.timezone.utc),
        )


class ScheduleLifecycleTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("schedule-owner", "schedule@example.com", "x")
        self.feed = Feed.objects.create(feed_address="http://schedule.example/feed", feed_title="Schedule")
        UserSubscription.objects.create(user=self.user, feed=self.feed, active=True)
        now = timezone.now()
        self.story = MStory.objects.create(
            story_hash="%s:one" % self.feed.pk,
            story_guid="schedule-one",
            story_feed_id=self.feed.pk,
            story_title="Synthetic schedule report",
            story_content="<p>short body</p>",
            story_date=now - timedelta(minutes=30),
        )
        self.now = now

    def schedule(self, **overrides):
        fields = {
            "user": self.user,
            "name": "Daily synthetic",
            "cadence": "daily",
            "local_time": datetime.time(9, 0),
            "timezone": "UTC",
            "scope_kind": "all",
            "window_hours": 24,
            "max_stories": 10,
            "active": True,
            "next_run_at": self.now - timedelta(minutes=5),
        }
        fields.update(overrides)
        return ScheduledDigest.objects.create(**fields)

    def test_due_scan_is_idempotent_and_does_not_replay_missed_periods(self):
        schedule = self.schedule()
        first = scheduling.create_due_runs(now=self.now)
        second = scheduling.create_due_runs(now=self.now)
        self.assertEqual(len(first), 1)
        self.assertEqual(second, [])
        self.assertEqual(schedule.runs.count(), 1)
        schedule.refresh_from_db()
        self.assertGreater(schedule.next_run_at, self.now)

    def test_very_old_occurrence_is_cancelled_not_replayed(self):
        schedule = self.schedule(next_run_at=self.now - timedelta(days=4))
        created = scheduling.create_due_runs(now=self.now)
        self.assertEqual(len(created), 1)
        run = schedule.runs.get()
        self.assertEqual(run.status, ScheduledDigestRun.STATUS_CANCELLED)
        self.assertIn("missed occurrence", run.error)
        self.assertFalse(AIDigest.objects.exists())

    def test_no_worker_marks_worker_blocked_without_creating_a_digest(self):
        run = ScheduledDigestRun.objects.create(
            schedule=self.schedule(active=False),
            occurrence_key="manual:test",
            scheduled_for=self.now,
            window_since=self.now - timedelta(hours=1),
            window_until=self.now,
        )
        with patch("apps.reader.ai_worker.status", return_value={
            "background_allowed": False, "accepting": False, "message": "worker disabled"
        }):
            self.assertEqual(scheduling.dispatch_run(run, manual=True), "worker_blocked")
        run.refresh_from_db()
        self.assertEqual(run.status, ScheduledDigestRun.STATUS_WORKER_BLOCKED)
        self.assertEqual(AIDigest.objects.count(), 0)

    def test_dispatch_creates_a_scheduled_manifest_and_queues_the_ai_worker(self):
        run = ScheduledDigestRun.objects.create(
            schedule=self.schedule(active=False),
            occurrence_key="manual:test",
            scheduled_for=self.now,
            window_since=self.now - timedelta(hours=1),
            window_until=self.now,
        )
        with patch("apps.reader.ai_worker.status", return_value={
            "background_allowed": True, "accepting": True, "message": ""
        }), patch("apps.reader.tasks.TaskAIDigest.apply_async") as queued:
            self.assertEqual(scheduling.dispatch_run(run, manual=True), "dispatched")
        run.refresh_from_db()
        self.assertEqual(run.status, ScheduledDigestRun.STATUS_DISPATCHED)
        digest = run.digest
        self.assertIsNotNone(digest)
        self.assertEqual(digest.input_kind, "scheduled")
        self.assertEqual(digest.input_manifest["story_hashes"], [self.story.story_hash])
        queued.assert_called_once_with(args=[digest.pk], queue="ai")

    def test_schedule_source_language_filter_is_or_and_bounded(self):
        schedule = self.schedule(active=False, source_languages=["en"])
        run = ScheduledDigestRun.objects.create(
            schedule=schedule,
            occurrence_key="language",
            scheduled_for=self.now,
            window_since=self.now - timedelta(hours=1),
            window_until=self.now,
        )
        selection = scheduling.select_incremental(schedule, run)
        self.assertEqual(selection["new_count"], 1)
        self.assertEqual(selection["groups"][0]["stories"][0].story_hash, self.story.story_hash)
        schedule.source_languages = ["ja"]
        selection = scheduling.select_incremental(schedule, run)
        self.assertEqual(selection["new_count"], 0)

    def test_folder_scope_obeys_current_subscription_state(self):
        UserSubscriptionFolders.objects.create(
            user=self.user, folders='[{"Synthetic": [%s]}]' % self.feed.pk
        )
        schedule = self.schedule(active=False, scope_kind="folder", folder="Synthetic")
        run = ScheduledDigestRun.objects.create(
            schedule=schedule,
            occurrence_key="folder",
            scheduled_for=self.now,
            window_since=self.now - timedelta(hours=1),
            window_until=self.now,
        )
        selection = scheduling.select_incremental(schedule, run)
        self.assertEqual(selection["feed_ids"], [self.feed.pk])
        self.assertEqual(selection["new_count"], 1)
        UserSubscription.objects.filter(user=self.user, feed=self.feed).update(active=False)
        selection = scheduling.select_incremental(schedule, run)
        self.assertEqual(selection["feed_ids"], [])
        self.assertEqual(selection["new_count"], 0)

    def test_incremental_selection_excludes_previously_analyzed_content(self):
        schedule = self.schedule(active=False, incremental=True)
        previous = ScheduledDigestRun.objects.create(
            schedule=schedule,
            occurrence_key="previous",
            scheduled_for=self.now - timedelta(hours=2),
            window_since=self.now - timedelta(hours=26),
            window_until=self.now - timedelta(hours=1),
            status=ScheduledDigestRun.STATUS_DONE,
        )
        previous.digest = AIDigest.objects.create(
            user=self.user,
            window_hours=24,
            since=previous.window_since,
            until=previous.window_until,
            feed_ids=[self.feed.pk],
            input_kind="scheduled",
            input_manifest={
                "version": 1,
                "kind": "scheduled",
                "user_id": self.user.pk,
                "since": previous.window_since.isoformat(),
                "until": previous.window_until.isoformat(),
                "feed_ids": [self.feed.pk],
                "story_hashes": [self.story.story_hash],
                "fingerprints": {
                    self.story.story_hash: ai_inputs.content_fingerprint(self.story)
                },
                "filters": {},
            },
        )
        previous.save()
        run = ScheduledDigestRun.objects.create(
            schedule=schedule,
            occurrence_key="current",
            scheduled_for=self.now,
            window_since=self.now - timedelta(hours=2),
            window_until=self.now,
        )
        selection = scheduling.select_incremental(schedule, run)
        self.assertEqual(selection["candidate_count"], 1)
        self.assertEqual(selection["new_count"], 0)

    def test_success_notification_is_unique_per_run(self):
        schedule = self.schedule(active=False)
        run = ScheduledDigestRun.objects.create(
            schedule=schedule,
            occurrence_key="notify",
            scheduled_for=self.now,
            window_since=self.now - timedelta(hours=1),
            window_until=self.now,
            status=ScheduledDigestRun.STATUS_DISPATCHED,
        )
        digest = AIDigest.objects.create(
            user=self.user,
            window_hours=24,
            feed_ids=[self.feed.pk],
            input_kind="scheduled",
            status="done",
            overview="Synthetic brief",
            story_count=1,
        )
        run.digest = digest
        run.save()
        scheduling.on_digest_terminal(digest, "done")
        scheduling.on_digest_terminal(digest, "done")
        self.assertEqual(ReaderNotification.objects.filter(user=self.user).count(), 1)
        self.assertEqual(ReaderNotification.objects.get().kind, "scheduled_digest")
        run.refresh_from_db()
        self.assertEqual(run.status, ScheduledDigestRun.STATUS_DONE)

    def test_budget_exhaustion_is_reported_as_budget_blocked(self):
        run = ScheduledDigestRun.objects.create(
            schedule=self.schedule(active=False),
            occurrence_key="budget",
            scheduled_for=self.now,
            window_since=self.now - timedelta(hours=1),
            window_until=self.now,
        )
        with patch("apps.reader.ai_worker.status", return_value={
            "background_allowed": False,
            "state": "budget_required",
            "message": "daily budget is exhausted",
        }):
            self.assertEqual(scheduling.dispatch_run(run, manual=True), "budget_blocked")
        run.refresh_from_db()
        self.assertEqual(run.status, ScheduledDigestRun.STATUS_BUDGET_BLOCKED)
        self.assertEqual(AIDigest.objects.count(), 0)
        notification = ReaderNotification.objects.get(user=self.user)
        self.assertEqual(notification.kind, "scheduled_blocked")
        self.assertEqual(notification.url, "/reader/#scheduled-briefs")
        self.assertIn("budget", notification.body.lower())

    def test_reconcile_closes_a_run_whose_terminal_hook_was_lost(self):
        schedule = self.schedule(active=False)
        run = ScheduledDigestRun.objects.create(
            schedule=schedule,
            occurrence_key="lost-hook",
            scheduled_for=self.now,
            window_since=self.now - timedelta(hours=1),
            window_until=self.now,
            status=ScheduledDigestRun.STATUS_DISPATCHED,
        )
        digest = AIDigest.objects.create(
            user=self.user,
            window_hours=24,
            feed_ids=[self.feed.pk],
            input_kind="scheduled",
            status="done",
            overview="Recovered synthetic brief",
            story_count=1,
        )
        run.digest = digest
        run.save()
        self.assertEqual(scheduling.reconcile_runs(), 1)
        run.refresh_from_db()
        self.assertEqual(run.status, ScheduledDigestRun.STATUS_DONE)
        self.assertEqual(ReaderNotification.objects.filter(user=self.user).count(), 1)
        self.assertEqual(scheduling.reconcile_runs(), 0)


class ScheduleApiTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("api-owner", "api@example.com", "x")
        self.other = User.objects.create_user("api-other", "other@example.com", "x")
        self.client.defaults["HTTP_USER_AGENT"] = "Mozilla/5.0 (compatible; R08 test)"
        self.client.force_login(self.user)

    def test_new_schedule_is_paused_and_owner_scoped(self):
        response = self.client.post("/reader/scheduled_digests", {
            "name": "Morning brief",
            "cadence": "daily",
            "local_time": "09:00",
            "timezone": "Asia/Shanghai",
            "scope_kind": "all",
            "window_hours": "24",
            "max_stories": "20",
        })
        payload = json.loads(response.content)
        self.assertEqual(payload["code"], 1, payload)
        self.assertFalse(payload["schedule"]["active"])
        self.assertIsNone(payload["schedule"]["next_run_at"])
        self.client.force_login(self.other)
        listing = json.loads(self.client.get("/reader/scheduled_digests").content)
        self.assertEqual(listing["schedules"], [])

    def test_editing_an_active_schedule_does_not_pause_it(self):
        schedule = ScheduledDigest.objects.create(
            user=self.user,
            name="Active edit",
            cadence="daily",
            local_time=datetime.time(9, 0),
            timezone="UTC",
            scope_kind="all",
            active=True,
        )
        schedule.next_run_at = scheduling.next_occurrence(schedule, timezone.now())
        schedule.save(update_fields=["next_run_at"])
        before = schedule.next_run_at
        payload = json.loads(self.client.post("/reader/scheduled_digests", {
            "id": schedule.pk,
            "name": "Active edit renamed",
            "cadence": "daily",
            "local_time": "10:00",
            "timezone": "UTC",
            "scope_kind": "all",
            "window_hours": "24",
            "max_stories": "20",
        }).content)
        self.assertEqual(payload["code"], 1, payload)
        self.assertTrue(payload["schedule"]["active"])
        self.assertIsNotNone(payload["schedule"]["next_run_at"])
        self.assertNotEqual(payload["schedule"]["next_run_at"], before.isoformat())

    def test_resume_sets_a_future_occurrence_and_pause_clears_it(self):
        schedule = ScheduledDigest.objects.create(
            user=self.user,
            name="Resumable",
            cadence="daily",
            local_time=datetime.time(9, 0),
            timezone="UTC",
            scope_kind="all",
            active=False,
        )
        resumed = json.loads(self.client.post(
            "/reader/scheduled_digest/toggle", {"id": schedule.pk, "action": "resume"}
        ).content)
        self.assertEqual(resumed["code"], 1, resumed)
        self.assertTrue(resumed["schedule"]["active"])
        self.assertIsNotNone(resumed["schedule"]["next_run_at"])
        paused = json.loads(self.client.post(
            "/reader/scheduled_digest/toggle", {"id": schedule.pk, "action": "pause"}
        ).content)
        self.assertIsNone(paused["schedule"]["next_run_at"])

    def test_preview_does_not_call_the_model(self):
        schedule = ScheduledDigest.objects.create(
            user=self.user,
            name="Preview",
            cadence="daily",
            local_time=datetime.time(9, 0),
            timezone="UTC",
            scope_kind="all",
            active=False,
        )
        with patch("apps.reader.ai_summary.call_model") as call:
            payload = json.loads(self.client.get(
                "/reader/scheduled_digest/preview?id=%s" % schedule.pk
            ).content)
        self.assertEqual(payload["code"], 0, payload)
        call.assert_not_called()

    def test_manual_run_creates_a_bounded_scheduled_digest(self):
        feed = Feed.objects.create(feed_address="http://api.example/feed", feed_title="API feed")
        UserSubscription.objects.create(user=self.user, feed=feed, active=True)
        MStory.objects.create(
            story_hash="%s:api" % feed.pk,
            story_guid="api-one",
            story_feed_id=feed.pk,
            story_title="API synthetic report",
            story_content="<p>body</p>",
            story_date=timezone.now() - timedelta(minutes=10),
        )
        schedule = ScheduledDigest.objects.create(
            user=self.user, name="Manual", cadence="daily",
            local_time=datetime.time(9, 0), timezone="UTC", scope_kind="all",
            active=False, window_hours=24, max_stories=5,
        )
        with patch("apps.reader.ai_worker.status", return_value={
            "background_allowed": True, "accepting": True, "message": ""
        }), patch("apps.reader.tasks.TaskAIDigest.apply_async") as queued:
            payload = json.loads(self.client.post(
                "/reader/scheduled_digest/run", {"id": schedule.pk}
            ).content)
        self.assertEqual(payload["code"], 0, payload)
        self.assertEqual(payload["status"], ScheduledDigestRun.STATUS_DISPATCHED)
        digest = AIDigest.objects.get(pk=ScheduledDigestRun.objects.get(pk=payload["run_id"]).digest_id)
        self.assertEqual(digest.input_kind, "scheduled")
        self.assertEqual(digest.story_count, 1)
        queued.assert_called_once_with(args=[digest.pk], queue="ai")

    def test_foreign_feed_and_invalid_timezone_are_rejected(self):
        response = self.client.post("/reader/scheduled_digests", {
            "name": "Bad feed", "cadence": "daily", "local_time": "09:00",
            "timezone": "UTC", "scope_kind": "feeds", "feed_ids": "999999",
            "window_hours": "24", "max_stories": "10",
        })
        self.assertEqual(json.loads(response.content)["code"], -1)
        response = self.client.post("/reader/scheduled_digests", {
            "name": "Bad zone", "cadence": "daily", "local_time": "09:00",
            "timezone": "Mars/Olympus", "scope_kind": "all",
            "window_hours": "24", "max_stories": "10",
        })
        self.assertEqual(json.loads(response.content)["code"], -1)

    def test_manual_run_coalesces_an_in_flight_occurrence(self):
        schedule = ScheduledDigest.objects.create(
            user=self.user, name="Coalesced", cadence="daily",
            local_time=datetime.time(9, 0), timezone="UTC", scope_kind="all",
            active=False, window_hours=24, max_stories=5,
        )
        existing = ScheduledDigestRun.objects.create(
            schedule=schedule,
            occurrence_key="manual:already-running",
            scheduled_for=timezone.now(),
            window_since=timezone.now() - timedelta(hours=1),
            window_until=timezone.now(),
            status=ScheduledDigestRun.STATUS_RUNNING,
        )
        payload = json.loads(self.client.post(
            "/reader/scheduled_digest/run", {"id": schedule.pk}
        ).content)
        self.assertEqual(payload["code"], 1, payload)
        self.assertTrue(payload["coalesced"])
        self.assertEqual(payload["run_id"], existing.pk)
        self.assertEqual(schedule.runs.count(), 1)

    def test_brief_page_is_owner_scoped(self):
        digest = AIDigest.objects.create(
            user=self.user,
            window_hours=24,
            feed_ids=[],
            input_kind="scheduled",
            status="done",
            overview="Synthetic page brief",
            story_count=0,
        )
        response = self.client.get("/reader/ai/brief/%s/" % digest.pk)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Synthetic page brief")
        self.client.force_login(self.other)
        self.assertEqual(
            self.client.get("/reader/ai/brief/%s/" % digest.pk).status_code, 404
        )

    def test_brief_page_renders_legacy_sections_without_citations(self):
        digest = AIDigest.objects.create(
            user=self.user,
            window_hours=24,
            feed_ids=[],
            input_kind="scheduled",
            status="done",
            overview="Legacy brief",
            story_count=1,
            sections=[{
                "title": "BBC",
                "line": "A claim [[#35:deadbeef]] with no citation map",
                "stories": [{"title": "Story", "permalink": "https://example.com/a"}],
            }],
        )
        response = self.client.get("/reader/ai/brief/%s/" % digest.pk)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Legacy brief")
        self.assertContains(response, "A claim")

    def test_brief_page_links_theme_sources_from_the_persisted_map(self):
        digest = AIDigest.objects.create(
            user=self.user,
            window_hours=24,
            feed_ids=[],
            input_kind="scheduled",
            status="done",
            overview="",
            story_count=1,
            bullets=[{"label": "Markets", "text": "Rates held.", "sources": ["6:abc123"]}],
            sections=[{
                "title": "BBC",
                "line": "",
                "stories": [{"title": "Rates", "permalink": "https://example.com/rates"}],
                "citations": {
                    "6:abc123": {"title": "Rates", "permalink": "https://example.com/rates"}
                },
            }],
            options={"prompt_version": "r16-test", "citation_audit": {
                "themes": 1, "themes_with_sources": 1, "source_ids": 1,
                "coverage": 1.0, "allowed_ids": 1,
            }},
        )
        response = self.client.get("/reader/ai/brief/%s/" % digest.pk)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Rates held.")
        self.assertContains(response, 'href="https://example.com/rates"')
        self.assertContains(response, "r16-test")
        html = response.content.decode()
        self.assertLess(html.index("NB-brief-theme"), html.index("NB-brief-aside"))

    def test_brief_page_marks_the_content_language_for_font_fallback(self):
        digest = AIDigest.objects.create(
            user=self.user,
            window_hours=24,
            feed_ids=[],
            input_kind="scheduled",
            status="done",
            overview="한국어 요약",
            story_count=1,
            options={
                "output_language": "ko",
                "citation_audit": {"themes": 1, "themes_with_sources": 1},
            },
        )
        digest.sections = [{
            "title": "BBC News",
            "line": "한국어 섹션 요약",
            "stories": [{
                "title": "한국어 기사 제목",
                "permalink": "https://example.com/ko",
                "lang": "ko",
            }],
            "citations": {},
        }]
        digest.save(update_fields=["sections"])
        response = self.client.get(
            "/reader/ai/brief/%s/" % digest.pk,
            HTTP_ACCEPT_LANGUAGE="zh-hans",
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'class="NB-brief-page" lang="ko"')
        self.assertContains(response, 'class="NB-brief-source-line" lang="ko"')
        self.assertContains(response, 'lang="ko">한국어 기사 제목</a>')
        self.assertContains(response, "韩语")
        self.assertContains(response, "个主题中有")

    def test_brief_page_falls_back_to_the_input_manifest(self):
        feed = Feed.objects.create(
            feed_address="http://manifest.example/feed", feed_title="Manifest"
        )
        story = MStory.objects.create(
            story_guid="manifest-1",
            story_feed_id=feed.pk,
            story_title="Manifest story",
            story_permalink="https://example.com/manifest",
            story_date=timezone.now(),
        )
        digest = AIDigest.objects.create(
            user=self.user,
            window_hours=24,
            feed_ids=[feed.pk],
            input_kind="scheduled",
            status="done",
            overview="Manifest brief",
            story_count=1,
            input_manifest={"story_hashes": [story.story_hash]},
        )
        response = self.client.get("/reader/ai/brief/%s/" % digest.pk)
        self.assertContains(response, "Manifest story")
        self.assertContains(response, "https://example.com/manifest")

    def test_notification_read_is_owner_scoped(self):
        notification = ReaderNotification.objects.create(
            user=self.user, kind="scheduled_digest", title="Ready",
            body="Synthetic", dedupe_key="api:ready",
        )
        other = ReaderNotification.objects.create(
            user=self.other, kind="scheduled_digest", title="Other",
            body="Synthetic", dedupe_key="api:other",
        )
        payload = json.loads(self.client.post(
            "/reader/notifications", {"id": notification.pk}
        ).content)
        self.assertEqual(payload["code"], 1)
        notification.refresh_from_db()
        self.assertIsNotNone(notification.read_at)
        payload = json.loads(self.client.post(
            "/reader/notifications", {"id": other.pk}
        ).content)
        self.assertEqual(payload["code"], -1)
        other.refresh_from_db()
        self.assertIsNone(other.read_at)


class NotificationHistoryTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("notification-owner", "notifications@example.com", "x")
        self.client.defaults["HTTP_USER_AGENT"] = "Mozilla/5.0 (compatible; R09 test)"
        self.client.force_login(self.user)

    def test_notification_page_is_bounded_and_has_a_cursor(self):
        for index in range(35):
            ReaderNotification.objects.create(
                user=self.user,
                kind=ReaderNotification.KIND_SCHEDULED_DIGEST,
                title="Brief %s" % index,
                dedupe_key="page-%s" % index,
            )
        first = self.client.get("/reader/notifications?limit=10")
        self.assertEqual(first.status_code, 200)
        payload = first.json()
        self.assertTrue(payload["has_more"])
        self.assertEqual(len(payload["notifications"]), 10)
        self.assertIsNotNone(payload["next_before"])
        second = self.client.get(
            "/reader/notifications?limit=10&before=%s" % payload["next_before"]
        )
        second_payload = second.json()
        self.assertEqual(len(second_payload["notifications"]), 10)
        self.assertFalse(
            {row["id"] for row in payload["notifications"]}
            & {row["id"] for row in second_payload["notifications"]}
        )

    def test_retention_removes_old_read_rows_but_keeps_unread(self):
        from django.test import override_settings

        from apps.reader.tasks import ReapReaderNotifications

        now = timezone.now()
        old_read = ReaderNotification.objects.create(
            user=self.user,
            kind=ReaderNotification.KIND_SCHEDULED_DIGEST,
            title="Old read",
            dedupe_key="old-read",
            read_at=now - timedelta(days=120),
        )
        old_unread = ReaderNotification.objects.create(
            user=self.user,
            kind=ReaderNotification.KIND_SCHEDULED_ERROR,
            title="Old unread",
            dedupe_key="old-unread",
        )
        for index in range(8):
            ReaderNotification.objects.create(
                user=self.user,
                kind=ReaderNotification.KIND_SCHEDULED_DIGEST,
                title="Recent %s" % index,
                dedupe_key="recent-%s" % index,
                read_at=now - timedelta(days=1),
            )
        with override_settings(
            NOTIFICATION_RETENTION_DAYS=90,
            NOTIFICATION_HISTORY_LIMIT=5,
            NOTIFICATION_RETENTION_ENABLED=True,
        ):
            result = ReapReaderNotifications()
        self.assertTrue(result["enabled"])
        self.assertGreaterEqual(result["expired"], 1)
        self.assertFalse(ReaderNotification.objects.filter(pk=old_read.pk).exists())
        self.assertTrue(ReaderNotification.objects.filter(pk=old_unread.pk).exists())
        self.assertEqual(
            ReaderNotification.objects.filter(user=self.user, read_at__isnull=False).count(), 5
        )

    def test_retention_is_dry_run_until_explicitly_enabled(self):
        from django.test import override_settings

        from apps.reader.tasks import ReapReaderNotifications

        old_read = ReaderNotification.objects.create(
            user=self.user,
            kind=ReaderNotification.KIND_SCHEDULED_DIGEST,
            title="Old read",
            dedupe_key="dry-old-read",
            read_at=timezone.now() - timedelta(days=120),
        )
        with override_settings(
            NOTIFICATION_RETENTION_DAYS=90,
            NOTIFICATION_HISTORY_LIMIT=500,
            NOTIFICATION_RETENTION_ENABLED=False,
        ):
            result = ReapReaderNotifications()
        self.assertFalse(result["enabled"])
        self.assertEqual(result["expired"], 0)
        self.assertGreaterEqual(result["would_expire"], 1)
        self.assertTrue(ReaderNotification.objects.filter(pk=old_read.pk).exists())
