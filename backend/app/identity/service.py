"""Auth and organization membership use-cases."""
from __future__ import annotations

import os
import re
import secrets
import sqlite3
from typing import Any, Dict, Optional, Tuple

from app.core.config import settings
from app.domain.enums import UserRole
from app.identity.authorization import ALL_PERMISSIONS
from app.identity.authorizer import ORG_STAFF_ROLES, Authorizer, UserIdentity
from app.identity.security import new_token, password_errors
from app.identity.store import get_store

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_LOGIN_WINDOW_SECONDS = 15 * 60
_LOGIN_MAX_FAILURES = 5


def reset_login_failures() -> None:
    get_store().clear_auth_failures()


def public_user(user: UserIdentity) -> dict:
    role_val = getattr(user.role, "value", str(user.role))
    return {
        "user_id": user.user_id,
        "email": user.email,
        "full_name": user.full_name,
        "org_id": user.org_id,
        "org_name": user.org_name,
        "role": role_val,
        "role_label": Authorizer.role_label(user.role),
        "is_system": Authorizer.is_system(user),
        "is_active": user.is_active,
        "created_at": user.created_at,
        "last_login_at": user.last_login_at,
        "auth_provider": getattr(user, "auth_provider", "local") or "local",
        "avatar_url": getattr(user, "avatar_url", None),
        "email_verified": bool(getattr(user, "email_verified", True)),
        **_mfa_flags(user),
        "permissions": sorted(
            p for p in ALL_PERMISSIONS
            if Authorizer.has_permission(user, p)
        ),
    }


def _mfa_flags(user: UserIdentity) -> dict:
    try:
        from app.identity import mfa

        return {"mfa_enabled": mfa.is_enabled(user.user_id), "mfa_setup_required": mfa.setup_required(user)}
    except Exception:  # noqa: BLE001 - the profile must load even if the two-factor tables are unavailable
        return {"mfa_enabled": False, "mfa_setup_required": False}


def _slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return slug or "org"


def _require_free_email(store, mail: str) -> None:
    if store.get_user_by_email(mail):
        raise ValueError("An account already exists for this email.")
    if store.email_taken(mail):
        raise ValueError("This email belongs to a deactivated account. Contact your administrator or Dristik support to restore it.")


def _create_organization(store, name: str) -> Dict[str, Any]:
    """Create an organization with a free slug, also when two sign-ups pick the same name at once."""
    base = _slugify(name)
    slug = base
    for n in range(2, 8):
        if not store.slug_taken(slug):
            try:
                return store.create_organization(name, slug)
            except sqlite3.IntegrityError:
                pass  # another server took it between the check and the insert
        slug = f"{base}-{n}"
    return store.create_organization(name, f"{base}-{secrets.token_hex(4)}")


def _create_owner(store, org: Dict[str, Any], create) -> UserIdentity:
    """Run ``create`` for the first member; a concurrent sign-up with the same email leaves no empty organization."""
    try:
        return create()
    except sqlite3.IntegrityError as exc:
        store.purge_organization(org["org_id"])
        raise ValueError("An account already exists for this email.") from exc


def oauth_login_or_signup(
    provider: str,
    oauth_id: str,
    email: str,
    full_name: str,
    avatar_url: Optional[str] = None,
) -> Tuple[UserIdentity, str]:
    store = get_store()
    mail = (email or "").strip().lower()
    name = (full_name or "").strip() or (mail.split("@")[0].capitalize() if mail else "User")

    # 1. Check if user is already linked by provider + oauth_id
    user = store.get_user_by_oauth(provider, oauth_id)
    if user:
        if not user.is_active:
            raise ValueError("This account has been deactivated.")
        store.touch_login(user.user_id)
        token = new_token()
        store.create_session(user.user_id, token, settings.SESSION_DAYS)
        return user, token

    # 2. Check if a user with this email already exists
    if mail:
        existing = store.get_user_by_email(mail)
        if existing:
            if not existing.is_active:
                raise ValueError("This account has been deactivated.")
            # Never attach an SSO identity to a password account automatically:
            # whoever created that account could have registered a victim's email
            # first. The owner signs in with the password and links from settings.
            if (getattr(existing, "auth_provider", None) or "local") == "local":
                raise ValueError(
                    "An account with this email already exists. Sign in with your password, "
                    "then connect this sign-in method from your account settings."
                )
            user = store.link_oauth(existing.user_id, provider, oauth_id, avatar_url)
            assert user is not None
            token = new_token()
            store.create_session(user.user_id, token, settings.SESSION_DAYS)
            return user, token

    # 3. Auto-provision organization and user
    _require_free_email(store, mail)
    org = _create_organization(store, f"{name}'s Team")
    user = _create_owner(store, org, lambda: store.create_oauth_user(
        org_id=org["org_id"],
        email=mail,
        full_name=name,
        provider=provider,
        oauth_id=oauth_id,
        role=UserRole.OWNER,
        avatar_url=avatar_url,
    ))
    token = new_token()
    store.create_session(user.user_id, token, settings.SESSION_DAYS)
    return user, token


def link_identity(user: UserIdentity, provider: str, oauth_id: str, avatar_url: Optional[str] = None) -> UserIdentity:
    """Attach an SSO identity to the signed-in account (explicit, session-bound linking)."""
    store = get_store()
    other = store.get_user_by_oauth(provider, oauth_id)
    if other and other.user_id != user.user_id:
        raise ValueError(f"This {provider.title()} account is already used by another Dristik account.")
    linked = store.link_oauth(user.user_id, provider, oauth_id, avatar_url)
    assert linked is not None
    return linked


def unlink_identity(user: UserIdentity) -> UserIdentity:
    store = get_store()
    if not store.has_password(user.user_id):
        raise ValueError("Set a password before removing your only sign-in method.")
    updated = store.unlink_oauth(user.user_id)
    assert updated is not None
    return updated


def signup(full_name: str, email: str, password: str, organization_name: str) -> Tuple[UserIdentity, str]:
    store = get_store()
    name = (full_name or "").strip()
    org_name = (organization_name or "").strip()
    mail = (email or "").strip().lower()
    if len(name) < 2:
        raise ValueError("Enter your full name.")
    if len(org_name) < 2:
        raise ValueError("Enter your organization name.")
    if not EMAIL_RE.match(mail):
        raise ValueError("Enter a valid email address.")
    err = password_errors(password)
    if err:
        raise ValueError(err)
    _require_free_email(store, mail)
    org = _create_organization(store, org_name)
    user = _create_owner(store, org, lambda: store.create_user(org["org_id"], mail, name, password, UserRole.OWNER,
                                                                email_verified=False))
    token = new_token()
    store.create_session(user.user_id, token, settings.SESSION_DAYS)
    return user, token


def create_email_verification_token(user_id: str) -> str:
    token = new_token()
    get_store().create_email_verification(user_id, token, hours=24.0)
    return token


def verify_email(token: str) -> UserIdentity:
    store = get_store()
    user_id = store.consume_email_verification((token or "").strip())
    if not user_id:
        raise ValueError("This verification link is invalid or has expired.")
    user = store.get_user(user_id)
    if not user or not user.is_active:
        raise ValueError("This account is not active.")
    return user


class MfaRequired(Exception):
    """The password was right and the account uses two-factor: finish with the challenge token."""

    def __init__(self, challenge: str):
        super().__init__("Two-factor code required.")
        self.challenge = challenge


class EmailNotVerified(ValueError):
    """The password was right but the address is unconfirmed. The route sends a fresh link."""

    def __init__(self, user: UserIdentity):
        super().__init__("Verify your email address before signing in. We sent you a new link.")
        self.user = user


def login(email: str, password: str) -> Tuple[UserIdentity, str]:
    store = get_store()
    mail = (email or "").strip().lower()
    subject = f"login:{mail}"
    if store.auth_failures(subject, _LOGIN_WINDOW_SECONDS) >= _LOGIN_MAX_FAILURES:
        raise ValueError("Too many attempts. Try again in 15 minutes.")
    user = store.authenticate(mail, password)
    if not user:
        store.record_auth_failure(subject, _LOGIN_WINDOW_SECONDS)
        raise ValueError("Incorrect email or password.")
    store.clear_auth_failures(subject)
    require_verified = os.getenv("REQUIRE_EMAIL_VERIFICATION", "").strip().lower() in ("1", "true", "yes")
    if require_verified and not getattr(user, "email_verified", True) and not Authorizer.is_system(user):
        raise EmailNotVerified(user)
    from app.identity import mfa

    if mfa.is_enabled(user.user_id):
        raise MfaRequired(mfa.start_challenge(user.user_id))
    provider = (getattr(user, "auth_provider", None) or "local").lower()
    if provider != "local" and mfa.org_requires(user.org_id):
        # Two-factor for a linked account is the provider's job, so its old password must not skip it.
        raise ValueError(f"Your organisation requires two-factor sign-in. Sign in with {provider.title()} instead.")
    token = new_token()
    store.create_session(user.user_id, token, settings.SESSION_DAYS)
    return user, token


def complete_mfa_login(challenge: str, code: Optional[str], recovery_code: Optional[str]) -> Tuple[UserIdentity, str]:
    from app.identity import mfa

    user_id = mfa.complete_challenge(challenge, code, recovery_code)
    store = get_store()
    user = store.get_user(user_id)
    if not user or not user.is_active:
        raise mfa.MfaError("This account is not active.")
    token = new_token()
    store.create_session(user.user_id, token, settings.SESSION_DAYS)
    return user, token


def logout(token: Optional[str]) -> None:
    if token:
        get_store().revoke_session(token)


def refresh_session(token: Optional[str]) -> bool:
    """Renew the opaque session used as the browser credential. There is no separate JWT."""
    if not token:
        return False
    return get_store().touch_session(token, settings.SESSION_DAYS)


def request_password_reset(email: str) -> Optional[str]:
    store = get_store()
    user = store.get_user_by_email(email)
    if not user:
        return None
    token = new_token()
    store.create_reset(user.user_id, token)
    return token


def reset_password(token: str, password: str) -> None:
    err = password_errors(password)
    if err:
        raise ValueError(err)
    store = get_store()
    user_id = store.consume_reset(token)
    if not user_id:
        raise ValueError("This reset link is invalid or has expired.")
    store.set_password(user_id, password)
    store.revoke_user_sessions(user_id)


def purge_organization_customer_data(org_id: str) -> None:
    """Delete audits, snapshot directories, and connector credentials for one organization."""
    import shutil

    from app.audit.snapshots import SnapshotStore
    from app.connectors.store import connector_store
    from app.orchestration.orchestrator import orchestrator

    done: set[str] = set()
    while True:
        analysis_ids = {row["analysis_id"] for row in orchestrator.repository.list_run_summaries(org_id=org_id, limit=500)}
        for analysis_id, run in list(orchestrator.runs.items()):
            if getattr(run, "org_id", None) == org_id:
                analysis_ids.add(analysis_id)
        analysis_ids -= done
        if not analysis_ids:
            break
        for analysis_id in analysis_ids:
            orchestrator.repository.delete_run(analysis_id, org_id=org_id)
            orchestrator.runs.pop(analysis_id, None)
            snapshot_root = SnapshotStore(analysis_id).root
            if snapshot_root.exists():
                shutil.rmtree(snapshot_root, ignore_errors=True)
        done |= analysis_ids
    for integration in list(connector_store.list_integrations(org_id)):
        connector_store.delete_integration(integration.integration_id)


def delete_account(user: UserIdentity, password: str) -> None:
    store = get_store()
    if not store.verify_user_password(user.user_id, password):
        raise ValueError("Password is incorrect.")
    if Authorizer.is_system(user):
        raise ValueError("The Dristik system admin account cannot be deleted from the app.")
    if user.role == UserRole.OWNER and store.owner_count(user.org_id) <= 1:
        purge_organization_customer_data(user.org_id)
        store.deactivate_org(user.org_id)
        return
    store.deactivate_user(user.user_id)


def create_staff_invitation(
    actor: UserIdentity,
    email: str,
    role: str,
    full_name: str = "",
) -> Tuple[dict, str]:
    if not Authorizer.can_perform(actor, "staff:invite"):
        raise PermissionError("You cannot invite staff for this organization.")
    try:
        staff_role = UserRole(role)
    except ValueError as exc:
        raise ValueError("Unknown staff role.") from exc
    if staff_role not in ORG_STAFF_ROLES:
        raise ValueError("Choose admin, analyst, viewer, or auditor.")
    mail = (email or "").strip().lower()
    if not EMAIL_RE.match(mail):
        raise ValueError("Enter a valid email address.")
    store = get_store()
    if store.email_taken(mail):
        raise ValueError("An account already exists for this email.")
    token = new_token()
    invite = store.create_invitation(
        org_id=actor.org_id,
        email=mail,
        role=staff_role,
        token=token,
        invited_by=actor.user_id,
        full_name=full_name or "",
    )
    return invite, token


def list_staff_invitations(actor: UserIdentity) -> list[dict]:
    if not Authorizer.can_perform(actor, "staff:invite"):
        raise PermissionError("You cannot view invitations for this organization.")
    return get_store().list_invitations(actor.org_id)


def revoke_staff_invitation(actor: UserIdentity, invite_id: str) -> None:
    if not Authorizer.can_perform(actor, "staff:invite"):
        raise PermissionError("You cannot revoke invitations for this organization.")
    if not get_store().revoke_invitation(actor.org_id, invite_id):
        raise ValueError("Invitation not found.")


def preview_staff_invitation(token: str) -> dict:
    inv = get_store().get_invitation_by_token((token or "").strip())
    if not inv:
        raise ValueError("This invitation link is invalid or has expired.")
    return {
        "invite_id": inv["invite_id"],
        "org_name": inv["org_name"],
        "email": inv["email"],
        "full_name": inv["full_name"],
        "role": inv["role"],
        "expires_at": inv["expires_at"],
    }


def accept_staff_invitation(token: str, full_name: str, password: str) -> Tuple[UserIdentity, str]:
    store = get_store()
    inv = store.get_invitation_by_token((token or "").strip())
    if not inv:
        raise ValueError("This invitation link is invalid or has expired.")
    name = (full_name or inv.get("full_name") or "").strip()
    if len(name) < 2:
        raise ValueError("Enter your full name.")
    err = password_errors(password)
    if err:
        raise ValueError(err)
    if store.email_taken(inv["email"]):
        raise ValueError("An account already exists for this email.")
    try:
        user = store.create_user(
            inv["org_id"],
            inv["email"],
            name,
            password,
            UserRole(inv["role"]),
            email_verified=True,
        )
    except sqlite3.IntegrityError as exc:  # the link was opened twice at once
        raise ValueError("An account already exists for this email.") from exc
    store.mark_invitation_accepted(inv["invite_id"])
    session_token = new_token()
    store.create_session(user.user_id, session_token, settings.SESSION_DAYS)
    return user, session_token


def invite_staff(actor: UserIdentity, full_name: str, email: str, password: str, role: str) -> UserIdentity:
    if not Authorizer.can_perform(actor, "staff:invite"):
        raise PermissionError("You cannot add staff for this organization.")
    try:
        staff_role = UserRole(role)
    except ValueError as exc:
        raise ValueError("Unknown staff role.") from exc
    if staff_role not in ORG_STAFF_ROLES:
        raise ValueError("Choose admin, analyst, viewer, or auditor.")
    name = (full_name or "").strip()
    mail = (email or "").strip().lower()
    if len(name) < 2:
        raise ValueError("Enter the staff member's name.")
    if not EMAIL_RE.match(mail):
        raise ValueError("Enter a valid email address.")
    err = password_errors(password)
    if err:
        raise ValueError(err)
    store = get_store()
    _require_free_email(store, mail)
    try:
        return store.create_user(actor.org_id, mail, name, password, staff_role)
    except sqlite3.IntegrityError as exc:
        raise ValueError("An account already exists for this email.") from exc


def remove_staff(actor: UserIdentity, user_id: str) -> None:
    if not Authorizer.can_perform(actor, "staff:remove"):
        raise PermissionError("You cannot remove staff.")
    store = get_store()
    target = store.get_user(user_id)
    if not target or not Authorizer.can_access_org(actor, target.org_id):
        raise ValueError("Staff member not found.")
    if target.user_id == actor.user_id:
        raise ValueError("Use delete account to remove yourself.")
    if target.role == UserRole.OWNER and not Authorizer.is_system(actor):
        raise ValueError("The organization owner cannot be removed this way.")
    if Authorizer.is_system(target):
        raise ValueError("The Dristik system admin cannot be removed.")
    store.deactivate_user(user_id)


def change_staff_role(actor: UserIdentity, user_id: str, role: str) -> UserIdentity:
    if not Authorizer.can_perform(actor, "staff:invite"):
        raise PermissionError("You cannot change staff roles.")
    try:
        staff_role = UserRole(role)
    except ValueError as exc:
        raise ValueError("Unknown staff role.") from exc
    if staff_role not in ORG_STAFF_ROLES and staff_role != UserRole.OWNER:
        raise ValueError("Invalid role.")
    store = get_store()
    target = store.get_user(user_id)
    if not target or not Authorizer.can_access_org(actor, target.org_id):
        raise ValueError("Staff member not found.")
    if Authorizer.is_system(target):
        raise ValueError("The Dristik system role cannot be changed.")
    if staff_role == UserRole.OWNER and not Authorizer.is_system(actor) and actor.role != UserRole.OWNER:
        raise ValueError("Only an owner can transfer ownership.")
    if target.role == UserRole.OWNER and staff_role != UserRole.OWNER:
        if not Authorizer.is_system(actor) and actor.role != UserRole.OWNER:
            raise ValueError("Only an owner can change another owner's role.")
        if store.owner_count(target.org_id) <= 1:
            raise ValueError("Make someone else an owner first. An organization needs at least one owner.")
    store.update_role(user_id, staff_role)
    updated = store.get_user(user_id)
    assert updated is not None
    return updated
