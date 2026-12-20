"""Persistence for source intelligence (same SQLite database as the workspace registry).

* ``source_domain_overrides``   manual corrections per project; they always win and persist.
* ``source_domain_classes``     the current classification per (project, domain) with method,
                                confidence, reason, evidence and review state.
* ``source_classification_events`` every change of category, with who/what made it.
* ``source_domain_profiles``    cached public metadata of a domain's home page (shared).
"""
from __future__ import annotations

import json
import sqlite3
from app.db.compat import connect as db_connect
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, Iterator, List, Optional

_SCHEMA = """
CREATE TABLE IF NOT EXISTS source_domain_overrides (
    org_id TEXT NOT NULL,
    project_id TEXT NOT NULL,
    domain TEXT NOT NULL,
    category TEXT NOT NULL,
    competitor_name TEXT,
    note TEXT,
    created_by TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (org_id, project_id, domain)
);
CREATE TABLE IF NOT EXISTS source_domain_classes (
    org_id TEXT NOT NULL,
    project_id TEXT NOT NULL,
    domain TEXT NOT NULL,
    category TEXT NOT NULL,
    method TEXT NOT NULL,
    confidence REAL NOT NULL,
    reason TEXT,
    evidence_json TEXT,
    suggestion TEXT,
    needs_review INTEGER NOT NULL DEFAULT 0,
    reviewed_by TEXT,
    reviewed_at TEXT,
    classified_at TEXT NOT NULL,
    PRIMARY KEY (org_id, project_id, domain)
);
CREATE INDEX IF NOT EXISTS idx_sdc_review ON source_domain_classes(org_id, project_id, needs_review, category);
CREATE TABLE IF NOT EXISTS source_classification_events (
    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    org_id TEXT NOT NULL,
    project_id TEXT NOT NULL,
    domain TEXT NOT NULL,
    from_category TEXT,
    to_category TEXT NOT NULL,
    method TEXT NOT NULL,
    actor TEXT,
    note TEXT,
    at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sce ON source_classification_events(org_id, project_id, domain, at);
CREATE TABLE IF NOT EXISTS source_domain_profiles (
    domain TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    http_status INTEGER,
    final_url TEXT,
    title TEXT,
    site_name TEXT,
    description TEXT,
    og_type TEXT,
    generator TEXT,
    lang TEXT,
    schema_types_json TEXT,
    text_sample TEXT,
    error TEXT,
    fetched_at TEXT NOT NULL
);
"""

_migrated: set = set()
_lock = threading.Lock()


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    from app.ai_visibility.store import db_path

    path = db_path()
    conn = db_connect(path, timeout=15)
    conn.row_factory = sqlite3.Row
    try:
        with _lock:
            if path not in _migrated:
                conn.executescript(_SCHEMA)
                conn.commit()
                _migrated.add(path)
        yield conn
        conn.commit()
    finally:
        conn.close()


# ------------------------------------------------------------------------------ overrides
def overrides(org_id: str, project_id: str) -> Dict[str, Dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM source_domain_overrides WHERE org_id = ? AND project_id = ?",
                            (org_id, project_id)).fetchall()
    return {r["domain"]: dict(r) for r in rows}


def set_override(org_id: str, project_id: str, domain: str, category: str, *, actor: str, note: str = "",
                 competitor_name: str = "") -> Dict[str, Any]:
    ts = now_iso()
    with connect() as conn:
        conn.execute(
            "INSERT INTO source_domain_overrides (org_id, project_id, domain, category, competitor_name, note, created_by, "
            "created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(org_id, project_id, domain) DO UPDATE "
            "SET category = excluded.category, competitor_name = excluded.competitor_name, note = excluded.note, "
            "created_by = excluded.created_by, updated_at = excluded.updated_at",
            (org_id, project_id, domain, category, competitor_name or None, note or None, actor, ts, ts))
    return overrides(org_id, project_id)[domain]


def delete_override(org_id: str, project_id: str, domain: str) -> bool:
    with connect() as conn:
        cur = conn.execute("DELETE FROM source_domain_overrides WHERE org_id = ? AND project_id = ? AND domain = ?",
                           (org_id, project_id, domain))
    return cur.rowcount > 0


# ------------------------------------------------------------------------------ classifications
def _class_row(r: sqlite3.Row) -> Dict[str, Any]:
    d = dict(r)
    d["evidence"] = json.loads(d.pop("evidence_json") or "{}")
    d["needs_review"] = bool(d["needs_review"])
    return d


def classes(org_id: str, project_id: str, domains: Optional[Iterable[str]] = None) -> Dict[str, Dict[str, Any]]:
    sql = "SELECT * FROM source_domain_classes WHERE org_id = ? AND project_id = ?"
    args: List[Any] = [org_id, project_id]
    wanted = list(domains) if domains is not None else None
    if wanted is not None:
        if not wanted:
            return {}
        sql += f" AND domain IN ({','.join('?' * len(wanted))})"
        args += wanted
    with connect() as conn:
        rows = conn.execute(sql, args).fetchall()
    return {r["domain"]: _class_row(r) for r in rows}


def save_class(org_id: str, project_id: str, domain: str, result: Dict[str, Any], *, actor: str = "system",
               keep_review: bool = True) -> Dict[str, Any]:
    """Store a classification; log an event when the category changes. A reviewed, unchanged
    classification stays reviewed."""
    prev = classes(org_id, project_id, [domain]).get(domain)
    ts = now_iso()
    reviewed_by = prev.get("reviewed_by") if prev and keep_review and prev["category"] == result["category"] else None
    reviewed_at = prev.get("reviewed_at") if reviewed_by else None
    needs_review = bool(result.get("needs_review")) and not reviewed_by
    with connect() as conn:
        conn.execute(
            "INSERT INTO source_domain_classes (org_id, project_id, domain, category, method, confidence, reason, "
            "evidence_json, suggestion, needs_review, reviewed_by, reviewed_at, classified_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(org_id, project_id, domain) DO UPDATE SET "
            "category = excluded.category, method = excluded.method, confidence = excluded.confidence, "
            "reason = excluded.reason, evidence_json = excluded.evidence_json, suggestion = excluded.suggestion, "
            "needs_review = excluded.needs_review, reviewed_by = excluded.reviewed_by, reviewed_at = excluded.reviewed_at, "
            "classified_at = excluded.classified_at",
            (org_id, project_id, domain, result["category"], result["method"], float(result["confidence"]),
             result.get("reason"), json.dumps(result.get("evidence") or {}, default=str), result.get("suggestion"),
             int(needs_review), reviewed_by, reviewed_at, ts))
        if not prev or prev["category"] != result["category"]:
            conn.execute(
                "INSERT INTO source_classification_events (org_id, project_id, domain, from_category, to_category, method, "
                "actor, note, at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (org_id, project_id, domain, prev["category"] if prev else None, result["category"], result["method"],
                 actor, result.get("reason"), ts))
    return classes(org_id, project_id, [domain])[domain]


def mark_reviewed(org_id: str, project_id: str, domain: str, actor: str) -> Optional[Dict[str, Any]]:
    with connect() as conn:
        conn.execute("UPDATE source_domain_classes SET needs_review = 0, reviewed_by = ?, reviewed_at = ? "
                     "WHERE org_id = ? AND project_id = ? AND domain = ?", (actor, now_iso(), org_id, project_id, domain))
    return classes(org_id, project_id, [domain]).get(domain)


def events(org_id: str, project_id: str, domain: Optional[str] = None, limit: int = 200) -> List[Dict[str, Any]]:
    sql = "SELECT * FROM source_classification_events WHERE org_id = ? AND project_id = ?"
    args: List[Any] = [org_id, project_id]
    if domain:
        sql += " AND domain = ?"
        args.append(domain)
    with connect() as conn:
        rows = conn.execute(sql + " ORDER BY at DESC, event_id DESC LIMIT ?", args + [limit]).fetchall()
    return [dict(r) for r in rows]


# ------------------------------------------------------------------------------ profiles
def profiles(domains: Iterable[str]) -> Dict[str, Dict[str, Any]]:
    wanted = list(dict.fromkeys(domains))
    if not wanted:
        return {}
    with connect() as conn:
        rows = conn.execute(f"SELECT * FROM source_domain_profiles WHERE domain IN ({','.join('?' * len(wanted))})",
                            wanted).fetchall()
    out = {}
    for r in rows:
        d = dict(r)
        d["schema_types"] = json.loads(d.pop("schema_types_json") or "[]")
        out[d["domain"]] = d
    return out


def save_profile(domain: str, profile: Dict[str, Any]) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO source_domain_profiles (domain, status, http_status, final_url, title, site_name, "
            "description, og_type, generator, lang, schema_types_json, text_sample, error, fetched_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (domain, profile.get("status") or "error", profile.get("http_status"), profile.get("final_url"),
             profile.get("title"), profile.get("site_name"), profile.get("description"), profile.get("og_type"),
             profile.get("generator"), profile.get("lang"), json.dumps(profile.get("schema_types") or []),
             (profile.get("text_sample") or "")[:4000], profile.get("error"), now_iso()))
