"""Storage for BI: analyst sessions and turns, saved queries, saved reports, share links, exports, the query log
and the organisation's data-access policy. Every row is keyed by org_id (and project_id where it has one)."""
from __future__ import annotations

import hashlib
import json
import sqlite3
from app.db.compat import connect as db_connect
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Dict, Iterator, List, Optional, Sequence

_SCHEMA = """
CREATE TABLE IF NOT EXISTS bi_sessions (
    session_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL, user_id TEXT NOT NULL, title TEXT NOT NULL,
    context_json TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_bi_sessions ON bi_sessions(org_id, project_id, user_id, updated_at DESC);
CREATE TABLE IF NOT EXISTS bi_turns (
    turn_id TEXT PRIMARY KEY, session_id TEXT NOT NULL, org_id TEXT NOT NULL, seq INTEGER NOT NULL, question TEXT NOT NULL,
    intent TEXT NOT NULL, interpreter TEXT NOT NULL, plan_json TEXT, answer_json TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_bi_turns ON bi_turns(session_id, seq);
CREATE TABLE IF NOT EXISTS bi_saved_queries (
    query_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL, title TEXT NOT NULL, question TEXT,
    plan_json TEXT NOT NULL, chart_json TEXT NOT NULL DEFAULT '{}', created_by TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_bi_saved ON bi_saved_queries(org_id, project_id, updated_at DESC);
CREATE TABLE IF NOT EXISTS bi_reports (
    report_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL, title TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
    widgets_json TEXT NOT NULL, created_by TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, updated_by TEXT);
CREATE INDEX IF NOT EXISTS idx_bi_reports ON bi_reports(org_id, project_id, updated_at DESC);
CREATE TABLE IF NOT EXISTS bi_shares (
    share_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL, report_id TEXT NOT NULL, title TEXT NOT NULL,
    snapshot_json TEXT NOT NULL, token_hash TEXT UNIQUE, token_enc TEXT, expires_at TEXT NOT NULL, revoked_at TEXT,
    views INTEGER NOT NULL DEFAULT 0, last_viewed_at TEXT, created_by TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_bi_shares ON bi_shares(org_id, project_id, report_id);
CREATE TABLE IF NOT EXISTS bi_exports (
    export_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL, kind TEXT NOT NULL, format TEXT NOT NULL,
    title TEXT NOT NULL, ref_id TEXT, status TEXT NOT NULL, error TEXT, filename TEXT, media_type TEXT, size_bytes INTEGER,
    content BLOB, rows INTEGER, created_by TEXT NOT NULL, created_at TEXT NOT NULL, expires_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_bi_exports ON bi_exports(org_id, project_id, created_at DESC);
CREATE TABLE IF NOT EXISTS bi_query_log (
    log_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL, user_id TEXT NOT NULL, source TEXT NOT NULL,
    question TEXT, plan_json TEXT, status TEXT NOT NULL, error TEXT, rows INTEGER, datasets_json TEXT NOT NULL DEFAULT '[]',
    duration_ms INTEGER, created_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_bi_log ON bi_query_log(org_id, project_id, created_at DESC);
CREATE TABLE IF NOT EXISTS bi_settings (
    org_id TEXT PRIMARY KEY, sensitive_roles_json TEXT NOT NULL, analyst_llm INTEGER NOT NULL DEFAULT 1, updated_by TEXT, updated_at TEXT NOT NULL);
"""
_ready: set = set()
JSON_COLS = ("context", "plan", "answer", "chart", "widgets", "snapshot", "datasets", "sensitive_roles")


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def j(v: Any) -> str:
    return json.dumps(v, default=str)


@contextmanager
def conn() -> Iterator[sqlite3.Connection]:
    from app.workspace.store import get_registry

    path = get_registry().db_path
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


def _row(r: Optional[sqlite3.Row]) -> Optional[Dict[str, Any]]:
    if r is None:
        return None
    d = dict(r)
    for k in list(d):
        if k.endswith("_json"):
            base = k[:-5]
            try:
                d[base] = json.loads(d.pop(k) or "null")
            except ValueError:
                d[base] = None
    return d


def select(sql: str, args: Sequence[Any] = ()) -> List[Dict[str, Any]]:
    with conn() as c:
        return [_row(r) for r in c.execute(sql, tuple(args)).fetchall()]  # type: ignore[misc]


def one(sql: str, args: Sequence[Any] = ()) -> Optional[Dict[str, Any]]:
    with conn() as c:
        return _row(c.execute(sql, tuple(args)).fetchone())


def insert(table: str, data: Dict[str, Any]) -> None:
    cols = list(data)
    with conn() as c:
        c.execute(f"INSERT INTO {table} ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", tuple(data[k] for k in cols))


def update(table: str, key: str, value: str, data: Dict[str, Any], where: str = "", args: Sequence[Any] = ()) -> int:
    sets = ", ".join(f"{k}=?" for k in data)
    with conn() as c:
        return c.execute(f"UPDATE {table} SET {sets} WHERE {key}=?{' AND ' + where if where else ''}",
                         (*data.values(), value, *args)).rowcount


def delete(table: str, where: str, args: Sequence[Any]) -> int:
    with conn() as c:
        return c.execute(f"DELETE FROM {table} WHERE {where}", tuple(args)).rowcount


# ------------------------------------------------------------------------------ access policy
DEFAULT_SENSITIVE_ROLES = ["system_admin", "owner", "admin", "analyst"]
ALL_ROLES = ["system_admin", "owner", "admin", "analyst", "member", "auditor", "viewer"]


def settings(org: str) -> Dict[str, Any]:
    s = one("SELECT * FROM bi_settings WHERE org_id=?", (org,))
    if not s:
        return {"org_id": org, "sensitive_roles": list(DEFAULT_SENSITIVE_ROLES), "analyst_llm": True, "updated_by": None, "updated_at": None}
    s["analyst_llm"] = bool(s["analyst_llm"])
    return s


def save_settings(org: str, actor: str, *, sensitive_roles: Optional[List[str]] = None, analyst_llm: Optional[bool] = None) -> Dict[str, Any]:
    cur = settings(org)
    roles = cur["sensitive_roles"] if sensitive_roles is None else sensitive_roles
    bad = [r for r in roles if r not in ALL_ROLES]
    if bad:
        raise ValueError(f"Unknown role(s): {', '.join(bad)}.")
    roles = sorted(set(roles) | {"system_admin", "owner"})  # the account owner can never lock themselves out
    llm = cur["analyst_llm"] if analyst_llm is None else bool(analyst_llm)
    with conn() as c:
        c.execute("INSERT INTO bi_settings (org_id, sensitive_roles_json, analyst_llm, updated_by, updated_at) VALUES (?,?,?,?,?) "
                  "ON CONFLICT(org_id) DO UPDATE SET sensitive_roles_json=excluded.sensitive_roles_json, analyst_llm=excluded.analyst_llm, "
                  "updated_by=excluded.updated_by, updated_at=excluded.updated_at", (org, j(roles), int(llm), actor, now()))
    return settings(org)


def role_of(user: Any) -> str:
    r = getattr(user, "role", "") or ""
    return str(getattr(r, "value", r)).lower()
