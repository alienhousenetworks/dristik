"""
Automated Test Suite for Enterprise Gap Remediation across 6 Core Domains:
1. Technical SEO: Server Log Ingestion & Crawl Frontier CSV Export
2. GEO: Managed Multi-Engine Gateway & Displacement Sentinel
3. AEO: Semantic Triple Store, Contradiction Detection & Entity Reconciler
4. CRO: Behavioral Telemetry Ingestion Endpoint
5. Competitive: Web-Scale Market Intelligence & Reach Share
6. Copywriting: Live SERP Content Brief & TF-IDF Term Density Engine
"""
import pytest
import asyncio
from fastapi.testclient import TestClient

from app.crawl.analyzers.server_logs import ServerLogAnalyzer, ServerLogAnalysisResult
from app.crawl.url_frontier import UrlFrontier, UrlCrawlState
from app.geo.managed_gateway import ManagedGeoGateway, EngineCitationResult
from app.aeo.knowledge_graph import SemanticTripleStore
from app.aeo.entity_reconciler import EntityReconciler
from app.competitive.market_intelligence import MarketIntelligenceEngine
from app.seo.content_brief_engine import ContentBriefEngine, SerpCompetitorPageData


def test_server_log_ingestion_and_bot_analysis():
    # Sample combined log lines containing Googlebot, GPTBot, normal user, and 404 waste
    sample_logs = [
        '66.249.66.1 - - [20/Nov/2026:10:00:00 +0000] "GET /products/cloud HTTP/1.1" 200 4500 "-" "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)"',
        '66.249.66.2 - - [20/Nov/2026:10:01:00 +0000] "GET /old-deleted-page HTTP/1.1" 404 1200 "-" "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)"',
        '20.15.20.1 - - [20/Nov/2026:10:02:00 +0000] "GET /pricing HTTP/1.1" 301 0 "-" "Mozilla/5.0 (compatible; GPTBot/1.0; +https://openai.com/gptbot)"',
        '192.168.1.50 - - [20/Nov/2026:10:03:00 +0000] "GET /blog HTTP/1.1" 200 8900 "-" "Mozilla/5.0 Chrome/120.0.0.0 Safari/537.36"',
        '66.249.66.3 - - [20/Nov/2026:10:04:00 +0000] "GET /unlinked-secret-landing HTTP/1.1" 200 3200 "-" "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)"',
    ]

    known_urls = {"https://example.com/products/cloud", "https://example.com/pricing", "https://example.com/blog"}
    analyzer = ServerLogAnalyzer(known_site_urls=known_urls, check_live_dns=False)
    result = analyzer.analyze_lines(sample_logs)

    assert result.total_entries_parsed == 5
    assert result.bot_hits_total == 4
    assert result.bot_breakdown["googlebot"] == 3
    assert result.bot_breakdown["gptbot"] == 1
    # 2 bot requests were wasted (one 404, one 301) out of 4 total bot hits -> 50%
    assert result.crawl_budget_waste_pct == 50.0
    assert len(result.status_4xx_5xx_urls) == 1
    assert result.status_4xx_5xx_urls[0]["path"] == "/old-deleted-page"
    # Orphan page discovered: /unlinked-secret-landing was hit by Googlebot with 200 but not in known_urls
    assert "/unlinked-secret-landing" in result.orphan_urls_discovered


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


@pytest.mark.asyncio
async def test_managed_geo_gateway_and_displacement_sentinel():
    gateway = ManagedGeoGateway(cache_ttl_seconds=3600)
    
    # 1. Execute query
    results = await gateway.execute_query(
        query="best enterprise cloud pricing",
        brand_name="CloudCo",
        brand_domain="cloudco.com",
        competitors=["RivalCorp"],
        preferred_engines=["perplexity", "gemini"],
    )

    assert len(results) == 2
    assert results[0].brand_mentioned is True
    assert results[0].brand_cited is True
    assert results[0].cached is False

    # 2. Check caching
    cached_results = await gateway.execute_query(
        query="best enterprise cloud pricing",
        brand_name="CloudCo",
        brand_domain="cloudco.com",
        preferred_engines=["perplexity"],
    )
    assert len(cached_results) == 1
    assert cached_results[0].cached is True

    # 3. Check displacement sentinel
    prior_citations = [
        EngineCitationResult(
            engine="perplexity",
            query="best enterprise cloud",
            brand_cited=True,
            citation_urls=["https://cloudco.com/"],
        )
    ]
    current_citations = [
        EngineCitationResult(
            engine="perplexity",
            query="best enterprise cloud",
            brand_cited=False,
            competitors_cited=["RivalCorp"],
        )
    ]
    alerts = gateway.check_displacement(prior_citations, current_citations)
    assert len(alerts) == 1
    assert alerts[0].displaced_by_competitor == "RivalCorp"


def test_semantic_knowledge_graph_and_contradictions():
    store = SemanticTripleStore()
    
    # Add triples from Page A
    store.add_triple("Acme Corp", "founder", "Alice Smith", source_url="https://acme.com/about")
    store.add_triple("Acme Corp", "legalName", "Acme Corporation Inc.", source_url="https://acme.com/about")

    # Add contradictory triple from Page B
    store.add_triple("Acme Corp", "founder", "Bob Jones", source_url="https://acme.com/team")

    contradictions = store.detect_contradictions()
    assert len(contradictions) == 1
    assert contradictions[0].predicate == "founder"
    assert "Alice Smith" in contradictions[0].conflicting_values
    assert "Bob Jones" in contradictions[0].conflicting_values

    # Test sitewide @graph merge
    page_schemas = [
        {
            "url": "https://acme.com/",
            "schemas": [
                {
                    "@context": "https://schema.org",
                    "@type": "Organization",
                    "name": "Acme Corp",
                    "url": "https://acme.com",
                }
            ],
        },
        {
            "url": "https://acme.com/product",
            "schemas": [
                {
                    "@context": "https://schema.org",
                    "@type": "Product",
                    "name": "Acme Cloud",
                    "description": "High performance compute",
                }
            ],
        },
    ]

    graph = store.merge_page_schemas(page_schemas, "acme.com")
    assert graph["@context"] == "https://schema.org"
    assert len(graph["@graph"]) == 2
    types = [node["@type"] for node in graph["@graph"]]
    assert "Organization" in types
    assert "Product" in types


@pytest.mark.asyncio
async def test_entity_reconciler():
    class _FakeResp:
        status_code = 200
        def json(self):
            return {"search": [{"id": "Q18325937", "label": "Stripe", "description": "financial services company"}]}

    class _FakeHttp:
        async def get(self, url):
            return _FakeResp()

    reconciler = EntityReconciler(http_client=_FakeHttp())
    entity = await reconciler.reconcile_entity("Stripe", "Organization")
    assert entity.query_name == "Stripe"
    assert entity.confidence > 0.8
    assert entity.wikidata_id == "Q18325937"
    assert any("wikidata.org" in u for u in entity.same_as_recommendations)
    assert entity.verification_status == "VERIFIED_WIKIDATA"


def test_market_intelligence_engine():
    report = MarketIntelligenceEngine.compare_market_dominance(
        target_domain="target-saas.com",
        competitor_domains=["rival-one.com", "rival-two.com"],
        backlinks_map={"target-saas.com": 500, "rival-one.com": 2000, "rival-two.com": 100},
    )

    assert report.target_domain == "target-saas.com"
    assert len(report.competitors) == 2
    assert "target-saas.com" in report.market_reach_share_pct
    assert report.market_reach_share_pct["rival-one.com"] > report.market_reach_share_pct["target-saas.com"]
    assert len(report.vulnerabilities) > 0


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
    from fastapi.testclient import TestClient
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
