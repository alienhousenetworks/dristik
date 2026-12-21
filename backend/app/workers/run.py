"""Background worker process: durable job queue + autonomous scheduler, without the HTTP API.

Run one or more of these next to API servers started with ``RUN_BACKGROUND_WORKERS=false``:

    python -m app.workers.run

Several workers may run at once against PostgreSQL: jobs are claimed with ``FOR UPDATE SKIP LOCKED``
and each schedule runs under a database lease, so a job or a schedule is executed once. Live audit
progress reaches users' browsers through the Redis event bridge when ``REDIS_URL`` is set.

The process stops cleanly on SIGTERM/SIGINT: it stops claiming jobs, lets the scheduler finish its
current tick, and releases database connections.
"""
from __future__ import annotations

import asyncio
import logging
import os
import signal
import time
from pathlib import Path

logger = logging.getLogger("dristik.workers.run")

HEARTBEAT_FILE = os.getenv("WORKER_HEARTBEAT_FILE", "/tmp/dristik-worker.heartbeat")


async def start_background_workers() -> None:
    """Register job handlers, start the durable queue and the scheduler (also used by the API)."""
    import app.workers.audit_tasks  # noqa: F401  (registers job handlers)
    import app.workers.crawl_tasks  # noqa: F401
    import app.workers.report_tasks  # noqa: F401
    from app.workers.audit_status import reconcile_finished_audits
    from app.workers.queue import task_queue
    from app.workers.scheduler import scheduler

    await task_queue.start()
    reconcile_finished_audits(force=True)
    await scheduler.start()


async def stop_background_workers() -> None:
    from app.workers.queue import task_queue
    from app.workers.scheduler import scheduler

    for name, stop in (("scheduler", scheduler.stop), ("job queue", task_queue.stop)):
        try:
            await stop()
        except Exception as exc:
            logger.warning("Stopping the %s failed: %s", name, exc)


def _beat() -> None:
    try:
        Path(HEARTBEAT_FILE).write_text(str(int(time.time())))
    except OSError:
        pass


async def _main() -> None:
    from app.core.config import settings, validate_production_configuration
    from app.identity.store import get_store

    validate_production_configuration(settings)
    get_store().seed_system()
    await start_background_workers()
    logger.info("Dristik worker started (pid=%s).", os.getpid())

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:  # pragma: no cover - Windows
            pass
    from app.workers.queue import task_queue

    while not stop.is_set():
        if task_queue.is_running:
            _beat()  # the container health check reads this file
            from app.data_platform.capability_status import safe_beat

            await asyncio.to_thread(safe_beat, "worker", "worker service")
        try:
            await asyncio.wait_for(stop.wait(), timeout=15)
        except asyncio.TimeoutError:
            pass

    logger.info("Dristik worker stopping.")
    await stop_background_workers()
    try:
        from app.db.compat import close_pools

        close_pools()
    except Exception:
        pass


def heartbeat_is_fresh(max_age_seconds: int = 90) -> bool:
    try:
        return time.time() - int(Path(HEARTBEAT_FILE).read_text().strip()) <= max_age_seconds
    except (OSError, ValueError):
        return False


if __name__ == "__main__":
    import sys

    if sys.argv[1:] == ["--healthcheck"]:
        sys.exit(0 if heartbeat_is_fresh() else 1)
    from app.logging_config import setup_logging

    setup_logging()
    asyncio.run(_main())
