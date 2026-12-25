"""
Dristik AI Payment & Entitlement Store

Persists orders, verified payment receipts, entitlement vouchers and processed
webhook events in SQLite, so payment verification and delayed provider webhooks
work across restarts and across worker processes.

- An order records the organization that created it; credits for a verified
  payment always go to that organization, never to one named by the client.
- Marking an order paid is atomic and reports whether this call did it, so
  credits are granted exactly once even if the browser callback and the
  webhook race.
- Webhook event ids are recorded once (idempotent processing).
"""
from __future__ import annotations

import os
import sqlite3
from app.db.compat import connect as db_connect
import threading
import time
import uuid
from typing import List, Optional, Tuple

from pydantic import BaseModel, Field


class OrderRecord(BaseModel):
    order_id: str
    plan_id: str
    plan_name: str
    amount_inr: int
    amount_paise: int
    currency: str = "INR"
    target_url: str
    org_id: Optional[str] = None
    customer_name: Optional[str] = None
    customer_email: Optional[str] = None
    company_name: Optional[str] = None
    gstin: Optional[str] = None
    created_at: float = Field(default_factory=time.time)
    status: str = "created"  # created | paid | failed | refunded
    payment_id: Optional[str] = None
    signature: Optional[str] = None


class VoucherRecord(BaseModel):
    voucher_code: str
    order_id: str
    plan_id: str
    target_url: str
    payment_id: str
    max_pages: int
    created_at: float = Field(default_factory=time.time)
    redeemed_count: int = 0


class SubscriptionRecord(BaseModel):
    subscription_id: str
    org_id: str
    plan_id: str
    plan_name: str
    razorpay_plan_id: str
    status: str = "created"  # created | authenticated | active | pending | halted | cancelled | completed
    amount_inr: int
    amount_paise: int
    currency: str = "INR"
    short_url: Optional[str] = None
    current_start: Optional[float] = None
    current_end: Optional[float] = None
    cancel_at_cycle_end: bool = False
    cancelled_at: Optional[float] = None
    latest_payment_id: Optional[str] = None
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


# Time for Razorpay to retry a renewal charge before the plan stops.
SUBSCRIPTION_GRACE_SECONDS = 3 * 86400

_ORDER_FIELDS = list(OrderRecord.model_fields.keys())
_VOUCHER_FIELDS = list(VoucherRecord.model_fields.keys())
_SUBSCRIPTION_FIELDS = list(SubscriptionRecord.model_fields.keys())


class PaymentStore:
    def __init__(self, db_path: Optional[str] = None):
        self._explicit_path = db_path
        self._lock = threading.Lock()
        self._init()

    def _path(self) -> str:
        if self._explicit_path:
            return self._explicit_path
        from app.core.config import data_path, settings
        return settings.AUTH_DATABASE_PATH or data_path("dristik.db")

    def _connect(self) -> sqlite3.Connection:
        path = self._path()
        directory = os.path.dirname(path)
        if directory:
            os.makedirs(directory, exist_ok=True)
        conn = db_connect(path, timeout=15)
        conn.row_factory = sqlite3.Row
        return conn

    def _init(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """CREATE TABLE IF NOT EXISTS payment_orders (
                    order_id TEXT PRIMARY KEY, plan_id TEXT NOT NULL, plan_name TEXT NOT NULL,
                    amount_inr INTEGER NOT NULL, amount_paise INTEGER NOT NULL, currency TEXT NOT NULL,
                    target_url TEXT NOT NULL, org_id TEXT, customer_name TEXT, customer_email TEXT,
                    company_name TEXT, gstin TEXT, created_at REAL NOT NULL, status TEXT NOT NULL,
                    payment_id TEXT, signature TEXT)"""
            )
            conn.execute(
                """CREATE TABLE IF NOT EXISTS payment_vouchers (
                    voucher_code TEXT PRIMARY KEY, order_id TEXT NOT NULL, plan_id TEXT NOT NULL,
                    target_url TEXT NOT NULL, payment_id TEXT NOT NULL, max_pages INTEGER NOT NULL,
                    created_at REAL NOT NULL, redeemed_count INTEGER NOT NULL DEFAULT 0)"""
            )
            conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_payment_vouchers_order ON payment_vouchers(order_id)")
            conn.execute(
                """CREATE TABLE IF NOT EXISTS payment_voucher_uses (
                    analysis_id TEXT PRIMARY KEY, voucher_code TEXT NOT NULL, used_at REAL NOT NULL)"""
            )
            conn.execute(
                """CREATE TABLE IF NOT EXISTS payment_webhook_events (
                    provider TEXT NOT NULL, event_id TEXT NOT NULL, event_type TEXT NOT NULL,
                    received_at REAL NOT NULL, PRIMARY KEY (provider, event_id))"""
            )
            conn.execute(
                """CREATE TABLE IF NOT EXISTS payment_subscriptions (
                    subscription_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, plan_id TEXT NOT NULL,
                    plan_name TEXT NOT NULL, razorpay_plan_id TEXT NOT NULL, status TEXT NOT NULL,
                    amount_inr INTEGER NOT NULL, amount_paise INTEGER NOT NULL, currency TEXT NOT NULL,
                    short_url TEXT, current_start REAL, current_end REAL,
                    cancel_at_cycle_end INTEGER NOT NULL DEFAULT 0, cancelled_at REAL,
                    latest_payment_id TEXT, created_at REAL NOT NULL, updated_at REAL NOT NULL)"""
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_payment_subs_org ON payment_subscriptions(org_id, updated_at DESC)")
            conn.execute(
                """CREATE TABLE IF NOT EXISTS payment_razorpay_plans (
                    cache_key TEXT PRIMARY KEY, razorpay_plan_id TEXT NOT NULL, created_at REAL NOT NULL)"""
            )
            conn.commit()

    # -- orders -----------------------------------------------------------------
    def save_order(self, order: OrderRecord) -> OrderRecord:
        data = order.model_dump()
        cols = ", ".join(_ORDER_FIELDS)
        marks = ", ".join("?" for _ in _ORDER_FIELDS)
        with self._lock, self._connect() as conn:
            conn.execute(f"INSERT OR REPLACE INTO payment_orders ({cols}) VALUES ({marks})",
                         [data[f] for f in _ORDER_FIELDS])
            conn.commit()
        return order

    def get_order(self, order_id: str) -> Optional[OrderRecord]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM payment_orders WHERE order_id = ?", (order_id,)).fetchone()
        return OrderRecord(**{k: row[k] for k in _ORDER_FIELDS}) if row else None

    def list_orders(self, org_id: Optional[str], limit: int = 50, status: Optional[str] = None) -> List[OrderRecord]:
        if not org_id:
            return []
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM payment_orders WHERE org_id = ?{' AND status = ?' if status else ''} ORDER BY created_at DESC LIMIT ?",
                (org_id, status, limit) if status else (org_id, limit),
            ).fetchall()
        return [OrderRecord(**{k: r[k] for k in _ORDER_FIELDS}) for r in rows]

    def mark_order_paid(self, order_id: str, payment_id: str, signature: str) -> Optional[OrderRecord]:
        order, _ = self.mark_order_paid_once(order_id, payment_id, signature)
        return order

    def mark_order_paid_once(self, order_id: str, payment_id: str, signature: str) -> Tuple[Optional[OrderRecord], bool]:
        """Mark paid atomically. Returns (order, newly_paid)."""
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                "UPDATE payment_orders SET status = 'paid', payment_id = ?, signature = ? WHERE order_id = ? AND status NOT IN ('paid', 'refunded')",
                (payment_id, signature, order_id),
            )
            conn.commit()
            newly = cur.rowcount == 1
        return self.get_order(order_id), newly

    # -- vouchers ---------------------------------------------------------------
    def issue_voucher(self, order_id: str, plan_id: str, target_url: str, payment_id: str, max_pages: int) -> VoucherRecord:
        existing = self.voucher_for_order(order_id)
        if existing:
            return existing
        rec = VoucherRecord(
            voucher_code=f"DRISTIK-{plan_id.upper()}-{uuid.uuid4().hex[:8].upper()}",
            order_id=order_id, plan_id=plan_id, target_url=target_url,
            payment_id=payment_id, max_pages=max_pages,
        )
        data = rec.model_dump()
        cols = ", ".join(_VOUCHER_FIELDS)
        marks = ", ".join("?" for _ in _VOUCHER_FIELDS)
        with self._lock, self._connect() as conn:
            try:
                conn.execute(f"INSERT INTO payment_vouchers ({cols}) VALUES ({marks})", [data[f] for f in _VOUCHER_FIELDS])
                conn.commit()
            except sqlite3.IntegrityError:
                pass
        return self.voucher_for_order(order_id) or rec

    def voucher_for_order(self, order_id: str) -> Optional[VoucherRecord]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM payment_vouchers WHERE order_id = ?", (order_id,)).fetchone()
        return VoucherRecord(**{k: row[k] for k in _VOUCHER_FIELDS}) if row else None

    def get_voucher(self, voucher_code: str) -> Optional[VoucherRecord]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM payment_vouchers WHERE voucher_code = ?",
                               (voucher_code.strip().upper(),)).fetchone()
        return VoucherRecord(**{k: row[k] for k in _VOUCHER_FIELDS}) if row else None

    def redeem_voucher(
        self, voucher_code: Optional[str], target_url: str, requested_pages: int, analysis_id: str, audit_tier: str
    ) -> tuple[bool, str, int]:
        """Spend a voucher on one audit. It works once. Returns (accepted, reason, allowed_pages)."""
        if not voucher_code:
            return False, "No voucher code provided.", 1
        voucher = self.get_voucher(voucher_code)
        if not voucher:
            return False, f"Voucher '{voucher_code}' not found or invalid.", 1
        v_domain = voucher.target_url.replace("https://", "").replace("http://", "").split("/")[0].lower()
        t_domain = target_url.replace("https://", "").replace("http://", "").split("/")[0].lower()
        if v_domain and t_domain and v_domain != t_domain:
            return False, f"Voucher is issued for '{voucher.target_url}', not '{target_url}'.", 1
        from app.domain.commercial.tiers import get_tier_spec, tier_within, voucher_tier

        highest = voucher_tier(voucher.plan_id)
        if not tier_within(audit_tier, highest):
            return False, (
                f"It covers audits up to the {get_tier_spec(highest).name} tier, not {get_tier_spec(audit_tier).name}."
            ), 0
        if requested_pages > voucher.max_pages:
            return False, f"Voucher allows up to {voucher.max_pages} pages, but {requested_pages} were requested.", voucher.max_pages
        with self._lock, self._connect() as conn:
            claimed = conn.execute(
                "UPDATE payment_vouchers SET redeemed_count = 1 WHERE voucher_code = ? AND redeemed_count = 0",
                (voucher.voucher_code,),
            )
            if claimed.rowcount == 1:
                conn.execute("INSERT INTO payment_voucher_uses (analysis_id, voucher_code, used_at) VALUES (?, ?, ?)",
                             (analysis_id, voucher.voucher_code, time.time()))
            conn.commit()
        if claimed.rowcount != 1:
            return False, "This voucher has already been used. Each voucher covers one audit.", 0
        return True, "Valid entitlement", voucher.max_pages

    def release_voucher(self, analysis_id: str) -> bool:
        """Give back the voucher spent on an audit that never got to run. Safe to call for any audit, any number of times."""
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT voucher_code FROM payment_voucher_uses WHERE analysis_id = ?", (analysis_id,)).fetchone()
            if not row:
                return False
            removed = conn.execute("DELETE FROM payment_voucher_uses WHERE analysis_id = ?", (analysis_id,)).rowcount == 1
            if removed:
                conn.execute("UPDATE payment_vouchers SET redeemed_count = 0 WHERE voucher_code = ?", (row["voucher_code"],))
            conn.commit()
        return removed

    # -- refunds & subscriptions ------------------------------------------------
    def order_for_payment(self, payment_id: str) -> Optional[OrderRecord]:
        with self._connect() as conn:
            row = conn.execute("SELECT order_id FROM payment_orders WHERE payment_id = ?", (payment_id,)).fetchone()
        return self.get_order(row["order_id"]) if row else None

    def mark_order_refunded(self, payment_id: str) -> Optional[OrderRecord]:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT order_id FROM payment_orders WHERE payment_id = ?", (payment_id,)).fetchone()
            if not row:
                return None
            conn.execute("UPDATE payment_orders SET status = 'refunded' WHERE order_id = ?", (row["order_id"],))
            # An unused voucher is spent here, so it cannot start an audit after the money went back.
            conn.execute("UPDATE payment_vouchers SET redeemed_count = 1 WHERE order_id = ?", (row["order_id"],))
            conn.commit()
        return self.get_order(row["order_id"])

    def get_cached_razorpay_plan_id(self, cache_key: str) -> Optional[str]:
        with self._connect() as conn:
            row = conn.execute("SELECT razorpay_plan_id FROM payment_razorpay_plans WHERE cache_key = ?", (cache_key,)).fetchone()
        return str(row["razorpay_plan_id"]) if row else None

    def save_razorpay_plan_id(self, cache_key: str, razorpay_plan_id: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO payment_razorpay_plans (cache_key, razorpay_plan_id, created_at) VALUES (?, ?, ?)",
                (cache_key, razorpay_plan_id, time.time()),
            )
            conn.commit()

    def _sub_from_row(self, row: sqlite3.Row) -> SubscriptionRecord:
        raw = {k: row[k] for k in _SUBSCRIPTION_FIELDS}
        raw["cancel_at_cycle_end"] = bool(raw["cancel_at_cycle_end"])
        return SubscriptionRecord(**raw)

    def save_subscription(self, sub: SubscriptionRecord) -> SubscriptionRecord:
        data = sub.model_dump()
        data["cancel_at_cycle_end"] = 1 if sub.cancel_at_cycle_end else 0
        cols = ", ".join(_SUBSCRIPTION_FIELDS)
        marks = ", ".join("?" for _ in _SUBSCRIPTION_FIELDS)
        with self._lock, self._connect() as conn:
            conn.execute(f"INSERT OR REPLACE INTO payment_subscriptions ({cols}) VALUES ({marks})",
                         [data[f] for f in _SUBSCRIPTION_FIELDS])
            conn.commit()
        return sub

    def get_subscription(self, subscription_id: str) -> Optional[SubscriptionRecord]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM payment_subscriptions WHERE subscription_id = ?", (subscription_id,)).fetchone()
        return self._sub_from_row(row) if row else None

    def list_subscriptions(self, org_id: Optional[str], limit: int = 20) -> List[SubscriptionRecord]:
        if not org_id:
            return []
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM payment_subscriptions WHERE org_id = ? ORDER BY updated_at DESC LIMIT ?",
                (org_id, limit),
            ).fetchall()
        return [self._sub_from_row(r) for r in rows]

    def active_subscription(self, org_id: Optional[str]) -> Optional[SubscriptionRecord]:
        """Latest subscription that grants entitlement now: active/authenticated, or cancelled with time left in cycle."""
        now = time.time()
        for sub in self.list_subscriptions(org_id, limit=20):
            if sub.status in ("active", "authenticated"):
                # Without this, one missed "cancelled" webhook would leave the plan on for ever.
                if sub.current_end and float(sub.current_end) + SUBSCRIPTION_GRACE_SECONDS < now:
                    continue
                return sub
            if sub.status == "cancelled" and sub.current_end and float(sub.current_end) > now:
                return sub
        return None

    def update_subscription(
        self,
        subscription_id: str,
        *,
        status: Optional[str] = None,
        current_start: Optional[float] = None,
        current_end: Optional[float] = None,
        cancel_at_cycle_end: Optional[bool] = None,
        cancelled_at: Optional[float] = None,
        latest_payment_id: Optional[str] = None,
    ) -> Optional[SubscriptionRecord]:
        existing = self.get_subscription(subscription_id)
        if not existing:
            return None
        updated = existing.model_copy(update={
            "status": status if status is not None else existing.status,
            "current_start": current_start if current_start is not None else existing.current_start,
            "current_end": current_end if current_end is not None else existing.current_end,
            "cancel_at_cycle_end": cancel_at_cycle_end if cancel_at_cycle_end is not None else existing.cancel_at_cycle_end,
            "cancelled_at": cancelled_at if cancelled_at is not None else existing.cancelled_at,
            "latest_payment_id": latest_payment_id if latest_payment_id is not None else existing.latest_payment_id,
            "updated_at": time.time(),
        })
        return self.save_subscription(updated)

    # -- webhooks ---------------------------------------------------------------
    def webhook_event_seen(self, provider: str, event_id: str) -> bool:
        with self._connect() as conn:
            row = conn.execute("SELECT 1 FROM payment_webhook_events WHERE provider = ? AND event_id = ?",
                               (provider, event_id)).fetchone()
        return row is not None

    def record_webhook_event(self, provider: str, event_id: str, event_type: str) -> bool:
        """Record a provider webhook event once. False means it was already processed."""
        with self._lock, self._connect() as conn:
            try:
                conn.execute(
                    "INSERT INTO payment_webhook_events (provider, event_id, event_type, received_at) VALUES (?, ?, ?, ?)",
                    (provider, event_id, event_type[:120], time.time()),
                )
                conn.commit()
                return True
            except sqlite3.IntegrityError:
                return False

    def clear(self) -> None:
        """For testing purposes."""
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM payment_orders")
            conn.execute("DELETE FROM payment_vouchers")
            conn.execute("DELETE FROM payment_webhook_events")
            conn.execute("DELETE FROM payment_subscriptions")
            conn.execute("DELETE FROM payment_razorpay_plans")
            conn.commit()


_payment_store_instance = PaymentStore()
payment_store = _payment_store_instance


def get_payment_store() -> PaymentStore:
    return _payment_store_instance
