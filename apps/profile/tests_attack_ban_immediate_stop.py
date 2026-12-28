"""In-process regression tests for immediate dry-run stop enforcement.

These tests use a synthetic source-attribution double and detector-return
double. They never send an attack payload, real client address, forged proxy
header, or external traffic. FakeDetector.ban_ip returns a synthetic 600s
duration only; it does not prove the real Redis ban ladder or TTL behavior.
A separate real isolated Redis case is marked NOT_RUN and excluded from the
targeted CI.
"""

import json
from types import SimpleNamespace
from unittest import mock

from django.http import HttpResponse
from django.test import RequestFactory, SimpleTestCase, override_settings

from apps.profile import middleware as middleware_module
from apps.profile.middleware import AttackBanMiddleware


class FakeClock:
    def __init__(self, now=1000.0):
        self.now = now

    def advance(self, seconds):
        self.now += seconds


class FakeDetector:
    """Synthetic detector double; no real Redis, payload or network."""

    def __init__(
        self,
        clock,
        *,
        banned_until=None,
        ban_ttl=None,
        strikes=0,
        attack=None,
        exception=None,
    ):
        self.clock = clock
        self.banned_until = banned_until
        self.ban_ttl = ban_ttl
        self.strikes = strikes
        self.attack = attack
        self.exception = exception
        self.get_ip_calls = 0
        self.is_banned_calls = 0
        self.check_calls = 0
        self.ban_calls = []

    def get_ip(self, request):
        self.get_ip_calls += 1
        return "synthetic-source-attribution"

    def is_banned(self, ip):
        self.is_banned_calls += 1
        return self.banned_until is not None and self.clock.now < self.banned_until

    def check_request(self, request):
        self.check_calls += 1
        if self.exception is not None:
            raise self.exception
        if self.attack is None:
            return (None, None)
        return self.attack

    def ban_ip(self, ip, attack_type, payload_sample, request):
        # Synthetic duration only; this double does not prove Redis TTL ladder.
        self.ban_calls.append((ip, attack_type, payload_sample, request))
        self.banned_until = self.clock.now + 600
        self.ban_ttl = 600
        self.strikes += 1
        return 600

    def snapshot(self):
        return {
            "banned_until": self.banned_until,
            "ban_ttl": self.ban_ttl,
            "strikes": self.strikes,
            "ban_calls": list(self.ban_calls),
        }


class CountingSettings:
    DEBUG = False

    def __init__(self, dry_run, *, test_debug=False):
        self._dry_run = dry_run
        self.TEST_DEBUG = test_debug
        self.dry_run_reads = 0

    @property
    def ATTACK_BAN_DRY_RUN(self):
        self.dry_run_reads += 1
        return self._dry_run


class AttackBanImmediateStopTests(SimpleTestCase):
    def setUp(self):
        self.factory = RequestFactory()
        self.clock = FakeClock()
        self.downstream_calls = []
        self.downstream_responses = []
        self.middleware = AttackBanMiddleware(self.get_response)

    def get_response(self, request):
        self.downstream_calls.append(request.path)
        response = HttpResponse("downstream-body", status=200)
        response["X-Downstream"] = "kept"
        self.downstream_responses.append(response)
        return response

    def request(self, path="/reader/"):
        return self.factory.get(path)

    def call(self, detector, request=None):
        self.middleware._detector = detector
        request = request or self.request()
        with mock.patch.object(middleware_module, "is_bannable_ip", return_value=True), \
                mock.patch.object(middleware_module.logging, "user") as log_user, \
                mock.patch.object(middleware_module.logging, "debug") as log_debug:
            response = self.middleware(request)
        return response, log_user, log_debug

    def assert_downstream_response(self, response):
        self.assertTrue(self.downstream_responses)
        self.assertIs(response, self.downstream_responses[-1])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b"downstream-body")
        self.assertEqual(response["X-Downstream"], "kept")

    def assert_forbidden_403(self, response):
        self.assertEqual(self.downstream_calls, [])
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response["Content-Type"], "text/json")
        self.assertEqual(
            json.loads(response.content),
            {"error": "Forbidden", "code": -1},
        )

    @override_settings(ATTACK_BAN_DRY_RUN=True, TEST_DEBUG=False)
    def test_dry_run_ignores_unexpired_ban_and_preserves_records(self):
        detector = FakeDetector(
            self.clock,
            banned_until=self.clock.now + 30,
            ban_ttl=30,
            strikes=2,
        )
        before = detector.snapshot()

        response, log_user, log_debug = self.call(detector)

        self.assert_downstream_response(response)
        self.assertEqual(self.downstream_calls, ["/reader/"])
        self.assertEqual(detector.get_ip_calls, 1)
        self.assertEqual(detector.is_banned_calls, 0)
        self.assertEqual(detector.check_calls, 1)
        self.assertEqual(detector.ban_calls, [])
        self.assertEqual(detector.snapshot(), before)
        log_user.assert_not_called()
        log_debug.assert_not_called()

    @override_settings(ATTACK_BAN_DRY_RUN=True, TEST_DEBUG=False)
    def test_dry_run_normal_request_passes_downstream_without_exception(self):
        detector = FakeDetector(self.clock, strikes=1)
        before = detector.snapshot()

        response, log_user, log_debug = self.call(detector)

        self.assert_downstream_response(response)
        self.assertEqual(self.downstream_calls, ["/reader/"])
        self.assertEqual(detector.is_banned_calls, 0)
        self.assertEqual(detector.check_calls, 1)
        self.assertEqual(detector.ban_calls, [])
        self.assertEqual(detector.snapshot(), before)
        log_user.assert_not_called()
        log_debug.assert_not_called()

    @override_settings(ATTACK_BAN_DRY_RUN=False, TEST_DEBUG=False)
    def test_explicit_detector_exception_passes_downstream_once(self):
        detector = FakeDetector(
            self.clock,
            exception=RuntimeError("synthetic detector failure"),
        )

        response, log_user, log_debug = self.call(detector)

        self.assert_downstream_response(response)
        self.assertEqual(self.downstream_calls, ["/reader/"])
        self.assertEqual(detector.is_banned_calls, 1)
        self.assertEqual(detector.check_calls, 1)
        self.assertEqual(detector.ban_calls, [])
        log_user.assert_not_called()
        log_debug.assert_called_once()
        self.assertIn("Attack detection error", str(log_debug.call_args))

    @override_settings(ATTACK_BAN_DRY_RUN=False, TEST_DEBUG=False)
    def test_enabled_enforces_existing_ban_without_detection_or_new_strike(self):
        detector = FakeDetector(
            self.clock,
            banned_until=self.clock.now + 30,
            ban_ttl=30,
            strikes=2,
            attack=("synthetic-attack", "synthetic-sample"),
        )
        before = detector.snapshot()

        response, log_user, log_debug = self.call(detector)

        self.assert_forbidden_403(response)
        self.assertEqual(detector.is_banned_calls, 1)
        self.assertEqual(detector.check_calls, 0)
        self.assertEqual(detector.ban_calls, [])
        self.assertEqual(detector.snapshot(), before)
        self.assertTrue(any("BLOCKED" in str(call) for call in log_user.call_args_list))
        log_debug.assert_not_called()

    def test_enabled_attack_hit_reads_setting_once_returns_403_and_ban_args(self):
        fake_settings = CountingSettings(False)
        detector = FakeDetector(
            self.clock,
            strikes=1,
            attack=("synthetic-attack", "synthetic-sample"),
        )
        request = self.request()
        self.middleware._detector = detector
        with mock.patch.object(middleware_module, "settings", fake_settings), \
                mock.patch.object(middleware_module, "is_bannable_ip", return_value=True), \
                mock.patch.object(middleware_module.logging, "user") as log_user, \
                mock.patch.object(middleware_module.logging, "debug") as log_debug:
            response = self.middleware(request)

        self.assert_forbidden_403(response)
        self.assertEqual(fake_settings.dry_run_reads, 1)
        self.assertEqual(detector.is_banned_calls, 1)
        self.assertEqual(detector.check_calls, 1)
        self.assertEqual(
            detector.ban_calls,
            [(
                "synthetic-source-attribution",
                "synthetic-attack",
                "synthetic-sample",
                request,
            )],
        )
        self.assertEqual(detector.strikes, 2)
        self.assertEqual(detector.ban_ttl, 600)
        self.assertTrue(
            any(
                "ATTACK ~BT~FR" in str(call) and "banned_for=600s" in str(call)
                for call in log_user.call_args_list
            )
        )
        log_debug.assert_not_called()

    def test_dry_run_attack_hit_reads_setting_once_passes_downstream_and_logs(self):
        fake_settings = CountingSettings(True)
        detector = FakeDetector(
            self.clock,
            strikes=2,
            attack=("synthetic-attack", "synthetic-sample"),
        )
        before = detector.snapshot()
        self.middleware._detector = detector
        with mock.patch.object(middleware_module, "settings", fake_settings), \
                mock.patch.object(middleware_module, "is_bannable_ip", return_value=True), \
                mock.patch.object(middleware_module.logging, "user") as log_user, \
                mock.patch.object(middleware_module.logging, "debug") as log_debug:
            response = self.middleware(self.request())

        self.assert_downstream_response(response)
        self.assertEqual(self.downstream_calls, ["/reader/"])
        self.assertEqual(fake_settings.dry_run_reads, 1)
        self.assertEqual(detector.is_banned_calls, 0)
        self.assertEqual(detector.check_calls, 1)
        self.assertEqual(detector.ban_calls, [])
        self.assertEqual(detector.snapshot(), before)
        self.assertTrue(
            any("ATTACK (dry run)" in str(call) for call in log_user.call_args_list)
        )
        self.assertFalse(
            any("BLOCKED" in str(call) for call in log_user.call_args_list)
        )
        log_debug.assert_not_called()

    def test_dry_run_then_reenable_and_natural_expiry_preserve_strike(self):
        detector = FakeDetector(
            self.clock,
            banned_until=self.clock.now + 30,
            ban_ttl=30,
            strikes=3,
        )
        before = detector.snapshot()
        self.middleware._detector = detector

        with override_settings(ATTACK_BAN_DRY_RUN=True, TEST_DEBUG=False):
            with mock.patch.object(middleware_module, "is_bannable_ip", return_value=True), \
                    mock.patch.object(middleware_module.logging, "user"), \
                    mock.patch.object(middleware_module.logging, "debug"):
                dry_response = self.middleware(self.request())
        self.assert_downstream_response(dry_response)
        self.assertEqual(detector.is_banned_calls, 0)
        self.assertEqual(detector.snapshot(), before)

        with override_settings(ATTACK_BAN_DRY_RUN=False, TEST_DEBUG=False):
            with mock.patch.object(middleware_module, "is_bannable_ip", return_value=True), \
                    mock.patch.object(middleware_module.logging, "user"), \
                    mock.patch.object(middleware_module.logging, "debug"):
                enabled_response = self.middleware(self.request())
        self.assertEqual(enabled_response.status_code, 403)
        self.assertEqual(detector.is_banned_calls, 1)
        self.assertEqual(detector.snapshot(), before)

        self.clock.advance(31)
        with override_settings(ATTACK_BAN_DRY_RUN=False, TEST_DEBUG=False):
            with mock.patch.object(middleware_module, "is_bannable_ip", return_value=True), \
                    mock.patch.object(middleware_module.logging, "user"), \
                    mock.patch.object(middleware_module.logging, "debug"):
                expired_response = self.middleware(self.request())
        self.assert_downstream_response(expired_response)
        self.assertEqual(detector.is_banned_calls, 2)
        self.assertEqual(detector.strikes, before["strikes"])
        self.assertEqual(detector.ban_calls, [])

    def test_skip_nonbannable_and_authenticated_paths_do_not_call_detector_or_read_setting(self):
        fake_settings = CountingSettings(True)
        detector = FakeDetector(self.clock)
        self.middleware._detector = detector
        with mock.patch.object(middleware_module, "settings", fake_settings), \
                mock.patch.object(middleware_module, "is_bannable_ip", return_value=False), \
                mock.patch.object(middleware_module.logging, "user") as log_user, \
                mock.patch.object(middleware_module.logging, "debug") as log_debug:
            skip_response = self.middleware(self.request("/haproxy"))
            self.assertEqual(detector.get_ip_calls, 0)
            self.assertEqual(detector.is_banned_calls, 0)
            self.assertEqual(detector.check_calls, 0)
            self.assertEqual(detector.ban_calls, [])
            nonbannable_response = self.middleware(self.request("/reader/"))
            self.assertEqual(detector.get_ip_calls, 1)
            self.assertEqual(detector.is_banned_calls, 0)
            self.assertEqual(detector.check_calls, 0)
            self.assertEqual(detector.ban_calls, [])
            auth_request = self.request()
            auth_request.user = SimpleNamespace(is_authenticated=True)
            auth_response = self.middleware(auth_request)
        self.assertEqual(skip_response.status_code, 200)
        self.assertEqual(nonbannable_response.status_code, 200)
        self.assertEqual(auth_response.status_code, 200)
        self.assertEqual(detector.get_ip_calls, 1)
        self.assertEqual(detector.is_banned_calls, 0)
        self.assertEqual(detector.check_calls, 0)
        self.assertEqual(detector.ban_calls, [])
        self.assertEqual(fake_settings.dry_run_reads, 0)
        log_user.assert_not_called()
        log_debug.assert_not_called()

    def test_test_debug_skips_detection_and_ban_calls(self):
        fake_settings = CountingSettings(True, test_debug=True)
        detector = FakeDetector(
            self.clock,
            banned_until=self.clock.now + 30,
            ban_ttl=30,
            strikes=2,
            attack=("synthetic-attack", "synthetic-sample"),
        )
        self.middleware._detector = detector
        with mock.patch.object(middleware_module, "settings", fake_settings), \
                mock.patch.object(middleware_module, "is_bannable_ip", return_value=True), \
                mock.patch.object(middleware_module.logging, "user") as log_user, \
                mock.patch.object(middleware_module.logging, "debug") as log_debug:
            response = self.middleware(self.request())

        self.assert_downstream_response(response)
        self.assertEqual(self.downstream_calls, ["/reader/"])
        self.assertEqual(detector.get_ip_calls, 0)
        self.assertEqual(detector.is_banned_calls, 0)
        self.assertEqual(detector.check_calls, 0)
        self.assertEqual(detector.ban_calls, [])
        self.assertEqual(fake_settings.dry_run_reads, 0)
        log_user.assert_not_called()
        log_debug.assert_not_called()

    def test_effective_setting_is_read_once_after_address_check(self):
        for dry_run in (True, False):
            with self.subTest(dry_run=dry_run):
                fake_settings = CountingSettings(dry_run)
                detector = FakeDetector(self.clock)
                self.middleware._detector = detector
                with mock.patch.object(middleware_module, "settings", fake_settings), \
                        mock.patch.object(middleware_module, "is_bannable_ip", return_value=True), \
                        mock.patch.object(middleware_module.logging, "user"), \
                        mock.patch.object(middleware_module.logging, "debug"):
                    response = self.middleware(self.request())
                self.assertEqual(response.status_code, 200)
                self.assertEqual(fake_settings.dry_run_reads, 1)
