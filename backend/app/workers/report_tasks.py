"""Report background task handler registered on the durable job queue."""
from __future__ import annotations

from typing import Any, Dict

from app.workers.queue import task_queue


async def run_report_task(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Generate/deliver a custom project report or validate an audit report asynchronously."""
    if payload.get("report_id") and payload.get("org_id") and payload.get("project_id"):
        from app.reports import custom_reports
        from app.workspace.store import get_registry

        project = get_registry().get_project(str(payload["org_id"]), str(payload["project_id"]))
        res = custom_reports.run_and_deliver(
            str(payload["org_id"]),
            project,
            str(payload["report_id"]),
            recipients=payload.get("recipients") or [],
        )
        return {"run_id": res["run_id"], "status": res["status"], "delivery_channel": res["delivery_channel"]}

    analysis_id = str(payload.get("analysis_id") or "")
    fmt = str(payload.get("format") or "pdf").lower()
    from app.orchestration.orchestrator import orchestrator

    run = orchestrator.get_run(analysis_id)
    if not run or not run.report:
        raise ValueError(f"Report not ready for analysis_id={analysis_id}")
    return {"analysis_id": analysis_id, "format": fmt, "ready": True}


task_queue.register_handler("report.generate", run_report_task)

__all__ = ["run_report_task"]
