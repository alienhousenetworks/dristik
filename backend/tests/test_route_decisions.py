"""Every customer route has a screen, an Explore form, a recorded decision, or is retired with sunset headers."""
from __future__ import annotations

import subprocess
import sys
import uuid
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]


def _client():
    from app.main import app

    c = TestClient(app)
    r = c.post("/api/v1/auth/signup", json={"full_name": "Route Owner", "email": f"route_{uuid.uuid4().hex[:10]}@example.com",
                                            "password": "OwnerPass1", "organization_name": f"Route {uuid.uuid4().hex[:6]}"})
    assert r.status_code == 200, r.text
    return c


def test_every_customer_route_has_a_screen_or_a_decision():
    if not (ROOT / "frontend" / "src").is_dir():
        import pytest

        pytest.skip("frontend sources not present")
    out = subprocess.run([sys.executable, str(ROOT / "scripts" / "api_frontend_parity.py"), "--check"],
                         capture_output=True, text=True, timeout=600)
    assert out.returncode == 0, out.stdout[-4000:] + out.stderr[-2000:]


def test_retired_routes_are_deprecated_and_send_sunset_headers():
    from app.main import app

    paths = app.openapi()["paths"]
    assert paths["/api/v1/integrations/status"]["get"].get("deprecated") is True
    assert paths["/api/v1/ai-connections"]["get"].get("deprecated") is True
    # The prefixed path the screen uses stays current.
    assert not paths["/api/v1/connect/ai-connections"]["get"].get("deprecated")

    c = _client()
    r = c.get("/api/v1/integrations/status")
    assert r.status_code == 200
    assert r.headers["sunset"] == "Wed, 31 Mar 2027 00:00:00 GMT"
    assert r.headers["deprecation"].startswith("@")
    assert 'rel="successor-version"' in r.headers["link"]
    assert "sunset" not in c.get("/api/v1/connect/ai-connections").headers


def test_cancel_no_longer_relabels_a_finished_execution():
    from app.ask_ai import store

    c = _client()
    pid = c.post("/api/v1/projects", json={"primary_domain": "acme.io"}).json()["project_id"]
    me = c.get("/api/v1/auth/me").json()["user"]
    org = me.get("org_id") or me["organization"]["org_id"]
    ex = store.create_execution(org, pid, me.get("user_id") or me["id"], "audit the homepage", [], {"summary": "done"})

    r = c.post(f"/api/v1/projects/{pid}/ask-ai/executions/{ex['execution_id']}/cancel")
    assert r.status_code == 409
    assert store.list_executions(org, pid)[0]["status"] == "completed"
    assert c.post(f"/api/v1/projects/{pid}/ask-ai/executions/aex_missing/cancel").status_code == 404
