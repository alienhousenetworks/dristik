"""Signup, login, logout, password reset, and account deletion."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from app.core.config import settings
from app.identity.authorizer import UserIdentity
from app.identity.deps import get_current_user, get_current_user_optional, read_session_token
from app.identity.security import SESSION_COOKIE
from app.identity import service

import logging
logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["Auth"])


class SignupBody(BaseModel):
    full_name: str
    email: str
    password: str
    organization_name: str


class LoginBody(BaseModel):
    email: str
    password: str


class ForgotBody(BaseModel):
    email: str


class ResetBody(BaseModel):
    token: str
    password: str


class DeleteBody(BaseModel):
    password: str


def _set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=SESSION_COOKIE,
        value=token,
        httponly=True,
        samesite="lax",
        secure=not settings.DEBUG,
        max_age=settings.SESSION_DAYS * 86400,
        path="/",
    )


def _clear_session_cookie(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE, path="/")


def _send_verification_email(user: UserIdentity, token: str) -> dict:
    from app.core.notifications import notify

    frontend = (settings.FRONTEND_URL or "http://localhost:5173").rstrip("/")
    link = f"{frontend}/verify-email?token={token}"
    return notify(
        subject="Verify your Dristik email address",
        body=(
            f"Hi {user.full_name or user.email},\n\n"
            f"Confirm your email address by opening this link (valid for 24 hours):\n{link}\n\n"
            "If you did not create a Dristik account, you can ignore this email."
        ),
        to_email=user.email,
        event="email_verification",
    )


@router.post("/signup")
def signup(body: SignupBody, response: Response):
    try:
        user, token = service.signup(body.full_name, body.email, body.password, body.organization_name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _set_session_cookie(response, token)
    verify_token = service.create_email_verification_token(user.user_id)
    delivery = _send_verification_email(user, verify_token)
    payload: dict = {"user": service.public_user(user), "verification_delivery": delivery.get("delivery_status")}
    if settings.DEBUG and delivery.get("delivery_status") != "sent":
        payload["verification_token"] = verify_token
    return payload


class VerifyEmailBody(BaseModel):
    token: str = Field(..., min_length=10, max_length=200)


class AcceptInviteBody(BaseModel):
    token: str = Field(..., min_length=10, max_length=200)
    full_name: str = ""
    password: str


@router.post("/verify-email")
def verify_email(body: VerifyEmailBody):
    try:
        user = service.verify_email(body.token)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "user": service.public_user(user)}


@router.post("/resend-verification")
def resend_verification(user: UserIdentity = Depends(get_current_user)):
    if getattr(user, "email_verified", True):
        return {"ok": True, "already_verified": True, "delivery_status": "already_verified"}
    verify_token = service.create_email_verification_token(user.user_id)
    delivery = _send_verification_email(user, verify_token)
    payload: dict = {"ok": True, "delivery_status": delivery.get("delivery_status")}
    if settings.DEBUG and delivery.get("delivery_status") != "sent":
        payload["verification_token"] = verify_token
    return payload


@router.get("/invitations/{token}")
def preview_invitation(token: str):
    try:
        return service.preview_staff_invitation(token)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/accept-invite")
def accept_invitation(body: AcceptInviteBody, response: Response):
    try:
        user, token = service.accept_staff_invitation(body.token, body.full_name, body.password)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _set_session_cookie(response, token)
    return {"user": service.public_user(user)}


@router.post("/login")
def login(body: LoginBody, response: Response):
    try:
        user, token = service.login(body.email, body.password)
    except service.MfaRequired as req:
        # No session yet: the browser finishes with POST /auth/login/2fa and this challenge.
        return {"user": None, "mfa_required": True, "challenge": req.challenge}
    except service.EmailNotVerified as exc:
        # There is no session to resend the link from, so signing in is what sends it.
        sent = _send_verification_email(exc.user, service.create_email_verification_token(exc.user.user_id))
        detail = str(exc) if sent.get("delivery_status") == "sent" else (
            "Verify your email address before signing in. We could not send the link; contact Dristik support.")
        raise HTTPException(status_code=401, detail=detail) from exc
    except ValueError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    _set_session_cookie(response, token)
    return {"user": service.public_user(user)}


class MfaLoginBody(BaseModel):
    challenge: str = Field(..., min_length=10, max_length=200)
    code: Optional[str] = Field(None, max_length=12)
    recovery_code: Optional[str] = Field(None, max_length=20)


@router.post("/login/2fa")
def login_2fa(body: MfaLoginBody, response: Response):
    """Second step of a password sign-in for an account with two-factor on."""
    from app.identity import mfa

    try:
        user, token = service.complete_mfa_login(body.challenge, body.code, body.recovery_code)
    except mfa.MfaError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    _set_session_cookie(response, token)
    return {"user": service.public_user(user)}


class MfaCodeBody(BaseModel):
    code: str = Field(..., min_length=6, max_length=12)


class MfaDisableBody(BaseModel):
    code: Optional[str] = Field(None, max_length=12)
    recovery_code: Optional[str] = Field(None, max_length=20)


def _local_only(user: UserIdentity) -> None:
    if (getattr(user, "auth_provider", "local") or "local") != "local":
        raise HTTPException(status_code=409, detail="You sign in with Google or SSO; set up two-factor with that provider.")


@router.get("/2fa")
def mfa_status(user: UserIdentity = Depends(get_current_user)):
    from app.identity import mfa

    return mfa.status(user.user_id, user.org_id)


@router.post("/2fa/setup")
def mfa_setup(user: UserIdentity = Depends(get_current_user)):
    """Creates a new authenticator secret (not active until confirmed with a code)."""
    from app.identity import mfa

    _local_only(user)
    try:
        return mfa.begin_setup(user.user_id, user.email)
    except mfa.MfaError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/2fa/enable")
def mfa_enable(body: MfaCodeBody, user: UserIdentity = Depends(get_current_user)):
    """Turns two-factor on and returns recovery codes. They are shown once."""
    from app.identity import mfa

    _local_only(user)
    try:
        return {"enabled": True, "recovery_codes": mfa.confirm_setup(user.user_id, body.code)}
    except mfa.MfaError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/2fa/recovery-codes")
def mfa_recovery_codes(body: MfaCodeBody, user: UserIdentity = Depends(get_current_user)):
    from app.identity import mfa

    try:
        return {"recovery_codes": mfa.regenerate_recovery_codes(user.user_id, body.code)}
    except mfa.MfaError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/2fa/disable")
def mfa_disable(body: MfaDisableBody, user: UserIdentity = Depends(get_current_user)):
    from app.identity import mfa

    try:
        mfa.disable(user.user_id, user.org_id, body.code, body.recovery_code)
    except mfa.MfaError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"enabled": False}


@router.post("/logout")
def logout(
    response: Response,
    token: Optional[str] = Depends(read_session_token),
):
    service.logout(token)
    _clear_session_cookie(response)
    return {"ok": True}


@router.get("/me")
def me(
    response: Response,
    user: Optional[UserIdentity] = Depends(get_current_user_optional),
    token: Optional[str] = Depends(read_session_token),
):
    # A cached anonymous /me response would log the browser out on every reload.
    response.headers["Cache-Control"] = "no-store"
    if user and token and service.refresh_session(token):
        _set_session_cookie(response, token)
    if not user:
        return {"user": None}
    return {"user": service.public_user(user)}


@router.post("/refresh")
def refresh_session(
    response: Response,
    user: Optional[UserIdentity] = Depends(get_current_user_optional),
    token: Optional[str] = Depends(read_session_token),
):
    """Reissue the session cookie from the current one. Reload calls this before other API requests."""
    response.headers["Cache-Control"] = "no-store"
    if not user or not token or not service.refresh_session(token):
        raise HTTPException(status_code=401, detail="Sign in to continue.")
    _set_session_cookie(response, token)
    return {"user": service.public_user(user)}


@router.post("/forgot-password")
def forgot_password(body: ForgotBody):
    """Email a single-use reset link. The response never reveals whether the email exists."""
    from app.core.notifications import notify

    has_email_transport = bool((getattr(settings, "SMTP_HOST", None) or "").strip() and
                               (getattr(settings, "SMTP_FROM", None) or getattr(settings, "SMTP_USERNAME", None)))
    token = service.request_password_reset(body.email)
    if not has_email_transport:
        payload = {
            "ok": True,
            "delivery_status": "not_configured",
            "message": "Password reset email delivery is not configured on this instance. Please contact your administrator.",
        }
        if token and settings.DEBUG:
            # Development only: lets a developer reset without an email server.
            payload["reset_token"] = token
            payload["reset_path"] = f"/reset-password?token={token}"
        return payload

    if token:
        frontend = (settings.FRONTEND_URL or "http://localhost:5173").rstrip("/")
        link = f"{frontend}/reset-password?token={token}"
        result = notify(
            subject="Reset your Dristik password",
            body=(
                "Someone asked to reset the password for this Dristik account.\n\n"
                f"Reset it here (the link works once and expires in 1 hour):\n{link}\n\n"
                "If you did not ask for this, you can ignore this email."
            ),
            to_email=body.email.strip().lower(),
            event="password_reset",
        )
        if result.get("delivery_status") != "sent":
            logger.warning("Password reset email was not delivered (%s).", result.get("delivery_status"))
    return {
        "ok": True,
        "delivery_status": "sent",
        "message": "If that email is registered, a password reset link is on its way.",
    }


@router.post("/reset-password")
def reset_password(body: ResetBody, response: Response):
    try:
        service.reset_password(body.token, body.password)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _clear_session_cookie(response)
    return {"ok": True, "message": "Password updated. Sign in with your new password."}


@router.post("/delete-account")
def delete_account(
    body: DeleteBody,
    response: Response,
    user: UserIdentity = Depends(get_current_user),
):
    try:
        service.delete_account(user, body.password)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _clear_session_cookie(response)
    return {"ok": True}


def _same_tab_return(path: str) -> str:
    """Stay on this site. A finished Google sign-in should not land back on the signup form."""
    from app.identity.oauth_service import safe_redirect_path

    raw = safe_redirect_path(path)
    lowered = raw.lower()
    if any(part in lowered for part in ("#signup", "#login", "#forgot", "#reset")):
        return "/"
    return raw


# ---------------------------------------------------------------------------
# 1-Click OAuth Single Sign-On (Google & GitHub)
# ---------------------------------------------------------------------------

@router.get("/providers")
def get_auth_providers():
    """Returns available identity and OAuth SSO authentication providers."""
    from app.identity import oauth_service
    return {"providers": oauth_service.get_sso_providers()}


@router.get("/oauth/{provider}/authorize")
def oauth_sso_authorize(
    provider: str,
    redirect: str = "/",
):
    """Initiates 1-Click OAuth SSO flow redirecting to Google or GitHub consent screen."""
    from app.identity import oauth_service
    from fastapi.responses import RedirectResponse
    auth_url, nonce = oauth_service.begin_authorization(provider, redirect_path=redirect)
    res = RedirectResponse(auth_url)
    # Binds the eventual callback to this browser (login-CSRF protection).
    res.set_cookie(
        key=oauth_service.SSO_BINDING_COOKIE,
        value=oauth_service.binding_digest(nonce),
        max_age=oauth_service._state_ttl(),
        httponly=True,
        samesite="lax",
        secure=not settings.DEBUG,
        path="/api",
    )
    return res


def _binding_cookie_response(auth_url: str, nonce: str):
    from fastapi.responses import RedirectResponse
    from app.identity import oauth_service

    res = RedirectResponse(auth_url)
    res.set_cookie(
        key=oauth_service.SSO_BINDING_COOKIE,
        value=oauth_service.binding_digest(nonce),
        max_age=oauth_service._state_ttl(),
        httponly=True,
        samesite="lax",
        secure=not settings.DEBUG,
        path="/api",
    )
    return res


@router.get("/oauth/{provider}/link")
def oauth_sso_link(
    provider: str,
    redirect: str = "/account/security",
    user: UserIdentity = Depends(get_current_user),
):
    """Start linking Google/GitHub to the signed-in account. The callback must return to this session."""
    from app.identity import oauth_service
    auth_url, nonce = oauth_service.begin_authorization(provider, redirect_path=redirect, link_user_id=user.user_id)
    return _binding_cookie_response(auth_url, nonce)


@router.get("/sign-in-methods")
def sign_in_methods(user: UserIdentity = Depends(get_current_user)):
    """Which sign-in methods this account has. Never returns provider account identifiers."""
    from app.identity import oauth_service
    from app.identity.store import get_store

    current = (getattr(user, "auth_provider", None) or "local").lower()
    providers = oauth_service.get_sso_providers()
    return {
        "password": get_store().has_password(user.user_id),
        "providers": {
            key: {"name": meta["name"], "configured": bool(meta["configured"]), "linked": current == key}
            for key, meta in providers.items()
        },
    }


@router.post("/oauth/{provider}/unlink")
def oauth_sso_unlink(provider: str, user: UserIdentity = Depends(get_current_user)):
    current = (getattr(user, "auth_provider", None) or "local").lower()
    if current != provider.lower().strip():
        raise HTTPException(status_code=404, detail="That sign-in method is not linked to this account.")
    try:
        service.unlink_identity(user)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True}


@router.get("/oauth/{provider}/callback")
async def oauth_sso_callback(
    request: Request,
    provider: str,
    response: Response,
    code: Optional[str] = None,
    state: Optional[str] = None,
    error: Optional[str] = None,
    format: Optional[str] = None,
):
    """
    Handles OAuth 2.0 authorization callback for Google / GitHub.
    Exchanges code for verified user profile, provisions or logs in the user,
    and sets the secure session cookie.
    """
    import html
    import json
    from fastapi.responses import HTMLResponse
    from app.identity import oauth_service

    def _js(value: str) -> str:
        """A JavaScript string literal that cannot close the <script> element it is written into."""
        return json.dumps(value).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")

    def _page(title: str, message: str, success: bool = True, redirect_url: str = "/") -> HTMLResponse:
        safe_title = html.escape(title)
        safe_msg = html.escape(message)
        script = ""
        if success:
            # Google's consent page severs window.opener, so a popup often comes
            # back as a new tab that cannot close. Always continue in this tab.
            script = f"""
            <script>
              (function() {{
                var payload = {{ type: 'AUTH_SUCCESS', provider: {_js(provider)}, timestamp: Date.now() }};
                var next = {_js(redirect_url)};
                function finish() {{
                  window.location.replace(next);
                }}
                try {{
                  if (window.opener && !window.opener.closed) {{
                    window.opener.postMessage(payload, '*');
                  }}
                }} catch (e) {{}}
                try {{
                  var bc = new BroadcastChannel('dristik_auth');
                  bc.postMessage(payload);
                  bc.close();
                }} catch (e) {{}}
                try {{
                  localStorage.setItem('dristik_auth_sync', JSON.stringify(payload));
                }} catch (e) {{}}
                var closed = false;
                try {{
                  if (window.opener && !window.opener.closed) {{
                    window.close();
                    closed = !!window.closed;
                  }}
                }} catch (e) {{}}
                if (!closed) {{
                  setTimeout(finish, 300);
                }}
                var btn = document.getElementById('close-btn');
                if (btn) {{
                  btn.style.display = 'inline-block';
                  btn.onclick = finish;
                }}
              }})();
            </script>
            """
        content = f"""<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8">
  <title>{safe_title}</title>
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background: #faf9f6; color: #111; display: flex; align-items: center; justify-content: center; height: 100vh; margin: 0; }}
    .card {{ background: #fff; border: 1px solid #e2e0d8; border-radius: 12px; padding: 32px; max-width: 420px; text-align: center; box-shadow: 0 4px 12px rgba(0,0,0,0.05); }}
    h1 {{ font-size: 18px; font-weight: 600; margin-bottom: 8px; color: {'#1b4332' if success else '#842029'}; }}
    p {{ font-size: 14px; color: #666; line-height: 1.5; }}
    .btn {{ display: inline-block; margin-top: 16px; padding: 8px 18px; background: #1b4332; color: #fff; border: none; border-radius: 6px; cursor: pointer; font-size: 14px; font-weight: 500; text-decoration: none; }}
  </style>
</head>
<body>
  <div class="card">
    <h1>{safe_title}</h1>
    <p>{safe_msg}</p>
    <button id="close-btn" class="btn" style="display: none;" onclick="window.close()">Return to Dristik</button>
  </div>
  {script}
</body>
</html>"""
        return HTMLResponse(content=content)

    if error:
        return _page("Sign-In Cancelled", f"The sign-in request was cancelled or rejected by {provider.title()}.", success=False)

    if not code or not state:
        return _page("Sign-In Failed", "Missing authorization code or state from provider.", success=False)

    try:
        binding_cookie = request.cookies.get(oauth_service.SSO_BINDING_COOKIE)
        profile, redirect_target = await oauth_service.exchange_and_get_profile(
            provider, code, state, binding_cookie=binding_cookie
        )
        link_user_id = profile.get("link_user_id")
        if link_user_id:
            # Linking: only the same signed-in user who started it may finish it.
            from app.identity.store import get_store
            session_token = request.cookies.get(SESSION_COOKIE)
            session_user = get_store().user_from_session(session_token) if session_token else None
            if session_user is None or session_user.user_id != link_user_id:
                return _page("Linking failed", "Sign in to Dristik in this browser, then link the account again.", success=False)
            service.link_identity(session_user, profile["provider"], profile["oauth_id"], profile.get("avatar_url"))
            return _page(
                "Account linked",
                f"{provider.title()} sign-in is now linked to your Dristik account.",
                success=True,
                redirect_url=_same_tab_return(redirect_target),
            )
        user, token = service.oauth_login_or_signup(
            provider=profile["provider"],
            oauth_id=profile["oauth_id"],
            email=profile["email"],
            full_name=profile["full_name"],
            avatar_url=profile.get("avatar_url"),
        )
    except HTTPException as exc:
        return _page("Sign-In Failed", f"Could not complete single sign-on: {exc.detail}", success=False)
    except ValueError as exc:
        return _page("Sign-In Failed", str(exc), success=False)
    except Exception:
        return _page("Sign-In Failed", "Could not complete single sign-on. Please try again.", success=False)

    _set_session_cookie(response, token)

    if format == "json":
        return {"user": service.public_user(user), "redirect": redirect_target}

    if format == "redirect":
        from fastapi.responses import RedirectResponse
        red_res = RedirectResponse(redirect_target or "/", status_code=302)
        _set_session_cookie(red_res, token)
        return red_res

    # Returning HTMLResponse discards cookies set on the injected Response.
    # The browser only stays signed in if Set-Cookie is on this page.
    page = _page(
        "Signed in successfully",
        f"Signed in as {user.full_name or user.email}. Returning to Dristik in this tab.",
        success=True,
        redirect_url=_same_tab_return(redirect_target),
    )
    _set_session_cookie(page, token)
    return page

