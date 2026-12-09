"""Rule management for the reader: list, save and delete a user's standing rules."""

import json as jsonlib

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.views.decorators.http import require_http_methods

from apps.reader.models import FeedRule


def _serialize(rule):
    return {
        "id": rule.pk,
        "feed_id": rule.feed_id,
        "field": rule.field,
        "operator": rule.operator,
        "value": rule.value,
        "action": rule.action,
        "action_value": rule.action_value,
        "active": rule.active,
        "last_matched_at": rule.last_matched_at.isoformat() if rule.last_matched_at else None,
    }


def _clean(payload):
    """Validate one rule payload. Returns (fields, error)."""
    field = payload.get("field")
    operator = payload.get("operator")
    action = payload.get("action")
    value = (payload.get("value") or "").strip()

    if field not in FeedRule.FIELDS:
        return None, "unknown field"
    if operator not in FeedRule.OPERATORS:
        return None, "unknown operator"
    if action not in FeedRule.ACTIONS:
        return None, "unknown action"
    if not value:
        return None, "the rule needs something to match"

    feed_id = payload.get("feed_id")
    if feed_id in ("", None):
        feed_id = None
    else:
        try:
            feed_id = int(feed_id)
        except (TypeError, ValueError):
            return None, "feed_id must be a number"

    action_value = (payload.get("action_value") or "").strip()
    if action == "tag" and not action_value:
        return None, "a tag rule needs a tag name"

    return {
        "feed_id": feed_id,
        "field": field,
        "operator": operator,
        "value": value[:200],
        "action": action,
        "action_value": action_value[:100],
        "active": bool(payload.get("active", True)),
    }, None


@login_required
@require_http_methods(["GET", "POST"])
def rules(request):
    if request.method == "GET":
        return JsonResponse({
            "code": 1,
            "rules": [_serialize(rule) for rule in FeedRule.objects.filter(user=request.user)],
        })

    try:
        payload = jsonlib.loads(request.body.decode("utf-8") or "{}")
    except (UnicodeDecodeError, ValueError):
        return JsonResponse({"code": -1, "message": "malformed request body"}, status=400)
    if not isinstance(payload, dict):
        return JsonResponse({"code": -1, "message": "malformed request body"}, status=400)

    fields, error = _clean(payload)
    if error:
        return JsonResponse({"code": -1, "message": error}, status=400)

    rule_id = payload.get("id")
    if rule_id:
        updated = FeedRule.objects.filter(pk=rule_id, user=request.user).update(**fields)
        if not updated:
            return JsonResponse({"code": -1, "message": "no such rule"}, status=404)
        rule = FeedRule.objects.get(pk=rule_id)
    else:
        rule = FeedRule.objects.create(user=request.user, **fields)

    return JsonResponse({"code": 1, "rule": _serialize(rule)})


@login_required
@require_http_methods(["POST"])
def delete_rule(request):
    try:
        payload = jsonlib.loads(request.body.decode("utf-8") or "{}")
        rule_id = int(payload.get("id"))
    except (TypeError, ValueError, UnicodeDecodeError):
        return JsonResponse({"code": -1, "message": "malformed request body"}, status=400)

    deleted, _ = FeedRule.objects.filter(pk=rule_id, user=request.user).delete()
    if not deleted:
        return JsonResponse({"code": -1, "message": "no such rule"}, status=404)
    return JsonResponse({"code": 1})
