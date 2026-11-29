"""
Dristik Modular Monolith: AEO HTTP API Router.

Active endpoints for AEO analytics, intelligence, and historical scorecards.
(Note: /aeo-report and /export/aeo-*.csv are served by app.reports.pdf_generator.)
"""
from fastapi import APIRouter, Depends, HTTPException

from app.identity.access import require_analysis
from app.identity.authorizer import UserIdentity
from app.identity.deps import get_current_user
from app.aeo.scoring import AeoMetricsCalculator
from app.aeo.analytics_history import aeo_analytics_history_store
from app.aeo.intelligence import run_aeo_intelligence_from_report

router = APIRouter(prefix="/reports", tags=["AEO Intelligence"])


@router.get("/{analysis_id}/aeo-analytics")
async def get_aeo_analytics(analysis_id: str, user: UserIdentity = Depends(get_current_user)):
    """Return evidence-state-aware AEO metrics for the selected analysis."""
    run = require_analysis(analysis_id, user)
    report = getattr(run, "report", None)
    if not report:
        raise HTTPException(status_code=400, detail="AEO analytics are unavailable until the analysis report has been synthesized.")
    scorecard = AeoMetricsCalculator.calculate(report)
    payload = scorecard.to_dict()
    payload["analysis_id"] = analysis_id
    payload["domain"] = getattr(report, "domain", None)
    payload["measurement_policy"] = {
        "version": "aeo-four-pillars-v1",
        "missing_values": "remain null with an explicit evidence state",
        "unified_total_score": None,
        "unified_total_score_reason": "Content readiness, technical eligibility, observed answer visibility and business outcomes are independent measurements and must not be conflated.",
    }
    payload["aeo_intelligence_summary"] = run_aeo_intelligence_from_report(report).get("summary")
    return payload


@router.get("/{analysis_id}/aeo-intelligence")
async def get_aeo_intelligence(analysis_id: str, user: UserIdentity = Depends(get_current_user)):
    """Return Question Universe, Question-Page Graph, Answer Completeness, Passage Extractability, and Voice Readiness."""
    run = require_analysis(analysis_id, user)
    report = getattr(run, "report", None)
    if not report:
        raise HTTPException(status_code=400, detail="AEO intelligence is unavailable until the analysis report has been synthesized.")
    payload = run_aeo_intelligence_from_report(report)
    return {
        "analysis_id": analysis_id,
        "domain": getattr(report, "domain", None),
        **payload,
    }


@router.get("/{analysis_id}/aeo-analytics/history")
async def get_aeo_analytics_history(
    analysis_id: str,
    limit: int = 100,
    user: UserIdentity = Depends(get_current_user),
):
    """Return historical AEO pillar scorecards for completed audits of the same domain."""
    run = require_analysis(analysis_id, user)
    report = getattr(run, "report", None)
    if not report:
        raise HTTPException(status_code=400, detail="AEO analytics history requires a synthesized report.")
    domain = getattr(report, "domain", None) or getattr(run, "website_url", None)
    history = aeo_analytics_history_store.get_domain_history(domain or "", limit=limit)
    return {
        "analysis_id": analysis_id,
        "domain": domain,
        "total_snapshots": len(history),
        "history": history,
        "policy": "Only completed audits with persisted scorecards are included; historical data is not backfilled from estimates.",
    }
