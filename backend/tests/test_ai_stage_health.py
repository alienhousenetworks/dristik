"""A report is CERTIFIED only when its AI stages actually ran."""
from __future__ import annotations

from types import SimpleNamespace as NS

from app.verification.ai_stage_health import assess


def _report(**kw):
    base = dict(narrative_mode="ai", telemetry=None, ai_visibility_scorecard=None, quality_gate_results={})
    base.update(kw)
    return NS(**base)


def test_healthy_run_ok():
    cov = {"executed_agents": 40, "claims_generated": 120, "unavailable_agents": 2, "failed_agents": 0}
    sc = NS(successful_runs=90, failed_runs=6)
    assert assess(_report(ai_visibility_scorecard=sc), cov) == {"ok": True, "reasons": [], "unexplained_unavailable": []}


def test_narrative_fallback_partial():
    r = assess(_report(narrative_mode="deterministic_fallback"), {})
    assert not r["ok"] and r["reasons"][0]["stage"] == "AI Executive Narrative"


def test_agents_with_no_claims_partial():
    r = assess(_report(), {"executed_agents": 74, "claims_generated": 0})
    assert not r["ok"] and "produced no claims" in r["reasons"][0]["reason"]


def test_many_unavailable_agents_partial_and_unexplained_listed():
    cov = {"executed_agents": 20, "claims_generated": 30, "unavailable_agents": 8, "failed_agents": 0,
           "unavailable_reasons": {"a1": "unavailable", "a2": "provider_timeout", "a3": ""}}
    r = assess(_report(), cov)
    assert not r["ok"]
    assert r["unexplained_unavailable"] == ["a1", "a3"]


def test_all_live_ai_runs_failed_partial():
    r = assess(_report(ai_visibility_scorecard=NS(successful_runs=0, failed_runs=270)), {})
    assert not r["ok"] and "All 270" in r["reasons"][0]["reason"]


def test_budget_exceeded_partial():
    r = assess(_report(telemetry=NS(budget_exceeded=True)), {})
    assert not r["ok"] and r["reasons"][0]["stage"] == "AI budget"


def test_reads_coverage_from_report_when_not_given():
    rep = _report(quality_gate_results={"execution_coverage": {"executed_agents": 12, "claims_generated": 0}})
    assert assess(rep)["ok"] is False
