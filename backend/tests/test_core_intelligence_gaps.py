"""Tests for Core Intelligence gap closures (SEO, GEO, AEO, CRO, AI Traffic, Tenancy)."""
from __future__ import annotations

import os
import tempfile

from app.analytics.ai_referral_engine import classify_channel
from app.aeo.semantic_quality import SemanticQuestionClusterer
from app.geo.adapters.registry import build_adapter_with_secret
from app.geo.crawler_logs import KNOWN_AI_BOTS
from app.geo.pipeline_store import GeoPipelineStore, GeoQueryRecord
from app.research import domain_overview, on_page_checker, shopping, strategy
from app.workspace import brand_facts, narrative_drivers, prompts
from app.workspace.ai_crawlers import AI_BOTS
from app.workspace import store as workspace_store
from app.workspace.store import ProjectRegistry


def _temp_registry(tmp: str) -> ProjectRegistry:
    reg = ProjectRegistry(db_path=os.path.join(tmp, "projects.db"))
    workspace_store._registry = reg
    return reg


def test_geo_pipeline_store_org_isolation():
    with tempfile.TemporaryDirectory() as tmp:
        store = GeoPipelineStore(db_path=os.path.join(tmp, "geo.db"))
        store.save_snapshot(
            snapshot_id="snap_a",
            domain="acme.com",
            brand_name="Acme",
            industry="SaaS",
            overall_score=72,
            engine_scores={"openai": 72.0},
            critical_blindspots=[],
            query_results=[
                GeoQueryRecord(
                    query_id="q1", buyer_query="best crm", commercial_intent="commercial",
                    engine_id="openai", engine_name="OpenAI", raw_response_text="Acme is strong",
                    was_mentioned=True, was_cited=False,
                )
            ],
            engines_measured_count=1,
            org_id="org_a",
        )
        assert len(store.get_domain_history("acme.com", org_id="org_a")) == 1
        assert len(store.get_domain_history("acme.com", org_id="org_b")) == 0
        assert store.get_snapshot_detail("snap_a", org_id="org_a") is not None
        assert store.get_snapshot_detail("snap_a", org_id="org_b") is None
        assert len(store.list_tracked_domains(org_id="org_b")) == 0


def test_google_ai_overview_adapter_registered():
    adapter = build_adapter_with_secret("google_ai_overview", api_key="user", endpoint_url="pass")
    assert adapter is not None
    assert adapter.engine_id == "google_ai_overview"
    assert adapter.is_configured() is True


def test_crawler_log_bots_consolidated():
    assert len(KNOWN_AI_BOTS) == len(AI_BOTS)
    assert "OAI-SearchBot" in KNOWN_AI_BOTS
    assert "Claude-SearchBot" in KNOWN_AI_BOTS


def test_on_page_signal_extraction():
    html = """
    <html>
      <head>
        <title>Enterprise SEO Platform Guide for Agencies</title>
        <meta name="description" content="Complete enterprise SEO platform guide covering technical audits, AI visibility, and verified growth execution for modern teams." />
        <link rel="canonical" href="https://example.com/enterprise-seo-platform" />
        <script type="application/ld+json">{"@type": "Article", "headline": "Enterprise SEO"}</script>
      </head>
      <body>
        <h1>Enterprise SEO Platform</h1>
        <p>Our enterprise seo platform helps teams automate audits and track AI visibility across engines.</p>
        <img src="/hero.png" alt="Dashboard" />
      </body>
    </html>
    """
    sig = on_page_checker._extract_page_signals(html, "https://example.com/enterprise-seo-platform", "enterprise seo platform")
    assert sig["keyword_in_title"] is True
    assert sig["keyword_in_h1"] is True
    assert sig["keyword_in_url"] is True
    assert sig["images_missing_alt"] == 0
    assert "Article" in sig["schema_types"]


def test_strategy_persistence_and_prompts_and_brand_facts():
    with tempfile.TemporaryDirectory() as tmp:
        reg = _temp_registry(tmp)
        proj = reg.create_project("org_1", name="Acme", primary_domain="acme.com")
        pid = proj["project_id"]

        plan = strategy.build([{"keyword": "enterprise seo tool", "search_volume": 1200, "keyword_difficulty": 45}])
        saved = strategy.save_strategy("org_1", pid, "Q4 Plan", plan, "u1")
        assert saved["strategy_id"].startswith("strat_")
        listed = strategy.list_strategies("org_1", pid)
        assert len(listed) == 1 and listed[0]["name"] == "Q4 Plan"

        p = prompts.add_prompt("org_1", pid, "What is the best enterprise SEO platform?", category="commercial")
        assert len(prompts.list_prompts("org_1", pid)) == 1
        assert prompts.delete_prompt("org_1", pid, p["prompt_id"]) is True
        assert len(prompts.list_prompts("org_1", pid)) == 0

        f = brand_facts.upsert_fact(
            "org_1", pid, category="pricing", subject="Starter Plan",
            claim="Starter plan costs $49/mo", expected_value="$49/mo",
            disallowed_values="$99/mo, free forever", user_id="u1",
        )
        assert f["version"] == 1
        v = brand_facts.verify_answers_against_facts(
            "org_1", pid,
            [{"engine_name": "Perplexity", "prompt_text": "Starter Plan pricing?", "raw_content": "Acme Starter Plan is $99/mo."}],
        )
        assert v["summary"]["contradicted"] == 1


def test_narrative_drivers_and_ai_shopping():
    answers = [
        {
            "engine_name": "Perplexity",
            "prompt_text": "Best SEO tools?",
            "raw_content": "Acme stands out for accurate evidence and fast enterprise pricing at $49/mo.",
            "cited_urls": ["https://reviewsite.com/acme"],
        },
        {
            "engine_name": "ChatGPT",
            "prompt_text": "Acme drawbacks?",
            "raw_content": "Acme has a steep learning curve and can feel complex for beginners.",
            "cited_urls": ["https://forum.example.com/acme"],
        },
    ]
    nd = narrative_drivers.extract_narrative_drivers(["acme"], answers)
    assert nd["status"] == "MEASURED"
    assert len(nd["positive_drivers"]) >= 1
    assert len(nd["negative_drivers"]) >= 1
    assert nd["themes"][0]["evidence"][0]["cited_urls"]

    shop = shopping.ai_shopping_mentions(["acme"], ["semrush"], answers)
    assert shop["brand_shortlist_rate_pct"] == 100.0
    assert any("$49" in pm["price_text"] for pm in shop["price_mentions"])


def test_channel_taxonomy_and_aeo_clusterer():
    assert classify_channel(ai_platform="Perplexity") == "AI Search"
    assert classify_channel(utm_medium="cpc") == "Paid Search"
    assert classify_channel(http_referrer="https://www.google.com/") == "Organic Search"
    assert classify_channel(http_referrer="https://www.linkedin.com/feed") == "Organic Social"
    assert classify_channel(utm_medium="email") == "Email"
    assert classify_channel() == "Direct"

    res = SemanticQuestionClusterer.cluster(
        [
            {"question": "What is GEO?", "embedding": [1.0, 0.0, 0.0]},
            {"question": "Explain Generative Engine Optimization", "embedding": [0.99, 0.05, 0.0]},
        ],
        auto_embed=False,
    )
    assert res["method"] == "SUPPLIED_EMBEDDINGS_COSINE"
    assert res["cluster_count"] == 1


def test_domain_overview_not_connected_honest():
    with tempfile.TemporaryDirectory() as tmp:
        _temp_registry(tmp)
        out = domain_overview.domain_overview("org_unconnected_test", "example.com", {"location_code": 2840, "language_code": "en"})
        assert out["meta"]["status"] in ("NOT_CONNECTED", "ESTIMATED", "FAILED")
