"""Isolated settings for the R02 test suite.

The development stack and the test suite must never share writable state. This
module keeps PostgreSQL on a dedicated database and moves every Redis logical
database into a reserved high range, so a test that forgets to mock Redis still
cannot touch the reader's unread counters or saved stories.

Run with::

    python manage.py test apps newsblur_web --settings=newsblur_web.settings_test

Django's test runner prefixes the configured NAME with ``test_`` and drops it
afterwards. The guard below refuses to import this module unless the resulting
database name really is a test database.
"""

import os

from .settings import *  # noqa: F401,F403

# ---- PostgreSQL -----------------------------------------------------------

DATABASES["default"]["NAME"] = (
    os.environ.get("R02_TEST_DB_NAME")
    or os.environ.get("POSTGRES_DB")
    or "newsblur_r02"
)
DATABASES["default"]["CONN_MAX_AGE"] = 0
DATABASES["default"].setdefault("TEST", {})
DATABASES["default"]["TEST"]["NAME"] = os.environ.get(
    "R02_TEST_DB_TEST_NAME", "test_newsblur_r02"
)

# ---- Redis ----------------------------------------------------------------
# Development uses 0-6 and 10. Tests use 11-21; nothing here is ever FLUSHed,
# and the keys are still scoped by the test database's own data.

# redis-server defaults to 16 logical databases (0-15) and this stack uses
# 0-6 plus 10 in development. Tests remap every pool into 11-15, which no
# development code path opens.
_R02_TEST_DB_MAP = {
    0: 11,
    1: 12,
    2: 13,
    3: 14,
    4: 15,
    5: 13,
    6: 14,
    10: 15,
}


def _test_db(number):
    return _R02_TEST_DB_MAP[number]


REDIS_POOL = redis.ConnectionPool(
    host=REDIS_HOST, port=REDIS_PORT, db=_test_db(0), decode_responses=True
)
REDIS_ANALYTICS_POOL = redis.ConnectionPool(
    host=REDIS_HOST, port=REDIS_PORT, db=_test_db(2), decode_responses=True
)
REDIS_STATISTICS_POOL = redis.ConnectionPool(
    host=REDIS_HOST, port=REDIS_PORT, db=_test_db(3), decode_responses=True
)
REDIS_FEED_UPDATE_POOL = redis.ConnectionPool(
    host=REDIS_HOST, port=REDIS_PORT, db=_test_db(4), decode_responses=True
)
REDIS_STORY_HASH_POOL = redis.ConnectionPool(
    host=REDIS_HOST, port=REDIS_PORT, db=_test_db(1), decode_responses=True
)
REDIS_STORY_HASH_REPLICA_POOL = REDIS_STORY_HASH_POOL
REDIS_FEED_READ_POOL = redis.ConnectionPool(
    host=REDIS_HOST, port=REDIS_PORT, db=_test_db(1), decode_responses=True
)
REDIS_FEED_SUB_POOL = redis.ConnectionPool(
    host=REDIS_HOST, port=REDIS_PORT, db=_test_db(2), decode_responses=True
)
REDIS_SESSION_POOL = redis.ConnectionPool(
    host=REDIS_HOST, port=REDIS_PORT, db=_test_db(5), decode_responses=True
)
REDIS_PUBSUB_POOL = redis.ConnectionPool(
    host=REDIS_HOST, port=REDIS_PORT, db=_test_db(0), decode_responses=True
)
REDIS_STORY_HASH_TEMP_POOL = redis.ConnectionPool(
    host=REDIS_HOST, port=REDIS_PORT, db=_test_db(10), decode_responses=True
)

CELERY_REDIS_DB_NUM = _test_db(4)
CELERY_BROKER_URL = f"redis://{REDIS_HOST}:{REDIS_PORT}/{CELERY_REDIS_DB_NUM}"
CELERY_RESULT_BACKEND = CELERY_BROKER_URL
# Unit and Django-integration runs stay eager: no broker, no worker, no waiting.
# The container integration environment (deploy/docker-compose.test.yml) sets
# R02_TEST_EAGER=0 so the real broker and the real workers are exercised.
CELERY_TASK_ALWAYS_EAGER = os.environ.get("R02_TEST_EAGER", "1") != "0"
CELERY_TASK_EAGER_PROPAGATES = CELERY_TASK_ALWAYS_EAGER

# The test media directory is a separate named volume in the integration
# environment, so a test upload can never land in the reader's media library.
MEDIA_ROOT = os.environ.get("R02_TEST_MEDIA_ROOT", MEDIA_ROOT)

CACHES = {
    "default": {
        "BACKEND": "django_redis.cache.RedisCache",
        "LOCATION": f"redis://{REDIS_HOST}:{REDIS_PORT}/{_test_db(6)}",
    },
}

SESSION_REDIS = {
    "host": REDIS_HOST,
    "port": REDIS_PORT,
    "db": _test_db(5),
    "prefix": "",
    "socket_timeout": 10,
    "retry_on_timeout": True,
}

# ---- Safety switches ------------------------------------------------------

DEBUG = False
# Derived before this module flipped DEBUG; recompute so the test profile does not
# inherit the development dry-run default.
ATTACK_BAN_DRY_RUN = env_bool("ATTACK_BAN_DRY_RUN", False)
# AI is off in unit tests (no network, no spend). The integration environment
# enables it against deploy/test/mock_ai.py only.
AI_ENABLED = os.environ.get("R02_TEST_AI_ENABLED", "0") == "1"
AI_ALLOW_UNBOUNDED_BUDGET = True
AI_SCOPE_BACKGROUND = False
PUSH_ENABLED = os.environ.get("R02_TEST_PUSH_ENABLED", "0") == "1"
TRANSLATE_ENABLED = False
DEV_AUTOLOGIN_ENABLED = False
SSRF_VERIFY_PEER_ADDRESS = True
R02_TEST_ISOLATION = True
# Written into the database, the Redis instance and the media directory by
# `manage.py test_env_init`, then re-read by `test_env_verify` before every
# integration run. A name such as "test_newsblur" proves nothing; this token
# proves the process is talking to the stores the test environment created.
R02_TEST_ENV_TOKEN = os.environ.get("R02_TEST_ENV_TOKEN", "")

# Import-time identity check. It runs before Django creates the test database,
# so a misconfigured NAME fails loudly instead of writing to a real database.
_configured_name = DATABASES["default"]["TEST"]["NAME"]
if "test" not in _configured_name and os.environ.get("R02_ALLOW_NON_TEST_DB") != "1":
    raise RuntimeError(
        "Refusing to run tests against non-test database %r. "
        "Use newsblur_web.settings_test or set R02_ALLOW_NON_TEST_DB=1 explicitly."
        % _configured_name
    )
