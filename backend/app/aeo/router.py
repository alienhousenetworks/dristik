"""
Dristik Modular Monolith: AEO HTTP API Router.

Active endpoints for AEO analytics, intelligence, and historical scorecards.
(Note: /aeo-report and /export/aeo-*.csv are served by app.reports.pdf_generator.)
"""
import hashlib
import json
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.identity.access import require_analysis
from app.identity.authorizer import UserIdentity
from app.identity.deps import get_current_user, require_permission
from app.aeo.scoring import AeoMetricsCalculator
from app.aeo.analytics_history import aeo_analytics_history_store
from app.aeo.intelligence import run_aeo_intelligence_from_report
from app.aeo.remediation_store import PersistedRemediationProposal, aeo_remediation_store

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
    tenant_id = getattr(user, "org_id", None) or getattr(user, "tenant_id", None) or getattr(user, "user_id", None) or "default"
    history = aeo_analytics_history_store.get_domain_history(domain or "", limit=limit, tenant_id=tenant_id)
    return {
        "analysis_id": analysis_id,
        "domain": domain,
        "total_snapshots": len(history),
        "history": history,
        "policy": "Only completed audits with persisted scorecards are included; historical data is not backfilled from estimates.",
    }


class _CreateRemediationBody(BaseModel):
    target_url: str
    finding_id: str = ""
    remediation_type: str = "CONTENT_DIRECT_ANSWER"
    priority: str = "HIGH"
    original_content_hash: str = ""
    proposed_content: Dict[str, Any] = Field(default_factory=dict)
    evidence_ids: List[str] = Field(default_factory=list)


class _ExecuteRemediationBody(BaseModel):
    current_content_hash: str
    adapter: str = "DOWNLOADABLE_PATCH"


class _VerifyRemediationBody(BaseModel):
    verified: bool
    verification_note: str = ""


def _materialize_report_proposals(run: Any, tenant_id: str, analysis_id: str) -> None:
    report = getattr(run, "report", None)
    intel = getattr(report, "aeo_intelligence", None) if report else None
    if not isinstance(intel, dict):
        intel = getattr(run, "aeo_intelligence", None)
    if not isinstance(intel, dict):
        return
    plan = intel.get("remediation_plan")
    raw_proposals = plan.get("proposals") if isinstance(plan, dict) else None
    if not isinstance(raw_proposals, list):
        return
    fallback_url = str(getattr(report, "domain", None) or getattr(run, "website_url", None) or "")
    for item in raw_proposals:
        if not isinstance(item, dict):
            continue
        target_url = str(item.get("target_url") or fallback_url)
        finding_id = str(item.get("question_id") or item.get("finding_id") or "")
        content_hash = str(
            item.get("original_content_hash")
            or item.get("content_hash")
            or hashlib.sha256(f"{analysis_id}:{target_url}:{finding_id}".encode("utf-8")).hexdigest()[:16]
        )
        remediation_type = str(item.get("remediation_type") or "CONTENT_DIRECT_ANSWER")
        # A stable id: two first-time readers of the same list must not store every proposal twice.
        identity = json.dumps([tenant_id, analysis_id, finding_id, target_url, remediation_type, item], sort_keys=True, default=str)
        prop = PersistedRemediationProposal(
            proposal_id=f"rem_{hashlib.sha256(identity.encode('utf-8')).hexdigest()[:16]}",
            tenant_id=tenant_id,
            analysis_id=analysis_id,
            finding_id=finding_id,
            target_url=target_url,
            remediation_type=remediation_type,
            priority=str(item.get("priority") or "HIGH"),
            original_content_hash=content_hash,
            proposed_content=dict(item),
            evidence_ids=[str(e) for e in item.get("evidence_ids", [])] if isinstance(item.get("evidence_ids"), list) else [],
        )
        aeo_remediation_store.create_proposal(prop)


@router.get("/{analysis_id}/aeo-remediations")
def list_aeo_remediations(analysis_id: str, user: UserIdentity = Depends(get_current_user)):
    """List tenant-scoped persistent AEO remediation proposals for an analysis."""
    run = require_analysis(analysis_id, user)
    tenant_id = getattr(user, "org_id", None) or getattr(user, "tenant_id", None) or "default"
    proposals = aeo_remediation_store.list_proposals(tenant_id=tenant_id, analysis_id=analysis_id)
    if not proposals:
        _materialize_report_proposals(run, tenant_id=tenant_id, analysis_id=analysis_id)
        proposals = aeo_remediation_store.list_proposals(tenant_id=tenant_id, analysis_id=analysis_id)
    return {
        "analysis_id": analysis_id,
        "total_proposals": len(proposals),
        "proposals": [p.model_dump() for p in proposals],
    }


@router.post("/{analysis_id}/aeo-remediations", status_code=201)
def create_aeo_remediation(
    analysis_id: str,
    body: _CreateRemediationBody,
    user: UserIdentity = Depends(require_permission("audit:create")),
):
    """Create a new tenant-scoped AEO remediation proposal."""
    require_analysis(analysis_id, user)
    tenant_id = getattr(user, "org_id", None) or getattr(user, "tenant_id", None) or "default"
    content_hash = body.original_content_hash or hashlib.sha256(
        f"{analysis_id}:{body.target_url}:{body.finding_id}".encode("utf-8")
    ).hexdigest()[:16]
    prop = PersistedRemediationProposal(
        tenant_id=tenant_id,
        analysis_id=analysis_id,
        finding_id=body.finding_id,
        target_url=body.target_url,
        remediation_type=body.remediation_type,
        priority=body.priority,
        original_content_hash=content_hash,
        proposed_content=body.proposed_content,
        evidence_ids=body.evidence_ids,
    )
    created = aeo_remediation_store.create_proposal(prop)
    return created.model_dump()


@router.post("/{analysis_id}/aeo-remediations/{proposal_id}/approve")
def approve_aeo_remediation(analysis_id: str, proposal_id: str, user: UserIdentity = Depends(require_permission("patches:approve"))):
    """Approve a pending AEO remediation proposal for execution."""
    require_analysis(analysis_id, user)
    tenant_id = getattr(user, "org_id", None) or getattr(user, "tenant_id", None) or "default"
    existing = aeo_remediation_store.get_proposal(tenant_id=tenant_id, proposal_id=proposal_id)
    if not existing or existing.analysis_id != analysis_id:
        raise HTTPException(status_code=404, detail="Remediation proposal not found.")
    approver = getattr(user, "email", None) or getattr(user, "user_id", None) or "user"
    try:
        prop = aeo_remediation_store.approve(tenant_id=tenant_id, proposal_id=proposal_id, approver=str(approver))
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    if not prop:
        raise HTTPException(status_code=404, detail="Remediation proposal not found.")
    return prop.model_dump()


@router.post("/{analysis_id}/aeo-remediations/{proposal_id}/execute")
def execute_aeo_remediation(
    analysis_id: str,
    proposal_id: str,
    body: _ExecuteRemediationBody,
    user: UserIdentity = Depends(require_permission("patches:approve")),
):
    """Execute an approved AEO remediation proposal (GitHub PR / downloadable patch) with stale-hash guard."""
    require_analysis(analysis_id, user)
    tenant_id = getattr(user, "org_id", None) or getattr(user, "tenant_id", None) or "default"
    existing = aeo_remediation_store.get_proposal(tenant_id=tenant_id, proposal_id=proposal_id)
    if not existing or existing.analysis_id != analysis_id:
        raise HTTPException(status_code=404, detail="Remediation proposal not found.")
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
    user: UserIdentity = Depends(require_permission("audit:create")),
):
    """Record post-execution re-crawl verification outcome for an AEO remediation proposal."""
    require_analysis(analysis_id, user)
    tenant_id = getattr(user, "org_id", None) or getattr(user, "tenant_id", None) or "default"
    existing = aeo_remediation_store.get_proposal(tenant_id=tenant_id, proposal_id=proposal_id)
    if not existing or existing.analysis_id != analysis_id:
        raise HTTPException(status_code=404, detail="Remediation proposal not found.")
    try:
        prop = aeo_remediation_store.mark_verified(
            tenant_id=tenant_id,
            proposal_id=proposal_id,
            verified=body.verified,
            verification_note=body.verification_note,
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    if not prop:
        raise HTTPException(status_code=404, detail="Remediation proposal not found.")
    return prop.model_dump()
