"""Stamp the disposable integration environment with a per-run token.

`test_env_verify` refuses to run anything until the same token is found in
PostgreSQL, Redis and the media directory. The database name alone is not
evidence: a stale container, an inherited DSN or a shared volume can all point a
"test" process at real data while still calling the database `test_newsblur`.
"""

import json
import os
import pathlib

import redis
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection


class Command(BaseCommand):
    help = "Write the R02_TEST_ENV_TOKEN marker into the test database, Redis and media."

    def handle(self, *args, **options):
        token = (settings.R02_TEST_ENV_TOKEN or "").strip()
        if not token:
            raise CommandError("R02_TEST_ENV_TOKEN is not set")
        if not getattr(settings, "R02_TEST_ISOLATION", False):
            raise CommandError("R02_TEST_ISOLATION is not enabled")

        with connection.cursor() as cursor:
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS r02_test_env (
                    token text PRIMARY KEY,
                    database_name text NOT NULL,
                    created_at timestamptz NOT NULL DEFAULT now()
                )
                """
            )
            cursor.execute("DELETE FROM r02_test_env")
            cursor.execute(
                "INSERT INTO r02_test_env (token, database_name) VALUES (%s, current_database())",
                [token],
            )
            cursor.execute("SELECT current_database()")
            database_name = cursor.fetchone()[0]

        client = redis.Redis(
            host=settings.REDIS_HOST, port=settings.REDIS_PORT, db=0, decode_responses=True
        )
        run_id = client.info("server").get("run_id", "")
        client.set("r02:test:env", token)
        client.set("r02:test:env:run_id", run_id)

        media_root = pathlib.Path(settings.MEDIA_ROOT)
        media_root.mkdir(parents=True, exist_ok=True)
        marker = media_root / ".r02-test-env"
        marker.write_text(token, encoding="utf-8")

        self.stdout.write(
            json.dumps(
                {
                    "ok": True,
                    "database": database_name,
                    "redis_host": settings.REDIS_HOST,
                    "redis_port": settings.REDIS_PORT,
                    "redis_run_id": run_id,
                    "media_root": str(media_root),
                    "pid": os.getpid(),
                },
                sort_keys=True,
            )
        )
