"""Enterprise Durable Background Job Queue.

Persists background jobs to the canonical database (SQLite or PostgreSQL via
DATABASE_URL) with atomic lease claiming, retries, crash recovery on startup,
and optional Redis dispatch notifications when REDIS_URL is configured.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import socket
import threading
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable, Coroutine, Dict, List, Optional

from sqlalchemy import text

from app.core.config import settings, data_path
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
"""


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.isoformat()


class DurableJobQueue:
    """Crash-recoverable durable job queue backed by SQLite/PostgreSQL + optional Redis."""

    def __init__(
        self,
        *,
        db_path: Optional[str] = None,
        database_url: Optional[str] = None,
        redis_url: Optional[str] = None,
        lease_seconds: int = 300,
        poll_interval: float = 0.5,
        job_timeout_seconds: float = 600.0,
        # A full audit (crawl, specialists, scoring, report) runs about an hour.
        # The 10-minute default cancels it and the retry starts again from the crawl checkpoint.
        audit_job_timeout_seconds: float = 10800.0,
    ):
        self.database_url = database_url
        self._use_postgres = bool(database_url and is_postgres_url(database_url)) or (
            database_url is None and db_path is None and is_postgres_url()
        )
        self.db_path = db_path or resolve_default_sqlite_path(data_path("dristik_audits.db"))
        self.redis_url = redis_url if redis_url is not None else getattr(settings, "REDIS_URL", None)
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
        self._redis_client: Any = None
        self.cancel_check_seconds = 2.0
        self._init_schema()

    def _get_redis(self) -> Any:
        if not self.redis_url:
            return None
        if self._redis_client is None:
            try:
                import redis
                self._redis_client = redis.Redis.from_url(self.redis_url, decode_responses=True, socket_timeout=2.0)
            except Exception as exc:
                logger.warning("Redis unavailable (%s); continuing with DB durable queue.", exc)
                self._redis_client = False
        return self._redis_client if self._redis_client is not False else None

    def _init_schema(self) -> None:
        with self._lock:
            if self._use_postgres:
                eng = get_unified_engine(self.database_url)
                with eng.begin() as conn:
                    for stmt in _JOBS_TABLE_SQL.strip().split(";"):
                        s = stmt.strip()
                        if s:
                            conn.execute(text(s))
                    for col, typ in (("idempotency_key", "TEXT"), ("next_retry_at", "TEXT"), ("cancel_requested", "INTEGER NOT NULL DEFAULT 0")):
                        conn.execute(text(f"ALTER TABLE background_jobs ADD COLUMN IF NOT EXISTS {col} {typ}"))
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
        if idempotency_key:
            existing = self._fetch_one(
                "SELECT job_id FROM background_jobs WHERE idempotency_key = :k AND status IN ('queued', 'running', 'completed') LIMIT 1",
                {"k": idempotency_key})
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
        if self._use_postgres:
            sql = """
                INSERT INTO background_jobs (
                    job_id, job_type, org_id, analysis_id, payload_json,
                    status, attempts, max_attempts, idempotency_key, created_at, updated_at
                ) VALUES (
                    :job_id, :job_type, :org_id, :analysis_id, :payload_json,
                    :status, :attempts, :max_attempts, :idempotency_key, :created_at, :updated_at
                )
            """
        else:
            sql = """
                INSERT INTO background_jobs (
                    job_id, job_type, org_id, analysis_id, payload_json,
                    status, attempts, max_attempts, idempotency_key, created_at, updated_at
                ) VALUES (
                    :job_id, :job_type, :org_id, :analysis_id, :payload_json,
                    :status, :attempts, :max_attempts, :idempotency_key, :created_at, :updated_at
                )
            """
        with self._lock:
            if self._use_postgres:
                with get_unified_engine(self.database_url).begin() as conn:
                    conn.execute(text(sql), params)
            else:
                with open_sqlite(self.db_path) as conn:
                    conn.execute(sql, params)
                    conn.commit()

        rc = self._get_redis()
        if rc is not None:
            try:
                rc.rpush("dristik:jobs:queue", job_id)
            except Exception as exc:
                logger.debug("Redis push failed for %s: %s", job_id, exc)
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
        ref = now or _utcnow()
        now_iso = _iso(ref)
        requeued = 0
        failed = 0
        with self._lock:
            select_sql = (
                "SELECT job_id, attempts, max_attempts, analysis_id FROM background_jobs "
                "WHERE status = 'running' AND lease_expires_at IS NOT NULL AND lease_expires_at <= :now"
            )
            if self._use_postgres:
                with get_unified_engine(self.database_url).begin() as conn:
                    stale = list(conn.execute(text(select_sql), {"now": now_iso}).mappings().all())
                    for row in stale:
                        if int(row["attempts"]) < int(row["max_attempts"]):
                            conn.execute(
                                text(
                                    "UPDATE background_jobs SET status='queued', lease_owner=NULL, "
                                    "lease_expires_at=NULL, last_error='lease_expired_requeued', updated_at=:now "
                                    "WHERE job_id=:jid"
                                ),
                                {"now": now_iso, "jid": row["job_id"]},
                            )
                            requeued += 1
                        else:
                            conn.execute(
                                text(
                                    "UPDATE background_jobs SET status='failed', lease_owner=NULL, "
                                    "lease_expires_at=NULL, last_error='lease_expired_max_attempts', "
                                    "completed_at=:now, updated_at=:now WHERE job_id=:jid"
                                ),
                                {"now": now_iso, "jid": row["job_id"]},
                            )
                            failed += 1
            else:
                with open_sqlite(self.db_path) as conn:
                    stale = conn.execute(select_sql, {"now": now_iso}).fetchall()
                    for row in stale:
                        if int(row["attempts"]) < int(row["max_attempts"]):
                            conn.execute(
                                "UPDATE background_jobs SET status='queued', lease_owner=NULL, "
                                "lease_expires_at=NULL, last_error='lease_expired_requeued', updated_at=? "
                                "WHERE job_id=?",
                                (now_iso, row["job_id"]),
                            )
                            requeued += 1
                        else:
                            conn.execute(
                                "UPDATE background_jobs SET status='failed', lease_owner=NULL, "
                                "lease_expires_at=NULL, last_error='lease_expired_max_attempts', "
                                "completed_at=?, updated_at=? WHERE job_id=?",
                                (now_iso, now_iso, row["job_id"]),
                            )
                            failed += 1
                    conn.commit()
        if requeued or failed:
            logger.warning("DurableJobQueue startup recovery: requeued=%d, failed=%d", requeued, failed)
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

    def _finish_job(self, job_id: str, *, ok: bool, error: Optional[str] = None, requeue: bool = False) -> None:
        now_iso = _iso(_utcnow())
        status = "completed" if ok else ("queued" if requeue else "failed")
        completed_at = None if requeue else now_iso
        sql = (
            "UPDATE background_jobs SET status=:status, lease_owner=NULL, lease_expires_at=NULL, "
            "last_error=:err, completed_at=:done, updated_at=:now WHERE job_id=:jid"
        )
        params = {"status": status, "err": error, "done": completed_at, "now": now_iso, "jid": job_id}
        with self._lock:
            if self._use_postgres:
                with get_unified_engine(self.database_url).begin() as conn:
                    conn.execute(text(sql), params)
            else:
                with open_sqlite(self.db_path) as conn:
                    conn.execute(sql, params)
                    conn.commit()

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

    def _cancel_requested(self, job_id: str) -> bool:
        row = self._fetch_one("SELECT cancel_requested FROM background_jobs WHERE job_id = :jid", {"jid": job_id})
        return bool(row and int(row.get("cancel_requested") or 0))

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
            self._finish_job(job_id, ok=False, error=f"No handler registered for job_type '{job_type}'")
            return {"job_id": job_id, "status": "failed", "error": "unregistered_handler"}
        try:
            payload = json.loads(job.get("payload_json") or "{}")
            timeout = self.audit_job_timeout_seconds if job_type == "audit.execute" else self.job_timeout_seconds
            from app.data_platform.ai_ledger import ai_context

            with ai_context(job.get("org_id") or None, feature=job_type.split(".")[0], execution_id=job_id):
                work = asyncio.ensure_future(asyncio.wait_for(handler(payload), timeout=timeout))
            while True:
                done, _ = await asyncio.wait({work}, timeout=self.cancel_check_seconds)
                if done:
                    break
                if self._cancel_requested(job_id):
                    work.cancel()
                    try:
                        await work
                    except BaseException:  # noqa: BLE001 - the handler's cancellation outcome is irrelevant now
                        pass
                    self._write("UPDATE background_jobs SET status = 'cancelled', lease_owner = NULL, lease_expires_at = NULL, "
                                "last_error = 'Cancelled while running.', completed_at = :now, updated_at = :now WHERE job_id = :jid",
                                {"now": _iso(_utcnow()), "jid": job_id})
                    return {"job_id": job_id, "status": "cancelled"}
                # Renew the lease so a long job is not reclaimed by another worker while it is still running.
                self._write("UPDATE background_jobs SET lease_expires_at = :exp WHERE job_id = :jid AND status = 'running'",
                            {"exp": _iso(_utcnow() + timedelta(seconds=self.lease_seconds)), "jid": job_id})
            work.result()
            self._finish_job(job_id, ok=True)
            return {"job_id": job_id, "status": "completed"}
        except Exception as exc:
            err_msg = f"{type(exc).__name__}: {exc}"
            attempts = int(job["attempts"])
            can_retry = attempts < int(job["max_attempts"])
            logger.warning(
                "DurableJobQueue job %s (%s) failed on attempt %d/%d: %s",
                job_id, job_type, attempts, job["max_attempts"], err_msg,
            )
            self._finish_job(job_id, ok=False, error=err_msg[:500], requeue=can_retry)
            if can_retry:
                backoff_sec = min(300, 2 ** attempts)
                next_at = _iso(_utcnow() + timedelta(seconds=backoff_sec))
                self._write("UPDATE background_jobs SET next_retry_at = :at WHERE job_id = :jid", {"at": next_at, "jid": job_id})
            return {"job_id": job_id, "status": "queued" if can_retry else "failed", "error": err_msg}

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
            last_reap = 0.0
            while not self._stop_event.is_set():
                try:
                    now_mono = asyncio.get_running_loop().time()
                    if now_mono - last_reap >= 30.0:
                        self.requeue_expired_leases()
                        last_reap = now_mono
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

        self._worker_task = asyncio.create_task(_loop())
        logger.info("DurableJobQueue worker started (id=%s, postgres=%s)", self.worker_id, self._use_postgres)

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
