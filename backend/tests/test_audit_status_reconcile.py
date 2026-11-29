"""Finished worker jobs must leave the audit row completed or failed."""
import os
import sqlite3
import tempfile
from datetime import datetime, timezone

from app.db.repository import AuditRepository
from app.domain.enums import AnalysisStage
from app.domain.models import AnalysisRun
from app.workers.audit_status import decide_terminal_status


def _run(analysis_id: str) -> AnalysisRun:
    now = datetime.now(timezone.utc).isoformat()
    return AnalysisRun(
        analysis_id=analysis_id,
        org_id="org_status_test",
        website_url="https://perforacare.com",
        status=AnalysisStage.QUEUED,
        progress_percentage=0,
        current_step="Analysis Queued",
        created_at=now,
        updated_at=now,
    )


def _jobs(db_path: str) -> None:
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """CREATE TABLE IF NOT EXISTS background_jobs (
                job_id TEXT PRIMARY KEY,
                job_type TEXT NOT NULL,
                org_id TEXT NOT NULL DEFAULT '',
                analysis_id TEXT,
                payload_json TEXT NOT NULL DEFAULT '{}',
                status TEXT NOT NULL,
                attempts INTEGER NOT NULL DEFAULT 0,
                max_attempts INTEGER NOT NULL DEFAULT 3,
                last_error TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )"""
        )
        conn.commit()


def test_decide_completed_when_a_finished_job_saved_a_result():
    decision = decide_terminal_status(
        audit_status="queued",
        job_status="completed",
        job_error=None,
        has_report=True,
        has_score=False,
        checkpoint_stage=None,
        stage="Analysis Queued",
        progress=0,
    )
    assert decision is not None
    assert decision["status"] == "completed"
    assert decision["progress"] == 100
    assert decision["stage"] == "Completed"


def test_decide_failed_when_a_finished_job_saved_nothing():
    decision = decide_terminal_status(
        audit_status="queued",
        job_status="completed",
        job_error=None,
        has_report=False,
        has_score=False,
        checkpoint_stage=None,
        stage="Analysis Queued",
        progress=0,
    )
    assert decision is not None
    assert decision["status"] == "failed"
    assert "without saving a report" in decision["error"]


def test_decide_leaves_a_live_job_queued():
    assert decide_terminal_status(
        audit_status="ingesting",
        job_status="running",
        job_error=None,
        has_report=False,
        has_score=False,
        checkpoint_stage=None,
        stage="Crawling",
        progress=10,
    ) is None


def test_reconcile_promotes_saved_audits_and_closes_empty_ones():
    with tempfile.TemporaryDirectory() as tmp:
        db_path = os.path.join(tmp, "audits.db")
        repo = AuditRepository(db_path=db_path)
        repo.save_run(_run("run_with_report"))
        repo.save_run(_run("run_empty"))
        repo.save_run(_run("run_live"))
        _jobs(db_path)
        now = datetime.now(timezone.utc).isoformat()
        with sqlite3.connect(db_path) as conn:
            conn.execute(
                "UPDATE audits SET raw_report_json = ? WHERE analysis_id = ?",
                ('{"analysis_id":"run_with_report"}', "run_with_report"),
            )
            conn.executemany(
                """INSERT INTO background_jobs
                   (job_id, job_type, org_id, analysis_id, status, last_error, created_at, updated_at)
                   VALUES (?, 'audit.execute', 'org_status_test', ?, ?, ?, ?, ?)""",
                [
                    ("job_report", "run_with_report", "completed", None, now, now),
                    ("job_empty", "run_empty", "completed", None, now, now),
                    ("job_live", "run_live", "running", None, now, now),
                ],
            )
            conn.commit()

        changes = {row["analysis_id"]: row for row in repo.reconcile_finished_audits()}
        assert changes["run_with_report"]["status"] == "completed"
        assert changes["run_empty"]["status"] == "failed"
        assert "run_live" not in changes

        with sqlite3.connect(db_path) as conn:
            conn.row_factory = sqlite3.Row
            stored = {
                row["analysis_id"]: row["status"]
                for row in conn.execute("SELECT analysis_id, status FROM audits")
            }
        assert stored["run_with_report"] == "completed"
        assert stored["run_empty"] == "failed"
        assert stored["run_live"] == "queued"

        again = repo.reconcile_finished_audits()
        assert again == []
