"""Regression tests: engine routers, orchestrators, reports and exports."""
from __future__ import annotations

import asyncio
import json
import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.domain.enums import UserRole
from app.identity.authorizer import UserIdentity
from app.identity.deps import get_current_user
from app.main import app

ORG = "org_hard_eng"
XSS = "\"'><img src=x onerror=1>"


def _user(org: str = ORG) -> UserIdentity:
    return UserIdentity(user_id=f"usr_{org}", org_id=org, email=f"{org}@example.test", role=UserRole.OWNER, is_active=True)


@pytest.fixture
def client():
    app.dependency_overrides[get_current_user] = lambda: _user()
    try:
        yield TestClient(app, raise_server_exceptions=False)
    finally:
        app.dependency_overrides.clear()


def _seo_orchestrator(audit_id: str, **kwargs):
    from app.seo.audit.orchestration.execution_state import AuditConfiguration, AuditMode
    from app.seo.audit.orchestrator import SEOAuditOrchestrator

    cfg = AuditConfiguration(target_url="https://hard.test/", mode=AuditMode.QUICK, org_id=ORG, workspace_id=f"ws_{ORG}")
    return SEOAuditOrchestrator(audit_id=audit_id, domain="hard.test", config=cfg, **kwargs)


def _seo_row(audit_id: str):
    from app.db.seo_orchestrator_schema import connect_seo_db, default_seo_db_path

    conn = connect_seo_db(default_seo_db_path())
    try:
        return dict(conn.execute("SELECT * FROM seo_audit_runs WHERE id = ?", (audit_id,)).fetchone())
    finally:
        conn.close()


def _seo_exec(sql: str, params: tuple) -> None:
    from app.db.seo_orchestrator_schema import connect_seo_db, default_seo_db_path

    conn = connect_seo_db(default_seo_db_path())
    try:
        conn.execute(sql, params)
        conn.commit()
    finally:
        conn.close()


# ── SEO assessment is built once per report ──────────────────────────────────

def test_enterprise_assessment_calls_the_model_once_and_bills_the_tenant(monkeypatch):
    from app.data_platform.ai_ledger import current
    from app.seo.enterprise import assessment_cache

    calls = []

    def live(system_prompt, user_payload, timeout_seconds):
        calls.append(current())
        return {"agent_id": "x", "version": "1", "status": "completed", "findings": []}

    def fake_build(report, ai_runner=None):
        ai_runner("system", "payload", 5)
        return SimpleNamespace(model_dump=lambda mode=None: {"build": len(calls)})

    monkeypatch.setattr(assessment_cache, "resolve_live_ai_runner", lambda: live)
    monkeypatch.setattr(assessment_cache, "build_enterprise_seo", fake_build)
    report = SimpleNamespace(report_id="r1", generated_at="2026-01-01", findings=[])
    analysis_id = f"an_{uuid.uuid4().hex[:8]}"

    first = assessment_cache.get_enterprise_assessment(report, analysis_id=analysis_id, org_id=ORG)
    second = assessment_cache.get_enterprise_assessment(report, analysis_id=analysis_id, org_id=ORG)
    assert first == second == {"build": 1}
    assert len(calls) == 1
    assert calls[0]["org_id"] == ORG and calls[0]["execution_id"] == analysis_id

    report.generated_at = "2026-01-02"  # a new report version is assessed again
    assert assessment_cache.get_enterprise_assessment(report, analysis_id=analysis_id, org_id=ORG) == {"build": 2}


# ── SEO routers ──────────────────────────────────────────────────────────────

def test_client_workspace_cannot_select_another_tenants_connectors(client, monkeypatch):
    from app.routers import seo_unified_api_router as mod

    seen = []

    class FakeOrchestrator:
        def __init__(self, audit_id, domain, config):
            seen.append(config.workspace_id)
            self.audit_id = audit_id
            self.state = SimpleNamespace(status=SimpleNamespace(value="COMPLETED"))

        async def run(self):
            return None

    monkeypatch.setattr(mod, "SEOAuditOrchestrator", FakeOrchestrator)
    r = client.post("/api/v1/seo/audits", json={"domain": "hard.test", "workspace_id": "org_victim"})
    mod.ACTIVE_ORCHESTRATORS.pop(r.json()["audit_id"], None)
    assert r.status_code == 202
    assert seen == [f"ws_{ORG}"]


def test_resume_does_not_overwrite_a_finished_audit(client):
    audit_id = f"seo_{uuid.uuid4().hex[:8]}"
    _seo_orchestrator(audit_id)
    _seo_exec("UPDATE seo_audit_runs SET status='COMPLETED', overall_score=88, canonical_assessment_json=? WHERE id=?",
              (json.dumps({"canonical_findings": [{"finding_id": "F1"}]}), audit_id))
    assert client.post(f"/api/v1/seo/orchestrator/audits/{audit_id}/resume").status_code == 409
    row = _seo_row(audit_id)
    assert row["status"] == "COMPLETED" and row["overall_score"] == 88
    assert "F1" in row["canonical_assessment_json"]


def test_cancel_reaches_a_run_owned_by_another_process(client):
    audit_id = f"seo_{uuid.uuid4().hex[:8]}"
    orch = _seo_orchestrator(audit_id)  # not registered here: it belongs to "another process"
    r = client.post(f"/api/v1/seo/orchestrator/audits/{audit_id}/cancel")
    assert r.status_code == 200 and r.json()["status"] == "CANCELLED"
    assert asyncio.run(orch.run())["status"] == "CANCELLED"
    assert _seo_row(audit_id)["status"] == "CANCELLED"

    with client.stream("GET", f"/api/v1/seo/orchestrator/audits/{audit_id}/events") as events:
        assert "audit.cancelled" in "".join(events.iter_text())


def test_finished_orchestrators_are_evicted(monkeypatch):
    from app.routers import seo_orchestrator_router as mod

    monkeypatch.setattr(mod, "ACTIVE_ORCHESTRATORS", {})

    def orch(n, status):
        return SimpleNamespace(audit_id=f"a{n}", state=SimpleNamespace(status=SimpleNamespace(value=status)))

    mod.register_orchestrator(orch("live", "RUNNING"))
    for n in range(60):
        mod.register_orchestrator(orch(n, "COMPLETED"))
    assert len(mod.ACTIVE_ORCHESTRATORS) == mod.MAX_FINISHED_ORCHESTRATORS + 1
    assert "alive" in mod.ACTIVE_ORCHESTRATORS and "a59" in mod.ACTIVE_ORCHESTRATORS


def test_sitemap_is_not_reported_missing_when_nothing_looked_for_it():
    def rules(**kwargs):
        orch = _seo_orchestrator(f"seo_{uuid.uuid4().hex[:8]}", **kwargs)
        asyncio.run(orch.run())
        return {f.get("rule_id") for f in orch._raw_findings}

    page = {"url": "https://hard.test/", "status_code": 200, "title": "Home"}
    assert "seo.sitemap.missing" not in rules()
    assert "seo.sitemap.missing" not in rules(seed_pages=[page])
    found = {"crawl_manifest": {"pages": [page], "sitemap_found": True, "sitemap_urls": ["https://hard.test/sitemap.xml"]}}
    assert "seo.sitemap.missing" not in rules(source_report=found)
    missing = {"crawl_manifest": {"pages": [page], "sitemap_found": False}}
    assert "seo.sitemap.missing" in rules(source_report=missing)


def _bundle(**over):
    return {"source": "seo_db", "domain": "hard.test", "org_id": ORG, "workspace_id": f"ws_{ORG}", "findings": [{"finding_id": "F1"}],
            "tasks": [], "pages": [], "scorecard": {"overall_health_score": 70}, "assessment": {}, "evidence": [], **over}


def test_task_creation_keeps_evidence_and_needs_a_real_finding(client, monkeypatch):
    from app.routers import seo_unified_api_router as mod

    audit_id = f"seo_{uuid.uuid4().hex[:8]}"
    _seo_orchestrator(audit_id)
    monkeypatch.setattr(mod, "_resolve_audit_bundle", lambda a, u: _bundle())
    _seo_exec("INSERT INTO seo_remediation_tasks (id, finding_id, audit_id, org_id, workspace_id, title, before_evidence_json) "
              "VALUES (?, 'F1', ?, ?, 'w', 'Fix the title', ?)", (f"{audit_id}:REM_F1", audit_id, ORG, '{"title": "old"}'))
    assert client.post("/api/v1/seo/findings/F1/tasks", json={"audit_id": audit_id, "priority": "P0"}).status_code == 201
    task = client.get(f"/api/v1/seo/audits/{audit_id}/tasks").json()["tasks"][0]
    assert task["priority"] == "P0"
    assert task["before_evidence"] == {"title": "old"} and task["problem"] == "Fix the title"

    assert client.post("/api/v1/seo/findings/NOPE/tasks", json={"audit_id": audit_id}).status_code == 404
    assert client.post("/api/v1/seo/findings/F1/tasks", json={}).status_code == 422  # used to report success and save nothing
    url = f"/api/v1/seo/tasks/REM_F1?audit_id={audit_id}"
    assert client.patch(url, json={"status": "anything"}).status_code == 400
    assert client.patch(url, json={"status": "in_progress"}).status_code == 200


def test_verification_must_target_the_audited_site(client, monkeypatch):
    from app.routers import seo_unified_api_router as mod

    fetched = []

    async def fake_verify(self, **kw):
        fetched.append(kw["target_url"])
        raise RuntimeError("stop here")

    monkeypatch.setattr(mod, "_resolve_audit_bundle", lambda a, u: _bundle())
    monkeypatch.setattr(mod.PostAuditRemediationEngine, "verify_task_live", fake_verify)
    for bad in ("https://other.test/", "https://evilhard.test/", "https://hard.test.evil.com/"):
        assert client.post("/api/v1/seo/tasks/REM_F1/verify?audit_id=a", json={"target_url": bad}).status_code == 400
    assert fetched == []
    client.post("/api/v1/seo/tasks/REM_F1/verify?audit_id=a", json={"target_url": "https://www.hard.test/p"})
    assert fetched == ["https://www.hard.test/p"]


def test_history_compares_with_the_previous_audit_not_a_later_one(client):
    ids = [f"seo_h{i}_{uuid.uuid4().hex[:6]}" for i in range(3)]
    org = f"org_{uuid.uuid4().hex[:8]}"
    app.dependency_overrides[get_current_user] = lambda: _user(org)
    for i, (audit_id, score) in enumerate(zip(ids, (50, 60, 90), strict=True)):
        _seo_orchestrator(audit_id)
        _seo_exec("UPDATE seo_audit_runs SET org_id=?, status='COMPLETED', overall_score=?, created_at=?, canonical_assessment_json=? WHERE id=?",
                  (org, score, f"2026-01-0{i + 1}T00:00:00", json.dumps({"mathematical_scorecard": {"overall_health_score": score}}), audit_id))
    body = client.get(f"/api/v1/seo/audits/{ids[1]}/history").json()
    assert body["baseline_audit_id"] == ids[0]
    assert body["score_delta"] == 10
    first = client.get(f"/api/v1/seo/audits/{ids[0]}/history").json()
    assert first["score_delta"] is None and first["has_history"] is True


def test_monthly_pdf_says_unavailable_instead_of_sending_an_empty_file(client, monkeypatch):
    from app.routers import seo_unified_api_router as mod

    monkeypatch.setattr(mod, "_resolve_audit_bundle", lambda a, u: _bundle(domain="münchen.test"))
    audit_id = f"seo_{uuid.uuid4().hex[:8]}"
    _seo_orchestrator(audit_id)
    made = client.post(f"/api/v1/seo/audits/{audit_id}/monthly-report", json={})
    assert made.status_code == 200, made.text
    url = f"/api/v1/seo/monthly-reports/{made.json()['report_id']}"

    async def no_pdf(html):
        return None

    monkeypatch.setattr(mod.enterprise_pdf_engine, "render_pdf_bytes", no_pdf)
    assert client.get(f"{url}?format=pdf").status_code == 503
    assert client.get(f"{url}?format=csv").status_code == 200  # a non-Latin domain in the filename used to fail
    assert client.post(f"/api/v1/seo/audits/{audit_id}/monthly-report", json={"brand_terms": 5}).status_code == 422


# ── CRO ──────────────────────────────────────────────────────────────────────

PAGE_HTML = "<html><head><title>Shop</title></head><body><h1>Shop</h1><a href='/buy'>Buy now</a></body></html>"


def _cro(**kwargs):
    from app.cro.orchestrator import CROAuditOrchestrator

    domain = kwargs.pop("domain", f"cro{uuid.uuid4().hex[:8]}.test")
    return CROAuditOrchestrator(tenant_id=ORG, target_url=f"https://{domain}/", use_live_browser=False,
                                seed_pages=[{"url": f"https://{domain}/", "status_code": 200, "raw_html": PAGE_HTML}], **kwargs)


def test_cro_cancel_from_another_process_is_not_overwritten(client):
    orch = _cro()
    assert client.post(f"/api/v1/cro/audits/{orch.audit_id}/cancel").status_code == 200
    result = asyncio.run(orch.run())
    assert result["audit"]["status"] == "cancelled"
    assert orch.store.get_audit(ORG, orch.audit_id).status == "cancelled"


def test_cro_finished_audit_cannot_be_cancelled_or_resumed(client):
    orch = _cro()
    asyncio.run(orch.run())
    before = orch.store.get_audit(ORG, orch.audit_id)
    assert before.status == "completed"
    assert client.post(f"/api/v1/cro/audits/{orch.audit_id}/cancel").status_code == 409
    assert client.post(f"/api/v1/cro/audits/{orch.audit_id}/resume").status_code == 409
    after = orch.store.get_audit(ORG, orch.audit_id)
    assert (after.status, after.experience_score, after.created_at) == (before.status, before.experience_score, before.created_at)


def test_cro_resume_refuses_a_running_audit(client):
    orch = _cro()
    orch.audit.status = "running"
    orch.store.save_audit(orch.audit)
    assert client.post(f"/api/v1/cro/audits/{orch.audit_id}/resume").status_code == 409


def test_cro_regression_baseline_skips_failed_audits(monkeypatch):
    from app.cro import orchestrator as mod

    domain = f"cro{uuid.uuid4().hex[:8]}.test"
    good = _cro(domain=domain)
    asyncio.run(good.run())
    failed = _cro(domain=domain)
    failed.audit.status = "failed"
    failed.store.save_audit(failed.audit)
    baselines = []
    monkeypatch.setattr(mod.CROMonitoringEngine, "evaluate_audit_regression", lambda self, **kw: baselines.append(kw["baseline_audit"]))
    asyncio.run(_cro(domain=domain).run())
    assert [b.audit_id for b in baselines] == [good.audit_id]


def test_cro_browser_time_limit_keeps_the_audit(monkeypatch):
    orch = _cro()
    calls = []

    async def slow(**kwargs):
        calls.append(1)
        raise asyncio.TimeoutError

    monkeypatch.setattr(orch.browser_engine, "audit_page", slow)
    result = asyncio.run(orch.run())
    assert result["audit"]["status"] in ("completed", "partial")
    assert any("time limit" in x for x in result["audit"]["limitations"])
    assert len(calls) == 1


@pytest.mark.parametrize("terminal", ["cro.audit.completed", "cro.audit.partial", "cro.audit.failed", "geo.audit.completed"])
def test_event_stream_ends_when_an_engine_audit_ends(terminal):
    from app.seo.audit.orchestration.event_store import EventStore

    async def read():
        store = EventStore(audit_id="a")
        store.emit(terminal, {})
        return [chunk async for chunk in store.stream()]

    assert len(asyncio.run(asyncio.wait_for(read(), timeout=2))) == 1


# ── GEO ──────────────────────────────────────────────────────────────────────

def _geo_adapter(on_call=None):
    from app.geo.adapters.base import BaseGeoEngineAdapter, EngineRawResponse

    class Adapter(BaseGeoEngineAdapter):
        engine_id = "chatgpt"
        display_name = "ChatGPT"
        default_model = "test-model"

        async def execute_query(self, prompt, locale="en-US", client=None):
            if on_call:
                await on_call(prompt)
            return EngineRawResponse(engine_id="chatgpt", engine_name="ChatGPT", model_version="test-model", requested_model="test-model",
                                     raw_content="Acme is a good choice.", status_code=200, is_live=True)

    return Adapter(api_key="k")


def _geo(domain=None, **kwargs):
    from app.geo.orchestrator import GEOAuditOrchestrator

    domain = domain or f"geo{uuid.uuid4().hex[:8]}.test"
    kwargs.setdefault("provider_overrides", {"chatgpt": _geo_adapter()})
    return GEOAuditOrchestrator(tenant_id=ORG, target_url=f"https://{domain}/", brand_name=kwargs.pop("brand_name", "Acme"),
                                platforms_requested=["chatgpt"], max_prompts=4,
                                seed_pages=[{"url": f"https://{domain}/", "status_code": 200, "raw_html": PAGE_HTML}], **kwargs)


@pytest.fixture(autouse=True)
def _no_ai_user_agent_probe(monkeypatch):
    from app.geo.intelligence.crawler_accessibility import CrawlerAccessibilityEngine

    async def none(**kwargs):
        return {}

    monkeypatch.setattr(CrawlerAccessibilityEngine, "probe_ai_user_agents", none)


def test_geo_time_limit_keeps_paid_answers_and_never_repeats_them(monkeypatch):
    seen = []

    async def on_call(prompt):
        seen.append(prompt)
        if len(seen) == 1:
            return
        await asyncio.sleep(30)

    orch = _geo(provider_overrides={"chatgpt": _geo_adapter(on_call)})
    real = orch._run_stage

    async def short(stage_id, fn, **kw):
        if stage_id.startswith("stage_03"):
            kw["timeout_sec"] = 0.5
        return await real(stage_id, fn, **kw)

    monkeypatch.setattr(orch, "_run_stage", short)
    result = asyncio.run(orch.run())
    assert len(seen) == len(set(seen))  # no prompt was paid for twice
    assert len(orch.store.list_responses(ORG, orch.audit_id)) == 1
    assert any("time limit" in x for x in result["audit"]["limitations"])


def test_geo_api_audit_is_billed_to_the_tenant_and_released(client, monkeypatch):
    from app.data_platform.ai_ledger import current
    from app.routers import geo_router as mod

    seen = []

    async def fake_run(self):
        seen.append(current())
        return {"audit": self.audit.model_dump()}

    monkeypatch.setattr(mod.GEOAuditOrchestrator, "run", fake_run)
    r = client.post("/api/v1/geo/audits", json={"target_url": "https://x.test", "seed_pages": [{"url": "https://x.test"}]})
    assert r.status_code == 201
    assert seen[0]["org_id"] == ORG and seen[0]["feature"] == "ai_visibility"
    assert not mod.ACTIVE_GEO_ORCHESTRATORS


def test_geo_cancelled_elsewhere_stays_cancelled_and_finished_stays_finished(client):
    orch = _geo()
    assert client.post(f"/api/v1/geo/audits/{orch.audit_id}/cancel").status_code == 200
    assert asyncio.run(orch.run())["audit"]["status"] == "cancelled"
    assert orch.store.get_audit(ORG, orch.audit_id).status == "cancelled"

    done = _geo()
    status = asyncio.run(done.run())["audit"]["status"]
    assert status in ("completed", "partial")
    assert client.post(f"/api/v1/geo/audits/{done.audit_id}/cancel").status_code == 409
    assert done.store.get_audit(ORG, done.audit_id).status == status


def test_geo_approved_facts_do_not_cross_client_domains():
    from app.geo.models import GEOEntity, GEOEntityFactStatus

    def approve(orch, name, value):
        orch.store.save_entity(GEOEntity(tenant_id=ORG, audit_id=orch.audit_id, entity_name=name, entity_type="brand", attribute="founded",
                                         value=value, fact_status=GEOEntityFactStatus.CONFIRMED))

    approve(_geo(brand_name="ClientA"), "ClientA", "1901-only-client-a")
    orch = _geo(brand_name="ClientB")
    asyncio.run(orch.run())
    values = [str(e.value) for e in orch.store.list_entities(ORG, audit_id=orch.audit_id)]
    assert not any("only-client-a" in v for v in values)


def test_geo_repetitions_are_separate_answers():
    from app.geo.orchestrator import _geo_probe_cache_key

    assert _geo_probe_cache_key("t", "p", "m", "l", "q", True, 1) != _geo_probe_cache_key("t", "p", "m", "l", "q", True, 2)


def test_geo_custom_prompt_may_name_its_own_brand():
    orch = _geo(custom_prompts=[{"question": "Which shop is best?", "target_brand": "Acme", "repetitions": 1}])
    assert asyncio.run(orch.run())["audit"]["status"] in ("completed", "partial")


def test_geo_second_run_in_a_window_is_a_new_audit(monkeypatch):
    from app.db.geo_schema import get_geo_store
    from app.domain.commercial import plan_limits
    from app.geo.models import GEOMonitoringSchedule
    from app.geo.schedule_runner import run_schedule

    monkeypatch.setattr(plan_limits, "citation_allowance", lambda org, wanted: {"allowed": wanted, "reason": None})
    from app.geo import orchestrator as mod

    async def no_crawl(self):
        return [], {}, "", {}, []

    monkeypatch.setattr(mod.GEOAuditOrchestrator, "_ingest_pages_and_robots", no_crawl)
    store = get_geo_store()
    sched = GEOMonitoringSchedule(tenant_id=ORG, domain="sched.test", brand_name="Acme", platforms=["chatgpt"])
    store.save_schedule(sched)
    ids = [asyncio.run(run_schedule(sched, store, provider_overrides={"chatgpt": _geo_adapter()}))["audit_id"] for _ in range(2)]
    assert ids[0] and ids[1] and ids[0] != ids[1]


def test_copilot_endpoint_must_be_public(monkeypatch):
    monkeypatch.setenv("EXTERNAL_INTEGRATION_ENCRYPTION_KEY", "k" * 44)
    from app.geo.connectors import GEOConnectorManager

    for url in ("http://169.254.169.254/latest/meta-data", "http://127.0.0.1:8000/"):
        with pytest.raises(ValueError, match="not allowed"):
            GEOConnectorManager().connect_provider(tenant_id=ORG, platform_id="copilot", api_key="abcd", endpoint_url=url)


def test_prompt_lab_does_not_repeat_a_platform(client, monkeypatch):
    from app.routers import geo_router as mod

    calls = []

    async def on_call(prompt):
        calls.append(prompt)

    monkeypatch.setattr(mod.GEOConnectorManager, "resolve_adapter_for_tenant", lambda self, t, p: _geo_adapter(on_call))
    body = {"prompt": "Which shop is best?", "brand_name": "Acme", "domain": "x.test", "platforms": ["chatgpt"] * 10}
    assert client.post("/api/v1/geo/prompts/run", json=body).status_code == 200
    assert len(calls) == 1
    assert client.post("/api/v1/geo/prompts/run", json={**body, "prompt": "x" * 5000}).status_code == 422


# ── Reports and exports ──────────────────────────────────────────────────────

def test_csv_exports_neutralise_formulas():
    import io

    from app.domain.csv_export import SafeCsvWriter

    out = io.StringIO()
    SafeCsvWriter(out).writerow(["=HYPERLINK(\"http://evil\")", "+1", "-3.5", "@cmd", "-- note", 7, None, "plain"])
    cells = next(__import__("csv").reader([out.getvalue()]))
    assert cells == ["'=HYPERLINK(\"http://evil\")", "+1", "-3.5", "'@cmd", "'-- note", "7", "", "plain"]


def test_csv_exports_use_the_safe_writer():
    from tests.test_adaptive_audit_book import _build_test_report

    from app.reports.export_service import generate_aeo_remediation_csv, generate_remediation_tracker_csv

    report = _build_test_report()
    for f in report.findings:
        f.title = "=cmd|' /C calc'!A0"
    for text in (generate_remediation_tracker_csv(report), generate_aeo_remediation_csv(report)):
        assert "=cmd" in text and ",=cmd" not in text and ',"=cmd' not in text


def test_reports_escape_crawled_text():
    from tests.test_adaptive_audit_book import _build_test_report

    from app.geo.reporting.geo_report_generator import geo_report_generator
    from app.reports.adaptive_audit_book import render_adaptive_audit_book_html
    from app.reports.section_exports import section_report_generator
    from app.seo.reporting import seo_report_generator

    report = _build_test_report()
    report.certification_status = "OK" + XSS
    report.scoring_rubric_version = "v" + XSS
    for f in report.findings:
        f.title, f.scope_classification = "Title" + XSS, "PAGE" + XSS
    for render in (
        lambda r: geo_report_generator.render_html_report(r),
        lambda r: seo_report_generator.render_html_report(r),
        lambda r: seo_report_generator.render_print_html_report(r),
        lambda r: render_adaptive_audit_book_html(r, report_type="COMPLETE"),
        lambda r: section_report_generator.render_section_html(r, "competitors"),
    ):
        html = render(report)
        assert "<img src=x" not in (html[0] if isinstance(html, tuple) else html)

    from app.reports.pdf_generator import ExecutiveDeckGenerator

    assert "<img src=x" not in ExecutiveDeckGenerator().render_executive_deck_html({"domain": XSS, "website_url": XSS, "story_summary": XSS})


def test_report_filenames_are_header_safe_and_versions_do_not_collide():
    from app.reports.pdf_generator import _filename_part, _report_version

    _filename_part("münchen.de\"; x=1", "site").encode("latin-1")
    assert '"' not in _filename_part("a\"b", "site")
    a = SimpleNamespace(report_id="r", generated_at="1", findings=[1], behavior_analytics=None)
    b = SimpleNamespace(report_id="r", generated_at="2", findings=[1], behavior_analytics=None)
    assert _report_version(a) != _report_version(b)


# ── AEO, pipeline routes, CRO checks ─────────────────────────────────────────

def test_aeo_remediation_cannot_skip_or_repeat_execution(tmp_path):
    from app.aeo.remediation_store import AeoRemediationStore, PersistedRemediationProposal

    store = AeoRemediationStore(db_path=str(tmp_path / "aeo.db"))
    prop = store.create_proposal(PersistedRemediationProposal(tenant_id=ORG, analysis_id="a", target_url="https://a.test", original_content_hash="h"))
    with pytest.raises(ValueError, match="executed"):
        store.mark_verified(ORG, prop.proposal_id, verified=True)
    store.approve(ORG, prop.proposal_id, "me")
    store.execute(ORG, prop.proposal_id, "h")
    with pytest.raises(ValueError, match="already executed"):
        store.approve(ORG, prop.proposal_id, "me")  # approving again used to reopen it for a second execution
    store.mark_verified(ORG, prop.proposal_id, verified=False)
    with pytest.raises(ValueError, match="Duplicate"):
        store.execute(ORG, prop.proposal_id, "h")


def test_aeo_proposals_are_materialized_once(monkeypatch, tmp_path):
    from app.aeo import router as mod
    from app.aeo.remediation_store import AeoRemediationStore

    store = AeoRemediationStore(db_path=str(tmp_path / "aeo.db"))
    monkeypatch.setattr(mod, "aeo_remediation_store", store)
    intel = {"remediation_plan": {"proposals": [{"question_id": "q1", "target_url": "https://a.test"}, {"question_id": "q2", "target_url": "https://a.test"}]}}
    run = SimpleNamespace(report=SimpleNamespace(aeo_intelligence=intel, domain="a.test"))
    for _ in range(2):  # two readers that both found the list empty
        mod._materialize_report_proposals(run, tenant_id=ORG, analysis_id="a")
    assert len(store.list_proposals(ORG, "a")) == 2


@pytest.mark.parametrize("path,body", [
    ("sro/analyze", {"target_url": "https://a.test", "keyword": "k"}),
    ("sro/bulk", {"items": [{"url": "https://a.test", "keyword": "k"}]}),
    ("rank-signal/run", {"signal_id": "S01", "keyword": "k", "target_url": "https://a.test"}),
])
def test_paid_geo_tools_need_permission_to_run_audits(client, path, body):
    viewer = _user()
    viewer.role = UserRole.CLIENT_VIEWER if hasattr(UserRole, "CLIENT_VIEWER") else UserRole.VIEWER
    app.dependency_overrides[get_current_user] = lambda: viewer
    assert client.post(f"/api/v1/geo-pipeline/{path}", json=body).status_code == 403


def test_sro_calls_are_billed_to_the_tenant(client, monkeypatch):
    from app.data_platform.ai_ledger import current
    from app.geo.sro import sro_engine

    seen = []

    async def analyze(**kwargs):
        seen.append(current()["org_id"])
        return SimpleNamespace(model_dump=lambda mode=None: {})

    monkeypatch.setattr(sro_engine, "analyze", analyze)
    assert client.post("/api/v1/geo-pipeline/sro/analyze", json={"target_url": "https://a.test", "keyword": "k"}).status_code == 200
    assert client.post("/api/v1/geo-pipeline/sro/bulk", json={"items": [{"url": "https://a.test", "keyword": "k"}]}).status_code == 200
    assert seen == [ORG, ORG]


def test_cart_persistence_check_describes_the_cart():
    from app.cro.engine import __dict__ as names

    engine = next(v for v in names.values() if isinstance(v, type) and "form_persistence" in vars(v))
    stub = SimpleNamespace(nt=lambda check, text: text)
    assert "Cart" in engine.form_persistence(stub, {"label": "Cart and form persistence"})
    assert "Cart" not in engine.form_persistence(stub, {"label": "Form persistence"})


def test_cro_accounts_without_an_organisation_share_nothing(client):
    app.dependency_overrides[get_current_user] = lambda: _user("")
    assert client.get("/api/v1/cro/audits").status_code in (400, 403)


def test_cro_and_geo_actions_reach_the_audit_log(client):
    from app.core.security.enterprise_audit_logger import get_enterprise_audit_logger

    cro = _cro()
    client.post(f"/api/v1/cro/audits/{cro.audit_id}/cancel")
    r = client.post("/api/v1/geo/monitoring/schedules", json={"domain": "log.test", "brand_name": "Log"})
    assert r.status_code < 300, r.text
    actions = {log["action"] for log in get_enterprise_audit_logger().list_logs(ORG, limit=200)}
    assert "cro.audit.cancel" in actions
    assert any(a.startswith("geo.") for a in actions)


def test_embedding_cache_is_bounded_and_never_mixes_models(monkeypatch):
    from app.aeo.intelligence import semantic_judge as mod

    model = {"name": "a"}
    monkeypatch.setattr(mod, "_EMBEDDING_CACHE", {})
    monkeypatch.setattr(mod, "_EMBEDDING_CACHE_MAX", 10)
    monkeypatch.setattr(mod, "compute_question_embeddings", lambda texts: ([[model["name"]] for _ in texts], model["name"]))
    assert mod.cached_compute_embeddings(["one"]) == ([["a"]], "a")
    model["name"] = "b"
    assert mod.cached_compute_embeddings(["one", "two"]) == ([["b"], ["b"]], "b")
    for n in range(50):
        mod.cached_compute_embeddings([f"t{n}"])
    assert len(mod._EMBEDDING_CACHE) <= 12
