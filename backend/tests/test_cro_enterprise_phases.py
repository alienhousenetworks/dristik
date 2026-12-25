"""End-to-end verification tests for CRO Enterprise Phases 0–5."""
from __future__ import annotations

import os
import tempfile
from unittest.mock import AsyncMock, patch

import pytest

from app.cro.browser_testing import CROBrowserTestingEngine
from app.cro.cro_chapter_visuals import cro_cta_contrast_matrix_svg, cro_journey_flow_svg
from app.cro.experimentation_engine import (
    cuped_adjust,
    holm_bonferroni_adjust,
    msprt_two_proportion,
    wilson_confidence_interval,
)
from app.cro.models import CROPage, EvidenceProvenance, EvidenceStatus
from app.cro.visual_ux_tester import VisualUxTester
from app.db.cro_schema import CROStore


# ── Phase 0: Stabilization & Provenance ─────────────────────────────────────

@pytest.mark.asyncio
async def test_phase0_playwright_not_bypassed_when_raw_html_present():
    engine = CROBrowserTestingEngine()
    page = CROPage(tenant_id="t1", audit_id="a1", url="https://example.com")
    fake_live = AsyncMock(return_value=([], [], []))

    with patch("app.cro.browser_testing.is_safe_url", return_value=(True, "ok")), \
         patch("app.cro.browser_testing.BrowserRenderService.is_available", return_value=True), \
         patch.object(engine, "_run_live_playwright", fake_live):
        await engine.audit_page(
            tenant_id="t1",
            audit_id="a1",
            page=page,
            raw_html="<html><body>Hello</body></html>",
            use_live_browser=True,
        )
    fake_live.assert_awaited_once()


def test_phase0_zero_fake_visuals_and_provenance():
    svg_j = cro_journey_flow_svg(None)
    assert "NOT_MEASURED" in svg_j
    svg_c = cro_cta_contrast_matrix_svg()
    assert "NOT_MEASURED" in svg_c

    tester = VisualUxTester()
    rep = tester.inspect_website_visual_ux(
        domain="example.com",
        website_url="https://example.com",
        dom_evidence={"html": "<html><body><h1>Hi</h1><button>Buy</button></body></html>"},
    )
    assert rep.combined_intelligence["status"] == "static_inspected"
    assert rep.combined_intelligence["render_mode"] == "static_dom_only"

    prov = EvidenceProvenance(source_url="https://example.com", measurement_status=EvidenceStatus.BROWSER_VERIFIED)
    assert prov.measurement_status == EvidenceStatus.BROWSER_VERIFIED


# ── Phase 1: Durable Jobs & EventStore ──────────────────────────────────────

def test_phase1_durable_jobs():
    with tempfile.TemporaryDirectory() as tmp:
        store = CROStore(db_path=os.path.join(tmp, "cro_test.db"))
        store.save_job(job_id="j1", tenant_id="t1", audit_id="a1", status="running", stage="browser_testing")
        assert store.get_job("t1", "a1")["stage"] == "browser_testing"

        seq = store.append_job_event("t1", "a1", "cro.stage.done", {"stage": "discovery"})
        assert seq >= 1
        events = store.list_job_events("t1", "a1", after_seq=0)
        assert len(events) == 1 and events[0]["event"] == "cro.stage.done"

        assert not store.is_job_cancelled("t1", "a1")
        assert store.request_job_cancel("t1", "a1")
        assert store.is_job_cancelled("t1", "a1")


# ── Phase 2: Unified Connector Layer ────────────────────────────────────────


# ── Phase 3: Behavioral Intelligence Engine ─────────────────────────────────


# ── Phase 4: Enterprise Statistical Methods ─────────────────────────────────

def test_phase4_wilson_holm_msprt_cuped():
    ci = wilson_confidence_interval(50, 1000)
    assert 0.03 < ci["lower"] < ci["rate"] < ci["upper"] < 0.07

    adj = holm_bonferroni_adjust([0.01, 0.04, 0.20])
    assert adj[0]["significant"] is True
    assert adj[2]["significant"] is False

    seq = msprt_two_proportion(100, 2000, 160, 2000)
    assert seq["always_valid_p"] < 0.05
    assert seq["significant"] is True

    cuped = cuped_adjust(
        control_y=[10.0, 20.0, 30.0, 40.0],
        control_x=[9.0, 19.0, 29.0, 39.0],
        variant_y=[12.0, 22.0, 32.0, 42.0],
        variant_x=[9.0, 19.0, 29.0, 39.0],
    )
    assert cuped["status"] == "computed"
    assert cuped["variance_reduction_pct"] > 90.0


# ── Phase 5: Layer 2 AI Behavioral Interpreter ──────────────────────────────

