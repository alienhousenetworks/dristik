"""Provider gateway: metering, budgets, reservations and the usage ledger for provider calls.

Built-in calls (Dristik's platform credentials used for an organization) are charged against that
organization's credit balance *before* the request is sent. If the balance is too low the call is
refused, so platform spend cannot exceed what the tenant paid for. BYOK calls are recorded but
never charged credits.

Organizations can set budgets (per provider or for all providers, per day or month, in calls,
credits or USD). A ``block`` budget refuses a call that would exceed it; a ``warn`` budget only
flags it. Calls go through ``reserve`` → ``settle`` (or ``release``): the reservation holds the
expected spend against budgets while the request is in flight, so concurrent calls cannot overrun
a budget together. Reservations that are never settled expire and are released.

USD cost is recorded only when the provider reports it (``cost_source='provider_reported'``) or
the caller passes a catalog rate (``cost_source='catalog_rate'``); otherwise it is left empty,
never guessed. Every call is written to ``provider_usage`` (Integration Manual v3.0, section 22).
"""
from __future__ import annotations

import logging
import sqlite3
import threading
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from app.connectors.catalog import builtin_cost, get_spec
from app.db.compat import tables_ready

logger = logging.getLogger(__name__)

BUILTIN = "builtin"
BYOK = "byok"
OAUTH = "oauth"

PERIODS = ("day", "month")
ENFORCEMENT = ("block", "warn")
RESERVATION_TTL = timedelta(minutes=15)
ALL_PROVIDERS = "*"
_lock = threading.RLock()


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


class BudgetExceeded(RuntimeError):
    """A blocking organization budget would be exceeded by this call."""

    def __init__(self, provider: str, budget: Dict[str, Any], metric: str, projected: float, limit: float):
        self.provider = provider
        self.budget = budget
        self.metric = metric
        self.projected = projected
        self.limit = limit
        scope = "all providers" if budget["provider"] == ALL_PROVIDERS else budget["provider"]
        super().__init__(
            f"The {budget['period']}ly {metric} budget for {scope} would be exceeded "
            f"({projected:g} of {limit:g}). Raise the budget or wait for the next period."
        )


# ------------------------------------------------------------------------------ storage
def _connect() -> sqlite3.Connection:
    from app.connectors.store import connector_store

    path = connector_store._db_path()
    conn = connector_store._connect()
    if not tables_ready(conn, path, _schema_ready, "usage_reservations"):
        _create_tables(conn)
        conn.commit()
        _schema_ready.add(path)
    return conn


_schema_ready: set = set()


def _create_tables(conn: sqlite3.Connection) -> None:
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
    cols = {r[1] for r in conn.execute("PRAGMA table_info(provider_usage)").fetchall()}
    for col, ddl in (("cost_usd", "REAL"), ("cost_source", "TEXT"), ("reservation_id", "TEXT")):
        if col not in cols:
            conn.execute(f"ALTER TABLE provider_usage ADD COLUMN {col} {ddl}")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS usage_budgets (
            budget_id TEXT PRIMARY KEY,
            org_id TEXT NOT NULL,
            provider TEXT NOT NULL,
            period TEXT NOT NULL,
            limit_calls INTEGER,
            limit_credits INTEGER,
            limit_usd REAL,
            enforcement TEXT NOT NULL DEFAULT 'block',
            warn_at_pct INTEGER NOT NULL DEFAULT 80,
            updated_by TEXT,
            updated_at TEXT NOT NULL,
            UNIQUE (org_id, provider, period)
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS usage_reservations (
            reservation_id TEXT PRIMARY KEY,
            org_id TEXT NOT NULL,
            provider TEXT NOT NULL,
            endpoint TEXT NOT NULL,
            mode TEXT NOT NULL,
            units INTEGER NOT NULL,
            credits_held INTEGER NOT NULL,
            usd_held REAL,
            status TEXT NOT NULL,
            ledger_ref TEXT,
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            settled_at TEXT
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_usage_res_org ON usage_reservations(org_id, status, expires_at)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_usage_res_expiry ON usage_reservations(status, expires_at)")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _period_start(period: str, now: Optional[datetime] = None) -> str:
    now = now or _now()
    if period == "day":
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    else:
        start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return start.isoformat()


def record_usage(
    org_id: str, provider: str, endpoint: str, mode: str,
    *, units: int = 1, credits_charged: int = 0, status: str = "OK", ledger_ref: Optional[str] = None,
    cost_usd: Optional[float] = None, cost_source: Optional[str] = None, reservation_id: Optional[str] = None,
) -> None:
    try:
        with _connect() as conn:
            conn.execute(
                """INSERT INTO provider_usage
                (usage_id, org_id, provider, endpoint, mode, units, credits_charged, status, ledger_ref, created_at,
                 cost_usd, cost_source, reservation_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (f"pu_{uuid.uuid4().hex[:16]}", org_id, provider, endpoint[:120], mode, int(units),
                 int(credits_charged), status, ledger_ref, _now().isoformat(),
                 (round(float(cost_usd), 6) if cost_usd is not None else None),
                 (cost_source if cost_usd is not None else None), reservation_id),
            )
            conn.commit()
    except Exception as exc:  # usage accounting must never break the request path silently
        logger.error("provider usage could not be recorded (%s)", type(exc).__name__)


# ------------------------------------------------------------------------------ budgets
def list_budgets(org_id: str) -> List[Dict[str, Any]]:
    with _connect() as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute("SELECT * FROM usage_budgets WHERE org_id = ? ORDER BY provider, period", (org_id,)).fetchall()
    return [dict(r) for r in rows]


def set_budget(org_id: str, *, provider: str, period: str, limit_calls: Optional[int] = None,
               limit_credits: Optional[int] = None, limit_usd: Optional[float] = None,
               enforcement: str = "block", warn_at_pct: int = 80, actor: Optional[str] = None) -> Dict[str, Any]:
    if not org_id or org_id in ("org_default", "default"):
        raise ValueError("A valid organization is required.")
    provider = (provider or ALL_PROVIDERS).strip().lower()
    if provider != ALL_PROVIDERS and get_spec(provider) is None:
        raise ValueError(f"Unknown provider '{provider}'.")
    if period not in PERIODS:
        raise ValueError(f"period must be one of {PERIODS}.")
    if enforcement not in ENFORCEMENT:
        raise ValueError(f"enforcement must be one of {ENFORCEMENT}.")
    if limit_calls is None and limit_credits is None and limit_usd is None:
        raise ValueError("Set at least one limit (calls, credits or USD).")
    for name, value in (("limit_calls", limit_calls), ("limit_credits", limit_credits), ("limit_usd", limit_usd)):
        if value is not None and value < 0:
            raise ValueError(f"{name} cannot be negative.")
    if not (1 <= int(warn_at_pct) <= 100):
        raise ValueError("warn_at_pct must be between 1 and 100.")
    with _lock, _connect() as conn:
        conn.execute(
            """INSERT INTO usage_budgets (budget_id, org_id, provider, period, limit_calls, limit_credits, limit_usd,
               enforcement, warn_at_pct, updated_by, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(org_id, provider, period) DO UPDATE SET limit_calls = excluded.limit_calls,
               limit_credits = excluded.limit_credits, limit_usd = excluded.limit_usd,
               enforcement = excluded.enforcement, warn_at_pct = excluded.warn_at_pct,
               updated_by = excluded.updated_by, updated_at = excluded.updated_at""",
            (f"bud_{uuid.uuid4().hex[:12]}", org_id, provider, period, limit_calls, limit_credits, limit_usd,
             enforcement, int(warn_at_pct), actor, _now().isoformat()))
        conn.commit()
    return next(b for b in list_budgets(org_id) if b["provider"] == provider and b["period"] == period)


def delete_budget(org_id: str, budget_id: str) -> bool:
    with _lock, _connect() as conn:
        cur = conn.execute("DELETE FROM usage_budgets WHERE org_id = ? AND budget_id = ?", (org_id, budget_id))
        conn.commit()
        return cur.rowcount > 0


def _spent(conn: sqlite3.Connection, org_id: str, provider: str, since: str) -> Dict[str, float]:
    where_p = "" if provider == ALL_PROVIDERS else " AND provider = ?"
    args: List[Any] = [org_id, since] + ([] if provider == ALL_PROVIDERS else [provider])
    used = conn.execute(
        f"SELECT SUM(CASE WHEN status IN ('OK', 'SETTLED') THEN 1 ELSE 0 END), COALESCE(SUM(credits_charged), 0), "
        f"COALESCE(SUM(cost_usd), 0) FROM provider_usage WHERE org_id = ? AND created_at >= ?{where_p}", args).fetchone()
    held = conn.execute(
        f"SELECT COUNT(*), COALESCE(SUM(credits_held), 0), COALESCE(SUM(usd_held), 0) FROM usage_reservations "
        f"WHERE org_id = ? AND created_at >= ? AND status = 'HELD'{where_p}", args).fetchone()
    return {"calls": float(used[0] or 0) + float(held[0] or 0),
            "credits": float(used[1] or 0) + float(held[1] or 0),
            "usd": float(used[2] or 0) + float(held[2] or 0),
            "held_calls": float(held[0] or 0)}


def _evaluate_budgets(conn: sqlite3.Connection, org_id: str, provider: str, add: Dict[str, float]) -> List[Dict[str, Any]]:
    conn.row_factory = sqlite3.Row
    budgets = conn.execute("SELECT * FROM usage_budgets WHERE org_id = ? AND provider IN (?, ?)",
                           (org_id, provider, ALL_PROVIDERS)).fetchall()
    out = []
    for b in budgets:
        b = dict(b)
        spent = _spent(conn, org_id, b["provider"], _period_start(b["period"]))
        for metric, limit_key in (("calls", "limit_calls"), ("credits", "limit_credits"), ("usd", "limit_usd")):
            limit = b[limit_key]
            if limit is None:
                continue
            projected = spent[metric] + add.get(metric, 0.0)
            out.append({"budget": b, "metric": metric, "spent": spent[metric], "projected": projected,
                        "limit": float(limit), "exceeded": projected > float(limit),
                        "warning": projected >= float(limit) * b["warn_at_pct"] / 100})
    return out


def budget_status(org_id: str) -> List[Dict[str, Any]]:
    expire_stale(org_id)
    with _connect() as conn:
        conn.row_factory = sqlite3.Row
        budgets = [dict(b) for b in conn.execute("SELECT * FROM usage_budgets WHERE org_id = ?", (org_id,)).fetchall()]
        result = []
        for b in budgets:
            spent = _spent(conn, org_id, b["provider"], _period_start(b["period"]))
            metrics = []
            for metric, key in (("calls", "limit_calls"), ("credits", "limit_credits"), ("usd", "limit_usd")):
                if b[key] is None:
                    continue
                limit = float(b[key])
                metrics.append({"metric": metric, "spent": round(spent[metric], 4), "limit": limit,
                                "used_pct": round(spent[metric] / limit * 100, 1) if limit else None,
                                "state": ("EXCEEDED" if spent[metric] >= limit and limit > 0 else
                                          "WARNING" if limit and spent[metric] >= limit * b["warn_at_pct"] / 100 else "OK")})
            result.append({**b, "period_start": _period_start(b["period"]), "metrics": metrics,
                           "in_flight_calls": int(spent["held_calls"])})
    return result


# ------------------------------------------------------------------------------ reservations
def reserve(org_id: Optional[str], provider: str, endpoint: str, mode: str, units: int = 1,
            *, estimated_usd: Optional[float] = None) -> Dict[str, Any]:
    """Hold budget (and, for built-in calls, debit credits) before a provider request.

    Raises BuiltinNotAllowed, BudgetExceeded or InsufficientCredits. Settle or release the
    returned reservation when the request finishes."""
    clean_org = (org_id or "").strip()
    units = max(1, int(units))
    if mode == BUILTIN and not clean_org:
        raise BuiltinNotAllowed(f"Built-in {provider} credentials require an organization to bill.")
    credits = max(0, builtin_cost(provider)) * units if mode == BUILTIN else 0
    rid = f"res_{uuid.uuid4().hex[:16]}"
    if not clean_org:
        return {"reservation_id": None, "org_id": "", "provider": provider, "mode": mode, "credits_held": 0,
                "units": units, "endpoint": endpoint, "warnings": []}
    warnings: List[Dict[str, Any]] = []
    with _lock:
        conn = _connect()
        try:
            conn.commit()  # close the implicit transaction left by schema setup
            conn.execute("BEGIN IMMEDIATE")
            checks = _evaluate_budgets(conn, clean_org, provider,
                                       {"calls": 1, "credits": credits, "usd": float(estimated_usd or 0)})
            for c in checks:
                if c["exceeded"] and c["budget"]["enforcement"] == "block":
                    conn.execute("ROLLBACK")
                    record_usage(clean_org, provider, endpoint, mode, units=units, status="BLOCKED_BUDGET")
                    raise BudgetExceeded(provider, c["budget"], c["metric"], c["projected"], c["limit"])
                if c["warning"] or c["exceeded"]:
                    warnings.append({"budget_id": c["budget"]["budget_id"], "metric": c["metric"],
                                     "projected": c["projected"], "limit": c["limit"]})
            now = _now()
            conn.execute(
                "INSERT INTO usage_reservations (reservation_id, org_id, provider, endpoint, mode, units, credits_held, "
                "usd_held, status, created_at, expires_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'HELD', ?, ?)",
                (rid, clean_org, provider, endpoint[:120], mode, units, credits,
                 float(estimated_usd) if estimated_usd is not None else None, now.isoformat(),
                 (now + RESERVATION_TTL).isoformat()))
            conn.commit()
        except BudgetExceeded:
            raise
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    ref = None
    if credits:
        from app.identity.store import get_store

        ref = f"prov_{uuid.uuid4().hex[:12]}"
        spec = get_spec(provider)
        try:
            ok, balance = get_store().debit_credits(
                clean_org, credits, reference_id=ref, audit_tier=f"provider:{provider}", pages_count=units,
                note=f"{spec.label if spec else provider} built-in call ({endpoint})", entry_type="PROVIDER_DEBIT")
        except Exception:
            _finish(rid, "RELEASED")  # nothing was debited: expiry must not "refund" these credits later
            raise
        if not ok:
            with _lock, _connect() as conn:
                conn.execute("UPDATE usage_reservations SET status = 'RELEASED', settled_at = ? WHERE reservation_id = ?",
                             (_now().isoformat(), rid))
                conn.commit()
            record_usage(clean_org, provider, endpoint, mode, units=units, status="BLOCKED_INSUFFICIENT_CREDITS",
                         reservation_id=rid)
            raise InsufficientCredits(provider, credits, balance)
        with _lock, _connect() as conn:
            conn.execute("UPDATE usage_reservations SET ledger_ref = ? WHERE reservation_id = ?", (ref, rid))
            conn.commit()
    return {"reservation_id": rid, "org_id": clean_org, "provider": provider, "mode": mode, "credits_held": credits,
            "units": units, "endpoint": endpoint, "ledger_ref": ref, "warnings": warnings}


def _take(reservation_id: str) -> Optional[Dict[str, Any]]:
    """Atomically move a HELD reservation out of HELD; returns it, or None if already settled."""
    with _lock, _connect() as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute("SELECT * FROM usage_reservations WHERE reservation_id = ?", (reservation_id,)).fetchone()
        if not row or row["status"] != "HELD":
            return None
        cur = conn.execute("UPDATE usage_reservations SET status = 'SETTLING' WHERE reservation_id = ? AND status = 'HELD'",
                           (reservation_id,))
        conn.commit()
        return dict(row) if cur.rowcount else None


def _finish(reservation_id: str, status: str) -> None:
    with _lock, _connect() as conn:
        conn.execute("UPDATE usage_reservations SET status = ?, settled_at = ? WHERE reservation_id = ?",
                     (status, _now().isoformat(), reservation_id))
        conn.commit()


def settle(reservation: Dict[str, Any], *, actual_units: Optional[int] = None, cost_usd: Optional[float] = None,
           cost_source: Optional[str] = None) -> int:
    """Finalize a successful call. Returns credits finally charged."""
    rid = reservation.get("reservation_id")
    org = reservation.get("org_id") or ""
    if not rid:
        return 0
    row = _take(rid)
    if row is None:
        return 0
    units = max(1, int(actual_units if actual_units is not None else row["units"]))
    credits = max(0, builtin_cost(row["provider"])) * units if row["mode"] == BUILTIN else 0
    delta = credits - int(row["credits_held"])
    if delta < 0:
        from app.identity.store import get_store

        get_store().add_credits(org, -delta, entry_type="PROVIDER_REFUND",
                                note=f"{row['provider']}: unused reservation"[:200])
    elif delta > 0:
        from app.identity.store import get_store

        ok, _ = get_store().debit_credits(org, delta, reference_id=f"{row['ledger_ref'] or rid}_adj",
                                          audit_tier=f"provider:{row['provider']}", pages_count=units,
                                          note=f"{row['provider']} usage above reservation", entry_type="PROVIDER_DEBIT")
        if not ok:  # the work is done; record what was owed but could not be collected
            logger.warning("Could not collect %s extra credits for %s", delta, rid)
            credits = int(row["credits_held"])
    record_usage(org, row["provider"], row["endpoint"], row["mode"], units=units, credits_charged=credits,
                 ledger_ref=row["ledger_ref"], cost_usd=cost_usd, cost_source=cost_source, reservation_id=rid)
    _finish(rid, "SETTLED")
    return credits


def release(reservation: Dict[str, Any], reason: str, *, status: str = "RELEASED") -> None:
    """The call did not happen or the provider did no work: refund held credits."""
    rid = reservation.get("reservation_id")
    org = reservation.get("org_id") or ""
    if not rid:
        return
    row = _take(rid)
    if row is None:
        return
    if int(row["credits_held"]) > 0:
        from app.identity.store import get_store

        get_store().add_credits(org, int(row["credits_held"]), entry_type="PROVIDER_REFUND",
                                note=f"{row['provider']}: {reason}"[:200])
    record_usage(org, row["provider"], row["endpoint"], row["mode"], units=0, credits_charged=0,
                 status="FAILED_RELEASED", reservation_id=rid)
    _finish(rid, status)


def expire_stale(org_id: Optional[str] = None) -> int:
    """Release reservations whose TTL passed (process crashed mid-call). Returns how many."""
    with _connect() as conn:
        conn.row_factory = sqlite3.Row
        sql = "SELECT reservation_id, org_id FROM usage_reservations WHERE status = 'HELD' AND expires_at < ?"
        args: List[Any] = [_now().isoformat()]
        if org_id:
            sql += " AND org_id = ?"
            args.append(org_id)
        rows = conn.execute(sql, args).fetchall()
    for r in rows:
        release({"reservation_id": r["reservation_id"], "org_id": r["org_id"]}, "reservation expired", status="EXPIRED")
    return len(rows)


# ------------------------------------------------------------------------------ legacy API
def charge(org_id: Optional[str], provider: str, endpoint: str, mode: str, units: int = 1) -> int:
    """Authorize and account for one provider call. Returns credits charged.

    Raises InsufficientCredits, BuiltinNotAllowed or BudgetExceeded. Call this before sending the
    request; if the provider then rejects it, call ``refund``. Prefer ``reserve``/``settle``.
    """
    clean_org = (org_id or "").strip()
    if mode != BUILTIN and not clean_org:
        return 0
    res = reserve(clean_org, provider, endpoint, mode, units)
    return settle(res)


def refund(org_id: str, provider: str, credits: int, reason: str) -> None:
    """Return credits for a built-in call the provider rejected before doing work."""
    if credits <= 0 or not org_id:
        return
    from app.identity.store import get_store

    get_store().add_credits(org_id, credits, entry_type="PROVIDER_REFUND", note=f"{provider}: {reason}"[:200])
    record_usage(org_id, provider, "refund", BUILTIN, units=0, credits_charged=-credits, status="REFUNDED")


def usage_summary(org_id: str, days: int = 30) -> Dict[str, Any]:
    since = (_now() - timedelta(days=max(1, min(int(days), 365)))).isoformat()
    with _connect() as conn:
        rows = conn.execute(
            """SELECT provider, mode, status, COUNT(*), SUM(units), SUM(credits_charged), SUM(cost_usd),
                      SUM(CASE WHEN cost_usd IS NOT NULL THEN 1 ELSE 0 END)
               FROM provider_usage WHERE org_id = ? AND created_at >= ?
               GROUP BY provider, mode, status ORDER BY provider""",
            (org_id, since),
        ).fetchall()
    items: List[Dict[str, Any]] = [
        {"provider": p, "mode": m, "status": s, "calls": int(c or 0), "units": int(u or 0), "credits": int(cr or 0),
         "cost_usd": round(float(usd), 4) if priced else None, "priced_calls": int(priced or 0)}
        for p, m, s, c, u, cr, usd, priced in rows
    ]
    priced = [i for i in items if i["cost_usd"] is not None]
    return {
        "org_id": org_id,
        "days": days,
        "items": items,
        "total_credits": sum(i["credits"] for i in items),
        "total_cost_usd": round(sum(i["cost_usd"] for i in priced), 4) if priced else None,
        "cost_note": "USD is summed only over calls whose cost the provider reported; other calls have no cost figure.",
    }


def ledger(org_id: str, *, days: int = 30, provider: Optional[str] = None, limit: int = 200,
           before: Optional[str] = None) -> List[Dict[str, Any]]:
    since = (_now() - timedelta(days=max(1, min(int(days), 365)))).isoformat()
    sql = ("SELECT usage_id, provider, endpoint, mode, units, credits_charged, cost_usd, cost_source, status, "
           "reservation_id, created_at FROM provider_usage WHERE org_id = ? AND created_at >= ?")
    args: List[Any] = [org_id, since]
    if provider:
        sql += " AND provider = ?"
        args.append(provider)
    if before:
        sql += " AND created_at < ?"
        args.append(before)
    sql += " ORDER BY created_at DESC LIMIT ?"
    args.append(max(1, min(int(limit), 1000)))
    with _connect() as conn:
        conn.row_factory = sqlite3.Row
        return [dict(r) for r in conn.execute(sql, args).fetchall()]
