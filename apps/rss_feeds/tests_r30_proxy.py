"""R30 route-profile tests: a real local CONNECT proxy, validated target IP pinning,
and fail-closed behavior when the route is unavailable."""

import base64
import http.server
import ipaddress
import os
import select
import socket
import socketserver
import threading
from types import SimpleNamespace
from unittest import mock

from django.test import SimpleTestCase

from utils import url_safety
from utils.feed_fetcher import FetchFeed


class _TargetHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.requests.append(
            {"path": self.path, "host": self.headers.get("Host"), "headers": dict(self.headers)}
        )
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


def _start_server(handler, cls=socketserver.ThreadingTCPServer):
    server = cls(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server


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


class R30ProxyRouteTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.target = _start_server(_TargetHandler, http.server.ThreadingHTTPServer)
        cls.target.requests = []
        cls.proxy = _start_server(_ProxyHandler)
        cls.proxy.headers = []
        cls.proxy.targets = []
        cls.proxy_port = cls.proxy.server_address[1]
        cls.target_port = cls.target.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.proxy.shutdown()
        cls.proxy.server_close()
        cls.target.shutdown()
        cls.target.server_close()
        super().tearDownClass()

    def setUp(self):
        self.proxy.headers[:] = []
        self.proxy.targets[:] = []
        self.target.requests[:] = []
        self.patches = [
            mock.patch.object(url_safety, "validate_public_url", side_effect=lambda url, allowed_networks=None: url),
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
        url = url or "http://example.com/article?x=1"
        return url_safety.safe_requests_request(
            "GET", url, route_profile=profile or _profile(self.proxy_port),
            allowed_networks=[ipaddress.ip_network("127.0.0.0/8")],
            timeout=5, **kwargs,
        )

    def test_connect_pins_the_validated_target_ip_and_preserves_host(self):
        response = self._get()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b"proxy route target response")
        self.assertEqual(self.proxy.targets, ["127.0.0.1:%s" % self.target_port])
        self.assertEqual(self.target.requests[0]["host"], "example.com:%s" % self.target_port)
        self.assertEqual(self.target.requests[0]["path"], "/article?x=1")

    def test_proxy_credentials_go_to_connect_only(self):
        with mock.patch.dict(os.environ, {"R30_PROXY_SECRET": "s3cret"}):
            response = self._get(_profile(self.proxy_port, username="fixture-user", secret_env="R30_PROXY_SECRET"))
        self.assertEqual(response.status_code, 200)
        expected = "Proxy-Authorization: Basic " + base64.b64encode(b"fixture-user:s3cret").decode()
        self.assertIn(expected, self.proxy.headers[0])
        self.assertNotIn("Proxy-Authorization", self.target.requests[0]["headers"])

    def test_proxy_refusal_has_no_direct_fallback(self):
        profile = _profile(self.proxy_port + 1)
        with self.assertRaises(url_safety.ProxyRouteError):
            self._get(profile)
        self.assertEqual(self.target.requests, [])

    def test_disabled_profile_fails_closed(self):
        with self.assertRaises(url_safety.ProxyRouteError):
            self._get(_profile(self.proxy_port, enabled=False))
        self.assertEqual(self.proxy.headers, [])

    def test_feed_fetch_helpers_pass_the_feed_route(self):
        feed = SimpleNamespace(route_profile=_profile(self.proxy_port))
        fetcher = FetchFeed.__new__(FetchFeed)
        fetcher.feed = feed
        fetcher.route_profile = feed.route_profile
        with mock.patch("utils.feed_fetcher.safe_requests_get", return_value="response") as safe:
            self.assertEqual(fetcher._safe_get("http://example.com/feed"), "response")
        self.assertEqual(safe.call_args.kwargs["route_profile"], feed.route_profile)
