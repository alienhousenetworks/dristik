"""CRO Experimentation Orchestrator API Routes."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.cro.experiment_orchestrator import cro_experiment_orchestrator
from app.identity.access import require_analysis
from app.identity.authorizer import Authorizer, UserIdentity
from app.identity.deps import get_current_user, require_permission

router = APIRouter(prefix="/cro-experiments", tags=["CRO Experimentation"])


class CreateCROExperimentRequest(BaseModel):
    name: str = Field(..., min_length=3, max_length=160)
    hypothesis: str = Field(..., min_length=10, max_length=600)
    target_url: str
    primary_metric: str = "conversion_rate"
    baseline_cr: float = Field(default=0.03, gt=0.0, lt=1.0)
    relative_mde: float = Field(default=0.15, gt=0.01, lt=5.0)
    variant_patch_snippet: Optional[str] = None
    # The markup the variant replaces; without it the rollout inserts the variant instead of swapping it in.
    control_snippet: Optional[str] = Field(default=None, max_length=20000)


class LaunchCROExperimentRequest(BaseModel):
    provider: str = Field(..., description="growthbook | posthog")
    api_key: Optional[str] = None
    project_id: Optional[str] = None
    api_host: Optional[str] = None


class EvaluateReadoutRequest(BaseModel):
    control_visitors: int = Field(..., ge=1)
    control_conversions: int = Field(..., ge=0)
    variant_visitors: int = Field(..., ge=1)
    variant_conversions: int = Field(..., ge=0)


def _owned_exp(exp_id: str, user: UserIdentity):
    exp = cro_experiment_orchestrator.get_experiment(exp_id)
    if not exp or not Authorizer.can_access_org(user, exp["org_id"]):
        raise HTTPException(status_code=404, detail="Experiment not found")
    return exp


@router.get("/{analysis_id}")
def list_cro_experiments(analysis_id: str, user: UserIdentity = Depends(get_current_user)):
    run = require_analysis(analysis_id, user)
    return {
        "analysis_id": run.analysis_id,
        "experiments": cro_experiment_orchestrator.list_experiments(analysis_id=run.analysis_id, org_id=run.org_id),
    }


@router.post("/{analysis_id}")
def create_cro_experiment(
    analysis_id: str,
    req: CreateCROExperimentRequest,
    user: UserIdentity = Depends(require_permission("patches:approve")),
):
    run = require_analysis(analysis_id, user)
    exp = cro_experiment_orchestrator.create_experiment(
        analysis_id=run.analysis_id,
        org_id=run.org_id,
        name=req.name,
        hypothesis=req.hypothesis,
        target_url=req.target_url,
        primary_metric=req.primary_metric,
        baseline_cr=req.baseline_cr,
        relative_mde=req.relative_mde,
        variant_patch_snippet=req.variant_patch_snippet,
        control_snippet=req.control_snippet,
        created_by=user.email or user.user_id,
    )
    return {"experiment": exp}


@router.post("/{exp_id}/launch")
def launch_cro_experiment(
    exp_id: str,
    req: LaunchCROExperimentRequest,
    user: UserIdentity = Depends(require_permission("patches:approve")),
):
    _owned_exp(exp_id, user)
    res = cro_experiment_orchestrator.launch_experiment(
        exp_id,
        provider=req.provider,
        api_key=req.api_key,
        project_id=req.project_id,
        api_host=req.api_host,
    )
    if not res.get("success"):
        raise HTTPException(status_code=400, detail=res.get("message") or "Experiment launch failed")
    return res


@router.post("/{exp_id}/evaluate")
def evaluate_cro_experiment(
    exp_id: str,
    req: EvaluateReadoutRequest,
    user: UserIdentity = Depends(require_permission("patches:approve")),
):
    """Readout from numbers typed in by a user. Stored with evidence class USER_REPORTED."""
    _owned_exp(exp_id, user)
    try:
        updated = cro_experiment_orchestrator.evaluate_readout(
            exp_id,
            control_visitors=req.control_visitors,
            control_conversions=req.control_conversions,
            variant_visitors=req.variant_visitors,
            variant_conversions=req.variant_conversions,
            source="manual_entry",
            evaluated_by=user.email or user.user_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"experiment": updated}


@router.post("/{exp_id}/measure")
def measure_cro_experiment(
    exp_id: str,
    user: UserIdentity = Depends(require_permission("patches:approve")),
):
    """Readout measured from first-party ``experiment_exposure`` and conversion events."""
    from app.cro import guardrails as guardrail_metrics
    from app.cro.first_party_readout import measure

    exp = _owned_exp(exp_id, user)
    counts = measure(exp["org_id"], exp_id)
    if not counts["has_data"]:
        return {"status": "NOT_MEASURED", "counts": counts,
                "reason": "No exposures recorded for both arms yet. Send DristikSDK.track('experiment_exposure', "
                          f"{{metadata: {{experiment_id: '{exp_id}', variant: 'control' | 'variant'}}}}) when a "
                          "visitor sees the test.", "experiment": exp}
    updated = cro_experiment_orchestrator.evaluate_readout(
        exp_id,
        control_visitors=counts["control"]["visitors"], control_conversions=counts["control"]["conversions"],
        variant_visitors=counts["variant"]["visitors"], variant_conversions=counts["variant"]["conversions"],
        source="first_party_sdk", evaluated_by=user.email or user.user_id,
        source_detail={"excluded_both_arms": counts["excluded_both_arms"], "last_exposure_at": counts["last_exposure_at"]},
        guardrails=guardrail_metrics.compute(exp["org_id"], exp_id),
    )
    return {"status": "MEASURED", "counts": counts, "experiment": updated}


class PromoteRequest(BaseModel):
    rollback_plan: str = Field("", max_length=2000)
    guardrail_breached: bool = False
    acknowledge_manual_readout: bool = False
    acknowledge_unmeasured_guardrails: bool = False


@router.post("/{exp_id}/promote")
def promote_cro_winner(
    exp_id: str,
    req: Optional[PromoteRequest] = None,
    user: UserIdentity = Depends(require_permission("patches:approve")),
):
    _owned_exp(exp_id, user)
    req = req or PromoteRequest()
    res = cro_experiment_orchestrator.promote_winner_to_patch(
        exp_id,
        approver_email=user.email or user.user_id,
        rollback_plan=req.rollback_plan,
        guardrail_breached=req.guardrail_breached,
        acknowledge_manual_readout=req.acknowledge_manual_readout,
        acknowledge_unmeasured_guardrails=req.acknowledge_unmeasured_guardrails,
    )
    if not res.get("success"):
        raise HTTPException(status_code=409, detail={"code": res.get("code"), "message": res.get("message")})
    return res
