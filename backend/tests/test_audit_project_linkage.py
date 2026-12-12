"""Audits belong to projects: explicit links on create, host-based auto-linking, and project filters."""
from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKSPACE_REGISTRY_DB", str(tmp_path / "projects.db"))
    from app.core.config import settings
    from app.workers.queue import task_queue

    # Never execute the audit itself: these tests are about linkage, not crawling.
    monkeypatch.setattr(settings, "ENFORCE_CREDITS", False, raising=False)
    monkeypatch.setattr(task_queue, "enqueue_job", lambda *a, **k: "job_test")
    monkeypatch.setattr(task_queue, "process_one", lambda *a, **k: None)
    from app.main import app

    c = TestClient(app)
    r = c.post(
        "/api/v1/auth/signup",
        json={
            "full_name": "Link Owner",
            "email": f"link_{uuid.uuid4().hex[:10]}@example.com",
            "password": "OwnerPass1",
            "organization_name": f"Link {uuid.uuid4().hex[:6]}",
        },
    )
    assert r.status_code == 200, r.text
    return c


def _project(c: TestClient, domain: str) -> str:
    r = c.post("/api/v1/projects", json={"primary_domain": domain})
    assert r.status_code in (200, 201), r.text
    return r.json()["project_id"]


def _audit(c: TestClient, url: str, project_id: str | None = None):
    body = {"website_url": url, "audit_tier": "basic", "max_crawl_pages": 1}
    if project_id:
        body["project_id"] = project_id
    return c.post("/api/v1/analyses", json=body)


def test_explicit_project_link_is_stored(client):
    pid = _project(client, "acme-link.io")
    r = _audit(client, "https://acme-link.io", pid)
    assert r.status_code == 200, r.text
    assert r.json()["project_id"] == pid


def test_subdomain_of_project_domain_is_accepted(client):
    pid = _project(client, "acme-sub.io")
    r = _audit(client, "https://blog.acme-sub.io", pid)
    assert r.status_code == 200, r.text
    assert r.json()["project_id"] == pid


def test_foreign_domain_for_project_is_rejected(client):
    pid = _project(client, "acme-own.io")
    r = _audit(client, "https://someone-else.io", pid)
    assert r.status_code == 422
    assert "not a domain of this project" in r.json()["detail"]


def test_unknown_project_is_404(client):
    r = _audit(client, "https://acme-x.io", "prj_does_not_exist")
    assert r.status_code == 404


def test_audit_auto_links_to_owning_project(client):
    pid = _project(client, "acme-auto.io")
    r = _audit(client, "https://www.acme-auto.io/")
    assert r.status_code == 200, r.text
    assert r.json()["project_id"] == pid


def test_audit_without_matching_project_stays_unlinked(client):
    _project(client, "acme-other.io")
    r = _audit(client, "https://nobody-owns-this.io")
    assert r.status_code == 200, r.text
    assert r.json()["project_id"] is None


def test_list_filters_by_project(client):
    a = _project(client, "alpha-list.io")
    b = _project(client, "beta-list.io")
    ra = _audit(client, "https://alpha-list.io", a).json()["analysis_id"]
    rb = _audit(client, "https://beta-list.io", b).json()["analysis_id"]

    ids_a = {s["analysis_id"] for s in client.get("/api/v1/analyses", params={"project_id": a}).json()}
    ids_b = {s["analysis_id"] for s in client.get("/api/v1/analyses", params={"project_id": b}).json()}
    assert ra in ids_a and rb not in ids_a
    assert rb in ids_b and ra not in ids_b


def test_list_with_foreign_project_is_404(client):
    assert client.get("/api/v1/analyses", params={"project_id": "prj_nope"}).status_code == 404


def test_repository_summaries_include_legacy_rows_but_not_other_projects(tmp_path):
    from app.db.repository import AuditRepository
    from app.domain.models import AnalysisRun

    repo = AuditRepository(db_path=str(tmp_path / "audits.db"))
    now = "2026-12-12T00:00:00"

    def run(aid: str, url: str, pid: str | None):
        repo.save_run(AnalysisRun(analysis_id=aid, org_id="org_linktest", project_id=pid, website_url=url,
                                  created_at=now, updated_at=now))

    run("run_linked", "https://acme.io", "prj_a")
    run("run_legacy", "https://acme.io", None)
    run("run_other_project", "https://acme.io", "prj_b")
    run("run_other_domain", "https://elsewhere.io", None)

    ids = {r["analysis_id"] for r in repo.list_run_summaries("org_linktest", domains=["acme.io"], project_id="prj_a")}
    assert ids == {"run_linked", "run_legacy"}

    # A later save must not move an audit to another project.
    run("run_linked", "https://acme.io", "prj_b")
    ids = {r["analysis_id"] for r in repo.list_run_summaries("org_linktest", domains=["acme.io"], project_id="prj_a")}
    assert "run_linked" in ids
