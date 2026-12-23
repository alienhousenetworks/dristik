"""HTTP clients that re-check the SSRF policy on every request, redirects included.

``is_safe_url`` alone only vets the first URL. A client created with ``follow_redirects=True`` then
follows a ``Location: http://169.254.169.254/...`` from an attacker's server without asking. The
transport below sits under httpx's redirect loop, so every hop (and every request a reused client
makes) is checked before a connection is opened. The connection itself goes to an address that passed the
check, not to a second DNS answer, so a host that resolves to a public address first and an internal one a
moment later (DNS rebinding) gains nothing.

Use ``safe_async_client(...)`` wherever a URL, or a redirect, can come from a user or a crawled site.
"""
from __future__ import annotations

import asyncio
import ipaddress
import socket
from typing import Any, List, Optional

import httpcore
import httpx

from app.core.security import ssrf
from app.core.security.ssrf import is_safe_url


class SSRFBlocked(httpx.RequestError):
    """Raised instead of connecting to a disallowed address."""


_MAX_ADDRESSES = 3


def _vetted_addresses(host: str) -> List[str]:
    """Addresses of ``host`` a connection may use, IPv4 first. Raises when there is none."""
    try:
        found = [str(ipaddress.ip_address(host))]
    except ValueError:
        try:
            found = [ip.split("%", 1)[0] for ip in ssrf._resolve_hostname_ips(host)]
        except socket.gaierror as exc:
            raise httpcore.ConnectError(f"DNS resolution failed for '{host}'.") from exc
    allowed = [ip for ip in found if is_safe_url(f"http://[{ip}]/" if ":" in ip else f"http://{ip}/")[0]]
    if not allowed:
        raise httpcore.ConnectError(f"Blocked outbound connection: '{host}' has no allowed address.")
    return sorted(allowed, key=lambda ip: (":" in ip, ip))[:_MAX_ADDRESSES]


class _PinnedAsyncBackend(httpcore.AsyncNetworkBackend):
    """Connects to a vetted address. TLS still verifies the host name; httpcore passes it separately."""

    def __init__(self, inner: httpcore.AsyncNetworkBackend):
        self._inner = inner

    async def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        last: Optional[Exception] = None
        for ip in await asyncio.to_thread(_vetted_addresses, host):
            try:
                return await self._inner.connect_tcp(ip, port, timeout=timeout, local_address=local_address,
                                                     socket_options=socket_options)
            except (httpcore.ConnectError, httpcore.ConnectTimeout) as exc:
                last = exc
        raise last  # type: ignore[misc]  # _vetted_addresses never returns an empty list

    async def connect_unix_socket(self, path, timeout=None, socket_options=None):
        raise httpcore.ConnectError("Unix sockets are not allowed here.")

    async def sleep(self, seconds: float) -> None:
        await self._inner.sleep(seconds)


class _PinnedBackend(httpcore.NetworkBackend):
    def __init__(self, inner: httpcore.NetworkBackend):
        self._inner = inner

    def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        last: Optional[Exception] = None
        for ip in _vetted_addresses(host):
            try:
                return self._inner.connect_tcp(ip, port, timeout=timeout, local_address=local_address,
                                               socket_options=socket_options)
            except (httpcore.ConnectError, httpcore.ConnectTimeout) as exc:
                last = exc
        raise last  # type: ignore[misc]

    def connect_unix_socket(self, path, timeout=None, socket_options=None):
        raise httpcore.ConnectError("Unix sockets are not allowed here.")

    def sleep(self, seconds: float) -> None:
        self._inner.sleep(seconds)


def _pinned_async_transport() -> httpx.AsyncHTTPTransport:
    transport = httpx.AsyncHTTPTransport()
    # httpx has no public option for the network backend; test_hardening_platform checks this still works.
    transport._pool._network_backend = _PinnedAsyncBackend(transport._pool._network_backend)
    return transport


def _pinned_transport() -> httpx.HTTPTransport:
    transport = httpx.HTTPTransport()
    transport._pool._network_backend = _PinnedBackend(transport._pool._network_backend)
    return transport


class SSRFGuardTransport(httpx.AsyncBaseTransport):
    def __init__(self, inner: Optional[httpx.AsyncBaseTransport] = None, egress_allowlist: Optional[list] = None):
        self._inner = inner or _pinned_async_transport()
        self._allow = egress_allowlist

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        # DNS lookups block; off the event loop, one slow name server does not stall every other request.
        ok, reason = await asyncio.to_thread(is_safe_url, str(request.url), self._allow)
        if not ok:
            raise SSRFBlocked(f"Blocked outbound request: {reason}", request=request)
        return await self._inner.handle_async_request(request)

    async def aclose(self) -> None:
        await self._inner.aclose()


class SSRFGuardSyncTransport(httpx.BaseTransport):
    def __init__(self, inner: Optional[httpx.BaseTransport] = None, egress_allowlist: Optional[list] = None):
        self._inner = inner or _pinned_transport()
        self._allow = egress_allowlist

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        ok, reason = is_safe_url(str(request.url), self._allow)
        if not ok:
            raise SSRFBlocked(f"Blocked outbound request: {reason}", request=request)
        return self._inner.handle_request(request)

    def close(self) -> None:
        self._inner.close()


def safe_async_client(*, egress_allowlist: Optional[list] = None, transport: Any = None, **kwargs: Any) -> httpx.AsyncClient:
    """``httpx.AsyncClient`` whose every request (each redirect hop too) must pass ``is_safe_url``."""
    return httpx.AsyncClient(transport=SSRFGuardTransport(transport, egress_allowlist), **kwargs)


def safe_client(*, egress_allowlist: Optional[list] = None, transport: Any = None, **kwargs: Any) -> httpx.Client:
    """Synchronous counterpart of :func:`safe_async_client`."""
    return httpx.Client(transport=SSRFGuardSyncTransport(transport, egress_allowlist), **kwargs)
