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
from typing import Any, Dict, List, Optional

from app.connectors.authority.service import ExternalAuthorityService
from app.connectors.authority.store import ExternalStore
from app.intelligence.serp_tracker import serp_tracking_engine

logger = logging.getLogger("dristik.scheduler")


class DristikScheduler:
    def __init__(self, check_interval_seconds: int = 60):
        self.interval = check_interval_seconds
        self._running = False
        self._task: Optional[asyncio.Task] = None
        self._last_serp_day: Optional[str] = None
        self._last_weekly_week: Optional[str] = None
        self._last_monthly_month: Optional[str] = None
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
        if self._running:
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
        logger.info("Dristik Autonomous Scheduler stopped.")

    @property
    def is_running(self) -> bool:
        return self._running

    def status(self) -> Dict[str, Any]:
        return {
            "running": self._running,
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

        if not self._acquire_lock("scheduler_tick", ttl_seconds=max(self.interval * 2, 120)):
            return {
                "timestamp": self.last_run_at,
                "tasks_executed": [],
                "skipped": "lock_held",
            }

        try:
            return await self._run_tick(now, today_str, hour_str, week_str, month_str)
        finally:
            self._release_lock("scheduler_tick")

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
            due_outcomes = self.service.run_due_jobs(limit=10)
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
                await outcome_scheduler.evaluate_job(attr_job["job_id"])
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

        # 1b5. AI visibility monitoring: due tracked prompts on each engine (hourly; projects that enabled it)
        if getattr(self, "_last_ai_visibility_hour", None) != now.strftime("%Y-%m-%dT%H"):
            # Runs as a background task: consumer-UI collection can take minutes and must not hold up the loop.
            task = getattr(self, "_ai_visibility_task", None)
            if task is None or task.done():
                try:
                    from app.ai_visibility.runner import run_all_due as run_ai_visibility

                    self._ai_visibility_task = asyncio.create_task(run_ai_visibility())
                    self._last_ai_visibility_hour = now.strftime("%Y-%m-%dT%H")
                    executed.append("ai_visibility_run_started")
                except Exception as exc:
                    logger.warning("AI visibility monitoring run failed to start: %s", exc)

        # 1b5b. Scheduled GEO monitoring: run due geo_monitoring_schedules as monitoring-mode GEO audits (background)
        if getattr(self, "_last_geo_sched_hour", None) != now.strftime("%Y-%m-%dT%H"):
            task = getattr(self, "_geo_sched_task", None)
            if task is None or task.done():
                try:
                    from app.geo.schedule_runner import run_all_due as run_geo_schedules

                    self._geo_sched_task = asyncio.create_task(run_geo_schedules())
                    self._last_geo_sched_hour = now.strftime("%Y-%m-%dT%H")
                    executed.append("geo_schedules_started")
                except Exception as exc:
                    logger.warning("GEO schedule dispatch failed to start: %s", exc)

        # 1b6. AI Shopping: automatic catalogue syncs and due shopping-question runs (hourly check, background)
        if getattr(self, "_last_shopping_hour", None) != now.strftime("%Y-%m-%dT%H"):
            task = getattr(self, "_shopping_task", None)
            if task is None or task.done():
                try:
                    from app.shopping.catalog import sync_all_due as sync_catalogues
                    from app.shopping.monitor import run_all_due as run_shopping

                    async def _shopping() -> None:
                        await sync_catalogues()
                        await run_shopping()

                    self._shopping_task = asyncio.create_task(_shopping())
                    self._last_shopping_hour = now.strftime("%Y-%m-%dT%H")
                    executed.append("ai_shopping_started")
                except Exception as exc:
                    logger.warning("AI shopping jobs failed to start: %s", exc)

        # 1b7. Agent Pages: re-check due pages; recompile (and publish when allowed) the ones that changed
        if getattr(self, "_last_axp_hour", None) != now.strftime("%Y-%m-%dT%H"):
            task = getattr(self, "_axp_task", None)
            if task is None or task.done():
                try:
                    from app.agent_pages.service import check_all_due as check_agent_pages

                    self._axp_task = asyncio.create_task(check_agent_pages())
                    self._last_axp_hour = now.strftime("%Y-%m-%dT%H")
                    executed.append("agent_pages_started")
                except Exception as exc:
                    logger.warning("Agent Page checks failed to start: %s", exc)

        # 1b7c. Workflows: every minute, fire due schedules, detect trigger events, expire approvals and
        # resume queued runs, due retries and runs whose worker died (expired lease). Locked across workers.
        if getattr(self, "_last_wf_minute", None) != now.strftime("%Y-%m-%dT%H:%M"):
            task = getattr(self, "_wf_task", None)
            if task is None or task.done():
                try:
                    from app.workflows.service import tick as workflow_tick

                    self._wf_task = asyncio.create_task(workflow_tick())
                    self._last_wf_minute = now.strftime("%Y-%m-%dT%H:%M")
                    executed.append("workflows_tick_started")
                except Exception as exc:
                    logger.warning("Workflow tick failed to start: %s", exc)

        # 1b7d. GEO Content Studio: every minute, run scheduled publications, draft due outreach follow-ups
        # (they still need approval) and re-verify published outreach placements older than a week.
        if getattr(self, "_last_gs_minute", None) != now.strftime("%Y-%m-%dT%H:%M"):
            task = getattr(self, "_gs_task", None)
            if task is None or task.done():
                try:
                    from app.geo_studio.tick import tick as studio_tick

                    self._gs_task = asyncio.create_task(studio_tick())
                    self._last_gs_minute = now.strftime("%Y-%m-%dT%H:%M")
                    executed.append("geo_studio_tick_started")
                except Exception as exc:
                    logger.warning("GEO studio tick failed to start: %s", exc)

        # 1b7e. Agency pitch workspaces: every minute, expire pitches after seven days (revoking share links),
        # purge pitch data after its retention period, settle finished audit jobs and close stale jobs.
        if getattr(self, "_last_ap_minute", None) != now.strftime("%Y-%m-%dT%H:%M"):
            task = getattr(self, "_ap_task", None)
            if task is None or task.done():
                try:
                    from app.agency_pitch.service import tick as pitch_tick

                    self._ap_task = asyncio.create_task(pitch_tick())
                    self._last_ap_minute = now.strftime("%Y-%m-%dT%H:%M")
                    executed.append("agency_pitch_tick_started")
                except Exception as exc:
                    logger.warning("Agency pitch tick failed to start: %s", exc)

        # 1b7f. Enterprise integrations: due syncs and retries, token refresh, stuck sign-ins, alerts, Slack
        # deliveries, scheduled reports and monday.com workflow sync.
        if getattr(self, "_last_ig_minute", None) != now.strftime("%Y-%m-%dT%H:%M"):
            task = getattr(self, "_ig_task", None)
            if task is None or task.done():
                try:
                    from app.enterprise_integrations.scheduler import tick as ig_tick

                    self._ig_task = asyncio.create_task(ig_tick())
                    self._last_ig_minute = now.strftime("%Y-%m-%dT%H:%M")
                    executed.append("integrations_tick_started")
                except Exception as exc:
                    logger.warning("Integrations tick failed to start: %s", exc)

        # 1b7g. Data platform: daily data-health re-check for organisations that use it (hourly gate; run_due skips <24h)
        if getattr(self, "_last_dp_hour", None) != now.strftime("%Y-%m-%dT%H"):
            task = getattr(self, "_dp_task", None)
            if task is None or task.done():
                try:
                    from app.data_platform.integrity import run_due as dp_run_due

                    self._dp_task = asyncio.create_task(asyncio.to_thread(dp_run_due))
                    self._last_dp_hour = now.strftime("%Y-%m-%dT%H")
                    executed.append("data_health_tick_started")
                except Exception as exc:
                    logger.warning("Data health tick failed to start: %s", exc)

        # 1b7h. Custom scheduled reports: hourly check for daily/weekly/monthly custom reports that are due
        if getattr(self, "_last_cr_hour", None) != now.strftime("%Y-%m-%dT%H"):
            task = getattr(self, "_cr_task", None)
            if task is None or task.done():
                try:
                    from app.reports.custom_reports import dispatch_due_schedules

                    self._cr_task = asyncio.create_task(asyncio.to_thread(dispatch_due_schedules))
                    self._last_cr_hour = now.strftime("%Y-%m-%dT%H")
                    executed.append("custom_reports_tick_started")
                except Exception as exc:
                    logger.warning("Custom reports tick failed to start: %s", exc)

        # 1b7c. Whole-site index: weekly incremental re-crawl of every site with a deep crawl
        if getattr(self, "_last_dc_day", None) != now.strftime("%Y-%m-%d"):
            task = getattr(self, "_dc_task", None)
            if task is None or task.done():
                try:
                    from app.api.routes.audits.deep_crawls import scheduled_recrawl

                    self._dc_task = asyncio.create_task(scheduled_recrawl())
                    self._last_dc_day = now.strftime("%Y-%m-%d")
                    executed.append("deep_recrawl_started")
                except Exception as exc:
                    logger.warning("Deep re-crawl failed to start: %s", exc)

        # 1b7b. AI readiness: weekly live re-grade of graded pages and citation model retraining
        if getattr(self, "_last_rd_day", None) != now.strftime("%Y-%m-%d"):
            task = getattr(self, "_rd_task", None)
            if task is None or task.done():
                try:
                    from app.readiness.service import scheduled_regrade

                    self._rd_task = asyncio.create_task(scheduled_regrade())
                    self._last_rd_day = now.strftime("%Y-%m-%d")
                    executed.append("readiness_regrade_started")
                except Exception as exc:
                    logger.warning("Readiness re-grade failed to start: %s", exc)

        # 1b7a. AI files manager: re-validate deployed robots.txt / llms.txt files that are due
        if getattr(self, "_last_aif_hour", None) != now.strftime("%Y-%m-%dT%H"):
            task = getattr(self, "_aif_task", None)
            if task is None or task.done():
                try:
                    from app.ai_files.service import validate_all_due as validate_ai_files

                    self._aif_task = asyncio.create_task(validate_ai_files())
                    self._last_aif_hour = now.strftime("%Y-%m-%dT%H")
                    executed.append("ai_files_validation_started")
                except Exception as exc:
                    logger.warning("AI files validation failed to start: %s", exc)

        # 1b8. AI crawler telemetry: pull CloudFront logs from S3, evaluate alerts, apply retention
        if getattr(self, "_last_ct_hour", None) != now.strftime("%Y-%m-%dT%H"):
            task = getattr(self, "_ct_task", None)
            if task is None or task.done():
                try:
                    from app.crawler_telemetry.maintenance import run_hourly as crawler_telemetry_hourly

                    self._ct_task = asyncio.create_task(crawler_telemetry_hourly())
                    self._last_ct_hour = now.strftime("%Y-%m-%dT%H")
                    executed.append("crawler_telemetry_started")
                except Exception as exc:
                    logger.warning("Crawler telemetry jobs failed to start: %s", exc)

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
        """Runs SERP tracking for all projects with active tracked keywords."""
        with self.store._connect() as conn:
            projects = conn.execute(
                "SELECT DISTINCT project_id, domain FROM project_keywords WHERE is_active=1"
            ).fetchall()

        total_synced = 0
        for p in projects:
            p_id = p["project_id"]
            p_domain = p["domain"]
            res = serp_tracking_engine.sync_keyword_serp(
                project_id=p_id,
                domain=p_domain,
            )
            total_synced += res.get("synced_count", 0)
        return total_synced

    async def _run_weekly_sync(self) -> None:
        """Enqueues GSC and GA4 first-party analytics sync for all connected projects."""
        with self.store._connect() as conn:
            connections = conn.execute(
                "SELECT project_id, domain, provider FROM external_connections WHERE status='CONNECTED'"
            ).fetchall()

        for c in connections:
            prov = c["provider"]
            if prov == "google_search_console":
                self.service.enqueue_sync(c["project_id"], c["domain"], ["sync_gsc_data"])
            elif prov == "google_analytics_4":
                self.service.enqueue_sync(c["project_id"], c["domain"], ["sync_ga4_data"])

    async def _run_monthly_sync(self) -> None:
        """Enqueues backlink sync for active domains."""
        with self.store._connect() as conn:
            domains = conn.execute(
                "SELECT DISTINCT project_id, domain FROM external_connections"
            ).fetchall()

        for d in domains:
            self.service.enqueue_sync(d["project_id"], d["domain"], ["sync_backlinks"])


scheduler = DristikScheduler()
