"""Organization staff management and system org listing."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.domain.enums import UserRole
from app.identity.authorizer import Authorizer, UserIdentity
from app.identity.deps import get_current_user, require_permission
from app.identity import service
from app.identity.store import get_store

router = APIRouter(prefix="/orgs", tags=["Organizations"])


class InviteBody(BaseModel):
    full_name: str
    email: str
    password: str
    role: str = "analyst"


class RoleBody(BaseModel):
    role: str


@router.get("/me")
def my_org(user: UserIdentity = Depends(get_current_user)):
    store = get_store()
    members = store.list_members(user.org_id)
    return {
        "org_id": user.org_id,
        "org_name": user.org_name,
        "is_system": Authorizer.is_system(user),
        "members": [service.public_user(m) for m in members],
    }


@router.post("/me/members")
def invite_member(body: InviteBody, user: UserIdentity = Depends(require_permission("staff:invite"))):
    try:
        member = service.invite_staff(user, body.full_name, body.email, body.password, body.role)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"user": service.public_user(member)}


@router.patch("/me/members/{user_id}")
def change_role(user_id: str, body: RoleBody, user: UserIdentity = Depends(require_permission("team:manage"))):
    try:
        member = service.change_staff_role(user, user_id, body.role)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"user": service.public_user(member)}


@router.delete("/me/members/{user_id}")
def remove_member(user_id: str, user: UserIdentity = Depends(require_permission("staff:remove"))):
    try:
        service.remove_staff(user, user_id)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True}


@router.get("")
def list_orgs(user: UserIdentity = Depends(require_permission("orgs:list_all"))):
    return {"organizations": get_store().list_organizations()}


# ------------------------------------------------------------------ sign-in security
class SecurityBody(BaseModel):
    require_mfa: bool


@router.get("/me/security")
def org_security(user: UserIdentity = Depends(get_current_user)):
    from app.identity import mfa

    members = get_store().list_members(user.org_id)
    local = [m for m in members if (getattr(m, "auth_provider", "local") or "local") == "local" and m.is_active]
    return {
        "require_mfa": mfa.org_requires(user.org_id),
        "password_members": len(local),
        "password_members_without_mfa": sum(1 for m in local if not mfa.is_enabled(m.user_id)),
    }


@router.put("/me/security")
def set_org_security(body: SecurityBody, user: UserIdentity = Depends(require_permission("org:manage"))):
    """Require two-factor sign-in for every member who signs in with a password."""
    from app.identity import mfa

    if body.require_mfa and (getattr(user, "auth_provider", "local") or "local") == "local" and not mfa.is_enabled(user.user_id):
        raise HTTPException(status_code=409, detail="Turn on two-factor for your own account first.")
    mfa.set_org_requires(user.org_id, body.require_mfa, user.user_id)
    return org_security(user)


@router.delete("/me/members/{user_id}/mfa")
def reset_member_mfa(user_id: str, user: UserIdentity = Depends(require_permission("team:manage"))):
    """For a member who lost their phone and recovery codes: they set two-factor up again at next sign-in."""
    from app.identity import mfa

    member = get_store().get_user(user_id)
    if not member or member.org_id != user.org_id:
        raise HTTPException(status_code=404, detail="Member not found.")
    if member.user_id == user.user_id:
        raise HTTPException(status_code=409, detail="Turn off your own two-factor sign-in with a code from your authenticator app.")
    if member.role == UserRole.OWNER and user.role != UserRole.OWNER and not Authorizer.is_system(user):
        raise HTTPException(status_code=403, detail="Only an owner can reset another owner's two-factor sign-in.")
    mfa.admin_reset(user_id)
    return {"ok": True}
