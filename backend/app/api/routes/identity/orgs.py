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


class EmailInviteBody(BaseModel):
    email: str
    role: str = "analyst"
    full_name: str = ""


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


@router.get("/me/invitations")
def list_invitations(user: UserIdentity = Depends(require_permission("staff:invite"))):
    try:
        return {"invitations": service.list_staff_invitations(user)}
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.post("/me/invitations")
def create_invitation(body: EmailInviteBody, user: UserIdentity = Depends(require_permission("staff:invite"))):
    """Create a 7-day email-link invitation so the invited teammate chooses their own password."""
    from app.core.config import settings
    from app.core.notifications import notify

    try:
        invite, token = service.create_staff_invitation(user, body.email, body.role, body.full_name)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    frontend = (settings.FRONTEND_URL or "http://localhost:5173").rstrip("/")
    invite_url = f"{frontend}/accept-invite?token={token}"
    delivery = notify(
        subject=f"You are invited to join {user.org_name or 'Dristik'}",
        body=(
            f"{user.full_name or user.email} invited you to join {user.org_name or 'their workspace'} on Dristik as {invite['role']}.\n\n"
            f"Accept your invitation and set your password (valid for 7 days):\n{invite_url}\n"
        ),
        to_email=invite["email"],
        event="org_invitation",
    )
    return {
        "invitation": invite,
        "invite_url": invite_url,
        "delivery_status": delivery.get("delivery_status"),
    }


@router.delete("/me/invitations/{invite_id}")
def revoke_invitation(invite_id: str, user: UserIdentity = Depends(require_permission("staff:invite"))):
    try:
        service.revoke_staff_invitation(user, invite_id)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"ok": True}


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
