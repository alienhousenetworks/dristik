"""
Pipeline trace: a durable, replayable record of what each pipeline step, specialist agent and
model call did during an analysis run. Feeds the Pipeline Canvas (input / prompt / thinking /
output / logs for every phase, node and agent).

Event kinds
  node.started    payload: {"input": {...}}              (upstream steps, mapped agents)
  node.finished   payload: {"status", "output": {...}}   (summary, counts, error)
  node.log        payload: {"level", "action", "message"} (activity-log line for a step)
  agent.started   payload: {"input": {...}}              (definition, dependency results, evidence slice)
  agent.finished  payload: {"status", "duration_ms", "output": {...}}
  llm.started     payload: {"call_id", "provider", "model", "system_prompt", "user_prompt", ...}
  llm.completed   payload: {"call_id", "thinking", "content", tokens, duration_ms}
  llm.failed      payload: {"call_id", "error", duration_ms}
  logs            payload: {"lines": [{"ts", "level", "logger", "message"}]}  (captured Python logs)

Tracing must never interrupt an audit: every write is best-effort.
"""
from __future__ import annotations

import contextlib
import json
import logging
import threading
import time
import uuid
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, Iterator, List, Optional

from sqlalchemy import text

logger = logging.getLogger("dristik.pipeline_trace")

RETENTION_PER_RUN = 8000
MAX_LOG_LINES_PER_SCOPE = 400
LOG_FLUSH_EVERY_SEC = 1.5
LOG_FLUSH_EVERY_LINES = 25
EVIDENCE_PREVIEW = 25

_SCHEMA = (
    """
    CREATE TABLE IF NOT EXISTS pipeline_trace_events (
        event_id TEXT PRIMARY KEY,
        analysis_id TEXT NOT NULL,
        seq BIGINT NOT NULL,
        kind TEXT NOT NULL,
        node_id TEXT,
        agent_id TEXT,
        created_at TEXT NOT NULL,
        payload_json TEXT NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_pipeline_trace_run_seq ON pipeline_trace_events(analysis_id, seq)",
)


# --------------------------------------------------------------------------- scope
@dataclass
class TraceScope:
    analysis_id: str
    node_id: Optional[str] = None
    agent_id: Optional[str] = None
    lines: List[Dict[str, Any]] = field(default_factory=list)
    captured: int = 0
    last_flush: float = field(default_factory=time.monotonic)


_SCOPE: ContextVar[Optional[TraceScope]] = ContextVar("dristik_pipeline_trace_scope", default=None)
_IN_TRACE_WRITE: ContextVar[bool] = ContextVar("dristik_pipeline_trace_writing", default=False)


def current_scope() -> Optional[TraceScope]:
    return _SCOPE.get()


# --------------------------------------------------------------------------- agent -> step
_AGENT_NODE: Optional[Dict[str, str]] = None


def node_for_agent(agent_id: str) -> Optional[str]:
    """The pipeline step that owns a runtime specialist (every specialist has exactly one)."""
    global _AGENT_NODE
    if _AGENT_NODE is None:
        from app.orchestration.pipeline_dag import NODE_AGENT_MAP
        _AGENT_NODE = {aid: nid for nid, aids in NODE_AGENT_MAP.items() for aid in aids}
    return _AGENT_NODE.get(agent_id)


# --------------------------------------------------------------------------- store
class _TraceStore:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._ready = False
        self._disabled = False
        self._last_seq = 0
        self._writes_since_prune: Dict[str, int] = {}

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
                logger.warning("Pipeline trace store unavailable: %s", exc)
                self._disabled = True
        return self._ready

    def next_seq(self) -> int:
        with self._lock:
            self._last_seq = max(self._last_seq + 1, time.time_ns() // 1000)
            return self._last_seq

    def append(self, analysis_id: str, kind: str, node_id: Optional[str], agent_id: Optional[str], payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        if not analysis_id or not self._ensure():
            return None
        event = {
            "event_id": f"trc_{uuid.uuid4().hex[:12]}",
            "analysis_id": analysis_id,
            "seq": self.next_seq(),
            "kind": kind,
            "node_id": node_id,
            "agent_id": agent_id,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        token = _IN_TRACE_WRITE.set(True)
        try:
            with self._engine().begin() as conn:
                conn.execute(
                    text(
                        "INSERT INTO pipeline_trace_events (event_id, analysis_id, seq, kind, node_id, agent_id, created_at, payload_json) "
                        "VALUES (:event_id, :analysis_id, :seq, :kind, :node_id, :agent_id, :created_at, :payload_json)"
                    ),
                    {**event, "payload_json": json.dumps(payload, default=str)},
                )
            self._maybe_prune(analysis_id)
        except Exception as exc:
            logger.debug("Pipeline trace write failed: %s", exc)
            return None
        finally:
            _IN_TRACE_WRITE.reset(token)
        return {**event, "payload": payload}

    def _maybe_prune(self, analysis_id: str) -> None:
        n = self._writes_since_prune.get(analysis_id, 0) + 1
        self._writes_since_prune[analysis_id] = n
        if n < 250:
            return
        self._writes_since_prune[analysis_id] = 0
        with self._engine().begin() as conn:
            row = conn.execute(
                text("SELECT seq FROM pipeline_trace_events WHERE analysis_id = :aid ORDER BY seq DESC LIMIT 1 OFFSET :keep"),
                {"aid": analysis_id, "keep": RETENTION_PER_RUN},
            ).first()
            if row is not None:
                conn.execute(
                    text("DELETE FROM pipeline_trace_events WHERE analysis_id = :aid AND seq <= :cut"),
                    {"aid": analysis_id, "cut": int(row[0])},
                )

    def load(
        self,
        analysis_id: str,
        *,
        since: int = 0,
        node_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        kinds: Optional[List[str]] = None,
        limit: int = 500,
        latest: bool = False,
    ) -> List[Dict[str, Any]]:
        if not self._ensure():
            return []
        clauses = ["analysis_id = :aid", "seq > :since"]
        params: Dict[str, Any] = {"aid": analysis_id, "since": int(since or 0), "lim": max(1, min(int(limit), 2000))}
        if node_id:
            clauses.append("node_id = :nid")
            params["nid"] = node_id
        if agent_id:
            clauses.append("agent_id = :agid")
            params["agid"] = agent_id
        if kinds:
            names = []
            for i, k in enumerate(kinds):
                params[f"k{i}"] = k
                names.append(f":k{i}")
            clauses.append(f"kind IN ({', '.join(names)})")
        order = "DESC" if latest else "ASC"
        sql = (
            "SELECT event_id, seq, kind, node_id, agent_id, created_at, payload_json FROM pipeline_trace_events "
            f"WHERE {' AND '.join(clauses)} ORDER BY seq {order} LIMIT :lim"
        )
        try:
            with self._engine().connect() as conn:
                rows = [dict(r) for r in conn.execute(text(sql), params).mappings().all()]
        except Exception as exc:
            logger.warning("Pipeline trace read failed: %s", exc)
            return []
        if latest:
            rows.reverse()
        out = []
        for r in rows:
            try:
                payload = json.loads(r.pop("payload_json") or "{}")
            except (TypeError, ValueError):
                payload = {}
            out.append({**r, "seq": int(r["seq"]), "payload": payload})
        return out


trace_store = _TraceStore()


# --------------------------------------------------------------------------- public API
def record(
    analysis_id: Optional[str],
    kind: str,
    *,
    node_id: Optional[str] = None,
    agent_id: Optional[str] = None,
    payload: Optional[Dict[str, Any]] = None,
) -> None:
    if not analysis_id:
        return
    if agent_id and not node_id:
        node_id = node_for_agent(agent_id)
    try:
        trace_store.append(str(analysis_id), kind, node_id, agent_id, payload or {})
    except Exception:  # never break the run
        pass


def load_events(analysis_id: str, **kwargs: Any) -> List[Dict[str, Any]]:
    return trace_store.load(analysis_id, **kwargs)


def _flush_logs(scope: TraceScope) -> None:
    if not scope.lines:
        return
    lines, scope.lines = scope.lines, []
    scope.last_flush = time.monotonic()
    record(scope.analysis_id, "logs", node_id=scope.node_id, agent_id=scope.agent_id, payload={"lines": lines})


@contextlib.contextmanager
def trace_scope(analysis_id: Optional[str], *, node_id: Optional[str] = None, agent_id: Optional[str] = None) -> Iterator[Optional[TraceScope]]:
    """Attribute Python logs and model calls in this async task tree to one step / agent."""
    if not analysis_id:
        yield None
        return
    _install_log_capture()
    if agent_id and not node_id:
        node_id = node_for_agent(agent_id)
    scope = TraceScope(analysis_id=str(analysis_id), node_id=node_id, agent_id=agent_id)
    token = _SCOPE.set(scope)
    try:
        yield scope
    finally:
        _SCOPE.reset(token)
        _flush_logs(scope)


# --------------------------------------------------------------------------- log capture
class _ScopedLogHandler(logging.Handler):
    def emit(self, record_: logging.LogRecord) -> None:  # noqa: D401
        if _IN_TRACE_WRITE.get():
            return
        scope = _SCOPE.get()
        if scope is None or record_.name.startswith("dristik.pipeline_trace") or record_.name.startswith("sqlalchemy"):
            return
        if scope.captured >= MAX_LOG_LINES_PER_SCOPE:
            return
        try:
            message = record_.getMessage()
        except Exception:
            message = str(record_.msg)
        scope.captured += 1
        scope.lines.append({
            "ts": datetime.fromtimestamp(record_.created, tz=timezone.utc).isoformat(),
            "level": record_.levelname,
            "logger": record_.name,
            "message": message[:2000],
        })
        if scope.captured == MAX_LOG_LINES_PER_SCOPE:
            scope.lines.append({
                "ts": datetime.now(timezone.utc).isoformat(),
                "level": "INFO",
                "logger": "dristik.pipeline_trace",
                "message": f"Log capture limit reached ({MAX_LOG_LINES_PER_SCOPE} lines); further lines omitted.",
            })
        if len(scope.lines) >= LOG_FLUSH_EVERY_LINES or (time.monotonic() - scope.last_flush) >= LOG_FLUSH_EVERY_SEC:
            _flush_logs(scope)


_LOG_HANDLER: Optional[_ScopedLogHandler] = None


def _install_log_capture() -> None:
    global _LOG_HANDLER
    if _LOG_HANDLER is not None:
        return
    with trace_store._lock:
        if _LOG_HANDLER is not None:
            return
        handler = _ScopedLogHandler(level=logging.INFO)
        logging.getLogger().addHandler(handler)
        _LOG_HANDLER = handler


# --------------------------------------------------------------------------- model calls
def _on_llm_event(payload: Dict[str, Any]) -> None:
    scope = _SCOPE.get()
    if scope is None:
        return
    event_type = str(payload.get("event_type") or "")
    kind = {"llm_call.started": "llm.started", "llm_call.completed": "llm.completed", "llm_call.failed": "llm.failed"}.get(event_type)
    if not kind:
        return
    body = {k: v for k, v in payload.items() if k not in ("event_type",)}
    record(scope.analysis_id, kind, node_id=scope.node_id, agent_id=scope.agent_id or payload.get("agent_id"), payload=body)


def _register_llm_observer() -> None:
    try:
        from app.core.inference.llm_client import register_llm_observer
        register_llm_observer(_on_llm_event)
    except Exception as exc:  # pragma: no cover - inference layer unavailable
        logger.debug("LLM observer not registered: %s", exc)


_register_llm_observer()


# --------------------------------------------------------------------------- snapshots
def _preview(value: Any, limit: int = 400) -> Any:
    if value is None:
        return None
    if isinstance(value, (int, float, bool)):
        return value
    s = value if isinstance(value, str) else json.dumps(value, default=str)
    return s if len(s) <= limit else s[:limit] + "…"


def evidence_preview(items: List[Any], limit: int = EVIDENCE_PREVIEW) -> List[Dict[str, Any]]:
    out = []
    for ev in list(items or [])[:limit]:
        out.append({
            "id": getattr(ev, "id", None),
            "analyzer": getattr(ev, "analyzer", None),
            "source_type": getattr(ev, "source_type", None),
            "url": getattr(ev, "url", None),
            "selector": getattr(ev, "selector", None),
            "text": _preview(getattr(ev, "text", None) or getattr(ev, "value", None)),
        })
    return out


def agent_input_snapshot(agent: Any, blackboard: Any) -> Dict[str, Any]:
    """What a specialist receives before it runs: definition, upstream results and evidence slice."""
    defn = agent.definition
    results = (getattr(blackboard, "blackboard_state", None) or {}).get("agent_results") or {}
    deps = []
    for dep in defn.dependencies or []:
        res = results.get(dep) or {}
        deps.append({
            "agent_id": dep,
            "status": res.get("status") or "missing",
            "claims_count": len(res.get("claims") or []),
            "top_claims": [_preview((c or {}).get("statement") if isinstance(c, dict) else str(c), 240) for c in (res.get("claims") or [])[:3]],
        })
    evidence_total = 0
    slice_items: List[Any] = []
    try:
        evidence_total = len(blackboard.evidence_store.get_all())
        from app.domain.evidence.retriever import EvidenceRetriever
        slice_items = EvidenceRetriever(blackboard.evidence_store).retrieve_for_agent(getattr(agent, "capability", defn.agent_id), limit=60)
        if not slice_items:
            slice_items = blackboard.evidence_store.get_all()[:60]
    except Exception:
        pass
    allowed = list(defn.allowed_models or [])
    return {
        "agent_name": defn.agent_name,
        "domain": defn.domain,
        "capability": getattr(agent, "capability", None),
        "allowed_models": allowed,
        "execution_mode": (
            "deterministic" if allowed == ["deterministic"]
            else "hybrid" if "deterministic" in allowed
            else "model"
        ),
        "dependencies": deps,
        "pages_available": len(getattr(blackboard, "pages", None) or []),
        "evidence_total": evidence_total,
        "evidence_slice_count": len(slice_items),
        "evidence_slice": evidence_preview(slice_items),
        "prior_claims_on_blackboard": len(getattr(getattr(blackboard, "claim_registry", None), "get_all", lambda: [])()),
    }


def agent_output_snapshot(result: Dict[str, Any]) -> Dict[str, Any]:
    claims = []
    for c in (result.get("claims") or [])[:20]:
        if isinstance(c, dict):
            claims.append({
                "claim_id": c.get("claim_id") or c.get("id"),
                "statement": c.get("statement"),
                "severity": c.get("severity"),
                "recommendation": c.get("recommendation"),
                "evidence_refs": list(c.get("evidence_refs") or [])[:8],
            })
        else:
            claims.append({"statement": _preview(getattr(c, "statement", None) or str(c), 600)})
    return {
        "status": result.get("status"),
        "mode": result.get("mode"),
        "claims_count": len(result.get("claims") or []),
        "claims": claims,
        "observations": result.get("observations") or {},
        "unavailable_reason": result.get("unavailable_reason"),
    }
