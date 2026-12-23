"""Scheduled GEO monitoring: turns saved ``geo_monitoring_schedules`` into real recurring GEO audits.

Before this dispatcher existed, schedules were saved and listed but never run. Each due schedule now
runs one ``monitoring``-mode GEO audit through the normal orchestrator, so every run uses the same live
provider adapters, budget caps, evidence storage and drift alerts (``GEOMonitoringEngine.evaluate_audit_deltas``)
as a manual audit. Nothing here generates answers itself: a provider that is not configured fails or is
skipped inside the orchestrator, and that shows up as the run's status, never as visibility.

Exactly-once per window: a worker claims a schedule with a compare-and-set on ``updated_at`` before
running it, so two scheduler processes cannot both start it. The run's idempotency key names the
schedule and window. A second run inside the window (started by hand, or after a crash) gets its own
audit: running an existing audit again would store its answers twice.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from app.db.geo_schema import GEOStore, get_geo_store
from app.geo.models import GEOMonitoringSchedule

logger = logging.getLogger(__name__)
CADENCE = {"daily": timedelta(days=1), "weekly": timedelta(days=7), "monthly": timedelta(days=30)}
STALE_RUN = timedelta(hours=6)  # a RUNNING claim older than this is treated as a crashed worker
MAX_PER_TICK = 5


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _parse(ts: Optional[str]) -> Optional[datetime]:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def is_running(sched: GEOMonitoringSchedule, now: Optional[datetime] = None) -> bool:
    last = _parse(sched.last_run_at)
    return sched.last_run_status == "RUNNING" and last is not None and (now or _now()) - last < STALE_RUN


def is_due(sched: GEOMonitoringSchedule, now: Optional[datetime] = None) -> bool:
    now = now or _now()
    if not sched.enabled or is_running(sched, now):
        return False
    last = _parse(sched.last_run_at)
    if last is None:
        return True
    return now - last >= CADENCE.get(sched.cadence, CADENCE["weekly"]) - timedelta(minutes=30)


def next_run_at(sched: GEOMonitoringSchedule) -> Optional[str]:
    if not sched.enabled:
        return None
    last = _parse(sched.last_run_at)
    if last is None:
        return _now().isoformat()
    return (last + CADENCE.get(sched.cadence, CADENCE["weekly"])).isoformat()


def _window_key(sched: GEOMonitoringSchedule, now: datetime) -> str:
    if sched.cadence == "daily":
        return now.strftime("%Y-%m-%d")
    if sched.cadence == "monthly":
        return now.strftime("%Y-%m")
    return now.strftime("%G-W%V")


def claim(store: GEOStore, sched: GEOMonitoringSchedule, *, force: bool = False) -> bool:
    if not force and not is_due(sched):
        return False
    expected = sched.updated_at
    sched.last_run_at = _now().isoformat()
    sched.last_run_status = "RUNNING"
    sched.last_run_detail = None
    return store.claim_schedule(sched, expected)


async def run_schedule(sched: GEOMonitoringSchedule, store: Optional[GEOStore] = None, *,
                       provider_overrides: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Run one already-claimed schedule. Always records a terminal status on the schedule."""
    from app.geo.orchestrator import GEOAuditOrchestrator

    from app.data_platform.ai_ledger import ai_context
    from app.domain.commercial import plan_limits

    store = store or get_geo_store()
    now = _now()
    status, detail, audit_id = "FAILED", None, None
    budget = sched.max_budget_per_run_usd
    left = plan_limits.monitoring_budget_left(sched.tenant_id)
    if left is not None and left < 0.01:
        status, detail = "SKIPPED", "This month's AI budget for the plan is used up; the schedule runs again next month or after an upgrade."
        return _finish(store, sched, status, detail, None)
    if left is not None:
        budget = min(float(budget or left), left)
    key = f"geo-schedule:{sched.schedule_id}:{_window_key(sched, now)}"
    try:
        if store.find_audit_by_idempotency(sched.tenant_id, key):
            key = f"{key}:{now.strftime('%Y%m%dT%H%M%S%f')}"
        orch = GEOAuditOrchestrator(
            tenant_id=sched.tenant_id,
            target_url=f"https://{sched.domain}",
            brand_name=sched.brand_name or None,
            platforms_requested=list(sched.platforms),
            mode="monitoring",
            budget_usd=budget,
            allow_live_provider_calls=True,
            idempotency_key=key,
            provider_overrides=provider_overrides,
            store=store,
        )
        audit_id = orch.audit_id
        with ai_context(sched.tenant_id, feature="geo_monitoring", execution_id=audit_id):
            result = await orch.run()
        audit = (result or {}).get("audit") or orch.audit.model_dump()
        raw = str(audit.get("status") or "").upper()
        status = {"COMPLETED": "COMPLETED", "PARTIAL": "PARTIAL", "CANCELLED": "CANCELLED"}.get(raw, "FAILED")
        if status != "COMPLETED":
            detail = "; ".join(str(x) for x in (audit.get("limitations") or [])[-2:])[:300] or f"Audit ended {raw.lower()}."
    except Exception as exc:  # recorded on the schedule; the next window retries
        logger.warning("GEO schedule %s failed: %s", sched.schedule_id, type(exc).__name__, exc_info=True)
        detail = f"{type(exc).__name__}: {exc}"[:300]
    return _finish(store, sched, status, detail, audit_id)


def _finish(store: GEOStore, sched: GEOMonitoringSchedule, status: str, detail: Optional[str], audit_id: Optional[str]) -> Dict[str, Any]:
    fresh = store.get_schedule(sched.tenant_id, sched.schedule_id)
    if fresh is None:  # deleted while running
        return {"schedule_id": sched.schedule_id, "status": status, "audit_id": audit_id}
    fresh.last_run_status, fresh.last_run_detail = status, detail
    fresh.last_audit_id = audit_id or fresh.last_audit_id
    if status != "SKIPPED":
        fresh.run_count = (fresh.run_count or 0) + 1
    store.save_schedule(fresh)
    return {"schedule_id": sched.schedule_id, "status": status, "audit_id": audit_id, "detail": detail}


async def run_all_due(store: Optional[GEOStore] = None, limit: int = MAX_PER_TICK) -> List[Dict[str, Any]]:
    """Scheduler entry: claim and run due schedules, one at a time (each run is budget-capped)."""
    store = store or get_geo_store()
    out: List[Dict[str, Any]] = []
    for sched in store.list_enabled_schedules():
        if len(out) >= limit:
            break
        try:
            if not claim(store, sched):
                continue
            out.append(await run_schedule(sched, store))
        except Exception as exc:  # one schedule must not stop the others
            logger.warning("GEO schedule dispatch failed for %s: %s", sched.schedule_id, type(exc).__name__)
    return out
