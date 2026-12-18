"""R30/R31 route-profile tests: a real local CONNECT proxy, validated target IP
pinning, bounded decompression, and fail-closed behavior when the route is
unavailable."""

import base64
import gzip
import http.server
import ipaddress
import os
import select
import socket
import socketserver
import ssl
import threading
import zlib
from types import SimpleNamespace
from unittest import mock
from urllib.parse import urlparse

from django.test import SimpleTestCase, override_settings

from utils import url_safety
from utils.feed_fetcher import FetchFeed


class _TargetHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.requests.append(
            {"path": self.path, "host": self.headers.get("Host"), "headers": dict(self.headers)}
        )
        response_fn = getattr(self.server, "response_fn", None)
        if response_fn is not None:
            status, headers, body = response_fn(self)
            self.send_response(status)
            for key, value in headers.items():
                self.send_header(key, value)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if body:
                self.wfile.write(body)
            return
        body = b"proxy route target response"
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class _ProxyHandler(socketserver.BaseRequestHandler):
    def handle(self):
        self.request.settimeout(5)
        data = b""
        while b"\r\n\r\n" not in data and len(data) < 65536:
            chunk = self.request.recv(4096)
            if not chunk:
                return
            data += chunk
        if b"\r\n\r\n" not in data:
            return
        head, rest = data.split(b"\r\n\r\n", 1)
        self.server.headers.append(head.decode("latin-1"))
        first = head.split(b"\r\n", 1)[0].decode("latin-1")
        parts = first.split()
        if len(parts) != 3 or parts[0] != "CONNECT":
            self.request.sendall(b"HTTP/1.1 405 Method Not Allowed\r\n\r\n")
            return
        target_host, target_port = parts[1].rsplit(":", 1)
        self.server.targets.append(parts[1])
        try:
            upstream = socket.create_connection(("127.0.0.1", int(target_port)), timeout=5)
        except OSError:
            self.request.sendall(b"HTTP/1.1 502 Bad Gateway\r\n\r\n")
            return
        self.request.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
        if rest:
            upstream.sendall(rest)
        try:
            while True:
                readable, _, _ = select.select([self.request, upstream], [], [], 5)
                if not readable:
                    return
                for sock in readable:
                    payload = sock.recv(65536)
                    if not payload:
                        return
                    (upstream if sock is self.request else self.request).sendall(payload)
        finally:
            upstream.close()


class _StaticProxyHandler(socketserver.BaseRequestHandler):
    """Records the CONNECT request and replies with one scripted byte string."""

    def handle(self):
        self.request.settimeout(5)
        data = b""
        while b"\r\n\r\n" not in data and len(data) < 65536:
            chunk = self.request.recv(4096)
            if not chunk:
                return
            data += chunk
        if b"\r\n\r\n" not in data:
            return
        head = data.split(b"\r\n\r\n", 1)[0]
        self.server.headers.append(head.decode("latin-1"))
        self.request.sendall(self.server.reply)


class _ScriptedProxyHandler(socketserver.BaseRequestHandler):
    """Pops a scripted CONNECT reply per attempt; 2xx replies are tunnelled."""

    def handle(self):
        self.request.settimeout(5)
        data = b""
        while b"\r\n\r\n" not in data and len(data) < 65536:
            chunk = self.request.recv(4096)
            if not chunk:
                return
            data += chunk
        if b"\r\n\r\n" not in data:
            return
        head, rest = data.split(b"\r\n\r\n", 1)
        self.server.headers.append(head.decode("latin-1"))
        with self.server.lock:
            reply = (
                self.server.replies.pop(0)
                if self.server.replies
                else b"HTTP/1.1 502 Bad Gateway\r\n\r\n"
            )
        if not reply.startswith(b"HTTP/1.1 2"):
            self.request.sendall(reply)
            return
        try:
            upstream = socket.create_connection(
                ("127.0.0.1", int(self.server.forward_port)), timeout=5
            )
        except OSError:
            self.request.sendall(b"HTTP/1.1 502 Bad Gateway\r\n\r\n")
            return
        self.request.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
        if rest:
            upstream.sendall(rest)
        try:
            while True:
                readable, _, _ = select.select([self.request, upstream], [], [], 5)
                if not readable:
                    return
                for sock in readable:
                    payload = sock.recv(65536)
                    if not payload:
                        return
                    (upstream if sock is self.request else self.request).sendall(payload)
        finally:
            upstream.close()


def _start_server(handler, cls=socketserver.ThreadingTCPServer):
    server = cls(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server


def _stop_server(server):
    server.shutdown()
    server.server_close()


def _profile(port, **overrides):
    values = {
        "name": "fixture",
        "kind": "http_connect",
        "proxy_host": "127.0.0.1",
        "proxy_port": port,
        "username": "",
        "secret_env": "",
        "enabled": True,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


@override_settings(SSRF_ALLOWED_NETWORKS=["127.0.0.0/8"])
class R30ProxyRouteTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.target = _start_server(_TargetHandler, http.server.ThreadingHTTPServer)
        cls.target.requests = []
        cls.target.response_fn = None
        cls.proxy = _start_server(_ProxyHandler)
        cls.proxy.headers = []
        cls.proxy.targets = []
        cls.proxy_port = cls.proxy.server_address[1]
        cls.target_port = cls.target.server_address[1]

    @classmethod
    def tearDownClass(cls):
        _stop_server(cls.proxy)
        _stop_server(cls.target)
        super().tearDownClass()

    def setUp(self):
        self.proxy.headers[:] = []
        self.proxy.targets[:] = []
        self.target.requests[:] = []
        self.target.response_fn = None
        self.patches = [
            mock.patch.object(
                url_safety, "validate_public_url", side_effect=lambda url, allowed_networks=None: url
            ),
            mock.patch.object(
                url_safety,
                "resolve_public_address",
                return_value=("example.com", self.target_port, ["127.0.0.1"]),
            ),
        ]
        for patcher in self.patches:
            patcher.start()
        self.addCleanup(lambda: [p.stop() for p in self.patches])

    def _get(self, profile=None, url=None, **kwargs):
        url = url or "http://example.com:%s/article?x=1" % self.target_port
        return url_safety.safe_requests_request(
            "GET", url, route_profile=profile or _profile(self.proxy_port),
            timeout=5, **kwargs,
        )

    def _static_proxy(self, reply):
        server = _start_server(_StaticProxyHandler)
        server.headers = []
        server.reply = reply
        self.addCleanup(_stop_server, server)
        return server

    def test_connect_pins_the_validated_target_ip_and_preserves_host(self):
        response = self._get()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b"proxy route target response")
        self.assertEqual(self.proxy.targets, ["127.0.0.1:%s" % self.target_port])
        self.assertEqual(self.target.requests[0]["host"], "example.com:%s" % self.target_port)
        self.assertEqual(self.target.requests[0]["path"], "/article?x=1")

    def test_proxy_response_records_declared_connect_target_not_observed_peer(self):
        response = self._get()
        # Both names refer to the declared CONNECT target, not an independently
        # observed far-socket peer; _peer_ip is retained for R30 compatibility.
        self.assertEqual(response._declared_connect_target, "127.0.0.1")
        self.assertEqual(response._peer_ip, "127.0.0.1")

    def test_proxy_credentials_go_to_connect_only(self):
        with mock.patch.dict(os.environ, {"RSSNEWS_PROXY_SECRET": "s3cret"}):
            response = self._get(
                _profile(
                    self.proxy_port,
                    username="fixture-user",
                    secret_env="RSSNEWS_PROXY_SECRET",
                )
            )
        self.assertEqual(response.status_code, 200)
        expected = "Proxy-Authorization: Basic " + base64.b64encode(b"fixture-user:s3cret").decode()
        self.assertIn(expected, self.proxy.headers[0])
        self.assertNotIn("Proxy-Authorization", self.target.requests[0]["headers"])

    def test_proxy_secret_env_outside_namespace_is_refused_before_connect(self):
        with mock.patch.dict(os.environ, {"R30_PROXY_SECRET": "s3cret"}):
            with self.assertRaises(url_safety.ProxyRouteError):
                self._get(
                    _profile(
                        self.proxy_port,
                        username="fixture-user",
                        secret_env="R30_PROXY_SECRET",
                    )
                )
        self.assertEqual(self.proxy.headers, [])

    @override_settings(SSRF_PROXY_SECRET_ENVS=["R30_PROXY_SECRET"])
    def test_proxy_secret_env_explicit_allowlist_is_allowed(self):
        with mock.patch.dict(os.environ, {"R30_PROXY_SECRET": "s3cret"}):
            response = self._get(
                _profile(
                    self.proxy_port,
                    username="fixture-user",
                    secret_env="R30_PROXY_SECRET",
                )
            )
        self.assertEqual(response.status_code, 200)
        expected = "Proxy-Authorization: Basic " + base64.b64encode(b"fixture-user:s3cret").decode()
        self.assertIn(expected, self.proxy.headers[0])

    def test_proxy_refusal_has_no_direct_fallback(self):
        profile = _profile(self.proxy_port + 1)
        with self.assertRaises(url_safety.ProxyRouteError):
            self._get(profile)
        self.assertEqual(self.target.requests, [])

    def test_disabled_profile_fails_closed(self):
        with self.assertRaises(url_safety.ProxyRouteError):
            self._get(_profile(self.proxy_port, enabled=False))
        self.assertEqual(self.proxy.headers, [])

    def test_invalid_proxy_profiles_fail_before_connect(self):
        for overrides in (
            {"proxy_host": "127.0.0.1/evil"},
            {"proxy_host": "127.0.0.1\r\nX-Injected: yes"},
            {"proxy_port": 0},
            {"kind": "socks5"},
        ):
            with self.subTest(overrides=overrides):
                with self.assertRaises(url_safety.ProxyRouteError):
                    self._get(_profile(self.proxy_port, **overrides))
        self.assertEqual(self.proxy.headers, [])

    def test_proxy_rejects_userinfo_control_chars_and_dangerous_schemes(self):
        for url in (
            "http://user:pass@example.com/article",
            "http://example.com/article\nX-Injected: yes",
            "gopher://example.com/article",
            "file:///etc/passwd",
            "http://example.com\\@127.0.0.1/article",
        ):
            with self.subTest(url=url):
                with self.assertRaises(url_safety.UnsafeUrlError):
                    self._get(url=url)
        self.assertEqual(self.proxy.headers, [])

    def test_connect_status_line_is_strictly_parsed(self):
        for reply in (
            b"HTTP/1.1 2000 OK\r\n\r\n",
            b"HTTP/1.1 20 OK\r\n\r\n",
            b"HTTP/1.1 200Connection\r\n\r\n",
            b"NOT-HTTP 200 OK\r\n\r\n",
            b"HTTP/1.1 200 OK\r\n\r\n",
        ):
            with self.subTest(reply=reply):
                proxy = self._static_proxy(reply)
                if reply == b"HTTP/1.1 200 OK\r\n\r\n":
                    sock = url_safety._proxy_tunnel_socket(
                        {
                            "host": "127.0.0.1",
                            "port": proxy.server_address[1],
                            "username": "",
                            "password": "",
                        },
                        "example.com",
                        80,
                        "93.184.216.34",
                        5,
                    )
                    sock.close()
                    self.assertEqual(len(proxy.headers), 1)
                    continue
                with self.assertRaises(url_safety.ProxyRouteError):
                    self._get(_profile(proxy.server_address[1]))
                self.assertEqual(len(proxy.headers), 1)
        self.assertEqual(self.target.requests, [])

    def test_connect_non_retryable_status_is_not_retried(self):
        proxy = self._static_proxy(b"HTTP/1.1 403 Forbidden\r\n\r\n")
        addresses = [
            ipaddress.ip_address("93.184.216.34"),
            ipaddress.ip_address("2606:4700:10::6814:179a"),
        ]
        with mock.patch.object(
            url_safety,
            "resolve_public_address",
            return_value=("example.com", self.target_port, addresses),
        ):
            with self.assertRaises(url_safety.ProxyRouteError) as raised:
                self._get(_profile(proxy.server_address[1]))
        self.assertEqual(raised.exception.status_code, 403)
        self.assertEqual(len(proxy.headers), 1)
        self.assertEqual(self.target.requests, [])

    def test_connect_ipv6_authority_is_bracketed(self):
        proxy = self._static_proxy(b"HTTP/1.1 200 Connection established\r\n\r\n")
        config = {
            "name": "fixture",
            "host": "127.0.0.1",
            "port": proxy.server_address[1],
            "username": "",
            "password": "",
        }
        sock = url_safety._proxy_tunnel_socket(
            config, "example.com", 443, "2606:4700:10::6814:179a", 5
        )
        sock.close()
        header = proxy.headers[0]
        self.assertEqual(
            header.split("\r\n", 1)[0],
            "CONNECT [2606:4700:10::6814:179a]:443 HTTP/1.1",
        )
        self.assertIn("Host: [2606:4700:10::6814:179a]:443", header)

    def test_dual_stack_connect_falls_back_to_next_validated_address(self):
        proxy = _start_server(_ScriptedProxyHandler)
        proxy.headers = []
        proxy.replies = [
            b"HTTP/1.1 502 Bad Gateway\r\n\r\n",
            b"HTTP/1.1 200 Connection established\r\n\r\n",
        ]
        proxy.lock = threading.Lock()
        proxy.forward_port = self.target_port
        self.addCleanup(_stop_server, proxy)
        addresses = [
            ipaddress.ip_address("2606:4700:10::6814:179a"),
            ipaddress.ip_address("93.184.216.34"),
        ]
        with mock.patch.object(
            url_safety,
            "resolve_public_address",
            return_value=("example.com", self.target_port, addresses),
        ):
            response = self._get(_profile(proxy.server_address[1]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(proxy.headers), 2)
        self.assertEqual(
            proxy.headers[0].split("\r\n", 1)[0],
            "CONNECT 93.184.216.34:%s HTTP/1.1" % self.target_port,
        )
        self.assertEqual(
            proxy.headers[1].split("\r\n", 1)[0],
            "CONNECT [2606:4700:10::6814:179a]:%s HTTP/1.1" % self.target_port,
        )
        self.assertEqual(len(self.target.requests), 1)

    def test_tls_failure_does_not_retry_next_address(self):
        proxy = self._static_proxy(b"HTTP/1.1 200 Connection established\r\n\r\n")

        class _FakeContext:
            def __init__(self):
                self.server_hostname = None

            def wrap_socket(self, sock, server_hostname=None):
                self.server_hostname = server_hostname
                raise ssl.SSLError("certificate verify failed")

        context = _FakeContext()
        addresses = [
            ipaddress.ip_address("93.184.216.34"),
            ipaddress.ip_address("2606:4700:10::6814:179a"),
        ]
        with mock.patch.object(
            url_safety,
            "resolve_public_address",
            return_value=("example.com", 443, addresses),
        ):
            with mock.patch.object(
                url_safety.ssl, "create_default_context", return_value=context
            ):
                with self.assertRaises(url_safety.ProxyRouteError):
                    self._get(
                        _profile(proxy.server_address[1]),
                        url="https://example.com/article",
                    )
        self.assertEqual(len(proxy.headers), 1)
        self.assertEqual(context.server_hostname, "example.com")

    def test_cross_origin_redirect_drops_sensitive_headers_through_proxy(self):
        target2 = _start_server(_TargetHandler, http.server.ThreadingHTTPServer)
        target2.requests = []
        target2.response_fn = None
        self.addCleanup(_stop_server, target2)
        port1 = self.target_port
        port2 = target2.server_address[1]

        def redirect(handler):
            return 302, {"Location": "http://example.com:%s/second" % port2}, b""

        self.target.response_fn = redirect

        def resolver(url, allowed_networks=None):
            parsed = urlparse(url)
            return ("example.com", parsed.port, ["127.0.0.1"])

        with mock.patch.object(
            url_safety, "resolve_public_address", side_effect=resolver
        ):
            response = self._get(
                url="http://example.com:%s/first" % port1,
                headers={
                    "Authorization": "Bearer secret",
                    "Cookie": "s=1",
                    "If-None-Match": "v1",
                },
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b"proxy route target response")
        self.assertEqual(
            self.target.requests[0]["headers"].get("Authorization"), "Bearer secret"
        )
        self.assertNotIn("Authorization", target2.requests[0]["headers"])
        self.assertNotIn("Cookie", target2.requests[0]["headers"])
        self.assertEqual(target2.requests[0]["headers"].get("If-None-Match"), "v1")

    def test_proxy_decodes_gzip_and_deflate_within_cap(self):
        payload = b"bounded article body " * 200
        compressor = zlib.compressobj(wbits=-15)
        raw_deflate = compressor.compress(payload) + compressor.flush()
        cases = [
            ("gzip", gzip.compress(payload)),
            ("deflate", zlib.compress(payload)),
            ("deflate", raw_deflate),
        ]
        for encoding, body in cases:
            with self.subTest(encoding=encoding, size=len(body)):
                self.target.requests[:] = []
                self.target.response_fn = (
                    lambda handler, enc=encoding, payload_body=body: (
                        200,
                        {"Content-Encoding": enc},
                        payload_body,
                    )
                )
                response = self._get(max_bytes=10000)
                self.assertEqual(response.content, payload)

    def test_proxy_rejects_compressed_bomb(self):
        bomb = gzip.compress(b"A" * (4 * 1024 * 1024))
        self.target.response_fn = lambda handler: (
            200,
            {"Content-Encoding": "gzip"},
            bomb,
        )
        with self.assertRaises(url_safety.ResponseTooLargeError):
            self._get(max_bytes=1024)
        self.assertEqual(len(self.target.requests), 1)

    def test_proxy_rejects_oversize_uncompressed_body(self):
        self.target.response_fn = lambda handler: (
            200,
            {"Content-Type": "text/plain"},
            b"x" * 4096,
        )
        with self.assertRaises(url_safety.ResponseTooLargeError):
            self._get(max_bytes=1024)
        self.assertEqual(len(self.target.requests), 1)

    def test_feed_fetch_helpers_pass_the_feed_route(self):
        feed = SimpleNamespace(route_profile=_profile(self.proxy_port))
        fetcher = FetchFeed.__new__(FetchFeed)
        fetcher.feed = feed
        fetcher.route_profile = feed.route_profile
        with mock.patch("utils.feed_fetcher.safe_requests_get", return_value="response") as safe:
            self.assertEqual(fetcher._safe_get("http://example.com/feed"), "response")
        self.assertEqual(safe.call_args.kwargs["route_profile"], feed.route_profile)
