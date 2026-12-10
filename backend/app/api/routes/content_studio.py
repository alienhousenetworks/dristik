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


class AeoQuestionHandoffRequest(BaseModel):
    question: str = Field(..., min_length=4, max_length=300)
    target_url: Optional[str] = None
    content_type: str = "faq_hub"
    auto_draft: bool = True


@router.post("/{analysis_id}/from-aeo-question")
async def handoff_aeo_question_to_studio(
    analysis_id: str,
    req: AeoQuestionHandoffRequest,
    user: UserIdentity = Depends(require_permission("patches:approve")),
):
    """Turn an unanswered AEO buyer question into a Content Studio brief + optional draft."""
    run = require_analysis(analysis_id, user)
    q = req.question.strip()
    title = q if q.endswith("?") else f"{q} — Definitive Guide"
    item = content_studio.create_item(
        analysis_id=run.analysis_id,
        org_id=run.org_id,
        title=title[:200],
        target_query=q[:200],
        target_url=req.target_url or run.website_url,
        content_type=req.content_type,
        pillar="AEO",
        created_by=user.email or user.user_id,
    )
    if req.auto_draft:
        item = content_studio.build_draft_and_schema(
            item["item_id"],
            faq_pairs=[{"question": q, "answer": f"Provide a direct, evidence-backed 40–60 word answer to '{q}' citing authoritative data on {run.website_url}."}],
        )
    return {"item": item, "source": "aeo_question_handoff"}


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


class ApproveRequest(BaseModel):
    acknowledge_fact_conflicts: bool = False
    note: str = Field("", max_length=500)


def _item_project(item: Dict, user: UserIdentity) -> Optional[Dict]:
    pid = item.get("project_id") or (item.get("brief") or {}).get("project_id")
    if not pid:
        return None
    from app.workspace.store import ProjectNotFound, get_registry

    try:
        return get_registry().get_project(user.org_id, pid)
    except ProjectNotFound:
        return None


@router.post("/items/{item_id}/approve")
async def approve_content_item(
    item_id: str,
    req: Optional[ApproveRequest] = None,
    user: UserIdentity = Depends(require_permission("patches:approve")),
):
    """Approval is refused while the draft contradicts approved brand facts, unless a person explicitly
    acknowledges the conflicts (recorded on the item). Drafts can never silently override verified facts."""
    item = _owned_item(item_id, user)
    req = req or ApproveRequest()
    project = _item_project(item, user)
    if project and item.get("draft_markdown"):
        from app.brand_vault import factcheck

        conflicts = [r for r in factcheck.check_text(user.org_id, project, item["draft_markdown"])
                     if r["status"] in ("CONTRADICTED", "OUTDATED")]
        if conflicts and not req.acknowledge_fact_conflicts:
            raise HTTPException(status_code=409, detail={
                "message": "The draft conflicts with approved brand facts. Fix the draft, or approve with "
                           "acknowledge_fact_conflicts=true and a note.", "conflicts": conflicts})
        if conflicts:
            if len(req.note.strip()) < 10:
                raise HTTPException(status_code=400, detail="Explain why the conflicts are acceptable (note, 10+ characters).")
            content_studio.record_fact_override(item_id, conflicts, user.user_id, req.note)
    return {"item": content_studio.approve_item(item_id)}


class AnalyzeDraftRequest(BaseModel):
    markdown: str = Field(..., min_length=1, max_length=200_000)
    target_query: str = Field("", max_length=256)


class ScheduleUpdateRequest(BaseModel):
    scheduled_for: Optional[str] = None
    assignee: Optional[str] = None
    status: Optional[str] = None


class RepurposeRequest(BaseModel):
    formats: Optional[List[str]] = None


@router.post("/analyze")
async def analyze_live_draft(
    req: AnalyzeDraftRequest,
    user: UserIdentity = Depends(get_current_user),
):
    """Live deterministic SEO + AI citability + fabrication-risk optimizer."""
    return content_studio.analyze_draft(req.markdown, req.target_query)


@router.patch("/items/{item_id}/schedule")
async def update_item_schedule(
    item_id: str,
    req: ScheduleUpdateRequest,
    user: UserIdentity = Depends(require_permission("patches:approve")),
):
    _owned_item(item_id, user)
    return {
        "item": content_studio.update_schedule(
            item_id,
            scheduled_for=req.scheduled_for,
            assignee=req.assignee,
            status=req.status,
        )
    }


@router.post("/items/{item_id}/repurpose")
async def repurpose_content_item(
    item_id: str,
    req: RepurposeRequest,
    user: UserIdentity = Depends(get_current_user),
):
    _owned_item(item_id, user)
    return content_studio.repurpose_item(item_id, formats=req.formats)


@router.get("/project/{project_id}/decay")
async def project_content_decay(
    project_id: str,
    period_days: int = 28,
    user: UserIdentity = Depends(get_current_user),
):
    from app.workspace.content_decay import detect_content_decay
    from app.workspace.store import get_registry

    project = get_registry().get_project(user.org_id, project_id)
    return detect_content_decay(project, period_days=period_days)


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
