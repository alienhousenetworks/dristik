"""Enterprise Integrations Center, OAuth 2.0 authorization server, and BI data feeds (REST and OData v4)."""
from __future__ import annotations

import base64
import json
import os
import time
from typing import Any, Dict, List, Optional
from urllib.parse import urlencode, urlparse

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse, PlainTextResponse, RedirectResponse, Response
from pydantic import BaseModel, Field

from app.enterprise_integrations import alerts, auth, bi_feeds, framework, mcp, store
from app.enterprise_integrations.framework import Invalid
from app.identity.authorization import UserIdentity
from app.identity.deps import get_current_user, get_current_user_optional, require_permission

router = APIRouter(tags=["enterprise-integrations"])
root_router = APIRouter(tags=["oauth-metadata"])
BASE = "/integrations-center"
_read = require_permission("audit:read")
_admin = require_permission("org:manage")


def _origin(request: Request) -> str:
    env = os.getenv("DRISTIK_PUBLIC_API_URL", "").strip().rstrip("/")
    if env:
        return env
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc
    return f"{proto}://{host}"


def _api(request: Request) -> str:
    return _origin(request) + "/api/v1"


def _app_url() -> str:
    from app.core.config import settings

    return (os.getenv("DRISTIK_APP_URL") or settings.FRONTEND_URL or "").rstrip("/")


def _ip(request: Request) -> Optional[str]:
    from app.core.security.client_ip import client_ip

    return client_ip(request) if request.client else None


def _bad(exc: Exception) -> HTTPException:
    if isinstance(exc, KeyError):
        return HTTPException(404, "Not found.")
    if isinstance(exc, store.CredentialsUnavailable):
        return HTTPException(503, str(exc))
    return HTTPException(400, str(exc))


# ============================================================================== Integrations Center
@router.get(BASE + "/overview")
def overview(request: Request, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    conns = framework.list_connections(user.org_id)
    api = _api(request)
    return {"providers": [p.public() for p in framework.all_providers()], "connections": [framework.public(c) for c in conns],
            "health": framework.health(user.org_id),
            "statuses": {s.value: framework.STATUS_MEANING[s] for s in framework.Status}, "stages": list(framework.STAGES),
            "oauth_redirect_uri": api + BASE + "/oauth/callback", "credentials_encryption": _keyring_ready(),
            "mcp": {"endpoint": api + "/mcp", "protocol": "2025-03-26"}, "bi": {"rest": api + "/bi-feeds/v1", "odata": api + "/bi-feeds/v1/odata/{project_id}/"},
            "catalog": {"analytics": ["adobe_analytics"], "crm": ["hubspot", "salesforce"], "collaboration": ["slack", "monday"],
                        "bi": ["looker_studio", "power_bi", "tableau"], "ai_connectivity": ["mcp"], "commerce": []}}


def _keyring_ready() -> Dict[str, Any]:
    try:
        store.seal({"probe": True})
        return {"ready": True}
    except store.CredentialsUnavailable as exc:
        return {"ready": False, "reason": str(exc)}


@router.get(BASE + "/connections")
def connections(provider: Optional[str] = None, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    return {"connections": [framework.public(c) for c in framework.list_connections(user.org_id, provider)]}


@router.get(BASE + "/connections/{cid}")
def connection(cid: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    try:
        c = framework.get(user.org_id, cid)
    except KeyError as exc:
        raise _bad(exc)
    return {"connection": framework.public(c), "runs": framework.runs(user.org_id, cid, 50)}


class OAuthStart(BaseModel):
    provider: str = Field(..., max_length=40)
    project_id: Optional[str] = Field(None, max_length=80)
    settings: Dict[str, Any] = Field(default_factory=dict)
    reconnect: Optional[str] = Field(None, max_length=80)


@router.post(BASE + "/connections/oauth/start")
def oauth_start(body: OAuthStart, request: Request, user: UserIdentity = Depends(_admin)) -> Dict[str, Any]:
    try:
        return framework.start_oauth(user, body.provider, project_id=body.project_id, settings=_settings(body.provider, body.settings),
                                     redirect_uri=_api(request) + BASE + "/oauth/callback", reconnect=body.reconnect)
    except (Invalid, KeyError) as exc:
        raise _bad(exc)


@router.get(BASE + "/oauth/callback")
async def oauth_callback(code: str = Query("", max_length=4000), state: str = Query("", max_length=4000), error: str = Query("", max_length=200),
                         error_description: str = Query("", max_length=500), user: Optional[UserIdentity] = Depends(get_current_user_optional)):
    dest = _app_url() + "/integrations/center"
    if error or not code:
        try:
            from app.connectors.oauth_providers import _unsign

            saved = _unsign(state)
            if user and saved.get("org_id") == user.org_id and saved.get("connection_id"):
                framework._set(saved["connection_id"], status=framework.Status.FAILED.value, stage="AUTHENTICATE",
                               status_reason=f"The provider sign-in was not completed: {error_description or error or 'no code returned'}.")
        except Exception:  # noqa: BLE001
            pass
        return RedirectResponse(f"{dest}?{urlencode({'oauth_error': (error_description or error or 'Sign-in was cancelled.')[:200]})}", 303)
    try:
        c = await framework.finish_oauth(user, code, state)
    except (Invalid, KeyError, HTTPException) as exc:
        return RedirectResponse(f"{dest}?{urlencode({'oauth_error': str(getattr(exc, 'detail', exc))[:200]})}", 303)
    return RedirectResponse(f"{dest}?{urlencode({'connected': c['connection_id'], 'status': c['status']})}", 303)


SETTING_KEYS = {"adobe_analytics": {"rsid", "history_days", "conversion_metric", "company_id"},
                "salesforce": {"sandbox", "lead_landing_page_field", "lead_referrer_field", "contact_landing_page_field", "contact_referrer_field"},
                "hubspot": set(), "monday": {"column_map"}, "slack": set()}


def _settings(provider: str, raw: Dict[str, Any]) -> Dict[str, Any]:
    allowed = SETTING_KEYS.get(provider, set())
    bad = set(raw or {}) - allowed
    if bad:
        raise HTTPException(400, f"Unknown setting(s) for {provider}: {', '.join(sorted(bad))}.")
    if len(json.dumps(raw or {})) > 8000:
        raise HTTPException(400, "Settings are too large.")
    if "history_days" in (raw or {}):
        try:
            if not 1 <= int(raw["history_days"]) <= 730:
                raise ValueError
        except (TypeError, ValueError):
            raise HTTPException(400, "history_days must be between 1 and 730.")
    return dict(raw or {})


class CredentialsBody(BaseModel):
    provider: str = Field(..., max_length=40)
    project_id: Optional[str] = Field(None, max_length=80)
    fields: Dict[str, str] = Field(default_factory=dict)
    settings: Dict[str, Any] = Field(default_factory=dict)
    connection_id: Optional[str] = Field(None, max_length=80)


@router.post(BASE + "/connections/credentials")
async def connect_with_credentials(body: CredentialsBody, user: UserIdentity = Depends(_admin)) -> Dict[str, Any]:
    try:
        c = await framework.connect_credentials(user, body.provider, project_id=body.project_id, fields=body.fields,
                                                settings=_settings(body.provider, body.settings), connection_id=body.connection_id)
    except (Invalid, KeyError, store.CredentialsUnavailable) as exc:
        raise _bad(exc)
    return {"connection": framework.public(c) if "connection_id" in c else c}


@router.post(BASE + "/connections/{cid}/verify")
async def verify(cid: str, user: UserIdentity = Depends(_admin)) -> Dict[str, Any]:
    try:
        framework.get(user.org_id, cid)
        return {"connection": framework.public(await framework.verify(user.org_id, cid, actor=user.email))}
    except (Invalid, KeyError) as exc:
        raise _bad(exc)


class SyncBody(BaseModel):
    full: bool = False


@router.post(BASE + "/connections/{cid}/sync")
async def sync(cid: str, body: SyncBody = Body(default_factory=SyncBody), user: UserIdentity = Depends(_admin)) -> Dict[str, Any]:
    try:
        return await framework.sync(user.org_id, cid, trigger="manual", actor=user.email, full=body.full)
    except (Invalid, KeyError) as exc:
        raise _bad(exc)


@router.post(BASE + "/connections/{cid}/refresh")
async def refresh(cid: str, user: UserIdentity = Depends(_admin)) -> Dict[str, Any]:
    try:
        return {"connection": framework.public(await framework.refresh(user.org_id, cid, actor=user.email))}
    except (Invalid, KeyError) as exc:
        raise _bad(exc)


class DisconnectBody(BaseModel):
    purge: bool = False


@router.post(BASE + "/connections/{cid}/disconnect")
async def disconnect(cid: str, body: DisconnectBody = Body(default_factory=DisconnectBody), user: UserIdentity = Depends(_admin)) -> Dict[str, Any]:
    try:
        return await framework.disconnect(user.org_id, cid, actor=user.email, purge=body.purge)
    except (Invalid, KeyError) as exc:
        raise _bad(exc)


class SettingsBody(BaseModel):
    settings: Optional[Dict[str, Any]] = None
    sync_interval_minutes: Optional[int] = Field(None, ge=15, le=10080)
    label: Optional[str] = Field(None, max_length=120)
    project_id: Optional[str] = Field(None, max_length=80)


@router.patch(BASE + "/connections/{cid}")
async def update_connection(cid: str, body: SettingsBody, user: UserIdentity = Depends(_admin)) -> Dict[str, Any]:
    try:
        c = framework.get(user.org_id, cid)
        upd: Dict[str, Any] = {}
        if body.settings is not None:
            upd["settings_json"] = store.j({**(c.get("settings") or {}), **_settings(c["provider"], body.settings)})
        if body.sync_interval_minutes is not None:
            upd["sync_interval_minutes"] = body.sync_interval_minutes
        if body.label is not None:
            upd["label"] = body.label.strip() or c["label"]
        if body.project_id is not None:
            framework._check_project(user.org_id, body.project_id or None)
            upd["project_id"] = body.project_id or None
        if upd:
            framework._set(cid, **upd)
            store.audit(user.org_id, "connection", "settings.updated", user.email, subject=cid, fields=sorted(upd))
        changed_scope = body.settings is not None and c["status"] not in (framework.Status.DISCONNECTED.value, framework.Status.NOT_CONFIGURED.value)
        if changed_scope and c.get("credentials_enc"):
            return {"connection": framework.public(await framework.verify(user.org_id, cid, actor=user.email))}
        return {"connection": framework.public(framework.get(user.org_id, cid))}
    except (Invalid, KeyError) as exc:
        raise _bad(exc)


@router.get(BASE + "/runs")
def runs(connection_id: Optional[str] = None, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    return {"runs": framework.runs(user.org_id, connection_id, 200)}


@router.get(BASE + "/records/{entity}")
def records(entity: str, connection_id: Optional[str] = None, limit: int = Query(100, ge=1, le=500), user: UserIdentity = Depends(_admin)) -> Dict[str, Any]:
    if entity not in ("analytics_daily", "crm_contact", "crm_company", "crm_deal", "crm_lead", "crm_account", "crm_opportunity", "crm_campaign",
                      "crm_stage", "task", "channel"):
        raise HTTPException(404, "Unknown entity.")
    rows = framework.records(user.org_id, entity)
    if connection_id:
        rows = [r for r in rows if r["_connection_id"] == connection_id]
    return {"entity": entity, "total": len(rows), "records": rows[-limit:][::-1]}


@router.get(BASE + "/attribution")
def attribution(project_id: str = Query(..., max_length=80), days: int = Query(90, ge=1, le=730), user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    from datetime import datetime, timedelta, timezone

    from app.bi import engine
    from app.enterprise_integrations import attribution as attr

    try:
        framework._check_project(user.org_id, project_id)
        engine.check_access(user, user.org_id, ["conversions"])
    except Invalid as exc:
        raise _bad(exc)
    except engine.AccessDenied as exc:
        raise HTTPException(403, str(exc))
    end = datetime.now(timezone.utc) + timedelta(days=1)
    start = end - timedelta(days=days + 1)
    res = attr.crm_rows(user.org_id, project_id, start.isoformat(), end.isoformat())
    by: Dict[str, Dict[str, Any]] = {}
    for r in res["rows"]:
        k = r.get("channel") or "(not set)"
        b = by.setdefault(k, {"channel": k, "leads": 0, "won_deals": 0, "revenue": 0.0})
        if r["kind"] == "lead":
            b["leads"] += 1
        else:
            b["won_deals"] += 1
            b["revenue"] += float(r.get("amount") or 0)
    ai = {}
    for r in res["rows"]:
        if r.get("ai_engine"):
            a = ai.setdefault(r["ai_engine"], {"ai_engine": r["ai_engine"], "leads": 0, "won_deals": 0, "revenue": 0.0})
            a["leads" if r["kind"] == "lead" else "won_deals"] += 1
            a["revenue"] += float(r.get("amount") or 0) if r["kind"] != "lead" else 0
    return {"status": res["status"], "reason": res.get("reason"), "notes": res.get("notes") or [], "last": res.get("last"),
            "by_channel": sorted(by.values(), key=lambda x: -x["revenue"]), "by_ai_engine": list(ai.values()), "days": days}


# ---- Slack
@router.get(BASE + "/slack/{cid}/channels")
def slack_channels(cid: str, user: UserIdentity = Depends(_admin)) -> Dict[str, Any]:
    try:
        c = framework.get(user.org_id, cid)
    except KeyError as exc:
        raise _bad(exc)
    if c["provider"] != "slack":
        raise HTTPException(400, "Not a Slack connection.")
    return {"channels": (c.get("discovery") or {}).get("channels") or [], "team": (c.get("account") or {})}


class SubscriptionBody(BaseModel):
    project_id: str = Field(..., max_length=80)
    connection_id: str = Field(..., max_length=80)
    channel_id: str = Field(..., max_length=40)
    events: List[str] = Field(default_factory=list, max_length=10)
    thresholds: Dict[str, float] = Field(default_factory=dict)
    report_schedule: Optional[str] = Field(None, max_length=10)
    report_id: Optional[str] = Field(None, max_length=80)


@router.get(BASE + "/subscriptions")
def subscriptions(project_id: Optional[str] = None, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    return {"subscriptions": alerts.subscriptions(user.org_id, project_id), "events": alerts.EVENTS, "default_thresholds": alerts.DEFAULT_THRESHOLDS}


@router.post(BASE + "/subscriptions", status_code=201)
def create_subscription(body: SubscriptionBody, user: UserIdentity = Depends(_admin)) -> Dict[str, Any]:
    try:
        return {"subscription": alerts.subscribe(user, project_id=body.project_id, connection_id=body.connection_id, channel_id=body.channel_id,
                                                 events=body.events, thresholds=body.thresholds, report_schedule=body.report_schedule,
                                                 report_id=body.report_id)}
    except (Invalid, KeyError) as exc:
        raise _bad(exc)


class SubPatch(BaseModel):
    enabled: bool


@router.patch(BASE + "/subscriptions/{sid}")
def patch_subscription(sid: str, body: SubPatch, user: UserIdentity = Depends(_admin)) -> Dict[str, Any]:
    try:
        alerts.set_subscription(user.org_id, sid, user.email, enabled=body.enabled)
    except KeyError as exc:
        raise _bad(exc)
    return {"ok": True}


@router.delete(BASE + "/subscriptions/{sid}")
def delete_subscription(sid: str, user: UserIdentity = Depends(_admin)) -> Dict[str, Any]:
    try:
        alerts.set_subscription(user.org_id, sid, user.email, delete=True)
    except KeyError as exc:
        raise _bad(exc)
    return {"ok": True}


@router.post(BASE + "/subscriptions/{sid}/test")
async def test_subscription(sid: str, user: UserIdentity = Depends(_admin)) -> Dict[str, Any]:
    s = store.one("SELECT * FROM ig_slack_subscriptions WHERE subscription_id=? AND org_id=?", (sid, user.org_id))
    if not s:
        raise HTTPException(404, "Not found.")
    alerts._queue(user.org_id, s, "test", sid, {"title": "Dristik test message",
                                                "detail": {"summary": f"Sent by {user.email} to check this channel receives Dristik alerts."}})
    res = await alerts.deliver_pending(user.org_id)
    d = store.one("SELECT status, error FROM ig_deliveries WHERE org_id=? AND ref_id=? AND kind='test' ORDER BY created_at DESC LIMIT 1",
                  (user.org_id, sid)) or {}
    return {"delivered": d.get("status") == "delivered", "status": d.get("status"), "error": d.get("error"), "batch": res}


@router.get(BASE + "/deliveries")
def deliveries(user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    return {"deliveries": alerts.deliveries(user.org_id)}


@router.get(BASE + "/alerts")
def recent_alerts(project_id: Optional[str] = None, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    return {"alerts": alerts.recent_alerts(user.org_id, project_id)}


# ---- monday.com
@router.get(BASE + "/monday/{cid}/boards")
def monday_boards(cid: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    try:
        c = framework.get(user.org_id, cid)
    except KeyError as exc:
        raise _bad(exc)
    if c["provider"] != "monday":
        raise HTTPException(400, "Not a monday.com connection.")
    p = framework.provider("monday")
    d = c.get("discovery") or {}
    boards = [{**b, "mapping": p.mapping(b, ((c.get("settings") or {}).get("column_map") or {}).get(b["id"]))}  # type: ignore[attr-defined]
              for b in d.get("boards") or []]
    return {"boards": boards, "users": d.get("users") or []}


class TaskBody(BaseModel):
    connection_id: str = Field(..., max_length=80)
    project_id: str = Field(..., max_length=80)
    board_id: str = Field(..., max_length=40)
    group_id: Optional[str] = Field(None, max_length=80)
    title: str = Field(..., max_length=255)
    description: str = Field("", max_length=5000)
    source_kind: str = Field(..., max_length=40)
    source_id: str = Field(..., max_length=200)
    status: Optional[str] = Field(None, max_length=60)
    assignee_id: Optional[str] = Field(None, max_length=40)
    due_date: Optional[str] = Field(None, max_length=10)
    link: Optional[str] = Field(None, max_length=300)


@router.post(BASE + "/tasks", status_code=201)
async def create_task(body: TaskBody, user: UserIdentity = Depends(require_permission("audit:create"))) -> Dict[str, Any]:
    if body.link and not body.link.startswith("/"):
        raise HTTPException(400, "link must be a path inside Dristik.")
    try:
        return {"task": await alerts.create_task(user, **body.model_dump())}
    except (Invalid, KeyError) as exc:
        raise _bad(exc)


class TaskPatch(BaseModel):
    status: Optional[str] = Field(None, max_length=60)
    assignee_id: Optional[str] = Field(None, max_length=40)
    due_date: Optional[str] = Field(None, max_length=10)


@router.patch(BASE + "/tasks/{link_id}")
async def update_task(link_id: str, body: TaskPatch, user: UserIdentity = Depends(require_permission("audit:create"))) -> Dict[str, Any]:
    try:
        return {"task": await alerts.update_task(user, link_id, **body.model_dump())}
    except (Invalid, KeyError) as exc:
        raise _bad(exc)


@router.get(BASE + "/tasks")
def tasks(project_id: Optional[str] = None, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    return {"tasks": alerts.task_links(user.org_id, project_id)}


# ---- API keys, OAuth clients, connected clients, logs
class KeyBody(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    scopes: List[str] = Field(default_factory=lambda: ["mcp:read"])
    project_ids: List[str] = Field(default_factory=list, max_length=200)
    role: Optional[str] = Field(None, max_length=20)
    expires_days: int = Field(90, ge=1, le=365)
    rate_per_minute: int = Field(120, ge=10, le=600)
    daily_rows: int = Field(1_000_000, ge=1000, le=20_000_000)


@router.get(BASE + "/api-keys")
def api_keys(user: UserIdentity = Depends(_admin)) -> Dict[str, Any]:
    return {"keys": [auth.public_token(t) for t in auth.list_tokens(user.org_id, ("api_key",))], "scopes": sorted(auth.SCOPES)}


@router.post(BASE + "/api-keys", status_code=201)
def create_api_key(body: KeyBody, user: UserIdentity = Depends(_admin)) -> Dict[str, Any]:
    try:
        return auth.create_api_key(user, **body.model_dump())
    except auth.AuthError as exc:
        raise HTTPException(exc.status, exc.description)


@router.delete(BASE + "/api-keys/{token_id}")
def revoke_api_key(token_id: str, request: Request, user: UserIdentity = Depends(_admin)) -> Dict[str, Any]:
    try:
        auth.revoke_token(user.org_id, token_id, user.email, ip=_ip(request))
    except KeyError as exc:
        raise _bad(exc)
    return {"ok": True}


class ClientBody(BaseModel):
    client_name: str = Field(..., min_length=1, max_length=120)
    redirect_uris: List[str] = Field(..., min_length=1, max_length=10)
    scope: str = Field("bi:read", max_length=100)


@router.get(BASE + "/oauth-clients")
def oauth_clients(user: UserIdentity = Depends(_admin)) -> Dict[str, Any]:
    rows = store.select("SELECT client_id, name, kind, redirect_uris_json, scopes_json, created_by, created_at, disabled_at, software "
                        "FROM ig_oauth_clients WHERE org_id=? ORDER BY created_at DESC", (user.org_id,))
    return {"clients": rows}


@router.post(BASE + "/oauth-clients", status_code=201)
def create_oauth_client(body: ClientBody, user: UserIdentity = Depends(_admin)) -> Dict[str, Any]:
    try:
        return auth.register_client(body.model_dump(), org=user.org_id, actor=user.email, confidential=True)
    except auth.AuthError as exc:
        raise HTTPException(exc.status, exc.description)


@router.delete(BASE + "/oauth-clients/{client_id}")
def disable_oauth_client(client_id: str, user: UserIdentity = Depends(_admin)) -> Dict[str, Any]:
    c = store.one("SELECT * FROM ig_oauth_clients WHERE client_id=? AND org_id=?", (client_id, user.org_id))
    if not c:
        raise HTTPException(404, "Not found.")
    store.update("ig_oauth_clients", "client_id", client_id, {"disabled_at": store.now()})
    n = auth._revoke_where("client_id=? AND org_id=?", (client_id, user.org_id), user.email, "client disabled")
    store.audit(user.org_id, "client", "oauth_client.disabled", user.email, subject=client_id, tokens=n)
    return {"ok": True, "tokens_revoked": n}


@router.get(BASE + "/connected-clients")
def connected_clients(user: UserIdentity = Depends(_admin)) -> Dict[str, Any]:
    return {"clients": auth.connected_clients(user.org_id)}


@router.delete(BASE + "/connected-clients/{family_id}")
def revoke_connected_client(family_id: str, request: Request, user: UserIdentity = Depends(_admin)) -> Dict[str, Any]:
    try:
        auth.revoke_family(user.org_id, family_id, user.email, ip=_ip(request))
    except KeyError as exc:
        raise _bad(exc)
    return {"ok": True}


@router.get(BASE + "/security-log")
def security_log(category: Optional[str] = Query(None, max_length=40), limit: int = Query(200, ge=1, le=1000),
                 user: UserIdentity = Depends(_admin)) -> Dict[str, Any]:
    q, a = "SELECT * FROM ig_events WHERE org_id=?", [user.org_id]
    if category:
        q += " AND category=?"
        a.append(category)
    return {"events": store.select(q + " ORDER BY created_at DESC LIMIT ?", (*a, limit))}


@router.get(BASE + "/export-log")
def export_log(limit: int = Query(200, ge=1, le=1000), user: UserIdentity = Depends(_admin)) -> Dict[str, Any]:
    rows = store.select("SELECT l.*, t.name token_name, t.prefix token_prefix FROM ig_feed_log l LEFT JOIN ig_tokens t ON t.token_id=l.token_id "
                        "WHERE l.org_id=? ORDER BY l.created_at DESC LIMIT ?", (user.org_id, limit))
    return {"exports": rows}


@router.get(BASE + "/mcp")
def mcp_settings(request: Request, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    api = _api(request)
    endpoint = os.getenv("DRISTIK_MCP_PUBLIC_URL", "").strip() or api + "/mcp"
    return {"endpoint": endpoint, "protocol": "2025-03-26", "transport": "Streamable HTTP (JSON-RPC over POST)",
            "auth": {"oauth_metadata": _origin(request) + "/.well-known/oauth-authorization-server",
                     "protected_resource": _origin(request) + "/.well-known/oauth-protected-resource",
                     "methods": ["OAuth 2.0 authorization code with PKCE (dynamic client registration)", "API key with the mcp:read scope"]},
            "tools": [{"name": t["name"], "description": t["description"]} for t in mcp.tool_list()],
            "resources": mcp.resource_templates(),
            "clients": {
                "claude_desktop": {"mcpServers": {"dristik": {"command": "npx", "args": ["-y", "mcp-remote", endpoint, "--header",
                                                                                          "Authorization:Bearer ${DRISTIK_API_KEY}"],
                                                              "env": {"DRISTIK_API_KEY": "dak_..."}}}},
                "claude_custom_connector": {"url": endpoint, "note": "Add as a custom connector; Claude signs in with OAuth."},
                "cursor": {"mcpServers": {"dristik": {"url": endpoint, "headers": {"Authorization": "Bearer dak_..."}}}},
                "chatgpt": {"url": endpoint, "note": "Add as a connector in ChatGPT developer mode; ChatGPT signs in with OAuth."}}}


@router.get(BASE + "/usage")
def usage(user: UserIdentity = Depends(_admin)) -> Dict[str, Any]:
    ids = [t["token_id"] for t in auth.list_tokens(user.org_id, ("api_key",))]
    ids += [r["client_id"] for r in store.select("SELECT DISTINCT client_id FROM ig_tokens WHERE org_id=? AND client_id IS NOT NULL", (user.org_id,))]
    if not ids:
        return {"usage": []}
    day = time.strftime("%Y-%m-%d", time.gmtime())
    rows = store.select(f"SELECT token_id, bucket, requests, rows FROM ig_usage WHERE token_id IN ({','.join('?' * len(ids))}) AND bucket>=? "
                        "ORDER BY bucket DESC LIMIT 2000", (*ids, time.strftime("%Y-%m-%d", time.gmtime(time.time() - 30 * 86400))))
    return {"usage": rows, "today": day}


# ---- BI integrations (settings page)
@router.get(BASE + "/bi")
def bi_settings(request: Request, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    api = _api(request)
    return {"datasets": bi_feeds.catalog(), "schema_versions": bi_feeds.SCHEMA_VERSIONS, "rest": api + "/bi-feeds/v1",
            "odata": api + "/bi-feeds/v1/odata/{project_id}/", "limits": {"max_days": bi_feeds.MAX_DAYS, "page_max": bi_feeds.PAGE_MAX,
                                                                          "odata_page": bi_feeds.ODATA_PAGE},
            "looker_files": list(bi_feeds.LOOKER_FILES),
            "tools": {"looker_studio": {"type": "Community Connector (Apps Script source, deploy to your Google account)", "auth": ["API key", "OAuth 2.0"]},
                      "power_bi": {"type": "OData v4 feed (Get Data → OData feed) or REST via Web connector", "auth": ["Basic: any user name, API key as password",
                                                                                                                     "Bearer API key"],
                                   "incremental_refresh": "Filter the date column with RangeStart/RangeEnd; Dristik applies date filters server-side."},
                      "tableau": {"type": "OData connector (Tableau Desktop and Cloud). Not a native Tableau connector.", "auth": ["Username and password: "
                                                                                                                                  "any user name, API key as password"]}}}


@router.get(BASE + "/bi/looker-connector/{name}")
def looker_file(name: str, request: Request, user: UserIdentity = Depends(_read)) -> PlainTextResponse:
    if name not in bi_feeds.LOOKER_FILES:
        raise HTTPException(404, "Not found.")
    files = bi_feeds.looker_connector(_api(request), _app_url())
    return PlainTextResponse(files[name], headers={"Content-Disposition": f'attachment; filename="{name}"'})


# ============================================================================== OAuth 2.0 authorization server
def _as_meta(request: Request) -> Dict[str, Any]:
    o, api = _origin(request), _api(request)
    return {"issuer": o, "authorization_endpoint": api + "/oauth2/authorize", "token_endpoint": api + "/oauth2/token",
            "registration_endpoint": api + "/oauth2/register", "revocation_endpoint": api + "/oauth2/revoke",
            "scopes_supported": sorted(auth.SCOPES), "response_types_supported": ["code"], "grant_types_supported": ["authorization_code", "refresh_token"],
            "code_challenge_methods_supported": ["S256"], "token_endpoint_auth_methods_supported": ["none", "client_secret_post", "client_secret_basic"],
            "revocation_endpoint_auth_methods_supported": ["none", "client_secret_post", "client_secret_basic"],
            "service_documentation": _app_url() + "/integrations/center?view=mcp"}


@root_router.get("/.well-known/oauth-authorization-server")
def as_metadata(request: Request) -> Dict[str, Any]:
    return _as_meta(request)


@root_router.get("/.well-known/oauth-protected-resource")
@root_router.get("/.well-known/oauth-protected-resource/api/v1/mcp")
def resource_metadata(request: Request) -> Dict[str, Any]:
    return {"resource": os.getenv("DRISTIK_MCP_PUBLIC_URL", "").strip() or _api(request) + "/mcp", "authorization_servers": [_origin(request)],
            "scopes_supported": ["mcp:read"], "bearer_methods_supported": ["header"], "resource_name": "Dristik (read-only)"}


def _oauth_error(exc: auth.AuthError) -> JSONResponse:
    headers = {"Cache-Control": "no-store"}
    if exc.status == 401:
        headers["WWW-Authenticate"] = 'Basic realm="dristik"'
    return JSONResponse({"error": exc.error, "error_description": exc.description}, status_code=exc.status, headers=headers)


def _ip_budget(ip: Optional[str], kind: str, per_hour: int) -> bool:
    bucket = time.strftime("%Y-%m-%dT%H", time.gmtime())
    with store.conn() as c:
        c.execute("INSERT INTO ig_usage (token_id, bucket, requests) VALUES (?,?,1) ON CONFLICT(token_id, bucket) DO UPDATE SET requests=requests+1",
                  (f"{kind}:{ip}", bucket))
        n = c.execute("SELECT requests FROM ig_usage WHERE token_id=? AND bucket=?", (f"{kind}:{ip}", bucket)).fetchone()[0]
    return n <= per_hour


@router.post("/oauth2/register", status_code=201)
async def register(request: Request):
    if not _ip_budget(_ip(request), "register", 30):
        return JSONResponse({"error": "slow_down", "error_description": "Too many client registrations from this address."}, status_code=429)
    try:
        meta = await request.json()
        if not isinstance(meta, dict):
            raise ValueError
    except ValueError:
        return JSONResponse({"error": "invalid_client_metadata", "error_description": "Body must be a JSON object."}, status_code=400)
    try:
        return JSONResponse(auth.register_client(meta), status_code=201, headers={"Cache-Control": "no-store"})
    except auth.AuthError as exc:
        return _oauth_error(exc)


AUTH_PARAMS = ("client_id", "redirect_uri", "response_type", "scope", "state", "code_challenge", "code_challenge_method", "resource")


def _params(src: Dict[str, Any]) -> Dict[str, str]:
    return {k: str(src[k])[:2000] for k in AUTH_PARAMS if src.get(k) not in (None, "")}


def _redirect_with(uri: str, **q: Optional[str]) -> str:
    sep = "&" if urlparse(uri).query else "?"
    return uri + sep + urlencode({k: v for k, v in q.items() if v is not None})


@router.get("/oauth2/authorize")
def authorize(request: Request):
    params = _params(dict(request.query_params))
    try:
        auth.validate_authorize(params)
    except auth.AuthError as exc:
        # The redirect URI is not trusted until validated, so errors are shown here rather than redirected.
        return PlainTextResponse(f"Dristik could not start this sign-in: {exc.description}", status_code=400)
    return RedirectResponse(_app_url() + "/oauth/consent?" + urlencode(params), 302)


@router.get("/oauth2/consent")
def consent_details(request: Request, user: UserIdentity = Depends(get_current_user)) -> Dict[str, Any]:
    from app.workspace.store import get_registry

    params = _params(dict(request.query_params))
    try:
        client, scopes = auth.validate_authorize(params)
        token = auth.consent_token(user.user_id, params)
    except auth.AuthError as exc:
        raise HTTPException(exc.status, exc.description)
    if client.get("org_id") and client["org_id"] != user.org_id:
        raise HTTPException(403, "This client belongs to another organisation.")
    projects = [{"project_id": p["project_id"], "name": p.get("name") or p.get("primary_domain"), "domain": p.get("primary_domain")}
                for p in get_registry().list_projects(user.org_id)]
    role = getattr(user.role, "value", user.role)
    return {"client": {"client_id": client["client_id"], "name": client["name"], "kind": client["kind"], "software": client.get("software"),
                       "redirect_host": urlparse(params["redirect_uri"]).netloc, "registered_by_org": bool(client.get("org_id"))},
            "scopes": [{"scope": s, "description": auth.SCOPES[s]} for s in scopes], "projects": projects, "consent_token": token,
            "account": {"email": user.email, "role": role}, "params": params}


class Decision(BaseModel):
    params: Dict[str, str]
    consent_token: str = Field(..., max_length=200)
    approve: bool
    project_ids: List[str] = Field(default_factory=list, max_length=200)


@router.post("/oauth2/consent")
def consent_decision(body: Decision, request: Request, user: UserIdentity = Depends(get_current_user)) -> Dict[str, Any]:
    params = _params(body.params)
    try:
        if not auth.check_consent_token(body.consent_token, user.user_id, params):
            raise auth.AuthError(400, "invalid_request", "The consent screen expired; start the sign-in again from the client.")
        _, scopes = auth.validate_authorize(params)
        if not body.approve:
            store.audit(user.org_id, "client", "oauth.consent_denied", user.email, subject=params.get("client_id"), ip=_ip(request))
            return {"redirect_to": _redirect_with(params["redirect_uri"], error="access_denied", state=params.get("state"))}
        code = auth.issue_code(user, params, scopes, body.project_ids)
    except auth.AuthError as exc:
        raise HTTPException(exc.status, exc.description)
    return {"redirect_to": _redirect_with(params["redirect_uri"], code=code, state=params.get("state"), iss=_origin(request))}


async def _form(request: Request) -> Dict[str, str]:
    """application/x-www-form-urlencoded (RFC 6749) without a multipart dependency; JSON bodies are accepted too."""
    from urllib.parse import parse_qsl

    raw = (await request.body())[:20000]
    if (request.headers.get("content-type") or "").startswith("application/json"):
        try:
            d = json.loads(raw or b"{}")
            return {k: str(v) for k, v in d.items()} if isinstance(d, dict) else {}
        except ValueError:
            return {}
    return {k: v for k, v in parse_qsl(raw.decode("utf-8", "replace"), keep_blank_values=True)}


def _basic(request: Request) -> Optional[tuple]:
    h = request.headers.get("authorization") or ""
    if not h.lower().startswith("basic "):
        return None
    try:
        from urllib.parse import unquote

        cid, _, secret = base64.b64decode(h[6:]).decode().partition(":")
        return (unquote(cid), unquote(secret))
    except ValueError:
        return None


@router.post("/oauth2/token")
async def token(request: Request):
    form = await _form(request)
    if not _ip_budget(_ip(request), "token", 600):
        return JSONResponse({"error": "slow_down", "error_description": "Too many token requests."}, status_code=429)
    try:
        return JSONResponse(auth.exchange(form, _basic(request)), headers={"Cache-Control": "no-store", "Pragma": "no-cache"})
    except auth.AuthError as exc:
        return _oauth_error(exc)


@router.post("/oauth2/revoke")
async def revoke(request: Request):
    form = await _form(request)
    basic = _basic(request)
    cid = (basic[0] if basic else None) or form.get("client_id")
    try:
        if cid:
            client = auth.get_client(cid)
            auth._client_auth(client, (basic[1] if basic else None) or form.get("client_secret"))
        auth.revoke_presented(form.get("token", ""), cid)
    except auth.AuthError as exc:
        return _oauth_error(exc)
    return Response(status_code=200)


# ============================================================================== BI feeds (REST + OData v4)
FEED = "/bi-feeds/v1"


def _feed_principal(request: Request, session: Optional[UserIdentity]) -> auth.Principal:
    tok = auth.credential_from(dict(request.headers))
    try:
        if tok:
            return auth.resolve(tok, "bi:read", ip=_ip(request))
        if session is not None:
            return mcp.principal_for(session)
        raise auth.AuthError(401, "invalid_token", "Send a Dristik API key (bi:read) as a Bearer token, X-API-Key header or Basic password.")
    except auth.AuthError as exc:
        raise bi_feeds.FeedError(exc.status, exc.error, exc.description)


def _feed_err(exc: bi_feeds.FeedError, p: Optional[auth.Principal], client: str, protocol: str, **kw: Any) -> JSONResponse:
    headers = {}
    if exc.status == 401:
        headers["WWW-Authenticate"] = 'Basic realm="Dristik BI feeds", Bearer'
    if exc.status == 429:
        headers["Retry-After"] = "60"
    if p is not None:
        bi_feeds.log(p, None, client, protocol, exc.status, error=exc.message, **kw)
    return JSONResponse({"error": {"code": exc.code, "message": exc.message}}, status_code=exc.status, headers=headers)


def _client(request: Request) -> str:
    return (request.headers.get("user-agent") or "unknown")[:120]


@router.get(FEED + "/whoami")
def feed_whoami(request: Request, session: Optional[UserIdentity] = Depends(get_current_user_optional)):
    try:
        p = _feed_principal(request, session)
    except bi_feeds.FeedError as exc:
        return _feed_err(exc, None, _client(request), "rest")
    return {"kind": p.kind, "name": p.name, "role": p.role, "scopes": p.scopes, "project_ids": p.project_ids or "all",
            "rate_per_minute": p.rate_per_minute, "daily_rows": p.daily_rows, "rows_left_today": auth.rows_left(p)}


@router.get(FEED + "/projects")
def feed_projects(request: Request, session: Optional[UserIdentity] = Depends(get_current_user_optional)):
    try:
        p = _feed_principal(request, session)
        return {"projects": bi_feeds.projects(p)}
    except bi_feeds.FeedError as exc:
        return _feed_err(exc, None, _client(request), "rest")


@router.get(FEED + "/datasets")
def feed_datasets(request: Request, session: Optional[UserIdentity] = Depends(get_current_user_optional)):
    try:
        p = _feed_principal(request, session)
        return {"schema_versions": bi_feeds.SCHEMA_VERSIONS, "datasets": bi_feeds.catalog(p)}
    except bi_feeds.FeedError as exc:
        return _feed_err(exc, None, _client(request), "rest")


@router.get(FEED + "/datasets/{key}/schema")
def feed_schema(key: str, request: Request, version: str = "v1", session: Optional[UserIdentity] = Depends(get_current_user_optional)):
    try:
        _feed_principal(request, session)
        return bi_feeds.schema(key, version)
    except bi_feeds.FeedError as exc:
        return _feed_err(exc, None, _client(request), "rest")


def _tok(offset: int, etag: str, s: str, e: str) -> str:
    return base64.urlsafe_b64encode(json.dumps({"o": offset, "e": etag[:16], "s": s, "d": e}).encode()).decode().rstrip("=")


def _untok(t: str) -> Dict[str, Any]:
    try:
        d = json.loads(base64.urlsafe_b64decode(t + "=" * (-len(t) % 4)))
        if not isinstance(d.get("o"), int) or d["o"] < 0:
            raise ValueError
        return d
    except ValueError:
        raise bi_feeds.FeedError(400, "BadPageToken", "The page token is not valid.")


@router.get(FEED + "/projects/{project_id}/datasets/{key}/rows")
def feed_rows(project_id: str, key: str, request: Request, start: Optional[str] = Query(None, max_length=10), end: Optional[str] = Query(None, max_length=10),
              fields: Optional[str] = Query(None, max_length=2000), page_size: int = Query(1000, ge=1, le=bi_feeds.PAGE_MAX),
              page_token: Optional[str] = Query(None, max_length=500), session: Optional[UserIdentity] = Depends(get_current_user_optional)):
    t0, p = time.monotonic(), None
    try:
        p = _feed_principal(request, session)
        project = bi_feeds.project_for(p, project_id)
        offset = 0
        if page_token:
            tk = _untok(page_token)
            offset, start, end = tk["o"], tk["s"], tk["d"]
        s, e = bi_feeds.resolve_range(start, end)
        out = bi_feeds.compute(p, project, key, s, e)
        if page_token and not out["etag"].startswith(tk["e"]):
            raise bi_feeds.FeedError(409, "DataChanged", "The data changed while paging; start again from the first page.")
        if not page_token and request.headers.get("if-none-match") == f'"{out["etag"]}"':
            return Response(status_code=304, headers={"ETag": f'"{out["etag"]}"'})
        chunk = bi_feeds.page(p, out, offset, page_size, [f.strip() for f in fields.split(",") if f.strip()] if fields else None, key)
        nxt = offset + len(chunk)
        body = {"dataset": key, "schema_version": "v1", "project_id": project_id, "date_range": {"start": s.isoformat(), "end": e.isoformat(),
                                                                                                 "end_exclusive": True},
                "total_rows": len(out["rows"]), "offset": offset, "rows": chunk,
                "next_page_token": _tok(nxt, out["etag"], s.isoformat(), e.isoformat()) if nxt < len(out["rows"]) and chunk else None,
                "freshness": {"last_data_at": out["freshness"], "computed_at": out["computed_at"]}, "coverage": out["coverage"],
                "warnings": out["warnings"]}
        bi_feeds.log(p, None, _client(request), "rest", 200, project_id=project_id, dataset=key, rows=len(chunk), t0=t0)
        return JSONResponse(body, headers={"ETag": f'"{out["etag"]}"', "Cache-Control": "private, max-age=300"})
    except bi_feeds.FeedError as exc:
        return _feed_err(exc, p, _client(request), "rest", project_id=project_id, dataset=key, t0=t0)


# ---- OData v4
ODATA_HEADERS = {"OData-Version": "4.0"}


def _odata_allowed(p: auth.Principal) -> List[str]:
    return [d["key"] for d in bi_feeds.catalog(p) if d["allowed"]]


@router.get(FEED + "/odata/{project_id}")
@router.get(FEED + "/odata/{project_id}/")
def odata_service(project_id: str, request: Request, session: Optional[UserIdentity] = Depends(get_current_user_optional)):
    try:
        p = _feed_principal(request, session)
        bi_feeds.project_for(p, project_id)
    except bi_feeds.FeedError as exc:
        return _feed_err(exc, None, _client(request), "odata")
    base = f"{_api(request)}{FEED}/odata/{project_id}/"
    return JSONResponse({"@odata.context": base + "$metadata", "value": [{"name": bi_feeds.entity_set(k), "kind": "EntitySet", "url": bi_feeds.entity_set(k)}
                                                                        for k in _odata_allowed(p)]},
                        headers={**ODATA_HEADERS, "Content-Type": "application/json;odata.metadata=minimal"})


@router.get(FEED + "/odata/{project_id}/$metadata")
def odata_metadata(project_id: str, request: Request, session: Optional[UserIdentity] = Depends(get_current_user_optional)):
    try:
        p = _feed_principal(request, session)
        bi_feeds.project_for(p, project_id)
    except bi_feeds.FeedError as exc:
        return _feed_err(exc, None, _client(request), "odata")
    return Response(bi_feeds.metadata_xml(_odata_allowed(p)), media_type="application/xml", headers=ODATA_HEADERS)


@router.get(FEED + "/odata/{project_id}/{entity_set}")
def odata_rows(project_id: str, entity_set: str, request: Request, session: Optional[UserIdentity] = Depends(get_current_user_optional)):
    t0, p, key = time.monotonic(), None, bi_feeds.SET_TO_KEY.get(entity_set.split("(")[0])
    q = request.query_params
    try:
        p = _feed_principal(request, session)
        project = bi_feeds.project_for(p, project_id)
        if not key or key not in _odata_allowed(p):
            raise bi_feeds.FeedError(404, "UnknownEntitySet", f"Unknown entity set {entity_set}.")
        unsupported = {k for k in q if k.startswith("$")} - {"$top", "$skip", "$filter", "$select", "$count", "$orderby", "$skiptoken", "$format"}
        if unsupported:
            raise bi_feeds.FeedError(400, "NotImplemented", f"Unsupported query option(s): {', '.join(sorted(unsupported))}.")
        conds = bi_feeds.parse_filter(q.get("$filter"), key)
        fs, fe = bi_feeds.range_from_filter(conds, key)
        s, e = bi_feeds.resolve_range(fs or q.get("start"), fe or q.get("end"))
        out = bi_feeds.compute(p, project, key, s, e)
        rows = bi_feeds.order(bi_feeds.apply_filter(out["rows"], conds), q.get("$orderby"), key)
        skip = int(q.get("$skip") or 0)
        if q.get("$skiptoken"):
            tk = _untok(q["$skiptoken"])
            if not out["etag"].startswith(tk["e"]):
                raise bi_feeds.FeedError(409, "DataChanged", "The data changed while paging; refresh again.")
            skip = tk["o"]
        top = int(q["$top"]) if q.get("$top") else None
        if skip < 0 or (top is not None and top < 0):
            raise bi_feeds.FeedError(400, "BadRequest", "$top and $skip must be non-negative.")
        limit = min(top if top is not None else bi_feeds.ODATA_PAGE, bi_feeds.ODATA_PAGE)
        select = [x.strip() for x in q["$select"].split(",") if x.strip()] if q.get("$select") else None
        chunk = bi_feeds.page(p, {"rows": rows}, skip, limit, (select + ["row_id"]) if select and "row_id" not in select else select, key)
        base = f"{_api(request)}{FEED}/odata/{project_id}/"
        body: Dict[str, Any] = {"@odata.context": f"{base}$metadata#{entity_set}"}
        if (q.get("$count") or "").lower() == "true":
            body["@odata.count"] = len(rows)
        body["value"] = chunk
        end_at = skip + len(chunk)
        if chunk and end_at < len(rows) and (top is None or end_at < skip + top):
            nq = {k: v for k, v in q.items() if k not in ("$skip", "$skiptoken")}
            if top is not None:
                nq["$top"] = str(top - len(chunk))
            nq["$skiptoken"] = _tok(end_at, out["etag"], s.isoformat(), e.isoformat())
            body["@odata.nextLink"] = f"{base}{entity_set}?{urlencode(nq)}"
        bi_feeds.log(p, None, _client(request), "odata", 200, project_id=project_id, dataset=key, rows=len(chunk), t0=t0)
        return JSONResponse(body, headers={**ODATA_HEADERS, "Content-Type": "application/json;odata.metadata=minimal", "ETag": f'W/"{out["etag"]}"'})
    except ValueError:
        return _feed_err(bi_feeds.FeedError(400, "BadRequest", "Invalid $top or $skip."), p, _client(request), "odata", project_id=project_id, dataset=key)
    except bi_feeds.FeedError as exc:
        return _feed_err(exc, p, _client(request), "odata", project_id=project_id, dataset=key, t0=t0)
