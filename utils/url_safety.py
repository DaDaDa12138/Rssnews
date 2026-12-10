import ipaddress
import logging
import os
import socket
from urllib.parse import urljoin, urlparse

import httpx
import requests
from django.conf import settings
from requests.structures import CaseInsensitiveDict
from requests.utils import get_encoding_from_headers

try:
    from curl_cffi import CurlOpt
    from curl_cffi import requests as curl_cffi_requests
    from curl_cffi.requests.exceptions import RequestException as CurlCffiRequestException
    from curl_cffi.requests.exceptions import Timeout as CurlCffiTimeout
except ImportError:
    CurlOpt = None
    curl_cffi_requests = None
    CurlCffiRequestException = ()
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
# and fetch with plain requests. utils/url_safety.py
DEFAULT_IMPERSONATE = "chrome"
logger = logging.getLogger(__name__)


def _impersonate_target():
    target = getattr(settings, "FEED_FETCH_IMPERSONATE", None)
    if target is None:
        target = os.environ.get("FEED_FETCH_IMPERSONATE", DEFAULT_IMPERSONATE)
    return (target or "").strip()


def _browser_request(method, url, max_bytes=None, allowed_networks=None, **kwargs):
    """request() with a browser TLS fingerprint, pinned to the validated address.

    Callers only ever see a requests.Response. Two transports exist and only one of
    them can be pinned: curl_cffi accepts CURLOPT_RESOLVE, plain requests does not.
    The plain-requests path is therefore refused by default instead of silently
    downgrading the connection guarantee; an operator who needs it (no curl_cffi
    wheel for the platform) must opt in with SSRF_ALLOW_UNPINNED_TRANSPORT=1 and
    accepts that the peer check happens after the request was already sent.
    utils/url_safety.py
    """
    impersonate = _impersonate_target()
    if curl_cffi_requests is None or not impersonate:
        if getattr(settings, "SSRF_VERIFY_PEER_ADDRESS", True) and not getattr(
            settings, "SSRF_ALLOW_UNPINNED_TRANSPORT", False
        ):
            raise UnsafeUrlError(
                "No connection-pinning transport is available for this request."
            )
        # An empty dict disables requests' environment proxies: a proxy would resolve
        # the hostname itself, so the address check would describe the wrong socket.
        kwargs.setdefault("proxies", {})
        return requests.request(method, url, **kwargs)

    cffi_kwargs = dict(kwargs)
    cffi_kwargs.pop("allow_redirects", None)
    # curl_cffi's stream=True response exposes an empty .content until the body is read
    # through its own API, and this module converts the response to requests.Response
    # immediately. Ask for a buffered body instead and verify primary_ip below, which is
    # the address curl_cffi actually connected to. utils/url_safety.py
    cffi_kwargs.pop("stream", None)
    headers = cffi_kwargs.get("headers")
    if headers:
        cffi_kwargs["headers"] = {name: value for name, value in headers.items() if value is not None}

    # Resolve and validate once, then hand the very same addresses to curl through
    # CURLOPT_RESOLVE. Without this the client would resolve the name a second time
    # after the check and a rebinding DNS answer could point at a private address.
    # utils/url_safety.py
    host, port, addresses = resolve_public_address(url, allowed_networks=allowed_networks)
    session = curl_cffi_requests.Session(impersonate=impersonate, trust_env=False)
    try:
        session.curl.setopt(
            CurlOpt.RESOLVE,
            ["%s:%s:%s" % (host, port, str(address)) for address in addresses],
        )
        if max_bytes:
            # curl aborts the transfer at the cap instead of buffering an unbounded
            # body first. The image proxy is the caller that needs this.
            session.curl.setopt(CurlOpt.MAXFILESIZE, int(max_bytes))
        response = session.request(method, url, allow_redirects=False, **cffi_kwargs)
    except CurlCffiTimeout:
        raise
    except CurlCffiRequestException as e:
        # Retrying with plain requests would drop the pin and send the request to
        # whatever the second DNS answer says. That is the exact rebinding window
        # this module exists to close, so the retry is opt-in only.
        if not getattr(settings, "SSRF_ALLOW_UNPINNED_FALLBACK", False):
            raise UnsafeUrlError(
                "The pinned transport failed; refusing an unpinned retry."
            ) from e
        logger.warning("curl_cffi failed for %s (%s); SSRF_ALLOW_UNPINNED_FALLBACK is on", url, e)
        kwargs.setdefault("proxies", {})
        return requests.request(method, url, **kwargs)
    finally:
        session.close()

    peer_ip = getattr(response, "primary_ip", None)
    converted = _requests_response_from_cffi(response)
    converted._peer_ip = peer_ip
    return converted


def _requests_response_from_cffi(cffi_response):
    # curl_cffi answers with its own Response type, and callers here rely on
    # requests.Response behaviour: truthiness (a 4xx or 5xx response is falsy, see
    # utils/feed_fetcher.py), is_redirect, iter_content, and .history. Copying the body
    # over is what safe_http2_get already does for httpx. utils/url_safety.py
    response = requests.Response()
    response.status_code = cffi_response.status_code
    response.reason = getattr(cffi_response, "reason", "") or ""
    response.headers = CaseInsensitiveDict(cffi_response.headers.items())
    response._content = cffi_response.content
    response._content_consumed = True
    response.url = str(cffi_response.url)
    response.encoding = get_encoding_from_headers(response.headers)
    # Keep the protocol curl_cffi really negotiated for the fetch log in
    # utils/feed_fetcher.py.
    response.http_version = getattr(cffi_response, "http_version", None)
    return response


class UnsafeUrlError(requests.RequestException, ValueError):
    pass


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
    # urllib3 ends the authority at a backslash, while urlparse does not. Reject it
    # before parsing so utils/url_safety.py cannot validate a different host from
    # the one the HTTP client requests.
    if "\\" in (url or ""):
        raise UnsafeUrlError("Invalid URL.")

    try:
        url = normalize_url_for_safety(url)
        parsed = urlparse(url)
    except ValueError as e:
        raise UnsafeUrlError("Invalid URL.") from e

    if parsed.scheme not in HTTP_SCHEMES:
        raise UnsafeUrlError("Only http and https URLs are allowed.")
    if not parsed.hostname:
        raise UnsafeUrlError("URL must include a hostname.")

    hostname = parsed.hostname.strip("[]")
    port = _port_or_default(parsed)
    addresses = _resolve_hostname(hostname, port)
    for address in addresses:
        _validate_public_ip(address, allowed_networks)

    return url


def resolve_public_address(url, allowed_networks=None):
    """Return ``(hostname, port, validated_addresses)`` for a public URL.

    The addresses are the ones the HTTP client must be pinned to; callers that
    cannot pin a connection should refuse the request rather than resolve again.
    utils/url_safety.py
    """
    url = validate_public_url(url, allowed_networks=allowed_networks)
    parsed = urlparse(url)
    hostname = parsed.hostname.strip("[]")
    port = _port_or_default(parsed)
    addresses = sorted(_resolve_hostname(hostname, port), key=str)
    return hostname, port, addresses


def safe_requests_get(url, **kwargs):
    return safe_requests_request("GET", url, **kwargs)


def safe_requests_request(method, url, **kwargs):
    allow_redirects = kwargs.pop("allow_redirects", True)
    max_redirects = kwargs.pop("max_redirects", MAX_REDIRECTS)
    # Only the image proxy passes these: it has its own fake-IP allowance and a hard
    # body cap, and both must travel with the request rather than be re-derived.
    allowed_networks = kwargs.pop("allowed_networks", None)
    max_bytes = kwargs.pop("max_bytes", None)
    url = validate_public_url(url, allowed_networks=allowed_networks)

    # validate_public_url resolves the hostname, but the HTTP client resolves it again
    # when it connects. A DNS answer that changes in between (rebinding) would slip past
    # the pre-flight check, so keep the socket open long enough to inspect the address the
    # kernel actually connected to. utils/url_safety.py
    verify_peer = getattr(settings, "SSRF_VERIFY_PEER_ADDRESS", True)
    # The requests transport needs an open socket to learn the peer address, so ask for a
    # streaming body and materialise it after the check. curl_cffi answers with an empty
    # body when streamed and reports primary_ip instead, so leave it buffered.
    uses_cffi = curl_cffi_requests is not None and bool(_impersonate_target())
    forced_stream = verify_peer and not uses_cffi and not kwargs.get("stream", False)
    if forced_stream:
        kwargs["stream"] = True

    if not allow_redirects:
        response = _browser_request(
            method, url, allow_redirects=False, max_bytes=max_bytes,
            allowed_networks=allowed_networks, **kwargs
        )
        _verify_peer_address(response, url, allowed_networks=allowed_networks)
        if forced_stream:
            response.content
        return response

    history = []
    current_url = url
    current_method = method
    request_kwargs = dict(kwargs)

    for _ in range(max_redirects + 1):
        response = _browser_request(
            current_method, current_url, allow_redirects=False, max_bytes=max_bytes,
            allowed_networks=allowed_networks, **request_kwargs
        )
        _verify_peer_address(response, current_url, allowed_networks=allowed_networks)
        if forced_stream:
            response.content
        if not response.is_redirect:
            response.history = history
            return response

        location = response.headers.get("Location")
        if not location:
            response.history = history
            return response

        if len(history) >= max_redirects:
            response.close()
            raise requests.TooManyRedirects("Exceeded %s redirects for %s" % (max_redirects, url))

        try:
            next_url = validate_public_url(
                urljoin(response.url or current_url, location), allowed_networks=allowed_networks
            )
        except UnsafeUrlError:
            # The hop we are refusing is still holding an open socket.
            response.close()
            raise
        history.append(response)
        if urlparse(next_url).netloc.lower() != urlparse(current_url).netloc.lower():
            # A redirect to another origin must not carry the credentials meant for
            # the first one. Conditional headers (If-None-Match) are harmless and stay.
            headers = request_kwargs.get("headers")
            if headers:
                request_kwargs["headers"] = {
                    key: value
                    for key, value in headers.items()
                    if key.lower() not in ("authorization", "cookie", "proxy-authorization")
                }
        current_url = next_url

        if response.status_code == 303 and current_method.upper() != "HEAD":
            current_method = "GET"
            request_kwargs.pop("data", None)
            request_kwargs.pop("json", None)

    raise requests.TooManyRedirects("Exceeded %s redirects for %s" % (max_redirects, url))


def safe_http2_get(url, headers=None, timeout=15, max_redirects=MAX_REDIRECTS):
    """GET a URL that may require HTTP/2, without giving up connection pinning.

    The original implementation used httpx because plain requests only speaks
    HTTP/1.1, but httpx offers no way to connect to a validated IP while keeping the
    hostname for SNI and the Host header. curl_cffi's browser profiles negotiate
    HTTP/2 through ALPN and accept CURLOPT_RESOLVE, so the pinned transport is used
    whenever it is available. The httpx path remains only for an operator who
    explicitly accepts an unpinned connection (SSRF_ALLOW_UNPINNED_HTTP2=1); it
    still checks the peer address after connecting and refuses a private one.
    utils/url_safety.py
    """
    if curl_cffi_requests is not None and _impersonate_target():
        return safe_requests_request(
            "GET", url, headers=headers, timeout=timeout, max_redirects=max_redirects
        )
    if not getattr(settings, "SSRF_ALLOW_UNPINNED_HTTP2", False):
        raise UnsafeUrlError("HTTP/2 fetching requires the pinned curl_cffi transport.")

    url = validate_public_url(url)
    history = []
    current_url = url

    try:
        client = httpx.Client(http2=True, timeout=timeout, follow_redirects=False, trust_env=False)
    except ImportError as e:
        raise requests.ConnectionError(str(e)) from e

    try:
        with client:
            for _ in range(max_redirects + 1):
                raw_response = client.get(current_url, headers=headers)
                _verify_httpx_peer(raw_response, current_url)
                response = _requests_response_from_httpx(raw_response)
                if not response.is_redirect:
                    response.history = history
                    return response

                if len(history) >= max_redirects:
                    raise requests.TooManyRedirects("Exceeded %s redirects for %s" % (max_redirects, url))

                current_url = validate_public_url(urljoin(response.url, response.headers["Location"]))
                history.append(response)
    except httpx.TimeoutException as e:
        raise requests.Timeout(str(e)) from e
    except (httpx.HTTPError, httpx.InvalidURL, UnicodeEncodeError) as e:
        raise requests.ConnectionError(str(e)) from e

    raise requests.TooManyRedirects("Exceeded %s redirects for %s" % (max_redirects, url))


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
            httpx_response.close()
            raise UnsafeUrlError("Could not verify the address this request connected to.")
        return
    try:
        _validate_public_ip(ipaddress.ip_address(peer))
    except ValueError:
        httpx_response.close()
        raise UnsafeUrlError("Could not verify the address this request connected to.")
    except UnsafeUrlError:
        httpx_response.close()
        raise


def _requests_response_from_httpx(httpx_response):
    # The body is already read and decompressed by httpx, the same as requests does, so the
    # response is marked consumed: iter_content() then serves _content instead of streaming
    # from raw, which is None here. utils/url_safety.py
    response = requests.Response()
    response.status_code = httpx_response.status_code
    response.reason = httpx_response.reason_phrase
    response.headers = CaseInsensitiveDict(httpx_response.headers.items())
    response._content = httpx_response.content
    response._content_consumed = True
    response.url = str(httpx_response.url)
    response.encoding = get_encoding_from_headers(response.headers)
    # httpx quietly speaks HTTP/1.1 over TLS when the server's ALPN picks it, so keep the
    # protocol it really used for the fetch log in utils/feed_fetcher.py.
    response.http_version = httpx_response.http_version
    return response


def _peer_ip_from_response(response):
    """The IP the client really connected to, or None when the transport hides it.

    requests/urllib3 keeps the HTTPConnection on ``response.raw._connection`` while the
    body is still streaming; the fallback path covers the older ``_fp.fp.raw._sock``
    layout. curl_cffi and httpx responses are already materialised and expose no socket,
    so callers get None and the pre-flight check stands as the only gate.
    utils/url_safety.py
    """
    # curl_cffi records the address it connected to; requests exposes the live socket.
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


def _verify_peer_address(response, url, allowed_networks=None):
    peer = _peer_ip_from_response(response)
    if peer is None:
        if getattr(settings, "SSRF_VERIFY_PEER_ADDRESS", True):
            response.close()
            raise UnsafeUrlError(
                "Could not verify the address this request connected to."
            )
        logger.debug("SSRF peer check skipped for %s: transport exposes no socket", url)
        return
    try:
        _validate_public_ip(peer, allowed_networks)
    except UnsafeUrlError:
        response.close()
        raise


def _port_or_default(parsed):
    try:
        return parsed.port or (443 if parsed.scheme == "https" else 80)
    except ValueError as e:
        raise UnsafeUrlError("Invalid URL port.") from e


def _resolve_hostname(hostname, port):
    try:
        return {ipaddress.ip_address(hostname)}
    except ValueError:
        pass

    try:
        infos = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError) as e:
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
    mapped_address = getattr(address, "ipv4_mapped", None)
    if mapped_address:
        address = mapped_address
    # A self-hosted instance can opt specific ranges back in through
    # settings.SSRF_ALLOWED_NETWORKS. It is empty by default, so production
    # still rejects every non-global address. utils/url_safety.py
    for allowed_network in tuple(getattr(settings, "SSRF_ALLOWED_NETWORKS", ())) + tuple(
        allowed_networks or ()
    ):
        if address in ipaddress.ip_network(allowed_network):
            return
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
