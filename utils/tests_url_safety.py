"""Regression tests for the outbound-URL guard.

The feed fetcher, feed discovery, page importer and icon importer all reach the
public internet on behalf of a URL the user (or a feed) supplied, so these tests
pin the behaviour that keeps those requests away from loopback, RFC1918 and the
cloud metadata address.
"""

import unittest
from unittest import mock

from django.test import SimpleTestCase, override_settings

from utils import feedfinder_pilgrim, url_safety

PUBLIC_IP = "93.184.216.34"


class _Sock:
    def __init__(self, address):
        self.address = address

    def getpeername(self):
        return self.address


class _Connection:
    def __init__(self, address):
        self.sock = _Sock(address)


class _Raw:
    def __init__(self, address):
        self._connection = _Connection(address)


class _FakeResponse:
    def __init__(self, address=None, status_code=200, headers=None, url="https://example.com/"):
        self.status_code = status_code
        self.headers = headers or {}
        self.url = url
        self.closed = False
        self._content = b"<html></html>"
        self._content_consumed = True
        if address is not None:
            self.raw = _Raw(address)

    @property
    def content(self):
        return self._content

    @property
    def text(self):
        return self._content.decode("utf-8", "replace")

    @property
    def is_redirect(self):
        return self.status_code in (301, 302, 303, 307, 308) and "Location" in self.headers

    def close(self):
        self.closed = True


class _FakeCffiResponse:
    """Minimal curl_cffi streaming response stand-in."""

    def __init__(
        self,
        chunks=(b"<html></html>",),
        status_code=200,
        headers=None,
        url="https://example.com/feed",
        primary_ip=None,
    ):
        self.status_code = status_code
        self.reason = "OK"
        self.headers = headers or {}
        self.url = url
        self.primary_ip = primary_ip
        self.http_version = "HTTP/1.1"
        self._chunks = list(chunks)
        self.closed = False

    def iter_content(self):
        for chunk in self._chunks:
            yield chunk

    @property
    def content(self):
        return b"".join(self._chunks)

    def close(self):
        self.closed = True


class _PlainSession:
    """Minimal requests.Session stand-in that records how it was configured."""

    instances = []

    def __init__(self):
        self.trust_env = True
        self.proxies = {}
        self.requests = []
        self.closed = False
        _PlainSession.instances.append(self)

    def request(self, method, url, **kwargs):
        self.requests.append((method, url, kwargs))
        return _FakeResponse()

    def close(self):
        self.closed = True


@mock.patch.object(
    url_safety,
    "_resolve_hostname",
    return_value={url_safety.ipaddress.ip_address(PUBLIC_IP)},
)
class PeerAddressTests(SimpleTestCase):
    def test_private_peer_is_rejected_and_closed(self, _resolve):
        response = _FakeResponse(address=("10.0.0.5", 443))
        with self.assertRaises(url_safety.UnsafeUrlError):
            url_safety._verify_peer_address(response, "https://example.com/")
        self.assertTrue(response.closed)

    def test_metadata_peer_is_rejected(self, _resolve):
        response = _FakeResponse(address=("169.254.169.254", 80))
        with self.assertRaises(url_safety.UnsafeUrlError):
            url_safety._verify_peer_address(response, "http://example.com/")
        self.assertTrue(response.closed)

    def test_public_peer_is_accepted(self, _resolve):
        response = _FakeResponse(address=(PUBLIC_IP, 443))
        url_safety._verify_peer_address(response, "https://example.com/")
        self.assertFalse(response.closed)

    def test_transport_without_socket_fails_closed(self, _resolve):
        response = _FakeResponse()
        self.assertIsNone(url_safety._peer_ip_from_response(response))
        with self.assertRaises(url_safety.UnsafeUrlError):
            url_safety._verify_peer_address(response, "https://example.com/")
        self.assertTrue(response.closed)

    @override_settings(SSRF_VERIFY_PEER_ADDRESS=False)
    def test_transport_without_socket_is_skipped_only_when_opted_out(self, _resolve):
        response = _FakeResponse()
        url_safety._verify_peer_address(response, "https://example.com/")
        self.assertFalse(response.closed)

    def test_safe_request_checks_the_connected_peer(self, _resolve):
        response = _FakeResponse(address=("127.0.0.1", 8000))
        with mock.patch.object(url_safety, "_browser_request", return_value=response):
            with self.assertRaises(url_safety.UnsafeUrlError):
                url_safety.safe_requests_get("http://example.com/feed")

    def test_safe_request_returns_public_peer(self, _resolve):
        response = _FakeResponse(address=(PUBLIC_IP, 443))
        with mock.patch.object(url_safety, "_browser_request", return_value=response):
            result = url_safety.safe_requests_get("https://example.com/feed")
        self.assertIs(result, response)
        self.assertFalse(result.closed)


class PinnedResolveTests(SimpleTestCase):
    def test_browser_request_pins_the_validated_address(self):
        calls = {}

        class _Curl:
            def setopt(self, option, value):
                calls["option"] = option
                calls["value"] = value

        cffi_response = _FakeCffiResponse(primary_ip=PUBLIC_IP)

        class _Session:
            def __init__(self, **kwargs):
                calls["session_kwargs"] = kwargs
                self.curl = _Curl()

            def request(self, method, url, **kwargs):
                calls["request_kwargs"] = kwargs
                return cffi_response

            def close(self):
                calls["closed"] = True

        with mock.patch.object(url_safety, "curl_cffi_requests") as cffi:
            cffi.Session = _Session
            with mock.patch.object(
                url_safety,
                "resolve_public_address",
                return_value=("example.com", 443, [PUBLIC_IP]),
            ):
                response = url_safety._browser_request("GET", "https://example.com/feed")
        self.assertIn("example.com:443:93.184.216.34", calls["value"])
        self.assertFalse(calls["session_kwargs"]["trust_env"])
        self.assertTrue(calls["closed"])
        self.assertTrue(calls["request_kwargs"]["stream"])
        self.assertFalse(calls["request_kwargs"]["allow_redirects"])
        self.assertEqual(response._peer_ip, PUBLIC_IP)
        self.assertEqual(response.content, b"<html></html>")
        self.assertTrue(cffi_response.closed)

    def test_dual_stack_falls_back_to_next_pinned_address(self):
        calls = []

        class _Curl:
            def setopt(self, option, value):
                self.value = value

        class _Session:
            def __init__(self, **kwargs):
                self.curl = _Curl()
                self.index = len(calls)

            def request(self, method, url, **kwargs):
                calls.append(self.curl.value)
                if self.index == 0:
                    raise url_safety.CurlCffiRequestException("IPv4 route unavailable")
                return _FakeCffiResponse(primary_ip="93.184.216.34")

            def close(self):
                pass

        with mock.patch.object(url_safety, "curl_cffi_requests") as cffi:
            cffi.Session = _Session
            with mock.patch.object(
                url_safety,
                "resolve_public_address",
                return_value=(
                    "example.com",
                    443,
                    [
                        url_safety.ipaddress.ip_address("2606:4700:10::6814:179a"),
                        url_safety.ipaddress.ip_address(PUBLIC_IP),
                    ],
                ),
            ):
                response = url_safety._browser_request("GET", "https://example.com/feed")
        self.assertEqual(
            calls,
            [
                ["example.com:443:93.184.216.34"],
                ["example.com:443:[2606:4700:10::6814:179a]"],
            ],
        )
        self.assertEqual(response.status_code, 200)

    def test_resolve_returns_only_validated_addresses(self):
        with mock.patch.object(
            url_safety,
            "_resolve_hostname",
            return_value={url_safety.ipaddress.ip_address(PUBLIC_IP)},
        ):
            host, port, addresses = url_safety.resolve_public_address("https://example.com/")
        self.assertEqual((host, port), ("example.com", 443))
        self.assertEqual([str(a) for a in addresses], [PUBLIC_IP])


class ValidatePublicUrlTests(SimpleTestCase):
    def test_loopback_and_metadata_are_blocked(self):
        for url in (
            "http://127.0.0.1/feed",
            "http://169.254.169.254/latest/meta-data/",
            "http://10.0.0.1/feed",
            "http://[::1]/feed",
        ):
            with self.subTest(url=url):
                with self.assertRaises(url_safety.UnsafeUrlError):
                    url_safety.validate_public_url(url)

    def test_public_ip_literal_is_allowed(self):
        self.assertEqual(
            url_safety.validate_public_url("http://93.184.216.34/feed"),
            "http://93.184.216.34/feed",
        )

    def test_non_http_scheme_is_blocked(self):
        for url in ("file:///etc/passwd", "gopher://127.0.0.1:6379/", "ftp://example.com/x"):
            with self.subTest(url=url):
                with self.assertRaises(url_safety.UnsafeUrlError):
                    url_safety.validate_public_url(url)

    @override_settings(SSRF_ALLOWED_NETWORKS=["198.18.0.0/15"])
    def test_operator_allowed_network_is_honoured(self):
        self.assertEqual(
            url_safety.validate_public_url("http://198.18.0.7/feed"),
            "http://198.18.0.7/feed",
        )


@mock.patch.object(
    url_safety,
    "_resolve_hostname",
    return_value={url_safety.ipaddress.ip_address(PUBLIC_IP)},
)
class NoPrivateRequestTests(SimpleTestCase):
    """A refused hop must never reach the transport for the private target."""

    def test_redirect_to_loopback_never_calls_the_transport_twice(self, _resolve):
        redirect = _FakeResponse(
            status_code=302,
            headers={"Location": "http://127.0.0.1:9/secret"},
            url="https://example.com/feed",
        )
        with mock.patch.object(url_safety, "_browser_request", return_value=redirect) as transport:
            with self.assertRaises(url_safety.UnsafeUrlError):
                url_safety.safe_requests_get("https://example.com/feed")
        self.assertEqual(transport.call_count, 1)
        self.assertTrue(redirect.closed)

    def test_private_peer_is_closed_before_the_body_is_read(self, _resolve):
        response = _FakeResponse(address=("127.0.0.1", 80))
        with mock.patch.object(url_safety, "_browser_request", return_value=response):
            with self.assertRaises(url_safety.UnsafeUrlError):
                url_safety.safe_requests_get("https://example.com/feed")
        self.assertTrue(response.closed)


@mock.patch.object(
    url_safety,
    "_resolve_hostname",
    return_value={url_safety.ipaddress.ip_address(PUBLIC_IP)},
)
class RedirectRevalidationTests(SimpleTestCase):
    def test_redirect_to_private_address_is_blocked(self, _resolve):
        redirect = _FakeResponse(
            status_code=302,
            headers={"Location": "http://127.0.0.1:8000/secret"},
            url="https://example.com/feed",
        )
        with mock.patch.object(url_safety, "_browser_request", return_value=redirect):
            with self.assertRaises(url_safety.UnsafeUrlError):
                url_safety.safe_requests_get("https://example.com/feed")
        self.assertTrue(redirect.closed)


class RobotsGatekeeperTests(SimpleTestCase):
    def test_robots_txt_is_fetched_through_the_safe_client(self):
        response = _FakeResponse()
        response.status_code = 200
        response._content = b"User-agent: *\nDisallow: /private\n"
        gatekeeper = feedfinder_pilgrim.URLGatekeeper()
        with mock.patch.object(
            feedfinder_pilgrim, "safe_requests_get", return_value=response
        ) as safe_get:
            self.assertFalse(gatekeeper.can_fetch("https://example.com/private"))
            self.assertTrue(gatekeeper.can_fetch("https://example.com/public"))
        safe_get.assert_called_once()
        self.assertEqual(safe_get.call_args[0][0], "https://example.com/robots.txt")

    def test_unreachable_robots_txt_allows_the_fetch(self):
        gatekeeper = feedfinder_pilgrim.URLGatekeeper()
        with mock.patch.object(
            feedfinder_pilgrim, "safe_requests_get", side_effect=OSError("boom")
        ):
            self.assertTrue(gatekeeper.can_fetch("https://example.com/feed"))


class TransportDowngradeTests(SimpleTestCase):
    """A failed pinned transport must not silently become an unpinned request."""

    def _cffi_session_that_fails(self):
        class _Curl:
            def setopt(self, option, value):
                pass

        class _Session:
            def __init__(self, **kwargs):
                self.curl = _Curl()

            def request(self, method, url, **kwargs):
                raise url_safety.CurlCffiRequestException("tls handshake failed")

            def close(self):
                pass

        return _Session

    def test_cffi_failure_is_refused_by_default(self):
        _PlainSession.instances = []
        with mock.patch.object(url_safety, "curl_cffi_requests") as cffi:
            cffi.Session = self._cffi_session_that_fails()
            with mock.patch.object(
                url_safety,
                "resolve_public_address",
                return_value=("example.com", 443, [PUBLIC_IP]),
            ):
                with mock.patch.object(url_safety.requests, "Session", _PlainSession):
                    with self.assertRaises(url_safety.UnsafeUrlError):
                        url_safety._browser_request("GET", "https://example.com/feed")
        self.assertEqual(_PlainSession.instances, [])

    @override_settings(SSRF_ALLOW_UNPINNED_FALLBACK=True)
    def test_cffi_failure_falls_back_only_when_opted_in(self):
        _PlainSession.instances = []
        with mock.patch.object(url_safety, "curl_cffi_requests") as cffi:
            cffi.Session = self._cffi_session_that_fails()
            with mock.patch.object(
                url_safety,
                "resolve_public_address",
                return_value=("example.com", 443, [PUBLIC_IP]),
            ):
                with mock.patch.object(url_safety.requests, "Session", _PlainSession):
                    url_safety._browser_request("GET", "https://example.com/feed")
        self.assertEqual(len(_PlainSession.instances), 1)
        session = _PlainSession.instances[0]
        self.assertFalse(session.trust_env)
        self.assertEqual(len(session.requests), 1)
        self.assertTrue(session.requests[0][2]["stream"])
        self.assertNotIn("proxies", session.requests[0][2])

    def test_missing_curl_cffi_is_refused_by_default(self):
        _PlainSession.instances = []
        with mock.patch.object(url_safety, "curl_cffi_requests", None):
            with mock.patch.object(
                url_safety,
                "resolve_public_address",
                return_value=("example.com", 443, [PUBLIC_IP]),
            ):
                with mock.patch.object(url_safety.requests, "Session", _PlainSession):
                    with self.assertRaises(url_safety.UnsafeUrlError):
                        url_safety._browser_request("GET", "https://example.com/feed")
        self.assertEqual(_PlainSession.instances, [])

    @override_settings(SSRF_ALLOW_UNPINNED_TRANSPORT=True)
    def test_missing_curl_cffi_is_allowed_only_when_opted_in(self):
        _PlainSession.instances = []
        with mock.patch.object(url_safety, "curl_cffi_requests", None):
            with mock.patch.object(
                url_safety,
                "resolve_public_address",
                return_value=("example.com", 443, [PUBLIC_IP]),
            ):
                with mock.patch.object(url_safety.requests, "Session", _PlainSession):
                    url_safety._browser_request("GET", "https://example.com/feed")
        self.assertEqual(len(_PlainSession.instances), 1)
        session = _PlainSession.instances[0]
        self.assertFalse(session.trust_env)
        self.assertEqual(len(session.requests), 1)
        self.assertTrue(session.requests[0][2]["stream"])

    def test_per_request_allowed_network_does_not_widen_the_global_setting(self):
        self.assertEqual(
            url_safety.validate_public_url(
                "http://10.1.2.3/image.png", allowed_networks=["10.0.0.0/8"]
            ),
            "http://10.1.2.3/image.png",
        )
        with self.assertRaises(url_safety.UnsafeUrlError):
            url_safety.validate_public_url("http://10.1.2.3/image.png")


class Http2TransportTests(SimpleTestCase):
    def test_http2_uses_the_pinned_transport_when_available(self):
        with mock.patch.object(url_safety, "_impersonate_target", return_value="chrome"):
            with mock.patch.object(url_safety, "curl_cffi_requests", object()):
                with mock.patch.object(
                    url_safety, "safe_requests_request", return_value=_FakeResponse()
                ) as pinned:
                    url_safety.safe_http2_get("https://example.com/feed")
        pinned.assert_called_once()

    def test_http2_refuses_httpx_without_opt_in(self):
        with mock.patch.object(url_safety, "_impersonate_target", return_value=""):
            with self.assertRaises(url_safety.UnsafeUrlError):
                url_safety.safe_http2_get("https://example.com/feed")


@mock.patch.object(
    url_safety,
    "_resolve_hostname",
    return_value={url_safety.ipaddress.ip_address(PUBLIC_IP)},
)
class RedirectCredentialTests(SimpleTestCase):
    def test_cross_host_redirect_drops_authorization_and_cookie(self, _resolve):
        redirect = _FakeResponse(
            status_code=302,
            headers={"Location": "https://other.example.org/feed"},
            url="https://example.com/feed",
            address=(PUBLIC_IP, 443),
        )
        final = _FakeResponse(url="https://other.example.org/feed", address=(PUBLIC_IP, 443))
        calls = []

        def transport(method, url, **kwargs):
            calls.append(kwargs.get("headers") or {})
            return redirect if len(calls) == 1 else final

        with mock.patch.object(url_safety, "_browser_request", side_effect=transport):
            url_safety.safe_requests_get(
                "https://example.com/feed",
                headers={"Authorization": "Basic abc", "Cookie": "s=1", "If-None-Match": "v1"},
            )
        self.assertEqual(calls[0]["Authorization"], "Basic abc")
        self.assertNotIn("Authorization", calls[1])
        self.assertNotIn("Cookie", calls[1])
        self.assertEqual(calls[1]["If-None-Match"], "v1")

    def test_same_host_redirect_keeps_authorization(self, _resolve):
        redirect = _FakeResponse(
            status_code=302,
            headers={"Location": "/feed2"},
            url="https://example.com/feed",
            address=(PUBLIC_IP, 443),
        )
        final = _FakeResponse(url="https://example.com/feed2", address=(PUBLIC_IP, 443))
        calls = []

        def transport(method, url, **kwargs):
            calls.append(kwargs.get("headers") or {})
            return redirect if len(calls) == 1 else final

        with mock.patch.object(url_safety, "_browser_request", side_effect=transport):
            url_safety.safe_requests_get(
                "https://example.com/feed", headers={"Authorization": "Basic abc"}
            )
        self.assertEqual(calls[1]["Authorization"], "Basic abc")


if __name__ == "__main__":
    unittest.main()
