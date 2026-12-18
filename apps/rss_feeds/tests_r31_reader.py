"""R31 tests: story-bound image proxy auth/route, per-feed route settings,
profile lifecycle, fulltext persistence and lazy/responsive image extraction.
"""
import io
import ipaddress
import json
import os
import re
import uuid
import zlib
from unittest import mock
from urllib.parse import urlparse

from django.contrib.auth.models import User
from django.core.cache import cache
from django.db.models.deletion import ProtectedError
from django.test import Client, SimpleTestCase, TestCase
from django.utils import timezone
from PIL import Image

from apps.reader.models import UserSubscription
from apps.rss_feeds import models, views
from apps.rss_feeds.models import (
    Feed,
    MStarredStory,
    MStory,
    NetworkRouteProfile,
    extract_media_urls_from_html,
    normalize_media_html,
)
from utils.url_safety import ProxyRouteError, UnsafeUrlError


def _png_bytes(size=(8, 8)):
    buffer = io.BytesIO()
    Image.new("RGB", size, (10, 20, 30)).save(buffer, format="PNG")
    return buffer.getvalue()


class _Response:
    def __init__(self, status=200, headers=None, body=None, url="https://cdn.example.com/a.png"):
        self.status_code = status
        self.headers = dict(headers or {})
        self._body = body if body is not None else _png_bytes()
        if "Content-Type" not in self.headers and status < 300:
            self.headers["Content-Type"] = "image/png"
        if "Content-Length" not in self.headers and status < 300:
            self.headers["Content-Length"] = str(len(self._body))
        self.url = url
        self.closed = False

    @property
    def is_redirect(self):
        return self.status_code in (301, 302, 303, 307, 308) and "Location" in self.headers

    def iter_content(self, chunk_size=65536):
        for start in range(0, len(self._body), chunk_size):
            yield self._body[start : start + chunk_size]

    def close(self):
        self.closed = True


def _image_response(url="https://cdn.example.com/a.png", body=None):
    return _Response(status=200, body=body, url=url)


def _fake_validate(url, allowed_networks=None):
    """Offline stand-in for utils.url_safety.validate_public_url (no DNS)."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise UnsafeUrlError("Unsupported URL scheme")
    host = parsed.hostname or ""
    if not host:
        raise UnsafeUrlError("Missing host")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return url
    if address.is_private or address.is_loopback or address.is_link_local or address.is_reserved:
        raise UnsafeUrlError("Blocked private address")
    return url


class StoryFixtureMixin:
    def setUp(self):
        super().setUp()
        cache.clear()
        self.user_a = User.objects.create_user("r31-user-a", password="pw")
        self.user_b = User.objects.create_user("r31-user-b", password="pw")
        self.staff = User.objects.create_user("r31-staff", password="pw", is_staff=True)
        self.feed_a = Feed.objects.create(
            feed_address="https://a.example/feed.xml",
            feed_title="Feed A",
            feed_link="https://a.example/",
            fetch_interval=30,
        )
        self.feed_b = Feed.objects.create(
            feed_address="https://b.example/feed.xml",
            feed_title="Feed B",
            feed_link="https://b.example/",
        )
        UserSubscription.objects.create(user=self.user_a, feed=self.feed_a, active=True)
        UserSubscription.objects.create(user=self.user_b, feed=self.feed_b, active=True)
        self.url_a = "https://cdn.example.com/a.png"
        self.url_b = "https://cdn.example.com/b.png"
        self.story_a = MStory(
            story_feed_id=self.feed_a.pk,
            story_guid="r31-a-1",
            story_title="Story A",
            story_content='<p>Text A</p><img src="%s">' % self.url_a,
            story_permalink="https://a.example/story-a",
            story_date=timezone.now(),
        )
        self.story_a.save()
        self.story_b = MStory(
            story_feed_id=self.feed_b.pk,
            story_guid="r31-b-1",
            story_title="Story B",
            story_content='<p>Text B</p><img src="%s">' % self.url_b,
            story_permalink="https://b.example/story-b",
            story_date=timezone.now(),
        )
        self.story_b.save()

        self.client_a = Client(HTTP_USER_AGENT="r31-test-a")
        self.client_a.force_login(self.user_a)
        self.client_b = Client(HTTP_USER_AGENT="r31-test-b")
        self.client_b.force_login(self.user_b)
        self.client_staff = Client(HTTP_USER_AGENT="r31-test-staff")
        self.client_staff.force_login(self.staff)

    def make_profile(self, **overrides):
        values = {
            "name": "r31-route-%s" % uuid.uuid4().hex[:8],
            "kind": NetworkRouteProfile.KIND_HTTP_CONNECT,
            "proxy_host": "proxy.example.com",
            "proxy_port": 8080,
            "username": "reader",
            "secret_env": "RSSNEWS_PROXY_TEST",
            "enabled": True,
        }
        values.update(overrides)
        return NetworkRouteProfile.objects.create(**values)

    def bind_route(self, feed, profile):
        feed.route_profile = profile
        feed.save(update_fields=["route_profile"])
        return feed


class ImageProxyAuthorizationTests(StoryFixtureMixin, TestCase):
    def _get(self, client, params):
        with mock.patch.object(views, "validate_public_url", side_effect=_fake_validate) as validate, mock.patch.object(
            views, "safe_requests_request"
        ) as safe:
            response = client.get("/imageproxy", params)
        return response, validate, safe

    def test_unsubscribed_user_rejected_with_zero_outbound(self):
        response, validate, safe = self._get(
            self.client_b, {"url": self.url_a, "story_hash": self.story_a.story_hash}
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json(), {"error": "image not available"})
        self.assertEqual(validate.call_count, 0)
        self.assertEqual(safe.call_count, 0)
        self.assertIn("private", response["Cache-Control"])
        self.assertIn("no-store", response["Cache-Control"])
        self.assertIn("Cookie", response["Vary"])

    def test_starred_story_grants_access_only_to_its_owner(self):
        MStarredStory.objects.create(
            user_id=self.user_b.pk,
            story_feed_id=self.feed_a.pk,
            story_date=self.story_a.story_date,
            story_title=self.story_a.story_title,
            story_content=self.story_a.story_content_str,
            story_permalink=self.story_a.story_permalink,
            story_guid=self.story_a.story_guid,
            story_hash=self.story_a.story_hash,
            image_urls=[self.url_a],
        )
        with mock.patch.object(views, "validate_public_url", side_effect=_fake_validate), mock.patch.object(
            views, "safe_requests_request", return_value=_image_response(self.url_a)
        ) as safe:
            allowed = self.client_b.get(
                "/imageproxy", {"url": self.url_a, "story_hash": self.story_a.story_hash}
            )
            other = Client(HTTP_USER_AGENT="r31-test-other")
            other_user = User.objects.create_user("r31-user-c", password="pw")
            other.force_login(other_user)
            denied = other.get("/imageproxy", {"url": self.url_a, "story_hash": self.story_a.story_hash})
        self.assertEqual(allowed.status_code, 200)
        self.assertEqual(safe.call_count, 1)
        self.assertEqual(denied.status_code, 403)
        self.assertEqual(denied.json(), {"error": "image not available"})

    def test_wrong_url_for_authorized_story_rejected_without_network(self):
        response, validate, safe = self._get(
            self.client_a, {"url": self.url_b, "story_hash": self.story_a.story_hash}
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json(), {"error": "image not authorized for this story"})
        self.assertEqual(validate.call_count, 0)
        self.assertEqual(safe.call_count, 0)

    def test_deleted_story_rejected_without_network(self):
        story_hash = self.story_a.story_hash
        MStory.objects.filter(pk=self.story_a.pk).delete()
        response, validate, safe = self._get(
            self.client_a, {"url": self.url_a, "story_hash": story_hash}
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json(), {"error": "image not available"})
        self.assertEqual(validate.call_count, 0)
        self.assertEqual(safe.call_count, 0)

    def test_mismatched_feed_id_rejected_without_network(self):
        response, validate, safe = self._get(
            self.client_a,
            {"url": self.url_a, "story_hash": self.story_a.story_hash, "feed_id": self.feed_b.pk},
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json(), {"error": "image not available"})
        self.assertEqual(safe.call_count, 0)

    def test_candidate_index_selects_server_side_candidate(self):
        with mock.patch.object(views, "validate_public_url", side_effect=_fake_validate), mock.patch.object(
            views, "safe_requests_request", return_value=_image_response(self.url_a)
        ) as safe:
            response = self.client_a.get(
                "/imageproxy",
                {"story_hash": self.story_a.story_hash, "candidate": 0},
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(safe.call_count, 1)
        self.assertEqual(safe.call_args[0][1], self.url_a)

    def test_authorized_direct_fetch_has_private_headers(self):
        body = _png_bytes()
        with mock.patch.object(views, "validate_public_url", side_effect=_fake_validate), mock.patch.object(
            views, "safe_requests_request", return_value=_image_response(self.url_a, body=body)
        ) as safe:
            response = self.client_a.get(
                "/imageproxy", {"url": self.url_a, "story_hash": self.story_a.story_hash}
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, body)
        self.assertEqual(response["Content-Type"], "image/png")
        self.assertEqual(response["Cache-Control"], "private, no-store, max-age=0")
        self.assertEqual(response["Pragma"], "no-cache")
        self.assertIn("Cookie", response["Vary"])
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")
        self.assertEqual(response["X-Imageproxy-Route"], "direct")
        self.assertEqual(safe.call_count, 1)
        args, kwargs = safe.call_args
        self.assertEqual(args[0], "GET")
        self.assertEqual(args[1], self.url_a)
        self.assertIsNone(kwargs["route_profile"])
        self.assertFalse(kwargs["allow_redirects"])
        self.assertEqual(kwargs["max_bytes"], views.IMAGE_PROXY_MAX_BYTES + 1)

    def test_redirect_to_private_address_is_rejected_after_first_hop(self):
        redirect = _Response(status=302, headers={"Location": "http://127.0.0.1/private.png"}, url=self.url_a)
        with mock.patch.object(views, "validate_public_url", side_effect=_fake_validate), mock.patch.object(
            views, "safe_requests_request", return_value=redirect
        ) as safe:
            response = self.client_a.get(
                "/imageproxy", {"url": self.url_a, "story_hash": self.story_a.story_hash}
            )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(safe.call_count, 1)
        self.assertTrue(redirect.closed)

    def test_public_redirect_hop_is_revalidated_with_route_guard(self):
        redirect = _Response(
            status=302,
            headers={"Location": "https://cdn2.example.com/final.png"},
            url=self.url_a,
        )
        final = _image_response("https://cdn2.example.com/final.png")
        with mock.patch.object(views, "validate_public_url", side_effect=_fake_validate) as validate, mock.patch.object(
            views, "safe_requests_request", side_effect=[redirect, final]
        ) as safe:
            response = self.client_a.get(
                "/imageproxy", {"url": self.url_a, "story_hash": self.story_a.story_hash}
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(safe.call_count, 2)
        self.assertEqual(safe.call_args_list[1][0][1], "https://cdn2.example.com/final.png")
        self.assertEqual(validate.call_count, 2)
        self.assertTrue(redirect.closed)

    def test_redirect_route_revalidated_when_profile_disabled_mid_flight(self):
        profile = self.make_profile()
        self.bind_route(self.feed_a, profile)
        redirect = _Response(
            status=302,
            headers={"Location": "https://cdn2.example.com/final.png"},
            url=self.url_a,
        )

        def disable_profile(*args, **kwargs):
            NetworkRouteProfile.objects.filter(pk=profile.pk).update(enabled=False)
            cache.delete(models.ROUTE_CACHE_GENERATION_KEY)
            return redirect

        with mock.patch.dict(os.environ, {"RSSNEWS_PROXY_TEST": "s3cret"}), mock.patch.object(
            views, "validate_public_url", side_effect=_fake_validate
        ), mock.patch.object(views, "safe_requests_request", side_effect=disable_profile) as safe:
            response = self.client_a.get(
                "/imageproxy", {"url": self.url_a, "story_hash": self.story_a.story_hash}
            )
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {"error": "image route unavailable"})
        self.assertEqual(safe.call_count, 1)

    def test_disabled_profile_fails_closed_and_legacy_url_cannot_bypass(self):
        profile = self.make_profile(enabled=False)
        self.bind_route(self.feed_a, profile)
        with mock.patch.object(views, "validate_public_url", side_effect=_fake_validate) as validate, mock.patch.object(
            views, "safe_requests_request"
        ) as safe:
            story_response = self.client_a.get(
                "/imageproxy", {"url": self.url_a, "story_hash": self.story_a.story_hash}
            )
            legacy_response = self.client_a.get("/imageproxy", {"url": self.url_a})
        self.assertEqual(story_response.status_code, 503)
        self.assertEqual(legacy_response.status_code, 503)
        self.assertEqual(story_response.json(), {"error": "image route unavailable"})
        self.assertEqual(legacy_response.json(), {"error": "image route unavailable"})
        self.assertEqual(validate.call_count, 0)
        self.assertEqual(safe.call_count, 0)

    def test_legacy_url_uses_story_route_not_caller_feed_id(self):
        profile = self.make_profile()
        self.bind_route(self.feed_a, profile)
        with mock.patch.dict(os.environ, {"RSSNEWS_PROXY_TEST": "s3cret"}), mock.patch.object(
            views, "validate_public_url", side_effect=_fake_validate
        ), mock.patch.object(views, "safe_requests_request", return_value=_image_response(self.url_a)) as safe:
            denied = self.client_b.get("/imageproxy", {"url": self.url_a})
            allowed = self.client_a.get(
                "/imageproxy", {"url": self.url_a, "feed_id": self.feed_b.pk}
            )
        self.assertEqual(denied.status_code, 403)
        self.assertEqual(denied.json(), {"error": "image not available"})
        self.assertEqual(allowed.status_code, 200)
        self.assertEqual(safe.call_count, 1)
        self.assertEqual(safe.call_args.kwargs["route_profile"], profile)
        self.assertEqual(allowed["X-Imageproxy-Route"], "proxy")

    def test_story_request_uses_bound_profile_route(self):
        profile = self.make_profile()
        self.bind_route(self.feed_a, profile)
        with mock.patch.dict(os.environ, {"RSSNEWS_PROXY_TEST": "s3cret"}), mock.patch.object(
            views, "validate_public_url", side_effect=_fake_validate
        ), mock.patch.object(views, "safe_requests_request", return_value=_image_response(self.url_a)) as safe:
            response = self.client_a.get(
                "/imageproxy", {"url": self.url_a, "story_hash": self.story_a.story_hash}
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(safe.call_count, 1)
        self.assertEqual(safe.call_args.kwargs["route_profile"].pk, profile.pk)
        self.assertEqual(response["X-Imageproxy-Route"], "proxy")

    def test_thumb_fallback_uses_trusted_twin_only(self):
        media_url = "https://cdn.example.com/media/123/456"
        story = MStory(
            story_feed_id=self.feed_a.pk,
            story_guid="r31-thumb",
            story_title="Thumb story",
            story_content='<p>Body</p><img src="%s">' % media_url,
            story_permalink="https://a.example/thumb",
            story_date=timezone.now(),
        )
        story.save()
        not_found = _Response(status=404, headers={"Content-Type": "text/html"}, url=media_url)
        twin = _image_response("https://cdn.example.com/thumb/123/456")
        with mock.patch.object(views, "validate_public_url", side_effect=_fake_validate), mock.patch.object(
            views, "safe_requests_request", side_effect=[not_found, twin]
        ) as safe:
            response = self.client_a.get(
                "/imageproxy", {"url": media_url, "story_hash": story.story_hash}
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(safe.call_count, 2)
        self.assertEqual(safe.call_args_list[1][0][1], "https://cdn.example.com/thumb/123/456")
        self.assertEqual(response["X-Imageproxy-Fallback"], "thumb")

    def test_request_without_url_or_candidate_rejected(self):
        response = self.client_a.get("/imageproxy", {"story_hash": self.story_a.story_hash})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json(), {"error": "missing url"})

    def test_anonymous_request_rejected(self):
        anonymous = Client(HTTP_USER_AGENT="r31-anon")
        response = anonymous.get("/imageproxy", {"url": self.url_a})
        self.assertNotEqual(response.status_code, 200)
        self.assertNotIn("X-Imageproxy-Route", response)


    def test_oversize_upstream_response_maps_to_502_not_403(self):
        from utils.url_safety import ResponseTooLargeError

        with mock.patch.object(views, "validate_public_url", side_effect=_fake_validate), mock.patch.object(
            views, "safe_requests_request", side_effect=ResponseTooLargeError("too large")
        ):
            response = self.client_a.get(
                "/imageproxy", {"url": self.url_a, "story_hash": self.story_a.story_hash}
            )
        self.assertEqual(response.status_code, 502)
        self.assertEqual(response.json(), {"error": "image larger than the proxy limit"})
        self.assertIn("no-store", response["Cache-Control"])

class NetworkRouteSettingsTests(StoryFixtureMixin, TestCase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.dict(os.environ, {"RSSNEWS_PROXY_TEST": "s3cret"})
        patcher.start()
        self.addCleanup(patcher.stop)

    def _post(self, client, url, payload):
        return client.post(url, data=payload)

    def test_subscriber_sees_status_but_no_admin_profiles(self):
        response = self.client_a.get("/rss_feeds/feed_network_route/", {"feed_id": self.feed_a.pk})
        data = response.json()
        self.assertEqual(data["code"], 1)
        self.assertFalse(data["is_staff"])
        self.assertFalse(data["can_edit"])
        self.assertEqual(data["profiles"], [])
        self.assertEqual(data["network_route"]["mode"], "direct")
        self.assertEqual(data["network_route"]["available"], True)

    def test_non_subscriber_gets_generic_not_found(self):
        response = self.client_b.get("/rss_feeds/feed_network_route/", {"feed_id": self.feed_a.pk})
        data = response.json()
        self.assertEqual(data["code"], -1)
        self.assertEqual(data["message"], "Feed not found.")
        response = self.client_b.get("/rss_feeds/feed_network_route/", {"feed_id": 999999})
        data = response.json()
        self.assertEqual(data["code"], -1)
        self.assertEqual(data["message"], "Feed not found.")

    def test_staff_sees_profiles_without_secret_value(self):
        profile = self.make_profile()
        response = self.client_staff.get("/rss_feeds/feed_network_route/", {"feed_id": self.feed_a.pk})
        data = response.json()
        self.assertEqual(data["code"], 1)
        self.assertTrue(data["is_staff"])
        self.assertTrue(data["can_edit"])
        self.assertEqual(len(data["profiles"]), 1)
        serialized = data["profiles"][0]
        self.assertEqual(serialized["id"], profile.pk)
        self.assertTrue(serialized["secret_configured"])
        self.assertEqual(serialized["secret_env"], "RSSNEWS_PROXY_TEST")
        self.assertEqual(serialized["proxy_host"], "proxy.example.com")
        self.assertTrue(serialized["available"])
        self.assertNotIn("password", serialized)
        self.assertNotIn("secret", serialized)
        self.assertNotIn("s3cret", response.content.decode())

    def test_subscriber_cannot_modify_shared_routing(self):
        profile = self.make_profile()
        response = self._post(
            self.client_a,
            "/rss_feeds/save_feed_network_route/",
            {"feed_id": self.feed_a.pk, "mode": "profile", "profile_id": profile.pk},
        )
        self.assertEqual(response.json()["code"], -1)
        self.feed_a.refresh_from_db()
        self.assertIsNone(self.feed_a.route_profile_id)

    def test_staff_switch_profile_and_direct_without_touching_fetch_schedule(self):
        profile = self.make_profile()
        self.feed_a.refresh_from_db()
        original_next_update = self.feed_a.next_scheduled_update
        response = self._post(
            self.client_staff,
            "/rss_feeds/save_feed_network_route/",
            {"feed_id": self.feed_a.pk, "mode": "profile", "profile_id": profile.pk},
        )
        data = response.json()
        self.assertEqual(data["code"], 1)
        self.assertTrue(data["changed"])
        self.assertEqual(data["network_route"]["mode"], "proxy")
        self.assertEqual(data["selected_profile_id"], profile.pk)
        self.feed_a.refresh_from_db()
        self.assertEqual(self.feed_a.route_profile_id, profile.pk)
        self.assertEqual(self.feed_a.fetch_interval, 30)
        self.assertEqual(self.feed_a.next_scheduled_update, original_next_update)
        self.assertEqual(Feed.get_for_route(self.feed_a.pk).route_status()["mode"], "proxy")

        response = self._post(
            self.client_staff,
            "/rss_feeds/save_feed_network_route/",
            {"feed_id": self.feed_a.pk, "mode": "direct"},
        )
        data = response.json()
        self.assertEqual(data["code"], 1)
        self.assertEqual(data["network_route"]["mode"], "direct")
        self.feed_a.refresh_from_db()
        self.assertIsNone(self.feed_a.route_profile_id)
        self.assertEqual(Feed.get_for_route(self.feed_a.pk).route_status()["mode"], "direct")

    def test_staff_save_disabled_profile_reports_unavailable(self):
        profile = self.make_profile(enabled=False)
        response = self._post(
            self.client_staff,
            "/rss_feeds/save_feed_network_route/",
            {"feed_id": self.feed_a.pk, "mode": "profile", "profile_id": profile.pk},
        )
        data = response.json()
        self.assertEqual(data["code"], 1)
        self.assertEqual(data["network_route"]["mode"], "unavailable")
        self.assertEqual(data["network_route"]["reason"], "disabled")
        self.assertIn("unavailable", data["message"])
        self.feed_a.refresh_from_db()
        self.assertEqual(self.feed_a.route_profile_id, profile.pk)

    def test_staff_save_rejects_unknown_profile_and_bad_mode(self):
        response = self._post(
            self.client_staff,
            "/rss_feeds/save_feed_network_route/",
            {"feed_id": self.feed_a.pk, "mode": "profile", "profile_id": 999999},
        )
        self.assertEqual(response.json()["code"], -1)
        response = self._post(
            self.client_staff,
            "/rss_feeds/save_feed_network_route/",
            {"feed_id": self.feed_a.pk, "mode": "magic"},
        )
        self.assertEqual(response.json()["code"], -1)
        self.feed_a.refresh_from_db()
        self.assertIsNone(self.feed_a.route_profile_id)

    def test_profile_disable_invalidates_cached_route(self):
        profile = self.make_profile()
        self.bind_route(self.feed_a, profile)
        self.assertEqual(Feed.get_for_route(self.feed_a.pk).route_status()["mode"], "proxy")
        profile.enabled = False
        profile.save()
        route = Feed.get_for_route(self.feed_a.pk).route_status()
        self.assertEqual(route["mode"], "unavailable")
        self.assertEqual(route["reason"], "disabled")

    def test_profile_delete_is_protected_and_explicit_unbind_allows_delete(self):
        profile = self.make_profile()
        self.bind_route(self.feed_a, profile)
        with self.assertRaises(ProtectedError):
            profile.delete()
        self.feed_a.refresh_from_db()
        self.assertEqual(self.feed_a.route_profile_id, profile.pk)
        response = self._post(
            self.client_staff,
            "/rss_feeds/save_feed_network_route/",
            {"feed_id": self.feed_a.pk, "mode": "direct"},
        )
        self.assertEqual(response.json()["code"], 1)
        profile.delete()
        self.assertFalse(NetworkRouteProfile.objects.filter(pk=profile.pk).exists())

    def test_test_endpoint_staff_only_uses_authorized_feed_url_and_rate_limits(self):
        response = self._post(
            self.client_a, "/rss_feeds/test_feed_network_route/", {"feed_id": self.feed_a.pk}
        )
        self.assertEqual(response.json()["code"], -1)

        with mock.patch.object(
            views, "safe_requests_request", return_value=_Response(status=200, headers={"Content-Type": "text/plain"})
        ) as safe:
            first = self._post(
                self.client_staff,
                "/rss_feeds/test_feed_network_route/",
                {"feed_id": self.feed_a.pk, "url": "https://attacker.example/ssrf"},
            )
            second = self._post(
                self.client_staff,
                "/rss_feeds/test_feed_network_route/",
                {"feed_id": self.feed_a.pk},
            )
        data = first.json()
        self.assertEqual(data["code"], 1)
        self.assertTrue(data["ok"])
        self.assertEqual(data["status"], 200)
        self.assertEqual(data["url_host"], "a.example")
        self.assertGreaterEqual(data["elapsed_ms"], 0)
        self.assertEqual(safe.call_count, 1)
        args, kwargs = safe.call_args
        self.assertEqual(args[0], "GET")
        self.assertEqual(args[1], self.feed_a.feed_address)
        self.assertIsNone(kwargs["route_profile"])
        self.assertFalse(kwargs["allow_redirects"])
        self.assertEqual(kwargs["max_bytes"], 65536)
        self.assertEqual(kwargs["timeout"], 10)
        self.assertEqual(second.json()["code"], -1)
        self.assertIn("wait", second.json()["message"].lower())

    def test_test_endpoint_with_profile_records_result(self):
        profile = self.make_profile()
        self.bind_route(self.feed_a, profile)
        with mock.patch.object(
            views, "safe_requests_request", return_value=_Response(status=204, headers={"Content-Type": "text/plain"})
        ) as safe:
            response = self._post(
                self.client_staff, "/rss_feeds/test_feed_network_route/", {"feed_id": self.feed_a.pk}
            )
        data = response.json()
        self.assertEqual(data["code"], 1)
        self.assertTrue(data["ok"])
        self.assertEqual(data["status"], 204)
        self.assertEqual(data["route"], "proxy")
        self.assertEqual(safe.call_args.kwargs["route_profile"].pk, profile.pk)
        profile.refresh_from_db()
        self.assertTrue(profile.last_test_ok)
        self.assertIsNotNone(profile.last_test_at)
        self.assertIsNotNone(profile.last_test_ms)

    def test_test_endpoint_proxy_error_is_reported_without_direct_fallback(self):
        profile = self.make_profile()
        self.bind_route(self.feed_a, profile)
        with mock.patch.object(
            views, "safe_requests_request", side_effect=ProxyRouteError("proxy refused")
        ) as safe:
            response = self._post(
                self.client_staff, "/rss_feeds/test_feed_network_route/", {"feed_id": self.feed_a.pk}
            )
        data = response.json()
        self.assertEqual(data["code"], 1)
        self.assertFalse(data["ok"])
        self.assertIn("route unavailable", data["error"])
        self.assertEqual(safe.call_count, 1)
        profile.refresh_from_db()
        self.assertFalse(profile.last_test_ok)
        self.assertIn("route unavailable", profile.last_test_error)

    def test_test_endpoint_disabled_route_short_circuits(self):
        profile = self.make_profile(enabled=False)
        self.bind_route(self.feed_a, profile)
        with mock.patch.object(views, "safe_requests_request") as safe:
            response = self._post(
                self.client_staff, "/rss_feeds/test_feed_network_route/", {"feed_id": self.feed_a.pk}
            )
        data = response.json()
        self.assertEqual(data["code"], 1)
        self.assertFalse(data["ok"])
        self.assertEqual(data["reason"], "disabled")
        self.assertEqual(safe.call_count, 0)


class FulltextPersistenceTests(StoryFixtureMixin, TestCase):
    def _quality(self, content):
        if isinstance(content, dict):
            content = content.get("content") or content.get("text") or ""
        text = re.sub(r"<[^>]+>", "", content or "")
        text = re.sub(r"\s+", " ", text).strip()
        return {"chars": len(text), "paragraphs": 1, "cjk": 0, "density": 1.0, "score": len(text)}

    def _patch_importer(self, fetch_result=None, fetch_side_effect=None):
        importer = mock.MagicMock()
        importer.story = getattr(self, "story", self.story_a)
        importer._fetch_error = "no_candidates"
        importer.content_quality.side_effect = self._quality
        if fetch_side_effect is not None:
            importer.fetch.side_effect = fetch_side_effect
        else:
            importer.fetch.return_value = fetch_result
        patcher = mock.patch.object(models, "TextImporter", return_value=importer)
        patcher.start()
        self.addCleanup(patcher.stop)
        return importer

    def _newsletter_story(self):
        feed = Feed.objects.create(
            feed_address="newsletter:r31-news",
            feed_title="Newsletter",
            feed_link="https://news.example/",
        )
        UserSubscription.objects.create(user=self.user_a, feed=feed, active=True)
        story = MStory(
            story_feed_id=feed.pk,
            story_guid="r31-news-1",
            story_title="Newsletter story",
            story_content="<p>Short RSS teaser.</p>",
            story_permalink="https://news.example/article",
            story_date=timezone.now(),
        )
        story.save()
        return feed, story

    def test_fetch_persists_fulltext_meta_images_and_reuses_cache(self):
        feed, story = self._newsletter_story()
        self.story = story
        long_body = "Real article sentence with enough detail. " * 40
        candidate = (
            "<p>%s</p><img data-src=\"/lazy.jpg\" src=\"https://cdn.example.com/pic.jpg\" alt=\"pic\">"
            % long_body
        )
        importer = self._patch_importer(
            {"content": candidate, "title": "T", "url": "https://news.example/article", "image": None}
        )
        text = story.fetch_original_text(force=True)
        self.assertIn("Real article sentence with enough detail.", text)
        self.assertIn('src="https://news.example/lazy.jpg"', text)
        importer.fetch.assert_called_once()
        self.assertEqual(importer.fetch.call_args.kwargs.get("skip_save"), True)
        self.assertEqual(importer.fetch.call_args.kwargs.get("return_document"), True)

        story.refresh_from_db()
        stored = zlib.decompress(story.original_text_z).decode()
        self.assertIn("Real article sentence with enough detail.", stored)
        self.assertEqual(story.original_text_meta["status"], "saved")
        self.assertEqual(story.original_text_meta["reason"], "newsletter")
        self.assertIn("https://cdn.example.com/pic.jpg", story.image_urls)
        self.assertIn("https://news.example/lazy.jpg", story.image_urls)

        cached = story.fetch_original_text(force=False)
        self.assertIn("Real article sentence with enough detail.", cached)
        self.assertEqual(importer.fetch.call_count, 1)

    def test_force_refresh_failure_keeps_existing_fulltext_and_marks_refresh_failed(self):
        self.story = self.story_a
        existing = "<p>%s</p>" % ("Saved full article paragraph. " * 60)
        self.story.original_text_z = zlib.compress(existing.encode())
        self.story.original_text_meta = {"status": "saved", "reason": "quality_better"}
        self.story.save()
        self.story.refresh_from_db()

        def fail_fetch(*args, **kwargs):
            self.story.original_text_meta = {"status": "failed", "reason": "network_error"}
            return None

        importer = self._patch_importer(fetch_side_effect=fail_fetch)
        text = self.story.fetch_original_text(force=True)
        self.assertIn("Saved full article paragraph.", text)
        self.assertEqual(importer.fetch.call_count, 1)
        self.story.refresh_from_db()
        self.assertEqual(self.story.original_text_meta["status"], "refresh_failed")
        self.assertEqual(self.story.original_text_meta["reason"], "network_error")
        self.assertIn("Saved full article paragraph.", zlib.decompress(self.story.original_text_z).decode())

    def test_thin_candidate_does_not_replace_rss_or_existing_fulltext(self):
        # RSS body is only stored uncompressed in story_content; baseline must still see it.
        long_rss = "<p>%s</p>" % ("RSS body paragraph with real reporting. " * 80)
        MStory.objects.filter(pk=self.story_a.pk).update(story_content=long_rss, story_content_z=None)
        self.story_a.refresh_from_db()
        self.story = self.story_a
        importer = self._patch_importer(
            {"content": "<p>tiny</p>", "title": "T", "url": "https://a.example/story-a", "image": None}
        )
        text = self.story_a.fetch_original_text(force=True)
        self.assertIsNone(text)
        self.story_a.refresh_from_db()
        self.assertIsNone(self.story_a.original_text_z)
        self.assertEqual(self.story_a.original_text_meta["status"], "kept_existing")
        self.assertEqual(self.story_a.original_text_meta["reason"], "rss_better")
        self.assertEqual(importer.fetch.call_count, 1)

    def test_route_unavailable_skips_fetch_and_keeps_existing(self):
        profile = self.make_profile(enabled=False)
        self.bind_route(self.feed_a, profile)
        existing = "<p>%s</p>" % ("Previously saved full article. " * 40)
        MStory.objects.filter(pk=self.story_a.pk).update(
            original_text_z=zlib.compress(existing.encode()),
            original_text_meta={"status": "saved", "reason": "quality_better"},
        )
        self.story_a.refresh_from_db()
        self.story = self.story_a
        importer = self._patch_importer(
            {"content": "<p>new candidate</p>", "title": "T", "url": "https://a.example/story-a", "image": None}
        )
        text = self.story_a.fetch_original_text(force=True)
        self.assertIn("Previously saved full article.", text)
        self.assertEqual(importer.fetch.call_count, 0)
        self.story_a.refresh_from_db()
        self.assertEqual(self.story_a.original_text_meta["status"], "refresh_failed")
        self.assertEqual(self.story_a.original_text_meta["reason"], "route_unavailable")
        self.assertIn("Previously saved full article.", zlib.decompress(self.story_a.original_text_z).decode())

    def test_original_text_endpoint_sanitizes_and_reports_route(self):
        feed, story = self._newsletter_story()
        self.story = story
        candidate = (
            "<p>%s</p><img data-src=\"/lazy.jpg\"><script>alert(1)</script>"
            % ("Endpoint body sentence for the reader. " * 40)
        )
        self._patch_importer(
            {"content": candidate, "title": "T", "url": "https://news.example/article", "image": None}
        )
        response = self.client_a.get("/rss_feeds/original_text/", {"story_hash": story.story_hash, "force": 1})
        data = response.json()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(data.get("result"), "ok", data)
        self.assertIn('src="https://news.example/lazy.jpg"', data["original_text"])
        self.assertNotIn("<script", data["original_text"])
        self.assertNotIn("data-src", data["original_text"])
        self.assertFalse(data["refresh_failed"])
        self.assertFalse(data["failed"])
        self.assertEqual(data["feed_route"]["mode"], "direct")
        self.assertEqual(data["original_text_meta"]["status"], "saved")

    def test_original_text_endpoint_reports_refresh_failed_with_saved_text(self):
        existing = "<p>%s</p>" % ("Saved body remains readable. " * 40)
        MStory.objects.filter(pk=self.story_a.pk).update(
            original_text_z=zlib.compress(existing.encode()),
            original_text_meta={"status": "refresh_failed", "reason": "network_error"},
        )
        self.story_a.refresh_from_db()
        self.story = self.story_a
        self._patch_importer(fetch_side_effect=lambda *a, **k: None)
        response = self.client_a.get(
            "/rss_feeds/original_text/", {"story_hash": self.story_a.story_hash, "force": 1}
        )
        data = response.json()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(data.get("result"), "ok", data)
        self.assertIn("Saved body remains readable.", data["original_text"])
        self.assertTrue(data["refresh_failed"])
        self.assertFalse(data["failed"])
        self.assertEqual(data["original_text_meta"]["status"], "refresh_failed")

    def test_original_text_endpoint_denies_unsubscribed_user(self):
        response = self.client_b.get("/rss_feeds/original_text/", {"story_hash": self.story_a.story_hash})
        data = response.json()
        self.assertEqual(data["code"], -1)
        self.assertEqual(data["message"], "Story not found.")
        self.assertIsNone(data["original_text"])



    def test_original_story_requires_authorized_story(self):
        with mock.patch.object(MStory, "fetch_original_page", return_value="<html>page</html>") as fetch:
            denied = self.client_staff.get(
                "/rss_feeds/original_story/", {"story_hash": self.story_a.story_hash}
            )
            self.assertEqual(denied.status_code, 404)
            self.assertEqual(fetch.call_count, 0)
            ok = self.client_a.get("/rss_feeds/original_story/", {"story_hash": self.story_a.story_hash})
            self.assertEqual(ok.status_code, 200)
            self.assertEqual(fetch.call_count, 1)
        response = self.client_a.get(
            "/rss_feeds/original_story/", {"story_hash": self.story_a.story_hash, "force": 1}
        )
        self.assertIn("no-store", response.get("Cache-Control", ""))

    def test_original_page_fetch_fails_closed_for_proxy_and_unavailable_routes(self):
        profile = self.make_profile()
        self.bind_route(self.feed_a, profile)
        with mock.patch.dict(os.environ, {"RSSNEWS_PROXY_TEST": "secret"}), mock.patch(
            "apps.rss_feeds.page_importer.PageImporter"
        ) as importer:
            self.story_a.fetch_original_page(force=True)
            self.assertEqual(importer.call_count, 0)
            profile.enabled = False
            profile.save()
            self.story_a.fetch_original_page(force=True)
            self.assertEqual(importer.call_count, 0)
        # Cached page is still served when the route cannot fetch.
        MStory.objects.filter(pk=self.story_a.pk).update(
            original_page_z=zlib.compress(b"<html>cached page</html>")
        )
        self.story_a.refresh_from_db()
        cached = self.story_a.fetch_original_page(force=True)
        self.assertEqual(cached, "<html>cached page</html>")

    def test_story_changes_requires_authorized_story(self):
        denied = self.client_staff.get("/rss_feeds/story_changes", {"story_hash": self.story_a.story_hash})
        self.assertEqual(denied.status_code, 200)
        self.assertEqual(denied.json().get("code"), -1)
        ok = self.client_a.get("/rss_feeds/story_changes", {"story_hash": self.story_a.story_hash})
        self.assertEqual(ok.status_code, 200)
        self.assertIn("story", ok.json())

    def test_original_story_proxy_route_does_not_fetch_directly(self):
        profile = self.make_profile()
        self.bind_route(self.feed_a, profile)
        with mock.patch.dict(os.environ, {"RSSNEWS_PROXY_TEST": "secret"}), mock.patch(
            "apps.rss_feeds.page_importer.PageImporter"
        ) as importer:
            response = self.client_a.get(
                "/rss_feeds/original_story/", {"story_hash": self.story_a.story_hash, "force": 1}
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b"")
        self.assertEqual(importer.call_count, 0)

class StarredFulltextTests(StoryFixtureMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.starred = MStarredStory(
            user_id=self.user_b.pk,
            starred_date=timezone.now(),
            story_feed_id=self.feed_a.pk,
            story_date=timezone.now(),
            story_title="Starred story",
            story_content="<p>Short starred teaser.</p>",
            story_permalink="https://a.example/starred",
            story_guid="r31-starred-1",
        )
        self.starred.save()
        self.starred.refresh_from_db()

    def _quality(self, content):
        if isinstance(content, dict):
            content = content.get("content") or content.get("text") or ""
        text = re.sub(r"<[^>]+>", "", content or "")
        text = re.sub(r"\s+", " ", text).strip()
        return {"chars": len(text), "paragraphs": 1, "cjk": 0, "density": 1.0, "score": len(text)}

    def _patch_importer(self, fetch_result=None, fetch_side_effect=None):
        importer = mock.MagicMock()
        importer.story = self.starred
        importer._fetch_error = "no_candidates"
        importer.content_quality.side_effect = self._quality
        if fetch_side_effect is not None:
            importer.fetch.side_effect = fetch_side_effect
        else:
            importer.fetch.return_value = fetch_result
        patcher = mock.patch.object(models, "TextImporter", return_value=importer)
        patcher.start()
        self.addCleanup(patcher.stop)
        return importer

    def test_starred_fetch_persists_meta_images_and_reuses_cache(self):
        body = "Starred article paragraph with real content. " * 50
        candidate = (
            '<p>%s</p><img data-src="/starred-lazy.jpg" src="https://cdn.example.com/starred.jpg">' % body
        )
        importer = self._patch_importer(
            {"content": candidate, "title": "T", "url": "https://a.example/starred", "image": None}
        )
        text = self.starred.fetch_original_text(force=True)
        self.assertIn("Starred article paragraph with real content.", text)
        self.assertIn('src="https://a.example/starred-lazy.jpg"', text)
        self.assertEqual(importer.fetch.call_args.kwargs.get("skip_save"), True)
        fresh = MStarredStory.objects.get(pk=self.starred.pk)
        stored = zlib.decompress(fresh.original_text_z).decode()
        self.assertIn("Starred article paragraph with real content.", stored)
        self.assertEqual(fresh.original_text_meta["status"], "saved")
        self.assertIn("https://cdn.example.com/starred.jpg", fresh.image_urls)
        self.assertIn("https://a.example/starred-lazy.jpg", fresh.image_urls)
        cached = self.starred.fetch_original_text(force=False)
        self.assertIn("Starred article paragraph with real content.", cached)
        self.assertEqual(importer.fetch.call_count, 1)

    def test_starred_refresh_failure_keeps_existing_text(self):
        existing = "<p>%s</p>" % ("Starred saved full article. " * 60)
        MStarredStory.objects.filter(pk=self.starred.pk).update(
            original_text_z=zlib.compress(existing.encode()),
            original_text_meta={"status": "saved", "reason": "quality_better"},
        )
        self.starred.refresh_from_db()
        self._patch_importer(fetch_side_effect=lambda *a, **k: None)
        text = self.starred.fetch_original_text(force=True)
        self.assertIn("Starred saved full article.", text)
        fresh = MStarredStory.objects.get(pk=self.starred.pk)
        self.assertEqual(fresh.original_text_meta["status"], "refresh_failed")
        self.assertIn("Starred saved full article.", zlib.decompress(fresh.original_text_z).decode())

    def test_starred_route_unavailable_skips_fetch(self):
        profile = self.make_profile(enabled=False)
        self.bind_route(self.feed_a, profile)
        existing = "<p>%s</p>" % ("Starred cached full article. " * 40)
        MStarredStory.objects.filter(pk=self.starred.pk).update(
            original_text_z=zlib.compress(existing.encode()),
            original_text_meta={"status": "saved", "reason": "quality_better"},
        )
        self.starred.refresh_from_db()
        importer = self._patch_importer(
            {"content": "<p>candidate</p>", "title": "T", "url": "https://a.example/starred", "image": None}
        )
        text = self.starred.fetch_original_text(force=True)
        self.assertIn("Starred cached full article.", text)
        self.assertEqual(importer.fetch.call_count, 0)
        fresh = MStarredStory.objects.get(pk=self.starred.pk)
        self.assertEqual(fresh.original_text_meta["status"], "refresh_failed")
        self.assertEqual(fresh.original_text_meta["reason"], "route_unavailable")

    def test_original_text_endpoint_serves_starred_story_to_owner_only(self):
        body = "Starred endpoint paragraph for reader. " * 40
        candidate = '<p>%s</p><img data-src="/lazy-star.jpg">' % body
        self._patch_importer(
            {"content": candidate, "title": "T", "url": "https://a.example/starred", "image": None}
        )
        response = self.client_b.get(
            "/rss_feeds/original_text/", {"story_hash": self.starred.story_hash, "force": 1}
        )
        data = response.json()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(data.get("result"), "ok", data)
        self.assertIn("Starred endpoint paragraph for reader.", data["original_text"])
        self.assertIn('src="https://a.example/lazy-star.jpg"', data["original_text"])
        self.assertEqual(data["original_text_meta"]["status"], "saved")
        self.assertFalse(data["refresh_failed"])
        fresh = MStarredStory.objects.get(pk=self.starred.pk)
        self.assertIsNotNone(fresh.original_text_z)

        other = self.client_staff
        denied = other.get("/rss_feeds/original_text/", {"story_hash": self.starred.story_hash})
        denied_data = denied.json()
        self.assertEqual(denied_data["code"], -1)
        self.assertEqual(denied_data["message"], "Story not found.")


class MediaExtractionTests(SimpleTestCase):
    def test_extract_lazy_srcset_picture_noscript_and_relative_urls(self):
        html = (
            '<p><img src="data:image/gif;base64,R0lGOD" data-src="/lazy.jpg" alt="lazy"></p>'
            '<picture><source srcset="https://cdn.example.com/p.webp 1x, https://cdn.example.com/p2.webp 2x">'
            '<img src="https://cdn.example.com/fallback.jpg"></picture>'
            '<noscript><img src="https://cdn.example.com/noscript.jpg"></noscript>'
            '<img src="//cdn.example.com/proto.jpg">'
            '<img src="https://cdn.example.com/placeholder/undefined">'
            '<img src="https://feedburner.com/~r/x.jpg">'
            '<img data-original="relative/original.png">'
        )
        urls = extract_media_urls_from_html(html, "https://site.example/articles/one")
        self.assertEqual(
            urls,
            [
                "https://site.example/lazy.jpg",
                "https://cdn.example.com/p.webp",
                "https://cdn.example.com/p2.webp",
                "https://cdn.example.com/fallback.jpg",
                "https://cdn.example.com/noscript.jpg",
                "https://cdn.example.com/proto.jpg",
                "https://site.example/articles/relative/original.png",
            ],
        )

    def test_normalize_media_html_promotes_images_and_survives_sanitizer(self):
        from utils.story_functions import sanitize_story_html

        html = (
            '<p><img src="data:image/gif;base64,R0lGOD" data-src="/lazy.jpg" srcset="https://cdn.example.com/big.jpg 2x" alt="x"></p>'
            '<picture><source srcset="https://cdn.example.com/p.webp 1x"><img src="/rel/d.jpg"></picture>'
            '<noscript><img src="https://cdn.example.com/noscript.jpg"></noscript>'
        )
        normalized = normalize_media_html(html, "https://site.example/articles/one")
        self.assertIn('src="https://site.example/lazy.jpg"', normalized)
        self.assertIn('src="https://site.example/rel/d.jpg"', normalized)
        self.assertIn('src="https://cdn.example.com/noscript.jpg"', normalized)
        self.assertNotIn("data-src", normalized)
        self.assertNotIn("srcset", normalized)
        self.assertNotIn("<picture", normalized)
        self.assertNotIn("<noscript", normalized)
        sanitized = sanitize_story_html(normalized)
        self.assertIn('src="https://site.example/lazy.jpg"', sanitized)
        self.assertIn('src="https://site.example/rel/d.jpg"', sanitized)

    def test_normalize_media_html_leaves_plain_markup_untouched(self):
        html = '<p>Hello</p><img src="https://cdn.example.com/a.jpg" alt="a">'
        self.assertEqual(normalize_media_html(html, "https://site.example/"), html)

    def test_extract_image_urls_force_rebuilds_and_text_mode_keeps_absolute_urls(self):
        story = MStory(
            story_permalink="https://site.example/article",
            story_content='<p><img src="https://cdn.example.com/rss.jpg"></p>',
            image_urls=["https://stale.example/old.jpg"],
        )
        urls = story.extract_image_urls(force=True)
        self.assertEqual(urls, ["https://cdn.example.com/rss.jpg"])

        story.original_text_z = zlib.compress(
            b'<p><img data-src="https://cdn.example.com/full-lazy.jpg" src="https://cdn.example.com/full.jpg"></p>'
            b'<img src="/relative-full.jpg">'
        )
        urls = story.extract_image_urls(force=True, text=True)
        self.assertIn("https://cdn.example.com/full-lazy.jpg", urls)
        self.assertIn("https://cdn.example.com/full.jpg", urls)
        self.assertIn("https://site.example/relative-full.jpg", urls)
        self.assertNotIn("https://stale.example/old.jpg", urls)

    def test_feed_canonical_includes_network_route(self):
        route = models.DIRECT_ROUTE
        self.assertEqual(route["mode"], "direct")
        self.assertEqual(route["available"], True)
