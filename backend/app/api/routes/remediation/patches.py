"""
Dristik AI Remediation API Routes
Manages Universal Remediation Patches, HITL approvals, multi-platform deployments,
closed-loop verification, and ROI estimation.
"""
import asyncio
import logging
import uuid
from datetime import datetime, timezone
from typing import Callable, List, Optional, Dict, Any
from urllib.parse import urlparse
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.domain.models import RemediationPatch, RoiInput, RoiEstimate, VerificationResult, RemediationVerificationReport
from app.domain.enums import PatchRiskLevel, PatchApprovalStatus, FindingStatus, VerificationStatus
from app.identity.access import require_analysis
from app.identity.authorizer import Authorizer, UserIdentity
from app.identity.deps import get_current_user, require_permission
from app.remediation.patch_engine import patch_engine
from app.remediation.diff_engine import diff_engine
from app.remediation.approval import approval_manager
from app.connectors.store import connector_store
from app.remediation.verifier import verification_engine
from app.remediation.verification_loop import finding_page_urls, verification_loop_service
from app.remediation.store import remediation_store, scoped_patch_id
from app.monitoring.outcome_scheduler import outcome_scheduler
from app.domain.commercial.execution_addons import (
    credits_for_patch,
    execution_billing,
    list_execution_addons,
    quote_sprint_credits,
)
from app.orchestration.orchestrator import orchestrator

router = APIRouter(prefix="/remediation", tags=["Remediation & Universal Patches"])

logger = logging.getLogger(__name__)

# Patches live in remediation_store, which every API process shares. Nothing in the app writes here;
# it is only read for patches that were never stored.
_PATCH_REGISTRY: Dict[str, RemediationPatch] = {}
_VERIFY_CONCURRENCY = 6

class PatchesResponse(BaseModel):
    analysis_id: str
    total_patches: int
    safe_auto_count: int
    human_approval_count: int
    developer_required_count: int
    patches: List[RemediationPatch]
    diff_summaries: List[Dict[str, Any]]
    # Patches are returned in priority order; this explains the order (score, lane, why first).
    priority: List[Dict[str, Any]] = []
    ranking_basis: Optional[str] = None

class ApprovePatchRequest(BaseModel):
    approver: str = "analyst@dristik.ai"
    notes: Optional[str] = None

class RejectPatchRequest(BaseModel):
    rejector: str = "analyst@dristik.ai"
    reason: Optional[str] = None

class AssignRemediationRequest(BaseModel):
    assignee_id: str
    assigned_by: Optional[str] = None
    due_date: Optional[str] = None
    notes: Optional[str] = None

class ApplyPatchRequest(BaseModel):
    integration_id: str = Field(..., description="ID of the connected platform (WordPress, GitHub, etc.)")


class CreateSprintRequest(BaseModel):
    analysis_id: str
    name: str = Field(..., min_length=2, max_length=120)
    patch_ids: List[str] = Field(..., min_length=1)
    integration_id: Optional[str] = None


class DeploySprintRequest(BaseModel):
    integration_id: str = Field(..., description="Target connected integration for sprint deployment")


def _persist_run_safely(run: Any) -> None:
    if not run:
        return
    try:
        orchestrator.runs[run.analysis_id] = run
        orchestrator.repository.save_run(run, findings=run.report.findings if run.report else None)
    except Exception as exc:
        logger.exception("Could not save audit %s", run.analysis_id)
        raise HTTPException(status_code=503, detail="The change could not be saved. Try again.") from exc


def _persist_patch(patch: RemediationPatch) -> RemediationPatch:
    meta = patch.metadata_payload or {}
    analysis_id = str(meta.get("analysis_id") or "")
    org_id = str(meta.get("org_id") or "")
    if analysis_id and org_id:
        remediation_store.upsert_patch(patch, analysis_id=analysis_id, org_id=org_id)
    return patch


def _owned_patch(patch_id: str, user: UserIdentity) -> RemediationPatch:
    patch = remediation_store.get_patch(patch_id) or _PATCH_REGISTRY.get(patch_id)
    org_id = (patch.metadata_payload or {}).get("org_id") if patch else None
    if not patch or not org_id or not Authorizer.can_access_org(user, org_id):
        raise HTTPException(status_code=404, detail="Patch not found")
    return patch


def _run_patches(run: Any) -> List[RemediationPatch]:
    """Every patch of an audit, from the shared store."""
    stored = remediation_store.list_patches(analysis_id=run.analysis_id, org_id=run.org_id)
    known = {p.patch_id for p in stored}
    return stored + [
        p for p in list(_PATCH_REGISTRY.values())
        if p.patch_id not in known
        and (p.metadata_payload or {}).get("org_id") == run.org_id
        and (p.metadata_payload or {}).get("analysis_id") == run.analysis_id
    ]


def _update_finding_patches(
    run: Any, finding_id: str, patches: List[RemediationPatch], change: Callable[[RemediationPatch], None]
) -> None:
    """Apply a change to a finding's stored patches and to their copies inside the report."""
    done = set()
    for p in patches:
        if p.finding_id == finding_id:
            change(p)
            done.add(id(p))
            _persist_patch(p)
    for p in (run.report.remediation_patches or []) if run.report else []:
        if p.finding_id == finding_id and id(p) not in done:
            change(p)


def _append_retest(entry: Dict[str, Any]) -> Callable[[RemediationPatch], None]:
    def change(p: RemediationPatch) -> None:
        p.retest_history = [*(p.retest_history or []), entry]
    return change


def _record_finding_verification(finding: Any, report: RemediationVerificationReport) -> None:
    finding.remediation_verification = report
    finding.retest_history = [*(finding.retest_history or []), report]
    if report.status == "RESOLVED":
        finding.status = FindingStatus.VERIFIED
        finding.resolution_status = "RESOLVED"
        finding.verification_status = VerificationStatus.VERIFIED
    elif report.status == "PARTIALLY_RESOLVED":
        finding.status = FindingStatus.IN_PROGRESS
        finding.resolution_status = "PARTIALLY_RESOLVED"
    elif report.status in ("FAILED_RECHECK", "REGRESSED"):
        # FAILED_RECRAWL is not here: a site that could not be reached says nothing about the fix.
        finding.status = FindingStatus.OPEN
        finding.resolution_status = "REGRESSED"


def _stamp_patch(patch: RemediationPatch, analysis_id: str, org_id: str) -> None:
    patch.patch_id = scoped_patch_id(analysis_id, patch.patch_id)
    if patch.metadata_payload.get("change_of"):
        patch.metadata_payload["change_of"] = scoped_patch_id(analysis_id, patch.metadata_payload["change_of"])
    patch.metadata_payload["analysis_id"] = analysis_id
    patch.metadata_payload["org_id"] = org_id
    patch.metadata_payload["execution_credits"] = credits_for_patch(patch)


def _get_or_generate_patches(analysis_id: str, user: UserIdentity) -> List[RemediationPatch]:
    run = require_analysis(analysis_id, user)
    persisted = remediation_store.list_patches(analysis_id=run.analysis_id, org_id=run.org_id)
    if persisted:
        for p in persisted:
            p.metadata_payload["execution_credits"] = credits_for_patch(p)
        return persisted

    cached = _run_patches(run)
    if cached:
        for p in cached:
            _stamp_patch(p, run.analysis_id, run.org_id)
            _persist_patch(p)
        return cached

    if not run.report:
        raise HTTPException(
            status_code=404,
            detail=f"Analysis run '{analysis_id}' not found or report not yet generated."
        )

    if run.report.remediation_patches:
        for patch in run.report.remediation_patches:
            _stamp_patch(patch, run.analysis_id, run.org_id)
            _persist_patch(patch)
        _persist_run_safely(run)  # the report's copies must carry the same ids
        return run.report.remediation_patches

    patches = patch_engine.generate_patches(
        findings=run.report.findings or [],
        business_profile=run.report.business_profile,
        website_url=run.website_url,
        commercial_evals=run.report.commercial_evaluations
    )
    from app.remediation.learning import learn

    patches = learn(patches, run.org_id)
    for patch in patches:
        _stamp_patch(patch, run.analysis_id, run.org_id)
        _persist_patch(patch)

    run.report.remediation_patches = patches
    _persist_run_safely(run)
    return patches

@router.get("/patches/{analysis_id}", response_model=PatchesResponse)
def get_remediation_patches(analysis_id: str, user: UserIdentity = Depends(get_current_user)):
    """Retrieve remediation patches for an audit the caller owns."""
    patches = _get_or_generate_patches(analysis_id, user)

    safe_count = sum(1 for p in patches if p.risk_level == PatchRiskLevel.SAFE_AUTO)
    human_count = sum(1 for p in patches if p.risk_level == PatchRiskLevel.HUMAN_APPROVAL)
    dev_count = sum(1 for p in patches if p.risk_level == PatchRiskLevel.DEVELOPER_REQUIRED)

    patches, priority, basis = _rank_patches(analysis_id, user, patches)
    summaries = [diff_engine.generate_diff_summary(p) for p in patches]

    return PatchesResponse(
        analysis_id=analysis_id,
        total_patches=len(patches),
        safe_auto_count=safe_count,
        human_approval_count=human_count,
        developer_required_count=dev_count,
        patches=patches,
        diff_summaries=summaries,
        priority=priority,
        ranking_basis=basis,
    )


def _rank_patches(analysis_id: str, user: UserIdentity, patches: List[RemediationPatch]):
    """Order fixes by the 9-factor priority of their root cause, weighted by Search Console demand when
    connected. Blocked fixes go last. Ranking never fails the request: on error the original order stays."""
    try:
        from app.domain.canonical.priority_engine import PriorityEngine
        from app.domain.canonical.root_cause_graph import build_root_cause_graph
        from app.monitoring.outcome_measurement import page_search_demand

        run = require_analysis(analysis_id, user)
        findings = list(getattr(run.report, "findings", None) or [])
        graph = build_root_cause_graph(findings)
        demand = page_search_demand(run.org_id, run.website_url)
        plan = PriorityEngine.prioritize(graph, page_demand=demand)
        by_rc = {a.root_cause_id: a for a in plan.all_actions}
        rows = []
        for p in patches:
            action = by_rc.get(graph.finding_to_root_cause.get(p.finding_id, ""))
            score = action.priority_score if action else 0.0
            rows.append((p, action, score))
        rows.sort(key=lambda r: (r[0].is_blocked, -r[2]))
        priority = [
            {
                "patch_id": p.patch_id,
                "rank": i + 1,
                "priority_score": score,
                "lane": action.lane if action else None,
                "why_first": action.why_first if action else "No root cause matched this fix.",
                "search_demand": (action.factor_breakdown or {}).get("search_demand") if action else None,
                "blocked": p.is_blocked,
            }
            for i, (p, action, score) in enumerate(rows)
        ]
        basis = (
            "Root-cause priority weighted by Search Console demand on the affected pages."
            if demand else
            "Root-cause priority (severity, scope, effort, confidence). Connect Search Console to rank by traffic at stake."
        )
        return [r[0] for r in rows], priority, basis
    except Exception:
        return patches, [], None

def _record_patch_version(
    patch: RemediationPatch,
    *,
    action: str,
    actor: str,
    notes: Optional[str] = None,
) -> RemediationPatch:
    snapshot = {
        "version": patch.version,
        "action": action,
        "actor": actor,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "approval_status": getattr(patch.approval_status, "value", str(patch.approval_status)),
        "after_snippet": patch.after_snippet,
        "assignee_id": patch.assignee_id,
        "notes": notes,
    }
    if patch.version_history is None:
        patch.version_history = []
    patch.version_history.append(snapshot)
    patch.version = int(patch.version or 1) + 1
    return patch


@router.get("/patches/{patch_id}/versions")
def get_patch_versions(
    patch_id: str,
    user: UserIdentity = Depends(get_current_user),
):
    """Return the version history for a remediation patch scoped to the caller's organization."""
    patch = _owned_patch(patch_id, user)
    analysis_id = (patch.metadata_payload or {}).get("analysis_id")
    if analysis_id:
        require_analysis(str(analysis_id), user)
    return {
        "patch_id": patch.patch_id,
        "current_version": patch.version,
        "version_history": patch.version_history or [],
    }


@router.post("/patches/{patch_id}/approve", response_model=RemediationPatch)
def approve_patch(
    patch_id: str,
    req: ApprovePatchRequest,
    user: UserIdentity = Depends(require_permission("patches:approve")),
):
    """Record approval by the signed-in owner or admin. The request body cannot name the approver."""
    patch = _owned_patch(patch_id, user)
    updated = approval_manager.approve_patch(patch, approver=user.email, notes=req.notes)
    _record_patch_version(updated, action="approve", actor=user.email or user.user_id, notes=req.notes)
    return _persist_patch(updated)

@router.post("/patches/{patch_id}/reject", response_model=RemediationPatch)
def reject_patch(
    patch_id: str,
    req: RejectPatchRequest,
    user: UserIdentity = Depends(require_permission("patches:approve")),
):
    """Reject a patch as the signed-in owner or admin."""
    patch = _owned_patch(patch_id, user)
    updated = approval_manager.reject_patch(patch, rejector=user.email, reason=req.reason)
    _record_patch_version(updated, action="reject", actor=user.email or user.user_id, notes=req.reason)
    return _persist_patch(updated)


@router.post("/patches/{patch_id}/assign", response_model=RemediationPatch)
def assign_patch(
    patch_id: str,
    req: AssignRemediationRequest,
    user: UserIdentity = Depends(require_permission("findings:assign")),
):
    """Assign a remediation patch to an owner/engineer with optional due date."""
    patch = _owned_patch(patch_id, user)
    assigned_by = user.email or user.user_id
    updated_patch = approval_manager.assign_patch(
        patch,
        assignee_id=req.assignee_id,
        assigned_by=assigned_by,
        due_date=req.due_date,
        notes=req.notes,
    )
    _record_patch_version(updated_patch, action="assign", actor=assigned_by, notes=req.notes)
    _persist_patch(updated_patch)
    analysis_id = (patch.metadata_payload or {}).get("analysis_id")
    if analysis_id:
        try:
            run = require_analysis(analysis_id, user)
            if run and run.report:
                for f in (run.report.findings or []):
                    if f.finding_id == patch.finding_id or f.id == patch.finding_id:
                        f.assignee_id = updated_patch.assignee_id
                        f.assigned_by = updated_patch.assigned_by
                        f.assigned_at = updated_patch.assigned_at
                        f.due_date = updated_patch.due_date
                        f.owner = updated_patch.assignee_id
                for rp in (run.report.remediation_patches or []):
                    if rp.patch_id == patch.patch_id:
                        rp.assignee_id = updated_patch.assignee_id
                        rp.assigned_by = updated_patch.assigned_by
                        rp.assigned_at = updated_patch.assigned_at
                        rp.due_date = updated_patch.due_date
                _persist_run_safely(run)
        except Exception:
            pass
    return updated_patch


@router.post("/findings/{analysis_id}/{finding_id}/assign")
async def assign_finding(
    analysis_id: str,
    finding_id: str,
    req: AssignRemediationRequest,
    user: UserIdentity = Depends(require_permission("findings:assign")),
):
    """Assign an audit finding to a team member, persist to the report/DB, and log in governance audit trail."""
    run = require_analysis(analysis_id, user)
    if not run.report:
        raise HTTPException(status_code=404, detail="Analysis report not found")

    target_finding = None
    for f in (run.report.findings or []):
        if f.finding_id == finding_id or f.id == finding_id:
            target_finding = f
            break
    if not target_finding:
        raise HTTPException(status_code=404, detail=f"Finding '{finding_id}' not found in analysis '{analysis_id}'")

    assigned_by = user.email or user.user_id
    approval_manager.assign_finding(
        target_finding,
        assignee_id=req.assignee_id,
        assigned_by=assigned_by,
        due_date=req.due_date,
        notes=req.notes,
        org_id=run.org_id,
    )

    # Sync assignment onto any linked patches
    def assign(p: RemediationPatch) -> None:
        p.assignee_id = target_finding.assignee_id
        p.assigned_by = target_finding.assigned_by
        p.assigned_at = target_finding.assigned_at
        p.due_date = target_finding.due_date

    _update_finding_patches(run, finding_id, _run_patches(run), assign)

    _persist_run_safely(run)
    return {
        "analysis_id": analysis_id,
        "finding_id": target_finding.finding_id,
        "assignee_id": target_finding.assignee_id,
        "assigned_by": target_finding.assigned_by,
        "assigned_at": target_finding.assigned_at,
        "due_date": target_finding.due_date,
        "notes": req.notes,
        "finding": target_finding,
    }


@router.get("/findings/{analysis_id}/{finding_id}/retest-history")
async def get_finding_retest_history(
    analysis_id: str,
    finding_id: str,
    user: UserIdentity = Depends(get_current_user),
):
    """Return full chronological append-only retest history for a finding."""
    run = require_analysis(analysis_id, user)
    if not run.report:
        raise HTTPException(status_code=404, detail="Analysis report not found")

    target_finding = None
    for f in (run.report.findings or []):
        if f.finding_id == finding_id or f.id == finding_id:
            target_finding = f
            break
    if not target_finding:
        raise HTTPException(status_code=404, detail=f"Finding '{finding_id}' not found in analysis '{analysis_id}'")

    history = [
        item.model_dump() if hasattr(item, "model_dump") else item
        for item in (target_finding.retest_history or [])
    ]
    return {
        "analysis_id": analysis_id,
        "finding_id": target_finding.finding_id,
        "total_retests": len(history),
        "latest_status": (
            target_finding.remediation_verification.status
            if target_finding.remediation_verification
            else (history[-1].get("status") if history and isinstance(history[-1], dict) else None)
        ),
        "assignee_id": target_finding.assignee_id,
        "assigned_by": target_finding.assigned_by,
        "assigned_at": target_finding.assigned_at,
        "due_date": target_finding.due_date,
        "retest_history": history,
    }

def _owned_connector(integration_id: str, user: UserIdentity, org_id: Optional[str] = None):
    """The caller's connector; with ``org_id``, only one that belongs to the organisation whose fix is deployed."""
    integration = connector_store.get_integration(integration_id)
    if (
        not integration
        or not Authorizer.can_access_org(user, integration.org_id)
        or (org_id and integration.org_id != org_id)
    ):
        raise HTTPException(status_code=404, detail="Integration not found")
    connector = connector_store.get_connector(integration_id)
    if not connector:
        raise HTTPException(status_code=404, detail="Integration not found")
    return connector


@router.get("/addons")
def get_execution_addons(user: UserIdentity = Depends(get_current_user)):
    """Return purchasable Fix Execution Credit Packs, Autopilot, and Managed Agency Retainer SKUs."""
    return {
        "addons": list_execution_addons(),
        "credit_balance": execution_billing.wallet.get_credit_balance(user.org_id),
    }


@router.post("/patches/{patch_id}/preview")
async def preview_patch_deployment(
    patch_id: str,
    req: ApplyPatchRequest,
    user: UserIdentity = Depends(require_permission("patches:export_pr")),
):
    """Run a dry-run connector preview and return exact execution credit cost before deploying."""
    patch = _owned_patch(patch_id, user)
    connector = _owned_connector(req.integration_id, user, (patch.metadata_payload or {}).get("org_id"))
    preview = await connector.preview_patch(patch)
    return {
        "patch_id": patch.patch_id,
        "integration_id": req.integration_id,
        "credit_cost": credits_for_patch(patch),
        "credit_balance": execution_billing.wallet.get_credit_balance(user.org_id),
        "preview": preview,
    }


@router.post("/patches/{patch_id}/apply")
async def apply_patch(
    patch_id: str,
    req: ApplyPatchRequest,
    user: UserIdentity = Depends(require_permission("patches:export_pr")),
):
    """Deploy an approved patch through an integration in the same organization with atomic credit metering."""
    patch = _owned_patch(patch_id, user)
    if patch.approval_status != PatchApprovalStatus.APPROVED:
        raise HTTPException(status_code=403, detail="Approve the patch before deploying it.")
    org_id = str((patch.metadata_payload or {}).get("org_id") or user.org_id)
    connector = _owned_connector(req.integration_id, user, org_id)

    analysis_id = str((patch.metadata_payload or {}).get("analysis_id") or "")
    cost = credits_for_patch(patch)
    # One charge reference per attempt: refunds are deduplicated by reference, so a second failed
    # attempt under the same one would keep the customer's credits.
    billing_ref = f"patch:{patch.patch_id}:{uuid.uuid4().hex[:10]}"
    if analysis_id and remediation_store.get_patch(patch.patch_id) is None:
        _persist_patch(patch)
    if analysis_id and not remediation_store.claim_patch_deployment(patch.patch_id):
        raise HTTPException(status_code=409, detail="This fix is already being deployed.")

    debited, balance_after = execution_billing.authorize_and_debit(
        org_id=org_id,
        credits=cost,
        reference_id=billing_ref,
        note=f"Deploy remediation patch {patch.patch_id} ({patch.title[:60]})",
        patch_count=1,
    )
    if not debited:
        _persist_patch(patch)  # still approved: ends the reservation
        raise HTTPException(
            status_code=402,
            detail={
                "code": "INSUFFICIENT_EXECUTION_CREDITS",
                "message": f"Deploying this fix requires {cost} credits (available: {balance_after}).",
                "required_credits": cost,
                "credit_balance": balance_after,
            },
        )

    try:
        result = await connector.apply_patch(patch)
    except Exception as exc:
        execution_billing.refund(
            org_id=org_id,
            credits=cost,
            reference_id=billing_ref,
            reason=f"Connector apply raised exception: {exc}",
        )
        _persist_patch(patch)
        raise HTTPException(status_code=502, detail=f"Connector failed to apply patch: {exc}") from exc
    credits_charged = cost
    if not result.success:
        balance_after = execution_billing.refund(
            org_id=org_id,
            credits=cost,
            reference_id=billing_ref,
            reason=result.message or "Connector apply returned success=False",
        )
        credits_charged = 0

    _record_patch_version(
        patch,
        action="apply" if result.success else "apply_failed",
        actor=user.email or user.user_id,
        notes=result.message,
    )
    _persist_patch(patch)
    deployment = remediation_store.record_deployment(
        patch_id=patch.patch_id,
        analysis_id=analysis_id,
        org_id=org_id,
        integration_id=req.integration_id,
        provider=str(getattr(result.provider, "value", result.provider)),
        execution_mode=result.execution_mode,
        status="DEPLOYED" if result.success else "FAILED",
        target_resource=result.target_resource,
        pr_url=result.pr_url or patch.pr_url,
        pr_number=result.pr_number or patch.pr_number,
        credits_charged=credits_charged,
        diff_summary=result.diff_summary,
        message=result.message,
        deployed_by=user.email or user.user_id,
    )
    if result.success and deployment.get("deployment_id"):
        outcome_scheduler.schedule_for_deployment(
            deployment_id=str(deployment["deployment_id"]),
            patch_id=patch.patch_id,
            analysis_id=analysis_id,
            org_id=org_id,
            target_url=patch.target_url or result.target_resource,
        )
    return {
        "success": result.success,
        "patch_id": patch.patch_id,
        "deployment_id": deployment.get("deployment_id"),
        "status": patch.approval_status.value,
        "applied_via": patch.applied_via,
        "pr_url": result.pr_url or patch.pr_url,
        "pr_number": result.pr_number or patch.pr_number,
        "credits_charged": credits_charged,
        "credit_balance": balance_after,
        "message": result.message,
    }


@router.post("/patches/{patch_id}/rollback")
async def rollback_patch(
    patch_id: str,
    req: ApplyPatchRequest,
    user: UserIdentity = Depends(require_permission("patches:export_pr")),
):
    """Rollback an applied patch through its connected platform and persist verified revert state."""
    patch = _owned_patch(patch_id, user)
    connector = _owned_connector(req.integration_id, user, (patch.metadata_payload or {}).get("org_id"))

    result = await connector.rollback_patch(patch)
    _persist_patch(patch)
    if result.success:
        analysis_id = str((patch.metadata_payload or {}).get("analysis_id") or "")
        org_id = str((patch.metadata_payload or {}).get("org_id") or user.org_id)
        for dep in remediation_store.list_deployments(analysis_id=analysis_id, org_id=org_id):
            if dep.get("patch_id") == patch.patch_id and dep.get("status") == "DEPLOYED":
                remediation_store.mark_deployment_rolled_back(dep["deployment_id"], result.message)
                break
    return {
        "success": result.success,
        "patch_id": patch.patch_id,
        "status": patch.approval_status.value,
        "message": result.message,
    }


@router.post("/sprints")
def create_remediation_sprint(
    req: CreateSprintRequest,
    user: UserIdentity = Depends(require_permission("patches:approve")),
):
    """Create a durable Remediation Sprint from selected patches with bundled credit quote."""
    run = require_analysis(req.analysis_id, user)
    patches = [_owned_patch(pid, user) for pid in dict.fromkeys(req.patch_ids)]
    if any((p.metadata_payload or {}).get("analysis_id") != run.analysis_id for p in patches):
        raise HTTPException(status_code=404, detail="Patch not found")
    quote = quote_sprint_credits(patches)
    sprint = remediation_store.create_sprint(
        analysis_id=run.analysis_id,
        org_id=run.org_id,
        name=req.name.strip(),
        patch_ids=[p.patch_id for p in patches],
        credit_cost=quote["final_credits"],
        created_by=user.email or user.user_id,
        integration_id=req.integration_id,
    )
    return {"sprint": sprint, "quote": quote}


@router.get("/sprints/{analysis_id}")
def list_remediation_sprints(
    analysis_id: str,
    user: UserIdentity = Depends(get_current_user),
):
    """List durable remediation sprints and deployments for an audit."""
    run = require_analysis(analysis_id, user)
    return {
        "analysis_id": run.analysis_id,
        "sprints": remediation_store.list_sprints(analysis_id=run.analysis_id, org_id=run.org_id),
        "deployments": remediation_store.list_deployments(analysis_id=run.analysis_id, org_id=run.org_id),
        "credit_balance": execution_billing.wallet.get_credit_balance(run.org_id),
    }


@router.post("/sprints/{sprint_id}/deploy")
async def deploy_remediation_sprint(
    sprint_id: str,
    req: DeploySprintRequest,
    user: UserIdentity = Depends(require_permission("patches:export_pr")),
):
    """Deploy all approved patches in a Sprint (bundled PR on GitHub, sequential in-place on CMS)."""
    sprint = remediation_store.get_sprint(sprint_id)
    if not sprint or not Authorizer.can_access_org(user, sprint["org_id"]):
        raise HTTPException(status_code=404, detail="Sprint not found")

    patches = [_owned_patch(pid, user) for pid in sprint["patch_ids"]]
    unapproved = [p.patch_id for p in patches if p.approval_status != PatchApprovalStatus.APPROVED]
    if unapproved:
        raise HTTPException(
            status_code=403,
            detail=f"Approve all sprint patches before deploying ({len(unapproved)} unapproved).",
        )

    org_id = sprint["org_id"]
    connector = _owned_connector(req.integration_id, user, org_id)
    cost = int(sprint["credit_cost"] or quote_sprint_credits(patches)["final_credits"])

    if not remediation_store.claim_sprint_deployment(sprint_id):
        raise HTTPException(status_code=409, detail="This sprint is already deployed or being deployed.")
    billing_ref = f"sprint:{sprint_id}:{uuid.uuid4().hex[:10]}"
    debited, balance_after = execution_billing.authorize_and_debit(
        org_id=org_id,
        credits=cost,
        reference_id=billing_ref,
        note=f"Deploy remediation sprint {sprint['name']} ({len(patches)} fixes)",
        patch_count=len(patches),
    )
    if not debited:
        remediation_store.update_sprint_status(sprint_id, status="READY")
        raise HTTPException(
            status_code=402,
            detail={
                "code": "INSUFFICIENT_EXECUTION_CREDITS",
                "message": f"Deploying this sprint requires {cost} credits (available: {balance_after}).",
                "required_credits": cost,
                "credit_balance": balance_after,
            },
        )

    # GitHub supports a single bundled Sprint PR; other connectors execute sequentially with snapshot isolation.
    if hasattr(connector, "apply_sprint"):
        try:
            summary = await connector.apply_sprint(patches, sprint_id=sprint_id, sprint_name=sprint["name"])
        except Exception as exc:
            execution_billing.refund(
                org_id=org_id,
                credits=cost,
                reference_id=billing_ref,
                reason=f"Connector apply_sprint raised exception: {exc}",
            )
            remediation_store.update_sprint_status(
                sprint_id, status="FAILED", deployment_summary={"success": False, "message": str(exc)[:300]}
            )
            raise HTTPException(status_code=502, detail=f"Connector failed to deploy sprint: {exc}") from exc
        success = bool(summary.get("success"))
        committed_ids = set(summary.get("committed_patch_ids") or [])
        for p in patches:
            if p.patch_id in committed_ids:
                _persist_patch(p)
                dep = remediation_store.record_deployment(
                    patch_id=p.patch_id,
                    sprint_id=sprint_id,
                    analysis_id=sprint["analysis_id"],
                    org_id=org_id,
                    integration_id=req.integration_id,
                    provider="github",
                    execution_mode=str(summary.get("execution_mode") or "LIVE"),
                    status="DEPLOYED" if success else "FAILED",
                    target_resource=summary.get("repository"),
                    pr_url=summary.get("pr_url"),
                    pr_number=summary.get("pr_number"),
                    credits_charged=0,
                    diff_summary={"branch": summary.get("branch"), "sprint_id": sprint_id},
                    message=str(summary.get("message") or ""),
                    deployed_by=user.email or user.user_id,
                )
                if success and dep.get("deployment_id"):
                    outcome_scheduler.schedule_for_deployment(
                        deployment_id=str(dep["deployment_id"]),
                        patch_id=p.patch_id,
                        analysis_id=sprint["analysis_id"],
                        org_id=org_id,
                        target_url=p.target_url or summary.get("repository"),
                    )
    else:
        deployed_ids: List[str] = []
        failed_list: List[Dict[str, str]] = []
        for p in patches:
            try:
                res = await connector.apply_patch(p)
            except Exception as exc:
                # Earlier fixes of this sprint are already live: report this one as failed and go on.
                logger.warning("Sprint %s: patch %s failed: %s", sprint_id, p.patch_id, exc)
                failed_list.append({"patch_id": p.patch_id, "error": f"{type(exc).__name__}: {exc}"[:300]})
                continue
            _persist_patch(p)
            dep = remediation_store.record_deployment(
                patch_id=p.patch_id,
                sprint_id=sprint_id,
                analysis_id=sprint["analysis_id"],
                org_id=org_id,
                integration_id=req.integration_id,
                provider=str(getattr(res.provider, "value", res.provider)),
                execution_mode=res.execution_mode,
                status="DEPLOYED" if res.success else "FAILED",
                target_resource=res.target_resource,
                pr_url=res.pr_url,
                pr_number=res.pr_number,
                credits_charged=0,
                diff_summary=res.diff_summary,
                message=res.message,
                deployed_by=user.email or user.user_id,
            )
            if res.success:
                deployed_ids.append(p.patch_id)
                if dep.get("deployment_id"):
                    outcome_scheduler.schedule_for_deployment(
                        deployment_id=str(dep["deployment_id"]),
                        patch_id=p.patch_id,
                        analysis_id=sprint["analysis_id"],
                        org_id=org_id,
                        target_url=p.target_url or res.target_resource,
                    )
            else:
                failed_list.append({"patch_id": p.patch_id, "error": res.message})
        success = len(deployed_ids) > 0
        summary = {
            "success": success,
            "sprint_id": sprint_id,
            "committed_patch_ids": deployed_ids,
            "failed_patches": failed_list,
            "message": f"Deployed {len(deployed_ids)}/{len(patches)} sprint patches.",
        }

    credits_charged = cost
    if not success:
        balance_after = execution_billing.refund(
            org_id=org_id,
            credits=cost,
            reference_id=billing_ref,
            reason=str(summary.get("message") or "Sprint deploy failed"),
        )
        credits_charged = 0

    updated_sprint = remediation_store.update_sprint_status(
        sprint_id,
        status="DEPLOYED" if success else "FAILED",
        integration_id=req.integration_id,
        deployment_summary=summary,
    )
    return {
        "success": success,
        "sprint": updated_sprint,
        "summary": summary,
        "credits_charged": credits_charged,
        "credit_balance": balance_after,
    }


@router.get("/growth-board/{analysis_id}")
def get_monthly_growth_board(
    analysis_id: str,
    user: UserIdentity = Depends(get_current_user),
):
    """Return closed-loop Monthly Growth & ROI Board data (sprints, deployments, T+1/14/30/60d outcomes)."""
    run = require_analysis(analysis_id, user)
    return outcome_scheduler.build_growth_board(org_id=run.org_id, analysis_id=run.analysis_id)


@router.post("/outcomes/{job_id}/run")
async def run_outcome_attribution_job(
    job_id: str,
    user: UserIdentity = Depends(require_permission("patches:approve")),
):
    """Manually evaluate a scheduled T+1d/T+14d/T+30d/T+60d verification or attribution milestone."""
    job = outcome_scheduler.get_job(job_id)
    if not job or not Authorizer.can_access_org(user, job["org_id"]):
        raise HTTPException(status_code=404, detail="Outcome attribution job not found")
    updated = await outcome_scheduler.evaluate_job(job_id)
    return {"job": updated}

@router.post("/patches/{patch_id}/verify", response_model=VerificationResult)
async def verify_patch(patch_id: str, user: UserIdentity = Depends(require_permission("audit:create"))):
    """Re-check a patch the caller is allowed to see and append to retest_history."""
    patch = _owned_patch(patch_id, user)
    res = await verification_engine.verify_remediation(patch)
    entry = res.model_dump() if hasattr(res, "model_dump") else dict(res)
    if patch.retest_history is None:
        patch.retest_history = []
    patch.retest_history.append(entry)
    _persist_patch(patch)

    analysis_id = (patch.metadata_payload or {}).get("analysis_id")
    if analysis_id:
        try:
            run = require_analysis(analysis_id, user)
            if run and run.report:
                for rp in (run.report.remediation_patches or []):
                    if rp.patch_id == patch.patch_id and rp is not patch:
                        if rp.retest_history is None:
                            rp.retest_history = []
                        rp.retest_history.append(entry)
                _persist_run_safely(run)
        except Exception:
            pass
    return res
 
class VerifyFindingRequest(BaseModel):
    finding_id: str
    analysis_id: Optional[str] = None
    website_url: Optional[str] = None
    target_url: Optional[str] = None
    finding_title: Optional[str] = None
    finding_category: Optional[str] = None
    finding_text: Optional[str] = None
    finding_description: Optional[str] = None
    finding_recommendation: Optional[str] = None

@router.post("/verify-finding", response_model=RemediationVerificationReport)
async def verify_finding_remediation(
    req: VerifyFindingRequest,
    user: UserIdentity = Depends(require_permission("audit:create")),
):
    """
    Executes the continuous remediation verification loop:
    FIX -> RECRAWL -> RECHECK -> COMPARE -> CERTIFY
    Operates on live original target URLs and authentic findings.
    Appends each verification run to finding.retest_history and linked patch.retest_history.
    """
    finding = None
    run = None
    target_url = req.target_url or req.website_url or ""

    if req.analysis_id:
        run = require_analysis(req.analysis_id, user)
        if run.report:
            target_url = req.target_url or req.website_url or run.website_url
            for f in (run.report.findings or []):
                if f.finding_id == req.finding_id or f.id == req.finding_id:
                    finding = f
                    # If finding has a specific target URL in its evidence, prefer that for page-level recrawl
                    target_url = req.target_url or finding_page_urls(f, target_url)[0]
                    break
        if target_url:
            target_host = (urlparse(target_url).hostname or "").lower().removeprefix("www.")
            run_host = (urlparse(run.website_url).hostname or "").lower().removeprefix("www.")
            if not target_host or target_host != run_host:
                raise HTTPException(
                    status_code=400,
                    detail="target_url hostname must match the audited website_url hostname.",
                )

    if not finding:
        # Build finding from the authentic finding details provided in the request payload
        from app.domain.models import Finding
        from app.domain.enums import Category, Severity
        cat = Category.TECHNICAL_SEO
        if req.finding_category:
            try:
                cat = Category(req.finding_category)
            except Exception:
                pass
        finding = Finding(
            finding_id=req.finding_id,
            category=cat,
            severity=Severity.HIGH,
            title=req.finding_title or req.finding_text or f"Finding {req.finding_id}",
            finding=req.finding_text or req.finding_title or "",
            description=req.finding_description or "",
            recommendation=req.finding_recommendation or ""
        )

    if not target_url.startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="Give the URL of the page to verify.")

    report = await verification_loop_service.verify_finding(
        finding=finding,
        website_url=target_url,
        analysis_id=req.analysis_id,
    )
    _record_finding_verification(finding, report)
    if run:
        # Finding ids repeat between audits, so patches are only touched when the audit is known.
        _update_finding_patches(run, finding.finding_id, _run_patches(run), _append_retest(report.model_dump()))
        _persist_run_safely(run)

    return report

@router.post("/verify-all/{analysis_id}", response_model=List[RemediationVerificationReport])
async def verify_all_findings_remediation(
    analysis_id: str,
    user: UserIdentity = Depends(require_permission("audit:create")),
):
    """
    Runs the verification loop across all findings in an analysis run using live original URLs,
    appending each new RemediationVerificationReport to finding.retest_history and patch.retest_history.
    """
    run = require_analysis(analysis_id, user)
    if not run.report:
        raise HTTPException(status_code=404, detail="Analysis run or report not found")

    findings = list(run.report.findings or [])
    limit = asyncio.Semaphore(_VERIFY_CONCURRENCY)

    async def verify(f: Any) -> RemediationVerificationReport:
        url = finding_page_urls(f, run.website_url)[0]
        async with limit:
            return await verification_loop_service.verify_finding(finding=f, website_url=url, analysis_id=analysis_id)

    results = list(await asyncio.gather(*(verify(f) for f in findings)))
    patches = _run_patches(run)
    for f, rep in zip(findings, results):
        _record_finding_verification(f, rep)
        _update_finding_patches(run, f.finding_id, patches, _append_retest(rep.model_dump()))

    _persist_run_safely(run)
    return results

@router.post("/roi-estimate", response_model=RoiEstimate)
def calculate_roi_estimate(inp: RoiInput, user: UserIdentity = Depends(require_permission("audit:read"))):
    del user
    """
    Computes commercial revenue upside based on client deal size, traffic, and conversion rates.
    Connects: Technical problem -> Search visibility -> Traffic -> Conversion opportunity.
    """
    if inp.monthly_visitors is None or inp.monthly_visitors <= 0:
        raise HTTPException(status_code=400, detail="Real positive 'monthly_visitors' input is required to compute ROI.")
    if inp.avg_deal_size_inr is None or inp.avg_deal_size_inr <= 0:
        raise HTTPException(status_code=400, detail="Real positive 'avg_deal_size_inr' input is required to compute ROI.")

    monthly_visitors = inp.monthly_visitors
    avg_deal_size = inp.avg_deal_size_inr
    current_conv_rate = max(inp.current_conversion_rate or 0.01, 0.0001)

    # Current baseline
    current_monthly_leads = max(int(monthly_visitors * current_conv_rate), 1)
    current_annual_revenue = current_monthly_leads * 12 * avg_deal_size

    # Projected with Dristik Remediation
    projected_visitors = monthly_visitors * (1.0 + inp.expected_traffic_lift_pct)
    projected_conv_rate = current_conv_rate * (1.0 + inp.expected_cro_lift_pct)
    projected_monthly_leads = int(projected_visitors * projected_conv_rate)
    projected_annual_revenue = projected_monthly_leads * 12 * avg_deal_size

    annual_upside = max(projected_annual_revenue - current_annual_revenue, 0.0)
    # ROI multiple against Dristik Diagnostic Sprint (₹4,999) or Growth Intelligence (₹24,999)
    dristik_investment = 24999.0
    roi_multiple = round(annual_upside / dristik_investment, 1) if dristik_investment > 0 else 10.0

    opportunities = [
        f"AI Citation Lift: Recapture enterprise buyer queries currently cited for competitors (+{int(inp.expected_traffic_lift_pct*100)}% traffic upside)",
        f"Hero Value-Proposition & CRO Polish: Higher qualified demo conversion (+{int(inp.expected_cro_lift_pct*100)}% conversion upside)",
        f"High-Intent Comparison Pages: Capture comparison search intent before competitors"
    ]

    return RoiEstimate(
        monthly_visitors=monthly_visitors,
        avg_deal_size_inr=avg_deal_size,
        current_monthly_leads=current_monthly_leads,
        current_annual_revenue_inr=round(current_annual_revenue, 2),
        projected_annual_revenue_inr=round(projected_annual_revenue, 2),
        annual_upside_inr=round(annual_upside, 2),
        roi_multiple=roi_multiple,
        high_impact_opportunities=opportunities
    )

@router.get("/download-pack/{analysis_id}")
def download_remediation_patch_pack(analysis_id: str, user: UserIdentity = Depends(get_current_user)):
    """
    Downloads the 1-click deployable code fixes packaging:
    - schema.jsonld
    - robots.txt
    - llms.txt
    - security_headers.conf
    - geo_definitions.html
    into a single downloadable 'dristik-remediation-patches.zip'.
    """
    run = require_analysis(analysis_id, user)
    if not run.report:
        raise HTTPException(status_code=404, detail="Analysis run or report not found")

    from app.remediation.patch_pack import generate_patch_pack_zip
    from fastapi.responses import Response

    zip_bytes = generate_patch_pack_zip(
        bp=run.report.business_profile,
        website_url=run.website_url,
        commercial_evals=run.report.commercial_evaluations or []
    )

    return Response(
        content=zip_bytes,
        media_type="application/zip",
        headers={
            "Content-Disposition": "attachment; filename=dristik-remediation-patches.zip"
        }
    )

