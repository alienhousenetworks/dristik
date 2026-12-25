"""Provider gateway budgets, reservations and the usage ledger."""
from __future__ import annotations

import threading
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.connectors import gateway


def _org(credits: int = 0):
    from app.main import app

    c = TestClient(app, base_url="https://testserver")
    r = c.post("/api/v1/auth/signup", json={"full_name": "Budget Owner", "email": f"bud_{uuid.uuid4().hex[:10]}@example.com",
                                            "password": "OwnerPass1", "organization_name": f"Bud {uuid.uuid4().hex[:6]}"})
    assert r.status_code == 200, r.text
    user = r.json().get("user") or {}
    org = user.get("org_id") or user["organization"]["org_id"]
    from app.identity.store import get_store

    store = get_store()
    bal = store.get_credit_balance(org)
    if bal:
        store.debit_credits(org, bal, reference_id=f"drain_{org}", audit_tier="test", pages_count=1)
    if credits:
        store.add_credits(org, credits, entry_type="GRANT", note="test")
    return c, org, store


def test_block_budget_refuses_and_warn_budget_flags():
    _, org, _ = _org()
    gateway.set_budget(org, provider="dataforseo", period="day", limit_calls=2)
    gateway.charge(org, "dataforseo", "/v3/a", gateway.BYOK)
    gateway.charge(org, "dataforseo", "/v3/a", gateway.BYOK)
    with pytest.raises(gateway.BudgetExceeded) as err:
        gateway.charge(org, "dataforseo", "/v3/a", gateway.BYOK)
    assert err.value.metric == "calls" and err.value.limit == 2
    # Another provider is not limited by a dataforseo budget.
    gateway.charge(org, "openai", "chat", gateway.BYOK)

    gateway.set_budget(org, provider="*", period="month", limit_calls=4, enforcement="warn", warn_at_pct=50)
    res = gateway.reserve(org, "openai", "chat", gateway.BYOK)
    assert res["warnings"] and res["warnings"][0]["metric"] == "calls"
    gateway.settle(res)
    status = {(b["provider"], b["period"]): b for b in gateway.budget_status(org)}
    assert status[("dataforseo", "day")]["metrics"][0]["state"] == "EXCEEDED"
    statuses = {i["status"] for i in gateway.usage_summary(org)["items"]}
    assert "BLOCKED_BUDGET" in statuses


def test_reservation_holds_budget_and_credits_then_settles_or_releases():
    _, org, store = _org(credits=10)
    gateway.set_budget(org, provider="dataforseo", period="month", limit_credits=4)
    a = gateway.reserve(org, "dataforseo", "/v3/x", gateway.BUILTIN)
    b = gateway.reserve(org, "dataforseo", "/v3/x", gateway.BUILTIN)
    assert store.get_credit_balance(org) == 6
    with pytest.raises(gateway.BudgetExceeded):  # two held reservations already use the 4-credit budget
        gateway.reserve(org, "dataforseo", "/v3/x", gateway.BUILTIN)
    gateway.release(a, "HTTP 500")
    assert store.get_credit_balance(org) == 8
    assert gateway.settle(b, cost_usd=0.0021, cost_source="provider_reported") == 2
    assert gateway.settle(b) == 0  # settling twice is a no-op
    gateway.release(b, "late")  # releasing after settle does not refund
    assert store.get_credit_balance(org) == 8
    summary = gateway.usage_summary(org)
    assert summary["total_cost_usd"] == pytest.approx(0.0021)
    ok = next(i for i in summary["items"] if i["status"] == "OK")
    assert ok["priced_calls"] == 1


def test_settle_with_fewer_units_refunds_difference():
    _, org, store = _org(credits=20)
    res = gateway.reserve(org, "dataforseo", "/v3/batch", gateway.BUILTIN, units=5)
    assert store.get_credit_balance(org) == 10
    assert gateway.settle(res, actual_units=2) == 4
    assert store.get_credit_balance(org) == 16


def test_concurrent_reservations_cannot_overrun_budget():
    _, org, _ = _org()
    gateway.set_budget(org, provider="dataforseo", period="day", limit_calls=5)
    ok, blocked = [], []

    def worker():
        try:
            ok.append(gateway.reserve(org, "dataforseo", "/v3/x", gateway.BYOK))
        except gateway.BudgetExceeded:
            blocked.append(1)

    threads = [threading.Thread(target=worker) for _ in range(12)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(ok) == 5 and len(blocked) == 7


def test_stale_reservations_expire_and_refund(monkeypatch):
    _, org, store = _org(credits=4)
    res = gateway.reserve(org, "dataforseo", "/v3/x", gateway.BUILTIN)
    assert store.get_credit_balance(org) == 2
    future = datetime.now(timezone.utc) + timedelta(minutes=30)
    monkeypatch.setattr(gateway, "_now", lambda: future)
    assert gateway.expire_stale(org) == 1
    assert store.get_credit_balance(org) == 4
    assert gateway.settle(res) == 0


def test_budget_routes_permissions_validation_and_csv():
    c, org, _ = _org()
    assert c.put("/api/v1/integrations/usage/budgets", json={"provider": "nope", "limit_calls": 1}).status_code == 400
    assert c.put("/api/v1/integrations/usage/budgets", json={"provider": "*"}).status_code == 400
    assert c.put("/api/v1/integrations/usage/budgets", json={"provider": "*", "limit_usd": 5}).status_code == 400  # units only
    r = c.put("/api/v1/integrations/usage/budgets", json={"provider": "dataforseo", "period": "month", "limit_calls": 5})
    assert r.status_code == 200 and r.json()["budgets"][0]["metrics"][0]["metric"] == "calls"
    gateway.record_usage(org, "dataforseo", "=HYPERLINK(\"x\")", gateway.BYOK, cost_usd=0.5, cost_source="provider_reported")
    csv = c.get("/api/v1/integrations/usage/ledger?format=csv")
    assert csv.status_code == 200 and csv.headers["content-type"].startswith("text/csv")
    assert "'=HYPERLINK" in csv.text
    usage = c.get("/api/v1/integrations/usage").json()
    assert usage["budgets"][0]["metrics"][0]["spent"] == 1
    bid = usage["budgets"][0]["budget_id"]
    other, _, _ = _org()
    assert other.delete(f"/api/v1/integrations/usage/budgets/{bid}").status_code == 404
    assert c.delete(f"/api/v1/integrations/usage/budgets/{bid}").status_code == 204
