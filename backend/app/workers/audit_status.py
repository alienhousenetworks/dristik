"""Keep stored audit status aligned with the durable worker.

A finished job must not leave the audit row in queued or another in-progress
stage. A cancelled job stops the audit. A saved report, score, or completed checkpoint means the audit completed.
A finished job with none of those means it failed.
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Any, Dict, Optional

logger = logging.getLogger("dristik.workers.audit_status")

ACTIVE_AUDIT_STATUSES = frozenset({
    "queued",
    "ingesting",
    "deterministic_analysis",
    "planning",
    "specialist_execution",
    "adversarial_verification",
    "scoring",
    "executive_synthesis",
    "running",
})

TERMINAL_AUDIT_STATUSES = frozenset({"completed", "failed", "stopped"})

FINISHED_WITHOUT_REPORT = "Audit worker finished without saving a report."

_reconcile_lock = threading.Lock()
_last_reconcile = 0.0


def decide_terminal_status(
    *,
    audit_status: str,
    job_status: Optional[str],
    job_error: Optional[str],
    has_report: bool,
    has_score: bool,
    checkpoint_stage: Optional[str],
    stage: Optional[str],
    progress: int,
) -> Optional[Dict[str, Any]]:
    """Return the status to persist, or None when the row should stay as it is."""
    current = (audit_status or "").strip().lower()
    if current not in ACTIVE_AUDIT_STATUSES:
        return None
    job = (job_status or "").strip().lower()
    if job not in {"completed", "failed", "cancelled"}:
        return None

    has_result = bool(has_report or has_score or (checkpoint_stage or "").strip().lower() == "completed")
    if has_result:
        current_stage = (stage or "").strip()
        if not current_stage or current_stage.lower() in {"analysis queued", "queued", "running"}:
            current_stage = "Completed"
        return {
            "status": "completed",
            "error": None,
            "progress": 100,
            "stage": current_stage,
        }

    if job == "cancelled":
        return {"status": "stopped", "error": None, "progress": int(progress or 0), "stage": "Audit cancelled"}

    error = (job_error or "").strip() or FINISHED_WITHOUT_REPORT
    return {
        "status": "failed",
        "error": error[:500],
        "progress": int(progress or 0),
        "stage": error[:180],
    }


def persist_pipeline_result(analysis_id: str) -> None:
    """Write a terminal status after the pipeline returns.

    The worker marks the job completed when this handler returns. If the audit
    row is still in an active stage, a later page load would keep showing it
    as queued. Force completed when a report exists, otherwise failed.
    """
    from app.domain.enums import AnalysisStage
    from app.orchestration.orchestrator import orchestrator

    run = orchestrator.runs.get(analysis_id)
    if run is None:
        return
    status = run.status.value if hasattr(run.status, "value") else str(run.status or "")
    status = status.strip().lower()
    progress = int(getattr(run, "progress_percentage", 0) or 0)
    stage = str(getattr(run, "current_step", "") or status)
    error = getattr(run, "error", None)
    has_report = getattr(run, "report", None) is not None
    if status == "paused":
        # Stop pressed while the pipeline was still winding down after a pause: the stop is what the user wants.
        from app.orchestration.pipeline_dag import get_pipeline_controller

        if get_pipeline_controller(analysis_id).is_stop_requested():
            status, stage = "stopped", "Audit stopped by user"
            run.status, run.current_step = AnalysisStage.STOPPED, stage
    if status in ACTIVE_AUDIT_STATUSES:
        if has_report:
            status = "completed"
            progress = 100
            if not stage or stage.lower() in {"analysis queued", "queued", "running"}:
                stage = "Completed"
            error = None
            run.status = AnalysisStage.COMPLETED
        else:
            status = "failed"
            error = (error or FINISHED_WITHOUT_REPORT)[:500]
            stage = error[:180]
            run.status = AnalysisStage.FAILED
        run.progress_percentage = progress
        run.current_step = stage
        run.error = error
    try:
        orchestrator.repository.set_terminal_status(
            analysis_id,
            status=status,
            progress=100 if status == "completed" else progress,
            stage=stage,
            error=error if status != "completed" else None,
        )
    except Exception:
        logger.warning("Could not persist terminal status for %s", analysis_id, exc_info=True)


def reconcile_finished_audits(*, min_interval: float = 5.0, force: bool = False) -> int:
    """Promote audits whose worker job already finished. Safe to call on each list poll."""
    global _last_reconcile
    now = time.monotonic()
    with _reconcile_lock:
        if not force and now - _last_reconcile < min_interval:
            return 0
        _last_reconcile = now

    from app.domain.enums import AnalysisStage
    from app.orchestration.orchestrator import orchestrator

    try:
        changes = orchestrator.repository.reconcile_finished_audits()
    except Exception:
        logger.warning("Finished-audit reconcile failed", exc_info=True)
        return 0

    for change in changes:
        run = orchestrator.runs.get(change["analysis_id"])
        if run is None:
            continue
        try:
            run.status = AnalysisStage(change["status"])
        except ValueError:
            continue
        run.progress_percentage = int(change["progress"] or 0)
        run.current_step = change["stage"]
        run.error = change.get("error")
    if changes:
        logger.info("Reconciled %d finished audit(s) onto a terminal status", len(changes))
    return len(changes)
