"""Plan limits: monitoring plan limits are structured, usage comes from the AI ledger, checks run before any AI call."""
from __future__ import annotations

import asyncio
import uuid

import pytest
from fastapi.testclient import TestClient

from app.domain.commercial import plan_limits


def _org(plan: str = "starter"):
    from app.identity.store import get_store

    st = get_store()
    org = st.create_organization(f"Limits {uuid.uuid4().hex[:6]}", f"limits-{uuid.uuid4().hex[:8]}", plan=plan)
    return org["org_id"]


def _spend(org_id: str, *, feature: str, n: int, usd: float):
    from app.data_platform import ai_ledger

    for _ in range(n):
        with ai_ledger.ai_context(org_id, feature=feature):
            ai_ledger.record(source="test", provider="openai", model="gpt-test", provider_cost_usd=usd)


def test_every_monitoring_plan_has_structured_limits():
    from app.api.routes.platform.payments import MONITORING_PLANS

    keys = {"max_projects", "max_tracked_prompts", "max_engines_per_prompt", "max_checks_per_month", "fastest_cadence",
            "included_audits_per_month", "max_pages_per_audit", "hard_llm_budget_usd_per_month"}
    for p in MONITORING_PLANS:
        assert set(p["limits"]) == keys, p["id"]
        # a plan's AI budget stays below 40% of its price
        assert p["limits"]["hard_llm_budget_usd_per_month"] <= 0.4 * p["price_usd"], p["id"]


def test_account_plan_is_the_fallback_and_a_paid_monitoring_order_wins():
    from app.domain.commercial.payments.store import OrderRecord, get_payment_store

    org = _org("starter")
    assert plan_limits.active_plan(org)["source"] == "account_plan"
    st = get_payment_store()
    oid = f"order_{uuid.uuid4().hex[:10]}"
    st.save_order(OrderRecord(order_id=oid, plan_id="monitoring-growth", plan_name="Intelligence Radar", amount_inr=7999,
                              amount_paise=799900, target_url="https://example.com", org_id=org, status="created"))
    assert plan_limits.active_plan(org)["source"] == "account_plan"  # unpaid orders do not count
    st.mark_order_paid(oid, "pay_x", "sig")
    plan = plan_limits.active_plan(org)
    assert plan["plan_id"] == "monitoring-growth" and plan["limits"]["max_tracked_prompts"] == 100


def test_checks_are_capped_before_any_call_by_allowance_and_budget(monkeypatch):
    org = _org("starter")  # 200 checks, $5 a month
    assert plan_limits.citation_allowance(org, 50)["allowed"] == 50
    _spend(org, feature="ai_visibility", n=190, usd=0.0)
    gate = plan_limits.citation_allowance(org, 50)
    assert gate["allowed"] == 10 and "200 AI checks" in gate["reason"]

    org2 = _org("starter")
    _spend(org2, feature="ai_visibility", n=1, usd=4.95)  # $0.05 of budget left = 2 checks at $0.02
    monkeypatch.setattr(plan_limits, "cost_per_check", lambda: {"usd": 0.02, "basis": "default", "samples": 0})
    gate = plan_limits.citation_allowance(org2, 50)
    assert gate["allowed"] == 2 and "budget" in gate["reason"]
    # audits are paid with credits and do not use the monitoring budget
    org3 = _org("starter")
    _spend(org3, feature="site_audit", n=1, usd=50.0)
    assert plan_limits.citation_allowance(org3, 5)["allowed"] == 5


def test_enforcement_can_be_switched_to_reporting_only(monkeypatch):
    org = _org("starter")
    _spend(org, feature="ai_visibility", n=200, usd=0.0)
    assert plan_limits.citation_allowance(org, 5)["allowed"] == 0
    monkeypatch.setenv("ENFORCE_PLAN_LIMITS", "false")
    assert plan_limits.citation_allowance(org, 5)["allowed"] == 5


def test_runner_stops_before_calling_engines_when_the_month_is_used_up(monkeypatch):
    from app.ai_visibility import runner

    calls = []

    async def fake_execute(*a, **k):
        calls.append(a)
        return {"status": "SUCCESS"}

    monkeypatch.setattr(runner.eng, "execute", fake_execute)
    monkeypatch.setattr(runner, "plan", lambda *a, **k: [{"prompt": {"prompt_id": "p", "priority": "high"}, "engine_key": "chatgpt",
                                                         "location": {}, "last": ""}] * 3)
    monkeypatch.setattr(plan_limits, "citation_allowance", lambda org, n: {"allowed": 0, "reason": "used up"})

    class Reg:
        def get_project(self, org, pid):
            return {"project_id": pid, "status": "ACTIVE"}

    monkeypatch.setattr("app.workspace.store.get_registry", lambda: Reg())
    out = asyncio.run(runner.run_project("org_x", "prj_x"))
    assert out["status"] == "LIMIT_REACHED" and calls == []


def test_engines_per_prompt_follow_the_plan(monkeypatch):
    monkeypatch.setattr(plan_limits, "active_plan", lambda org: {"plan_id": "x", "name": "X", "source": "account_plan",
                                                                 "limits": {**plan_limits.ACCOUNT_LIMITS["starter"]}})
    assert plan_limits.max_engines("org") == 2


def test_tracked_prompt_cap_and_usage_endpoint():
    from app.main import app

    c = TestClient(app)
    email = f"lim_{uuid.uuid4().hex[:8]}@example.com"
    assert c.post("/api/v1/auth/signup", json={"full_name": "Lim Owner", "email": email, "password": "OwnerPass1",
                                               "organization_name": f"Lim {uuid.uuid4().hex[:6]}"}).status_code == 200
    usage = c.get("/api/v1/payments/usage").json()
    assert usage["plan"]["source"] == "account_plan" and usage["enforced"] is True
    assert {m["key"] for m in usage["meters"]} >= {"tracked_prompts", "checks", "llm_budget"}
    me = c.get("/api/v1/auth/me").json()["user"]
    org = me.get("org_id") or me.get("organization_id")
    with pytest.raises(plan_limits.PlanLimitReached):
        plan_limits.check_new_prompts(org, adding=10_000)


def test_unit_cost_report_percentiles():
    from app.data_platform import unit_costs

    org = _org("business")
    for usd in (0.01, 0.02, 0.03, 0.04, 0.10):
        _spend(org, feature="ai_visibility", n=1, usd=usd)
    rep = unit_costs.report(org, days=30)
    row = next(r for r in rep["per_call"] if r["feature"] == "ai_visibility")
    assert row["samples"] == 5 and row["p50_usd"] == 0.03 and row["max_usd"] == 0.1
