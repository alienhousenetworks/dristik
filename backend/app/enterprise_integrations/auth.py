"""Authorisation for machine access: the MCP server and the BI data feeds (Power BI, Tableau, Looker Studio).

Two credential types, one principal model:

* API keys (``dak_…``) created by an organisation admin in the Integrations Center, with scopes, an optional
  project allow-list, a role ceiling, an expiry and a per-minute rate limit.
* OAuth 2.0 access tokens (``dat_…``, one hour) and rotating refresh tokens (``drt_…``, 30 days) from the
  authorisation-code flow with PKCE. Clients either register dynamically (RFC 7591: public clients only, used by
  Claude, ChatGPT and other MCP clients) or are created by an admin (confidential, e.g. a Looker Studio connector).

The organisation is never taken from the request: it comes from the stored token row, which was bound when an
authenticated, signed-in user created the key or approved the consent screen. On every use the issuing user must
still be an active member of that organisation; their current role, capped by the token's ceiling, is what RBAC
sees. Secrets are stored only as SHA-256 hashes.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from app.enterprise_integrations import store

SCOPES = {
    "mcp:read": "Read Dristik intelligence through MCP tools and resources (read-only).",
    "bi:read": "Read BI datasets through the REST, OData and Looker Studio feeds (read-only).",
}
ROLE_ORDER = ["viewer", "auditor", "member", "analyst", "admin", "owner", "system_admin"]
ACCESS_TTL_S = 3600
REFRESH_TTL_DAYS = 30
CODE_TTL_S = 600
MAX_KEY_DAYS = 365


class AuthError(Exception):
    def __init__(self, status: int, error: str, description: str):
        super().__init__(description)
        self.status, self.error, self.description = status, error, description


@dataclass
class Principal:
    org_id: str
    user_id: str
    email: str
    role: str
    scopes: List[str]
    project_ids: List[str]
    token_id: str
    kind: str
    client_id: Optional[str] = None
    name: Optional[str] = None
    rate_per_minute: int = 120
    daily_rows: int = 1_000_000
    extra: Dict[str, Any] = field(default_factory=dict)

    @property
    def actor(self) -> str:
        return f"{self.kind}:{self.token_id}"

    def user(self) -> Any:
        """A UserIdentity carrying the effective role, for the BI engine's dataset permission checks."""
        from app.identity.authorization import UserIdentity

        return UserIdentity(user_id=self.user_id, org_id=self.org_id, email=self.email or self.user_id, role=self.role, auth_provider=self.kind)

    def allows_project(self, project_id: str) -> bool:
        return not self.project_ids or project_id in self.project_ids


def _role(user: Any) -> str:
    r = getattr(user, "role", "viewer")
    return str(getattr(r, "value", r)).lower()


def cap_role(a: str, b: str) -> str:
    ia = ROLE_ORDER.index(a) if a in ROLE_ORDER else 0
    ib = ROLE_ORDER.index(b) if b in ROLE_ORDER else 0
    return ROLE_ORDER[min(ia, ib)]


def _check_scopes(scopes: List[str]) -> List[str]:
    out = sorted({s for s in scopes if s})
    bad = [s for s in out if s not in SCOPES]
    if bad or not out:
        raise AuthError(400, "invalid_scope", f"Unknown or empty scopes: {', '.join(bad) or 'none'}. Allowed: {', '.join(SCOPES)}.")
    return out


def _check_projects(org: str, project_ids: List[str]) -> List[str]:
    from app.workspace.store import ProjectNotFound, get_registry

    out = sorted(set(project_ids or []))
    for pid in out:
        try:
            get_registry().get_project(org, pid)
        except ProjectNotFound:
            raise AuthError(400, "invalid_request", f"Project {pid} is not in this organisation.")
    return out


# ------------------------------------------------------------------------------ API keys
def create_api_key(issuer: Any, *, name: str, scopes: List[str], project_ids: List[str], role: Optional[str] = None,
                   expires_days: int = 90, rate_per_minute: int = 120, daily_rows: int = 1_000_000, ip: Optional[str] = None) -> Dict[str, Any]:
    org = issuer.org_id
    if not (name or "").strip():
        raise AuthError(400, "invalid_request", "Name the key after the tool that will use it.")
    if not 1 <= int(expires_days) <= MAX_KEY_DAYS:
        raise AuthError(400, "invalid_request", f"Keys expire after 1–{MAX_KEY_DAYS} days.")
    if not 10 <= int(rate_per_minute) <= 600:
        raise AuthError(400, "invalid_request", "The rate limit must be 10–600 requests a minute.")
    if not 1000 <= int(daily_rows) <= 10_000_000:
        raise AuthError(400, "invalid_request", "The daily row limit must be 1,000–10,000,000.")
    scopes = _check_scopes(scopes)
    project_ids = _check_projects(org, project_ids)
    own = _role(issuer)
    ceiling = cap_role(role or own, own)  # a key can never exceed its creator
    token = "dak_" + secrets.token_urlsafe(32)
    tid = store.new_id("key")
    store.insert("ig_tokens", {"token_id": tid, "token_hash": store.h(token), "kind": "api_key", "org_id": org, "user_id": issuer.user_id,
                               "email": issuer.email, "role": ceiling, "name": name.strip()[:120], "scopes_json": store.j(scopes),
                               "project_ids_json": store.j(project_ids), "prefix": token[:10], "expires_at": store.later(days=int(expires_days)),
                               "rate_per_minute": int(rate_per_minute), "daily_rows": int(daily_rows), "created_by": issuer.email,
                               "created_at": store.now()})
    store.audit(org, "credential", "api_key.created", issuer.email, subject=tid, ip=ip, scopes=scopes, projects=project_ids, role=ceiling,
                expires_days=int(expires_days))
    return {**public_token(store.one("SELECT * FROM ig_tokens WHERE token_id=?", (tid,)) or {}), "token": token}


def public_token(t: Dict[str, Any]) -> Dict[str, Any]:
    keep = ("token_id", "kind", "name", "client_id", "scopes", "project_ids", "role", "prefix", "expires_at", "revoked_at", "revoked_by",
            "revoke_reason", "last_used_at", "last_ip", "use_count", "rate_per_minute", "daily_rows", "created_by", "created_at", "email", "family_id")
    out = {k: t.get(k) for k in keep}
    exp = store.parse(t.get("expires_at"))
    out["active"] = not t.get("revoked_at") and (exp is None or exp.timestamp() > time.time())
    return out


def list_tokens(org: str, kinds: Tuple[str, ...] = ("api_key", "refresh")) -> List[Dict[str, Any]]:
    marks = ",".join("?" * len(kinds))
    return [public_token(t) for t in store.select(f"SELECT * FROM ig_tokens WHERE org_id=? AND kind IN ({marks}) ORDER BY created_at DESC LIMIT 500",
                                                 (org, *kinds))]


def revoke_token(org: str, token_id: str, actor: str, reason: str = "revoked by an administrator", ip: Optional[str] = None) -> None:
    t = store.one("SELECT * FROM ig_tokens WHERE token_id=? AND org_id=?", (token_id, org))
    if not t:
        raise KeyError(token_id)
    n = _revoke_where("token_id=? AND org_id=?", (token_id, org), actor, reason)
    if t.get("family_id"):
        n += _revoke_where("family_id=? AND org_id=?", (t["family_id"], org), actor, reason)
    store.audit(org, "credential", f"{t['kind']}.revoked", actor, subject=token_id, ip=ip, reason=reason, tokens=n)


def _revoke_where(where: str, args: tuple, actor: str, reason: str) -> int:
    with store.conn() as c:
        return c.execute(f"UPDATE ig_tokens SET revoked_at=?, revoked_by=?, revoke_reason=? WHERE {where} AND revoked_at IS NULL",
                         (store.now(), actor, reason, *args)).rowcount


# ------------------------------------------------------------------------------ principal resolution
def credential_from(headers: Dict[str, str]) -> Optional[str]:
    """Bearer token, HTTP Basic (any user name, the key as password — what Power BI and Tableau OData send) or X-API-Key.
    Keys in query strings are refused because they end up in proxy and access logs."""
    auth = headers.get("authorization") or ""
    if auth.lower().startswith("bearer "):
        return auth[7:].strip() or None
    if auth.lower().startswith("basic "):
        try:
            raw = base64.b64decode(auth[6:].strip()).decode("utf-8")
        except (ValueError, UnicodeDecodeError):
            return None
        return raw.split(":", 1)[1].strip() if ":" in raw else None
    return (headers.get("x-api-key") or "").strip() or None


def resolve(token: Optional[str], scope: str, *, ip: Optional[str] = None, count: bool = True) -> Principal:
    if not token or not token.startswith(("dak_", "dat_")):
        raise AuthError(401, "invalid_token", "Provide a Dristik API key or OAuth access token.")
    t = store.one("SELECT * FROM ig_tokens WHERE token_hash=?", (store.h(token),))
    if not t or t["kind"] not in ("api_key", "access"):
        raise AuthError(401, "invalid_token", "The token is not recognised.")
    if t.get("revoked_at"):
        raise AuthError(401, "invalid_token", "The token was revoked.")
    exp = store.parse(t.get("expires_at"))
    if exp is not None and exp.timestamp() <= time.time():
        raise AuthError(401, "invalid_token", "The token has expired.")
    if scope not in (t.get("scopes") or []):
        store.audit(t["org_id"], "access", "scope.denied", f"{t['kind']}:{t['token_id']}", subject=scope, outcome="denied", ip=ip)
        raise AuthError(403, "insufficient_scope", f"The token does not grant {scope}.")
    from app.identity.store import get_store

    user = get_store().get_user(t["user_id"])
    if user is None or not getattr(user, "is_active", False) or user.org_id != t["org_id"]:
        _revoke_where("token_id=?", (t["token_id"],), "system", "issuing user is no longer an active member")
        store.audit(t["org_id"], "credential", f"{t['kind']}.auto_revoked", "system", subject=t["token_id"], outcome="denied", ip=ip,
                    reason="issuing user removed or deactivated")
        raise AuthError(401, "invalid_token", "The user who issued this token is no longer an active member of the organisation.")
    p = Principal(org_id=t["org_id"], user_id=t["user_id"], email=t.get("email") or "", role=cap_role(t["role"], _role(user)),
                  scopes=t["scopes"] or [], project_ids=t.get("project_ids") or [], token_id=t["token_id"], kind=t["kind"],
                  client_id=t.get("client_id"), name=t.get("name"), rate_per_minute=int(t.get("rate_per_minute") or 120),
                  daily_rows=int(t.get("daily_rows") or 1_000_000))
    if count:
        rate_check(p)
        with store.conn() as c:
            c.execute("UPDATE ig_tokens SET last_used_at=?, last_ip=?, use_count=use_count+1 WHERE token_id=?", (store.now(), ip, t["token_id"]))
    return p


def rate_check(p: Principal) -> None:
    minute = time.strftime("%Y-%m-%dT%H:%M", time.gmtime())
    rid = p.client_id or p.token_id  # all access tokens of one OAuth client share its budget
    with store.conn() as c:
        c.execute("INSERT INTO ig_usage (token_id, bucket, requests) VALUES (?,?,1) ON CONFLICT(token_id, bucket) DO UPDATE SET requests=requests+1",
                  (rid, minute))
        n = c.execute("SELECT requests FROM ig_usage WHERE token_id=? AND bucket=?", (rid, minute)).fetchone()[0]
    if n > p.rate_per_minute:
        if n == p.rate_per_minute + 1:
            store.audit(p.org_id, "access", "rate_limited", p.actor, outcome="denied", limit=p.rate_per_minute)
        raise AuthError(429, "rate_limited", f"Rate limit of {p.rate_per_minute} requests a minute reached; retry after {60 - time.gmtime().tm_sec}s.")


def count_rows(p: Principal, rows: int) -> None:
    day = time.strftime("%Y-%m-%d", time.gmtime())
    rid = p.client_id or p.token_id
    with store.conn() as c:
        c.execute("INSERT INTO ig_usage (token_id, bucket, rows) VALUES (?,?,?) ON CONFLICT(token_id, bucket) DO UPDATE SET rows=rows+?",
                  (rid, day, rows, rows))


def rows_left(p: Principal) -> int:
    day = time.strftime("%Y-%m-%d", time.gmtime())
    r = store.one("SELECT rows FROM ig_usage WHERE token_id=? AND bucket=?", (p.client_id or p.token_id, day))
    return max(0, p.daily_rows - int((r or {}).get("rows") or 0))


# ------------------------------------------------------------------------------ OAuth clients
def _redirect_ok(uri: str) -> bool:
    try:
        u = urlparse(uri)
    except ValueError:
        return False
    if u.fragment or not u.netloc:
        return False
    if u.scheme == "https":
        return True
    return u.scheme == "http" and (u.hostname or "") in ("localhost", "127.0.0.1", "::1")


def register_client(meta: Dict[str, Any], *, org: Optional[str] = None, actor: Optional[str] = None, confidential: bool = False) -> Dict[str, Any]:
    """Dynamic registration (RFC 7591) creates public PKCE clients only; admins may create confidential clients bound to their org."""
    uris = meta.get("redirect_uris") or []
    if not isinstance(uris, list) or not 1 <= len(uris) <= 10 or not all(isinstance(u, str) and _redirect_ok(u) for u in uris):
        raise AuthError(400, "invalid_redirect_uri", "Give 1–10 redirect URIs using https (or http on localhost) without fragments.")
    name = str(meta.get("client_name") or "MCP client").strip()[:120]
    requested = str(meta.get("scope") or "mcp:read").split()
    scopes = _check_scopes(requested)
    cid = "dcl_" + secrets.token_urlsafe(18)
    secret = "dcs_" + secrets.token_urlsafe(32) if confidential else None
    store.insert("ig_oauth_clients", {"client_id": cid, "org_id": org, "name": name, "redirect_uris_json": store.j(uris),
                                      "client_secret_hash": store.h(secret) if secret else None, "kind": "confidential" if confidential else "public",
                                      "scopes_json": store.j(scopes), "created_by": actor, "created_at": store.now(),
                                      "software": str(meta.get("software_id") or "")[:120] or None})
    if org:
        store.audit(org, "client", "oauth_client.created", actor or "system", subject=cid, name=name, kind="confidential" if confidential else "public")
    out = {"client_id": cid, "client_name": name, "redirect_uris": uris, "scope": " ".join(scopes), "grant_types": ["authorization_code", "refresh_token"],
           "response_types": ["code"], "token_endpoint_auth_method": "client_secret_post" if secret else "none",
           "client_id_issued_at": int(time.time())}
    if secret:
        out["client_secret"] = secret
        out["client_secret_expires_at"] = 0
    return out


def get_client(client_id: str) -> Dict[str, Any]:
    c = store.one("SELECT * FROM ig_oauth_clients WHERE client_id=?", (client_id or "",))
    if not c or c.get("disabled_at"):
        raise AuthError(400, "invalid_client", "Unknown or disabled client.")
    return c


def _client_auth(client: Dict[str, Any], secret: Optional[str]) -> None:
    if client["kind"] == "confidential":
        if not secret or not hmac.compare_digest(store.h(secret), client.get("client_secret_hash") or ""):
            raise AuthError(401, "invalid_client", "Client authentication failed.")


# ------------------------------------------------------------------------------ consent form protection
def _secret() -> bytes:
    from app.core.config import settings

    s = settings.AUTH_SECRET or ""
    if len(s) < 32 or s == "dristik-dev-secret-change-me":
        raise AuthError(503, "server_error", "OAuth requires a configured AUTH_SECRET of at least 32 characters.")
    return s.encode()


def consent_token(user_id: str, params: Dict[str, str]) -> str:
    exp = str(int(time.time()) + 600)
    msg = "|".join([user_id, exp] + [f"{k}={params.get(k, '')}" for k in sorted(params)])
    return exp + "." + hmac.new(_secret(), msg.encode(), hashlib.sha256).hexdigest()


def check_consent_token(tok: str, user_id: str, params: Dict[str, str]) -> bool:
    try:
        exp, sig = tok.split(".", 1)
        if int(exp) < time.time():
            return False
    except ValueError:
        return False
    msg = "|".join([user_id, exp] + [f"{k}={params.get(k, '')}" for k in sorted(params)])
    return hmac.compare_digest(sig, hmac.new(_secret(), msg.encode(), hashlib.sha256).hexdigest())


def validate_authorize(params: Dict[str, str]) -> Tuple[Dict[str, Any], List[str]]:
    client = get_client(params.get("client_id", ""))
    if params.get("redirect_uri") not in (client.get("redirect_uris") or []):
        raise AuthError(400, "invalid_request", "redirect_uri does not match a registered URI.")  # never redirect to an unknown URI
    if params.get("response_type") != "code":
        raise AuthError(400, "unsupported_response_type", "Only response_type=code is supported.")
    if client["kind"] == "public" and (params.get("code_challenge_method") != "S256" or len(params.get("code_challenge") or "") < 43):
        raise AuthError(400, "invalid_request", "PKCE with code_challenge_method=S256 is required.")
    scopes = _check_scopes((params.get("scope") or " ".join(client.get("scopes") or [])).split())
    if not set(scopes) <= set(client.get("scopes") or []):
        raise AuthError(400, "invalid_scope", "The client was not registered for these scopes.")
    return client, scopes


def issue_code(user: Any, params: Dict[str, str], scopes: List[str], project_ids: List[str]) -> str:
    client, allowed = validate_authorize(params)
    if not set(scopes) <= set(allowed):
        raise AuthError(400, "invalid_scope", "Scope widened during consent.")
    if client.get("org_id") and client["org_id"] != user.org_id:
        raise AuthError(403, "access_denied", "This client belongs to another organisation.")
    project_ids = _check_projects(user.org_id, project_ids)
    code = secrets.token_urlsafe(32)
    store.insert("ig_oauth_codes", {"code_hash": store.h(code), "client_id": client["client_id"], "org_id": user.org_id, "user_id": user.user_id,
                                    "email": user.email, "role": _role(user), "scopes_json": store.j(scopes), "project_ids_json": store.j(project_ids),
                                    "redirect_uri": params["redirect_uri"], "code_challenge": params.get("code_challenge") or "",
                                    "resource": params.get("resource"), "expires_at": store.later(seconds=CODE_TTL_S)})
    store.audit(user.org_id, "client", "oauth.consent_granted", user.email, subject=client["client_id"], client=client["name"], scopes=scopes,
                projects=project_ids)
    return code


def _issue_pair(org: str, user_id: str, email: str, role: str, scopes: List[str], project_ids: List[str], client: Dict[str, Any],
                family: Optional[str] = None) -> Dict[str, Any]:
    family = family or store.new_id("fam")
    access, refresh = "dat_" + secrets.token_urlsafe(32), "drt_" + secrets.token_urlsafe(40)
    base = {"org_id": org, "user_id": user_id, "email": email, "role": role, "name": client["name"], "client_id": client["client_id"],
            "scopes_json": store.j(scopes), "project_ids_json": store.j(project_ids), "family_id": family, "created_at": store.now(),
            "created_by": email}
    store.insert("ig_tokens", {**base, "token_id": store.new_id("tok"), "token_hash": store.h(access), "kind": "access", "prefix": access[:10],
                               "expires_at": store.later(seconds=ACCESS_TTL_S)})
    store.insert("ig_tokens", {**base, "token_id": store.new_id("ref"), "token_hash": store.h(refresh), "kind": "refresh", "prefix": refresh[:10],
                               "expires_at": store.later(days=REFRESH_TTL_DAYS)})
    return {"access_token": access, "token_type": "Bearer", "expires_in": ACCESS_TTL_S, "refresh_token": refresh, "scope": " ".join(scopes)}


def exchange(form: Dict[str, str], basic: Optional[Tuple[str, str]] = None) -> Dict[str, Any]:
    cid = (basic[0] if basic else None) or form.get("client_id", "")
    client = get_client(cid)
    _client_auth(client, (basic[1] if basic else None) or form.get("client_secret"))
    grant = form.get("grant_type")
    if grant == "authorization_code":
        code = store.one("SELECT * FROM ig_oauth_codes WHERE code_hash=?", (store.h(form.get("code", "")),))
        if not code or code["client_id"] != client["client_id"]:
            raise AuthError(400, "invalid_grant", "The authorisation code is invalid.")
        if code.get("used_at"):
            # replay: revoke everything issued from this code
            _revoke_where("client_id=? AND user_id=? AND org_id=?", (client["client_id"], code["user_id"], code["org_id"]), "system",
                          "authorisation code replayed")
            store.audit(code["org_id"], "client", "oauth.code_replayed", client["client_id"], outcome="denied")
            raise AuthError(400, "invalid_grant", "The authorisation code was already used.")
        exp = store.parse(code["expires_at"])
        if exp is None or exp.timestamp() <= time.time():
            raise AuthError(400, "invalid_grant", "The authorisation code expired.")
        if form.get("redirect_uri") != code["redirect_uri"]:
            raise AuthError(400, "invalid_grant", "redirect_uri does not match.")
        if code["code_challenge"]:
            verifier = form.get("code_verifier") or ""
            calc = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
            if not 43 <= len(verifier) <= 128 or not hmac.compare_digest(calc, code["code_challenge"]):
                raise AuthError(400, "invalid_grant", "PKCE verification failed.")
        elif client["kind"] == "public":
            raise AuthError(400, "invalid_grant", "PKCE is required.")
        with store.conn() as c:
            if c.execute("UPDATE ig_oauth_codes SET used_at=? WHERE code_hash=? AND used_at IS NULL", (store.now(), code["code_hash"])).rowcount != 1:
                raise AuthError(400, "invalid_grant", "The authorisation code was already used.")
        out = _issue_pair(code["org_id"], code["user_id"], code.get("email") or "", code["role"], code["scopes"], code["project_ids"], client)
        store.audit(code["org_id"], "client", "oauth.token_issued", client["client_id"], subject=code["user_id"], client=client["name"])
        return out
    if grant == "refresh_token":
        t = store.one("SELECT * FROM ig_tokens WHERE token_hash=? AND kind='refresh'", (store.h(form.get("refresh_token", "")),))
        if not t or t.get("client_id") != client["client_id"]:
            raise AuthError(400, "invalid_grant", "The refresh token is invalid.")
        if t.get("revoked_at"):
            if t.get("revoke_reason") == "rotated":  # reuse of a rotated token: assume theft, end the whole family
                _revoke_where("family_id=?", (t["family_id"],), "system", "refresh token reuse detected")
                store.audit(t["org_id"], "client", "oauth.refresh_reuse", client["client_id"], subject=t["family_id"], outcome="denied")
            raise AuthError(400, "invalid_grant", "The refresh token was revoked.")
        exp = store.parse(t.get("expires_at"))
        if exp is None or exp.timestamp() <= time.time():
            raise AuthError(400, "invalid_grant", "The refresh token expired; sign in again.")
        from app.identity.store import get_store

        user = get_store().get_user(t["user_id"])
        if user is None or not user.is_active or user.org_id != t["org_id"]:
            _revoke_where("family_id=?", (t["family_id"],), "system", "issuing user is no longer an active member")
            raise AuthError(400, "invalid_grant", "The user is no longer an active member of the organisation.")
        scopes = t["scopes"]
        if form.get("scope"):
            narrowed = _check_scopes(form["scope"].split())
            if not set(narrowed) <= set(scopes):
                raise AuthError(400, "invalid_scope", "A refresh cannot widen scopes.")
            scopes = narrowed
        with store.conn() as c:
            if c.execute("UPDATE ig_tokens SET revoked_at=?, revoked_by='system', revoke_reason='rotated' WHERE token_id=? AND revoked_at IS NULL",
                         (store.now(), t["token_id"])).rowcount != 1:
                raise AuthError(400, "invalid_grant", "The refresh token was already used.")
        return _issue_pair(t["org_id"], t["user_id"], t.get("email") or "", cap_role(t["role"], _role(user)), scopes, t["project_ids"], client,
                           family=t["family_id"])
    raise AuthError(400, "unsupported_grant_type", "Use authorization_code or refresh_token.")


def revoke_presented(token: str, client_id: Optional[str] = None) -> None:
    """RFC 7009: revoking an access or refresh token ends its whole family. Unknown tokens are ignored."""
    t = store.one("SELECT * FROM ig_tokens WHERE token_hash=?", (store.h(token or ""),))
    if not t or (client_id and t.get("client_id") and t["client_id"] != client_id):
        return
    if t.get("family_id"):
        _revoke_where("family_id=?", (t["family_id"],), f"client:{t.get('client_id')}", "revoked by the client")
    else:
        _revoke_where("token_id=?", (t["token_id"],), f"client:{t.get('client_id')}", "revoked by the client")
    store.audit(t["org_id"], "credential", "token.revoked_by_client", f"client:{t.get('client_id')}", subject=t["token_id"])


def connected_clients(org: str) -> List[Dict[str, Any]]:
    """OAuth grants (one per token family) still active for this organisation."""
    rows = store.select("SELECT t.family_id, MAX(t.client_id) client_id, MAX(t.user_id) user_id, MAX(t.email) email, MAX(t.scopes_json) scopes_json, "
                        "MAX(t.project_ids_json) project_ids_json, MIN(t.created_at) first_at, "
                        "MAX(t.last_used_at) last_used_at, SUM(t.use_count) uses, MAX(t.expires_at) expires_at, MAX(c.name) client_name, "
                        "MAX(c.kind) client_kind, MAX(c.software) software FROM ig_tokens t LEFT JOIN ig_oauth_clients c ON c.client_id=t.client_id "
                        "WHERE t.org_id=? AND t.family_id IS NOT NULL AND t.kind='refresh' GROUP BY t.family_id ORDER BY first_at DESC", (org,))
    active = {r["family_id"] for r in store.select("SELECT DISTINCT family_id FROM ig_tokens WHERE org_id=? AND kind='refresh' AND revoked_at IS NULL "
                                                    "AND expires_at>?", (org, store.now()))}
    usage = {r["family_id"]: r for r in store.select("SELECT family_id, MAX(last_used_at) last_used_at, SUM(use_count) uses FROM ig_tokens "
                                                      "WHERE org_id=? AND family_id IS NOT NULL GROUP BY family_id", (org,))}
    for r in rows:
        r["active"] = r["family_id"] in active
        u = usage.get(r["family_id"]) or {}
        r["last_used_at"], r["uses"] = u.get("last_used_at"), u.get("uses") or 0
    return rows


def revoke_family(org: str, family_id: str, actor: str, ip: Optional[str] = None) -> None:
    if not store.one("SELECT 1 x FROM ig_tokens WHERE family_id=? AND org_id=?", (family_id, org)):
        raise KeyError(family_id)
    n = _revoke_where("family_id=? AND org_id=?", (family_id, org), actor, "access removed by an administrator")
    store.audit(org, "client", "oauth.grant_revoked", actor, subject=family_id, ip=ip, tokens=n)
