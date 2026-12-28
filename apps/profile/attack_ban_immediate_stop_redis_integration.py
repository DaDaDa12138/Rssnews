"""Real isolated Redis regression tests for immediate dry-run stop enforcement.

These tests run only against the dedicated one-shot Redis 7+ Unix socket
injected by the isolated CI process (RC1_TEST_REDIS_SOCKET /
RC1_TEST_REDIS_DIR). They never use default or shared Redis pools, TCP,
persistence, PostgreSQL, external network, real traffic, forged forwarding
headers, user profiles, or attack payloads. All records and detector results
are synthetic.

Boundary: these tests preload synthetic Redis records and assert ban_ip is
never called; they do not prove the real ban_ip() write path or TTL ladder.
"""

import json
import os
import stat
import time
from unittest import mock

import redis
from django.http import HttpResponse
from django.test import RequestFactory, SimpleTestCase, override_settings

from apps.profile import middleware as middleware_module
from apps.profile.middleware import AttackBanMiddleware
from utils.ip_rate_tracker import AttackDetector

SYNTHETIC_IPS = {
    "enabled": "203.0.113.11",
    "dry_run_normal": "203.0.113.12",
    "dry_run_attack": "203.0.113.13",
    "reenable": "203.0.113.14",
    "expiry": "203.0.113.15",
}


class AttackBanImmediateStopRedisIntegrationTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        socket_path = os.environ.get("RC1_TEST_REDIS_SOCKET", "")
        redis_dir = os.environ.get("RC1_TEST_REDIS_DIR", "")
        if not socket_path or not os.path.isabs(socket_path):
            raise AssertionError("RC1_TEST_REDIS_SOCKET must be an absolute Unix socket path")
        if len(socket_path.encode("utf-8")) > 107:
            raise AssertionError("RC1_TEST_REDIS_SOCKET exceeds Linux Unix socket path limit")
        if not redis_dir or not os.path.isdir(redis_dir):
            raise AssertionError("RC1_TEST_REDIS_DIR must be an existing private directory")
        redis_dir = os.path.abspath(redis_dir)
        if os.path.dirname(os.path.abspath(socket_path)) != redis_dir:
            raise AssertionError("Redis socket must live inside RC1_TEST_REDIS_DIR")
        dir_stat = os.stat(redis_dir)
        if stat.S_IMODE(dir_stat.st_mode) != 0o700 or dir_stat.st_uid != os.getuid():
            raise AssertionError("private Redis directory must be owned by the test user with mode 700")
        if not os.path.exists(socket_path) or not stat.S_ISSOCK(os.stat(socket_path).st_mode):
            raise AssertionError("dedicated Redis Unix socket is missing")
        sock_stat = os.stat(socket_path)
        if stat.S_IMODE(sock_stat.st_mode) != 0o700 or sock_stat.st_uid != os.getuid():
            raise AssertionError("dedicated Redis socket must be owned by the test user with mode 700")

        redis_client = redis.Redis(
            unix_socket_path=socket_path,
            db=0,
            decode_responses=True,
            socket_timeout=2.0,
            socket_connect_timeout=2.0,
        )
        connection_kwargs = redis_client.connection_pool.connection_kwargs
        if socket_path not in {str(value) for value in connection_kwargs.values()}:
            raise AssertionError("explicit Unix socket was not passed to the Redis client")
        if redis_client.ping() is not True:
            raise AssertionError("dedicated Redis PING failed")
        server_info = redis_client.info("server")
        redis_version = str(server_info.get("redis_version", ""))
        try:
            redis_major = int(redis_version.split(".")[0])
        except (TypeError, ValueError):
            redis_major = 0
        if redis_major < 7:
            raise AssertionError("dedicated Redis 7+ is required, got %r" % redis_version)
        if int(server_info.get("tcp_port", -1)) != 0:
            raise AssertionError("dedicated Redis must disable TCP (tcp_port must be 0)")
        if str(redis_client.config_get("port").get("port")) != "0":
            raise AssertionError("dedicated Redis CONFIG port must be 0")
        if redis_client.config_get("save").get("save") != "":
            raise AssertionError("dedicated Redis must disable RDB save")
        if redis_client.config_get("appendonly").get("appendonly") != "no":
            raise AssertionError("dedicated Redis must disable appendonly")
        configured_dir = redis_client.config_get("dir").get("dir")
        if os.path.realpath(str(configured_dir)) != os.path.realpath(redis_dir):
            raise AssertionError("dedicated Redis dir must equal RC1_TEST_REDIS_DIR")
        if redis_client.dbsize() != 0:
            raise AssertionError("dedicated Redis must start empty")

        cls.redis_client = redis_client
        cls.socket_path = socket_path
        cls.redis_dir = redis_dir
        cls.redis_version = redis_version

    @classmethod
    def tearDownClass(cls):
        cls.redis_client.connection_pool.disconnect()
        super().tearDownClass()

    def setUp(self):
        super().setUp()
        self.factory = RequestFactory()
        self.downstream_calls = []
        self.downstream_responses = []
        self.detector = AttackDetector()
        self.detector._redis = self.redis_client
        self.assertIs(self.detector._redis, self.redis_client)
        self.middleware = AttackBanMiddleware(self.get_response)
        self.middleware._detector = self.detector
        self.ip = None
        self.ban_key = None
        self.strike_key = None
        self.log_key = None

    def tearDown(self):
        if self.ip:
            self.redis_client.delete(
                "atk:ban:%s" % self.ip,
                "atk:strikes:%s" % self.ip,
                "atk:log:%s" % self.ip,
            )
        self.assertEqual(self.redis_client.dbsize(), 0)
        super().tearDown()

    def get_response(self, request):
        self.downstream_calls.append(request.path)
        response = HttpResponse("downstream-body", status=200)
        response["X-Downstream"] = "kept"
        self.downstream_responses.append(response)
        return response

    def preload_records(
        self,
        ip,
        *,
        ban_expiry_ms=None,
        strike_expiry_ms=None,
        log_expiry_ms=None,
        strikes=2,
    ):
        self.ip = ip
        now_ms = int(time.time() * 1000)
        if ban_expiry_ms is None:
            ban_expiry_ms = now_ms + 120000
        if strike_expiry_ms is None:
            strike_expiry_ms = now_ms + 600000
        if log_expiry_ms is None:
            log_expiry_ms = now_ms + 600000
        self.ban_key = "atk:ban:%s" % ip
        self.strike_key = "atk:strikes:%s" % ip
        self.log_key = "atk:log:%s" % ip
        self.redis_client.set(self.ban_key, "1")
        self.redis_client.pexpireat(self.ban_key, ban_expiry_ms)
        self.redis_client.set(self.strike_key, str(strikes))
        self.redis_client.pexpireat(self.strike_key, strike_expiry_ms)
        self.redis_client.hset(
            self.log_key,
            mapping={
                "attack_type": "synthetic-attack",
                "payload_sample": "synthetic-sample",
                "path": "/reader/",
                "user_agent": "synthetic-agent",
                "banned_at": "1767225600",
                "strikes": str(strikes),
                "ban_seconds": "600",
            },
        )
        self.redis_client.pexpireat(self.log_key, log_expiry_ms)

    def snapshot(self):
        keys = sorted(self.redis_client.keys("atk:*"))
        values = {}
        for key in keys:
            key_type = self.redis_client.type(key)
            if key_type == "string":
                values[key] = self.redis_client.get(key)
            elif key_type == "hash":
                values[key] = self.redis_client.hgetall(key)
            else:
                values[key] = {"type": key_type}
        return {
            "keys": keys,
            "dbsize": self.redis_client.dbsize(),
            "values": values,
            "expiries": {key: self.redis_client.pexpiretime(key) for key in keys},
        }

    def call_middleware(self, *, dry_run, check_request_result, expect_get=None):
        request = self.factory.get("/reader/", REMOTE_ADDR=self.ip)
        observed = {}
        original_get = self.redis_client.get

        def recording_get(key):
            value = original_get(key)
            observed.setdefault("calls", []).append((key, value))
            return value

        with mock.patch.object(self.redis_client, "get", side_effect=recording_get), \
                mock.patch.object(middleware_module, "is_bannable_ip", return_value=True), \
                mock.patch.object(middleware_module.logging, "user") as log_user, \
                mock.patch.object(middleware_module.logging, "debug") as log_debug, \
                mock.patch(
                    "utils.ip_rate_tracker.redis.Redis",
                    side_effect=AssertionError("default/shared Redis pool must not be used"),
                ), \
                override_settings(ATTACK_BAN_DRY_RUN=dry_run, TEST_DEBUG=False), \
                mock.patch.object(
                    self.detector, "is_banned", wraps=self.detector.is_banned
                ) as is_banned_spy, \
                mock.patch.object(
                    self.detector, "check_request", return_value=check_request_result
                ) as check_spy, \
                mock.patch.object(
                    self.detector, "ban_ip", wraps=self.detector.ban_ip
                ) as ban_spy:
            response = self.middleware(request)
        if expect_get is not None:
            expected_key, expected_value = expect_get
            self.assertIn((expected_key, expected_value), observed.get("calls", []))
        return response, log_user, log_debug, is_banned_spy, check_spy, ban_spy

    def assert_is_banned_actual_read(self, ip, expected):
        observed = {}
        original_get = self.redis_client.get

        def recording_get(key):
            value = original_get(key)
            observed["key"] = key
            observed["value"] = value
            return value

        with mock.patch.object(self.redis_client, "get", side_effect=recording_get):
            result = self.detector.is_banned(ip)
        self.assertEqual(result, expected)
        self.assertEqual(observed.get("key"), "atk:ban:%s" % ip)
        self.assertEqual(observed.get("value"), "1" if expected else None)
        return result

    def assert_downstream_response(self, response):
        self.assertTrue(self.downstream_responses)
        self.assertIs(response, self.downstream_responses[-1])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b"downstream-body")
        self.assertEqual(response["X-Downstream"], "kept")

    def assert_forbidden_403(self, response):
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response["Content-Type"], "text/json")
        self.assertEqual(json.loads(response.content), {"error": "Forbidden", "code": -1})

    def test_enabled_enforces_existing_ban_and_preserves_records(self):
        self.preload_records(SYNTHETIC_IPS["enabled"])
        self.assert_is_banned_actual_read(self.ip, True)
        before = self.snapshot()
        response, log_user, log_debug, is_banned_spy, check_spy, ban_spy = self.call_middleware(
            dry_run=False,
            check_request_result=("synthetic-attack", "synthetic-sample"),
            expect_get=(self.ban_key, "1"),
        )
        self.assert_forbidden_403(response)
        self.assertEqual(self.downstream_calls, [])
        self.assertEqual(is_banned_spy.call_count, 1)
        self.assertEqual(check_spy.call_count, 0)
        self.assertEqual(ban_spy.call_count, 0)
        self.assertTrue(any("BLOCKED" in str(call) for call in log_user.call_args_list))
        log_debug.assert_not_called()
        self.assertEqual(self.snapshot(), before)

    def test_dry_run_normal_request_ignores_existing_ban_and_preserves_records(self):
        self.preload_records(SYNTHETIC_IPS["dry_run_normal"])
        self.assert_is_banned_actual_read(self.ip, True)
        before = self.snapshot()
        response, log_user, log_debug, is_banned_spy, check_spy, ban_spy = self.call_middleware(
            dry_run=True,
            check_request_result=(None, None),
        )
        self.assert_downstream_response(response)
        self.assertEqual(self.downstream_calls, ["/reader/"])
        self.assertEqual(is_banned_spy.call_count, 0)
        self.assertEqual(check_spy.call_count, 1)
        self.assertEqual(ban_spy.call_count, 0)
        log_user.assert_not_called()
        log_debug.assert_not_called()
        self.assertEqual(self.snapshot(), before)

    def test_dry_run_synthetic_detection_result_preserves_records(self):
        self.preload_records(SYNTHETIC_IPS["dry_run_attack"])
        self.assert_is_banned_actual_read(self.ip, True)
        before = self.snapshot()
        response, log_user, log_debug, is_banned_spy, check_spy, ban_spy = self.call_middleware(
            dry_run=True,
            check_request_result=("synthetic-attack", "synthetic-sample"),
        )
        self.assert_downstream_response(response)
        self.assertEqual(self.downstream_calls, ["/reader/"])
        self.assertEqual(is_banned_spy.call_count, 0)
        self.assertEqual(check_spy.call_count, 1)
        self.assertEqual(ban_spy.call_count, 0)
        self.assertTrue(any("ATTACK (dry run)" in str(call) for call in log_user.call_args_list))
        self.assertFalse(any("BLOCKED" in str(call) for call in log_user.call_args_list))
        log_debug.assert_not_called()
        self.assertEqual(self.snapshot(), before)

    def test_reenable_enforces_unexpired_ban_and_preserves_records(self):
        self.preload_records(SYNTHETIC_IPS["reenable"])
        self.assert_is_banned_actual_read(self.ip, True)
        before = self.snapshot()
        dry_response, log_user, log_debug, is_banned_spy, check_spy, ban_spy = self.call_middleware(
            dry_run=True,
            check_request_result=("synthetic-attack", "synthetic-sample"),
        )
        self.assert_downstream_response(dry_response)
        self.assertEqual(is_banned_spy.call_count, 0)
        self.assertEqual(check_spy.call_count, 1)
        self.assertEqual(ban_spy.call_count, 0)
        log_debug.assert_not_called()
        self.assertEqual(self.snapshot(), before)

        enabled_response, log_user2, log_debug2, is_banned_spy2, check_spy2, ban_spy2 = self.call_middleware(
            dry_run=False,
            check_request_result=("synthetic-attack", "synthetic-sample"),
            expect_get=(self.ban_key, "1"),
        )
        self.assert_forbidden_403(enabled_response)
        self.assertEqual(is_banned_spy2.call_count, 1)
        self.assertEqual(check_spy2.call_count, 0)
        self.assertEqual(ban_spy2.call_count, 0)
        self.assertTrue(any("BLOCKED" in str(call) for call in log_user2.call_args_list))
        log_debug2.assert_not_called()
        self.assertEqual(self.snapshot(), before)

    def test_natural_expiry_allows_request_and_preserves_strikes_and_log(self):
        now_ms = int(time.time() * 1000)
        self.preload_records(
            SYNTHETIC_IPS["expiry"],
            ban_expiry_ms=now_ms + 2500,
            strike_expiry_ms=now_ms + 600000,
            log_expiry_ms=now_ms + 600000,
        )
        before = self.snapshot()
        self.assertIn(self.ban_key, before["keys"])
        self.assert_is_banned_actual_read(self.ip, True)
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline and self.redis_client.exists(self.ban_key):
            time.sleep(0.1)
        self.assertFalse(self.redis_client.exists(self.ban_key), "synthetic ban marker did not expire naturally")
        self.assertIsNone(self.redis_client.get(self.ban_key))
        self.assert_is_banned_actual_read(self.ip, False)
        after_expiry = self.snapshot()
        expected_keys = sorted([self.strike_key, self.log_key])
        self.assertEqual(after_expiry["keys"], expected_keys)
        self.assertEqual(after_expiry["dbsize"], 2)
        self.assertEqual(
            after_expiry["values"],
            {key: value for key, value in before["values"].items() if key != self.ban_key},
        )
        self.assertEqual(
            after_expiry["expiries"],
            {key: value for key, value in before["expiries"].items() if key != self.ban_key},
        )
        self.assertEqual(self.redis_client.get(self.strike_key), "2")
        response, log_user, log_debug, is_banned_spy, check_spy, ban_spy = self.call_middleware(
            dry_run=False,
            check_request_result=(None, None),
            expect_get=(self.ban_key, None),
        )
        self.assert_downstream_response(response)
        self.assertEqual(self.downstream_calls, ["/reader/"])
        self.assertEqual(is_banned_spy.call_count, 1)
        self.assertEqual(check_spy.call_count, 1)
        self.assertEqual(ban_spy.call_count, 0)
        log_debug.assert_not_called()
        self.assertEqual(self.snapshot(), after_expiry)
