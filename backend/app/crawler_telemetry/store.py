"""Crawler telemetry storage. Every table is keyed by (org_id, project_id); every query filters on both.

* ``ct_sources``  – one per customer-authorised traffic source (provider, credentials hash / encrypted secret, config).
* ``ct_batches``  – ingestion history: every delivery or upload, its outcome, counts, errors and raw-log location.
* ``ct_events``   – one row per automation request (AI crawlers, other bots, unknown automation), unique per source event.
* ``ct_daily``    – per day: all requests and bytes seen (people included), for context and bandwidth baselines.
* ``ct_nonces``   – signed-request nonces (replay protection).
* ``ct_rate``     – per source and minute: requests received (rate limiting).
* ``ct_alerts``   – alerts, de-duplicated by rule and subject, with lifecycle and evidence event ids.
* ``ct_settings`` – thresholds, important URLs, custom verification ranges, retention.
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
CREATE TABLE IF NOT EXISTS ct_sources (
    source_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL, provider TEXT NOT NULL, name TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active', token_hash TEXT NOT NULL, token_hint TEXT NOT NULL, secret_enc TEXT,
    config_json TEXT NOT NULL DEFAULT '{}', created_by TEXT NOT NULL, created_at TEXT NOT NULL, rotated_at TEXT,
    last_received_at TEXT, last_status TEXT, last_error TEXT, cursor TEXT
);
CREATE INDEX IF NOT EXISTS idx_ct_sources ON ct_sources(org_id, project_id);
CREATE TABLE IF NOT EXISTS ct_batches (
    batch_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL, source_id TEXT NOT NULL, provider TEXT NOT NULL,
    received_at TEXT NOT NULL, auth_method TEXT NOT NULL, body_sha256 TEXT NOT NULL, delivery_id TEXT, bytes INTEGER NOT NULL,
    status TEXT NOT NULL, lines INTEGER NOT NULL DEFAULT 0, parsed INTEGER NOT NULL DEFAULT 0, automation INTEGER NOT NULL DEFAULT 0,
    stored INTEGER NOT NULL DEFAULT 0, duplicates INTEGER NOT NULL DEFAULT 0, human INTEGER NOT NULL DEFAULT 0,
    rejected INTEGER NOT NULL DEFAULT 0, foreign_host INTEGER NOT NULL DEFAULT 0, errors_json TEXT NOT NULL DEFAULT '[]',
    first_event_at TEXT, last_event_at TEXT, raw_path TEXT, raw_expires_at TEXT, duration_ms INTEGER, detail TEXT
);
CREATE INDEX IF NOT EXISTS idx_ct_batches ON ct_batches(org_id, project_id, received_at);
CREATE INDEX IF NOT EXISTS idx_ct_batches_hash ON ct_batches(source_id, body_sha256);
CREATE INDEX IF NOT EXISTS idx_ct_batches_delivery ON ct_batches(source_id, delivery_id);
CREATE TABLE IF NOT EXISTS ct_events (
    event_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL, source_id TEXT NOT NULL, batch_id TEXT NOT NULL,
    line_no INTEGER NOT NULL, dedupe_key TEXT NOT NULL, provider TEXT NOT NULL, ts TEXT NOT NULL, day TEXT NOT NULL,
    host TEXT, method TEXT, path TEXT NOT NULL, query TEXT, url_key TEXT NOT NULL, status INTEGER, bytes INTEGER,
    latency_ms REAL, cache TEXT, waf INTEGER, ip TEXT, ua TEXT, bot TEXT, operator TEXT, ai INTEGER NOT NULL DEFAULT 0,
    intent TEXT NOT NULL, confidence REAL NOT NULL, evidence_json TEXT NOT NULL DEFAULT '[]', verification TEXT NOT NULL,
    verification_method TEXT, verification_detail TEXT, request_id TEXT, edge TEXT, is_product INTEGER NOT NULL DEFAULT 0,
    UNIQUE (org_id, project_id, dedupe_key)
);
CREATE INDEX IF NOT EXISTS idx_ct_events_ts ON ct_events(org_id, project_id, ts);
CREATE INDEX IF NOT EXISTS idx_ct_events_url ON ct_events(org_id, project_id, url_key, ts);
CREATE INDEX IF NOT EXISTS idx_ct_events_bot ON ct_events(org_id, project_id, bot, ts);
CREATE INDEX IF NOT EXISTS idx_ct_events_batch ON ct_events(batch_id);
CREATE TABLE IF NOT EXISTS ct_daily (
    org_id TEXT NOT NULL, project_id TEXT NOT NULL, day TEXT NOT NULL, requests INTEGER NOT NULL DEFAULT 0,
    automation INTEGER NOT NULL DEFAULT 0, bytes INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (org_id, project_id, day)
);
CREATE TABLE IF NOT EXISTS ct_nonces (source_id TEXT NOT NULL, nonce TEXT NOT NULL, created_at TEXT NOT NULL, PRIMARY KEY (source_id, nonce));
CREATE TABLE IF NOT EXISTS ct_rate (source_id TEXT NOT NULL, minute TEXT NOT NULL, requests INTEGER NOT NULL, PRIMARY KEY (source_id, minute));
CREATE TABLE IF NOT EXISTS ct_alerts (
    alert_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL, rule TEXT NOT NULL, subject TEXT NOT NULL,
    severity TEXT NOT NULL, title TEXT NOT NULL, detail_json TEXT NOT NULL DEFAULT '{}', evidence_json TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'open', first_seen TEXT NOT NULL, last_seen TEXT NOT NULL, occurrences INTEGER NOT NULL DEFAULT 1,
    acknowledged_by TEXT, acknowledged_at TEXT, resolved_at TEXT, resolution TEXT,
    UNIQUE (org_id, project_id, rule, subject, first_seen)
);
CREATE INDEX IF NOT EXISTS idx_ct_alerts ON ct_alerts(org_id, project_id, status);
CREATE TABLE IF NOT EXISTS ct_settings (org_id TEXT NOT NULL, project_id TEXT NOT NULL, data_json TEXT NOT NULL, PRIMARY KEY (org_id, project_id));
"""

DEFAULT_SETTINGS: Dict[str, Any] = {
    "important_urls": [],              # URLs the customer marks as important (plus catalogue products and Agent Pages)
    "custom_ranges": {},               # {crawler token: [CIDR, ...]} for operators that hand out ranges privately
    "raw_retention_days": 14,
    "event_retention_days": 180,
    "rate_limit_per_minute": 600,      # deliveries per source per minute
    "max_events_per_day": 5_000_000,
    "muted_rules": [],
    "thresholds": {
        "repeated_403": 5, "product_404": 1, "crawler_5xx": 3, "decline_pct": 50, "decline_min_requests": 50,
        "excessive_url_per_day": 200, "excessive_spike_factor": 5, "excessive_min_requests": 1000,
        "never_accessed_days": 30, "bandwidth_factor": 3, "bandwidth_min_mb": 50, "spoofed_per_day": 20, "source_silent_hours": 24,
    },
}

_lock = threading.Lock()
_ready: set = set()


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
    conn = db_connect(path, timeout=30)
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


def row(r: Optional[sqlite3.Row]) -> Optional[Dict[str, Any]]:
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


def rows(rs: Sequence[sqlite3.Row]) -> List[Dict[str, Any]]:
    return [row(r) for r in rs]  # type: ignore[misc]


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


# ------------------------------------------------------------------------------ sources
PUBLIC_SOURCE = ("source_id", "project_id", "provider", "name", "status", "token_hint", "config", "created_by", "created_at",
                 "rotated_at", "last_received_at", "last_status", "last_error", "has_secret")


def public_source(s: Dict[str, Any]) -> Dict[str, Any]:
    s = dict(s)
    s["has_secret"] = bool(s.get("secret_enc"))
    cfg = dict(s.get("config") or {})
    cfg.pop("aws_secret_access_key", None)
    s["config"] = cfg
    return {k: s.get(k) for k in PUBLIC_SOURCE}


def add_source(org: str, pid: str, provider: str, name: str, config: Dict[str, Any], secret_enc: Optional[str], actor: str) -> Dict[str, Any]:
    sid = new_id("cts")
    token = "ctk_" + secrets.token_urlsafe(32)
    with connect() as c:
        c.execute("INSERT INTO ct_sources (source_id, org_id, project_id, provider, name, token_hash, token_hint, secret_enc, config_json,"
                  " created_by, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                  (sid, org, pid, provider, name, token_hash(token), token[-4:], secret_enc, json.dumps(config), actor, now()))
    return {**(get_source(org, pid, sid) or {}), "token": token}


def rotate_token(org: str, pid: str, sid: str) -> str:
    token = "ctk_" + secrets.token_urlsafe(32)
    with connect() as c:
        c.execute("UPDATE ct_sources SET token_hash=?, token_hint=?, rotated_at=? WHERE org_id=? AND project_id=? AND source_id=?",
                  (token_hash(token), token[-4:], now(), org, pid, sid))
    return token


def get_source(org: str, pid: str, sid: str) -> Optional[Dict[str, Any]]:
    with connect() as c:
        return row(c.execute("SELECT * FROM ct_sources WHERE org_id=? AND project_id=? AND source_id=?", (org, pid, sid)).fetchone())


def source_by_id(sid: str) -> Optional[Dict[str, Any]]:
    """Ingestion only: the source id in the URL names the tenant; its credential is then checked."""
    with connect() as c:
        return row(c.execute("SELECT * FROM ct_sources WHERE source_id=?", (sid,)).fetchone())


def sources(org: str, pid: str) -> List[Dict[str, Any]]:
    with connect() as c:
        return rows(c.execute("SELECT * FROM ct_sources WHERE org_id=? AND project_id=? ORDER BY created_at", (org, pid)).fetchall())


def all_sources(provider: Optional[str] = None) -> List[Dict[str, Any]]:
    with connect() as c:
        if provider:
            return rows(c.execute("SELECT * FROM ct_sources WHERE provider=? AND status='active'", (provider,)).fetchall())
        return rows(c.execute("SELECT * FROM ct_sources WHERE status='active'").fetchall())


def update_source(org: str, pid: str, sid: str, **f: Any) -> None:
    if "config" in f:
        f["config_json"] = json.dumps(f.pop("config"))
    if not f:
        return
    cols = ", ".join(f"{k}=?" for k in f)
    with connect() as c:
        c.execute(f"UPDATE ct_sources SET {cols} WHERE org_id=? AND project_id=? AND source_id=?", (*f.values(), org, pid, sid))


def delete_source(org: str, pid: str, sid: str) -> bool:
    with connect() as c:
        return c.execute("DELETE FROM ct_sources WHERE org_id=? AND project_id=? AND source_id=?", (org, pid, sid)).rowcount > 0


# ------------------------------------------------------------------------------ batches / replay / rate
def seen_body(sid: str, sha: str, since: str) -> Optional[Dict[str, Any]]:
    with connect() as c:
        return row(c.execute("SELECT * FROM ct_batches WHERE source_id=? AND body_sha256=? AND received_at>=? AND status!='rejected' "
                             "ORDER BY received_at LIMIT 1", (sid, sha, since)).fetchone())


def seen_delivery(sid: str, delivery_id: str) -> Optional[Dict[str, Any]]:
    with connect() as c:
        return row(c.execute("SELECT * FROM ct_batches WHERE source_id=? AND delivery_id=? AND status!='rejected' LIMIT 1",
                             (sid, delivery_id)).fetchone())


def use_nonce(sid: str, nonce: str) -> bool:
    """True the first time a nonce is used for a source; False on replay."""
    with connect() as c:
        try:
            c.execute("INSERT INTO ct_nonces VALUES (?,?,?)", (sid, nonce, now()))
            return True
        except sqlite3.IntegrityError:
            return False


def hit_rate(sid: str, minute: str) -> int:
    with connect() as c:
        c.execute("INSERT INTO ct_rate VALUES (?,?,1) ON CONFLICT(source_id, minute) DO UPDATE SET requests=requests+1", (sid, minute))
        return int(c.execute("SELECT requests FROM ct_rate WHERE source_id=? AND minute=?", (sid, minute)).fetchone()[0])


def insert_batch(b: Dict[str, Any]) -> None:
    b = dict(b)
    b["errors_json"] = json.dumps(b.pop("errors", []))
    cols = ", ".join(b)
    with connect() as c:
        c.execute(f"INSERT INTO ct_batches ({cols}) VALUES ({','.join('?' * len(b))})", tuple(b.values()))


def update_batch(bid: str, **f: Any) -> None:
    if "errors" in f:
        f["errors_json"] = json.dumps(f.pop("errors"))
    cols = ", ".join(f"{k}=?" for k in f)
    with connect() as c:
        c.execute(f"UPDATE ct_batches SET {cols} WHERE batch_id=?", (*f.values(), bid))


def batches(org: str, pid: str, *, source_id: Optional[str] = None, limit: int = 200) -> List[Dict[str, Any]]:
    q, a = "SELECT * FROM ct_batches WHERE org_id=? AND project_id=?", [org, pid]
    if source_id:
        q += " AND source_id=?"
        a.append(source_id)
    with connect() as c:
        return rows(c.execute(q + " ORDER BY received_at DESC LIMIT ?", (*a, limit)).fetchall())


def get_batch(org: str, pid: str, bid: str) -> Optional[Dict[str, Any]]:
    with connect() as c:
        return row(c.execute("SELECT * FROM ct_batches WHERE org_id=? AND project_id=? AND batch_id=?", (org, pid, bid)).fetchone())


def events_today(org: str, pid: str, day: str) -> int:
    with connect() as c:
        r = c.execute("SELECT automation FROM ct_daily WHERE org_id=? AND project_id=? AND day=?", (org, pid, day)).fetchone()
        return int(r[0]) if r else 0


# ------------------------------------------------------------------------------ events
EVENT_COLS = ("event_id", "org_id", "project_id", "source_id", "batch_id", "line_no", "dedupe_key", "provider", "ts", "day", "host",
              "method", "path", "query", "url_key", "status", "bytes", "latency_ms", "cache", "waf", "ip", "ua", "bot", "operator", "ai",
              "intent", "confidence", "evidence_json", "verification", "verification_method", "verification_detail", "request_id",
              "edge", "is_product")


def insert_events(c: sqlite3.Connection, evs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Insert events, ignoring ones already stored (same source event). Returns the events actually inserted."""
    sql = f"INSERT OR IGNORE INTO ct_events ({','.join(EVENT_COLS)}) VALUES ({','.join('?' * len(EVENT_COLS))})"
    return [e for e in evs if c.execute(sql, tuple(e.get(k) for k in EVENT_COLS)).rowcount > 0]


def add_daily(c: sqlite3.Connection, org: str, pid: str, day: str, requests: int, automation: int, nbytes: int) -> None:
    c.execute("INSERT INTO ct_daily VALUES (?,?,?,?,?,?) ON CONFLICT(org_id, project_id, day) DO UPDATE SET "
              "requests=requests+excluded.requests, automation=automation+excluded.automation, bytes=bytes+excluded.bytes",
              (org, pid, day, requests, automation, nbytes))


def get_event(org: str, pid: str, eid: str) -> Optional[Dict[str, Any]]:
    with connect() as c:
        return row(c.execute("SELECT * FROM ct_events WHERE org_id=? AND project_id=? AND event_id=?", (org, pid, eid)).fetchone())


# ------------------------------------------------------------------------------ settings
def settings(org: str, pid: str) -> Dict[str, Any]:
    with connect() as c:
        r = c.execute("SELECT data_json FROM ct_settings WHERE org_id=? AND project_id=?", (org, pid)).fetchone()
    data = json.loads(r[0]) if r else {}
    out = {**DEFAULT_SETTINGS, **data}
    out["thresholds"] = {**DEFAULT_SETTINGS["thresholds"], **(data.get("thresholds") or {})}
    return out


def save_settings(org: str, pid: str, data: Dict[str, Any]) -> Dict[str, Any]:
    cur = settings(org, pid)
    cur.update({k: v for k, v in data.items() if k in DEFAULT_SETTINGS and k != "thresholds"})
    if data.get("thresholds"):
        cur["thresholds"] = {**cur["thresholds"], **{k: v for k, v in data["thresholds"].items() if k in DEFAULT_SETTINGS["thresholds"]}}
    with connect() as c:
        c.execute("INSERT INTO ct_settings VALUES (?,?,?) ON CONFLICT(org_id, project_id) DO UPDATE SET data_json=excluded.data_json",
                  (org, pid, json.dumps(cur)))
    return cur


# ------------------------------------------------------------------------------ alerts
def open_alert(org: str, pid: str, rule: str, subject: str) -> Optional[Dict[str, Any]]:
    with connect() as c:
        return row(c.execute("SELECT * FROM ct_alerts WHERE org_id=? AND project_id=? AND rule=? AND subject=? AND status!='resolved'",
                             (org, pid, rule, subject)).fetchone())


def upsert_alert(org: str, pid: str, a: Dict[str, Any]) -> Dict[str, Any]:
    cur = open_alert(org, pid, a["rule"], a["subject"])
    with connect() as c:
        if cur:
            c.execute("UPDATE ct_alerts SET severity=?, title=?, detail_json=?, evidence_json=?, last_seen=?, occurrences=occurrences+1 "
                      "WHERE alert_id=?", (a["severity"], a["title"], json.dumps(a["detail"]), json.dumps(a["evidence"]), now(), cur["alert_id"]))
            aid = cur["alert_id"]
        else:
            aid = new_id("cta")
            t = now()
            c.execute("INSERT INTO ct_alerts (alert_id, org_id, project_id, rule, subject, severity, title, detail_json, evidence_json,"
                      " first_seen, last_seen) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                      (aid, org, pid, a["rule"], a["subject"], a["severity"], a["title"], json.dumps(a["detail"]), json.dumps(a["evidence"]), t, t))
    return get_alert(org, pid, aid)  # type: ignore[return-value]


def get_alert(org: str, pid: str, aid: str) -> Optional[Dict[str, Any]]:
    with connect() as c:
        return row(c.execute("SELECT * FROM ct_alerts WHERE org_id=? AND project_id=? AND alert_id=?", (org, pid, aid)).fetchone())


def alerts(org: str, pid: str, status: Optional[str] = None, limit: int = 500) -> List[Dict[str, Any]]:
    q, a = "SELECT * FROM ct_alerts WHERE org_id=? AND project_id=?", [org, pid]
    if status:
        q += " AND status=?"
        a.append(status)
    with connect() as c:
        return rows(c.execute(q + " ORDER BY CASE status WHEN 'open' THEN 0 WHEN 'acknowledged' THEN 1 ELSE 2 END, "
                                  "CASE severity WHEN 'critical' THEN 0 WHEN 'high' THEN 1 WHEN 'medium' THEN 2 ELSE 3 END, last_seen DESC LIMIT ?",
                              (*a, limit)).fetchall())


def set_alert(org: str, pid: str, aid: str, **f: Any) -> None:
    cols = ", ".join(f"{k}=?" for k in f)
    with connect() as c:
        c.execute(f"UPDATE ct_alerts SET {cols} WHERE org_id=? AND project_id=? AND alert_id=?", (*f.values(), org, pid, aid))


def active_projects() -> List[tuple]:
    with connect() as c:
        return [tuple(r) for r in c.execute("SELECT DISTINCT org_id, project_id FROM ct_sources").fetchall()]


# ------------------------------------------------------------------------------ retention
def purge(org: str, pid: str, events_before: str, nonces_before: str, rate_before: str) -> Dict[str, int]:
    with connect() as c:
        ev = c.execute("DELETE FROM ct_events WHERE org_id=? AND project_id=? AND ts<?", (org, pid, events_before)).rowcount
        c.execute("DELETE FROM ct_nonces WHERE created_at<?", (nonces_before,))
        c.execute("DELETE FROM ct_rate WHERE minute<?", (rate_before,))
    return {"events": ev}


def expired_raw(org: str, pid: str, before: str) -> List[Dict[str, Any]]:
    with connect() as c:
        return rows(c.execute("SELECT batch_id, raw_path FROM ct_batches WHERE org_id=? AND project_id=? AND raw_path IS NOT NULL "
                              "AND raw_expires_at<?", (org, pid, before)).fetchall())
