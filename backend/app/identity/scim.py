"""SCIM 2.0 provisioning (RFC 7643/7644) for Okta, Microsoft Entra ID, OneLogin and others.

* Authentication: a per-organization SCIM bearer token (hashed at rest, shown once, revocable).
  Session cookies are not accepted on the SCIM endpoints; the token decides the organization.
* Users are real Dristik members of that organization. ``id`` is the Dristik user id; ``userName``
  is the email. New users start as viewers with an unusable password (they sign in with Google or
  reset their password). Deactivation (``active: false`` or DELETE) disables sign-in and ends their
  sessions; it never deletes their work.
* Groups are Dristik's assignable roles (admin, analyst, viewer, auditor). Adding a user to a group
  sets that role; removing them returns them to viewer. Groups cannot be created or deleted.
* Owners and system users cannot be changed over SCIM, so an identity provider cannot lock the
  organization out.
"""
from __future__ import annotations

import logging
import re
import secrets
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, Response

from app.domain.enums import UserRole
from app.identity.authorizer import UserIdentity
from app.identity.deps import require_permission

logger = logging.getLogger(__name__)

SCIM_MEDIA = "application/scim+json"
USER_SCHEMA = "urn:ietf:params:scim:schemas:core:2.0:User"
GROUP_SCHEMA = "urn:ietf:params:scim:schemas:core:2.0:Group"
LIST_SCHEMA = "urn:ietf:params:scim:api:messages:2.0:ListResponse"
ERROR_SCHEMA = "urn:ietf:params:scim:api:messages:2.0:Error"
PATCH_SCHEMA = "urn:ietf:params:scim:api:messages:2.0:PatchOp"
ROLE_GROUPS = {UserRole.ADMIN: "Dristik Admins", UserRole.ANALYST: "Dristik Analysts",
               UserRole.VIEWER: "Dristik Viewers", UserRole.AUDITOR: "Dristik Auditors"}
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MAX_PAGE = 200

router = APIRouter(prefix="/scim/v2", tags=["SCIM 2.0 provisioning"])
admin_router = APIRouter(prefix="/orgs/scim", tags=["SCIM 2.0 provisioning"])


# ------------------------------------------------------------------ errors & auth
class ScimError(Exception):
    def __init__(self, status: int, detail: str, scim_type: Optional[str] = None):
        self.status, self.detail, self.scim_type = status, detail, scim_type


def _error(e: ScimError) -> JSONResponse:
    body: Dict[str, Any] = {"schemas": [ERROR_SCHEMA], "status": str(e.status), "detail": e.detail}
    if e.scim_type:
        body["scimType"] = e.scim_type
    return JSONResponse(body, status_code=e.status, media_type=SCIM_MEDIA)


def _ok(body: Any, status: int = 200) -> JSONResponse:
    return JSONResponse(body, status_code=status, media_type=SCIM_MEDIA)


def scim_org(request: Request) -> str:
    """The organization the presented SCIM token belongs to (raises 401 otherwise)."""
    from app.identity.sso import verify_scim_bearer_token

    auth = request.headers.get("authorization") or ""
    token = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
    org_id = verify_scim_bearer_token(token) if token else None
    if not org_id:
        raise ScimError(401, "A valid SCIM bearer token is required.")
    return org_id


def _handle(fn):
    """Run a SCIM handler, turning ScimError into a SCIM error response."""
    import functools
    import inspect

    @functools.wraps(fn)
    async def wrapper(request: Request, **kwargs):
        try:
            org_id = scim_org(request)
            return await fn(request, org_id, **kwargs)
        except ScimError as e:
            return _error(e)
    # FastAPI reads this: request + the path parameters, without org_id (that comes from the token).
    sig = inspect.signature(fn)
    wrapper.__signature__ = sig.replace(parameters=[p for n, p in sig.parameters.items() if n != "org_id"])
    del wrapper.__wrapped__
    return wrapper


# ------------------------------------------------------------------ storage helpers
def _store():
    from app.identity.store import get_store

    return get_store()


def _ext_conn():
    from app.identity.sso import _get_sso_conn

    conn = _get_sso_conn()
    conn.execute("CREATE TABLE IF NOT EXISTS scim_external_ids (org_id TEXT NOT NULL, user_id TEXT NOT NULL, "
                 "external_id TEXT, provisioned_at TEXT NOT NULL, PRIMARY KEY (org_id, user_id))")
    return conn


def _external_ids(org_id: str) -> Dict[str, Optional[str]]:
    conn = _ext_conn()
    try:
        return {r["user_id"]: r["external_id"] for r in conn.execute(
            "SELECT user_id, external_id FROM scim_external_ids WHERE org_id = ?", (org_id,))}
    finally:
        conn.close()


def _set_external_id(org_id: str, user_id: str, external_id: Optional[str]) -> None:
    conn = _ext_conn()
    try:
        with conn:
            conn.execute("INSERT INTO scim_external_ids (org_id, user_id, external_id, provisioned_at) VALUES (?, ?, ?, ?) "
                         "ON CONFLICT(org_id, user_id) DO UPDATE SET external_id = excluded.external_id",
                         (org_id, user_id, external_id, datetime.now(timezone.utc).isoformat()))
    finally:
        conn.close()


def _members(org_id: str) -> List[UserIdentity]:
    """All non-system members including deactivated ones (SCIM must see inactive users)."""
    s = _store()
    rows = s._query("SELECT * FROM users WHERE org_id = ? AND is_system = 0 ORDER BY created_at ASC", (org_id,))
    return [s._identity(r) for r in rows]


def _member(org_id: str, user_id: str) -> UserIdentity:
    u = _store().get_user(user_id)
    if not u or u.org_id != org_id or u.is_system:
        raise ScimError(404, "User not found.")
    return u


def _guard(u: UserIdentity) -> None:
    if u.role == UserRole.OWNER:
        raise ScimError(400, "Organization owners cannot be changed through SCIM. Change them in Dristik.", "mutability")


def _name_parts(full: str) -> Tuple[str, str]:
    parts = (full or "").strip().split(" ", 1)
    return parts[0], (parts[1] if len(parts) > 1 else "")


def _user_resource(u: UserIdentity, base: str, external_id: Optional[str]) -> Dict[str, Any]:
    given, family = _name_parts(u.full_name)
    res: Dict[str, Any] = {
        "schemas": [USER_SCHEMA],
        "id": u.user_id,
        "userName": u.email,
        "name": {"formatted": u.full_name, "givenName": given, "familyName": family},
        "displayName": u.full_name,
        "emails": [{"value": u.email, "type": "work", "primary": True}],
        "active": u.is_active,
        "groups": [{"value": u.role.value, "display": ROLE_GROUPS[u.role]}] if u.role in ROLE_GROUPS else [],
        "roles": [{"value": u.role.value, "primary": True}],
        "meta": {"resourceType": "User", "created": u.created_at, "location": f"{base}/Users/{u.user_id}"},
    }
    if external_id:
        res["externalId"] = external_id
    return res


def _group_resource(role: UserRole, org_id: str, base: str, include_members: bool = True) -> Dict[str, Any]:
    res: Dict[str, Any] = {"schemas": [GROUP_SCHEMA], "id": role.value, "displayName": ROLE_GROUPS[role],
                           "meta": {"resourceType": "Group", "location": f"{base}/Groups/{role.value}"}}
    if include_members:
        res["members"] = [{"value": u.user_id, "display": u.email, "$ref": f"{base}/Users/{u.user_id}"}
                          for u in _members(org_id) if u.role == role and u.is_active]
    return res


def _base(request: Request) -> str:
    return str(request.url_for("scim_service_provider_config")).rsplit("/ServiceProviderConfig", 1)[0]


_FILTER = re.compile(r'^\s*([A-Za-z.]+)\s+eq\s+"([^"]*)"\s*$', re.I)


def _parse_filter(flt: Optional[str]) -> Optional[Tuple[str, str]]:
    if not flt:
        return None
    m = _FILTER.match(flt)
    if not m:
        raise ScimError(400, 'Only filters of the form attribute eq "value" are supported.', "invalidFilter")
    return m.group(1).lower(), m.group(2)


def _page(request: Request, items: List[Any]) -> Dict[str, Any]:
    try:
        start = max(1, int(request.query_params.get("startIndex", 1)))
        count = max(0, min(MAX_PAGE, int(request.query_params.get("count", MAX_PAGE))))
    except ValueError:
        raise ScimError(400, "startIndex and count must be integers.", "invalidValue")
    page = items[start - 1:start - 1 + count]
    return {"schemas": [LIST_SCHEMA], "totalResults": len(items), "startIndex": start, "itemsPerPage": len(page),
            "Resources": page}


def _bool(v: Any) -> bool:
    if isinstance(v, bool):
        return v
    if isinstance(v, str) and v.lower() in ("true", "false"):
        return v.lower() == "true"
    raise ScimError(400, "active must be true or false.", "invalidValue")


def _set_active(u: UserIdentity, active: bool) -> None:
    if active == u.is_active:
        return  # identity providers resend the current state on every sync, for owners too
    _guard(u)
    if active:
        _store().restore_user(u.user_id)
    else:
        _store().deactivate_user(u.user_id)


def _set_name(u: UserIdentity, name: str) -> None:
    name = (name or "").strip()[:120]
    if len(name) >= 2 and name != u.full_name:
        _store()._execute("UPDATE users SET full_name = ? WHERE user_id = ? AND org_id = ?", (name, u.user_id, u.org_id))


def _display_name(body: Dict[str, Any], fallback: str) -> str:
    name = body.get("name") or {}
    joined = " ".join(p for p in (name.get("givenName"), name.get("familyName")) if p)
    return (body.get("displayName") or name.get("formatted") or joined or fallback).strip()


# ------------------------------------------------------------------ discovery
@router.get("/ServiceProviderConfig", name="scim_service_provider_config")
def service_provider_config():
    return _ok({
        "schemas": ["urn:ietf:params:scim:schemas:core:2.0:ServiceProviderConfig"],
        "patch": {"supported": True}, "bulk": {"supported": False, "maxOperations": 0, "maxPayloadSize": 0},
        "filter": {"supported": True, "maxResults": MAX_PAGE}, "changePassword": {"supported": False},
        "sort": {"supported": False}, "etag": {"supported": False},
        "authenticationSchemes": [{"type": "oauthbearertoken", "name": "Bearer token", "primary": True,
                                   "description": "Create a SCIM token in Organisation → SSO / SCIM."}],
    })


@router.get("/ResourceTypes")
def resource_types():
    return _ok({"schemas": [LIST_SCHEMA], "totalResults": 2, "startIndex": 1, "itemsPerPage": 2, "Resources": [
        {"schemas": ["urn:ietf:params:scim:schemas:core:2.0:ResourceType"], "id": "User", "name": "User", "endpoint": "/Users", "schema": USER_SCHEMA},
        {"schemas": ["urn:ietf:params:scim:schemas:core:2.0:ResourceType"], "id": "Group", "name": "Group", "endpoint": "/Groups", "schema": GROUP_SCHEMA},
    ]})


# ------------------------------------------------------------------ users
@router.get("/Users")
@_handle
async def list_users(request: Request, org_id: str):
    flt = _parse_filter(request.query_params.get("filter"))
    ext = _external_ids(org_id)
    base = _base(request)
    users = _members(org_id)
    if flt:
        attr, val = flt
        if attr in ("username", "emails.value", "emails"):
            users = [u for u in users if u.email.lower() == val.strip().lower()]
        elif attr == "externalid":
            users = [u for u in users if ext.get(u.user_id) == val]
        elif attr == "id":
            users = [u for u in users if u.user_id == val]
        else:
            raise ScimError(400, f"Filtering on {attr} is not supported.", "invalidFilter")
    return _ok(_page(request, [_user_resource(u, base, ext.get(u.user_id)) for u in users]))


@router.post("/Users")
@_handle
async def create_user(request: Request, org_id: str):
    body = await _json(request)
    email = str(body.get("userName") or "").strip().lower()
    if not EMAIL_RE.match(email):
        primary = next((e.get("value") for e in body.get("emails") or [] if isinstance(e, dict) and e.get("primary")), None)
        email = str(primary or "").strip().lower()
    if not EMAIL_RE.match(email):
        raise ScimError(400, "userName must be the user's email address.", "invalidValue")
    store = _store()
    if store.email_taken(email):
        raise ScimError(409, "A user with this userName already exists.", "uniqueness")
    name = _display_name(body, email.split("@")[0])
    if len(name) < 2:
        name = email
    # Unusable random password: SCIM users sign in with Google or set a password by reset.
    u = store.create_user(org_id, email, name[:120], secrets.token_urlsafe(32) + "aA1!", UserRole.VIEWER)
    external_id = body.get("externalId")
    _set_external_id(org_id, u.user_id, str(external_id)[:255] if external_id else None)
    if body.get("active") is False:
        store.deactivate_user(u.user_id)
        u = store.get_user(u.user_id)
    logger.info("SCIM provisioned user %s in org %s", u.user_id, org_id)
    return _ok(_user_resource(u, _base(request), external_id), status=201)


@router.get("/Users/{user_id}")
@_handle
async def get_user(request: Request, org_id: str, user_id: str):
    u = _member(org_id, user_id)
    return _ok(_user_resource(u, _base(request), _external_ids(org_id).get(u.user_id)))


@router.put("/Users/{user_id}")
@_handle
async def replace_user(request: Request, org_id: str, user_id: str):
    u = _member(org_id, user_id)
    body = await _json(request)
    new_email = str(body.get("userName") or u.email).strip().lower()
    if new_email != u.email:
        raise ScimError(400, "userName (email) cannot be changed through SCIM.", "mutability")
    if u.role != UserRole.OWNER:
        _set_name(u, _display_name(body, u.full_name))
    if "active" in body:
        _set_active(u, _bool(body["active"]))
    if "externalId" in body:
        _set_external_id(org_id, user_id, str(body["externalId"])[:255] if body["externalId"] else None)
    u = _member(org_id, user_id)
    return _ok(_user_resource(u, _base(request), _external_ids(org_id).get(user_id)))


@router.patch("/Users/{user_id}")
@_handle
async def patch_user(request: Request, org_id: str, user_id: str):
    u = _member(org_id, user_id)
    ops = _operations(await _json(request))
    for op, path, value in ops:
        if op not in ("replace", "add"):
            raise ScimError(400, f"Operation {op} is not supported on users.", "invalidValue")
        changes = {path: value} if path else (value if isinstance(value, dict) else {})
        for key, val in changes.items():
            k = key.lower()
            if k == "active":
                _set_active(u, _bool(val))
            elif k in ("displayname", "name.formatted"):
                _guard(u)
                _set_name(u, str(val))
            elif k in ("name.givenname", "name.familyname"):
                _guard(u)
                given, family = _name_parts(_member(org_id, user_id).full_name)
                _set_name(u, f"{val} {family}".strip() if k.endswith("givenname") else f"{given} {val}".strip())
            elif k == "name" and isinstance(val, dict):
                _guard(u)
                _set_name(u, _display_name({"name": val}, u.full_name))
            elif k == "externalid":
                _set_external_id(org_id, user_id, str(val)[:255] if val else None)
            elif k in ("username", "emails") or k.startswith("emails["):
                if str(val if not isinstance(val, list) else (val[0] or {}).get("value", "")).strip().lower() not in ("", u.email):
                    raise ScimError(400, "userName (email) cannot be changed through SCIM.", "mutability")
            # Unknown attributes (title, locale, etc.) are accepted and ignored, as RFC 7644 allows.
        u = _member(org_id, user_id)
    return _ok(_user_resource(u, _base(request), _external_ids(org_id).get(user_id)))


@router.delete("/Users/{user_id}")
@_handle
async def delete_user(request: Request, org_id: str, user_id: str):
    u = _member(org_id, user_id)
    _set_active(u, False)
    logger.info("SCIM deactivated user %s in org %s", user_id, org_id)
    return Response(status_code=204)


# ------------------------------------------------------------------ groups (= roles)
def _role(group_id: str) -> UserRole:
    try:
        role = UserRole(group_id)
    except ValueError:
        raise ScimError(404, "Group not found.")
    if role not in ROLE_GROUPS:
        raise ScimError(404, "Group not found.")
    return role


@router.get("/Groups")
@_handle
async def list_groups(request: Request, org_id: str):
    flt = _parse_filter(request.query_params.get("filter"))
    roles = list(ROLE_GROUPS)
    if flt:
        attr, val = flt
        if attr == "displayname":
            roles = [r for r in roles if ROLE_GROUPS[r].lower() == val.lower()]
        elif attr == "id":
            roles = [r for r in roles if r.value == val]
        else:
            raise ScimError(400, f"Filtering on {attr} is not supported.", "invalidFilter")
    members = "members" not in (request.query_params.get("excludedAttributes") or "")
    base = _base(request)
    return _ok(_page(request, [_group_resource(r, org_id, base, members) for r in roles]))


@router.get("/Groups/{group_id}")
@_handle
async def get_group(request: Request, org_id: str, group_id: str):
    return _ok(_group_resource(_role(group_id), org_id, _base(request)))


@router.patch("/Groups/{group_id}")
@_handle
async def patch_group(request: Request, org_id: str, group_id: str):
    role = _role(group_id)
    store = _store()
    for op, path, value in _operations(await _json(request)):
        if path and not path.lower().startswith("members"):
            continue  # displayName of a role group is fixed
        if not path:
            if not isinstance(value, dict) or "members" not in value:
                continue
            value = value["members"]
        ids: List[str] = []
        if isinstance(value, dict):
            value = [value]
        if isinstance(value, list):
            ids = [str(m.get("value")) for m in value if isinstance(m, dict) and m.get("value")]
        m = re.search(r'members\[value eq "([^"]+)"\]', path or "", re.I)
        if m:
            ids.append(m.group(1))
        whole_list = isinstance(value, list) if op == "replace" else op == "remove" and value is None
        if whole_list and (path or "members").strip().lower() == "members":
            # "replace members" sends the complete new list and "remove members" empties it, so anybody
            # in the role who is not in the list loses it.
            for member in _members(org_id):
                if member.role == role and member.user_id not in ids:
                    store.update_role(member.user_id, UserRole.VIEWER)
        for uid in ids:
            u = _member(org_id, uid)
            _guard(u)
            if op in ("add", "replace"):
                store.update_role(uid, role)
            elif op == "remove" and u.role == role:
                store.update_role(uid, UserRole.VIEWER)
    return _ok(_group_resource(role, org_id, _base(request)))


@router.post("/Groups")
@_handle
async def create_group(request: Request, org_id: str):
    raise ScimError(400, "Groups are Dristik roles and cannot be created. Link your IdP groups to: "
                         + ", ".join(ROLE_GROUPS.values()) + ".", "mutability")


@router.delete("/Groups/{group_id}")
@_handle
async def delete_group(request: Request, org_id: str, group_id: str):
    raise ScimError(400, "Groups are Dristik roles and cannot be deleted.", "mutability")


# ------------------------------------------------------------------ helpers
async def _json(request: Request) -> Dict[str, Any]:
    try:
        body = await request.json()
    except Exception:
        raise ScimError(400, "Request body must be JSON.", "invalidSyntax")
    if not isinstance(body, dict):
        raise ScimError(400, "Request body must be a JSON object.", "invalidSyntax")
    return body


def _operations(body: Dict[str, Any]) -> List[Tuple[str, Optional[str], Any]]:
    ops = body.get("Operations") or body.get("operations")
    if not isinstance(ops, list) or not ops:
        raise ScimError(400, "PATCH needs an Operations list.", "invalidSyntax")
    out = []
    for o in ops[:100]:
        if not isinstance(o, dict) or str(o.get("op", "")).lower() not in ("add", "replace", "remove"):
            raise ScimError(400, "Each operation needs op add, replace or remove.", "invalidSyntax")
        out.append((str(o["op"]).lower(), o.get("path"), o.get("value")))
    return out


# ------------------------------------------------------------------ token management (org admins, session auth)
def _token_rows(org_id: str) -> List[Dict[str, Any]]:
    from app.identity.sso import _get_sso_conn

    conn = _get_sso_conn()
    try:
        return [dict(r) for r in conn.execute(
            "SELECT token_id, created_by, created_at, revoked_at FROM org_scim_tokens WHERE org_id = ? ORDER BY created_at DESC",
            (org_id,))]
    finally:
        conn.close()


@admin_router.get("")
def scim_status(request: Request, user: UserIdentity = Depends(require_permission("org:manage"))):
    """SCIM setup: base URL, tokens (never the secret), provisioned-user counts."""
    ext = _external_ids(user.org_id)
    members = _members(user.org_id)
    provisioned = [m for m in members if m.user_id in ext]
    return {
        "base_url": str(request.url_for("scim_service_provider_config")).rsplit("/ServiceProviderConfig", 1)[0],
        "tokens": _token_rows(user.org_id),
        "provisioned_users": len(provisioned),
        "provisioned_active": sum(1 for m in provisioned if m.is_active),
        "groups": [{"id": r.value, "display_name": n} for r, n in ROLE_GROUPS.items()],
        "notes": ["New users start as viewers. Assign roles by pushing users to the groups above.",
                  "Owners cannot be changed through SCIM.",
                  "Provisioned users sign in with Google or set a password with ‘Forgot password’. SAML sign-in is not available yet."],
    }


@admin_router.post("/tokens")
def scim_create_token(user: UserIdentity = Depends(require_permission("org:manage"))):
    """Create a SCIM token. The secret is returned once and stored only as a hash."""
    from app.identity.sso import create_scim_bearer_token

    out = create_scim_bearer_token(user.org_id, user.user_id)
    return {"token_id": out["token_id"], "bearer_token": out["bearer_token"], "created_at": out["created_at"],
            "note": "Copy this token now; it will not be shown again."}


@admin_router.delete("/tokens/{token_id}")
def scim_revoke_token(token_id: str, user: UserIdentity = Depends(require_permission("org:manage"))):
    from fastapi import HTTPException

    from app.identity.sso import _get_sso_conn

    conn = _get_sso_conn()
    try:
        with conn:
            cur = conn.execute("UPDATE org_scim_tokens SET revoked_at = ? WHERE token_id = ? AND org_id = ? AND revoked_at IS NULL",
                               (datetime.now(timezone.utc).isoformat(), token_id, user.org_id))
    finally:
        conn.close()
    if not cur.rowcount:
        raise HTTPException(status_code=404, detail="Token not found or already revoked.")
    return {"revoked": True, "token_id": token_id}
