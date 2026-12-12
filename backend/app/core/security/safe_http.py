"""HTTP clients that re-check the SSRF policy on every request, redirects included.

``is_safe_url`` alone only vets the first URL. A client created with ``follow_redirects=True`` then
follows a ``Location: http://169.254.169.254/...`` from an attacker's server without asking. The
transport below sits under httpx's redirect loop, so every hop (and every request a reused client
makes) is checked before a connection is opened.

Use ``safe_async_client(...)`` wherever a URL, or a redirect, can come from a user or a crawled site.
"""
from __future__ import annotations

from typing import Any, Optional

import httpx

from app.core.security.ssrf import is_safe_url


class SSRFBlocked(httpx.RequestError):
    """Raised instead of connecting to a disallowed address."""


class SSRFGuardTransport(httpx.AsyncBaseTransport):
    def __init__(self, inner: Optional[httpx.AsyncBaseTransport] = None, egress_allowlist: Optional[list] = None):
        self._inner = inner or httpx.AsyncHTTPTransport()
        self._allow = egress_allowlist

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        ok, reason = is_safe_url(str(request.url), self._allow)
        if not ok:
            raise SSRFBlocked(f"Blocked outbound request: {reason}", request=request)
        return await self._inner.handle_async_request(request)

    async def aclose(self) -> None:
        await self._inner.aclose()


class SSRFGuardSyncTransport(httpx.BaseTransport):
    def __init__(self, inner: Optional[httpx.BaseTransport] = None, egress_allowlist: Optional[list] = None):
        self._inner = inner or httpx.HTTPTransport()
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
