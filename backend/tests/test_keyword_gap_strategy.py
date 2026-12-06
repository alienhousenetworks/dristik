"""Keyword Gap buckets and Keyword Strategy Builder clustering."""
from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient

from app.research import strategy

RANKS = {
    "acme.io": {"best crm": 8, "crm pricing": 2, "acme login": 1},
    "rival.com": {"best crm": 3, "crm pricing": 5, "crm for startups": 4},
    "other.com": {"best crm": 4, "crm for startups": 9, "sales pipeline": 6},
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

    def fake_post(org_id, path, payload, timeout=20.0):
        if path.endswith("ranked_keywords/live"):
            target = payload[0]["target"]
            if target == "down.com":
                return FakeResponse({"tasks": [{"status_code": 40000, "status_message": "bad"}]})
            items = [{"keyword_data": {"keyword": k, "keyword_info": {"search_volume": 1000 - p}},
                      "ranked_serp_element": {"serp_item": {"rank_group": p, "url": f"https://{target}/{k.replace(' ', '-')}"}}}
                     for k, p in RANKS.get(target, {}).items()]
        else:
            items = [{"keyword": k, "keyword_info": {"search_volume": v}} for k, v in
                     [("crm software", 5000), ("best crm software", 2000), ("crm software pricing", 900), ("email marketing tool", 700)]]
        return FakeResponse({"tasks": [{"status_code": 20000, "result": [{"total_count": len(items), "items": items}]}]})

    import app.connectors.dataforseo.dataforseo_provider as dfs

    monkeypatch.setattr(dfs, "dataforseo_post", fake_post)


def _client():
    from app.main import app

    c = TestClient(app)
    r = c.post("/api/v1/auth/signup", json={"full_name": "Gap Owner", "email": f"gap_{uuid.uuid4().hex[:10]}@example.com",
                                            "password": "OwnerPass1", "organization_name": f"Gap {uuid.uuid4().hex[:6]}"})
    assert r.status_code == 200, r.text
    pid = c.post("/api/v1/projects", json={"primary_domain": "acme.io"}).json()["project_id"]
    return c, pid


def test_gap_buckets(provider):
    c, pid = _client()
    r = c.post(f"/api/v1/projects/{pid}/keywords/gap", json={"competitors": ["rival.com", "https://other.com/", "down.com"]}).json()
    assert r["status"] == "ESTIMATED" and r["evidence_class"] == "ESTIMATED_THIRD_PARTY"
    kws = {b: {row["keyword"] for row in rows} for b, rows in r["buckets"].items()}
    assert kws["shared"] == {"best crm"}  # down.com skipped; the remaining domains all rank it
    assert "down.com" in r["skipped_competitors"]


def test_gap_buckets_two_rivals(provider):
    c, pid = _client()
    r = c.post(f"/api/v1/projects/{pid}/keywords/gap", json={"competitors": ["rival.com", "other.com"]}).json()
    kws = {b: {row["keyword"] for row in rows} for b, rows in r["buckets"].items()}
    assert kws["shared"] == {"best crm"}
    assert kws["weak"] == {"best crm"}           # 8 is below 3 and 4
    assert kws["strong"] == {"crm pricing"}      # 2 beats rival's 5
    assert kws["missing"] == {"crm for startups"}
    assert kws["untapped"] == {"sales pipeline"}
    assert kws["unique"] == {"acme login"}
    row = next(x for x in r["buckets"]["weak"] if x["keyword"] == "best crm")
    assert row["positions"] == {"acme.io": 8, "rival.com": 3, "other.com": 4}
    assert c.post(f"/api/v1/projects/{pid}/keywords/gap", json={"competitors": []}).status_code == 400  # no project competitors
    assert c.post(f"/api/v1/projects/{pid}/keywords/gap", json={"competitors": ["acme.io"]}).status_code == 400


def test_strategy_clusters_and_page_mapping():
    rows = [{"keyword": "crm software", "search_volume": 5000}, {"keyword": "best crm software", "search_volume": 2000},
            {"keyword": "crm software pricing", "search_volume": 900}, {"keyword": "email marketing tool", "search_volume": 700},
            {"keyword": "email marketing tools", "search_volume": 300}]
    pages = [{"url": "https://acme.io/email-marketing", "title": "Email marketing tool", "h1": ["Email marketing"]}]
    plan = strategy.build(rows, pages)
    clusters = [c for p in plan["pillars"] for c in p["clusters"]]
    email = next(c for c in clusters if "email" in c["head_tokens"])
    assert {k["keyword"] for k in email["keywords"]} == {"email marketing tool", "email marketing tools"}
    assert email["page"]["url"] == "https://acme.io/email-marketing" and email["recommendation"] == "optimise existing page"
    crm = next(c for c in clusters if c["name"] == "crm software")
    assert crm["page"] is None and crm["recommendation"] == "create new page"
    assert plan["pillars"][0]["pillar"] in ("crm", "software")
    assert "Jaccard" in plan["method"]


def test_strategy_route_saves_tags(provider):
    c, pid = _client()
    r = c.post(f"/api/v1/projects/{pid}/keywords/strategy", json={"seeds": ["crm"], "save_as_tags": True}).json()
    assert r["status"] == "ESTIMATED" and r["keyword_count"] == 4 and r["crawl_audit"] is None
    saved = c.get(f"/api/v1/projects/{pid}/keywords").json()["keywords"]
    assert len(saved) == 4 and all(any(t.startswith("pillar:") for t in k["tags"]) for k in saved)
    empty = c.post(f"/api/v1/projects/{pid}/keywords/strategy", json={}).json()
    assert empty["status"] == "NOT_MEASURED" and empty["pillars"] == []
