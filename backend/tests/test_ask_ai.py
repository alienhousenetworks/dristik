"""Unit tests for Ask AI 2.0 intent classification, deterministic artifact hydration, and persistence."""
from __future__ import annotations

from app.ask_ai.engine import build_deterministic_artifact, classify_intents


def test_classify_intents_multi():
    intents = classify_intents("Create an executive KPI dashboard and 90-day remediation plan explaining what is failing")
    assert "dashboard_creation" in intents
    assert "roadmap_creation" in intents
    assert "root_cause_and_priority" in intents


def test_deterministic_artifact_handles_missing_audit_honestly():
    snapshot = {
        "captured_at": "2026-12-16T00:00:00Z",
        "org_id": "org_1",
        "project": {"project_id": "prj_1", "name": "Demo", "primary_domain": "demo.example"},
        "audits_count": 0,
        "completed_audits_count": 0,
        "latest_audit": None,
        "severity_counts": {},
        "category_counts": {},
        "top_findings": [],
        "trend_series": [],
        "working_breakdown": {"working_well": [], "not_working": [], "uncertain": ["No audit"], "not_important_now": []},
        "data_coverage": [{"source": "Site Audits", "status": "NOT_MEASURED", "detail": "No completed audit yet"}],
        "available_agents_count": 105,
    }
    art = build_deterministic_artifact(snapshot, message="Create a KPI dashboard", intents=["dashboard_creation"])
    assert art.type == "dashboard"
    assert art.kpis[0].data_state == "NOT_MEASURED"
    assert art.kpis[0].value is None
    assert art.provenance["validated"] is True


def test_deterministic_artifact_hydrates_measured_scores_and_charts():
    snapshot = {
        "captured_at": "2026-12-16T00:00:00Z",
        "org_id": "org_1",
        "project": {"project_id": "prj_1", "name": "Demo", "primary_domain": "demo.example"},
        "audits_count": 2,
        "completed_audits_count": 2,
        "latest_audit": {
            "analysis_id": "run_2",
            "status": "completed",
            "page_count": 12,
            "score_overall": 78.0,
            "score_human": 81.0,
            "score_google": 74.0,
            "score_ai_readiness": 69.0,
            "overall_delta": 6.0,
        },
        "severity_counts": {"HIGH": 2, "MEDIUM": 3},
        "category_counts": {"ON_PAGE_SEO": 3, "TECHNICAL_SEO": 2},
        "top_findings": [
            {
                "finding_id": "F-1",
                "title": "Missing Meta Descriptions",
                "severity": "HIGH",
                "priority": 8,
                "category": "ON_PAGE_SEO",
                "plain_english_summary": "Pages lack search preview text.",
                "business_impact": "Lower click-through rate.",
                "recommendation": "Add unique 150-char meta descriptions.",
                "affected_urls": ["https://demo.example/"],
                "evidence_count": 3,
            }
        ],
        "trend_series": [
            {"label": "2026-12-01", "overall": 72.0, "google": 70.0, "human": 78.0, "ai_readiness": 65.0},
            {"label": "2026-12-16", "overall": 78.0, "google": 74.0, "human": 81.0, "ai_readiness": 69.0},
        ],
        "working_breakdown": {"working_well": ["Improved +6"], "not_working": ["2 high risks"], "uncertain": [], "not_important_now": []},
        "data_coverage": [{"source": "Site Audits", "status": "MEASURED", "detail": "2 completed"}],
        "available_agents_count": 105,
    }
    art = build_deterministic_artifact(snapshot, message="Build executive dashboard", intents=["dashboard_creation"])
    assert art.kpis[0].value == 78.0
    assert art.kpis[0].delta == "+6.0"
    assert len(art.charts) == 3
    assert len(art.actions) == 1
    assert art.actions[0].finding_id == "F-1"
