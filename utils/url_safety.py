import base64
import http.client
import ipaddress
import logging
import os
import re
import socket
import ssl
import time
import zlib
from typing import NamedTuple
from urllib.parse import urljoin, urlparse, urlunparse

import httpx
import requests
from django.conf import settings
from requests.structures import CaseInsensitiveDict
from requests.utils import get_encoding_from_headers

try:
    from curl_cffi import CurlOpt
    from curl_cffi import requests as curl_cffi_requests
    from curl_cffi.requests.exceptions import RequestException as CurlCffiRequestException
    from curl_cffi.requests.exceptions import SSLError as CurlCffiSSLError
    from curl_cffi.requests.exceptions import Timeout as CurlCffiTimeout
except ImportError:
    CurlOpt = None
    curl_cffi_requests = None
    CurlCffiRequestException = ()
    CurlCffiSSLError = ()
    CurlCffiTimeout = ()

BLOCKED_PRIVATE_URL_MESSAGE = "This address points to a private or reserved network."
HTTP_SCHEMES = ("http", "https")
MAX_REDIRECTS = 5
# A plain requests client gets a Cloudflare challenge page from any site whose bot filter
# judges the TLS handshake instead of the User-Agent, no matter which UA it sends, and
# linux.do answers 403 "Just a moment..." to every UA tried. curl_cffi speaks the same
# TLS and HTTP/2 stack as the browser it impersonates, which is what those filters check,
# so the same URL answers 200 application/rss+xml. Set FEED_FETCH_IMPERSONATE to another
# curl_cffi profile (chrome136, safari, firefox) or to an empty string to turn this off
# and fetch with plain requests.
DEFAULT_IMPERSONATE = "chrome"
# Bounded response defaults. Every outbound fetch goes through safe_requests_request,
# which caps both the bytes read from the wire and the bytes produced by gzip/deflate
# decompression. Feeds/XML/JSON and full-text articles share the 8 MiB default (a long
# article is far below this; an RSS feed that exceeds it is truncated rather than
# buffered without bound). The image proxy passes its own 16 MiB limit explicitly.
DEFAULT_MAX_BYTES = 8 * 1024 * 1024
FEED_MAX_BYTES = DEFAULT_MAX_BYTES
ARTICLE_MAX_BYTES = DEFAULT_MAX_BYTES
JSON_MAX_BYTES = 4 * 1024 * 1024
IMAGE_MAX_BYTES = 16 * 1024 * 1024
CONNECT_HEADER_LIMIT = 16 * 1024
READ_CHUNK_SIZE = 64 * 1024
# Proxy credentials may only come from an explicit allowlist or this namespace. An
# admin-entered profile must not be able to read arbitrary process secrets such as
# DATABASE_URL or a provider API key into a Proxy-Authorization header.
PROXY_SECRET_ENV_PREFIXES = ("RSSNEWS_PROXY_",)
# Headers that must not follow a redirect to another origin (scheme, host or port
# changed). Proxy-Authorization is only ever sent on the CONNECT request itself.
SENSITIVE_HEADERS = frozenset(
    (
        "authorization",
        "cookie",
        "proxy-authorization",
        "x-api-key",
        "x-auth-token",
        "x-access-token",
    )
)
logger = logging.getLogger(__name__)


class ValidatedTarget(NamedTuple):
    """Immutable result of a single resolve-and-validate step.

    ``addresses`` is a tuple of ``ipaddress`` objects that were each checked by
    ``_validate_public_ip`` (or the per-request allowlist). The transport must connect
    only to one of these exact values; it must never resolve ``hostname`` again.
    """

    hostname: str
    port: int
    addresses: tuple


class ResponseTooLargeError(requests.RequestException, ValueError):
    """Raised before an over-limit or decompression-bomb response is buffered."""


class UnsafeUrlError(requests.RequestException, ValueError):
    pass


def _impersonate_target():
    target = getattr(settings, "FEED_FETCH_IMPERSONATE", None)
    if target is None:
        target = os.environ.get("FEED_FETCH_IMPERSONATE", DEFAULT_IMPERSONATE)
    return (target or "").strip()


def _default_max_bytes():
    value = getattr(settings, "SSRF_MAX_RESPONSE_BYTES", None)
    if value is None:
        value = os.environ.get("SSRF_MAX_RESPONSE_BYTES", DEFAULT_MAX_BYTES)
    try:
        value = int(value)
    except (TypeError, ValueError):
        value = DEFAULT_MAX_BYTES
    return value if value > 0 else DEFAULT_MAX_BYTES


def _effective_max_bytes(max_bytes):
    if max_bytes is None:
        return _default_max_bytes()
    try:
        value = int(max_bytes)
    except (TypeError, ValueError) as e:
        raise ValueError("max_bytes must be a positive integer.") from e
    if value <= 0:
        raise ValueError("max_bytes must be a positive integer.")
    return value


def _deadline_for(timeout):
    if isinstance(timeout, (int, float)) and timeout and timeout > 0:
        return time.monotonic() + float(timeout)
    if isinstance(timeout, (tuple, list)) and timeout:
        values = [
            float(value)
            for value in timeout
            if isinstance(value, (int, float)) and value and value > 0
        ]
        if values:
            return time.monotonic() + sum(values)
    return None


def _header_get(headers, name):
    """Case-insensitive header lookup that also works with plain test dicts."""
    if headers is None:
        return None
    try:
        value = headers.get(name)
    except AttributeError:
        return None
    if value is not None:
        return value
    lower_name = name.lower()
    try:
        items = headers.items()
    except AttributeError:
        return None
    for key, value in items:
        if str(key).lower() == lower_name:
            return value
    return None


def _parse_content_length(value):
    if value is None:
        return None
    try:
        return int(str(value).split(",")[0].strip())
    except (TypeError, ValueError):
        return None


def _redact_url(url):
    """A URL safe for logs: no query string, fragment or userinfo."""
    try:
        parsed = urlparse(url)
        host = parsed.hostname or ""
        if ":" in host and not host.startswith("["):
            host = "[%s]" % host
        port = parsed.port
        default_port = 443 if parsed.scheme == "https" else 80
        netloc = host if port in (None, default_port) else "%s:%s" % (host, port)
        return "%s://%s%s" % (parsed.scheme, netloc, parsed.path or "/")
    except Exception:  # noqa: BLE001 - logging must never fail the request path
        return "<url>"


def _address_sort_key(address):
    return (getattr(address, "version", 4) != 4, str(address))


def _ordered_addresses(addresses):
    return sorted(addresses, key=_address_sort_key)


def _coerce_address(value):
    if isinstance(value, (ipaddress.IPv4Address, ipaddress.IPv6Address)):
        return value
    try:
        return ipaddress.ip_address(str(value).strip().strip("[]"))
    except ValueError as e:
        raise UnsafeUrlError("URL resolved to an invalid IP address.") from e


def _coerce_target(target, allowed_networks=None):
    """Return an immutable, re-validated ValidatedTarget.

    Test doubles and older callers may hand in a plain ``(hostname, port, addresses)``
    tuple with strings. Every address is validated here again, so a patched or stale
    pin can never smuggle a private address into a socket/curl/CONNECT call.
    """
    if target is None:
        return None
    if isinstance(target, ValidatedTarget):
        hostname, port, addresses = target
    elif isinstance(target, dict):
        hostname = target.get("hostname")
        port = target.get("port")
        addresses = target.get("addresses") or ()
    else:
        try:
            hostname, port, addresses = target
        except (TypeError, ValueError) as e:
            raise UnsafeUrlError("Invalid validated target.") from e
    hostname = _ascii_hostname(str(hostname or ""))
    try:
        port = int(port)
    except (TypeError, ValueError) as e:
        raise UnsafeUrlError("Invalid validated target port.") from e
    if not (0 < port <= 65535):
        raise UnsafeUrlError("Invalid validated target port.")
    validated = []
    for address in addresses or ():
        address = _coerce_address(address)
        address = _validate_public_ip(address, allowed_networks)
        validated.append(address)
    if not validated:
        raise UnsafeUrlError("No validated target address.")
    return ValidatedTarget(
        hostname, port, tuple(_ordered_addresses(set(validated)))
    )


def _is_ip_literal(hostname):
    try:
        ipaddress.ip_address(hostname)
        return True
    except ValueError:
        return False


def _ascii_hostname(hostname):
    hostname = (hostname or "").strip().strip("[]")
    if not hostname:
        raise UnsafeUrlError("URL must include a hostname.")
    try:
        ipaddress.ip_address(hostname)
        return hostname
    except ValueError:
        pass
    try:
        ascii_hostname = hostname.encode("idna").decode("ascii").lower()
    except UnicodeError as e:
        raise UnsafeUrlError("Invalid URL hostname.") from e
    if (
        not ascii_hostname
        or any(ch.isspace() for ch in ascii_hostname)
        or any(ch in ascii_hostname for ch in ("/", "\\", "@", "?", ":"))
    ):
        raise UnsafeUrlError("Invalid URL hostname.")
    return ascii_hostname


def _parse_http_url(url):
    """Validate syntax once and return ``(normalized_url, parsed, hostname, port)``.

    This never resolves DNS. It rejects backslashes (urllib3/urlparse disagree on the
    authority), control characters (header injection), userinfo (ambiguous authority),
    non-http(s) schemes and malformed ports before any resolver or socket is involved.
    """
    raw = url or ""
    if "\\" in raw:
        raise UnsafeUrlError("Invalid URL.")
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in raw):
        raise UnsafeUrlError("Invalid URL.")
    try:
        normalized = normalize_url_for_safety(raw)
        parsed = urlparse(normalized)
        raw_hostname = parsed.hostname
    except ValueError as e:
        raise UnsafeUrlError("Invalid URL.") from e
    if parsed.scheme not in HTTP_SCHEMES:
        raise UnsafeUrlError("Only http and https URLs are allowed.")
    if parsed.username is not None or parsed.password is not None:
        raise UnsafeUrlError("URL userinfo is not allowed.")
    if not raw_hostname:
        raise UnsafeUrlError("URL must include a hostname.")
    hostname = _ascii_hostname(raw_hostname)
    port = _port_or_default(parsed)
    # Pin and URL must agree on the exact hostname: libcurl does its own IDNA
    # conversion, so hand it the same ASCII form that CURLOPT_RESOLVE pins. This
    # also lowercases ASCII hosts and brackets IPv6 literals consistently.
    netloc = _format_host(hostname)
    if parsed.port is not None:
        netloc = "%s:%d" % (netloc, port)
    if parsed.netloc != netloc:
        parsed = parsed._replace(netloc=netloc)
        normalized = urlunparse(parsed)
    return normalized, parsed, hostname, port


def _resolve_hostname(hostname, port):
    try:
        return {ipaddress.ip_address(hostname)}
    except ValueError:
        pass

    try:
        infos = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError, OSError) as e:
        raise UnsafeUrlError("Could not resolve URL hostname.") from e

    addresses = set()
    for info in infos:
        try:
            addresses.add(ipaddress.ip_address(info[4][0]))
        except ValueError as e:
            raise UnsafeUrlError("URL resolved to an invalid IP address.") from e
    if not addresses:
        raise UnsafeUrlError("Could not resolve URL hostname.")
    return addresses


def _validate_public_ip(address, allowed_networks=None):
    if not isinstance(address, (ipaddress.IPv4Address, ipaddress.IPv6Address)):
        address = _coerce_address(address)
    mapped_address = getattr(address, "ipv4_mapped", None)
    if mapped_address:
        address = mapped_address
    # A self-hosted instance can opt specific ranges back in through
    # settings.SSRF_ALLOWED_NETWORKS. It is empty by default, so production
    # still rejects every non-global address.
    for allowed_network in tuple(getattr(settings, "SSRF_ALLOWED_NETWORKS", ()) or ()) + tuple(
        allowed_networks or ()
    ):
        if address in ipaddress.ip_network(allowed_network):
            return address
    if (
        not address.is_global
        or address.is_private
        or address.is_loopback
        or address.is_link_local
        or address.is_multicast
        or address.is_reserved
        or address.is_unspecified
    ):
        raise UnsafeUrlError("%s %s" % (BLOCKED_PRIVATE_URL_MESSAGE, address))
    return address


def _resolve_and_validate(hostname, port, allowed_networks=None):
    """Resolve exactly once and validate every returned address.

    A mixed answer (for example one public and one loopback address) fails the whole
    host: filtering out only the bad address would still leave a rebinding race in
    which a later lookup could select the dropped one. No address is returned unless
    every address in this resolution passed ``_validate_public_ip``.
    """
    addresses = _resolve_hostname(hostname, port)
    validated = []
    for address in addresses:
        address = _coerce_address(address)
        address = _validate_public_ip(address, allowed_networks)
        validated.append(address)
    if not validated:
        raise UnsafeUrlError("Could not resolve URL hostname.")
    return tuple(_ordered_addresses(set(validated)))


def normalize_url_for_safety(url):
    url = (url or "").strip()
    if url.startswith("feed://"):
        url = "http://%s" % url[7:]
    parsed = urlparse(url)
    if parsed.scheme:
        return url
    if parsed.netloc:
        return "http://%s" % url.lstrip("/")
    return "http://%s" % url


def validate_public_url(url, allowed_networks=None):
    normalized, _parsed, hostname, port = _parse_http_url(url)
    _resolve_and_validate(hostname, port, allowed_networks)
    return normalized


def resolve_public_address(url, allowed_networks=None):
    """Return ``ValidatedTarget(hostname, port, validated_addresses)`` for a public URL.

    The hostname is resolved exactly once and every returned address is validated
    before the result is handed to a transport. Callers that cannot pin a connection
    should refuse the request rather than resolve again.
    """
    _normalized, _parsed, hostname, port = _parse_http_url(url)
    addresses = _resolve_and_validate(hostname, port, allowed_networks)
    return ValidatedTarget(hostname, port, addresses)


def _read_cffi_bounded(cffi_response, max_bytes, deadline=None):
    """Consume a curl_cffi streaming response, aborting at ``max_bytes`` decoded bytes.

    curl_cffi decodes Content-Encoding incrementally while streaming, so the cap is
    enforced on decompressed output before a gzip/deflate bomb can be buffered.
    """
    headers = getattr(cffi_response, "headers", None) or {}
    declared = _parse_content_length(_header_get(headers, "Content-Length"))
    if declared is not None and declared > max_bytes:
        cffi_response.close()
        raise ResponseTooLargeError("The response exceeded the configured size limit.")
    chunks = []
    total = 0
    try:
        for chunk in cffi_response.iter_content():
            if not chunk:
                continue
            if deadline is not None and time.monotonic() > deadline:
                raise requests.Timeout("The response exceeded the configured time limit.")
            total += len(chunk)
            if total > max_bytes:
                raise ResponseTooLargeError(
                    "The response exceeded the configured size limit."
                )
            chunks.append(chunk)
    except (ResponseTooLargeError, requests.Timeout):
        cffi_response.close()
        raise
    except Exception:
        try:
            cffi_response.close()
        except Exception:  # noqa: BLE001
            pass
        raise
    return b"".join(chunks)


def _read_requests_bounded(response, max_bytes, deadline=None):
    """Read a requests streaming response with a cap on decoded bytes."""
    declared = _parse_content_length(_header_get(response.headers, "Content-Length"))
    if declared is not None and declared > max_bytes:
        response.close()
        raise ResponseTooLargeError("The response exceeded the configured size limit.")
    chunks = []
    total = 0
    try:
        for chunk in response.iter_content(chunk_size=READ_CHUNK_SIZE):
            if not chunk:
                continue
            if deadline is not None and time.monotonic() > deadline:
                raise requests.Timeout("The response exceeded the configured time limit.")
            total += len(chunk)
            if total > max_bytes:
                raise ResponseTooLargeError(
                    "The response exceeded the configured size limit."
                )
            chunks.append(chunk)
    except (ResponseTooLargeError, requests.Timeout):
        response.close()
        raise
    except Exception:
        try:
            response.close()
        except Exception:  # noqa: BLE001
            pass
        raise
    body = b"".join(chunks)
    response._content = body
    response._content_consumed = True
    return body


def _finalize_streaming_response(response, max_bytes, deadline=None):
    """Finish an opt-in streaming requests response after the peer check."""
    session = getattr(response, "_safety_session", None)
    peer = _peer_ip_from_response(response)
    try:
        _read_requests_bounded(response, max_bytes, deadline)
    finally:
        if peer is not None:
            response._peer_ip = str(peer)
        if session is not None:
            try:
                session.close()
            except Exception:  # noqa: BLE001
                pass
        for attribute in ("_safety_session", "_safety_streaming"):
            try:
                delattr(response, attribute)
            except AttributeError:
                pass


def _unpinned_requests_request(method, url, max_bytes, allowed_networks, deadline, **kwargs):
    """Operator opt-in unpinned requests path, with trust_env really disabled.

    ``proxies={}`` alone still merges HTTP(S)_PROXY from the environment because
    requests' Session defaults to trust_env=True; that would let an environment proxy
    resolve the target itself. A dedicated Session with trust_env=False is used, and
    the body is streamed with a cap instead of calling ``requests.request``.
    """
    kwargs.pop("allow_redirects", None)
    kwargs.pop("stream", None)
    kwargs.pop("proxies", None)
    kwargs.pop("proxy", None)
    if kwargs.get("verify") is not None and not kwargs.get("verify"):
        raise UnsafeUrlError("TLS verification cannot be disabled.")
    session = requests.Session()
    session.trust_env = False
    try:
        response = session.request(
            method, url, stream=True, allow_redirects=False, **kwargs
        )
    except Exception:
        session.close()
        raise
    response._safety_streaming = True
    response._safety_session = session
    return response


def _requests_response_from_cffi(cffi_response, body=None):
    # curl_cffi answers with its own Response type, and callers here rely on
    # requests.Response behaviour: truthiness (a 4xx or 5xx response is falsy, see
    # utils/feed_fetcher.py), is_redirect, iter_content, and .history.
    response = requests.Response()
    response.status_code = cffi_response.status_code
    response.reason = getattr(cffi_response, "reason", "") or ""
    response.headers = CaseInsensitiveDict(cffi_response.headers.items())
    if body is None:
        body = getattr(cffi_response, "content", b"") or b""
    response._content = body
    response._content_consumed = True
    response.url = str(cffi_response.url)
    response.encoding = get_encoding_from_headers(response.headers)
    # Keep the protocol curl_cffi really negotiated for the fetch log in
    # utils/feed_fetcher.py.
    response.http_version = getattr(cffi_response, "http_version", None)
    return response


def _browser_request(
    method, url, max_bytes=None, allowed_networks=None, target=None, deadline=None, **kwargs
):
    """request() with a browser TLS fingerprint, pinned to the validated address.

    Callers only ever see a requests.Response. Two transports exist and only one of
    them can be pinned: curl_cffi accepts CURLOPT_RESOLVE, plain requests does not.
    The plain-requests path is therefore refused by default instead of silently
    downgrading the connection guarantee; an operator who needs it (no curl_cffi
    wheel for the platform) must opt in with SSRF_ALLOW_UNPINNED_TRANSPORT=1 and
    accepts that the peer check happens after the request was already sent.
    """
    max_bytes = _effective_max_bytes(max_bytes)
    normalized, _parsed, hostname, port = _parse_http_url(url)
    if target is None:
        target = resolve_public_address(normalized, allowed_networks=allowed_networks)
    pin = _coerce_target(target, allowed_networks)
    if pin.hostname != hostname or pin.port != port:
        raise UnsafeUrlError(
            "The validated target does not match the URL hostname or port."
        )
    kwargs = dict(kwargs)
    kwargs.pop("proxies", None)
    kwargs.pop("proxy", None)
    if kwargs.get("verify") is not None and not kwargs.get("verify"):
        raise UnsafeUrlError("TLS verification cannot be disabled.")
    if kwargs.get("headers"):
        kwargs["headers"] = {
            key: value
            for key, value in kwargs["headers"].items()
            if value is not None and str(key).lower() != "proxy-authorization"
        }
    impersonate = _impersonate_target()
    if deadline is None:
        deadline = _deadline_for(kwargs.get("timeout"))

    if curl_cffi_requests is None or not impersonate:
        if getattr(settings, "SSRF_VERIFY_PEER_ADDRESS", True) and not getattr(
            settings, "SSRF_ALLOW_UNPINNED_TRANSPORT", False
        ):
            raise UnsafeUrlError(
                "No connection-pinning transport is available for this request."
            )
        return _unpinned_requests_request(
            method,
            normalized,
            max_bytes,
            allowed_networks,
            deadline,
            **kwargs,
        )

    cffi_kwargs = dict(kwargs)
    cffi_kwargs.pop("allow_redirects", None)
    # Streaming is used so the decoded body is read through iter_content() with a hard
    # cap. curl_cffi decompresses incrementally while streaming, unlike its buffered
    # mode which materialises the whole body before this module can inspect it.
    cffi_kwargs.pop("stream", None)
    headers = cffi_kwargs.get("headers")
    if headers:
        cffi_kwargs["headers"] = {
            name: value
            for name, value in headers.items()
            if value is not None and name.lower() != "proxy-authorization"
        }

    literal_host = _is_ip_literal(pin.hostname)
    last_error = None
    for address in _ordered_addresses(pin.addresses):
        if deadline is not None and time.monotonic() > deadline:
            raise requests.Timeout("The request exceeded the configured time limit.")
        session = curl_cffi_requests.Session(impersonate=impersonate, trust_env=False)
        cffi_response = None
        try:
            if not literal_host:
                address_text = str(address)
                if address.version == 6:
                    address_text = "[%s]" % address_text
                session.curl.setopt(
                    CurlOpt.RESOLVE,
                    ["%s:%s:%s" % (pin.hostname, pin.port, address_text)],
                )
            cffi_response = session.request(
                method,
                normalized,
                allow_redirects=False,
                stream=True,
                **cffi_kwargs,
            )
            body = _read_cffi_bounded(cffi_response, max_bytes, deadline)
        except ResponseTooLargeError:
            raise
        except CurlCffiTimeout:
            if cffi_response is not None:
                try:
                    cffi_response.close()
                except Exception:  # noqa: BLE001
                    pass
            raise
        except CurlCffiSSLError as e:
            # A certificate/hostname failure is not an unreachable-address condition;
            # fail conservatively instead of trying another address.
            if cffi_response is not None:
                try:
                    cffi_response.close()
                except Exception:  # noqa: BLE001
                    pass
            raise UnsafeUrlError("TLS verification failed for the pinned transport.") from e
        except CurlCffiRequestException as e:
            if cffi_response is not None:
                try:
                    cffi_response.close()
                except Exception:  # noqa: BLE001
                    pass
            message = str(e).lower()
            if any(
                token in message
                for token in ("certificate", "verify failed", "hostname mismatch")
            ):
                raise UnsafeUrlError(
                    "TLS verification failed for the pinned transport."
                ) from e
            last_error = e
            continue
        finally:
            session.close()

        peer_ip = getattr(cffi_response, "primary_ip", None) or None
        if peer_ip:
            try:
                peer = _validate_public_ip(
                    ipaddress.ip_address(str(peer_ip)), allowed_networks
                )
            except (ValueError, UnsafeUrlError) as e:
                try:
                    cffi_response.close()
                except Exception:  # noqa: BLE001
                    pass
                if isinstance(e, UnsafeUrlError):
                    raise
                raise UnsafeUrlError(
                    "The transport reported an invalid peer address."
                ) from e
            if peer not in pin.addresses:
                try:
                    cffi_response.close()
                except Exception:  # noqa: BLE001
                    pass
                raise UnsafeUrlError(
                    "The transport connected to an address that was not validated."
                )
        converted = _requests_response_from_cffi(cffi_response, body=body)
        converted._peer_ip = peer_ip
        try:
            cffi_response.close()
        except Exception:  # noqa: BLE001
            pass
        return converted

    # Retrying with plain requests would drop the pin and send the request to
    # whatever the second DNS answer says. That is the exact rebinding window
    # this module exists to close, so the retry is opt-in only.
    if not getattr(settings, "SSRF_ALLOW_UNPINNED_FALLBACK", False):
        raise UnsafeUrlError(
            "The pinned transport failed; refusing an unpinned retry."
        ) from last_error
    logger.warning(
        "curl_cffi failed for %s (%s); SSRF_ALLOW_UNPINNED_FALLBACK is on",
        _redact_url(normalized),
        type(last_error).__name__,
    )
    return _unpinned_requests_request(
        method,
        normalized,
        max_bytes,
        allowed_networks,
        deadline,
        **kwargs,
    )


def _origin(url):
    parsed = urlparse(url)
    try:
        hostname = _ascii_hostname(parsed.hostname or "")
    except UnsafeUrlError:
        hostname = (parsed.hostname or "").lower()
    return (parsed.scheme.lower(), hostname, _port_or_default(parsed))


def _strip_sensitive_headers(headers):
    if not headers:
        return headers
    return {
        key: value
        for key, value in headers.items()
        if key.lower() not in SENSITIVE_HEADERS
    }


def safe_requests_get(url, **kwargs):
    return safe_requests_request("GET", url, **kwargs)


def safe_requests_request(method, url, **kwargs):
    allow_redirects = kwargs.pop("allow_redirects", True)
    max_redirects = kwargs.pop("max_redirects", MAX_REDIRECTS)
    # Only the image proxy passes these: it has its own fake-IP allowance and a hard
    # body cap, and both must travel with the request rather than be re-derived.
    allowed_networks = kwargs.pop("allowed_networks", None)
    max_bytes = _effective_max_bytes(kwargs.pop("max_bytes", None))
    route_profile = kwargs.pop("route_profile", None)
    # The image proxy's fake-IP allowance is a per-request direct-path exception.
    # It must not become an allowed CONNECT target for an admin proxy route: proxy
    # targets are validated against the global operator policy only.
    target_allowed_networks = None if route_profile is not None else allowed_networks
    url, _parsed, _hostname, _port = _parse_http_url(url)
    # Environment/direct proxies and TLS verification overrides are not part of the
    # pinned transport contract. Callers cannot smuggle an origin proxy or turn off
    # certificate checks through request kwargs.
    kwargs.pop("proxies", None)
    kwargs.pop("proxy", None)
    if kwargs.get("verify") is not None and not kwargs.get("verify"):
        raise UnsafeUrlError("TLS verification cannot be disabled.")
    headers = kwargs.get("headers")
    if headers:
        kwargs["headers"] = {
            key: value
            for key, value in headers.items()
            if value is not None and str(key).lower() != "proxy-authorization"
        }
    deadline = _deadline_for(kwargs.get("timeout"))

    # Resolve and validate the connection target once for this hop. The very same
    # ValidatedTarget travels into _browser_request/_proxy_route_request and reaches
    # CURLOPT_RESOLVE/CONNECT; neither transport resolves the hostname again.
    target = _coerce_target(
        resolve_public_address(url, allowed_networks=target_allowed_networks),
        target_allowed_networks,
    )

    def request_once(method, target_url, target, **request_kwargs):
        request_kwargs.pop("allow_redirects", None)
        if route_profile is not None:
            return _proxy_route_request(
                method,
                target_url,
                route_profile,
                max_bytes=max_bytes,
                allowed_networks=None,
                target=target,
                deadline=deadline,
                **request_kwargs,
            )
        return _browser_request(
            method,
            target_url,
            allow_redirects=False,
            max_bytes=max_bytes,
            allowed_networks=target_allowed_networks,
            target=target,
            deadline=deadline,
            **request_kwargs,
        )

    def check_response(response, target_url, target):
        _verify_peer_address(
            response,
            target_url,
            allowed_networks=target_allowed_networks,
            target=target,
        )
        declared = _parse_content_length(
            _header_get(getattr(response, "headers", None), "Content-Length")
        )
        if declared is not None and declared > max_bytes:
            response.close()
            raise ResponseTooLargeError(
                "The response exceeded the configured size limit."
            )
        if getattr(response, "_safety_streaming", False):
            _finalize_streaming_response(response, max_bytes, deadline)
        else:
            content = getattr(response, "_content", None)
            if content is not None and len(content) > max_bytes:
                response.close()
                raise ResponseTooLargeError(
                    "The response exceeded the configured size limit."
                )

    if not allow_redirects:
        response = request_once(
            method, url, target, allow_redirects=False, **kwargs
        )
        try:
            check_response(response, url, target)
        except Exception:
            response.close()
            raise
        return response

    history = []
    current_url = url
    current_method = method
    request_kwargs = dict(kwargs)

    for _ in range(max_redirects + 1):
        response = request_once(
            current_method, current_url, target, allow_redirects=False, **request_kwargs
        )
        try:
            check_response(response, current_url, target)
        except Exception:
            response.close()
            raise
        if not response.is_redirect:
            response.history = history
            return response

        location = response.headers.get("Location")
        if not location:
            response.history = history
            return response

        if len(history) >= max_redirects:
            response.close()
            raise requests.TooManyRedirects(
                "Exceeded %s redirects for %s" % (max_redirects, _redact_url(url))
            )

        try:
            next_url, _next_parsed, next_hostname, next_port = _parse_http_url(
                urljoin(response.url or current_url, location)
            )
            next_target = _coerce_target(
                resolve_public_address(next_url, allowed_networks=target_allowed_networks),
                target_allowed_networks,
            )
            if next_target.hostname != next_hostname or next_target.port != next_port:
                raise UnsafeUrlError(
                    "The validated target does not match the URL hostname or port."
                )
        except (UnsafeUrlError, ValueError):
            # The hop we are refusing is still holding an open socket.
            response.close()
            raise
        history.append(response)
        if _origin(next_url) != _origin(current_url):
            # A redirect to another origin (scheme, host or port changed) must not
            # carry credentials meant for the first one. Conditional headers
            # (If-None-Match) are harmless and stay.
            request_kwargs["headers"] = _strip_sensitive_headers(
                request_kwargs.get("headers")
            )
            for credential_key in ("auth", "cookies", "cert"):
                request_kwargs.pop(credential_key, None)
        current_url = next_url
        target = next_target

        if response.status_code == 303 and current_method.upper() != "HEAD":
            current_method = "GET"
            request_kwargs.pop("data", None)
            request_kwargs.pop("json", None)

    raise requests.TooManyRedirects(
        "Exceeded %s redirects for %s" % (max_redirects, _redact_url(url))
    )


def safe_http2_get(
    url,
    headers=None,
    timeout=15,
    max_redirects=MAX_REDIRECTS,
    route_profile=None,
    max_bytes=None,
):
    """GET a URL that may require HTTP/2, without giving up connection pinning.

    The original implementation used httpx because plain requests only speaks
    HTTP/1.1, but httpx offers no way to connect to a validated IP while keeping the
    hostname for SNI and the Host header. curl_cffi's browser profiles negotiate
    HTTP/2 through ALPN and accept CURLOPT_RESOLVE, so the pinned transport is used
    whenever it is available. The httpx path remains only for an operator who
    explicitly accepts an unpinned connection (SSRF_ALLOW_UNPINNED_HTTP2=1); it
    still checks the peer address after connecting and refuses a private one.
    """
    max_bytes = _effective_max_bytes(max_bytes)
    if route_profile is not None:
        return safe_requests_request(
            "GET",
            url,
            headers=headers,
            timeout=timeout,
            max_redirects=max_redirects,
            route_profile=route_profile,
            max_bytes=max_bytes,
        )
    if curl_cffi_requests is not None and _impersonate_target():
        return safe_requests_request(
            "GET",
            url,
            headers=headers,
            timeout=timeout,
            max_redirects=max_redirects,
            max_bytes=max_bytes,
        )
    if not getattr(settings, "SSRF_ALLOW_UNPINNED_HTTP2", False):
        raise UnsafeUrlError("HTTP/2 fetching requires the pinned curl_cffi transport.")

    url = validate_public_url(url)
    if headers:
        headers = {
            key: value
            for key, value in headers.items()
            if value is not None and str(key).lower() != "proxy-authorization"
        }
    history = []
    current_url = url
    deadline = _deadline_for(timeout)

    try:
        client = httpx.Client(http2=True, timeout=timeout, follow_redirects=False, trust_env=False)
    except ImportError as e:
        raise requests.ConnectionError(str(e)) from e

    try:
        with client:
            for _ in range(max_redirects + 1):
                with client.stream("GET", current_url, headers=headers) as raw_response:
                    _verify_httpx_peer(raw_response, current_url)
                    body = _read_httpx_bounded(raw_response, max_bytes, deadline)
                    response = _requests_response_from_httpx(raw_response, body=body)
                if not response.is_redirect:
                    response.history = history
                    return response

                if len(history) >= max_redirects:
                    raise requests.TooManyRedirects(
                        "Exceeded %s redirects for %s" % (max_redirects, _redact_url(url))
                    )

                next_url = validate_public_url(
                    urljoin(response.url, response.headers["Location"])
                )
                if _origin(next_url) != _origin(current_url):
                    headers = _strip_sensitive_headers(headers)
                current_url = next_url
                history.append(response)
    except httpx.TimeoutException as e:
        raise requests.Timeout(str(e)) from e
    except (httpx.HTTPError, httpx.InvalidURL, UnicodeEncodeError) as e:
        raise requests.ConnectionError(str(e)) from e

    raise requests.TooManyRedirects(
        "Exceeded %s redirects for %s" % (max_redirects, _redact_url(url))
    )


def _read_httpx_bounded(httpx_response, max_bytes, deadline=None):
    declared = _parse_content_length(
        _header_get(httpx_response.headers, "content-length")
    )
    if declared is not None and declared > max_bytes:
        raise ResponseTooLargeError("The response exceeded the configured size limit.")
    chunks = []
    total = 0
    for chunk in httpx_response.iter_bytes():
        if not chunk:
            continue
        if deadline is not None and time.monotonic() > deadline:
            raise requests.Timeout("The response exceeded the configured time limit.")
        total += len(chunk)
        if total > max_bytes:
            raise ResponseTooLargeError("The response exceeded the configured size limit.")
        chunks.append(chunk)
    return b"".join(chunks)


def _verify_httpx_peer(httpx_response, url):
    """Best-effort peer check for the opt-in unpinned HTTP/2 path."""
    stream = httpx_response.extensions.get("network_stream")
    peer = None
    if stream is not None:
        try:
            info = stream.get_extra_info("server_addr")
        except Exception:  # noqa: BLE001 - httpcore backends differ
            info = None
        if isinstance(info, tuple) and info:
            peer = info[0]
    if peer is None:
        if getattr(settings, "SSRF_VERIFY_PEER_ADDRESS", True):
            raise UnsafeUrlError("Could not verify the address this request connected to.")
        return
    try:
        _validate_public_ip(ipaddress.ip_address(peer))
    except ValueError as e:
        raise UnsafeUrlError("Could not verify the address this request connected to.") from e


def _requests_response_from_httpx(httpx_response, body=None):
    # The body is read through iter_bytes() with a cap, so the response is marked
    # consumed: iter_content() then serves _content instead of streaming from raw.
    response = requests.Response()
    response.status_code = httpx_response.status_code
    response.reason = httpx_response.reason_phrase
    response.headers = CaseInsensitiveDict(httpx_response.headers.items())
    if body is None:
        body = httpx_response.content
    response._content = body
    response._content_consumed = True
    response.url = str(httpx_response.url)
    response.encoding = get_encoding_from_headers(response.headers)
    # httpx quietly speaks HTTP/1.1 over TLS when the server's ALPN picks it, so keep the
    # protocol it really used for the fetch log in utils/feed_fetcher.py.
    response.http_version = httpx_response.http_version
    return response


def _peer_ip_from_response(response):
    """The IP the client really connected to, or None when the transport hides it.

    ``_peer_ip`` is set by the transports that observed a peer address (curl_cffi's
    primary_ip, or the requests socket captured before its body was consumed). Proxy
    route responses also carry ``_peer_ip`` for compatibility, but there it is the
    DECLARED CONNECT target, not an independent peer observation; ``_verify_peer_address``
    recognises ``_route_profile``/``_declared_connect_target`` first and verifies it as
    a declared target rather than an observed socket peer.
    """
    recorded = getattr(response, "_peer_ip", None)
    if recorded:
        try:
            return ipaddress.ip_address(recorded)
        except ValueError:
            return None
    raw = getattr(response, "raw", None)
    sock = getattr(getattr(raw, "_connection", None), "sock", None)
    if sock is None:
        sock = getattr(getattr(getattr(raw, "_fp", None), "fp", None), "raw", None)
        sock = getattr(sock, "_sock", None)
    if sock is None:
        return None
    try:
        return ipaddress.ip_address(sock.getpeername()[0])
    except (AttributeError, OSError, TypeError, ValueError):
        return None


def _verify_peer_address(response, url, allowed_networks=None, target=None):
    route_profile = getattr(response, "_route_profile", None)
    declared = getattr(response, "_declared_connect_target", None)
    if route_profile or declared:
        # The proxy route pins CONNECT to a validated address and records it in
        # _declared_connect_target. This is the declared target, not an independent
        # observation of the far socket; it is trusted only because the admin-selected
        # proxy is trusted and the target address was validated before CONNECT.
        if not declared:
            response.close()
            raise UnsafeUrlError("Could not verify the CONNECT target address.")
        try:
            peer = ipaddress.ip_address(str(declared))
        except ValueError:
            response.close()
            raise UnsafeUrlError("Could not verify the CONNECT target address.")
        try:
            peer = _validate_public_ip(peer, allowed_networks)
            if target is not None:
                pin = _coerce_target(target, allowed_networks)
                if peer not in pin.addresses:
                    raise UnsafeUrlError(
                        "The CONNECT target was not the validated address."
                    )
        except UnsafeUrlError:
            response.close()
            raise
        return peer

    peer = _peer_ip_from_response(response)
    if peer is None:
        if getattr(settings, "SSRF_VERIFY_PEER_ADDRESS", True):
            response.close()
            raise UnsafeUrlError(
                "Could not verify the address this request connected to."
            )
        logger.debug("SSRF peer check skipped for %s: transport exposes no socket", _redact_url(url))
        return None
    try:
        peer = _validate_public_ip(peer, allowed_networks)
        if target is not None:
            pin = _coerce_target(target, allowed_networks)
            if peer not in pin.addresses:
                response.close()
                raise UnsafeUrlError(
                    "The transport connected to an address that was not validated."
                )
    except UnsafeUrlError:
        response.close()
        raise
    return peer


def _port_or_default(parsed):
    try:
        port = parsed.port
    except ValueError as e:
        raise UnsafeUrlError("Invalid URL port.") from e
    if port is None:
        return 443 if parsed.scheme == "https" else 80
    if not (0 < port <= 65535):
        raise UnsafeUrlError("Invalid URL port.")
    return port


class ProxyRouteError(requests.ConnectionError):
    def __init__(self, message, status_code=None, retryable=False):
        super().__init__(message)
        self.status_code = status_code
        self.retryable = retryable


def _profile_value(profile, name, default=None):
    if isinstance(profile, dict):
        return profile.get(name, default)
    return getattr(profile, name, default)


def _proxy_secret_env_allowed(name):
    if not name or not re.fullmatch(r"[A-Z][A-Z0-9_]{0,127}", name):
        return False
    explicit = getattr(settings, "SSRF_PROXY_SECRET_ENVS", ()) or ()
    if isinstance(explicit, str):
        explicit = (explicit,)
    if name in tuple(explicit):
        return True
    prefixes = getattr(settings, "SSRF_PROXY_SECRET_ENV_PREFIXES", None)
    if prefixes is None:
        prefixes = PROXY_SECRET_ENV_PREFIXES
    elif isinstance(prefixes, str):
        prefixes = (prefixes,)
    return any(name.startswith(prefix) for prefix in tuple(prefixes) if prefix)


def _proxy_route_config(profile):
    """Validate an admin-configured route before any socket is opened."""
    if profile is None:
        raise ProxyRouteError("No proxy route profile configured.")
    if not _profile_value(profile, "enabled", True):
        raise ProxyRouteError("The selected proxy route is disabled.")
    kind = _profile_value(profile, "kind", "http_connect")
    if kind != "http_connect":
        raise ProxyRouteError("Only HTTP CONNECT proxy routes are supported.")
    host = (_profile_value(profile, "proxy_host", "") or "").strip()
    if (
        not host
        or any(ord(ch) < 0x20 or ord(ch) == 0x7F or ch.isspace() for ch in host)
        or any(ch in host for ch in ("/", "@", "?", "#", "\\", "%"))
    ):
        raise ProxyRouteError("The selected proxy route host is invalid.")
    if "[" in host or "]" in host:
        if not (host.startswith("[") and host.endswith("]")):
            raise ProxyRouteError("The selected proxy route host is invalid.")
        inner = host[1:-1]
        try:
            ipaddress.IPv6Address(inner)
        except ValueError as e:
            raise ProxyRouteError("The selected proxy route host is invalid.") from e
        host = inner
    elif ":" in host:
        try:
            ipaddress.IPv6Address(host)
        except ValueError as e:
            raise ProxyRouteError("The selected proxy route host is invalid.") from e
    try:
        port = int(_profile_value(profile, "proxy_port", 0) or 0)
    except (TypeError, ValueError):
        port = 0
    if not host or not (0 < port <= 65535):
        raise ProxyRouteError("The selected proxy route is incomplete.")
    username = _profile_value(profile, "username", "") or ""
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in username):
        raise ProxyRouteError("The selected proxy route username is invalid.")
    secret_env = (_profile_value(profile, "secret_env", "") or "").strip()
    password = ""
    if secret_env:
        if not _proxy_secret_env_allowed(secret_env):
            raise ProxyRouteError("The selected proxy route secret reference is not allowed.")
        password = os.environ.get(secret_env, "")
    if username and not password:
        raise ProxyRouteError("The selected proxy route has no configured secret.")
    return {
        "name": _profile_value(profile, "name", "proxy"),
        "host": host,
        "port": port,
        "username": username,
        "password": password,
    }


def _format_host(host):
    if ":" in host and not host.startswith("["):
        return "[%s]" % host
    return host


def _format_authority(host, port):
    return "%s:%s" % (_format_host(host), port)


def _host_header(host, port, scheme):
    default_port = 443 if scheme == "https" else 80
    if port == default_port:
        return _format_host(host)
    return _format_authority(host, port)


def _recv_until(sock, marker, limit, deadline=None):
    """Read exactly through ``marker`` without over-reading into the tunnel."""
    data = b""
    while marker not in data:
        if len(data) >= limit:
            raise ProxyRouteError("The proxy response headers exceeded the size limit.")
        if deadline is not None and time.monotonic() > deadline:
            raise ProxyRouteError("The proxy route timed out.")
        try:
            chunk = sock.recv(1)
        except OSError as e:
            raise ProxyRouteError("Could not read the proxy response: %s" % e) from e
        if not chunk:
            raise ProxyRouteError(
                "The proxy closed the connection before completing its response."
            )
        data += chunk
    return data[: -len(marker)]


def _proxy_tunnel_socket(config, target_host, target_port, target_ip, timeout, deadline=None):
    """Open an HTTP CONNECT tunnel to the validated target IP.

    The target address is pinned to the public IP validated above; the proxy is
    never asked to resolve the target hostname. IPv6 literals are bracketed in the
    CONNECT authority per RFC 7230. TLS is negotiated later with the target hostname
    for SNI and certificate verification.
    """
    try:
        raw = socket.create_connection((config["host"], config["port"]), timeout=timeout)
    except OSError as e:
        raise ProxyRouteError(
            "Could not connect to the proxy route: %s" % e, retryable=True
        ) from e
    raw.settimeout(timeout)
    try:
        authority = _format_authority(str(target_ip), target_port)
        lines = [
            "CONNECT %s HTTP/1.1" % authority,
            "Host: %s" % authority,
        ]
        if config.get("username"):
            token = base64.b64encode(
                ("%s:%s" % (config["username"], config.get("password", ""))).encode("utf-8")
            ).decode("ascii")
            lines.append("Proxy-Authorization: Basic %s" % token)
        raw.sendall(("\r\n".join(lines) + "\r\n\r\n").encode("ascii"))
        header = _recv_until(raw, b"\r\n\r\n", CONNECT_HEADER_LIMIT, deadline)
        first_line = header.split(b"\r\n", 1)[0]
        # Strict status-line parsing: "HTTP/1.x NNN[ reason]". Never substring-match
        # " 200" out of arbitrary bytes the proxy sent.
        match = re.match(rb"^HTTP/1\.[01] ([0-9]{3})(?: [^\r\n]*)?$", first_line)
        if not match:
            raise ProxyRouteError("The proxy returned an invalid CONNECT response.")
        status = int(match.group(1))
        if not (200 <= status < 300):
            raise ProxyRouteError(
                "The proxy refused CONNECT with status %s." % status,
                status_code=status,
                retryable=status in (502, 503, 504),
            )
        return raw
    except Exception:
        raw.close()
        raise


class _BoundedStreamDecoder:
    """Streaming gzip/deflate decoder with a hard cap on decoded bytes.

    ``decompress(data, max_length)`` never returns more than the remaining budget plus
    one byte, so a compressed bomb is rejected before it is fully decompressed.
    """

    def __init__(self, encoding, max_bytes):
        encoding = (encoding or "").strip().lower()
        if encoding in ("", "identity"):
            self.kind = "identity"
        elif encoding in ("gzip", "x-gzip"):
            self.kind = "gzip"
        elif encoding == "deflate":
            self.kind = "deflate"
        else:
            raise ProxyRouteError("Unsupported Content-Encoding: %s" % (encoding or "unknown"))
        self.max_bytes = int(max_bytes)
        self.produced = 0
        self.decompressor = None
        self._deflate_decided = False
        self._deflate_buffer = b""
        if self.kind == "gzip":
            self.decompressor = zlib.decompressobj(16 + zlib.MAX_WBITS)

    def _emit(self, data):
        if not data:
            return b""
        self.produced += len(data)
        if self.produced > self.max_bytes:
            raise ResponseTooLargeError(
                "The proxy response exceeded the configured size limit."
            )
        return data

    def _decompress(self, data):
        if not data:
            return b""
        remaining = self.max_bytes - self.produced
        if remaining < 0:
            raise ResponseTooLargeError(
                "The proxy response exceeded the configured size limit."
            )
        try:
            return self.decompressor.decompress(data, remaining + 1)
        except zlib.error as e:
            raise ProxyRouteError("Invalid compressed response from the proxy.") from e

    def feed(self, data):
        if not data:
            return b""
        if self.kind == "identity":
            return self._emit(data)
        if self.kind == "deflate" and not self._deflate_decided:
            self._deflate_buffer += data
            if len(self._deflate_buffer) < 2:
                return b""
            cmf, flg = self._deflate_buffer[0], self._deflate_buffer[1]
            zlib_wrapped = (
                (cmf & 0x0F) == 8
                and ((cmf << 8) + flg) % 31 == 0
                and (flg & 0x20) == 0
            )
            self.decompressor = zlib.decompressobj(
                zlib.MAX_WBITS if zlib_wrapped else -zlib.MAX_WBITS
            )
            data = self._deflate_buffer
            self._deflate_buffer = b""
            self._deflate_decided = True
        output = []
        pending = data
        while pending:
            out = self._decompress(pending)
            output.append(self._emit(out))
            if self.decompressor.eof:
                leftover = self.decompressor.unused_data
                if self.kind == "gzip" and leftover:
                    # Concatenated gzip members are legal; continue with a new decoder.
                    self.decompressor = zlib.decompressobj(16 + zlib.MAX_WBITS)
                    pending = leftover
                    continue
                break
            pending = self.decompressor.unconsumed_tail
            if not pending:
                break
        return b"".join(output)

    def finish(self):
        if self.kind == "identity":
            return b""
        if self.kind == "deflate" and not self._deflate_decided:
            if self._deflate_buffer:
                raise ProxyRouteError("Truncated compressed response from the proxy.")
            return b""
        if self.decompressor is None:
            return b""
        if not self.decompressor.eof:
            raise ProxyRouteError("Truncated compressed response from the proxy.")
        try:
            out = self.decompressor.flush()
        except zlib.error as e:
            raise ProxyRouteError("Invalid compressed response from the proxy.") from e
        return self._emit(out)


def _read_proxy_response_bounded(upstream, max_bytes, deadline=None):
    declared = _parse_content_length(upstream.getheader("Content-Length"))
    if declared is not None and declared > max_bytes:
        raise ResponseTooLargeError("The proxy response exceeded the configured size limit.")
    decoder = _BoundedStreamDecoder(upstream.getheader("Content-Encoding") or "", max_bytes)
    chunks = []
    wire_total = 0
    try:
        while True:
            if deadline is not None and time.monotonic() > deadline:
                raise requests.Timeout("The proxy route exceeded the configured time limit.")
            chunk = upstream.read(READ_CHUNK_SIZE)
            if not chunk:
                break
            wire_total += len(chunk)
            if wire_total > max_bytes:
                raise ResponseTooLargeError(
                    "The proxy response exceeded the configured size limit."
                )
            out = decoder.feed(chunk)
            if out:
                chunks.append(out)
        out = decoder.finish()
        if out:
            chunks.append(out)
    except (ResponseTooLargeError, ProxyRouteError, UnsafeUrlError, requests.Timeout):
        raise
    except (OSError, http.client.HTTPException) as e:
        raise ProxyRouteError("Could not read the proxy response: %s" % e) from e
    return b"".join(chunks)


def _proxy_request_headers(headers, host, port, scheme):
    result = {}
    for key, value in (headers or {}).items():
        if value is None:
            continue
        key = str(key)
        value = str(value)
        if key.lower() == "proxy-authorization":
            # Proxy credentials belong on CONNECT only, never on the origin request.
            continue
        if any(ch in key for ch in ("\r", "\n")) or any(ch in value for ch in ("\r", "\n")):
            raise ProxyRouteError("Invalid request header.")
        result[key] = value
    result["Host"] = _host_header(host, port, scheme)
    result.setdefault("Connection", "close")
    result.setdefault("Accept-Encoding", "identity")
    return result


def _proxy_route_request(
    method,
    url,
    profile,
    max_bytes=None,
    allowed_networks=None,
    headers=None,
    timeout=15,
    target=None,
    deadline=None,
    **kwargs
):
    """Perform one bounded HTTP(S) request through an explicit CONNECT route.

    No environment proxy, no direct fallback, no TLS verification disablement.
    The target is validated and pinned to an IP before CONNECT is sent; if the proxy
    reports that one validated address is unreachable, the next validated address is
    tried. TLS errors are not retried.
    """
    config = _proxy_route_config(profile)
    max_bytes = _effective_max_bytes(max_bytes)
    # A per-request allowlist (the image proxy's fake-IP range) is never valid for a
    # proxy route; only the operator's global SSRF_ALLOWED_NETWORKS applies.
    allowed_networks = None
    normalized, parsed, hostname, port = _parse_http_url(url)
    if target is None:
        target = resolve_public_address(normalized, allowed_networks=allowed_networks)
    pin = _coerce_target(target, allowed_networks)
    if pin.hostname != hostname or pin.port != port:
        raise ProxyRouteError(
            "The validated target does not match the URL hostname or port."
        )
    if deadline is None:
        deadline = _deadline_for(timeout)

    sock = None
    selected_ip = None
    last_error = None
    ordered = _ordered_addresses(pin.addresses)
    for index, address in enumerate(ordered):
        if deadline is not None and time.monotonic() > deadline:
            raise ProxyRouteError("The proxy route timed out.")
        try:
            sock = _proxy_tunnel_socket(
                config, pin.hostname, pin.port, str(address), timeout, deadline
            )
            selected_ip = address
            break
        except ProxyRouteError as e:
            last_error = e
            if e.retryable and index < len(ordered) - 1:
                continue
            raise
    if sock is None:
        raise last_error or ProxyRouteError("No validated target address.")

    conn = None
    try:
        if parsed.scheme == "https":
            context = ssl.create_default_context()
            try:
                sock = context.wrap_socket(sock, server_hostname=pin.hostname)
            except ssl.SSLError as e:
                # Conservative failure: a certificate/hostname mismatch must not be
                # retried against another address.
                raise ProxyRouteError("TLS verification failed for the proxy route: %s" % e) from e
        conn = http.client.HTTPConnection(pin.hostname, pin.port, timeout=timeout)
        conn.sock = sock
        path = parsed.path or "/"
        if parsed.query:
            path += "?" + parsed.query
        request_headers = _proxy_request_headers(
            headers, pin.hostname, pin.port, parsed.scheme
        )
        conn.request(method, path, headers=request_headers)
        upstream = conn.getresponse()
        body = _read_proxy_response_bounded(upstream, max_bytes, deadline)
        response = requests.Response()
        response.status_code = upstream.status
        response.reason = upstream.reason
        response.headers = CaseInsensitiveDict(
            (key, value) for key, value in upstream.getheaders()
        )
        response._content = body
        response._content_consumed = True
        response.url = normalized
        response.encoding = get_encoding_from_headers(response.headers)
        # Declared CONNECT target, not an observed socket peer: the trusted proxy is
        # responsible for connecting there. ``_declared_connect_target`` is the
        # canonical name used by the verifier; ``_peer_ip`` is kept for backwards
        # compatibility and has the same declared-target meaning on proxy responses,
        # never an independent post-connect observation.
        response._declared_connect_target = str(selected_ip)
        response._peer_ip = str(selected_ip)
        response._route_profile = config["name"]
        return response
    except ProxyRouteError:
        raise
    except (ResponseTooLargeError, UnsafeUrlError, requests.Timeout):
        # These are RequestException subclasses and therefore OSError subclasses;
        # keep them distinct from a transport failure so callers can tell an
        # over-limit response from an unreachable proxy.
        raise
    except (OSError, ssl.SSLError, http.client.HTTPException) as e:
        raise ProxyRouteError("Proxy route failed: %s" % e) from e
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass
        else:
            try:
                sock.close()
            except Exception:  # noqa: BLE001
                pass
