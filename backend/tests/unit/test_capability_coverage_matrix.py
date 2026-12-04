"""Unit tests for the unified 6-state Capability Coverage Matrix."""
from app.domain.capability import (
    CapabilityExecutionStatus,
    build_capability_coverage_matrix,
)
from app.reports.books.render import capability_coverage_block


def test_seo_matrix_without_and_with_connectors():
    unconnected = build_capability_coverage_matrix("SEO", {"pages": [{"url": "https://example.com"}]})
    by_topic = {item.topic: item.status for item in unconnected}
    assert by_topic["Technical SEO & Crawlability"] == CapabilityExecutionStatus.MEASURED
    assert by_topic["Search Intent & Content Quality"] == CapabilityExecutionStatus.AI_ANALYSED
    assert by_topic["Keyword Research & Search Demand"] == CapabilityExecutionStatus.CONNECTOR_REQUIRED
    assert by_topic["Keyword Cannibalisation"] == CapabilityExecutionStatus.AI_ANALYSED

    connected = build_capability_coverage_matrix(
        "SEO",
        {
            "pages": [{"url": "https://example.com"}],
            "search_demand": {"queries": ["example"]},
            "google_performance": {"clicks": 100},
            "backlinks": {"referring_domains": 12},
        },
    )
    by_topic_conn = {item.topic: item.status for item in connected}
    assert by_topic_conn["Keyword Research & Search Demand"] == CapabilityExecutionStatus.MEASURED
    assert by_topic_conn["Keyword Cannibalisation"] == CapabilityExecutionStatus.MEASURED
    assert by_topic_conn["Backlinks & Domain Authority"] == CapabilityExecutionStatus.MEASURED


def test_geo_aeo_cro_matrices_and_html_block():
    geo_unconn = build_capability_coverage_matrix("GEO", {})
    assert any(i.status == CapabilityExecutionStatus.NOT_CONNECTED for i in geo_unconn)

    geo_conn = build_capability_coverage_matrix("GEO", {"live_visibility": {"queries_run": 10}})
    assert all(i.status in (CapabilityExecutionStatus.MEASURED, CapabilityExecutionStatus.AI_ANALYSED) for i in geo_conn)

    cro_not_tested = build_capability_coverage_matrix("CRO", {"browser_testing_enabled": False})
    by_cro = {i.topic: i.status for i in cro_not_tested}
    assert by_cro["Live Browser Interaction, Mobile & Form Testing"] == CapabilityExecutionStatus.NOT_TESTED
    assert by_cro["Funnel Analytics, Conversion Rate & Revenue Attribution"] == CapabilityExecutionStatus.NOT_CONNECTED

    html = capability_coverage_block("AEO", {"live_answer_evaluation": {"queries_evaluated": 5}})
    assert "AEO Capability Coverage Matrix" in html
    assert "MEASURED" in html
    assert "CONNECTOR_REQUIRED" in html


def test_platform_managed_capabilities(monkeypatch):
    from app.domain.capability import get_platform_managed_capabilities

    monkeypatch.setenv("PERPLEXITY_API_KEY", "pplx-test-key")
    monkeypatch.setenv("DATAFORSEO_LOGIN", "user@example.com")
    monkeypatch.setenv("DATAFORSEO_PASSWORD", "secret")

    caps = get_platform_managed_capabilities()
    assert caps["live_ai_managed"] is True
    assert "perplexity" in caps["live_ai_engines"]
    assert caps["dataforseo_managed"] is True
    assert caps["telemetry_sdk_ready"] is True
    assert "gsc" in caps["oauth_required_connectors"]


def test_builtin_telemetry_sdk_and_snippet():
    from app.analytics.ingestion_router import (
        serve_telemetry_sdk,
        get_telemetry_snippet,
        get_builtin_platform_capabilities,
    )

    resp = serve_telemetry_sdk()
    assert resp.media_type == "application/javascript"
    assert len(resp.body) > 100

    snip = get_telemetry_snippet(site_key="site_123", base_url="https://app.dristik.ai")
    assert "dristik-events.js" in snip["snippet"]
    assert 'data-site-key="site_123"' in snip["snippet"]
    assert 'data-endpoint="https://app.dristik.ai/api/v1/analytics/collect"' in snip["snippet"]

    caps = get_builtin_platform_capabilities()
    assert caps["telemetry_sdk_ready"] is True
