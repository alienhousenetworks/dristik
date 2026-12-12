"""/analytics/collect: the site key decides the organization; body org_id is ignored."""
from __future__ import annotations

import json
import uuid

import pytest
from fastapi.testclient import TestClient


@pytest.fixture(autouse=True)
def registry(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKSPACE_REGISTRY_DB", str(tmp_path / "projects.db"))


def _owner():
    from app.main import app

    c = TestClient(app)
    r = c.post("/api/v1/auth/signup", json={"full_name": "Collect Owner", "email": f"col_{uuid.uuid4().hex[:10]}@example.com",
                                            "password": "OwnerPass1", "organization_name": f"COL {uuid.uuid4().hex[:6]}"})
    assert r.status_code == 200, r.text
    project = c.post("/api/v1/projects", json={"primary_domain": f"shop-{uuid.uuid4().hex[:6]}.com"}).json()
    key = c.post(f"/api/v1/projects/{project['project_id']}/site-keys", json={"label": "prod"}).json()["site_key"]
    return c, project, key


def _anon(c):
    return TestClient(c.app)


def test_missing_and_unknown_keys_rejected():
    c, project, _ = _owner()
    anon = _anon(c)
    body = {"org_id": project["org_id"] if "org_id" in project else "org_x", "domain": project["primary_domain"],
            "event_name": "page_view", "page_url": f"https://{project['primary_domain']}/"}
    assert anon.post("/api/v1/analytics/collect", json=body).status_code == 401
    assert anon.post("/api/v1/analytics/collect", json={**body, "site_key": "dsk_not_real"}).status_code == 401


def test_sdk_single_event_text_plain_accepted():
    c, project, key = _owner()
    domain = project["primary_domain"]
    body = {"site_key": key, "event_id": uuid.uuid4().hex, "event_name": "page_view",
            "page_url": f"https://{domain}/pricing", "domain": domain}
    r = _anon(c).post("/api/v1/analytics/collect", content=json.dumps(body),
                      headers={"content-type": "text/plain;charset=UTF-8"})
    assert r.status_code == 202, r.text
    assert r.json()["events_accepted"] == 1


def test_key_cannot_write_for_another_hostname():
    c, _, key = _owner()
    r = _anon(c).post("/api/v1/analytics/collect", json={
        "site_key": key, "event_name": "page_view", "page_url": "https://victim-site.com/", "domain": "victim-site.com"})
    assert r.status_code == 403


def test_batch_shape_and_cap():
    c, project, key = _owner()
    domain = project["primary_domain"]
    ok = _anon(c).post("/api/v1/analytics/collect", json={
        "site_key": key, "org_id": "org_someone_else", "domain": domain,
        "events": [{"event_id": uuid.uuid4().hex, "event_name": "page_view", "url": f"https://{domain}/a"},
                   {"event_id": uuid.uuid4().hex, "event_name": "page_view", "url": "https://evil.example/b"}]})
    assert ok.status_code == 202, ok.text
    assert ok.json()["events_accepted"] == 1 and ok.json()["events_rejected"] == 1

    too_many = _anon(c).post("/api/v1/analytics/collect", json={
        "site_key": key, "events": [{"event_name": "page_view", "url": f"https://{domain}/"}] * 101})
    assert too_many.status_code == 413
