"""R02-G: budget and concurrency gates are atomic under contention."""

import datetime
from concurrent.futures import ThreadPoolExecutor
from unittest import mock

from django.test import TestCase, override_settings

from apps.reader import ai_budget


def _keys():
    now = datetime.datetime.utcnow()
    return (
        "ai:budget:day:%s" % now.strftime("%Y%m%d"),
        "ai:budget:month:%s" % now.strftime("%Y%m"),
    )


class BudgetTests(TestCase):
    def setUp(self):
        day, month = _keys()
        client = ai_budget._client()
        client.delete(day, month, "ai:concurrent", "ai:budget:unknown")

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

    @override_settings(AI_MAX_CONCURRENT=2)
    def test_concurrency_slots(self):
        self.assertTrue(ai_budget.acquire_slot())
        self.assertTrue(ai_budget.acquire_slot())
        self.assertFalse(ai_budget.acquire_slot())
        ai_budget.release_slot()
        self.assertTrue(ai_budget.acquire_slot())

    def test_a_database_only_slot_limit_is_released(self):
        from types import SimpleNamespace

        # The settings row can lower the limit to 2 while the environment keeps
        # AI_MAX_CONCURRENT=0. Release must use the same limit as acquire.
        with mock.patch.object(
            ai_budget, "_row", return_value=SimpleNamespace(max_concurrent=1)
        ):
            self.assertTrue(ai_budget.acquire_slot())
            self.assertFalse(ai_budget.acquire_slot())
            ai_budget.release_slot()
            self.assertTrue(ai_budget.release_slot() is None)
            self.assertTrue(ai_budget.acquire_slot())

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
