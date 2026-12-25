"""Agent Pages storage. Every table is keyed by (org_id, project_id); every query filters on both.

* ``axp_pages``      – one row per source URL, with the version currently deployed.
* ``axp_versions``   – every compiled artifact, never deleted (rollback needs them).
* ``axp_deployments``– every publish / invalidate / rollback / verification, with its outcome.
* ``axp_events``     – change detection: what changed on the source and what was done about it.
* ``axp_delivery``   – per page, bot, decision and day: how many requests were served or fell back.
* ``axp_keys``       – edge delivery keys (only a hash is stored).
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
from typing import Any, Dict, Iterator, List, Optional, Sequence

_SCHEMA = """
CREATE TABLE IF NOT EXISTS axp_pages (
    page_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL, url TEXT NOT NULL, url_key TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active', deployed_version_id TEXT, latest_version_id TEXT,
    source_status INTEGER, source_final_url TEXT, source_hash TEXT, last_checked_at TEXT, last_changed_at TEXT,
    check_interval_hours INTEGER NOT NULL DEFAULT 24, created_by TEXT NOT NULL, created_at TEXT NOT NULL,
    UNIQUE (org_id, project_id, url_key)
);
CREATE INDEX IF NOT EXISTS idx_axp_pages_key ON axp_pages(url_key);
CREATE TABLE IF NOT EXISTS axp_versions (
    version_id TEXT PRIMARY KEY, page_id TEXT NOT NULL, org_id TEXT NOT NULL, project_id TEXT NOT NULL,
    version_no INTEGER NOT NULL, origin TEXT NOT NULL, status TEXT NOT NULL, source_url TEXT NOT NULL,
    source_html_sha256 TEXT NOT NULL, content_hash TEXT NOT NULL, artifact_hash TEXT NOT NULL,
    clean_html TEXT NOT NULL, markdown TEXT NOT NULL, jsonld_json TEXT NOT NULL, metadata_json TEXT NOT NULL,
    extraction_json TEXT NOT NULL, report_json TEXT NOT NULL, tokens_json TEXT NOT NULL, validation_json TEXT NOT NULL,
    parity_json TEXT NOT NULL DEFAULT '{}', issues_json TEXT NOT NULL DEFAULT '[]', proposal_json TEXT,
    fact_review_json TEXT, base_version_id TEXT, created_by TEXT NOT NULL, created_at TEXT NOT NULL,
    approved_by TEXT, approved_at TEXT, review_note TEXT, published_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_axp_versions ON axp_versions(org_id, project_id, page_id, version_no);
CREATE TABLE IF NOT EXISTS axp_deployments (
    deploy_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL, page_id TEXT NOT NULL,
    version_id TEXT, action TEXT NOT NULL, target TEXT NOT NULL, status TEXT NOT NULL, detail_json TEXT NOT NULL DEFAULT '{}',
    actor TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_axp_deploy ON axp_deployments(org_id, project_id, page_id, created_at);
CREATE TABLE IF NOT EXISTS axp_events (
    event_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL, page_id TEXT NOT NULL,
    kind TEXT NOT NULL, detail_json TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_axp_events ON axp_events(org_id, project_id, created_at);
CREATE TABLE IF NOT EXISTS axp_delivery (
    org_id TEXT NOT NULL, project_id TEXT NOT NULL, page_id TEXT NOT NULL, day TEXT NOT NULL, bot TEXT NOT NULL,
    verification TEXT NOT NULL, decision TEXT NOT NULL, reason TEXT NOT NULL, requests INTEGER NOT NULL DEFAULT 0,
    last_at TEXT NOT NULL, PRIMARY KEY (org_id, project_id, page_id, day, bot, verification, decision, reason)
);
CREATE TABLE IF NOT EXISTS axp_settings (
    org_id TEXT NOT NULL, project_id TEXT NOT NULL, data_json TEXT NOT NULL, secrets_enc TEXT, updated_at TEXT NOT NULL,
    PRIMARY KEY (org_id, project_id)
);
CREATE TABLE IF NOT EXISTS axp_keys (
    key_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL, key_hash TEXT NOT NULL UNIQUE,
    prefix TEXT NOT NULL, created_by TEXT NOT NULL, created_at TEXT NOT NULL, revoked_at TEXT, last_used_at TEXT
);
"""

_ready: set = set()
_lock = threading.Lock()


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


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
    return d


def _rows(rs: Sequence[sqlite3.Row]) -> List[Dict[str, Any]]:
    return [_row(r) for r in rs]  # type: ignore[misc]


# ------------------------------------------------------------------------------ pages
def add_page(org: str, pid: str, url: str, url_key: str, interval: int, actor: str) -> Dict[str, Any]:
    page_id = new_id("axp")
    with connect() as c:
        c.execute("INSERT INTO axp_pages (page_id, org_id, project_id, url, url_key, check_interval_hours, created_by, created_at) VALUES (?,?,?,?,?,?,?,?)",
                  (page_id, org, pid, url, url_key, interval, actor, now()))
    return get_page(org, pid, page_id)  # type: ignore[return-value]


def get_page(org: str, pid: str, page_id: str) -> Optional[Dict[str, Any]]:
    with connect() as c:
        return _row(c.execute("SELECT * FROM axp_pages WHERE org_id=? AND project_id=? AND page_id=?", (org, pid, page_id)).fetchone())


def page_by_key(org: str, pid: str, url_key: str) -> Optional[Dict[str, Any]]:
    with connect() as c:
        return _row(c.execute("SELECT * FROM axp_pages WHERE org_id=? AND project_id=? AND url_key=?", (org, pid, url_key)).fetchone())


def pages(org: str, pid: str) -> List[Dict[str, Any]]:
    with connect() as c:
        return _rows(c.execute("SELECT * FROM axp_pages WHERE org_id=? AND project_id=? ORDER BY url", (org, pid)).fetchall())


def all_pages_due() -> List[Dict[str, Any]]:
    with connect() as c:
        rows = _rows(c.execute("SELECT * FROM axp_pages WHERE status='active' ORDER BY last_checked_at IS NOT NULL, last_checked_at").fetchall())
    t = datetime.now(timezone.utc)
    return [r for r in rows if not r.get("last_checked_at")
            or (t - datetime.fromisoformat(r["last_checked_at"])).total_seconds() >= r["check_interval_hours"] * 3600]


def update_page(org: str, pid: str, page_id: str, **fields: Any) -> None:
    allowed = {"status", "deployed_version_id", "latest_version_id", "source_status", "source_final_url", "source_hash",
               "last_checked_at", "last_changed_at", "check_interval_hours"}
    sets = {k: v for k, v in fields.items() if k in allowed}
    if sets:
        with connect() as c:
            c.execute(f"UPDATE axp_pages SET {', '.join(f'{k}=?' for k in sets)} WHERE org_id=? AND project_id=? AND page_id=?",
                      (*sets.values(), org, pid, page_id))


def delete_page(org: str, pid: str, page_id: str) -> bool:
    with connect() as c:
        n = c.execute("DELETE FROM axp_pages WHERE org_id=? AND project_id=? AND page_id=?", (org, pid, page_id)).rowcount
    return bool(n)


# ------------------------------------------------------------------------------ versions
_VCOLS = ("version_id", "page_id", "org_id", "project_id", "version_no", "origin", "status", "source_url", "source_html_sha256",
          "content_hash", "artifact_hash", "clean_html", "markdown", "jsonld_json", "metadata_json", "extraction_json",
          "report_json", "tokens_json", "validation_json", "parity_json", "issues_json", "proposal_json", "fact_review_json",
          "base_version_id", "created_by", "created_at")


def insert_version(org: str, pid: str, page_id: str, v: Dict[str, Any], actor: str) -> Dict[str, Any]:
    vid = new_id("ver")
    with connect() as c:
        n = c.execute("SELECT COALESCE(MAX(version_no), 0) FROM axp_versions WHERE org_id=? AND project_id=? AND page_id=?",
                      (org, pid, page_id)).fetchone()[0] + 1
        vals = {**v, "version_id": vid, "page_id": page_id, "org_id": org, "project_id": pid, "version_no": n,
                "created_by": actor, "created_at": now()}
        for k in ("jsonld", "metadata", "extraction", "report", "tokens", "validation", "parity", "issues", "proposal", "fact_review"):
            if k in vals:
                vals[f"{k}_json"] = json.dumps(vals.pop(k), default=str) if vals.get(k) is not None else (None if k in ("proposal", "fact_review") else "{}")
        c.execute(f"INSERT INTO axp_versions ({', '.join(_VCOLS)}) VALUES ({', '.join('?' * len(_VCOLS))})", [vals.get(k) for k in _VCOLS])
    return get_version(org, pid, vid)  # type: ignore[return-value]


def get_version(org: str, pid: str, vid: str) -> Optional[Dict[str, Any]]:
    with connect() as c:
        return _row(c.execute("SELECT * FROM axp_versions WHERE org_id=? AND project_id=? AND version_id=?", (org, pid, vid)).fetchone())


def versions(org: str, pid: str, page_id: str, *, light: bool = True) -> List[Dict[str, Any]]:
    cols = ("version_id, page_id, version_no, origin, status, source_url, content_hash, artifact_hash, tokens_json, validation_json, "
            "parity_json, created_by, created_at, approved_by, approved_at, review_note, published_at, base_version_id") if light else "*"
    with connect() as c:
        return _rows(c.execute(f"SELECT {cols} FROM axp_versions WHERE org_id=? AND project_id=? AND page_id=? ORDER BY version_no DESC",
                               (org, pid, page_id)).fetchall())


def update_version(org: str, pid: str, vid: str, **fields: Any) -> None:
    allowed = {"status", "approved_by", "approved_at", "review_note", "published_at", "fact_review_json", "parity_json"}
    sets = {k: (json.dumps(v) if k.endswith("_json") and not isinstance(v, str) else v) for k, v in fields.items() if k in allowed}
    if sets:
        with connect() as c:
            c.execute(f"UPDATE axp_versions SET {', '.join(f'{k}=?' for k in sets)} WHERE org_id=? AND project_id=? AND version_id=?",
                      (*sets.values(), org, pid, vid))


# ------------------------------------------------------------------------------ deployments & events
def add_deployment(org: str, pid: str, page_id: str, version_id: Optional[str], action: str, target: str, status: str,
                   detail: Dict[str, Any], actor: str) -> Dict[str, Any]:
    did = new_id("dep")
    with connect() as c:
        c.execute("INSERT INTO axp_deployments VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                  (did, org, pid, page_id, version_id, action, target, status, json.dumps(detail, default=str), actor, now()))
    return {"deploy_id": did, "page_id": page_id, "version_id": version_id, "action": action, "target": target, "status": status, "detail": detail}


def deployments(org: str, pid: str, page_id: Optional[str] = None, limit: int = 200) -> List[Dict[str, Any]]:
    q, args = "SELECT * FROM axp_deployments WHERE org_id=? AND project_id=?", [org, pid]
    if page_id:
        q += " AND page_id=?"
        args.append(page_id)
    with connect() as c:
        return _rows(c.execute(q + " ORDER BY created_at DESC LIMIT ?", (*args, limit)).fetchall())


def add_event(org: str, pid: str, page_id: str, kind: str, detail: Dict[str, Any]) -> None:
    with connect() as c:
        c.execute("INSERT INTO axp_events VALUES (?,?,?,?,?,?,?)", (new_id("evt"), org, pid, page_id, kind, json.dumps(detail, default=str), now()))


def events(org: str, pid: str, page_id: Optional[str] = None, limit: int = 200) -> List[Dict[str, Any]]:
    q, args = "SELECT * FROM axp_events WHERE org_id=? AND project_id=?", [org, pid]
    if page_id:
        q += " AND page_id=?"
        args.append(page_id)
    with connect() as c:
        return _rows(c.execute(q + " ORDER BY created_at DESC LIMIT ?", (*args, limit)).fetchall())


# ------------------------------------------------------------------------------ delivery log
def log_delivery(org: str, pid: str, page_id: str, bot: str, verification: str, decision: str, reason: str) -> None:
    t = now()
    with connect() as c:
        c.execute("""INSERT INTO axp_delivery VALUES (?,?,?,?,?,?,?,?,1,?)
                     ON CONFLICT(org_id, project_id, page_id, day, bot, verification, decision, reason)
                     DO UPDATE SET requests = requests + 1, last_at = excluded.last_at""",
                  (org, pid, page_id or "-", t[:10], bot or "-", verification, decision, reason or "-", t))


def delivery(org: str, pid: str, since_day: str) -> List[Dict[str, Any]]:
    with connect() as c:
        return _rows(c.execute("SELECT * FROM axp_delivery WHERE org_id=? AND project_id=? AND day>=? ORDER BY day",
                               (org, pid, since_day)).fetchall())


# ------------------------------------------------------------------------------ settings
DEFAULT_SETTINGS: Dict[str, Any] = {
    "enabled": False,                  # nothing is served to bots until the customer turns delivery on
    "allowed_operators": ["OpenAI", "Anthropic", "Perplexity", "Google", "Microsoft", "Apple", "Amazon", "DuckDuckGo", "Mistral"],
    "blocked_bots": [],
    "custom_ranges": {},               # {"ClaudeBot": ["192.0.2.0/24"]}: ranges the customer vouches for
    "allow_unverifiable": False,       # bots whose operator publishes no way to verify them are not served
    "serve_markdown_on_accept": True,  # a request that prefers text/markdown gets the Markdown artifact
    "auto_update": True, "auto_publish": False, "require_separate_approver": False,
    "check_interval_hours": 24, "freshness_max_hours": 72,
    "min_preservation": 90.0, "max_added_words": 25,
    "platform": None,                  # cloudflare | fastly | vercel | cloudfront
    "origin_url": None,                # CloudFront only: where the delivery endpoint fetches the normal page
    "edge_timeout_ms": 1500,
}


def settings(org: str, pid: str) -> Dict[str, Any]:
    with connect() as c:
        r = c.execute("SELECT data_json FROM axp_settings WHERE org_id=? AND project_id=?", (org, pid)).fetchone()
    return {**DEFAULT_SETTINGS, **(json.loads(r["data_json"]) if r else {})}


def save_settings(org: str, pid: str, data: Dict[str, Any]) -> Dict[str, Any]:
    merged = {**settings(org, pid), **{k: v for k, v in data.items() if k in DEFAULT_SETTINGS}}
    with connect() as c:
        c.execute("INSERT OR REPLACE INTO axp_settings (org_id, project_id, data_json, updated_at) VALUES (?,?,?,?)",
                  (org, pid, json.dumps(merged), now()))
    return merged


# ------------------------------------------------------------------------------ edge keys
def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def create_key(org: str, pid: str, actor: str) -> Dict[str, Any]:
    raw = "axp_" + secrets.token_urlsafe(32)
    kid = new_id("key")
    with connect() as c:
        c.execute("INSERT INTO axp_keys VALUES (?,?,?,?,?,?,?,?,?)", (kid, org, pid, _hash(raw), raw[:10], actor, now(), None, None))
    return {"key_id": kid, "key": raw, "prefix": raw[:10]}


def keys(org: str, pid: str) -> List[Dict[str, Any]]:
    with connect() as c:
        return _rows(c.execute("SELECT key_id, prefix, created_by, created_at, revoked_at, last_used_at FROM axp_keys WHERE org_id=? AND project_id=? ORDER BY created_at DESC",
                               (org, pid)).fetchall())


def revoke_key(org: str, pid: str, kid: str) -> bool:
    with connect() as c:
        return bool(c.execute("UPDATE axp_keys SET revoked_at=? WHERE org_id=? AND project_id=? AND key_id=? AND revoked_at IS NULL",
                              (now(), org, pid, kid)).rowcount)


def resolve_key(raw: str) -> Optional[Dict[str, Any]]:
    if not raw or not raw.startswith("axp_"):
        return None
    with connect() as c:
        r = c.execute("SELECT * FROM axp_keys WHERE key_hash=? AND revoked_at IS NULL", (_hash(raw),)).fetchone()
        if r:
            c.execute("UPDATE axp_keys SET last_used_at=? WHERE key_id=?", (now(), r["key_id"]))
    return dict(r) if r else None
