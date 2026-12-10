"""AI Readiness Grader and Citation Readiness Engine API, under ``/projects/{project_id}/readiness``.

Reading needs audit:read. Grading, bulk runs, drafts, assessments, comparisons, model training and queue
changes need audit:create. Every response that carries a score says which kind it is: readiness (deterministic),
citation likelihood (validated model only) or actual citation (observed).
"""
from __future__ import annotations

import csv
import io
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import PlainTextResponse, Response
from pydantic import BaseModel, Field

from app.identity.authorizer import UserIdentity
from app.identity.deps import require_permission
from app.readiness import citation as cit, grader, model as mdl, service, store

router = APIRouter(prefix="/projects", tags=["AI Readiness"])
S = "/{project_id}/readiness"
_read = require_permission("audit:read")
_write = require_permission("audit:create")


def _project(user: UserIdentity, project_id: str) -> Dict[str, Any]:
    from app.workspace.store import ProjectNotFound, get_registry

    try:
        return get_registry().get_project(user.org_id, project_id)
    except ProjectNotFound:
        raise HTTPException(status_code=404, detail="Project not found.")


def _actor(user: UserIdentity) -> str:
    return getattr(user, "user_id", None) or getattr(user, "email", None) or "user"


def _map(exc: Exception) -> HTTPException:
    if isinstance(exc, KeyError):
        return HTTPException(status_code=404, detail="Not found.")
    if isinstance(exc, service.Conflict):
        return HTTPException(status_code=409, detail=str(exc))
    return HTTPException(status_code=400, detail=str(exc))


def _err(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except (KeyError, ValueError, service.Conflict) as exc:
        raise _map(exc)


async def _aerr(coro):
    try:
        return await coro
    except (KeyError, ValueError, service.Conflict) as exc:
        raise _map(exc)


def _grade_out(g: Dict[str, Any]) -> Dict[str, Any]:
    return {k: v for k, v in g.items() if k != "doc"}


# ------------------------------------------------------------------------------ meta and overview
@router.get(S + "/meta")
def meta(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return {"dimensions": grader.DIMENSIONS, "factors": cit.FACTORS, "scoring_version": grader.SCORING_VERSION,
            "citation_version": cit.CITATION_VERSION, "model_version": mdl.MODEL_VERSION, "concepts": service.CONCEPTS,
            "queue_statuses": store.QUEUE_STATUSES, "requirements": mdl.REQUIREMENTS, "acceptance": mdl.ACCEPTANCE,
            "max_bulk": service.MAX_BULK}


@router.get(S + "/overview")
def overview(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    return service.overview(user.org_id, _project(user, project_id))


# ------------------------------------------------------------------------------ grading
class GradeIn(BaseModel):
    url: str = Field(..., max_length=2000)


@router.post(S + "/grade")
async def grade_url(project_id: str, body: GradeIn, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    p = _project(user, project_id)
    return _grade_out(await _aerr(service.grade_live(user.org_id, p, body.url, _actor(user))))


@router.get(S + "/grades")
def list_grades(project_id: str, url: Optional[str] = None, source: Optional[str] = None, owner: Optional[str] = "own",
                limit: int = Query(100, ge=1, le=500), user: UserIdentity = Depends(_read)) -> List[Dict[str, Any]]:
    _project(user, project_id)
    from app.agent_pages.service import url_key

    k = None
    if url:
        try:
            k = url_key(service._norm_url(url)).split("?")[0]
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
    return store.grades(user.org_id, project_id, url_key=k, source=source, owner=owner or None, limit=limit)


@router.get(S + "/pages")
def latest_pages(project_id: str, owner: str = "own", limit: int = Query(1000, ge=1, le=2000),
                 user: UserIdentity = Depends(_read)) -> List[Dict[str, Any]]:
    _project(user, project_id)
    return store.latest_per_url(user.org_id, project_id, owner=owner, limit=limit)


@router.get(S + "/grades/{grade_id}")
def get_grade(project_id: str, grade_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return _grade_out(_err(store.get_grade, user.org_id, project_id, grade_id))


@router.get(S + "/grades/{grade_id}/evidence")
def grade_evidence(project_id: str, grade_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return _err(service.evidence, user.org_id, project_id, grade_id)


@router.get(S + "/grades/{grade_id}/source")
def grade_source(project_id: str, grade_id: str, user: UserIdentity = Depends(_read)) -> Response:
    _project(user, project_id)
    html = _err(service.source_html, user.org_id, project_id, grade_id)
    return PlainTextResponse(html, headers={"X-Content-Type-Options": "nosniff", "Content-Security-Policy": "sandbox",
                                            "Content-Disposition": f'inline; filename="{grade_id}.html.txt"'})


@router.post(S + "/grades/{grade_id}/reproduce")
def reproduce(project_id: str, grade_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return _err(service.reproduce, user.org_id, project_id, grade_id)


# ------------------------------------------------------------------------------ bulk
class BulkIn(BaseModel):
    source: str = "crawl"
    urls: Optional[List[str]] = Field(None, max_length=500)
    limit: int = Field(200, ge=1, le=500)
    wait: bool = False


@router.post(S + "/bulk")
async def start_bulk(project_id: str, body: BulkIn, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    p = _project(user, project_id)
    return await _aerr(service.start_bulk(user.org_id, p, _actor(user), source=body.source, urls=body.urls,
                                          limit=body.limit, wait=body.wait))


@router.get(S + "/bulk")
def list_bulk(project_id: str, user: UserIdentity = Depends(_read)) -> List[Dict[str, Any]]:
    _project(user, project_id)
    return store.batches(user.org_id, project_id)


@router.get(S + "/bulk/{batch_id}")
def get_bulk(project_id: str, batch_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    b = _err(store.get_batch, user.org_id, project_id, batch_id)
    b["grades"] = store.grades(user.org_id, project_id, batch_id=batch_id, limit=service.MAX_BULK)
    return b


# ------------------------------------------------------------------------------ drafts
class DraftIn(BaseModel):
    html: Optional[str] = Field(None, max_length=1_000_000)
    text: Optional[str] = Field(None, max_length=1_000_000)
    title: str = Field("", max_length=300)
    target_url: Optional[str] = Field(None, max_length=2000)
    prompts: List[str] = Field(default_factory=list, max_length=5)


@router.post(S + "/drafts")
def grade_draft(project_id: str, body: DraftIn, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    p = _project(user, project_id)
    out = _err(service.grade_draft, user.org_id, p, _actor(user), html=body.html, text=body.text, title=body.title,
               target_url=body.target_url, prompts=body.prompts)
    out["grade"] = _grade_out(out["grade"])
    return out


# ------------------------------------------------------------------------------ citation readiness
class AssessIn(BaseModel):
    prompt_id: Optional[str] = None
    prompt_text: Optional[str] = Field(None, max_length=500)
    url: Optional[str] = Field(None, max_length=2000)
    with_competitors: bool = True


@router.get(S + "/citation")
def citation_dashboard(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    return service.citation_dashboard(user.org_id, _project(user, project_id))


@router.post(S + "/citation/assess")
async def assess(project_id: str, body: AssessIn, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    p = _project(user, project_id)
    return await _aerr(service.assess(user.org_id, p, _actor(user), prompt_id=body.prompt_id, prompt_text=body.prompt_text,
                                      url=body.url, with_competitors=body.with_competitors))


@router.get(S + "/citation/assessments")
def list_assessments(project_id: str, prompt_id: Optional[str] = None, user: UserIdentity = Depends(_read)) -> List[Dict[str, Any]]:
    _project(user, project_id)
    return store.assessments(user.org_id, project_id, prompt_id=prompt_id, limit=200)


@router.get(S + "/citation/assessments/{assessment_id}")
def get_assessment(project_id: str, assessment_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return _err(store.get_assessment, user.org_id, project_id, assessment_id)


@router.get(S + "/citation/cited")
def cited(project_id: str, prompt_id: Optional[str] = None, prompt_text: Optional[str] = None,
          user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    p = _project(user, project_id)
    pid_, text = _err(service.resolve_prompt, user.org_id, project_id, prompt_id, prompt_text)
    return service.cited_pages(user.org_id, p, pid_, text)


# ------------------------------------------------------------------------------ competitor comparison
@router.post(S + "/compare")
async def compare(project_id: str, body: AssessIn, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    p = _project(user, project_id)
    return await _aerr(service.compare(user.org_id, p, _actor(user), prompt_id=body.prompt_id, prompt_text=body.prompt_text, url=body.url))


@router.get(S + "/compare")
def list_compare(project_id: str, user: UserIdentity = Depends(_read)) -> List[Dict[str, Any]]:
    _project(user, project_id)
    return store.comparisons(user.org_id, project_id)


@router.get(S + "/compare/{comparison_id}")
def get_compare(project_id: str, comparison_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return _err(store.get_comparison, user.org_id, project_id, comparison_id)


# ------------------------------------------------------------------------------ model
@router.get(S + "/model")
def model_overview(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    return service.model_overview(user.org_id, _project(user, project_id))


@router.post(S + "/model/train")
async def train(project_id: str, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    p = _project(user, project_id)
    rec = await service.train_model(user.org_id, p, _actor(user))
    return {k: v for k, v in rec.items() if k not in ("means", "sds", "weights")}


# ------------------------------------------------------------------------------ trends
@router.get(S + "/trends")
def trends(project_id: str, url: Optional[str] = None, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return _err(service.trends, user.org_id, project_id, url)


# ------------------------------------------------------------------------------ improvement queue
class RecPatch(BaseModel):
    status: Optional[str] = None
    assignee: Optional[str] = Field(None, max_length=200)
    note: Optional[str] = Field(None, max_length=2000)


@router.get(S + "/queue")
def queue(project_id: str, status: Optional[str] = None, priority: Optional[str] = None, url: Optional[str] = None,
          prompt_id: Optional[str] = None, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    from app.agent_pages.service import url_key

    k = url_key(service._norm_url(url)).split("?")[0] if url else None
    return {"items": store.recs(user.org_id, project_id, status=status, priority=priority, url_key=k, prompt_id=prompt_id),
            "counts": store.rec_counts(user.org_id, project_id)}


@router.get(S + "/queue/export.csv")
def queue_csv(project_id: str, user: UserIdentity = Depends(_read)) -> Response:
    _project(user, project_id)
    buf = io.StringIO()
    w = csv.writer(buf)
    cols = ["rec_id", "priority", "status", "finding", "url", "prompt_text", "business_impact", "suggested_correction",
            "expected_outcome", "validation", "assignee", "created_at", "updated_at"]
    w.writerow(cols + ["evidence_ref"])
    for r in store.recs(user.org_id, project_id, limit=5000):
        ev = r.get("evidence") or {}
        w.writerow([r.get(c) or "" for c in cols] + [ev.get("grade_id") or ev.get("assessment_id") or ""])
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="improvement-queue-{project_id}.csv"'})


@router.get(S + "/queue/{rec_id}")
def get_rec(project_id: str, rec_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return _err(store.get_rec, user.org_id, project_id, rec_id)


@router.patch(S + "/queue/{rec_id}")
def patch_rec(project_id: str, rec_id: str, body: RecPatch, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    _project(user, project_id)
    return _err(store.update_rec, user.org_id, project_id, rec_id, _actor(user), status=body.status, assignee=body.assignee, note=body.note)


@router.post(S + "/queue/{rec_id}/recheck")
async def recheck(project_id: str, rec_id: str, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    p = _project(user, project_id)
    coro = _err(service.recheck, user.org_id, p, rec_id, _actor(user))
    await _aerr(coro)
    return _err(store.get_rec, user.org_id, project_id, rec_id)

