"""Tenant- and project-scoped SQLite persistence for Ask AI sessions, messages, and versioned artifacts."""
from __future__ import annotations

import json
import sqlite3
from app.db.compat import connect as db_connect
import threading
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional


_INIT_LOCK = threading.Lock()
_INITIALIZED_PATHS: set[str] = set()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def _db_path() -> str:
    from app.workspace.store import get_registry

    return str(get_registry().db_path)


def _conn() -> sqlite3.Connection:
    path = _db_path()
    conn = db_connect(path, timeout=15)
    conn.row_factory = sqlite3.Row
    if path not in _INITIALIZED_PATHS:
        with _INIT_LOCK:
            if path not in _INITIALIZED_PATHS:
                _init_schema(conn)
                _INITIALIZED_PATHS.add(path)
    return conn


def _init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS ask_ai_sessions (
            session_id TEXT PRIMARY KEY,
            org_id TEXT NOT NULL,
            project_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            title TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_ask_ai_sessions_scope
            ON ask_ai_sessions(org_id, project_id, user_id, updated_at);

        CREATE TABLE IF NOT EXISTS ask_ai_messages (
            message_id TEXT PRIMARY KEY,
            session_id TEXT NOT NULL,
            org_id TEXT NOT NULL,
            project_id TEXT NOT NULL,
            role TEXT NOT NULL,
            content TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_ask_ai_messages_session
            ON ask_ai_messages(session_id, created_at);

        CREATE TABLE IF NOT EXISTS ask_ai_artifacts (
            artifact_id TEXT PRIMARY KEY,
            org_id TEXT NOT NULL,
            project_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            type TEXT NOT NULL,
            title TEXT NOT NULL,
            version INTEGER NOT NULL DEFAULT 1,
            spec_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_ask_ai_artifacts_scope
            ON ask_ai_artifacts(org_id, project_id, updated_at);

        CREATE TABLE IF NOT EXISTS ask_ai_artifact_versions (
            version_id TEXT PRIMARY KEY,
            artifact_id TEXT NOT NULL,
            org_id TEXT NOT NULL,
            project_id TEXT NOT NULL,
            version INTEGER NOT NULL,
            spec_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS ask_ai_executions (
            execution_id TEXT PRIMARY KEY,
            org_id TEXT NOT NULL,
            project_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            goal TEXT NOT NULL,
            status TEXT NOT NULL,
            agents_json TEXT NOT NULL,
            result_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS ask_ai_approvals (
            approval_id TEXT PRIMARY KEY,
            org_id TEXT NOT NULL,
            project_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            action_type TEXT NOT NULL,
            title TEXT NOT NULL,
            description TEXT NOT NULL,
            permission_level TEXT NOT NULL,
            status TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            decision_note TEXT,
            decided_by TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS ask_ai_monitoring_rules (
            rule_id TEXT PRIMARY KEY,
            org_id TEXT NOT NULL,
            project_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            name TEXT NOT NULL,
            metric TEXT NOT NULL,
            operator TEXT NOT NULL,
            threshold REAL NOT NULL,
            cadence TEXT NOT NULL,
            enabled INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS ask_ai_confirmations (
            confirm_id TEXT PRIMARY KEY,
            org_id TEXT NOT NULL,
            project_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            action TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            used_at TEXT
        );

        CREATE TABLE IF NOT EXISTS ask_ai_execution_events (
            seq INTEGER PRIMARY KEY AUTOINCREMENT,
            event_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            execution_id TEXT,
            org_id TEXT NOT NULL,
            project_id TEXT NOT NULL,
            event_type TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_ask_ai_events_session
            ON ask_ai_execution_events(session_id, org_id, project_id, seq);

        CREATE TABLE IF NOT EXISTS ask_ai_usage_records (
            usage_id TEXT PRIMARY KEY,
            idempotency_key TEXT NOT NULL,
            org_id TEXT NOT NULL,
            project_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            operation TEXT NOT NULL,
            tier_id TEXT,
            credits_reserved INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL,
            execution_id TEXT,
            analysis_id TEXT,
            created_at TEXT NOT NULL,
            UNIQUE(org_id, idempotency_key)
        );
        """
    )
    conn.commit()


# ---- Single-use confirmations for chat actions that spend credits ----

CONFIRMATION_TTL = timedelta(minutes=30)


def create_confirmation(org_id: str, project_id: str, user_id: str, action: str, payload: Dict[str, Any]) -> str:
    cid = f"aic_{uuid.uuid4().hex}"
    with _conn() as conn:
        conn.execute(
            "INSERT INTO ask_ai_confirmations (confirm_id, org_id, project_id, user_id, action, payload_json, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (cid, org_id, project_id, user_id, action, json.dumps(payload), _now()),
        )
        conn.commit()
    return cid


def consume_confirmation(
    org_id: str, project_id: str, user_id: str, action: str, confirm_id: str
) -> Optional[Dict[str, Any]]:
    """The confirmed payload, once. A second click, another user or an expired id gets None."""
    oldest = (datetime.now(timezone.utc) - CONFIRMATION_TTL).isoformat()
    with _conn() as conn:
        cur = conn.execute(
            "UPDATE ask_ai_confirmations SET used_at = ? WHERE confirm_id = ? AND org_id = ? AND project_id = ? "
            "AND user_id = ? AND action = ? AND used_at IS NULL AND created_at > ?",
            (_now(), confirm_id, org_id, project_id, user_id, action, oldest),
        )
        conn.commit()
        if cur.rowcount != 1:
            return None
        row = conn.execute(
            "SELECT payload_json FROM ask_ai_confirmations WHERE confirm_id = ?", (confirm_id,)
        ).fetchone()
    return json.loads(row["payload_json"])


def create_session(org_id: str, project_id: str, user_id: str, title: str = "New Ask AI session") -> Dict[str, Any]:
    sid = _new_id("ais")
    now = _now()
    with _conn() as conn:
        conn.execute(
            "INSERT INTO ask_ai_sessions (session_id, org_id, project_id, user_id, title, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (sid, org_id, project_id, user_id, (title or "New Ask AI session")[:120], now, now),
        )
        conn.commit()
    return {
        "session_id": sid,
        "org_id": org_id,
        "project_id": project_id,
        "user_id": user_id,
        "title": (title or "New Ask AI session")[:120],
        "created_at": now,
        "updated_at": now,
        "messages": [],
    }


def list_sessions(org_id: str, project_id: str, user_id: str) -> List[Dict[str, Any]]:
    with _conn() as conn:
        rows = conn.execute(
            "SELECT s.session_id, s.title, s.created_at, s.updated_at, "
            "(SELECT COUNT(*) FROM ask_ai_messages m WHERE m.session_id = s.session_id) AS message_count "
            "FROM ask_ai_sessions s WHERE s.org_id = ? AND s.project_id = ? AND s.user_id = ? "
            "ORDER BY s.updated_at DESC LIMIT 50",
            (org_id, project_id, user_id),
        ).fetchall()
    return [dict(r) for r in rows]


def get_session(org_id: str, project_id: str, user_id: str, session_id: str) -> Optional[Dict[str, Any]]:
    with _conn() as conn:
        row = conn.execute(
            "SELECT * FROM ask_ai_sessions WHERE session_id = ? AND org_id = ? AND project_id = ? AND user_id = ?",
            (session_id, org_id, project_id, user_id),
        ).fetchone()
        if not row:
            return None
        msgs = conn.execute(
            "SELECT message_id, role, content, payload_json, created_at FROM ask_ai_messages "
            "WHERE session_id = ? AND org_id = ? AND project_id = ? ORDER BY created_at ASC",
            (session_id, org_id, project_id),
        ).fetchall()
    out = dict(row)
    out["messages"] = [
        {
            "message_id": m["message_id"],
            "role": m["role"],
            "content": m["content"],
            "payload": json.loads(m["payload_json"]) if m["payload_json"] else {},
            "created_at": m["created_at"],
        }
        for m in msgs
    ]
    return out


def delete_session(org_id: str, project_id: str, user_id: str, session_id: str) -> bool:
    with _conn() as conn:
        cur = conn.execute(
            "DELETE FROM ask_ai_sessions WHERE session_id = ? AND org_id = ? AND project_id = ? AND user_id = ?",
            (session_id, org_id, project_id, user_id),
        )
        if cur.rowcount == 0:
            return False
        conn.execute(
            "DELETE FROM ask_ai_messages WHERE session_id = ? AND org_id = ? AND project_id = ?",
            (session_id, org_id, project_id),
        )
        conn.commit()
    return True


def append_message(
    org_id: str,
    project_id: str,
    session_id: str,
    role: str,
    content: str,
    payload: Optional[Dict[str, Any]] = None,
) -> str:
    mid = _new_id("aim")
    now = _now()
    if role == "user":
        from app.ask_ai.planner import redact_secrets

        content = redact_secrets(content)
    with _conn() as conn:
        conn.execute(
            "INSERT INTO ask_ai_messages (message_id, session_id, org_id, project_id, role, content, payload_json, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (mid, session_id, org_id, project_id, role, content, json.dumps(payload or {}, default=str), now),
        )
        conn.execute(
            "UPDATE ask_ai_sessions SET updated_at = ? WHERE session_id = ? AND org_id = ?",
            (now, session_id, org_id),
        )
        conn.commit()
    return mid


def save_artifact(
    org_id: str,
    project_id: str,
    user_id: str,
    spec: Dict[str, Any],
    artifact_id: Optional[str] = None,
) -> Dict[str, Any]:
    now = _now()
    with _conn() as conn:
        existing = None
        if artifact_id:
            existing = conn.execute(
                "SELECT * FROM ask_ai_artifacts WHERE artifact_id = ? AND org_id = ? AND project_id = ?",
                (artifact_id, org_id, project_id),
            ).fetchone()
        if existing:
            aid = existing["artifact_id"]
            version = int(existing["version"]) + 1
            spec_copy = dict(spec)
            spec_copy["artifact_id"] = aid
            spec_copy["version"] = version
            title = str(spec_copy.get("title") or existing["title"])[:160]
            art_type = str(spec_copy.get("type") or existing["type"])
            spec_json = json.dumps(spec_copy, default=str)
            conn.execute(
                "UPDATE ask_ai_artifacts SET title = ?, type = ?, version = ?, spec_json = ?, updated_at = ? "
                "WHERE artifact_id = ? AND org_id = ? AND project_id = ?",
                (title, art_type, version, spec_json, now, aid, org_id, project_id),
            )
        else:
            aid = _new_id("art")
            version = 1
            spec_copy = dict(spec)
            spec_copy["artifact_id"] = aid
            spec_copy["version"] = version
            title = str(spec_copy.get("title") or "Untitled Dashboard")[:160]
            art_type = str(spec_copy.get("type") or "dashboard")
            spec_json = json.dumps(spec_copy, default=str)
            conn.execute(
                "INSERT INTO ask_ai_artifacts (artifact_id, org_id, project_id, user_id, type, title, version, spec_json, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (aid, org_id, project_id, user_id, art_type, title, version, spec_json, now, now),
            )
        conn.execute(
            "INSERT INTO ask_ai_artifact_versions (version_id, artifact_id, org_id, project_id, version, spec_json, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (_new_id("arv"), aid, org_id, project_id, version, spec_json, now),
        )
        conn.commit()
    return {
        "artifact_id": aid,
        "type": art_type,
        "title": title,
        "version": version,
        "spec": spec_copy,
        "updated_at": now,
    }


def list_artifacts(org_id: str, project_id: str) -> List[Dict[str, Any]]:
    with _conn() as conn:
        rows = conn.execute(
            "SELECT artifact_id, type, title, version, spec_json, created_at, updated_at "
            "FROM ask_ai_artifacts WHERE org_id = ? AND project_id = ? ORDER BY updated_at DESC LIMIT 50",
            (org_id, project_id),
        ).fetchall()
    return [
        {
            "artifact_id": r["artifact_id"],
            "type": r["type"],
            "title": r["title"],
            "version": r["version"],
            "spec": json.loads(r["spec_json"]),
            "created_at": r["created_at"],
            "updated_at": r["updated_at"],
        }
        for r in rows
    ]


def get_artifact(org_id: str, project_id: str, artifact_id: str) -> Optional[Dict[str, Any]]:
    with _conn() as conn:
        r = conn.execute(
            "SELECT artifact_id, type, title, version, spec_json, created_at, updated_at "
            "FROM ask_ai_artifacts WHERE artifact_id = ? AND org_id = ? AND project_id = ?",
            (artifact_id, org_id, project_id),
        ).fetchone()
    if not r:
        return None
    return {
        "artifact_id": r["artifact_id"],
        "type": r["type"],
        "title": r["title"],
        "version": r["version"],
        "spec": json.loads(r["spec_json"]),
        "created_at": r["created_at"],
        "updated_at": r["updated_at"],
    }


def delete_artifact(org_id: str, project_id: str, artifact_id: str) -> bool:
    with _conn() as conn:
        cur = conn.execute(
            "DELETE FROM ask_ai_artifacts WHERE artifact_id = ? AND org_id = ? AND project_id = ?",
            (artifact_id, org_id, project_id),
        )
        if cur.rowcount == 0:
            return False
        conn.execute(
            "DELETE FROM ask_ai_artifact_versions WHERE artifact_id = ? AND org_id = ? AND project_id = ?",
            (artifact_id, org_id, project_id),
        )
        conn.commit()
    return True


# ---- Phase 4: Multi-Agent Executions ----

def create_execution(
    org_id: str,
    project_id: str,
    user_id: str,
    goal: str,
    agents: List[Dict[str, Any]],
    result: Dict[str, Any],
    status: str = "completed",
) -> Dict[str, Any]:
    eid = _new_id("aex")
    now = _now()
    with _conn() as conn:
        conn.execute(
            "INSERT INTO ask_ai_executions (execution_id, org_id, project_id, user_id, goal, status, agents_json, result_json, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (eid, org_id, project_id, user_id, goal[:2000], status, json.dumps(agents, default=str), json.dumps(result, default=str), now, now),
        )
        conn.commit()
    return {
        "execution_id": eid,
        "goal": goal[:2000],
        "status": status,
        "agents": agents,
        "result": result,
        "created_at": now,
        "updated_at": now,
    }


def list_executions(org_id: str, project_id: str) -> List[Dict[str, Any]]:
    with _conn() as conn:
        rows = conn.execute(
            "SELECT * FROM ask_ai_executions WHERE org_id = ? AND project_id = ? ORDER BY created_at DESC LIMIT 30",
            (org_id, project_id),
        ).fetchall()
    return [
        {
            "execution_id": r["execution_id"],
            "goal": r["goal"],
            "status": r["status"],
            "agents": json.loads(r["agents_json"]),
            "result": json.loads(r["result_json"]),
            "created_at": r["created_at"],
            "updated_at": r["updated_at"],
        }
        for r in rows
    ]


def execution_exists(org_id: str, project_id: str, execution_id: str) -> bool:
    with _conn() as conn:
        row = conn.execute(
            "SELECT 1 FROM ask_ai_executions WHERE execution_id = ? AND org_id = ? AND project_id = ?",
            (execution_id, org_id, project_id),
        ).fetchone()
    return row is not None


def cancel_execution(org_id: str, project_id: str, execution_id: str) -> bool:
    with _conn() as conn:
        cur = conn.execute(
            "UPDATE ask_ai_executions SET status = 'cancelled', updated_at = ? "
            "WHERE execution_id = ? AND org_id = ? AND project_id = ? "
            "AND status NOT IN ('completed', 'failed', 'cancelled')",
            (_now(), execution_id, org_id, project_id),
        )
        conn.commit()
    return cur.rowcount > 0


# ---- Phase 5: Approval-Gated Operational Actions ----

def create_approval(
    org_id: str,
    project_id: str,
    user_id: str,
    action_type: str,
    title: str,
    description: str,
    permission_level: str,
    payload: Dict[str, Any],
) -> Dict[str, Any]:
    aid = _new_id("aap")
    now = _now()
    with _conn() as conn:
        conn.execute(
            "INSERT INTO ask_ai_approvals (approval_id, org_id, project_id, user_id, action_type, title, description, permission_level, status, payload_json, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?)",
            (aid, org_id, project_id, user_id, action_type, title[:200], description[:1000], permission_level, json.dumps(payload, default=str), now, now),
        )
        conn.commit()
    return {
        "approval_id": aid,
        "action_type": action_type,
        "title": title[:200],
        "description": description[:1000],
        "permission_level": permission_level,
        "status": "pending",
        "payload": payload,
        "created_at": now,
        "updated_at": now,
    }


def _approval(r: sqlite3.Row) -> Dict[str, Any]:
    return {
        "approval_id": r["approval_id"],
        "action_type": r["action_type"],
        "title": r["title"],
        "description": r["description"],
        "permission_level": r["permission_level"],
        "status": r["status"],
        "payload": json.loads(r["payload_json"]),
        "decision_note": r["decision_note"],
        "decided_by": r["decided_by"],
        "created_at": r["created_at"],
        "updated_at": r["updated_at"],
    }


def list_approvals(org_id: str, project_id: str) -> List[Dict[str, Any]]:
    with _conn() as conn:
        rows = conn.execute(
            "SELECT * FROM ask_ai_approvals WHERE org_id = ? AND project_id = ? ORDER BY created_at DESC LIMIT 50",
            (org_id, project_id),
        ).fetchall()
    return [_approval(r) for r in rows]


def decide_approval(org_id: str, project_id: str, approval_id: str, status: str, decided_by: str, note: str = "") -> Optional[Dict[str, Any]]:
    """Decide a pending approval once. None when it does not exist; ValueError when it was already decided."""
    with _conn() as conn:
        cur = conn.execute(
            "UPDATE ask_ai_approvals SET status = ?, decided_by = ?, decision_note = ?, updated_at = ? "
            "WHERE approval_id = ? AND org_id = ? AND project_id = ? AND status = 'pending'",
            (status, decided_by, note[:500], _now(), approval_id, org_id, project_id),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM ask_ai_approvals WHERE approval_id = ? AND org_id = ? AND project_id = ?",
                           (approval_id, org_id, project_id)).fetchone()
    if row is None:
        return None
    if cur.rowcount == 0:
        raise ValueError(f"This request was already {row['status']}.")
    return _approval(row)


# ---- Phase 7: Continuous Monitoring Rules ----

def create_monitoring_rule(
    org_id: str,
    project_id: str,
    user_id: str,
    name: str,
    metric: str,
    operator: str,
    threshold: float,
    cadence: str,
) -> Dict[str, Any]:
    rid = _new_id("amr")
    now = _now()
    with _conn() as conn:
        conn.execute(
            "INSERT INTO ask_ai_monitoring_rules (rule_id, org_id, project_id, user_id, name, metric, operator, threshold, cadence, enabled, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)",
            (rid, org_id, project_id, user_id, name[:160], metric, operator, float(threshold), cadence, now),
        )
        conn.commit()
    return {
        "rule_id": rid,
        "name": name[:160],
        "metric": metric,
        "operator": operator,
        "threshold": float(threshold),
        "cadence": cadence,
        "enabled": True,
        "created_at": now,
    }


def list_monitoring_rules(org_id: str, project_id: str) -> List[Dict[str, Any]]:
    with _conn() as conn:
        rows = conn.execute(
            "SELECT * FROM ask_ai_monitoring_rules WHERE org_id = ? AND project_id = ? ORDER BY created_at DESC LIMIT 50",
            (org_id, project_id),
        ).fetchall()
    return [
        {
            "rule_id": r["rule_id"],
            "name": r["name"],
            "metric": r["metric"],
            "operator": r["operator"],
            "threshold": r["threshold"],
            "cadence": r["cadence"],
            "enabled": bool(r["enabled"]),
            "created_at": r["created_at"],
        }
        for r in rows
    ]


def delete_monitoring_rule(org_id: str, project_id: str, rule_id: str) -> bool:
    with _conn() as conn:
        cur = conn.execute(
            "DELETE FROM ask_ai_monitoring_rules WHERE rule_id = ? AND org_id = ? AND project_id = ?",
            (rule_id, org_id, project_id),
        )
        conn.commit()
    return cur.rowcount > 0


# ---- Replayable SSE Execution Events & Idempotent Usage Records ----

def append_event(
    org_id: str,
    project_id: str,
    session_id: str,
    event_type: str,
    payload: Dict[str, Any],
    *,
    execution_id: Optional[str] = None,
) -> Dict[str, Any]:
    eid = _new_id("aev")
    now = _now()
    with _conn() as conn:
        cur = conn.execute(
            "INSERT INTO ask_ai_execution_events (event_id, session_id, execution_id, org_id, project_id, event_type, payload_json, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (eid, session_id, execution_id, org_id, project_id, event_type, json.dumps(payload, default=str), now),
        )
        conn.commit()
        seq = int(getattr(cur, "lastrowid", 0) or 0)
    return {
        "seq": seq,
        "event_id": eid,
        "session_id": session_id,
        "execution_id": execution_id,
        "event_type": event_type,
        "payload": payload,
        "timestamp": now,
    }


def list_events(org_id: str, project_id: str, session_id: str, since_seq: int = 0, limit: int = 200) -> List[Dict[str, Any]]:
    with _conn() as conn:
        rows = conn.execute(
            "SELECT seq, event_id, session_id, execution_id, event_type, payload_json, created_at "
            "FROM ask_ai_execution_events WHERE org_id = ? AND project_id = ? AND session_id = ? AND seq > ? "
            "ORDER BY seq ASC LIMIT ?",
            (org_id, project_id, session_id, int(since_seq or 0), max(1, min(int(limit or 200), 500))),
        ).fetchall()
    return [
        {
            "seq": int(r["seq"]),
            "event_id": r["event_id"],
            "session_id": r["session_id"],
            "execution_id": r["execution_id"],
            "event_type": r["event_type"],
            "payload": json.loads(r["payload_json"]) if r["payload_json"] else {},
            "timestamp": r["created_at"],
        }
        for r in rows
    ]


def get_usage_by_idempotency(org_id: str, idempotency_key: str) -> Optional[Dict[str, Any]]:
    with _conn() as conn:
        r = conn.execute(
            "SELECT * FROM ask_ai_usage_records WHERE org_id = ? AND idempotency_key = ?",
            (org_id, idempotency_key),
        ).fetchone()
    return dict(r) if r else None


def record_usage(
    org_id: str,
    project_id: str,
    user_id: str,
    idempotency_key: str,
    operation: str,
    tier_id: str,
    credits_reserved: int,
    status: str,
    *,
    execution_id: Optional[str] = None,
    analysis_id: Optional[str] = None,
) -> Dict[str, Any]:
    uid = _new_id("aus")
    now = _now()
    with _conn() as conn:
        conn.execute(
            "INSERT INTO ask_ai_usage_records "
            "(usage_id, idempotency_key, org_id, project_id, user_id, operation, tier_id, credits_reserved, status, execution_id, analysis_id, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (uid, idempotency_key, org_id, project_id, user_id, operation, tier_id, int(credits_reserved), status, execution_id, analysis_id, now),
        )
        conn.commit()
    return {
        "usage_id": uid,
        "idempotency_key": idempotency_key,
        "operation": operation,
        "tier_id": tier_id,
        "credits_reserved": int(credits_reserved),
        "status": status,
        "execution_id": execution_id,
        "analysis_id": analysis_id,
        "created_at": now,
    }


def update_usage_status(org_id: str, usage_id: str, status: str, *, analysis_id: Optional[str] = None) -> None:
    with _conn() as conn:
        conn.execute(
            "UPDATE ask_ai_usage_records SET status = ?, analysis_id = COALESCE(?, analysis_id) "
            "WHERE usage_id = ? AND org_id = ?",
            (status, analysis_id, usage_id, org_id),
        )
        conn.commit()
