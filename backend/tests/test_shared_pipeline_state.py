"""Pipeline step state is shared through the database, so every worker sees the same audit state."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import text

from app.orchestration import pipeline_dag
from app.orchestration.pipeline_dag import GraphNodeStatus, get_pipeline_controller, remove_pipeline_controller
from app.orchestration.pipeline_state_store import pipeline_state_store


def _as_other_worker(analysis_id):
    """Drop this process's in-memory controller, as a different worker process would not have it."""
    pipeline_dag._controllers.pop(analysis_id, None)
    return get_pipeline_controller(analysis_id)


def test_step_status_and_activity_survive_into_another_worker():
    aid = "run_shared_state_1"
    try:
        ctrl = get_pipeline_controller(aid)
        ctrl.mark_node_status("node_crawl", GraphNodeStatus.COMPLETED, output_summary="12 pages")
        ctrl.log_activity("node_crawl", "success", "crawl.success", "Crawled 12 pages")

        other = _as_other_worker(aid)
        assert other.get_node_status("node_crawl") == GraphNodeStatus.COMPLETED
        state = other.get_full_graph_state()
        assert state["nodes"]["node_crawl"]["output_summary"] == "12 pages"
        assert any(e["summary"] == "Crawled 12 pages" for e in state["activity_events"])
    finally:
        remove_pipeline_controller(aid)


def test_pause_sent_to_one_worker_reaches_the_pipeline_in_another():
    aid = "run_shared_state_2"
    try:
        running_here = get_pipeline_controller(aid)
        pipeline_dag._controllers.pop(aid, None)
        api_worker = get_pipeline_controller(aid)
        api_worker.request_pause()
        assert running_here.is_pause_requested() is True
        api_worker.clear_pause()
        assert running_here.is_pause_requested() is False
    finally:
        remove_pipeline_controller(aid)


def test_abandoned_running_step_is_marked_interrupted():
    aid = "run_shared_state_3"
    try:
        ctrl = get_pipeline_controller(aid)
        ctrl.mark_node_status("node_crawl", GraphNodeStatus.RUNNING)
        old = (datetime.now(timezone.utc) - timedelta(hours=3)).isoformat()
        with pipeline_state_store._engine().begin() as conn:
            conn.execute(text("UPDATE pipeline_node_state SET updated_at = :ts WHERE analysis_id = :aid"), {"ts": old, "aid": aid})
        other = _as_other_worker(aid)
        assert other.get_node_status("node_crawl") == GraphNodeStatus.FAILED
        assert "Interrupted" in (other.nodes_state["node_crawl"].error_message or "")
    finally:
        remove_pipeline_controller(aid)


def test_manual_runs_are_refused_while_another_worker_holds_the_lease():
    from app.orchestration.orchestrator import orchestrator

    aid = "run_shared_state_4"
    future = (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat()
    try:
        assert pipeline_state_store._ensure()
        with pipeline_state_store._engine().begin() as conn:
            conn.execute(text("DELETE FROM pipeline_run_leases WHERE analysis_id = :aid"), {"aid": aid})
            conn.execute(
                text("INSERT INTO pipeline_run_leases (analysis_id, owner, lease_expires_at) VALUES (:aid, 'other-host:1:abc', :e)"),
                {"aid": aid, "e": future},
            )
        assert pipeline_state_store.acquire_lease(aid) is False
        res = orchestrator.enqueue_pipeline_section(aid, "seo")
        assert res["status"] == "already_running"
        assert not orchestrator._pipeline_queue.get(aid)
    finally:
        remove_pipeline_controller(aid)
        orchestrator._pipeline_queue.pop(aid, None)


def test_reset_clears_shared_state():
    aid = "run_shared_state_5"
    try:
        ctrl = get_pipeline_controller(aid)
        ctrl.mark_node_status("node_crawl", GraphNodeStatus.COMPLETED)
        ctrl.reset_all("fresh run")
        other = _as_other_worker(aid)
        assert other.get_node_status("node_crawl") == GraphNodeStatus.PENDING
    finally:
        remove_pipeline_controller(aid)
