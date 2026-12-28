"""CI-only guard: refuse non-loopback sockets during story-hashes tests/probe.

Loaded through PYTHONPATH. The GitHub job only needs PostgreSQL and Redis on
127.0.0.1; any external network attempt fails loudly instead of silently
reaching the internet.
"""

import builtins
import os
import socket

if os.environ.get("STORY_HASHES_NETGUARD") == "1":
    builtins._STORY_HASHES_NETGUARD = True
    marker = os.environ.get("STORY_HASHES_NETGUARD_MARKER")
    if marker:
        with open(marker, "a", encoding="utf-8") as handle:
            handle.write("active pid=%s\n" % os.getpid())

    _orig_connect = socket.socket.connect
    _orig_connect_ex = socket.socket.connect_ex
    _orig_getaddrinfo = socket.getaddrinfo
    _allowed_hosts = {"127.0.0.1", "::1", "localhost", "", None}

    def _allowed_host(host):
        if isinstance(host, bytes):
            host = host.decode("ascii", "replace")
        return host in _allowed_hosts

    def _guard_address(address):
        if isinstance(address, tuple) and address:
            if not _allowed_host(address[0]):
                raise RuntimeError("external network blocked by story-hashes netguard: %r" % (address,))
        elif not isinstance(address, str):
            raise RuntimeError("unsupported socket address blocked by story-hashes netguard: %r" % (address,))

    def _connect(self, address):
        _guard_address(address)
        return _orig_connect(self, address)

    def _connect_ex(self, address):
        _guard_address(address)
        return _orig_connect_ex(self, address)

    def _getaddrinfo(host, *args, **kwargs):
        if not _allowed_host(host):
            raise RuntimeError("external DNS blocked by story-hashes netguard: %r" % (host,))
        return _orig_getaddrinfo(host, *args, **kwargs)

    socket.socket.connect = _connect
    socket.socket.connect_ex = _connect_ex
    socket.getaddrinfo = _getaddrinfo
