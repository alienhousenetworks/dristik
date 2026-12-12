"""/health stays a liveness probe; /health/ready reports real dependencies and fails with 503."""
from __future__ import annotations

from fastapi.testclient import TestClient


def test_ready_reports_checks_when_started():
    from app.main import app

    with TestClient(app) as c:  # runs lifespan: worker queue and scheduler start
        r = c.get("/health/ready")
        body = r.json()
        assert set(body["checks"]) == {"database", "storage", "worker_queue", "scheduler"}
        assert body["checks"]["database"]["ok"] is True
        assert r.status_code == (200 if all(v["ok"] for v in body["checks"].values()) else 503)
        assert c.get("/health").json()["status"] == "healthy"


def test_ready_is_503_when_database_down(monkeypatch):
    from app.db import session
    from app.main import app

    def boom(*a, **k):
        raise session.DatabaseConnectionError("down")

    monkeypatch.setattr(session, "verify_database_connection", boom)
    r = TestClient(app).get("/health/ready")
    assert r.status_code == 503
    assert r.json()["checks"]["database"] == {"ok": False, "error": "DatabaseConnectionError"}
