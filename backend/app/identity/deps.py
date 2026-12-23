"""FastAPI auth dependencies."""
from __future__ import annotations

from typing import Optional

from fastapi import Cookie, Depends, Header, HTTPException, Request

from app.identity.authorizer import Authorizer, UserIdentity
from app.identity.security import SESSION_COOKIE
from app.identity.store import get_store


def _extract_token(
    authorization: Optional[str],
    cookie_token: Optional[str],
) -> Optional[str]:
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization.split(" ", 1)[1].strip()
        if token:
            return token
    if cookie_token:
        return cookie_token
    return None


def get_current_user_optional(
    authorization: Optional[str] = Header(default=None),
    dristik_session: Optional[str] = Cookie(default=None, alias=SESSION_COOKIE),
) -> Optional[UserIdentity]:
    token = _extract_token(authorization, dristik_session)
    if not token:
        return None
    return get_store().user_from_session(token)


# While an organisation requires two-factor and a member has not set it up, only these stay open.
_MFA_SETUP_PATHS = ("/api/v1/auth/", "/api/auth/", "/api/v1/client-errors", "/api/client-errors")


def get_current_user(
    request: Request,
    user: Optional[UserIdentity] = Depends(get_current_user_optional),
) -> UserIdentity:
    if not user:
        raise HTTPException(status_code=401, detail="Sign in to continue.")
    if not request.url.path.startswith(_MFA_SETUP_PATHS):
        from app.identity import mfa

        try:
            needed = mfa.setup_required(user)
        except Exception:  # noqa: BLE001 - a policy read failure must not lock everyone out
            needed = False
        if needed:
            raise HTTPException(status_code=403, detail={
                "code": "MFA_SETUP_REQUIRED",
                "message": "Your organisation requires two-factor sign-in. Set it up to continue.",
                "action": "/account/security",
            })
    return user


from app.identity.access import require_org_context


def require_permission(permission: str):
    def _inner(user: UserIdentity = Depends(get_current_user)) -> UserIdentity:
        require_org_context(user)
        if not Authorizer.can_perform(user, permission):
            raise HTTPException(status_code=403, detail="You do not have permission to do that.")
        return user

    return _inner


def read_session_token(
    authorization: Optional[str] = Header(default=None),
    dristik_session: Optional[str] = Cookie(default=None, alias=SESSION_COOKIE),
) -> Optional[str]:
    return _extract_token(authorization, dristik_session)
