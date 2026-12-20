"""R29 deterministic race regressions: locks, replay boundary and terminal intent."""

import json
import threading
import time
from datetime import timedelta
from unittest.mock import patch

import redis
from django.conf import settings
from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.cache.backends.locmem import LocMemCache
from django.db import connections
from django.test import Client, SimpleTestCase, TransactionTestCase, override_settings
from django.utils import timezone

from apps.reader import ai_summary
from apps.reader import cache_locks
from apps.reader import digest_stream
from apps.reader.models import AIDigest, UserSubscription, UserSubscriptionFolders
from apps.reader.tests_ai_digest import BROWSER_UA, LOCO_MEM, DigestBase, sse_events
from apps.rss_feeds.models import Feed, MStory


AI_TEST_SETTINGS = dict(
    AI_ENABLED=True,
    AI_SCOPE_BACKGROUND=False,
    AI_ALLOW_UNBOUNDED_BUDGET=True,
    AI_BASE_URL="http://ai.invalid/v1",
    AI_API_KEY="k",
    AI_MODEL="test-model",
    CACHES=LOCO_MEM,
)


def source_stories():
    return [{
        "story_hash": "1:one", "story_title": "One", "story_content": "Body",
        "feed_title": "Alpha", "story_date": "2026-01-01T00:00:00+00:00",
    }]


class R29CacheLockTests(SimpleTestCase):
    def test_redis_lock_is_owner_scoped_and_compare_deleted(self):
        from django.core.cache import cache

        key = "r29-lock-%s" % time.time_ns()
        self.assertTrue(cache_locks.acquire(cache, key, "owner-a", 30))
        self.assertFalse(cache_locks.acquire(cache, key, "owner-b", 30))
        self.assertTrue(cache_locks.owned(cache, key, "owner-a"))
        self.assertFalse(cache_locks.release(cache, key, "owner-b"))
        self.assertTrue(cache_locks.owned(cache, key, "owner-a"))
        self.assertTrue(cache_locks.renew(cache, key, "owner-a", 30))
        self.assertTrue(cache_locks.release(cache, key, "owner-a"))
        self.assertFalse(cache_locks.owned(cache, key, "owner-a"))
        self.assertTrue(cache_locks.acquire(cache, key, "owner-b", 30))
        self.assertTrue(cache_locks.release(cache, key, "owner-b"))


@override_settings(CACHES=LOCO_MEM)
class R29SourceLockTests(SimpleTestCase):
    def _patches(self, model):
        return (
            patch.object(ai_summary, "plan_chunks", lambda groups: [{
                "feed_id": 1, "title": "Alpha", "stories": source_stories(),
                "chunks": [source_stories()],
            }]),
            patch.object(ai_summary, "build_digest_prompt", return_value="prompt"),
            patch.object(ai_summary, "stream_model", model),
        )

    def test_delayed_lock_acquire_rechecks_cache_and_calls_provider_once(self):
        key = "r29-delayed-%s" % time.time_ns()
        lock_key = "ai-digest:v1:source:%s:lock" % key
        first_in_provider = threading.Event()
        second_in_add = threading.Event()
        first_done = threading.Event()
        calls = []
        results = []

        def model(prompt, system=None, config=None, style="brief", **kwargs):
            calls.append(prompt)
            first_in_provider.set()
            self.assertTrue(second_in_add.wait(5), "second request never reached the lock")
            yield "one source detail"

        original_add = LocMemCache.add

        def delayed_add(backend, name, value, timeout=None, *args, **kwargs):
            if name == lock_key and threading.current_thread().name == "r29-second":
                second_in_add.set()
                self.assertTrue(first_done.wait(5), "first request never released the lock")
            return original_add(backend, name, value, timeout, *args, **kwargs)

        def consume(name):
            try:
                events = list(ai_summary.summarize_source_stream(
                    "Alpha", source_stories(), "24h", key
                ))
                results.append(events[-1])
            finally:
                if name == "r29-first":
                    first_done.set()

        p1, p2, p3 = self._patches(model)
        with p1, p2, p3, patch.object(LocMemCache, "add", delayed_add):
            first = threading.Thread(target=consume, args=("r29-first",), name="r29-first")
            first.start()
            self.assertTrue(first_in_provider.wait(5))
            second = threading.Thread(target=consume, args=("r29-second",), name="r29-second")
            second.start()
            first.join(10)
            second.join(10)

        self.assertFalse(first.is_alive() or second.is_alive())
        self.assertEqual(len(calls), 1, "the delayed owner must not call the provider twice")
        self.assertEqual(len(results), 2)
        self.assertTrue(all(item.get("text") == "one source detail" for item in results))

    def test_waiter_does_not_become_a_second_provider_call_after_owner_failure(self):
        key = "r29-failure-%s" % time.time_ns()
        first_in_provider = threading.Event()
        calls = []
        failures = []

        def model(prompt, system=None, config=None, style="brief", **kwargs):
            calls.append(prompt)
            first_in_provider.set()
            time.sleep(0.35)
            raise ai_summary.AISummaryError(-1, "the provider stopped")
            yield  # pragma: no cover

        def consume():
            try:
                list(ai_summary.summarize_source_stream("Alpha", source_stories(), "24h", key))
            except ai_summary.AISummaryError as exc:
                failures.append(str(exc))

        p1, p2, p3 = self._patches(model)
        with p1, p2, p3:
            first = threading.Thread(target=consume)
            first.start()
            self.assertTrue(first_in_provider.wait(5))
            second = threading.Thread(target=consume)
            second.start()
            first.join(10)
            second.join(10)

        self.assertFalse(first.is_alive() or second.is_alive())
        self.assertEqual(len(calls), 1, "a failed owner must not hand the wait to a new paid call")
        # The owner and the waiter both receive the confirmed failure; neither
        # turns it into a second provider call.
        self.assertEqual(len(failures), 2)
        self.assertIn("the provider stopped", failures)
        self.assertTrue(any("previous source summary attempt failed" in item for item in failures), failures)


    def test_confirmed_failure_is_not_automatically_retried(self):
        key = "r29-failed-retry-%s" % time.time_ns()
        calls = []

        def model(prompt, system=None, config=None, style="brief", **kwargs):
            calls.append(prompt)
            raise ai_summary.AISummaryError(-1, "the provider stopped")
            yield  # pragma: no cover

        p1, p2, p3 = self._patches(model)
        with p1, p2, p3:
            with self.assertRaises(ai_summary.AISummaryError) as first:
                list(ai_summary.summarize_source_stream(
                    "Alpha", source_stories(), "24h", key
                ))
            self.assertIn("the provider stopped", str(first.exception))
            with self.assertRaises(ai_summary.AISummaryError) as second:
                list(ai_summary.summarize_source_stream(
                    "Alpha", source_stories(), "24h", key
                ))
            self.assertIn("failed", str(second.exception))
        self.assertEqual(len(calls), 1, "a confirmed failure must need an explicit refresh")

    def test_duplicate_refresh_waits_for_one_provider_call(self):
        key = "r29-refresh-%s" % time.time_ns()
        lock_key = "ai-digest:v1:source:%s:lock" % key
        first_in_provider = threading.Event()
        second_at_lock = threading.Event()
        first_done = threading.Event()
        calls = []
        results = []
        failures = []

        def model(prompt, system=None, config=None, style="brief", **kwargs):
            calls.append(prompt)
            first_in_provider.set()
            self.assertTrue(second_at_lock.wait(5), "duplicate refresh never reached the lock")
            yield "fresh source detail"

        original_add = LocMemCache.add

        def delayed_add(backend, name, value, timeout=None, *args, **kwargs):
            if name == lock_key and threading.current_thread().name == "r29-refresh-second":
                second_at_lock.set()
                self.assertTrue(first_done.wait(5), "first refresh never finished")
            return original_add(backend, name, value, timeout, *args, **kwargs)

        def consume(name):
            try:
                events = list(ai_summary.summarize_source_stream(
                    "Alpha", source_stories(), "24h", key, refresh=True
                ))
                results.append(events[-1])
            except Exception as exc:  # pragma: no cover - asserted below
                failures.append(exc)
            finally:
                if name == "r29-refresh-first":
                    first_done.set()

        p1, p2, p3 = self._patches(model)
        with p1, p2, p3, patch.object(LocMemCache, "add", delayed_add):
            first = threading.Thread(target=consume, args=("r29-refresh-first",), name="r29-refresh-first")
            first.start()
            self.assertTrue(first_in_provider.wait(5))
            second = threading.Thread(target=consume, args=("r29-refresh-second",), name="r29-refresh-second")
            second.start()
            first.join(10)
            second.join(10)

        self.assertFalse(first.is_alive() or second.is_alive())
        self.assertEqual(failures, [])
        self.assertEqual(len(calls), 1, "duplicate explicit refresh must share one call")
        self.assertEqual(len(results), 2)
        self.assertTrue(all(item.get("text") == "fresh source detail" for item in results))

    def test_duplicate_refresh_failure_does_not_start_a_second_call(self):
        key = "r29-refresh-fail-%s" % time.time_ns()
        lock_key = "ai-digest:v1:source:%s:lock" % key
        first_in_provider = threading.Event()
        second_at_lock = threading.Event()
        first_done = threading.Event()
        calls = []
        failures = []

        def model(prompt, system=None, config=None, style="brief", **kwargs):
            calls.append(prompt)
            first_in_provider.set()
            self.assertTrue(second_at_lock.wait(5), "duplicate refresh never reached the lock")
            time.sleep(0.2)
            raise ai_summary.AISummaryError(-1, "the refresh provider stopped")
            yield  # pragma: no cover

        original_add = LocMemCache.add

        def delayed_add(backend, name, value, timeout=None, *args, **kwargs):
            if name == lock_key and threading.current_thread().name == "r29-refresh-fail-second":
                second_at_lock.set()
                self.assertTrue(first_done.wait(5), "first refresh never finished")
            return original_add(backend, name, value, timeout, *args, **kwargs)

        def consume(name):
            try:
                list(ai_summary.summarize_source_stream(
                    "Alpha", source_stories(), "24h", key, refresh=True
                ))
            except ai_summary.AISummaryError as exc:
                failures.append(str(exc))
            finally:
                if name == "r29-refresh-fail-first":
                    first_done.set()

        p1, p2, p3 = self._patches(model)
        with p1, p2, p3, patch.object(LocMemCache, "add", delayed_add):
            first = threading.Thread(target=consume, args=("r29-refresh-fail-first",), name="r29-refresh-fail-first")
            first.start()
            self.assertTrue(first_in_provider.wait(5))
            second = threading.Thread(target=consume, args=("r29-refresh-fail-second",), name="r29-refresh-fail-second")
            second.start()
            first.join(10)
            second.join(10)

        self.assertFalse(first.is_alive() or second.is_alive())
        self.assertEqual(len(calls), 1, "a failed refresh must not trigger another provider call")
        self.assertEqual(len(failures), 2)
        self.assertTrue(any("the refresh provider stopped" in item for item in failures))
        self.assertTrue(any("previous source summary attempt failed" in item for item in failures), failures)


@override_settings(**AI_TEST_SETTINGS)
class R29GenerationLockTests(TransactionTestCase):
    reset_sequences = True

    def setUp(self):
        cache.clear()
        self.redis = redis.Redis(connection_pool=settings.REDIS_POOL)
        self.redis.set(settings.AI_WORKER_HEARTBEAT_KEY, "idle:%s" % time.time(), ex=180)
        self.user = User.objects.create_user("r29-owner", "r29@example.com", "x")
        self.feed = Feed.objects.create(feed_address="http://r29.example.com/feed", feed_title="R29")
        UserSubscription.objects.create(user=self.user, feed=self.feed, active=True)
        UserSubscriptionFolders.objects.create(
            user=self.user, folders=json.dumps([{"Tech": [self.feed.pk]}])
        )
        MStory.objects.create(
            story_hash="%s:r29" % self.feed.pk, story_guid="r29-guid", story_feed_id=self.feed.pk,
            story_title="R29 story", story_content="<p>A substantive body for the digest.</p>",
            story_date=timezone.now() - timedelta(hours=1),
        )
        self.clients = []
        for _ in range(2):
            client = Client()
            client.force_login(self.user)
            client.defaults["HTTP_USER_AGENT"] = BROWSER_UA
            self.clients.append(client)

    def tearDown(self):
        self.redis.delete(settings.AI_WORKER_HEARTBEAT_KEY)

    def test_delayed_generation_lock_acquire_reuses_the_durable_job(self):
        import importlib
        ai_digest_views = importlib.import_module("apps.reader.views.ai_digest")

        payload = {"feed_ids": [self.feed.pk], "options": {"unread_only": False}}
        tokens = []
        for _ in range(2):
            preview = json.loads(self.clients[0].post(
                "/reader/ai/digest/preview", data=json.dumps(payload),
                content_type="application/json",
            ).content)
            tokens.append(preview["preview_token"])
        job = "r29-delayed-job"
        bodies = [
            json.dumps(dict(payload, preview_token=token, client_job_id=job))
            for token in tokens
        ]
        lock_key = "ai-digest-client:%s:%s:lock" % (self.user.pk, job)
        second_in_add = threading.Event()
        first_done = threading.Event()
        first_entered = threading.Event()
        proceed = threading.Event()
        original_add = LocMemCache.add
        calls = []
        results = []
        errors = []

        def delayed_add(backend, name, value, timeout=None, *args, **kwargs):
            if name == lock_key and threading.current_thread().name == "r29-second":
                second_in_add.set()
                self.assertTrue(first_done.wait(8), "first request never finished")
            return original_add(backend, name, value, timeout, *args, **kwargs)

        original_prepare = ai_digest_views._prepare_digest

        def delayed_prepare(request, data):
            if not first_entered.is_set():
                first_entered.set()
                self.assertTrue(second_in_add.wait(8), "second request never reached the lock")
            return original_prepare(request, data)

        def fake_stream(prompt, system=None, config=None, style="brief", **kwargs):
            calls.append(prompt)
            yield "• 政策：利率保持不变\n"

        def post(index):
            try:
                response = self.clients[index].post(
                    "/reader/ai/digest/stream", data=bodies[index],
                    content_type="application/json",
                )
                results.append(sse_events(response))
            except Exception as exc:  # pragma: no cover
                errors.append(exc)
            finally:
                if index == 0:
                    first_done.set()
                connections.close_all()

        with patch.object(LocMemCache, "add", delayed_add), \
                patch.object(ai_digest_views, "_prepare_digest", delayed_prepare), \
                patch.object(ai_summary, "stream_model", fake_stream):
            first = threading.Thread(target=post, args=(0,), name="r29-first")
            first.start()
            self.assertTrue(first_entered.wait(5), "first request never reached prepare")
            second = threading.Thread(target=post, args=(1,), name="r29-second")
            second.start()
            first.join(15)
            second.join(15)

        self.assertFalse(first.is_alive() or second.is_alive())
        self.assertEqual(errors, [])
        self.assertEqual(len(results), 2)
        for events in results:
            self.assertTrue(events, events)
            self.assertEqual(events[-1]["type"], "completed", events[-1])
        ids = {events[-1]["digest"]["id"] for events in results}
        self.assertEqual(len(ids), 1, "the delayed lock owner must reuse the first digest")
        self.assertEqual(len(calls), 1)
        self.assertEqual(AIDigest.objects.filter(user=self.user).count(), 1)


    def _post_job(self, client, body):
        response = client.post(
            "/reader/ai/digest/stream", data=json.dumps(body),
            content_type="application/json",
        )
        return sse_events(response)

    def _body(self, token, job, **extra):
        payload = {"feed_ids": [self.feed.pk], "options": {"unread_only": False}}
        return dict(payload, preview_token=token, client_job_id=job, **extra)

    def _preview(self, client):
        preview = json.loads(client.post(
            "/reader/ai/digest/preview",
            data=json.dumps({"feed_ids": [self.feed.pk], "options": {"unread_only": False}}),
            content_type="application/json",
        ).content)
        return preview["preview_token"]

    def test_cache_eviction_falls_back_to_the_durable_digest(self):
        import importlib
        ai_digest_views = importlib.import_module("apps.reader.views.ai_digest")
        del ai_digest_views  # imported for its view module, no direct use below

        calls = []

        def fake_stream(prompt, system=None, config=None, style="brief", **kwargs):
            calls.append(prompt)
            yield "• 政策：利率保持不变\n"

        job = "r29-durable-job"
        token = self._preview(self.clients[0])
        with patch.object(ai_summary, "stream_model", fake_stream):
            first = self._post_job(self.clients[0], self._body(token, job))
            cache.clear()
            second = self._post_job(self.clients[1], self._body(token, job))

        self.assertEqual(first[-1]["type"], "completed", first[-1])
        self.assertEqual(second[-1]["type"], "completed", second[-1])
        self.assertEqual(first[-1]["digest"]["id"], second[-1]["digest"]["id"])
        self.assertEqual(len(calls), 1)
        self.assertEqual(AIDigest.objects.filter(user=self.user).count(), 1)

    def test_same_client_job_with_different_settings_is_rejected(self):
        calls = []

        def fake_stream(prompt, system=None, config=None, style="brief", **kwargs):
            calls.append(prompt)
            yield "• 政策：利率保持不变\n"

        job = "r29-conflict-job"
        token = self._preview(self.clients[0])
        with patch.object(ai_summary, "stream_model", fake_stream):
            first = self._post_job(self.clients[0], self._body(token, job))
            conflict = self._post_job(
                self.clients[1],
                self._body(token, job, options={"unread_only": True}),
            )

        self.assertEqual(first[-1]["type"], "completed", first[-1])
        self.assertEqual(conflict[-1]["type"], "failed", conflict[-1])
        self.assertIn("different settings", conflict[-1]["message"])
        self.assertEqual(len(calls), 1)
        self.assertEqual(AIDigest.objects.filter(user=self.user).count(), 1)

    def test_invalid_client_job_id_fails_without_creating_work(self):
        token = self._preview(self.clients[0])
        events = self._post_job(self.clients[0], self._body(token, "bad job id"))
        self.assertEqual(events[-1]["type"], "failed", events[-1])
        self.assertIn("job id", events[-1]["message"])
        self.assertEqual(AIDigest.objects.filter(user=self.user).count(), 0)

    def test_unstarted_pending_job_is_recovered_without_a_second_paid_call(self):
        import importlib
        ai_digest_views = importlib.import_module("apps.reader.views.ai_digest")

        job = "r29-recover-job"
        payload = {"feed_ids": [self.feed.pk], "options": {"unread_only": False}}
        now = timezone.now()
        digest = AIDigest.objects.create(
            user=self.user, window_hours=24, since=now - timedelta(hours=24), until=now,
            feed_ids=[self.feed.pk],
            options={
                "stream": True, "client_job_id": job,
                "client_job_fingerprint": ai_digest_views._client_job_fingerprint(payload),
                "unread_only": False,
            },
            input_kind="feed", story_count=1, model_name="test-model", status="pending",
        )
        calls = []

        def fake_stream(prompt, system=None, config=None, style="brief", **kwargs):
            calls.append(prompt)
            yield "• 政策：利率保持不变\n"

        token = self._preview(self.clients[0])
        with patch.object(ai_summary, "stream_model", fake_stream):
            events = self._post_job(self.clients[0], self._body(token, job))

        self.assertEqual(events[-1]["type"], "completed", events[-1])
        self.assertEqual(events[-1]["digest"]["id"], digest.pk)
        self.assertEqual(len(calls), 1)
        self.assertEqual(AIDigest.objects.filter(user=self.user).count(), 1)


@override_settings(**AI_TEST_SETTINGS)
class R29StreamBoundaryTests(DigestBase):
    def test_snapshot_text_and_cursor_share_one_boundary(self):
        digest = AIDigest.objects.create(
            user=self.user, window_hours=24, feed_ids=[self.feed_a.pk],
            status="running", options={"stream": True},
        )
        digest_stream.clear(digest.pk)
        for text in ("A", "B", "C"):
            digest_stream.publish(digest.pk, {"type": "content_delta", "text": text})
        self.redis.ltrim(digest_stream._list_key(digest.pk), -1, -1)
        original_snapshot = digest_stream.snapshot
        raced = [False]

        def racing_snapshot(obj, *args, **kwargs):
            if not raced[0]:
                raced[0] = True
                digest_stream.publish(digest.pk, {"type": "content_delta", "text": "D"})
            return original_snapshot(obj, *args, **kwargs)

        from apps.reader.views.ai_digest import _digest_event_generator

        with patch.object(digest_stream, "snapshot", racing_snapshot):
            generator = _digest_event_generator(digest.pk, self.user.pk, 0)
            chunks = [next(generator), next(generator)]
            generator.close()
        events = []
        for chunk in chunks:
            for line in chunk.split("\n"):
                if line.startswith("data: "):
                    events.append(json.loads(line[len("data: "):]))

        snapshots = [event for event in events if event.get("type") == "snapshot"]
        deltas = [event for event in events if event.get("type") in ("content_delta", "delta")]
        self.assertTrue(snapshots, events)
        self.assertEqual(snapshots[0]["overview"], "ABC")
        self.assertIsNone(snapshots[0]["digest"])
        self.assertEqual(snapshots[0]["seq"], 3)
        self.assertEqual([event.get("text") for event in deltas], ["D"])
        digest_stream.clear(digest.pk)


    def test_trimmed_head_snapshot_then_delta_has_no_duplicate_text(self):
        digest = AIDigest.objects.create(
            user=self.user, window_hours=24, feed_ids=[self.feed_a.pk],
            status="running", options={"stream": True},
        )
        digest_stream.clear(digest.pk)
        for text in ("A", "B", "C", "D", "E"):
            digest_stream.publish(digest.pk, {"type": "content_delta", "text": text})
        # Drop the oldest three events but keep the accumulated text. A client
        # at cursor 1 must get one reset snapshot (ABCDE/seq 5), then only F.
        self.redis.ltrim(digest_stream._list_key(digest.pk), -2, -1)
        from apps.reader.views.ai_digest import _digest_event_generator

        generator = _digest_event_generator(digest.pk, self.user.pk, 1)
        first = next(generator)
        digest_stream.publish(digest.pk, {"type": "content_delta", "text": "F"})
        second = next(generator)
        generator.close()

        def events_of(chunk):
            result = []
            for line in chunk.split("\n"):
                if line.startswith("data: "):
                    result.append(json.loads(line[len("data: "):]))
            return result

        first_events = events_of(first)
        self.assertEqual(len(first_events), 1, first_events)
        snapshot = first_events[0]
        self.assertEqual(snapshot["type"], "snapshot")
        self.assertEqual(snapshot["overview"], "ABCDE")
        self.assertEqual(snapshot["seq"], 5)
        second_events = events_of(second)
        self.assertEqual([event.get("text") for event in second_events], ["F"])
        self.assertEqual(second_events[0]["seq"], 6)
        # Reconstructing the document from the reset snapshot plus the delta
        # must not duplicate a prefix or splice in a later byte.
        self.assertEqual(snapshot["overview"] + second_events[0]["text"], "ABCDEF")
        digest_stream.clear(digest.pk)

    def test_atomic_read_never_splices_text_from_after_its_cursor(self):
        digest_id = 990000 + (time.time_ns() % 100000)
        digest_stream.clear(digest_id)
        tokens = []
        errors = []
        done = threading.Event()
        total = 200

        def publisher():
            try:
                for index in range(total):
                    token = "t%03d|" % index
                    tokens.append(token)
                    digest_stream.publish(digest_id, {"type": "content_delta", "text": token})
                    time.sleep(0.0005)
            except Exception as exc:  # pragma: no cover - asserted below
                errors.append(exc)
            finally:
                done.set()

        thread = threading.Thread(target=publisher, name="r29-stream-writer")
        thread.start()
        try:
            deadline = time.monotonic() + 10
            last_seen = 0
            while time.monotonic() < deadline:
                _events, _first, last_seq, text = digest_stream.read_after_state(digest_id, 0)
                expected = "".join(tokens[:last_seq])
                self.assertEqual(
                    text, expected,
                    "text and seq must come from the same Redis boundary",
                )
                last_seen = max(last_seen, last_seq)
                if done.is_set() and last_seq >= total:
                    break
                time.sleep(0.001)
            self.assertFalse(thread.is_alive(), "publisher did not finish")
            self.assertEqual(errors, [])
            self.assertEqual(last_seen, total)
            self.assertEqual("".join(tokens), "".join(tokens[:total]))
        finally:
            thread.join(5)
            digest_stream.clear(digest_id)

    def test_publish_preserves_empty_arrays_in_digest_payload(self):
        digest_id = 991000 + (time.time_ns() % 100000)
        digest_stream.clear(digest_id)
        try:
            digest_stream.publish(digest_id, {
                "type": "completed",
                "digest": {"bullets": [], "sections": [], "options": {}},
            })
            events, _first, last_seq, _text = digest_stream.read_after_state(digest_id, 0)
            self.assertEqual(last_seq, 1)
            self.assertEqual(events[-1]["digest"]["bullets"], [])
            self.assertEqual(events[-1]["digest"]["sections"], [])
        finally:
            digest_stream.clear(digest_id)


@override_settings(**AI_TEST_SETTINGS)
class R29CancelRaceTests(DigestBase):
    def test_cancel_between_check_and_failure_write_keeps_cancelled(self):
        self.story(self.feed_a, "Rates hold")
        now = timezone.now()
        digest = AIDigest.objects.create(
            user=self.user, window_hours=24, feed_ids=[self.feed_a.pk],
            since=now - timedelta(hours=24), until=now,
            status="pending", options={"stream": True},
        )
        original_filter = AIDigest.objects.filter
        raced = [False]

        class FilterProxy:
            def __init__(self, queryset):
                self.queryset = queryset

            def update(self, **kwargs):
                if not raced[0] and kwargs.get("status") in ("error", "cancelled"):
                    raced[0] = True
                    original_filter(pk=digest.pk).update(cancel_requested=True)
                return self.queryset.update(**kwargs)

            def __getattr__(self, name):
                return getattr(self.queryset, name)

        def racing_filter(*args, **kwargs):
            queryset = original_filter(*args, **kwargs)
            if kwargs.get("lease_owner") is not None and kwargs.get("status") == "running":
                return FilterProxy(queryset)
            return queryset

        def model(prompt, system=None, config=None, style="brief", **kwargs):
            yield "• 政策：[[日本央行]] 先写出的一段"
            raise ai_summary.AISummaryError(-1, "the provider failed late")

        from apps.reader.digest_runner import run_digest

        with patch.object(AIDigest.objects, "filter", racing_filter), \
                patch.object(ai_summary, "stream_model", model):
            result = run_digest(digest.pk)

        digest.refresh_from_db()
        self.assertTrue(raced[0], "the race hook never ran")
        self.assertEqual(digest.status, "cancelled", result)
        self.assertEqual(digest.error, "cancelled by the reader")
        self.assertIn("日本央行", digest.overview)


@override_settings(CACHES=LOCO_MEM)
class R29SourceCacheHitTests(SimpleTestCase):
    _patches = R29SourceLockTests._patches

    def test_cached_source_result_never_calls_the_provider(self):
        key = "r29-cache-hit-%s" % time.time_ns()
        cache_key = "ai-digest:v1:source:%s" % key
        cache.set(cache_key, "cached detail", 60 * 60)
        calls = []

        def model(prompt, system=None, config=None, style="brief", **kwargs):
            calls.append(prompt)
            yield "must not run"

        p1, p2, p3 = self._patches(model)
        with p1, p2, p3:
            events = list(ai_summary.summarize_source_stream(
                "Alpha", source_stories(), "24h", key
            ))
        self.assertEqual(len(calls), 0)
        self.assertEqual(events[-1], {"stage": "result", "text": "cached detail", "cached": True})

    def test_refresh_waiter_can_become_the_single_refresh_owner(self):
        key = "r29-normal-then-refresh-%s" % time.time_ns()
        release_entered = threading.Event()
        allow_release = threading.Event()
        calls = []
        results = []
        errors = []

        def model(prompt, system=None, config=None, style="brief", **kwargs):
            calls.append(prompt)
            if len(calls) == 1:
                yield "normal result"
            else:
                yield "refreshed result"

        original_release = cache_locks.release

        def delayed_release(cache_obj, lock_name, token):
            if threading.current_thread().name == "r29-normal":
                release_entered.set()
                self.assertTrue(allow_release.wait(5), "normal release was not resumed")
            return original_release(cache_obj, lock_name, token)

        def normal():
            try:
                events = list(ai_summary.summarize_source_stream(
                    "Alpha", source_stories(), "24h", key
                ))
                results.append(events[-1]["text"])
            except Exception as exc:  # pragma: no cover - asserted below
                errors.append(exc)

        def refresh():
            try:
                events = list(ai_summary.summarize_source_stream(
                    "Alpha", source_stories(), "24h", key, refresh=True
                ))
                results.append(events[-1]["text"])
            except Exception as exc:  # pragma: no cover - asserted below
                errors.append(exc)

        p1, p2, p3 = self._patches(model)
        with p1, p2, p3, patch.object(cache_locks, "release", delayed_release):
            first = threading.Thread(target=normal, name="r29-normal")
            first.start()
            # The normal owner has cached its result but has not released yet.
            self.assertTrue(release_entered.wait(5), "normal owner never cached")
            second = threading.Thread(target=refresh, name="r29-refresh")
            second.start()
            time.sleep(0.25)
            allow_release.set()
            first.join(10)
            second.join(10)
        self.assertFalse(first.is_alive() or second.is_alive())
        self.assertEqual(errors, [])
        self.assertEqual(len(calls), 2, "one normal call plus one explicit refresh")
        self.assertEqual(sorted(results), ["normal result", "refreshed result"])


@override_settings(**AI_TEST_SETTINGS)
class R29GenerationEdgeTests(TransactionTestCase):
    reset_sequences = True
    setUp = R29GenerationLockTests.setUp
    tearDown = R29GenerationLockTests.tearDown
    _preview = R29GenerationLockTests._preview
    _body = R29GenerationLockTests._body
    _post_job = R29GenerationLockTests._post_job

    def test_enqueue_failure_marks_error_and_never_calls_provider(self):
        from apps.reader.tasks import TaskAIDigest

        job = "r29-enqueue-fail"
        token = self._preview(self.clients[0])
        calls = []

        def fake_stream(prompt, system=None, config=None, style="brief", **kwargs):
            calls.append(prompt)
            yield "must not run"

        with patch.object(TaskAIDigest, "delay", side_effect=RuntimeError("queue down")), \
                patch.object(ai_summary, "stream_model", fake_stream):
            events = self._post_job(self.clients[0], self._body(token, job))
        self.assertTrue(events)
        self.assertEqual(events[-1]["type"], "failed", events[-1])
        self.assertEqual(len(calls), 0)
        self.assertEqual(AIDigest.objects.filter(user=self.user).count(), 1)
        self.assertEqual(AIDigest.objects.get(user=self.user).status, "error")

    def test_same_job_id_for_two_users_creates_one_digest_each(self):
        from apps.reader.tests_r29 import R29GenerationLockTests as _base  # noqa: F401
        other = User.objects.create_user("r29-other", "r29-other@example.com", "x")
        other_client = Client()
        other_client.force_login(other)
        other_client.defaults["HTTP_USER_AGENT"] = BROWSER_UA
        UserSubscription.objects.create(user=other, feed=self.feed, active=True)
        UserSubscriptionFolders.objects.create(
            user=other, folders=json.dumps([{"Tech": [self.feed.pk]}])
        )
        calls = []

        def fake_stream(prompt, system=None, config=None, style="brief", **kwargs):
            calls.append(prompt)
            yield "• 政策：利率保持不变\n"

        job = "r29-shared-job-name"
        with patch.object(ai_summary, "stream_model", fake_stream):
            first = self._post_job(self.clients[0], self._body(self._preview(self.clients[0]), job))
            second = self._post_job(other_client, self._body(self._preview(other_client), job))
        self.assertEqual(first[-1]["type"], "completed", first[-1])
        self.assertEqual(second[-1]["type"], "completed", second[-1])
        self.assertNotEqual(first[-1]["digest"]["id"], second[-1]["digest"]["id"])
        self.assertEqual(len(calls), 2)
        self.assertEqual(AIDigest.objects.filter(user=self.user).count(), 1)
        self.assertEqual(AIDigest.objects.filter(user=other).count(), 1)


@override_settings(**AI_TEST_SETTINGS)
class R29CancelAfterDoneTests(DigestBase):
    def test_cancel_after_completion_reports_done_not_false_cancel(self):
        digest = AIDigest.objects.create(
            user=self.user, window_hours=24, feed_ids=[self.feed_a.pk],
            status="done", options={"stream": True}, overview="finished",
        )
        response = self.client.post("/reader/ai/digest/%s/cancel" % digest.pk)
        payload = json.loads(response.content)
        self.assertEqual(payload["code"], -1)
        self.assertEqual(payload["status"], "done")
        digest.refresh_from_db()
        self.assertEqual(digest.status, "done")


AI_TEST_SETTINGS_REDIS = dict(AI_TEST_SETTINGS)
AI_TEST_SETTINGS_REDIS.pop("CACHES", None)


@override_settings(**AI_TEST_SETTINGS_REDIS)
class R29SharedRedisIdempotencyTests(TransactionTestCase):
    """Exercise the actual Django API with the shared test Redis, not LocMem."""

    reset_sequences = True
    setUp = R29GenerationLockTests.setUp
    tearDown = R29GenerationLockTests.tearDown
    _preview = R29GenerationLockTests._preview
    _body = R29GenerationLockTests._body
    _post_job = R29GenerationLockTests._post_job

    def test_concurrent_same_job_over_shared_redis_creates_one_digest(self):
        job = "r29-shared-redis-%s" % time.time_ns()
        tokens = [self._preview(self.clients[0]), self._preview(self.clients[1])]
        barrier = threading.Barrier(2)
        results = []
        errors = []
        calls = []

        def fake_stream(prompt, system=None, config=None, style="brief", **kwargs):
            calls.append(prompt)
            time.sleep(0.35)
            yield "• 政策：利率保持不变\n"

        def post(index):
            try:
                barrier.wait(timeout=5)
                events = self._post_job(
                    self.clients[index], self._body(tokens[index], job)
                )
                results.append(events)
            except Exception as exc:  # pragma: no cover - asserted below
                errors.append(exc)
            finally:
                connections.close_all()

        with patch.object(ai_summary, "stream_model", fake_stream):
            first = threading.Thread(target=post, args=(0,), name="r29-redis-first")
            second = threading.Thread(target=post, args=(1,), name="r29-redis-second")
            first.start()
            second.start()
            first.join(15)
            second.join(15)

        self.assertFalse(first.is_alive() or second.is_alive())
        self.assertEqual(errors, [])
        self.assertEqual(len(results), 2)
        for events in results:
            self.assertTrue(events, events)
            self.assertEqual(events[-1]["type"], "completed", events[-1])
        ids = {events[-1]["digest"]["id"] for events in results}
        self.assertEqual(len(ids), 1, "shared Redis lock + durable lookup must reuse one job")
        self.assertEqual(len(calls), 1)
        self.assertEqual(AIDigest.objects.filter(user=self.user).count(), 1)


@override_settings(**AI_TEST_SETTINGS_REDIS)
class R29SharedRedisSourceTests(SimpleTestCase):
    _patches = R29SourceLockTests._patches

    def test_concurrent_source_over_shared_redis_calls_provider_once(self):
        key = "r29-redis-source-%s" % time.time_ns()
        barrier = threading.Barrier(2)
        calls = []
        results = []
        errors = []

        def model(prompt, system=None, config=None, style="brief", **kwargs):
            calls.append(prompt)
            time.sleep(0.35)
            yield "shared redis detail"

        def consume():
            try:
                barrier.wait(timeout=5)
                events = list(ai_summary.summarize_source_stream(
                    "Alpha", source_stories(), "24h", key
                ))
                results.append(events[-1])
            except Exception as exc:  # pragma: no cover - asserted below
                errors.append(exc)

        p1, p2, p3 = self._patches(model)
        with p1, p2, p3:
            first = threading.Thread(target=consume, name="r29-redis-source-a")
            second = threading.Thread(target=consume, name="r29-redis-source-b")
            first.start()
            second.start()
            first.join(10)
            second.join(10)

        self.assertFalse(first.is_alive() or second.is_alive())
        self.assertEqual(errors, [])
        self.assertEqual(len(calls), 1)
        self.assertEqual(len(results), 2)
        self.assertTrue(all(item.get("text") == "shared redis detail" for item in results))


@override_settings(CACHES=LOCO_MEM)
class R29SourceOwnershipTests(SimpleTestCase):
    _patches = R29SourceLockTests._patches

    def test_lost_owner_does_not_write_or_delete_the_new_lock(self):
        key = "r29-lost-owner-%s" % time.time_ns()
        lock_key = "ai-digest:v1:source:%s:lock" % key
        cache_key = "ai-digest:v1:source:%s" % key
        calls = []

        def model(prompt, system=None, config=None, style="brief", **kwargs):
            calls.append(prompt)
            cache.set(lock_key, "normal:new-owner", 300)
            yield "stale result"

        p1, p2, p3 = self._patches(model)
        with p1, p2, p3:
            with self.assertRaises(ai_summary.AISummaryError) as caught:
                list(ai_summary.summarize_source_stream(
                    "Alpha", source_stories(), "24h", key
                ))
        self.assertIn("lock", str(caught.exception))
        self.assertEqual(len(calls), 1)
        self.assertIsNone(cache.get(cache_key), "a stale owner must not overwrite the cache")
        self.assertEqual(cache.get(lock_key), "normal:new-owner")
