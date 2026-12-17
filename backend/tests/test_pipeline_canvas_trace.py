"""Pipeline Canvas: replayable trace, single-specialist prerequisites and run-from/up-to plans."""
from __future__ import annotations

import asyncio
import logging
import uuid

from app.core.inference import llm_client
from app.orchestration import pipeline_trace
from app.orchestration.orchestrator import orchestrator
from app.orchestration.pipeline_dag import (
    NODE_AGENT_MAP,
    NODES_REGISTRY,
    PIPELINE_ONLY_NODES,
    GraphNodeStatus,
    get_pipeline_controller,
    remove_pipeline_controller,
)
from app.orchestration.runtime.registry import SPECIALIST_AGENTS_V3


def _aid() -> str:
    return f"run_canvas_{uuid.uuid4().hex[:8]}"


def test_node_status_changes_are_traced_with_input_and_output():
    aid = _aid()
    try:
        ctrl = get_pipeline_controller(aid)
        ctrl.mark_node_status("node_crawl", GraphNodeStatus.RUNNING)
        ctrl.log_activity("node_crawl", "running", "crawl.fetch", "Fetching homepage")
        ctrl.mark_node_status("node_crawl", GraphNodeStatus.COMPLETED, output_summary="4 pages", evidence_count=4)
        events = pipeline_trace.load_events(aid, node_id="node_crawl")
        kinds = [e["kind"] for e in events]
        assert kinds == ["node.started", "node.log", "node.finished"]
        assert events[0]["payload"]["input"]["executor"] == NODES_REGISTRY["node_crawl"].agent_name
        assert events[2]["payload"]["output"]["output_summary"] == "4 pages"
        # Cursor polling returns only newer events.
        assert pipeline_trace.load_events(aid, since=events[1]["seq"])[0]["kind"] == "node.finished"
    finally:
        remove_pipeline_controller(aid)


def test_logs_and_model_calls_in_a_scope_are_attributed_to_the_agent():
    aid = _aid()
    agent_id = next(iter(SPECIALIST_AGENTS_V3))
    log = logging.getLogger("dristik.test_canvas")
    log.setLevel(logging.INFO)
    with pipeline_trace.trace_scope(aid, agent_id=agent_id):
        log.info("checking canonical tags")
        llm_client._emit_live_llm_event({"event_type": "llm_call.started", "call_id": "c1", "system_prompt": "sys", "user_prompt": "usr"})
        llm_client._emit_live_llm_event({"event_type": "llm_call.completed", "call_id": "c1", "thinking": "hmm", "content": "{}"})
    events = pipeline_trace.load_events(aid, agent_id=agent_id)
    by_kind = {e["kind"]: e for e in events}
    assert by_kind["llm.started"]["payload"]["system_prompt"] == "sys"
    assert by_kind["llm.completed"]["payload"]["thinking"] == "hmm"
    assert by_kind["llm.started"]["node_id"] == pipeline_trace.node_for_agent(agent_id)
    lines = [ln["message"] for e in events if e["kind"] == "logs" for ln in e["payload"]["lines"]]
    assert "checking canonical tags" in lines


def test_model_calls_outside_a_scope_are_not_traced():
    aid = _aid()
    llm_client._emit_live_llm_event({"event_type": "llm_call.started", "call_id": "x"})
    assert pipeline_trace.load_events(aid) == []


def test_every_specialist_maps_to_exactly_one_step():
    owners = {}
    for nid, aids in NODE_AGENT_MAP.items():
        for a in aids:
            owners.setdefault(a, []).append(nid)
    assert set(owners) == set(SPECIALIST_AGENTS_V3)
    assert all(len(v) == 1 for v in owners.values())
    assert all(pipeline_trace.node_for_agent(a) == owners[a][0] for a in owners)


def test_specialist_with_dependencies_is_blocked_until_upstream_results_exist():
    aid = _aid()
    agent_id = next(a for a, d in SPECIALIST_AGENTS_V3.items() if d.dependencies)
    deps = list(SPECIALIST_AGENTS_V3[agent_id].dependencies)
    try:
        missing = orchestrator.agent_missing_prerequisites(aid, agent_id, results={})
        assert set(deps) <= set(missing["agents"])
        ok = {d: {"status": "completed"} for d in deps}
        assert orchestrator.agent_missing_prerequisites(aid, agent_id, results=ok)["agents"] == []
        failed = {**ok, deps[0]: {"status": "error"}}
        assert deps[0] in orchestrator.agent_missing_prerequisites(aid, agent_id, results=failed)["agents"]
    finally:
        remove_pipeline_controller(aid)


def test_run_up_to_here_includes_only_unfinished_ancestors_in_dag_order():
    aid = _aid()
    try:
        plan = orchestrator.pipeline_plan(aid, "node_dom_extraction", "upstream")
        assert plan["steps"] == ["node_crawl", "node_dom_extraction"]
        get_pipeline_controller(aid).mark_node_status("node_crawl", GraphNodeStatus.COMPLETED)
        plan = orchestrator.pipeline_plan(aid, "node_dom_extraction", "upstream")
        assert plan["steps"] == ["node_dom_extraction"]
        assert plan["blocked_by"] == []
    finally:
        remove_pipeline_controller(aid)


def test_run_from_here_includes_all_descendants_and_defers_pipeline_only_steps():
    aid = _aid()
    try:
        plan = orchestrator.pipeline_plan(aid, "node_crawl", "downstream")
        steps = plan["steps"]
        assert steps[0] == "node_crawl"
        position = {n: i for i, n in enumerate(steps)}
        for n in steps:
            for d in NODES_REGISTRY[n].dependencies:
                if d in position:
                    assert position[d] < position[n]
        assert not set(steps) & PIPELINE_ONLY_NODES
        assert set(plan["deferred"]) <= PIPELINE_ONLY_NODES
    finally:
        remove_pipeline_controller(aid)


def test_standalone_agent_run_is_traced_and_persisted(monkeypatch):
    """AgentPool.run_agents records agent.started/agent.finished and writes the durable ledger."""
    from app.orchestration.agent_pool import AgentPool
    from app.orchestration.agent_execution_ledger import load_agent_executions
    from app.orchestration.cognition.blackboard import CognitiveBlackboard

    aid = _aid()
    agent_id = next(a for a, d in SPECIALIST_AGENTS_V3.items() if not d.dependencies)

    async def fake_run(self, blackboard):
        logging.getLogger("dristik.fake_agent").warning("fake agent ran")
        return {"agent_id": agent_id, "status": "completed", "claims": [{"statement": "x", "evidence_refs": ["ev_1"]}]}

    pool = AgentPool.__new__(AgentPool)
    pool.model_router = object()
    from app.orchestration.agent_pool import topological_waves
    from app.orchestration.runtime.specialist import SpecialistAgent

    agent = SpecialistAgent.__new__(SpecialistAgent)
    agent.definition = SPECIALIST_AGENTS_V3[agent_id]
    agent.agent_id = agent_id
    agent.capability = agent_id
    monkeypatch.setattr(SpecialistAgent, "run", fake_run)
    pool.agents = {agent_id: agent}
    pool.waves = [[agent_id]] + [w for w in topological_waves(SPECIALIST_AGENTS_V3) if agent_id not in w]

    bb = CognitiveBlackboard(run_id=aid, website_url="https://example.com")
    summary = asyncio.run(pool.run_agents([agent_id], bb))
    assert summary["completed"] == 1

    kinds = [e["kind"] for e in pipeline_trace.load_events(aid, agent_id=agent_id)]
    assert kinds[0] == "agent.started" and "agent.finished" in kinds
    assert load_agent_executions(aid)[agent_id]["status"] == "completed"


# --------------------------------------------------------------------------- API
def _client(monkeypatch, role):
    from types import SimpleNamespace
    from fastapi.testclient import TestClient
    from app.domain.enums import UserRole
    from app.identity.authorizer import UserIdentity
    from app.identity.deps import get_current_user, get_current_user_optional
    from app.main import app
    import app.api.routes.audits.analyses as analyses_mod

    user = UserIdentity(user_id="usr_canvas", org_id="org_canvas_test", email="c@t.test", role=getattr(UserRole, role))
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_current_user_optional] = lambda: user
    monkeypatch.setattr(
        analyses_mod, "_get_org_run",
        lambda aid, u=None: SimpleNamespace(website_url="https://example.com", status="completed"),
    )
    return TestClient(app), app


def test_canvas_endpoint_describes_phases_steps_and_all_agents(monkeypatch):
    aid = _aid()
    client, app = _client(monkeypatch, "ADMIN")
    try:
        get_pipeline_controller(aid).mark_node_status("node_crawl", GraphNodeStatus.COMPLETED, output_summary="3 pages")
        body = client.get(f"/api/v1/analyses/{aid}/pipeline-canvas").json()
        assert len(body["graph"]["sections"]) == 11
        assert body["total_agents"] == len(SPECIALIST_AGENTS_V3) == len(body["agents"])
        assert body["can_execute"] is True
        assert body["trace_cursor"] > 0
        agent = next(a for a in body["agents"].values() if a["dependencies"])
        assert agent["can_run_separately"] is False and agent["missing_dependencies"]
        assert agent["node_id"] in body["graph"]["nodes"] and agent["task_card"]

        trace = client.get(f"/api/v1/analyses/{aid}/trace", params={"node_id": "node_crawl"}).json()
        assert [e["kind"] for e in trace["events"]] == ["node.finished"]
        assert client.get(f"/api/v1/analyses/{aid}/trace", params={"since": trace["cursor"]}).json()["events"] == []

        io = client.get(f"/api/v1/analyses/{aid}/agents/{agent['agent_id']}/io").json()
        assert io["prompt_templates"]["task_card"] == agent["task_card"]
        assert io["input"] is None

        blocked = client.post(f"/api/v1/analyses/{aid}/agents/{agent['agent_id']}/run")
        assert blocked.status_code == 400 and "Prerequisites not met" in blocked.json()["detail"]
        assert client.get(f"/api/v1/analyses/{aid}/nodes/node_dom_extraction/plan", params={"mode": "upstream"}).json()["steps"] == ["node_dom_extraction"]
        assert client.get(f"/api/v1/analyses/{aid}/agents/nope.v3/io").status_code == 404
    finally:
        app.dependency_overrides.clear()
        remove_pipeline_controller(aid)


def test_viewers_see_the_canvas_but_cannot_run(monkeypatch):
    aid = _aid()
    client, app = _client(monkeypatch, "VIEWER")
    try:
        assert client.get(f"/api/v1/analyses/{aid}/pipeline-canvas").json()["can_execute"] is False
        agent_id = next(iter(SPECIALIST_AGENTS_V3))
        assert client.post(f"/api/v1/analyses/{aid}/agents/{agent_id}/run").status_code == 403
        assert client.post(f"/api/v1/analyses/{aid}/nodes/node_crawl/run-plan").status_code == 403
    finally:
        app.dependency_overrides.clear()
        remove_pipeline_controller(aid)


# ---------------------------------------------------------------------------
# Pipeline workers (engines, gates, non-registry agents) and the 11-phase layout
# ---------------------------------------------------------------------------
from app.orchestration.pipeline_dag import SECTIONS_REGISTRY, WORKER_INDEX, WORKER_NODE, WORKERS_REGISTRY  # noqa: E402


def test_eleven_phases_cover_post_pillar_work_in_dependency_order():
    ordered = [s.section_id for s in sorted(SECTIONS_REGISTRY, key=lambda s: s.order)]
    assert ordered == [
        "sec_ingestion", "sec_business_identity", "sec_seo", "sec_geo", "sec_aeo", "sec_cro",
        "sec_synthesis", "sec_copywriting", "sec_remediation", "sec_reporting", "sec_monitoring",
    ]
    sectioned = [nid for s in SECTIONS_REGISTRY for nid in s.node_ids]
    assert len(sectioned) == len(set(sectioned)), "a step belongs to exactly one phase"
    phase_of = {nid: s.order for s in SECTIONS_REGISTRY for nid in s.node_ids}
    # A step never depends on a step in a later phase.
    for nid in sectioned:
        for dep in NODES_REGISTRY[nid].dependencies:
            if dep in phase_of:
                assert phase_of[dep] <= phase_of[nid], f"{nid} depends on later {dep}"
    assert set(NODE_AGENT_MAP["node_copywriting_fleet"]) == {
        "copywriting.seo.v3", "copywriting.geo.v3", "copywriting.cro.v3", "copywriting.clarity.v3", "copywriting.section.v3",
    }


def test_verification_waits_for_all_four_pillars_and_remediation_follows_it():
    section_of = {nid: s.section_id for s in SECTIONS_REGISTRY for nid in s.node_ids}

    def upstream_phases(section_id):
        sec = next(s for s in SECTIONS_REGISTRY if s.section_id == section_id)
        return {
            section_of[d] for nid in sec.node_ids for d in NODES_REGISTRY[nid].dependencies
            if section_of.get(d) not in (None, section_id)
        }

    assert {"sec_seo", "sec_geo", "sec_aeo", "sec_cro"} <= upstream_phases("sec_synthesis")
    assert upstream_phases("sec_remediation") == {"sec_synthesis"}
    assert "node_executive_narrative" in NODES_REGISTRY["node_ai_remediation"].dependencies
    assert "node_executive_narrative" in NODES_REGISTRY["node_code_patch_pack"].dependencies


def test_every_worker_belongs_to_a_known_step_with_a_unique_id():
    ids = [w.worker_id for ws in WORKERS_REGISTRY.values() for w in ws]
    assert len(ids) == len(set(ids)) == len(WORKER_INDEX)
    assert all(i.startswith("worker.") for i in ids)
    assert not set(ids) & set(SPECIALIST_AGENTS_V3)
    for node_id, workers in WORKERS_REGISTRY.items():
        assert node_id in NODES_REGISTRY
        for w in workers:
            assert WORKER_NODE[w.worker_id] == node_id
            assert w.mode in {"code", "ai", "hybrid"} and w.description


def test_worker_span_records_input_logs_model_calls_and_output():
    aid = _aid()
    log = logging.getLogger("dristik.test_canvas_worker")
    log.setLevel(logging.INFO)
    span = pipeline_trace.start_worker(aid, "node_adversarial_critic", "critic", {"claims": 12})
    log.info("cross-examining claims")
    llm_client._emit_live_llm_event({"event_type": "llm_call.started", "call_id": "w1", "system_prompt": "be strict", "user_prompt": "claims"})
    llm_client._emit_live_llm_event({"event_type": "llm_call.completed", "call_id": "w1", "thinking": "claim 3 is weak", "content": "{}"})
    span.done(summary="Audited 12 claims", result={"rejected_claims": ["c3"]})
    events = pipeline_trace.load_events(aid, agent_id="worker.critic")
    by_kind = {e["kind"]: e for e in events}
    assert by_kind["agent.started"]["payload"]["input"] == {"claims": 12}
    assert by_kind["agent.started"]["node_id"] == "node_adversarial_critic"
    assert by_kind["llm.completed"]["payload"]["thinking"] == "claim 3 is weak"
    out = by_kind["agent.finished"]["payload"]["output"]
    assert out["summary"] == "Audited 12 claims" and out["status"] == "completed"
    assert out["observations"]["rejected_claims"] == {"count": 1, "first": ["c3"]}
    lines = [ln["message"] for e in events if e["kind"] == "logs" for ln in e["payload"]["lines"]]
    assert "cross-examining claims" in lines
    # Once closed, nothing more is attributed to the worker.
    log.info("after the span")
    assert pipeline_trace.load_events(aid, agent_id="worker.critic") == events


def test_a_span_abandoned_by_a_caught_error_is_closed_when_the_next_worker_starts():
    aid = _aid()
    pipeline_trace.start_worker(aid, "node_aeo_qa_readiness", "question_sandbox")
    nxt = pipeline_trace.start_worker(aid, "node_adversarial_critic", "critic")
    stale = [e for e in pipeline_trace.load_events(aid, agent_id="worker.question_sandbox") if e["kind"] == "agent.finished"]
    assert stale and stale[0]["payload"]["status"] == "error"
    nxt.done(summary="ok")
    nxt.done(summary="closing twice is a no-op")
    finished = [e for e in pipeline_trace.load_events(aid, agent_id="worker.critic") if e["kind"] == "agent.finished"]
    assert len(finished) == 1


def test_spans_guard_closes_spans_left_open_by_an_exception():
    aid = _aid()
    try:
        with pipeline_trace.spans_guard(aid):
            pipeline_trace.start_worker(aid, "node_crawl", "crawler")
            raise RuntimeError("crawl blew up")
    except RuntimeError:
        pass
    finished = [e for e in pipeline_trace.load_events(aid, agent_id="worker.crawler") if e["kind"] == "agent.finished"]
    assert finished and finished[0]["payload"]["status"] == "error"


def test_worker_span_without_an_audit_id_records_nothing():
    span = pipeline_trace.start_worker(None, "node_crawl", "crawler")
    span.done(summary="ignored")
    assert span.closed


def test_canvas_lists_workers_with_trace_status_and_io(monkeypatch):
    aid = _aid()
    client, app = _client(monkeypatch, "ADMIN")
    try:
        span = pipeline_trace.start_worker(aid, "node_crawl", "crawler", {"max_pages": 3})
        span.done(summary="3 pages crawled", result={"total_pages": 3})
        pipeline_trace.start_worker(aid, "node_dom_extraction", "evidence_graph")  # never finished
        body = client.get(f"/api/v1/analyses/{aid}/pipeline-canvas").json()
        assert body["total_workers"] == len(WORKER_INDEX) == len(body["workers"])
        assert body["node_workers"]["node_crawl"] == ["worker.crawler"]
        crawler = body["workers"]["worker.crawler"]
        assert crawler["status"] == "completed" and crawler["summary"] == "3 pages crawled"
        assert crawler["node_id"] == "node_crawl" and crawler["mode"]
        # The run is terminal (completed) so an unfinished span means it stopped there.
        assert body["workers"]["worker.evidence_graph"]["status"] == "error"
        assert body["workers"]["worker.manifest_seal"]["status"] == "not_executed"

        io = client.get(f"/api/v1/analyses/{aid}/agents/worker.crawler/io").json()
        assert io["input"] == {"max_pages": 3}
        assert io["output"]["summary"] == "3 pages crawled"
        assert io["worker"]["node_id"] == "node_crawl" and io["prompt_templates"]["task_card"] is None
        assert client.get(f"/api/v1/analyses/{aid}/agents/worker.nope/io").status_code == 404
    finally:
        pipeline_trace.close_open_spans(aid)
        app.dependency_overrides.clear()
        remove_pipeline_controller(aid)


def test_outcome_monitoring_runs_standalone_and_post_pillar_steps_stay_pipeline_only():
    from app.orchestration.orchestrator import AnalysisOrchestrator
    handlers = AnalysisOrchestrator._SPECIAL_NODE_HANDLERS
    assert handlers["node_outcome_monitoring"] == "_node_outcome_monitoring"
    for nid in ("node_ai_remediation", "node_code_patch_pack", "node_action_roadmap", "node_claim_ledger",
                "node_report_documents", "node_final_report_assembly", "node_manifest_seal"):
        assert nid in PIPELINE_ONLY_NODES
    # Every sectioned step can run standalone, through its specialists, or is explicitly pipeline-only.
    for s in SECTIONS_REGISTRY:
        for nid in s.node_ids:
            assert nid in handlers or nid in NODE_AGENT_MAP or nid in PIPELINE_ONLY_NODES, nid
