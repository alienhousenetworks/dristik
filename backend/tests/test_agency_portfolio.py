"""Agency portfolio over projects: add (creates project), real rows, archive/restore, tenant isolation."""
from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKSPACE_REGISTRY_DB", str(tmp_path / "projects.db"))
    from app.main import app

    return TestClient(app)


def _signup(c):
    r = c.post("/api/v1/auth/signup", json={"full_name": "Ag Owner", "email": f"ag_{uuid.uuid4().hex[:10]}@example.com",
                                            "password": "OwnerPass1", "organization_name": f"Ag {uuid.uuid4().hex[:6]}"})
    assert r.status_code == 200, r.text


def test_add_list_archive_restore(client):
    _signup(client)
    row = client.post("/api/v1/intelligence/agency/clients", json={"client_name": "Acme", "domain": "https://www.Acme.io/"}).json()
    assert row["domain"] == "acme.io" and row["status"] == "NO_AUDIT"
    assert row["site_health"] is None and row["last_audit_at"] is None  # nothing invented
    assert client.post("/api/v1/intelligence/agency/clients", json={"client_name": "Bad", "domain": "10.0.0.1"}).status_code == 400

    s = client.get("/api/v1/intelligence/agency").json()
    assert [c["name"] for c in s["clients"]] == ["Acme"]
    assert s["totals"]["average_site_health"] == {"value": None, "clients_measured": 0, "clients": 1}
    # the client is a real project
    assert any(p["project_id"] == row["project_id"] for p in client.get("/api/v1/projects").json()["projects"])

    assert client.delete(f"/api/v1/intelligence/agency/clients/{row['project_id']}").json()["archived"] is True
    s = client.get("/api/v1/intelligence/agency").json()
    assert s["clients"] == [] and s["archived"][0]["project_id"] == row["project_id"]
    client.post(f"/api/v1/intelligence/agency/clients/{row['project_id']}/restore")
    assert len(client.get("/api/v1/intelligence/agency").json()["clients"]) == 1


def test_other_org_cannot_touch_client(client):
    _signup(client)
    pid = client.post("/api/v1/intelligence/agency/clients", json={"client_name": "Acme", "domain": "acme.io"}).json()["project_id"]
    client.cookies.clear()
    _signup(client)
    assert client.get("/api/v1/intelligence/agency").json()["clients"] == []
    assert client.delete(f"/api/v1/intelligence/agency/clients/{pid}").status_code == 404
