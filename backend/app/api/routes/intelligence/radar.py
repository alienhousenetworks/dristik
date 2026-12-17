"""
Dristik AI Radar & Monthly Citation Pulse API Routes
Enables subscribing domains to continuous radar, tracking 20-40 commercial buyer prompts,
detecting crawl change-logs, and streaming monthly regression alerts.
"""
from typing import Optional, List, Dict, Any
from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks
from pydantic import BaseModel, Field

from app.intelligence.monitoring.radar import radar_service, RadarSubscription, RadarDiffResult
from app.identity.authorizer import UserIdentity
from app.identity.deps import get_current_user, require_permission

router = APIRouter(prefix="/radar", tags=["Radar & Monthly Pulse"])

class CreateSubscriptionRequest(BaseModel):
    target_url: str = Field(..., description="Target website URL to monitor continuously")
    plan_id: str = Field(default="monthly_pulse", description="Plan ID (e.g. monthly_pulse, monitoring-growth)")
    saved_prompts: Optional[List[str]] = Field(default=None, description="Custom commercial buyer questions to monitor")

class TriggerPulseRequest(BaseModel):
    current_snapshot: Optional[Dict[str, Any]] = None
    new_scores: Optional[Dict[str, float]] = None

@router.post("/subscriptions", response_model=RadarSubscription)
def create_subscription(
    request: CreateSubscriptionRequest,
    user: UserIdentity = Depends(require_permission("mission:create")),
):
    """Subscribes a website domain to the Monthly Citation Pulse radar."""
    url = (request.target_url or "").strip()
    if not url:
        raise HTTPException(status_code=400, detail="Target website URL is required.")
    
    sub = radar_service.create_subscription(
        target_url=url,
        org_id=user.org_id,
        plan_id=request.plan_id,
        saved_prompts=request.saved_prompts,
    )
    return sub

@router.get("/subscriptions", response_model=List[RadarSubscription])
def list_subscriptions(
    user: UserIdentity = Depends(get_current_user),
):
    """Lists all active radar subscriptions for the current user's organization."""
    return radar_service.list_subscriptions(org_id=user.org_id)

@router.get("/subscriptions/{subscription_id}", response_model=RadarSubscription)
def get_subscription(
    subscription_id: str,
    user: UserIdentity = Depends(get_current_user),
):
    """Gets details and tracking history for a specific radar subscription."""
    sub = radar_service.get_subscription(subscription_id)
    if not sub or sub.org_id != user.org_id:
        raise HTTPException(status_code=404, detail="Radar subscription not found.")
    return sub

def _norm_domain(value: Optional[str]) -> str:
    raw = (value or "").strip().lower()
    if "://" in raw:
        raw = raw.split("://", 1)[1]
    raw = raw.split("/", 1)[0].split(":", 1)[0]
    return raw[4:] if raw.startswith("www.") else raw


def _hydrate_from_latest_audit(org_id: str, domain: str) -> tuple[Optional[Dict[str, Any]], Optional[Dict[str, float]]]:
    """Hydrate current_snapshot and new_scores from the org's latest completed audit for domain."""
    from app.core.orchestrator import orchestrator

    target = _norm_domain(domain)
    runs = orchestrator.repository.list_runs(org_id=org_id, limit=50)
    matched = None
    for run in runs:
        status = str(getattr(run, "status", "")).lower()
        if status not in ("completed", "complete", "done", "succeeded"):
            continue
        run_domain = _norm_domain(getattr(run, "domain", None) or getattr(run, "target_url", None))
        if run_domain == target:
            matched = run
            break
    if not matched:
        return None, None

    analysis_id = getattr(matched, "analysis_id", None) or getattr(matched, "run_id", None)
    full = orchestrator.repository.get_run(analysis_id) if analysis_id and hasattr(orchestrator.repository, "get_run") else matched
    report = getattr(full, "report", None) or getattr(full, "result", None) or {}
    if hasattr(report, "model_dump"):
        report = report.model_dump()
    if not isinstance(report, dict):
        report = {}

    hs = report.get("honest_scores") or {}
    scores: Dict[str, float] = {}
    for dest, src in [
        ("ai_citation", hs.get("live_ai_citation_score") or hs.get("ai_readiness_score")),
        ("human", hs.get("human_score")),
        ("google", hs.get("google_score")),
    ]:
        if isinstance(src, (int, float)):
            scores[dest] = float(src)
    if not scores:
        overall = getattr(matched, "overall_score", None) or report.get("overall_score")
        if isinstance(overall, (int, float)):
            scores["human"] = float(overall)

    crawl = report.get("crawl_summary") or report.get("site_snapshot") or {}
    if not isinstance(crawl, dict):
        crawl = {}
    snapshot: Dict[str, Any] = {
        "analysis_id": analysis_id,
        "title": crawl.get("title") or report.get("title"),
        "h1": crawl.get("h1") or report.get("h1"),
        "meta_description": crawl.get("meta_description"),
        "canonical": crawl.get("canonical"),
        "has_schema": bool(crawl.get("has_schema") or crawl.get("schema")),
        "status_code": crawl.get("status_code", 200),
    }
    return snapshot, (scores or None)


@router.post("/subscriptions/{subscription_id}/pulse", response_model=RadarDiffResult)
def run_pulse_check(
    subscription_id: str,
    payload: TriggerPulseRequest,
    user: UserIdentity = Depends(require_permission("mission:create")),
):
    """
    Executes an autonomous pulse check, comparing current DOM snapshot and buyer prompt citability
    against the previous run, returning the change-log diff and regression alerts.
    """
    sub = radar_service.get_subscription(subscription_id)
    if not sub or sub.org_id != user.org_id:
        raise HTTPException(status_code=404, detail="Radar subscription not found.")

    current_snapshot = payload.current_snapshot
    new_scores = payload.new_scores
    if current_snapshot is None and new_scores is None:
        current_snapshot, new_scores = _hydrate_from_latest_audit(user.org_id, sub.domain)

    try:
        diff = radar_service.run_pulse_check(
            subscription_id=subscription_id,
            current_snapshot=current_snapshot,
            new_scores=new_scores,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return diff

@router.get("/subscriptions/{subscription_id}/latest-diff")
def get_latest_diff(
    subscription_id: str,
    user: UserIdentity = Depends(get_current_user),
):
    """Returns the latest monthly crawl change-log diff and executive delta digest."""
    sub = radar_service.get_subscription(subscription_id)
    if not sub or sub.org_id != user.org_id:
        raise HTTPException(status_code=404, detail="Radar subscription not found.")
    
    if not sub.history:
        return {
            "subscription_id": subscription_id,
            "status": "no_baseline",
            "dom_changes": [],
            "regression_alerts": [],
            "drift_findings": [],
        }
    try:
        return sub.history[-1]
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
