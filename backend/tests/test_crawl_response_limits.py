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
    # Legacy fail-closed mode; the default now trims oversized HTML (see the test below).
    monkeypatch.setattr(settings, "CRAWL_TRUNCATE_OVERSIZE_HTML", False)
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


@pytest.mark.asyncio
async def test_oversized_html_is_trimmed_and_analysed_not_failed(monkeypatch):
    import app.crawl.crawler as crawler_module
    from app.core.config import settings

    monkeypatch.setattr(crawler_module, "is_safe_url", lambda url: (True, "test-safe"))
    monkeypatch.setattr(settings, "CRAWL_MAX_RESPONSE_BYTES", 4096)
    monkeypatch.setattr(settings, "CRAWL_TRUNCATE_HTML_BYTES", 65536)
    big = b"<html><body><h1>Big</h1>" + b"<p>word</p>" * 2000 + b"</body></html>"

    class FakeHTTPResponse(FakeStreamResponse):
        status_code = 200
        encoding = "utf-8"
        headers = {}

    class FakeClient:
        @asynccontextmanager
        async def stream(self, method, url):
            yield FakeHTTPResponse([big[i:i + 1000] for i in range(0, len(big), 1000)])

    crawler = CrawlerService()

    async def should_not_render(*args, **kwargs):
        raise AssertionError("a trimmed page must not need the renderer")

    monkeypatch.setattr(crawler, "_js_render_page", should_not_render)
    result = await crawler._fetch_page_with_fallbacks("https://example.com/", FakeClient())
    html, status = result[0], result[1]
    assert status == 200 and html and html.startswith("<html><body><h1>Big</h1>")
    assert len(html) == 4096  # kept up to the read limit (trim target is larger here)
    assert result[3]["x-dristik-html-truncated"] == "4096"
