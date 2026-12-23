"""
Dristik AI Radar & Monthly Citation Pulse API Routes
Enables subscribing domains to continuous radar, tracking 20-40 commercial buyer prompts,
detecting crawl change-logs, and streaming monthly regression alerts.
"""
import json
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
    """Snapshot and scores measured by the org's latest completed audit of this domain; only values the audit has."""
    from app.orchestration.orchestrator import orchestrator

    target = _norm_domain(domain)
    repo = orchestrator.repository
    matched = next((row for row in repo.list_run_summaries(org_id=org_id, limit=50)
                    if str(row.get("status") or "").lower() in ("completed", "complete", "done", "succeeded")
                    and _norm_domain(row.get("domain") or row.get("website_url")) == target), None)
    if not matched:
        return None, None

    analysis_id = matched["analysis_id"]
    row = repo.get_run(analysis_id, org_id=org_id) or {}
    try:
        report = json.loads(row.get("raw_report_json") or "{}")
    except (TypeError, ValueError):
        report = {}
    if not isinstance(report, dict):
        report = {}

    honest = report.get("honest_scores") or {}
    scores: Dict[str, float] = {}
    # "ai_citation" is shown as "AI Citation Readiness"; live citations are a different measure and must not be mixed in.
    for dest, src in (("ai_citation", "ai_readiness_score"), ("human", "human_score"), ("google", "google_score")):
        if isinstance(honest.get(src), (int, float)):
            scores[dest] = float(honest[src])

    snapshot: Dict[str, Any] = {"analysis_id": analysis_id}
    home = next((p for p in report.get("page_reports") or [] if isinstance(p, dict) and p.get("is_homepage")), None)
    if home:
        seo = home.get("seo") or {}
        found = {"title": home.get("title"), "h1": (home.get("h1_tags") or [None])[0],
                 "status_code": home.get("status_code"),
                 "has_schema": {"present": True, "absent": False}.get(seo.get("schema_status"))}
        snapshot.update({k: v for k, v in found.items() if v is not None})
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
        if current_snapshot is not None:
            # What this audit did not measure stays as last seen, so it is not reported as removed or changed.
            current_snapshot = {**(sub.last_snapshot or {}), **current_snapshot}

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
