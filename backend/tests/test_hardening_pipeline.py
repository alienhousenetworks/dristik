"""Regressions for the audit pipeline: shared state between processes, tenant isolation, honest retests,
bounded crawls and LLM gateway behaviour."""
from __future__ import annotations

import asyncio
import gzip
import threading
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.domain.enums import AnalysisStage, Category, FindingStatus, PatchApprovalStatus, Severity
from app.domain.models import (
    AnalysisRun,
    BusinessProfile,
    ExecutiveReport,
    Finding,
    FindingEvidence,
    HonestScores,
    OverallScoreResult,
    RemediationPatch,
    ThreeWayComparison,
)
from app.identity.authorizer import UserIdentity
from app.identity.deps import get_current_user
from app.orchestration.orchestrator import orchestrator
from app.remediation.verification_loop import finding_page_urls, verification_loop_service

SITE = "https://acme-hardening.example"


def _finding(**kw) -> Finding:
    base = dict(finding_id="F-1", category=Category.TECHNICAL_SEO, severity=Severity.HIGH,
                title="Missing canonical tag", finding="No rel=canonical found.",
                description="Missing canonical link tag.", recommendation="Add a canonical tag.")
    return Finding(**{**base, **kw})


def _report(aid: str, org: str, findings=()) -> ExecutiveReport:
    return ExecutiveReport(
        report_id=f"rep_{aid}", analysis_id=aid, org_id=org, website_url=SITE, domain="acme-hardening.example",
        generated_at="December 20, 2026",
        business_profile=BusinessProfile(
            business_name="Acme", industry="Software", niche="CRM", products=["CRM"], services=["Setup"],
            target_audience="CTOs", geography="Global", business_model="B2B SaaS", value_proposition="Simple"),
        scores=OverallScoreResult(overall_score=70.0, grade="B", health_label="Good"),
        story_summary="s", primary_strategic_opportunity="o", consultant_advice_what_to_ignore="i",
        three_way_comparison=ThreeWayComparison(
            human_visitor_perspective="h", search_engine_perspective="s", ai_answer_engine_perspective="a"),
        honest_scores=HonestScores(human_score=70, google_score=70, ai_citation_score=70, score_band="Good"),
        findings=list(findings),
    )


def _run(org: str = "org_pipe_a", status=AnalysisStage.COMPLETED, findings=None) -> AnalysisRun:
    aid = f"ana_pipe_{uuid.uuid4().hex[:10]}"
    now = datetime.now(timezone.utc).isoformat()
    return AnalysisRun(
        analysis_id=aid, org_id=org, website_url=SITE, status=status, progress_percentage=0, created_at=now,
        updated_at=now, report=None if findings is None else _report(aid, org, findings))


@pytest.fixture
def saved():
    """Store a run as another process would have: in the database, not in this process's memory."""
    made = []

    def save(run: AnalysisRun) -> AnalysisRun:
        made.append(run)
        orchestrator.repository.save_run(run, findings=run.report.findings if run.report else [])
        orchestrator.runs.pop(run.analysis_id, None)
        return run

    yield save
    for run in made:
        orchestrator.runs.pop(run.analysis_id, None)
        orchestrator.repository.delete_run(run.analysis_id, org_id=run.org_id)


def _client(org: str = "org_pipe_a") -> TestClient:
    from app.api.routes.audits.enterprise_contract import router

    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    app.dependency_overrides[get_current_user] = lambda: UserIdentity(
        user_id="u_pipe", email="a@example.com", org_id=org, role="owner")
    return TestClient(app)


def _forget(run: AnalysisRun) -> AnalysisRun:
    """What a different API process sees."""
    orchestrator.runs.pop(run.analysis_id, None)
    return orchestrator.get_run(run.analysis_id)


# ------------------------------------------------------------------ state shared between processes
def test_api_sees_the_result_a_separate_worker_stored(saved):
    run = saved(_run(status=AnalysisStage.QUEUED))
    assert orchestrator.get_run(run.analysis_id).status == AnalysisStage.QUEUED  # now cached here
    done = run.model_copy(update={"status": AnalysisStage.COMPLETED, "progress_percentage": 100,
                                  "report": _report(run.analysis_id, run.org_id, [_finding()]),
                                  "updated_at": "2099-01-01T00:00:00+00:00"})
    orchestrator.repository.save_run(done, findings=done.report.findings)

    seen = orchestrator.get_run(run.analysis_id)
    assert seen.status == AnalysisStage.COMPLETED
    assert seen.report is not None and seen.report.findings[0].finding_id == "F-1"


def test_pause_and_stop_work_from_a_thread_and_refuse_a_finished_audit(saved):
    active = saved(_run(status=AnalysisStage.INGESTING))
    outcome = {}
    thread = threading.Thread(target=lambda: outcome.update(ok=orchestrator.stop_analysis_pipeline(active.analysis_id)))
    thread.start()
    thread.join()
    assert outcome["ok"] is True
    assert _forget(active).status == AnalysisStage.STOPPED

    finished = saved(_run(findings=[]))
    assert orchestrator.pause_analysis_pipeline(finished.analysis_id) is False
    assert orchestrator.stop_analysis_pipeline(finished.analysis_id) is False
    assert _forget(finished).status == AnalysisStage.COMPLETED


def test_domain_caches_are_separate_per_organisation():
    assert orchestrator.domain_key("org_a", "acme.com") != orchestrator.domain_key("org_b", "acme.com")


def test_api_process_does_not_run_jobs_when_a_worker_owns_the_queue(monkeypatch):
    import app.main as main
    from app.api.routes.audits.analyses import _process_without_worker_loop
    from app.workers.queue import task_queue

    monkeypatch.setattr(type(task_queue), "is_running", False, raising=False)
    added = []
    tasks = SimpleNamespace(add_task=lambda fn, *a: added.append(fn))
    monkeypatch.setattr(main, "background_workers_enabled", lambda: False)
    _process_without_worker_loop(tasks)
    assert added == []
    monkeypatch.setattr(main, "background_workers_enabled", lambda: True)
    _process_without_worker_loop(tasks)
    assert len(added) == 1


def test_resume_queues_the_audit_with_the_settings_it_was_ordered_with(saved, monkeypatch):
    from app.workers.queue import task_queue

    run = saved(_run(status=AnalysisStage.STOPPED))
    ordered = {"audit_tier": "basic", "target_pillars": ["seo"], "max_pages": 7, "credits_charged": 40,
               "website_url": SITE, "org_id": run.org_id}
    queued = []
    monkeypatch.setattr(orchestrator, "_original_job_payload", lambda aid: dict(ordered))
    monkeypatch.setattr(orchestrator, "_full_run_active", lambda aid: False)
    monkeypatch.setattr(task_queue, "enqueue_job", lambda kind, payload, **kw: queued.append((kind, payload)))
    assert asyncio.run(orchestrator.resume_analysis_pipeline(run.analysis_id)) is True
    kind, payload = queued[0]
    assert kind == "audit.execute" and {k: payload[k] for k in ordered} == ordered


def test_credits_come_back_when_the_audit_cannot_be_queued(monkeypatch):
    from app.api.routes.audits import analyses
    from app.identity.store import get_store
    from app.main import app
    from app.workers.queue import task_queue

    client = TestClient(app, raise_server_exceptions=False)
    user = client.post("/api/v1/auth/signup", json={
        "full_name": "Queue Owner", "email": f"q_{uuid.uuid4().hex[:8]}@example.com", "password": "OwnerPass1",
        "organization_name": "Queue Org"}).json()["user"]
    get_store().add_credits(user["org_id"], 5000, entry_type="PURCHASE", reference_id=uuid.uuid4().hex, note="test")
    before = get_store().get_credit_balance(user["org_id"])
    monkeypatch.setattr(analyses.settings, "ENFORCE_CREDITS", True)
    monkeypatch.setattr("app.core.security.ssrf.is_safe_url", lambda *a, **k: (True, "ok"))

    seen = []

    def full(*a, **kw):
        seen.append(get_store().get_credit_balance(user["org_id"]))
        raise analyses.QuotaExceeded("too many jobs")

    monkeypatch.setattr(task_queue, "enqueue_job", full)
    res = client.post("/api/v1/analyses", json={"website_url": "https://example.com", "audit_tier": "basic", "max_crawl_pages": 1})
    assert res.status_code == 429, res.text
    assert seen and seen[0] < before  # it had been charged
    assert get_store().get_credit_balance(user["org_id"]) == before
    assert client.get("/api/v1/analyses").json() in ([], {"analyses": []}) or "example.com" not in client.get("/api/v1/analyses").text


# ------------------------------------------------------------------ patches
def _patch(title: str) -> RemediationPatch:
    return RemediationPatch(
        patch_id="PATCH-001", finding_id="F-1", title=title, category=Category.TECHNICAL_SEO,
        after_snippet="<x/>", explanation="e", approval_status=PatchApprovalStatus.APPROVED)


def test_same_patch_number_in_two_organisations_does_not_collide(tmp_path):
    from app.remediation.store import RemediationStore, scoped_patch_id

    store = RemediationStore(str(tmp_path / "r.db"))
    for aid, org in (("ana_1", "org_a"), ("ana_2", "org_b")):
        patch = _patch(f"for {org}")
        patch.patch_id = scoped_patch_id(aid, patch.patch_id)
        store.upsert_patch(patch, analysis_id=aid, org_id=org)
    assert [p.title for p in store.list_patches(analysis_id="ana_1", org_id="org_a")] == ["for org_a"]
    assert [p.title for p in store.list_patches(analysis_id="ana_2", org_id="org_b")] == ["for org_b"]

    with pytest.raises(ValueError):  # an id that belongs to another audit is refused, not overwritten
        stolen = _patch("stolen")
        stolen.patch_id = "ana_1-PATCH-001"
        store.upsert_patch(stolen, analysis_id="ana_2", org_id="org_b")


def test_a_patch_is_claimed_by_one_deployment_at_a_time(tmp_path):
    from app.remediation.store import RemediationStore

    store = RemediationStore(str(tmp_path / "r.db"))
    patch = _patch("p")
    store.upsert_patch(patch, analysis_id="ana_1", org_id="org_a")
    assert store.claim_patch_deployment(patch.patch_id) is True
    assert store.claim_patch_deployment(patch.patch_id) is False
    store.upsert_patch(patch, analysis_id="ana_1", org_id="org_a")  # saved again: the reservation ends
    assert store.claim_patch_deployment(patch.patch_id) is True


# ------------------------------------------------------------------ finding assign and retest
class _Site:
    """Stands in for the live site: url -> (status, html), or an exception."""

    def __init__(self, monkeypatch, pages):
        from app.remediation import verification_loop

        def handler(request: httpx.Request) -> httpx.Response:
            answer = pages[str(request.url)]
            if isinstance(answer, Exception):
                raise answer
            return httpx.Response(answer[0], text=answer[1], headers={"content-type": "text/html"})

        monkeypatch.setattr(verification_loop, "safe_async_client", lambda **kw: httpx.AsyncClient(
            transport=httpx.MockTransport(handler), **kw))


def _page(url: str, canonical: bool = True) -> str:
    link = f'<link rel="canonical" href="{url}">' if canonical else ""
    return f'<html><head><title>Acme</title><meta name="description" content="Acme CRM">{link}</head></html>'


def test_assign_survives_in_another_process_and_cannot_verify(saved):
    run = saved(_run(findings=[_finding()]))
    client = _client()
    res = client.post("/api/v1/findings/F-1/assign", params={"analysis_id": run.analysis_id},
                      json={"owner": "Web team", "status": "IN_PROGRESS"})
    assert res.status_code == 200, res.text
    stored = _forget(run).report.findings[0]
    assert stored.owner == "Web team" and stored.status == FindingStatus.IN_PROGRESS
    for status in ("VERIFIED", "VERIFIED_FIXED"):
        assert client.post("/api/v1/findings/F-1/assign", params={"analysis_id": run.analysis_id},
                           json={"status": status}).status_code == 400


def test_findings_of_another_organisation_are_not_found(saved):
    run = saved(_run(findings=[_finding()]))
    other = _client("org_pipe_b")
    for call in (other.post("/api/v1/findings/F-1/assign", params={"analysis_id": run.analysis_id}, json={"owner": "x"}),
                 other.post("/api/v1/findings/F-1/retest", params={"analysis_id": run.analysis_id}, json={})):
        assert call.status_code == 404


def test_retest_ignores_the_clients_claim_and_uses_the_live_page(saved, monkeypatch):
    run = saved(_run(findings=[_finding(affected_urls=[f"{SITE}/a"])]))
    pages = {f"{SITE}/a": (200, _page(f"{SITE}/a", canonical=False))}
    _Site(monkeypatch, pages)
    client = _client()

    def retest(body):
        return client.post("/api/v1/findings/F-1/retest", params={"analysis_id": run.analysis_id}, json=body)

    res = retest({"passed": True, "verified_by": "ceo", "observed_after": "it is fixed"})
    assert res.status_code == 200, res.text
    assert res.json()["passed"] is False and res.json()["status"] == "RETEST_FAILED"
    stored = _forget(run).report.findings[0]
    assert stored.status == FindingStatus.RETEST_FAILED and stored.change_history[-1]["verified_by"] == "automated_retest"

    pages[f"{SITE}/a"] = (200, _page(f"{SITE}/a"))
    assert retest({"passed": False}).json()["status"] == "VERIFIED_FIXED"
    stored = _forget(run).report.findings[0]
    assert stored.status == FindingStatus.VERIFIED_FIXED and stored.resolution_status == "RESOLVED"
    assert stored.remediation_verification.status == "RESOLVED"


def test_retest_needs_every_affected_page_to_pass(saved, monkeypatch):
    run = saved(_run(findings=[_finding(affected_urls=[f"{SITE}/a", f"{SITE}/b"])]))
    _Site(monkeypatch, {f"{SITE}/a": (200, _page(f"{SITE}/a")), f"{SITE}/b": (200, _page(f"{SITE}/b", canonical=False))})
    res = _client().post("/api/v1/findings/F-1/retest", params={"analysis_id": run.analysis_id}, json={})
    assert res.json()["status"] == "RETEST_FAILED"


@pytest.mark.parametrize("finding, answer", [
    (_finding(affected_urls=[f"{SITE}/a"]), (503, "busy")),
    (_finding(affected_urls=[f"{SITE}/a"]), httpx.ConnectError("down")),
    (_finding(affected_urls=[f"{SITE}/a"], title="Missing HSTS header", finding="No HSTS.",
              description="Header is absent.", recommendation="Add the header."), (200, "<html></html>")),
], ids=["blocked", "unreachable", "no-automated-check"])
def test_retest_refuses_when_nothing_could_be_checked(saved, monkeypatch, finding, answer):
    run = saved(_run(findings=[finding]))
    _Site(monkeypatch, {f"{SITE}/a": answer})
    res = _client().post("/api/v1/findings/F-1/retest", params={"analysis_id": run.analysis_id}, json={"passed": True})
    assert res.status_code == 409
    stored = _forget(run).report.findings[0]
    assert stored.status == finding.status and not stored.change_history and stored.remediation_verification is None


def test_a_page_that_answers_does_not_prove_an_unknown_defect_fixed():
    finding = _finding(title="Missing HSTS header", finding="No HSTS.", description="Absent.", recommendation="Add it.")
    report = asyncio.run(verification_loop_service.verify_finding(
        finding=finding, website_url=SITE, live_html="<html></html>", live_status=200))
    assert report.status == "INCONCLUSIVE"


def test_retest_only_visits_the_audited_site():
    finding = _finding(affected_urls=[f"{SITE}/a"], evidence=[
        FindingEvidence(evidence_id="e1", type="HTML", url="https://competitor.example/x", snippet="x")])
    assert finding_page_urls(finding, SITE) == [f"{SITE}/a"]


# ------------------------------------------------------------------ behaviour data refresh
def test_behaviour_refresh_recomputes_the_scorecard_and_drops_cached_books(saved, monkeypatch, tmp_path):
    from app.api.routes.audits import behavior
    from app.domain.scoring.canonical_scorecard import CanonicalScorecardEngine
    from app.reports import pdf_generator

    def heatmaps(report):
        card = CanonicalScorecardEngine.evaluate_from_report(report)
        return next(c.status for p in card.pillars.values() for c in p.capabilities if c.capability_id == "heatmaps")

    run = _run(findings=[])
    assert heatmaps(run.report) != "MEASURED"  # the scorecard is now part of the stored report
    saved(run)
    monkeypatch.setattr(pdf_generator, "_RUNS_ROOT", tmp_path)
    books = pdf_generator._book_cache_path(run.analysis_id, "master").parent
    books.mkdir(parents=True)
    names = {k: books / f"{k}-0123456789.{pdf_generator.BOOK_TEMPLATE_VERSION}.pdf" for k in ("master", "cro", "seo")}
    for path in names.values():
        path.write_bytes(b"%PDF")
    data = {"providers": {"posthog": {"state": "MEASURED", "pages": {}}}}
    monkeypatch.setattr("app.connectors.behavior.collect_behavior_analytics", lambda org, urls: data)

    app = FastAPI()
    app.include_router(behavior.router)
    app.dependency_overrides[get_current_user] = lambda: UserIdentity(
        user_id="u_pipe", email="a@example.com", org_id=run.org_id, role="owner")
    res = TestClient(app).post(f"/analyses/{run.analysis_id}/behavior/refresh")
    assert res.status_code == 200, res.text
    report = _forget(run).report
    assert report.behavior_analytics == data
    assert heatmaps(report) == "MEASURED"
    assert {k for k, path in names.items() if path.exists()} == {"seo"}


# ------------------------------------------------------------------ comparison of two audits
def test_comparison_keeps_unmeasured_values_empty(monkeypatch):
    from app.api.routes import findings as route

    measured, unmeasured = _report("ana_x", "org"), _report("ana_y", "org")
    monkeypatch.setattr(route, "displayed_composite", lambda r: 72.0 if r is measured else None)
    out = route.compare_audit_reports(measured, unmeasured)
    assert out["score_deltas"]["base_overall_score"] == 72.0
    assert out["score_deltas"]["target_overall_score"] is None
    assert out["overall_score_delta"] is None and out["score_delta"] is None
    assert out["base_ttfb_median_ms"] is None and out["ttfb_median_delta"] is None
    assert not [a for a in out["alerts"] if a["alert_type"] == "SCORE_DROP"]  # was "dropped by 72 points"

    monkeypatch.setattr(route, "displayed_composite", lambda r: 72.0 if r is measured else 60.0)
    assert route.compare_audit_reports(measured, unmeasured)["overall_score_delta"] == -12


# ------------------------------------------------------------------ crawling
def test_browser_is_unavailable_when_chromium_was_never_downloaded(monkeypatch, tmp_path):
    from app.crawl import browser

    pytest.importorskip("playwright")
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(tmp_path))
    assert browser._chromium_installed(True) is False


def test_compressed_sitemap_cannot_expand_without_limit(monkeypatch):
    from app.api.routes.audits import deep_crawls as dc

    monkeypatch.setattr(dc, "MAX_SITEMAP_BYTES", 1000)
    assert len(dc._gunzip(gzip.compress(b"a" * 5_000_000))) == 1000


def test_deep_crawl_reads_a_bounded_body():
    from app.api.routes.audits import deep_crawls as dc

    async def go():
        transport = httpx.MockTransport(lambda r: httpx.Response(200, content=b"a" * 50_000))
        async with httpx.AsyncClient(transport=transport) as client:
            return await dc._get(client, SITE, 1000)

    assert len(asyncio.run(go()).content) == 1000


def test_deep_crawl_that_breaks_reaches_a_final_status(tmp_path, monkeypatch):
    from app.api.routes.audits import deep_crawls as dc
    from app.crawl_orchestration import DeepCrawlStore

    store = DeepCrawlStore(str(tmp_path / "c.sqlite"))
    monkeypatch.setattr(dc, "_store", lambda: store)
    monkeypatch.setattr(dc, "is_public_http_target", lambda u: True)

    async def broken(*a, **kw):
        raise RuntimeError("disk full")

    monkeypatch.setattr(dc, "_discover_sitemaps", broken)
    real = httpx.AsyncClient
    monkeypatch.setattr(dc.httpx, "AsyncClient", lambda **kw: real(
        transport=httpx.MockTransport(lambda r: httpx.Response(404)), **kw))
    store.create_job("j1", "org", SITE, 10, 2)
    asyncio.run(dc._worker("j1", "org"))
    assert store.get_job("j1", "org")["status"] == "PARTIAL"


def test_public_llms_generator_checks_every_redirect_hop(monkeypatch):
    from app.api.routes.audits import public_grader as pg
    from app.core.security import ssrf

    visited = []

    async def network(self, request: httpx.Request) -> httpx.Response:
        visited.append(request.url.host)
        # The internal address is only a middle hop; the last one is public again.
        to = "http://93.184.216.34/end" if "169.254" in request.url.host else "http://169.254.169.254/latest/meta-data/"
        return httpx.Response(200, text="end") if request.url.path == "/end" else httpx.Response(302, headers={"location": to})

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", network)
    monkeypatch.setattr(ssrf, "_resolve_hostname_ips", lambda host, *a, **k: ["93.184.216.34"])
    pg.reset_public_grader_limits()
    app = FastAPI()
    app.include_router(pg.router)
    res = TestClient(app).post("/public/llms-txt", json={"domain": "acme-hardening.com"})
    assert res.status_code == 502
    assert visited and "169.254.169.254" not in visited


def test_public_grader_forgets_old_callers(monkeypatch):
    from app.api.routes.audits import public_grader as pg

    pg.reset_public_grader_limits()
    monkeypatch.setattr(pg, "_HITS_LIMIT", 5)
    for i in range(10):
        pg.enforce_grade_quota(f"ip{i}", now=100.0)
    pg.enforce_grade_quota("late", now=1000.0)
    assert set(pg._hits) == {"late"}
    pg.reset_public_grader_limits()


# ------------------------------------------------------------------ LLM gateway
@pytest.fixture
def llm(monkeypatch):
    from app.core.inference import llm_client as mod

    mod.clear_response_cache()
    mod.provider_circuit_breaker.reset()
    client = mod.LLMClient(api_key="k", base_url="https://llm.example/v1", provider="openrouter")
    answers, calls = [], []

    class Http:
        async def post(self, url, json=None, headers=None, timeout=None):
            calls.append(json)
            status, body = answers.pop(0)
            return httpx.Response(status, json=body, request=httpx.Request("POST", url))

    async def no_wait(*a, **kw):
        return None

    monkeypatch.setattr(mod, "_get_pooled_http_client", lambda: Http())
    monkeypatch.setattr(mod.asyncio, "sleep", no_wait)
    yield SimpleNamespace(mod=mod, client=client, answers=answers, calls=calls)
    mod.clear_response_cache()
    mod.provider_circuit_breaker.reset()


def _answer(text, finish="stop"):
    return 200, {"model": "m", "choices": [{"message": {"content": text}, "finish_reason": finish}],
                 "usage": {"prompt_tokens": 11, "completion_tokens": 7}}


def _ask(llm, **kw):
    return asyncio.run(llm.client.generate_chat_completion(
        **{"model": "m", "system_prompt": "s", "user_prompt": "u", "temperature": 0.0, "response_format": None, **kw}))


def test_llm_cache_separates_requests_that_differ_and_skips_cut_off_answers(llm):
    llm.answers += [_answer("cut", "length"), _answer("whole"), _answer("longer")]
    assert _ask(llm, max_tokens=100)["content"] == "cut"
    assert _ask(llm, max_tokens=100)["content"] == "whole"  # the cut-off answer was not replayed
    assert _ask(llm, max_tokens=100)["cache_hit"] is True
    assert _ask(llm, max_tokens=900)["content"] == "longer"


def test_llm_error_inside_http_200_is_not_an_empty_success(llm):
    llm.answers += [(200, {"error": {"message": "upstream failed"}})] * 10
    with pytest.raises(Exception, match="upstream failed"):
        _ask(llm)


def test_rejected_prompt_does_not_open_the_circuit_for_everyone(llm):
    llm.answers += [(400, {"error": {"message": "prompt too long"}})] * 20
    for i in range(6):
        with pytest.raises(llm.mod.NonRetryableLLMError):
            _ask(llm, user_prompt=f"u{i}")


def test_llm_telemetry_reports_real_tokens(llm):
    llm.answers.append(_answer("hi"))
    events = []
    with llm.mod.use_live_llm_sink(events.append):
        _ask(llm)
    done = next(e for e in events if e["event_type"] == "llm_call.completed")
    assert (done["prompt_tokens"], done["completion_tokens"], done["total_tokens"]) == (11, 7, 18)


def test_server_jira_login_is_never_sent_to_a_callers_address(monkeypatch):
    from app.remediation.sync_engine import CreateIssueRequest, DeveloperSyncEngine

    monkeypatch.setenv("JIRA_BASE_URL", "https://real.atlassian.net")
    monkeypatch.setenv("JIRA_EMAIL", "ops@example.com")
    monkeypatch.setenv("JIRA_API_TOKEN", "server-token")
    req = CreateIssueRequest(project_key="X", finding_id="F-1", title="t", severity="high", impact_explanation="i",
                             remediation_advice="r", jira_base_url="http://127.0.0.1:9")
    out = DeveloperSyncEngine().generate_jira_issue_payload(req)
    assert out["submitted"] is False and out["reason"] == "credentials_not_configured"
