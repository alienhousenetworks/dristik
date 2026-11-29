"""Provider gateway: metering and usage accounting for provider calls.

Built-in calls (Dristik's platform credentials used for an organization) are
charged against that organization's credit balance *before* the request is sent.
If the balance is too low the call is refused, so platform spend cannot exceed
what the tenant paid for. BYOK calls are recorded but never charged.

Every call is written to ``provider_usage`` so usage and spend can be reported
per organization, provider and endpoint (Integration Manual v3.0, section 22).
"""
from __future__ import annotations

import logging
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from app.connectors.catalog import builtin_cost, get_spec

logger = logging.getLogger(__name__)

BUILTIN = "builtin"
BYOK = "byok"
OAUTH = "oauth"


class InsufficientCredits(RuntimeError):
    """The organization's credit balance cannot cover a built-in provider call."""

    def __init__(self, provider: str, needed: int, balance: int):
        self.provider = provider
        self.needed = needed
        self.balance = balance
        super().__init__(
            f"Not enough credits for {provider} with Dristik's built-in key "
            f"(needs {needed}, balance {balance}). Add credits or connect your own key."
        )


class BuiltinNotAllowed(RuntimeError):
    """Built-in credentials were requested without an organization to bill."""


def _connect() -> sqlite3.Connection:
    from app.connectors.store import connector_store

    conn = connector_store._connect()
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS provider_usage (
            usage_id TEXT PRIMARY KEY,
            org_id TEXT NOT NULL,
            provider TEXT NOT NULL,
            endpoint TEXT NOT NULL,
            mode TEXT NOT NULL,
            units INTEGER NOT NULL,
            credits_charged INTEGER NOT NULL,
            status TEXT NOT NULL,
            ledger_ref TEXT,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_provider_usage_org_time ON provider_usage(org_id, created_at)")
    return conn


def record_usage(
    org_id: str, provider: str, endpoint: str, mode: str,
    *, units: int = 1, credits_charged: int = 0, status: str = "OK", ledger_ref: Optional[str] = None,
) -> None:
    try:
        with _connect() as conn:
            conn.execute(
                """INSERT INTO provider_usage
                (usage_id, org_id, provider, endpoint, mode, units, credits_charged, status, ledger_ref, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (f"pu_{uuid.uuid4().hex[:16]}", org_id, provider, endpoint[:120], mode, int(units),
                 int(credits_charged), status, ledger_ref, datetime.now(timezone.utc).isoformat()),
            )
            conn.commit()
    except Exception as exc:  # usage accounting must never break the request path silently
        logger.error("provider usage could not be recorded (%s)", type(exc).__name__)


def charge(org_id: Optional[str], provider: str, endpoint: str, mode: str, units: int = 1) -> int:
    """Authorize and account for one provider call. Returns credits charged.

    Raises InsufficientCredits (built-in, balance too low) or BuiltinNotAllowed
    (built-in without an organization). Call this before sending the request.
    """
    clean_org = (org_id or "").strip()
    if mode != BUILTIN:
        if clean_org:
            record_usage(clean_org, provider, endpoint, mode, units=units)
        return 0
    if not clean_org:
        raise BuiltinNotAllowed(f"Built-in {provider} credentials require an organization to bill.")
    cost = max(0, builtin_cost(provider)) * max(1, int(units))
    if cost == 0:
        record_usage(clean_org, provider, endpoint, mode, units=units)
        return 0
    from app.identity.store import get_store

    store = get_store()
    ref = f"prov_{uuid.uuid4().hex[:12]}"
    spec = get_spec(provider)
    ok, balance = store.debit_credits(
        clean_org, cost,
        reference_id=ref,
        audit_tier=f"provider:{provider}",
        pages_count=max(1, int(units)),
        note=f"{spec.label if spec else provider} built-in call ({endpoint})",
        entry_type="PROVIDER_DEBIT",
    )
    if not ok:
        record_usage(clean_org, provider, endpoint, mode, units=units, status="BLOCKED_INSUFFICIENT_CREDITS")
        raise InsufficientCredits(provider, cost, balance)
    record_usage(clean_org, provider, endpoint, mode, units=units, credits_charged=cost, ledger_ref=ref)
    return cost


def refund(org_id: str, provider: str, credits: int, reason: str) -> None:
    """Return credits for a built-in call the provider rejected before doing work."""
    if credits <= 0 or not org_id:
        return
    from app.identity.store import get_store

    get_store().add_credits(org_id, credits, entry_type="PROVIDER_REFUND", note=f"{provider}: {reason}"[:200])
    record_usage(org_id, provider, "refund", BUILTIN, units=0, credits_charged=-credits, status="REFUNDED")


def usage_summary(org_id: str, days: int = 30) -> Dict[str, Any]:
    since = (datetime.now(timezone.utc) - timedelta(days=max(1, min(int(days), 365)))).isoformat()
    with _connect() as conn:
        rows = conn.execute(
            """SELECT provider, mode, status, COUNT(*), SUM(units), SUM(credits_charged)
               FROM provider_usage WHERE org_id = ? AND created_at >= ?
               GROUP BY provider, mode, status ORDER BY provider""",
            (org_id, since),
        ).fetchall()
    items: List[Dict[str, Any]] = [
        {"provider": p, "mode": m, "status": s, "calls": int(c or 0), "units": int(u or 0), "credits": int(cr or 0)}
        for p, m, s, c, u, cr in rows
    ]
    return {
        "org_id": org_id,
        "days": days,
        "items": items,
        "total_credits": sum(i["credits"] for i in items),
    }
