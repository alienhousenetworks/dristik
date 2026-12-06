"""Keyword Overview / Magic through the shared research client (scripted DataForSEO)."""
from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient

from app.connectors import gateway


def _item(kw, vol, kd=30, intent="commercial"):
    return {"keyword": kw, "keyword_info": {"search_volume": vol, "cpc": 2.5, "competition": 0.4, "competition_level": "MEDIUM",
                                            "monthly_searches": [{"year": 2026, "month": 11, "search_volume": vol}]},
            "keyword_properties": {"keyword_difficulty": kd}, "search_intent_info": {"main_intent": intent},
            "serp_info": {"serp_item_types": ["organic", "people_also_ask"], "se_results_count": 1000}}


class FakeResponse:
    def __init__(self, body, status=200):
        self._body, self.status_code = body, status

    def json(self):
        return self._body


@pytest.fixture
def provider(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKSPACE_REGISTRY_DB", str(tmp_path / "projects.db"))
    calls = []
    state = {"connected": True, "fail": False}

    def fake_post(org_id, path, payload, timeout=20.0):
        if not state["connected"]:
            return None
        gateway.charge(org_id, "dataforseo", path, gateway.BYOK)
        calls.append((path, payload))
        if state["fail"]:
            return FakeResponse({}, 500)
        if path.endswith("keyword_overview/live"):
            kw = payload[0]["keywords"][0]
            items = [] if kw == "nothing here" else [_item(kw, 1900, 42)]
        elif path.endswith("keyword_suggestions/live"):
            items = [_item("crm for startups free", 300), _item("how to choose a crm", 200, intent="informational")]
        elif path.endswith("related_keywords/live"):
            items = [{"depth": 1, "keyword_data": _item("sales software", 5000)}]
        else:
            items = [_item("best crm", 9000, 70), _item("crm pricing", 800, 25)]
        return FakeResponse({"cost": 0.01, "tasks": [{"status_code": 20000, "result": [{"total_count": len(items), "items": items}]}]})

    import app.connectors.dataforseo.dataforseo_provider as dfs

    monkeypatch.setattr(dfs, "dataforseo_post", fake_post)
    return {"calls": calls, "state": state}


def _client():
    from app.main import app

    c = TestClient(app)
    r = c.post("/api/v1/auth/signup", json={"full_name": "Kw Owner", "email": f"kw_{uuid.uuid4().hex[:10]}@example.com",
                                            "password": "OwnerPass1", "organization_name": f"Kw {uuid.uuid4().hex[:6]}"})
    assert r.status_code == 200, r.text
    pid = c.post("/api/v1/projects", json={"primary_domain": "acme.io"}).json()["project_id"]
    return c, pid


def test_overview_is_labelled_estimate_and_cached(provider):
    c, pid = _client()
    body = c.get(f"/api/v1/projects/{pid}/keywords/overview?keyword=CRM  Software&country=IN").json()
    assert body["status"] == "ESTIMATED" and body["evidence_class"] == "ESTIMATED_THIRD_PARTY"
    assert body["keyword"] == "crm software" and body["metrics"]["search_volume"] == 1900
    assert body["metrics"]["keyword_difficulty"] == 42 and body["market"]["location_code"] == 2356
    assert [q["keyword"] for q in body["questions"]] == ["how to choose a crm"]
    assert body["cached"] is False
    n = len(provider["calls"])
    again = c.get(f"/api/v1/projects/{pid}/keywords/overview?keyword=crm software&country=IN").json()
    assert again["cached"] is True and len(provider["calls"]) == n  # cache: no new provider spend


def test_overview_no_data_and_not_connected_and_failure(provider):
    c, pid = _client()
    assert c.get(f"/api/v1/projects/{pid}/keywords/overview?keyword=nothing here").json()["status"] == "UNAVAILABLE"
    provider["state"]["connected"] = False
    nc = c.get(f"/api/v1/projects/{pid}/keywords/overview?keyword=other").json()
    assert nc["status"] == "NOT_CONNECTED" and nc["metrics"] is None and nc["action"]["provider"] == "dataforseo"
    provider["state"].update(connected=True, fail=True)
    assert c.get(f"/api/v1/projects/{pid}/keywords/overview?keyword=third").json()["status"] == "FAILED"


def test_magic_filters_and_budget(provider):
    c, pid = _client()
    r = c.post(f"/api/v1/projects/{pid}/keywords/magic",
               json={"seed": "crm", "min_volume": 100, "max_kd": 60, "intent": "commercial", "exclude": ["free"]}).json()
    assert [row["keyword"] for row in r["rows"]] == ["best crm", "crm pricing"] and r["total_count"] == 2
    payload = provider["calls"][-1][1][0]
    assert ["keyword_info.search_volume", ">=", 100] in payload["filters"]
    assert ["keyword", "not_like", "%free%"] in payload["filters"]
    related = c.post(f"/api/v1/projects/{pid}/keywords/magic", json={"seed": "crm", "match": "related", "min_volume": 1}).json()
    assert related["rows"][0]["keyword"] == "sales software"
    assert provider["calls"][-1][1][0]["filters"][0][0] == "keyword_data.keyword_info.search_volume"
    assert c.post(f"/api/v1/projects/{pid}/keywords/magic", json={"seed": "crm", "intent": "bogus"}).status_code == 400
    assert c.post(f"/api/v1/projects/{pid}/keywords/magic", json={"seed": "<script>"}).status_code == 400

    me = c.get("/api/v1/auth/me").json()["user"]
    org = me.get("org_id") or me["organization"]["org_id"]
    gateway.set_budget(org, provider="dataforseo", period="day", limit_calls=0)
    blocked = c.post(f"/api/v1/projects/{pid}/keywords/magic", json={"seed": "brand new seed"}).json()
    assert blocked["status"] == "BUDGET_EXCEEDED" and blocked["rows"] == []


def test_saved_keywords_tracking_and_isolation(provider):
    c, pid = _client()
    saved = c.post(f"/api/v1/projects/{pid}/keywords", json={"keywords": ["Best CRM", "crm pricing", "best crm"],
                                                              "country": "us", "tags": ["core"]}).json()["keywords"]
    assert {k["keyword"] for k in saved} == {"best crm", "crm pricing"} and saved[0]["country"] == "US"
    upd = c.patch(f"/api/v1/projects/{pid}/keywords", json={"keywords": [{"keyword": "best crm", "country": "US"}],
                                                           "tracked": True}).json()["keywords"]
    assert [k["keyword"] for k in upd if k["tracked"]] == ["best crm"]
    assert c.get(f"/api/v1/projects/{pid}/keywords?tracked_only=true").json()["keywords"][0]["keyword"] == "best crm"
    assert c.post(f"/api/v1/projects/{pid}/keywords", json={"keywords": ["x"], "country": "ZZ"}).status_code == 422
    other, _ = _client()
    assert other.get(f"/api/v1/projects/{pid}/keywords").status_code == 404
    rm = c.patch(f"/api/v1/projects/{pid}/keywords", json={"keywords": [{"keyword": "crm pricing", "country": "US"}],
                                                          "remove": True}).json()["keywords"]
    assert [k["keyword"] for k in rm] == ["best crm"]
