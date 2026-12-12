"""Cookie-authenticated writes are refused from foreign origins; same-origin and non-browser calls pass."""
from __future__ import annotations

import uuid

from fastapi.testclient import TestClient


def _client():
    from app.main import app

    c = TestClient(app)
    r = c.post("/api/v1/auth/signup", json={"full_name": "CSRF Owner", "email": f"csrf_{uuid.uuid4().hex[:10]}@example.com",
                                            "password": "OwnerPass1", "organization_name": f"CSRF {uuid.uuid4().hex[:6]}"})
    assert r.status_code == 200, r.text
    return c


def test_foreign_origin_refused():
    c = _client()
    r = c.post("/api/v1/projects", json={"primary_domain": "csrf-test.com"}, headers={"Origin": "https://evil.example"})
    assert r.status_code == 403
    r = c.post("/api/v1/projects", json={"primary_domain": "csrf-test.com"}, headers={"Origin": "null"})
    assert r.status_code == 403
    r = c.post("/api/v1/projects", json={"primary_domain": "csrf-test.com"},
               headers={"Referer": "https://evil.example/page"})
    assert r.status_code == 403


def test_same_origin_and_allowed_frontend_pass():
    c = _client()
    ok = c.post("/api/v1/projects", json={"primary_domain": f"a-{uuid.uuid4().hex[:6]}.com"},
                headers={"Origin": "http://testserver"})
    assert ok.status_code != 403, ok.text
    ok = c.post("/api/v1/projects", json={"primary_domain": f"b-{uuid.uuid4().hex[:6]}.com"},
                headers={"Origin": "http://localhost:5173"})
    assert ok.status_code != 403, ok.text


def test_no_cookie_or_no_origin_unaffected():
    from app.main import app

    anon = TestClient(app)
    r = anon.post("/api/v1/auth/login", json={"email": "x@example.com", "password": "nope"},
                  headers={"Origin": "https://evil.example"})
    assert r.status_code != 403 or "Cross-site" not in r.text
    c = _client()
    r = c.post("/api/v1/projects", json={"primary_domain": f"c-{uuid.uuid4().hex[:6]}.com"})
    assert r.status_code != 403
