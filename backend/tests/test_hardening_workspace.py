"""Regression tests for the workspace area: PostgreSQL timestamps, one paid run at a time, restart recovery,
bounded input and plan limits."""
from __future__ import annotations

import asyncio
import threading
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.workspace import run_lease
from app.workspace.store import get_registry


@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKSPACE_REGISTRY_DB", str(tmp_path / "projects.db"))
    org = f"org_{uuid.uuid4().hex[:10]}"
    return org, get_registry().create_project(org, primary_domain="acme.com", name="Acme")


# ------------------------------------------------------------------ audit timestamps
def _audit_rows(monkeypatch, rows):
    from app.orchestration.orchestrator import orchestrator

    monkeypatch.setattr(orchestrator, "repository", SimpleNamespace(
        list_run_summaries=lambda org, domains=None, limit=50, project_id=None: [dict(r) for r in rows],
        get_run=lambda aid, org_id=None: None))


def test_ask_ai_context_works_with_postgres_datetimes(ws, monkeypatch):
    from app.ask_ai.context import build_project_context

    org, p = ws
    at = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)
    _audit_rows(monkeypatch, [{"analysis_id": "an_1", "status": "completed", "domain": "acme.com", "score_overall": 70,
                               "page_count": 3, "started_at": at, "completed_at": at, "created_at": at}])
    ctx = build_project_context(org, p["project_id"])
    assert ctx["trend_series"][0]["label"] == "2026-12-01"


def test_audit_times_are_one_iso_format(monkeypatch):
    from app.workspace.connections import audits_for_hosts

    _audit_rows(monkeypatch, [{"analysis_id": "a", "created_at": "2026-12-01 10:00:00", "started_at": None,
                               "completed_at": datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)}])
    r = audits_for_hosts("org_x", ["acme.com"])[0]
    assert r["created_at"] == r["completed_at"] == "2026-12-01T10:00:00+00:00" and r["started_at"] is None


def test_failed_audits_appear_in_org_alerts(ws, monkeypatch):
    from app.workspace.monitoring import get_monitor_store

    org, _ = ws
    _audit_rows(monkeypatch, [{"analysis_id": "an_bad", "status": "failed", "domain": "acme.com", "project_id": None,
                               "created_at": datetime.now(timezone.utc), "completed_at": None}])
    assert [a["analysis_id"] for a in get_monitor_store().list_org_alerts(org)] == ["an_bad"]


def test_org_rule_refuses_internal_webhook(ws):
    from app.workspace.monitoring import get_monitor_store

    with pytest.raises(ValueError, match="not allowed"):
        get_monitor_store().create_org_rule(ws[0], name="n", metric="m", webhook_url="http://169.254.169.254/latest")


def test_audit_answers_feed_the_brand_checks(ws, monkeypatch):
    from app.api.routes.workspace import projects
    from app.workspace import competitive

    org, p = ws
    bench = {"evaluations": [
        {"engine_id": "chatgpt", "query_text": "best crm", "raw_response": "Acme", "is_live": True, "citations": ["https://x.com"]},
        {"engine_id": "gemini", "query_text": "best crm", "raw_response": "simulated", "is_live": False}]}
    monkeypatch.setattr(competitive, "latest_benchmark", lambda o, pr: ({}, bench, ""))
    assert [a["raw_content"] for a in projects._collect_project_ai_answers(org, p)] == ["Acme"]


# ------------------------------------------------------------------ one paid run at a time
def test_lease_is_exclusive_expires_and_only_its_owner_releases_it(ws, monkeypatch):
    first = run_lease.acquire("x")
    assert first and run_lease.acquire("x") is None and run_lease.held("x")
    with monkeypatch.context() as later:
        later.setattr(run_lease, "_iso", lambda offset=None: "2999-01-01T00:00:00+00:00")
        second = run_lease.acquire("x")  # the first holder died and its lease ran out
    assert second
    first.release()
    with run_lease._connect() as conn:
        assert conn.execute("SELECT owner FROM run_leases WHERE name = 'x'").fetchone()[0] == second.owner


@pytest.fixture
def busy(ws):
    """Every run lease of the project is held by another process."""
    org, p = ws
    pid = p["project_id"]
    for name in ("ai_visibility", "rank_tracking", "shopping"):
        assert run_lease.acquire(f"{name}:{org}:{pid}")
    assert run_lease.acquire(f"journey:{org}:{pid}:c1")
    return org, p


def test_runs_do_not_start_twice_across_processes(busy):
    from app.ai_visibility import runner
    from app.journeys import conversations
    from app.research import rank_tracking
    from app.shopping import monitor

    org, p = busy
    pid = p["project_id"]
    assert asyncio.run(runner.run_project(org, pid, force=True))["status"] == "ALREADY_RUNNING"
    assert rank_tracking.run_project(org, pid, force=True)["status"] == "ALREADY_RUNNING"
    assert rank_tracking.run_in_progress(org, pid)
    assert asyncio.run(monitor.run(org, p))["status"] == "ALREADY_RUNNING"
    assert asyncio.run(conversations.run(org, pid, "c1", "u")) == []


def test_interrupted_runs_are_closed(ws, monkeypatch):
    from app.ai_visibility import store as aiv
    from app.shopping import monitor
    from app.shopping import store as shp

    org, p = ws
    pid = p["project_id"]
    aiv.start_run(org, pid, "manual", 3)
    aiv.fail_interrupted_runs(org, pid)
    assert aiv.list_runs(org, pid)[0]["status"] == "FAILED"

    monkeypatch.setattr(monitor, "index", lambda *a: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        asyncio.run(monitor.run(org, p))
    assert [r["status"] for r in shp.runs(org, pid)] == ["FAILED"]
    assert not run_lease.held(f"shopping:{org}:{pid}")


def test_bulk_grading_is_claimed_once(ws):
    from app.readiness import store

    org, p = ws
    assert store.add_batch(org, p["project_id"], "live", ["https://acme.com/"], "u")
    assert store.add_batch(org, p["project_id"], "live", ["https://acme.com/"], "u") is None


def test_shopping_provider_call_does_not_block_the_event_loop(ws, monkeypatch):
    from app.shopping import monitor, surfaces

    seen = []
    monkeypatch.setattr(monitor, "_dataforseo", lambda *a: seen.append(threading.current_thread()) or
                        {"status": "FAILED", "reason": "x", "raw": None, "answer": ""})
    key = next(k for k, s in surfaces.SURFACES.items() if s["method"] and s["provider"] != "engine:perplexity")
    asyncio.run(monitor.collect("o", ws[1], key, "shoes", "US"))
    assert seen and seen[0] is not threading.main_thread()


# ------------------------------------------------------------------ agency pitch jobs
def _pitch_job(org, status="queued"):
    from app.agency_pitch import store

    job = store.new_id("job")
    store.insert("ap_jobs", {"job_id": job, "pitch_id": "pit_1", "org_id": org, "capability": "ai_visibility", "status": status,
                             "params_json": '{"engines": ["chatgpt"]}', "est_cost_usd": 0, "pages": 0, "created_by": "u",
                             "created_at": store.now()})
    return job


def test_pitch_job_starts_from_a_synchronous_route(ws, monkeypatch):
    from app.agency_pitch import runner, service

    org, _ = ws
    done = threading.Event()

    async def fake_run(job_id, user):
        done.set()

    monkeypatch.setattr(service, "SPAWN", None)
    monkeypatch.setattr(service, "_reserve_job", lambda *a: _pitch_job(org))
    monkeypatch.setattr(runner, "run", fake_run)
    app = FastAPI()
    app.get("/start")(lambda: service.start_job(org, "pit_1", None, "ai_visibility"))
    with TestClient(app) as c:
        assert c.get("/start").json()["status"] == "queued"
        assert done.wait(5)


def test_cancelled_pitch_job_stops_spending_and_bills_what_ran(ws, monkeypatch):
    from app.agency_pitch import runner, service, store
    from app.workspace import prompts

    org, p = ws
    job_id = _pitch_job(org)
    pitch = {"pitch_id": "pit_1", "org_id": org, "project_id": p["project_id"], "prompts": ["one one", "two two", "three three"]}
    real_one = store.one
    monkeypatch.setattr(store, "one", lambda sql, args=(): (dict(pitch) if "FROM ap_pitches" in sql else real_one(sql, args)))
    monkeypatch.setattr(runner, "_active", lambda pid: True)
    asked, settled = [], []

    async def fake_test(o, project, text, **kw):
        asked.append(text)
        store.update("ap_jobs", "job_id", job_id, {"status": "cancelled"})  # another server took the cancel request
        return {"results": [{"is_live": True, "brand_mentioned": False, "brand_cited": False}]}

    monkeypatch.setattr(prompts, "run_prompt_test", fake_test)
    monkeypatch.setattr(service, "settle", lambda job, *, pages, answers: settled.append(answers))
    asyncio.run(runner.run(job_id, None))
    assert asked == ["one one"] and settled == [1]
    assert real_one("SELECT status FROM ap_jobs WHERE job_id=?", (job_id,))["status"] == "cancelled"


# ------------------------------------------------------------------ geo studio
def _approved_content(monkeypatch, content):
    monkeypatch.setattr(content, "_content", lambda *a: {"status": "APPROVED", "approved_version": 1, "current_version": 1, "mode": "create"})
    monkeypatch.setattr(content, "_integration", lambda *a: (SimpleNamespace(provider="wordpress"), None))
    monkeypatch.setattr(content, "get", lambda *a: {})


def test_second_publish_click_is_refused_while_the_first_runs(ws, monkeypatch):
    from app.geo_studio import content

    org, p = ws
    _approved_content(monkeypatch, content)
    calls = []

    async def slow(*a):
        calls.append(a)
        await asyncio.sleep(0.05)

    monkeypatch.setattr(content, "execute_publish", slow)

    async def both():
        return await asyncio.gather(*(content.publish(org, p, "cnt_1", "u", "int_1") for _ in range(2)), return_exceptions=True)

    out = asyncio.run(both())
    assert len(calls) == 1 and sum(isinstance(r, content.Invalid) for r in out) == 1


def test_outreach_message_is_emailed_once(ws, monkeypatch):
    import app.core.notifications as notifications
    from app.geo_studio import outreach, store

    org, p = ws
    pid = p["project_id"]
    ts = store.now()
    store.insert("gs_messages", {"message_id": "msg_1", "org_id": org, "project_id": pid, "prospect_id": "pr_1", "kind": "initial",
                                 "outreach_type": "expert", "subject": "Hi", "body": "Hello", "status": "APPROVED", "to_email": "a@b.co",
                                 "evidence_json": "{}", "validation_json": "{}", "generation_json": "{}",
                                 "created_by": "u", "created_at": ts, "updated_at": ts})
    monkeypatch.setattr(outreach, "_prospect", lambda *a: {"prospect_id": "pr_1", "do_not_contact": 0, "status": "CLOSED",
                                                           "contacts": [{"email": "a@b.co"}]})
    monkeypatch.setattr(outreach, "authorisation", lambda *a: {"auth_id": "x", "outreach_types": ["expert"], "daily_limit": 9,
                                                               "sender_name": "S", "postal_address": "", "reply_to": "s@b.co"})
    sent = []

    def notify(**kw):
        sent.append(kw)
        if len(sent) == 1:  # a second click arrives while the first is still sending
            with pytest.raises(outreach.Invalid):
                outreach.send(org, p, "msg_1", "u")
        return {"delivery_status": "sent"}

    monkeypatch.setattr(notifications, "notify", notify)
    assert outreach.send(org, p, "msg_1", "u")["status"] == "SENT"
    assert len(sent) == 1


# ------------------------------------------------------------------ smaller defects
def test_ask_ai_approval_is_decided_once_even_when_old(ws):
    from app.ask_ai import store

    org, p = ws
    pid = p["project_id"]
    kw = dict(action_type="x", title="t", description="d", permission_level="write", payload={})
    first = store.create_approval(org, pid, "u", **kw)["approval_id"]
    for _ in range(51):
        store.create_approval(org, pid, "u", **kw)
    assert store.decide_approval(org, pid, first, "approved", "a")["status"] == "approved"
    with pytest.raises(ValueError):
        store.decide_approval(org, pid, first, "rejected", "b")
    assert store.decide_approval("org_other", pid, first, "rejected", "b") is None


def test_drop_rule_uses_its_own_metric(ws, monkeypatch):
    from app.ask_ai import operations, store

    monkeypatch.setattr(operations.ctx_mod, "build_project_context", lambda *a: {
        "captured_at": "x", "latest_audit": {"analysis_id": "a", "score_overall": 50, "score_google": 80, "overall_delta": -30},
        "trend_series": [{"overall": 80, "google": 80}, {"overall": 50, "google": 80}]})
    monkeypatch.setattr(store, "list_monitoring_rules", lambda *a: [
        {"rule_id": m, "name": m, "metric": m, "operator": "drop_by", "threshold": 10, "enabled": True}
        for m in ("overall_score", "google_score")])
    ids = {a["id"] for a in operations.evaluate_proactive_insights(*ws[:1], ws[1]["project_id"])["alerts"]}
    assert "overall_score" in ids and "google_score" not in ids


def test_rank_report_does_not_mix_devices(ws):
    from app.research import rank_tracking as rt

    org, p = ws
    pid = p["project_id"]
    get_registry().add_keywords(org, pid, ["crm"], country="US", track=True)
    st = rt.get_store()
    obs = {"checked_at": datetime.now(timezone.utc).isoformat(), "position": 3, "url": "https://acme.com", "features": [],
           "owned_features": [], "competitors": {}, "ai_overview_present": False, "ai_overview_cited": False}
    st.record(org, pid, "crm", "US", "desktop", obs)
    st.save_settings(org, pid, frequency="weekly", device="mobile")
    assert rt.report(org, p)["summary"]["checked"] == 0
    assert len(rt.due_keywords(org, pid)) == 1


def test_xml_feed_is_read_from_a_url(ws, monkeypatch):
    import httpx

    from app.research import link_verifier
    from app.shopping import catalog

    feed = ('<rss xmlns:g="http://base.google.com/ns/1.0"><channel><item><g:id>1</g:id><title>Shoe</title>'
            '<link>https://acme.com/shoe</link></item></channel></rss>')
    transport = httpx.MockTransport(lambda r: httpx.Response(404) if r.url.path == "/robots.txt" else
                                    httpx.Response(200, text=feed, headers={"content-type": "application/xml"}))
    real = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real(transport=transport, **kw))
    monkeypatch.setattr(link_verifier, "is_safe_url", lambda u: (True, ""))
    monkeypatch.setattr("app.core.security.ssrf.is_safe_url", lambda u, *a: (True, ""))

    async def go(**options):
        from app.source_intel.service import default_fetch

        fetch, close = default_fetch(**options)
        try:
            return (await fetch("https://acme.com/feed.xml"))[2]
        finally:
            await close()

    assert asyncio.run(go()) == ""  # page readers still ignore anything but HTML
    assert asyncio.run(go(html_only=False)) == feed
    assert "Shoe" in str(catalog.parse_feed(feed))


def test_similarity_cache_survives_being_full(monkeypatch):
    from app.readiness import service

    monkeypatch.setattr(service, "SIMHASH_CACHE", 1)
    monkeypatch.setattr(service, "_SIMHASH", {"old": 1})
    monkeypatch.setattr(service.store, "get_grade", lambda *a: {"doc": {"simhash": "7", "stats": {"main_words": 500}}})
    assert service._simhash_of("o", "p", "new") == 7 and list(service._SIMHASH) == ["new"]


def test_manual_agent_pages_do_not_starve_the_others(monkeypatch):
    from app.agent_pages import service

    pages = [{"org_id": "o", "project_id": "manual", "page_id": f"m{i}"} for i in range(300)] + [
        {"org_id": "o", "project_id": "auto", "page_id": "a1"}]
    monkeypatch.setattr(service.store, "all_pages_due", lambda: pages)
    monkeypatch.setattr(service.store, "settings", lambda o, p: {"auto_update": p == "auto"})
    monkeypatch.setattr("app.workspace.store.get_registry", lambda: SimpleNamespace(get_project=lambda o, p: {"project_id": p}))
    checked = []

    async def check(o, project, page_id):
        checked.append(page_id)

    monkeypatch.setattr(service, "check_page", check)
    assert asyncio.run(service.check_all_due()) == {"checked": 1} and checked == ["a1"]


def test_chunked_ingest_body_is_refused_at_the_limit(monkeypatch):
    from app.api.routes.workspace import crawler_telemetry as ct

    monkeypatch.setattr(ct.ingest, "MAX_BODY", 10)
    read = []

    class Req:
        async def stream(self):
            for i in range(100):
                read.append(i)
                yield b"12345"

    with pytest.raises(ct.ingest.IngestError):
        asyncio.run(ct._read_body(Req()))
    assert len(read) == 3


def test_prompt_lab_respects_the_plan(ws, monkeypatch):
    from app.api.routes.workspace import projects
    from app.domain.commercial import plan_limits
    from app.workspace import prompts

    org, p = ws
    called = []

    class Adapter:
        engine_id = "chatgpt"

        async def execute_query(self, text):
            called.append(text)

    monkeypatch.setattr("app.geo.adapters.registry.get_configured_adapters", lambda org_id=None: [Adapter()])
    monkeypatch.setattr(plan_limits, "citation_allowance", lambda o, n: {"allowed": 0, "reason": "used up"})
    out = asyncio.run(prompts.run_prompt_test(org, p, "best crm tools"))
    assert out["status"] == "LIMIT_REACHED" and called == []

    def full(o, adding=1):
        raise plan_limits.PlanLimitReached("full", limit="max_tracked_prompts")

    monkeypatch.setattr(plan_limits, "check_new_prompts", full)
    with pytest.raises(HTTPException) as err:
        projects.project_add_prompt(p["project_id"], projects.PromptCreateBody(prompt_text="best crm tools"), SimpleNamespace(org_id=org))
    assert err.value.status_code == 402 and prompts.list_prompts(org, p["project_id"]) == []


# ------------------------------------------------------------------ content studio
@pytest.fixture
def studio(ws, tmp_path):
    from app.content_studio.pipeline import ContentStudioPipeline

    cs = ContentStudioPipeline(database_path=str(tmp_path / "studio.db"))
    item = cs.create_item(analysis_id="an_1", org_id=ws[0], title="Guide", target_query="crm")
    return cs, item["item_id"]


class _Billing:
    def __init__(self):
        self.debits = self.refunds = 0

    def authorize_and_debit(self, **kw):
        self.debits += 1
        return True, 100

    def refund(self, **kw):
        self.refunds += 1
        return 100


def test_scheduling_cannot_approve_a_draft(studio):
    cs, item_id = studio
    with pytest.raises(ValueError):
        cs.update_schedule(item_id, status="APPROVED")
    assert cs.get_item(item_id)["status"] == "BRIEF"


def test_content_is_published_and_charged_once_and_refunded_on_error(studio):
    cs, item_id = studio
    cs.approve_item(item_id)
    billing, posts = _Billing(), []

    class Connector:
        async def apply_patch(self, patch):
            posts.append(patch)
            await asyncio.sleep(0.05)
            raise RuntimeError("CMS connection dropped")

    async def both():
        return await asyncio.gather(*(cs.publish_item(item_id=item_id, connector=Connector(), org_id="o", billing_guard=billing,
                                                      scheduler=SimpleNamespace()) for _ in range(2)))

    assert sorted(r["code"] for r in asyncio.run(both())) == ["ALREADY_PUBLISHING", "PUBLISH_FAILED"]
    assert len(posts) == billing.debits == billing.refunds == 1


def test_observation_lists_do_not_load_full_answers(ws):
    from app.ai_visibility import store

    org, p = ws
    pid = p["project_id"]
    prompt = {"prompt_id": "p1", "version": 1, "prompt_text": "best crm", "category": "commercial"}
    store.record_observation(org, pid, "r1", prompt, store.normalize_location({}), {
        "engine_key": "chatgpt", "status": "SUCCESS", "geo_status": "NOT_CONTROLLED", "raw_content": "x" * 5000}, None, store.now_iso())
    light, full = store.query_observations(org, pid)[0], store.query_observations(org, pid, full=True)[0]
    assert len(light["excerpt"]) == 280 and len(full["raw_content"]) == 5000
    assert set(light) - {"excerpt"} <= set(full)
