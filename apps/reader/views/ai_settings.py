"""The AI endpoint, edited from the reader instead of from .env.

One deployment, one endpoint, one key. Whoever is staff can open the window, paste a
base URL and a key, and press Test — the row is written, the config cache is dropped,
and the next summary call uses it. Environment variables remain the fallback for an
install that never opened the window.
"""

import json as jsonlib
import time

from django.conf import settings
from django.utils.translation import gettext as _

from ._base import *  # noqa: F401,F403

from apps.reader import ai_summary
from apps.reader.models import AIUsage, AISettings


def _masked(key):
    if not key:
        return ""
    if len(key) <= 8:
        return "•" * len(key)
    return key[:4] + "…" + key[-4:]


def _serialize(config, row=None):
    return {
        "enabled": config.enabled,
        "base_url": config.base_url,
        "api_key": _masked(config.api_key),
        "api_key_set": bool(config.api_key),
        "model": config.model,
        "timeout": config.timeout,
        "max_tokens": config.max_tokens,
        "max_input_chars": config.max_input_chars,
        "daily_token_budget": getattr(row, "daily_token_budget", 0) if row else 0,
        "monthly_token_budget": getattr(row, "monthly_token_budget", 0) if row else 0,
        "max_concurrent": getattr(row, "max_concurrent", 0) if row else 0,
        "source": config.source,
        "usable": config.usable,
        "updated_at": row.updated_at.isoformat() if row and row.updated_at else None,
    }


def _clamped(payload, name, default, low, high):
    value = payload.get(name)
    if not isinstance(value, int) or isinstance(value, bool):
        return default
    return max(low, min(value, high))


@ajax_login_required
@json.json_view
def ai_config(request):
    if not request.user.is_staff:
        return dict(code=-1, message=_("only staff can read or change the AI endpoint"))

    if request.method == "GET":
        return dict(code=1, config=_serialize(ai_summary.get_config(), AISettings.load()))

    if request.method != "POST":
        return dict(code=-1, message="ai_config takes GET or POST")

    try:
        payload = jsonlib.loads(request.body.decode("utf-8") or "{}")
    except (UnicodeDecodeError, ValueError):
        return dict(code=-1, message="malformed request body")
    if not isinstance(payload, dict):
        return dict(code=-1, message="malformed request body")

    row = AISettings.load() or AISettings()
    base_url = (payload.get("base_url") or "").strip().rstrip("/")
    model = (payload.get("model") or "").strip()
    # Opt-in, not opt-out: saving a base URL must not start sending article text to a
    # third party until the operator ticks the box. apps/reader/views/ai_settings.py
    enabled = payload.get("enabled") is True

    if base_url and not base_url.startswith(("http://", "https://")):
        return dict(code=-1, message="the base URL has to start with http:// or https://")
    if enabled and (not base_url or not model):
        return dict(code=-1, message="a base URL and a model are both required")

    # An empty field means "keep the stored key": the window only ever shows a mask,
    # so a save that did not touch it must not wipe it.
    api_key = payload.get("api_key")
    if isinstance(api_key, str) and api_key.strip():
        row.api_key = api_key.strip()
    elif payload.get("clear_api_key"):
        row.api_key = ""

    row.enabled = enabled
    row.base_url = base_url
    row.model = model
    row.timeout = _clamped(payload, "timeout", row.timeout or 60, 5, 300)
    row.max_tokens = _clamped(payload, "max_tokens", row.max_tokens or 400, 50, 8000)
    row.max_input_chars = _clamped(payload, "max_input_chars", row.max_input_chars or 6000, 500, 60000)
    row.daily_token_budget = _clamped(payload, "daily_token_budget", row.daily_token_budget or 0, 0, 100000000)
    row.monthly_token_budget = _clamped(
        payload, "monthly_token_budget", row.monthly_token_budget or 0, 0, 3000000000
    )
    row.max_concurrent = _clamped(payload, "max_concurrent", row.max_concurrent or 0, 0, 32)
    row.save()

    ai_summary.forget_config()
    config = ai_summary.get_config()
    return dict(code=1, config=_serialize(config, row), message="saved")


@ajax_login_required
@json.json_view
def ai_test(request):
    """Send one tiny prompt so a wrong URL or key fails here instead of on a story."""
    if request.method != "POST":
        return dict(code=-1, message="ai_test takes a POST")
    if not request.user.is_staff:
        return dict(code=-1, message=_("only staff can test the AI endpoint"))

    config = ai_summary.get_config()
    if not config.usable:
        return dict(code=-1, message="set a base URL and a model first")

    started = time.time()
    try:
        text = ai_summary.call_model("Reply with the single word: ok", config=config)
    except ai_summary.AISummaryError as error:
        return dict(code=error.code, message=error.message)
    except Exception as error:  # a bad URL can raise before requests wraps it
        return dict(code=-1, message=str(error)[:200])

    return dict(
        code=1,
        message="the endpoint answered",
        sample=text[:200],
        model=config.model,
        elapsed_ms=int((time.time() - started) * 1000),
    )


@ajax_login_required
@json.json_view
def ai_usage(request):
    """Calls and tokens per day, for the settings window."""
    if not request.user.is_staff:
        return dict(code=-1, message=_("only staff can read the usage"))

    from datetime import timedelta

    from django.utils import timezone

    days = request.GET.get("days")
    try:
        days = max(1, min(int(days), 90))
    except (TypeError, ValueError):
        days = 14

    today = timezone.localtime().date() if settings.USE_TZ else timezone.now().date()
    since = today - timedelta(days=days - 1)
    rows = AIUsage.objects.filter(day__gte=since).order_by("-day", "style")

    daily = []
    for row in rows:
        daily.append({
            "day": row.day.isoformat(),
            "style": row.style,
            "calls": row.calls,
            "errors": row.errors,
            "prompt_tokens": row.prompt_tokens,
            "completion_tokens": row.completion_tokens,
            "tokens": row.tokens,
        })

    totals = {
        "calls": sum(row["calls"] for row in daily),
        "errors": sum(row["errors"] for row in daily),
        "tokens": sum(row["tokens"] for row in daily),
    }
    from apps.reader import ai_budget

    return dict(code=1, days=days, daily=daily, totals=totals, budget=ai_budget.usage_snapshot())
