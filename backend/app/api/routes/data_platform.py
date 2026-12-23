"""Platform: AI usage and cost, executions, evidence, data health, entities.

The organisation always comes from the authenticated principal. Reading needs audit:read; changing budgets or
controlling executions needs org:manage (cancel/retry also allowed with audit:create for the caller's own org work).
"""
from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.data_platform import ai_ledger, classification, entities, evidence, executions, integrity
from app.identity.authorization import UserIdentity
from app.identity.deps import require_permission

router = APIRouter(prefix="/platform", tags=["platform"])
_read = require_permission("audit:read")
_operate = require_permission("audit:create")
_admin = require_permission("org:manage")


def _actor(user: UserIdentity) -> str:
    return getattr(user, "email", None) or getattr(user, "user_id", None) or "user"


# ------------------------------------------------------------------------------ AI usage and cost
@router.get("/capabilities")
def capabilities(user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    """Computed capability status for this organisation (dependency checks + last real execution)."""
    from app.data_platform import capability_status

    return capability_status.compute(user.org_id)


@router.get("/ai-usage")
def ai_usage(days: int = Query(30, ge=1, le=365), project_id: Optional[str] = None, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    return {**ai_ledger.summary(user.org_id, days, project_id), "budgets": ai_ledger.budget_status(user.org_id)}


@router.get("/ai-usage/unit-costs")
def ai_unit_costs(days: int = Query(30, ge=1, le=365), all_orgs: bool = False, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    """Real cost per check, per audit and per project-month from the ledger. Staff may ask across every organisation."""
    from app.data_platform import unit_costs
    from app.identity.authorizer import Authorizer

    if all_orgs and not Authorizer.is_system(user):
        raise HTTPException(status_code=403, detail="Only platform staff can see costs across organisations.")
    return unit_costs.report(None if all_orgs else user.org_id, days)


@router.get("/ai-usage/calls")
def ai_calls(feature: Optional[str] = None, execution_id: Optional[str] = None, limit: int = Query(200, ge=1, le=1000),
             user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    return {"calls": ai_ledger.calls(user.org_id, feature=feature, execution_id=execution_id, limit=limit)}


class BudgetBody(BaseModel):
    scope: str = Field(..., pattern="^(ai|jobs)$")
    feature: str = "*"
    period: str = "month"
    enforcement: str = "block"
    warn_at_pct: int = 80
    limit_usd: Optional[float] = None
    limit_calls: Optional[int] = None
    limit_jobs: Optional[int] = None
    max_concurrent: Optional[int] = None


@router.get("/budgets")
def budgets(user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    return {"budgets": ai_ledger.budget_status(user.org_id), "features": ai_ledger.FEATURES,
            "job_features": sorted(set(executions.JOB_FEATURES.values()))}


@router.put("/budgets")
def put_budget(body: BudgetBody, user: UserIdentity = Depends(_admin)) -> Dict[str, Any]:
    try:
        return {"budget": executions.set_budget(user.org_id, _actor(user), **body.model_dump())}
    except executions.ExecutionError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.delete("/budgets/{budget_id}")
def del_budget(budget_id: str, user: UserIdentity = Depends(_admin)) -> Dict[str, Any]:
    try:
        executions.delete_budget(user.org_id, _actor(user), budget_id)
    except executions.ExecutionError as exc:
        raise HTTPException(404, str(exc)) from exc
    return {"deleted": True}


# ------------------------------------------------------------------------------ executions
@router.get("/executions")
def list_executions(days: int = Query(7, ge=1, le=90), source: Optional[str] = None, status: Optional[str] = None,
                    feature: Optional[str] = None, limit: int = Query(200, ge=1, le=1000), user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    if source and source not in executions.SOURCES:
        raise HTTPException(422, "Unknown source.")
    return executions.list_executions(user.org_id, days=days, source=source, status=status, feature=feature, limit=limit)


@router.get("/executions/{source}/{eid}")
def get_execution(source: str, eid: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    try:
        return executions.get_execution(user.org_id, source, eid)
    except executions.ExecutionError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.post("/executions/{source}/{eid}/cancel")
def cancel_execution(source: str, eid: str, user: UserIdentity = Depends(_operate)) -> Dict[str, Any]:
    try:
        return executions.cancel(user.org_id, source, eid, _actor(user), user)
    except executions.ExecutionError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/executions/{source}/{eid}/retry")
def retry_execution(source: str, eid: str, user: UserIdentity = Depends(_operate)) -> Dict[str, Any]:
    try:
        return executions.retry(user.org_id, source, eid, _actor(user))
    except executions.ExecutionError as exc:
        raise HTTPException(409, str(exc)) from exc


# ------------------------------------------------------------------------------ evidence
@router.get("/evidence/classes")
def evidence_classes(_: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    return {"classes": [{"key": k, "description": classification.DESCRIPTIONS[k], "presentable_as_measurement": classification.is_measurement(k)}
                        for k in classification.CLASSES], "kinds": sorted(evidence.RESOLVERS)}


@router.get("/evidence/{kind}")
def evidence_recent(kind: str, limit: int = Query(25, ge=1, le=200), user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    if kind not in evidence.RESOLVERS:
        raise HTTPException(404, "Unknown evidence kind.")
    return {"kind": kind, "items": evidence.recent(user.org_id, kind, limit)}


@router.get("/evidence/{kind}/trace")
def evidence_trace(kind: str, id: str = Query(..., min_length=1, max_length=4000), chain: bool = False,
                   user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    try:
        if chain:
            return {"chain": evidence.chain(user.org_id, kind, id)}
        return evidence.trace(user.org_id, kind, id)
    except evidence.NotFound as exc:
        raise HTTPException(404, str(exc)) from exc


# ------------------------------------------------------------------------------ data health and entities
@router.get("/data-health")
def data_health(user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    return {"latest": integrity.latest(user.org_id), "history": integrity.history(user.org_id)}


@router.post("/data-health/run")
def data_health_run(user: UserIdentity = Depends(_operate)) -> Dict[str, Any]:
    return integrity.run(user.org_id, trigger="manual")


@router.get("/canonical-url")
def canonical(url: str = Query(..., min_length=1, max_length=4000), _: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    return integrity.canonical_url(url)


@router.get("/entities")
def entity_overview(user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    return {"entities": entities.overview(user.org_id)}
