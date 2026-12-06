"""GEO page citations + passage readiness, and AI crawler log analysis."""
from __future__ import annotations

import gzip
import json
import uuid

import pytest
from fastapi.testclient import TestClient

from app.domain.models import PageEvidence
from app.workspace import ai_crawlers, competitive, geo_pages

LOG = "\n".join([
    '1.1.1.1 - - [01/Dec/2026:10:00:00 +0000] "GET /pricing HTTP/1.1" 200 512 "-" "Mozilla/5.0 (compatible; GPTBot/1.2; +https://openai.com/gptbot)"',
    '1.1.1.1 - - [01/Dec/2026:10:05:00 +0000] "GET /blog/a?x=1 HTTP/1.1" 403 0 "-" "Mozilla/5.0 (compatible; GPTBot/1.2)"',
    '2.2.2.2 - - [02/Dec/2026:09:00:00 +0000] "GET /pricing HTTP/1.1" 200 512 "-" "Mozilla/5.0 PerplexityBot/1.0"',
    '3.3.3.3 - - [02/Dec/2026:09:00:00 +0000] "GET / HTTP/1.1" 200 512 "-" "Mozilla/5.0 Chrome/120"',
    'garbage line that is not a log',
    json.dumps({"ClientRequestUserAgent": "Mozilla/5.0; ClaudeBot/1.0", "ClientRequestPath": "/docs",
                "EdgeResponseStatus": 200, "EdgeStartTimestamp": 1796202000000000000, "ClientIP": "4.4.4.4"}),
])


def test_analyze_counts_bots_never_guesses_unparsed_lines():
    out = ai_crawlers.analyze(LOG)
    assert out["lines_parsed"] == 5 and out["lines_unparsed"] == 1
    bots = {b["bot"]: b for b in out["bots"]}
    assert bots["GPTBot"]["requests"] == 2 and bots["GPTBot"]["blocked"] == 1 and bots["GPTBot"]["blocked_pct"] == 50.0
    assert bots["GPTBot"]["purpose"] == "training" and bots["PerplexityBot"]["operator"] == "Perplexity"
    assert bots["ClaudeBot"]["top_paths"] == [{"path": "/docs", "requests": 1}]
    assert out["ai_requests"] == 4 and out["first_seen"].startswith("2026-12-01")
    assert {"path": "/blog/a", "requests": 1} in out["top_paths"]  # query strings dropped
    assert out["identity"] == "user_agent_claimed"


@pytest.fixture
def registry(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKSPACE_REGISTRY_DB", str(tmp_path / "projects.db"))


def _client():
    from app.main import app

    c = TestClient(app)
    r = c.post("/api/v1/auth/signup", json={"full_name": "Geo Owner", "email": f"geo_{uuid.uuid4().hex[:10]}@example.com",
                                            "password": "OwnerPass1", "organization_name": f"Geo {uuid.uuid4().hex[:6]}"})
    assert r.status_code == 200, r.text
    return c


def test_crawler_upload_dedupes_gzip_isolates_and_rejects(registry):
    c = _client()
    pid = c.post("/api/v1/projects", json={"primary_domain": "acme.io"}).json()["project_id"]
    assert c.get(f"/api/v1/projects/{pid}/ai-crawlers").json()["status"] == "NOT_CONFIGURED"
    up = c.post(f"/api/v1/projects/{pid}/ai-crawlers/logs", content=LOG.encode(), headers={"x-filename": "a.log"})
    assert up.status_code == 201 and up.json()["summary"]["ai_requests"] == 4 and up.json()["duplicate"] is False
    again = c.post(f"/api/v1/projects/{pid}/ai-crawlers/logs", content=LOG.encode())
    assert again.json()["duplicate"] is True
    gz = c.post(f"/api/v1/projects/{pid}/ai-crawlers/logs", content=gzip.compress((LOG + "\n").encode()))
    assert gz.status_code == 201 and gz.json()["summary"]["ai_requests"] == 4
    listed = c.get(f"/api/v1/projects/{pid}/ai-crawlers").json()
    assert listed["status"] == "MEASURED" and len(listed["uploads"]) == 2
    assert "ip" not in json.dumps(listed["uploads"][0]["summary"]["bots"])  # no IPs stored
    assert c.post(f"/api/v1/projects/{pid}/ai-crawlers/logs", content=b"hello\nworld").status_code == 422
    other = _client()
    assert other.get(f"/api/v1/projects/{pid}/ai-crawlers").status_code == 404
    assert other.delete(f"/api/v1/projects/{pid}/ai-crawlers/logs/{up.json()['upload_id']}").status_code == 404
    assert c.delete(f"/api/v1/projects/{pid}/ai-crawlers/logs/{up.json()['upload_id']}").status_code == 204


BODY = ("Acme CRM costs $29 per user per month and includes email automation, lead scoring and a shared inbox "
        "for teams of up to 50 people.\n\nWe are passionate about delivering innovative world class synergy for "
        "everyone everywhere all the time in every possible way imaginable.")


def test_geo_pages_join_citations_and_passages(registry, monkeypatch):
    audits = [{"analysis_id": "run_g", "status": "completed", "completed_at": "2026-12-05T00:00:00+00:00"}]
    answers = [{"query_text": "crm price", "engine_name": "Perplexity", "is_live": True, "status": "SUCCESS",
                "raw_response": "Acme", "citations": ["https://acme.io/pricing/", "https://www.acme.io/pricing?a=1"]},
               {"query_text": "crm inbox", "engine_name": "ChatGPT", "is_live": True, "status": "SUCCESS",
                "raw_response": "x", "citations": [{"url": "https://acme.io/pricing"}, "https://other.com/"]}]
    monkeypatch.setattr(competitive, "audits_for_hosts", lambda *a, **k: audits)
    monkeypatch.setattr(geo_pages, "audits_for_hosts", lambda *a, **k: audits)
    monkeypatch.setattr(competitive, "_load_report", lambda org, aid: {"geo_benchmark_report": {"evaluations": answers}})
    monkeypatch.setattr(geo_pages, "_crawl_pages", lambda aid: [
        PageEvidence(url="https://acme.io/pricing", body_text=BODY), PageEvidence(url="https://acme.io/about", body_text="")])
    geo_pages._CACHE.clear()
    c = _client()
    pid = c.post("/api/v1/projects", json={"primary_domain": "acme.io"}).json()["project_id"]
    body = c.get(f"/api/v1/projects/{pid}/geo/pages").json()
    assert body["status"] == "DERIVED" and body["citations"]["answers"] == 2 and body["citations"]["pages_cited"] == 1
    page = body["pages"][0]
    assert page["path"] == "/pricing" and page["ai_citations"] == 2  # counted once per answer
    assert page["cited_by_engines"] == ["ChatGPT", "Perplexity"]
    assert page["passages"] >= 1 and page["avg_passage_score"] is not None
    assert body["passages"]["pages_with_text"] == 1
