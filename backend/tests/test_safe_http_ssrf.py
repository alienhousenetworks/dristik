"""Every request and redirect hop from safe_async_client must pass the SSRF policy."""
from __future__ import annotations

import asyncio
import ipaddress

import httpx
import pytest

from app.core.security import ssrf
from app.core.security.safe_http import SSRFBlocked, safe_async_client


@pytest.fixture(autouse=True)
def fake_dns(monkeypatch):
    table = {"public.example": ("93.184.216.34",), "evil.example": ("93.184.216.35",),
             "internal.example": ("10.0.0.5",)}
    monkeypatch.setattr(ssrf, "_resolve_hostname_ips", lambda h: table.get(h, ("93.184.216.36",)))


@pytest.mark.parametrize("url", [
    "http://127.0.0.1/", "http://169.254.169.254/latest/meta-data/", "http://[::ffff:127.0.0.1]/",
    "http://[::1]/", "http://0.0.0.0/", "http://internal.example/", "file:///etc/passwd", "http://localhost/",
])
def test_is_safe_url_blocks_internal(url):
    assert ssrf.is_safe_url(url)[0] is False


def test_is_safe_url_allows_public():
    assert ssrf.is_safe_url("https://public.example/page")[0] is True


def test_redirect_to_metadata_is_blocked():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        if request.url.host == "evil.example":
            return httpx.Response(302, headers={"Location": "http://169.254.169.254/latest/meta-data/"})
        return httpx.Response(200, text="secret")

    async def run():
        async with safe_async_client(transport=httpx.MockTransport(handler), follow_redirects=True) as c:
            await c.get("http://evil.example/robots.txt")

    with pytest.raises(SSRFBlocked):
        asyncio.run(run())
    assert seen == ["http://evil.example/robots.txt"]  # the metadata host was never contacted


def test_public_redirect_followed():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/a":
            return httpx.Response(301, headers={"Location": "https://public.example/b"})
        return httpx.Response(200, text="ok")

    async def run():
        async with safe_async_client(transport=httpx.MockTransport(handler), follow_redirects=True) as c:
            return (await c.get("https://public.example/a")).text

    assert asyncio.run(run()) == "ok"
