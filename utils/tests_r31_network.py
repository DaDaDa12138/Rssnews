"""R31 network-safety tests: single resolve-and-validate per hop, bounded reads,
streaming decompression limits, redirect re-validation and header stripping."""

import gzip
import ipaddress
import unittest
import zlib
from types import SimpleNamespace
from unittest import mock

from django.test import SimpleTestCase, override_settings

from utils import url_safety

PUBLIC_IP = "93.184.216.34"
PUBLIC_IP_2 = "1.1.1.1"
PRIVATE_IP = "10.0.0.5"
IPV6_PUBLIC = "2606:4700:10::6814:179a"


class _Sock:
    def __init__(self, address):
        self.address = address

    def getpeername(self):
        return self.address


class _Raw:
    def __init__(self, address):
        self._connection = type("_Conn", (), {"sock": _Sock(address)})()


class _FakeResponse:
    def __init__(
        self,
        address=None,
        status_code=200,
        headers=None,
        url="https://example.com/",
        content=b"<html></html>",
    ):
        self.status_code = status_code
        self.headers = headers or {}
        self.url = url
        self.closed = False
        self._content = content
        self._content_consumed = True
        if address is not None:
            self.raw = _Raw(address)

    @property
    def content(self):
        return self._content

    @property
    def is_redirect(self):
        return self.status_code in (301, 302, 303, 307, 308) and "Location" in self.headers

    def close(self):
        self.closed = True


class _FakeCffiResponse:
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

    def close(self):
        self.closed = True


def _resolver_public(hostname, port):
    return {ipaddress.ip_address(PUBLIC_IP)}


class ResolveOnceTests(SimpleTestCase):
    def test_resolve_public_address_resolves_exactly_once(self):
        calls = []
        answers = [
            {ipaddress.ip_address(PUBLIC_IP)},
            {ipaddress.ip_address(PRIVATE_IP)},
        ]

        def resolver(hostname, port):
            calls.append((hostname, port))
            return answers.pop(0)

        with mock.patch.object(url_safety, "_resolve_hostname", side_effect=resolver):
            target = url_safety.resolve_public_address("https://example.com/feed")
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0], ("example.com", 443))
        self.assertEqual(
            target.addresses, (ipaddress.ip_address(PUBLIC_IP),)
        )
        self.assertEqual(target.hostname, "example.com")
        self.assertEqual(target.port, 443)

    def test_validate_public_url_resolves_exactly_once(self):
        calls = []

        def resolver(hostname, port):
            calls.append(hostname)
            if len(calls) == 1:
                return {ipaddress.ip_address(PUBLIC_IP)}
            return {ipaddress.ip_address(PRIVATE_IP)}

        with mock.patch.object(url_safety, "_resolve_hostname", side_effect=resolver):
            normalized = url_safety.validate_public_url("https://example.com/feed")
        self.assertEqual(normalized, "https://example.com/feed")
        self.assertEqual(calls, ["example.com"])

    def test_safe_request_never_resolves_twice_for_one_hop(self):
        calls = []
        response = _FakeResponse(address=(PUBLIC_IP, 443))
        seen_targets = []

        def resolver(hostname, port):
            calls.append((hostname, port))
            if len(calls) == 1:
                return {ipaddress.ip_address(PUBLIC_IP)}
            # A second lookup would hand back the private address. It must never
            # happen, so this value can never reach the transport.
            return {ipaddress.ip_address(PRIVATE_IP)}

        def transport(method, url, **kwargs):
            seen_targets.append(kwargs["target"])
            return response

        with mock.patch.object(url_safety, "_resolve_hostname", side_effect=resolver):
            with mock.patch.object(url_safety, "_browser_request", side_effect=transport):
                result = url_safety.safe_requests_get("https://example.com/feed")
        self.assertIs(result, response)
        self.assertEqual(len(calls), 1)
        self.assertEqual(seen_targets[0].addresses, (ipaddress.ip_address(PUBLIC_IP),))

    def test_mixed_public_and_private_pool_is_rejected_before_transport(self):
        mixed = {ipaddress.ip_address(PUBLIC_IP), ipaddress.ip_address(PRIVATE_IP)}
        with mock.patch.object(url_safety, "_resolve_hostname", return_value=mixed):
            with self.assertRaises(url_safety.UnsafeUrlError):
                url_safety.resolve_public_address("https://example.com/feed")
            with self.assertRaises(url_safety.UnsafeUrlError):
                url_safety.validate_public_url("https://example.com/feed")
            with mock.patch.object(url_safety, "_browser_request") as transport:
                with self.assertRaises(url_safety.UnsafeUrlError):
                    url_safety.safe_requests_get("https://example.com/feed")
        transport.assert_not_called()

    def test_resolver_returning_only_private_address_is_rejected(self):
        with mock.patch.object(
            url_safety,
            "_resolve_hostname",
            return_value={ipaddress.ip_address(PRIVATE_IP)},
        ):
            with mock.patch.object(url_safety, "_browser_request") as transport:
                with self.assertRaises(url_safety.UnsafeUrlError):
                    url_safety.safe_requests_get("https://example.com/feed")
        transport.assert_not_called()

    def test_all_validated_addresses_are_passed_to_transport(self):
        mixed_public = {
            ipaddress.ip_address("2606:4700:10::6814:179a"),
            ipaddress.ip_address(PUBLIC_IP),
        }
        with mock.patch.object(
            url_safety, "_resolve_hostname", return_value=mixed_public
        ):
            target = url_safety.resolve_public_address("https://example.com/feed")
        self.assertEqual(
            [str(a) for a in target.addresses], [PUBLIC_IP, IPV6_PUBLIC]
        )


class AddressNormalizationTests(SimpleTestCase):
    def test_idna_hostname_is_resolved_and_pinned_as_ascii(self):
        seen = []

        def resolver(hostname, port):
            seen.append(hostname)
            return {ipaddress.ip_address(PUBLIC_IP)}

        with mock.patch.object(url_safety, "_resolve_hostname", side_effect=resolver):
            target = url_safety.resolve_public_address("https://bücher.example/feed")
        self.assertEqual(target.hostname, "xn--bcher-kva.example")
        self.assertEqual(seen, ["xn--bcher-kva.example"])

    def test_idna_pin_uses_ascii_hostname(self):
        calls = {}

        class _Curl:
            def setopt(self, option, value):
                calls["value"] = value

        class _Session:
            def __init__(self, **kwargs):
                self.curl = _Curl()

            def request(self, method, url, **kwargs):
                calls["url"] = url
                return _FakeCffiResponse(primary_ip=PUBLIC_IP)

            def close(self):
                pass

        with mock.patch.object(url_safety, "curl_cffi_requests") as cffi:
            cffi.Session = _Session
            with mock.patch.object(
                url_safety, "_resolve_hostname", side_effect=_resolver_public
            ):
                url_safety._browser_request("GET", "https://bücher.example/feed")
        self.assertEqual(
            calls["value"], ["xn--bcher-kva.example:443:%s" % PUBLIC_IP]
        )
        self.assertEqual(calls["url"], "https://xn--bcher-kva.example/feed")

    def test_idna_url_is_rewritten_to_ascii_hostname(self):
        with mock.patch.object(
            url_safety, "_resolve_hostname", side_effect=_resolver_public
        ):
            normalized = url_safety.validate_public_url("https://bücher.example/feed")
        self.assertEqual(normalized, "https://xn--bcher-kva.example/feed")

    def test_ipv4_mapped_private_address_is_rejected(self):
        mapped = ipaddress.ip_address("::ffff:127.0.0.1")
        with self.assertRaises(url_safety.UnsafeUrlError):
            url_safety._validate_public_ip(mapped)

    def test_ipv4_mapped_public_address_is_normalized_to_ipv4(self):
        mapped = ipaddress.ip_address("::ffff:%s" % PUBLIC_IP)
        self.assertEqual(str(url_safety._validate_public_ip(mapped)), PUBLIC_IP)
        with mock.patch.object(
            url_safety, "_resolve_hostname", return_value={mapped}
        ):
            target = url_safety.resolve_public_address("https://example.com/feed")
        self.assertEqual([str(a) for a in target.addresses], [PUBLIC_IP])
        self.assertEqual(target.addresses[0].version, 4)

    def test_ipv6_pin_is_bracketed(self):
        calls = {}

        class _Curl:
            def setopt(self, option, value):
                calls["value"] = value

        class _Session:
            def __init__(self, **kwargs):
                self.curl = _Curl()

            def request(self, method, url, **kwargs):
                return _FakeCffiResponse(primary_ip=IPV6_PUBLIC)

            def close(self):
                pass

        with mock.patch.object(url_safety, "curl_cffi_requests") as cffi:
            cffi.Session = _Session
            with mock.patch.object(
                url_safety,
                "_resolve_hostname",
                return_value={ipaddress.ip_address(IPV6_PUBLIC)},
            ):
                url_safety._browser_request("GET", "https://example.com/feed")
        self.assertEqual(
            calls["value"], ["example.com:443:[%s]" % IPV6_PUBLIC]
        )

    def test_userinfo_control_chars_and_dangerous_schemes_are_rejected(self):
        bad_urls = (
            "http://user:pass@example.com/feed",
            "http://user@example.com/feed",
            "http://example.com/feed\nX-Injected: yes",
            "http://example.com/feed\r\nX-Injected: yes",
            "http://example.com\\@127.0.0.1/feed",
            "file:///etc/passwd",
            "gopher://example.com/",
            "ftp://example.com/feed",
            "http://example.com:99999/feed",
            "http://example.com:0/feed",
            "http:///nohost",
            "http://exa mple.com/feed",
        )
        with mock.patch.object(
            url_safety, "_resolve_hostname", side_effect=_resolver_public
        ) as resolver:
            for url in bad_urls:
                with self.subTest(url=url):
                    with self.assertRaises(url_safety.UnsafeUrlError):
                        url_safety.validate_public_url(url)
        resolver.assert_not_called()

    def test_host_header_omits_default_ports_and_brackets_ipv6(self):
        self.assertEqual(url_safety._host_header("example.com", 443, "https"), "example.com")
        self.assertEqual(url_safety._host_header("example.com", 80, "http"), "example.com")
        self.assertEqual(
            url_safety._host_header("example.com", 8443, "https"), "example.com:8443"
        )
        self.assertEqual(
            url_safety._host_header("2001:db8::1", 443, "https"), "[2001:db8::1]"
        )
        self.assertEqual(
            url_safety._host_header("2001:db8::1", 8443, "https"),
            "[2001:db8::1]:8443",
        )


class RedirectResolutionTests(SimpleTestCase):
    def test_each_redirect_hop_is_resolved_and_validated_once(self):
        answers = {
            "example.com": {ipaddress.ip_address(PUBLIC_IP)},
            "other.example": {ipaddress.ip_address(PUBLIC_IP_2)},
        }
        calls = []
        targets = []

        def resolver(hostname, port):
            calls.append(hostname)
            return answers[hostname]

        redirect = _FakeResponse(
            status_code=302,
            headers={"Location": "https://other.example/feed"},
            url="https://example.com/feed",
            address=(PUBLIC_IP, 443),
        )
        final = _FakeResponse(
            url="https://other.example/feed", address=(PUBLIC_IP_2, 443)
        )

        def transport(method, url, **kwargs):
            targets.append(kwargs["target"])
            return redirect if len(targets) == 1 else final

        with mock.patch.object(url_safety, "_resolve_hostname", side_effect=resolver):
            with mock.patch.object(url_safety, "_browser_request", side_effect=transport):
                result = url_safety.safe_requests_get("https://example.com/feed")
        self.assertIs(result, final)
        self.assertEqual(calls, ["example.com", "other.example"])
        self.assertEqual(
            [t.hostname for t in targets], ["example.com", "other.example"]
        )
        self.assertEqual(
            targets[1].addresses, (ipaddress.ip_address(PUBLIC_IP_2),)
        )

    def test_redirect_to_host_resolving_private_is_blocked_before_second_transport(self):
        answers = {
            "example.com": {ipaddress.ip_address(PUBLIC_IP)},
            "evil.example": {ipaddress.ip_address(PRIVATE_IP)},
        }

        def resolver(hostname, port):
            return answers[hostname]

        redirect = _FakeResponse(
            status_code=302,
            headers={"Location": "https://evil.example/secret"},
            url="https://example.com/feed",
            address=(PUBLIC_IP, 443),
        )
        with mock.patch.object(url_safety, "_resolve_hostname", side_effect=resolver):
            with mock.patch.object(
                url_safety, "_browser_request", return_value=redirect
            ) as transport:
                with self.assertRaises(url_safety.UnsafeUrlError):
                    url_safety.safe_requests_get("https://example.com/feed")
        self.assertEqual(transport.call_count, 1)
        self.assertTrue(redirect.closed)

    def test_redirect_re_resolves_instead_of_reusing_first_target(self):
        calls = []
        targets = []

        def resolver(hostname, port):
            calls.append(hostname)
            if hostname == "example.com":
                return {ipaddress.ip_address(PUBLIC_IP)}
            return {ipaddress.ip_address(PUBLIC_IP_2)}

        redirect = _FakeResponse(
            status_code=302,
            headers={"Location": "https://other.example/feed"},
            url="https://example.com/feed",
            address=(PUBLIC_IP, 443),
        )
        final = _FakeResponse(
            url="https://other.example/feed", address=(PUBLIC_IP_2, 443)
        )

        def transport(method, url, **kwargs):
            targets.append(kwargs["target"])
            return redirect if len(targets) == 1 else final

        with mock.patch.object(url_safety, "_resolve_hostname", side_effect=resolver):
            with mock.patch.object(url_safety, "_browser_request", side_effect=transport):
                url_safety.safe_requests_get("https://example.com/feed")
        self.assertEqual(calls, ["example.com", "other.example"])
        self.assertEqual(targets[1].hostname, "other.example")
        self.assertEqual(
            targets[1].addresses, (ipaddress.ip_address(PUBLIC_IP_2),)
        )


class HeaderStrippingTests(SimpleTestCase):
    def _redirect_headers(self, initial_url, redirect_url):
        redirect = _FakeResponse(
            status_code=302,
            headers={"Location": redirect_url},
            url=initial_url,
            address=(PUBLIC_IP, 443),
        )
        final = _FakeResponse(url=redirect_url, address=(PUBLIC_IP, 443))
        calls = []

        def transport(method, url, **kwargs):
            calls.append(dict(kwargs.get("headers") or {}))
            return redirect if len(calls) == 1 else final

        with mock.patch.object(
            url_safety, "_resolve_hostname", side_effect=_resolver_public
        ):
            with mock.patch.object(url_safety, "_browser_request", side_effect=transport):
                url_safety.safe_requests_get(
                    initial_url,
                    headers={
                        "Authorization": "Bearer secret",
                        "Cookie": "s=1",
                        "Proxy-Authorization": "Basic cHJveHk=",
                        "X-Api-Key": "key",
                        "If-None-Match": "v1",
                    },
                )
        return calls

    def test_scheme_change_strips_sensitive_headers(self):
        calls = self._redirect_headers(
            "http://example.com/feed", "https://example.com/feed"
        )
        self.assertEqual(calls[0]["Authorization"], "Bearer secret")
        for header in ("Authorization", "Cookie", "Proxy-Authorization", "X-Api-Key"):
            self.assertNotIn(header, calls[1])
        self.assertEqual(calls[1]["If-None-Match"], "v1")

    def test_port_change_strips_sensitive_headers(self):
        calls = self._redirect_headers(
            "http://example.com:8080/feed", "http://example.com:8081/feed"
        )
        for header in ("Authorization", "Cookie", "Proxy-Authorization", "X-Api-Key"):
            self.assertNotIn(header, calls[1])
        self.assertEqual(calls[1]["If-None-Match"], "v1")

    def test_same_origin_redirect_keeps_authorization(self):
        calls = self._redirect_headers(
            "https://example.com/feed", "https://example.com/feed2"
        )
        self.assertEqual(calls[1]["Authorization"], "Bearer secret")
        self.assertEqual(calls[1]["Cookie"], "s=1")

    def test_direct_browser_request_drops_proxy_authorization(self):
        seen_headers = {}

        class _Curl:
            def setopt(self, option, value):
                pass

        class _Session:
            def __init__(self, **kwargs):
                self.curl = _Curl()

            def request(self, method, url, **kwargs):
                seen_headers.update(kwargs.get("headers") or {})
                return _FakeCffiResponse(primary_ip=PUBLIC_IP)

            def close(self):
                pass

        with mock.patch.object(url_safety, "curl_cffi_requests") as cffi:
            cffi.Session = _Session
            with mock.patch.object(
                url_safety,
                "resolve_public_address",
                return_value=("example.com", 443, [PUBLIC_IP]),
            ):
                url_safety._browser_request(
                    "GET",
                    "https://example.com/feed",
                    headers={
                        "Proxy-Authorization": "Basic cHJveHk=",
                        "Authorization": "Bearer secret",
                    },
                )
        self.assertNotIn("Proxy-Authorization", seen_headers)
        self.assertEqual(seen_headers["Authorization"], "Bearer secret")

    def test_safe_request_drops_proxy_authorization_before_transport(self):
        response = _FakeResponse(address=(PUBLIC_IP, 443))
        seen = {}

        def transport(method, url, **kwargs):
            seen.update(kwargs)
            return response

        with mock.patch.object(
            url_safety, "_resolve_hostname", side_effect=_resolver_public
        ):
            with mock.patch.object(url_safety, "_browser_request", side_effect=transport):
                url_safety.safe_requests_get(
                    "https://example.com/feed",
                    headers={
                        "Proxy-Authorization": "Basic cHJveHk=",
                        "Authorization": "Bearer origin",
                    },
                )
        self.assertNotIn("Proxy-Authorization", seen["headers"])
        self.assertEqual(seen["headers"]["Authorization"], "Bearer origin")

    def test_cross_origin_redirect_drops_auth_cookies_and_client_cert(self):
        redirect = _FakeResponse(
            status_code=302,
            headers={"Location": "https://other.example.org/feed"},
            url="https://example.com/feed",
            address=(PUBLIC_IP, 443),
        )
        final = _FakeResponse(url="https://other.example.org/feed", address=(PUBLIC_IP, 443))
        calls = []

        def transport(method, url, **kwargs):
            calls.append(dict(kwargs))
            return redirect if len(calls) == 1 else final

        def resolver(hostname, port):
            return {ipaddress.ip_address(PUBLIC_IP)}

        with mock.patch.object(url_safety, "_resolve_hostname", side_effect=resolver):
            with mock.patch.object(url_safety, "_browser_request", side_effect=transport):
                url_safety.safe_requests_get(
                    "https://example.com/feed",
                    auth=("user", "pass"),
                    cookies={"session": "1"},
                    cert="/tmp/client.pem",
                )
        self.assertEqual(calls[0]["auth"], ("user", "pass"))
        self.assertEqual(calls[0]["cookies"], {"session": "1"})
        self.assertEqual(calls[0]["cert"], "/tmp/client.pem")
        for key in ("auth", "cookies", "cert"):
            self.assertNotIn(key, calls[1])

    def test_tls_verification_cannot_be_disabled(self):
        with mock.patch.object(url_safety, "_browser_request") as transport:
            with self.assertRaises(url_safety.UnsafeUrlError):
                url_safety.safe_requests_get(
                    "https://example.com/feed", verify=False
                )
        transport.assert_not_called()

    def test_proxies_kwarg_is_not_forwarded_to_transport(self):
        response = _FakeResponse(address=(PUBLIC_IP, 443))
        with mock.patch.object(
            url_safety, "_resolve_hostname", side_effect=_resolver_public
        ):
            with mock.patch.object(
                url_safety, "_browser_request", return_value=response
            ) as transport:
                url_safety.safe_requests_get(
                    "https://example.com/feed", proxies={"http": "http://127.0.0.1:9"}
                )
        self.assertNotIn("proxies", transport.call_args.kwargs)


class BoundedReadTests(SimpleTestCase):
    def test_cffi_stream_cap_rejects_and_closes(self):
        cffi_response = _FakeCffiResponse(chunks=[b"x" * 600, b"y" * 600])
        with self.assertRaises(url_safety.ResponseTooLargeError):
            url_safety._read_cffi_bounded(cffi_response, 1024)
        self.assertTrue(cffi_response.closed)

    def test_cffi_declared_length_over_cap_rejects_before_reading(self):
        cffi_response = _FakeCffiResponse(
            chunks=[b"ok"], headers={"Content-Length": "999999"}
        )
        with self.assertRaises(url_safety.ResponseTooLargeError):
            url_safety._read_cffi_bounded(cffi_response, 1024)
        self.assertTrue(cffi_response.closed)

    def test_cffi_lowercase_declared_length_over_cap_rejects_before_reading(self):
        cffi_response = _FakeCffiResponse(
            chunks=[b"ok"], headers={"content-length": "999999"}
        )
        with self.assertRaises(url_safety.ResponseTooLargeError):
            url_safety._read_cffi_bounded(cffi_response, 1024)
        self.assertTrue(cffi_response.closed)

    def test_browser_request_streaming_cap_closes_session_and_response(self):
        cffi_response = _FakeCffiResponse(
            chunks=[b"x" * 700, b"x" * 700], primary_ip=PUBLIC_IP
        )
        sessions = []

        class _Curl:
            def setopt(self, option, value):
                pass

        class _Session:
            def __init__(self, **kwargs):
                self.curl = _Curl()
                self.closed = False
                sessions.append(self)

            def request(self, method, url, **kwargs):
                return cffi_response

            def close(self):
                self.closed = True

        with mock.patch.object(url_safety, "curl_cffi_requests") as cffi:
            cffi.Session = _Session
            with mock.patch.object(
                url_safety,
                "resolve_public_address",
                return_value=("example.com", 443, [PUBLIC_IP]),
            ):
                with self.assertRaises(url_safety.ResponseTooLargeError):
                    url_safety._browser_request(
                        "GET", "https://example.com/feed", max_bytes=1024
                    )
        self.assertTrue(cffi_response.closed)
        self.assertTrue(sessions[0].closed)

    @override_settings(SSRF_MAX_RESPONSE_BYTES=1024)
    def test_safe_requests_get_enforces_default_setting_cap(self):
        cffi_response = _FakeCffiResponse(chunks=[b"x" * 2048], primary_ip=PUBLIC_IP)

        class _Curl:
            def setopt(self, option, value):
                pass

        class _Session:
            def __init__(self, **kwargs):
                self.curl = _Curl()

            def request(self, method, url, **kwargs):
                return cffi_response

            def close(self):
                pass

        with mock.patch.object(url_safety, "curl_cffi_requests") as cffi:
            cffi.Session = _Session
            with mock.patch.object(
                url_safety,
                "resolve_public_address",
                return_value=("example.com", 443, [PUBLIC_IP]),
            ):
                with self.assertRaises(url_safety.ResponseTooLargeError):
                    url_safety.safe_requests_get("https://example.com/feed")
        self.assertTrue(cffi_response.closed)

    def test_normal_long_article_is_preserved(self):
        body = b"<article>" + b"long article text " * 60000 + b"</article>"
        self.assertGreater(len(body), 1024 * 1024)
        cffi_response = _FakeCffiResponse(
            chunks=[body[:500000], body[500000:]], primary_ip=PUBLIC_IP
        )

        class _Curl:
            def setopt(self, option, value):
                pass

        class _Session:
            def __init__(self, **kwargs):
                self.curl = _Curl()

            def request(self, method, url, **kwargs):
                return cffi_response

            def close(self):
                pass

        with mock.patch.object(url_safety, "curl_cffi_requests") as cffi:
            cffi.Session = _Session
            with mock.patch.object(
                url_safety,
                "resolve_public_address",
                return_value=("example.com", 443, [PUBLIC_IP]),
            ):
                response = url_safety.safe_requests_get("https://example.com/article")
        self.assertEqual(len(response.content), len(body))
        self.assertEqual(response.content, body)

    def test_materialized_response_over_cap_is_rejected(self):
        response = _FakeResponse(address=(PUBLIC_IP, 443), content=b"x" * 2048)
        with mock.patch.object(
            url_safety, "_resolve_hostname", side_effect=_resolver_public
        ):
            with mock.patch.object(
                url_safety, "_browser_request", return_value=response
            ):
                with self.assertRaises(url_safety.ResponseTooLargeError):
                    url_safety.safe_requests_get(
                        "https://example.com/feed", max_bytes=1024
                    )
        self.assertTrue(response.closed)

    def test_materialized_declared_length_over_cap_is_rejected(self):
        response = _FakeResponse(
            address=(PUBLIC_IP, 443),
            headers={"content-length": "2048"},
            content=b"x",
        )
        with mock.patch.object(
            url_safety, "_resolve_hostname", side_effect=_resolver_public
        ):
            with mock.patch.object(
                url_safety, "_browser_request", return_value=response
            ):
                with self.assertRaises(url_safety.ResponseTooLargeError):
                    url_safety.safe_requests_get(
                        "https://example.com/feed", max_bytes=1024
                    )
        self.assertTrue(response.closed)

    def test_gzip_bomb_is_rejected_before_full_decompression(self):
        bomb = gzip.compress(b"A" * (8 * 1024 * 1024))
        decoder = url_safety._BoundedStreamDecoder("gzip", 1024)
        with self.assertRaises(url_safety.ResponseTooLargeError):
            decoder.feed(bomb)
        self.assertLessEqual(decoder.produced, 1025)

    def test_deflate_bomb_is_rejected_before_full_decompression(self):
        for wbits in (zlib.MAX_WBITS, -zlib.MAX_WBITS):
            with self.subTest(wbits=wbits):
                compressor = zlib.compressobj(wbits=wbits)
                bomb = compressor.compress(b"A" * (4 * 1024 * 1024)) + compressor.flush()
                decoder = url_safety._BoundedStreamDecoder("deflate", 1024)
                with self.assertRaises(url_safety.ResponseTooLargeError):
                    decoder.feed(bomb)
                self.assertLessEqual(decoder.produced, 1025)

    def test_streaming_decoder_decodes_chunked_gzip_and_deflate(self):
        payload = b"bounded article body " * 500
        raw = zlib.compressobj(wbits=-15)
        raw_deflate = raw.compress(payload) + raw.flush()
        cases = [
            ("gzip", gzip.compress(payload)),
            ("deflate", zlib.compress(payload)),
            ("deflate", raw_deflate),
        ]
        for encoding, compressed in cases:
            with self.subTest(encoding=encoding):
                decoder = url_safety._BoundedStreamDecoder(encoding, 100000)
                chunks = []
                for offset in range(0, len(compressed), 7):
                    chunks.append(decoder.feed(compressed[offset : offset + 7]))
                chunks.append(decoder.finish())
                self.assertEqual(b"".join(chunks), payload)

    def test_streaming_decoder_handles_concatenated_gzip_members(self):
        decoder = url_safety._BoundedStreamDecoder("gzip", 1024)
        compressed = gzip.compress(b"first ") + gzip.compress(b"second")
        output = decoder.feed(compressed) + decoder.finish()
        self.assertEqual(output, b"first second")

    def test_streaming_decoder_rejects_unknown_encoding(self):
        with self.assertRaises(url_safety.ProxyRouteError):
            url_safety._BoundedStreamDecoder("br", 1024)

    def test_proxy_response_declared_length_over_cap_rejected_before_read(self):
        class _Upstream:
            def __init__(self):
                self.reads = []

            def getheader(self, name):
                if name == "Content-Length":
                    return "999999"
                return None

            def read(self, size):
                self.reads.append(size)
                return b""

        upstream = _Upstream()
        with self.assertRaises(url_safety.ResponseTooLargeError):
            url_safety._read_proxy_response_bounded(upstream, 1024)
        self.assertEqual(upstream.reads, [])

    def test_proxy_response_gzip_is_decoded_within_cap(self):
        class _Upstream:
            def __init__(self, body):
                self.body = body
                self.offset = 0

            def getheader(self, name):
                if name == "Content-Encoding":
                    return "gzip"
                return None

            def read(self, size):
                chunk = self.body[self.offset : self.offset + size]
                self.offset += len(chunk)
                return chunk

        payload = b"proxy compressed payload " * 100
        upstream = _Upstream(gzip.compress(payload))
        self.assertEqual(
            url_safety._read_proxy_response_bounded(upstream, 10000), payload
        )

    def test_proxy_response_gzip_bomb_is_rejected(self):
        class _Upstream:
            def __init__(self, body):
                self.body = body
                self.offset = 0

            def getheader(self, name):
                if name == "Content-Encoding":
                    return "gzip"
                return None

            def read(self, size):
                chunk = self.body[self.offset : self.offset + size]
                self.offset += len(chunk)
                return chunk

        bomb = gzip.compress(b"A" * (4 * 1024 * 1024))
        upstream = _Upstream(bomb)
        with self.assertRaises(url_safety.ResponseTooLargeError):
            url_safety._read_proxy_response_bounded(upstream, 1024)


class PeerAndProxySemanticsTests(SimpleTestCase):
    def test_primary_ip_outside_pin_is_rejected(self):
        cffi_response = _FakeCffiResponse(primary_ip=PUBLIC_IP_2)
        sessions = []

        class _Curl:
            def setopt(self, option, value):
                pass

        class _Session:
            def __init__(self, **kwargs):
                self.curl = _Curl()
                self.closed = False
                sessions.append(self)

            def request(self, method, url, **kwargs):
                return cffi_response

            def close(self):
                self.closed = True

        with mock.patch.object(url_safety, "curl_cffi_requests") as cffi:
            cffi.Session = _Session
            with mock.patch.object(
                url_safety,
                "resolve_public_address",
                return_value=("example.com", 443, [PUBLIC_IP]),
            ):
                with self.assertRaises(url_safety.UnsafeUrlError):
                    url_safety._browser_request("GET", "https://example.com/feed")
        self.assertTrue(cffi_response.closed)
        self.assertTrue(sessions[0].closed)

    def test_private_primary_ip_is_rejected(self):
        cffi_response = _FakeCffiResponse(primary_ip="127.0.0.1")

        class _Curl:
            def setopt(self, option, value):
                pass

        class _Session:
            def __init__(self, **kwargs):
                self.curl = _Curl()

            def request(self, method, url, **kwargs):
                return cffi_response

            def close(self):
                pass

        with mock.patch.object(url_safety, "curl_cffi_requests") as cffi:
            cffi.Session = _Session
            with mock.patch.object(
                url_safety,
                "resolve_public_address",
                return_value=("example.com", 443, [PUBLIC_IP]),
            ):
                with self.assertRaises(url_safety.UnsafeUrlError):
                    url_safety._browser_request("GET", "https://example.com/feed")
        self.assertTrue(cffi_response.closed)

    def test_tls_error_is_not_retried_on_another_address(self):
        sessions = []

        class _Curl:
            def setopt(self, option, value):
                pass

        class _Session:
            def __init__(self, **kwargs):
                self.curl = _Curl()
                sessions.append(self)

            def request(self, method, url, **kwargs):
                raise url_safety.CurlCffiSSLError("certificate verify failed")

            def close(self):
                pass

        with mock.patch.object(url_safety, "curl_cffi_requests") as cffi:
            cffi.Session = _Session
            with mock.patch.object(
                url_safety,
                "resolve_public_address",
                return_value=("example.com", 443, [PUBLIC_IP, PUBLIC_IP_2]),
            ):
                with self.assertRaises(url_safety.UnsafeUrlError):
                    url_safety._browser_request("GET", "https://example.com/feed")
        self.assertEqual(len(sessions), 1)

    def test_generic_tls_error_is_not_retried_on_another_address(self):
        sessions = []

        class _Curl:
            def setopt(self, option, value):
                pass

        class _Session:
            def __init__(self, **kwargs):
                self.curl = _Curl()
                sessions.append(self)

            def request(self, method, url, **kwargs):
                raise url_safety.CurlCffiRequestException("certificate verify failed")

            def close(self):
                pass

        with mock.patch.object(url_safety, "curl_cffi_requests") as cffi:
            cffi.Session = _Session
            with mock.patch.object(
                url_safety,
                "resolve_public_address",
                return_value=("example.com", 443, [PUBLIC_IP, PUBLIC_IP_2]),
            ):
                with self.assertRaises(url_safety.UnsafeUrlError):
                    url_safety._browser_request("GET", "https://example.com/feed")
        self.assertEqual(len(sessions), 1)

    def test_declared_connect_target_must_match_validated_pin(self):
        response = _FakeResponse()
        response._route_profile = "fixture"
        response._declared_connect_target = PUBLIC_IP
        pin = ("example.com", 443, [PUBLIC_IP])
        peer = url_safety._verify_peer_address(
            response,
            "https://example.com/feed",
            target=pin,
        )
        self.assertEqual(str(peer), PUBLIC_IP)
        self.assertFalse(response.closed)

        mismatch = _FakeResponse()
        mismatch._route_profile = "fixture"
        mismatch._declared_connect_target = PUBLIC_IP_2
        with self.assertRaises(url_safety.UnsafeUrlError):
            url_safety._verify_peer_address(
                mismatch,
                "https://example.com/feed",
                target=pin,
            )
        self.assertTrue(mismatch.closed)

    def test_declared_connect_target_private_is_rejected(self):
        response = _FakeResponse()
        response._route_profile = "fixture"
        response._declared_connect_target = "127.0.0.1"
        with self.assertRaises(url_safety.UnsafeUrlError):
            url_safety._verify_peer_address(response, "https://example.com/feed")
        self.assertTrue(response.closed)

    def test_proxy_request_headers_drop_proxy_authorization(self):
        headers = url_safety._proxy_request_headers(
            {
                "Proxy-Authorization": "Basic cHJveHk=",
                "Authorization": "Bearer secret",
            },
            "example.com",
            80,
            "http",
        )
        self.assertNotIn("Proxy-Authorization", headers)
        self.assertEqual(headers["Authorization"], "Bearer secret")
        self.assertEqual(headers["Host"], "example.com")
        self.assertEqual(headers["Accept-Encoding"], "identity")

    def test_proxy_request_headers_reject_crlf(self):
        with self.assertRaises(url_safety.ProxyRouteError):
            url_safety._proxy_request_headers(
                {"X-Bad": "value\r\nInjected: yes"},
                "example.com",
                80,
                "http",
            )

    def test_proxy_secret_env_namespace_is_enforced(self):
        self.assertFalse(url_safety._proxy_secret_env_allowed("DATABASE_URL"))
        self.assertFalse(url_safety._proxy_secret_env_allowed("OPENAI_API_KEY"))
        self.assertTrue(url_safety._proxy_secret_env_allowed("RSSNEWS_PROXY_TOKEN"))
        self.assertFalse(url_safety._proxy_secret_env_allowed("rssnews_proxy_token"))

    @override_settings(SSRF_PROXY_SECRET_ENVS=["LEGACY_PROXY_SECRET"])
    def test_proxy_secret_env_explicit_setting_is_honoured(self):
        self.assertTrue(url_safety._proxy_secret_env_allowed("LEGACY_PROXY_SECRET"))
        self.assertFalse(url_safety._proxy_secret_env_allowed("OTHER_SECRET"))

    @override_settings(SSRF_PROXY_SECRET_ENVS="LEGACY_PROXY_SECRET")
    def test_proxy_secret_env_explicit_setting_accepts_string(self):
        self.assertTrue(url_safety._proxy_secret_env_allowed("LEGACY_PROXY_SECRET"))
        self.assertFalse(url_safety._proxy_secret_env_allowed("OTHER_SECRET"))

    def test_proxy_route_config_rejects_malformed_ipv6_host(self):
        for host in ("[::1", "::1]", "[not-ipv6]", "fe80::1%eth0"):
            with self.subTest(host=host):
                profile = SimpleNamespace(
                    name="fixture",
                    kind="http_connect",
                    enabled=True,
                    proxy_host=host,
                    proxy_port=8080,
                    username="",
                    secret_env="",
                )
                with mock.patch.object(url_safety.socket, "create_connection") as connect:
                    with self.assertRaises(url_safety.ProxyRouteError):
                        url_safety._proxy_route_config(profile)
                connect.assert_not_called()

    def test_target_port_mismatch_is_rejected_before_transport(self):
        with mock.patch.object(url_safety, "curl_cffi_requests") as cffi:
            with self.assertRaises(url_safety.UnsafeUrlError):
                url_safety._browser_request(
                    "GET",
                    "http://example.com/feed",
                    target=("example.com", 81, [PUBLIC_IP]),
                )
        cffi.Session.assert_not_called()

    def test_proxy_target_port_mismatch_is_rejected_before_socket(self):
        profile = SimpleNamespace(
            name="fixture",
            kind="http_connect",
            enabled=True,
            proxy_host="127.0.0.1",
            proxy_port=9,
            username="",
            secret_env="",
        )
        with mock.patch.object(url_safety.socket, "create_connection") as connect:
            with self.assertRaises(url_safety.ProxyRouteError):
                url_safety._proxy_route_request(
                    "GET",
                    "http://example.com/feed",
                    profile,
                    target=("example.com", 81, [PUBLIC_IP]),
                )
        connect.assert_not_called()

    @override_settings(SSRF_ALLOWED_NETWORKS=[])
    def test_direct_peer_outside_validated_target_is_rejected(self):
        response = _FakeResponse(address=(PUBLIC_IP_2, 443))
        with mock.patch.object(
            url_safety, "_resolve_hostname", return_value={ipaddress.ip_address(PUBLIC_IP)}
        ):
            with mock.patch.object(
                url_safety, "_browser_request", return_value=response
            ):
                with self.assertRaises(url_safety.UnsafeUrlError):
                    url_safety.safe_requests_request("GET", "https://example.com/feed")
        self.assertTrue(response.closed)

    @override_settings(SSRF_ALLOWED_NETWORKS=[])
    def test_per_request_fake_ip_allowance_does_not_apply_to_proxy_route(self):
        profile = SimpleNamespace(
            name="fixture",
            kind="http_connect",
            enabled=True,
            proxy_host="127.0.0.1",
            proxy_port=9,
            username="",
            secret_env="",
        )
        fake_ip = ipaddress.ip_address("198.18.0.7")
        with mock.patch.object(
            url_safety, "_resolve_hostname", return_value={fake_ip}
        ):
            with mock.patch.object(url_safety, "_proxy_route_request") as proxy:
                with self.assertRaises(url_safety.UnsafeUrlError):
                    url_safety.safe_requests_request(
                        "GET",
                        "http://example.com/feed",
                        route_profile=profile,
                        allowed_networks=[ipaddress.ip_network("198.18.0.0/15")],
                    )
        proxy.assert_not_called()


if __name__ == "__main__":
    unittest.main()
