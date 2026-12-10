"""The AI endpoint window: read, save, mask, permission, and the test call."""

from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase, override_settings

from apps.reader import ai_summary
from apps.reader.models import AISettings

BROWSER_UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)


class AISettingsViewTests(TestCase):
    def setUp(self):
        self.staff = User.objects.create_user("owner", "owner@example.com", "x", is_staff=True)
        self.plain = User.objects.create_user("reader", "reader@example.com", "x")
        self.client.defaults["HTTP_USER_AGENT"] = BROWSER_UA
        ai_summary.forget_config()

    def tearDown(self):
        ai_summary.forget_config()

    def post(self, payload, user=None):
        self.client.force_login(user or self.staff)
        return self.client.post(
            "/reader/ai/config", data=payload, content_type="application/json"
        )

    @override_settings(AI_API_KEY="sk-ci-secret-not-for-real-use")
    def test_get_reports_environment_when_no_row_exists(self):
        self.client.force_login(self.staff)
        response = self.client.get("/reader/ai/config")
        body = response.json()
        self.assertEqual(body["code"], 1)
        self.assertEqual(body["config"]["source"], "environment")
        # The response never echoes the key, only a mask.
        self.assertNotEqual(body["config"]["api_key"], "sk-ci-secret-not-for-real-use")
        self.assertNotIn("sk-ci-secret-not-for-real-use", body["config"]["api_key"])

    def test_saving_writes_the_row_and_wins_over_the_environment(self):
        response = self.post({
            "enabled": True,
            "base_url": "https://api.example.com/v1",
            "api_key": "sk-test-1234567890",
            "model": "gpt-4o-mini",
            "timeout": 45,
            "max_tokens": 300,
            "max_input_chars": 5000,
        })
        body = response.json()
        self.assertEqual(body["code"], 1)
        self.assertEqual(body["config"]["source"], "settings")
        self.assertEqual(body["config"]["model"], "gpt-4o-mini")

        config = ai_summary.get_config()
        self.assertEqual(config.base_url, "https://api.example.com/v1")
        self.assertEqual(config.timeout, 45)
        self.assertTrue(config.usable)

    def test_the_key_is_only_ever_returned_masked(self):
        self.post({"enabled": True, "base_url": "https://api.example.com/v1",
                   "api_key": "sk-secret-abcdefgh", "model": "m"})
        body = self.client.get("/reader/ai/config").json()
        self.assertNotIn("sk-secret-abcdefgh", str(body))
        self.assertTrue(body["config"]["api_key_set"])
        self.assertIn("…", body["config"]["api_key"])

    def test_an_empty_key_field_keeps_the_stored_key(self):
        self.post({"enabled": True, "base_url": "https://api.example.com/v1",
                   "api_key": "sk-secret-abcdefgh", "model": "m"})
        self.post({"enabled": True, "base_url": "https://api.example.com/v2",
                   "api_key": "", "model": "m2"})
        row = AISettings.load()
        self.assertEqual(row.api_key, "sk-secret-abcdefgh")
        self.assertEqual(row.base_url, "https://api.example.com/v2")

    def test_clear_api_key_removes_it(self):
        self.post({"enabled": True, "base_url": "https://api.example.com/v1",
                   "api_key": "sk-secret-abcdefgh", "model": "m"})
        self.post({"enabled": True, "base_url": "https://api.example.com/v1",
                   "api_key": "", "clear_api_key": True, "model": "m"})
        self.assertEqual(AISettings.load().api_key, "")

    def test_a_base_url_without_a_scheme_is_rejected(self):
        body = self.post({"enabled": True, "base_url": "api.example.com/v1", "model": "m"}).json()
        self.assertEqual(body["code"], -1)
        self.assertIsNone(AISettings.load())

    def test_enabling_without_a_model_is_rejected(self):
        body = self.post({"enabled": True, "base_url": "https://api.example.com/v1", "model": ""}).json()
        self.assertEqual(body["code"], -1)

    def test_disabling_is_allowed_without_an_endpoint(self):
        body = self.post({"enabled": False, "base_url": "", "model": ""}).json()
        self.assertEqual(body["code"], 1)
        self.assertFalse(ai_summary.is_configured())

    def test_non_staff_cannot_read_or_write(self):
        self.client.force_login(self.plain)
        self.assertEqual(self.client.get("/reader/ai/config").json()["code"], -1)
        self.assertEqual(
            self.client.post("/reader/ai/config", data={}, content_type="application/json").json()["code"],
            -1,
        )
        self.assertIsNone(AISettings.load())

    def test_test_endpoint_reports_the_sample(self):
        self.post({"enabled": True, "base_url": "https://api.example.com/v1",
                   "api_key": "sk-secret-abcdefgh", "model": "m"})
        with mock.patch.object(ai_summary, "call_model", return_value="ok") as called:
            body = self.client.post("/reader/ai/test", data={}, content_type="application/json").json()
        self.assertEqual(body["code"], 1)
        self.assertEqual(body["sample"], "ok")
        self.assertTrue(called.called)

    def test_test_endpoint_surfaces_upstream_errors(self):
        self.post({"enabled": True, "base_url": "https://api.example.com/v1",
                   "api_key": "sk-secret-abcdefgh", "model": "m"})
        with mock.patch.object(
            ai_summary, "call_model", side_effect=ai_summary.AISummaryError(-1, "bad key")
        ):
            body = self.client.post("/reader/ai/test", data={}, content_type="application/json").json()
        self.assertEqual(body["code"], -1)
        self.assertEqual(body["message"], "bad key")
