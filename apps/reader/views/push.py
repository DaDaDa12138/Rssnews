"""Web Push endpoints: hand out the VAPID key, store and drop subscriptions."""

import json as jsonlib

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.views.decorators.http import require_http_methods

from apps.reader import push
from apps.reader.models import PushSubscription


@login_required
@require_http_methods(["GET"])
def push_key(request):
    return JsonResponse({
        "code": 1,
        "enabled": push.is_configured(),
        "public_key": push.public_key(),
    })


@login_required
@require_http_methods(["POST"])
def push_subscribe(request):
    try:
        payload = jsonlib.loads(request.body.decode("utf-8") or "{}")
        endpoint = payload["endpoint"]
        keys = payload.get("keys") or {}
        p256dh, auth = keys["p256dh"], keys["auth"]
    except (UnicodeDecodeError, ValueError, KeyError, TypeError):
        return JsonResponse({"code": -1, "message": "malformed subscription"}, status=400)

    if not endpoint.startswith("https://"):
        return JsonResponse({"code": -1, "message": "endpoint must be https"}, status=400)

    PushSubscription.objects.update_or_create(
        endpoint=endpoint,
        defaults={
            "user": request.user,
            "p256dh": p256dh,
            "auth": auth,
            "user_agent": (request.META.get("HTTP_USER_AGENT") or "")[:200],
        },
    )
    return JsonResponse({"code": 1})


@login_required
@require_http_methods(["POST"])
def push_unsubscribe(request):
    try:
        payload = jsonlib.loads(request.body.decode("utf-8") or "{}")
        endpoint = payload.get("endpoint")
    except (UnicodeDecodeError, ValueError):
        return JsonResponse({"code": -1, "message": "malformed request body"}, status=400)

    deleted, _ = PushSubscription.objects.filter(user=request.user, endpoint=endpoint).delete()
    return JsonResponse({"code": 1, "deleted": deleted})


@login_required
@require_http_methods(["POST"])
def push_test(request):
    if not push.is_configured():
        return JsonResponse({"code": -1, "message": "push is not configured"}, status=400)

    sent = push.send_to_user(request.user, {
        "title": "NewsBlur",
        "body": "Notifications are working.",
        "url": "/",
        "tag": "newsblur-test",
    })
    return JsonResponse({"code": 1, "sent": sent})
