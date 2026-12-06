"""Topic Finder: subtopics, grouped questions, SERP headlines and PAA."""
from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient


def _kw(k, v, kd=30):
    return {"keyword": k, "keyword_info": {"search_volume": v}, "keyword_properties": {"keyword_difficulty": kd}}


class FakeResponse:
    status_code = 200

    def __init__(self, body):
        self._body = body

    def json(self):
        return self._body


@pytest.fixture
def provider(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKSPACE_REGISTRY_DB", str(tmp_path / "projects.db"))
    state = {"connected": True}

    def fake_post(org_id, path, payload, timeout=20.0):
        if not state["connected"]:
            return None
        if "serp/google/organic" in path:
            items = [{"type": "organic", "rank_group": 1, "title": "Composting 101", "url": "https://x.com/c", "domain": "x.com"},
                     {"type": "people_also_ask", "items": [{"title": "Is composting worth it?"}]},
                     {"type": "related_searches", "items": ["compost bin diy"]}]
        elif "keyword_ideas" in path:
            items = [_kw("compost bin", 5000), _kw("compost bins for kitchen", 900), _kw("how to compost at home", 2400, 20),
                     _kw("how to compost leaves", 700, 15), _kw("worm composting", 1500)]
        else:
            items = [_kw("what can you compost", 3000, 25)]
        return FakeResponse({"tasks": [{"status_code": 20000, "result": [{"items": items, "total_count": len(items)}]}]})

    import app.connectors.dataforseo.dataforseo_provider as dfs

    monkeypatch.setattr(dfs, "dataforseo_post", fake_post)
    return state


def _client():
    from app.main import app

    c = TestClient(app)
    r = c.post("/api/v1/auth/signup", json={"full_name": "Tf Owner", "email": f"tf_{uuid.uuid4().hex[:10]}@example.com",
                                            "password": "OwnerPass1", "organization_name": f"Tf {uuid.uuid4().hex[:6]}"})
    assert r.status_code == 200, r.text
    return c, c.post("/api/v1/projects", json={"primary_domain": "acme.io"}).json()["project_id"]


def test_topic_finder(provider):
    c, pid = _client()
    r = c.post(f"/api/v1/projects/{pid}/content/topics", json={"seed": "Compost"}).json()
    assert r["status"] == "ESTIMATED" and r["seed"] == "compost"
    names = {s["name"] for s in r["subtopics"]}
    assert "compost bin" in names and "how to compost at home" in names
    assert {q["question"] for q in r["questions"]["how"]} == {"how to compost at home", "how to compost leaves"}
    assert r["questions"]["what"][0]["question"] == "what can you compost"
    assert r["serp"]["status"] == "OBSERVED" and r["serp"]["headlines"][0]["title"] == "Composting 101"
    assert r["serp"]["people_also_ask"] == ["Is composting worth it?"] and r["serp"]["related_searches"] == ["compost bin diy"]
    assert r["counts"]["keywords"] == 6 and r["crawl_audit"] is None
    effs = [s["efficiency"] for s in r["subtopics"]]
    assert effs == sorted(effs, reverse=True)


def test_topic_finder_not_connected(provider):
    c, pid = _client()
    provider["connected"] = False
    r = c.post(f"/api/v1/projects/{pid}/content/topics", json={"seed": "compost"}).json()
    assert r["status"] == "NOT_CONNECTED" and r["subtopics"] == [] and r["serp"] is None
