"""Interrupted audits must leave the queue and be recoverable after a restart."""
import asyncio
import inspect
import os
import sqlite3
import tempfile
from datetime import datetime, timezone

import pytest

from app.db.repository import AuditRepository, recovery_sort_key
from app.domain.enums import AnalysisStage
from app.domain.models import AnalysisRun
from app.identity.store import IdentityStore
from app.orchestration.orchestrator import orchestrator


def _run(analysis_id: str, status: AnalysisStage, created_at: str | None = None) -> AnalysisRun:
    now = created_at or datetime.now(timezone.utc).isoformat()
    return AnalysisRun(
        analysis_id=analysis_id,
        org_id="org_recovery_test",
        website_url="https://truediamond.in",
        status=status,
        progress_percentage=0,
        current_step="Analysis Queued",
        created_at=now,
        updated_at=now,
    )


def test_incomplete_runs_exclude_finished_audits(monkeypatch):
    mirrored = []
    monkeypatch.setattr(
        "app.db.repository._mirror_identity_status",
        lambda *args, **kwargs: mirrored.append(args),
    )
    with tempfile.TemporaryDirectory() as tmp:
        repo = AuditRepository(db_path=os.path.join(tmp, "audits.db"))
        repo.save_run(_run("run_queued", AnalysisStage.QUEUED))
        repo.save_run(_run("run_live", AnalysisStage.SPECIALIST_EXECUTION))
        repo.save_run(_run("run_done", AnalysisStage.COMPLETED))
        repo.save_run(_run("run_failed", AnalysisStage.FAILED))
        repo.save_run(_run("run_paused", AnalysisStage.PAUSED))

        incomplete = {row["analysis_id"] for row in repo.list_incomplete_runs()}

    assert incomplete == {"run_queued", "run_live"}
    assert any(call[1] == "completed" for call in mirrored)


def test_progress_update_keeps_the_stored_report(monkeypatch):
    monkeypatch.setattr("app.db.repository._mirror_identity_status", lambda *args, **kwargs: None)
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "audits.db")
        repo = AuditRepository(db_path=path)
        repo.save_run(_run("run_keep", AnalysisStage.QUEUED))
        with sqlite3.connect(path) as conn:
            conn.execute(
                "UPDATE audits SET raw_report_json = ? WHERE analysis_id = ?",
                ('{"report":"kept"}', "run_keep"),
            )
            conn.commit()

        repo.update_run_progress(
            analysis_id="run_keep",
            status="ingesting",
            progress=10,
            stage="Resuming analysis",
            max_pages=5,
        )
        stored = repo.get_run("run_keep")

    assert stored["status"] == "ingesting"
    assert stored["progress"] == 10
    assert stored["stage"] == "Resuming analysis"
    assert stored["max_pages"] == 5
    assert stored["raw_report_json"] == '{"report":"kept"}'


def test_recovery_order_prefers_the_newest_audit():
    older = recovery_sort_key("2026-11-13T19:23:52", 3)
    newer_with_no_checkpoint = recovery_sort_key("2026-11-14T03:51:00", 0)
    assert newer_with_no_checkpoint > older


def test_identity_status_update_does_not_shrink_page_count():
    with tempfile.TemporaryDirectory() as tmp:
        store = IdentityStore(os.path.join(tmp, "identity.db"))
        store.record_audit(
            analysis_id="run_pages",
            org_id="org_recovery_test",
            user_id="usr_test",
            website_url="https://truediamond.in",
            status="queued",
            page_count=5,
        )
        store.update_audit_status("run_pages", "ingesting", None)
        store.update_audit_status("run_missing", "ingesting", None)
        row = store._one("SELECT status, page_count, overall_score FROM audits WHERE analysis_id = ?", ("run_pages",))
        missing = store._one("SELECT analysis_id FROM audits WHERE analysis_id = ?", ("run_missing",))
        page_count = store.audit_page_count("run_pages")
        store.close()

    assert row["status"] == "ingesting"
    assert row["page_count"] == 5
    assert page_count == 5
    assert row["overall_score"] is None
    assert missing is None


def test_identity_delete_audit_removes_the_mirror_row():
    with tempfile.TemporaryDirectory() as tmp:
        store = IdentityStore(os.path.join(tmp, "identity.db"))
        store.record_audit(
            analysis_id="run_gone",
            org_id="org_recovery_test",
            user_id="usr_test",
            website_url="https://truediamond.in",
            status="queued",
            page_count=5,
        )
        store.delete_audit("run_gone")
        gone = store._one("SELECT analysis_id FROM audits WHERE analysis_id = ?", ("run_gone",))
        store.close()
    assert gone is None


def test_live_pipeline_does_not_render_pdfs_by_default():
    sig = inspect.signature(orchestrator._record_progressive_subphase)
    assert sig.parameters["generate_pdf_now"].default is False
    sig_phase = inspect.signature(orchestrator._consolidate_progressive_phase)
    assert sig_phase.parameters["generate_pdf_now"].default is False


@pytest.mark.asyncio
async def test_recovery_resumes_only_the_newest_incomplete(monkeypatch):
    resumed = []

    async def fake_resume(analysis_id):
        resumed.append(analysis_id)

        async def done():
            return None

        orchestrator._audit_tasks[analysis_id] = asyncio.create_task(done())
        return True

    monkeypatch.setattr("app.db.repository._mirror_identity_status", lambda *args, **kwargs: None)
    with tempfile.TemporaryDirectory() as tmp:
        repo = AuditRepository(db_path=os.path.join(tmp, "audits.db"))
        previous_repo = orchestrator.repository
        previous_tasks = orchestrator._audit_tasks
        previous_epoch = orchestrator._recovery_epoch
        orchestrator.repository = repo
        orchestrator._audit_tasks = {}
        monkeypatch.setattr(orchestrator, "resume_analysis_pipeline", fake_resume)
        try:
            repo.save_run(_run("run_old", AnalysisStage.QUEUED, "2026-11-13T19:00:00"))
            repo.save_run(_run("run_new", AnalysisStage.INGESTING, "2026-11-14T03:51:00"))
            started = await orchestrator.recover_incomplete_audits()
            assert started == 1
            assert resumed == ["run_new"]
            assert repo.get_run("run_old")["status"] == "stopped"
            assert repo.get_run("run_new")["status"] == "ingesting"
        finally:
            orchestrator.repository = previous_repo
            orchestrator._audit_tasks = previous_tasks
            orchestrator._recovery_epoch = previous_epoch


@pytest.mark.asyncio
async def test_launch_starts_immediately_and_stops_older_tasks(monkeypatch):
    monkeypatch.setattr("app.db.repository._mirror_identity_status", lambda *args, **kwargs: None)

    async def fake_pipeline(*args, **kwargs):
        return None

    with tempfile.TemporaryDirectory() as tmp:
        repo = AuditRepository(db_path=os.path.join(tmp, "audits.db"))
        previous_repo = orchestrator.repository
        previous_tasks = orchestrator._audit_tasks
        previous_runs = dict(orchestrator.runs)
        previous_epoch = orchestrator._recovery_epoch
        orchestrator.repository = repo
        orchestrator._audit_tasks = {}
        monkeypatch.setattr(orchestrator, "execute_analysis_pipeline", fake_pipeline)
        try:
            old = _run("run_old_live", AnalysisStage.INGESTING, "2026-11-13T19:00:00")
            new = _run("run_fresh", AnalysisStage.QUEUED, "2026-11-14T03:52:00")
            repo.save_run(old)
            repo.save_run(new)
            orchestrator.runs["run_old_live"] = old
            orchestrator.runs["run_fresh"] = new
            launched = orchestrator.launch_analysis_pipeline(
                "run_fresh",
                "https://truediamond.in",
                max_pages=5,
            )
            task = orchestrator._audit_tasks.get("run_fresh")
            if task is not None:
                await asyncio.wait_for(task, timeout=2)
            assert launched.status == AnalysisStage.INGESTING
            assert repo.get_run("run_fresh")["status"] == "ingesting"
            assert repo.get_run("run_old_live")["status"] == "stopped"
        finally:
            orchestrator.repository = previous_repo
            orchestrator._audit_tasks = previous_tasks
            orchestrator.runs = previous_runs
            orchestrator._recovery_epoch = previous_epoch
