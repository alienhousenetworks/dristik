"""Persistent public-grader state: results, per-visitor usage and the platform AI budget.

SQLite in WAL mode, so the cache and the limits survive restarts and are shared by every worker
process on the host. Visitors are stored only as an HMAC of their network address.
"""
from __future__ import annotations

import json
import os
import secrets
import sqlite3
from app.db.compat import connect as db_connect
import threading
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

_SCHEMA = """
CREATE TABLE IF NOT EXISTS grades (
    grade_id TEXT PRIMARY KEY,
    domain TEXT NOT NULL,
    topic TEXT,
    topic_source TEXT,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    technical_json TEXT NOT NULL,
    ai_status TEXT NOT NULL,
    ai_reason TEXT,
    ai_json TEXT,
    ai_started_at TEXT,
    ai_finished_at TEXT,
    ai_cost_usd REAL NOT NULL DEFAULT 0,
    ai_reserved_probes INTEGER NOT NULL DEFAULT 0,
    ai_reused_from TEXT
);
CREATE INDEX IF NOT EXISTS idx_grades_domain ON grades(domain, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_grades_expiry ON grades(expires_at);

CREATE TABLE IF NOT EXISTS client_usage (
    client_hash TEXT NOT NULL,
    day TEXT NOT NULL,
    grades INTEGER NOT NULL DEFAULT 0,
    ai_grades INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (client_hash, day)
);

CREATE TABLE IF NOT EXISTS ai_budget (
    day TEXT PRIMARY KEY,
    reserved_probes INTEGER NOT NULL DEFAULT 0,
    spent_usd REAL NOT NULL DEFAULT 0
);
"""

AI_TERMINAL = {"MEASURED", "FAILED", "NOT_CONFIGURED", "NOT_MEASURED", "BUDGET_EXCEEDED", "UNAVAILABLE"}


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def iso(ts: datetime) -> str:
    return ts.astimezone(timezone.utc).isoformat(timespec="seconds")


def parse(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def today() -> str:
    return utcnow().strftime("%Y-%m-%d")


class GraderStore:
    def __init__(self, path: str):
        self.path = path
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        self._lock = threading.Lock()
        with self._conn() as conn:
            conn.executescript(_SCHEMA)

    def _conn(self) -> sqlite3.Connection:
        conn = db_connect(self.path, timeout=15, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=15000")
        return conn

    # ------------------------------------------------------------------ grades
    def create_grade(self, *, domain: str, topic: Optional[str], topic_source: Optional[str],
                     technical: Dict[str, Any], ai_status: str, ai_reason: Optional[str],
                     ai: Optional[Dict[str, Any]] = None, reserved_probes: int = 0,
                     reused_from: Optional[str] = None, ttl_days: int = 30) -> Dict[str, Any]:
        grade_id = "gr_" + secrets.token_urlsafe(16)
        now = utcnow()
        with self._conn() as conn:
            conn.execute(
                "INSERT INTO grades (grade_id, domain, topic, topic_source, created_at, expires_at, technical_json, "
                "ai_status, ai_reason, ai_json, ai_reserved_probes, ai_reused_from, ai_finished_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (grade_id, domain, topic, topic_source, iso(now), iso(now + timedelta(days=ttl_days)),
                 json.dumps(technical), ai_status, ai_reason, json.dumps(ai) if ai is not None else None,
                 reserved_probes, reused_from, iso(now) if ai_status in AI_TERMINAL else None),
            )
        return self.get_grade(grade_id)  # type: ignore[return-value]

    def get_grade(self, grade_id: str) -> Optional[Dict[str, Any]]:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM grades WHERE grade_id = ?", (grade_id,)).fetchone()
        if not row:
            return None
        out = dict(row)
        if parse(out["expires_at"]) and parse(out["expires_at"]) < utcnow():
            return None
        out["technical"] = json.loads(out.pop("technical_json"))
        out["ai"] = json.loads(out.pop("ai_json")) if out.get("ai_json") else None
        return out

    def latest_for(self, domain: str, topic_key: Optional[str]) -> Optional[Dict[str, Any]]:
        """Newest unexpired grade of ``domain`` whose topic matches (None matches an inferred topic)."""
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT grade_id, topic, topic_source FROM grades WHERE domain = ? AND expires_at > ? "
                "ORDER BY created_at DESC LIMIT 20",
                (domain, iso(utcnow())),
            ).fetchall()
        for r in rows:
            if topic_key is None and r["topic_source"] != "visitor":
                return self.get_grade(r["grade_id"])
            if topic_key is not None and (r["topic"] or "").lower() == topic_key:
                return self.get_grade(r["grade_id"])
        return None

    def latest_ai_for(self, domain: str, topic: str, max_age: timedelta) -> Optional[Dict[str, Any]]:
        """Newest MEASURED AI result for this domain and topic, younger than ``max_age``."""
        with self._conn() as conn:
            row = conn.execute(
                "SELECT grade_id FROM grades WHERE domain = ? AND lower(topic) = ? AND ai_status = 'MEASURED' "
                "AND ai_finished_at > ? ORDER BY ai_finished_at DESC LIMIT 1",
                (domain, topic.lower(), iso(utcnow() - max_age)),
            ).fetchone()
        return self.get_grade(row["grade_id"]) if row else None

    def running_ai_for(self, domain: str, topic: str, stale_after: timedelta) -> Optional[Dict[str, Any]]:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT grade_id FROM grades WHERE domain = ? AND lower(topic) = ? AND ai_status IN ('QUEUED','RUNNING') "
                "AND created_at > ? ORDER BY created_at DESC LIMIT 1",
                (domain, topic.lower(), iso(utcnow() - stale_after)),
            ).fetchone()
        return self.get_grade(row["grade_id"]) if row else None

    def mark_ai(self, grade_id: str, status: str, *, reason: Optional[str] = None,
                ai: Optional[Dict[str, Any]] = None, cost_usd: Optional[float] = None) -> None:
        sets = ["ai_status = ?", "ai_reason = ?"]
        args: list = [status, reason]
        if status == "RUNNING":
            sets.append("ai_started_at = ?")
            args.append(iso(utcnow()))
        if status in AI_TERMINAL:
            sets.append("ai_finished_at = ?")
            args.append(iso(utcnow()))
        if ai is not None:
            sets.append("ai_json = ?")
            args.append(json.dumps(ai))
        if cost_usd is not None:
            sets.append("ai_cost_usd = ?")
            args.append(round(cost_usd, 6))
        args.append(grade_id)
        with self._conn() as conn:
            conn.execute(f"UPDATE grades SET {', '.join(sets)} WHERE grade_id = ?", args)

    def purge_expired(self) -> int:
        with self._conn() as conn:
            removed = conn.execute("DELETE FROM grades WHERE expires_at < ?", (iso(utcnow()),)).rowcount
            cutoff = (utcnow() - timedelta(days=7)).strftime("%Y-%m-%d")
            conn.execute("DELETE FROM client_usage WHERE day < ?", (cutoff,))
            return removed

    # ------------------------------------------------------------------ visitor quotas
    def take_client(self, client_hash: str, *, kind: str, limit: int) -> bool:
        """Atomically count one use of ``kind`` ('grades' | 'ai_grades') if under ``limit`` today."""
        column = {"grades": "grades", "ai_grades": "ai_grades"}[kind]
        day = today()
        with self._lock, self._conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.execute("INSERT OR IGNORE INTO client_usage (client_hash, day) VALUES (?, ?)", (client_hash, day))
                used = conn.execute(f"SELECT {column} FROM client_usage WHERE client_hash = ? AND day = ?",
                                    (client_hash, day)).fetchone()[0]
                if used >= limit:
                    conn.execute("COMMIT")
                    return False
                conn.execute(f"UPDATE client_usage SET {column} = {column} + 1 WHERE client_hash = ? AND day = ?",
                             (client_hash, day))
                conn.execute("COMMIT")
                return True
            except Exception:
                conn.execute("ROLLBACK")
                raise

    def give_back_client(self, client_hash: str, *, kind: str) -> None:
        column = {"grades": "grades", "ai_grades": "ai_grades"}[kind]
        with self._conn() as conn:
            conn.execute(f"UPDATE client_usage SET {column} = MAX(0, {column} - 1) WHERE client_hash = ? AND day = ?",
                         (client_hash, today()))

    # ------------------------------------------------------------------ platform AI budget
    def reserve_probes(self, probes: int, *, max_probes: int, max_usd: float) -> bool:
        """Reserve ``probes`` AI calls from today's budget. False when either cap would be passed."""
        day = today()
        with self._lock, self._conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.execute("INSERT OR IGNORE INTO ai_budget (day) VALUES (?)", (day,))
                row = conn.execute("SELECT reserved_probes, spent_usd FROM ai_budget WHERE day = ?", (day,)).fetchone()
                if row["reserved_probes"] + probes > max_probes or row["spent_usd"] >= max_usd:
                    conn.execute("COMMIT")
                    return False
                conn.execute("UPDATE ai_budget SET reserved_probes = reserved_probes + ? WHERE day = ?", (probes, day))
                conn.execute("COMMIT")
                return True
            except Exception:
                conn.execute("ROLLBACK")
                raise

    def settle_probes(self, *, reserved: int, used: int, cost_usd: float) -> None:
        """Return unused reservations and record what was actually spent."""
        with self._conn() as conn:
            conn.execute(
                "UPDATE ai_budget SET reserved_probes = MAX(0, reserved_probes - ?), spent_usd = spent_usd + ? WHERE day = ?",
                (max(0, reserved - used), max(0.0, cost_usd), today()),
            )

    def budget_today(self) -> Dict[str, Any]:
        with self._conn() as conn:
            row = conn.execute("SELECT reserved_probes, spent_usd FROM ai_budget WHERE day = ?", (today(),)).fetchone()
        return {"day": today(), "reserved_probes": row["reserved_probes"] if row else 0,
                "spent_usd": round(row["spent_usd"], 4) if row else 0.0}


_STORE: Optional[GraderStore] = None
_STORE_LOCK = threading.Lock()


def default_path() -> str:
    from app.core.config import data_path, settings

    return settings.PUBLIC_GRADER_DB_PATH or os.getenv("PUBLIC_GRADER_DB_PATH") or data_path("dristik_public_grader.db")


def get_store() -> GraderStore:
    global _STORE
    path = default_path()
    with _STORE_LOCK:
        if _STORE is None or _STORE.path != path:
            _STORE = GraderStore(path)
        return _STORE
