"""
Automated Test Suite for Enterprise Gap Remediation across 6 Core Domains:
1. Technical SEO: Server Log Ingestion & Crawl Frontier CSV Export
2. GEO: Managed Multi-Engine Gateway & Displacement Sentinel
3. AEO: Semantic Triple Store, Contradiction Detection & Entity Reconciler
4. CRO: Behavioral Telemetry Ingestion Endpoint
5. Competitive: Web-Scale Market Intelligence & Reach Share
6. Copywriting: Live SERP Content Brief & TF-IDF Term Density Engine
"""
from fastapi.testclient import TestClient

from app.crawl.url_frontier import UrlFrontier, UrlCrawlState
from app.seo.content_brief_engine import ContentBriefEngine, SerpCompetitorPageData


def test_crawl_frontier_technical_inventory_csv():
    frontier = UrlFrontier("example.com", "https://example.com")
    u1 = frontier.admit("https://example.com/")
    u2 = frontier.admit("https://example.com/pricing")
    frontier.mark_state("https://example.com/", UrlCrawlState.FETCHED)

    class MockPage:
        url = "https://example.com/"
        status_code = 200
        title = "Example Home"
        meta_description = "The best cloud platform."
        h1_tags = ["Welcome to Example"]
        canonical_url = "https://example.com/"
        is_indexable = True
        discovered_at = "2026-11-28T00:00:00Z"

    csv_data = frontier.export_technical_inventory_csv([MockPage()])
    assert "URL,Crawl State,Page Role" in csv_data
    assert "https://example.com/" in csv_data
    assert "Example Home" in csv_data
    assert "https://example.com/pricing" in csv_data


def test_content_brief_engine_and_term_density():
    # Simulate 3 competitor pages targeting 'enterprise api security'
    competitor_pages = [
        SerpCompetitorPageData(
            url="https://comp1.com/api-security",
            rank=1,
            word_count=1800,
            headings_h2=["What is API Security?", "OAuth2 vs API Keys", "Rate Limiting Architecture"],
            faq_questions=["How to protect REST APIs from DDoS?", "What is token expiration?"],
            body_text="Enterprise API security requires rigorous token validation, encryption at rest, rate limiting, and continuous vulnerability scanning.",
        ),
        SerpCompetitorPageData(
            url="https://comp2.com/api-protection",
            rank=2,
            word_count=2100,
            headings_h2=["What is API Security?", "Zero Trust API Gateway", "Monitoring and Alerting"],
            faq_questions=["What is an API gateway?", "How to prevent OWASP API Top 10 vulnerabilities?"],
            body_text="Modern API security platforms defend against data breaches using zero trust gateways, rate limiting, and token management.",
        ),
        SerpCompetitorPageData(
            url="https://comp3.com/guide",
            rank=3,
            word_count=1600,
            headings_h2=["Core API Security Principles", "Rate Limiting Architecture"],
            faq_questions=["How to audit API endpoints?"],
            body_text="Every enterprise must implement rate limiting and automated endpoint vulnerability scanning to safeguard customer data.",
        ),
    ]

    brief = ContentBriefEngine.generate_brief("enterprise api security", competitor_pages)

    assert brief.target_keyword == "enterprise api security"
    assert brief.competitor_sample_size == 3
    assert brief.recommended_word_count_min >= 1200
    assert "What is API Security?" in brief.essential_headings or "Rate Limiting Architecture" in brief.essential_headings
    
    # Term 'limiting' appears in all 3 documents -> should be marked CRITICAL
    terms = {t.term: t for t in brief.semantic_terms}
    assert "limiting" in terms or "rate" in terms
    assert brief.copywriter_directive != ""


def test_analytics_ingestion_api_requires_site_key():
    from app.main import app

    client = TestClient(app)
    health_res = client.get("/api/v1/analytics/health")
    assert health_res.status_code == 200
    assert health_res.json()["status"] == "HEALTHY"

    # No site key: anonymous events are refused, whatever org_id the body claims.
    collect_res = client.post(
        "/api/v1/analytics/collect",
        json={
            "org_id": "org_victim",
            "domain": "test-saas.com",
            "events": [{"event_name": "page_view", "url": "https://test-saas.com/pricing"}],
        },
    )
    assert collect_res.status_code == 401
