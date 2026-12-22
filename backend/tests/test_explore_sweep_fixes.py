"""Fixes found by calling every operation on the Explore ("More capabilities") page."""
from __future__ import annotations

import uuid

from fastapi.testclient import TestClient


def _owner():
    from app.main import app

    c = TestClient(app)
    r = c.post("/api/v1/auth/signup", json={"full_name": "Sweep Owner", "email": f"sw_{uuid.uuid4().hex[:10]}@example.com",
                                            "password": "OwnerPass1", "organization_name": f"Sweep {uuid.uuid4().hex[:6]}"})
    assert r.status_code == 200, r.text
    pid = c.post("/api/v1/projects", json={"primary_domain": "acme.io"}).json()["project_id"]
    return c, pid


def test_external_authority_accepts_the_callers_own_project_id_but_not_another_orgs():
    c, pid = _owner()
    assert c.get("/api/v1/external-authority/coverage", params={"project_id": pid, "domain": "acme.io"}).status_code == 200
    assert c.get("/api/v1/external-authority/jobs", params={"project_id": pid}).status_code == 200
    other, other_pid = _owner()
    assert c.get("/api/v1/external-authority/jobs", params={"project_id": other_pid}).status_code == 403


def test_drift_compare_returns_findings_for_the_page():
    c, _ = _owner()
    r = c.post("/api/v1/seo/drift/compare", json={
        "baseline_page": {"url": "https://acme.io/", "title": "Acme CRM", "schema": [{"@type": "Organization"}]},
        "current_page": {"url": "https://acme.io/", "title": "Acme CRM", "schema": []},
    })
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["url"] == "https://acme.io/" and body["count"] == len(body["findings"])


def test_content_brief_without_competitor_pages_says_it_is_a_template():
    c, _ = _owner()
    r = c.post("/api/v1/seo/content-brief/generate", json={"target_keyword": "crm software"})
    assert r.status_code == 200, r.text
    assert r.json()["basis"] == "template" and r.json()["basis_note"]


def test_geo_pipeline_without_engines_is_424_not_500(monkeypatch):
    from app.geo import pipeline_runner

    async def no_engines(**_):
        raise pipeline_runner.EnginesNotConfigured("No configured live AI answer engines; no GEO snapshot was created.")

    monkeypatch.setattr(pipeline_runner.geo_pipeline_runner, "execute_live_pipeline", no_engines)
    c, _ = _owner()
    r = c.post("/api/v1/geo-pipeline/run", json={"domain": "acme.io", "brand_name": "Acme", "industry": "software"})
    assert r.status_code == 424, r.text
    assert r.json()["detail"]["code"] == "AI_ENGINES_NOT_CONFIGURED"


def test_fixed_choice_fields_publish_their_values():
    from app.main import app

    schemas = app.openapi()["components"]["schemas"]
    enums = {name: (s.get("properties") or {}) for name, s in schemas.items()}
    found = [p.get("enum") for props in enums.values() for p in props.values() if p.get("enum") == ["approved", "rejected"]]
    assert found, "workflow approval decision should list approved/rejected"
