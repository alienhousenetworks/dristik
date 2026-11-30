"""Phase 3: explicit SSO linking, sign-in methods and password reset delivery."""
from __future__ import annotations

import time
import uuid
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.core.config import settings

SECRET = "test-oauth-state-signing-secret-0123456789abcdef"


def _app():
    from app.main import app
    return app


def _signup(client: TestClient) -> dict:
    res = client.post("/api/v1/auth/signup", json={
        "full_name": "Link Owner",
        "email": f"link_{uuid.uuid4().hex[:8]}@example.com",
        "password": "OwnerPass1",
        "organization_name": "Link Org",
    })
    assert res.status_code == 200, res.text
    return res.json()["user"]


def _profile(link_user_id, oauth_id=None):
    return {
        "provider": "google",
        "oauth_id": oauth_id or f"g-{uuid.uuid4().hex}",
        "email": "someone@example.com",
        "full_name": "Someone",
        "avatar_url": None,
        "link_user_id": link_user_id,
    }


def test_sign_in_methods_reports_password_and_providers():
    client = TestClient(_app(), base_url="https://testserver")
    _signup(client)
    res = client.get("/api/v1/auth/sign-in-methods")
    assert res.status_code == 200
    body = res.json()
    assert body["password"] is True
    assert set(body["providers"]) == {"google", "github"}
    assert all(p["linked"] is False for p in body["providers"].values())


def test_link_requires_sign_in():
    assert TestClient(_app()).get("/api/v1/auth/oauth/google/link", follow_redirects=False).status_code == 401


def test_link_start_sets_browser_binding_and_link_state():
    from app.identity import oauth_service

    with patch.object(settings, "AUTH_SECRET", SECRET), \
         patch.object(settings, "GOOGLE_CLIENT_ID", "cid"), patch.object(settings, "GOOGLE_CLIENT_SECRET", "sec"):
        # Sessions are hashed with AUTH_SECRET, so sign up under the patched secret.
        client = TestClient(_app(), base_url="https://testserver")
        user = _signup(client)
        res = client.get("/api/v1/auth/oauth/google/link", follow_redirects=False)
        assert res.status_code in (302, 307)
        assert oauth_service.SSO_BINDING_COOKIE in res.headers.get("set-cookie", "")
        from urllib.parse import parse_qs, urlparse
        state = parse_qs(urlparse(res.headers["location"]).query)["state"][0]
        assert oauth_service._unsign_state(state)["link_user_id"] == user["user_id"]


def test_link_callback_links_only_for_the_same_signed_in_user():
    from app.identity.store import get_store

    owner = TestClient(_app(), base_url="https://testserver")
    owner_user = _signup(owner)
    other = TestClient(_app(), base_url="https://testserver")
    _signup(other)

    with patch("app.identity.oauth_service.exchange_and_get_profile", return_value=(_profile(owner_user["user_id"]), "/account/security")):
        res = other.get("/api/v1/auth/oauth/google/callback?code=c&state=s")
    assert "Linking failed" in res.text
    assert get_store().get_user(owner_user["user_id"]).auth_provider == "local"

    oauth_id = f"g-{uuid.uuid4().hex}"
    with patch("app.identity.oauth_service.exchange_and_get_profile", return_value=(_profile(owner_user["user_id"], oauth_id), "/account/security")):
        res = owner.get("/api/v1/auth/oauth/google/callback?code=c&state=s")
    assert "Account linked" in res.text
    linked = get_store().get_user(owner_user["user_id"])
    assert linked.auth_provider == "google" and linked.oauth_id == oauth_id
    assert owner.get("/api/v1/auth/sign-in-methods").json()["providers"]["google"]["linked"] is True

    # The linked account still signs in with its password, and can unlink because it has one.
    assert owner.post("/api/v1/auth/oauth/google/unlink").status_code == 200
    assert get_store().get_user(owner_user["user_id"]).auth_provider == "local"


def test_an_sso_identity_cannot_be_linked_to_two_accounts():
    from app.identity import service
    from app.identity.store import get_store

    a = TestClient(_app(), base_url="https://testserver")
    a_user = _signup(a)
    b = TestClient(_app(), base_url="https://testserver")
    b_user = _signup(b)
    oauth_id = f"g-{uuid.uuid4().hex}"
    store = get_store()
    service.link_identity(store.get_user(a_user["user_id"]), "google", oauth_id)
    with pytest.raises(ValueError):
        service.link_identity(store.get_user(b_user["user_id"]), "google", oauth_id)


def test_unlink_refuses_to_remove_the_only_sign_in_method():
    from app.identity import service
    from app.identity.store import get_store

    store = get_store()
    org = store.create_organization("SSO Only", f"sso-only-{uuid.uuid4().hex[:6]}")
    user = store.create_oauth_user(org_id=org["org_id"], email=f"sso_{uuid.uuid4().hex[:6]}@example.com",
                                   full_name="SSO Only", provider="github", oauth_id=f"gh-{uuid.uuid4().hex}")
    with pytest.raises(ValueError):
        service.unlink_identity(user)


def test_forgot_password_sends_a_reset_link_without_revealing_accounts():
    client = TestClient(_app(), base_url="https://testserver")
    user = _signup(client)
    sent = []

    def fake_notify(**kwargs):
        sent.append(kwargs)
        return {"delivery_status": "sent"}

    with patch.object(settings, "SMTP_HOST", "smtp.example.com"), patch.object(settings, "SMTP_FROM", "noreply@example.com"), \
         patch("app.core.notifications.notify", fake_notify):
        known = client.post("/api/v1/auth/forgot-password", json={"email": user["email"]})
        unknown = client.post("/api/v1/auth/forgot-password", json={"email": f"nobody_{uuid.uuid4().hex[:6]}@example.com"})
    assert known.json() == unknown.json()
    assert "reset_token" not in known.text
    assert len(sent) == 1 and sent[0]["to_email"] == user["email"]
    assert "/reset-password?token=" in sent[0]["body"]
