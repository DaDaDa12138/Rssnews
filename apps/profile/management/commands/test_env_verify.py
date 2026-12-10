"""Verify this process is attached to the disposable integration environment.

The checks are deliberately about *identity*, not names:

* the token stored in `r02_test_env` matches the token in the environment;
* the connected database is the one that wrote that token;
* Redis exposes the same `run_id` that wrote the marker, so an inherited
  `REDIS_HOST` cannot silently point at the development instance;
* the media marker file matches.

Exit code 1 and a JSON object naming the failed store on any mismatch.
"""

import json
import pathlib
import sys

import redis
from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import connection


class Command(BaseCommand):
    help = "Fail unless the database, Redis and media are the R02 integration stores."

    def handle(self, *args, **options):
        token = (settings.R02_TEST_ENV_TOKEN or "").strip()
        checks = {}
        failures = []

        if not token:
            failures.append("R02_TEST_ENV_TOKEN is empty")

        # ---- PostgreSQL ---------------------------------------------------
        db = {}
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT current_database(), inet_server_addr(), inet_server_port()")
                database_name, server_addr, server_port = cursor.fetchone()
                cursor.execute("SELECT token, database_name FROM r02_test_env")
                row = cursor.fetchone()
            db = {
                "database": database_name,
                "server_addr": str(server_addr) if server_addr else "",
                "server_port": server_port,
                "marker_present": bool(row),
            }
            if not row:
                failures.append("r02_test_env is empty; run test_env_init")
            elif row[0] != token:
                failures.append("database token does not match R02_TEST_ENV_TOKEN")
            elif row[1] != database_name:
                failures.append("database marker names %r but connected to %r" % (row[1], database_name))
        except Exception as error:  # noqa: BLE001 - report, never mask
            db = {"error": type(error).__name__}
            failures.append("postgres check failed: %s" % type(error).__name__)
        checks["postgres"] = db

        # ---- Redis --------------------------------------------------------
        cache = {}
        try:
            client = redis.Redis(
                host=settings.REDIS_HOST,
                port=settings.REDIS_PORT,
                db=0,
                decode_responses=True,
                socket_timeout=5,
            )
            stored = client.get("r02:test:env")
            run_id = client.info("server").get("run_id", "")
            expected_run_id = client.get("r02:test:env:run_id")
            cache = {
                "host": settings.REDIS_HOST,
                "port": settings.REDIS_PORT,
                "run_id": run_id,
                "marker_present": bool(stored),
            }
            if stored != token:
                failures.append("redis marker does not match R02_TEST_ENV_TOKEN")
            if expected_run_id and expected_run_id != run_id:
                failures.append("redis run_id changed since test_env_init")
        except Exception as error:  # noqa: BLE001
            cache = {"error": type(error).__name__}
            failures.append("redis check failed: %s" % type(error).__name__)
        checks["redis"] = cache

        # ---- Media --------------------------------------------------------
        media = {"root": str(settings.MEDIA_ROOT)}
        try:
            marker = pathlib.Path(settings.MEDIA_ROOT) / ".r02-test-env"
            media["marker_present"] = marker.exists()
            if not marker.exists() or marker.read_text(encoding="utf-8").strip() != token:
                failures.append("media marker does not match R02_TEST_ENV_TOKEN")
        except Exception as error:  # noqa: BLE001
            media["error"] = type(error).__name__
            failures.append("media check failed: %s" % type(error).__name__)
        checks["media"] = media

        # ---- Settings posture --------------------------------------------
        posture = {
            "debug": bool(settings.DEBUG),
            "isolation": bool(getattr(settings, "R02_TEST_ISOLATION", False)),
            "celery_eager": bool(getattr(settings, "CELERY_TASK_ALWAYS_EAGER", True)),
        }
        checks["settings"] = posture
        if posture["debug"]:
            failures.append("DEBUG is on")
        if not posture["isolation"]:
            failures.append("R02_TEST_ISOLATION is off")

        result = {"ok": not failures, "checks": checks, "failures": failures}
        self.stdout.write(json.dumps(result, sort_keys=True))
        if failures:
            sys.exit(1)
