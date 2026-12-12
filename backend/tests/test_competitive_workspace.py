"""Project competitor intelligence computed from stored live AI answers."""
from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient

from app.workspace import competitive

ANSWERS = [
    # 1: we are cited and named first; rival named after.
    {"query_text": "best crm for startups", "engine_name": "Perplexity", "category": "commercial", "is_live": True,
     "status": "SUCCESS", "raw_response": "Acme is a strong pick. Rival is also popular.",
     "citations": ["https://www.acme.io/pricing", "https://g2.com/x"], "source_domains": ["acme.io", "g2.com"]},
    # 2: only the rival, cited via a subdomain.
    {"query_text": "crm with email automation", "engine_name": "ChatGPT", "category": "commercial", "is_live": True,
     "status": "SUCCESS", "raw_response": "Rival leads here; it is reliable.",
     "citations": ["https://blog.rival.com/a", "https://newcomer.com/"], "source_domains": []},
    # 3: nobody tracked; an untracked domain is cited.
    {"query_text": "how to pick a crm", "engine_name": "ChatGPT", "category": "informational", "is_live": True,
     "status": "SUCCESS", "raw_response": "Look at newcomer and others.",
     "citations": ["https://newcomer.com/guide", "https://en.wikipedia.org/wiki/CRM"], "source_domains": []},
    # 4: failed call: must not count as an answer.
    {"query_text": "acme vs rival", "engine_name": "Gemini", "category": "comparative", "is_live": False,
     "status": "TIMEOUT", "raw_response": "", "citations": []},
]


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKSPACE_REGISTRY_DB", str(tmp_path / "projects.db"))
    state = {"answers": ANSWERS, "audits": [{"analysis_id": "run_c1", "status": "completed",
                                             "completed_at": "2026-12-05T10:00:00+00:00"}]}
    monkeypatch.setattr(competitive, "audits_for_hosts", lambda org, hosts, limit=10, **_: state["audits"])
    monkeypatch.setattr(competitive, "_load_report",
                        lambda org, aid: {"geo_benchmark_report": {"evaluations": state["answers"]}})
    yield state


def _client():
    from app.main import app

    c = TestClient(app)
    r = c.post("/api/v1/auth/signup", json={"full_name": "Comp Owner", "email": f"cmp_{uuid.uuid4().hex[:10]}@example.com",
                                            "password": "OwnerPass1", "organization_name": f"Comp {uuid.uuid4().hex[:6]}"})
    assert r.status_code == 200, r.text
    return c


def _project(c, competitors=({"domain": "rival.com", "name": "Rival"},)):
    pid = c.post("/api/v1/projects", json={"primary_domain": "acme.io"}).json()["project_id"]
    c.put(f"/api/v1/projects/{pid}/brand", json={"brand_name": "Acme", "aliases": [], "focus_areas": []})
    c.put(f"/api/v1/projects/{pid}/competitors", json={"competitors": list(competitors)})
    return pid


def test_choice_share_from_stored_answers(env):
    c = _client()
    pid = _project(c)
    body = c.get(f"/api/v1/projects/{pid}/competitive/choice-share").json()
    assert body["status"] == "DERIVED" and body["answers"] == 3  # the failed call is excluded
    rows = {r["hostname"]: r for r in body["rows"]}
    assert rows["acme.io"]["answers_cited"] == 1 and rows["acme.io"]["named_first"] == 1
    assert rows["rival.com"]["answers_present"] == 2 and rows["rival.com"]["answers_cited"] == 1  # subdomain counts
    assert rows["acme.io"]["choice_share_pct"] == pytest.approx(33.3)
    assert rows["rival.com"]["choice_share_pct"] == pytest.approx(66.7)
    elsewhere = {e["hostname"]: e for e in body["cited_elsewhere"]}
    assert elsewhere["newcomer.com"]["answers"] == 2 and elsewhere["g2.com"]["kind"] == "review_site"
    assert "en.wikipedia.org" not in elsewhere
    assert body["audit"]["analysis_id"] == "run_c1"


def test_no_live_answers_is_not_measured(env):
    env["answers"] = [ANSWERS[3]]
    c = _client()
    body = c.get(f"/api/v1/projects/{_project(c)}/competitive/choice-share").json()
    assert body["status"] == "NOT_MEASURED" and body["rows"] == [] and "live AI answers" in body["reason"]


def test_no_audit_is_not_measured_with_action(env):
    env["audits"] = []
    c = _client()
    body = c.get(f"/api/v1/projects/{_project(c)}/competitive/choice-share").json()
    assert body["status"] == "NOT_MEASURED" and body["action"]["type"] == "start_audit"


def test_battlecards(env):
    c = _client()
    body = c.get(f"/api/v1/projects/{_project(c)}/competitive/battlecards").json()
    assert body["status"] == "DERIVED" and body["responses_analyzed"] == 3
    card = body["battlecards"][0]
    assert card["hostname"] == "rival.com" and card["mention_count"] == 2 and card["win_count"] == 1
    assert card["winning_prompts"] == ["crm with email automation"]

    empty = _client()
    pid = _project(empty, competitors=())
    assert empty.get(f"/api/v1/projects/{pid}/competitive/battlecards").json()["status"] == "NOT_CONFIGURED"


def test_suggestions_exclude_tracked_review_and_rejected(env):
    c = _client()
    pid = _project(c)
    sug = c.get(f"/api/v1/projects/{pid}/competitive/suggestions").json()
    assert [s["hostname"] for s in sug["suggestions"]] == ["newcomer.com"]
    assert sug["suggestions"][0]["evidence"] == "Cited in 2 of 3 live AI answers"
    assert c.post(f"/api/v1/projects/{pid}/competitive/suggestions/reject",
                  json={"hostname": "https://www.newcomer.com/"}).json()["rejected"] == ["newcomer.com"]
    assert c.get(f"/api/v1/projects/{pid}/competitive/suggestions").json()["suggestions"] == []


def test_other_tenant_gets_404(env):
    owner = _client()
    pid = _project(owner)
    other = _client()
    for path in ("choice-share", "battlecards", "suggestions"):
        assert other.get(f"/api/v1/projects/{pid}/competitive/{path}").status_code == 404
    assert other.post(f"/api/v1/projects/{pid}/competitive/suggestions/reject",
                      json={"hostname": "x.com"}).status_code == 404


def test_legacy_suggestions_never_invent_peers(monkeypatch):
    from app.api.routes.intelligence import strategic

    class Empty:
        competitors, aspirational_competitors = [], []

    async def nothing(**kwargs):
        return Empty()

    monkeypatch.setattr(strategic.competitor_discovery_engine, "discover_and_benchmark", nothing)
    c = _client()
    body = c.get("/api/v1/intelligence/competitors/suggestions?domain=unknown-niche-site.com").json()
    assert body["suggestions"] == [] and body["status"] == "NOT_MEASURED"
    assert TestClient(c.app).get("/api/v1/intelligence/competitors/suggestions?domain=x.com").status_code == 401
