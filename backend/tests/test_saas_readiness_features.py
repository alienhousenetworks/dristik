"""Tests for SaaS readiness additions: Razorpay subscriptions, email verification, invite links, shared login lockout."""
from __future__ import annotations

import hashlib
import hmac
import json
import time
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.domain.commercial import plan_limits
from app.domain.commercial.payments.razorpay import subscription_signature
from app.domain.commercial.payments.store import OrderRecord, SubscriptionRecord, get_payment_store
from app.identity import service
from app.identity.store import reset_store
from app.main import app


@pytest.fixture()
def client(tmp_path, monkeypatch):
    reset_store(str(tmp_path / "identity.db"))
    get_payment_store().clear()
    monkeypatch.setattr(settings, "RAZORPAY_KEY_ID", "rzp_test_123")
    monkeypatch.setattr(settings, "RAZORPAY_KEY_SECRET", "rzp_secret_abc")
    monkeypatch.setattr(settings, "RAZORPAY_WEBHOOK_SECRET", "whsec_test_xyz")
    monkeypatch.setattr(settings, "DEBUG", True)
    service.reset_login_failures()
    with TestClient(app) as c:
        yield c
    get_payment_store().clear()


def _signup(client: TestClient, email: str = "owner@acme.test", org: str = "Acme Corp"):
    res = client.post(
        "/api/v1/auth/signup",
        json={"full_name": "Alice Owner", "email": email, "password": "Password123!", "organization_name": org},
    )
    assert res.status_code == 200, res.text
    return res.json()


def test_email_verification_and_optional_login_gate(client, monkeypatch):
    data = _signup(client, "verify@acme.test", "Verify Co")
    assert data["user"]["email_verified"] is False
    token = data["verification_token"]

    # When REQUIRE_EMAIL_VERIFICATION is enabled, unverified login is blocked.
    monkeypatch.setenv("REQUIRE_EMAIL_VERIFICATION", "true")
    client.post("/api/v1/auth/logout")
    blocked = client.post("/api/v1/auth/login", json={"email": "verify@acme.test", "password": "Password123!"})
    assert blocked.status_code == 401
    assert "Verify your email" in blocked.json()["detail"]

    # Verify email with single-use token.
    ok = client.post("/api/v1/auth/verify-email", json={"token": token})
    assert ok.status_code == 200
    assert ok.json()["user"]["email_verified"] is True

    # Reusing the same token fails.
    again = client.post("/api/v1/auth/verify-email", json={"token": token})
    assert again.status_code == 400

    # Login now succeeds even with REQUIRE_EMAIL_VERIFICATION=true.
    logged = client.post("/api/v1/auth/login", json={"email": "verify@acme.test", "password": "Password123!"})
    assert logged.status_code == 200


def test_email_link_team_invitation_flow(client):
    _signup(client, "boss@team.test", "Team Org")

    inv_res = client.post(
        "/api/v1/orgs/me/invitations",
        json={"email": "teammate@team.test", "full_name": "Bob Analyst", "role": "analyst"},
    )
    assert inv_res.status_code == 200, inv_res.text
    body = inv_res.json()
    invite_url = body["invite_url"]
    token = invite_url.split("token=")[1]
    invite_id = body["invitation"]["invite_id"]

    listed = client.get("/api/v1/orgs/me/invitations")
    assert listed.status_code == 200
    assert any(i["invite_id"] == invite_id for i in listed.json()["invitations"])

    # Public preview works without auth.
    client.post("/api/v1/auth/logout")
    preview = client.get(f"/api/v1/auth/invitations/{token}")
    assert preview.status_code == 200
    assert preview.json()["org_name"] == "Team Org"
    assert preview.json()["role"] == "analyst"

    # Accept invitation creates verified user in the org and sets session.
    acc = client.post(
        "/api/v1/auth/accept-invite",
        json={"token": token, "full_name": "Bob Analyst", "password": "NewPassword123!"},
    )
    assert acc.status_code == 200, acc.text
    user = acc.json()["user"]
    assert user["email"] == "teammate@team.test"
    assert user["email_verified"] is True
    assert user["role"] == "analyst"

    # Token cannot be reused.
    reuse = client.post(
        "/api/v1/auth/accept-invite",
        json={"token": token, "full_name": "Bob", "password": "NewPassword123!"},
    )
    assert reuse.status_code == 400


def test_shared_db_login_lockout(client):
    _signup(client, "lock@acme.test", "Lock Org")
    client.post("/api/v1/auth/logout")
    for _ in range(5):
        r = client.post("/api/v1/auth/login", json={"email": "lock@acme.test", "password": "WrongPassword1!"})
        assert r.status_code == 401
    # 6th attempt even with right password is locked out via shared IdentityStore table.
    locked = client.post("/api/v1/auth/login", json={"email": "lock@acme.test", "password": "Password123!"})
    assert locked.status_code == 401
    assert "Too many attempts" in locked.json()["detail"]


def test_razorpay_subscription_lifecycle_and_webhooks(client):
    signup_data = _signup(client, "sub@acme.test", "Sub Org")
    org_id = signup_data["user"]["org_id"]

    # Mock Razorpay /v1/plans and /v1/subscriptions HTTP calls.
    plan_resp = MagicMock(status_code=200)
    plan_resp.json.return_value = {"id": "plan_rzp_001"}
    sub_resp = MagicMock(status_code=200)
    sub_resp.json.return_value = {
        "id": "sub_rzp_001",
        "status": "created",
        "short_url": "https://rzp.io/i/sub_rzp_001",
    }
    cancel_resp = MagicMock(status_code=200)
    cancel_resp.json.return_value = {"id": "sub_rzp_001", "status": "active"}

    mock_http = AsyncMock()
    mock_http.__aenter__.return_value = mock_http
    mock_http.post.side_effect = [plan_resp, sub_resp, cancel_resp]

    with patch("app.api.routes.platform.payments.httpx.AsyncClient", return_value=mock_http):
        created = client.post("/api/v1/payments/subscriptions", json={"plan_id": "monitoring-growth"})
        assert created.status_code == 200, created.text
        assert created.json()["subscription_id"] == "sub_rzp_001"

        # Invalid signature rejected.
        bad = client.post(
            "/api/v1/payments/subscriptions/sub_rzp_001/verify",
            json={"razorpay_payment_id": "pay_001", "razorpay_signature": "bad"},
        )
        assert bad.status_code == 400

        # Valid signature activates subscription.
        sig = subscription_signature("rzp_secret_abc", "pay_001", "sub_rzp_001")
        good = client.post(
            "/api/v1/payments/subscriptions/sub_rzp_001/verify",
            json={"razorpay_payment_id": "pay_001", "razorpay_signature": sig},
        )
        assert good.status_code == 200
        assert good.json()["subscription"]["status"] == "active"

        # plan_limits now resolves the active recurring subscription.
        active = plan_limits.active_plan(org_id)
        assert active["source"] == "subscription"
        assert active["plan_id"] == "monitoring-growth"

        # subscription.charged webhook grants monthly included audit credits idempotently.
        before_bal = client.get("/api/v1/payments/credits/balance").json()["credit_balance"]
        wh_payload = json.dumps({
            "event": "subscription.charged",
            "payload": {
                "subscription": {"entity": {"id": "sub_rzp_001", "current_start": time.time(), "current_end": time.time() + 30 * 86400}},
                "payment": {"entity": {"id": "pay_renewal_002"}},
            },
        }).encode()
        wh_sig = hmac.new(b"whsec_test_xyz", wh_payload, hashlib.sha256).hexdigest()
        wh1 = client.post(
            "/api/v1/payments/webhooks/razorpay",
            content=wh_payload,
            headers={"x-razorpay-signature": wh_sig, "x-razorpay-event-id": "evt_sub_1"},
        )
        assert wh1.status_code == 200
        assert wh1.json()["credits_added"] == 40  # 4 included audits * 10 credits
        after_bal = client.get("/api/v1/payments/credits/balance").json()["credit_balance"]
        assert after_bal == before_bal + 40

        # Duplicate webhook event is ignored.
        wh2 = client.post(
            "/api/v1/payments/webhooks/razorpay",
            content=wh_payload,
            headers={"x-razorpay-signature": wh_sig, "x-razorpay-event-id": "evt_sub_1"},
        )
        assert wh2.json()["duplicate"] is True

        # Cancel at cycle end.
        cancelled = client.post("/api/v1/payments/subscriptions/sub_rzp_001/cancel", json={"cancel_at_cycle_end": True})
        assert cancelled.status_code == 200
        assert cancelled.json()["subscription"]["cancel_at_cycle_end"] is True

        # Refund webhook marks order refunded.
        get_payment_store().save_order(OrderRecord(
            order_id="order_ref_1", plan_id="starter", plan_name="Starter",
            amount_inr=999, amount_paise=99900, target_url="https://acme.test",
            org_id=org_id, status="paid", payment_id="pay_ref_1",
        ))
        ref_payload = json.dumps({
            "event": "payment.refunded",
            "payload": {"payment": {"entity": {"id": "pay_ref_1"}}},
        }).encode()
        ref_sig = hmac.new(b"whsec_test_xyz", ref_payload, hashlib.sha256).hexdigest()
        ref_res = client.post(
            "/api/v1/payments/webhooks/razorpay",
            content=ref_payload,
            headers={"x-razorpay-signature": ref_sig, "x-razorpay-event-id": "evt_ref_1"},
        )
        assert ref_res.status_code == 200
        assert ref_res.json()["refunded"] is True
        assert get_payment_store().get_order("order_ref_1").status == "refunded"


def _webhook(client, event_id: str, event: str, **entities):
    raw = json.dumps({"event": event, "payload": {k: {"entity": v} for k, v in entities.items()}}).encode()
    sig = hmac.new(b"whsec_test_xyz", raw, hashlib.sha256).hexdigest()
    res = client.post("/api/v1/payments/webhooks/razorpay", content=raw,
                      headers={"x-razorpay-signature": sig, "x-razorpay-event-id": event_id})
    assert res.status_code == 200, res.text
    return res.json()


def _sub(org_id: str, status: str, **kw) -> SubscriptionRecord:
    rec = SubscriptionRecord(subscription_id="sub_1", org_id=org_id, plan_id="monitoring-growth", plan_name="Growth",
                             razorpay_plan_id="plan_1", amount_inr=100, amount_paise=10000, status=status, **kw)
    get_payment_store().save_subscription(rec)
    return rec


def test_partial_refund_changes_nothing_and_a_full_one_does(client):
    org_id = _signup(client, "ref@acme.test", "Ref Org")["user"]["org_id"]
    store = get_payment_store()
    store.save_order(OrderRecord(order_id="o1", plan_id="starter", plan_name="Starter", amount_inr=999, amount_paise=99900,
                                 target_url="https://acme.test", org_id=org_id, status="paid", payment_id="pay_1"))
    assert _webhook(client, "e1", "refund.processed", refund={"payment_id": "pay_1", "amount": 100})["partial"] is True
    assert store.get_order("o1").status == "paid"
    assert _webhook(client, "e2", "refund.processed", refund={"payment_id": "pay_1", "amount": 99900})["refunded"] is True
    assert store.get_order("o1").status == "refunded"


def test_a_late_webhook_does_not_revive_a_cancelled_subscription(client):
    org_id = _signup(client, "late@acme.test", "Late Org")["user"]["org_id"]
    _sub(org_id, "cancelled")
    _webhook(client, "e1", "subscription.activated", subscription={"id": "sub_1"})
    assert get_payment_store().get_subscription("sub_1").status == "cancelled"


def test_a_second_subscription_is_refused_while_one_runs(client):
    org_id = _signup(client, "two@acme.test", "Two Org")["user"]["org_id"]
    _sub(org_id, "active", current_end=time.time() + 86400)
    res = client.post("/api/v1/payments/subscriptions", json={"plan_id": "monitoring-growth"})
    assert res.status_code == 409 and "SUBSCRIPTION_EXISTS" in res.text


def test_unverified_login_is_refused_with_a_fresh_link(client, monkeypatch):
    _signup(client, "unv@acme.test", "Unv Org")
    client.post("/api/v1/auth/logout")
    monkeypatch.setenv("REQUIRE_EMAIL_VERIFICATION", "1")
    res = client.post("/api/v1/auth/login", json={"email": "unv@acme.test", "password": "Password123!"})
    assert res.status_code in (401, 403) and "verif" in res.text.lower()
