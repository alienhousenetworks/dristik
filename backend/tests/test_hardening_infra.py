"""Regression tests for the SaaS hardening pass: job queue, schedulers, stores and connectors with several servers."""
from __future__ import annotations

import asyncio
import json
import os
import secrets
import sqlite3
import types
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.db import compat
from app.db.compat import postgres_enabled
from app.workers.queue import DurableJobQueue

PG_URL = os.environ.get("DRISTIK_TEST_PG_URL")


def _uid(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


def _signup():
    from app.main import app

    c = TestClient(app)
    r = c.post("/api/v1/auth/signup", json={"full_name": "Infra Owner", "email": f"{_uid('infra')}@example.com",
                                            "password": "OwnerPass1", "organization_name": _uid("Infra")})
    assert r.status_code == 200, r.text
    return c, r.json()["user"]


# ------------------------------------------------------------------------------ job queue
def _queues(tmp_path, n: int = 2):
    """Queues of different worker processes on one database (always a private SQLite file)."""
    path = str(tmp_path / "jobs.db")
    out = []
    for i in range(n):
        q = DurableJobQueue(db_path=path, database_url=f"sqlite:///{path}", poll_interval=0.01)
        q.worker_id = f"worker-{i}"
        out.append(q)
    return out


def test_worker_that_lost_its_lease_cannot_finish_the_job(tmp_path):
    a, b = _queues(tmp_path)
    jid = a.enqueue_job("t.x", {})
    assert a.claim_next_job()["job_id"] == jid
    assert a.requeue_expired_leases(now=datetime.now(timezone.utc) + timedelta(hours=1))["requeued"] == 1
    assert b.claim_next_job()["job_id"] == jid
    assert a._finish_job(jid, status="completed") is False
    job = b.get_job(jid)
    assert (job["status"], job["lease_owner"]) == ("running", "worker-1")


def test_running_worker_recovers_the_jobs_of_a_dead_one(tmp_path):
    dead, alive = _queues(tmp_path)
    ran = []

    async def handler(payload):
        ran.append(payload)

    async def scenario():
        alive.register_handler("t.x", handler)
        alive.recovery_interval_seconds = 0.05
        await alive.start()  # start-up recovery is over before the other worker dies
        dead.lease_seconds = 0
        jid = dead.enqueue_job("t.x", {"n": 1})
        dead.claim_next_job()
        for _ in range(200):
            if alive.get_job(jid)["status"] == "completed":
                break
            await asyncio.sleep(0.02)
        await alive.stop()
        return alive.get_job(jid)["status"]

    assert asyncio.run(scenario()) == "completed"
    assert ran == [{"n": 1}]


def test_worker_shutdown_hands_the_job_back(tmp_path):
    q, _ = _queues(tmp_path)

    async def scenario():
        started = asyncio.Event()

        async def handler(_payload):
            started.set()
            await asyncio.sleep(60)

        q.register_handler("t.x", handler)
        jid = q.enqueue_job("t.x", {})
        await q.start()
        await asyncio.wait_for(started.wait(), 10)
        await q.stop()
        return q.get_job(jid)

    job = asyncio.run(scenario())
    assert (job["status"], job["attempts"], job["lease_owner"]) == ("queued", 0, None)


def test_failed_job_is_not_claimable_before_its_backoff(tmp_path):
    q, other = _queues(tmp_path)
    seen = []

    async def handler(_payload):
        raise ValueError("boom")

    q.register_handler("t.x", handler)
    q.enqueue_job("t.x", {})
    def polled_after(step):  # another worker looks for work after every step
        def run(*args, **kwargs):
            result = step(*args, **kwargs)
            seen.append(other.claim_next_job())
            return result
        return run

    q._write, q._finish_job = polled_after(q._write), polled_after(q._finish_job)
    assert asyncio.run(q.process_one())["status"] == "queued"
    assert seen and seen == [None] * len(seen)


def test_cancelled_audit_job_stops_the_audit():
    from app.workers.audit_status import decide_terminal_status

    out = decide_terminal_status(audit_status="running", job_status="cancelled", job_error=None, has_report=False,
                                 has_score=False, checkpoint_stage=None, stage="crawling", progress=30)
    assert out["status"] == "stopped"


def test_interrupted_audit_is_not_reported_as_failed(monkeypatch):
    from app.workers import audit_status, audit_tasks

    persisted = []

    async def cancelled(*_a, **_k):
        raise asyncio.CancelledError()

    from app.orchestration.orchestrator import orchestrator

    monkeypatch.setattr(orchestrator, "execute_analysis_pipeline", cancelled)
    monkeypatch.setattr(audit_status, "persist_pipeline_result", persisted.append)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(audit_tasks.run_audit_task({"analysis_id": "a1", "website_url": "https://example.com"}))
    assert persisted == []


# ------------------------------------------------------------------------------ scheduler
def _scheduler(store, service=None):
    from app.workers.scheduler import DristikScheduler

    s = DristikScheduler()
    s.store, s.service = store, service
    s.owner_id = _uid("owner")
    s._ensure_lock_table()
    return s


@pytest.fixture
def ext_store(tmp_path):
    from app.connectors.authority.store import ExternalStore

    return ExternalStore(str(tmp_path / f"{_uid('ext')}.db"))


def test_background_job_runs_on_one_worker_at_a_time(ext_store):
    a, b = _scheduler(ext_store), _scheduler(ext_store)

    async def scenario():
        release, runs = asyncio.Event(), []

        async def job():
            runs.append(1)
            await release.wait()

        first = a._start_background("paid_queries", "p1", job)
        await asyncio.sleep(0)
        second = b._start_background("paid_queries", "p1", job)
        release.set()
        await asyncio.gather(*a._background.values())
        return first, second, len(runs)

    assert asyncio.run(scenario()) == (True, False, 1)


def test_scheduler_with_a_dead_loop_is_not_running_and_can_restart(ext_store):
    s = _scheduler(ext_store)

    async def scenario():
        async def dies():
            raise RuntimeError("loop died")

        async def lives():
            await asyncio.sleep(60)

        s._loop = dies
        await s.start()
        await asyncio.sleep(0.01)
        dead = (s.is_running, s.status()["running"])
        s._task.exception()
        s._loop = lives
        await s.start()
        alive = s.is_running
        await s.stop()
        return dead, alive, s.is_running

    assert asyncio.run(scenario()) == ((False, False), True, False)


def test_weekly_sync_enqueues_only_customer_connected_accounts(ext_store):
    calls = []
    service = types.SimpleNamespace(enqueue=lambda *a, **k: calls.append((a, k)))
    base = {"status": "CONNECTED", "auth_mode": "oauth", "domain": "example.com", "credential_source": "account"}
    rows = [{"project_id": "p1", "provider": "google_search_console"}, {"project_id": "p2", "provider": "google_analytics_4",
            "status": "DISCONNECTED"}, {"project_id": "p3", "provider": "google_search_console", "credential_source": "platform"}]
    for r in rows:
        ext_store.upsert_connection({**base, **r})
    asyncio.run(_scheduler(ext_store, service)._run_weekly_sync())
    assert calls == [(("p1", "example.com", ["sync_gsc_data"]), {"automatic": True, "provider": "google_search_console"})]


# ------------------------------------------------------------------------------ external authority store
def test_oauth_state_is_single_use_and_abandoned_ones_are_removed(ext_store):
    future = (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat()
    ext_store.save_oauth_state("old", "p", "google", None, {}, "2020-01-01T00:00:00+00:00")
    ext_store.save_oauth_state("s1", "p", "google", None, {}, future)
    assert ext_store.consume_oauth_state("s1")["project_id"] == "p"
    assert ext_store.consume_oauth_state("s1") is None
    with ext_store._connect() as c:
        assert c.execute("SELECT COUNT(*) FROM oauth_states").fetchone()[0] == 0


def test_sync_job_of_a_dead_worker_is_claimed_again(ext_store):
    ext_store.enqueue_job({"project_id": "p", "job_type": "sync_gsc_data", "idempotency_key": "k"})
    later = datetime.now(timezone.utc) + timedelta(seconds=5)
    assert len(ext_store.claim_due_jobs(later.isoformat())) == 1
    assert ext_store.claim_due_jobs((later + timedelta(minutes=30)).isoformat()) == []
    assert len(ext_store.claim_due_jobs((later + timedelta(hours=3)).isoformat())) == 1


# ------------------------------------------------------------------------------ audit repository
def _audit_db(path: Path) -> None:
    """A database from before the per-audit keys."""
    from app.db.schema import SQLITE_SCHEMA

    old = SQLITE_SCHEMA
    for col in ("evidence_id", "claim_id", "finding_id"):
        assert f"PRIMARY KEY(analysis_id, {col})" in old
        old = old.replace(f"PRIMARY KEY(analysis_id, {col})", f"PRIMARY KEY({col})")
    with compat.connect_sqlite_file(str(path)) as c:
        c.executescript(old)
        c.execute("INSERT INTO audits (analysis_id, org_id, website_url, status) VALUES ('a1','o1','https://a.example','completed')")
        cols = {r[1]: r for r in c.execute("PRAGMA table_info(audit_findings)")}
        row = {n: "x" for n, r in cols.items() if r[3] and r[4] is None}
        row.update(finding_id="GEO-001", analysis_id="a1")
        c.execute(f"INSERT INTO audit_findings ({','.join(row)}) VALUES ({','.join('?' * len(row))})", list(row.values()))
        c.commit()
    c.close()


@pytest.mark.skipif(postgres_enabled(), reason="SQLite migration")
def test_old_databases_are_rekeyed_so_audits_do_not_share_finding_ids(tmp_path):
    from app.db.repository import AuditRepository

    path = tmp_path / "audits.db"
    _audit_db(path)
    for _ in range(2):  # the second start finds nothing to do
        AuditRepository(db_path=str(path))
    with sqlite3.connect(path) as c:
        for table, col in (("audit_findings", "finding_id"), ("audit_claims", "claim_id"), ("audit_evidence", "evidence_id")):
            assert {r[1] for r in c.execute(f"PRAGMA table_info({table})") if r[5]} == {"analysis_id", col}
        assert c.execute("SELECT analysis_id, finding_id FROM audit_findings").fetchall() == [("a1", "GEO-001")]
        assert not c.execute("SELECT name FROM sqlite_master WHERE name LIKE '%\\_old' ESCAPE '\\'").fetchall()


def test_terminal_status_is_saved(tmp_path):
    """On PostgreSQL the untyped :error parameter made every one of these updates fail."""
    from app.db.repository import AuditRepository

    repo = AuditRepository() if postgres_enabled() else AuditRepository(db_path=str(tmp_path / "a.db"))
    aid, now = _uid("an"), datetime.now(timezone.utc).isoformat()
    sql = ("INSERT INTO audits (analysis_id, org_id, user_id, website_url, domain, status, created_at) "
           "VALUES (:a, 'org_t', 'u', 'https://e.example', 'e.example', 'running', :n)")
    if postgres_enabled():
        from sqlalchemy import text

        from app.db.connection import get_unified_engine

        with get_unified_engine().begin() as c:
            c.execute(text(sql), {"a": aid, "n": now})
    else:
        with repo._get_conn() as c:
            c.execute(sql, {"a": aid, "n": now})
    assert repo.set_terminal_status(aid, status="failed", progress=40, stage="Crawl", error="No pages")
    row = repo.get_run(aid)
    assert (row["status"], row["error_message"]) == ("failed", "No pages")


@pytest.mark.skipif(not PG_URL, reason="DRISTIK_TEST_PG_URL not set")
def test_pooled_connection_survives_a_database_restart(monkeypatch, tmp_path):
    monkeypatch.setattr(compat, "postgres_enabled", lambda: True)
    monkeypatch.setattr(compat, "_database_url", lambda: PG_URL)
    path = str(tmp_path / f"{_uid('alive')}.db")
    held = compat.connect(path)
    pid = held.execute("SELECT pg_backend_pid()").fetchone()[0]
    held.commit()
    killer = compat.connect(path)
    killer.execute("SELECT pg_terminate_backend(?)", (pid,))
    killer.commit()
    for _ in range(50):
        if not killer.execute("SELECT 1 FROM pg_stat_activity WHERE pid = ?", (pid,)).fetchone():
            break
    assert held.execute("SELECT 1").fetchone()[0] == 1
    killer.close()
    held.close()


# ------------------------------------------------------------------------------ enterprise schema and connector store
def test_enterprise_schema_is_created_once_and_again_for_a_new_file(tmp_path, monkeypatch):
    from app.db import enterprise_schema

    created = []
    real = enterprise_schema._create_enterprise_schema
    monkeypatch.setattr(enterprise_schema, "_create_enterprise_schema", lambda p: (created.append(p), real(p)))
    path = str(tmp_path / f"{_uid('ent')}.db")
    for _ in range(3):
        enterprise_schema.init_enterprise_schema(path)
    assert len(created) == 1
    if not postgres_enabled():
        os.remove(path)
        enterprise_schema.init_enterprise_schema(path)
        with sqlite3.connect(path) as c:
            assert c.execute("SELECT COUNT(*) FROM workspaces").fetchone()[0] == 0


def _connector_stores(tmp_path, monkeypatch, n=2):
    from app.connectors.store import ConnectorStore

    path = str(tmp_path / f"{_uid('conn')}.db")
    monkeypatch.setattr(ConnectorStore, "_db_path", lambda self: path)
    return [ConnectorStore() for _ in range(n)]


def _wordpress(token: str):
    from app.connectors.base.models import ConnectorCredentials
    from app.domain.enums import ConnectorType

    return ConnectorCredentials(provider=ConnectorType.WORDPRESS, api_url="https://e.example", access_token=token)


def test_disconnect_and_new_credentials_reach_other_servers(tmp_path, monkeypatch):
    from app.domain.enums import ConnectorType

    a, b = _connector_stores(tmp_path, monkeypatch)
    integ = a.add_integration(ConnectorType.WORDPRESS, "Blog", "https://e.example", _wordpress("one"), "org_a")
    iid = integ.integration_id
    stale = b.get_integration_for_org(iid, "org_a")
    assert stale is not None and b.get_integration_for_org(iid, "org_b") is None

    a.update_credentials(iid, _wordpress("two"))
    assert b.get_credentials(iid).access_token == "two"
    b.persist(stale)  # a health check that started earlier must not put the old token back
    assert a.get_credentials(iid).access_token == "two"

    a.delete_integration(iid)
    assert b.get_integration_for_org(iid, "org_a") is None
    b.persist(stale)
    assert a.get_integration(iid) is None


def test_failed_debit_does_not_leave_a_refundable_reservation(monkeypatch):
    from app.connectors import gateway
    from app.identity import store as identity

    org = _uid("org")
    monkeypatch.setattr(gateway, "builtin_cost", lambda _p: 5)
    refunds = []

    class Broken:
        def debit_credits(self, *_a, **_k):
            raise sqlite3.OperationalError("database is locked")

        def add_credits(self, *a, **_k):
            refunds.append(a)

    monkeypatch.setattr(identity, "get_store", lambda: Broken())
    with pytest.raises(sqlite3.OperationalError):
        gateway.reserve(org, "dataforseo", "x", gateway.BUILTIN)
    monkeypatch.setattr(gateway, "_now", lambda: datetime.now(timezone.utc) + timedelta(hours=1))
    gateway.expire_stale(org)
    assert refunds == []


def test_webhook_lookup_sees_integrations_added_on_another_server(tmp_path, monkeypatch):
    from app.domain.enums import ConnectorType

    a, b = _connector_stores(tmp_path, monkeypatch)
    integ = a.add_integration(ConnectorType.WORDPRESS, "Blog", "https://e.example", _wordpress("one"), "org_a")
    assert [i.integration_id for i in b.all_integrations(ConnectorType.WORDPRESS)] == [integ.integration_id]
    assert b.all_integrations(ConnectorType.GITHUB) == []


@pytest.mark.parametrize("path", ["/api/v1/analytics/collect", "/api/v1/enterprise/ingest/events"])
def test_visitor_events_are_stored_off_the_event_loop(monkeypatch, path):
    import threading

    from app.main import app
    from app.workspace import ingest

    seen = {}
    monkeypatch.setattr(ingest, "resolve", lambda _k: {"project_id": "p"})

    def store_one(_project, _event):
        try:
            asyncio.get_running_loop()
            seen["on_loop"] = True
        except RuntimeError:
            seen["on_loop"] = False
        seen["thread"] = threading.current_thread().name
        return {"accepted": True}

    monkeypatch.setattr(ingest, "ingest", store_one)
    r = TestClient(app).post(path, json={"site_key": "k", "page_url": "https://e.example/"})
    assert r.status_code in (200, 202) and (r.json().get("events_accepted") or r.json().get("accepted"))
    assert seen["on_loop"] is False


def test_outcome_job_that_raises_does_not_block_the_next_one(tmp_path, monkeypatch, ext_store):
    from app.monitoring import outcome_scheduler as om

    jobs = om.OutcomeAttributionScheduler(str(tmp_path / f"{_uid('out')}.db"))
    monkeypatch.setattr(om, "outcome_scheduler", jobs)
    long_ago = datetime.now(timezone.utc) - timedelta(days=2)
    first, second = (jobs.schedule_for_deployment(deployment_id=d, patch_id="p", analysis_id="a", org_id="o", deployed_at=long_ago - timedelta(hours=h))[0]
                     for d, h in (("d1", 1), ("d2", 0)))
    seen = []

    async def evaluate(job_id):
        seen.append(job_id)
        if job_id == first["job_id"]:
            raise RuntimeError("boom")

    monkeypatch.setattr(jobs, "evaluate_job", evaluate)
    s = _scheduler(ext_store, types.SimpleNamespace(run_due_jobs=lambda limit: []))
    monkeypatch.setattr(s, "_background_jobs", lambda _now: [])
    monkeypatch.setattr(s, "_acquire_lock", lambda *_a, **_k: False)
    now = datetime.now(timezone.utc)
    asyncio.run(s._run_tick(now, "d", "h", "w", "m"))
    assert seen == [first["job_id"], second["job_id"]]
    assert first["job_id"] not in [j["job_id"] for j in jobs.list_due_jobs(now=now)]


# ------------------------------------------------------------------------------ enterprise integrations
@pytest.fixture
def credential_key(monkeypatch):
    monkeypatch.setenv("CREDENTIAL_ENCRYPTION_KEY", secrets.token_hex(32))
    from app.core.config import settings

    monkeypatch.setattr(settings, "CREDENTIAL_ENCRYPTION_KEY", None, raising=False)


def _ig_connection(org: str, provider: str = "slack", token: str = "old"):
    from app.enterprise_integrations import store

    cid = store.new_id("igc")
    store.insert("ig_connections", {
        "connection_id": cid, "org_id": org, "provider": provider, "label": provider, "auth_type": "oauth", "status": "CONNECTED",
        "stage": "MONITOR", "credentials_enc": store.seal({"access_token": token, "refresh_token": "r1"}), "created_by": "u",
        "created_at": store.now(), "updated_at": store.now()})
    return store.one("SELECT * FROM ig_connections WHERE connection_id=?", (cid,))


class _Provider:
    key = label = "test"
    oauth = None

    def __init__(self):
        self.refreshes = 0
        self.posts = []

    def headers(self, creds):
        return {"Authorization": f"Bearer {creds.get('access_token')}"}

    async def refresh(self, ctx):
        self.refreshes += 1
        await asyncio.sleep(0.05)
        return {"access_token": f"new{self.refreshes}", "refresh_token": "r2"}

    async def post(self, ctx, target, text, blocks):
        await asyncio.sleep(0.05)
        self.posts.append(target)
        return {"ts": "1"}


def test_two_tasks_refresh_a_token_once(credential_key):
    from app.enterprise_integrations import framework

    p, conn = _Provider(), _ig_connection(_uid("org"))
    a, b = framework.Ctx(p, conn), framework.Ctx(p, conn)

    async def both():
        await asyncio.gather(a.do_refresh(), b.do_refresh())

    asyncio.run(both())
    assert p.refreshes == 1
    assert a.creds["access_token"] == b.creds["access_token"] == "new1"


def test_custom_headers_are_sent_again_on_retry(monkeypatch, credential_key):
    from app.enterprise_integrations import framework

    seen = []

    def handler(request):
        seen.append(request.headers.get("Notion-Version"))
        return httpx.Response(500 if len(seen) == 1 else 200, json={})

    monkeypatch.setattr(framework, "TRANSPORT", httpx.MockTransport(handler))
    ctx = framework.Ctx(_Provider(), _ig_connection(_uid("org")))
    monkeypatch.setattr(ctx, "_host_ok", lambda _u: True)
    asyncio.run(ctx.request("GET", "https://api.example/x", headers={"Notion-Version": "1"}))
    assert seen == ["1", "1"]


def test_alert_is_posted_once_by_two_senders(monkeypatch, credential_key):
    from app.enterprise_integrations import alerts, framework, store

    org, p = _uid("org"), _Provider()
    conn = _ig_connection(org)
    monkeypatch.setattr(framework, "provider", lambda _k: p)
    store.insert("ig_deliveries", {"delivery_id": store.new_id("igd"), "org_id": org, "connection_id": conn["connection_id"], "target": "C1",
                                   "kind": "alert", "status": "pending", "created_at": store.now(), "next_attempt_at": store.now()})

    async def both():
        return await asyncio.gather(alerts.deliver_pending(org), alerts.deliver_pending(org))

    asyncio.run(both())
    assert p.posts == ["C1"]
    assert [d["status"] for d in alerts.deliveries(org)] == ["delivered"]


def test_connection_key_stops_with_its_organisation():
    from app.identity.store import get_store

    c, user = _signup()
    r = c.post("/api/v1/connect/ai-connections", json={"name": "Agent", "grant_profile": "read_only"})
    assert r.status_code == 201, r.text
    body = r.json()
    from app.main import app

    agent = TestClient(app)
    call = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    headers = {"Authorization": f"Bearer {body['api_key']}", "X-Dristik-Connection-Email": body["connection_email"]}
    assert agent.post("/api/v1/mcp", json=call, headers=headers).status_code == 200
    get_store().set_org_active(user["org_id"], False)
    assert agent.post("/api/v1/mcp", json=call, headers=headers).status_code == 401
    get_store().set_org_active(user["org_id"], True)
    assert agent.post("/api/v1/mcp", json=call, headers=headers).status_code == 200


# ------------------------------------------------------------------------------ workflows
def _project_with_run(graph, **run):
    from app.workflows import store
    from app.workspace.store import get_registry

    _c, user = _signup()
    project = get_registry().create_project(user["org_id"], name="Site", primary_domain=f"{_uid('d').replace('_', '-')}.com")
    r, _created = store.create_run(user["org_id"], project["project_id"], _uid("wf"), 1, "manual", {}, _uid("k"), "u", graph, [], None)
    return user["org_id"], project["project_id"], r["run_id"]


def _node(nid, kind, **cfg):
    return {"id": nid, "type": kind, "name": nid, "config": cfg}


def test_cms_step_asks_for_approval_and_stages_after_it():
    from app.workflows import engine, store

    graph = {"nodes": [_node("cms", "cms_publish", platform="wordpress", title="Guide", body="Hello", require_approval=True)], "edges": []}
    org, pid, rid = _project_with_run(graph)
    assert asyncio.run(engine.drive(rid)) == "waiting_approval"
    approval = store.approval_for(rid, "cms")
    assert approval["status"] == "pending" and "Guide" in approval["message"]
    store.decide_approval(approval["approval_id"], "approved", "u", "")
    engine._requeue_after_decision(rid)
    assert asyncio.run(engine.drive(rid)) == "succeeded", store.nodes(rid)["cms"]["error"]


def test_one_long_or_broken_run_does_not_hold_up_the_scheduler(monkeypatch):
    from app.workflows import engine, store

    ran = []

    async def drive(rid, max_wait_s=0):
        ran.append(rid)
        if rid == "broken":
            raise RuntimeError("project deleted")
        if rid == "long":
            await asyncio.sleep(30)
        return "succeeded"

    monkeypatch.setattr(engine, "_local_tasks", {})
    monkeypatch.setattr(engine, "RESUME_WAIT_S", 0.2, raising=False)
    monkeypatch.setattr(engine, "drive", drive)
    monkeypatch.setattr(store, "runnable_runs", lambda: [{"run_id": r} for r in ("broken", "long", "ok")])

    async def scenario():
        n = await asyncio.wait_for(engine.resume_due(), 5)
        again = await asyncio.wait_for(engine.resume_due(), 5)  # "long" is still running here and is not started twice
        for t in list(engine._local_tasks.values()):
            t.cancel()
        return n, again

    assert asyncio.run(scenario()) == (1, 1)
    assert ran == ["broken", "long", "ok", "broken", "ok"]


def test_run_of_a_deleted_project_fails_instead_of_being_retried_forever(monkeypatch):
    from app.workflows import engine, store
    from app.workspace.store import ProjectNotFound

    _org, _pid, rid = _project_with_run({"nodes": [_node("start", "trigger")], "edges": []})

    def gone(*_a):
        raise ProjectNotFound("gone")

    monkeypatch.setattr(engine, "_project", gone)
    assert asyncio.run(engine.drive(rid)) == "failed"
    assert store.get_run(None, None, rid)["status"] == "failed"


def test_recent_evidence_queries_run_on_this_database():
    """On PostgreSQL an integer position could not be mixed with the text 'not in top 100'."""
    from app.data_platform import evidence
    from app.research.rank_tracking import get_store

    org = _uid("org")
    get_store().record(org, "p", "shoes", "US", "desktop", {
        "checked_at": datetime.now(timezone.utc).isoformat(), "position": None, "url": None, "features": [], "owned_features": [],
        "competitors": [], "ai_overview_present": False, "ai_overview_cited": False})
    assert evidence.recent(org, "rank_check")[0]["status"] == "not in top 100"
    for kind in evidence.RESOLVERS:
        assert isinstance(evidence.recent(org, kind, 5), list), kind


# ------------------------------------------------------------------------------ radar
def test_radar_pulse_reads_the_latest_audit(monkeypatch):
    from app.orchestration.orchestrator import orchestrator

    c, user = _signup()
    sub = c.post("/api/v1/radar/subscriptions", json={"target_url": "https://www.radar.example"})
    assert sub.status_code == 200, sub.text
    report = {"honest_scores": {"human_score": 70, "google_score": 60.5, "ai_readiness_score": 50, "live_ai_citation_score": 5},
              "page_reports": [{"is_homepage": True, "title": "Home", "h1_tags": ["Hello"], "status_code": 200,
                                "seo": {"schema_status": "present"}}]}
    row = {"analysis_id": "an_r", "org_id": user["org_id"], "status": "completed", "domain": "radar.example",
           "website_url": "https://radar.example", "raw_report_json": json.dumps(report)}
    orgs = []
    monkeypatch.setattr(orchestrator.repository, "list_run_summaries",
                        lambda org_id, limit=50: orgs.append(org_id) or [{k: v for k, v in row.items() if k != "raw_report_json"}])
    monkeypatch.setattr(orchestrator.repository, "get_run", lambda aid, org_id=None: orgs.append(org_id) or row)
    r = c.post(f"/api/v1/radar/subscriptions/{sub.json()['subscription_id']}/pulse", json={})
    assert r.status_code == 200, r.text
    assert r.json()["current_scores"] == {"human": 70.0, "google": 60.5, "ai_citation": 50.0}
    assert set(orgs) == {user["org_id"]}


# ------------------------------------------------------------------------------ reproducible builds
def test_constraints_pin_every_requirement_without_local_versions():
    root = Path(__file__).resolve().parents[1]
    pins = dict(line.split("==") for line in (root / "constraints.txt").read_text().splitlines() if line and not line.startswith("#"))
    assert not [v for v in pins.values() if "+" in v]
    for name in ("requirements.txt", "requirements-ci.txt"):
        for line in (root / name).read_text().splitlines():
            req = line.split("#")[0].strip()
            if req:
                pkg = req.replace("[", ">").split(">")[0].split("=")[0].split("<")[0].strip().lower()
                assert pkg in pins, f"{pkg} from {name} is not pinned"
