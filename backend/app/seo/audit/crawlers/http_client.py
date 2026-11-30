"""SSRF-Hardened and Byte-Limited Native HTTP Crawler for SEO Audits & Verification.

Measures HTTP timing phases independently per hop:
- dns_ms: hostname resolution duration
- tcp_ms: TCP connect duration
- tls_ms: TLS handshake duration (None / NOT_APPLICABLE on plain HTTP)
- ttfb_ms: time from hop request start until response headers/first byte (BEFORE body download)
- download_duration_ms: time spent consuming the response body
- redirect_duration_ms: total time spent across redirect hops (with per-hop timings preserved)
- total_duration_ms: complete request duration across redirects + final hop
"""
from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import socket
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import urljoin, urlparse

import httpx

from app.core.config import settings
from app.core.security.ssrf import is_safe_url
from app.crawl.response_limits import read_response_limited
from app.domain.telemetry import build_page_telemetry
from app.seo.audit.crawlers.base import BaseCrawler


class SSRFBlockedError(ValueError):
    """Raised when an initial URL or redirect target fails SSRF egress policy."""


async def _measure_dns_ms(url: str) -> Optional[float]:
    """Measure DNS resolution duration for *url*'s hostname (0.0 ms for IP literals)."""
    parsed = urlparse(url)
    host = parsed.hostname
    if not host:
        return None
    try:
        ipaddress.ip_address(host)
        return 0.0
    except ValueError:
        pass
    port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
    t0 = time.monotonic()
    try:
        loop = asyncio.get_running_loop()
        await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        return round((time.monotonic() - t0) * 1000.0, 2)
    except Exception:
        return None


class NativeHTTPCrawler(BaseCrawler):
    MAX_REDIRECTS = 10

    def __init__(
        self,
        *,
        timeout: float = 15.0,
        max_connections: int = 20,
        max_keepalive_connections: int = 10,
        client: Optional[httpx.AsyncClient] = None,
    ) -> None:
        self._timeout = timeout
        self._limits = httpx.Limits(
            max_connections=max_connections,
            max_keepalive_connections=max_keepalive_connections,
        )
        self._client: Optional[httpx.AsyncClient] = client
        self._owns_client: bool = client is None

    async def __aenter__(self) -> "NativeHTTPCrawler":
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=self._timeout,
                limits=self._limits,
                follow_redirects=False,
            )
            self._owns_client = True
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        if self._client is not None and self._owns_client:
            await self._client.aclose()
            self._client = None

    async def fetch_page(self, url: str, *, audit_id: str = "") -> Dict[str, Any]:
        if self._client is not None:
            return await self._fetch_with_client(self._client, url, audit_id=audit_id)
        async with httpx.AsyncClient(
            timeout=self._timeout,
            limits=self._limits,
            follow_redirects=False,
        ) as client:
            return await self._fetch_with_client(client, url, audit_id=audit_id)

    async def _fetch_with_client(
        self,
        client: httpx.AsyncClient,
        url: str,
        *,
        audit_id: str = "",
    ) -> Dict[str, Any]:
        current_url = url.strip()
        redirect_chain: List[Dict[str, Any]] = []
        max_bytes = int(getattr(settings, "CRAWL_MAX_HTML_BYTES", 5 * 1024 * 1024) or 5 * 1024 * 1024)
        overall_start = time.monotonic()
        redirect_duration_ms = 0.0

        for _ in range(self.MAX_REDIRECTS + 1):
                if getattr(settings, "SSRF_PROTECTION_ENABLED", True):
                    safe, reason = is_safe_url(current_url)
                    if not safe:
                        raise SSRFBlockedError(f"SSRF_BLOCKED: {reason} ({current_url})")

                dns_ms = await _measure_dns_ms(current_url)
                phase_marks: Dict[str, float] = {}

                async def _trace(event_name: str, _info: Dict[str, Any]) -> None:
                    phase_marks[event_name] = time.monotonic()

                hop_start = time.monotonic()
                async with client.stream("GET", current_url, extensions={"trace": _trace}) as resp:
                    # Capture TTFB strictly BEFORE consuming the response body
                    first_byte_ts = time.monotonic()
                    ttfb_ms = round((first_byte_ts - hop_start) * 1000.0, 2)

                    tcp_ms: Optional[float] = None
                    if "connection.connect_tcp.started" in phase_marks and "connection.connect_tcp.complete" in phase_marks:
                        tcp_ms = round(
                            max(0.0, (phase_marks["connection.connect_tcp.complete"] - phase_marks["connection.connect_tcp.started"]) * 1000.0),
                            2,
                        )

                    tls_ms: Optional[float] = None
                    if "connection.start_tls.started" in phase_marks and "connection.start_tls.complete" in phase_marks:
                        tls_ms = round(
                            max(0.0, (phase_marks["connection.start_tls.complete"] - phase_marks["connection.start_tls.started"]) * 1000.0),
                            2,
                        )

                    status_code = resp.status_code
                    headers = dict(resp.headers)
                    if status_code in (301, 302, 303, 307, 308) and headers.get("location"):
                        hop_total_ms = round((time.monotonic() - hop_start) * 1000.0, 2)
                        redirect_duration_ms = round(redirect_duration_ms + hop_total_ms, 2)
                        next_url = urljoin(current_url, headers["location"])
                        redirect_chain.append({
                            "from_url": current_url,
                            "to_url": next_url,
                            "status_code": status_code,
                            "dns_ms": dns_ms,
                            "tcp_ms": tcp_ms,
                            "tls_ms": tls_ms,
                            "ttfb_ms": ttfb_ms,
                            "total_duration_ms": hop_total_ms,
                        })
                        current_url = next_url
                        continue

                    body = await read_response_limited(resp, max_bytes)
                    body_done_ts = time.monotonic()
                    download_duration_ms = round(max(0.0, (body_done_ts - first_byte_ts) * 1000.0), 2)
                    total_duration_ms = round(max(0.0, (body_done_ts - overall_start) * 1000.0), 2)

                    html_text = body.decode("utf-8", errors="replace")
                    content_sha256 = hashlib.sha256(body).hexdigest()
                    measured_at = datetime.now(timezone.utc).isoformat()

                    result: Dict[str, Any] = {
                        "url": str(resp.url),
                        "requested_url": url,
                        "status_code": status_code,
                        "headers": headers,
                        "html": html_text,
                        "content_sha256": content_sha256,
                        "dns_ms": dns_ms,
                        "tcp_ms": tcp_ms,
                        "tls_ms": tls_ms,
                        "ttfb_ms": ttfb_ms,
                        "download_duration_ms": download_duration_ms,
                        "total_duration_ms": total_duration_ms,
                        "redirect_duration_ms": redirect_duration_ms,
                        "redirect_chain": redirect_chain,
                        "measured_at": measured_at,
                        "measurement_method": "native_http_crawler",
                    }
                    result["telemetry"] = build_page_telemetry(
                        http_result=result,
                        audit_id=audit_id,
                        html=html_text,
                        measurement_method="native_http_crawler",
                    )
                    return result

        raise ValueError(f"Redirect loop or chain exceeded {self.MAX_REDIRECTS} hops for {url}")
