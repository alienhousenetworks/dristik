"""Position tracking: SERP parsing, scheduled checks, budgets, report."""
from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient

from app.connectors import gateway
from app.research import rank_tracking

SERPS = {
    "best crm": [
        {"type": "ai_overview", "references": [{"domain": "www.acme.io", "url": "https://acme.io/a"}]},
        {"type": "organic", "rank_group": 1, "domain": "rival.com", "url": "https://rival.com/"},
        {"type": "featured_snippet", "domain": "rival.com"},
        {"type": "organic", "rank_group": 4, "domain": "www.acme.io", "url": "https://acme.io/crm"},
        {"type": "organic", "rank_group": 9, "domain": "blog.acme.io", "url": "https://blog.acme.io/x"},
        {"type": "people_also_ask"},
    ],
    "crm pricing": [{"type": "organic", "rank_group": 2, "domain": "rival.com", "url": "https://rival.com/p"}],
}


class FakeResponse:
    status_code = 200

    def __init__(self, body):
        self._body = body

    def json(self):
        return self._body


@pytest.fixture
def provider(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKSPACE_REGISTRY_DB", str(tmp_path / "projects.db"))
    calls = []

    def fake_post(org_id, path, payload, timeout=20.0):
        gateway.charge(org_id, "dataforseo", path, gateway.BYOK)
        calls.append(payload[0])
        items = SERPS.get(payload[0]["keyword"], [])
        return FakeResponse({"tasks": [{"status_code": 20000, "result": [{"se_results_count": 5000, "items": items}]}]})

    import app.connectors.dataforseo.dataforseo_provider as dfs

    monkeypatch.setattr(dfs, "dataforseo_post", fake_post)
    return calls


def _setup():
    from app.main import app

    c = TestClient(app)
    r = c.post("/api/v1/auth/signup", json={"full_name": "Rank Owner", "email": f"rank_{uuid.uuid4().hex[:10]}@example.com",
                                            "password": "OwnerPass1", "organization_name": f"Rank {uuid.uuid4().hex[:6]}"})
    assert r.status_code == 200, r.text
    pid = c.post("/api/v1/projects", json={"primary_domain": "acme.io"}).json()["project_id"]
    assert c.put(f"/api/v1/projects/{pid}/competitors", json={"competitors": [{"domain": "rival.com"}]}).status_code == 200
    c.post(f"/api/v1/projects/{pid}/keywords", json={"keywords": ["best crm", "crm pricing", "untracked"], "country": "US"})
    c.patch(f"/api/v1/projects/{pid}/keywords", json={"keywords": [{"keyword": "best crm", "country": "US"},
                                                                  {"keyword": "crm pricing", "country": "US"}], "tracked": True})
    me = c.get("/api/v1/auth/me").json()["user"]
    return c, pid, me.get("org_id") or me["organization"]["org_id"]


def test_parse_serp_owns_ai_overview_and_takes_best_subdomain_rank():
    obs = rank_tracking.parse_serp(SERPS["best crm"], ["acme.io"], ["rival.com"])
    assert obs["position"] == 4 and obs["url"] == "https://acme.io/crm"
    assert obs["competitors"] == {"rival.com": 1}
    assert obs["ai_overview_present"] and obs["ai_overview_cited"] and obs["owned_features"] == ["ai_overview"]
    assert set(obs["features"]) == {"ai_overview", "featured_snippet", "people_also_ask"}


def test_report_states_and_check_run(provider):
    c, pid, org = _setup()
    empty = c.get(f"/api/v1/projects/{pid}/rankings").json()
    assert empty["status"] == "NOT_MEASURED" and empty["summary"]["visibility"]["value"] is None
    assert c.post(f"/api/v1/projects/{pid}/rankings/check").json() == {"queued": 2}  # background task runs in TestClient
    rep = c.get(f"/api/v1/projects/{pid}/rankings").json()
    assert rep["status"] == "OBSERVED" and rep["summary"]["checked"] == 2
    rows = {r["keyword"]: r for r in rep["rows"]}
    assert rows["best crm"]["position"] == 4 and rows["crm pricing"]["position"] is None
    assert rep["summary"]["distribution"] == {"top3": 0, "top10": 1, "top20": 0, "top100": 0, "not_ranking": 1}
    assert rep["summary"]["visibility"]["value"] == round(100 * 0.08 / (2 * 0.28), 1)
    assert rep["summary"]["competitor_visibility"]["rival.com"] == round(100 * (0.28 + 0.15) / (2 * 0.28), 1)
    assert rep["summary"]["ai_overviews"] == {"present": 1, "cited": 1, "of_checked": 2}
    assert all(p["device"] == "desktop" and p["depth"] == 100 for p in provider)

    # Not due again (weekly) -> scheduler does nothing; a forced re-check records movement.
    assert rank_tracking.run_project(org, pid)["checked"] == 0
    SERPS["crm pricing"].append({"type": "organic", "rank_group": 7, "domain": "acme.io", "url": "https://acme.io/pricing"})
    try:
        assert rank_tracking.run_project(org, pid, force=True)["checked"] == 2
    finally:
        SERPS["crm pricing"].pop()
    rows = {r["keyword"]: r for r in c.get(f"/api/v1/projects/{pid}/rankings").json()["rows"]}
    assert rows["crm pricing"]["position"] == 7 and rows["crm pricing"]["change"] == 94
    assert rows["best crm"]["change"] == 0 and len(rows["best crm"]["history"]) == 2


def test_budget_stops_run_and_is_recorded(provider):
    c, pid, org = _setup()
    gateway.set_budget(org, provider="dataforseo", period="day", limit_calls=1)
    out = rank_tracking.run_project(org, pid, force=True)
    assert out["checked"] == 1 and out["status"] == "BUDGET_EXCEEDED"
    rep = c.get(f"/api/v1/projects/{pid}/rankings").json()
    assert rep["settings"]["last_run_status"] == "BUDGET_EXCEEDED"


def test_settings_validation_permissions_and_isolation(provider):
    c, pid, _ = _setup()
    assert c.put(f"/api/v1/projects/{pid}/rankings/settings", json={"frequency": "daily", "device": "mobile"}).json()["frequency"] == "daily"
    assert c.put(f"/api/v1/projects/{pid}/rankings/settings", json={"frequency": "hourly"}).status_code == 400
    other, _, _ = _setup()
    assert other.get(f"/api/v1/projects/{pid}/rankings").status_code == 404
    assert other.post(f"/api/v1/projects/{pid}/rankings/check").status_code == 404
