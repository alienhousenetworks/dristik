import pytest
import hmac
import hashlib
from fastapi.testclient import TestClient
from app.main import app
from app.core.config import settings

import uuid as _uuid


def _signed_client():
    c = TestClient(app, base_url="https://testserver")
    res = c.post("/api/v1/auth/signup", json={
        "full_name": "Payments Owner",
        "email": f"pay_{_uuid.uuid4().hex[:8]}@example.com",
        "password": "OwnerPass1",
        "organization_name": "Payments Org",
    })
    assert res.status_code == 200, res.text
    c.org_id = res.json()["user"]["org_id"]
    return c


# Payment routes require a signed-in user; orders belong to that user's organization.
# A fresh user per test: other suites reset the identity store between tests.
client = None


@pytest.fixture(autouse=True)
def _fresh_signed_client():
    global client
    client = _signed_client()
    yield

def test_payments_config_endpoint():
    response = client.get("/api/v1/payments/config")
    assert response.status_code == 200
    data = response.json()
    assert "razorpay_key_id" in data
    assert "currency" in data
    assert data["currency"] == "INR"
    assert data["brand_name"] == "Dristik AI"

def test_payments_plans_catalog():
    response = client.get("/api/v1/payments/plans")
    assert response.status_code == 200
    data = response.json()
    assert "one_time_audits" in data
    assert "continuous_monitoring" in data
    
    # Verify pricing catalog
    plans = {p["id"]: p for p in data["one_time_audits"]}
    assert "free_scan" in plans
    assert "starter" in plans
    assert "professional" in plans
    assert "business" in plans
    assert "enterprise" in plans
    
    assert plans["free_scan"]["price_inr"] == 0
    assert plans["starter"]["price_inr"] == 1499
    assert plans["professional"]["price_inr"] == 3499
    assert plans["business"]["price_inr"] == 9999
    assert plans["enterprise"]["price_inr"] == 49999

def test_create_order_fails_closed_without_credentials_or_test_mode(monkeypatch):
    monkeypatch.setattr(settings, "ALLOW_PAYMENT_TEST_MOCKS", False)
    monkeypatch.setattr(settings, "RAZORPAY_KEY_ID", "")
    monkeypatch.setattr(settings, "RAZORPAY_KEY_SECRET", "")
    order_req = {
        "plan_id": "professional",
        "target_url": "https://supabase.com",
        "customer_name": "Test Founder",
        "customer_email": "founder@supabase.com"
    }
    order_res = client.post("/api/v1/payments/create-order", json=order_req)
    assert order_res.status_code == 503

def test_verify_payment_rejects_unauthorized_signature(monkeypatch):
    monkeypatch.setattr(settings, "ALLOW_PAYMENT_TEST_MOCKS", False)
    verify_req = {
        "razorpay_order_id": "order_fake_123",
        "razorpay_payment_id": "pay_fake_456",
        "razorpay_signature": "mock_sig_invalid",
        "plan_id": "professional",
        "target_url": "https://supabase.com",
        "customer_email": "founder@supabase.com"
    }
    verify_res = client.post("/api/v1/payments/verify-payment", json=verify_req)
    assert verify_res.status_code == 400

def test_create_order_and_verify_flow_with_test_mocks(monkeypatch):
    monkeypatch.setattr(settings, "ALLOW_PAYMENT_TEST_MOCKS", True)

    # 1. Create order
    order_req = {
        "plan_id": "professional",
        "target_url": "https://supabase.com",
        "customer_name": "Test Founder",
        "customer_email": "founder@supabase.com",
        "company_name": "Supabase Inc."
    }
    order_res = client.post("/api/v1/payments/create-order", json=order_req)
    assert order_res.status_code == 200
    order_data = order_res.json()
    assert order_data["plan_id"] == "professional"
    assert order_data["amount_inr"] == 3499
    assert order_data["gst_amount_inr"] == 0
    assert order_data["total_amount_inr"] == 3499
    assert "order_id" in order_data

    # 2. Verify payment & voucher generation
    verify_req = {
        "razorpay_order_id": order_data["order_id"],
        "razorpay_payment_id": "pay_test_99881122",
        "razorpay_signature": "mock_sig_valid123",
        "plan_id": "professional",
        "target_url": "https://supabase.com",
        "customer_email": "founder@supabase.com"
    }
    verify_res = client.post("/api/v1/payments/verify-payment", json=verify_req)
    assert verify_res.status_code == 200
    voucher_data = verify_res.json()
    assert voucher_data["success"] is True
    assert voucher_data["voucher_code"].startswith("DRISTIK-PROFESSIONAL-")
    assert voucher_data["plan_id"] == "professional"
    assert voucher_data["target_url"] == "https://supabase.com"

    # Replaying the same verification never grants anything twice.
    replay = client.post("/api/v1/payments/verify-payment", json=verify_req)
    assert replay.status_code == 200
    assert replay.json()["voucher_code"] == voucher_data["voucher_code"]


def test_post_analysis_voucher_entitlement_enforcement(monkeypatch):
    """Verifies that POST /analyses strictly validates voucher domain binding and authenticity."""
    from app.core.config import settings
    monkeypatch.setattr(settings, "TOGETHER_API_KEY", "mock_key")

    # Sign up an authenticated user with valid password and unique email
    import uuid
    uid = uuid.uuid4().hex[:6]
    signup_res = client.post("/api/v1/auth/signup", json={
        "full_name": "Voucher Test User",
        "email": f"voucher_{uid}@supabase.com",
        "password": "OwnerPass1!",
        "organization_name": "Supabase Test Org",
    })
    assert signup_res.status_code == 200, signup_res.text
    assert "token" not in signup_res.json()

    # 1. Non-existent voucher must return 403 Forbidden
    resp_fake = client.post(
        "/api/v1/analyses",
        json={"website_url": "https://supabase.com", "voucher_code": "DRISTIK-FAKE-12345", "max_crawl_pages": 5},
    )
    assert resp_fake.status_code == 403
    assert "ENTITLEMENT_VIOLATION" in resp_fake.json()["detail"]

    # 2. Create a legitimate voucher bound to https://supabase.com
    from app.payments.store import get_payment_store
    store = get_payment_store()
    voucher = store.issue_voucher(
        order_id="order_test_entitle",
        plan_id="professional",
        target_url="https://supabase.com",
        payment_id="pay_test_entitle",
        max_pages=10
    )

    # 3. Attempt to use voucher on mismatched domain (https://attacker.com) must return 403 Forbidden
    resp_mismatch = client.post(
        "/api/v1/analyses",
        json={"website_url": "https://attacker.com", "voucher_code": voucher.voucher_code, "max_crawl_pages": 5},
    )
    assert resp_mismatch.status_code == 403
    assert "ENTITLEMENT_VIOLATION" in resp_mismatch.json()["detail"]


    # 4. A mismatch does not spend it. The first real use does, and only that one.
    ok = {"website_url": "https://supabase.com", "voucher_code": voucher.voucher_code, "max_crawl_pages": 5}
    if store.get_voucher(voucher.voucher_code).redeemed_count:
        pytest.fail("a refused request spent the voucher")
    monkeypatch.setattr("app.api.routes.audits.analyses._process_without_worker_loop", lambda *_: None)
    dearer = client.post("/api/v1/analyses", json={**ok, "audit_tier": "enterprise"})
    assert dearer.status_code == 403 and "up to the Growth Intelligence tier" in dearer.json()["detail"]
    ok["audit_tier"] = "growth"
    first = client.post("/api/v1/analyses", json=ok)
    assert first.status_code in (200, 201, 202), first.text
    again = client.post("/api/v1/analyses", json=ok)
    assert again.status_code == 403 and "already been used" in again.json()["detail"]
    # 5. An audit that never got to run gives it back once.
    assert store.release_voucher(first.json()["analysis_id"]) is True
    assert store.release_voucher(first.json()["analysis_id"]) is False


def test_every_one_time_plan_covers_its_own_page_count_and_a_dearer_plan_never_covers_less():
    from app.api.routes.platform.payments import AUDIT_PLANS
    from app.domain.commercial.tiers import _VOUCHER_TIERS, get_tier_spec, tier_within, voucher_tier

    assert set(_VOUCHER_TIERS) == {p["id"] for p in AUDIT_PLANS}
    for plan in AUDIT_PLANS:
        assert get_tier_spec(voucher_tier(plan["id"])).features.max_pages >= plan["limits"]["max_pages"]
    assert voucher_tier("growth") == "premium"  # the plan, not the mid-level tier of the same name
    assert tier_within("starter", "premium") and not tier_within("enterprise", "premium")
    assert voucher_tier("monitoring-growth") == "basic"


def test_a_voucher_used_at_the_same_moment_is_accepted_once():
    from concurrent.futures import ThreadPoolExecutor

    from app.payments.store import get_payment_store

    store, uid = get_payment_store(), _uuid.uuid4().hex[:8]
    code = store.issue_voucher(f"order_race_{uid}", "professional", "https://a.example", f"pay_{uid}", 10).voucher_code
    with ThreadPoolExecutor(8) as pool:
        got = list(pool.map(lambda i: store.redeem_voucher(code, "https://a.example", 5, f"run_{uid}_{i}", "growth")[0], range(8)))
    assert got.count(True) == 1


@pytest.mark.parametrize("rerun,left", [(None, 0), ("a:rerun:1", 1)])
def test_a_failed_audit_gives_the_voucher_back_but_a_failed_rerun_does_not(monkeypatch, rerun, left):
    import asyncio

    from app.orchestration.orchestrator import AnalysisOrchestrator
    from app.payments.store import get_payment_store

    store, uid = get_payment_store(), _uuid.uuid4().hex[:8]
    code = store.issue_voucher(f"order_fail_{uid}", "professional", "https://a.example", f"pay_{uid}", 10).voucher_code
    orch = AnalysisOrchestrator()
    run = orch.create_run("https://a.example", org_id=client.org_id, audit_tier="basic")
    assert store.redeem_voucher(code, "https://a.example", 1, run.analysis_id, "basic")[0]

    async def broken(*_a, **_k):
        raise RuntimeError("site unreachable")

    monkeypatch.setattr(orch, "_emit_event", broken)
    try:
        asyncio.run(orch.execute_analysis_pipeline(run.analysis_id, "https://a.example", 1, audit_tier="basic", credit_reference_id=rerun))
    except RuntimeError:
        pass
    assert store.get_voucher(code).redeemed_count == left


def _rzp_signature(secret: str, body: bytes) -> str:
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def test_razorpay_webhook_verifies_signature_and_grants_credits_once(monkeypatch):
    import json as _json
    from app.identity.store import get_store
    from app.payments.store import payment_store, OrderRecord
    from app.domain.commercial.tiers import CREDIT_PACKS

    pack = CREDIT_PACKS[0]
    monkeypatch.setattr(settings, "RAZORPAY_WEBHOOK_SECRET", "whsec_test")
    order_id = f"order_wh_{_uuid.uuid4().hex[:8]}"
    payment_store.save_order(OrderRecord(
        order_id=order_id, plan_id=pack["id"], plan_name=pack["name"],
        amount_inr=int(pack["price_inr"]), amount_paise=int(pack["price_inr"]) * 100,
        target_url="https://example.com", org_id=client.org_id,
    ))
    before = get_store().get_credit_balance(client.org_id)
    event = {
        "event": "payment.captured",
        "payload": {"payment": {"entity": {"id": f"pay_wh_{_uuid.uuid4().hex[:8]}", "order_id": order_id,
                                           "amount": int(pack["price_inr"]) * 100}}},
    }
    body = _json.dumps(event).encode()
    anon = TestClient(app)

    bad = anon.post("/api/v1/payments/webhooks/razorpay", content=body,
                    headers={"x-razorpay-signature": "forged", "content-type": "application/json"})
    assert bad.status_code == 400

    headers = {"x-razorpay-signature": _rzp_signature("whsec_test", body), "x-razorpay-event-id": f"evt_{order_id}",
               "content-type": "application/json"}
    ok = anon.post("/api/v1/payments/webhooks/razorpay", content=body, headers=headers)
    assert ok.status_code == 200 and ok.json()["credits_added"] == int(pack["credits"])
    assert get_store().get_credit_balance(client.org_id) == before + int(pack["credits"])

    dup = anon.post("/api/v1/payments/webhooks/razorpay", content=body, headers=headers)
    assert dup.json().get("duplicate") is True
    assert get_store().get_credit_balance(client.org_id) == before + int(pack["credits"])


def test_razorpay_webhook_rejects_amount_mismatch(monkeypatch):
    import json as _json
    from app.payments.store import payment_store, OrderRecord

    monkeypatch.setattr(settings, "RAZORPAY_WEBHOOK_SECRET", "whsec_test")
    order_id = f"order_mm_{_uuid.uuid4().hex[:8]}"
    payment_store.save_order(OrderRecord(
        order_id=order_id, plan_id="professional", plan_name="Professional", amount_inr=3499,
        amount_paise=349900, target_url="https://example.com", org_id=client.org_id,
    ))
    body = _json.dumps({"event": "payment.captured", "payload": {"payment": {"entity": {
        "id": "pay_mm", "order_id": order_id, "amount": 100}}}}).encode()
    res = TestClient(app).post("/api/v1/payments/webhooks/razorpay", content=body, headers={
        "x-razorpay-signature": _rzp_signature("whsec_test", body), "content-type": "application/json"})
    assert res.json().get("ignored") == "amount_mismatch"
    assert payment_store.get_order(order_id).status == "created"


def test_verify_payment_credits_the_ordering_org_not_the_requested_one(monkeypatch):
    from app.identity.store import get_store
    from app.payments.razorpay import payment_signature
    from app.payments.store import payment_store, OrderRecord
    from app.domain.commercial.tiers import CREDIT_PACKS

    pack = CREDIT_PACKS[0]
    monkeypatch.setattr(settings, "ALLOW_PAYMENT_TEST_MOCKS", False)
    monkeypatch.setattr(settings, "RAZORPAY_KEY_SECRET", "rzp_secret_test")
    order_id = f"order_v_{_uuid.uuid4().hex[:8]}"
    payment_store.save_order(OrderRecord(
        order_id=order_id, plan_id=pack["id"], plan_name=pack["name"],
        amount_inr=int(pack["price_inr"]), amount_paise=int(pack["price_inr"]) * 100,
        target_url="https://example.com", org_id=client.org_id,
    ))
    other = _signed_client()
    other_before = get_store().get_credit_balance(other.org_id)
    payment_id = f"pay_v_{_uuid.uuid4().hex[:8]}"
    res = client.post("/api/v1/payments/verify-payment", json={
        "razorpay_order_id": order_id, "razorpay_payment_id": payment_id,
        "razorpay_signature": payment_signature("rzp_secret_test", order_id, payment_id),
        "plan_id": pack["id"], "org_id": other.org_id,
    })
    assert res.status_code == 200, res.text
    assert get_store().get_credit_balance(other.org_id) == other_before
    assert res.json()["credits_added"] == pack["credits"]
    assert res.json()["voucher_code"] is None and payment_store.voucher_for_order(order_id) is None
