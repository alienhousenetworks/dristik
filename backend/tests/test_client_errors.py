"""Frontend error reports are stored once per distinct error, counted, rate-limited and listed for staff."""
from __future__ import annotations

import uuid

from fastapi.testclient import TestClient


def _client():
    from app.main import app

    return TestClient(app)


def test_report_is_stored_counted_and_strips_query_strings(monkeypatch):
    from app.api.routes.platform import client_errors as route
    from app.data_platform import client_errors

    route._seen.clear()
    c = _client()
    msg = f"Cannot read properties of undefined (reading 'x') {uuid.uuid4().hex[:6]}"
    body = {"kind": "render", "message": msg, "stack": "TypeError\n    at Panel (Panel.tsx:10:5)", "url": "/p/prj_1/seo?token=secret#x"}
    r1 = c.post("/api/v1/client-errors", json=body)
    r2 = c.post("/api/v1/client-errors", json=body)
    assert r1.status_code == 202 and r1.json()["fingerprint"] == r2.json()["fingerprint"]
    row = next(e for e in client_errors.recent(500, 1) if e["message"] == msg)
    assert row["count"] == 2 and row["url"] == "/p/prj_1/seo" and "secret" not in (row["url"] or "")


def test_reports_are_rate_limited_per_address():
    from app.api.routes.platform import client_errors as route

    route._seen.clear()
    c = _client()
    codes = [c.post("/api/v1/client-errors", json={"kind": "error", "message": f"boom {i}", "url": "/"}).status_code
             for i in range(route._PER_IP + 1)]
    assert codes[-1] == 429 and set(codes[:-1]) == {202}
    route._seen.clear()


def test_listing_is_staff_only():
    c = _client()
    r = c.post("/api/v1/auth/signup", json={"full_name": "Err Owner", "email": f"err_{uuid.uuid4().hex[:10]}@example.com",
                                            "password": "OwnerPass1", "organization_name": f"Err {uuid.uuid4().hex[:6]}"})
    assert r.status_code == 200
    assert c.get("/api/v1/client-errors").status_code == 403


def test_capability_status_reports_error_reporting(monkeypatch):
    from app.data_platform import capability_status

    monkeypatch.delenv("SENTRY_DSN", raising=False)
    cap = next(c for c in capability_status.compute("org_x")["capabilities"] if c["capability_id"] == "platform.error_reporting")
    assert cap["status"] == capability_status.DEGRADED and "SENTRY_DSN" in cap["detail"]
