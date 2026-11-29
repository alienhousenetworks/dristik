"""Integration hub API: one org-scoped lifecycle for every catalog provider.

    GET    /integrations/catalog                    providers, modes, fields and this org's status
    GET    /integrations/connections                this org's connections
    POST   /integrations/connections                connect with BYOK or built-in credentials
    GET    /integrations/connections/{id}
    POST   /integrations/connections/{id}/test      live provider verification
    PUT    /integrations/connections/{id}/credentials
    DELETE /integrations/connections/{id}           disconnect (revokes at the provider where supported)
    GET    /integrations/oauth/{provider}/start     where to send the browser for "Connect with X"
    GET    /integrations/usage                      provider usage and built-in credit spend
    GET    /integrations/admin/platform             platform key health (system admins)
    POST   /integrations/admin/platform/{provider}/probe

Every route resolves the organization from the session. Secrets are write-only:
responses never include credential values.
"""
from __future__ import annotations

import json
import logging
import urllib.parse
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.connectors import catalog as cat
from app.connectors import crypto_keyring, gateway, probes
from app.connectors.integration_status import compute_status, mode_of as _mode_of
from app.connectors.base.models import ConnectorCredentials
from app.connectors.store import connector_store
from app.core.config import settings
from app.domain.enums import ConnectorHealthStatus, IntegrationStatus
from app.domain.models import Integration
from app.identity.authorizer import UserIdentity
from app.identity.deps import get_current_user, require_org_context

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/integrations", tags=["Integration Hub"])

MAX_FIELD_LEN = 4096


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _actor(user: UserIdentity) -> str:
    return getattr(user, "user_id", None) or getattr(user, "email", None) or "unknown"


def _require_manager(user: UserIdentity) -> str:
    from app.identity.authorizer import Authorizer

    org_id = require_org_context(user)
    if not Authorizer.can_perform(user, "team:manage") and not Authorizer.can_perform(user, "mission:create"):
        raise HTTPException(status_code=403, detail="You do not have permission to manage integrations.")
    return org_id


def _is_system_admin(user: UserIdentity) -> bool:
    role = str(getattr(getattr(user, "role", None), "value", getattr(user, "role", "")) or "")
    return bool(getattr(user, "is_system", False) or getattr(user, "is_system_admin", False) or role == "system_admin")


def _public_connection(integ: Integration) -> Dict[str, Any]:
    spec = cat.spec_for_connector_type(integ.provider) or cat.get_spec(str((integ.settings or {}).get("catalog_key") or ""))
    s = integ.settings or {}
    creds = connector_store.get_credentials(integ.integration_id)
    stored_fields = sorted((creds.extra or {}).keys()) if creds else []
    return {
        "id": integ.integration_id,
        "provider": spec.key if spec else getattr(integ.provider, "value", str(integ.provider)),
        "label": spec.label if spec else integ.name,
        "name": integ.name,
        "mode": _mode_of(integ),
        "status": compute_status(spec, integ).value,
        "target_url": integ.target_url,
        "connected_at": integ.created_at,
        "last_verified_at": s.get("last_verified_at"),
        "last_sync_ok_at": s.get("last_sync_ok_at"),
        "last_error": s.get("last_error"),
        "verification_message": s.get("verification_message"),
        "model": s.get("model"),
        "property_id": s.get("property_id"),
        # Field names only, so the UI can show what is saved. Values are never returned.
        "stored_fields": stored_fields,
        "secret_hint": s.get("secret_hint"),
    }


def _org_connection(org_id: str, provider_key: str) -> Optional[Integration]:
    spec = cat.get_spec(provider_key)
    if spec is None:
        return None
    matches = [
        i for i in connector_store.list_integrations(org_id)
        if cat.spec_for_connector_type(i.provider) is spec
    ]
    if not matches:
        return None
    return sorted(matches, key=lambda i: i.created_at or "")[-1]


def _owned(org_id: str, integration_id: str) -> Integration:
    integ = connector_store.get_integration_for_org(integration_id, org_id)
    if integ is None:
        raise HTTPException(status_code=404, detail="Integration not found.")
    return integ


def _clean_values(spec: cat.ProviderSpec, values: Dict[str, Any]) -> Dict[str, str]:
    allowed = {f.name: f for f in spec.byok_fields}
    out: Dict[str, str] = {}
    for name, value in (values or {}).items():
        if name not in allowed or value is None:
            continue
        text = str(value).strip()
        if len(text) > MAX_FIELD_LEN:
            raise HTTPException(status_code=400, detail=f"{allowed[name].label} is too long.")
        if text:
            out[name] = text
    missing = [f.label for f in spec.byok_fields if f.required and not out.get(f.name)]
    if missing:
        raise HTTPException(status_code=400, detail="Missing: " + ", ".join(missing))
    return out


def _hint(values: Dict[str, str], spec: cat.ProviderSpec) -> Optional[str]:
    for f in spec.byok_fields:
        if f.secret and values.get(f.name):
            v = values[f.name]
            return f"…{v[-4:]}" if len(v) >= 8 else "saved"
    return None


def _credentials_for(spec: cat.ProviderSpec, mode: str, values: Dict[str, str]) -> ConnectorCredentials:
    if mode == cat.BUILTIN:
        return ConnectorCredentials(provider=spec.connector_type, credential_mode="env")
    return ConnectorCredentials(
        provider=spec.connector_type,
        credential_mode="byok",
        api_key=values.get("api_key"),
        access_token=values.get("access_token"),
        username=values.get("login") or values.get("username") or values.get("consumer_key"),
        app_password=values.get("password") or values.get("app_password") or values.get("consumer_secret"),
        api_url=values.get("site_url") or (f"https://{values['shop']}" if values.get("shop") else None),
        project_id=values.get("project_id"),
        extra=values,
    )


def _values_for_probe(spec: cat.ProviderSpec, integ: Integration) -> Optional[Dict[str, str]]:
    creds = connector_store.get_credentials(integ.integration_id)
    mode = _mode_of(integ)
    if mode == cat.BUILTIN:
        return spec.builtin_values()
    if mode == cat.BYOK:
        return dict((creds.extra or {}) if creds else {})
    return None


def _oauth_token_payload(integ: Integration) -> Dict[str, Any]:
    creds = connector_store.get_credentials(integ.integration_id)
    raw = (creds.api_key or creds.access_token or "") if creds else ""
    if raw and raw.lstrip().startswith("{"):
        try:
            data = json.loads(raw)
            return data if isinstance(data, dict) else {}
        except ValueError:
            return {}
    return {"access_token": raw} if raw else {}


async def _google_oauth_probe(integ: Integration, url: str, label: str) -> probes.ProbeResult:
    payload = _oauth_token_payload(integ)
    token, refresh = payload.get("access_token"), payload.get("refresh_token")
    if not token and not refresh:
        return probes.ProbeResult(False, probes.AUTH_FAILED, f"{label} authorization has no token. Reconnect.")

    async def _call(access: str) -> int:
        async with httpx.AsyncClient(timeout=probes.TIMEOUT) as client:
            res = await client.get(url, headers={"Authorization": f"Bearer {access}"})
            return res.status_code

    status = await _call(token) if token else 401
    if status == 401 and refresh:
        try:
            from app.connectors.google.google_api import refresh_google_access_token
            import asyncio
            new_token = await asyncio.to_thread(refresh_google_access_token, str(refresh))
        except Exception:
            return probes.ProbeResult(False, probes.AUTH_FAILED, f"{label} authorization expired or was revoked. Reconnect.")
        payload["access_token"] = new_token
        creds = connector_store.get_credentials(integ.integration_id)
        if creds is not None:
            creds.api_key = json.dumps(payload)
        status = await _call(new_token)
    if status == 200:
        return probes.ProbeResult(True, probes.OK, f"{label} accepted the authorization.")
    return probes._from_status(status, label)


async def _verify(spec: cat.ProviderSpec, integ: Integration) -> probes.ProbeResult:
    mode = _mode_of(integ)
    if mode in (cat.BYOK, cat.BUILTIN):
        values = _values_for_probe(spec, integ)
        if values is None:
            return probes.ProbeResult(False, probes.INVALID_INPUT, "Built-in credentials are not configured on this deployment.")
        if spec.probe is None:
            return probes.ProbeResult(False, probes.NOT_SUPPORTED, "No live verification is implemented for this provider yet.")
        return await probes.run_probe(spec.probe, values)
    # OAuth connections
    if spec.key == "google_search_console":
        return await _google_oauth_probe(integ, "https://www.googleapis.com/webmasters/v3/sites", "Google Search Console")
    if spec.key == "google_analytics_4":
        return await _google_oauth_probe(
            integ, "https://analyticsadmin.googleapis.com/v1beta/accountSummaries?pageSize=1", "Google Analytics"
        )
    token = _oauth_token_payload(integ).get("access_token") or ""
    if spec.key in ("github", "hubspot"):
        return await probes.run_probe(spec.key, {"api_key": token})
    if spec.key == "webflow":
        return await probes.run_probe("webflow", {"access_token": token})
    if spec.key == "shopify":
        host = (integ.target_url or "").replace("https://", "").replace("http://", "").split("/")[0]
        return await probes.run_probe("shopify", {"shop": host, "access_token": token})
    connector = connector_store.get_connector_for_org(integ.integration_id, integ.org_id)
    if connector is None:
        return probes.ProbeResult(False, probes.UNAVAILABLE, "Connector could not be loaded.")
    health = await connector.test_connection()
    if health.authenticated:
        return probes.ProbeResult(True, probes.OK, health.message or "Provider accepted the authorization.")
    return probes.ProbeResult(False, probes.AUTH_FAILED, health.message or "Provider rejected the authorization.")


def _apply_result(integ: Integration, result: probes.ProbeResult) -> None:
    s = dict(integ.settings or {})
    s["verification_message"] = result.message
    s["last_checked_at"] = _now()
    if result.ok:
        integ.status = ConnectorHealthStatus.CONNECTED
        s["last_verified_at"] = _now()
        s.pop("last_error", None)
        s.pop("last_error_code", None)
        model = result.details.get("model") if isinstance(result.details, dict) else None
        if model and not s.get("model"):
            s["model"] = model
    else:
        s["last_error"] = result.message
        s["last_error_code"] = result.code
        integ.status = {
            probes.AUTH_FAILED: ConnectorHealthStatus.UNAUTHORIZED,
            probes.RATE_LIMITED: ConnectorHealthStatus.DEGRADED,
            probes.UNAVAILABLE: ConnectorHealthStatus.UNAVAILABLE,
        }.get(result.code, ConnectorHealthStatus.ERROR)
    integ.settings = s
    connector_store.persist(integ)


# ---------------------------------------------------------------------------
# Catalog & connections
# ---------------------------------------------------------------------------

@router.get("/catalog")
def get_catalog(user: UserIdentity = Depends(get_current_user)) -> Dict[str, Any]:
    org_id = require_org_context(user)
    providers: List[Dict[str, Any]] = []
    for spec in cat.CATALOG.values():
        integ = _org_connection(org_id, spec.key)
        entry = spec.public()
        entry["status"] = compute_status(spec, integ).value
        entry["connection"] = _public_connection(integ) if integ else None
        providers.append(entry)
    balance = None
    try:
        from app.identity.store import get_store
        balance = get_store().get_credit_balance(org_id)
    except Exception:
        balance = None
    return {
        "providers": providers,
        "categories": ["search", "authority", "ai", "analytics", "crawl", "commerce", "cms", "messaging"],
        "statuses": [s.value for s in IntegrationStatus],
        "credit_balance": balance,
    }


@router.get("/connections")
def list_connections(user: UserIdentity = Depends(get_current_user)) -> Dict[str, Any]:
    org_id = require_org_context(user)
    items = [
        _public_connection(i) for i in connector_store.list_integrations(org_id)
        if cat.spec_for_connector_type(i.provider) is not None
    ]
    return {"connections": items}


class ConnectRequest(BaseModel):
    provider: str
    mode: str = Field(description="byok or builtin. OAuth providers use /integrations/oauth/{provider}/start.")
    values: Dict[str, Any] = Field(default_factory=dict)
    name: Optional[str] = None
    target_url: Optional[str] = None


@router.post("/connections")
async def create_connection(body: ConnectRequest, user: UserIdentity = Depends(get_current_user)) -> Dict[str, Any]:
    org_id = _require_manager(user)
    spec = cat.get_spec(body.provider)
    if spec is None:
        raise HTTPException(status_code=404, detail="Unknown provider.")
    mode = (body.mode or "").lower().strip()
    if mode == cat.OAUTH:
        raise HTTPException(status_code=400, detail="Use the 'Connect with' button: OAuth providers start at /integrations/oauth/{provider}/start.")
    if mode not in spec.modes:
        raise HTTPException(status_code=400, detail=f"{spec.label} does not support {mode} connections.")
    if mode == cat.BUILTIN:
        values = spec.builtin_values()
        if values is None:
            raise HTTPException(status_code=409, detail=f"Built-in {spec.label} is not available on this deployment. Use your own key.")
        clean: Dict[str, str] = {}
    else:
        clean = _clean_values(spec, body.values)
        values = clean

    # Verify with the provider before anything is stored.
    result = await probes.run_probe(spec.probe, values) if spec.probe else probes.ProbeResult(
        False, probes.NOT_SUPPORTED, "No live verification is implemented for this provider yet.")
    if not result.ok:
        connector_store.record_event(
            org_id=org_id, action="CONNECT_ATTEMPT", result=result.code,
            actor_id=_actor(user), details={"provider": spec.key, "mode": mode},
        )
        status_code = 429 if result.code == probes.RATE_LIMITED else 400
        raise HTTPException(status_code=status_code, detail=result.message)

    try:
        creds = _credentials_for(spec, mode, clean)
    except crypto_keyring.CredentialKeyError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    settings_dict: Dict[str, Any] = {
        "catalog_key": spec.key,
        "credential_mode": "env" if mode == cat.BUILTIN else "byok",
        "connected_by": _actor(user),
        "secret_hint": _hint(clean, spec) if mode == cat.BYOK else None,
    }
    if clean.get("model"):
        settings_dict["model"] = clean["model"]
    target = body.target_url or clean.get("site_url") or (f"https://{clean['shop']}" if clean.get("shop") else "") or spec.label

    existing = _org_connection(org_id, spec.key)
    try:
        if existing is not None:
            connector_store.update_credentials(existing.integration_id, creds)
            existing.settings = {**{k: v for k, v in (existing.settings or {}).items()
                                    if k not in ("auth_mode", "oauth_provider", "last_error", "last_error_code", "revoked")},
                                 **settings_dict}
            existing.target_url = target
            integ = existing
        else:
            integ = connector_store.add_integration(
                provider=spec.connector_type, name=body.name or spec.label, target_url=target,
                credentials=creds, org_id=org_id, settings=settings_dict,
            )
    except crypto_keyring.CredentialKeyError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    _apply_result(integ, result)
    connector_store.record_event(
        org_id=org_id, action="CONNECTED", result="VERIFIED", integration_id=integ.integration_id,
        actor_id=_actor(user), details={"provider": spec.key, "mode": mode},
    )
    return {"connection": _public_connection(integ), "verification": result.as_dict()}


@router.get("/connections/{integration_id}")
def get_connection(integration_id: str, user: UserIdentity = Depends(get_current_user)) -> Dict[str, Any]:
    org_id = require_org_context(user)
    return {"connection": _public_connection(_owned(org_id, integration_id))}


@router.post("/connections/{integration_id}/test")
async def test_connection(integration_id: str, user: UserIdentity = Depends(get_current_user)) -> Dict[str, Any]:
    org_id = require_org_context(user)
    integ = _owned(org_id, integration_id)
    spec = cat.spec_for_connector_type(integ.provider)
    if spec is None:
        raise HTTPException(status_code=404, detail="This integration is not managed by the catalog.")
    result = await _verify(spec, integ)
    _apply_result(integ, result)
    connector_store.record_event(
        org_id=org_id, action="TEST", result=result.code, integration_id=integ.integration_id,
        actor_id=_actor(user), details={"provider": spec.key},
    )
    return {"connection": _public_connection(integ), "verification": result.as_dict()}


class CredentialsUpdate(BaseModel):
    mode: Optional[str] = None
    values: Dict[str, Any] = Field(default_factory=dict)


@router.put("/connections/{integration_id}/credentials")
async def update_connection_credentials(
    integration_id: str, body: CredentialsUpdate, user: UserIdentity = Depends(get_current_user),
) -> Dict[str, Any]:
    org_id = _require_manager(user)
    integ = _owned(org_id, integration_id)
    spec = cat.spec_for_connector_type(integ.provider)
    if spec is None:
        raise HTTPException(status_code=404, detail="This integration is not managed by the catalog.")
    req = ConnectRequest(provider=spec.key, mode=body.mode or _mode_of(integ), values=body.values,
                         target_url=integ.target_url)
    return await create_connection(req, user)


async def _revoke_at_provider(spec: cat.ProviderSpec, integ: Integration) -> Optional[str]:
    """Best-effort token revocation for providers that support it. Returns a note."""
    if _mode_of(integ) != cat.OAUTH:
        return None
    payload = _oauth_token_payload(integ)
    token = payload.get("refresh_token") or payload.get("access_token")
    if not token:
        return None
    try:
        async with httpx.AsyncClient(timeout=probes.TIMEOUT) as client:
            if spec.key in ("google_search_console", "google_analytics_4", "google_business_profile"):
                res = await client.post("https://oauth2.googleapis.com/revoke", data={"token": token})
                return "revoked_at_google" if res.status_code == 200 else f"google_revoke_http_{res.status_code}"
            if spec.key == "github":
                cid = (settings.GITHUB_CLIENT_ID or "").strip()
                sec = (settings.GITHUB_CLIENT_SECRET or "").strip()
                if cid and sec and payload.get("access_token"):
                    res = await client.request(
                        "DELETE", f"https://api.github.com/applications/{cid}/grant",
                        auth=(cid, sec), json={"access_token": payload["access_token"]},
                        headers={"Accept": "application/vnd.github+json"},
                    )
                    return "revoked_at_github" if res.status_code == 204 else f"github_revoke_http_{res.status_code}"
    except httpx.HTTPError as exc:
        return f"revoke_unreachable_{type(exc).__name__}"
    return "local_only"


@router.delete("/connections/{integration_id}")
async def delete_connection(integration_id: str, user: UserIdentity = Depends(get_current_user)) -> Dict[str, Any]:
    org_id = _require_manager(user)
    integ = _owned(org_id, integration_id)
    spec = cat.spec_for_connector_type(integ.provider)
    note = await _revoke_at_provider(spec, integ) if spec else None
    if not connector_store.delete_integration(integ.integration_id):
        raise HTTPException(status_code=404, detail="Integration not found.")
    connector_store.record_event(
        org_id=org_id, action="DISCONNECTED", result="SUCCESS", integration_id=integration_id,
        actor_id=_actor(user), details={"provider": spec.key if spec else None, "provider_revocation": note},
    )
    return {"deleted": True, "provider_revocation": note or "not_applicable"}


# ---------------------------------------------------------------------------
# OAuth start
# ---------------------------------------------------------------------------

@router.get("/oauth/{provider}/start")
def oauth_start(
    provider: str,
    domain: str = "",
    shop: str = "",
    user: UserIdentity = Depends(get_current_user),
) -> Dict[str, Any]:
    _require_manager(user)
    spec = cat.get_spec(provider)
    if spec is None or spec.oauth is None or cat.OAUTH not in spec.modes:
        raise HTTPException(status_code=404, detail="This provider has no OAuth connection.")
    if not spec.oauth_configured():
        raise HTTPException(status_code=503, detail=f"{spec.label} sign-in is not configured on this deployment.")
    if spec.oauth.needs_shop and not shop:
        raise HTTPException(status_code=400, detail="Enter your storename.myshopify.com address first.")
    if spec.oauth.flow == "connector":
        params = {k: v for k, v in {"domain": domain, "shop": shop}.items() if v}
        query = ("?" + urllib.parse.urlencode(params)) if params else ""
        return {"method": "GET", "url": f"/api/v1/connectors/oauth/{spec.oauth.provider}/authorize{query}"}
    return {
        "method": "POST",
        "url": "/api/v1/external-authority/oauth/start",
        "body": {"provider": spec.oauth.provider, "domain": domain},
    }


# ---------------------------------------------------------------------------
# Usage & platform administration
# ---------------------------------------------------------------------------

@router.get("/usage")
def get_usage(days: int = Query(30, ge=1, le=365), user: UserIdentity = Depends(get_current_user)) -> Dict[str, Any]:
    org_id = require_org_context(user)
    return gateway.usage_summary(org_id, days=days)


def _platform_probe_cache() -> Dict[str, Dict[str, Any]]:
    try:
        with connector_store._connect() as conn:
            conn.execute(
                """CREATE TABLE IF NOT EXISTS platform_probe_results (
                    provider TEXT PRIMARY KEY, ok INTEGER NOT NULL, code TEXT NOT NULL,
                    message TEXT NOT NULL, checked_at TEXT NOT NULL)"""
            )
            rows = conn.execute("SELECT provider, ok, code, message, checked_at FROM platform_probe_results").fetchall()
    except Exception:
        return {}
    return {p: {"ok": bool(ok), "code": c, "message": m, "checked_at": t} for p, ok, c, m, t in rows}


@router.get("/admin/platform")
def platform_health(user: UserIdentity = Depends(get_current_user)) -> Dict[str, Any]:
    if not _is_system_admin(user):
        raise HTTPException(status_code=403, detail="System administrators only.")
    cache = _platform_probe_cache()
    providers = []
    for spec in cat.CATALOG.values():
        providers.append({
            "key": spec.key,
            "label": spec.label,
            "category": spec.category,
            "builtin_supported": cat.BUILTIN in spec.modes,
            "builtin_configured": spec.builtin_configured(),
            "oauth_supported": cat.OAUTH in spec.modes,
            "oauth_configured": spec.oauth_configured(),
            "last_platform_probe": cache.get(spec.key),
            "builtin_cost_credits": spec.builtin_cost_credits,
        })
    services = [
        {"key": k, "label": v["label"],
         "configured": all(str(getattr(settings, e, "") or "").strip() for e in v["env"])}
        for k, v in cat.PLATFORM_SERVICES.items()
    ]
    return {
        "providers": providers,
        "platform_services": services,
        "credential_encryption": crypto_keyring.status(),
        "unreadable_connector_rows": connector_store.unreadable_rows,
    }


@router.post("/admin/platform/{provider}/probe")
async def probe_platform_key(provider: str, user: UserIdentity = Depends(get_current_user)) -> Dict[str, Any]:
    if not _is_system_admin(user):
        raise HTTPException(status_code=403, detail="System administrators only.")
    spec = cat.get_spec(provider)
    if spec is None:
        raise HTTPException(status_code=404, detail="Unknown provider.")
    values = spec.builtin_values()
    if values is None or not spec.probe:
        raise HTTPException(status_code=409, detail="No built-in credentials are configured for this provider.")
    result = await probes.run_probe(spec.probe, values)
    _platform_probe_cache()
    with connector_store._connect() as conn:
        conn.execute(
            """INSERT INTO platform_probe_results (provider, ok, code, message, checked_at) VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(provider) DO UPDATE SET ok=excluded.ok, code=excluded.code,
               message=excluded.message, checked_at=excluded.checked_at""",
            (spec.key, int(result.ok), result.code, result.message, _now()),
        )
        conn.commit()
    return {"provider": spec.key, "verification": result.as_dict()}
