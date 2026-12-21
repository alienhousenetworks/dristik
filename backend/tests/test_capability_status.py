"""Capability status is computed from real executions, never from configuration alone."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.data_platform import capability_status as cs
from app.research import rank_tracking
from tests.test_rank_tracking import _setup, provider  # noqa: F401  (fixture re-export)


def _by_id(org):
    return {c["capability_id"]: c for c in cs.compute(org)["capabilities"]}


def test_statuses_follow_real_executions(provider, monkeypatch):  # noqa: F811
    monkeypatch.delenv("RESEND_API_KEY", raising=False)
    monkeypatch.setattr("app.core.config.settings.SMTP_HOST", None, raising=False)
    c, pid, org = _setup()
    caps = _by_id(org)
    assert caps["platform.database"]["status"] == "OPERATIONAL"
    assert caps["platform.email"]["status"] == "NOT_CONFIGURED"
    # Tracked keywords but no check yet: set up, not operational.
    assert caps["seo.rank_tracking"]["status"] == "READY"
    assert caps["geo.scheduled_monitoring"]["status"] == "NOT_CONFIGURED"
    assert caps["integrations.analytics"]["status"] == "NOT_CONNECTED"

    rank_tracking.run_project(org, pid, force=True)
    assert _by_id(org)["seo.rank_tracking"]["status"] == "OPERATIONAL"

    rank_tracking.get_store().mark_run(org, pid, "BUDGET_EXCEEDED", "Daily budget reached.")
    assert _by_id(org)["seo.rank_tracking"]["status"] == "DEGRADED"


def test_heartbeat_fresh_and_stale(provider, monkeypatch):  # noqa: F811
    _, _, org = _setup()
    cs.beat("worker", "test")
    assert _by_id(org)["platform.worker"]["status"] == "OPERATIONAL"
    stale = datetime.now(timezone.utc) + timedelta(minutes=10)
    monkeypatch.setattr(cs, "_now", lambda: stale)
    assert _by_id(org)["platform.worker"]["status"] == "FAILED"


def test_geo_schedule_failures_surface(provider, monkeypatch):  # noqa: F811
    from app.db.geo_schema import GEOStore
    from app.geo.monitoring import GEOMonitoringEngine

    _, _, org = _setup()
    import tempfile, os
    store = GEOStore(db_path=os.path.join(tempfile.mkdtemp(), "geo.db"))
    monkeypatch.setattr("app.db.geo_schema.get_geo_store", lambda: store)
    s = GEOMonitoringEngine(store=store).create_schedule(tenant_id=org, domain="acme.io")
    assert _by_id(org)["geo.scheduled_monitoring"]["status"] == "READY"
    s.last_run_status, s.last_run_at, s.last_run_detail = "FAILED", datetime.now(timezone.utc).isoformat(), "no providers"
    store.save_schedule(s)
    cap = _by_id(org)["geo.scheduled_monitoring"]
    assert cap["status"] == "FAILED" and "no providers" in cap["detail"]


def test_endpoint(provider):  # noqa: F811
    c, _, _ = _setup()
    body = c.get("/api/v1/platform/capabilities").json()
    assert body["capabilities"] and "method" in body and sum(body["summary"].values()) == len(body["capabilities"])


def test_sqlite_in_production_is_degraded(provider, monkeypatch):  # noqa: F811
    _, _, org = _setup()
    monkeypatch.setattr("app.core.config.settings.ENVIRONMENT", "production", raising=False)
    monkeypatch.setattr("app.db.compat.postgres_enabled", lambda: False)
    cap = _by_id(org)["platform.database"]
    assert cap["status"] == "DEGRADED" and "sqlite_to_postgres" in cap["detail"]
