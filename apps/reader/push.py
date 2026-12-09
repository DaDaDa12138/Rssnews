"""Web Push: store a browser's subscription and deliver a notification to it.

Push needs a VAPID key pair. Both halves live in the environment because the
public half is served to the browser and the private half signs each request;
neither belongs in the database. Without the pair the feature reports itself as
unconfigured and every caller becomes a no-op instead of an error.
"""

import json
import logging

from django.conf import settings

from apps.reader.models import PushSubscription


def is_configured():
    return bool(getattr(settings, "VAPID_PUBLIC_KEY", "")) and bool(
        getattr(settings, "VAPID_PRIVATE_KEY", "")
    )


def public_key():
    return getattr(settings, "VAPID_PUBLIC_KEY", "")


def _webpush():
    # Imported lazily: the package pulls in cryptography and http-ece, which the
    # rest of the app never touches.
    from pywebpush import WebPushException, webpush

    return webpush, WebPushException


def send(subscription, payload):
    """Deliver one payload to one subscription. Returns (ok, status)."""
    if not is_configured():
        return False, "not configured"

    webpush, WebPushException = _webpush()
    try:
        webpush(
            subscription_info={
                "endpoint": subscription.endpoint,
                "keys": {"p256dh": subscription.p256dh, "auth": subscription.auth},
            },
            data=json.dumps(payload),
            vapid_private_key=settings.VAPID_PRIVATE_KEY,
            vapid_claims={"sub": getattr(settings, "VAPID_SUBJECT", "mailto:admin@example.com")},
            timeout=10,
        )
        return True, "ok"
    except WebPushException as exc:
        status = getattr(getattr(exc, "response", None), "status_code", None)
        # 404 and 410 mean the browser threw the subscription away. Keeping the
        # row would retry a dead endpoint forever.
        if status in (404, 410):
            subscription.delete()
            return False, "gone"
        logging.info(" ---> ~FRWeb push failed (%s): %s" % (status, exc))
        return False, str(status or exc)
    except Exception as exc:  # malformed keys, DNS failure, timeout
        logging.info(" ---> ~FRWeb push error: %s" % exc)
        return False, str(exc)


def send_to_user(user, payload):
    sent = 0
    for subscription in PushSubscription.objects.filter(user=user):
        ok, _ = send(subscription, payload)
        if ok:
            sent += 1
    return sent
