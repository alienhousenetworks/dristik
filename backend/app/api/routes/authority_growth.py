"""Off-Page Authority & AI Citation Campaign API Routes."""
from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from app.authority_growth.campaign_engine import authority_campaign_engine
from app.identity.access import require_analysis
from app.identity.authorizer import Authorizer, UserIdentity
from app.identity.deps import get_current_user, require_permission

router = APIRouter(prefix="/authority-growth", tags=["Off-Page Authority & AI Citation Campaigns"])


class SeedAuthorityRequest(BaseModel):
    cited_competitor_urls: Optional[List[str]] = None


class CreateAuthorityTargetRequest(BaseModel):
    campaign_type: str = "ai_citation_gap"
    target_domain: str = Field(..., min_length=3, max_length=200)
    target_url: Optional[str] = None
    target_query: Optional[str] = None
    authority_score: Optional[float] = None


class GeneratePitchRequest(BaseModel):
    brand_name: str = Field(..., min_length=1, max_length=120)
    canonical_url: str


class UpdateAuthorityStatusRequest(BaseModel):
    status: str
    proof_url: Optional[str] = None


def _owned_target(campaign_id: str, user: UserIdentity):
    t = authority_campaign_engine.get_target(campaign_id)
    if not t or not Authorizer.can_access_org(user, t["org_id"]):
        raise HTTPException(status_code=404, detail="Authority campaign target not found")
    return t


@router.get("/{analysis_id}")
async def list_authority_targets(analysis_id: str, user: UserIdentity = Depends(get_current_user)):
    run = require_analysis(analysis_id, user)
    targets = authority_campaign_engine.list_targets(analysis_id=run.analysis_id, org_id=run.org_id)
    counts = {}
    for t in targets:
        counts[t["status"]] = counts.get(t["status"], 0) + 1
    return {"analysis_id": run.analysis_id, "summary": counts, "targets": targets}


@router.post("/{analysis_id}/seed")
async def seed_authority_targets(
    analysis_id: str,
    req: SeedAuthorityRequest,
    user: UserIdentity = Depends(require_permission("patches:approve")),
):
    run = require_analysis(analysis_id, user)
    findings = (run.report.findings if run.report else []) or []
    created = authority_campaign_engine.seed_from_audit(
        analysis_id=run.analysis_id,
        org_id=run.org_id,
        website_url=run.website_url,
        findings=findings,
        cited_competitor_urls=req.cited_competitor_urls,
        created_by=user.email or user.user_id,
    )
    return {
        "created_count": len(created),
        "targets": authority_campaign_engine.list_targets(analysis_id=run.analysis_id, org_id=run.org_id),
    }


@router.post("/{analysis_id}/targets")
async def create_authority_target(
    analysis_id: str,
    req: CreateAuthorityTargetRequest,
    user: UserIdentity = Depends(require_permission("patches:approve")),
):
    run = require_analysis(analysis_id, user)
    target = authority_campaign_engine.create_target(
        analysis_id=run.analysis_id,
        org_id=run.org_id,
        campaign_type=req.campaign_type,
        target_domain=req.target_domain,
        target_url=req.target_url,
        target_query=req.target_query,
        authority_score=req.authority_score,
        created_by=user.email or user.user_id,
    )
    return {"target": target}


@router.post("/targets/{campaign_id}/pitch")
async def generate_authority_pitch(
    campaign_id: str,
    req: GeneratePitchRequest,
    user: UserIdentity = Depends(require_permission("patches:approve")),
):
    _owned_target(campaign_id, user)
    updated = authority_campaign_engine.generate_pitch(
        campaign_id, brand_name=req.brand_name, canonical_url=req.canonical_url
    )
    return {"target": updated}


@router.post("/targets/{campaign_id}/status")
async def update_authority_status(
    campaign_id: str,
    req: UpdateAuthorityStatusRequest,
    user: UserIdentity = Depends(require_permission("patches:approve")),
):
    _owned_target(campaign_id, user)
    res = authority_campaign_engine.advance_status(
        campaign_id, status=req.status, proof_url=req.proof_url
    )
    if not res.get("success"):
        raise HTTPException(status_code=400, detail=res.get("message") or "Status update failed")
    return res


@router.get("/{analysis_id}/export.csv")
async def export_authority_csv(analysis_id: str, user: UserIdentity = Depends(get_current_user)):
    run = require_analysis(analysis_id, user)
    csv_text = authority_campaign_engine.export_csv(analysis_id=run.analysis_id, org_id=run.org_id)
    return PlainTextResponse(content=csv_text, media_type="text/csv")
