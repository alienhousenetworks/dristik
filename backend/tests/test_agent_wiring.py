"""
Agent wiring: live-data GEO/AEO specialists run after the live AI-visibility stage and see its
data; the eight specialised SEO agents decide applicability from the crawl; GA4-based
attribution agents read the real connection state.
"""
import asyncio
import inspect
from types import SimpleNamespace
from typing import Any, Dict, List

import pytest

from app.domain.enums import Severity
from app.orchestration.agent_pool import LIVE_DATA_AGENTS, AgentPool
from app.orchestration.runtime.registry import SPECIALIST_AGENTS_V3
from app.orchestration.runtime.specialized_checks import (
    live_visibility_summary,
    run_live_data_check,
    run_specialized_check,
)


def _collector():
    claims: List[str] = []

    def add(statement, severity, recommendation, refs=None, why_it_matters=None, validation_criteria=None):
        claims.append(statement)
    return claims, add


def _page(url, **kw):
    base = dict(url=url, schema_types=[], raw_schema=[], structured_data=[], page_type="general", internal_links=[],
                external_links=[], meta_tags={}, nap_data=None, title="T", thin_content=False, redirect_chain=[],
                final_url=None)
    base.update(kw)
    return SimpleNamespace(**base)


# ---------------------------------------------------------------- pipeline order

def test_live_data_agents_are_registered_and_have_no_dependents():
    assert LIVE_DATA_AGENTS <= set(SPECIALIST_AGENTS_V3)
    for aid, d in SPECIALIST_AGENTS_V3.items():
        if aid not in LIVE_DATA_AGENTS:
            assert not LIVE_DATA_AGENTS.intersection(d.dependencies or []), f"{aid} depends on a pass-2 agent"


def test_orchestrator_runs_live_agents_after_the_live_visibility_stage():
    from app.orchestration import orchestrator as orch
    src = inspect.getsource(orch)
    pass1 = src.index("exclude=LIVE_DATA_AGENTS")
    monitor = src.index('set_active_stage("ai_visibility_monitor"')
    handoff = src.index("blackboard.ai_visibility_scorecard = ai_visibility_scorecard")
    pass2 = src.index("only=LIVE_DATA_AGENTS")
    assert pass1 < monitor < handoff < pass2


@pytest.mark.asyncio
async def test_two_passes_run_every_agent_once_and_pass_two_sees_the_live_data(monkeypatch):
    from app.orchestration.cognition.blackboard import CognitiveBlackboard

    pool = AgentPool(model_router=None)
    board = CognitiveBlackboard(run_id="r1", website_url="https://acme.io")
    ran: List[str] = []
    saw_card: Dict[str, bool] = {}

    async def fake_run_one(aid, bb):
        ran.append(aid)
        saw_card[aid] = getattr(bb, "ai_visibility_scorecard", None) is not None
        mode = "NOT_APPLICABLE" if aid == "seo.specialized.news.v3" else "OBSERVED"
        return {"agent_id": aid, "status": "completed", "mode": mode, "claims": []}

    monkeypatch.setattr(pool, "_run_one", fake_run_one)
    first = await pool.execute_all(board, exclude=LIVE_DATA_AGENTS)
    assert not LIVE_DATA_AGENTS.intersection(ran)
    board.ai_visibility_scorecard = SimpleNamespace(status="MEASURED")
    final = await pool.execute_all(board, only=LIVE_DATA_AGENTS)

    assert sorted(ran) == sorted(SPECIALIST_AGENTS_V3)          # every agent exactly once
    assert all(saw_card[a] for a in LIVE_DATA_AGENTS)            # pass 2 saw the handed-over data
    assert not any(saw_card[a] for a in SPECIALIST_AGENTS_V3 if a not in LIVE_DATA_AGENTS)
    assert first["agents_ran"] == len(SPECIALIST_AGENTS_V3) - len(LIVE_DATA_AGENTS)
    assert final["agents_ran"] == len(SPECIALIST_AGENTS_V3)      # cumulative across passes
    assert final["not_applicable"] == 1 and final["completed"] == len(SPECIALIST_AGENTS_V3) - 1
    assert board.blackboard_state["execution_coverage"]["not_applicable_reasons"]


# ---------------------------------------------------------------- specialised agents

def _run(aid, pages, board=None):
    obs: Dict[str, Any] = {}
    claims, add = _collector()
    run_specialized_check(aid, pages, board or SimpleNamespace(blackboard_state={}), obs, add, Severity)
    return obs, claims


def test_ecommerce_runs_for_shops_and_measures_product_schema():
    pages = [_page("https://shop.io/products/a", page_type="product"),
             _page("https://shop.io/products/b", schema_types=["Product"],
                   raw_schema=[{"@type": "Product", "offers": {"price": "9", "priceCurrency": "USD"}}])]
    obs, claims = _run("seo.specialized.ecommerce.v3", pages)
    assert obs["measurement_state"] == "measured" and obs["product_pages"] == 2
    assert any("no Product schema" in c for c in claims) and any("price and availability" in c for c in claims)
    obs, _ = _run("seo.specialized.ecommerce.v3", [_page("https://a.io/about")])
    assert obs["measurement_state"] == "not_applicable" and obs["unmeasured_reason"] == "no_product_or_shop_pages"


def test_local_runs_when_the_site_publishes_an_address():
    pages = [_page("https://a.io/contact", nap_data={"phone_numbers": ["+1 555 010 0001"], "addresses": ["1 Main St, Springfield"]})]
    obs, claims = _run("seo.specialized.local.v3", pages)
    assert obs["measurement_state"] == "measured" and any("LocalBusiness" in c for c in claims)
    obs, _ = _run("seo.specialized.local.v3", [_page("https://a.io/")])
    assert obs["unmeasured_reason"] == "no_local_business_signals"


def test_news_app_programmatic_policy_and_governance():
    arts = [_page(f"https://a.io/blog/post-{i}") for i in range(3)]
    obs, claims = _run("seo.specialized.news.v3", arts)
    assert obs["measurement_state"] == "measured" and obs["article_pages"] == 3 and claims

    app_page = _page("https://a.io/app", external_links=["https://apps.apple.com/app/id1"])
    obs, claims = _run("seo.specialized.app.v3", [app_page])
    assert obs["measurement_state"] == "measured" and any("smart app banner" in c for c in claims)
    assert _run("seo.specialized.app.v3", [_page("https://a.io/")])[0]["measurement_state"] == "not_applicable"

    prog = [_page(f"https://a.io/locations/city-{i}", thin_content=True, title="Same title") for i in range(25)]
    obs, claims = _run("seo.specialized.programmatic.v3", prog)
    assert obs["measurement_state"] == "measured" and len(claims) == 2
    assert _run("seo.specialized.programmatic.v3", prog[:5])[0]["unmeasured_reason"] == "fewer_than_20_pages"

    redirected = [_page("https://a.io/x", final_url="https://other.example/x")]
    obs, claims = _run("seo.specialized.policy_compliance.v3", redirected)
    assert obs["measurement_state"] == "measured" and any("different domain" in c for c in claims)

    assert _run("seo.specialized.governance.v3", prog)[0]["measurement_state"] == "measured"
    assert _run("seo.specialized.governance.v3", prog[:3])[0]["measurement_state"] == "not_applicable"


def test_forecasting_needs_search_console_data():
    obs, _ = _run("seo.specialized.forecasting.v3", [_page("https://a.io/")])
    assert obs["measurement_state"] == "unmeasured" and obs["unmeasured_reason"] == "search_console_keyword_data_required"
    board = SimpleNamespace(blackboard_state={"search_demand": {"status": "MEASURED", "keywords": [{"query": "invoice app"}]}})
    obs, _ = _run("seo.specialized.forecasting.v3", [_page("https://a.io/")], board)
    assert obs["measurement_state"] == "measured" and obs["keywords_measured"] == 1


# ---------------------------------------------------------------- live-data agents

def _live_board(card=None, dash=None, ga=None, gp=None):
    from app.domain.evidence.store import EvidenceStore
    state: Dict[str, Any] = {}
    if dash is not None:
        state["ai_citation_dashboard"] = dash
    if ga is not None:
        state["ga4_ai_referrals"] = ga
    if gp is not None:
        state["google_performance"] = gp
    return SimpleNamespace(blackboard_state=state, ai_visibility_scorecard=card, commercial_evaluations=[],
                           evidence_store=EvidenceStore("run_test"), website_url="https://acme.io")


def _live(aid, board):
    obs: Dict[str, Any] = {}
    claims, add = _collector()
    run_live_data_check(aid, board, obs, add, Severity)
    return obs, claims


def test_live_agents_get_the_measured_results_and_cite_them():
    card = SimpleNamespace(status="MEASURED", engines_measured=5, engines_requested=6, engines_queried=["a"],
                           surfaces_not_queried=[], queries=24, repeats=3, successful_runs=340, failed_runs=20,
                           mention_rate_pct=22.0, citation_rate_pct=8.0, competitor_visibility_pct=None, entity_accuracy_pct=None,
                           hallucination_rate_pct=None, service_recognition_pct=None, pricing_recognition_pct=None)
    dash = {"is_live": True, "discovery_citation_rate": 5.0, "tracked_queries": [{"primary_competitor_capturing": "g2.com"}]}
    board = _live_board(card, dash)
    obs, claims = _live("aeo.live_benchmark.v3", board)
    assert obs["measurement_state"] == "measured" and obs["engines_measured"] == 5
    assert claims and "22%" in claims[0]
    _, claims = _live("aeo.citation_analysis.v3", board)
    assert "g2.com" in claims[0]
    _, claims = _live("geo.measurement_analyst.v3", board)
    assert "5 of 6" in claims[0]
    obs, claims = _live("geo.citation_gap.v3", board)        # hybrid agent: data, no code claim
    assert obs["measurement_state"] == "measured" and obs["live_ai_visibility"]["tracker"]["discovery_citation_rate"] == 5.0
    assert board.blackboard_state["live_ai_visibility_evidence_id"]  # one shared evidence record


def test_live_agents_report_missing_data_honestly():
    obs, claims = _live("geo.citation_gap.v3", _live_board())
    assert obs["measurement_state"] == "unmeasured" and obs["unmeasured_reason"] == "live_ai_citation_providers_not_configured"
    assert not claims and live_visibility_summary(_live_board()) is None


@pytest.mark.parametrize("ga,reason", [
    ({"state": "NOT_CONNECTED"}, "analytics_connector_not_configured"),
    ({"state": "NOT_AUTHORIZED"}, "analytics_authorization_expired"),
    ({"state": "FETCH_FAILED"}, "analytics_fetch_failed"),
    ({"state": "LOCKED_BY_TIER"}, "analytics_locked_by_tier"),
])
def test_referral_agent_reflects_the_real_ga4_state(ga, reason):
    obs, _ = _live("geo.referral_analyst.v3", _live_board(ga=ga))
    assert obs["measurement_state"] == "unmeasured" and obs["unmeasured_reason"] == reason


def test_referral_and_attribution_agents_use_ga4_and_search_console():
    ga = {"state": "MEASURED", "total_ai_sessions": 42.0, "period_days": 30, "property_id": "p1",
          "assistants": [{"assistant": "ChatGPT", "sessions": 30.0, "key_events": 3.0}, {"assistant": "Perplexity", "sessions": 12.0, "key_events": 1.0}]}
    gp = {"search_console": {"state": "MEASURED", "queries": [{"query": "how to send an invoice"}, {"query": "acme login"}]}}
    obs, claims = _live("geo.referral_analyst.v3", _live_board(ga=ga))
    assert obs["measurement_state"] == "measured" and "42 AI-referral session" in claims[0] and "ChatGPT 30" in claims[0]
    obs, _ = _live("aeo.business_attribution.v3", _live_board(ga={"state": "NOT_CONNECTED"}, gp=gp))
    assert obs["measurement_state"] == "measured" and obs["search_console_question_queries"]["question_queries"] == 1


@pytest.mark.asyncio
async def test_unmeasured_live_agent_makes_no_model_call(monkeypatch):
    from unittest.mock import AsyncMock
    from app.orchestration.cognition.blackboard import CognitiveBlackboard
    from app.orchestration.runtime.specialist import SpecialistAgent

    router = AsyncMock()
    agent = SpecialistAgent(SPECIALIST_AGENTS_V3["geo.citation_gap.v3"], model_router=router)
    board = CognitiveBlackboard(run_id="r2", website_url="https://acme.io")
    monkeypatch.setattr(agent, "_deps_unmet", lambda bb: False)
    res = await agent.run(board)
    assert res["status"] == "unmeasured" and not router.generate_structured.called


# ---------------------------------------------------------------- GA4 loader and step re-runs

@pytest.mark.asyncio
async def test_ga4_loader_states(monkeypatch):
    from app.connectors.google import ai_referrals

    assert (await ai_referrals.load_ai_referrals_for_org(None))["state"] == "NOT_CONNECTED"

    from app.domain.enums import ConnectorType
    import app.connectors.store as store_mod
    integ = SimpleNamespace(provider=ConnectorType.GOOGLE_ANALYTICS_4, integration_id="i1", settings={"property_id": "123"})
    creds = SimpleNamespace(api_key='{"access_token": "tok"}', app_password=None)
    fake_store = SimpleNamespace(list_integrations=lambda org_id: [integ], get_connector=lambda iid: SimpleNamespace(credentials=creds))
    monkeypatch.setattr(store_mod, "connector_store", fake_store)

    async def ok(token, prop, days=30):
        return {"assistants": [], "total_ai_sessions": 0.0, "property_id": prop}
    monkeypatch.setattr(ai_referrals, "fetch_ai_referrals", ok)
    res = await ai_referrals.load_ai_referrals_for_org("org1")
    assert res["state"] == "MEASURED" and res["property_id"] == "123"

    async def denied(token, prop, days=30):
        raise PermissionError("401")
    monkeypatch.setattr(ai_referrals, "fetch_ai_referrals", denied)
    assert (await ai_referrals.load_ai_referrals_for_org("org1"))["state"] == "NOT_AUTHORIZED"


@pytest.mark.asyncio
async def test_step_rerun_hydrates_live_data_from_the_saved_report():
    from app.orchestration.orchestrator import AnalysisOrchestrator
    from app.orchestration.cognition.blackboard import CognitiveBlackboard

    card = SimpleNamespace(status="MEASURED", model_dump=lambda mode=None: {"status": "MEASURED"})
    report = SimpleNamespace(ai_visibility_scorecard=card, ai_citation_dashboard={"is_live": True}, commercial_evaluations=["e1"])
    stub = SimpleNamespace(get_run=lambda aid: SimpleNamespace(report=report))
    board = CognitiveBlackboard(run_id="r3", website_url="https://acme.io")
    await AnalysisOrchestrator._hydrate_live_data(stub, board, {"org_id": "o"}, {"tier_features": SimpleNamespace(enable_ga4_gsc=False)})
    assert board.ai_visibility_scorecard is card
    assert board.blackboard_state["ai_citation_dashboard"] == {"is_live": True}
    assert board.commercial_evaluations == ["e1"]
    assert board.blackboard_state["ga4_ai_referrals"] == {"state": "LOCKED_BY_TIER"}
