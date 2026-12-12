"""The client's IP address, honouring only proxies this deployment says it trusts."""
from __future__ import annotations

import ipaddress

from starlette.requests import HTTPConnection


def _is_internal(addr: str) -> bool:
    try:
        ip = ipaddress.ip_address(addr)
    except ValueError:
        return False
    return ip.is_private or ip.is_loopback


def client_ip(request: HTTPConnection) -> str:
    """Socket address, unless ``TRUSTED_PROXY_HOPS`` proxies sit in front of this process.

    Each trusted proxy appends the address it received the request from to ``X-Forwarded-For``,
    so with N trusted proxies the client is the N-th entry from the right. Entries further left
    were written by the client and are never used. Forwarded headers count only when the direct
    peer is a private or loopback address (the proxy container or host nginx).
    """
    from app.core.config import settings

    peer = request.client.host if request.client and request.client.host else ""
    hops = int(getattr(settings, "TRUSTED_PROXY_HOPS", 0) or 0)
    # Only a proxy on our own network can vouch for the client; a request that reaches this process
    # straight from the internet is keyed by its socket address whatever headers it carries.
    if hops > 0 and _is_internal(peer):
        forwarded = request.headers.get("x-forwarded-for", "")
        parts = [part.strip() for part in forwarded.split(",") if part.strip()]
        if len(parts) >= hops:
            return parts[len(parts) - hops]
    if request.client and request.client.host:
        return request.client.host
    return "unknown"
