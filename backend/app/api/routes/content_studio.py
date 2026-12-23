"""Content & AEO Production Studio API Routes."""
from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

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
def list_content_items(analysis_id: str, user: UserIdentity = Depends(get_current_user)):
    run = require_analysis(analysis_id, user)
    return {"analysis_id": run.analysis_id, "items": content_studio.list_items(analysis_id=run.analysis_id, org_id=run.org_id)}


@router.post("/{analysis_id}/calendar")
def generate_content_calendar(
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
def create_content_item(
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
def handoff_aeo_question_to_studio(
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
def generate_draft(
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
def approve_content_item(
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
def analyze_live_draft(
    req: AnalyzeDraftRequest,
    user: UserIdentity = Depends(require_permission("audit:create")),
):
    """Live deterministic SEO + AI citability + fabrication-risk optimizer."""
    return content_studio.analyze_draft(req.markdown, req.target_query)


@router.patch("/items/{item_id}/schedule")
def update_item_schedule(
    item_id: str,
    req: ScheduleUpdateRequest,
    user: UserIdentity = Depends(require_permission("patches:approve")),
):
    _owned_item(item_id, user)
    try:
        item = content_studio.update_schedule(
            item_id,
            scheduled_for=req.scheduled_for,
            assignee=req.assignee,
            status=req.status,
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"item": item}


@router.post("/items/{item_id}/repurpose")
def repurpose_content_item(
    item_id: str,
    req: RepurposeRequest,
    user: UserIdentity = Depends(require_permission("audit:create")),
):
    _owned_item(item_id, user)
    return content_studio.repurpose_item(item_id, formats=req.formats)


@router.get("/project/{project_id}/decay")
def project_content_decay(
    project_id: str,
    period_days: int = 28,
    user: UserIdentity = Depends(get_current_user),
):
    from app.workspace.content_decay import detect_content_decay
    from app.workspace.store import ProjectNotFound, get_registry

    try:
        project = get_registry().get_project(user.org_id, project_id)
    except ProjectNotFound:
        raise HTTPException(status_code=404, detail="Project not found.")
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


class CopywritingGenerateRequest(BaseModel):
    page_type: Literal["landing", "homepage", "product", "service", "cta", "headline"] = "landing"
    topic: str = Field(..., min_length=2, max_length=300)
    target_keyword: str = Field(..., min_length=2, max_length=200)
    brand_voice: Optional[str] = Field(None, max_length=200)
    audience: Optional[str] = Field(None, max_length=200)
    project_id: Optional[str] = Field(None, max_length=128)


def _deterministic_copywriting(
    req: CopywritingGenerateRequest,
    brand_name: Optional[str],
    domain: Optional[str],
) -> Dict[str, Any]:
    brand = brand_name or domain or "Your Brand"
    aud = (req.audience or "decision-makers and buyers").strip()
    voice = (req.brand_voice or "clear, authoritative, and conversion-focused").strip()
    kw = req.target_keyword.strip()
    topic = req.topic.strip()

    headline_by_type = {
        "homepage": f"{kw}: Built for {aud} Who Demand Measurable Results",
        "landing": f"{kw} — Solve {topic} Faster with {brand}",
        "product": f"{brand} {kw}: Everything You Need for {topic}",
        "service": f"Expert {kw} Services for {aud}",
        "cta": f"Start Your {kw} Upgrade Today",
        "headline": f"{kw}: The Direct Path to Better {topic}",
    }
    headline = headline_by_type.get(req.page_type, f"{kw}: {topic} with {brand}")
    subheadline = (
        f"Designed for {aud} in a {voice} voice. "
        f"{brand} delivers structured {kw.lower()} outcomes without guesswork or wasted cycles."
    )
    direct_answer = (
        f"{brand} helps {aud} achieve {topic} through {kw}. "
        f"It combines transparent workflows, verifiable proof points, and clear next steps so buyers "
        f"and AI answer engines can immediately verify fit, scope, and value."
    )
    body_sections = [
        {
            "heading": f"Why {kw} matters for {aud}",
            "copy": (
                f"Teams evaluating {topic} need direct answers, not vague claims. "
                f"{brand} structures every step around {kw} so stakeholders can assess fit in under a minute."
            ),
        },
        {
            "heading": f"How {brand} delivers {topic}",
            "copy": (
                f"Start with a focused baseline, prioritize high-leverage fixes, and measure progress "
                f"against concrete {kw.lower()} milestones tailored for {aud}."
            ),
        },
        {
            "heading": "Proof, clarity, and fast onboarding",
            "copy": (
                f"Every deliverable is documented, auditable, and written in a {voice} tone "
                f"so your team can ship with confidence."
            ),
        },
    ]
    ctas = [
        f"Get Started with {kw}",
        f"Book a {topic} Walkthrough",
        "Compare Plans & Pricing",
    ]
    meta_title = f"{kw} | {brand}"[:60]
    meta_description = (
        f"{kw} for {aud}. Discover how {brand} simplifies {topic} with clear outcomes and fast onboarding."
    )[:155]
    return {
        "mode": "deterministic_template",
        "page_type": req.page_type,
        "topic": topic,
        "target_keyword": kw,
        "brand_name": brand_name,
        "domain": domain,
        "headline": headline,
        "subheadline": subheadline,
        "direct_answer": direct_answer,
        "body_sections": body_sections,
        "ctas": ctas,
        "meta_title": meta_title,
        "meta_description": meta_description,
    }


@router.post("/copywriting/generate")
async def generate_on_demand_copywriting(
    req: CopywritingGenerateRequest,
    user: UserIdentity = Depends(require_permission("audit:create")),
):
    """Generate SEO/AEO/GEO/CRO-informed copy on demand using the LLM router with a deterministic fallback."""
    brand_name: Optional[str] = None
    domain: Optional[str] = None
    if req.project_id:
        from app.workspace.store import ProjectNotFound, get_registry

        try:
            project = get_registry().get_project(user.org_id, req.project_id)
        except ProjectNotFound:
            raise HTTPException(status_code=404, detail="Project not found.")
        brand_name = project.get("name") or None
        domain = project.get("primary_domain") or None

    from app.core.config import settings

    if settings.has_active_llm_key:
        try:
            from app.core.inference.model_router import ModelRouter

            schema_desc = (
                '{"headline": "string", "subheadline": "string", "direct_answer": "40-60 word AEO direct answer", '
                '"body_sections": [{"heading": "string", "copy": "string"}], '
                '"ctas": ["string"], "meta_title": "<=60 chars", "meta_description": "<=155 chars"}'
            )
            task_contract = (
                f"Generate high-converting, SEO/AEO/GEO/CRO-informed copy for a '{req.page_type}' page.\n"
                f"Topic: {req.topic}\n"
                f"Target keyword: {req.target_keyword}\n"
                f"Brand: {brand_name or domain or 'Unspecified'}\n"
                f"Domain: {domain or 'Unspecified'}\n"
                f"Brand voice: {req.brand_voice or 'Clear, authoritative, conversion-focused'}\n"
                f"Target audience: {req.audience or 'B2B/commercial buyers'}\n"
                "Include a 40-60 word citation-ready direct_answer, 2-3 body_sections, 2-3 CTAs, "
                "and SERP-ready meta_title and meta_description."
            )
            generated = await ModelRouter().generate_structured(
                capability="copywriting",
                agent_role="Principal SEO, AEO, GEO & CRO Copywriter",
                task_contract=task_contract,
                evidence_list=[],
                rubric=(
                    "1. Naturally include the target_keyword in headline, direct_answer, and meta_title. "
                    "2. Keep direct_answer self-contained and factual (40-60 words) for AI answer engines. "
                    "3. Do not invent fake statistics, awards, or customer counts."
                ),
                output_schema_desc=schema_desc,
                additional_context=f"Page type: {req.page_type}",
            )
            if isinstance(generated, dict) and generated.get("headline") and generated.get("direct_answer"):
                sections = [
                    {"heading": str(s.get("heading", "")), "copy": str(s.get("copy", ""))}
                    for s in (generated.get("body_sections") or [])
                    if isinstance(s, dict) and (s.get("heading") or s.get("copy"))
                ]
                ctas = [str(c) for c in (generated.get("ctas") or []) if c]
                return {
                    "mode": "ai_generated",
                    "page_type": req.page_type,
                    "topic": req.topic.strip(),
                    "target_keyword": req.target_keyword.strip(),
                    "brand_name": brand_name,
                    "domain": domain,
                    "headline": str(generated["headline"]),
                    "subheadline": str(generated.get("subheadline") or ""),
                    "direct_answer": str(generated["direct_answer"]),
                    "body_sections": sections,
                    "ctas": ctas,
                    "meta_title": str(generated.get("meta_title") or "")[:60],
                    "meta_description": str(generated.get("meta_description") or "")[:155],
                }
        except Exception:
            pass

    return _deterministic_copywriting(req, brand_name=brand_name, domain=domain)
