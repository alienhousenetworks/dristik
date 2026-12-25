"""Failures seen in real audits on 2026-12-25: blocked PDFs, discarded reports, dead AI keys, false 'missing' claims."""
import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace

import httpx
import pytest

from app.domain.models import CrawlManifest, PageEvidence


# --- publication date -------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("raw", ["December 25, 2026 - 08:41 UTC", "2026-12-25T08:41:00+00:00", "25 Dec 2026"])
def test_publication_gate_reads_every_date_format_reports_carry(raw):
    from app.reports.books.publication_gate import _parse_date

    assert _parse_date(raw).date() == datetime(2026, 12, 25, tzinfo=timezone.utc).date()


def test_orchestrator_date_format_is_readable_by_the_gate():
    import inspect
    import re

    from app.orchestration import orchestrator
    from app.reports.books.publication_gate import _parse_date

    fmt = re.search(r'generated_at=datetime\.now\(timezone\.utc\)\.strftime\("([^"]+)"\)', inspect.getsource(orchestrator)).group(1)
    assert _parse_date(datetime.now(timezone.utc).strftime(fmt)) is not None


# --- evidence hosts ---------------------------------------------------------------------------------------------------
def test_evidence_host_must_be_used_by_the_site():
    from app.reports.validation_gate import _hosts_used_by_site, _same_site

    page = PageEvidence(url="https://shop.example/", external_links=["https://cdn.shopify.com/s/files/guide.pdf"])
    hosts = _hosts_used_by_site("shop.example", CrawlManifest(domain="shop.example", base_url="https://www.shop.example", pages=[page]))

    def ok(host):
        return any(_same_site(host, h) for h in hosts)

    assert ok("cdn.shopify.com") and ok("blog.shop.example")
    assert not ok("competitor.com")
    assert not ok("evilshop.example")  # a substring match used to accept this


# --- key pool ---------------------------------------------------------------------------------------------------------
@pytest.fixture
def pool(monkeypatch):
    from app.core.config import settings
    from app.core.inference import llm_client as mod

    for name in ("OPENROUTER_API_KEY2", "OPENROUTER_API_KEY3", "OPENROUTER_API_KEYS", "NVIDIA_API_KEY2", "NVIDIA_API_KEY3", "NVIDIA_API_KEYS"):
        monkeypatch.setattr(settings, name, None)
    monkeypatch.setattr(settings, "BRAIN_ROUND_ROBIN", True)
    monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "or-secret-key-abc123")
    monkeypatch.setattr(settings, "NVIDIA_API_KEY", "nv-secret-key-def456")
    monkeypatch.setattr(settings, "NVIDIA_MODEL", "slow-model")
    monkeypatch.setattr(settings, "NVIDIA_MODEL_FALLBACK", "slow-model")
    mod.clear_response_cache()
    mod.provider_circuit_breaker.reset()
    mod._SLOT_COOLDOWN.clear()
    calls, status = [], {"openrouter": 200, "nvidia": 200}

    class Http:
        async def post(self, url, json=None, headers=None, timeout=None):
            prov = "openrouter" if "openrouter" in url else "nvidia"
            calls.append((prov, timeout))
            body = {"model": "m", "choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}], "usage": {}}
            code = status[prov]
            return httpx.Response(code, json=body if code == 200 else {"error": {"message": "no"}}, request=httpx.Request("POST", url))

    async def no_wait(*a, **kw):
        return None

    monkeypatch.setattr(mod, "_get_pooled_http_client", lambda: Http())
    monkeypatch.setattr(mod.asyncio, "sleep", no_wait)
    client = mod.LLMClient(api_key="k", base_url="https://openrouter.ai/api/v1", provider="openrouter")

    def ask(n):
        return asyncio.run(client.generate_chat_completion(model="m", system_prompt="s", user_prompt=f"u{n}", response_format=None, timeout=20))

    yield SimpleNamespace(mod=mod, ask=ask, calls=calls, status=status)
    mod._SLOT_COOLDOWN.clear()
    mod.clear_response_cache()
    mod.provider_circuit_breaker.reset()


@pytest.mark.parametrize("code", [402, 404, 429])
def test_a_failing_key_is_tried_once_then_rested_while_others_answer(pool, code, caplog):
    pool.status["openrouter"] = code
    for n in range(12):
        assert pool.ask(n)["content"] == "ok"  # one provider's failures never block the pool
    assert sum(1 for prov, _ in pool.calls if prov == "openrouter") == 1
    assert "abc123" not in caplog.text


def test_nvidia_gets_longer_than_the_callers_short_timeout(pool):
    pool.status["openrouter"] = 402
    pool.ask(0), pool.ask(1)
    assert {t for prov, t in pool.calls if prov == "nvidia"} == {120}


def test_when_every_key_rests_the_first_to_return_is_tried_again(pool):
    pool.status.update(openrouter=429, nvidia=429)
    with pytest.raises(pool.mod.RateLimitException):
        pool.ask(0)
    pool.status.update(openrouter=200, nvidia=200)
    assert pool.ask(1)["content"] == "ok"


# --- agent scheduling -------------------------------------------------------------------------------------------------
def test_agents_that_hit_a_busy_service_run_once_more():
    from app.orchestration.agent_pool import AgentPool

    seen = []

    async def run(aid):
        seen.append(aid)
        return {"agent_id": aid, "status": "completed"}

    first = [{"status": "unavailable", "unavailable_reason": "timeout_after_35s"}, {"status": "completed"},
             {"status": "unavailable", "unavailable_reason": "no_llm_key"}]
    packed, more = asyncio.run(AgentPool._retry_transient(["a", "b", "c"], first, run))
    assert seen == ["a"] and more
    assert [p["status"] for p in packed] == ["completed", "completed", "unavailable"]


def test_retries_stop_when_the_service_is_down():
    from app.orchestration.agent_pool import AgentPool

    down = {"status": "unavailable", "unavailable_reason": "llm_failed:HTTP 503"}

    async def run(aid):
        return dict(down)

    _, more = asyncio.run(AgentPool._retry_transient(["a"], [dict(down)], run))
    assert not more


def test_agents_skipped_for_a_failed_dependency_are_not_counted_as_completed():
    from app.orchestration.agent_pool import AgentPool
    from app.orchestration.cognition.blackboard import CognitiveBlackboard

    pool = AgentPool.__new__(AgentPool)
    pool.agents, pool.waves = {"a": None, "b": None}, []
    from app.orchestration.runtime.registry import SPECIALIST_AGENTS_V3

    ids = list(SPECIALIST_AGENTS_V3)[:2]
    bb = CognitiveBlackboard(run_id="run_x", website_url="https://x.example")
    bb.blackboard_state["agent_results"] = {
        ids[0]: {"status": "unavailable", "unavailable_reason": "timeout"},
        ids[1]: {"status": "skipped_dependency", "unavailable_reason": "Blocked by failed dependency"},
    }
    summary = pool._cumulative_summary(bb, {})
    assert (summary["completed"], summary["unavailable"]) == (0, 2)
    assert ids[1] in bb.blackboard_state["execution_coverage"]["unavailable_reasons"]


# --- crawl ------------------------------------------------------------------------------------------------------------
def test_files_and_xml_are_not_audited_as_pages():
    from app.crawl.crawler import is_file_url, is_xml_document

    assert is_file_url("https://x.example/sitemap.xml") and is_file_url("https://x.example/a/Guide.PDF?v=1")
    assert not is_file_url("https://x.example/node.js-guide") and not is_file_url("https://x.example/")
    assert is_xml_document("<?xml version='1.0'?><urlset></urlset>", {"content-type": "text/plain"})
    assert is_xml_document("<urlset/>", {"Content-Type": "application/xml"})
    assert not is_xml_document("<?xml version='1.0'?><!DOCTYPE html><html></html>", {})
    assert not is_xml_document("<html></html>", {"content-type": "text/html"})


@pytest.mark.parametrize("status,claims", [("NOT_MEASURED", 0), ("PRESENT", 0), ("MISSING", 2)])
def test_robots_and_sitemap_are_reported_missing_only_when_the_site_said_so(status, claims):
    from app.orchestration.capability_router import CapabilityRouter
    from app.orchestration.cognition.blackboard import CognitiveBlackboard

    page = PageEvidence(url="https://x.example/", canonical_url="https://x.example/", viewport="width=device-width")
    m = CrawlManifest(domain="x.example", pages=[page], robots_txt_status=status, sitemap_status=status)
    bb = CognitiveBlackboard(run_id="run_x", website_url="https://x.example")
    router = CapabilityRouter()
    from app.orchestration.capability_router import CapabilityRouter as _R  # noqa: F401
    from app.orchestration.team_orchestrator import CAPABILITY_REGISTRY

    text = " ".join(r["statement"].lower() for cap in CAPABILITY_REGISTRY if router.is_deterministic(cap)
                    for r in router.execute_deterministic_capability(cap, m, bb))
    assert ("robots.txt" in text) + ("sitemap" in text) == claims


# --- studio -----------------------------------------------------------------------------------------------------------
def test_studio_formats_are_a_list_with_keys():
    from app.geo_studio import formats

    out = formats.public()
    assert isinstance(out, list) and {"key", "label", "words", "schema", "structure"} <= set(out[0])


def test_stop_after_pause_ends_the_audit_as_stopped(monkeypatch):
    from app.domain.enums import AnalysisStage
    from app.orchestration.orchestrator import orchestrator
    from app.orchestration.pipeline_dag import get_pipeline_controller
    from app.workers.audit_status import persist_pipeline_result

    run = orchestrator.create_run("https://x.example", org_id="org_stop_test", max_pages=7)
    assert run.max_pages == 7
    get_pipeline_controller(run.analysis_id).request_stop()
    run.status = AnalysisStage.PAUSED
    persist_pipeline_result(run.analysis_id)
    assert run.status == AnalysisStage.STOPPED


def test_summary_never_names_a_finding_the_checks_rejected():
    from app.reports.narrative import refresh_headline_finding

    kept = SimpleNamespace(title="Slow pages", calibrated_impact=None, held_from_executive=False, severity="HIGH",
                           priority=5, impact=5, effort=5, finding_id="f1", business_impact=None, confidence=0.9, category="SEO")
    report = SimpleNamespace(
        findings=[],
        story_summary="Acme scores 41/100. Highest commercial impact: No CTA (technical HIGH, business High, confidence MEDIUM, blocking no). Other pillars move.",
        primary_strategic_opportunity="Act on the highest business-impact finding first: No CTA. Other pillars move on their own findings.",
        consultant_advice_what_to_ignore="Focus sprints on resolving 'No CTA' before non-essential design updates.",
    )
    assert refresh_headline_finding(report)
    assert "No CTA" not in report.story_summary + report.primary_strategic_opportunity + report.consultant_advice_what_to_ignore

    report.story_summary = "Highest commercial impact: Slow pages (technical HIGH, business High, confidence MEDIUM, blocking no)."
    report.findings = [kept]
    import app.reports.narrative as n
    before = report.story_summary
    n.commercial_sort_key, old = (lambda f: 0), n.commercial_sort_key
    try:
        refresh_headline_finding(report)
    finally:
        n.commercial_sort_key = old
    assert report.story_summary == before


def test_a_long_job_does_not_hold_up_the_next_one(tmp_path):
    from app.workers.queue import DurableJobQueue

    async def go():
        queue = DurableJobQueue(db_path=str(tmp_path / "jobs.db"), poll_interval=0.05, concurrency=2)
        release, quick_done = asyncio.Event(), asyncio.Event()

        async def slow(_payload):
            await release.wait()

        async def quick(_payload):
            quick_done.set()

        queue.register_handler("t.slow", slow)
        queue.register_handler("t.quick", quick)
        queue.enqueue_job("t.slow", {}, org_id="org_a")
        queue.enqueue_job("t.quick", {}, org_id="org_b")
        await queue.start()
        try:
            await asyncio.wait_for(quick_done.wait(), timeout=10)
        finally:
            release.set()
            await queue.stop()

    asyncio.run(go())


def test_question_research_never_searches_for_the_word_unknown(monkeypatch):
    import inspect

    from app.aeo.intelligence import question_universe as q

    assert "unknown" in q._UNKNOWN_SEEDS
    source = inspect.getsource(q)
    assert source.index("not in _UNKNOWN_SEEDS]") < source.index("paa_qs = _fetch_serper_paa(seeds)")


def test_missing_field_vitals_are_not_printed_or_passed():
    from app.reports.books.render import field_vitals

    assert field_vitals({"lcp_p75": None, "inp_p75": None, "cls_p75": None}) is None
    assert field_vitals({"lcp_p75": 3000, "inp_p75": None, "cls_p75": 0.05}) == ("LCP 3000 ms · CLS 0.05", "risk")
    assert field_vitals({"lcp_p75": 1800, "inp_p75": 150, "cls_p75": 0.05})[1] == "pass"
