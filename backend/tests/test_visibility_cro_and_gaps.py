"""Live visibility labeling, CRO analytics shape, and unmeasured competitor gaps."""
from app.agents.runtime.registry import get_agent_definition
from app.agents.runtime.specialist import SpecialistAgent
from app.cognition.blackboard import CognitiveBlackboard
from app.domain.models import PageEvidence
from app.integrations.google_report import map_analytics
from app.intelligence.geo.buyer_surfaces import surfaces_not_queried
from app.intelligence.search_demand import build_search_demand


def test_buyer_surfaces_stay_unqueried_for_model_apis():
    missing = surfaces_not_queried(["ChatGPT", "Perplexity", "Gemini"])
    assert missing == ["Google AI Overviews", "Google AI Mode", "Bing Copilot"]
    assert "Google AI Overviews" not in surfaces_not_queried(["Google AI Overviews", "ChatGPT"])
    assert "Bing Copilot" not in surfaces_not_queried(["Copilot"])


def test_search_demand_is_blank_without_provider_rows():
    demand = build_search_demand({"state": "NOT_CONNECTED"})
    assert demand["status"] == "NOT_CONNECTED"
    assert demand["queries"] == []
    assert "skipped" in demand["note"]


def test_search_demand_keeps_measured_search_console_rows():
    demand = build_search_demand({
        "state": "MEASURED",
        "queries": [{"query": "widget repair", "page": "/repair", "clicks": 4, "position": 6}],
    })
    assert demand["status"] == "MEASURED"
    assert demand["sources"] == ["google_search_console"]
    assert demand["queries"][0]["source"] == "google_search_console"
    assert demand["queries"][0]["query"] == "widget repair"
    row = demand["keywords"][0]
    assert row["keyword"] == "widget repair"
    assert row["position"] == 6
    assert row["search_volume"] is None
    assert row["difficulty"] is None
    assert row["cpc"] is None


def test_search_demand_merges_volume_onto_search_console_queries():
    demand = build_search_demand(
        {
            "state": "MEASURED",
            "queries": [{
                "query": "sonic toothbrush",
                "page": "/products/toothbrush",
                "clicks": 12,
                "impressions": 400,
                "position": 4.2,
            }],
        },
        dataforseo_keywords=[{
            "keyword": "sonic toothbrush",
            "search_volume": 2400,
            "cpc_usd": 1.25,
            "keyword_difficulty": 33,
        }],
    )
    assert demand["status"] == "MEASURED"
    assert demand["sources"] == ["google_search_console", "dataforseo"]
    row = demand["keywords"][0]
    assert row["search_volume"] == 2400
    assert row["difficulty"] == 33
    assert row["cpc"] == 1.25
    assert row["impressions"] == 400
    assert row["position"] == 4.2
    assert "google_search_console" in row["source"]
    assert "dataforseo" in row["source"]


def test_search_demand_connected_with_no_rows_is_not_unconnected():
    demand = build_search_demand({"state": "NO_DATA"})
    assert demand["status"] == "NO_DATA"
    assert demand["keywords"] == []
    assert demand["queries"] == []
    assert "not estimated" in demand["note"]


def test_sealed_demand_uses_late_search_console_rows():
    from types import SimpleNamespace
    from app.seo.search_demand import seal_search_demand

    blackboard = SimpleNamespace(blackboard_state={
        "search_demand": {
            "status": "NOT_CONNECTED",
            "queries": [],
            "serp_rows": [],
            "keyword_metrics": [{"keyword": "widget repair", "search_volume": 90, "cpc_usd": 2.5}],
            "seed_keywords": ["Widgets"],
            "on_page_topic_clusters": [],
        }
    })
    sealed = seal_search_demand(
        blackboard,
        {"search_console": {"state": "MEASURED", "queries": [
            {"query": "widget repair", "page": "/repair", "clicks": 4, "impressions": 20, "position": 6},
        ]}},
        tier_locked=False,
    )
    assert sealed["status"] == "MEASURED"
    assert sealed["keywords"][0]["search_volume"] == 90
    assert sealed["keywords"][0]["position"] == 6
    assert sealed["keywords"][0]["difficulty"] is None
    assert blackboard.blackboard_state["search_demand"]["status"] == "MEASURED"

    locked = seal_search_demand(
        blackboard,
        {"search_console": {"state": "MEASURED", "queries": [{"query": "widget repair", "clicks": 4}]}},
        tier_locked=True,
    )
    assert locked["status"] == "LOCKED_BY_TIER"
    assert locked["keywords"] == []


def test_report_without_search_demand_still_reads_stored_gsc_queries():
    from app.seo.reporting.enterprise_pdf_engine import EnterprisePdfEngine
    from app.seo.reporting.seo_book_renderer import _build_chapter_empirical_table
    from app.seo.reporting.seo_chapter_registry import ChapterDefinition
    from app.seo.search_demand import demand_from_report

    report = {
        "domain": "example.com",
        "google_performance": {
            "search_console": {
                "state": "MEASURED",
                "queries": [{"query": "widget repair", "page": "/repair", "clicks": 4, "impressions": 20, "position": 6}],
            }
        },
    }
    demand = demand_from_report(report)
    assert demand["status"] == "MEASURED"
    assert demand["keywords"][0]["keyword"] == "widget repair"
    assert demand["keywords"][0]["search_volume"] is None

    table = _build_chapter_empirical_table(
        "sec-keyword-intent",
        report,
        [{"url": "https://example.com/", "title": "Home", "h1": ["Home"]}],
        [],
    )
    assert table["rows"][0][0] == "widget repair"
    assert "Unmeasured" in table["rows"][0]
    assert "Home" not in table["rows"][0][0]

    chapter = ChapterDefinition(
        number=50,
        id="ch_50",
        part="PART_E",
        part_title="Part E — Search Performance",
        title="Keyword Intelligence & Demand",
        description="Keyword volumes, commercial queries, and opportunities.",
        required_connector="keyword_serp_provider",
    )
    ctx = {
        "connectors": [],
        "scorecard": {},
        "findings": [],
        "tasks": [],
        "coverage": {"urls_crawled": 1, "urls_discovered": 1, "sampling_status": "SAMPLED_AUDIT"},
        "domain": "example.com",
        "legacy": {"google_performance": report["google_performance"]},
    }
    anatomy = EnterprisePdfEngine()._build_chapter_anatomy(chapter, ctx)
    assert anatomy.health_overview["status"] == "MEASURED"
    assert "widget repair" in anatomy.what_was_observed
    assert "DATA_UNAVAILABLE" not in anatomy.what_was_observed
    html = EnterprisePdfEngine()._demand_rows_html(ctx["legacy"])
    assert "widget repair" in html
    assert "Unmeasured" in html

    disconnected = EnterprisePdfEngine()._build_chapter_anatomy(chapter, {**ctx, "legacy": {}})
    assert disconnected.health_overview["status"] == "DATA_UNAVAILABLE"


def test_ga4_landing_pages_and_key_events_are_passed_through():
    channel = map_analytics({
        "state": "PAYLOAD",
        "property_id": "123",
        "payload": {
            "dimensionHeaders": [{"name": "pagePath"}],
            "metricHeaders": [{"name": "sessions"}, {"name": "conversions"}],
            "rows": [
                {"dimensionValues": [{"value": "/"}], "metricValues": [{"value": "10"}, {"value": "2"}]},
                {"dimensionValues": [{"value": "/pricing"}], "metricValues": [{"value": "4"}, {"value": "1"}]},
            ],
        },
    })
    assert channel["state"] == "MEASURED"
    assert channel["sessions"] == 14
    assert channel["key_events"] == 3
    assert channel["landing_pages"][0]["page"] == "/"
    assert channel["landing_pages"][1]["key_events"] == 1


def test_duplicate_headings_are_not_called_keyword_cannibalization():
    definition = get_agent_definition("content.cannibalization.v3")
    agent = SpecialistAgent(definition, model_router=None)
    blackboard = CognitiveBlackboard(run_id="gap", website_url="https://example.com")
    blackboard.pages = [
        PageEvidence(url="https://example.com/a", title="Same", h1=["Same offer"]),
        PageEvidence(url="https://example.com/b", title="Same", h1=["Same offer"]),
    ]
    result = agent._deterministic_audit(blackboard, [])
    statements = []
    for claim in blackboard.claim_registry.get_all():
        statements.append(getattr(claim, "statement", "") or "")
    text = " ".join(statements).lower()
    assert "keyword cannibalization" not in text
    assert "potential topical overlap" in text
    assert result["observations"]["query_level_cannibalization"] == "NOT_MEASURED"
    assert result["observations"]["query_level_status"] == "NOT_CONNECTED"
