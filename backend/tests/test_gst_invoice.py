"""
Tests for GST Tax Invoice Generator & UPI Payload
"""
import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.core.config import settings
from app.payments.store import payment_store, OrderRecord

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

def test_gst_invoice_generation_intrastate():
    # Save legitimate order record first
    payment_store.save_order(OrderRecord(
        order_id="diagnostic_order_123",
        plan_id="diagnostic",
        plan_name="Diagnostic Deep-Dive",
        amount_inr=4999,
        amount_paise=499900,
        target_url="https://bangalorestartup.in",
        customer_email="rohan@bangalorestartup.in",
        customer_name="Rohan Sharma",
        company_name="Bangalore Tech Pvt Ltd",
        org_id=client.org_id,
    ))

    # Purchase receipt generation - 0% Tax (Section 22 CGST Act Exempt)
    req = {
        "order_id": "diagnostic_order_123",
        "customer_name": "Rohan Sharma",
        "customer_email": "rohan@bangalorestartup.in",
        "company_name": "Bangalore Tech Pvt Ltd",
        "gstin": "29ABCDE1234F1Z5",
        "state_code": "29",
        "address": "Koramangala, Bangalore"
    }
    res = client.post("/api/v1/payments/invoice", json=req)
    assert res.status_code == 200
    data = res.json()
    assert data["base_amount_inr"] == 4999
    assert data["cgst_amount_inr"] == 0
    assert data["sgst_amount_inr"] == 0
    assert data["igst_amount_inr"] == 0
    assert data["total_amount_inr"] == 4999

def test_gst_invoice_generation_interstate():
    payment_store.save_order(OrderRecord(
        order_id="diagnostic_order_456",
        plan_id="diagnostic",
        plan_name="Diagnostic Deep-Dive",
        amount_inr=4999,
        amount_paise=499900,
        target_url="https://mumbaisaas.com",
        customer_email="priya@mumbaisaas.com",
        customer_name="Priya Deshmukh",
        company_name="Mumbai SaaS LLP",
        org_id=client.org_id,
    ))

    # Interstate purchase receipt - 0% Tax
    req = {
        "order_id": "diagnostic_order_456",
        "customer_name": "Priya Deshmukh",
        "customer_email": "priya@mumbaisaas.com",
        "company_name": "Mumbai SaaS LLP",
        "gstin": "27ABCDE1234F1Z5",
        "state_code": "27",
        "address": "Bandra Kurla Complex, Mumbai"
    }
    res = client.post("/api/v1/payments/invoice", json=req)
    assert res.status_code == 200
    data = res.json()
    assert data["cgst_amount_inr"] == 0
    assert data["sgst_amount_inr"] == 0
    assert data["igst_amount_inr"] == 0
    assert data["total_amount_inr"] == 4999

def test_gst_invoice_nonexistent_order_fails_closed():
    # Nonexistent orders must fail closed with 404 (never invent fake invoice)
    req = {
        "order_id": "nonexistent_order_999",
        "customer_name": "Fake Customer",
        "customer_email": "fake@example.com"
    }
    res = client.post("/api/v1/payments/invoice", json=req)
    assert res.status_code == 404

def test_order_creation_contains_upi_payload(monkeypatch):
    monkeypatch.setattr(settings, "ALLOW_PAYMENT_TEST_MOCKS", True)
    order_req = {
        "plan_id": "diagnostic",
        "target_url": "https://example.com",
        "customer_name": "Test User"
    }
    # No UPI payee configured: no intent link is invented.
    monkeypatch.setattr(settings, "RAZORPAY_UPI_VPA", None)
    res = client.post("/api/v1/payments/create-order", json=order_req)
    assert res.status_code == 200
    assert res.json()["upi_intent_url"] == ""

    monkeypatch.setattr(settings, "RAZORPAY_UPI_VPA", "dristik@icici")
    res = client.post("/api/v1/payments/create-order", json=order_req)
    assert res.status_code == 200
    data = res.json()
    assert "upi_intent_url" in data
    assert "upi://pay?pa=dristik%40icici" in data["upi_intent_url"]
    assert data["gst_amount_inr"] == 0
    assert data["total_amount_inr"] == 4999


def test_invoice_of_another_organization_is_not_visible():
    payment_store.save_order(OrderRecord(
        order_id="foreign_order_789", plan_id="diagnostic", plan_name="Diagnostic Deep-Dive",
        amount_inr=4999, amount_paise=499900, target_url="https://other.example",
        customer_email="someone@other.example", org_id="org_someone_else",
    ))
    res = client.post("/api/v1/payments/invoice", json={
        "order_id": "foreign_order_789", "customer_name": "x", "customer_email": "x@example.com",
        "state_code": "29", "address": "x",
    })
    assert res.status_code == 404
