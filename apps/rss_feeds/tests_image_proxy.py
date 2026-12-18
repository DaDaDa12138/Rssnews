"""The image proxy is the one place where a feed-controlled URL is fetched with a
fake-IP allowance. These tests pin the boundary: the allowance is per request, the
body is capped, and a refused hop never reaches the caller as a 200."""

import io
from unittest import mock

from django.test import SimpleTestCase
from PIL import Image

from apps.rss_feeds import views
from utils.url_safety import UnsafeUrlError


def _png_bytes(size=(8, 8)):
    buffer = io.BytesIO()
    Image.new("RGB", size, (12, 34, 56)).save(buffer, format="PNG")
    return buffer.getvalue()


class _Response:
    def __init__(self, status=200, headers=None, body=b"x" * 2048, url="https://cdn.example.com/a.png"):
        self.status_code = status
        self.headers = headers or {}
        self._body = body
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


class ImageProxyValidationTests(SimpleTestCase):
    def test_loopback_and_metadata_are_rejected(self):
        for url in ("http://127.0.0.1/a.png", "http://169.254.169.254/a.png", "http://10.0.0.5/a.png"):
            with self.subTest(url=url):
                with self.assertRaises(UnsafeUrlError):
                    views._image_proxy_validate(url)

    def test_fake_ip_range_is_allowed_for_the_proxy_only(self):
        parsed = views._image_proxy_validate("http://198.18.0.7/a.png")
        self.assertEqual(parsed.hostname, "198.18.0.7")

    def test_non_http_scheme_is_rejected(self):
        with self.assertRaises(UnsafeUrlError):
            views._image_proxy_validate("file:///etc/passwd")


class ImageProxyFetchTests(SimpleTestCase):
    def test_fetch_uses_the_pinned_transport_with_the_allowance_and_cap(self):
        with mock.patch.object(views, "safe_requests_request", return_value=_Response()) as safe:
            views._image_proxy_get("http://198.18.0.7/a.png")
        kwargs = safe.call_args.kwargs
        self.assertEqual(kwargs["allowed_networks"], [views.IMAGE_PROXY_ALLOWED_NETWORK])
        self.assertEqual(kwargs["max_bytes"], views.IMAGE_PROXY_MAX_BYTES + 1)
        self.assertFalse(kwargs["allow_redirects"])

    def test_redirect_is_followed_through_the_pinned_transport(self):
        redirect = _Response(status=302, headers={"Location": "http://198.18.0.8/b.png"})
        final = _Response(body=b"y" * 2048)
        with mock.patch.object(views, "safe_requests_request", side_effect=[redirect, final]) as safe:
            response = views._image_proxy_get("http://198.18.0.7/a.png")
        self.assertIs(response, final)
        self.assertEqual(safe.call_count, 2)
        self.assertEqual(safe.call_args.args[1], "http://198.18.0.8/b.png")

    def test_unsafe_redirect_is_reported_as_forbidden(self):
        with mock.patch.object(views, "safe_requests_request", side_effect=UnsafeUrlError("private")):
            result = views._image_proxy_attempt("http://198.18.0.7/a.png")
        self.assertFalse(result["ok"])
        self.assertEqual(result["status"], 403)

    def test_declared_oversize_body_is_refused_before_reading(self):
        response = _Response(headers={"Content-Type": "image/png", "Content-Length": str(views.IMAGE_PROXY_MAX_BYTES + 10)})
        with mock.patch.object(views, "_image_proxy_get", return_value=response):
            result = views._image_proxy_attempt("http://198.18.0.7/a.png")
        self.assertFalse(result["ok"])
        self.assertEqual(result["status"], 502)
        self.assertIn("larger", result["reason"])

    def test_non_image_content_type_is_refused(self):
        response = _Response(headers={"Content-Type": "text/html"})
        with mock.patch.object(views, "_image_proxy_get", return_value=response):
            result = views._image_proxy_attempt("http://198.18.0.7/a.png")
        self.assertEqual(result["status"], 502)

    def test_tiny_body_is_refused(self):
        response = _Response(headers={"Content-Type": "image/png"}, body=b"x")
        with mock.patch.object(views, "_image_proxy_get", return_value=response):
            result = views._image_proxy_attempt("http://198.18.0.7/a.png")
        self.assertEqual(result["status"], 502)

    def test_valid_image_is_returned(self):
        response = _Response(headers={"Content-Type": "image/png"}, body=_png_bytes())
        with mock.patch.object(views, "_image_proxy_get", return_value=response):
            result = views._image_proxy_attempt("http://198.18.0.7/a.png")
        self.assertTrue(result["ok"])
        self.assertEqual(result["content_type"], "image/png")
        self.assertEqual(len(result["body"]), len(_png_bytes()))

    def test_small_valid_image_is_not_rejected_by_byte_count(self):
        response = _Response(headers={"Content-Type": "image/png"}, body=_png_bytes((2, 2)))
        with mock.patch.object(views, "_image_proxy_get", return_value=response):
            result = views._image_proxy_attempt("http://198.18.0.7/a.png")
        self.assertTrue(result["ok"])
        self.assertEqual(result["body"], _png_bytes((2, 2)))

    def test_html_page_with_image_content_type_is_refused(self):
        response = _Response(headers={"Content-Type": "image/png"}, body=b"<html>challenge</html>")
        with mock.patch.object(views, "_image_proxy_get", return_value=response):
            result = views._image_proxy_attempt("http://198.18.0.7/a.png")
        self.assertFalse(result["ok"])
        self.assertIn("decode", result["reason"])

    def test_truncated_image_is_refused(self):
        png = _png_bytes()
        response = _Response(headers={"Content-Type": "image/png"}, body=png[: len(png) // 2])
        with mock.patch.object(views, "_image_proxy_get", return_value=response):
            result = views._image_proxy_attempt("http://198.18.0.7/a.png")
        self.assertFalse(result["ok"])
