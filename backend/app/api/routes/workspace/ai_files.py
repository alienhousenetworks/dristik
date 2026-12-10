"""Smart llms.txt and AI Robots Manager API.

* ``/projects/{project_id}/ai-files/...`` – workspace screens. Reading needs audit:read; generating, editing
  policy and settings need audit:create; approving, publishing, rolling back and redeploying change the
  customer's live site and need patches:approve.
* ``/ai-files/serve/{file}`` – read by the customer's Worker, CMS plugin or server with a pull key.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse, Response
from pydantic import BaseModel, Field

from app.ai_files import catalog, deploy, llms, service, store
from app.identity.authorizer import UserIdentity
from app.identity.deps import require_permission

router = APIRouter(prefix="/projects", tags=["AI Files"])
serve_router = APIRouter(prefix="/ai-files", tags=["AI Files Serve"])
S = "/{project_id}/ai-files"
_read = require_permission("audit:read")
_write = require_permission("audit:create")
_release_perm = require_permission("patches:approve")


def _project(user: UserIdentity, project_id: str) -> Dict[str, Any]:
    from app.workspace.store import ProjectNotFound, get_registry

    try:
        return get_registry().get_project(user.org_id, project_id)
    except ProjectNotFound:
        raise HTTPException(status_code=404, detail="Project not found.")


def _actor(user: UserIdentity) -> str:
    return getattr(user, "user_id", None) or getattr(user, "email", None) or "user"


def _api_base(request: Request) -> str:
    from app.core.config import settings

    return (getattr(settings, "PUBLIC_API_URL", None) or str(request.base_url)).rstrip("/")


def _map(exc: Exception) -> HTTPException:
    if isinstance(exc, KeyError):
        return HTTPException(status_code=404, detail="Not found.")
    if isinstance(exc, service.Conflict):
        return HTTPException(status_code=409, detail=str(exc))
    if isinstance(exc, service.Forbidden):
        return HTTPException(status_code=403, detail=str(exc))
    return HTTPException(status_code=400, detail=str(exc))


def _err(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except (KeyError, ValueError, service.Conflict, service.Forbidden) as exc:
        raise _map(exc)


async def _aerr(coro):
    try:
        return await coro
    except (KeyError, ValueError, service.Conflict, service.Forbidden) as exc:
        raise _map(exc)


# ------------------------------------------------------------------------------ meta, overview, settings
@router.get(S + "/meta")
def meta(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return {"crawlers": catalog.public(), "purposes": catalog.PURPOSE_LABELS, "targets": deploy.TARGETS,
            "statuses": service.STATUS_LABELS, "exclusion_reasons": llms.REASONS, "sections": llms.SECTION_ORDER,
            "modes": {"inherit": "Follow the rules for all crawlers", "allow": "Allow", "block": "Block",
                      "restrict": "Allow, except some paths"}}


@router.get(S + "/overview")
def overview(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return service.overview(user.org_id, project_id)


class TargetIn(BaseModel):
    enabled: Optional[bool] = None
    mode: Optional[str] = None
    integration_id: Optional[str] = None
    base_branch: Optional[str] = None
    paths: Optional[Dict[str, str]] = None
    webhook_url: Optional[str] = None


class SettingsIn(BaseModel):
    manage_robots: Optional[bool] = None
    manage_llms: Optional[bool] = None
    manage_llms_full: Optional[bool] = None
    max_links: Optional[int] = None
    max_full_pages: Optional[int] = None
    require_separate_approver: Optional[bool] = None
    validation_interval_hours: Optional[int] = None
    extra_urls: Optional[List[str]] = Field(default=None, max_length=200)
    overrides: Optional[Dict[str, Dict[str, Any]]] = None
    targets: Optional[Dict[str, TargetIn]] = None


@router.get(S + "/settings")
def get_settings(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return service.public_settings(store.settings(user.org_id, project_id))


@router.put(S + "/settings")
def put_settings(project_id: str, body: SettingsIn, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    project = _project(user, project_id)
    data = body.model_dump(exclude_none=True)
    if body.targets is not None:
        data["targets"] = {k: v.model_dump(exclude_none=True) for k, v in body.targets.items()}
    data["_own_hosts"] = service.own_hosts(project)
    return _err(service.update_settings, user.org_id, project_id, data)


@router.get(S + "/integrations")
def integrations(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    """GitHub and Cloudflare connections this organisation can deploy with (no secrets)."""
    _project(user, project_id)
    from app.connectors.store import connector_store
    from app.domain.enums import ConnectorType

    out = []
    for i in connector_store.list_integrations(user.org_id):
        if i.provider in (ConnectorType.GITHUB, ConnectorType.CLOUDFLARE_EDGE):
            out.append({"integration_id": i.integration_id, "provider": i.provider.value, "name": i.name,
                        "repository": i.repository, "branch": i.branch, "status": getattr(i.status, "value", str(i.status))})
    return {"integrations": out}


# ------------------------------------------------------------------------------ policy editor (live preview, no save)
class PolicyIn(BaseModel):
    policy: Dict[str, Any]


@router.get(S + "/policy")
async def get_policy(project_id: str, reimport: bool = Query(False), user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    """The policy of the latest release, or (first time, or with reimport=true) the one imported from the live robots.txt."""
    project = _project(user, project_id)
    policy = None if reimport else service.latest_policy(user.org_id, project_id)
    source = "latest_release"
    live = None
    if policy is None:
        from app.ai_files import robots_policy as rp

        live = await service.fetch_live(project, "robots.txt")
        policy, source = rp.import_existing(live), ("live_robots" if live is not None else "default")
    links = service.latest_links(user.org_id, project_id)
    return {"source": source, "live_robots_txt": live, **_err(service.evaluate_policy, policy, llms_urls=links)}


@router.post(S + "/policy/preview")
def preview_policy(project_id: str, body: PolicyIn, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return _err(service.evaluate_policy, body.policy, llms_urls=service.latest_links(user.org_id, project_id))


# ------------------------------------------------------------------------------ releases
class GenerateIn(BaseModel):
    policy: Optional[Dict[str, Any]] = None
    note: Optional[str] = Field(default=None, max_length=500)


class ReviewIn(BaseModel):
    note: Optional[str] = Field(default=None, max_length=1000)
    acknowledge_conflicts: bool = False


@router.post(S + "/releases")
async def generate(project_id: str, body: GenerateIn, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    project = _project(user, project_id)
    r = await _aerr(service.generate(user.org_id, project, _actor(user), policy=body.policy, note=body.note))
    return r


@router.get(S + "/releases")
def list_releases(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    st = store.settings(user.org_id, project_id)
    return {"releases": store.releases(user.org_id, project_id), "published_release_id": st.get("published_release_id")}


@router.get(S + "/releases/{release_id}")
def get_release(project_id: str, release_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    r = store.get_release(user.org_id, project_id, release_id)
    if not r:
        raise HTTPException(status_code=404, detail="Release not found.")
    return {**r, "is_published": store.settings(user.org_id, project_id).get("published_release_id") == release_id}


@router.get(S + "/releases/{release_id}/files/{name}")
def download(project_id: str, release_id: str, name: str, user: UserIdentity = Depends(_read)) -> Response:
    _project(user, project_id)
    key = {v: k for k, v in service.FILE_KEYS.items()}.get(name)
    r = store.get_release(user.org_id, project_id, release_id)
    if not key or not r or r.get(key) is None:
        raise HTTPException(status_code=404, detail="File not in this release.")
    return PlainTextResponse(r[key], headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get(S + "/releases/{a}/diff/{b}")
def diff(project_id: str, a: str, b: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return _err(service.diff, user.org_id, project_id, a, b)


@router.post(S + "/releases/{release_id}/approve")
def approve(project_id: str, release_id: str, body: ReviewIn, user: UserIdentity = Depends(_release_perm)) -> Dict[str, Any]:
    _project(user, project_id)
    return _err(service.approve, user.org_id, project_id, release_id, _actor(user), body.note,
                acknowledge_conflicts=body.acknowledge_conflicts)


@router.post(S + "/releases/{release_id}/reject")
def reject(project_id: str, release_id: str, body: ReviewIn, user: UserIdentity = Depends(_release_perm)) -> Dict[str, Any]:
    _project(user, project_id)
    return _err(service.reject, user.org_id, project_id, release_id, _actor(user), body.note)


@router.post(S + "/releases/{release_id}/publish")
async def publish(project_id: str, release_id: str, request: Request, user: UserIdentity = Depends(_release_perm)) -> Dict[str, Any]:
    _project(user, project_id)
    return await _aerr(service.publish(user.org_id, project_id, release_id, _actor(user), api=_api_base(request)))


@router.post(S + "/releases/{release_id}/rollback")
async def rollback(project_id: str, release_id: str, request: Request, user: UserIdentity = Depends(_release_perm)) -> Dict[str, Any]:
    _project(user, project_id)
    return await _aerr(service.rollback(user.org_id, project_id, release_id, _actor(user), api=_api_base(request)))


# ------------------------------------------------------------------------------ deployment
@router.get(S + "/deployments")
def deployments(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return {"deployments": store.deployments(user.org_id, project_id), "keys": store.keys(user.org_id, project_id)}


@router.get(S + "/deploy/{target}/instructions")
def instructions(project_id: str, target: str, request: Request, release_id: Optional[str] = Query(None),
                 user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    st = store.settings(user.org_id, project_id)
    rid = release_id or st.get("published_release_id")
    rel = store.get_release(user.org_id, project_id, rid) if rid else None
    return _err(deploy.instructions, target, _api_base(request), rel, (st.get("targets") or {}).get(target) or {})


@router.post(S + "/deploy/{target}/redeploy")
async def redeploy(project_id: str, target: str, request: Request, user: UserIdentity = Depends(_release_perm)) -> Dict[str, Any]:
    _project(user, project_id)
    return await _aerr(service.redeploy(user.org_id, project_id, target, _actor(user), api=_api_base(request)))


class KeyIn(BaseModel):
    label: Optional[str] = Field(default=None, max_length=80)


@router.post(S + "/keys")
def create_key(project_id: str, body: KeyIn, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    _project(user, project_id)
    return store.create_key(user.org_id, project_id, _actor(user), body.label)


@router.delete(S + "/keys/{key_id}")
def revoke_key(project_id: str, key_id: str, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    _project(user, project_id)
    if not store.revoke_key(user.org_id, project_id, key_id):
        raise HTTPException(status_code=404, detail="Key not found or already revoked.")
    return {"revoked": True}


@router.post(S + "/webhook-secret")
def webhook_secret(project_id: str, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    _project(user, project_id)
    return {"secret": service.rotate_webhook_secret(user.org_id, project_id),
            "note": "Shown once. Verify X-Dristik-Signature: sha256=<HMAC-SHA256 of the raw body>."}


# ------------------------------------------------------------------------------ validation
@router.post(S + "/validate")
async def validate(project_id: str, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    project = _project(user, project_id)
    return await _aerr(service.validate(user.org_id, project, _actor(user)))


@router.get(S + "/validations")
def validations(project_id: str, limit: int = Query(30, ge=1, le=200), user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return {"validations": store.validations(user.org_id, project_id, limit)}


# ------------------------------------------------------------------------------ pull endpoint (customer edge / CMS / server)
@serve_router.get("/serve/{name}")
def serve(name: str, x_aif_key: Optional[str] = Header(default=None)) -> Response:
    k = store.resolve_key(x_aif_key)
    if not k:
        raise HTTPException(status_code=401, detail="Missing or revoked pull key.")
    f = service.serve(k["org_id"], k["project_id"], name)
    if not f:
        raise HTTPException(status_code=404, detail="This file is not published for the project.")
    return PlainTextResponse(f["body"], headers={
        "Cache-Control": "public, max-age=300", "ETag": f'"{(f["sha256"] or "")[:32]}"',
        "X-AI-Files-Release": f["release_id"], "X-AI-Files-Version": str(f["version_no"]),
        "X-AI-Files-SHA256": f["sha256"] or ""})
