"""The unified connector framework.

Every connector goes through the same lifecycle:

    CONNECT → AUTHENTICATE → VALIDATE → DISCOVER → SYNC → NORMALIZE → STORE → MONITOR → REFRESH → DISCONNECT

and reports one of the same health statuses. A connection becomes OPERATIONAL only after live validation calls
against the provider succeed: entering or receiving credentials makes it CONFIGURED, nothing more.

Providers implement a small interface (authenticate, validate, discover, sync, refresh, revoke). The framework owns
everything else: encrypted tenant-owned credentials, OAuth state, HTTP with a fixed host allow-list, token refresh on
expiry or 401, rate-limit back-off, retries, sync history, normalised record storage, health and disconnection.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Sequence, Tuple
from urllib.parse import urlencode, urlparse

import httpx

from app.enterprise_integrations import store

logger = logging.getLogger(__name__)


class Status(str, Enum):
    NOT_CONFIGURED = "NOT_CONFIGURED"   # not connected
    CONFIGURED = "CONFIGURED"           # credentials supplied, not yet verified
    AUTHENTICATING = "AUTHENTICATING"   # sign-in in progress
    VALIDATING = "VALIDATING"           # testing the connection
    OPERATIONAL = "OPERATIONAL"         # verified working
    DEGRADED = "DEGRADED"               # partially working
    UNMEASURED = "UNMEASURED"           # health could not be established (provider unreachable, timeouts)
    FAILED = "FAILED"                   # connection failed (authentication or required checks)
    DISCONNECTED = "DISCONNECTED"       # access revoked


STATUS_MEANING = {
    "NOT_CONFIGURED": "Not connected", "CONFIGURED": "Credentials supplied", "AUTHENTICATING": "Authentication in progress",
    "VALIDATING": "Testing connection", "OPERATIONAL": "Verified working", "DEGRADED": "Partially working",
    "UNMEASURED": "Health not established", "FAILED": "Connection failed", "DISCONNECTED": "Access revoked",
}
STAGES = ["CONNECT", "AUTHENTICATE", "VALIDATE", "DISCOVER", "SYNC", "NORMALIZE", "STORE", "MONITOR", "REFRESH", "DISCONNECT"]
BACKOFF_MIN = [5, 15, 60, 240, 720]
MAX_ATTEMPTS = 3


# ------------------------------------------------------------------------------ errors
class ProviderError(Exception):
    """A provider call failed. kind: auth | rate_limit | unavailable | invalid | not_found | permission."""

    def __init__(self, kind: str, message: str, *, status: Optional[int] = None, retry_after: Optional[float] = None):
        super().__init__(message)
        self.kind, self.status, self.retry_after = kind, status, retry_after


class Invalid(Exception):
    pass


# ------------------------------------------------------------------------------ provider interface
@dataclass
class Record:
    entity: str
    external_id: str
    data: Dict[str, Any]
    occurred_at: Optional[str] = None


@dataclass
class Check:
    check: str
    passed: bool
    detail: str = ""
    required: bool = True

    def public(self) -> Dict[str, Any]:
        return {"check": self.check, "passed": self.passed, "detail": self.detail, "required": self.required}


@dataclass
class OAuthApp:
    authorize_url: str
    token_url: str
    scopes: Sequence[str]
    client_id_env: str
    client_secret_env: str
    scope_sep: str = " "
    extra: Dict[str, str] = field(default_factory=dict)
    scope_param: str = "scope"
    revoke_url: Optional[str] = None
    pkce: bool = False


@dataclass
class Field_:
    key: str
    label: str
    secret: bool = True
    required: bool = True
    help: str = ""
    pattern: Optional[str] = None


class Provider:
    key = ""
    label = ""
    category = ""          # analytics | crm | collaboration
    description = ""
    docs_url = ""
    hosts: Tuple[str, ...] = ()               # exact hosts or ".suffix" entries; nothing else is ever called
    oauth: Optional[OAuthApp] = None
    credential_fields: Tuple[Field_, ...] = ()  # for api-key / server-to-server connections
    entities: Tuple[str, ...] = ()
    operations: Tuple[Tuple[str, str], ...] = ()  # (operation, description) shown in the support matrix
    default_interval_min = 360
    history_days = 90

    # -- configuration
    def oauth_configured(self) -> bool:
        return bool(self.oauth and _setting(self.oauth.client_id_env) and _setting(self.oauth.client_secret_env))

    def auth_types(self) -> List[str]:
        return (["oauth"] if self.oauth else []) + (["credentials"] if self.credential_fields else [])

    def public(self) -> Dict[str, Any]:
        return {"key": self.key, "label": self.label, "category": self.category, "description": self.description, "docs_url": self.docs_url,
                "auth_types": self.auth_types(), "oauth_configured": self.oauth_configured(),
                "oauth_env": [self.oauth.client_id_env, self.oauth.client_secret_env] if self.oauth else [],
                "credential_fields": [{"key": f.key, "label": f.label, "secret": f.secret, "required": f.required, "help": f.help}
                                      for f in self.credential_fields],
                "entities": list(self.entities), "operations": [{"operation": o, "description": d} for o, d in self.operations],
                "default_interval_minutes": self.default_interval_min}

    # -- hooks (override)
    def headers(self, creds: Dict[str, Any]) -> Dict[str, str]:
        return {"Authorization": f"Bearer {creds.get('access_token', '')}"}

    def account_from_token(self, token: Dict[str, Any]) -> Dict[str, Any]:
        return {}

    def credentials_from_token(self, token: Dict[str, Any], prev: Dict[str, Any]) -> Dict[str, Any]:
        out = {**prev, "access_token": token.get("access_token"), "token_type": token.get("token_type")}
        if token.get("refresh_token"):
            out["refresh_token"] = token["refresh_token"]
        return out

    async def credentials_from_fields(self, ctx: "Ctx", fields: Dict[str, str]) -> Dict[str, Any]:
        return dict(fields)

    async def authenticate(self, ctx: "Ctx") -> Dict[str, Any]:
        """Prove the credentials work and return the provider account identity."""
        raise NotImplementedError

    async def validate(self, ctx: "Ctx") -> List[Check]:
        return []

    async def discover(self, ctx: "Ctx") -> Dict[str, Any]:
        return {}

    async def sync(self, ctx: "Ctx", since: Optional[str], until: str) -> List[Record]:
        return []

    async def refresh(self, ctx: "Ctx") -> Optional[Dict[str, Any]]:
        """Return refreshed credentials, or None when the provider's tokens do not expire."""
        if not self.oauth or not ctx.creds.get("refresh_token"):
            return None
        token = await ctx.token_request(self.oauth.token_url, {"grant_type": "refresh_token", "refresh_token": ctx.creds["refresh_token"]})
        return self.credentials_from_token(token, ctx.creds)

    async def revoke(self, ctx: "Ctx") -> bool:
        return False

    def expires_in(self, token: Dict[str, Any]) -> Optional[int]:
        try:
            return int(token.get("expires_in")) if token.get("expires_in") else None
        except (TypeError, ValueError):
            return None


def _setting(name: str) -> str:
    from app.core.config import settings

    return str(getattr(settings, name, None) or os.getenv(name) or "").strip()


# ------------------------------------------------------------------------------ registry
PROVIDERS: Dict[str, Provider] = {}
PROVIDER_MODULES = ("adobe", "hubspot", "salesforce", "slack", "monday")


def register(p: Provider) -> Provider:
    PROVIDERS[p.key] = p
    return p


def provider(key: str) -> Provider:
    _load()
    if key not in PROVIDERS:
        raise KeyError(key)
    return PROVIDERS[key]


def _load() -> None:
    if PROVIDERS:
        return
    import importlib

    for name in PROVIDER_MODULES:  # importing a provider module registers it
        importlib.import_module(f"app.enterprise_integrations.providers.{name}")


def all_providers() -> List[Provider]:
    _load()
    return list(PROVIDERS.values())


# ------------------------------------------------------------------------------ HTTP context
TRANSPORT: Optional[httpx.AsyncBaseTransport] = None  # tests inject a MockTransport


class Ctx:
    def __init__(self, p: Provider, conn: Dict[str, Any], creds: Optional[Dict[str, Any]] = None):
        self.p, self.conn = p, conn
        self.creds = creds if creds is not None else store.unseal(conn.get("credentials_enc"))
        self.refreshed = False
        self.calls = 0
        self.rate_limited = False

    def _host_ok(self, url: str) -> bool:
        u = urlparse(url)
        if u.scheme != "https" or not u.hostname:
            return False
        host = u.hostname.lower()
        extra = tuple(h for h in (self.creds.get("_hosts") or []) if isinstance(h, str))
        return any(host == h or (h.startswith(".") and host.endswith(h)) for h in (*self.p.hosts, *extra))

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=10.0), follow_redirects=False, transport=TRANSPORT)

    async def token_request(self, url: str, data: Dict[str, str], *, basic: bool = False) -> Dict[str, Any]:
        if not self._host_ok(url):
            raise ProviderError("invalid", "Token endpoint is not on the provider's allow-list.")
        assert self.p.oauth is not None
        cid, sec = _setting(self.p.oauth.client_id_env), _setting(self.p.oauth.client_secret_env)
        body = dict(data)
        auth = None
        if basic:
            auth = (cid, sec)
        else:
            body.update({"client_id": cid, "client_secret": sec})
        try:
            async with self.client() as c:
                r = await c.post(url, data=body, auth=auth, headers={"Accept": "application/json"})
        except httpx.HTTPError as exc:
            raise ProviderError("unavailable", f"{self.p.label} token endpoint unreachable: {type(exc).__name__}")
        try:
            payload = r.json()
        except ValueError:
            payload = {}
        if r.status_code >= 400 or (isinstance(payload, dict) and payload.get("ok") is False) or not isinstance(payload, dict):
            err = (payload or {}).get("error") if isinstance(payload, dict) else None
            kind = "auth" if r.status_code in (400, 401) or err in ("invalid_grant", "invalid_client", "invalid_auth") else "unavailable"
            raise ProviderError(kind, f"{self.p.label} rejected the token request ({err or r.status_code}).", status=r.status_code)
        if not payload.get("access_token"):
            raise ProviderError("auth", f"{self.p.label} returned no access token.")
        return payload

    async def request(self, method: str, url: str, *, retries: int = 2, **kw: Any) -> Any:
        if not self._host_ok(url):
            raise ProviderError("invalid", f"Refusing to call {urlparse(url).hostname}: not a {self.p.label} API host.")
        attempt = 0
        extra_headers = kw.pop("headers", None) or {}
        while True:
            attempt += 1
            self.calls += 1
            headers = {"Accept": "application/json", **self.p.headers(self.creds), **extra_headers}
            try:
                async with self.client() as c:
                    r = await c.request(method, url, headers=headers, **kw)
            except httpx.HTTPError as exc:
                if attempt <= retries:
                    await asyncio.sleep(min(2 ** attempt, 8) * (0 if TRANSPORT else 1))
                    continue
                raise ProviderError("unavailable", f"{self.p.label} API unreachable: {type(exc).__name__}")
            if r.status_code == 401 and not self.refreshed and self.creds.get("refresh_token"):
                await self.do_refresh()
                continue
            if r.status_code == 429:
                self.rate_limited = True
                ra = _retry_after(r)
                if attempt <= retries and ra <= 20:
                    await asyncio.sleep(ra * (0 if TRANSPORT else 1))
                    continue
                raise ProviderError("rate_limit", f"{self.p.label} rate limit reached; retry after {int(ra)}s.", status=429, retry_after=ra)
            if r.status_code >= 500:
                if attempt <= retries:
                    await asyncio.sleep(min(2 ** attempt, 8) * (0 if TRANSPORT else 1))
                    continue
                raise ProviderError("unavailable", f"{self.p.label} API error {r.status_code}.", status=r.status_code)
            if r.status_code in (401,):
                raise ProviderError("auth", f"{self.p.label} rejected the credentials (401).", status=401)
            if r.status_code == 403:
                raise ProviderError("permission", f"{self.p.label} denied access (403): check the granted scopes and permissions.", status=403)
            if r.status_code == 404:
                raise ProviderError("not_found", f"{self.p.label} resource not found (404).", status=404)
            if r.status_code >= 400:
                raise ProviderError("invalid", f"{self.p.label} rejected the request ({r.status_code}): {_brief(r)}", status=r.status_code)
            if r.status_code == 204 or not r.content:
                return {}
            try:
                return r.json()
            except ValueError:
                raise ProviderError("invalid", f"{self.p.label} returned a non-JSON response.")

    async def do_refresh(self) -> None:
        """Refresh once across all servers: a provider that rotates refresh tokens rejects the second of two
        simultaneous refreshes, which would mark a healthy connection as needing a new sign-in."""
        from app.data_platform.executions import acquire_lock, release_lock

        self.refreshed = True
        cid = self.conn["connection_id"]
        lock, owner = f"ig_refresh:{cid}", store.new_id("own")
        for _ in range(60):  # longer than the token request timeout
            if acquire_lock(lock, owner, 60):
                break
            await asyncio.sleep(0.5)
        else:
            raise ProviderError("unavailable", f"{self.p.label} credentials are being refreshed by another task.")
        try:
            stored = store.one("SELECT credentials_enc FROM ig_connections WHERE connection_id=?", (cid,)) or {}
            current = store.unseal(stored.get("credentials_enc"))
            if current.get("access_token") and current["access_token"] != self.creds.get("access_token"):
                self.creds = current  # another task refreshed while this one waited
                return
            new = await self.p.refresh(self)
            if new is None:
                raise ProviderError("auth", f"{self.p.label} credentials were rejected and cannot be refreshed; reconnect.")
            self.creds = new
            exp = new.get("_expires_in")
            store.update("ig_connections", "connection_id", cid,
                         {"credentials_enc": store.seal(new), "token_expires_at": store.later(seconds=int(exp)) if exp else None,
                          "updated_at": store.now()}, "credentials_enc IS NOT NULL")  # not after a disconnect
        finally:
            release_lock(lock, owner)
        store.audit(self.conn["org_id"], "credential", "oauth.refreshed", "system", subject=self.conn["connection_id"], provider=self.p.key)


def _retry_after(r: httpx.Response) -> float:
    for k in ("retry-after", "x-ratelimit-reset", "x-rate-limit-reset"):
        v = r.headers.get(k)
        if v:
            try:
                f = float(v)
                return max(1.0, f - time.time()) if f > 1e9 else max(1.0, f)
            except ValueError:
                continue
    return 30.0


def _brief(r: httpx.Response) -> str:
    try:
        d = r.json()
        msg = d.get("message") or d.get("error_description") or d.get("error") or d.get("errors") if isinstance(d, dict) else d
    except ValueError:
        msg = r.text
    return str(msg)[:200]


# ------------------------------------------------------------------------------ connections
def public(c: Dict[str, Any]) -> Dict[str, Any]:
    out = {k: v for k, v in c.items() if k not in ("credentials_enc", "cursor")}
    out["has_credentials"] = bool(c.get("credentials_enc"))
    out["status_meaning"] = STATUS_MEANING.get(c["status"], "")
    try:
        p = provider(c["provider"])
        out["provider_label"], out["category"] = p.label, p.category
    except KeyError:
        out["provider_label"], out["category"] = c["provider"], ""
    return out


def get(org: str, cid: str) -> Dict[str, Any]:
    c = store.one("SELECT * FROM ig_connections WHERE connection_id=? AND org_id=?", (cid, org))
    if not c:
        raise KeyError(cid)
    return c


def list_connections(org: str, provider_key: Optional[str] = None) -> List[Dict[str, Any]]:
    q, a = "SELECT * FROM ig_connections WHERE org_id=?", [org]
    if provider_key:
        q += " AND provider=?"
        a.append(provider_key)
    return [public(c) for c in store.select(q + " ORDER BY created_at DESC", a)]


def _set(cid: str, **data: Any) -> None:
    data["updated_at"] = store.now()
    for k in [k for k in data if k.endswith("_json") is False and isinstance(data[k], (dict, list))]:
        data[k + "_json"] = store.j(data.pop(k))
    store.update("ig_connections", "connection_id", cid, data)


def _check_project(org: str, project_id: Optional[str]) -> None:
    if not project_id:
        return
    from app.workspace.store import ProjectNotFound, get_registry

    try:
        get_registry().get_project(org, project_id)
    except ProjectNotFound:
        raise Invalid("That project is not in your organisation.")


def _new_conn(user: Any, p: Provider, project_id: Optional[str], auth_type: str, settings: Dict[str, Any], status: Status, stage: str) -> str:
    _check_project(user.org_id, project_id)
    cid = store.new_id("igc")
    store.insert("ig_connections", {"connection_id": cid, "org_id": user.org_id, "project_id": project_id, "provider": p.key,
                                    "label": p.label, "auth_type": auth_type, "status": status.value, "stage": stage,
                                    "settings_json": store.j(settings or {}), "sync_interval_minutes": p.default_interval_min,
                                    "created_by": getattr(user, "email", None) or user.user_id, "created_at": store.now(), "updated_at": store.now()})
    store.audit(user.org_id, "connection", "connect.started", getattr(user, "email", "") or user.user_id, subject=cid, provider=p.key, auth=auth_type)
    return cid


# -- CONNECT + AUTHENTICATE (OAuth)
def start_oauth(user: Any, key: str, *, project_id: Optional[str], settings: Dict[str, Any], redirect_uri: str,
                reconnect: Optional[str] = None) -> Dict[str, Any]:
    p = provider(key)
    if not p.oauth:
        raise Invalid(f"{p.label} does not use OAuth sign-in.")
    if not p.oauth_configured():
        raise Invalid(f"{p.label} sign-in is not configured on this server: set {p.oauth.client_id_env} and {p.oauth.client_secret_env}.")
    from app.connectors.oauth_providers import _sign

    if reconnect:
        c = get(user.org_id, reconnect)
        if c["provider"] != key:
            raise Invalid("That connection is for a different provider.")
        cid = reconnect
        _set(cid, status=Status.AUTHENTICATING.value, stage="AUTHENTICATE", status_reason="Waiting for the provider sign-in to finish.")
    else:
        cid = _new_conn(user, p, project_id, "oauth", settings, Status.AUTHENTICATING, "AUTHENTICATE")
    state = _sign({"provider": f"ig:{key}", "connection_id": cid, "org_id": user.org_id, "user_id": user.user_id, "redirect_uri": redirect_uri})
    params = {"client_id": _setting(p.oauth.client_id_env), "redirect_uri": redirect_uri, "state": state, "response_type": "code",
              p.oauth.scope_param: p.oauth.scope_sep.join(p.oauth.scopes), **p.oauth.extra}
    return {"connection_id": cid, "authorize_url": f"{p.oauth.authorize_url}?{urlencode(params)}"}


async def finish_oauth(session_user: Any, code: str, state: str) -> Dict[str, Any]:
    from app.connectors.oauth_providers import _unsign

    saved = _unsign(state)  # signature, 15-minute expiry and single-use nonce
    if not saved.get("provider", "").startswith("ig:"):
        raise Invalid("This sign-in was not started from the Integrations Center.")
    if session_user is None or session_user.user_id != saved.get("user_id") or session_user.org_id != saved.get("org_id"):
        raise Invalid("This connection was not started by the signed-in user in this browser. Start it again from the Integrations Center.")
    org, cid = saved["org_id"], saved["connection_id"]
    c = get(org, cid)
    p = provider(c["provider"])
    ctx = Ctx(p, c, creds={})
    try:
        token = await ctx.token_request(p.oauth.token_url, {"grant_type": "authorization_code", "code": code,  # type: ignore[union-attr]
                                                             "redirect_uri": saved["redirect_uri"]})
    except ProviderError as exc:
        _set(cid, status=Status.FAILED.value, stage="AUTHENTICATE", status_reason=str(exc), last_error=str(exc))
        store.audit(org, "connection", "oauth.exchange_failed", session_user.email, subject=cid, outcome="failed", provider=p.key)
        raise Invalid(str(exc))
    creds = p.credentials_from_token(token, {})
    exp = p.expires_in(token)
    if exp:
        creds["_expires_in"] = exp
    try:
        sealed = store.seal(creds)
    except store.CredentialsUnavailable as exc:
        _set(cid, status=Status.FAILED.value, status_reason=str(exc))
        raise Invalid(str(exc))
    scopes = token.get("scope") or ""
    _set(cid, credentials_enc=sealed, token_expires_at=store.later(seconds=exp) if exp else None, status=Status.CONFIGURED.value,
         stage="AUTHENTICATE", status_reason="Signed in; verifying the connection.",
         scopes_json=store.j(scopes.replace(",", " ").split() if isinstance(scopes, str) else list(scopes or [])),
         account_json=store.j(p.account_from_token(token)), disconnected_at=None, disconnected_by=None)
    store.audit(org, "credential", "oauth.connected", session_user.email, subject=cid, provider=p.key)
    return await verify(org, cid, actor=session_user.email)


# -- CONNECT + AUTHENTICATE (credentials)
async def connect_credentials(user: Any, key: str, *, project_id: Optional[str], fields: Dict[str, str], settings: Dict[str, Any],
                              connection_id: Optional[str] = None) -> Dict[str, Any]:
    import re

    p = provider(key)
    if not p.credential_fields:
        raise Invalid(f"{p.label} connects through OAuth sign-in only.")
    clean: Dict[str, str] = {}
    for f in p.credential_fields:
        v = str(fields.get(f.key) or "").strip()
        if f.required and not v:
            raise Invalid(f"{f.label} is required.")
        if v and f.pattern and not re.fullmatch(f.pattern, v):
            raise Invalid(f"{f.label} is not in the expected format.")
        if len(v) > 4000:
            raise Invalid(f"{f.label} is too long.")
        if v:
            clean[f.key] = v
    if connection_id:
        c = get(user.org_id, connection_id)
        if c["provider"] != key:
            raise Invalid("That connection is for a different provider.")
        cid = connection_id
    else:
        cid = _new_conn(user, p, project_id, "credentials", settings, Status.CONFIGURED, "CONNECT")
    c = get(user.org_id, cid)
    ctx = Ctx(p, c, creds={})
    try:
        creds = await p.credentials_from_fields(ctx, clean)
        sealed = store.seal(creds)
    except ProviderError as exc:
        _set(cid, status=Status.FAILED.value, stage="AUTHENTICATE", status_reason=str(exc), last_error=str(exc))
        store.audit(user.org_id, "credential", "credentials.rejected", user.email, subject=cid, outcome="failed", provider=p.key)
        return public(get(user.org_id, cid))
    except store.CredentialsUnavailable as exc:
        if not connection_id:  # nothing could be stored: do not leave an empty connection behind
            store.delete("ig_connections", "connection_id=? AND org_id=?", (cid, user.org_id))
        raise Invalid(str(exc))
    exp = creds.get("_expires_in")
    _set(cid, credentials_enc=sealed, token_expires_at=store.later(seconds=int(exp)) if exp else None, status=Status.CONFIGURED.value,
         stage="AUTHENTICATE", status_reason="Credentials saved; verifying the connection.", disconnected_at=None, disconnected_by=None)
    store.audit(user.org_id, "credential", "credentials.saved", user.email, subject=cid, provider=p.key, fields=sorted(clean))
    return await verify(user.org_id, cid, actor=user.email)


# -- AUTHENTICATE + VALIDATE + DISCOVER
async def verify(org: str, cid: str, *, actor: str = "system") -> Dict[str, Any]:
    c = get(org, cid)
    if c["status"] == Status.DISCONNECTED.value or not c.get("credentials_enc"):
        raise Invalid("This connection has no credentials; reconnect it.")
    p = provider(c["provider"])
    _set(cid, status=Status.VALIDATING.value, stage="VALIDATE")
    ctx = Ctx(p, c)
    checks: List[Check] = []
    status, reason, discovery = Status.OPERATIONAL, "All validation checks passed.", None
    try:
        account = await p.authenticate(ctx)
        checks.append(Check("authenticate", True, f"Signed in as {account.get('name') or account.get('id') or 'the account'}."))
        _set(cid, account_json=store.j({**(c.get("account") or {}), **account}), stage="VALIDATE")
        checks += await p.validate(ctx)
        _set(cid, stage="DISCOVER")
        discovery = await p.discover(ctx)
        checks.append(Check("discover", True, "Discovered " + ", ".join(f"{len(v)} {k}" for k, v in discovery.items() if isinstance(v, list)) or "ok",
                            required=False))
    except ProviderError as exc:
        checks.append(Check("provider call", False, str(exc)))
        if exc.kind in ("auth", "permission", "invalid", "not_found"):
            status, reason = Status.FAILED, str(exc)
        else:
            status, reason = Status.UNMEASURED, f"Could not reach {p.label} to verify the connection: {exc}"
    if status == Status.OPERATIONAL:
        failed = [x for x in checks if not x.passed]
        if any(x.required for x in failed):
            status, reason = Status.FAILED, "; ".join(x.detail for x in failed if x.required)
        elif failed:
            status, reason = Status.DEGRADED, "Some optional checks failed: " + "; ".join(x.detail for x in failed)
    upd: Dict[str, Any] = {"status": status.value, "status_reason": reason, "checks_json": store.j([x.public() for x in checks]),
                           "last_validated_at": store.now(), "stage": "MONITOR"}
    if discovery is not None:
        upd["discovery_json"] = store.j(discovery)
    if status in (Status.OPERATIONAL, Status.DEGRADED) and not c.get("next_sync_at"):
        upd["next_sync_at"] = store.now()
    if status == Status.FAILED:
        upd["last_error"] = reason
    _set(cid, **upd)
    store.audit(org, "connection", "validate", actor, subject=cid, outcome=status.value.lower(), provider=p.key, calls=ctx.calls)
    return public(get(org, cid))


# -- SYNC + NORMALIZE + STORE + MONITOR
def store_records(c: Dict[str, Any], records: List[Record]) -> Tuple[int, Dict[str, int]]:
    changed, by = 0, {}
    ts = store.now()
    with store.conn() as db:
        for r in records:
            payload = json.dumps(r.data, default=str, sort_keys=True)
            rh = hashlib.sha256(payload.encode()).hexdigest()
            by[r.entity] = by.get(r.entity, 0) + 1
            cur = db.execute("SELECT raw_hash FROM ig_records WHERE connection_id=? AND entity=? AND external_id=?",
                             (c["connection_id"], r.entity, r.external_id)).fetchone()
            if cur and cur[0] == rh:
                db.execute("UPDATE ig_records SET last_seen=? WHERE connection_id=? AND entity=? AND external_id=?",
                           (ts, c["connection_id"], r.entity, r.external_id))
                continue
            changed += 1
            db.execute("INSERT INTO ig_records (org_id, connection_id, provider, entity, external_id, occurred_at, data_json, raw_hash, first_seen, last_seen) "
                       "VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT(connection_id, entity, external_id) DO UPDATE SET occurred_at=excluded.occurred_at, "
                       "data_json=excluded.data_json, raw_hash=excluded.raw_hash, last_seen=excluded.last_seen",
                       (c["org_id"], c["connection_id"], c["provider"], r.entity, r.external_id, r.occurred_at, payload, rh, ts, ts))
    return changed, by


async def sync(org: str, cid: str, *, trigger: str = "manual", actor: str = "system", full: bool = False) -> Dict[str, Any]:
    c = get(org, cid)
    if c["status"] in (Status.DISCONNECTED.value, Status.NOT_CONFIGURED.value, Status.AUTHENTICATING.value) or not c.get("credentials_enc"):
        raise Invalid("Connect and verify this integration before syncing.")
    p = provider(c["provider"])
    prev = store.one("SELECT attempt FROM ig_sync_runs WHERE connection_id=? ORDER BY started_at DESC LIMIT 1", (cid,))
    attempt = (int(prev["attempt"]) + 1) if (prev and trigger == "retry") else 1
    cursor = c.get("cursor") or {}
    since = None if full else cursor.get("since")
    if since is None:
        since = store.later(days=-p.history_days)
    until = store.now()
    rid = store.new_id("igr")
    with store.conn() as db:  # check and start under one lock: two servers must not sync the same connection
        db.execute("BEGIN IMMEDIATE")
        db.execute("UPDATE ig_sync_runs SET status='failed', finished_at=?, error='The worker stopped before the synchronisation finished.' "
                   "WHERE connection_id=? AND status='running' AND started_at<=?", (store.now(), cid, store.later(minutes=-30)))
        if db.execute("SELECT 1 FROM ig_sync_runs WHERE connection_id=? AND status='running'", (cid,)).fetchone():
            raise Invalid("A synchronisation is already running for this connection.")
        db.execute("INSERT INTO ig_sync_runs (run_id, connection_id, org_id, kind, trigger, status, stage, attempt, started_at, window_json) "
                   "VALUES (?,?,?,?,?,'running','SYNC',?,?,?)",
                   (rid, cid, org, "full" if full or not cursor.get("since") else "incremental", trigger, attempt, store.now(),
                    store.j({"since": since, "until": until})))
    _set(cid, stage="SYNC", last_sync_at=store.now())
    ctx = Ctx(p, c)
    try:
        if c.get("token_expires_at") and (store.parse(c["token_expires_at"]) or 0).timestamp() - time.time() < 120 and ctx.creds.get("refresh_token"):  # type: ignore[union-attr]
            await ctx.do_refresh()
        records = await p.sync(ctx, since, until)
        store.update("ig_sync_runs", "run_id", rid, {"stage": "STORE", "records_in": len(records)})
        changed, by = store_records(c, records)
    except ProviderError as exc:
        return _sync_failed(org, c, p, rid, attempt, exc, ctx, actor)
    except Exception as exc:  # noqa: BLE001 - recorded, never swallowed silently
        logger.exception("sync failed for %s", cid)
        return _sync_failed(org, c, p, rid, attempt, ProviderError("unavailable", f"Unexpected error: {type(exc).__name__}"), ctx, actor)
    store.update("ig_sync_runs", "run_id", rid, {"status": "succeeded", "stage": "MONITOR", "finished_at": store.now(), "records_stored": changed,
                                                 "by_entity_json": store.j(by), "rate_limited": int(ctx.rate_limited)})
    status = Status.OPERATIONAL.value if c["status"] in (Status.OPERATIONAL.value, Status.DEGRADED.value, Status.UNMEASURED.value) else c["status"]
    _set(c["connection_id"], status=status, status_reason="Last synchronisation succeeded." if status == Status.OPERATIONAL.value else c.get("status_reason"),
         stage="MONITOR", last_success_at=store.now(), last_error=None, consecutive_failures=0, cursor_json=store.j({**cursor, "since": until}),
         next_sync_at=store.later(minutes=int(c.get("sync_interval_minutes") or p.default_interval_min)))
    store.audit(org, "sync", "sync.succeeded", actor, subject=cid, provider=p.key, records=len(records), changed=changed)
    return store.one("SELECT * FROM ig_sync_runs WHERE run_id=?", (rid,)) or {}


def _sync_failed(org: str, c: Dict[str, Any], p: Provider, rid: str, attempt: int, exc: ProviderError, ctx: Ctx, actor: str) -> Dict[str, Any]:
    fails = int(c.get("consecutive_failures") or 0) + 1
    if exc.kind == "rate_limit":
        retry_at = store.later(seconds=max(60, int(exc.retry_after or 60)))
    else:
        retry_at = store.later(minutes=BACKOFF_MIN[min(fails - 1, len(BACKOFF_MIN) - 1)])
    if exc.kind == "auth":
        status, reason = Status.FAILED.value, f"Authentication failed: {exc}. Reconnect the account."
        retry_at = None
    elif fails >= MAX_ATTEMPTS:
        status, reason = Status.DEGRADED.value, f"{fails} consecutive synchronisations failed; last error: {exc}"
    else:
        status, reason = (c["status"] if c["status"] != Status.VALIDATING.value else Status.UNMEASURED.value), c.get("status_reason")
    store.update("ig_sync_runs", "run_id", rid, {"status": "failed", "finished_at": store.now(), "error": str(exc)[:500],
                                                 "rate_limited": int(ctx.rate_limited or exc.kind == "rate_limit"), "retry_at": retry_at})
    _set(c["connection_id"], status=status, status_reason=reason, last_error=str(exc)[:500], consecutive_failures=fails, next_sync_at=retry_at,
         stage="MONITOR")
    store.audit(org, "sync", "sync.failed", actor, subject=c["connection_id"], outcome="failed", provider=p.key, kind=exc.kind, attempt=attempt)
    return store.one("SELECT * FROM ig_sync_runs WHERE run_id=?", (rid,)) or {}


# -- REFRESH
async def refresh(org: str, cid: str, *, actor: str = "system") -> Dict[str, Any]:
    c = get(org, cid)
    p = provider(c["provider"])
    ctx = Ctx(p, c)
    _set(cid, stage="REFRESH")
    try:
        await ctx.do_refresh()
    except ProviderError as exc:
        status = Status.FAILED.value if exc.kind == "auth" else c["status"]
        _set(cid, status=status, status_reason=f"Token refresh failed: {exc}", last_error=str(exc), stage="MONITOR")
        store.audit(org, "credential", "oauth.refresh_failed", actor, subject=cid, outcome="failed", provider=p.key)
        raise Invalid(f"Token refresh failed: {exc}")
    _set(cid, stage="MONITOR")
    return public(get(org, cid))


# -- DISCONNECT
async def disconnect(org: str, cid: str, *, actor: str, purge: bool = False) -> Dict[str, Any]:
    c = get(org, cid)
    p = provider(c["provider"])
    revoked_at_provider = False
    if c.get("credentials_enc"):
        try:
            revoked_at_provider = await p.revoke(Ctx(p, c))
        except (ProviderError, Exception) as exc:  # noqa: BLE001 - local revocation must still happen
            logger.info("provider revoke failed for %s: %s", cid, exc)
    _set(cid, status=Status.DISCONNECTED.value, stage="DISCONNECT", credentials_enc=None, token_expires_at=None, next_sync_at=None,
         status_reason="Disconnected" + (" and access revoked at the provider." if revoked_at_provider else "; stored credentials were deleted."),
         disconnected_at=store.now(), disconnected_by=actor)
    if purge:
        store.delete("ig_records", "connection_id=? AND org_id=?", (cid, org))
    store.update("ig_slack_subscriptions", "connection_id", cid, {"enabled": 0})
    store.audit(org, "connection", "disconnect", actor, subject=cid, provider=p.key, provider_revoked=revoked_at_provider, purged=purge)
    return public(get(org, cid))


def runs(org: str, cid: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]:
    q, a = "SELECT r.*, c.provider FROM ig_sync_runs r JOIN ig_connections c ON c.connection_id=r.connection_id WHERE r.org_id=?", [org]
    if cid:
        q += " AND r.connection_id=?"
        a.append(cid)
    return store.select(q + " ORDER BY r.started_at DESC LIMIT ?", (*a, min(max(limit, 1), 500)))


def records(org: str, entity: str, *, providers: Optional[Sequence[str]] = None, since: Optional[str] = None, until: Optional[str] = None,
            project_id: Optional[str] = None) -> List[Dict[str, Any]]:
    """Normalised records of operational/degraded connections (disconnected connections' data stays but is labelled)."""
    q = ("SELECT r.provider, r.connection_id, r.external_id, r.occurred_at, r.data_json, r.last_seen FROM ig_records r "
         "JOIN ig_connections c ON c.connection_id=r.connection_id WHERE r.org_id=? AND r.entity=?")
    a: List[Any] = [org, entity]
    if providers:
        q += f" AND r.provider IN ({','.join('?' * len(providers))})"
        a += list(providers)
    if project_id:
        q += " AND (c.project_id=? OR c.project_id IS NULL)"
        a.append(project_id)
    if since:
        q += " AND r.occurred_at>=?"
        a.append(since)
    if until:
        q += " AND r.occurred_at<?"
        a.append(until)
    out = []
    for r in store.select(q, a):
        out.append({**(r.pop("data") or {}), "_provider": r["provider"], "_connection_id": r["connection_id"], "_id": r["external_id"],
                    "_occurred_at": r["occurred_at"], "_last_seen": r["last_seen"]})
    return out


def health(org: str) -> Dict[str, Any]:
    conns = store.select("SELECT provider, status, last_success_at, consecutive_failures FROM ig_connections WHERE org_id=?", (org,))
    by: Dict[str, int] = {}
    for c in conns:
        by[c["status"]] = by.get(c["status"], 0) + 1
    return {"connections": len(conns), "by_status": by, "statuses": STATUS_MEANING}

