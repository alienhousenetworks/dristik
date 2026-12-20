"""Persistence for the Business Intelligence Layer.

- ``bi_blackboard_entries``: append-only, versioned namespace writes per audit (Part 10).
- ``bi_canonical_profiles``: immutable canonical profiles, versioned per (org, domain); downstream
  agents read them only through ``get_canonical`` (the versioned interface).
- ``bi_page_classifications``: page classification cache keyed by content hash + prompt version, so
  unchanged pages are not re-classified between audits (Part 11).
- ``bi_agent_runs``: per-agent run log (evidence IDs sent, model tier, attempts, status, errors,
  timings) for replay and debugging (Part 11). Prompts and raw model calls are logged by the model
  router's own LLM call log.
"""
from __future__ import annotations

import json
import sqlite3
from app.db.compat import connect as db_connect
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Dict, Iterator, List, Optional

_SCHEMA = """
CREATE TABLE IF NOT EXISTS bi_blackboard_entries (
    audit_id TEXT NOT NULL,
    namespace TEXT NOT NULL,
    version INTEGER NOT NULL,
    writer TEXT NOT NULL,
    crawl_id TEXT,
    written_at TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    PRIMARY KEY (audit_id, namespace, version)
);
CREATE TABLE IF NOT EXISTS bi_canonical_profiles (
    profile_id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    domain TEXT NOT NULL,
    version INTEGER NOT NULL,
    audit_id TEXT NOT NULL,
    crawl_id TEXT,
    mode TEXT NOT NULL,
    prompt_version TEXT,
    schema_version TEXT,
    created_at TEXT NOT NULL,
    profile_json TEXT NOT NULL,
    validator_json TEXT,
    UNIQUE (org_id, domain, version)
);
CREATE INDEX IF NOT EXISTS idx_bi_profiles ON bi_canonical_profiles(org_id, domain, version DESC);
CREATE TABLE IF NOT EXISTS bi_page_classifications (
    content_hash TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    url TEXT,
    classification_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (content_hash, prompt_version)
);
CREATE TABLE IF NOT EXISTS bi_agent_runs (
    run_id TEXT PRIMARY KEY,
    audit_id TEXT NOT NULL,
    agent_id TEXT NOT NULL,
    task_mode TEXT NOT NULL,
    model_tier TEXT,
    status TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    repair_attempts INTEGER NOT NULL DEFAULT 0,
    started_at TEXT NOT NULL,
    finished_at TEXT NOT NULL,
    input_evidence_ids_json TEXT,
    errors_json TEXT,
    token_usage_json TEXT
);
CREATE INDEX IF NOT EXISTS idx_bi_runs ON bi_agent_runs(audit_id, agent_id);
"""

_lock = threading.Lock()
_migrated: set = set()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def db_path() -> str:
    from app.workspace.store import get_registry

    return get_registry().db_path


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    path = db_path()
    conn = db_connect(path, timeout=15)
    conn.row_factory = sqlite3.Row
    try:
        if path not in _migrated:
            with _lock:
                conn.executescript(_SCHEMA)
                _migrated.add(path)
        yield conn
        conn.commit()
    finally:
        conn.close()


def _dumps(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)


# ------------------------------------------------------------------ blackboard
def append_blackboard(entry: Dict[str, Any]) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO bi_blackboard_entries (audit_id, namespace, version, writer, crawl_id, written_at, payload_json)"
            " VALUES (?,?,?,?,?,?,?)",
            (entry["audit_id"], entry["namespace"], entry["version"], entry["writer"], entry.get("crawl_id"),
             entry["written_at"], _dumps(entry["payload"])),
        )


def latest_blackboard_version(audit_id: str, namespace: str) -> int:
    with connect() as conn:
        row = conn.execute("SELECT MAX(version) AS v FROM bi_blackboard_entries WHERE audit_id=? AND namespace=?",
                           (audit_id, namespace)).fetchone()
    return int(row["v"] or 0)


def read_blackboard(audit_id: str, namespace: str, version: Optional[int] = None) -> Optional[Dict[str, Any]]:
    q = "SELECT * FROM bi_blackboard_entries WHERE audit_id=? AND namespace=?"
    args: List[Any] = [audit_id, namespace]
    q += " AND version=?" if version else " ORDER BY version DESC LIMIT 1"
    if version:
        args.append(version)
    with connect() as conn:
        row = conn.execute(q, args).fetchone()
    if not row:
        return None
    return {"version": row["version"], "writer": row["writer"], "written_at": row["written_at"],
            "payload": json.loads(row["payload_json"])}


# ------------------------------------------------------------------ canonical profiles
def next_profile_version(org_id: str, domain: str) -> int:
    with connect() as conn:
        row = conn.execute("SELECT MAX(version) AS v FROM bi_canonical_profiles WHERE org_id=? AND domain=?",
                           (org_id or "", domain.lower())).fetchone()
    return int(row["v"] or 0) + 1


def save_canonical(org_id: str, domain: str, profile: Dict[str, Any], *, validator_summary: Optional[Dict[str, Any]] = None,
                   prompt_version: str = "", schema_version: str = "") -> Dict[str, Any]:
    """Write a profile immutably. The version is assigned here; an existing version is never replaced."""
    for _ in range(5):
        version = next_profile_version(org_id, domain)
        profile = {**profile, "profile_version": version}
        profile_id = f"bip_{uuid.uuid4().hex[:16]}"
        try:
            with connect() as conn:
                conn.execute(
                    "INSERT INTO bi_canonical_profiles (profile_id, org_id, domain, version, audit_id, crawl_id, mode,"
                    " prompt_version, schema_version, created_at, profile_json, validator_json)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    (profile_id, org_id or "", domain.lower(), version, profile.get("audit_id") or "",
                     profile.get("crawl_id") or "", profile.get("mode") or "full", prompt_version, schema_version,
                     _now(), _dumps(profile), _dumps(validator_summary or {})),
                )
            return {"profile_id": profile_id, "version": version, "profile": profile}
        except sqlite3.IntegrityError:
            continue  # concurrent writer took this version; take the next one
    raise RuntimeError("could not allocate a canonical profile version")


def get_canonical(org_id: str, domain: str, version: Optional[int] = None) -> Optional[Dict[str, Any]]:
    """Versioned read interface for downstream agents (latest when version is None)."""
    q = "SELECT * FROM bi_canonical_profiles WHERE org_id=? AND domain=?"
    args: List[Any] = [org_id or "", domain.lower()]
    q += " AND version=?" if version else " ORDER BY version DESC LIMIT 1"
    if version:
        args.append(int(version))
    with connect() as conn:
        row = conn.execute(q, args).fetchone()
    if not row:
        return None
    return {"profile_id": row["profile_id"], "version": row["version"], "audit_id": row["audit_id"],
            "mode": row["mode"], "created_at": row["created_at"], "profile": json.loads(row["profile_json"]),
            "validator_summary": json.loads(row["validator_json"] or "{}")}


def list_canonical_versions(org_id: str, domain: str) -> List[Dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute("SELECT profile_id, version, audit_id, mode, created_at FROM bi_canonical_profiles"
                            " WHERE org_id=? AND domain=? ORDER BY version DESC", (org_id or "", domain.lower())).fetchall()
    return [dict(r) for r in rows]


# ------------------------------------------------------------------ classification cache
def cached_classifications(content_hashes: List[str], prompt_version: str) -> Dict[str, Dict[str, Any]]:
    if not content_hashes:
        return {}
    out: Dict[str, Dict[str, Any]] = {}
    with connect() as conn:
        for i in range(0, len(content_hashes), 500):
            chunk = content_hashes[i:i + 500]
            rows = conn.execute(
                f"SELECT content_hash, classification_json FROM bi_page_classifications WHERE prompt_version=?"
                f" AND content_hash IN ({','.join('?' * len(chunk))})", [prompt_version, *chunk]).fetchall()
            out.update({r["content_hash"]: json.loads(r["classification_json"]) for r in rows})
    return out


def save_classifications(rows: List[Dict[str, Any]], prompt_version: str) -> None:
    if not rows:
        return
    with connect() as conn:
        conn.executemany(
            "INSERT OR REPLACE INTO bi_page_classifications (content_hash, prompt_version, url, classification_json, created_at)"
            " VALUES (?,?,?,?,?)",
            [(r["content_hash"], prompt_version, r.get("url"), _dumps(r["classification"]), _now()) for r in rows],
        )


# ------------------------------------------------------------------ run log
def log_agent_run(run: Dict[str, Any]) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO bi_agent_runs (run_id, audit_id, agent_id, task_mode, model_tier, status, attempts,"
            " repair_attempts, started_at, finished_at, input_evidence_ids_json, errors_json, token_usage_json)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (run["run_id"], run["audit_id"], run["agent_id"], run.get("task_mode") or "main", run.get("model_tier"),
             run.get("status") or "unknown", int(run.get("attempts") or 0), int(run.get("repair_attempts") or 0),
             run.get("started_at") or _now(), run.get("finished_at") or _now(),
             _dumps(run.get("input_evidence_ids") or []), _dumps(run.get("errors") or []),
             _dumps(run.get("token_usage") or {})),
        )


def agent_runs(audit_id: str) -> List[Dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM bi_agent_runs WHERE audit_id=? ORDER BY started_at", (audit_id,)).fetchall()
    return [dict(r) for r in rows]
