"""Two-factor sign-in: setup, challenge login, replay protection, recovery codes, org requirement."""
from __future__ import annotations

import time
import uuid

import pytest
from fastapi.testclient import TestClient

from app.identity import mfa


def _signup():
    from app.main import app

    c = TestClient(app)
    email = f"mfa_{uuid.uuid4().hex[:10]}@example.com"
    r = c.post("/api/v1/auth/signup", json={"full_name": "Mfa Owner", "email": email, "password": "OwnerPass1",
                                            "organization_name": f"Mfa {uuid.uuid4().hex[:6]}"})
    assert r.status_code == 200, r.text
    return c, email


def _enable(c):
    secret = c.post("/api/v1/auth/2fa/setup").json()["secret"]
    r = c.post("/api/v1/auth/2fa/enable", json={"code": mfa.totp(secret)})
    assert r.status_code == 200, r.text
    return secret, r.json()["recovery_codes"]


def _fresh_login(email):
    from app.main import app

    c = TestClient(app)
    r = c.post("/api/v1/auth/login", json={"email": email, "password": "OwnerPass1"})
    assert r.status_code == 200, r.text
    return c, r.json()


def test_totp_matches_rfc6238_vector():
    # RFC 6238 appendix B, SHA1, secret "12345678901234567890", T=59 -> 94287082 (8 digits); last 6 = 287082
    import base64

    secret = base64.b32encode(b"12345678901234567890").decode().rstrip("=")
    assert mfa.totp(secret, at=59) == "287082"


def test_setup_then_password_login_needs_the_code(monkeypatch):
    c, email = _signup()
    secret, codes = _enable(c)
    assert len(codes) == 10
    assert c.get("/api/v1/auth/me").json()["user"]["mfa_enabled"] is True

    c2, body = _fresh_login(email)
    assert body["mfa_required"] is True and body["user"] is None
    assert c2.get("/api/v1/auth/me").json()["user"] is None  # no session before the code

    # the code used to enable is spent; wait for the next step instead of replaying it
    real = time.time
    monkeypatch.setattr(mfa.time, "time", lambda: real() + 30)
    r = c2.post("/api/v1/auth/login/2fa", json={"challenge": body["challenge"], "code": mfa.totp(secret)})
    assert r.status_code == 200, r.text
    assert c2.get("/api/v1/auth/me").json()["user"]["email"] == email


def test_a_code_cannot_be_used_twice(monkeypatch):
    c, email = _signup()
    secret, _ = _enable(c)
    real = time.time
    monkeypatch.setattr(mfa.time, "time", lambda: real() + 60)
    code = mfa.totp(secret)
    _, b1 = _fresh_login(email)
    assert TestClient(__import__("app.main", fromlist=["app"]).app).post(
        "/api/v1/auth/login/2fa", json={"challenge": b1["challenge"], "code": code}).status_code == 200
    c3, b2 = _fresh_login(email)
    assert c3.post("/api/v1/auth/login/2fa", json={"challenge": b2["challenge"], "code": code}).status_code == 401


def test_recovery_code_works_once():
    c, email = _signup()
    _, codes = _enable(c)
    c2, b = _fresh_login(email)
    assert c2.post("/api/v1/auth/login/2fa", json={"challenge": b["challenge"], "recovery_code": codes[0]}).status_code == 200
    c3, b3 = _fresh_login(email)
    assert c3.post("/api/v1/auth/login/2fa", json={"challenge": b3["challenge"], "recovery_code": codes[0]}).status_code == 401
    assert c.get("/api/v1/auth/2fa").json()["recovery_codes_left"] == 9


def test_challenge_dies_after_five_wrong_codes():
    c, email = _signup()
    _enable(c)
    c2, b = _fresh_login(email)
    for _ in range(mfa.CHALLENGE_MAX_ATTEMPTS):
        assert c2.post("/api/v1/auth/login/2fa", json={"challenge": b["challenge"], "code": "000000"}).status_code == 401
    r = c2.post("/api/v1/auth/login/2fa", json={"challenge": b["challenge"], "code": "000000"})
    assert r.status_code == 401 and "Too many" in r.json()["detail"]


def test_org_requirement_blocks_members_until_they_set_it_up():
    owner, _ = _signup()
    assert owner.put("/api/v1/orgs/me/security", json={"require_mfa": True}).status_code == 409  # owner first
    _enable(owner)
    assert owner.put("/api/v1/orgs/me/security", json={"require_mfa": True}).json()["require_mfa"] is True

    from app.main import app

    m_email = f"mem_{uuid.uuid4().hex[:8]}@example.com"
    assert owner.post("/api/v1/orgs/me/members", json={"full_name": "Team Member", "email": m_email,
                                                       "password": "MemberPass1", "role": "analyst"}).status_code == 200
    member = TestClient(app)
    assert member.post("/api/v1/auth/login", json={"email": m_email, "password": "MemberPass1"}).status_code == 200
    me = member.get("/api/v1/auth/me").json()["user"]
    assert me["mfa_setup_required"] is True
    blocked = member.get("/api/v1/projects")
    assert blocked.status_code == 403 and blocked.json()["detail"]["code"] == "MFA_SETUP_REQUIRED"
    _enable(member)
    assert member.get("/api/v1/projects").status_code == 200
    # and with the requirement on, members cannot turn it off
    assert member.post("/api/v1/auth/2fa/disable", json={"code": "123456"}).status_code == 400
