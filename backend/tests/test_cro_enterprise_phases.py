"""End-to-end verification tests for CRO Enterprise Phases 0–5."""
from __future__ import annotations

import os
import tempfile
from unittest.mock import AsyncMock, patch

import pytest

from app.cro.behavioral.funnel_engine import CROFunnelEngine
from app.cro.behavioral.journey_engine import CROJourneyEngine
from app.cro.behavioral.replay_engine import CROReplayEngine
from app.cro.behavioral_interpreter import BehavioralEvidenceInterpreter
from app.cro.browser_testing import CROBrowserTestingEngine
from app.cro.cro_chapter_visuals import cro_cta_contrast_matrix_svg, cro_journey_flow_svg
from app.cro.event_store import CROBehavioralEvent, CROEventStore, sanitize_event_properties
from app.cro.experimentation_engine import (
    cuped_adjust,
    holm_bonferroni_adjust,
    msprt_two_proportion,
    wilson_confidence_interval,
)
from app.cro.integrations.manager import CROIntegrationManager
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

def test_phase1_durable_jobs_and_pii_stripping():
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

        clean = sanitize_event_properties({"button": "checkout", "password": "secret", "card_number": "4111"})
        assert clean == {"button": "checkout"}


# ── Phase 2: Unified Connector Layer ────────────────────────────────────────

def test_phase2_connector_manager_capabilities():
    mgr = CROIntegrationManager()
    caps = mgr.list_capabilities(connected_providers=["google_analytics_4", "posthog"])
    by_name = {c.provider: c for c in caps}
    assert by_name["google_analytics_4"].state.value == "CONNECTED"
    assert by_name["shopify"].state.value == "IMPLEMENTED"


# ── Phase 3: Behavioral Intelligence Engine ─────────────────────────────────

def test_phase3_funnel_journey_and_replay():
    with tempfile.TemporaryDirectory() as tmp:
        store = CROStore(db_path=os.path.join(tmp, "cro_behav.db"))
        ev_store = CROEventStore(store=store)
        ev_store.ingest_events([
            CROBehavioralEvent(tenant_id="t1", domain="shop.test", session_id="s1", anonymous_id="u1", event_name="page_view", page_url="/", occurred_at="2026-12-17T10:00:00Z"),
            CROBehavioralEvent(tenant_id="t1", domain="shop.test", session_id="s1", anonymous_id="u1", event_name="page_view", page_url="/cart", occurred_at="2026-12-17T10:01:00Z"),
            CROBehavioralEvent(tenant_id="t1", domain="shop.test", session_id="s1", anonymous_id="u1", event_name="purchase", page_url="/thanks", occurred_at="2026-12-17T10:02:00Z"),
            CROBehavioralEvent(tenant_id="t1", domain="shop.test", session_id="s2", anonymous_id="u2", event_name="page_view", page_url="/", occurred_at="2026-12-17T10:05:00Z"),
        ])

        funnel = CROFunnelEngine(ev_store).compute_funnel(
            tenant_id="t1", domain="shop.test", step_events=["page_view", "purchase"]
        )
        # Two sessions: counts are observed, but rates are not presented as a measurement.
        assert funnel.status == "INSUFFICIENT_DATA" and "30" in (funnel.note or "")
        assert funnel.total_sessions_entered == 2
        assert funnel.overall_conversion_rate == 0.5

        many = [CROBehavioralEvent(tenant_id="t1", domain="big.test", session_id=f"b{i}", anonymous_id=f"b{i}",
                                   event_name=name, page_url="/", occurred_at=f"2026-12-17T11:{i:02d}:0{j}Z")
                for i in range(40) for j, name in enumerate(["page_view", "purchase"][: 2 if i % 4 == 0 else 1])]
        ev_store.ingest_events(many)
        big = CROFunnelEngine(ev_store).compute_funnel(tenant_id="t1", domain="big.test", step_events=["page_view", "purchase"])
        assert big.status == "MEASURED" and big.total_sessions_entered == 40 and big.overall_conversion_rate == 0.25

        graph = CROJourneyEngine(ev_store).build_session_graph(tenant_id="t1", domain="shop.test")
        assert graph.status == "MEASURED"
        assert graph.transitions[0].from_url == "/" and graph.transitions[0].to_url == "/cart"

        replays = CROReplayEngine.normalize_posthog_recordings(
            [{"id": "rec_1", "start_url": "/checkout", "rage_click_count": 3}],
            project_url="https://app.posthog.com/project/1",
        )
        assert len(replays) == 1
        assert "rage_clicks" in replays[0].frustration_signals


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

def test_phase5_interpreter_never_fabricates_lift_without_analytics():
    opps = BehavioralEvidenceInterpreter.prioritize_from_evidence(
        [{"finding_id": "f1", "title": "Broken CTA", "severity": "critical", "measurement_status": "BROWSER_VERIFIED"}],
        analytics_connected=False,
    )
    assert len(opps) == 1
    assert opps[0].expected_impact_range is None
    assert opps[0].ice_score > 0
