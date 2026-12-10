"""One view of all background work, with control, quotas, cost and distributed locks.

Execution sources (each keeps its own table and engine; this module reads them, it does not copy them):
* ``job``          — the durable job queue (audits, crawls, report generation) — retries with backoff, leases, dead-letter;
* ``workflow``     — workflow runs (checkpointed per step, resumable, approvals);
* ``ai_visibility``— AI visibility monitoring runs;
* ``integration``  — enterprise integration syncs.

Statuses are mapped to one vocabulary: queued, running, waiting, succeeded, partial, failed, cancelled. A *dead letter* is
a job that failed with no retry left: it stays failed until someone retries or dismisses it. AI cost per execution comes
from the AI ledger (``execution_id``), so it is what was actually recorded, not a projection.
"""
from __future__ import annotations

import logging
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterator, List, Optional

from app.data_platform import store

logger = logging.getLogger(__name__)

SOURCES = ("job", "workflow", "ai_visibility", "integration")
STATUSES = ("queued", "running", "waiting", "succeeded", "partial", "failed", "cancelled")
_MAP = {
    "job": {"queued": "queued", "running": "running", "completed": "succeeded", "failed": "failed", "cancelled": "cancelled"},
    "workflow": {"queued": "queued", "running": "running", "retry_wait": "queued", "waiting_approval": "waiting", "paused": "waiting",
                 "succeeded": "succeeded", "failed": "failed", "cancelled": "cancelled"},
    "ai_visibility": {"RUNNING": "running", "OK": "succeeded", "PARTIAL": "partial", "FAILED": "failed", "BLOCKED": "failed"},
    "integration": {"running": "running", "succeeded": "succeeded", "partial": "partial", "failed": "failed", "rate_limited": "failed",
                    "cancelled": "cancelled", "queued": "queued"},
}
JOB_FEATURES = {"audit.execute": "site_audit", "crawl.execute": "site_audit", "report.generate": "reports"}


class QuotaExceeded(RuntimeError):
    pass


class ExecutionError(RuntimeError):
    pass


def _queue():
    from app.workers.queue import task_queue

    return task_queue


def _status(source: str, raw: Optional[str]) -> str:
    return _MAP[source].get(raw or "", (raw or "unknown").lower())


def _dur(a: Optional[str], b: Optional[str]) -> Optional[float]:
    try:
        if not a:
            return None
        end = datetime.fromisoformat(b) if b else datetime.now(timezone.utc)
        start = datetime.fromisoformat(a)
        if start.tzinfo is None:
            start = start.replace(tzinfo=timezone.utc)
        if end.tzinfo is None:
            end = end.replace(tzinfo=timezone.utc)
        return round((end - start).total_seconds(), 1)
    except ValueError:
        return None


def _registry_rows(sql: str, args: tuple) -> List[Dict[str, Any]]:
    """Rows from a feature table; an empty list when that feature has never been used (table absent)."""
    try:
        return store.select(sql, args)
    except sqlite3.OperationalError as exc:
        if "no such table" in str(exc):
            return []
        raise


# ------------------------------------------------------------------------------ unified list
def _jobs(org: str, since: str, limit: int) -> List[Dict[str, Any]]:
    out = []
    for j in _queue().list_jobs(org_id=org, since=since, limit=limit):
        st = _status("job", j["status"])
        out.append({"source": "job", "id": j["job_id"], "kind": j["job_type"], "feature": JOB_FEATURES.get(j["job_type"], j["job_type"].split(".")[0]),
                    "label": j["job_type"], "subject": j.get("analysis_id"), "project_id": None, "status": st, "raw_status": j["status"],
                    "created_at": j["created_at"], "started_at": j.get("started_at"), "finished_at": j.get("completed_at"),
                    "duration_s": _dur(j.get("started_at"), j.get("completed_at")), "attempts": j.get("attempts"),
                    "max_attempts": j.get("max_attempts"), "error": j.get("last_error"), "next_retry_at": j.get("next_retry_at"),
                    "dead_letter": j["status"] == "failed", "cancel_requested": bool(j.get("cancel_requested")),
                    "cost_ids": [x for x in (j["job_id"], j.get("analysis_id")) if x],
                    "can_cancel": j["status"] in ("queued", "running") and not j.get("cancel_requested"),
                    "can_retry": j["status"] in ("failed", "cancelled")})
    return out


def _workflows(org: str, since: str, limit: int) -> List[Dict[str, Any]]:
    rows = _registry_rows("SELECT r.run_id, r.project_id, r.workflow_id, r.status, r.trigger_type, r.created_at, r.started_at, r.finished_at, r.error, "
                          "r.cancel_requested, r.resume_count, r.cost_usd, r.model_calls, COALESCE(w.name, r.workflow_id) name "
                          "FROM wf_runs r LEFT JOIN wf_workflows w ON w.workflow_id = r.workflow_id "
                          "WHERE r.org_id=? AND r.created_at>=? ORDER BY r.created_at DESC LIMIT ?", (org, since, limit))
    if rows is None:
        return []
    return [{"source": "workflow", "id": r["run_id"], "kind": r["trigger_type"], "feature": "workflows", "label": r["name"], "subject": r["workflow_id"],
             "project_id": r["project_id"], "status": _status("workflow", r["status"]), "raw_status": r["status"], "created_at": r["created_at"],
             "started_at": r["started_at"], "finished_at": r["finished_at"], "duration_s": _dur(r["started_at"], r["finished_at"]),
             "attempts": (r.get("resume_count") or 0) + 1, "max_attempts": None, "error": r["error"], "dead_letter": False,
             "cancel_requested": bool(r["cancel_requested"]), "cost_ids": [r["run_id"]],
             "can_cancel": r["status"] not in ("succeeded", "failed", "cancelled") and not r["cancel_requested"], "can_retry": False}
            for r in rows]


def _ai_visibility(org: str, since: str, limit: int) -> List[Dict[str, Any]]:
    rows = _registry_rows("SELECT * FROM ai_visibility_runs WHERE org_id=? AND started_at>=? ORDER BY started_at DESC LIMIT ?", (org, since, limit))
    return [{"source": "ai_visibility", "id": r["run_id"], "kind": r["trigger"], "feature": "ai_visibility", "label": f"AI visibility run ({r['planned']} queries)",
             "subject": r["project_id"], "project_id": r["project_id"], "status": _status("ai_visibility", r["status"]), "raw_status": r["status"],
             "created_at": r["started_at"], "started_at": r["started_at"], "finished_at": r["finished_at"],
             "duration_s": _dur(r["started_at"], r["finished_at"]), "attempts": 1, "max_attempts": None, "error": r["detail"] if r["status"] in ("FAILED", "BLOCKED") else None,
             "detail": r["detail"], "dead_letter": False, "cancel_requested": False, "cost_ids": [r["run_id"]], "can_cancel": False, "can_retry": False,
             "counts": {k: r[k] for k in ("planned", "succeeded", "failed", "unavailable", "empty")}} for r in rows]


def _integrations(org: str, since: str, limit: int) -> List[Dict[str, Any]]:
    rows = _registry_rows("SELECT s.*, c.provider, c.label conn_label, c.project_id FROM ig_sync_runs s LEFT JOIN ig_connections c ON c.connection_id = s.connection_id "
                          "WHERE s.org_id=? AND s.started_at>=? ORDER BY s.started_at DESC LIMIT ?", (org, since, limit))
    return [{"source": "integration", "id": r["run_id"], "kind": r["kind"], "feature": "integrations", "label": f"{r.get('provider') or '?'} sync — {r.get('conn_label') or r['connection_id']}",
             "subject": r["connection_id"], "project_id": r.get("project_id"), "status": _status("integration", r["status"]), "raw_status": r["status"],
             "created_at": r["started_at"], "started_at": r["started_at"], "finished_at": r["finished_at"], "duration_s": _dur(r["started_at"], r["finished_at"]),
             "attempts": r["attempt"], "max_attempts": None, "error": r["error"], "next_retry_at": r.get("retry_at"), "dead_letter": False,
             "cancel_requested": False, "cost_ids": [], "can_cancel": False, "can_retry": False,
             "counts": {"records_in": r["records_in"], "records_stored": r["records_stored"]}} for r in rows]


_LOADERS = {"job": _jobs, "workflow": _workflows, "ai_visibility": _ai_visibility, "integration": _integrations}


def list_executions(org: str, *, days: int = 7, source: Optional[str] = None, status: Optional[str] = None,
                    feature: Optional[str] = None, limit: int = 200) -> Dict[str, Any]:
    since = (datetime.now(timezone.utc) - timedelta(days=max(1, min(days, 90)))).isoformat(timespec="seconds")
    items: List[Dict[str, Any]] = []
    unavailable: Dict[str, str] = {}
    for src, loader in _LOADERS.items():
        if source and src != source:
            continue
        try:
            items.extend(loader(org, since, limit))
        except Exception as exc:  # noqa: BLE001 - one broken source must not hide the others; it is reported
            logger.warning("Execution source %s unavailable", src, exc_info=True)
            unavailable[src] = f"{type(exc).__name__}: {exc}"[:200]
    if status == "dead_letter":
        items = [i for i in items if i["dead_letter"]]
    elif status:
        items = [i for i in items if i["status"] == status]
    if feature:
        items = [i for i in items if i["feature"] == feature]
    items.sort(key=lambda i: i["created_at"] or "", reverse=True)
    items = items[:limit]
    _attach_cost(org, items)
    counts: Dict[str, int] = {s: 0 for s in STATUSES}
    for i in items:
        counts[i["status"]] = counts.get(i["status"], 0) + 1
    return {"since": since, "items": items, "counts": counts, "dead_letter": sum(1 for i in items if i["dead_letter"]),
            "unavailable_sources": unavailable}


def _attach_cost(org: str, items: List[Dict[str, Any]]) -> None:
    ids = sorted({x for i in items for x in i["cost_ids"]})
    cost: Dict[str, Dict[str, Any]] = {}
    for chunk in (ids[i:i + 400] for i in range(0, len(ids), 400)):
        for r in store.select(f"SELECT execution_id, COUNT(*) calls, SUM(cost_usd) usd, SUM(CASE WHEN cost_usd IS NULL THEN 1 ELSE 0 END) unpriced, "
                              f"SUM(input_tokens) tin, SUM(output_tokens) tout FROM dp_ai_calls WHERE org_id=? AND execution_id IN ({','.join('?' * len(chunk))}) "
                              f"GROUP BY execution_id", (org, *chunk)):
            cost[r["execution_id"]] = r
    for i in items:
        parts = [cost[x] for x in i.pop("cost_ids") if x in cost]
        i["ai"] = None if not parts else {
            "calls": sum(p["calls"] for p in parts), "cost_usd": round(sum(p["usd"] or 0 for p in parts), 6),
            "unpriced_calls": sum(p["unpriced"] or 0 for p in parts), "input_tokens": sum(p["tin"] or 0 for p in parts),
            "output_tokens": sum(p["tout"] or 0 for p in parts)}


def get_execution(org: str, source: str, eid: str) -> Dict[str, Any]:
    if source not in _LOADERS:
        raise ExecutionError("Unknown execution source.")
    for i in _LOADERS[source](org, "0000", 5000):
        if i["id"] == eid:
            _attach_cost(org, [i])
            from app.data_platform import ai_ledger

            i["ai_calls"] = [c for c in ai_ledger.calls(org, limit=500) if c.get("execution_id") in (eid, i.get("subject"))][:200]
            return i
    raise ExecutionError("No such execution in this organisation.")


# ------------------------------------------------------------------------------ control
def cancel(org: str, source: str, eid: str, actor: str, user: Any = None) -> Dict[str, Any]:
    if source == "job":
        job = _queue().get_job(eid)
        if not job or job.get("org_id") != org:
            raise ExecutionError("No such job in this organisation.")
        state = _queue().request_cancel(eid)
        if state == "not_cancellable":
            raise ExecutionError(f"The job is {job['status']} and can no longer be cancelled.")
    elif source == "workflow":
        rows = _registry_rows("SELECT project_id FROM wf_runs WHERE org_id=? AND run_id=?", (org, eid))
        if not rows:
            raise ExecutionError("No such workflow run in this organisation.")
        from types import SimpleNamespace

        from app.workflows import service

        try:
            service.control(org, rows[0]["project_id"], eid, user or SimpleNamespace(email=actor, org_id=org), "cancel")
        except Exception as exc:  # noqa: BLE001 - surface the workflow engine's own reason
            raise ExecutionError(str(exc)) from exc
        state = "cancelling"
    else:
        raise ExecutionError("This kind of execution finishes on its own and cannot be cancelled.")
    store.event(org, "execution.cancel", actor, f"{source}:{eid}", state=state)
    return {"state": state}


def retry(org: str, source: str, eid: str, actor: str) -> Dict[str, Any]:
    if source != "job":
        raise ExecutionError("Only queued jobs are retried from here; re-run workflows from the workflow page.")
    job = _queue().get_job(eid)
    if not job or job.get("org_id") != org:
        raise ExecutionError("No such job in this organisation.")
    if not _queue().retry_job(eid):
        raise ExecutionError(f"The job is {job['status']}; only failed or cancelled jobs can be retried.")
    store.event(org, "execution.retry", actor, f"job:{eid}")
    return {"state": "queued"}


# ------------------------------------------------------------------------------ quotas (jobs)
def check_job_quota(org: str, job_type: str, queue: Any = None) -> None:
    """Raise QuotaExceeded if a 'block' job quota for this organisation and job type is used up. Infra errors are ignored:
    a quota store that cannot be read must not stop work."""
    feature = JOB_FEATURES.get(job_type, job_type.split(".")[0])
    try:
        quotas = store.select("SELECT * FROM dp_budgets WHERE org_id=? AND scope='jobs' AND feature IN ('*', ?) AND enforcement='block'", (org, feature))
    except Exception:  # noqa: BLE001
        return
    q = queue or _queue()
    for b in quotas:
        types = None if b["feature"] == "*" else [t for t, f in JOB_FEATURES.items() if f == b["feature"]] or [job_type]
        if b.get("max_concurrent") is not None:
            active = sum(q.count_jobs(org_id=org, job_type=t) for t in types) if types else q.count_jobs(org_id=org)
            if active >= int(b["max_concurrent"]):
                raise QuotaExceeded(f"{active} jobs are already queued or running; the limit for this organisation is {b['max_concurrent']}.")
        if b.get("limit_jobs") is not None:
            from app.data_platform.ai_ledger import _period_start

            since = _period_start(b["period"])
            st = ("queued", "running", "completed", "failed", "cancelled")
            used = sum(q.count_jobs(org_id=org, job_type=t, statuses=st, since=since) for t in types) if types else q.count_jobs(org_id=org, statuses=st, since=since)
            if used >= int(b["limit_jobs"]):
                raise QuotaExceeded(f"The {b['period']} job quota ({b['limit_jobs']}) is used up.")


BUDGET_FIELDS = ("limit_usd", "limit_calls", "limit_jobs", "max_concurrent")


def set_budget(org: str, actor: str, *, scope: str, feature: str = "*", period: str = "month", enforcement: str = "block",
               warn_at_pct: int = 80, **limits: Any) -> Dict[str, Any]:
    from app.data_platform.ai_ledger import FEATURES, PERIODS

    if scope not in ("ai", "jobs"):
        raise ExecutionError("scope must be 'ai' or 'jobs'.")
    if period not in PERIODS:
        raise ExecutionError("period must be 'day' or 'month'.")
    if enforcement not in ("block", "warn"):
        raise ExecutionError("enforcement must be 'block' or 'warn'.")
    allowed = set(FEATURES) | set(JOB_FEATURES.values()) | {"*"}
    if feature not in allowed:
        raise ExecutionError("Unknown feature.")
    vals = {}
    for k in BUDGET_FIELDS:
        v = limits.get(k)
        if v is not None and (not isinstance(v, (int, float)) or v < 0):
            raise ExecutionError(f"{k} must be a non-negative number.")
        vals[k] = v
    if scope == "ai" and vals["limit_usd"] is None and vals["limit_calls"] is None:
        raise ExecutionError("An AI budget needs limit_usd or limit_calls.")
    if scope == "jobs" and vals["limit_jobs"] is None and vals["max_concurrent"] is None:
        raise ExecutionError("A job quota needs limit_jobs or max_concurrent.")
    if not 1 <= int(warn_at_pct) <= 100:
        raise ExecutionError("warn_at_pct must be between 1 and 100.")
    with store.conn() as c:
        c.execute("DELETE FROM dp_budgets WHERE org_id=? AND scope=? AND feature=? AND period=?", (org, scope, feature, period))
        bid = store.new_id("bud")
        c.execute("INSERT INTO dp_budgets (budget_id, org_id, scope, feature, period, limit_usd, limit_calls, limit_jobs, max_concurrent, enforcement, "
                  "warn_at_pct, updated_by, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (bid, org, scope, feature, period, vals["limit_usd"], vals["limit_calls"], vals["limit_jobs"], vals["max_concurrent"], enforcement,
                   int(warn_at_pct), actor, store.now()))
    store.event(org, "budget.set", actor, bid, scope=scope, feature=feature, period=period, **vals)
    return store.one("SELECT * FROM dp_budgets WHERE budget_id=?", (bid,)) or {}


def delete_budget(org: str, actor: str, budget_id: str) -> None:
    with store.conn() as c:
        n = c.execute("DELETE FROM dp_budgets WHERE org_id=? AND budget_id=?", (org, budget_id)).rowcount
    if not n:
        raise ExecutionError("No such budget.")
    store.event(org, "budget.delete", actor, budget_id)


# ------------------------------------------------------------------------------ distributed lock (same database for every worker)
def acquire_lock(name: str, owner: str, ttl_s: int = 300) -> bool:
    """Take a named lock, or renew it if this owner already holds it. Expired locks are taken over."""
    now = store.now()
    with store.conn() as c:
        c.execute("BEGIN IMMEDIATE")
        row = c.execute("SELECT owner, expires_at FROM dp_locks WHERE name=?", (name,)).fetchone()
        if row and row["owner"] != owner and row["expires_at"] > now:
            return False
        c.execute("INSERT INTO dp_locks (name, owner, expires_at, acquired_at) VALUES (?,?,?,?) "
                  "ON CONFLICT(name) DO UPDATE SET owner=excluded.owner, expires_at=excluded.expires_at, "
                  "acquired_at=CASE WHEN dp_locks.owner=excluded.owner THEN dp_locks.acquired_at ELSE excluded.acquired_at END",
                  (name, owner, store.later(seconds=ttl_s), now))
        return True


def release_lock(name: str, owner: str) -> None:
    with store.conn() as c:
        c.execute("DELETE FROM dp_locks WHERE name=? AND owner=?", (name, owner))


@contextmanager
def locked(name: str, owner: str, ttl_s: int = 300) -> Iterator[bool]:
    """``with locked("scheduler:x", worker) as got:`` — got is False when another worker holds the lock."""
    got = acquire_lock(name, owner, ttl_s)
    try:
        yield got
    finally:
        if got:
            release_lock(name, owner)
