"""Declared competitors must reach the pipeline (blackboard, parity matrix, competitor specialists)."""
from __future__ import annotations

from app.orchestration.orchestrator import AnalysisOrchestrator
from app.seo.competitive.benchmark import build_competitor_seo_parity_matrix


def test_competitors_are_normalized_and_exclude_the_audited_site():
    out = AnalysisOrchestrator._normalize_competitors(
        ["https://www.Rival.com/pricing", "rival.com", "other.io", "acme.com", "", "not a domain"],
        "https://acme.com",
    )
    assert out == ["rival.com", "other.io"]


def test_parity_matrix_includes_declared_competitors():
    rep = build_competitor_seo_parity_matrix(target_pages=[], target_domain="acme.com", competitors=["rival.com"], manifest=None)
    domains = [c.domain for c in rep.competitors if not c.is_target]
    assert "rival.com" in domains


def test_worker_passes_competitors_to_the_pipeline(monkeypatch):
    import asyncio
    from app.workers import audit_tasks
    from app.orchestration import orchestrator as orch_mod

    seen = {}

    async def fake_execute(*args, **kwargs):
        seen.update(kwargs)

    monkeypatch.setattr(orch_mod.orchestrator, "execute_analysis_pipeline", fake_execute)
    asyncio.run(audit_tasks.run_audit_task({
        "analysis_id": "run_comp", "website_url": "https://acme.com", "org_id": "org_x",
        "competitors": ["rival.com"],
    }))
    assert seen["competitors"] == ["rival.com"]
