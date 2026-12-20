"""Storage for the unified integration framework, BI feeds and the MCP/feeds authorisation server.

Everything lives in the workspace registry database and every row carries the owning organisation. Provider
credentials are stored only encrypted (app.connectors.crypto_keyring); access tokens, refresh tokens, API keys and
authorisation codes are stored only as SHA-256 hashes.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from app.db.compat import connect as db_connect
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterator, List, Optional, Sequence

_SCHEMA = """
CREATE TABLE IF NOT EXISTS ig_connections (
    connection_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT, provider TEXT NOT NULL, label TEXT NOT NULL,
    auth_type TEXT NOT NULL, status TEXT NOT NULL, status_reason TEXT, stage TEXT NOT NULL,
    credentials_enc TEXT, token_expires_at TEXT, scopes_json TEXT NOT NULL DEFAULT '[]',
    account_json TEXT NOT NULL DEFAULT '{}', settings_json TEXT NOT NULL DEFAULT '{}', discovery_json TEXT NOT NULL DEFAULT '{}',
    checks_json TEXT NOT NULL DEFAULT '[]', sync_interval_minutes INTEGER NOT NULL DEFAULT 360,
    last_validated_at TEXT, last_sync_at TEXT, last_success_at TEXT, last_error TEXT, consecutive_failures INTEGER NOT NULL DEFAULT 0,
    next_sync_at TEXT, cursor_json TEXT NOT NULL DEFAULT '{}', created_by TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
    disconnected_at TEXT, disconnected_by TEXT);
CREATE INDEX IF NOT EXISTS idx_ig_conn ON ig_connections(org_id, provider);
CREATE TABLE IF NOT EXISTS ig_sync_runs (
    run_id TEXT PRIMARY KEY, connection_id TEXT NOT NULL, org_id TEXT NOT NULL, kind TEXT NOT NULL, trigger TEXT NOT NULL,
    status TEXT NOT NULL, stage TEXT, attempt INTEGER NOT NULL DEFAULT 1, started_at TEXT NOT NULL, finished_at TEXT,
    records_in INTEGER NOT NULL DEFAULT 0, records_stored INTEGER NOT NULL DEFAULT 0, by_entity_json TEXT NOT NULL DEFAULT '{}',
    window_json TEXT NOT NULL DEFAULT '{}', error TEXT, rate_limited INTEGER NOT NULL DEFAULT 0, retry_at TEXT);
CREATE INDEX IF NOT EXISTS idx_ig_runs ON ig_sync_runs(org_id, connection_id, started_at DESC);
CREATE TABLE IF NOT EXISTS ig_records (
    org_id TEXT NOT NULL, connection_id TEXT NOT NULL, provider TEXT NOT NULL, entity TEXT NOT NULL, external_id TEXT NOT NULL,
    occurred_at TEXT, data_json TEXT NOT NULL, raw_hash TEXT NOT NULL, first_seen TEXT NOT NULL, last_seen TEXT NOT NULL,
    PRIMARY KEY (connection_id, entity, external_id));
CREATE INDEX IF NOT EXISTS idx_ig_rec ON ig_records(org_id, entity, occurred_at);
CREATE TABLE IF NOT EXISTS ig_events (
    event_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, category TEXT NOT NULL, action TEXT NOT NULL, actor TEXT NOT NULL,
    subject TEXT, outcome TEXT NOT NULL, ip TEXT, detail_json TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_ig_ev ON ig_events(org_id, category, created_at DESC);
CREATE TABLE IF NOT EXISTS ig_oauth_clients (
    client_id TEXT PRIMARY KEY, org_id TEXT, name TEXT NOT NULL, redirect_uris_json TEXT NOT NULL, client_secret_hash TEXT,
    kind TEXT NOT NULL, scopes_json TEXT NOT NULL, created_by TEXT, created_at TEXT NOT NULL, disabled_at TEXT, software TEXT);
CREATE TABLE IF NOT EXISTS ig_oauth_codes (
    code_hash TEXT PRIMARY KEY, client_id TEXT NOT NULL, org_id TEXT NOT NULL, user_id TEXT NOT NULL, email TEXT, role TEXT NOT NULL,
    scopes_json TEXT NOT NULL, project_ids_json TEXT NOT NULL, redirect_uri TEXT NOT NULL, code_challenge TEXT NOT NULL,
    resource TEXT, expires_at TEXT NOT NULL, used_at TEXT);
CREATE TABLE IF NOT EXISTS ig_tokens (
    token_id TEXT PRIMARY KEY, token_hash TEXT NOT NULL UNIQUE, kind TEXT NOT NULL, org_id TEXT NOT NULL, user_id TEXT NOT NULL,
    email TEXT, role TEXT NOT NULL, name TEXT, client_id TEXT, scopes_json TEXT NOT NULL, project_ids_json TEXT NOT NULL,
    family_id TEXT, prefix TEXT, expires_at TEXT, revoked_at TEXT, revoked_by TEXT, revoke_reason TEXT, last_used_at TEXT,
    last_ip TEXT, use_count INTEGER NOT NULL DEFAULT 0, rate_per_minute INTEGER NOT NULL DEFAULT 120, daily_rows INTEGER NOT NULL DEFAULT 1000000,
    created_by TEXT, created_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_ig_tok ON ig_tokens(org_id, kind);
CREATE TABLE IF NOT EXISTS ig_usage (
    token_id TEXT NOT NULL, bucket TEXT NOT NULL, requests INTEGER NOT NULL DEFAULT 0, rows INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (token_id, bucket));
CREATE TABLE IF NOT EXISTS ig_feed_log (
    log_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, token_id TEXT, client TEXT NOT NULL, project_id TEXT, dataset TEXT,
    schema_version TEXT, protocol TEXT NOT NULL, status INTEGER NOT NULL, rows INTEGER NOT NULL DEFAULT 0, error TEXT,
    duration_ms INTEGER, created_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_ig_feed ON ig_feed_log(org_id, created_at DESC);
CREATE TABLE IF NOT EXISTS ig_slack_subscriptions (
    subscription_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL, connection_id TEXT NOT NULL,
    channel_id TEXT NOT NULL, channel_name TEXT, events_json TEXT NOT NULL, thresholds_json TEXT NOT NULL DEFAULT '{}',
    report_schedule TEXT, report_id TEXT, last_report_at TEXT, enabled INTEGER NOT NULL DEFAULT 1,
    created_by TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS ig_alerts (
    alert_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL, event TEXT NOT NULL, dedupe_key TEXT NOT NULL,
    title TEXT NOT NULL, detail_json TEXT NOT NULL, created_at TEXT NOT NULL, UNIQUE (org_id, project_id, event, dedupe_key));
CREATE TABLE IF NOT EXISTS ig_deliveries (
    delivery_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, connection_id TEXT NOT NULL, target TEXT NOT NULL, kind TEXT NOT NULL,
    ref_id TEXT, status TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, error TEXT, external_id TEXT,
    payload_json TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL, delivered_at TEXT, next_attempt_at TEXT);
CREATE INDEX IF NOT EXISTS idx_ig_del ON ig_deliveries(org_id, status, next_attempt_at);
CREATE TABLE IF NOT EXISTS ig_task_links (
    link_id TEXT PRIMARY KEY, org_id TEXT NOT NULL, project_id TEXT NOT NULL, connection_id TEXT NOT NULL, board_id TEXT NOT NULL,
    item_id TEXT NOT NULL, source_kind TEXT NOT NULL, source_id TEXT NOT NULL, title TEXT NOT NULL, status TEXT,
    assignee TEXT, due_date TEXT, last_synced_at TEXT, created_by TEXT NOT NULL, created_at TEXT NOT NULL,
    UNIQUE (connection_id, source_kind, source_id));
"""
_ready: set = set()


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def later(**kw: float) -> str:
    return (datetime.now(timezone.utc) + timedelta(**kw)).isoformat(timespec="seconds")


def parse(ts: Optional[str]) -> Optional[datetime]:
    if not ts:
        return None
    try:
        d = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:20]}"


def h(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def j(v: Any) -> str:
    return json.dumps(v, default=str, sort_keys=True)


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


def select(sql: str, args: Sequence[Any] = ()) -> List[Dict[str, Any]]:
    with conn() as c:
        return [row(r) for r in c.execute(sql, tuple(args)).fetchall()]  # type: ignore[misc]


def one(sql: str, args: Sequence[Any] = ()) -> Optional[Dict[str, Any]]:
    with conn() as c:
        return row(c.execute(sql, tuple(args)).fetchone())


def insert(table: str, data: Dict[str, Any], *, ignore: bool = False) -> int:
    cols = list(data)
    with conn() as c:
        return c.execute(f"INSERT {'OR IGNORE ' if ignore else ''}INTO {table} ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                         tuple(data[k] for k in cols)).rowcount


def update(table: str, key: str, value: str, data: Dict[str, Any], where: str = "", args: Sequence[Any] = ()) -> int:
    sets = ", ".join(f"{k}=?" for k in data)
    with conn() as c:
        return c.execute(f"UPDATE {table} SET {sets} WHERE {key}=?{' AND ' + where if where else ''}", (*data.values(), value, *args)).rowcount


def delete(table: str, where: str, args: Sequence[Any]) -> int:
    with conn() as c:
        return c.execute(f"DELETE FROM {table} WHERE {where}", tuple(args)).rowcount


# ------------------------------------------------------------------------------ security / audit log
def audit(org: str, category: str, action: str, actor: str, *, subject: Optional[str] = None, outcome: str = "ok",
          ip: Optional[str] = None, **detail: Any) -> None:
    """Append-only security and audit log. Never pass secrets in detail."""
    insert("ig_events", {"event_id": new_id("ige"), "org_id": org, "category": category, "action": action, "actor": actor or "system",
                         "subject": subject, "outcome": outcome, "ip": ip, "detail_json": j(detail), "created_at": now()})


# ------------------------------------------------------------------------------ credentials
class CredentialsUnavailable(RuntimeError):
    pass


def seal(data: Dict[str, Any]) -> str:
    from app.connectors import crypto_keyring

    if not crypto_keyring.configured():
        raise CredentialsUnavailable("Credential encryption is not configured on this server (set the connector encryption key), "
                                     "so credentials cannot be stored.")
    return crypto_keyring.encrypt(json.dumps(data))


def unseal(payload: Optional[str]) -> Dict[str, Any]:
    if not payload:
        return {}
    from app.connectors import crypto_keyring

    return json.loads(crypto_keyring.decrypt(payload))
