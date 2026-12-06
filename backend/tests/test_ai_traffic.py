"""First-party AI referral traffic: site-key ingest, attribution and the project dashboard."""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient


@pytest.fixture(autouse=True)
def registry(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKSPACE_REGISTRY_DB", str(tmp_path / "projects.db"))


def _client():
    from app.main import app

    c = TestClient(app)
    r = c.post("/api/v1/auth/signup", json={"full_name": "Traffic Owner", "email": f"ait_{uuid.uuid4().hex[:10]}@example.com",
                                            "password": "OwnerPass1", "organization_name": f"AIT {uuid.uuid4().hex[:6]}"})
    assert r.status_code == 200, r.text
    return c


def _setup(c):
    pid = c.post("/api/v1/projects", json={"primary_domain": f"shop-{uuid.uuid4().hex[:6]}.com"}).json()
    created = c.post(f"/api/v1/projects/{pid['project_id']}/site-keys", json={"label": "prod"})
    assert created.status_code == 201, created.text
    return pid, created.json()


def _send(c, key, domain, name="page_view", **extra):
    body = {"site_key": key, "event_id": uuid.uuid4().hex, "event_name": name, "page_url": f"https://{domain}/p",
            "domain": domain, "consent_granted": True, **extra}
    # The SDK sends JSON as text/plain (a CORS simple request).
    return TestClient(c.app).post("/api/v1/enterprise/ingest/events", content=json.dumps(body),
                                  headers={"content-type": "text/plain;charset=UTF-8"})


def test_dashboard_states_and_attribution():
    c = _client()
    project = c.post("/api/v1/projects", json={"primary_domain": f"shop-{uuid.uuid4().hex[:6]}.com"}).json()
    pid, domain = project["project_id"], project["primary_domain"]
    assert c.get(f"/api/v1/projects/{pid}/ai-traffic").json()["status"] == "NOT_CONFIGURED"

    key = c.post(f"/api/v1/projects/{pid}/site-keys", json={}).json()
    assert key["site_key"].startswith("dsk_") and key["site_key"] in key["snippet"]
    assert c.get(f"/api/v1/projects/{pid}/ai-traffic").json()["status"] == "NOT_MEASURED"

    k = key["site_key"]
    # AI visitor converts; a direct visitor does not count as AI.
    assert _send(c, k, domain, visitor_id="v1", session_id="s1", http_referrer="https://chatgpt.com/").status_code == 200
    assert _send(c, k, domain, "purchase", visitor_id="v1", session_id="s1", value=120, currency="USD",
                 order_id="o-1").status_code == 200
    _send(c, k, domain, visitor_id="v2", session_id="s2", http_referrer="")
    _send(c, k, domain, visitor_id="v3", session_id="s3", page_url=f"https://{domain}/x?utm_source=perplexity")

    body = c.get(f"/api/v1/projects/{pid}/ai-traffic?period_days=7").json()
    assert body["status"] == "MEASURED"
    assert body["kpis"]["sessions"]["value"] == 3 and body["kpis"]["ai_sessions"]["value"] == 2
    assert body["not_attributable_sessions"] == 1
    assert body["kpis"]["ai_revenue"]["value"] == 120.0 and body["kpis"]["ai_conversions"]["value"] == 1
    plats = {p["platform"]: p for p in body["by_platform"]}
    assert plats["ChatGPT"]["revenue"] == 120.0 and plats["ChatGPT"]["detected_by"] == {"OBSERVED_REFERRER": 1}
    assert plats["Perplexity"]["detected_by"] == {"OBSERVED_UTM": 1}
    assert body["currency"] == "USD"


def test_ingest_rejects_wrong_host_unknown_and_revoked_keys():
    c = _client()
    project, key = _setup(c)
    k, domain = key["site_key"], project["primary_domain"]
    assert _send(c, k, "evil.example").status_code == 403
    assert _send(c, k, domain, page_url="https://evil.example/").status_code == 403
    assert _send(c, "dsk_nope", domain).status_code == 401
    assert _send(c, "", domain).status_code == 401
    assert c.delete(f"/api/v1/projects/{project['project_id']}/site-keys/{k}").status_code == 204
    assert _send(c, k, domain).status_code == 401


def test_payload_org_id_is_ignored_and_ids_are_namespaced():
    """A key for one tenant can never write into another tenant, nor collide with its ids."""
    a, b = _client(), _client()
    pa, ka = _setup(a)
    pb, kb = _setup(b)
    shared = {"visitor_id": "same", "session_id": "same", "event_id": "same-id",
              "http_referrer": "https://perplexity.ai/"}
    assert _send(a, ka["site_key"], pa["primary_domain"], org_id="someone-else", **shared).status_code == 200
    assert _send(b, kb["site_key"], pb["primary_domain"], **shared).json()["deduplicated"] is False
    for c, p in ((a, pa), (b, pb)):
        assert c.get(f"/api/v1/projects/{p['project_id']}/ai-traffic").json()["kpis"]["ai_sessions"]["value"] == 1
    assert b.get(f"/api/v1/projects/{pa['project_id']}/ai-traffic").status_code == 404
    assert b.get(f"/api/v1/projects/{pa['project_id']}/site-keys").status_code == 404


def test_backdated_events_land_now():
    c = _client()
    project, key = _setup(c)
    old = (datetime.now(timezone.utc) - timedelta(days=60)).isoformat()
    _send(c, key["site_key"], project["primary_domain"], event_ts_utc=old, http_referrer="https://chatgpt.com/")
    body = c.get(f"/api/v1/projects/{project['project_id']}/ai-traffic?period_days=7").json()
    assert body["kpis"]["ai_sessions"]["value"] == 1


def test_bad_inputs():
    c = _client()
    project, _ = _setup(c)
    pid = project["project_id"]
    assert c.get(f"/api/v1/projects/{pid}/ai-traffic?period_days=5").status_code in (400, 422)
    assert c.get(f"/api/v1/projects/{pid}/ai-traffic?model=linear").status_code in (400, 422)
    assert TestClient(c.app).post("/api/v1/enterprise/ingest/events", content="not json").status_code == 400
    assert c.patch(f"/api/v1/projects/{pid}", json={"reporting_currency": "EUR"}).json()["reporting_currency"] == "EUR"
