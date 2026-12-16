"""R02-G: budget and concurrency gates are atomic under contention."""

import datetime
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest import mock

from django.test import TestCase, override_settings

from apps.reader import ai_budget, ai_summary
from apps.reader.models import AISettings


def _keys():
    now = datetime.datetime.utcnow()
    return (
        "ai:budget:day:%s" % now.strftime("%Y%m%d"),
        "ai:budget:month:%s" % now.strftime("%Y%m"),
        "ai:budget:auto:day:%s" % now.strftime("%Y%m%d"),
        "ai:budget:auto:month:%s" % now.strftime("%Y%m"),
    )


class BudgetTests(TestCase):
    def setUp(self):
        day, month, auto_day, auto_month = _keys()
        client = ai_budget._client()
        client.delete(
            day,
            month,
            auto_day,
            auto_month,
            "ai:concurrent",
            "ai:concurrent:owners",
            "ai:budget:unknown",
            "ai:budget:unknown:auto",
        )

    def test_budget_is_off_by_default(self):
        self.assertEqual(ai_budget.reserve(10 ** 9), 0)

    @override_settings(AI_DAILY_TOKEN_BUDGET=100)
    def test_reservation_refuses_over_budget(self):
        self.assertEqual(ai_budget.reserve(60), 60)
        self.assertIsNone(ai_budget.reserve(60))
        self.assertEqual(ai_budget.usage_snapshot()["day"], 60)

    @override_settings(AI_DAILY_TOKEN_BUDGET=100)
    def test_fifty_concurrent_reservations_cannot_overspend(self):
        def attempt(_):
            try:
                return ai_budget.reserve(10)
            finally:
                # Threads outlive the test runner's connection cleanup; without this
                # the teardown DROP DATABASE sees the pool's sessions.
                from django.db import connections

                connections.close_all()

        with ThreadPoolExecutor(max_workers=25) as pool:
            results = list(pool.map(attempt, range(50)))
        allowed = [value for value in results if value]
        self.assertEqual(len(allowed), 10)
        self.assertEqual(ai_budget.usage_snapshot()["day"], 100)

    @override_settings(AI_DAILY_TOKEN_BUDGET=100)
    def test_settle_returns_the_unused_part(self):
        reservation = ai_budget.reserve(50)
        ai_budget.settle(reservation, 12)
        self.assertEqual(ai_budget.usage_snapshot()["day"], 12)

    @override_settings(AI_DAILY_TOKEN_BUDGET=100, AI_AUTO_DAILY_TOKEN_BUDGET=30)
    def test_scheduled_subquota_is_separate_from_manual(self):
        self.assertEqual(ai_budget.reserve(50, category="manual"), 50)
        self.assertEqual(ai_budget.reserve(30, category="scheduled"), 30)
        self.assertIsNone(ai_budget.reserve(1, category="scheduled"))
        self.assertEqual(ai_budget.reserve(20, category="manual"), 20)
        snapshot = ai_budget.usage_snapshot()
        self.assertEqual(snapshot["day"], 100)
        self.assertEqual(snapshot["auto_day"], 30)
        self.assertEqual(snapshot["auto_day_limit"], 30)

    @override_settings(AI_DAILY_TOKEN_BUDGET=100, AI_AUTO_DAILY_TOKEN_BUDGET=0)
    def test_scheduled_subquota_defaults_to_thirty_percent(self):
        self.assertIsNone(ai_budget.reserve(31, category="scheduled"))
        self.assertEqual(ai_budget.reserve(30, category="scheduled"), 30)
        self.assertEqual(ai_budget.usage_snapshot()["auto_day_limit"], 30)

    @override_settings(AI_DAILY_TOKEN_BUDGET=100, AI_AUTO_DAILY_TOKEN_BUDGET=30)
    def test_manual_work_does_not_consume_the_automatic_subquota(self):
        self.assertEqual(ai_budget.reserve(100, category="manual"), 100)
        self.assertIsNone(ai_budget.reserve(1, category="scheduled"))
        self.assertEqual(ai_budget.usage_snapshot()["auto_day"], 0)

    @override_settings(AI_DAILY_TOKEN_BUDGET=100, AI_AUTO_DAILY_TOKEN_BUDGET=30)
    def test_settle_refunds_the_automatic_subquota(self):
        reservation = ai_budget.reserve(30, category="scheduled")
        ai_budget.settle(reservation, 10)
        snapshot = ai_budget.usage_snapshot()
        self.assertEqual(snapshot["day"], 10)
        self.assertEqual(snapshot["auto_day"], 10)

    @override_settings(AI_DAILY_TOKEN_BUDGET=100, AI_AUTO_DAILY_TOKEN_BUDGET=30)
    def test_context_category_is_server_side_and_resettable(self):
        token = ai_budget.set_category("scheduled")
        try:
            self.assertIsNone(ai_budget.reserve(31))
        finally:
            ai_budget.reset_category(token)
        self.assertEqual(ai_budget.reserve(100), 100)
        self.assertEqual(ai_budget.usage_snapshot()["auto_day"], 0)

    @override_settings(AI_MAX_CONCURRENT=2)
    def test_concurrency_slots(self):
        first = ai_budget.acquire_slot()
        second = ai_budget.acquire_slot()
        self.assertTrue(first)
        self.assertTrue(second)
        self.assertIsNone(ai_budget.acquire_slot())
        self.assertTrue(ai_budget.release_slot(first))
        self.assertFalse(ai_budget.release_slot(first))
        self.assertTrue(ai_budget.acquire_slot())

    def test_an_old_request_cannot_release_a_new_slot(self):
        with mock.patch.object(
            ai_budget, "_row", return_value=SimpleNamespace(max_concurrent=1)
        ):
            old = ai_budget.acquire_slot("old-request")
            self.assertTrue(old)
            self.assertTrue(ai_budget.release_slot(old))
            new = ai_budget.acquire_slot("new-request")
            self.assertTrue(new)
            self.assertFalse(ai_budget.release_slot(old))
            self.assertTrue(ai_budget.release_slot(new))

    def test_a_configured_slot_limit_fails_closed(self):
        with mock.patch.object(
            ai_budget, "_row", return_value=SimpleNamespace(max_concurrent=1)
        ), mock.patch.object(
            ai_budget, "_client", side_effect=RuntimeError("redis down")
        ):
            with self.assertRaises(ai_budget.BudgetUnavailable):
                ai_budget.acquire_slot()

    def test_a_database_only_slot_limit_is_released(self):
        # The settings row can lower the limit to 2 while the environment keeps
        # AI_MAX_CONCURRENT=0. Release must use the same limit as acquire.
        with mock.patch.object(
            ai_budget, "_row", return_value=SimpleNamespace(max_concurrent=1)
        ):
            first = ai_budget.acquire_slot()
            self.assertTrue(first)
            self.assertIsNone(ai_budget.acquire_slot())
            self.assertTrue(ai_budget.release_slot(first))
            self.assertFalse(ai_budget.release_slot(first))
            self.assertTrue(ai_budget.acquire_slot())


    @override_settings(AI_ENABLED=False, AI_WORKER_ENABLED=True, AI_ALLOW_UNBOUNDED_BUDGET=True)
    def test_a_database_only_enable_cannot_reach_the_provider(self):
        ai_summary.forget_config()
        AISettings.objects.create(
            enabled=True,
            base_url="http://ai.invalid/v1",
            api_key="k",
            model="test-model",
            daily_token_budget=100,
        )
        with mock.patch.object(ai_summary, "_post_completion") as post:
            with self.assertRaises(ai_summary.AISummaryError) as caught:
                ai_summary.call_model("hello")
        self.assertEqual(caught.exception.code, 503)
        post.assert_not_called()

    @override_settings(AI_DAILY_TOKEN_BUDGET=100)
    def test_settle_is_idempotent(self):
        reservation = ai_budget.reserve(50)
        ai_budget.settle(reservation, 12)
        ai_budget.settle(reservation, 12)
        self.assertEqual(ai_budget.usage_snapshot()["day"], 12)

    @override_settings(AI_DAILY_TOKEN_BUDGET=100)
    def test_settle_uses_the_original_period_across_midnight(self):
        reservation = ai_budget.reserve(50)
        original_day = reservation.day_key
        tomorrow = datetime.datetime.utcnow() + datetime.timedelta(days=1)
        with mock.patch.object(ai_budget, "_keys", return_value=(
            "ai:budget:day:%s" % tomorrow.strftime("%Y%m%d"),
            "ai:budget:month:%s" % tomorrow.strftime("%Y%m"),
        )):
            ai_budget.settle(reservation, 12)
        self.assertEqual(int(ai_budget._client().get(original_day)), 12)


    @override_settings(AI_DAILY_TOKEN_BUDGET=100)
    def test_model_call_is_refused_before_the_request(self):
        from apps.reader import ai_summary

        ai_budget.reserve(100)
        config = mock.Mock(usable=True, max_tokens=100)
        with mock.patch.object(ai_summary, "get_config", return_value=config), mock.patch.object(
            ai_summary, "_call_model_impl"
        ) as impl:
            with self.assertRaises(ai_summary.AISummaryError) as caught:
                ai_summary.call_model("hello")
        self.assertEqual(caught.exception.code, 429)
        impl.assert_not_called()


    @override_settings(AI_DAILY_TOKEN_BUDGET=1000)
    def test_provider_usage_settles_the_real_amount(self):
        from apps.reader import ai_summary

        def impl(*args, **kwargs):
            ai_summary._set_last_usage(17)
            return "ok"

        config = mock.Mock(usable=True, max_tokens=100)
        with mock.patch.object(ai_summary, "get_config", return_value=config), mock.patch.object(
            ai_summary, "_call_model_impl", side_effect=impl
        ):
            self.assertEqual(ai_summary.call_model("hello"), "ok")
        self.assertEqual(ai_budget.usage_snapshot()["day"], 17)

    @override_settings(AI_DAILY_TOKEN_BUDGET=1000)
    def test_timeout_keeps_the_reservation_as_unknown(self):
        from apps.reader import ai_summary

        config = mock.Mock(usable=True, max_tokens=100)
        with mock.patch.object(ai_summary, "get_config", return_value=config), mock.patch.object(
            ai_summary, "_call_model_impl", side_effect=RuntimeError("connection reset")
        ):
            with self.assertRaises(RuntimeError):
                ai_summary.call_model("hello")
        snapshot = ai_budget.usage_snapshot()
        self.assertGreater(snapshot["day"], 0)
        self.assertGreater(snapshot["unknown"], 0)

    @override_settings(AI_DAILY_TOKEN_BUDGET=100)
    def test_a_broken_counter_refuses_to_spend(self):
        from apps.reader import ai_summary

        config = mock.Mock(usable=True, max_tokens=100)
        with mock.patch.object(ai_summary, "get_config", return_value=config), mock.patch.object(
            ai_budget, "_client", side_effect=RuntimeError("redis down")
        ):
            with self.assertRaises(ai_summary.AISummaryError) as caught:
                ai_summary.call_model("hello")
        self.assertEqual(caught.exception.code, 503)

    @override_settings(AI_DAILY_TOKEN_BUDGET=100)
    def test_a_saved_row_overrides_the_environment(self):
        from apps.reader.models import AISettings

        AISettings.objects.create(daily_token_budget=5, monthly_token_budget=0)
        self.assertEqual(ai_budget.limits()[0], 5)

    @override_settings(AI_DAILY_TOKEN_BUDGET=100, AI_MONTHLY_TOKEN_BUDGET=0)
    def test_fifty_concurrent_reservations_do_not_overspend(self):
        from django.db import connections

        keys = _keys()
        client = ai_budget._client()
        client.delete(*keys)

        def attempt(_index):
            return ai_budget.reserve(10)

        try:
            with ThreadPoolExecutor(max_workers=50) as pool:
                results = list(pool.map(attempt, range(50)))
        finally:
            connections.close_all()
            client.delete(*keys)

        granted = [result for result in results if result]
        self.assertEqual(len(granted), 10)
        self.assertEqual(sum(granted), 100)


class AutomaticCategoryPropagationTests(TestCase):
    def test_chunk_worker_inherits_scheduled_category(self):
        seen = []

        def fake_call_model(*args, **kwargs):
            seen.append(ai_budget.current_category())
            return "note"

        with mock.patch("apps.reader.ai_summary.call_model", side_effect=fake_call_model):
            with mock.patch("django.core.cache.cache.get", return_value=None):
                with mock.patch("django.core.cache.cache.set"):
                    note = ai_summary._chunk_note(
                        {"title": "Source", "feed_id": 1, "stories": []},
                        0,
                        1,
                        "24h",
                        "test:chunk",
                        True,
                        "scheduled",
                    )

        self.assertEqual(note, "note")
        self.assertEqual(seen, ["scheduled"])

    def test_chunk_worker_inherits_attempt_job(self):
        seen = []

        def fake_call_model(*args, **kwargs):
            seen.append(ai_summary._ATTEMPT_JOB.get())
            return "note"

        token = ai_summary.set_attempt_job("digest-77")
        try:
            with mock.patch("apps.reader.ai_summary.call_model", side_effect=fake_call_model):
                with mock.patch("django.core.cache.cache.get", return_value=None):
                    with mock.patch("django.core.cache.cache.set"):
                        with ThreadPoolExecutor(max_workers=1) as pool:
                            note = pool.submit(
                                ai_summary._chunk_note,
                                {"title": "Source", "feed_id": 1, "stories": []},
                                0,
                                1,
                                "24h",
                                "test:chunk",
                                True,
                                "scheduled",
                                ai_summary._ATTEMPT_JOB.get(),
                            ).result()
        finally:
            ai_summary.reset_attempt_job(token)

        self.assertEqual(note, "note")
        self.assertEqual(seen, ["digest-77"])
