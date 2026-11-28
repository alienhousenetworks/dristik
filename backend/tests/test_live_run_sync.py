"""Live audit sync: one stream per browser, session renewal, and PDF visibility."""
import asyncio

import pytest

from app.orchestration.orchestrator import orchestrator
from app.reporting.engines.report_registry import ReportRegistry
from app.reporting.storage.report_storage import ReportStorage


@pytest.mark.asyncio
async def test_each_stream_receives_the_snapshot_and_the_next_event():
    analysis_id = "run_stream_sync_test"
    orchestrator.event_snapshots.pop(analysis_id, None)
    orchestrator.event_subscribers.pop(analysis_id, None)
    orchestrator.runs.pop(analysis_id, None)
    await orchestrator._emit_event(analysis_id, "ingesting", 12, "Crawling pages")
    first = orchestrator.stream_events(analysis_id)
    second = orchestrator.stream_events(analysis_id)
    try:
        snap_a = await first.__anext__()
        snap_b = await second.__anext__()
        assert snap_a["stage"] == "ingesting"
        assert snap_b["progress"] == 12

        await orchestrator._emit_event(
            analysis_id,
            "completed",
            100,
            "Done",
            {"report": {"analysis_id": analysis_id, "findings": []}},
        )
        next_a = await asyncio.wait_for(first.__anext__(), timeout=2)
        next_b = await asyncio.wait_for(second.__anext__(), timeout=2)
        assert next_a["stage"] == "completed"
        assert next_b["stage"] == "completed"
        assert next_a["data"]["report_ready"] is True
        assert "report" not in next_a["data"]
        assert "graph" not in next_a
    finally:
        await first.aclose()
        await second.aclose()
        orchestrator.event_snapshots.pop(analysis_id, None)
        orchestrator.event_subscribers.pop(analysis_id, None)


def test_catalog_marks_pdfs_that_land_after_the_registry_entry(tmp_path):
    storage = ReportStorage(str(tmp_path))
    registry = ReportRegistry(storage)
    run_id = "run_pdf_sync"
    registry._init_run(run_id)
    registry._registry[run_id]["subphases"]["phase_01_ingestion_1.1"] = {
        "run_id": run_id,
        "phase_id": "phase_01_ingestion",
        "subphase_id": "1.1",
        "title": "SSRF",
        "status": "COMPLETED",
        "pdf_ready": False,
        "download_url": "/api/v1/analyses/run_pdf_sync/phases/phase_01_ingestion/subphases/1.1/pdf",
    }
    reports = tmp_path / run_id / "phase_01_ingestion" / "reports"
    reports.mkdir(parents=True)
    (reports / "subphase_1_1_ssrf_security.pdf").write_bytes(b"%PDF-1.4")
    (reports / "phase_01_ingestion_phase_01_consolidated.pdf").write_bytes(b"%PDF-1.4")

    catalog = registry.get_catalog(run_id)

    assert catalog["ready_subphase_pdfs"] == 1
    assert catalog["ready_phase_pdfs"] == 1
    phase = catalog["phases"][0]
    assert phase["pdf_ready"] is True
    assert phase["download_url"].endswith("/phases/phase_01_ingestion/pdf")
