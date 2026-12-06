"""AI PR prospects: discovery from AI Overview citations, exclusions, add-to-campaign."""
from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient

from app.connectors import gateway

SERPS = {
    "best crm": [{"type": "ai_overview", "references": [
        {"domain": "g2.com", "url": "https://g2.com/crm"}, {"domain": "rival.com", "url": "https://rival.com/"},
        {"domain": "techradar.com", "url": "https://techradar.com/best-crm"}, {"domain": "www.reddit.com", "url": "https://reddit.com/r/crm"}]}],
    "crm pricing": [{"type": "ai_overview", "references": [{"domain": "g2.com", "url": "https://g2.com/pricing"},
                                                         {"domain": "acme.io", "url": "https://acme.io/pricing"}]}],
}


class FakeResponse:
    status_code = 200

    def __init__(self, body):
        self._body = body

    def json(self):
        return self._body


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKSPACE_REGISTRY_DB", str(tmp_path / "projects.db"))

    def fake_post(org_id, path, payload, timeout=20.0):
        gateway.charge(org_id, "dataforseo", path, gateway.BYOK)
        if "referring_domains" in path:
            target = payload[0]["target"]
            items = {"rival.com": [{"domain": "g2.com", "rank": 700, "backlinks": 3}, {"domain": "niche.blog", "rank": 200, "backlinks": 1}]}.get(target, [])
            return FakeResponse({"tasks": [{"status_code": 20000, "result": [{"items": items, "total_count": len(items)}]}]})
        items = SERPS.get(payload[0]["keyword"], [])
        return FakeResponse({"tasks": [{"status_code": 20000, "result": [{"items": items}]}]})

    import app.connectors.dataforseo.dataforseo_provider as dfs
    from app.authority_growth import campaign_engine
    from app.workspace import pr_prospects

    monkeypatch.setattr(dfs, "dataforseo_post", fake_post)
    monkeypatch.setattr(campaign_engine, "authority_campaign_engine", campaign_engine.AuthorityCampaignEngine(str(tmp_path / "auth.db")))
    state = {"analysis": None}
    monkeypatch.setattr(pr_prospects, "_latest_analysis", lambda org, project: state["analysis"])
    return state


def _setup():
    from app.main import app

    c = TestClient(app)
    r = c.post("/api/v1/auth/signup", json={"full_name": "Pr Owner", "email": f"pr_{uuid.uuid4().hex[:10]}@example.com",
                                            "password": "OwnerPass1", "organization_name": f"Pr {uuid.uuid4().hex[:6]}"})
    assert r.status_code == 200, r.text
    pid = c.post("/api/v1/projects", json={"primary_domain": "acme.io"}).json()["project_id"]
    c.put(f"/api/v1/projects/{pid}/competitors", json={"competitors": [{"domain": "rival.com"}]})
    c.post(f"/api/v1/projects/{pid}/keywords", json={"keywords": list(SERPS), "country": "US"})
    c.patch(f"/api/v1/projects/{pid}/keywords", json={"keywords": [{"keyword": k, "country": "US"} for k in SERPS], "tracked": True})
    c.post(f"/api/v1/projects/{pid}/rankings/check")
    return c, pid


def test_discovery_from_ai_overviews_and_exclusions(env):
    c, pid = _setup()
    r = c.get(f"/api/v1/projects/{pid}/pr/prospects").json()
    by = {p["domain"]: p for p in r["prospects"]}
    # acme.io cited for "crm pricing" -> that answer is not a gap; rival.com and own domain excluded
    assert set(by) == {"g2.com", "techradar.com", "reddit.com"}
    assert by["g2.com"]["ai_citations"] == 1 and by["g2.com"]["evidence"][0]["url"] == "https://g2.com/crm"
    assert by["reddit.com"]["channel"] is True and r["prospects"][-1]["domain"] == "reddit.com"  # channels listed last
    assert r["sources"]["backlink_gap"]["status"] == "NOT_REQUESTED"


def test_backlink_gap_adds_evidence_and_score(env):
    c, pid = _setup()
    r = c.post(f"/api/v1/projects/{pid}/pr/prospects/discover").json()
    by = {p["domain"]: p for p in r["prospects"]}
    assert by["g2.com"]["sources"] == ["ai_overview", "backlink_gap"]
    assert by["g2.com"]["score"] == 3 * 1 + 2 * 1 + 1
    assert by["niche.blog"]["score"] == 2 and r["prospects"][0]["domain"] == "g2.com"


def test_add_to_campaign_needs_audit_and_dedupes(env):
    c, pid = _setup()
    body = {"prospects": [{"domain": "g2.com", "detail": "Cited in AI Overview", "score": 6, "sources": ["ai_overview"]}]}
    assert c.post(f"/api/v1/projects/{pid}/pr/prospects/add", json=body).status_code == 400
    env["analysis"] = "an_1"
    out = c.post(f"/api/v1/projects/{pid}/pr/prospects/add", json=body).json()
    assert len(out["created"]) == 1 and out["created"][0]["campaign_type"] == "ai_citation_gap"
    again = c.post(f"/api/v1/projects/{pid}/pr/prospects/add", json=body).json()
    assert again["created"] == [] and again["skipped"] == ["g2.com"]
    assert {p["domain"]: p for p in c.get(f"/api/v1/projects/{pid}/pr/prospects").json()["prospects"]}["g2.com"]["on_campaign_board"]
