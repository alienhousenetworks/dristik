"""
Dristik Autonomous Background Scheduler
Executes recurring intelligence jobs:
- Daily (00:00 UTC): SERP tracking, rank delta calculation, movement alerts
- Weekly (Sundays 02:00 UTC): Autonomous audit crawls & regression detection
- Weekly (Mondays 04:00 UTC): GSC and GA4 first-party analytics refresh
- Monthly (1st of month): Backlinks & referring domain profile refresh
"""
from __future__ import annotations

import asyncio
import logging
import os
import socket
import sqlite3
from app.db.compat import connect as db_connect
import uuid
from datetime import datetime, timedelta, timezone
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, Awaitable, Callable, Dict, List, Optional, Tuple

from app.connectors.authority.service import ExternalAuthorityService
from app.connectors.authority.store import ExternalStore

logger = logging.getLogger("dristik.scheduler")

LEASE_SECONDS = 300  # a dead worker blocks a job for at most this long; live workers renew


class DristikScheduler:
    def __init__(self, check_interval_seconds: int = 60):
        self.interval = check_interval_seconds
        self._running = False
        self._task: Optional[asyncio.Task] = None
        self._last_serp_day: Optional[str] = None
        self._last_weekly_week: Optional[str] = None
        self._last_monthly_month: Optional[str] = None
        self._background: Dict[str, asyncio.Task] = {}
        self._background_done: Dict[str, str] = {}
        self.total_jobs_executed = 0
        self.last_run_at: Optional[str] = None
        self.store = ExternalStore()
        self.service = ExternalAuthorityService(store=self.store)
        self.owner_id = f"{socket.gethostname()}-{os.getpid()}-{uuid.uuid4().hex[:8]}"
        self._ensure_lock_table()

    def _ensure_lock_table(self) -> None:
        with db_connect(self.store.path, timeout=15) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS scheduler_locks (
                    lock_name TEXT PRIMARY KEY,
                    owner_id TEXT NOT NULL,
                    expires_at TEXT NOT NULL
                )
            """)

    def _acquire_lock(self, lock_name: str, ttl_seconds: int = 300) -> bool:
        """Atomically claim a durable lease in SQLite using BEGIN IMMEDIATE."""
        now = datetime.now(timezone.utc)
        now_iso = now.isoformat()
        expires_iso = (now + timedelta(seconds=ttl_seconds)).isoformat()
        conn = db_connect(self.store.path, timeout=15, isolation_level=None)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT owner_id, expires_at FROM scheduler_locks WHERE lock_name = ?",
                (lock_name,),
            ).fetchone()
            if row is None or row["expires_at"] <= now_iso:
                conn.execute("DELETE FROM scheduler_locks WHERE expires_at <= ?", (now_iso,))  # past days and hours
                conn.execute(
                    """
                    INSERT INTO scheduler_locks (lock_name, owner_id, expires_at)
                    VALUES (?, ?, ?)
                    ON CONFLICT(lock_name) DO UPDATE SET
                        owner_id = excluded.owner_id,
                        expires_at = excluded.expires_at
                    """,
                    (lock_name, self.owner_id, expires_iso),
                )
                conn.execute("COMMIT")
                return True
            conn.execute("ROLLBACK")
            return False
        except sqlite3.OperationalError as exc:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            logger.warning("Failed to acquire scheduler lock %s: %s", lock_name, exc)
            return False
        finally:
            conn.close()

    def _renew_lock(self, lock_name: str) -> None:
        expires_iso = (datetime.now(timezone.utc) + timedelta(seconds=LEASE_SECONDS)).isoformat()
        try:
            with db_connect(self.store.path, timeout=15) as conn:
                conn.execute("UPDATE scheduler_locks SET expires_at = ? WHERE lock_name = ? AND owner_id = ?",
                             (expires_iso, lock_name, self.owner_id))
        except sqlite3.Error as exc:
            logger.warning("Failed to renew scheduler lock %s: %s", lock_name, exc)

    def _release_lock(self, lock_name: str) -> None:
        """Release a lease if still held by this worker."""
        try:
            with db_connect(self.store.path, timeout=15) as conn:
                conn.execute(
                    "DELETE FROM scheduler_locks WHERE lock_name = ? AND owner_id = ?",
                    (lock_name, self.owner_id),
                )
        except sqlite3.Error as exc:
            logger.warning("Failed to release scheduler lock %s: %s", lock_name, exc)

    async def start(self) -> None:
        if self.is_running:
            return
        self._running = True
        self._task = asyncio.create_task(self._loop())
        logger.info("Dristik Autonomous Scheduler started (check interval: %ds).", self.interval)

    async def stop(self) -> None:
        self._running = False
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        background = [t for t in self._background.values() if not t.done()]
        for t in background:
            t.cancel()  # releases its lock, so another worker can take the job over
        await asyncio.gather(*background, return_exceptions=True)
        logger.info("Dristik Autonomous Scheduler stopped.")

    @property
    def is_running(self) -> bool:
        # The flag alone would stay true after the loop task has died, and start() could then never revive it.
        return self._running and self._task is not None and not self._task.done()

    def status(self) -> Dict[str, Any]:
        return {
            "running": self.is_running,
            "interval_seconds": self.interval,
            "total_jobs_executed": self.total_jobs_executed,
            "last_run_at": self.last_run_at,
            "last_serp_day": self._last_serp_day,
            "last_weekly_week": self._last_weekly_week,
            "last_monthly_month": self._last_monthly_month,
        }

    async def _loop(self) -> None:
        while self._running:
            try:
                await self.tick()
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.error("Error in scheduler tick: %s", exc, exc_info=True)

            try:
                await asyncio.sleep(self.interval)
            except asyncio.CancelledError:
                break

    async def tick(self) -> Dict[str, Any]:
        now = datetime.now(timezone.utc)
        today_str = now.date().isoformat()
        hour_str = now.strftime("%Y-%m-%dT%H")
        week_str = f"{now.year}-W{now.isocalendar()[1]}"
        month_str = f"{now.year}-{now.month:02d}"
        self.last_run_at = now.isoformat()
        try:  # shared heartbeats: the capability status page reads these from any API server
            from app.data_platform.capability_status import safe_beat
            from app.workers.queue import task_queue

            await asyncio.to_thread(safe_beat, "scheduler")
            if task_queue.is_running:
                await asyncio.to_thread(safe_beat, "worker", "in-process")
        except Exception as exc:
            logger.debug("Heartbeat failed: %s", exc)

        if not self._acquire_lock("scheduler_tick", ttl_seconds=LEASE_SECONDS):
            return {
                "timestamp": self.last_run_at,
                "tasks_executed": [],
                "skipped": "lock_held",
            }

        try:
            async with self._lease_kept("scheduler_tick"):
                return await self._run_tick(now, today_str, hour_str, week_str, month_str)
        finally:
            self._release_lock("scheduler_tick")

    @staticmethod
    def _background_jobs(now: datetime) -> List[Tuple[str, str, Callable[[], Awaitable[Any]]]]:
        """(name, period key, job). A job runs once per period; imports are lazy so one broken module stops one job."""
        minute, hour, day = now.strftime("%Y-%m-%dT%H:%M"), now.strftime("%Y-%m-%dT%H"), now.strftime("%Y-%m-%d")

        async def ai_visibility() -> None:  # due tracked prompts on each engine (projects that enabled it)
            from app.ai_visibility.runner import run_all_due
            await run_all_due()

        async def geo_schedules() -> None:  # due geo_monitoring_schedules as monitoring-mode GEO audits
            from app.geo.schedule_runner import run_all_due
            await run_all_due()

        async def ai_shopping() -> None:  # automatic catalogue syncs and due shopping-question runs
            from app.shopping.catalog import sync_all_due
            from app.shopping.monitor import run_all_due
            await sync_all_due()
            await run_all_due()

        async def agent_pages() -> None:  # recompile (and publish when allowed) the pages that changed
            from app.agent_pages.service import check_all_due
            await check_all_due()

        async def workflows_tick() -> None:  # schedules, trigger events, approvals, retries, runs whose worker died
            from app.workflows.service import tick
            await tick()

        async def geo_studio_tick() -> None:  # scheduled publications, outreach follow-up drafts, re-verification
            from app.geo_studio.tick import tick
            await tick()

        async def agency_pitch_tick() -> None:  # expire pitches, purge after retention, settle and close jobs
            from app.agency_pitch.service import tick
            await tick()

        async def integrations_tick() -> None:  # syncs, token refresh, alerts, Slack deliveries, scheduled reports
            from app.enterprise_integrations.scheduler import tick
            await tick()

        async def data_health_tick() -> None:  # daily data-health re-check (run_due skips <24h)
            from app.data_platform.integrity import run_due
            await asyncio.to_thread(run_due)

        async def custom_reports_tick() -> None:  # due daily/weekly/monthly custom reports
            from app.reports.custom_reports import dispatch_due_schedules
            await asyncio.to_thread(dispatch_due_schedules)

        async def deep_recrawl() -> None:  # weekly incremental re-crawl of every site with a deep crawl
            from app.api.routes.audits.deep_crawls import scheduled_recrawl
            await scheduled_recrawl()

        async def readiness_regrade() -> None:  # weekly live re-grade and citation model retraining
            from app.readiness.service import scheduled_regrade
            await scheduled_regrade()

        async def ai_files_validation() -> None:  # re-validate deployed robots.txt / llms.txt files
            from app.ai_files.service import validate_all_due
            await validate_all_due()

        async def crawler_telemetry() -> None:  # CloudFront logs from S3, alerts, retention
            from app.crawler_telemetry.maintenance import run_hourly
            await run_hourly()

        return [(job.__name__, period, job) for period, job in (
            (hour, ai_visibility), (hour, geo_schedules), (hour, ai_shopping), (hour, agent_pages),
            (minute, workflows_tick), (minute, geo_studio_tick), (minute, agency_pitch_tick), (minute, integrations_tick),
            (hour, data_health_tick), (hour, custom_reports_tick), (day, deep_recrawl), (day, readiness_regrade),
            (hour, ai_files_validation), (hour, crawler_telemetry))]

    def _start_background(self, name: str, period: str, run: Callable[[], Awaitable[Any]]) -> bool:
        """Start ``run`` unless this period is done or it is still running, here or on another worker."""
        task = self._background.get(name)
        if self._background_done.get(name) == period or (task is not None and not task.done()):
            return False
        lock = f"running:{name}"
        if not self._acquire_lock(lock, ttl_seconds=LEASE_SECONDS):
            return False  # another worker is on it; look again on the next tick in case that worker dies

        async def _guarded() -> None:
            try:
                async with self._lease_kept(lock):
                    await run()
            except Exception as exc:
                logger.warning("Scheduled job %s failed: %s", name, exc, exc_info=True)
            finally:
                self._release_lock(lock)
            self._background_done[name] = period

        self._background[name] = asyncio.create_task(_guarded())
        return True

    @asynccontextmanager
    async def _lease_kept(self, lock_name: str) -> AsyncIterator[None]:
        """Keep renewing a held lock, so work that outlasts its lease is not started again by another worker."""
        async def _renew() -> None:
            while True:
                await asyncio.sleep(LEASE_SECONDS / 3)
                await asyncio.to_thread(self._renew_lock, lock_name)

        renewer = asyncio.create_task(_renew())
        try:
            yield
        finally:
            renewer.cancel()

    async def _run_tick(
        self,
        now: datetime,
        today_str: str,
        hour_str: str,
        week_str: str,
        month_str: str,
    ) -> Dict[str, Any]:
        executed: List[str] = []

        # 1. Run due external jobs from external_jobs queue (rate-limit retries, scheduled syncs)
        try:
            due_outcomes = await asyncio.to_thread(self.service.run_due_jobs, limit=10)
            if due_outcomes:
                self.total_jobs_executed += len(due_outcomes)
                executed.append(f"due_external_jobs_{len(due_outcomes)}")
        except Exception as exc:
            logger.warning("Failed processing due external jobs: %s", exc)

        # 1b. Run due T+1d/T+14d/T+30d/T+60d post-deployment outcome attribution jobs
        try:
            from app.monitoring.outcome_scheduler import outcome_scheduler
            due_attr = outcome_scheduler.list_due_jobs(now=now, limit=10)
            for attr_job in due_attr:
                try:
                    await outcome_scheduler.evaluate_job(attr_job["job_id"])
                except Exception as exc:  # the oldest job is always first: it must not block the ones after it
                    logger.warning("Outcome job %s failed: %s", attr_job["job_id"], exc, exc_info=True)
                    outcome_scheduler.record_error(attr_job, exc)
            if due_attr:
                self.total_jobs_executed += len(due_attr)
                executed.append(f"outcome_attribution_jobs_{len(due_attr)}")
        except Exception as exc:
            logger.warning("Failed processing due outcome attribution jobs: %s", exc)

        # 1b2. Release provider reservations left HELD by a crashed request
        try:
            from app.connectors.gateway import expire_stale

            released = await asyncio.to_thread(expire_stale)
            if released:
                executed.append(f"expired_reservations_{released}")
        except Exception as exc:
            logger.warning("Reservation expiry failed: %s", exc)

        # 1b3. Position tracking: due SERP checks (budget-bounded; stops per project when blocked)
        if getattr(self, "_last_rank_hour", None) != hour_str and self._acquire_lock(f"hourly:rank:{hour_str}", ttl_seconds=3600):
            try:
                from app.research.rank_tracking import run_all_due as run_rank_checks

                ranked = await asyncio.to_thread(run_rank_checks)
                self._last_rank_hour = hour_str
                if ranked:
                    executed.append(f"rank_checks_{ranked}")
            except Exception as exc:
                self._release_lock(f"hourly:rank:{hour_str}")
                logger.warning("Rank tracking run failed: %s", exc)
            try:  # ranking update emails go out after the checks, once per tracking window
                from app.research.rank_digest import send_all_due as send_rank_digests

                emailed = await asyncio.to_thread(send_rank_digests)
                if emailed:
                    executed.append(f"rank_digests_{emailed}")
            except Exception as exc:
                logger.warning("Ranking update emails failed: %s", exc)

        # 1b4. Dristik's own backlink verification (daily; visits known linking pages, no provider spend)
        if getattr(self, "_last_link_verify_day", None) != today_str and self._acquire_lock(f"daily:link_verify:{today_str}", ttl_seconds=86400):
            try:
                from app.research.link_verifier import verify_all_projects

                verified = await asyncio.to_thread(verify_all_projects)
                self._last_link_verify_day = today_str
                if verified:
                    executed.append(f"link_verifications_{verified}")
            except Exception as exc:
                self._release_lock(f"daily:link_verify:{today_str}")
                logger.warning("Link verification run failed: %s", exc)

        # Longer jobs run beside the tick, one worker at a time per job (see _start_background). Each job selects
        # its own due work, so running it again after a restart is safe.
        started = {name: self._start_background(name, period, run) for name, period, run in self._background_jobs(now)}
        executed.extend(f"{name}_started" for name, ok in started.items() if ok)

        # 1c. Project monitoring alerts (hourly; local observations only, no provider calls)
        if getattr(self, "_last_monitor_hour", None) != hour_str and self._acquire_lock(f"hourly:monitor:{hour_str}", ttl_seconds=3600):
            try:
                from app.workspace.monitoring import run_all_due

                evaluated = await asyncio.to_thread(run_all_due)
                self._last_monitor_hour = hour_str
                if evaluated:
                    executed.append(f"project_monitoring_{evaluated}")
            except Exception as exc:
                self._release_lock(f"hourly:monitor:{hour_str}")
                logger.warning("Project monitoring failed: %s", exc)

        # 2. Daily SERP Sync (runs once per UTC day)
        if self._last_serp_day != today_str and self._acquire_lock(f"daily:serp_sync:{today_str}", ttl_seconds=86400):
            try:
                synced = await self._run_daily_serp_sync()
                self._last_serp_day = today_str
                self.total_jobs_executed += synced
                executed.append(f"daily_serp_sync_{synced}_keywords")
                logger.info("Completed daily SERP sync: %d keywords processed.", synced)
            except Exception as exc:
                self._release_lock(f"daily:serp_sync:{today_str}")
                logger.error("Daily SERP sync failed: %s", exc, exc_info=True)

        # 3. Weekly Sync (on Sundays or first check of week)
        if now.weekday() == 6 and self._last_weekly_week != week_str and self._acquire_lock(f"weekly:sync:{week_str}", ttl_seconds=7 * 86400):
            try:
                await self._run_weekly_sync()
                self._last_weekly_week = week_str
                executed.append("weekly_sync")
            except Exception as exc:
                self._release_lock(f"weekly:sync:{week_str}")
                logger.error("Weekly sync failed: %s", exc, exc_info=True)

        # 5. Subscription-plan eligible monthly website intelligence. The ledger makes
        # this safe to check on every tick and supports catch-up after a restart.
        try:
            from app.continuous_intelligence import process_due_monthly_runs
            monthly_result = await process_due_monthly_runs()
            if monthly_result.get("runs_started"):
                executed.append(f"continuous_intelligence_monthly_{monthly_result['runs_started']}")
                self.total_jobs_executed += monthly_result["runs_started"]
        except Exception as exc:
            logger.error("Continuous intelligence monthly processing failed: %s", exc, exc_info=True)

        # 4. Monthly Backlink Sync (1st day of month)
        if now.day == 1 and self._last_monthly_month != month_str and self._acquire_lock(f"monthly:sync:{month_str}", ttl_seconds=31 * 86400):
            try:
                await self._run_monthly_sync()
                self._last_monthly_month = month_str
                executed.append("monthly_sync")
            except Exception as exc:
                self._release_lock(f"monthly:sync:{month_str}")
                logger.error("Monthly sync failed: %s", exc, exc_info=True)

        return {
            "timestamp": self.last_run_at,
            "tasks_executed": executed,
        }

    async def _run_daily_serp_sync(self) -> int:
        """Fold any legacy-tracker keywords into Position Tracking (one tracker, no double SERP spend).

        Position checks themselves run hourly in ``rank_tracking.run_all_due``; this no longer calls a
        provider. Returns the number of keywords migrated.
        """
        from app.research.rank_merge import merge_all

        result = await asyncio.to_thread(merge_all)
        if result.get("unmapped"):
            logger.warning("Rank tracker merge: %d legacy keyword(s) match no project domain and were left as-is.",
                           result["unmapped"])
        return int(result.get("migrated", 0))

    async def _run_weekly_sync(self) -> None:
        """Enqueues GSC and GA4 first-party analytics sync for all connected projects."""
        await asyncio.to_thread(self._enqueue_connected, {
            "google_search_console": "sync_gsc_data", "google_analytics_4": "sync_ga4_data"})

    async def _run_monthly_sync(self) -> None:
        """Enqueues a backlink refresh from each backlink provider the customer connected with their own account."""
        from app.connectors.authority.registry import JOB_PROVIDERS

        await asyncio.to_thread(self._enqueue_connected, dict.fromkeys(JOB_PROVIDERS["sync_backlinks"], "sync_backlinks"))

    def _enqueue_connected(self, job_by_provider: Dict[str, str]) -> None:
        with self.store._connect() as conn:
            connections = conn.execute(
                "SELECT project_id, domain, provider FROM external_connections "
                "WHERE status='CONNECTED' AND credential_source='account'"
            ).fetchall()
        for c in connections:
            job = job_by_provider.get(c["provider"])
            if job and c["domain"]:
                self.service.enqueue(c["project_id"], c["domain"], [job], automatic=True, provider=c["provider"])


scheduler = DristikScheduler()
