"""Scheduled GEO monitoring actually executes: dispatch, exactly-once claiming, pause, failure isolation, API."""
from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.db.geo_schema import GEOStore
from app.domain.enums import UserRole
from app.geo import schedule_runner
from app.geo.monitoring import GEOMonitoringEngine
from app.identity.authorizer import UserIdentity
from app.identity.deps import get_current_user
from app.main import app


class FakeAudit:
    def __init__(self, status):
        self.status = status

    def model_dump(self):
        return {"status": self.status, "limitations": ["provider chatgpt not configured"] if self.status != "completed" else []}


class FakeOrchestrator:
    calls: list = []
    outcome = "completed"

    def __init__(self, **kw):
        FakeOrchestrator.calls.append(kw)
        self.audit_id = f"geo_{uuid.uuid4().hex[:8]}"
        self.audit = FakeAudit(FakeOrchestrator.outcome)

    async def run(self):
        if FakeOrchestrator.outcome == "raise":
            raise RuntimeError("provider exploded")
        return {"audit": self.audit.model_dump()}


@pytest.fixture
def store(tmp_path, monkeypatch):
    s = GEOStore(db_path=str(tmp_path / "geo_sched.db"))
    monkeypatch.setattr("app.geo.schedule_runner.get_geo_store", lambda: s)
    monkeypatch.setattr("app.routers.geo_router.get_geo_store", lambda: s)
    monkeypatch.setattr("app.geo.orchestrator.GEOAuditOrchestrator", FakeOrchestrator)
    FakeOrchestrator.calls = []
    FakeOrchestrator.outcome = "completed"
    return s


def _sched(store, cadence="daily", tenant="org_a"):
    return GEOMonitoringEngine(store=store).create_schedule(tenant_id=tenant, domain="acme.io", cadence=cadence,
                                                           platforms=["chatgpt"], max_live_calls_per_run=15)


def test_due_rules():
    from app.geo.models import GEOMonitoringSchedule

    now = datetime.now(timezone.utc)
    s = GEOMonitoringSchedule(tenant_id="t", domain="acme.io", cadence="daily")
    assert schedule_runner.is_due(s, now)
    s.last_run_at, s.last_run_status = (now - timedelta(hours=2)).isoformat(), "COMPLETED"
    assert not schedule_runner.is_due(s, now)
    s.last_run_at = (now - timedelta(days=1)).isoformat()
    assert schedule_runner.is_due(s, now)
    s.last_run_status, s.last_run_at = "RUNNING", (now - timedelta(hours=1)).isoformat()
    assert not schedule_runner.is_due(s, now) and schedule_runner.is_running(s, now)
    s.last_run_at = (now - timedelta(days=2)).isoformat()  # crashed worker: stale RUNNING claim is retried
    assert schedule_runner.is_due(s, now)
    s.enabled = False
    assert not schedule_runner.is_due(s, now)


def test_dispatch_runs_monitoring_audit_once_and_records_result(store):
    sched = _sched(store)
    out = asyncio.run(schedule_runner.run_all_due(store))
    assert [o["status"] for o in out] == ["COMPLETED"]
    kw = FakeOrchestrator.calls[0]
    assert kw["mode"] == "monitoring" and kw["target_url"] == "https://acme.io" and kw["platforms_requested"] == ["chatgpt"]
    assert kw["max_live_calls"] == 15 and kw["idempotency_key"].startswith(f"geo-schedule:{sched.schedule_id}:")
    saved = store.get_schedule("org_a", sched.schedule_id)
    assert saved.last_run_status == "COMPLETED" and saved.last_audit_id == out[0]["audit_id"] and saved.run_count == 1
    assert asyncio.run(schedule_runner.run_all_due(store)) == []  # not due again inside the window
    assert len(FakeOrchestrator.calls) == 1


def test_claim_is_exactly_once_across_workers(store):
    sched = _sched(store)
    a = store.get_schedule("org_a", sched.schedule_id)
    b = store.get_schedule("org_a", sched.schedule_id)  # second worker read the same row
    assert schedule_runner.claim(store, a) is True
    assert schedule_runner.claim(store, b) is False


def test_paused_schedule_never_runs(store):
    sched = _sched(store)
    sched.enabled = False
    store.save_schedule(sched)
    assert asyncio.run(schedule_runner.run_all_due(store)) == []
    assert FakeOrchestrator.calls == []


@pytest.mark.parametrize("outcome,expected", [("partial", "PARTIAL"), ("failed", "FAILED"), ("raise", "FAILED")])
def test_failed_runs_are_recorded_not_hidden(store, outcome, expected):
    sched = _sched(store)
    FakeOrchestrator.outcome = outcome
    out = asyncio.run(schedule_runner.run_all_due(store))
    saved = store.get_schedule("org_a", sched.schedule_id)
    assert out[0]["status"] == expected and saved.last_run_status == expected and saved.last_run_detail


def test_failure_in_one_schedule_does_not_stop_others(store, monkeypatch):
    _sched(store, tenant="org_a")
    _sched(store, tenant="org_b")
    real = schedule_runner.run_schedule
    seen = []

    async def flaky(sched, st=None, **kw):
        seen.append(sched.tenant_id)
        if len(seen) == 1:
            raise RuntimeError("boom")
        return await real(sched, st, **kw)

    monkeypatch.setattr(schedule_runner, "run_schedule", flaky)
    out = asyncio.run(schedule_runner.run_all_due(store))
    assert len(seen) == 2 and len(out) == 1


def _user(org):
    ident = UserIdentity(user_id=f"usr_{uuid.uuid4().hex[:6]}", org_id=org, email="u@example.com", role=UserRole.OWNER)
    app.dependency_overrides[get_current_user] = lambda: ident


def test_schedule_api_pause_run_delete_and_isolation(store):
    try:
        c = TestClient(app)
        _user("org_api")
        sid = c.post("/api/v1/geo/monitoring/schedules", json={"domain": "acme.io", "cadence": "daily"}).json()["schedule"]["schedule_id"]
        listed = c.get("/api/v1/geo/monitoring/schedules").json()["schedules"][0]
        assert listed["next_run_at"] and listed["last_run_status"] is None
        paused = c.patch(f"/api/v1/geo/monitoring/schedules/{sid}", json={"enabled": False, "cadence": "weekly"}).json()["schedule"]
        assert paused["enabled"] is False and paused["cadence"] == "weekly" and paused["next_run_at"] is None
        assert c.patch(f"/api/v1/geo/monitoring/schedules/{sid}", json={"cadence": "hourly"}).status_code == 422
        r = c.post(f"/api/v1/geo/monitoring/schedules/{sid}/run")
        assert r.status_code == 202  # background task runs inside TestClient
        assert store.get_schedule("org_api", sid).last_run_status == "COMPLETED"
        _user("org_other")
        assert c.patch(f"/api/v1/geo/monitoring/schedules/{sid}", json={"enabled": True}).status_code == 404
        assert c.delete(f"/api/v1/geo/monitoring/schedules/{sid}").status_code == 404
        _user("org_api")
        assert c.delete(f"/api/v1/geo/monitoring/schedules/{sid}").status_code == 204
        assert c.get("/api/v1/geo/monitoring/schedules").json()["schedules"] == []
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def test_run_is_cut_to_the_checks_left_and_skipped_when_none_are(store, monkeypatch):
    from app.domain.commercial import plan_limits

    left = {"n": 4}
    monkeypatch.setattr(plan_limits, "citation_allowance",
                        lambda org, wanted: {"allowed": min(wanted, left["n"]), "reason": f"{left['n']} checks left."})
    _sched(store, tenant="org_a")
    assert asyncio.run(schedule_runner.run_all_due(store))[0]["status"] == "COMPLETED"
    assert FakeOrchestrator.calls[0]["max_live_calls"] == 4
    left["n"] = 0
    sched = _sched(store, tenant="org_b")
    assert asyncio.run(schedule_runner.run_all_due(store))[0]["status"] == "SKIPPED"
    assert len(FakeOrchestrator.calls) == 1 and "0 checks left" in store.get_schedule("org_b", sched.schedule_id).last_run_detail
