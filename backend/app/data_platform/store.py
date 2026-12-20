"""Tables for the shared platform services, in the tenant registry database."""
from __future__ import annotations

import json
import sqlite3
from app.db.compat import connect as db_connect
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterator, List, Optional, Sequence

_SCHEMA = """
CREATE TABLE IF NOT EXISTS dp_ai_calls (
    call_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT, feature TEXT NOT NULL, workflow_id TEXT, execution_id TEXT,
    source TEXT NOT NULL, provider TEXT, model TEXT, capability TEXT, input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0, cached_tokens INTEGER NOT NULL DEFAULT 0, requests INTEGER NOT NULL DEFAULT 1,
    cache_hit INTEGER NOT NULL DEFAULT 0, cost_usd REAL, cost_basis TEXT NOT NULL, latency_ms REAL, status TEXT NOT NULL,
    error TEXT, created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_dp_ai_org ON dp_ai_calls(org_id, created_at);
CREATE INDEX IF NOT EXISTS idx_dp_ai_feat ON dp_ai_calls(org_id, feature, created_at);
CREATE INDEX IF NOT EXISTS idx_dp_ai_exec ON dp_ai_calls(execution_id);
CREATE TABLE IF NOT EXISTS dp_budgets (
    budget_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, scope TEXT NOT NULL, feature TEXT NOT NULL DEFAULT '*',
    period TEXT NOT NULL, limit_usd REAL, limit_calls INTEGER, limit_jobs INTEGER, max_concurrent INTEGER,
    enforcement TEXT NOT NULL DEFAULT 'block', warn_at_pct INTEGER NOT NULL DEFAULT 80, updated_by TEXT, updated_at TEXT NOT NULL,
    UNIQUE (org_id, scope, feature, period)
);
CREATE TABLE IF NOT EXISTS dp_locks (
    name TEXT PRIMARY KEY, owner TEXT NOT NULL, expires_at TEXT NOT NULL, acquired_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS dp_integrity_runs (
    run_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, started_at TEXT NOT NULL, finished_at TEXT, status TEXT NOT NULL,
    summary_json TEXT NOT NULL DEFAULT '{}', checks_json TEXT NOT NULL DEFAULT '[]', trigger TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_dp_int ON dp_integrity_runs(org_id, started_at);
CREATE TABLE IF NOT EXISTS dp_events (
    event_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, kind TEXT NOT NULL, subject TEXT, actor TEXT NOT NULL, detail_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_dp_ev ON dp_events(org_id, created_at);
"""
_ready: set = set()


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def later(**kw: float) -> str:
    return (datetime.now(timezone.utc) + timedelta(**kw)).isoformat(timespec="seconds")


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:20]}"


def db_path() -> str:
    from app.workspace.store import get_registry

    return get_registry().db_path


@contextmanager
def conn(path: Optional[str] = None) -> Iterator[sqlite3.Connection]:
    path = path or db_path()
    c = db_connect(path, timeout=15)
    c.row_factory = sqlite3.Row
    try:
        if path not in _ready:
            c.executescript(_SCHEMA)
            _ready.add(path)
        yield c
        c.commit()
    finally:
        c.close()


def _row(r: sqlite3.Row) -> Dict[str, Any]:
    out = dict(r)
    for k in list(out):
        if k.endswith("_json") and isinstance(out[k], str):
            try:
                out[k[:-5]] = json.loads(out.pop(k))
            except ValueError:
                pass
    return out


def select(sql: str, args: Sequence[Any] = ()) -> List[Dict[str, Any]]:
    with conn() as c:
        return [_row(r) for r in c.execute(sql, tuple(args)).fetchall()]


def one(sql: str, args: Sequence[Any] = ()) -> Optional[Dict[str, Any]]:
    rows = select(sql, args)
    return rows[0] if rows else None


def insert(table: str, data: Dict[str, Any]) -> None:
    cols = list(data)
    with conn() as c:
        c.execute(f"INSERT INTO {table} ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", [data[k] for k in cols])


def event(org: str, kind: str, actor: str, subject: Optional[str] = None, **detail: Any) -> None:
    insert("dp_events", {"event_id": new_id("dpe"), "org_id": org, "kind": kind, "subject": subject, "actor": actor,
                         "detail_json": json.dumps(detail, default=str), "created_at": now()})
