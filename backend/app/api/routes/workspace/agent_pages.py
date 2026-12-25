"""AXP: Agent Pages API.

* ``/api/v1/projects/{project_id}/agent-pages/...`` – the workspace screens. Reading needs audit:read;
  compiling, approving, publishing, rolling back, settings and edge keys need audit:create.
* ``/api/v1/axp/edge/...`` – called by the customer's edge (Cloudflare, Fastly, Vercel, CloudFront)
  with an edge key. No user session; the key decides the project.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional
from urllib.parse import urljoin, urlsplit

import asyncio
import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse, Response
from pydantic import BaseModel, Field

from app.agent_pages import bots, compiler, edge, service, store
from app.identity.authorizer import UserIdentity
from app.identity.deps import require_permission

router = APIRouter(prefix="/projects", tags=["Agent Pages"])
edge_router = APIRouter(prefix="/axp/edge", tags=["Agent Pages Edge"])
S = "/{project_id}/agent-pages"
_read = require_permission("audit:read")
_write = require_permission("audit:create")

REASONS = {
    "served": "Agent Page served.",
    "no_agent_page": "This URL has no Agent Page.",
    "delivery_disabled": "Delivery is turned off for this project.",
    "page_paused": "The page is paused.",
    "not_published": "No version is published.",
    "not_an_ai_crawler": "The user agent is not a known AI crawler.",
    "bot_blocked": "This crawler is blocked in settings.",
    "operator_not_allowed": "This crawler's operator is not in the allowed list.",
    "unverifiable": "The operator publishes no way to verify this crawler, and unverifiable crawlers are not served.",
    "verification_failed": "The request did not come from the operator's published IPs or DNS (spoofed user agent).",
    "verification_error": "The operator's IP list could not be loaded, so the crawler could not be verified.",
    "version_missing": "The published version could not be found.",
    "parity_drift": "The live page changed after this version was compiled, so the version no longer matches what people see.",
    "stale": "The page has not been re-checked within the freshness window.",
}
STATUS_LABELS = {
    "pending_review": "Waiting for review", "failed_validation": "Failed a safety check", "approved": "Approved, not published",
    "published": "Published", "superseded": "Replaced by a newer version", "rolled_back": "Rolled back", "withdrawn": "Withdrawn",
    "rejected": "Rejected",
}


def _project(user: UserIdentity, project_id: str) -> Dict[str, Any]:
    from app.workspace.store import ProjectNotFound, get_registry

    try:
        return get_registry().get_project(user.org_id, project_id)
    except ProjectNotFound:
        raise HTTPException(status_code=404, detail="Project not found.")


def _actor(user: UserIdentity) -> str:
    return getattr(user, "user_id", None) or getattr(user, "email", None) or "user"


def _err(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except KeyError:
        raise HTTPException(status_code=404, detail="Not found.")
    except service.Conflict as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except service.Forbidden as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


async def _aerr(coro):
    try:
        return await coro
    except KeyError:
        raise HTTPException(status_code=404, detail="Not found.")
    except service.Conflict as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


def _page(org: str, pid: str, page_id: str) -> Dict[str, Any]:
    p = store.get_page(org, pid, page_id)
    if not p:
        raise HTTPException(status_code=404, detail="Agent Page not found.")
    return p


def _ver(org: str, pid: str, vid: str) -> Dict[str, Any]:
    v = store.get_version(org, pid, vid)
    if not v:
        raise HTTPException(status_code=404, detail="Version not found.")
    return v


# ------------------------------------------------------------------------------ meta, overview, settings
@router.get(S + "/meta")
def meta(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return {"options": compiler.OPTIONS, "platforms": edge.PLATFORMS, "bots": bots.public(), "reasons": REASONS,
            "statuses": STATUS_LABELS, "token_method": compiler.TOKEN_METHOD, "compiler": compiler.COMPILER_VERSION}


@router.get(S + "/overview")
def overview(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return service.overview(user.org_id, project_id)


class SettingsIn(BaseModel):
    enabled: Optional[bool] = None
    allowed_operators: Optional[List[str]] = None
    blocked_bots: Optional[List[str]] = None
    custom_ranges: Optional[Dict[str, List[str]]] = None
    allow_unverifiable: Optional[bool] = None
    serve_markdown_on_accept: Optional[bool] = None
    auto_update: Optional[bool] = None
    auto_publish: Optional[bool] = None
    require_separate_approver: Optional[bool] = None
    check_interval_hours: Optional[int] = Field(default=None, ge=1, le=24 * 30)
    freshness_max_hours: Optional[int] = Field(default=None, ge=1, le=24 * 90)
    min_preservation: Optional[float] = Field(default=None, ge=50, le=100)
    max_added_words: Optional[int] = Field(default=None, ge=0, le=500)
    platform: Optional[str] = None
    origin_url: Optional[str] = None
    edge_timeout_ms: Optional[int] = Field(default=None, ge=200, le=10000)


@router.get(S + "/settings")
def get_settings(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return store.settings(user.org_id, project_id)


@router.put(S + "/settings")
def put_settings(project_id: str, body: SettingsIn, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    _project(user, project_id)
    data = body.model_dump(exclude_none=True)
    if "platform" in data and data["platform"] not in edge.PLATFORMS:
        raise HTTPException(status_code=400, detail=f"platform must be one of {', '.join(edge.PLATFORMS)}.")
    if data.get("origin_url"):
        from app.core.security.ssrf import is_safe_url

        ok, why = is_safe_url(data["origin_url"])
        if not ok or not data["origin_url"].startswith(("http://", "https://")):
            raise HTTPException(status_code=400, detail=f"Origin URL refused: {why}")
    known_ops = {b["operator"] for b in bots.BOTS}
    if any(o not in known_ops for o in data.get("allowed_operators") or []):
        raise HTTPException(status_code=400, detail="Unknown crawler operator.")
    known = {b["token"] for b in bots.BOTS}
    if any(b not in known for b in [*(data.get("blocked_bots") or []), *(data.get("custom_ranges") or {}).keys()]):
        raise HTTPException(status_code=400, detail="Unknown crawler.")
    import ipaddress

    for cidrs in (data.get("custom_ranges") or {}).values():
        for c in cidrs:
            try:
                ipaddress.ip_network(c, strict=False)
            except ValueError:
                raise HTTPException(status_code=400, detail=f"Not an IP range: {c}")
    if data.get("enabled") and not store.keys(user.org_id, project_id):
        raise HTTPException(status_code=409, detail="Create an edge key and install the edge script before turning delivery on.")
    return store.save_settings(user.org_id, project_id, data)


# ------------------------------------------------------------------------------ pages
class PagesIn(BaseModel):
    urls: List[str] = Field(min_length=1, max_length=200)


class PagePatch(BaseModel):
    status: Optional[str] = None
    check_interval_hours: Optional[int] = Field(default=None, ge=1, le=24 * 30)


class CompileIn(BaseModel):
    options: List[str] = Field(default_factory=list)


class BulkCompileIn(CompileIn):
    page_ids: List[str] = Field(default_factory=list, max_length=200)


@router.get(S + "/candidates")
def candidates(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    project = _project(user, project_id)
    return {"candidates": service.candidates(user.org_id, project)}


@router.get(S + "/pages")
def list_pages(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    st = store.settings(user.org_id, project_id)
    return {"pages": [service.page_row(user.org_id, project_id, p, st) for p in store.pages(user.org_id, project_id)]}


@router.post(S + "/pages")
def add_pages(project_id: str, body: PagesIn, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    project = _project(user, project_id)
    return service.add_pages(user.org_id, project, body.urls, _actor(user))


@router.get(S + "/pages/{page_id}")
def get_page(project_id: str, page_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    project = _project(user, project_id)
    p = _page(user.org_id, project_id, page_id)
    return {**service.page_row(user.org_id, project_id, p), "versions": store.versions(user.org_id, project_id, page_id),
            "audit": service.audit_findings(user.org_id, project, p["url"]),
            "events": store.events(user.org_id, project_id, page_id, 100),
            "deployments": store.deployments(user.org_id, project_id, page_id, 100)}


@router.get(S + "/pages/{page_id}/performance")
def page_performance(project_id: str, page_id: str, days: int = Query(90, ge=7, le=365), user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    project = _project(user, project_id)
    _page(user.org_id, project_id, page_id)
    return service.performance(user.org_id, project, page_id, days)


@router.patch(S + "/pages/{page_id}")
def patch_page(project_id: str, page_id: str, body: PagePatch, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    _project(user, project_id)
    _page(user.org_id, project_id, page_id)
    if body.status:
        _err(service.set_page_status, user.org_id, project_id, page_id, body.status, _actor(user))
    if body.check_interval_hours:
        store.update_page(user.org_id, project_id, page_id, check_interval_hours=body.check_interval_hours)
    return service.page_row(user.org_id, project_id, _page(user.org_id, project_id, page_id))


@router.delete(S + "/pages/{page_id}")
def delete_page(project_id: str, page_id: str, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    _project(user, project_id)
    p = _page(user.org_id, project_id, page_id)
    if p.get("deployed_version_id"):
        raise HTTPException(status_code=409, detail="Withdraw the published version before removing the page.")
    store.delete_page(user.org_id, project_id, page_id)
    return {"deleted": page_id}


def _options(opts: List[str]) -> set:
    bad = [o for o in opts if o not in compiler.OPTIONS]
    if bad:
        raise HTTPException(status_code=400, detail=f"Unknown options: {', '.join(bad)}.")
    return set(opts)


@router.post(S + "/pages/{page_id}/compile")
async def compile_one(project_id: str, page_id: str, body: CompileIn, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    project = _project(user, project_id)
    _page(user.org_id, project_id, page_id)
    return await _aerr(service.compile_page(user.org_id, project, page_id, actor=_actor(user), options=_options(body.options) or None))


@router.post(S + "/compile", status_code=202)
def compile_many(project_id: str, body: BulkCompileIn, background: BackgroundTasks, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    project = _project(user, project_id)
    opts = _options(body.options) or None
    ids = body.page_ids or [p["page_id"] for p in store.pages(user.org_id, project_id) if not p.get("latest_version_id")]
    ids = [i for i in ids if store.get_page(user.org_id, project_id, i)]

    async def run() -> None:
        for i in ids:
            try:
                await service.compile_page(user.org_id, project, i, actor=_actor(user), options=opts)
            except Exception:  # noqa: BLE001 - recorded as a page event
                continue

    background.add_task(run)
    return {"status": "QUEUED", "pages": len(ids)}


@router.post(S + "/pages/{page_id}/check")
async def check_now(project_id: str, page_id: str, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    project = _project(user, project_id)
    _page(user.org_id, project_id, page_id)
    return await _aerr(service.check_page(user.org_id, project, page_id, actor=_actor(user)))


class RollbackIn(BaseModel):
    version_id: str


class NoteIn(BaseModel):
    note: Optional[str] = Field(default=None, max_length=2000)


@router.post(S + "/pages/{page_id}/rollback")
def rollback(project_id: str, page_id: str, body: RollbackIn, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    _project(user, project_id)
    return _err(service.rollback, user.org_id, project_id, page_id, body.version_id, _actor(user))


@router.post(S + "/pages/{page_id}/withdraw")
def withdraw(project_id: str, page_id: str, body: NoteIn, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    _project(user, project_id)
    return _err(service.withdraw, user.org_id, project_id, page_id, _actor(user), body.note)


@router.post(S + "/pages/{page_id}/verify")
async def verify(project_id: str, page_id: str, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    project = _project(user, project_id)
    _page(user.org_id, project_id, page_id)
    return await _aerr(service.verify_deployment(user.org_id, project, page_id, actor=_actor(user)))


@router.post(S + "/pages/{page_id}/invalidate")
def invalidate(project_id: str, page_id: str, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    _project(user, project_id)
    return _err(service.invalidate, user.org_id, project_id, page_id, _actor(user))


@router.get(S + "/cache-health")
def cache_health(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return {**service.cache_health(user.org_id, project_id), "reasons": REASONS}


@router.get(S + "/bot-access")
async def bot_access(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    project = _project(user, project_id)
    return {**await service.bot_access(user.org_id, project), "reasons": REASONS}


# ------------------------------------------------------------------------------ versions and review
@router.get(S + "/versions/{version_id}")
def get_version(project_id: str, version_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    v = _ver(user.org_id, project_id, version_id)
    page = store.get_page(user.org_id, project_id, v["page_id"]) or {}
    return {**v, "url": page.get("url"), "recommendations": service.recommendations(v),
            "is_deployed": page.get("deployed_version_id") == version_id}


@router.get(S + "/versions/{version_id}/preview")
def preview(project_id: str, version_id: str, format: str = Query("markdown", pattern="^(markdown|html|jsonld)$"),
            user: UserIdentity = Depends(_read)) -> Response:
    _project(user, project_id)
    v = _ver(user.org_id, project_id, version_id)
    if format == "markdown":
        return PlainTextResponse(v["markdown"], media_type="text/markdown; charset=utf-8")
    if format == "jsonld":
        return PlainTextResponse(service.dumps(v["jsonld"]), media_type="application/json")
    # Shown as text, never rendered in the app's origin.
    return PlainTextResponse(v["clean_html"], media_type="text/plain; charset=utf-8")


@router.get(S + "/versions/{a}/diff/{b}")
def diff(project_id: str, a: str, b: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return _err(service.diff, user.org_id, project_id, a, b)


@router.post(S + "/versions/{version_id}/approve")
def approve(project_id: str, version_id: str, body: NoteIn, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    _project(user, project_id)
    return _err(service.approve, user.org_id, project_id, version_id, _actor(user), body.note)


@router.post(S + "/versions/{version_id}/reject")
def reject(project_id: str, version_id: str, body: NoteIn, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    _project(user, project_id)
    return _err(service.reject, user.org_id, project_id, version_id, _actor(user), body.note)


@router.post(S + "/versions/{version_id}/publish")
def publish(project_id: str, version_id: str, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    _project(user, project_id)
    return _err(service.publish, user.org_id, project_id, version_id, _actor(user))


@router.get(S + "/review")
def review_queue(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    out = []
    for p in store.pages(user.org_id, project_id):
        for v in store.versions(user.org_id, project_id, p["page_id"]):
            if v["status"] in ("pending_review", "approved", "failed_validation"):
                out.append({**v, "url": p["url"], "deployed_version_id": p.get("deployed_version_id")})
    return {"versions": sorted(out, key=lambda v: v["created_at"], reverse=True)}


# ------------------------------------------------------------------------------ analysis, delivery, history
@router.get(S + "/tokens")
def tokens(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return service.token_report(user.org_id, project_id)


@router.get(S + "/delivery")
def delivery(project_id: str, days: int = Query(30, ge=1, le=365), user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return {**service.delivery_report(user.org_id, project_id, days), "reasons": REASONS}


@router.get(S + "/deployments")
def deployments(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return {"deployments": store.deployments(user.org_id, project_id), "keys": store.keys(user.org_id, project_id)}


@router.get(S + "/events")
def events(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    urls = {p["page_id"]: p["url"] for p in store.pages(user.org_id, project_id)}
    return {"events": [{**e, "url": urls.get(e["page_id"])} for e in store.events(user.org_id, project_id, None, 300)]}


class SimulateIn(BaseModel):
    url: str
    user_agent: str
    ip: Optional[str] = None
    accept: str = ""


@router.post(S + "/simulate")
async def simulate(project_id: str, body: SimulateIn, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    """What would the edge do for this request? Nothing is logged."""
    _project(user, project_id)
    d = await service.decide(user.org_id, project_id, body.url, body.user_agent, body.ip, accept=body.accept, log=False)
    return {**d, "reason_text": REASONS.get(d["reason"], d["reason"])}


# ------------------------------------------------------------------------------ edge setup
def _api_base(request: Request) -> str:
    from app.core.config import settings

    return (getattr(settings, "PUBLIC_API_URL", None) or str(request.base_url)).rstrip("/")


@router.get(S + "/edge/script")
def edge_script(project_id: str, request: Request, platform: str = Query(...), user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return _err(edge.script, platform, _api_base(request), store.settings(user.org_id, project_id))


@router.get(S + "/edge/keys")
def list_keys(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return {"keys": store.keys(user.org_id, project_id)}


@router.post(S + "/edge/keys")
def create_key(project_id: str, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    _project(user, project_id)
    k = store.create_key(user.org_id, project_id, _actor(user))
    return {**k, "note": "Copy the key now. Only a hash is kept, so it cannot be shown again."}


@router.delete(S + "/edge/keys/{key_id}")
def revoke_key(project_id: str, key_id: str, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    _project(user, project_id)
    if not store.revoke_key(user.org_id, project_id, key_id):
        raise HTTPException(status_code=404, detail="Key not found or already revoked.")
    return {"revoked": key_id}


# ------------------------------------------------------------------------------ edge endpoints (edge key, no session)
def _edge(key: Optional[str]) -> Dict[str, Any]:
    k = store.resolve_key(key or "")
    if not k:
        raise HTTPException(status_code=401, detail="Invalid edge key.")
    return k


class ResolveIn(BaseModel):
    url: str = Field(max_length=4000)
    ua: str = Field(default="", max_length=2000)
    ip: Optional[str] = Field(default=None, max_length=64)
    accept: str = Field(default="", max_length=1000)
    probe: Optional[str] = Field(default=None, max_length=500)


@edge_router.post("/resolve")
async def edge_resolve(body: ResolveIn, x_axp_key: Optional[str] = Header(default=None)) -> Response:
    k = await asyncio.to_thread(_edge, x_axp_key)
    d = await service.decide(k["org_id"], k["project_id"], body.url, body.ua, body.ip, accept=body.accept, probe=body.probe)
    out = {"decision": d["decision"], "reason": d["reason"]}
    if d["decision"] == "serve":
        out.update(version_id=d["version_id"], format=d["format"], canonical=d.get("canonical"))
    return Response(service.dumps(out), media_type="application/json", headers={"Cache-Control": "no-store"})


@edge_router.get("/page/{version_id}")
def edge_page(version_id: str, format: str = Query("html", pattern="^(html|markdown)$"),
              x_axp_key: Optional[str] = Header(default=None)) -> Response:
    k = _edge(x_axp_key)
    try:
        text, ctype, v = service.body(k["org_id"], k["project_id"], version_id, format)
    except KeyError:
        raise HTTPException(status_code=404, detail="Version not found.")
    return Response(text, media_type=ctype, headers={"Cache-Control": "public, max-age=31536000, immutable",
                                                     "ETag": f'"{v["artifact_hash"][:32]}"', "X-Agent-Page": version_id})


async def _proxy_origin(origin_url: Optional[str], original: str, ua: str, accept: str) -> Response:
    if not origin_url:
        return Response("Agent Pages: no Origin URL is set for this project.", status_code=502, media_type="text/plain")
    from app.core.security.safe_http import safe_async_client
    from app.core.security.ssrf import is_safe_url

    p = urlsplit(original)
    target = urljoin(origin_url.rstrip("/") + "/", (p.path or "/").lstrip("/")) + (f"?{p.query}" if p.query else "")
    ok, why = await asyncio.to_thread(is_safe_url, target)
    if not ok:
        return Response(f"Agent Pages: origin refused ({why}).", status_code=502, media_type="text/plain")
    try:
        async with safe_async_client(timeout=20, follow_redirects=False) as c:
            r = await c.get(target, headers={"User-Agent": ua, "Accept": accept or "*/*", "X-AXP-Bypass": "1", "Host": p.hostname or ""})
    except httpx.HTTPError as exc:
        return Response(f"Agent Pages: origin unreachable ({exc.__class__.__name__}).", status_code=502, media_type="text/plain")
    keep = {k: v for k, v in r.headers.items() if k.lower() in ("content-type", "location", "last-modified", "etag", "content-language")}
    return Response(r.content, status_code=r.status_code, headers={**keep, "Cache-Control": "private, no-store", "Vary": "User-Agent"})


@edge_router.get("/serve")
async def edge_serve(request: Request, x_axp_key: Optional[str] = Header(default=None)) -> Response:
    """Fastly (mode=signal: 204 means 'use your origin') and CloudFront (mode=proxy: Dristik fetches the origin)."""
    k = await asyncio.to_thread(_edge, x_axp_key)
    h = request.headers
    original = h.get("x-axp-original-url") or ""
    ua, accept, mode = h.get("user-agent") or "", h.get("accept") or "", (h.get("x-axp-mode") or "signal").lower()
    if not original.startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="X-AXP-Original-Url is required.")
    d = await service.decide(k["org_id"], k["project_id"], original, ua, h.get("x-axp-client-ip"), accept=accept, probe=h.get("x-axp-probe"))
    if d["decision"] == "serve":
        text, ctype, _ = await asyncio.to_thread(service.body, k["org_id"], k["project_id"], d["version_id"], d["format"])
        headers = {"X-Agent-Page": d["version_id"], "Vary": "User-Agent, Accept", "Cache-Control": "private, no-store"}
        if d.get("canonical"):
            headers["Link"] = f'<{d["canonical"]}>; rel="canonical"'
        return Response(text if request.method != "HEAD" else b"", media_type=ctype, headers=headers)
    if mode == "proxy":
        settings = await asyncio.to_thread(store.settings, k["org_id"], k["project_id"])
        return await _proxy_origin(settings.get("origin_url"), original, ua, accept)
    return Response(status_code=204, headers={"Cache-Control": "no-store", "X-AXP-Reason": d["reason"]})
