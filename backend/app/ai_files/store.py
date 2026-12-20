"""Storage for the AI files manager. Every query filters on (org_id, project_id).

* ``aif_settings``    – per project: what is managed, selection overrides, deployment targets, the published release.
* ``aif_releases``    – every generated bundle (robots.txt, llms.txt, llms-full.txt + policy + selection); never deleted.
* ``aif_deployments`` – every publish / rollback to every target, with its outcome.
* ``aif_validations`` – every live validation of the deployed files.
* ``aif_keys``        – keys the customer's edge, CMS or server uses to pull the published files (hash only).
"""
from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3
from app.db.compat import connect as db_connect
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Dict, Iterator, List, Optional

_SCHEMA = """
CREATE TABLE IF NOT EXISTS aif_settings (
    org_id TEXT NOT NULL, project_id TEXT NOT NULL, data_json TEXT NOT NULL, updated_at TEXT NOT NULL,
    PRIMARY KEY (org_id, project_id)
);
CREATE TABLE IF NOT EXISTS aif_releases (
    release_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL, version_no INTEGER NOT NULL,
    status TEXT NOT NULL, robots_txt TEXT, llms_txt TEXT, llms_full_txt TEXT, hashes_json TEXT NOT NULL,
    policy_json TEXT NOT NULL, selection_json TEXT NOT NULL, checks_json TEXT NOT NULL, source_json TEXT NOT NULL,
    base_release_id TEXT, note TEXT, created_by TEXT NOT NULL, created_at TEXT NOT NULL,
    approved_by TEXT, approved_at TEXT, review_note TEXT, published_at TEXT,
    UNIQUE (org_id, project_id, version_no)
);
CREATE INDEX IF NOT EXISTS idx_aif_releases ON aif_releases(org_id, project_id, version_no);
CREATE TABLE IF NOT EXISTS aif_deployments (
    deploy_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL, release_id TEXT NOT NULL,
    action TEXT NOT NULL, target TEXT NOT NULL, status TEXT NOT NULL, detail_json TEXT NOT NULL DEFAULT '{}',
    actor TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_aif_deploy ON aif_deployments(org_id, project_id, created_at);
CREATE TABLE IF NOT EXISTS aif_validations (
    validation_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL, expected_release_id TEXT,
    detected_release_id TEXT, status TEXT NOT NULL, drift INTEGER NOT NULL DEFAULT 0, trigger TEXT NOT NULL,
    results_json TEXT NOT NULL, actor TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_aif_validations ON aif_validations(org_id, project_id, created_at);
CREATE TABLE IF NOT EXISTS aif_keys (
    key_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL, key_hash TEXT NOT NULL UNIQUE,
    prefix TEXT NOT NULL, label TEXT, created_by TEXT NOT NULL, created_at TEXT NOT NULL, revoked_at TEXT, last_used_at TEXT
);
"""

DEFAULT_SETTINGS: Dict[str, Any] = {
    "manage_robots": True,
    "manage_llms": True,
    "manage_llms_full": True,
    "max_links": 60,
    "max_full_pages": 40,
    "overrides": {},          # url_key -> {include, optional, section, title, description}
    "extra_urls": [],
    "require_separate_approver": False,
    "validation_interval_hours": 24,
    "targets": {},            # target -> config (see deploy.TARGETS)
    "webhook_url": None,
    "published_release_id": None,
    "last_validation_at": None,
    "last_success_at": None,
    "last_validation_status": None,
}

_ready: set = set()
_lock = threading.Lock()


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


def sha(text: Optional[str]) -> Optional[str]:
    return None if text is None else hashlib.sha256(text.encode("utf-8")).hexdigest()


def db_path() -> str:
    from app.workspace.store import get_registry

    return get_registry().db_path


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    path = db_path()
    conn = db_connect(path, timeout=15)
    conn.row_factory = sqlite3.Row
    try:
        with _lock:
            if path not in _ready:
                conn.executescript(_SCHEMA)
                _ready.add(path)
        yield conn
        conn.commit()
    finally:
        conn.close()


def _row(r: Optional[sqlite3.Row]) -> Optional[Dict[str, Any]]:
    if r is None:
        return None
    d = dict(r)
    for k in list(d):
        if k.endswith("_json"):
            try:
                d[k[:-5]] = json.loads(d.pop(k) or "null")
            except ValueError:
                d[k[:-5]] = None
    if "drift" in d:
        d["drift"] = bool(d["drift"])
    return d


# ------------------------------------------------------------------------------ settings
def settings(org: str, pid: str) -> Dict[str, Any]:
    with connect() as c:
        r = c.execute("SELECT data_json FROM aif_settings WHERE org_id=? AND project_id=?", (org, pid)).fetchone()
    data = json.loads(r["data_json"]) if r else {}
    return {**json.loads(json.dumps(DEFAULT_SETTINGS)), **data}


def save_settings(org: str, pid: str, patch: Dict[str, Any]) -> Dict[str, Any]:
    merged = {**settings(org, pid), **{k: v for k, v in patch.items() if k in DEFAULT_SETTINGS}}
    with connect() as c:
        c.execute("INSERT OR REPLACE INTO aif_settings (org_id, project_id, data_json, updated_at) VALUES (?,?,?,?)",
                  (org, pid, json.dumps(merged), now()))
    return merged


def projects_with_published() -> List[Dict[str, Any]]:
    with connect() as c:
        rows = c.execute("SELECT org_id, project_id, data_json FROM aif_settings").fetchall()
    out = []
    for r in rows:
        data = {**DEFAULT_SETTINGS, **json.loads(r["data_json"])}
        if data.get("published_release_id"):
            out.append({"org_id": r["org_id"], "project_id": r["project_id"], "settings": data})
    return out


# ------------------------------------------------------------------------------ releases
_LIGHT = ("release_id, org_id, project_id, version_no, status, hashes_json, checks_json, source_json, base_release_id, note, "
          "created_by, created_at, approved_by, approved_at, review_note, published_at")


def add_release(org: str, pid: str, *, robots_txt: Optional[str], llms_txt: Optional[str], llms_full_txt: Optional[str],
                policy: Dict[str, Any], selection: Dict[str, Any], checks: Dict[str, Any], source: Dict[str, Any],
                actor: str, base_release_id: Optional[str] = None, note: Optional[str] = None) -> Dict[str, Any]:
    rid = new_id("aifr")
    from app.ai_files.livecheck import norm_hash

    hashes = {"robots_txt": sha(robots_txt), "llms_txt": sha(llms_txt), "llms_full_txt": sha(llms_full_txt),
              "robots_txt_norm": norm_hash(robots_txt), "llms_txt_norm": norm_hash(llms_txt),
              "llms_full_txt_norm": norm_hash(llms_full_txt)}
    with connect() as c:
        n = (c.execute("SELECT MAX(version_no) AS n FROM aif_releases WHERE org_id=? AND project_id=?", (org, pid)).fetchone()["n"] or 0) + 1
        c.execute(
            "INSERT INTO aif_releases (release_id, org_id, project_id, version_no, status, robots_txt, llms_txt, llms_full_txt, "
            "hashes_json, policy_json, selection_json, checks_json, source_json, base_release_id, note, created_by, created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (rid, org, pid, n, "draft", robots_txt, llms_txt, llms_full_txt, json.dumps(hashes), json.dumps(policy),
             json.dumps(selection), json.dumps(checks), json.dumps(source), base_release_id, note, actor, now()))
    return get_release(org, pid, rid)  # type: ignore[return-value]


def get_release(org: str, pid: str, rid: str) -> Optional[Dict[str, Any]]:
    with connect() as c:
        return _row(c.execute("SELECT * FROM aif_releases WHERE org_id=? AND project_id=? AND release_id=?", (org, pid, rid)).fetchone())


def releases(org: str, pid: str, limit: int = 100) -> List[Dict[str, Any]]:
    with connect() as c:
        rows = c.execute(f"SELECT {_LIGHT} FROM aif_releases WHERE org_id=? AND project_id=? ORDER BY version_no DESC LIMIT ?",
                         (org, pid, limit)).fetchall()
    return [_row(r) for r in rows]  # type: ignore[misc]


def all_hashes(org: str, pid: str) -> List[Dict[str, Any]]:
    with connect() as c:
        rows = c.execute("SELECT release_id, version_no, hashes_json FROM aif_releases WHERE org_id=? AND project_id=? ORDER BY version_no DESC",
                         (org, pid)).fetchall()
    return [_row(r) for r in rows]  # type: ignore[misc]


def update_release(org: str, pid: str, rid: str, **fields: Any) -> Dict[str, Any]:
    allowed = {"status", "approved_by", "approved_at", "review_note", "published_at", "note"}
    sets = {k: v for k, v in fields.items() if k in allowed}
    if sets:
        with connect() as c:
            c.execute(f"UPDATE aif_releases SET {', '.join(f'{k}=?' for k in sets)} WHERE org_id=? AND project_id=? AND release_id=?",
                      (*sets.values(), org, pid, rid))
    return get_release(org, pid, rid)  # type: ignore[return-value]


def supersede_published(org: str, pid: str, except_rid: str) -> None:
    with connect() as c:
        c.execute("UPDATE aif_releases SET status='superseded' WHERE org_id=? AND project_id=? AND status='published' AND release_id<>?",
                  (org, pid, except_rid))


# ------------------------------------------------------------------------------ deployments and validations
def add_deployment(org: str, pid: str, rid: str, action: str, target: str, status: str, detail: Dict[str, Any], actor: str) -> Dict[str, Any]:
    did = new_id("aifd")
    with connect() as c:
        c.execute("INSERT INTO aif_deployments VALUES (?,?,?,?,?,?,?,?,?,?)",
                  (did, org, pid, rid, action, target, status, json.dumps(detail), actor, now()))
        return _row(c.execute("SELECT * FROM aif_deployments WHERE deploy_id=?", (did,)).fetchone())  # type: ignore[return-value]


def deployments(org: str, pid: str, limit: int = 200) -> List[Dict[str, Any]]:
    with connect() as c:
        rows = c.execute("SELECT * FROM aif_deployments WHERE org_id=? AND project_id=? ORDER BY created_at DESC LIMIT ?",
                         (org, pid, limit)).fetchall()
    return [_row(r) for r in rows]  # type: ignore[misc]


def add_validation(org: str, pid: str, *, expected: Optional[str], detected: Optional[str], status: str, drift: bool,
                   trigger: str, results: Dict[str, Any], actor: str) -> Dict[str, Any]:
    vid = new_id("aifv")
    with connect() as c:
        c.execute("INSERT INTO aif_validations VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                  (vid, org, pid, expected, detected, status, 1 if drift else 0, trigger, json.dumps(results), actor, now()))
        return _row(c.execute("SELECT * FROM aif_validations WHERE validation_id=?", (vid,)).fetchone())  # type: ignore[return-value]


def validations(org: str, pid: str, limit: int = 50) -> List[Dict[str, Any]]:
    with connect() as c:
        rows = c.execute("SELECT * FROM aif_validations WHERE org_id=? AND project_id=? ORDER BY created_at DESC LIMIT ?",
                         (org, pid, limit)).fetchall()
    return [_row(r) for r in rows]  # type: ignore[misc]


# ------------------------------------------------------------------------------ pull keys
def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def create_key(org: str, pid: str, actor: str, label: Optional[str] = None) -> Dict[str, Any]:
    raw = "aif_" + secrets.token_urlsafe(32)
    kid = new_id("aifk")
    with connect() as c:
        c.execute("INSERT INTO aif_keys VALUES (?,?,?,?,?,?,?,?,?,?)",
                  (kid, org, pid, _hash(raw), raw[:10], (label or "")[:80] or None, actor, now(), None, None))
    return {"key_id": kid, "key": raw, "prefix": raw[:10]}


def keys(org: str, pid: str) -> List[Dict[str, Any]]:
    with connect() as c:
        rows = c.execute("SELECT key_id, prefix, label, created_by, created_at, revoked_at, last_used_at FROM aif_keys "
                         "WHERE org_id=? AND project_id=? ORDER BY created_at DESC", (org, pid)).fetchall()
    return [dict(r) for r in rows]


def revoke_key(org: str, pid: str, kid: str) -> bool:
    with connect() as c:
        return bool(c.execute("UPDATE aif_keys SET revoked_at=? WHERE org_id=? AND project_id=? AND key_id=? AND revoked_at IS NULL",
                              (now(), org, pid, kid)).rowcount)


def resolve_key(raw: Optional[str]) -> Optional[Dict[str, Any]]:
    if not raw or not raw.startswith("aif_"):
        return None
    with connect() as c:
        r = c.execute("SELECT * FROM aif_keys WHERE key_hash=? AND revoked_at IS NULL", (_hash(raw),)).fetchone()
        if r:
            c.execute("UPDATE aif_keys SET last_used_at=? WHERE key_id=?", (now(), r["key_id"]))
    return dict(r) if r else None
