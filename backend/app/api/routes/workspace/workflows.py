"""No-code workflow builder and execution API, under ``/projects/{project_id}/workflows``.

Reading needs audit:read. Creating, editing, publishing, running and controlling runs need audit:create.
Deciding approvals needs patches:approve (and, when a step names approvers, being one of them).
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.identity.authorizer import UserIdentity
from app.identity.deps import require_permission
from app.workflows import service, store, templates
from app.workflows.validate import validate

router = APIRouter(prefix="/projects", tags=["Workflows"])
S = "/{project_id}/workflows"
_read = require_permission("audit:read")
_write = require_permission("audit:create")
_approve = require_permission("patches:approve")


def _project(user: UserIdentity, project_id: str) -> Dict[str, Any]:
    from app.workspace.store import ProjectNotFound, get_registry

    try:
        return get_registry().get_project(user.org_id, project_id)
    except ProjectNotFound:
        raise HTTPException(status_code=404, detail="Project not found.")


def _call(fn, *a: Any, **kw: Any) -> Any:
    try:
        return fn(*a, **kw)
    except service.Invalid as exc:
        raise HTTPException(status_code=422, detail={"message": str(exc), **exc.detail})
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except KeyError:
        raise HTTPException(status_code=404, detail="Not found.")


class CreateBody(BaseModel):
    name: str = Field("", max_length=120)
    description: str = Field("", max_length=1000)
    graph: Optional[Dict[str, Any]] = None
    template_key: Optional[str] = None
    template_id: Optional[str] = None
    clone_of: Optional[str] = None


class SaveBody(BaseModel):
    graph: Optional[Dict[str, Any]] = None
    name: Optional[str] = Field(None, max_length=120)
    description: Optional[str] = Field(None, max_length=1000)


class PublishBody(BaseModel):
    note: str = Field("", max_length=500)


class StatusBody(BaseModel):
    status: str


class RunBody(BaseModel):
    inputs: Dict[str, Any] = {}
    test: bool = False


class DecideBody(BaseModel):
    decision: str = Field(..., json_schema_extra={"enum": ["approved", "rejected"]})
    note: str = Field("", max_length=2000)


class TemplateBody(BaseModel):
    name: str = Field("", max_length=120)
    description: str = Field("", max_length=1000)
    category: str = Field("custom", max_length=40)


class TestEventBody(BaseModel):
    event_type: str
    payload: Dict[str, Any] = {}


class ValidateBody(BaseModel):
    graph: Dict[str, Any]


# ------------------------------------------------------------------------------ catalog and templates
@router.get(S + "/meta")
def meta(project_id: str, user: UserIdentity = Depends(_read)):
    _project(user, project_id)
    return {**service.meta(user.org_id), "can": {"edit": _can(user, "audit:create"), "approve": _can(user, "patches:approve"), "run_paid_tools": _can(user, "audit:create")}}


def _can(user: UserIdentity, perm: str) -> bool:
    from app.identity.authorization import Authorizer

    return Authorizer.can_perform(user, perm)


@router.get(S + "/templates")
def list_templates(project_id: str, user: UserIdentity = Depends(_read)):
    _project(user, project_id)
    return {"templates": service.all_templates(user.org_id)}


@router.delete(S + "/templates/{template_id}")
def delete_template(project_id: str, template_id: str, user: UserIdentity = Depends(_write)):
    _project(user, project_id)
    if not store.delete_template(user.org_id, template_id):
        raise HTTPException(status_code=404, detail="Template not found (built-in templates cannot be deleted).")
    store.audit(user.org_id, project_id, user.email, "template.deleted", detail={"template_id": template_id})
    return {"deleted": True}


@router.post(S + "/validate")
def validate_graph(project_id: str, body: ValidateBody, user: UserIdentity = Depends(_read)):
    _project(user, project_id)
    return validate(body.graph, granted=service.granted_for(user), org=user.org_id)


# ------------------------------------------------------------------------------ workflows
@router.get(S)
def list_workflows(project_id: str, include_archived: bool = False, user: UserIdentity = Depends(_read)):
    _project(user, project_id)
    return {"workflows": service.list_workflows(user.org_id, project_id, include_archived)}


@router.post(S, status_code=201)
def create(project_id: str, body: CreateBody, user: UserIdentity = Depends(_write)):
    _project(user, project_id)
    if body.template_key and body.template_key not in {t["key"] for t in templates.TEMPLATES}:
        raise HTTPException(status_code=404, detail="Template not found.")
    return _call(service.create, user.org_id, project_id, user, **body.model_dump())


@router.get(S + "/{workflow_id}")
def get_workflow(project_id: str, workflow_id: str, user: UserIdentity = Depends(_read)):
    _project(user, project_id)
    return _call(service.get, user.org_id, project_id, workflow_id)


@router.put(S + "/{workflow_id}")
def save(project_id: str, workflow_id: str, body: SaveBody, user: UserIdentity = Depends(_write)):
    _project(user, project_id)
    return _call(service.save, user.org_id, project_id, workflow_id, user, **body.model_dump())


@router.post(S + "/{workflow_id}/validate")
def check(project_id: str, workflow_id: str, user: UserIdentity = Depends(_read)):
    _project(user, project_id)
    return _call(service.check, user.org_id, project_id, workflow_id, user)


@router.post(S + "/{workflow_id}/publish")
def publish(project_id: str, workflow_id: str, body: PublishBody, user: UserIdentity = Depends(_write)):
    _project(user, project_id)
    return _call(service.publish, user.org_id, project_id, workflow_id, user, body.note)


@router.post(S + "/{workflow_id}/status")
def set_status(project_id: str, workflow_id: str, body: StatusBody, user: UserIdentity = Depends(_write)):
    _project(user, project_id)
    return _call(service.set_status, user.org_id, project_id, workflow_id, user, body.status)


@router.post(S + "/{workflow_id}/versions/{version}/restore")
def restore(project_id: str, workflow_id: str, version: int, user: UserIdentity = Depends(_write)):
    _project(user, project_id)
    return _call(service.rollback, user.org_id, project_id, workflow_id, user, version)


@router.get(S + "/{workflow_id}/versions/{version}")
def version(project_id: str, workflow_id: str, version: int, user: UserIdentity = Depends(_read)):
    _project(user, project_id)
    _call(store.get_workflow, user.org_id, project_id, workflow_id)
    return _call(store.get_version, workflow_id, version)


@router.post(S + "/{workflow_id}/save-as-template", status_code=201)
def save_as_template(project_id: str, workflow_id: str, body: TemplateBody, user: UserIdentity = Depends(_write)):
    _project(user, project_id)
    return _call(service.save_as_template, user.org_id, project_id, workflow_id, user, body.name, body.description, body.category)


@router.get(S + "/{workflow_id}/signing-secret")
def signing_secret(project_id: str, workflow_id: str, user: UserIdentity = Depends(_write)):
    """The secret Integration steps sign webhooks with (HMAC-SHA256 of ``timestamp.body``)."""
    _project(user, project_id)
    sec = _call(store.signing_secret, user.org_id, project_id, workflow_id)
    store.audit(user.org_id, project_id, user.email, "workflow.signing_secret_viewed", workflow_id=workflow_id)
    return {"secret": sec, "headers": ["X-Dristik-Timestamp", "X-Dristik-Signature", "X-Dristik-Idempotency-Key"]}


@router.get(S + "/{workflow_id}/audit")
def workflow_audit(project_id: str, workflow_id: str, user: UserIdentity = Depends(_read)):
    _project(user, project_id)
    _call(store.get_workflow, user.org_id, project_id, workflow_id)
    return {"audit": store.audit_log(user.org_id, project_id, workflow_id=workflow_id)}


@router.post(S + "/{workflow_id}/runs", status_code=202)
def start_run(project_id: str, workflow_id: str, body: RunBody, user: UserIdentity = Depends(_write),
                    idempotency_key: Optional[str] = Header(None, alias="Idempotency-Key")):
    _project(user, project_id)
    key = (idempotency_key or "").strip()[:120] or None
    return _call(service.start_run, user.org_id, project_id, workflow_id, user, inputs=body.inputs, test=body.test, idempotency_key=key)


# ------------------------------------------------------------------------------ runs
@router.get(S + "-runs")
def list_runs(project_id: str, workflow_id: Optional[str] = None, status: Optional[str] = None, limit: int = Query(100, ge=1, le=500),
              user: UserIdentity = Depends(_read)):
    _project(user, project_id)
    return {"runs": service.runs(user.org_id, project_id, workflow_id=workflow_id, status=status, limit=limit)}


@router.get(S + "-runs/{run_id}")
def run_detail(project_id: str, run_id: str, user: UserIdentity = Depends(_read)):
    _project(user, project_id)
    return _call(service.run_detail, user.org_id, project_id, run_id)


@router.post(S + "-runs/{run_id}/{action}")
def control(project_id: str, run_id: str, action: str, user: UserIdentity = Depends(_write)):
    _project(user, project_id)
    if action not in ("cancel", "pause", "resume"):
        raise HTTPException(status_code=404, detail="Unknown action.")
    return _call(service.control, user.org_id, project_id, run_id, user, action)


@router.get(S + "-artifacts/{artifact_id}")
def artifact(project_id: str, artifact_id: str, download: bool = False, user: UserIdentity = Depends(_read)):
    _project(user, project_id)
    a = _call(store.get_artifact, user.org_id, project_id, artifact_id)
    ext = {"text/markdown": "md", "application/json": "json"}.get(a["mime"], "txt")
    headers = {"X-Content-Type-Options": "nosniff", "Content-Security-Policy": "sandbox"}
    if download:
        headers["Content-Disposition"] = f'attachment; filename="{artifact_id}.{ext}"'
    return Response(a["content"], media_type="text/plain; charset=utf-8" if a["mime"] != "application/json" else "application/json", headers=headers)


# ------------------------------------------------------------------------------ approvals, inbox, costs, events
@router.get(S + "-approvals")
def approvals(project_id: str, status: Optional[str] = None, user: UserIdentity = Depends(_read)):
    _project(user, project_id)
    return {"approvals": service.approvals(user.org_id, project_id, status)}


@router.post(S + "-approvals/{approval_id}")
async def decide(project_id: str, approval_id: str, body: DecideBody, user: UserIdentity = Depends(_approve)):
    _project(user, project_id)
    return _call(service.decide, user.org_id, project_id, approval_id, user, body.decision, body.note)


@router.get(S + "-inbox")
def inbox(project_id: str, user: UserIdentity = Depends(_read)):
    _project(user, project_id)
    return {"notifications": store.inbox(user.org_id, project_id)}


@router.get(S + "-costs")
def costs(project_id: str, days: int = Query(30, ge=1, le=365), user: UserIdentity = Depends(_read)):
    _project(user, project_id)
    return service.costs(user.org_id, project_id, days)


@router.get(S + "-events")
def list_events(project_id: str, user: UserIdentity = Depends(_read)):
    _project(user, project_id)
    return {"events": store.events(user.org_id, project_id), "detectors": service.detector_status(user.org_id, project_id)}


@router.post(S + "-events/detect")
def detect(project_id: str, user: UserIdentity = Depends(_write)):
    project = _project(user, project_id)
    return service.detect_now(user.org_id, project, user)


@router.post(S + "-events/test", status_code=201)
def test_event(project_id: str, body: TestEventBody, user: UserIdentity = Depends(_write)):
    from app.workflows import catalog, events

    _project(user, project_id)
    if body.event_type not in catalog.EVENT_TYPES:
        raise HTTPException(status_code=422, detail="Unknown event type.")
    eid = events.emit_test(user.org_id, project_id, body.event_type, body.payload, user.email)
    return {"event_id": eid, "runs_started": service.dispatch_events()}


@router.get(S + "-audit")
def audit(project_id: str, user: UserIdentity = Depends(_read)):
    _project(user, project_id)
    return {"audit": store.audit_log(user.org_id, project_id)}


__all__: List[str] = ["router"]
