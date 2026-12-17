"""
Dristik Modular Monolith: AEO HTTP API Router.

Active endpoints for AEO analytics, intelligence, and historical scorecards.
(Note: /aeo-report and /export/aeo-*.csv are served by app.reports.pdf_generator.)
"""
from fastapi import APIRouter, Depends, HTTPException, Query

from app.identity.access import require_analysis
from app.identity.authorizer import UserIdentity
from app.identity.deps import get_current_user
from app.aeo.scoring import AeoMetricsCalculator
from pydantic import BaseModel
from app.aeo.analytics_history import aeo_analytics_history_store
from app.aeo.intelligence import run_aeo_intelligence_from_report
from app.aeo.remediation_store import aeo_remediation_store

router = APIRouter(prefix="/reports", tags=["AEO Intelligence"])


@router.get("/{analysis_id}/aeo-analytics")
def get_aeo_analytics(analysis_id: str, user: UserIdentity = Depends(get_current_user)):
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
    cached_intel = getattr(report, "aeo_intelligence", None)
    intel_payload = cached_intel if isinstance(cached_intel, dict) and cached_intel.get("summary") else run_aeo_intelligence_from_report(report)
    payload["aeo_intelligence_summary"] = intel_payload.get("summary")
    return payload


@router.get("/{analysis_id}/aeo-intelligence")
def get_aeo_intelligence(analysis_id: str, user: UserIdentity = Depends(get_current_user)):
    """Return Question Universe, Question-Page Graph, Answer Completeness, Passage Extractability, and Voice Readiness."""
    run = require_analysis(analysis_id, user)
    report = getattr(run, "report", None)
    if not report:
        raise HTTPException(status_code=400, detail="AEO intelligence is unavailable until the analysis report has been synthesized.")
    cached_intel = getattr(report, "aeo_intelligence", None)
    payload = cached_intel if isinstance(cached_intel, dict) and cached_intel.get("summary") else run_aeo_intelligence_from_report(report)
    return {
        "analysis_id": analysis_id,
        "domain": getattr(report, "domain", None),
        **payload,
    }


@router.get("/{analysis_id}/aeo-analytics/history")
def get_aeo_analytics_history(
    analysis_id: str,
    limit: int = Query(100, ge=1, le=500),
    user: UserIdentity = Depends(get_current_user),
):
    """Return historical AEO pillar scorecards for completed audits of the same domain."""
    run = require_analysis(analysis_id, user)
    report = getattr(run, "report", None)
    if not report:
        raise HTTPException(status_code=400, detail="AEO analytics history requires a synthesized report.")
    domain = getattr(report, "domain", None) or getattr(run, "website_url", None)
    tenant_id = getattr(user, "org_id", None) or getattr(user, "tenant_id", None)
    history = aeo_analytics_history_store.get_domain_history(domain or "", limit=limit, tenant_id=tenant_id)
    return {
        "analysis_id": analysis_id,
        "domain": domain,
        "total_snapshots": len(history),
        "history": history,
        "policy": "Only completed audits with persisted scorecards are included; historical data is not backfilled from estimates.",
    }


class _ExecuteRemediationBody(BaseModel):
    current_content_hash: str
    adapter: str = "DOWNLOADABLE_PATCH"


class _VerifyRemediationBody(BaseModel):
    verified: bool
    verification_note: str = ""


@router.get("/{analysis_id}/aeo-remediations")
def list_aeo_remediations(analysis_id: str, user: UserIdentity = Depends(get_current_user)):
    """List tenant-scoped persistent AEO remediation proposals for an analysis."""
    require_analysis(analysis_id, user)
    tenant_id = getattr(user, "org_id", None) or getattr(user, "tenant_id", None) or "default"
    proposals = aeo_remediation_store.list_proposals(tenant_id=tenant_id, analysis_id=analysis_id)
    return {
        "analysis_id": analysis_id,
        "total_proposals": len(proposals),
        "proposals": [p.model_dump() for p in proposals],
    }


@router.post("/{analysis_id}/aeo-remediations/{proposal_id}/approve")
def approve_aeo_remediation(analysis_id: str, proposal_id: str, user: UserIdentity = Depends(get_current_user)):
    """Approve a pending AEO remediation proposal for execution."""
    require_analysis(analysis_id, user)
    tenant_id = getattr(user, "org_id", None) or getattr(user, "tenant_id", None) or "default"
    approver = getattr(user, "email", None) or getattr(user, "user_id", None) or "user"
    prop = aeo_remediation_store.approve(tenant_id=tenant_id, proposal_id=proposal_id, approver=str(approver))
    if not prop:
        raise HTTPException(status_code=404, detail="Remediation proposal not found.")
    return prop.model_dump()


@router.post("/{analysis_id}/aeo-remediations/{proposal_id}/execute")
def execute_aeo_remediation(
    analysis_id: str,
    proposal_id: str,
    body: _ExecuteRemediationBody,
    user: UserIdentity = Depends(get_current_user),
):
    """Execute an approved AEO remediation proposal (GitHub PR / downloadable patch) with stale-hash guard."""
    require_analysis(analysis_id, user)
    tenant_id = getattr(user, "org_id", None) or getattr(user, "tenant_id", None) or "default"
    try:
        prop = aeo_remediation_store.execute(
            tenant_id=tenant_id,
            proposal_id=proposal_id,
            current_content_hash=body.current_content_hash,
            adapter=body.adapter,
        )
        return prop.model_dump()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.post("/{analysis_id}/aeo-remediations/{proposal_id}/verify")
def verify_aeo_remediation(
    analysis_id: str,
    proposal_id: str,
    body: _VerifyRemediationBody,
    user: UserIdentity = Depends(get_current_user),
):
    """Record post-execution re-crawl verification outcome for an AEO remediation proposal."""
    require_analysis(analysis_id, user)
    tenant_id = getattr(user, "org_id", None) or getattr(user, "tenant_id", None) or "default"
    prop = aeo_remediation_store.mark_verified(
        tenant_id=tenant_id,
        proposal_id=proposal_id,
        verified=body.verified,
        verification_note=body.verification_note,
    )
    if not prop:
        raise HTTPException(status_code=404, detail="Remediation proposal not found.")
    return prop.model_dump()
