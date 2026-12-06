"""AI Overviews report from rank checks; Google AI Mode checks."""
from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient

from app.connectors import gateway

AIO = {"type": "ai_overview", "markdown": "Acme is a popular CRM for startups...",
       "items": [{"text": "Top picks", "references": [{"domain": "www.acme.io", "url": "https://acme.io/crm", "title": "Acme CRM"},
                                                      {"domain": "rival.com", "url": "https://rival.com/"}]}]}
SERPS = {
    "best crm": [AIO, {"type": "organic", "rank_group": 3, "domain": "acme.io", "url": "https://acme.io/crm"}],
    "crm pricing": [{"type": "ai_overview", "references": [{"domain": "rival.com", "url": "https://rival.com/p"},
                                                           {"domain": "g2.com", "url": "https://g2.com/x"}]},
                    {"type": "organic", "rank_group": 6, "domain": "acme.io", "url": "https://acme.io/pricing"}],
}
AI_MODE = {"best crm": [{"type": "ai_overview", "markdown": "Many teams pick Acme.",
                         "references": [{"domain": "g2.com", "url": "https://g2.com/crm"}]}]}


class FakeResponse:
    status_code = 200

    def __init__(self, body):
        self._body = body

    def json(self):
        return self._body


@pytest.fixture
def provider(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKSPACE_REGISTRY_DB", str(tmp_path / "projects.db"))
    paths = []

    def fake_post(org_id, path, payload, timeout=20.0):
        gateway.charge(org_id, "dataforseo", path, gateway.BYOK)
        paths.append(path)
        kw = payload[0]["keyword"]
        items = AI_MODE.get(kw, []) if "ai_mode" in path else SERPS.get(kw, [])
        return FakeResponse({"tasks": [{"status_code": 20000, "result": [{"items": items}]}]})

    import app.connectors.dataforseo.dataforseo_provider as dfs

    monkeypatch.setattr(dfs, "dataforseo_post", fake_post)
    return paths


def _setup():
    from app.main import app

    c = TestClient(app)
    r = c.post("/api/v1/auth/signup", json={"full_name": "Ai Owner", "email": f"ais_{uuid.uuid4().hex[:10]}@example.com",
                                            "password": "OwnerPass1", "organization_name": f"Ais {uuid.uuid4().hex[:6]}"})
    assert r.status_code == 200, r.text
    pid = c.post("/api/v1/projects", json={"primary_domain": "acme.io"}).json()["project_id"]
    c.put(f"/api/v1/projects/{pid}/competitors", json={"competitors": [{"domain": "rival.com"}]})
    c.put(f"/api/v1/projects/{pid}/brand", json={"brand_name": "Acme", "aliases": []})
    c.post(f"/api/v1/projects/{pid}/keywords", json={"keywords": ["best crm", "crm pricing", "crm demo"], "country": "US"})
    c.patch(f"/api/v1/projects/{pid}/keywords", json={"keywords": [{"keyword": k, "country": "US"} for k in ("best crm", "crm pricing", "crm demo")],
                                                     "tracked": True})
    return c, pid


def test_ai_overview_report_from_rank_checks(provider):
    c, pid = _setup()
    assert c.get(f"/api/v1/projects/{pid}/ai-search").json()["status"] == "NOT_MEASURED"
    c.post(f"/api/v1/projects/{pid}/rankings/check")
    rep = c.get(f"/api/v1/projects/{pid}/ai-search").json()
    aio = rep["ai_overviews"]
    assert rep["status"] == "OBSERVED"
    assert aio["summary"] == {"tracked": 3, "checked": 3, "with_ai_overview": 2, "cited": 1, "mentioned": 1,
                              "presence_rate": 66.7, "citation_rate": 50.0}
    rows = {r["keyword"]: r for r in aio["rows"]}
    assert rows["best crm"]["your_urls"] == ["https://acme.io/crm"] and rows["best crm"]["competitors_cited"] == ["rival.com"]
    assert rows["best crm"]["excerpt"].startswith("Acme is a popular")
    assert rows["crm demo"]["present"] is False  # checked, no AI Overview shown
    assert [o["keyword"] for o in aio["opportunities"]] == ["crm pricing"]  # page one, not cited
    top = {d["domain"]: d for d in aio["top_cited_domains"]}
    assert top["rival.com"]["answers"] == 2 and top["rival.com"]["competitor"] == "rival.com" and top["acme.io"]["is_you"]
    assert aio["competitor_citations"] == {"rival.com": 2}


def test_ai_mode_check_and_limits(provider):
    c, pid = _setup()
    out = c.post(f"/api/v1/projects/{pid}/ai-search/ai-mode", json={"keywords": [{"keyword": "best crm", "country": "US"}]}).json()
    assert out["checked"] == [{"keyword": "best crm", "status": "OBSERVED", "answer_present": True, "cited": False, "mentioned": True}]
    assert any("ai_mode" in p for p in provider)
    mode = c.get(f"/api/v1/projects/{pid}/ai-search").json()["ai_mode"]
    assert mode["summary"]["checked"] == 1 and mode["summary"]["mentioned"] == 1 and mode["summary"]["cited"] == 0
    assert mode["top_cited_domains"][0]["domain"] == "g2.com"
    # Default: tracked keywords
    assert len(c.post(f"/api/v1/projects/{pid}/ai-search/ai-mode", json={}).json()["checked"]) == 3
    too_many = [{"keyword": f"kw {i}", "country": "US"} for i in range(26)]
    assert c.post(f"/api/v1/projects/{pid}/ai-search/ai-mode", json={"keywords": too_many}).status_code == 422
    other, _ = _setup()
    assert other.get(f"/api/v1/projects/{pid}/ai-search").status_code == 404
