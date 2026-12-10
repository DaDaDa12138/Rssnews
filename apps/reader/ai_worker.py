"""The single answer to "can this deployment run an AI job right now?".

The environment decides whether the supervisor starts a second Celery process;
the database row decides which endpoint the reader configured. Those are two
different facts, and treating either one alone produced the R04 bug: the UI could
enable AI while no process consumed the ``ai`` queue. This module combines them
with the worker heartbeat and gives every caller the same state.
"""

import time

import redis
from django.conf import settings


HEARTBEAT_KEY = "newsblur:ai:worker:heartbeat"
STALE_AFTER = 180


def _env_bool(value, default=False):
    if value is None:
        return default
    return str(value).lower() in ("1", "true", "yes", "on")


def worker_started_by_environment():
    return _env_bool(getattr(settings, "AI_WORKER_ENABLED", True), True) and _env_bool(
        getattr(settings, "AI_ENABLED", False), False
    )


def _heartbeat():
    try:
        client = redis.Redis(connection_pool=settings.REDIS_POOL)
        depth = int(client.llen("ai"))
        raw = client.get(getattr(settings, "AI_WORKER_HEARTBEAT_KEY", HEARTBEAT_KEY))
    except Exception as exc:  # noqa: BLE001 - a probe must not raise
        return {"redis": False, "error": type(exc).__name__, "depth": 0, "state": None, "age": None}
    if not raw:
        return {"redis": True, "state": None, "age": None, "depth": depth}
    try:
        state, stamp = raw.rsplit(":", 1)
        return {"redis": True, "state": state, "age": max(0.0, time.time() - float(stamp)), "depth": depth}
    except (TypeError, ValueError):
        return {"redis": True, "state": "bad", "age": None, "depth": depth}


def status():
    """Return a small, serialisable capability object.

    ``accepting`` is deliberately stricter than ``configured``: a queued job is
    only accepted when a process is actually consuming the AI queue.
    """
    from apps.reader import ai_summary

    config = ai_summary.get_config()
    heartbeat = _heartbeat()
    from apps.reader import ai_budget

    day_limit, month_limit = ai_budget.limits()
    max_concurrent = ai_budget.concurrency_limit()
    allow_unbounded = _env_bool(getattr(settings, "AI_ALLOW_UNBOUNDED_BUDGET", False), False)
    budget_bounded = day_limit > 0 or month_limit > 0
    deployment_enabled = _env_bool(getattr(settings, "AI_ENABLED", False), False)
    worker_requested = _env_bool(getattr(settings, "AI_WORKER_ENABLED", True), True)
    result = {
        "configured": bool(config.enabled and config.usable),
        "enabled": bool(config.enabled),
        "source": config.source,
        "deployment_enabled": deployment_enabled,
        "worker_env": worker_started_by_environment(),
        "worker_requested": worker_requested,
        "queue_depth": heartbeat["depth"],
        "age_seconds": round(heartbeat["age"], 1) if heartbeat["age"] is not None else None,
        "budget": {
            "daily_limit": day_limit,
            "monthly_limit": month_limit,
            "bounded": budget_bounded,
            "max_concurrent": max_concurrent,
            "allow_unbounded": allow_unbounded,
        },
        "state": "disabled",
        "accepting": False,
        "sync_allowed": False,
        "background_allowed": False,
    }
    if not config.enabled:
        result["state"] = "disabled"
        result["message"] = "AI summaries are turned off."
        return result
    if not config.usable:
        result["state"] = "not_configured"
        result["message"] = "AI is enabled but the endpoint or model is incomplete."
        return result
    if not deployment_enabled:
        result["state"] = "configuration_mismatch"
        result["message"] = (
            "AI is enabled in the database but AI_ENABLED=false in this deployment. "
            "Set AI_ENABLED=true and restart before any call can be made."
        )
        return result
    if not budget_bounded and not allow_unbounded:
        result["state"] = "budget_required"
        result["message"] = (
            "AI is enabled but no token budget is set. Set a daily or monthly budget, "
            "or explicitly allow unbounded spending, before any call can be made."
        )
        return result
    result["sync_allowed"] = True
    if not worker_requested:
        result["state"] = "sync_only"
        result["message"] = "Background AI is disabled; synchronous requests are allowed."
        return result
    if not heartbeat["redis"]:
        result["state"] = "unavailable"
        result["message"] = "The AI worker heartbeat store is unavailable."
        return result
    if heartbeat["state"] is None:
        result["state"] = "starting"
        result["message"] = "The AI worker has not written a heartbeat yet."
        return result
    if heartbeat["state"] == "bad" or heartbeat["age"] is None:
        result["state"] = "unavailable"
        result["message"] = "The AI worker heartbeat is malformed."
        return result
    if heartbeat["age"] > STALE_AFTER:
        result["state"] = "unavailable"
        result["message"] = "The AI worker heartbeat is stale."
        return result
    result["state"] = "busy" if heartbeat["state"] == "busy" else "ok"
    result["accepting"] = True
    result["background_allowed"] = True
    return result
