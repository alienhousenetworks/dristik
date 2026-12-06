"""Media monitoring: brand terms, exclusion of own domains, provider sentiment, first-seen tracking, budgets."""
from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient

from app.connectors import gateway

ITEMS = [
    {"url": "https://news.example.com/acme-raises", "domain": "news.example.com", "page_types": ["news"], "domain_rank": 600,
     "content_info": {"title": "Acme raises Series B", "snippet": "Acme, the CRM…", "date_published": "2026-12-01 10:00:00 +00:00",
                      "connotation_types": {"positive": 0.7, "negative": 0.1, "neutral": 0.2}}},
    {"url": "https://forum.example.org/t/acme", "domain": "forum.example.org", "page_types": ["message-boards"],
     "content_info": {"title": "Acme support is slow", "date_published": "2026-12-03 08:00:00 +00:00",
                      "connotation_types": {"positive": 0.1, "negative": 0.6, "neutral": 0.3}}},
    {"url": "https://acme.io/blog/launch", "domain": "acme.io", "page_types": ["blogs"], "content_info": {"title": "Our launch"}},
    {"url": "https://blog.example.net/crm", "domain": "blog.example.net", "page_types": ["blogs"], "content_info": {"title": "CRMs"}},
]
CALLS: list = []


class FakeResponse:
    status_code = 200

    def __init__(self, body):
        self._body = body

    def json(self):
        return self._body


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKSPACE_REGISTRY_DB", str(tmp_path / "projects.db"))
    CALLS.clear()

    def fake_post(org_id, path, payload, timeout=20.0):
        CALLS.append((path, payload[0]["keyword"]))
        gateway.charge(org_id, "dataforseo", path, gateway.BYOK)
        return FakeResponse({"tasks": [{"status_code": 20000, "result": [{"items": ITEMS, "total_count": len(ITEMS)}]}]})

    import app.connectors.dataforseo.dataforseo_provider as dfs

    monkeypatch.setattr(dfs, "dataforseo_post", fake_post)
    from app.main import app

    c = TestClient(app)
    r = c.post("/api/v1/auth/signup", json={"full_name": "Media Owner", "email": f"md_{uuid.uuid4().hex[:10]}@example.com",
                                            "password": "OwnerPass1", "organization_name": f"Md {uuid.uuid4().hex[:6]}"})
    assert r.status_code == 200, r.text
    return c


def test_not_configured_until_checked_and_terms_from_domain(client):
    pid = client.post("/api/v1/projects", json={"primary_domain": "acme.io"}).json()["project_id"]
    r = client.get(f"/api/v1/projects/{pid}/media").json()
    assert r["status"] == "NOT_CONFIGURED" and r["terms"] == ["acme"] and r["mentions"] == []


def test_check_stores_mentions_with_provider_sentiment(client):
    pid = client.post("/api/v1/projects", json={"primary_domain": "acme.io"}).json()["project_id"]
    out = client.post(f"/api/v1/projects/{pid}/media/check", json={}).json()
    assert out["status"] == "COMPLETED" and out["found"] == 3 and out["new"] == 3  # own domain excluded
    assert CALLS == [("/v3/content_analysis/search/live", "acme")]

    r = client.get(f"/api/v1/projects/{pid}/media", params={"days": 365}).json()
    assert r["status"] == "ESTIMATED" and r["evidence"]["class"] == "ESTIMATED_THIRD_PARTY"
    s = r["summary"]
    assert s["sentiment"] == {"positive": 1, "neutral": 0, "negative": 1, "with_estimate": 2, "without_estimate": 1}
    assert s["by_page_type"]["news"] == 1 and s["new_in_period"] == 3
    assert all("linked" not in m for m in r["mentions"])  # link status not claimed
    neg = client.get(f"/api/v1/projects/{pid}/media", params={"days": 365, "sentiment": "negative"}).json()["mentions"]
    assert [m["title"] for m in neg] == ["Acme support is slow"]

    again = client.post(f"/api/v1/projects/{pid}/media/check", json={"terms": ["Acme CRM"]}).json()
    assert again["new"] == 0 and again["found"] == 3  # same URLs: not new


def test_not_connected_is_reported(client, monkeypatch):
    import app.connectors.dataforseo.dataforseo_provider as dfs

    monkeypatch.setattr(dfs, "dataforseo_post", lambda *a, **k: None)
    pid = client.post("/api/v1/projects", json={"primary_domain": "acme.io"}).json()["project_id"]
    out = client.post(f"/api/v1/projects/{pid}/media/check", json={}).json()
    assert out["status"] == "NOT_CONNECTED" and out["found"] == 0
    r = client.get(f"/api/v1/projects/{pid}/media").json()
    assert r["status"] == "NOT_CONNECTED" and r["summary"] is None and r["action"]["provider"] == "dataforseo"
