"""Content & AEO Production Studio API Routes."""
from __future__ import annotations

from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.connectors.store import connector_store
from app.content_studio.pipeline import content_studio
from app.identity.access import require_analysis
from app.identity.authorizer import Authorizer, UserIdentity
from app.identity.deps import get_current_user, require_permission

router = APIRouter(prefix="/content-studio", tags=["Content & AEO Production Studio"])


class CreateContentItemRequest(BaseModel):
    title: str = Field(..., min_length=3, max_length=200)
    target_query: str = Field(..., min_length=2, max_length=200)
    target_url: Optional[str] = None
    content_type: str = "article"
    pillar: str = "AEO"


class DraftRequest(BaseModel):
    custom_markdown: Optional[str] = None
    faq_pairs: Optional[List[Dict[str, str]]] = None


class PublishContentRequest(BaseModel):
    integration_id: str
    indexnow_key: Optional[str] = None


def _owned_item(item_id: str, user: UserIdentity) -> Dict:
    item = content_studio.get_item(item_id)
    if not item or not Authorizer.can_access_org(user, item["org_id"]):
        raise HTTPException(status_code=404, detail="Content item not found")
    return item


@router.get("/{analysis_id}")
async def list_content_items(analysis_id: str, user: UserIdentity = Depends(get_current_user)):
    run = require_analysis(analysis_id, user)
    return {"analysis_id": run.analysis_id, "items": content_studio.list_items(analysis_id=run.analysis_id, org_id=run.org_id)}


@router.post("/{analysis_id}/calendar")
async def generate_content_calendar(
    analysis_id: str,
    user: UserIdentity = Depends(require_permission("patches:approve")),
):
    run = require_analysis(analysis_id, user)
    findings = (run.report.findings if run.report else []) or []
    created = content_studio.generate_calendar_from_findings(
        analysis_id=run.analysis_id,
        org_id=run.org_id,
        website_url=run.website_url,
        findings=findings,
        created_by=user.email or user.user_id,
    )
    return {"created_count": len(created), "items": content_studio.list_items(analysis_id=run.analysis_id, org_id=run.org_id)}


@router.post("/{analysis_id}/items")
async def create_content_item(
    analysis_id: str,
    req: CreateContentItemRequest,
    user: UserIdentity = Depends(require_permission("patches:approve")),
):
    run = require_analysis(analysis_id, user)
    item = content_studio.create_item(
        analysis_id=run.analysis_id,
        org_id=run.org_id,
        title=req.title,
        target_query=req.target_query,
        target_url=req.target_url,
        content_type=req.content_type,
        pillar=req.pillar,
        created_by=user.email or user.user_id,
    )
    return {"item": item}


@router.post("/items/{item_id}/draft")
async def generate_draft(
    item_id: str,
    req: DraftRequest,
    user: UserIdentity = Depends(require_permission("patches:approve")),
):
    _owned_item(item_id, user)
    updated = content_studio.build_draft_and_schema(
        item_id,
        custom_markdown=req.custom_markdown,
        faq_pairs=req.faq_pairs,
    )
    return {"item": updated}


@router.post("/items/{item_id}/approve")
async def approve_content_item(
    item_id: str,
    user: UserIdentity = Depends(require_permission("patches:approve")),
):
    _owned_item(item_id, user)
    return {"item": content_studio.approve_item(item_id)}


@router.post("/items/{item_id}/publish")
async def publish_content_item(
    item_id: str,
    req: PublishContentRequest,
    user: UserIdentity = Depends(require_permission("patches:export_pr")),
):
    item = _owned_item(item_id, user)
    integ = connector_store.get_integration(req.integration_id)
    if not integ or not Authorizer.can_access_org(user, integ.org_id):
        raise HTTPException(status_code=404, detail="Integration not found")
    connector = connector_store.get_connector(req.integration_id)
    if not connector:
        raise HTTPException(status_code=404, detail="Integration not found")

    result = await content_studio.publish_item(
        item_id=item_id,
        connector=connector,
        org_id=item["org_id"],
        indexnow_key=req.indexnow_key,
    )
    if not result.get("success"):
        if result.get("code") == "INSUFFICIENT_EXECUTION_CREDITS":
            raise HTTPException(status_code=402, detail=result)
        if result.get("code") == "NOT_APPROVED":
            raise HTTPException(status_code=403, detail=result["message"])
    return result
