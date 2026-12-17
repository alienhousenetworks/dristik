"""Contract tests for standalone step/section execution and the full "Run All" re-run.

Guarantees:
- every runtime specialist is owned by exactly one section step, so the seven sections cover the workforce;
- every registered step has a real executor or is explicitly pipeline-only (no silent no-op "completed");
- failures and refusals are surfaced, never reported as success;
- Run All re-queues the canonical pipeline with the original audit parameters on a clean slate.
"""
from __future__ import annotations

import asyncio
from collections import Counter
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from app.domain.enums import AnalysisStage, UserRole
from app.domain.models import AnalysisRun, CrawlManifest
from app.identity.authorizer import UserIdentity
from app.identity.deps import get_current_user, get_current_user_optional
from app.orchestration.agent_pool import AgentPool, topological_waves
from app.orchestration.cognition.blackboard import CognitiveBlackboard
from app.orchestration.orchestrator import AnalysisOrchestrator, orchestrator
from app.orchestration.pipeline_dag import (
    LEGACY_WAVE_NODE_RANGES,
    NODE_AGENT_MAP,
    NODES_REGISTRY,
    PIPELINE_ONLY_NODES,
    SECTIONS_REGISTRY,
    GraphNodeStatus,
    get_pipeline_controller,
    remove_pipeline_controller,
)
from app.orchestration.runtime.registry import SPECIALIST_AGENTS_V3


def _ctx(analysis_id: str, **overrides):
    ctx = {
        "analysis_id": analysis_id,
        "payload": {},
        "website_url": "https://example.com",
        "org_id": "org_contract_test",
        "audit_tier": "enterprise",
        "target_pillars": None,
        "active_pillars": None,
        "max_pages": 7,
        "site_type": None,
        "declared_site_type_notes": None,
        "crawl_profile": "standard",
        "js_render_mode": "auto",
        "excluded_paths": [],
        "max_pagination_depth": 25,
        "crawl_depth": 5,
        "model_provider_id": None,
        "credits_charged": 0,
    }
    ctx.update(overrides)
    return ctx


def _cleanup(analysis_id: str) -> None:
    orchestrator._pipeline_queue.pop(analysis_id, None)
    orchestrator._pipeline_active.pop(analysis_id, None)
    orchestrator._pipeline_worker.pop(analysis_id, None)
    orchestrator._pipeline_last_result.pop(analysis_id, None)
    orchestrator.blackboards.pop(analysis_id, None)
    orchestrator.runs.pop(analysis_id, None)
    remove_pipeline_controller(analysis_id)


def _complete_dependencies(analysis_id: str, node_id: str) -> None:
    controller = get_pipeline_controller(analysis_id)
    for dep in NODES_REGISTRY[node_id].dependencies:
        controller.mark_node_status(dep, GraphNodeStatus.COMPLETED)


# ---------------------------------------------------------------------------
# Static contract
# ---------------------------------------------------------------------------

def test_every_runtime_specialist_is_owned_by_exactly_one_section_step():
    mapped = Counter(aid for agents in NODE_AGENT_MAP.values() for aid in agents)
    duplicates = sorted(aid for aid, n in mapped.items() if n > 1)
    unknown = sorted(set(mapped) - set(SPECIALIST_AGENTS_V3))
    unmapped = sorted(set(SPECIALIST_AGENTS_V3) - set(mapped))
    assert not duplicates, f"specialists mapped to more than one step: {duplicates}"
    assert not unknown, f"mapped IDs that are not runtime specialists: {unknown}"
    assert not unmapped, f"runtime specialists no section step runs: {unmapped}"

    section_nodes = {nid for sec in SECTIONS_REGISTRY for nid in sec.node_ids}
    assert set(NODE_AGENT_MAP) <= section_nodes, "every agent-owning step must belong to a section"


def test_section_steps_respect_specialist_dependencies():
    """A specialist's dependencies run in the same step or an earlier one, so section-by-section runs
    never execute an agent before the upstream agents it relies on."""
    order = [nid for sec in sorted(SECTIONS_REGISTRY, key=lambda s: s.order) for nid in sec.node_ids]
    step_of = {aid: nid for nid, agents in NODE_AGENT_MAP.items() for aid in agents}
    violations = [
        f"{aid} ({step_of[aid]}) depends on {dep} ({step_of[dep]})"
        for aid, defn in SPECIALIST_AGENTS_V3.items()
        for dep in defn.dependencies
        if order.index(step_of[dep]) > order.index(step_of[aid])
    ]
    assert not violations, "\n".join(violations)


def test_promoted_specialist_teams_are_in_the_runtime_workforce():
    from app.orchestration.runtime.registry import (
        AEO_SPECIALISTS_V3,
        COPYWRITING_AGENTS_V3,
        DECK_AGENTS_V1,
        GEO_SPECIALISTS_V3,
    )
    from app.orchestration.runtime.task_cards import COPYWRITING_TASK_CARDS, TASK_CARDS

    assert set(COPYWRITING_AGENTS_V3) <= set(SPECIALIST_AGENTS_V3)
    assert set(AEO_SPECIALISTS_V3) <= set(SPECIALIST_AGENTS_V3)
    assert set(GEO_SPECIALISTS_V3) <= set(SPECIALIST_AGENTS_V3)
    assert set(COPYWRITING_AGENTS_V3) <= set(COPYWRITING_TASK_CARDS), "every copywriter needs its task card"
    assert (set(AEO_SPECIALISTS_V3) | set(GEO_SPECIALISTS_V3)) <= set(TASK_CARDS), "every AEO/GEO specialist needs its task card"
    # Deck agents build slides from the finished report (app.reports.deck); they are not claim-producing auditors.
    assert not set(DECK_AGENTS_V1) & set(SPECIALIST_AGENTS_V3)

    # The DAG stays valid and copywriters run after the executive strategy they depend on.
    waves = topological_waves(SPECIALIST_AGENTS_V3)
    wave_of = {aid: i for i, wave in enumerate(waves) for aid in wave}
    for aid in COPYWRITING_AGENTS_V3:
        assert wave_of[aid] > wave_of["strategy.executive.v3"]

    # Index-based lower tiers keep their original scope; full tiers get the new agents.
    from app.domain.commercial.tiers import specialist_allowed_for_tier
    order = list(SPECIALIST_AGENTS_V3)
    new_ids = [aid for aid in order[70:]]
    assert set(new_ids) == (set(COPYWRITING_AGENTS_V3) | set(AEO_SPECIALISTS_V3) | set(GEO_SPECIALISTS_V3)) - set(order[:70])
    assert all(specialist_allowed_for_tier("enterprise", aid, order.index(aid)) for aid in new_ids)


def test_every_registered_step_has_an_executor_or_is_pipeline_only():
    handlers = AnalysisOrchestrator._SPECIAL_NODE_HANDLERS
    resolvable = set(handlers) | set(NODE_AGENT_MAP) | set(LEGACY_WAVE_NODE_RANGES) | PIPELINE_ONLY_NODES
    assert set(NODES_REGISTRY) <= resolvable, f"steps without an executor: {sorted(set(NODES_REGISTRY) - resolvable)}"
    for node_id, method in handlers.items():
        assert node_id in NODES_REGISTRY
        assert callable(getattr(AnalysisOrchestrator, method, None)), f"{node_id} -> missing {method}"


def test_legacy_wave_steps_cover_all_dependency_waves():
    waves = topological_waves(SPECIALIST_AGENTS_V3)
    covered = []
    for first, last in LEGACY_WAVE_NODE_RANGES.values():
        covered.extend(range(first, (last + 1) if last is not None else len(waves)))
    assert sorted(covered) == list(range(len(waves)))


def test_graph_marks_pipeline_only_steps_not_runnable():
    analysis_id = "run_contract_graph"
    try:
        controller = get_pipeline_controller(analysis_id)
        for nid in NODES_REGISTRY:
            controller.mark_node_status(nid, GraphNodeStatus.COMPLETED)
        state = orchestrator.get_pipeline_graph(analysis_id)
        for nid in PIPELINE_ONLY_NODES:
            assert state["nodes"][nid]["pipeline_only"] is True
            assert state["nodes"][nid]["can_run_separately"] is False
        assert state["nodes"]["node_honest_scoring"]["can_run_separately"] is True
        assert set(state["jobs"]) == {"active", "queued", "last_result", "full_run_active"}
    finally:
        _cleanup(analysis_id)


# ---------------------------------------------------------------------------
# Standalone step execution
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_pipeline_only_step_is_refused_and_not_marked_completed():
    analysis_id = "run_contract_pipeline_only"
    try:
        _complete_dependencies(analysis_id, "node_final_report_assembly")
        res = await orchestrator.run_pipeline_node(analysis_id, "node_final_report_assembly")
        assert res["success"] is False
        assert res["code"] == "FULL_PIPELINE_REQUIRED"
        status = get_pipeline_controller(analysis_id).get_node_status("node_final_report_assembly")
        assert status != GraphNodeStatus.COMPLETED

        queued = orchestrator.enqueue_pipeline_node(analysis_id, "node_code_patch_pack")
        assert queued["success"] is False and queued["code"] == "FULL_PIPELINE_REQUIRED"
    finally:
        _cleanup(analysis_id)


@pytest.mark.asyncio
async def test_executor_error_marks_step_failed_never_completed(monkeypatch):
    analysis_id = "run_contract_entity_fail"
    try:
        monkeypatch.setattr(orchestrator, "_run_context", lambda aid: _ctx(aid))
        bb = CognitiveBlackboard(run_id=analysis_id, website_url="https://example.com")
        orchestrator.blackboards[analysis_id] = bb  # no crawled pages
        _complete_dependencies(analysis_id, "node_entity_resolution")

        res = await orchestrator.run_pipeline_node(analysis_id, "node_entity_resolution")
        assert res["success"] is False
        assert "crawl" in res["error"].lower()
        controller = get_pipeline_controller(analysis_id)
        assert controller.get_node_status("node_entity_resolution") == GraphNodeStatus.FAILED
        # No invented entity: the previous behaviour fabricated a brand from the domain at 0.9 confidence.
        assert bb.resolved_entity is None or getattr(bb.resolved_entity, "confidence", 0) != 0.9
    finally:
        _cleanup(analysis_id)


@pytest.mark.asyncio
async def test_unselected_pillar_step_is_skipped(monkeypatch):
    analysis_id = "run_contract_pillar_skip"
    try:
        monkeypatch.setattr(orchestrator, "_run_context", lambda aid: _ctx(aid, active_pillars={"seo"}))
        _complete_dependencies(analysis_id, "node_cro_cta_visibility")
        res = await orchestrator.run_pipeline_node(analysis_id, "node_cro_cta_visibility")
        assert res["success"] is True and res["status"] == "skipped"
        assert get_pipeline_controller(analysis_id).get_node_status("node_cro_cta_visibility") == GraphNodeStatus.SKIPPED
    finally:
        _cleanup(analysis_id)


@pytest.mark.asyncio
async def test_agent_step_runs_every_mapped_specialist_in_dependency_order(monkeypatch):
    calls = []

    async def fake_run_one(self, agent_id, blackboard):
        calls.append(agent_id)
        return {"agent_id": agent_id, "status": "completed", "claims": []}

    monkeypatch.setattr(AgentPool, "_run_one", fake_run_one)
    from app.core.inference.model_router import ModelRouter
    pool = AgentPool(ModelRouter())
    bb = CognitiveBlackboard(run_id="run_contract_order", website_url="https://example.com")
    agents = NODE_AGENT_MAP["node_aeo_qa_readiness"]
    summary = await pool.run_agents(list(reversed(agents)), bb, audit_tier="enterprise")

    assert sorted(calls) == sorted(agents)
    assert summary["completed"] == len(agents)
    assert calls.index("ai_search.discoverability.v3") < calls.index("ai_search.chatgpt.v3")
    assert calls.index("ai_search.chatgpt.v3") < calls.index("ai_search.cross_engine.v3")
    assert set(bb.blackboard_state["agent_results"]) == set(agents)


@pytest.mark.asyncio
async def test_run_agents_rejects_unknown_ids():
    from app.core.inference.model_router import ModelRouter
    pool = AgentPool(ModelRouter())
    bb = CognitiveBlackboard(run_id="run_contract_unknown", website_url="https://example.com")
    with pytest.raises(KeyError):
        await pool.run_agents(["not.a.real.agent"], bb)


@pytest.mark.asyncio
async def test_section_defers_pipeline_only_steps_and_reports_failures(monkeypatch):
    analysis_id = "run_contract_section"
    seen = []

    async def fake_node(aid, node_id):
        seen.append(node_id)
        return {"success": True, "node_id": node_id, "status": "completed"}

    monkeypatch.setattr(orchestrator, "run_pipeline_node", fake_node)
    try:
        res = await orchestrator.run_pipeline_section(analysis_id, "sec_synthesis")
        synthesis_steps = set(next(s for s in SECTIONS_REGISTRY if s.section_id == "sec_synthesis").node_ids)
        assert res["success"] is True
        assert set(res["deferred_nodes"]) == PIPELINE_ONLY_NODES & synthesis_steps
        assert not (set(seen) & PIPELINE_ONLY_NODES)

        async def failing_node(aid, node_id):
            return {"success": False, "node_id": node_id, "error": "boom"}

        monkeypatch.setattr(orchestrator, "run_pipeline_node", failing_node)
        orchestrator.enqueue_pipeline_section(analysis_id, "sec_geo")
        await asyncio.wait_for(orchestrator._pipeline_worker[analysis_id], timeout=2)
        last = orchestrator.get_pipeline_graph(analysis_id)["jobs"]["last_result"]
        assert last["success"] is False
        assert last["error"] == "boom"
        assert last["failed_node"] == "node_geo_entity_grounding"
    finally:
        _cleanup(analysis_id)


def test_manual_runs_are_refused_while_a_full_run_is_active(monkeypatch):
    analysis_id = "run_contract_full_active"
    monkeypatch.setattr(orchestrator, "_full_run_active", lambda aid: True)
    try:
        res = orchestrator.enqueue_pipeline_section(analysis_id, "seo")
        assert res["success"] is False and res["code"] == "FULL_RUN_ACTIVE"
        assert not orchestrator._pipeline_queue.get(analysis_id)
    finally:
        _cleanup(analysis_id)


# ---------------------------------------------------------------------------
# Run All: full canonical pipeline re-run
# ---------------------------------------------------------------------------

def test_start_full_rerun_requeues_original_parameters_on_a_clean_slate(monkeypatch):
    analysis_id = "run_contract_rerun"
    original = {
        "analysis_id": analysis_id,
        "website_url": "https://example.com",
        "org_id": "org_contract_test",
        "audit_tier": "growth",
        "max_pages": 12,
        "target_pillars": ["seo", "aeo"],
        "country": "IN",
        "crawl_profile": "deep",
        "model_provider_id": "prov_123",
    }
    enqueued = {}

    from app.workers import queue as queue_mod
    monkeypatch.setattr(orchestrator, "_full_run_active", lambda aid: False)
    monkeypatch.setattr(
        orchestrator,
        "_run_context",
        lambda aid: _ctx(aid, payload=original, audit_tier="growth", max_pages=12,
                         target_pillars=["seo", "aeo"], crawl_profile="deep", model_provider_id="prov_123"),
    )

    def fake_enqueue(job_type, payload, *, org_id="", analysis_id=None, max_attempts=3):
        enqueued.update(job_type=job_type, payload=payload, org_id=org_id, analysis_id=analysis_id)
        return "job_contract"

    monkeypatch.setattr(queue_mod.task_queue, "enqueue_job", fake_enqueue)
    now = datetime.now(timezone.utc).isoformat()
    orchestrator.runs[analysis_id] = AnalysisRun(
        analysis_id=analysis_id, org_id="org_contract_test", website_url="https://example.com",
        status=AnalysisStage.COMPLETED, progress_percentage=100, created_at=now, updated_at=now,
    )
    monkeypatch.setattr(orchestrator.repository, "save_run", lambda run, *a, **k: None)
    orchestrator.blackboards[analysis_id] = CognitiveBlackboard(run_id=analysis_id, website_url="https://example.com")
    controller = get_pipeline_controller(analysis_id)
    controller.mark_node_status("node_crawl", GraphNodeStatus.COMPLETED)
    try:
        job_id = orchestrator.start_full_rerun(analysis_id, credits_charged=40, credit_reference_id="ref_1")
        assert job_id == "job_contract"
        assert enqueued["job_type"] == "audit.execute"
        payload = enqueued["payload"]
        assert payload["audit_tier"] == "growth"
        assert payload["max_pages"] == 12
        assert payload["target_pillars"] == ["seo", "aeo"]
        assert payload["country"] == "IN"  # untouched original options carried over
        assert payload["model_provider_id"] == "prov_123"
        assert payload["credits_charged"] == 40
        assert payload["credit_reference_id"] == "ref_1"
        assert analysis_id not in orchestrator.blackboards
        assert get_pipeline_controller(analysis_id).get_node_status("node_crawl") == GraphNodeStatus.PENDING
        assert orchestrator.runs[analysis_id].status == AnalysisStage.QUEUED
    finally:
        _cleanup(analysis_id)


def test_start_full_rerun_refuses_while_steps_are_running(monkeypatch):
    analysis_id = "run_contract_rerun_conflict"
    monkeypatch.setattr(orchestrator, "_full_run_active", lambda aid: False)
    get_pipeline_controller(analysis_id).mark_node_status("node_seo_crawl_indexing", GraphNodeStatus.RUNNING)
    try:
        assert orchestrator.full_rerun_conflict(analysis_id)
        with pytest.raises(RuntimeError):
            orchestrator.start_full_rerun(analysis_id)
    finally:
        _cleanup(analysis_id)


def test_run_all_endpoint_refunds_credits_when_queueing_fails(monkeypatch):
    from app.main import app
    from app.core.config import settings
    from app.identity import store as store_mod

    user = UserIdentity(user_id="usr_contract", org_id="org_contract_test", email="c@t.test", role=UserRole.ADMIN)
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_current_user_optional] = lambda: user
    ledger = []

    class FakeStore:
        def get_credit_balance(self, org_id):
            return 1000

        def debit_credits(self, org_id, amount, **kw):
            ledger.append(("debit", amount, kw["reference_id"]))
            return True, 1000 - amount

        def add_credits(self, org_id, amount, **kw):
            ledger.append(("refund", amount, kw["reference_id"], kw["entry_type"]))
            return 1000

    import app.api.routes.audits.analyses as analyses_mod
    monkeypatch.setattr(analyses_mod, "get_store", lambda: FakeStore())
    monkeypatch.setattr(analyses_mod, "_get_org_run", lambda aid, u=None: None)
    monkeypatch.setattr(settings, "ENFORCE_CREDITS", True)
    monkeypatch.setattr(orchestrator, "full_rerun_plan", lambda aid: _ctx(aid, audit_tier="growth", max_pages=5))
    monkeypatch.setattr(orchestrator, "full_rerun_conflict", lambda aid: None)

    def boom(*a, **k):
        raise RuntimeError("queue unavailable")

    monkeypatch.setattr(orchestrator, "start_full_rerun", boom)
    try:
        client = TestClient(app)
        # ADMIN is not system_admin, so the re-run is billable.
        resp = client.post("/api/v1/analyses/run_contract_api/run-all")
        assert resp.status_code == 409
        assert ledger[0][0] == "debit"
        assert ledger[1][0] == "refund" and ledger[1][3] == "AUDIT_REFUND"
        assert ledger[0][2] == ledger[1][2]  # refund targets the same re-run reference
        assert ledger[0][2].startswith("run_contract_api:rerun:")
    finally:
        app.dependency_overrides.clear()
