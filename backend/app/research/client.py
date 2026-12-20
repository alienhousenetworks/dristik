"""Shared client for third-party research providers (DataForSEO).

Every research feature (keywords, rankings, backlinks, gaps, traffic estimates, shopping, local)
goes through ``call``:

* the organization's own DataForSEO connection (or its chosen built-in key) is used; there is no
  platform fallback for an organization that did not choose one;
* the call is metered, budgeted and reserved through the provider gateway;
* results are cached per organization (never shared between tenants) for ``ttl``;
* failures map to an explicit status (NOT_CONNECTED, BUDGET_EXCEEDED, FAILED, …) and never to zeros.

Values these providers return are estimates; features label them ``ESTIMATED_THIRD_PARTY``.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import sqlite3
from app.db.compat import connect as db_connect
import threading
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from app.research import warehouse
from app.workspace.measurement import MeasurementStatus

logger = logging.getLogger(__name__)
PROVIDER = "dataforseo"
_lock = threading.Lock()


class ResearchResult(Dict[str, Any]):
    """``{"status", "reason", "result" (list), "cached", "fetched_at", "cost_usd"}``."""


def _db():
    from app.workspace.store import get_registry

    conn = db_connect(get_registry().db_path, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("""CREATE TABLE IF NOT EXISTS research_cache (
        org_id TEXT NOT NULL, cache_key TEXT NOT NULL, path TEXT NOT NULL, result_json TEXT NOT NULL,
        cost_usd REAL, fetched_at TEXT NOT NULL, expires_at TEXT NOT NULL, PRIMARY KEY (org_id, cache_key))""")
    return conn


def _key(path: str, payload: List[Dict[str, Any]]) -> str:
    return hashlib.sha256((path + json.dumps(payload, sort_keys=True)).encode()).hexdigest()


def connected(org_id: str) -> bool:
    from app.connectors.dataforseo.dataforseo_provider import resolve_dataforseo_credentials

    login, password, _ = resolve_dataforseo_credentials(org_id=org_id)
    return bool(login and password)


def call(org_id: str, path: str, payload: List[Dict[str, Any]], *, ttl: timedelta = timedelta(days=7),
         refresh: bool = False, timeout: float = 30.0, cache_only: bool = False) -> ResearchResult:
    """Call the provider (or return the cached result). ``cache_only`` never spends: a cache miss is
    returned as NOT_MEASURED (used by reports, which must not trigger provider calls)."""
    from app.connectors import gateway
    from app.connectors.dataforseo.dataforseo_provider import dataforseo_post

    key = _key(path, payload)
    now = datetime.now(timezone.utc)
    if not refresh:
        conn = _db()
        try:
            row = conn.execute("SELECT * FROM research_cache WHERE org_id = ? AND cache_key = ? AND expires_at > ?",
                               (org_id, key, now.isoformat())).fetchone()
        finally:
            conn.close()
        if row:
            return ResearchResult(status=MeasurementStatus.ESTIMATED.value, reason=None,
                                  result=json.loads(row["result_json"]), cached=True,
                                  fetched_at=row["fetched_at"], cost_usd=row["cost_usd"])
        shared = warehouse.shared_get(path, payload) if warehouse.share_builtin_enabled() and connected(org_id) else None
        if shared is not None:
            # Built-in-key data another request already paid for (only when sharing is enabled): no new provider call.
            return ResearchResult(status=MeasurementStatus.ESTIMATED.value, reason=None, result=shared["result"],
                                  cached=True, shared=True, fetched_at=shared["fetched_at"], cost_usd=0.0)
    if cache_only:
        return ResearchResult(status=MeasurementStatus.NOT_MEASURED.value,
                              reason="Not fetched recently. Open the feature to fetch fresh data; reports only use stored results.",
                              result=[], cached=False, fetched_at=None, cost_usd=None)
    try:
        response = dataforseo_post(org_id, path, payload, timeout=timeout)
    except gateway.BudgetExceeded as exc:
        return ResearchResult(status=MeasurementStatus.BUDGET_EXCEEDED.value, reason=str(exc), result=[],
                              cached=False, fetched_at=None, cost_usd=None)
    except gateway.InsufficientCredits as exc:
        return ResearchResult(status=MeasurementStatus.BUDGET_EXCEEDED.value, reason=str(exc), result=[],
                              cached=False, fetched_at=None, cost_usd=None)
    except Exception as exc:
        logger.warning("Research call %s failed: %s", path, type(exc).__name__)
        return ResearchResult(status=MeasurementStatus.FAILED.value,
                              reason=f"The data provider could not be reached ({type(exc).__name__}).", result=[],
                              cached=False, fetched_at=None, cost_usd=None)
    if response is None:
        return ResearchResult(status=MeasurementStatus.NOT_CONNECTED.value,
                              reason="Connect DataForSEO (your own key or Dristik credits) to use keyword and "
                                     "competitor research.", result=[], cached=False, fetched_at=None, cost_usd=None,
                              action={"type": "connect", "provider": PROVIDER})
    if response.status_code != 200:
        return ResearchResult(status=MeasurementStatus.FAILED.value, reason=f"Provider returned HTTP {response.status_code}.",
                              result=[], cached=False, fetched_at=None, cost_usd=None)
    try:
        body = response.json()
    except ValueError:
        return ResearchResult(status=MeasurementStatus.FAILED.value, reason="Provider returned an unreadable response.",
                              result=[], cached=False, fetched_at=None, cost_usd=None)
    tasks = body.get("tasks") or []
    task = tasks[0] if tasks else {}
    if task.get("status_code") != 20000:
        return ResearchResult(status=MeasurementStatus.FAILED.value,
                              reason=str(task.get("status_message") or "Provider task failed."), result=[],
                              cached=False, fetched_at=None, cost_usd=None)
    result = task.get("result") or []
    cost = body.get("cost") if isinstance(body.get("cost"), (int, float)) else None
    fetched = now.isoformat()
    with _lock:
        conn = _db()
        try:
            conn.execute("INSERT OR REPLACE INTO research_cache (org_id, cache_key, path, result_json, cost_usd, "
                         "fetched_at, expires_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                         (org_id, key, path, json.dumps(result), cost, fetched, (now + ttl).isoformat()))
            conn.commit()
        finally:
            conn.close()
    _feed_warehouse(org_id, path, payload, result, fetched, ttl)
    return ResearchResult(status=MeasurementStatus.ESTIMATED.value, reason=None, result=result, cached=False,
                          fetched_at=fetched, cost_usd=cost)


def _feed_warehouse(org_id: str, path: str, payload: List[Dict[str, Any]], result: Any, fetched: str,
                    ttl: timedelta) -> None:
    """Keep what was paid for, next to the provider: mine the response into the owned warehouse under the
    paying organization (or ``platform`` when built-in-key sharing is enabled). BYOK data is never shared."""
    mode = "byok"
    try:
        from app.connectors.dataforseo.dataforseo_provider import resolve_dataforseo_credentials

        mode = resolve_dataforseo_credentials(org_id=org_id)[2]
    except Exception as exc:
        logger.warning("Credential mode lookup failed; treating data as tenant-private: %s", type(exc).__name__)
    warehouse.capture(path, payload, result, org_id=org_id, credential_mode=mode, observed_at=fetched)
    if mode == "env":
        warehouse.shared_put(path, payload, result, fetched, ttl)


def first_items(res: ResearchResult) -> List[Dict[str, Any]]:
    """The ``items`` of the first result block (most Labs/SERP endpoints)."""
    blocks = res.get("result") or []
    if not blocks or not isinstance(blocks[0], dict):
        return []
    return [i for i in (blocks[0].get("items") or []) if isinstance(i, dict)]


def market_params(project: Optional[Dict[str, Any]], country: Optional[str] = None,
                  language: Optional[str] = None) -> Dict[str, Any]:
    """DataForSEO location/language for a country code, else the project's default market."""
    from app.workspace.markets import location_code

    market = None
    if project:
        market = next((m for m in project.get("markets") or [] if m.get("is_default")), None)
    cc = (country or (market or {}).get("country") or "US").upper()
    lang = (language or (market or {}).get("language") or "en").lower()
    if not re.fullmatch(r"[a-z]{2}", lang):
        raise ValueError("language must be a two-letter code.")
    try:
        code = location_code(cc)
    except KeyError:
        raise ValueError(f"Unsupported country '{cc}'.") from None
    return {"location_code": code, "language_code": lang, "country": cc}


def envelope_meta(res: ResearchResult, method: str) -> Dict[str, Any]:
    return {"status": res["status"], "reason": res.get("reason"), "action": res.get("action"),
            "evidence_class": "ESTIMATED_THIRD_PARTY" if res["status"] == "ESTIMATED" else "NONE",
            "provider": PROVIDER, "method": method, "fetched_at": res.get("fetched_at"),
            "cached": res.get("cached", False), "shared_cache": bool(res.get("shared")), "cost_usd": res.get("cost_usd")}
