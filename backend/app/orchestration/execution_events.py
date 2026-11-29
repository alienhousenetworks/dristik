"""
Durable Execution Event Infrastructure for Live Audit Studio.

Provides:
- Standardized `ExecutionEvent` schema with monotonic per-audit sequence numbers.
- Append-only durable JSONL storage under `data/runs/{analysis_id}/events/execution_events.jsonl`.
- Sequence recovery across worker restarts, `Last-Event-ID` / `since_sequence` replay,
  and paginated history retrieval for `GET /api/v1/analyses/{id}/events`.
- Payload guard preventing oversized base64 image data from entering events or SSE frames.
"""
from __future__ import annotations

import json
import logging
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from uuid import uuid4

from pydantic import BaseModel, Field

from app.core.config import data_path, settings

logger = logging.getLogger("dristik.execution_events")

EXECUTION_EVENT_TYPES = frozenset(
    {
        "audit_started",
        "stage_started",
        "stage_completed",
        "agent_started",
        "agent_progress",
        "agent_completed",
        "agent_failed",
        "agent_retrying",
        "agent_handoff",
        "tool_started",
        "tool_completed",
        "page_discovered",
        "page_crawling",
        "page_captured",
        "page_visual_captured",
        "section_analyzing",
        "finding_discovered",
        "finding_verified",
        "finding_rejected",
        "report_generating",
        "report_completed",
        "audit_completed",
        "audit_failed",
    }
)


class ExecutionEvent(BaseModel):
    event_id: str
    analysis_id: str
    sequence: int
    event_type: str
    timestamp: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    stage: Optional[str] = None
    pillar: Optional[str] = None
    agent_id: Optional[str] = None
    agent_name: Optional[str] = None
    task_id: Optional[str] = None
    page_url: Optional[str] = None
    page_hash: Optional[str] = None
    section_id: Optional[str] = None
    finding_id: Optional[str] = None
    progress: Optional[float] = None
    message: str = ""
    payload: Dict[str, Any] = Field(default_factory=dict)


def _sanitize_payload(payload: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Strip raw binary or large base64 strings so SSE and event logs stay compact."""
    if not isinstance(payload, dict):
        return {}
    clean: Dict[str, Any] = {}
    for k, v in payload.items():
        if isinstance(v, (bytes, bytearray)):
            continue
        if isinstance(v, str) and (v.startswith("data:image/") or len(v) > 8000):
            continue
        if isinstance(v, dict):
            clean[k] = _sanitize_payload(v)
        else:
            clean[k] = v
    return clean


class ExecutionEventStore:
    """Thread-safe, append-only durable execution event log per audit run."""

    def __init__(self, base_dir: Optional[Path] = None):
        self._base_dir = Path(base_dir) if base_dir else None
        self._lock = threading.Lock()
        self._seq_cache: Dict[str, int] = {}

    def _events_file(self, analysis_id: str) -> Path:
        if self._base_dir is not None:
            return self._base_dir / str(analysis_id) / "events" / "execution_events.jsonl"
        return Path(data_path("runs", str(analysis_id), "events", "execution_events.jsonl"))

    def _recover_last_sequence(self, analysis_id: str) -> int:
        if analysis_id in self._seq_cache:
            return self._seq_cache[analysis_id]
        fpath = self._events_file(analysis_id)
        last_seq = 0
        if fpath.is_file():
            try:
                with fpath.open("r", encoding="utf-8") as fh:
                    for line in fh:
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            seq = int(json.loads(line).get("sequence") or 0)
                            if seq > last_seq:
                                last_seq = seq
                        except Exception:
                            continue
            except Exception:
                logger.debug("Could not scan event sequence for %s", analysis_id, exc_info=True)
        self._seq_cache[analysis_id] = last_seq
        return last_seq

    def record(
        self,
        *,
        analysis_id: str,
        event_type: str,
        message: str,
        stage: Optional[str] = None,
        pillar: Optional[str] = None,
        agent_id: Optional[str] = None,
        agent_name: Optional[str] = None,
        task_id: Optional[str] = None,
        page_url: Optional[str] = None,
        page_hash: Optional[str] = None,
        section_id: Optional[str] = None,
        finding_id: Optional[str] = None,
        progress: Optional[float] = None,
        payload: Optional[Dict[str, Any]] = None,
    ) -> ExecutionEvent:
        """Create, assign monotonic sequence, and durably persist an ExecutionEvent."""
        safe_type = event_type if event_type in EXECUTION_EVENT_TYPES else "agent_progress"
        clean_payload = _sanitize_payload(payload)
        with self._lock:
            next_seq = self._recover_last_sequence(analysis_id) + 1
            self._seq_cache[analysis_id] = next_seq
            evt = ExecutionEvent(
                event_id=f"evt_{next_seq:06d}_{uuid4().hex[:6]}",
                analysis_id=str(analysis_id),
                sequence=next_seq,
                event_type=safe_type,
                stage=stage,
                pillar=pillar,
                agent_id=agent_id,
                agent_name=agent_name,
                task_id=task_id,
                page_url=page_url,
                page_hash=page_hash,
                section_id=section_id,
                finding_id=finding_id,
                progress=progress,
                message=str(message or "")[:1000],
                payload=clean_payload,
            )
            if bool(getattr(settings, "EXECUTION_EVENT_PERSISTENCE", True)):
                try:
                    fpath = self._events_file(analysis_id)
                    fpath.parent.mkdir(parents=True, exist_ok=True)
                    with fpath.open("a", encoding="utf-8") as fh:
                        fh.write(json.dumps(evt.model_dump(mode="json"), default=str) + "\n")
                except Exception as exc:
                    logger.warning("Failed persisting execution event for %s: %s", analysis_id, exc)
            return evt

    def list_events(
        self,
        analysis_id: str,
        *,
        since_sequence: int = 0,
        limit: int = 200,
        pillar: Optional[str] = None,
        event_type: Optional[str] = None,
    ) -> Tuple[List[ExecutionEvent], int, bool]:
        """Return (events, last_sequence, has_more) for pagination or SSE replay."""
        fpath = self._events_file(analysis_id)
        if not fpath.is_file():
            return [], 0, False
        replay_cap = int(getattr(settings, "EXECUTION_EVENT_REPLAY_LIMIT", 1000) or 1000)
        effective_limit = max(1, min(int(limit or 200), replay_cap))
        matched: List[ExecutionEvent] = []
        last_seq = 0
        has_more = False
        try:
            with fpath.open("r", encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        raw = json.loads(line)
                    except ValueError:
                        continue
                    seq = int(raw.get("sequence") or 0)
                    if seq > last_seq:
                        last_seq = seq
                    if seq <= since_sequence:
                        continue
                    if pillar and str(raw.get("pillar") or "").lower() != pillar.lower():
                        continue
                    if event_type and str(raw.get("event_type") or "") != event_type:
                        continue
                    if len(matched) < effective_limit:
                        matched.append(ExecutionEvent.model_validate(raw))
                    else:
                        has_more = True
        except Exception as exc:
            logger.warning("Failed reading execution events for %s: %s", analysis_id, exc)
        return matched, last_seq, has_more


execution_event_store = ExecutionEventStore()
