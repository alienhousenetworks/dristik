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
    """Attach the scoped handler to the root logger, again if a logging reconfiguration removed it."""
    global _LOG_HANDLER
    root = logging.getLogger()
    if _LOG_HANDLER is not None and _LOG_HANDLER in root.handlers:
        return
    with trace_store._lock:
        if _LOG_HANDLER is None:
            _LOG_HANDLER = _ScopedLogHandler(level=logging.INFO)
        if _LOG_HANDLER not in root.handlers:
            root.addHandler(_LOG_HANDLER)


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


# --------------------------------------------------------------------------- workers
def summarize(value: Any, depth: int = 0) -> Any:
    """Compact, JSON-safe preview of a worker's result for the canvas Output tab."""
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return _preview(value, 600)
    if hasattr(value, "model_dump"):
        try:
            value = value.model_dump(mode="json")
        except Exception:
            return _preview(str(value), 600)
    if isinstance(value, dict):
        if depth >= 2:
            return f"{{{len(value)} keys}}"
        return {str(k): summarize(v, depth + 1) for k, v in list(value.items())[:25]}
    if isinstance(value, (list, tuple, set)):
        items = list(value)
        if depth >= 2:
            return f"[{len(items)} items]"
        return {"count": len(items), "first": [summarize(v, depth + 1) for v in items[:5]]}
    return _preview(str(value), 600)


@contextlib.contextmanager
def worker_run(
    analysis_id: Optional[str],
    node_id: str,
    worker_key: str,
    *,
    input: Optional[Dict[str, Any]] = None,
) -> Iterator[Dict[str, Any]]:
    """
    Trace one pipeline worker (engine, gate or non-registry agent) like a specialist: input,
    model calls, logs and output. Set out["summary"] / out["result"] / out["status"] inside the block.
    """
    out: Dict[str, Any] = {}
    if not analysis_id:
        yield out
        return
    from app.core.inference.llm_client import use_live_llm_context

    worker_id = worker_key if worker_key.startswith("worker.") else f"worker.{worker_key}"
    started = time.monotonic()
    record(analysis_id, "agent.started", node_id=node_id, agent_id=worker_id, payload={"worker": True, "input": summarize(input or {})})
    try:
        with trace_scope(analysis_id, node_id=node_id, agent_id=worker_id), use_live_llm_context(agent_id=worker_id, sub_phase_id=node_id):
            yield out
    except BaseException as exc:
        record(analysis_id, "agent.finished", node_id=node_id, agent_id=worker_id, payload={
            "worker": True,
            "status": "error",
            "duration_ms": int((time.monotonic() - started) * 1000),
            "output": {"status": "error", "summary": None, "unavailable_reason": f"{type(exc).__name__}: {exc}"[:1000], "claims": [], "claims_count": 0},
        })
        raise
    status = str(out.get("status") or "completed")
    record(analysis_id, "agent.finished", node_id=node_id, agent_id=worker_id, payload={
        "worker": True,
        "status": status,
        "duration_ms": int((time.monotonic() - started) * 1000),
        "output": {
            "status": status,
            "summary": out.get("summary"),
            "observations": summarize(out.get("result")) if "result" in out else {},
            "unavailable_reason": out.get("reason"),
            "claims": [],
            "claims_count": 0,
        },
    })


_MISSING = object()


class WorkerSpan:
    """
    Non-indenting form of worker_run for long pipeline code: start() records the worker's input
    and attributes logs/model calls to it; done()/fail() record its output. Spans left open by an
    exception are closed by close_open_spans() when the run ends.
    """

    def __init__(self, analysis_id: Optional[str], node_id: str, worker_key: str, input: Optional[Dict[str, Any]] = None):
        self.analysis_id = analysis_id
        self.node_id = node_id
        self.worker_id = worker_key if worker_key.startswith("worker.") else f"worker.{worker_key}"
        self.closed = analysis_id is None
        self._started = time.monotonic()
        self._scope_token = None
        self._llm_token = None
        self._scope: Optional[TraceScope] = None
        if self.closed:
            return
        try:
            self._open(input)
        except Exception:  # tracing must never break the audit
            logger.debug("worker span start failed for %s", self.worker_id, exc_info=True)
            self.closed = True

    def _open(self, input: Optional[Dict[str, Any]]) -> None:
        analysis_id, node_id = self.analysis_id, self.node_id
        # Pipeline workers run one after another: a span still open here was abandoned by an
        # exception the pipeline caught, so close it before attributing anything to this one.
        for stale in list(_OPEN_SPANS.get(str(analysis_id)) or [])[::-1]:
            stale._close("error", None, _MISSING, "Stopped by an error before it reported its output.")
        record(analysis_id, "agent.started", node_id=node_id, agent_id=self.worker_id, payload={"worker": True, "input": summarize(input or {})})
        _install_log_capture()
        self._scope = TraceScope(analysis_id=str(analysis_id), node_id=node_id, agent_id=self.worker_id)
        self._scope_token = _SCOPE.set(self._scope)
        try:
            from app.core.inference.llm_client import _LIVE_LLM_CTX
            self._llm_token = _LIVE_LLM_CTX.set({**(_LIVE_LLM_CTX.get() or {}), "agent_id": self.worker_id, "sub_phase_id": node_id})
        except Exception:
            self._llm_token = None
        _OPEN_SPANS.setdefault(str(analysis_id), []).append(self)

    def _close(self, status: str, summary: Any, result: Any, reason: Optional[str]) -> None:
        if self.closed:
            return
        self.closed = True
        try:
            self._finish(status, summary, result, reason)
        except Exception:  # tracing must never break the audit
            logger.debug("worker span close failed for %s", self.worker_id, exc_info=True)

    def _finish(self, status: str, summary: Any, result: Any, reason: Optional[str]) -> None:
        for var_name, token in (("scope", self._scope_token), ("llm", self._llm_token)):
            if token is None:
                continue
            try:
                if var_name == "scope":
                    _SCOPE.reset(token)
                else:
                    from app.core.inference.llm_client import _LIVE_LLM_CTX
                    _LIVE_LLM_CTX.reset(token)
            except (ValueError, RuntimeError):
                pass  # closed from another context (run teardown); nothing to restore
        if self._scope is not None:
            _flush_logs(self._scope)
        spans = _OPEN_SPANS.get(str(self.analysis_id)) or []
        if self in spans:
            spans.remove(self)
        record(self.analysis_id, "agent.finished", node_id=self.node_id, agent_id=self.worker_id, payload={
            "worker": True,
            "status": status,
            "duration_ms": int((time.monotonic() - self._started) * 1000),
            "output": {
                "status": status,
                "summary": summary,
                "observations": summarize(result) if result is not _MISSING else {},
                "unavailable_reason": reason,
                "claims": [],
                "claims_count": 0,
            },
        })

    def done(self, summary: Any = None, result: Any = _MISSING, status: str = "completed", reason: Optional[str] = None) -> None:
        self._close(status, summary, result, reason)

    def fail(self, exc: BaseException | str) -> None:
        self._close("error", None, _MISSING, str(exc)[:1000])

    def skip(self, reason: str) -> None:
        self._close("skipped", None, _MISSING, reason)


_OPEN_SPANS: Dict[str, List[WorkerSpan]] = {}


def start_worker(analysis_id: Optional[str], node_id: str, worker_key: str, input: Optional[Dict[str, Any]] = None) -> WorkerSpan:
    return WorkerSpan(analysis_id, node_id, worker_key, input)


def close_open_spans(analysis_id: str, reason: str = "The run stopped before this worker finished.") -> None:
    for span in list(_OPEN_SPANS.get(str(analysis_id)) or [])[::-1]:
        span._close("error", None, _MISSING, reason)
    _OPEN_SPANS.pop(str(analysis_id), None)


@contextlib.contextmanager
def spans_guard(analysis_id: str) -> Iterator[None]:
    """Close any worker span an exception left open when the run (or step) ends."""
    try:
        yield
    finally:
        close_open_spans(analysis_id)
