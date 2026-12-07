"""Audit uses real Search Console questions and stored AI-surface checks; missing sources say 'not connected'."""
from __future__ import annotations

import asyncio
import json

from app.domain.models import PageEvidence

B = "https://acme.example"


def _pages():
    return [PageEvidence(url=B, title="Acme", h1=["Acme"], body_text="Acme Networks builds data pipelines for retailers."),
            PageEvidence(url=B + "/services/data", title="Data", h1=["Data"],
                         body_text="Acme Networks builds data pipelines and dashboards for retailers. Projects start at $5,000.")]


class Router:
    async def generate_structured(self, **kw):
        sch, c = kw["output_schema_desc"], kw["task_contract"]
        if '"checks"' in sch:
            items = json.loads(c.split("ITEMS: ", 1)[1].split("\nPAGE TEXT:", 1)[0])
            return {"checks": [{"id": i["id"], "answers_the_question": True, "complete_for_buyer": True, "quote_says_it": True} for i in items]}
        if '"evaluations"' in sch:
            qs = json.loads(c.split("QUESTIONS (with candidate urls): ", 1)[1].split("\nCANDIDATE PAGE DIGESTS:", 1)[0])
            return {"evaluations": [{"question": q["question"], "best_url": B + "/services/data", "answer_quote": "Projects start at $5,000.",
                                     "directness": "direct", "completeness": "complete", "evidence": "supported"} for q in qs]}
        if '"questions"' in sch:
            assert "how much does a data pipeline cost" in c  # the model is told which real searches are included
            return {"questions": [{"question": "What does Acme build for retailers?", "intent": "informational"}]}
        return {}


def _aeo(search_console, surfaces=None):
    from app.orchestration.geo_aeo_intelligence import build_geo_aeo_intelligence

    return asyncio.run(build_geo_aeo_intelligence(model_router=Router(), pages=_pages(), website_url=B, brief={"name": "Acme Networks"},
                                                  run_geo=False, search_console=search_console, ai_search_surfaces=surfaces))


def test_search_console_queries_become_labelled_questions():
    gsc = {"status": "MEASURED", "queries_available": 40, "questions": [
        {"question": "how much does a data pipeline cost", "impressions": 120, "clicks": 4, "question_form": True}]}
    out = _aeo(gsc, {"surfaces": {"Bing Copilot": {"status": "NOT_AVAILABLE", "reason": "x"}}})
    aeo = out["aeo"]
    real = [e for e in aeo["evaluations"] if e["source"] == "search console"]
    assert [e["question"] for e in real] == ["how much does a data pipeline cost"]
    assert aeo["question_sources"]["Search Console (real searches)"] == 1
    assert aeo["search_console"]["status"] == "MEASURED" and aeo["search_console"]["queries_available"] == 40
    assert out["ai_search_surfaces"]["surfaces"]["Bing Copilot"]["status"] == "NOT_AVAILABLE"


def test_without_search_console_it_says_not_connected():
    class R(Router):
        async def generate_structured(self, **kw):
            if '"questions"' in kw["output_schema_desc"]:
                return {"questions": [{"question": "What does Acme build for retailers?", "intent": "informational"}]}
            return await super().generate_structured(**kw)
    from app.orchestration.geo_aeo_intelligence import build_geo_aeo_intelligence

    aeo = asyncio.run(build_geo_aeo_intelligence(model_router=R(), pages=_pages(), website_url=B, brief={"name": "Acme Networks"},
                                                 run_geo=False, search_console={"status": "NOT_CONNECTED", "reason": "Connect it.", "questions": []}))["aeo"]
    assert aeo["question_sources"]["Search Console (real searches)"] == "not connected"
    assert aeo["search_console"] == {"status": "NOT_CONNECTED", "reason": "Connect it.", "questions_used": 0, "queries_available": None}


def test_search_console_questions_module(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKSPACE_REGISTRY_DB", str(tmp_path / "p.db"))
    from app.orchestration import search_demand
    from app.workspace import search_performance
    from app.workspace.store import get_registry

    assert search_demand.search_console_questions("org_sd", "acme.io")["status"] == "NOT_CONFIGURED"
    get_registry().create_project("org_sd", primary_domain="acme.io")
    rows = [{"query": "acme", "impressions": 900}, {"query": "how to build a data pipeline", "impressions": 50},
            {"query": "data pipeline consultants london", "impressions": 300}, {"query": "crm", "impressions": 1000}]
    monkeypatch.setattr(search_performance, "build", lambda org, p, period_days=28: {
        "sources": {"google_search_console": {"status": "MEASURED"}}, "queries": {"rows": rows}})
    out = search_demand.search_console_questions("org_sd", "acme.io")
    assert out["status"] == "MEASURED"
    assert [q["question"] for q in out["questions"]] == ["how to build a data pipeline", "data pipeline consultants london"]
    monkeypatch.setattr(search_performance, "build", lambda org, p, period_days=28: {
        "sources": {"google_search_console": {"status": "NOT_CONNECTED", "reason": "Connect GSC."}}, "queries": {"rows": []}})
    assert search_demand.search_console_questions("org_sd", "acme.io") == {"status": "NOT_CONNECTED", "reason": "Connect GSC.", "questions": []}


def test_ai_surfaces_module(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKSPACE_REGISTRY_DB", str(tmp_path / "p.db"))
    from app.orchestration import search_demand
    from app.research import ai_search
    from app.workspace.store import get_registry

    none = search_demand.ai_search_surfaces("org_s2", "acme.io")["surfaces"]
    assert none["Google AI Overviews"]["status"] == "NOT_CONNECTED" and none["Bing Copilot"]["status"] == "NOT_AVAILABLE"
    get_registry().create_project("org_s2", primary_domain="acme.io")
    monkeypatch.setattr(ai_search, "report", lambda org, p, days=30: {
        "status": "OBSERVED",
        "ai_overviews": {"summary": {"checked": 10, "with_ai_overview": 4, "cited": 1, "presence_rate": 40.0, "citation_rate": 25.0},
                         "top_cited_domains": [{"domain": "g2.com", "answers": 3}]},
        "ai_mode": {"summary": {"checked": 0}}})
    s = search_demand.ai_search_surfaces("org_s2", "acme.io")["surfaces"]
    assert s["Google AI Overviews"]["status"] == "MEASURED" and s["Google AI Overviews"]["citation_rate_pct"] == 25.0
    assert s["Google AI Mode"]["status"] == "NOT_CONNECTED"


def test_pdf_block_shows_measured_and_not_connected():
    from app.reports.books.render import ai_surfaces_block

    html = ai_surfaces_block({"ai_search_surfaces": {"source": "Project tracking", "surfaces": {
        "Google AI Overviews": {"status": "MEASURED", "checked": 10, "shown": 4, "presence_rate_pct": 40.0, "cited": 1,
                                "citation_rate_pct": 25.0, "top_cited_domains": [{"domain": "g2.com"}]},
        "Google AI Mode": {"status": "NOT_CONNECTED", "reason": "Run an AI Mode check."},
        "Bing Copilot": {"status": "NOT_AVAILABLE", "reason": "No data source yet."}}}})
    assert "Measured" in html and "Not connected" in html and "Not available" in html
    assert "10 keyword(s) checked" in html and "g2.com" in html and "Run an AI Mode check." in html
    assert ai_surfaces_block({}) == ""
