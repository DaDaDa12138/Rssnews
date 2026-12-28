"""Compose rendering contracts for the production attack-ban wiring.

The production profile is record-only unless ATTACK_BAN_ENABLED is explicitly
true. These tests render the real production compose file with synthetic values
only and assert the container receives the two new switches, while the legacy
ATTACK_BAN_DRY_RUN variable stays unwired so an old image on rollback keeps its
inherited dry-run default.
"""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = ROOT / "deploy" / "docker-compose.prod.yml"

BASE_ENV = {
    "RSSNEWS_IMAGE": "ghcr.io/example/rssnews:ci",
    "POSTGRES_PASSWORD": "ci-only-postgres-password",
    "SECRET_KEY": "ci-only-secret-key-not-for-deployment",
    "ALLOWED_HOSTS": "rss.example.com",
    "CSRF_TRUSTED_ORIGINS": "https://rss.example.com",
    "NEWSBLUR_URL": "https://rss.example.com",
}


class ComposeAttackBanTests(unittest.TestCase):
    def render(self, extra=None):
        values = dict(BASE_ENV)
        values.update(extra or {})
        with tempfile.TemporaryDirectory(prefix="rc1-compose-") as tmp:
            env_file = Path(tmp) / ".env"
            lines = [
                "%s=%s" % (key, value)
                for key, value in values.items()
                if value is not None
            ]
            env_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
            blocked = set(BASE_ENV) | {
                "COMPOSE_FILE",
                "COMPOSE_PROJECT_NAME",
                "COMPOSE_ENV_FILES",
            }
            env = {
                key: value
                for key, value in os.environ.items()
                if key not in blocked and not key.startswith("ATTACK_BAN_")
            }
            result = subprocess.run(
                [
                    "docker",
                    "compose",
                    "--project-directory",
                    tmp,
                    "-f",
                    str(COMPOSE),
                    "--env-file",
                    str(env_file),
                    "config",
                    "--format",
                    "json",
                ],
                cwd=tmp,
                env=env,
                capture_output=True,
                text=True,
                timeout=60,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(result.stdout)
            return data["services"]["newsblur_web"]["environment"]

    def test_default_render_is_record_only_and_legacy_var_is_unwired(self):
        environment = self.render()
        self.assertEqual(environment["ATTACK_BAN_ENABLED"], "false")
        self.assertEqual(environment["ATTACK_BAN_FORCE_DRY_RUN"], "false")
        self.assertNotIn("ATTACK_BAN_DRY_RUN", environment)
        self.assertEqual(environment["ATTACK_BAN_PROXY_HOPS"], "1")

    def test_explicit_enable_and_safe_stop_are_rendered(self):
        environment = self.render(
            {
                "ATTACK_BAN_ENABLED": "true",
                "ATTACK_BAN_FORCE_DRY_RUN": "true",
            }
        )
        self.assertEqual(environment["ATTACK_BAN_ENABLED"], "true")
        self.assertEqual(environment["ATTACK_BAN_FORCE_DRY_RUN"], "true")
        self.assertNotIn("ATTACK_BAN_DRY_RUN", environment)

    def test_empty_and_invalid_values_are_rendered_without_implicit_enable(self):
        environment = self.render(
            {
                "ATTACK_BAN_ENABLED": "",
                "ATTACK_BAN_FORCE_DRY_RUN": "maybe",
            }
        )
        self.assertEqual(environment["ATTACK_BAN_ENABLED"], "false")
        self.assertEqual(environment["ATTACK_BAN_FORCE_DRY_RUN"], "maybe")
        self.assertNotIn("ATTACK_BAN_DRY_RUN", environment)

    def test_explicit_false_stays_record_only(self):
        environment = self.render({"ATTACK_BAN_ENABLED": "false"})
        self.assertEqual(environment["ATTACK_BAN_ENABLED"], "false")
        self.assertEqual(environment["ATTACK_BAN_FORCE_DRY_RUN"], "false")

    def test_legacy_env_true_and_false_are_not_passed_to_container(self):
        for legacy in ("true", "false"):
            with self.subTest(legacy=legacy):
                environment = self.render({"ATTACK_BAN_DRY_RUN": legacy})
                self.assertNotIn("ATTACK_BAN_DRY_RUN", environment)
                self.assertEqual(environment["ATTACK_BAN_ENABLED"], "false")
                self.assertEqual(environment["ATTACK_BAN_FORCE_DRY_RUN"], "false")


if __name__ == "__main__":
    unittest.main()
