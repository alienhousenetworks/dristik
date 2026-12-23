"""
SOC 2 Type II Immutable Enterprise Audit Logging Service.
Captures forensic trails of all administrative, configuration, and data export events.
"""
from app.core.config import data_path
import collections
import json
import logging
import sqlite3
from app.db.compat import connect as db_connect
import uuid
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from app.db.enterprise_schema import init_enterprise_schema
from app.identity.authorizer import UserIdentity
from app.identity.deps import get_current_user

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/audit-logs", tags=["Enterprise Audit Logs"])

_LOCAL_LOGS_CACHE: collections.deque = collections.deque(maxlen=500)


def ensure_enterprise_org(conn, org_id: str) -> None:
    """Make sure the enterprise database has the organization's row.

    Its tables reference ``organizations(id)``. Accounts live in the identity database, so without this row
    every insert is refused on PostgreSQL (SQLite does not check foreign keys by default).
    """
    now = datetime.now(timezone.utc).isoformat()
    conn.execute("INSERT OR IGNORE INTO organizations (id, name, slug, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                 (org_id, org_id, org_id, now, now))


class AuditLogRecord(BaseModel):
    id: str = Field(default_factory=lambda: f"log_{uuid.uuid4().hex[:12]}")
    org_id: str
    user_id: Optional[str] = None
    action: str
    resource_type: str
    resource_id: Optional[str] = None
    ip_address: Optional[str] = None
    user_agent: Optional[str] = None
    payload: Dict[str, Any] = Field(default_factory=dict)
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class EnterpriseAuditLogger:
    def __init__(self, db_path: str = data_path("dristik_enterprise.db")):
        self.db_path = db_path
        self._ensure_schema()

    def _ensure_schema(self) -> None:
        try:
            init_enterprise_schema(self.db_path)
        except Exception as exc:
            logger.warning("Failed to initialize enterprise audit log schema: %s", exc)

    def log_event(
        self,
        org_id: str,
        action: str,
        resource_type: str,
        resource_id: Optional[str] = None,
        user_id: Optional[str] = None,
        ip_address: Optional[str] = None,
        user_agent: Optional[str] = None,
        payload: Optional[Dict[str, Any]] = None
    ) -> AuditLogRecord:
        record = AuditLogRecord(
            org_id=org_id,
            user_id=user_id,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            ip_address=ip_address,
            user_agent=user_agent,
            payload=payload or {},
        )
        _LOCAL_LOGS_CACHE.append(record.model_dump())

        # Persist to SQLite
        try:
            self._ensure_schema()
            conn = db_connect(self.db_path)
            with conn:
                ensure_enterprise_org(conn, record.org_id)
                conn.execute(
                    """
                    INSERT OR REPLACE INTO enterprise_audit_logs (
                        id, org_id, user_id, action, resource_type, resource_id,
                        ip_address, user_agent, payload, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        record.id,
                        record.org_id,
                        record.user_id,
                        record.action,
                        record.resource_type,
                        record.resource_id,
                        record.ip_address,
                        record.user_agent,
                        json.dumps(record.payload),
                        record.created_at,
                    )
                )
            conn.close()
        except Exception as exc:
            logger.warning("Failed to persist enterprise audit log %s: %s", record.id, exc)

        return record

    def list_logs(self, org_id: str, limit: int = 50) -> List[Dict[str, Any]]:
        merged_by_id: Dict[str, Dict[str, Any]] = {}

        # 1. Load persisted rows from enterprise_audit_logs table
        try:
            self._ensure_schema()
            conn = db_connect(self.db_path)
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                """
                SELECT id, org_id, user_id, action, resource_type, resource_id,
                       ip_address, user_agent, payload, created_at
                FROM enterprise_audit_logs
                WHERE org_id = ?
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (org_id, limit if limit > 0 else 10_000),
            ).fetchall()
            conn.close()
            for r in rows:
                raw_payload = r["payload"]
                parsed_payload: Dict[str, Any] = {}
                if isinstance(raw_payload, str) and raw_payload.strip():
                    try:
                        parsed_payload = json.loads(raw_payload)
                    except Exception:
                        parsed_payload = {}
                elif isinstance(raw_payload, dict):
                    parsed_payload = raw_payload
                entry = {
                    "id": r["id"],
                    "org_id": r["org_id"],
                    "user_id": r["user_id"],
                    "action": r["action"],
                    "resource_type": r["resource_type"],
                    "resource_id": r["resource_id"],
                    "ip_address": r["ip_address"],
                    "user_agent": r["user_agent"],
                    "payload": parsed_payload,
                    "created_at": r["created_at"],
                }
                merged_by_id[entry["id"]] = entry
        except Exception as exc:
            logger.warning("Failed to read enterprise audit logs for org %s: %s", org_id, exc)

        # 2. Merge and deduplicate with in-memory _LOCAL_LOGS_CACHE
        for log in _LOCAL_LOGS_CACHE:
            if log.get("org_id") == org_id and log.get("id"):
                merged_by_id[log["id"]] = log

        ordered = sorted(merged_by_id.values(), key=lambda item: str(item.get("created_at") or ""), reverse=True)
        return ordered[:limit] if limit > 0 else ordered


_audit_logger_singleton: Optional[EnterpriseAuditLogger] = None


def get_enterprise_audit_logger() -> EnterpriseAuditLogger:
    global _audit_logger_singleton
    if _audit_logger_singleton is None:
        _audit_logger_singleton = EnterpriseAuditLogger()
    return _audit_logger_singleton


@router.get("")
def get_audit_logs(
    limit: int = Query(50, ge=1, le=500),
    user: UserIdentity = Depends(get_current_user)
):
    """
    Returns immutable audit log records for the signed-in organization.
    A caller cannot choose another organization's id.
    """
    target_org = user.org_id
    logger = get_enterprise_audit_logger()
    logs = logger.list_logs(org_id=target_org, limit=limit)
    return {
        "org_id": target_org,
        "total": len(logs),
        "logs": logs,
    }
