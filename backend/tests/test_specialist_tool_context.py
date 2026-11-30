"""Regression tests: specialist tool results must reach the model, and failed calls must not count as completed."""
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.core.inference.prompt_compiler import PromptCompiler
from app.domain.evidence.models import Evidence
from app.orchestration.runtime.registry import get_agent_definition
from app.orchestration.runtime.specialist import SpecialistAgent
from tests.test_agent_tool_bus import _make_blackboard_with_many_items

TOOL_CALL_ONLY = {
    "status": "completed",
    "tool_calls": [{"tool": "search_evidence", "args": {"query": "pricing canonical"}}],
    "claims": [],
}


def _ev():
    return Evidence(id="ev_001", source_type="h1", text="Observe everything", url="https://example.com",
                    analyzer="test", hash="h")


def test_compiler_keeps_tool_results_when_site_facts_are_given():
    compiler = PromptCompiler()
    base = compiler.compile(agent_role="R", task_contract="T", evidence_list=[_ev()], site_facts={})
    with_ctx = compiler.compile(agent_role="R", task_contract="T", evidence_list=[_ev()], site_facts={},
                                additional_context="TOOL RESULT [search_evidence]: canonical missing")
    assert "TOOL RESULT [search_evidence]: canonical missing" in with_ctx["user"]
    assert "<additional_context>" in with_ctx["user"]
    assert with_ctx["user"] != base["user"]
    assert "<additional_context>" not in base["user"]


def test_compiler_without_site_facts_is_unchanged():
    compiler = PromptCompiler()
    out = compiler.compile(agent_role="R", task_contract="T", evidence_list=[_ev()],
                           additional_context="plain context")
    assert '"raw_context": "plain context"' in out["user"]
    assert "<additional_context>" not in out["user"]


@pytest.mark.asyncio
async def test_specialist_sends_tool_results_and_finalizes_when_model_keeps_requesting_tools():
    bb = _make_blackboard_with_many_items(85)
    defn = get_agent_definition("business.icp.v3")
    router = MagicMock()
    router.client = MagicMock(provider="nvidia")
    final = {"status": "completed", "claims": [{
        "statement": "Pricing page lacks canonical tag.", "severity": "HIGH", "confidence": 0.9,
        "evidence_refs": ["ev_085"], "recommendation": "Add canonical."}]}
    router.generate_structured = AsyncMock(side_effect=[TOOL_CALL_ONLY, TOOL_CALL_ONLY, final])

    res = await SpecialistAgent(defn, router).run(bb)

    calls = router.generate_structured.await_args_list
    assert len(calls) == 3
    assert calls[0].kwargs["additional_context"] is None
    assert "TOOL RESULT [search_evidence]" in calls[1].kwargs["additional_context"]
    assert "FINAL TURN" in calls[2].kwargs["additional_context"]
    assert res["status"] == "completed"
    assert len(res["claims"]) == 1


@pytest.mark.asyncio
async def test_specialist_asks_for_final_claims_when_tool_request_cannot_run():
    bb = _make_blackboard_with_many_items(10)
    defn = get_agent_definition("business.icp.v3")
    router = MagicMock()
    router.client = MagicMock(provider="nvidia")
    bad_tool = {"status": "completed", "tool_calls": [{"tool": "", "args": {}}], "claims": []}
    final = {"status": "completed", "claims": []}
    router.generate_structured = AsyncMock(side_effect=[bad_tool, final])

    await SpecialistAgent(defn, router).run(bb)

    calls = router.generate_structured.await_args_list
    assert len(calls) == 2
    assert "FINAL TURN" in calls[1].kwargs["additional_context"]


@pytest.mark.asyncio
async def test_failed_llm_call_is_reported_unavailable_not_completed():
    bb = _make_blackboard_with_many_items(10)
    defn = get_agent_definition("business.icp.v3")
    router = MagicMock()
    router.client = MagicMock(provider="nvidia")
    router.generate_structured = AsyncMock(return_value={
        "status": "failed", "unavailable_reason": "llm_failed:timeout", "claims": []})

    agent = SpecialistAgent(defn, router)
    res = agent._ingest_llm(bb, await router.generate_structured(), [])
    assert res["status"] == "unavailable"
    assert res["unavailable_reason"] == "llm_failed:timeout"
