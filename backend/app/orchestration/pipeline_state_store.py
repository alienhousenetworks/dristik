"""Shared, durable pipeline step state.

Step status, the activity log, pause/stop requests and the manual-run lease live in the canonical
database (SQLite or PostgreSQL via DATABASE_URL) instead of one process's memory. Any API worker can
then show the true graph state, a pause sent to one worker reaches a pipeline running in another,
state survives restarts, and two workers cannot run manual steps on the same audit at once.

Every call fails soft: if the database is unavailable the controller keeps working from memory and
the failure is logged, so a storage hiccup never breaks an audit.
"""
from __future__ import annotations

import json
import logging
import os
import socket
import threading
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import text

logger = logging.getLogger("dristik.pipeline_state_store")

_SCHEMA = (
    """
    CREATE TABLE IF NOT EXISTS pipeline_node_state (
        analysis_id TEXT NOT NULL,
        node_id TEXT NOT NULL,
        status TEXT NOT NULL,
        started_at TEXT,
        completed_at TEXT,
        duration_ms REAL NOT NULL DEFAULT 0,
        error_message TEXT,
        evidence_count INTEGER NOT NULL DEFAULT 0,
        claims_count INTEGER NOT NULL DEFAULT 0,
        findings_count INTEGER NOT NULL DEFAULT 0,
        output_summary TEXT,
        updated_at TEXT NOT NULL,
        PRIMARY KEY (analysis_id, node_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS pipeline_activity (
        event_id TEXT PRIMARY KEY,
        analysis_id TEXT NOT NULL,
        created_at TEXT NOT NULL,
        payload_json TEXT NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_pipeline_activity_analysis ON pipeline_activity(analysis_id, created_at)",
    """
    CREATE TABLE IF NOT EXISTS pipeline_controls (
        analysis_id TEXT PRIMARY KEY,
        pause_requested INTEGER NOT NULL DEFAULT 0,
        stop_requested INTEGER NOT NULL DEFAULT 0,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS pipeline_run_leases (
        analysis_id TEXT PRIMARY KEY,
        owner TEXT NOT NULL,
        lease_expires_at TEXT NOT NULL
    )
    """,
)

ACTIVITY_RETENTION = 250
WORKER_ID = f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:6]}"


def _now() -> datetime:
    return datetime.now(timezone.utc)


class PipelineStateStore:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._ready = False
        self._disabled = False

    def _engine(self):
        from app.db.connection import get_unified_engine
        return get_unified_engine()

    def _ensure(self) -> bool:
        if self._disabled:
            return False
        if self._ready:
            return True
        with self._lock:
            if self._ready:
                return True
            try:
                with self._engine().begin() as conn:
                    for stmt in _SCHEMA:
                        conn.execute(text(stmt))
                self._ready = True
            except Exception as exc:
                logger.warning("Pipeline state store unavailable; using in-memory state only: %s", exc)
                self._disabled = True
        return self._ready

    def available(self) -> bool:
        return self._ensure()

    def _run(self, sql: str, params: Dict[str, Any]) -> bool:
        if not self._ensure():
            return False
        try:
            with self._engine().begin() as conn:
                conn.execute(text(sql), params)
            return True
        except Exception as exc:
            logger.warning("Pipeline state write failed: %s", exc)
            return False

    def _rows(self, sql: str, params: Dict[str, Any]) -> List[Dict[str, Any]]:
        if not self._ensure():
            return []
        try:
            with self._engine().connect() as conn:
                return [dict(r) for r in conn.execute(text(sql), params).mappings().all()]
        except Exception as exc:
            logger.warning("Pipeline state read failed: %s", exc)
            return []

    # ------------------------------------------------------------ node state
    def save_node(self, analysis_id: str, state: Dict[str, Any]) -> None:
        self._run(
            """
            INSERT INTO pipeline_node_state (analysis_id, node_id, status, started_at, completed_at, duration_ms,
                error_message, evidence_count, claims_count, findings_count, output_summary, updated_at)
            VALUES (:analysis_id, :node_id, :status, :started_at, :completed_at, :duration_ms, :error_message,
                :evidence_count, :claims_count, :findings_count, :output_summary, :updated_at)
            ON CONFLICT (analysis_id, node_id) DO UPDATE SET
                status = excluded.status, started_at = excluded.started_at, completed_at = excluded.completed_at,
                duration_ms = excluded.duration_ms, error_message = excluded.error_message,
                evidence_count = excluded.evidence_count, claims_count = excluded.claims_count,
                findings_count = excluded.findings_count, output_summary = excluded.output_summary,
                updated_at = excluded.updated_at
            """,
            {**state, "analysis_id": analysis_id, "updated_at": _now().isoformat()},
        )

    def load_nodes(self, analysis_id: str) -> List[Dict[str, Any]]:
        return self._rows("SELECT * FROM pipeline_node_state WHERE analysis_id = :aid", {"aid": analysis_id})

    def clear_nodes(self, analysis_id: str) -> None:
        self._run("DELETE FROM pipeline_node_state WHERE analysis_id = :aid", {"aid": analysis_id})

    # ------------------------------------------------------------ activity
    def append_activity(self, analysis_id: str, event: Dict[str, Any]) -> None:
        if self._run(
            "INSERT INTO pipeline_activity (event_id, analysis_id, created_at, payload_json) VALUES (:id, :aid, :ts, :p)",
            {"id": event["id"], "aid": analysis_id, "ts": event["timestamp"], "p": json.dumps(event, default=str)},
        ):
            self._run(
                """
                DELETE FROM pipeline_activity WHERE analysis_id = :aid AND event_id NOT IN (
                    SELECT event_id FROM pipeline_activity WHERE analysis_id = :aid ORDER BY created_at DESC LIMIT :keep
                )
                """,
                {"aid": analysis_id, "keep": ACTIVITY_RETENTION},
            )

    def load_activity(self, analysis_id: str, limit: int = ACTIVITY_RETENTION) -> List[Dict[str, Any]]:
        rows = self._rows(
            "SELECT payload_json FROM pipeline_activity WHERE analysis_id = :aid ORDER BY created_at DESC LIMIT :lim",
            {"aid": analysis_id, "lim": limit},
        )
        out = []
        for r in reversed(rows):
            try:
                out.append(json.loads(r["payload_json"]))
            except (TypeError, ValueError):
                continue
        return out

    # ------------------------------------------------------------ pause / stop
    def set_controls(self, analysis_id: str, *, pause: bool, stop: bool) -> None:
        self._run(
            """
            INSERT INTO pipeline_controls (analysis_id, pause_requested, stop_requested, updated_at)
            VALUES (:aid, :p, :s, :ts)
            ON CONFLICT (analysis_id) DO UPDATE SET pause_requested = excluded.pause_requested,
                stop_requested = excluded.stop_requested, updated_at = excluded.updated_at
            """,
            {"aid": analysis_id, "p": int(pause), "s": int(stop), "ts": _now().isoformat()},
        )

    def get_controls(self, analysis_id: str) -> Optional[Dict[str, bool]]:
        rows = self._rows("SELECT pause_requested, stop_requested FROM pipeline_controls WHERE analysis_id = :aid", {"aid": analysis_id})
        if not rows:
            return None
        return {"pause": bool(rows[0]["pause_requested"]), "stop": bool(rows[0]["stop_requested"])}

    # ------------------------------------------------------------ manual-run lease (cross-process lock)
    def acquire_lease(self, analysis_id: str, ttl_seconds: int = 1800) -> bool:
        """Take or renew the manual-run lease for an audit. False if another live worker holds it."""
        if not self._ensure():
            return True  # no shared store: fall back to the in-process queue guard
        now = _now()
        expires = (now + timedelta(seconds=ttl_seconds)).isoformat()
        try:
            with self._engine().begin() as conn:
                row = conn.execute(
                    text("SELECT owner, lease_expires_at FROM pipeline_run_leases WHERE analysis_id = :aid"),
                    {"aid": analysis_id},
                ).mappings().first()
                if row and row["owner"] != WORKER_ID and str(row["lease_expires_at"]) > now.isoformat():
                    return False
                conn.execute(
                    text(
                        """
                        INSERT INTO pipeline_run_leases (analysis_id, owner, lease_expires_at) VALUES (:aid, :o, :e)
                        ON CONFLICT (analysis_id) DO UPDATE SET owner = excluded.owner, lease_expires_at = excluded.lease_expires_at
                        """
                    ),
                    {"aid": analysis_id, "o": WORKER_ID, "e": expires},
                )
            return True
        except Exception as exc:
            logger.warning("Pipeline lease acquire failed for %s: %s", analysis_id, exc)
            return True

    def release_lease(self, analysis_id: str) -> None:
        self._run(
            "DELETE FROM pipeline_run_leases WHERE analysis_id = :aid AND owner = :o",
            {"aid": analysis_id, "o": WORKER_ID},
        )

    def lease_held_elsewhere(self, analysis_id: str) -> bool:
        rows = self._rows("SELECT owner, lease_expires_at FROM pipeline_run_leases WHERE analysis_id = :aid", {"aid": analysis_id})
        return bool(rows) and rows[0]["owner"] != WORKER_ID and str(rows[0]["lease_expires_at"]) > _now().isoformat()

    # ------------------------------------------------------------ cleanup
    def forget(self, analysis_id: str) -> None:
        for table in ("pipeline_node_state", "pipeline_activity", "pipeline_controls", "pipeline_run_leases"):
            self._run(f"DELETE FROM {table} WHERE analysis_id = :aid", {"aid": analysis_id})


pipeline_state_store = PipelineStateStore()
