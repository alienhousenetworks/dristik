import asyncio
import pytest

from app.core.inference.fallback import DeterministicFallbackEngine
from app.core.inference.model_router import ModelRouter
from app.reports.ai_report_narrator import _deterministic_fallback_bundle


def test_fallback_engine_fails_closed_without_boilerplate():
    engine = DeterministicFallbackEngine()
    res = engine.execute_fallback(capability="cro_audit", evidence_list=[], additional_context="")
    assert res["status"] == "unavailable"
    assert res["claims"] == []
    assert "SaaS" not in str(res)


def test_deterministic_fallback_bundle_emits_zero_prose():
    bundle = _deterministic_fallback_bundle(
        doc_type="executive",
        doc_format="pdf",
        audience="executive",
        tier="enterprise",
        findings=[],
        scorecard_vars={"brand.name": "Example", "score.overall": "72"},
        narrative_mode="deterministic_fallback",
    )
    assert bundle.executive_summary == ""
    assert bundle.chapters == []
    assert bundle.slides == []


def test_model_router_budget_exhausted_emits_event_and_halts():
    router = ModelRouter(max_budget_usd=0.01, max_model_calls=1)
    # Simulate the page-derived USD budget already spent (call-count caps are not enforced)
    router.telemetry.telemetry.model_calls_count = 1
    router.telemetry.telemetry.estimated_cost_usd = 0.02
    events = []

    async def capture(event_type, message, data):
        events.append((event_type, message, data))

    router.set_event_emitter(capture)

    res = asyncio.run(
        router.generate_structured(
            capability="seo_analysis",
            agent_role="Technical SEO Specialist",
            task_contract="Analyze crawl errors",
            evidence_list=[],
            allow_fallback=True,
        )
    )

    assert res["status"] == "budget_exceeded"
    assert res["claims"] == []
    assert res["budget"]["is_exhausted"] is True
    assert len(events) == 1
    assert events[0][0] == "budget_exhausted"
    assert "BUDGET EXHAUSTED" in events[0][1]
    assert events[0][2]["agent_name"] == "Technical SEO Specialist"
