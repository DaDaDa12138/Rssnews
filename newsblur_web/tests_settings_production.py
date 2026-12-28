"""Tests for the production settings profile.

newsblur_web/tests_settings_production.py

The profile refuses to start without a real SECRET_KEY and ALLOWED_HOSTS, and it
derives the cookie flags from the public URL, so those three decisions are what
the tests pin down.
"""

import importlib
import logging
import os
import pathlib
import re
import secrets
import subprocess
import sys
import tempfile
from unittest import mock

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase


class Test_Production_Settings(SimpleTestCase):
    def load(self, **env):
        with mock.patch.dict(os.environ, env):
            module = importlib.import_module("newsblur_web.settings_production")
            return importlib.reload(module)

    def test_debug_is_off_and_hosts_are_parsed(self):
        module = self.load(SECRET_KEY="x" * 50, ALLOWED_HOSTS="newsblur.example.com, 203.0.113.10")
        self.assertFalse(module.DEBUG)
        self.assertFalse(module.DEBUG_QUERIES)
        self.assertEqual(module.ALLOWED_HOSTS, ["newsblur.example.com", "203.0.113.10"])

    def test_https_url_turns_on_secure_cookies(self):
        module = self.load(
            SECRET_KEY="x" * 50,
            ALLOWED_HOSTS="newsblur.example.com",
            NEWSBLUR_URL="https://newsblur.example.com",
        )
        self.assertTrue(module.SESSION_COOKIE_SECURE)
        self.assertTrue(module.CSRF_COOKIE_SECURE)
        self.assertTrue(module.SECURE_SSL_REDIRECT)
        self.assertEqual(module.SECURE_PROXY_SSL_HEADER, ("HTTP_X_FORWARDED_PROTO", "https"))

    def test_http_url_keeps_cookies_usable(self):
        module = self.load(
            SECRET_KEY="x" * 50,
            ALLOWED_HOSTS="203.0.113.10",
            NEWSBLUR_URL="http://203.0.113.10:8080",
        )
        self.assertFalse(module.SESSION_COOKIE_SECURE)
        self.assertFalse(module.CSRF_COOKIE_SECURE)
        self.assertFalse(module.SECURE_SSL_REDIRECT)

    def test_missing_secret_key_is_fatal(self):
        with mock.patch.dict(os.environ, {"ALLOWED_HOSTS": "newsblur.example.com"}):
            os.environ.pop("SECRET_KEY", None)
            with self.assertRaises(ImproperlyConfigured):
                self.load(ALLOWED_HOSTS="newsblur.example.com")

    def test_placeholder_secret_key_is_fatal(self):
        with self.assertRaises(ImproperlyConfigured):
            self.load(SECRET_KEY="personal-edition-secret-key-change-me", ALLOWED_HOSTS="newsblur.example.com")

    def test_missing_allowed_hosts_is_fatal(self):
        with mock.patch.dict(os.environ, {"SECRET_KEY": "x" * 50}):
            os.environ.pop("ALLOWED_HOSTS", None)
            with self.assertRaises(ImproperlyConfigured):
                self.load(SECRET_KEY="x" * 50)

    def test_wildcard_hosts_are_fatal(self):
        with self.assertRaises(ImproperlyConfigured):
            self.load(SECRET_KEY="x" * 50, ALLOWED_HOSTS="newsblur.example.com,*")

    def test_debug_dependent_settings_are_recomputed(self):
        # The base module decides the template loaders and both log levels while
        # DEBUG is still on, so the profile has to rebuild them itself.
        module = self.load(SECRET_KEY="x" * 50, ALLOWED_HOSTS="newsblur.example.com")
        self.assertTrue(module.CONN_HEALTH_CHECKS)
        loaders = module.TEMPLATES[0]["OPTIONS"]["loaders"]
        self.assertEqual(loaders[0][0], "django.template.loaders.cached.Loader")
        self.assertEqual(module.LOGGING["loggers"]["apps"]["level"], "INFO")
        self.assertEqual(module.LOGGING["loggers"]["newsblur"]["level"], logging.INFO)

    def load_attack_ban(self, env=None):
        values = {
            "SECRET_KEY": "x" * 50,
            "ALLOWED_HOSTS": "newsblur.example.com",
            "NEWSBLUR_URL": "https://newsblur.example.com",
        }
        values.update(env or {})
        with mock.patch.dict(os.environ, {}, clear=False):
            for key in (
                "ATTACK_BAN_ENABLED",
                "ATTACK_BAN_FORCE_DRY_RUN",
                "ATTACK_BAN_DRY_RUN",
            ):
                os.environ.pop(key, None)
            for key, value in values.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
            module = importlib.import_module("newsblur_web.settings_production")
            return importlib.reload(module)

    def test_attack_ban_dry_run_matrix_defaults_record_only(self):
        cases = [
            ("unset", {}, True),
            ("enable_empty", {"ATTACK_BAN_ENABLED": ""}, True),
            ("enable_whitespace", {"ATTACK_BAN_ENABLED": "   "}, True),
            ("enable_invalid", {"ATTACK_BAN_ENABLED": "maybe"}, True),
            ("enable_zero", {"ATTACK_BAN_ENABLED": "0"}, True),
            ("enable_false", {"ATTACK_BAN_ENABLED": "false"}, True),
            ("enable_true", {"ATTACK_BAN_ENABLED": "true"}, False),
            ("enable_one", {"ATTACK_BAN_ENABLED": " 1 "}, False),
            ("enable_yes", {"ATTACK_BAN_ENABLED": "YES"}, False),
            ("enable_on", {"ATTACK_BAN_ENABLED": "on"}, False),
            (
                "force_true_wins",
                {"ATTACK_BAN_ENABLED": "true", "ATTACK_BAN_FORCE_DRY_RUN": "true"},
                True,
            ),
            (
                "force_one_wins",
                {"ATTACK_BAN_ENABLED": "1", "ATTACK_BAN_FORCE_DRY_RUN": " ON "},
                True,
            ),
            (
                "force_false_allows_enable",
                {"ATTACK_BAN_ENABLED": "true", "ATTACK_BAN_FORCE_DRY_RUN": "false"},
                False,
            ),
            (
                "force_empty_allows_enable",
                {"ATTACK_BAN_ENABLED": "true", "ATTACK_BAN_FORCE_DRY_RUN": ""},
                False,
            ),
            (
                "force_invalid_fails_safe",
                {"ATTACK_BAN_ENABLED": "true", "ATTACK_BAN_FORCE_DRY_RUN": "garbage"},
                True,
            ),
            (
                "legacy_true_wins",
                {"ATTACK_BAN_ENABLED": "true", "ATTACK_BAN_DRY_RUN": "true"},
                True,
            ),
            ("legacy_false_does_not_enable", {"ATTACK_BAN_DRY_RUN": "false"}, True),
            (
                "legacy_invalid_fails_safe",
                {"ATTACK_BAN_ENABLED": "true", "ATTACK_BAN_DRY_RUN": "garbage"},
                True,
            ),
            (
                "legacy_false_with_enable",
                {"ATTACK_BAN_ENABLED": "true", "ATTACK_BAN_DRY_RUN": "false"},
                False,
            ),
        ]
        for label, env, expected in cases:
            with self.subTest(label=label):
                module = self.load_attack_ban(env)
                self.assertIs(module.DEBUG, False)
                self.assertIs(module.ATTACK_BAN_DRY_RUN, expected)

    def run_with_local_settings(self, local_body=None, env=None):
        """Load production settings in a new process with a real temp local file."""
        with tempfile.TemporaryDirectory(prefix="rc1-local-settings-") as tmp:
            tmp_path = pathlib.Path(tmp).resolve()
            if local_body is not None:
                local_path = tmp_path / "local_settings.py"
                local_path.write_text(local_body, encoding="utf-8")
                local_path.chmod(0o640)
                self.assertTrue(local_path.is_file())
                self.assertEqual(local_path.resolve().parent, tmp_path)
            values = {
                "DJANGO_SETTINGS_MODULE": "newsblur_web.settings_production",
                "SECRET_KEY": "x" * 50,
                "ALLOWED_HOSTS": "newsblur.example.com",
                "NEWSBLUR_URL": "https://newsblur.example.com",
                "PYTHONDONTWRITEBYTECODE": "1",
            }
            values.update(env or {})
            child_env = dict(os.environ)
            for key in (
                "ATTACK_BAN_ENABLED",
                "ATTACK_BAN_FORCE_DRY_RUN",
                "ATTACK_BAN_DRY_RUN",
            ):
                child_env.pop(key, None)
            for key, value in values.items():
                if value is None:
                    child_env.pop(key, None)
                else:
                    child_env[key] = value
            script = (
                "import importlib.util, pathlib, sys\n"
                "tmp = pathlib.Path(sys.argv[1]).resolve()\n"
                "pkg_dir = pathlib.Path.cwd() / 'newsblur_web'\n"
                "spec = importlib.util.spec_from_file_location(\n"
                "    'newsblur_web', pkg_dir / '__init__.py',\n"
                "    submodule_search_locations=[str(tmp), str(pkg_dir)],\n"
                ")\n"
                "pkg = importlib.util.module_from_spec(spec)\n"
                "sys.modules['newsblur_web'] = pkg\n"
                "import django\n"
                "django.setup()\n"
                "from django.conf import settings\n"
                "print('dry_run=' + str(bool(settings.ATTACK_BAN_DRY_RUN)).lower())\n"
                "print('debug=' + str(bool(settings.DEBUG)).lower())\n"
                "print('marker=' + str(getattr(settings, 'RC1_LOCAL_MARKER', '')))\n"
            )
            result = subprocess.run(
                [sys.executable, "-c", script, str(tmp_path)],
                cwd=str(settings.BASE_DIR),
                env=child_env,
                capture_output=True,
                text=True,
                timeout=120,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            parsed = {}
            for line in result.stdout.splitlines():
                if "=" in line:
                    key, value = line.split("=", 1)
                    parsed[key] = value
            self.assertIn("dry_run", parsed, result.stdout + result.stderr)
            self.assertEqual(parsed.get("debug"), "false")
            return parsed

    def test_local_settings_absent_defaults_record_only_in_new_process(self):
        parsed = self.run_with_local_settings()
        self.assertEqual(parsed["dry_run"], "true")

    def test_inherited_base_debug_default_is_not_a_local_veto(self):
        parsed = self.run_with_local_settings(
            "RC1_LOCAL_MARKER = 'marker-only'\n",
            {"ATTACK_BAN_ENABLED": "true"},
        )
        self.assertEqual(parsed["marker"], "marker-only")
        self.assertEqual(parsed["dry_run"], "false")

    def test_local_settings_true_vetoes_explicit_enable_in_new_process(self):
        parsed = self.run_with_local_settings(
            "ATTACK_BAN_DRY_RUN = True\nRC1_LOCAL_MARKER = 'veto'\n",
            {"ATTACK_BAN_ENABLED": "true", "ATTACK_BAN_FORCE_DRY_RUN": "false"},
        )
        self.assertEqual(parsed["marker"], "veto")
        self.assertEqual(parsed["dry_run"], "true")

    def test_local_settings_false_does_not_enable_alone(self):
        parsed = self.run_with_local_settings(
            "ATTACK_BAN_DRY_RUN = False\nRC1_LOCAL_MARKER = 'false-alone'\n",
        )
        self.assertEqual(parsed["marker"], "false-alone")
        self.assertEqual(parsed["dry_run"], "true")

    def test_local_settings_false_does_not_veto_explicit_enable(self):
        parsed = self.run_with_local_settings(
            "ATTACK_BAN_DRY_RUN = False\nRC1_LOCAL_MARKER = 'false-enable'\n",
            {"ATTACK_BAN_ENABLED": "true"},
        )
        self.assertEqual(parsed["marker"], "false-enable")
        self.assertEqual(parsed["dry_run"], "false")

    def test_local_settings_true_veto_wins_over_force_false(self):
        parsed = self.run_with_local_settings(
            "ATTACK_BAN_DRY_RUN = True\nRC1_LOCAL_MARKER = 'veto-force'\n",
            {"ATTACK_BAN_ENABLED": "true", "ATTACK_BAN_FORCE_DRY_RUN": "false"},
        )
        self.assertEqual(parsed["marker"], "veto-force")
        self.assertEqual(parsed["dry_run"], "true")

    def test_deploy_check_only_reports_the_two_known_gaps(self):
        # HSTS is opt in through the environment and the reader frames its own
        # preview panes, so SAMEORIGIN rather than DENY. CSRF middleware is on, so
        # W003 must stay gone; anything else here is a regression.
        env = dict(os.environ)
        env.update(
            {
                "DJANGO_SETTINGS_MODULE": "newsblur_web.settings_production",
                "SECRET_KEY": secrets.token_urlsafe(48),
                "ALLOWED_HOSTS": "newsblur.example.com",
                "NEWSBLUR_URL": "https://newsblur.example.com",
            }
        )
        result = subprocess.run(
            [sys.executable, "manage.py", "check", "--deploy"],
            cwd=str(settings.BASE_DIR),
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
        )
        output = result.stdout + result.stderr
        self.assertIn("System check identified", output)
        self.assertEqual(set(re.findall(r"security\.(W\d+)", output)), {"W004", "W019"})
        self.assertNotIn("security.W003", output)
