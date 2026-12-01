from types import SimpleNamespace
from contextlib import asynccontextmanager

import pytest

from app.crawl.crawler import CrawlerService
from app.crawl.response_limits import ResponseTooLargeError, read_response_limited


class FakeStreamResponse:
    def __init__(self, chunks, content_length=None):
        self.chunks = chunks
        self.headers = {}
        if content_length is not None:
            self.headers["content-length"] = str(content_length)

    async def aiter_bytes(self):
        for chunk in self.chunks:
            yield chunk


@pytest.mark.asyncio
async def test_response_limit_accepts_body_at_limit():
    response = FakeStreamResponse([b"abc", b"de"])
    assert await read_response_limited(response, 5) == b"abcde"


@pytest.mark.asyncio
async def test_response_limit_rejects_oversized_stream_even_without_length():
    response = FakeStreamResponse([b"abc", b"def"])
    with pytest.raises(ResponseTooLargeError, match="configured 5-byte limit"):
        await read_response_limited(response, 5)


@pytest.mark.asyncio
async def test_response_limit_rejects_declared_oversize_before_reading():
    response = FakeStreamResponse([], content_length=100)
    with pytest.raises(ResponseTooLargeError, match="configured 5-byte limit"):
        await read_response_limited(response, 5)


@pytest.mark.asyncio
async def test_response_limit_rejects_non_positive_limit():
    with pytest.raises(ValueError, match="must be positive"):
        await read_response_limited(FakeStreamResponse([]), 0)



@pytest.mark.asyncio
async def test_oversized_direct_response_does_not_trigger_second_renderer(monkeypatch):
    class FakeHTTPResponse(FakeStreamResponse):
        status_code = 200
        encoding = "utf-8"
        headers = {"content-length": "100"}

    class FakeClient:
        @asynccontextmanager
        async def stream(self, method, url):
            yield FakeHTTPResponse([], content_length=6 * 1024 * 1024)

    import app.crawl.crawler as crawler_module
    from app.core.config import settings
    monkeypatch.setattr(crawler_module, "is_safe_url", lambda url: (True, "test-safe"))
    # Legacy fail-closed mode; the default now compacts oversized HTML (see the tests below).
    monkeypatch.setattr(settings, "CRAWL_COMPACT_OVERSIZE_HTML", False)
    crawler = CrawlerService()

    async def should_not_render(*args, **kwargs):
        raise AssertionError("oversized response must not trigger renderer fallback")

    monkeypatch.setattr(crawler, "_js_render_page", should_not_render)
    result = await crawler._fetch_page_with_fallbacks(
        "https://example.com/", FakeClient()
    )
    assert result[0] is None
    assert "response exceeds configured" in (result[5] or "")



@pytest.mark.asyncio
async def test_dynamic_render_rejects_unsafe_initial_url_before_provider_use(monkeypatch):
    import app.crawl.crawler as crawler_module

    monkeypatch.setattr(crawler_module.settings, "SSRF_PROTECTION_ENABLED", True)
    monkeypatch.setattr(crawler_module, "is_safe_url", lambda url: (False, "test private target"))

    def provider_must_not_be_used():
        raise AssertionError("render provider must not be called for an unsafe URL")

    monkeypatch.setattr(crawler_module.BrowserRenderService, "is_available", provider_must_not_be_used)
    crawler = CrawlerService()
    result = await crawler._js_render_page("http://127.0.0.1/", object(), 0.0)
    assert result[0] is None
    assert "SSRF blocked render target" in (result[6] or "")


def test_compact_html_removes_bloat_and_keeps_all_content():
    from app.crawl.response_limits import compact_html

    content = "".join(f"<h2>Section {i}</h2><p>Real product text number {i}.</p><a href='/p{i}'>link {i}</a>" for i in range(200))
    bloat = (
        "<style>" + ".x{color:red}" * 20000 + "</style>"
        + "<script>var big='" + "x" * 300000 + "';</script>"
        + "<svg><path d='" + "M0 0 " * 20000 + "'/></svg>"
        + "<img src='data:image/png;base64," + "A" * 200000 + "'>"
        + "<!-- " + "c" * 50000 + " -->"
    )
    jsonld = '<script type="application/ld+json">{"@type":"Product","name":"Shoe"}</script>'
    html = f"<html><head><title>T</title>{jsonld}</head><body>{bloat}{content}</body></html>"
    out, stats = compact_html(html, target_bytes=60_000)
    assert stats["fits"] is True
    for i in (0, 99, 199):
        assert f"Real product text number {i}." in out and f"href='/p{i}'" in out
    assert jsonld in out  # structured data is always kept
    assert "<img src='data:,'>" in out  # image kept (countable), its embedded bytes removed
    assert {"comments", "inline_css", "inline_svg", "base64_images", "javascript"} & set(stats["removed"])


@pytest.mark.asyncio
async def test_oversized_html_is_compacted_not_trimmed(monkeypatch):
    import json as _json

    import app.crawl.crawler as crawler_module
    from app.core.config import settings

    monkeypatch.setattr(crawler_module, "is_safe_url", lambda url: (True, "test-safe"))
    monkeypatch.setattr(settings, "CRAWL_MAX_RESPONSE_BYTES", 20_000)
    body = "".join(f"<p>paragraph {i}</p>" for i in range(500))
    big = (
        "<html><head><script>" + "x" * 200_000 + "</script></head><body><h1>Big</h1>" + body + "</body></html>"
    ).encode()

    class FakeHTTPResponse(FakeStreamResponse):
        status_code = 200
        encoding = "utf-8"
        headers = {}

    class FakeClient:
        @asynccontextmanager
        async def stream(self, method, url):
            yield FakeHTTPResponse([big[i:i + 4096] for i in range(0, len(big), 4096)])

    crawler = CrawlerService()

    async def should_not_render(*args, **kwargs):
        raise AssertionError("a compacted page must not need the renderer")

    monkeypatch.setattr(crawler, "_js_render_page", should_not_render)
    result = await crawler._fetch_page_with_fallbacks("https://example.com/", FakeClient())
    html, status, headers = result[0], result[1], result[3]
    assert status == 200 and "<h1>Big</h1>" in html
    assert "<p>paragraph 0</p>" in html and "<p>paragraph 499</p>" in html  # nothing cut from the end
    assert "x" * 1000 not in html
    info = _json.loads(headers["x-dristik-html-compacted"])
    assert info["removed"]["javascript"] > 190_000 and info["download_truncated"] is False
