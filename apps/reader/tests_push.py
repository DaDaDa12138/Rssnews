import json

from django.contrib.auth.models import User
from django.test import TestCase, override_settings

from apps.reader import push
from apps.reader.models import PushSubscription

SUBSCRIPTION = {
    "endpoint": "https://push.example.com/abc123",
    "keys": {"p256dh": "BOrM0Y", "auth": "s3cr3t"},
}


class PushKeyTests(TestCase):
    # UserAgentBanMiddleware rejects anything that is not a browser, so the test
    # client has to look like one before it can reach a login_required view.
    BROWSER_UA = (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    )

    def setUp(self):
        self.user = User.objects.create_user("push-owner", "push@example.com", "x")
        self.client.defaults["HTTP_USER_AGENT"] = self.BROWSER_UA
        self.client.force_login(self.user)

    @override_settings(VAPID_PUBLIC_KEY="pub", VAPID_PRIVATE_KEY="priv")
    def test_key_endpoint_reports_the_public_half_only(self):
        response = self.client.get("/reader/push/key")
        payload = json.loads(response.content)
        self.assertEqual(payload["code"], 1)
        self.assertTrue(payload["enabled"])
        self.assertEqual(payload["public_key"], "pub")
        self.assertNotIn("priv", response.content.decode())

    @override_settings(VAPID_PUBLIC_KEY="", VAPID_PRIVATE_KEY="")
    def test_unconfigured_deployment_says_so(self):
        payload = json.loads(self.client.get("/reader/push/key").content)
        self.assertFalse(payload["enabled"])

    def test_subscribing_stores_the_browser(self):
        response = self.client.post(
            "/reader/push/subscribe", data=json.dumps(SUBSCRIPTION), content_type="application/json"
        )
        self.assertEqual(json.loads(response.content)["code"], 1)
        subscription = PushSubscription.objects.get(user=self.user)
        self.assertEqual(subscription.endpoint, SUBSCRIPTION["endpoint"])
        self.assertEqual(subscription.auth, "s3cr3t")

    def test_subscribing_twice_updates_instead_of_duplicating(self):
        for _ in range(2):
            self.client.post(
                "/reader/push/subscribe", data=json.dumps(SUBSCRIPTION), content_type="application/json"
            )
        self.assertEqual(PushSubscription.objects.filter(user=self.user).count(), 1)

    def test_plain_http_endpoint_is_rejected(self):
        payload = dict(SUBSCRIPTION, endpoint="http://push.example.com/abc")
        response = self.client.post(
            "/reader/push/subscribe", data=json.dumps(payload), content_type="application/json"
        )
        self.assertEqual(response.status_code, 400)
        self.assertFalse(PushSubscription.objects.exists())

    def test_malformed_body_is_rejected(self):
        response = self.client.post(
            "/reader/push/subscribe", data=json.dumps({"endpoint": "https://x"}), content_type="application/json"
        )
        self.assertEqual(response.status_code, 400)

    def test_unsubscribing_removes_only_that_endpoint(self):
        PushSubscription.objects.create(user=self.user, endpoint=SUBSCRIPTION["endpoint"], p256dh="a", auth="b")
        PushSubscription.objects.create(user=self.user, endpoint="https://push.example.com/other", p256dh="a", auth="b")

        response = self.client.post(
            "/reader/push/unsubscribe",
            data=json.dumps({"endpoint": SUBSCRIPTION["endpoint"]}),
            content_type="application/json",
        )
        self.assertEqual(json.loads(response.content)["deleted"], 1)
        self.assertEqual(PushSubscription.objects.count(), 1)


class PushDeliveryTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("push-delivery", "d@example.com", "x")
        self.subscription = PushSubscription.objects.create(
            user=self.user, endpoint="https://push.example.com/x", p256dh="a", auth="b"
        )

    @override_settings(VAPID_PUBLIC_KEY="", VAPID_PRIVATE_KEY="")
    def test_unconfigured_delivery_is_a_no_op(self):
        self.assertFalse(push.is_configured())
        ok, reason = push.send(self.subscription, {"title": "x"})
        self.assertFalse(ok)
        self.assertEqual(reason, "not configured")

    @override_settings(VAPID_PUBLIC_KEY="pub", VAPID_PRIVATE_KEY="priv")
    def test_gone_endpoint_is_deleted(self):
        class Response:
            status_code = 410

        class WebPushException(Exception):
            response = Response()

        class FakeWebpush:
            @staticmethod
            def webpush(**kwargs):
                raise WebPushException("gone")

        original = push._webpush
        push._webpush = lambda: (FakeWebpush.webpush, WebPushException)
        try:
            ok, reason = push.send(self.subscription, {"title": "x"})
        finally:
            push._webpush = original

        self.assertFalse(ok)
        self.assertEqual(reason, "gone")
        self.assertFalse(PushSubscription.objects.exists())

    @override_settings(VAPID_PUBLIC_KEY="pub", VAPID_PRIVATE_KEY="priv")
    def test_send_to_user_counts_successes(self):
        calls = []

        class FakeWebpush:
            @staticmethod
            def webpush(**kwargs):
                calls.append(kwargs)

        original = push._webpush
        push._webpush = lambda: (FakeWebpush.webpush, Exception)
        try:
            sent = push.send_to_user(self.user, {"title": "hello"})
        finally:
            push._webpush = original

        self.assertEqual(sent, 1)
        self.assertEqual(calls[0]["subscription_info"]["endpoint"], self.subscription.endpoint)
