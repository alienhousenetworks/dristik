"""Frontend errors reported by the browser (render crashes, uncaught errors, unhandled rejections).

Stored in the shared data-platform database so every API server sees them; repeats of the same error
(same kind, message and top stack frame) are counted on one row instead of adding rows.
"""
from __future__ import annotations

import hashlib
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

logger = logging.getLogger("dristik.client_errors")

_SQL = ("CREATE TABLE IF NOT EXISTS client_errors (fingerprint TEXT PRIMARY KEY, kind TEXT NOT NULL, "
        "message TEXT NOT NULL, stack TEXT, component_stack TEXT, url TEXT, release TEXT, org_id TEXT, "
        "user_agent TEXT, first_seen TEXT NOT NULL, last_seen TEXT NOT NULL, count INTEGER NOT NULL DEFAULT 1)")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _conn():
    from app.data_platform import store
    from app.db.compat import connect as db_connect

    conn = db_connect(store.db_path(), timeout=10)
    conn.execute(_SQL)
    return conn


def fingerprint(kind: str, message: str, stack: Optional[str]) -> str:
    top = next((ln.strip() for ln in (stack or "").splitlines()[1:] if ln.strip()), "")
    return hashlib.sha256(f"{kind}|{message[:300]}|{top[:300]}".encode()).hexdigest()[:32]


def record(report: Dict[str, Any], *, org_id: Optional[str], user_agent: str) -> str:
    fp = fingerprint(report["kind"], report["message"], report.get("stack"))
    now = _now().isoformat()
    conn = _conn()
    try:
        conn.execute(
            "INSERT INTO client_errors (fingerprint, kind, message, stack, component_stack, url, release, org_id, user_agent, "
            "first_seen, last_seen, count) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1) "
            "ON CONFLICT(fingerprint) DO UPDATE SET count = client_errors.count + 1, last_seen = excluded.last_seen, "
            "url = excluded.url, release = excluded.release",
            (fp, report["kind"], report["message"], report.get("stack"), report.get("component_stack"), report.get("url"),
             report.get("release"), org_id, user_agent[:300], now, now),
        )
        conn.commit()
    finally:
        conn.close()
    logger.error("Frontend %s on %s: %s", report["kind"], report.get("url") or "?", report["message"][:300],
                 extra={"fingerprint": fp, "org_id": org_id})
    _to_sentry(report, fp, org_id)
    return fp


def _to_sentry(report: Dict[str, Any], fp: str, org_id: Optional[str]) -> None:
    try:
        import sentry_sdk  # type: ignore
    except ImportError:
        return
    if not sentry_sdk.get_client().is_active():  # SENTRY_DSN not set
        return
    with sentry_sdk.new_scope() as scope:
        scope.set_tag("source", "frontend")
        scope.set_tag("kind", report["kind"])
        scope.set_tag("url", report.get("url") or "")
        if org_id:
            scope.set_tag("org_id", org_id)
        scope.fingerprint = ["frontend", fp]
        scope.set_extra("stack", (report.get("stack") or "")[:8000])
        scope.set_extra("component_stack", (report.get("component_stack") or "")[:4000])
        sentry_sdk.capture_message(f"[frontend] {report['message'][:300]}", level="error")


def recent(limit: int = 100, days: int = 7) -> List[Dict[str, Any]]:
    since = (_now() - timedelta(days=days)).isoformat()
    conn = _conn()
    try:
        rows = conn.execute(
            "SELECT fingerprint, kind, message, stack, component_stack, url, release, org_id, user_agent, first_seen, last_seen, count "
            "FROM client_errors WHERE last_seen >= ? ORDER BY last_seen DESC LIMIT ?", (since, limit)).fetchall()
    finally:
        conn.close()
    keys = ("fingerprint", "kind", "message", "stack", "component_stack", "url", "release", "org_id", "user_agent",
            "first_seen", "last_seen", "count")
    return [dict(zip(keys, tuple(r))) for r in rows]


def last_24h() -> Dict[str, int]:
    since = (_now() - timedelta(hours=24)).isoformat()
    conn = _conn()
    try:
        row = conn.execute("SELECT COUNT(*), COALESCE(SUM(count), 0) FROM client_errors WHERE last_seen >= ?", (since,)).fetchone()
    finally:
        conn.close()
    return {"distinct": int(row[0] or 0), "events": int(row[1] or 0)}
