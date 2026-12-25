"""Storage for agency mode, pitch workspaces, jobs, usage, reports and conversions (registry database)."""
from __future__ import annotations

import hashlib
import json
import sqlite3
from app.db.compat import connect as db_connect
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence

from app.workspace.db_schema import ensure_schema
from app.workspace.store import get_registry

_SCHEMA = """
CREATE TABLE IF NOT EXISTS ap_agencies (
    org_id TEXT PRIMARY KEY, mode TEXT NOT NULL DEFAULT 'STANDARD', caps_json TEXT NOT NULL DEFAULT '{}',
    branding_json TEXT NOT NULL DEFAULT '{}', updated_by TEXT, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ap_pitches (
    pitch_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL UNIQUE, prospect_name TEXT NOT NULL,
    website TEXT NOT NULL, contact_name TEXT NOT NULL DEFAULT '', contact_email TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL, capabilities_json TEXT NOT NULL, engines_json TEXT NOT NULL, quotas_json TEXT NOT NULL,
    prompts_json TEXT NOT NULL DEFAULT '[]', competitors_json TEXT NOT NULL DEFAULT '[]', analysis_ids_json TEXT NOT NULL DEFAULT '[]',
    created_by TEXT NOT NULL, created_at TEXT NOT NULL, expires_at TEXT NOT NULL, expired_at TEXT, purge_after TEXT, purged_at TEXT,
    converted_at TEXT, converted_by TEXT, updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ap_pitches ON ap_pitches(org_id, status, expires_at);
CREATE TABLE IF NOT EXISTS ap_jobs (
    job_id TEXT PRIMARY KEY, pitch_id TEXT NOT NULL, org_id TEXT NOT NULL, capability TEXT NOT NULL, status TEXT NOT NULL,
    params_json TEXT NOT NULL DEFAULT '{}', result_json TEXT NOT NULL DEFAULT '{}', error TEXT, est_cost_usd REAL NOT NULL DEFAULT 0,
    pages INTEGER NOT NULL DEFAULT 0, created_by TEXT NOT NULL, created_at TEXT NOT NULL, started_at TEXT, finished_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_ap_jobs ON ap_jobs(pitch_id, status);
CREATE TABLE IF NOT EXISTS ap_usage (
    usage_id TEXT PRIMARY KEY, pitch_id TEXT NOT NULL, org_id TEXT NOT NULL, kind TEXT NOT NULL, units INTEGER NOT NULL,
    cost_usd REAL NOT NULL DEFAULT 0, cost_basis TEXT NOT NULL DEFAULT 'estimate', job_id TEXT, at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ap_usage ON ap_usage(pitch_id, kind);
CREATE TABLE IF NOT EXISTS ap_reports (
    report_id TEXT PRIMARY KEY, pitch_id TEXT NOT NULL, org_id TEXT NOT NULL, title TEXT NOT NULL, prospect_name TEXT NOT NULL,
    branding_json TEXT NOT NULL, sections_json TEXT NOT NULL, token_hash TEXT UNIQUE, token_enc TEXT, expires_at TEXT NOT NULL,
    revoked_at TEXT, revoked_reason TEXT, views INTEGER NOT NULL DEFAULT 0, last_viewed_at TEXT, created_by TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ap_reports ON ap_reports(pitch_id);
CREATE TABLE IF NOT EXISTS ap_conversions (
    conversion_id TEXT PRIMARY KEY, pitch_id TEXT NOT NULL, org_id TEXT NOT NULL, project_id TEXT NOT NULL, converted_by TEXT NOT NULL,
    plan TEXT NOT NULL DEFAULT '', deal_value REAL, currency TEXT NOT NULL DEFAULT 'USD', notes TEXT NOT NULL DEFAULT '',
    kept_json TEXT NOT NULL DEFAULT '{}', at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ap_events (
    event_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, pitch_id TEXT, actor TEXT NOT NULL, action TEXT NOT NULL,
    detail_json TEXT NOT NULL DEFAULT '{}', at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ap_events ON ap_events(org_id, pitch_id, at);
"""
JSON_COLS = {"caps_json", "branding_json", "capabilities_json", "engines_json", "quotas_json", "prompts_json", "competitors_json",
             "analysis_ids_json", "params_json", "result_json", "sections_json", "kept_json", "detail_json"}


def now(dt: Optional[datetime] = None) -> str:
    return (dt or datetime.now(timezone.utc)).isoformat(timespec="seconds")


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class _Conn:
    def __enter__(self) -> sqlite3.Connection:
        path = get_registry().db_path
        self.c = db_connect(path, timeout=20, isolation_level=None)
        self.c.row_factory = sqlite3.Row
        self.c.execute("PRAGMA busy_timeout=20000")
        ensure_schema(self.c, path, "agency_pitch", _SCHEMA)
        return self.c

    def __exit__(self, *exc: Any) -> None:
        self.c.close()


def conn() -> _Conn:
    return _Conn()


def _row(r: sqlite3.Row) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for k in r.keys():
        v = r[k]
        if k in JSON_COLS:
            try:
                out[k[:-5]] = json.loads(v) if v else ({} if k not in ("prompts_json", "competitors_json", "analysis_ids_json", "capabilities_json", "engines_json") else [])
            except ValueError:
                out[k[:-5]] = None
        else:
            out[k] = v
    return out


def j(v: Any) -> str:
    return json.dumps(v, default=str)


def select(sql: str, args: Sequence[Any] = ()) -> List[Dict[str, Any]]:
    with conn() as c:
        return [_row(r) for r in c.execute(sql, tuple(args)).fetchall()]


def one(sql: str, args: Sequence[Any] = ()) -> Optional[Dict[str, Any]]:
    rows = select(sql, args)
    return rows[0] if rows else None


def insert(table: str, data: Dict[str, Any]) -> None:
    with conn() as c:
        c.execute(f"INSERT INTO {table} ({', '.join(data)}) VALUES ({', '.join('?' for _ in data)})", tuple(data.values()))


def update(table: str, key: str, value: str, data: Dict[str, Any], where: str = "", args: Sequence[Any] = ()) -> int:
    with conn() as c:
        cur = c.execute(f"UPDATE {table} SET {', '.join(f'{k}=?' for k in data)} WHERE {key}=?" + (f" AND {where}" if where else ""),
                        (*data.values(), value, *args))
        return cur.rowcount


def event(org: str, pitch_id: Optional[str], actor: str, action: str, detail: Optional[Dict[str, Any]] = None) -> None:
    insert("ap_events", {"event_id": new_id("evt"), "org_id": org, "pitch_id": pitch_id, "actor": actor or "system", "action": action,
                         "detail_json": j(detail or {}), "at": now()})
