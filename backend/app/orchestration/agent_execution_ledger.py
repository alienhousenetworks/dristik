"""
Durable per-agent execution ledger.
Persists every specialist agent execution record independently of the in-memory blackboard
so worker restarts, completed audits, and historical inspections always reflect execution truth.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict

from sqlalchemy import text

logger = logging.getLogger("dristik.agent_execution_ledger")

_SCHEMA_READY = False


def _ensure_table() -> None:
    global _SCHEMA_READY
    if _SCHEMA_READY:
        return
    try:
        from app.db.connection import get_unified_engine

        engine = get_unified_engine()
        with engine.begin() as conn:
            conn.execute(
                text(
                    """
                    CREATE TABLE IF NOT EXISTS agent_execution_ledger (
                        analysis_id TEXT NOT NULL,
                        agent_id TEXT NOT NULL,
                        status TEXT NOT NULL,
                        mode TEXT,
                        claims_count INTEGER DEFAULT 0,
                        payload_json TEXT NOT NULL,
                        updated_at TEXT NOT NULL,
                        PRIMARY KEY (analysis_id, agent_id)
                    )
                    """
                )
            )
        _SCHEMA_READY = True
    except Exception as exc:
        logger.warning("agent_execution_ledger schema init skipped: %s", exc)


def persist_agent_execution(analysis_id: str, agent_id: str, record: Dict[str, Any]) -> None:
    """Upsert a single specialist agent's execution record durably."""
    if not analysis_id or not agent_id:
        return
    _ensure_table()
    try:
        from app.db.connection import get_unified_engine

        engine = get_unified_engine()
        now = datetime.now(timezone.utc).isoformat()
        status = str(record.get("status") or "unknown")
        mode = str(record.get("mode") or "")
        claims_count = len(record.get("claims") or [])
        payload_json = json.dumps(record, default=str)
        with engine.begin() as conn:
            conn.execute(
                text(
                    """
                    INSERT INTO agent_execution_ledger (analysis_id, agent_id, status, mode, claims_count, payload_json, updated_at)
                    VALUES (:aid, :agid, :st, :mode, :cc, :pj, :now)
                    ON CONFLICT (analysis_id, agent_id) DO UPDATE SET
                        status = excluded.status,
                        mode = excluded.mode,
                        claims_count = excluded.claims_count,
                        payload_json = excluded.payload_json,
                        updated_at = excluded.updated_at
                    """
                ),
                {
                    "aid": analysis_id,
                    "agid": agent_id,
                    "st": status,
                    "mode": mode,
                    "cc": claims_count,
                    "pj": payload_json,
                    "now": now,
                },
            )
    except Exception as exc:
        logger.warning("Failed to persist agent execution %s/%s: %s", analysis_id, agent_id, exc)


def load_agent_executions(analysis_id: str) -> Dict[str, Dict[str, Any]]:
    """Load all persisted specialist agent execution records for an audit."""
    if not analysis_id:
        return {}
    _ensure_table()
    try:
        from app.db.connection import get_unified_engine

        engine = get_unified_engine()
        with engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT agent_id, payload_json FROM agent_execution_ledger WHERE analysis_id = :aid"
                ),
                {"aid": analysis_id},
            ).fetchall()
        out: Dict[str, Dict[str, Any]] = {}
        for agent_id, payload_json in rows:
            try:
                out[str(agent_id)] = json.loads(payload_json)
            except Exception:
                continue
        return out
    except Exception as exc:
        logger.warning("Failed to load agent executions for %s: %s", analysis_id, exc)
        return {}
