"""Razorpay order and subscription signatures and endpoints.

Checkout lives on the payments route. Signature bytes are produced here
so the route and tests share one HMAC.
"""
from __future__ import annotations

import hashlib
import hmac
import os
from typing import Optional

ORDERS_URL = "https://api.razorpay.com/v1/orders"
PLANS_URL = "https://api.razorpay.com/v1/plans"
SUBSCRIPTIONS_URL = "https://api.razorpay.com/v1/subscriptions"


def payment_signature(secret: str, order_id: str, payment_id: str) -> str:
    return hmac.new(
        secret.encode("utf-8"),
        f"{order_id}|{payment_id}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def subscription_signature(secret: str, payment_id: str, subscription_id: str) -> str:
    """Razorpay Checkout HMAC for recurring subscriptions: hmac(secret, payment_id|subscription_id)."""
    return hmac.new(
        secret.encode("utf-8"),
        f"{payment_id}|{subscription_id}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def configured_plan_id(plan_id: str) -> Optional[str]:
    """Optional operator-supplied Razorpay plan_id from env (e.g. RAZORPAY_PLAN_ID_MONITORING_STARTER)."""
    key = "RAZORPAY_PLAN_ID_" + plan_id.strip().upper().replace("-", "_")
    val = (os.getenv(key) or "").strip()
    return val or None
