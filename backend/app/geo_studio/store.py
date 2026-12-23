"""Persistence for the GEO Content Studio and Citation Outreach. Everything is scoped by (org_id, project_id)."""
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
CREATE TABLE IF NOT EXISTS gs_content (
    content_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL, title TEXT NOT NULL, format TEXT NOT NULL,
    target_prompt TEXT NOT NULL DEFAULT '', target_keyword TEXT NOT NULL DEFAULT '', market TEXT NOT NULL DEFAULT '',
    target_url TEXT, mode TEXT NOT NULL DEFAULT 'create', status TEXT NOT NULL, current_version INTEGER NOT NULL DEFAULT 0,
    approved_version INTEGER, published_version INTEGER, research_id TEXT, integration_id TEXT, published_url TEXT, published_at TEXT,
    created_by TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_gs_content ON gs_content(org_id, project_id, status);
CREATE TABLE IF NOT EXISTS gs_versions (
    content_id TEXT NOT NULL, version INTEGER NOT NULL, markdown TEXT NOT NULL, schema_jsonld TEXT NOT NULL DEFAULT '',
    sha256 TEXT NOT NULL, source TEXT NOT NULL, generation_json TEXT NOT NULL DEFAULT '{}', gates_json TEXT, gates_run_at TEXT,
    evidence_json TEXT NOT NULL DEFAULT '[]', note TEXT NOT NULL DEFAULT '', created_by TEXT NOT NULL, created_at TEXT NOT NULL,
    PRIMARY KEY (content_id, version)
);
CREATE TABLE IF NOT EXISTS gs_research (
    research_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL, content_id TEXT, request_json TEXT NOT NULL,
    result_json TEXT NOT NULL, created_by TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS gs_reviews (
    review_id TEXT PRIMARY KEY, content_id TEXT NOT NULL, org_id TEXT NOT NULL, project_id TEXT NOT NULL, version INTEGER NOT NULL,
    sha256 TEXT NOT NULL, action TEXT NOT NULL, from_status TEXT NOT NULL, to_status TEXT NOT NULL, actor TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '', detail_json TEXT NOT NULL DEFAULT '{}', at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_gs_reviews ON gs_reviews(content_id, at);
CREATE TABLE IF NOT EXISTS gs_publishes (
    publish_id TEXT PRIMARY KEY, content_id TEXT NOT NULL, org_id TEXT NOT NULL, project_id TEXT NOT NULL, version INTEGER NOT NULL,
    integration_id TEXT NOT NULL, provider TEXT NOT NULL, operation TEXT NOT NULL, status TEXT NOT NULL, scheduled_for TEXT,
    published_url TEXT, target_resource TEXT, message TEXT, rollback_supported INTEGER NOT NULL DEFAULT 0, verification_json TEXT,
    result_json TEXT NOT NULL DEFAULT '{}', credits_charged INTEGER NOT NULL DEFAULT 0, created_by TEXT NOT NULL, created_at TEXT NOT NULL,
    executed_at TEXT, rolled_back_at TEXT, rolled_back_by TEXT
);
CREATE INDEX IF NOT EXISTS idx_gs_pub ON gs_publishes(org_id, project_id, status, scheduled_for);
CREATE TABLE IF NOT EXISTS gs_campaigns (
    campaign_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL, name TEXT NOT NULL, goal TEXT NOT NULL DEFAULT '',
    outreach_type TEXT NOT NULL, our_url TEXT, status TEXT NOT NULL DEFAULT 'open', follow_up_days INTEGER NOT NULL DEFAULT 7,
    max_follow_ups INTEGER NOT NULL DEFAULT 1, created_by TEXT NOT NULL, created_at TEXT NOT NULL, closed_at TEXT, closed_reason TEXT
);
CREATE TABLE IF NOT EXISTS gs_prospects (
    prospect_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL, campaign_id TEXT, domain TEXT NOT NULL,
    url TEXT, title TEXT NOT NULL DEFAULT '', kind TEXT NOT NULL, status TEXT NOT NULL, score REAL, factors_json TEXT NOT NULL DEFAULT '{}',
    reasons_json TEXT NOT NULL DEFAULT '[]', evidence_json TEXT NOT NULL DEFAULT '[]', contacts_json TEXT NOT NULL DEFAULT '[]',
    inspection_json TEXT, our_url TEXT, published_url TEXT, verification_json TEXT, do_not_contact INTEGER NOT NULL DEFAULT 0,
    discovered_at TEXT NOT NULL, updated_at TEXT NOT NULL, UNIQUE (org_id, project_id, domain)
);
CREATE INDEX IF NOT EXISTS idx_gs_prospects ON gs_prospects(org_id, project_id, status);
CREATE TABLE IF NOT EXISTS gs_messages (
    message_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL, prospect_id TEXT NOT NULL, campaign_id TEXT,
    kind TEXT NOT NULL, outreach_type TEXT NOT NULL, subject TEXT NOT NULL, body TEXT NOT NULL, evidence_json TEXT NOT NULL DEFAULT '[]',
    validation_json TEXT NOT NULL DEFAULT '{}', generation_json TEXT NOT NULL DEFAULT '{}', status TEXT NOT NULL, to_email TEXT,
    approved_by TEXT, approved_at TEXT, sent_at TEXT, delivery_status TEXT, delivery_detail TEXT, follow_up_at TEXT,
    created_by TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_gs_msg ON gs_messages(org_id, project_id, status);
CREATE TABLE IF NOT EXISTS gs_contact_log (
    event_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL, prospect_id TEXT NOT NULL, kind TEXT NOT NULL,
    summary TEXT NOT NULL, detail_json TEXT NOT NULL DEFAULT '{}', actor TEXT NOT NULL, at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_gs_log ON gs_contact_log(org_id, project_id, prospect_id, at);
CREATE TABLE IF NOT EXISTS gs_authorisations (
    auth_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL, authorised_by TEXT NOT NULL, sender_name TEXT NOT NULL,
    reply_to TEXT NOT NULL, postal_address TEXT NOT NULL DEFAULT '', outreach_types_json TEXT NOT NULL, daily_limit INTEGER NOT NULL,
    statement TEXT NOT NULL, authorised_at TEXT NOT NULL, revoked_at TEXT, revoked_by TEXT
);
CREATE TABLE IF NOT EXISTS gs_audit (
    audit_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL, subject_id TEXT, actor TEXT NOT NULL, action TEXT NOT NULL,
    detail_json TEXT NOT NULL DEFAULT '{}', at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_gs_audit ON gs_audit(org_id, project_id, at DESC);
"""


def now(dt: Optional[datetime] = None) -> str:
    return (dt or datetime.now(timezone.utc)).isoformat(timespec="seconds")


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


def sha(text: str) -> str:
    return hashlib.sha256((text or "").encode()).hexdigest()


class _Conn:
    def __enter__(self) -> sqlite3.Connection:
        path = get_registry().db_path
        self.c = db_connect(path, timeout=20, isolation_level=None)
        self.c.row_factory = sqlite3.Row
        self.c.execute("PRAGMA busy_timeout=20000")
        ensure_schema(self.c, path, "geo_studio", _SCHEMA)
        return self.c

    def __exit__(self, *exc: Any) -> None:
        self.c.close()


def conn() -> _Conn:
    return _Conn()


def j(v: Any) -> str:
    return json.dumps(v, default=str)


def lj(s: Optional[str], default: Any = None) -> Any:
    return default if s in (None, "") else json.loads(s)


def row(r: Optional[sqlite3.Row], json_cols: Sequence[str] = ()) -> Optional[Dict[str, Any]]:
    if r is None:
        return None
    out = dict(r)
    for c in json_cols:
        if c in out:
            out[c.removesuffix("_json")] = lj(out.pop(c), [] if c.endswith(("evidence_json", "reasons_json", "contacts_json")) else {})
    return out


def insert(table: str, data: Dict[str, Any]) -> None:
    cols = ", ".join(data)
    with conn() as c:
        c.execute(f"INSERT INTO {table} ({cols}) VALUES ({', '.join('?' * len(data))})", tuple(data.values()))


def update(table: str, key: str, key_value: str, data: Dict[str, Any], where: str = "", args: Sequence[Any] = ()) -> int:
    sets = ", ".join(f"{k}=?" for k in data)
    with conn() as c:
        return c.execute(f"UPDATE {table} SET {sets} WHERE {key}=?{(' AND ' + where) if where else ''}",
                         (*data.values(), key_value, *args)).rowcount


def select(sql: str, args: Sequence[Any] = (), json_cols: Sequence[str] = ()) -> List[Dict[str, Any]]:
    with conn() as c:
        return [row(r, json_cols) for r in c.execute(sql, tuple(args)).fetchall()]  # type: ignore[misc]


def one(sql: str, args: Sequence[Any] = (), json_cols: Sequence[str] = ()) -> Optional[Dict[str, Any]]:
    rows = select(sql, args, json_cols)
    return rows[0] if rows else None


def audit(org: str, pid: str, actor: str, action: str, subject_id: Optional[str] = None, detail: Optional[Dict[str, Any]] = None) -> None:
    insert("gs_audit", {"audit_id": new_id("aud"), "org_id": org, "project_id": pid, "subject_id": subject_id, "actor": actor or "system",
                        "action": action, "detail_json": j(detail or {}), "at": now()})


def audit_log(org: str, pid: str, subject_id: Optional[str] = None, limit: int = 200) -> List[Dict[str, Any]]:
    q, a = "SELECT * FROM gs_audit WHERE org_id=? AND project_id=?", [org, pid]
    if subject_id:
        q += " AND subject_id=?"
        a.append(subject_id)
    return select(q + " ORDER BY at DESC, rowid DESC LIMIT ?", (*a, limit), ("detail_json",))
