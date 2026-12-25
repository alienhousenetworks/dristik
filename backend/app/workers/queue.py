"""Enterprise Durable Background Job Queue.

Persists background jobs to the canonical database (SQLite or PostgreSQL via
DATABASE_URL) with atomic lease claiming, retries, and recovery of jobs whose
worker died. A lease belongs to one worker: only its owner may renew or finish the job.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import socket
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable, Coroutine, Dict, List, Optional

from sqlalchemy import text

from app.core.config import data_path
from app.db.connection import get_unified_engine, is_postgres_url, open_sqlite, resolve_default_sqlite_path

logger = logging.getLogger("dristik.workers.queue")

JobHandler = Callable[[Dict[str, Any]], Awaitable[Any]]

_JOBS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS background_jobs (
    job_id TEXT PRIMARY KEY,
    job_type TEXT NOT NULL,
    org_id TEXT NOT NULL DEFAULT '',
    analysis_id TEXT,
    payload_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued',
    attempts INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 3,
    lease_owner TEXT,
    lease_expires_at TEXT,
    last_error TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    started_at TEXT,
    completed_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_bg_jobs_status ON background_jobs(status, lease_expires_at);
CREATE INDEX IF NOT EXISTS idx_bg_jobs_analysis ON background_jobs(analysis_id);
CREATE INDEX IF NOT EXISTS idx_bg_jobs_claim ON background_jobs(status, created_at);
CREATE INDEX IF NOT EXISTS idx_bg_jobs_org ON background_jobs(org_id, created_at);
"""
# Created after the additive columns exist.
_IDEMPOTENCY_INDEX_SQL = "CREATE INDEX IF NOT EXISTS idx_bg_jobs_idempotency ON background_jobs(idempotency_key)"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.isoformat()


class DurableJobQueue:
    """Crash-recoverable durable job queue backed by SQLite/PostgreSQL."""

    def __init__(
        self,
        *,
        db_path: Optional[str] = None,
        database_url: Optional[str] = None,
        redis_url: Optional[str] = None,  # accepted for older callers; jobs are dispatched from the database
        lease_seconds: int = 300,
        poll_interval: float = 0.5,
        job_timeout_seconds: float = 600.0,
        # A full audit (crawl, specialists, scoring, report) runs about an hour.
        # The 10-minute default cancels it and the retry starts again from the crawl checkpoint.
        audit_job_timeout_seconds: float = 10800.0,
        # Jobs this process runs side by side, so one long audit does not hold up every other customer.
        concurrency: Optional[int] = None,
    ):
        self.concurrency = max(1, int(concurrency or os.getenv("WORKER_CONCURRENCY") or 2))
        self.database_url = database_url
        self._use_postgres = bool(database_url and is_postgres_url(database_url)) or (
            database_url is None and db_path is None and is_postgres_url()
        )
        self.db_path = db_path or resolve_default_sqlite_path(data_path("dristik_audits.db"))
        self.lease_seconds = max(10, int(lease_seconds))
        self.poll_interval = max(0.05, float(poll_interval))
        self.job_timeout_seconds = max(5.0, float(job_timeout_seconds))
        self.audit_job_timeout_seconds = max(self.job_timeout_seconds, float(audit_job_timeout_seconds))
        self.worker_id = f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:6]}"
        self._lock = threading.RLock()
        self._handlers: Dict[str, JobHandler] = {}
        self._tasks: set[asyncio.Task] = set()
        self._worker_task: Optional[asyncio.Task] = None
        self._stop_event: Optional[asyncio.Event] = None
        self.cancel_check_seconds = 2.0
        self.recovery_interval_seconds = 30.0
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            if self._use_postgres:
                eng = get_unified_engine(self.database_url)
                with eng.begin() as conn:
                    # Several servers start at once; CREATE ... IF NOT EXISTS alone still races on PostgreSQL.
                    conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('background_jobs_schema'))"))
                    for stmt in _JOBS_TABLE_SQL.strip().split(";"):
                        s = stmt.strip()
                        if s:
                            conn.execute(text(s))
                    for col, typ in (("idempotency_key", "TEXT"), ("next_retry_at", "TEXT"), ("cancel_requested", "INTEGER NOT NULL DEFAULT 0")):
                        conn.execute(text(f"ALTER TABLE background_jobs ADD COLUMN IF NOT EXISTS {col} {typ}"))
                    conn.execute(text(_IDEMPOTENCY_INDEX_SQL))
            else:
                with open_sqlite(self.db_path) as conn:
                    conn.executescript(_JOBS_TABLE_SQL)
                    cols = {r["name"] for r in conn.execute("PRAGMA table_info(background_jobs)").fetchall()}
                    if "idempotency_key" not in cols:
                        conn.execute("ALTER TABLE background_jobs ADD COLUMN idempotency_key TEXT")
                    if "next_retry_at" not in cols:
                        conn.execute("ALTER TABLE background_jobs ADD COLUMN next_retry_at TEXT")
                    if "cancel_requested" not in cols:
                        conn.execute("ALTER TABLE background_jobs ADD COLUMN cancel_requested INTEGER NOT NULL DEFAULT 0")
                    conn.execute(_IDEMPOTENCY_INDEX_SQL)
                    conn.commit()

    def register_handler(self, job_type: str, handler: JobHandler) -> None:
        self._handlers[job_type] = handler

    # Backward-compatible fire-and-forget helper (fixes unbounded task list leak)
    def enqueue(self, coro: Coroutine[Any, Any, Any]) -> asyncio.Task:
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    def enqueue_job(
        self,
        job_type: str,
        payload: Dict[str, Any],
        *,
        org_id: str = "",
        analysis_id: Optional[str] = None,
        max_attempts: int = 3,
        idempotency_key: Optional[str] = None,
    ) -> str:
        """Persist a durable job row (deduplicating active jobs by idempotency_key when supplied).

        Raises ``app.data_platform.executions.QuotaExceeded`` when the organisation's job quota for this job type is used up.
        """
        find_sql = ("SELECT job_id FROM background_jobs WHERE idempotency_key = :k "
                    "AND status IN ('queued', 'running', 'completed') LIMIT 1")
        if idempotency_key:
            existing = self._fetch_one(find_sql, {"k": idempotency_key})
            if existing:
                return str(existing["job_id"])
        if org_id:  # after the idempotency lookup: re-submitting an existing job never counts against a quota
            from app.data_platform import executions as _exec

            _exec.check_job_quota(org_id, job_type, queue=self)

        job_id = f"job_{uuid.uuid4().hex[:14]}"
        now_iso = _iso(_utcnow())
        params = {
            "job_id": job_id,
            "job_type": job_type,
            "org_id": org_id or "",
            "analysis_id": analysis_id,
            "payload_json": json.dumps(payload, default=str),
            "status": "queued",
            "attempts": 0,
            "max_attempts": max(1, int(max_attempts)),
            "idempotency_key": idempotency_key,
            "created_at": now_iso,
            "updated_at": now_iso,
        }
        sql = """
            INSERT INTO background_jobs (
                job_id, job_type, org_id, analysis_id, payload_json,
                status, attempts, max_attempts, idempotency_key, created_at, updated_at
            ) VALUES (
                :job_id, :job_type, :org_id, :analysis_id, :payload_json,
                :status, :attempts, :max_attempts, :idempotency_key, :created_at, :updated_at
            )
        """
        # Look up and insert under one lock, so two servers submitting the same key create one job.
        with self._lock:
            if self._use_postgres:
                with get_unified_engine(self.database_url).begin() as conn:
                    if idempotency_key:
                        conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": f"job:{idempotency_key}"})
                        row = conn.execute(text(find_sql), {"k": idempotency_key}).mappings().first()
                        if row:
                            return str(row["job_id"])
                    conn.execute(text(sql), params)
            else:
                with open_sqlite(self.db_path) as conn:
                    if idempotency_key:
                        conn.execute("BEGIN IMMEDIATE")
                        row = conn.execute(find_sql, {"k": idempotency_key}).fetchone()
                        if row:
                            return str(row["job_id"])
                    conn.execute(sql, params)
                    conn.commit()
        return job_id

    def get_job(self, job_id: str) -> Optional[Dict[str, Any]]:
        sql = "SELECT * FROM background_jobs WHERE job_id = :job_id"
        with self._lock:
            if self._use_postgres:
                with get_unified_engine(self.database_url).connect() as conn:
                    row = conn.execute(text(sql), {"job_id": job_id}).mappings().first()
                    return dict(row) if row else None
            with open_sqlite(self.db_path) as conn:
                row = conn.execute(sql, {"job_id": job_id}).fetchone()
                return dict(row) if row else None

    def get_latest_job_for_analysis(
        self, analysis_id: str, job_type: str = "audit.execute"
    ) -> Optional[Dict[str, Any]]:
        """Return the most recent job row of ``job_type`` for an analysis, with payload decoded."""
        sql = (
            "SELECT * FROM background_jobs WHERE analysis_id = :aid AND job_type = :jt "
            "ORDER BY created_at DESC LIMIT 1"
        )
        params = {"aid": analysis_id, "jt": job_type}
        with self._lock:
            if self._use_postgres:
                with get_unified_engine(self.database_url).connect() as conn:
                    row = conn.execute(text(sql), params).mappings().first()
            else:
                with open_sqlite(self.db_path) as conn:
                    row = conn.execute(sql, params).fetchone()
        if not row:
            return None
        job = dict(row)
        try:
            job["payload"] = json.loads(job.get("payload_json") or "{}")
        except (TypeError, ValueError):
            job["payload"] = {}
        return job

    def has_active_job_for_analysis(self, analysis_id: str, job_type: str = "audit.execute") -> bool:
        """True while a job of ``job_type`` for this analysis is queued or running."""
        job = self.get_latest_job_for_analysis(analysis_id, job_type)
        return bool(job and job.get("status") in ("queued", "running"))

    def requeue_expired_leases(self, *, now: Optional[datetime] = None) -> Dict[str, int]:
        """Recover jobs stranded in 'running' after a crash or expired lease."""
        now_iso = _iso(now or _utcnow())
        stale = self._fetch_all(
            "SELECT job_id, attempts, max_attempts, cancel_requested FROM background_jobs "
            "WHERE status = 'running' AND lease_expires_at IS NOT NULL AND lease_expires_at <= :now",
            {"now": now_iso})
        requeued = 0
        failed = 0
        for row in stale:
            if int(row.get("cancel_requested") or 0):
                status, err, done = "cancelled", "Cancelled while running.", now_iso
            elif int(row["attempts"]) < int(row["max_attempts"]):
                status, err, done = "queued", "lease_expired_requeued", None
            else:
                status, err, done = "failed", "lease_expired_max_attempts", now_iso
            # The lease condition is repeated: another server may have recovered (and restarted) the job already.
            changed = self._write(
                "UPDATE background_jobs SET status = :status, lease_owner = NULL, lease_expires_at = NULL, "
                "last_error = :err, completed_at = :done, updated_at = :now "
                "WHERE job_id = :jid AND status = 'running' AND lease_expires_at <= :now",
                {"status": status, "err": err, "done": done, "now": now_iso, "jid": row["job_id"]})
            requeued += changed if status == "queued" else 0
            failed += changed if status == "failed" else 0
        if requeued or failed:
            logger.warning("DurableJobQueue recovery: requeued=%d, failed=%d", requeued, failed)
        return {"requeued": requeued, "failed": failed}

    def claim_next_job(self) -> Optional[Dict[str, Any]]:
        """Atomically claim the oldest queued job with a lease."""
        now = _utcnow()
        now_iso = _iso(now)
        lease_until = _iso(now + timedelta(seconds=self.lease_seconds))
        with self._lock:
            if self._use_postgres:
                with get_unified_engine(self.database_url).begin() as conn:
                    row = conn.execute(
                        text(
                            "SELECT * FROM background_jobs WHERE status = 'queued' "
                            "AND (next_retry_at IS NULL OR next_retry_at <= :now) "
                            "ORDER BY created_at ASC LIMIT 1 FOR UPDATE SKIP LOCKED"
                        ),
                        {"now": now_iso},
                    ).mappings().first()
                    if not row:
                        return None
                    conn.execute(
                        text(
                            "UPDATE background_jobs SET status='running', attempts=attempts+1, "
                            "lease_owner=:owner, lease_expires_at=:exp, started_at=COALESCE(started_at, :now), "
                            "updated_at=:now WHERE job_id=:jid"
                        ),
                        {"owner": self.worker_id, "exp": lease_until, "now": now_iso, "jid": row["job_id"]},
                    )
                    claimed = dict(row)
                    claimed["status"] = "running"
                    claimed["attempts"] = int(claimed["attempts"]) + 1
                    claimed["lease_owner"] = self.worker_id
                    claimed["lease_expires_at"] = lease_until
                    return claimed
            else:
                with open_sqlite(self.db_path) as conn:
                    row = conn.execute(
                        "SELECT * FROM background_jobs WHERE status = 'queued' "
                        "AND (next_retry_at IS NULL OR next_retry_at <= ?) ORDER BY created_at ASC LIMIT 1",
                        (now_iso,),
                    ).fetchone()
                    if not row:
                        return None
                    cur = conn.execute(
                        "UPDATE background_jobs SET status='running', attempts=attempts+1, "
                        "lease_owner=?, lease_expires_at=?, started_at=COALESCE(started_at, ?), updated_at=? "
                        "WHERE job_id=? AND status='queued'",
                        (self.worker_id, lease_until, now_iso, now_iso, row["job_id"]),
                    )
                    conn.commit()
                    if cur.rowcount != 1:
                        return None
                    claimed = dict(row)
                    claimed["status"] = "running"
                    claimed["attempts"] = int(claimed["attempts"]) + 1
                    claimed["lease_owner"] = self.worker_id
                    claimed["lease_expires_at"] = lease_until
                    return claimed

    def _finish_job(self, job_id: str, *, status: str, error: Optional[str] = None,
                    next_retry_at: Optional[str] = None, give_back_attempt: bool = False) -> bool:
        """Release this worker's lease with a new status. False when another worker owns the job by now."""
        now_iso = _iso(_utcnow())
        n = self._write(
            "UPDATE background_jobs SET status = :status, lease_owner = NULL, lease_expires_at = NULL, last_error = :err, "
            "completed_at = :done, next_retry_at = :retry, attempts = attempts - :back, updated_at = :now "
            "WHERE job_id = :jid AND status = 'running' AND lease_owner = :owner",
            {"status": status, "err": error, "done": None if status == "queued" else now_iso, "retry": next_retry_at,
             "back": 1 if give_back_attempt else 0, "now": now_iso, "jid": job_id, "owner": self.worker_id})
        if not n:
            logger.warning("Job %s is no longer leased to %s; its result was not recorded.", job_id, self.worker_id)
        return n > 0

    def _renew_lease(self, job_id: str) -> bool:
        return self._write(
            "UPDATE background_jobs SET lease_expires_at = :exp "
            "WHERE job_id = :jid AND status = 'running' AND lease_owner = :owner",
            {"exp": _iso(_utcnow() + timedelta(seconds=self.lease_seconds)), "jid": job_id, "owner": self.worker_id}) > 0

    def _keep_lease(self, job_id: str, done: threading.Event) -> None:
        """Runs in a thread, so a job that keeps the event loop busy does not lose its lease."""
        while not done.wait(self.lease_seconds / 3):
            try:
                if not self._renew_lease(job_id):
                    return
            except Exception as exc:  # a database hiccup: the lease still has two more chances
                logger.warning("Could not renew the lease of job %s: %s", job_id, exc)

    # ------------------------------------------------------------------ shared SQL helpers
    def _fetch_all(self, sql: str, params: Dict[str, Any]) -> List[Dict[str, Any]]:
        with self._lock:
            if self._use_postgres:
                with get_unified_engine(self.database_url).connect() as conn:
                    return [dict(r) for r in conn.execute(text(sql), params).mappings().all()]
            with open_sqlite(self.db_path) as conn:
                return [dict(r) for r in conn.execute(sql, params).fetchall()]

    def _fetch_one(self, sql: str, params: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        rows = self._fetch_all(sql, params)
        return rows[0] if rows else None

    def _write(self, sql: str, params: Dict[str, Any]) -> int:
        with self._lock:
            if self._use_postgres:
                with get_unified_engine(self.database_url).begin() as conn:
                    return int(conn.execute(text(sql), params).rowcount or 0)
            with open_sqlite(self.db_path) as conn:
                cur = conn.execute(sql, params)
                conn.commit()
                return int(cur.rowcount or 0)

    def list_jobs(self, *, org_id: str, status: Optional[str] = None, job_type: Optional[str] = None,
                  since: Optional[str] = None, limit: int = 200) -> List[Dict[str, Any]]:
        """One organisation's jobs, newest first. ``status='dead_letter'`` = failed with no retry left."""
        sql, p = "SELECT * FROM background_jobs WHERE org_id = :org", {"org": org_id, "lim": int(limit)}
        if status == "dead_letter":
            sql += " AND status = 'failed'"
        elif status:
            sql += " AND status = :st"
            p["st"] = status
        if job_type:
            sql += " AND job_type = :jt"
            p["jt"] = job_type
        if since:
            sql += " AND created_at >= :since"
            p["since"] = since
        return self._fetch_all(sql + " ORDER BY created_at DESC LIMIT :lim", p)

    def count_jobs(self, *, org_id: str, job_type: Optional[str] = None, statuses: tuple = ("queued", "running"),
                   since: Optional[str] = None) -> int:
        p: Dict[str, Any] = {"org": org_id}
        marks = ",".join(f":s{i}" for i in range(len(statuses)))
        p.update({f"s{i}": st for i, st in enumerate(statuses)})
        sql = f"SELECT COUNT(*) AS n FROM background_jobs WHERE org_id = :org AND status IN ({marks})"
        if job_type:
            sql += " AND job_type = :jt"
            p["jt"] = job_type
        if since:
            sql += " AND created_at >= :since"
            p["since"] = since
        row = self._fetch_one(sql, p)
        return int((row or {}).get("n") or 0)

    def request_cancel(self, job_id: str) -> str:
        """Cancel a job: a queued one at once; a running one is stopped by its worker at the next check (seconds).
        Returns the resulting state: cancelled | cancelling | not_cancellable."""
        if self.cancel_job(job_id):
            return "cancelled"
        n = self._write("UPDATE background_jobs SET cancel_requested = 1, updated_at = :now WHERE job_id = :jid AND status = 'running'",
                        {"now": _iso(_utcnow()), "jid": job_id})
        return "cancelling" if n else "not_cancellable"

    def retry_job(self, job_id: str) -> bool:
        """Put a failed (dead-letter) or cancelled job back in the queue with a fresh attempt budget."""
        n = self._write(
            "UPDATE background_jobs SET status = 'queued', attempts = 0, next_retry_at = NULL, cancel_requested = 0, "
            "completed_at = NULL, lease_owner = NULL, lease_expires_at = NULL, updated_at = :now "
            "WHERE job_id = :jid AND status IN ('failed', 'cancelled')",
            {"now": _iso(_utcnow()), "jid": job_id})
        return n > 0

    def cancel_job(self, job_id: str) -> bool:
        """Cancel a queued job so it will not be claimed."""
        now_iso = _iso(_utcnow())
        sql = "UPDATE background_jobs SET status = 'cancelled', updated_at = :now WHERE job_id = :jid AND status = 'queued'"
        with self._lock:
            if self._use_postgres:
                with get_unified_engine(self.database_url).begin() as conn:
                    res = conn.execute(text(sql), {"now": now_iso, "jid": job_id})
                    return (res.rowcount or 0) > 0
            with open_sqlite(self.db_path) as conn:
                cur = conn.execute(sql, {"now": now_iso, "jid": job_id})
                conn.commit()
                return cur.rowcount > 0

    async def process_one(self) -> Optional[Dict[str, Any]]:
        """Claim and execute a single queued job with timeout and exponential retry backoff."""
        job = self.claim_next_job()
        if not job:
            return None
        job_id = job["job_id"]
        job_type = job["job_type"]
        handler = self._handlers.get(job_type)
        if handler is None:
            self._finish_job(job_id, status="failed", error=f"No handler registered for job_type '{job_type}'")
            return {"job_id": job_id, "status": "failed", "error": "unregistered_handler"}

        work: Optional[asyncio.Future] = None
        done_event = threading.Event()

        async def _stop_work() -> None:
            if work is not None and not work.done():
                work.cancel()
                try:
                    await work
                except BaseException:  # noqa: BLE001 - the handler's cancellation outcome is irrelevant now
                    pass

        try:
            payload = json.loads(job.get("payload_json") or "{}")
            timeout = self.audit_job_timeout_seconds if job_type == "audit.execute" else self.job_timeout_seconds
            from app.data_platform.ai_ledger import ai_context

            with ai_context(job.get("org_id") or None, feature=job_type.split(".")[0], execution_id=job_id):
                work = asyncio.ensure_future(asyncio.wait_for(handler(payload), timeout=timeout))
            threading.Thread(target=self._keep_lease, args=(job_id, done_event), daemon=True).start()
            while True:
                done, _ = await asyncio.wait({work}, timeout=self.cancel_check_seconds)
                if done:
                    break
                try:
                    row = self._fetch_one(
                        "SELECT status, lease_owner, cancel_requested FROM background_jobs WHERE job_id = :jid", {"jid": job_id})
                except Exception as exc:  # a database hiccup must not abandon the running handler
                    logger.warning("Could not check job %s for cancellation: %s", job_id, exc)
                    continue
                if not row or row["status"] != "running" or row["lease_owner"] != self.worker_id:
                    # Deleted with its audit, or taken over after an expired lease: do not run it twice.
                    await _stop_work()
                    return {"job_id": job_id, "status": "lease_lost"}
                if int(row.get("cancel_requested") or 0):
                    await _stop_work()
                    self._finish_job(job_id, status="cancelled", error="Cancelled while running.")
                    return {"job_id": job_id, "status": "cancelled"}
            if work.cancelled():  # not a worker shutdown: the handler cancelled itself
                raise RuntimeError("The job handler was cancelled.")
            work.result()
            self._finish_job(job_id, status="completed")
            return {"job_id": job_id, "status": "completed"}
        except asyncio.CancelledError:
            # The worker is shutting down (deploy or restart): hand the job back at once instead of leaving it
            # "running" until the lease expires. The interrupted attempt does not count.
            await _stop_work()
            self._finish_job(job_id, status="queued", error="worker_stopped_requeued", give_back_attempt=True)
            raise
        except Exception as exc:
            err_msg = f"{type(exc).__name__}: {exc}"
            attempts = int(job["attempts"])
            can_retry = attempts < int(job["max_attempts"])
            logger.warning(
                "DurableJobQueue job %s (%s) failed on attempt %d/%d: %s",
                job_id, job_type, attempts, job["max_attempts"], err_msg,
            )
            retry_at = _iso(_utcnow() + timedelta(seconds=min(300, 2 ** attempts))) if can_retry else None
            self._finish_job(job_id, status="queued" if can_retry else "failed", error=err_msg[:500], next_retry_at=retry_at)
            return {"job_id": job_id, "status": "queued" if can_retry else "failed", "error": err_msg}
        finally:
            done_event.set()

    @property
    def is_running(self) -> bool:
        return self._worker_task is not None and not self._worker_task.done()

    async def start(self) -> None:
        if self.is_running:
            return
        self.requeue_expired_leases()
        self._stop_event = asyncio.Event()

        async def _loop() -> None:
            assert self._stop_event is not None
            last_recovery = time.monotonic()
            while not self._stop_event.is_set():
                try:
                    if time.monotonic() - last_recovery >= self.recovery_interval_seconds:
                        last_recovery = time.monotonic()
                        self.requeue_expired_leases()  # another worker may have died since this one started
                    processed = await self.process_one()
                    if processed is None:
                        try:
                            await asyncio.wait_for(self._stop_event.wait(), timeout=self.poll_interval)
                        except asyncio.TimeoutError:
                            pass
                except asyncio.CancelledError:
                    break
                except Exception as exc:
                    logger.warning("DurableJobQueue worker loop error: %s", exc)
                    await asyncio.sleep(self.poll_interval)

        async def _run() -> None:
            await asyncio.gather(*(_loop() for _ in range(self.concurrency)))

        self._worker_task = asyncio.create_task(_run())
        logger.info("DurableJobQueue worker started (id=%s, postgres=%s, jobs at once=%d)", self.worker_id, self._use_postgres, self.concurrency)

    async def stop(self) -> None:
        if self._stop_event is not None:
            self._stop_event.set()
        if self._worker_task is not None:
            self._worker_task.cancel()
            try:
                await self._worker_task
            except asyncio.CancelledError:
                pass
            self._worker_task = None
        for t in list(self._tasks):
            t.cancel()
        self._tasks.clear()


TaskQueue = DurableJobQueue
task_queue = DurableJobQueue()
