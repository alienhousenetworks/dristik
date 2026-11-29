"""Phase 2 (P0) Crawler Accuracy & Canonical Page Telemetry Regression Suite.

Covers all 5 Phase 2 workstreams and 6 acceptance criteria:
- 2.1 Isolated HTTP timing & true TTFB excluding body download and redirect hops
- 2.2 No manufactured statistical distributions (median/min/max remain Not measured)
- 2.3 Canonical immutable PageTelemetry contract (0 vs None vs NOT_APPLICABLE vs FAILED)
- 2.4 Unified cross-pillar calculations (SEO, CRO, AEO, page_intelligence)
- 2.5 Exact reproducible crawl coverage without artificial 0.1% floor
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from pydantic import ValidationError

from app.aeo.scoring import AeoMetricsCalculator
from app.crawl.page_intelligence import audit_page_seo, audit_page_ux
from app.cro.engine import _parse_page
from app.domain.models import PageEvidence
from app.domain.telemetry import PageTelemetry, build_page_telemetry
from app.seo.audit.crawlers.http_client import NativeHTTPCrawler
from app.seo.audit.discovery.coverage import (
    calculate_crawl_coverage,
    compute_crawl_coverage_metric,
)
from app.seo.reporting.seo_book_renderer import (
    _compute_ttfb_outlier_diagnostics,
    _resolve_dedicated_metric,
    build_seo_book_context,
)


# ---------------------------------------------------------------------------
# 2.1 Controlled HTTP server: independent header delay vs body transfer delay
# ---------------------------------------------------------------------------

async def _start_controlled_http_server():
    """Start a local asyncio TCP HTTP/1.1 server that deliberately delays headers & body independently."""

    async def handle_client(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        try:
            req_line = await reader.readline()
            if not req_line:
                return
            path = req_line.decode("ascii", errors="ignore").split(" ")[1]
            # Drain remaining request headers
            while True:
                line = await reader.readline()
                if not line or line in (b"\r\n", b"\n"):
                    break

            if path == "/slow-body":
                # Deliberately delay response headers by 110ms
                await asyncio.sleep(0.11)
                body_part1 = b"<html><head><title>Controlled Page</title></head><body><h1>Hello</h1>"
                body_part2 = b"<p>Delayed body payload</p></body></html>"
                total_len = len(body_part1) + len(body_part2)
                headers = (
                    f"HTTP/1.1 200 OK\r\n"
                    f"Content-Type: text/html; charset=utf-8\r\n"
                    f"Content-Length: {total_len}\r\n"
                    f"Connection: close\r\n\r\n"
                ).encode("ascii")
                writer.write(headers)
                await writer.drain()
                # Deliberately delay body transfer by 240ms AFTER headers are flushed
                await asyncio.sleep(0.24)
                writer.write(body_part1)
                await writer.drain()
                writer.write(body_part2)
                await writer.drain()

            elif path == "/redirect":
                # Delay redirect hop by 80ms
                await asyncio.sleep(0.08)
                resp = (
                    "HTTP/1.1 302 Found\r\n"
                    "Location: /slow-body\r\n"
                    "Content-Length: 0\r\n"
                    "Connection: close\r\n\r\n"
                ).encode("ascii")
                writer.write(resp)
                await writer.drain()

            else:
                body = b"<html><body>OK</body></html>"
                resp = (
                    f"HTTP/1.1 200 OK\r\nContent-Length: {len(body)}\r\nConnection: close\r\n\r\n"
                ).encode("ascii") + body
                writer.write(resp)
                await writer.drain()
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass

    server = await asyncio.start_server(handle_client, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    return server, port


@pytest.mark.asyncio
async def test_2_1_ttfb_excludes_body_download_time():
    server, port = await _start_controlled_http_server()
    try:
        crawler = NativeHTTPCrawler()
        with patch("app.seo.audit.crawlers.http_client.settings") as mock_settings:
            mock_settings.SSRF_PROTECTION_ENABLED = False
            mock_settings.CRAWL_MAX_HTML_BYTES = 1024 * 1024
            res = await crawler.fetch_page(f"http://127.0.0.1:{port}/slow-body", audit_id="audit_p2")

        # Headers delayed ~110ms; body delayed ~240ms AFTER headers.
        # TTFB MUST reflect header arrival (~110ms) and MUST exclude the 240ms body transfer!
        assert res["status_code"] == 200
        assert res["ttfb_ms"] >= 90.0
        assert res["ttfb_ms"] < 230.0, f"TTFB leaked body download time: {res['ttfb_ms']}ms"
        assert res["download_duration_ms"] >= 200.0
        assert res["total_duration_ms"] >= res["ttfb_ms"] + res["download_duration_ms"] - 15.0
        assert res["dns_ms"] is not None
        assert res["tcp_ms"] is not None
        assert res["tls_ms"] is None  # plain HTTP -> NOT_APPLICABLE
        assert res["measured_at"]
        assert res["measurement_method"] == "native_http_crawler"

        tel = res["telemetry"]
        assert isinstance(tel, PageTelemetry)
        assert tel.ttfb_ms == res["ttfb_ms"]
        assert tel.download_duration_ms == res["download_duration_ms"]
        assert tel.metric_states["tls_ms"] == "NOT_APPLICABLE"
        assert tel.title == "Controlled Page"
        assert tel.title_char_count == len("Controlled Page")
        assert tel.h1_count == 1
    finally:
        server.close()
        await server.wait_closed()


@pytest.mark.asyncio
async def test_2_1_redirect_hops_preserved_and_isolated_from_final_ttfb():
    server, port = await _start_controlled_http_server()
    try:
        crawler = NativeHTTPCrawler()
        with patch("app.seo.audit.crawlers.http_client.settings") as mock_settings:
            mock_settings.SSRF_PROTECTION_ENABLED = False
            mock_settings.CRAWL_MAX_HTML_BYTES = 1024 * 1024
            res = await crawler.fetch_page(f"http://127.0.0.1:{port}/redirect", audit_id="audit_p2")

        assert len(res["redirect_chain"]) == 1
        hop = res["redirect_chain"][0]
        assert hop["status_code"] == 302
        assert hop["ttfb_ms"] >= 60.0
        assert res["redirect_duration_ms"] >= 60.0
        # Final hop TTFB (~110ms) must NOT include redirect hop (~80ms) + body (~240ms)
        assert res["ttfb_ms"] < 230.0
        assert res["total_duration_ms"] >= 380.0
    finally:
        server.close()
        await server.wait_closed()


# ---------------------------------------------------------------------------
# 2.2 No manufactured statistical distributions
# ---------------------------------------------------------------------------

def test_2_2_no_manufactured_median_min_max_from_aggregate_fallback():
    report = SimpleNamespace(
        crawl_manifest={"crawl_health": {"avg_ttfb_ms": 850.0}},
        site_speed_audit=None,
    )
    diag = _compute_ttfb_outlier_diagnostics(report, [])

    assert diag["count"] == 0
    assert diag["aggregate_ttfb_ms"] == 850.0
    assert diag["mean_ms"] is None
    assert diag["median_ms"] is None
    assert diag["min_ms"] is None
    assert diag["max_ms"] is None
    assert "Aggregate TTFB: 850 ms" in diag["stats_summary"]
    assert "Median: Not measured" in diag["stats_summary"]
    assert "Minimum: Not measured" in diag["stats_summary"]
    assert "Maximum: Not measured" in diag["stats_summary"]


def test_2_2_missing_ttfb_never_reported_as_passing_slow_url_check():
    report = SimpleNamespace(crawl_manifest={"pages": []}, findings=[])
    pages = [PageEvidence(url="https://example.com/", ttfb_ms=0.0)]
    status, detail, _scope = _resolve_dedicated_metric(
        "slow loading url count",
        ch_id="sec-core-web-vitals",
        report=report,
        ch_findings=[],
        pages_crawled=1,
        is_sampled=False,
        all_findings=[],
        pages=pages,
    )
    assert status == "NOT_TESTED", f"Missing TTFB falsely reported as {status}: {detail}"


# ---------------------------------------------------------------------------
# 2.3 & 2.4 Canonical PageTelemetry & cross-pillar unification
# ---------------------------------------------------------------------------

def test_2_3_page_telemetry_is_immutable_and_distinguishes_zero_vs_none():
    html = (
        "<html><head>"
        "<title>Acme Cloud</title>"
        '<meta name="description" content="Fast cloud hosting.">'
        '<link rel="canonical" href="https://acme.test/">'
        "</head><body>"
        "<h1>Acme Cloud Platform</h1>"
        '<img src="/a.png" alt="">'
        '<img src="/b.png" alt="IMG_0012.jpg">'
        '<img src="/c.png" alt="Server rack diagram">'
        '<a href="/pricing">Pricing</a>'
        '<a href="https://external.org/docs">Docs</a>'
        "</body></html>"
    )
    tel = build_page_telemetry(
        http_result={
            "url": "https://acme.test/",
            "status_code": 200,
            "ttfb_ms": 145.5,
            "dns_ms": 12.0,
            "tcp_ms": 18.0,
            "tls_ms": 34.0,
            "download_duration_ms": 22.0,
            "total_duration_ms": 231.5,
        },
        html=html,
        audit_id="audit_1",
        measurement_method="native_http_crawler",
    )

    # Immutable
    with pytest.raises(ValidationError):
        tel.ttfb_ms = 999.0  # type: ignore[misc]

    assert tel.title_char_count == len("Acme Cloud")
    assert tel.meta_char_count == len("Fast cloud hosting.")
    assert tel.h1_count == 1
    assert tel.images_total == 3
    assert tel.images_missing_alt == 1
    assert tel.images_non_descriptive_alt == 1
    assert tel.internal_links == 1
    assert tel.external_links == 1
    assert tel.canonical_url == "https://acme.test/"
    assert tel.click_depth is None
    assert tel.metric_states["click_depth"] == "NOT_MEASURED"
    assert tel.metric_states["ttfb_ms"] == "MEASURED"
    assert tel.measured_at
    assert tel.measurement_method == "native_http_crawler"


def test_2_4_all_pillars_consume_identical_canonical_telemetry():
    tel = PageTelemetry(
        audit_id="audit_unity",
        page_id="page_home",
        url="https://unity.test/",
        http_status=200,
        ttfb_ms=210.5,
        title="Unity Platform",
        title_char_count=14,
        meta_description="Unified telemetry test.",
        meta_char_count=23,
        h1_list=["Unity Platform"],
        h1_count=1,
        images_total=4,
        images_missing_alt=1,
        images_non_descriptive_alt=2,
        internal_links=7,
        external_links=3,
        click_depth=0,
        canonical_url="https://unity.test/",
        measured_at="2026-11-29T12:00:00Z",
        measurement_method="native_http_crawler",
    )
    # Intentionally put stale/different legacy fields on PageEvidence to prove
    # every pillar reads the canonical PageTelemetry instead of recomputing!
    page = PageEvidence(
        url="https://unity.test/",
        status_code=500,
        title="Stale Title",
        meta_description="Stale",
        h1=["Stale H1", "Extra H1"],
        total_images=99,
        images_without_alt=99,
        internal_links=[],
        external_links=[],
        ttfb_ms=9999.0,
        canonical_url=None,
        telemetry=tel,
    )

    seo_audit = audit_page_seo(page)
    ux_audit = audit_page_ux(page)
    cro_parsed = _parse_page(page, raw_html_map=None)
    seo_ttfb_diag = _compute_ttfb_outlier_diagnostics(SimpleNamespace(crawl_manifest={}), [page])
    aeo_scorecard = AeoMetricsCalculator.calculate(SimpleNamespace(page_reports=[page], findings=[]))

    # Every pillar matches canonical PageTelemetry
    assert seo_audit.title_length == 14
    assert seo_audit.meta_length == 23
    assert seo_audit.h1_status == "one"
    assert seo_audit.canonical_status == "present"

    assert ux_audit.images_missing_alt == 1
    assert ux_audit.total_images == 4
    assert ux_audit.internal_links == 7
    assert ux_audit.external_links == 3
    assert ux_audit.ttfb_ms == 210.5

    assert cro_parsed["status"] == 200
    assert cro_parsed["title"] == "Unity Platform"
    assert cro_parsed["ttfb_ms"] == 210.5
    assert cro_parsed["images_missing_alt"] == 1
    assert cro_parsed["images_non_descriptive_alt"] == 2
    assert cro_parsed["total_images"] == 4
    assert cro_parsed["internal_links_count"] == 7
    assert cro_parsed["external_links_count"] == 3
    assert cro_parsed["canonical_url"] == "https://unity.test/"
    assert cro_parsed["click_depth"] == 0

    assert seo_ttfb_diag["mean_ms"] == 210.5
    assert seo_ttfb_diag["median_ms"] == 210.5
    assert aeo_scorecard.pillar_b_technical_eligibility is not None


# ---------------------------------------------------------------------------
# 2.5 Reproducible crawl coverage without artificial 0.1% floor
# ---------------------------------------------------------------------------

def test_2_5_exact_crawl_coverage_no_artificial_floor():
    assert calculate_crawl_coverage(1, 2000) == 0.05
    assert calculate_crawl_coverage(1, 10000) == 0.01
    assert calculate_crawl_coverage(0, 500) == 0.0
    assert calculate_crawl_coverage(5, 504) == 1.0
    assert calculate_crawl_coverage(50, 50) == 100.0

    cov = compute_crawl_coverage_metric(1, 2000, denominator_type="eligible_urls")
    assert cov.numerator == 1
    assert cov.denominator == 2000
    assert cov.denominator_type == "eligible_urls"
    assert cov.coverage_pct == 0.05
    assert "0.05%" in cov.display
    assert "eligible URLs" in cov.display
