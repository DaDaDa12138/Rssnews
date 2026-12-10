"""Operational endpoints: container health checks and robots.txt.

These used to live in a separate apps/static app that had no models, no
migrations and no pages of its own. The personal edition has no marketing site,
so the app is gone and its six views live here next to the rest of the profile
endpoints.
"""

import time

import redis
from django.conf import settings
from django.db import connection
from django.http import HttpResponse, HttpResponseBadRequest, JsonResponse

from apps.rss_feeds.models import Feed


def haproxy_check(request):
    return HttpResponse("OK")


def postgres_check(request):
    feed = Feed.objects.latest("pk").pk
    if feed:
        return HttpResponse(str(feed))
    assert False, "Cannot read from postgres database"


REDIS_POOLS = {
    "main": "REDIS_POOL",
    "story": "REDIS_STORY_HASH_POOL",
    "sessions": "REDIS_SESSION_POOL",
}


def redis_check(request):
    """Report whether one redis pool answers, using the status code as the signal.

    The load balancer only reads the status code, so an unknown or missing pool
    name is a 400. It used to raise UnboundLocalError because r was never bound.
    """
    pool = request.GET.get("pool")
    if pool not in REDIS_POOLS:
        return HttpResponseBadRequest("pool must be one of: %s" % ", ".join(sorted(REDIS_POOLS)))

    r = redis.Redis(connection_pool=getattr(settings, REDIS_POOLS[pool]))
    key = r.randomkey()
    if key:
        return HttpResponse(str(key))
    assert False, "Cannot read from redis-%s database" % pool


def health_check(request):
    return HttpResponse("OK")


def robots_txt(request):
    """Keep crawlers out of a personal, unlisted reader."""
    body = "User-agent: *" + chr(10) + "Disallow: /" + chr(10)
    return HttpResponse(body, content_type="text/plain")


# ---------------------------------------------------------------------------
# Liveness / readiness / background-worker probes.
#
# A container being "healthy" only proves that gunicorn accepted a socket. The
# deploy gate and the container healthcheck ask different questions:
#
#   /_health/live    process is up, no dependency touched -> container liveness
#   /_health/ready   database and redis answer             -> traffic readiness
#   /_health/worker  celery beat + worker touched the heartbeat key recently
#
# Keeping them separate means a redis blip cannot make Docker restart a web
# container that is otherwise serving pages, while a deploy can still refuse to
# call itself successful when the background worker never came up.
# ---------------------------------------------------------------------------




def _redis_ping():
    r = redis.Redis(connection_pool=settings.REDIS_POOL)
    r.ping()


def live_check(request):
    """No dependency: if this answers, the WSGI process is alive."""
    return HttpResponse("OK")


def ready_check(request):
    """Both stateful dependencies must answer before the app takes traffic."""
    checks = {}

    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
        checks["database"] = "ok"
    except Exception as exc:  # noqa: BLE001 - the probe must never raise
        checks["database"] = "error:%s" % type(exc).__name__

    try:
        _redis_ping()
        checks["redis"] = "ok"
    except Exception as exc:  # noqa: BLE001
        checks["redis"] = "error:%s" % type(exc).__name__

    healthy = all(value == "ok" for value in checks.values())
    return JsonResponse(
        {"status": "ok" if healthy else "error", "checks": checks},
        status=200 if healthy else 503,
    )


def ai_check(request):
    """AI capability, not just a heartbeat.

    The supervisor starts a worker from the environment; the settings row can
    enable AI later. Combining both with the heartbeat lets the endpoint say
    "restart required" instead of pretending a disabled or missing worker is fine.
    """
    from apps.reader import ai_worker

    state = ai_worker.status()
    worker_state = state["state"]
    if worker_state in ("disabled", "worker_disabled"):
        status = "disabled"
    elif worker_state == "sync_only":
        status = "sync_only"
    elif worker_state == "configuration_mismatch":
        status = "configuration_mismatch"
    elif worker_state == "budget_required":
        status = "budget_required"
    elif worker_state == "starting":
        status = "missing"
    elif worker_state == "unavailable":
        status = "stale" if (state.get("age_seconds") or 0) > ai_worker.STALE_AFTER else "error"
    elif worker_state in ("ok", "busy"):
        status = "ok"
    else:
        status = worker_state
    payload = {
        "status": status,
        "worker": "ai",
        "state": worker_state,
        "age_seconds": state.get("age_seconds"),
        "queue_depth": state.get("queue_depth", 0),
        "details": state,
    }
    code = 200 if status == "ok" or status == "disabled" else 503
    return JsonResponse(payload, status=code)


def worker_check(request):
    """The beat schedule writes a timestamp; a stale key means no worker drained it."""
    max_age = int(getattr(settings, "WORKER_HEARTBEAT_MAX_AGE", 120))
    try:
        r = redis.Redis(connection_pool=settings.REDIS_POOL)
        raw = r.get(getattr(settings, "WORKER_HEARTBEAT_KEY", "newsblur:worker:heartbeat"))
    except Exception as exc:  # noqa: BLE001
        return JsonResponse(
            {"status": "error", "worker": "redis_error:%s" % type(exc).__name__},
            status=503,
        )

    if not raw:
        return JsonResponse(
            {"status": "missing", "worker": "no heartbeat", "max_age_seconds": max_age},
            status=503,
        )

    try:
        beat_at = float(raw)
    except (TypeError, ValueError):
        return JsonResponse({"status": "error", "worker": "bad heartbeat value"}, status=503)

    age = time.time() - beat_at
    healthy = age <= max_age
    return JsonResponse(
        {
            "status": "ok" if healthy else "stale",
            "age_seconds": round(age, 1),
            "max_age_seconds": max_age,
        },
        status=200 if healthy else 503,
    )
