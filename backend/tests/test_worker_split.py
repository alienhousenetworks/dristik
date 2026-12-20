"""API servers can run without background workers; workers run as their own process."""
from __future__ import annotations

import asyncio

from starlette.testclient import TestClient

from app.main import app
from app.workers import run as worker_run
from app.workers.queue import task_queue
from app.workers.scheduler import scheduler


def test_api_only_server_does_not_run_jobs_and_reports_ready(monkeypatch):
    monkeypatch.setenv("RUN_BACKGROUND_WORKERS", "false")
    with TestClient(app) as client:
        assert task_queue.is_running is False
        assert scheduler._running is False
        body = client.get("/health/ready").json()
    assert body["checks"]["worker_queue"] == {"ok": True, "mode": "external"}
    assert body["checks"]["scheduler"] == {"ok": True, "mode": "external"}


def test_default_server_still_runs_workers(monkeypatch):
    monkeypatch.delenv("RUN_BACKGROUND_WORKERS", raising=False)
    with TestClient(app) as client:
        assert task_queue.is_running is True
        assert client.get("/health/ready").json()["checks"]["worker_queue"]["ok"] is True
    assert task_queue.is_running is False  # stopped on shutdown


def test_worker_process_starts_and_stops_the_queue_and_scheduler():
    async def scenario():
        await worker_run.start_background_workers()
        running = (task_queue.is_running, scheduler._running)
        await worker_run.stop_background_workers()
        return running, (task_queue.is_running, scheduler._running)

    assert asyncio.run(scenario()) == ((True, True), (False, False))


def test_worker_healthcheck_reads_the_heartbeat(tmp_path, monkeypatch):
    monkeypatch.setattr(worker_run, "HEARTBEAT_FILE", str(tmp_path / "hb"))
    assert worker_run.heartbeat_is_fresh() is False
    worker_run._beat()
    assert worker_run.heartbeat_is_fresh() is True
