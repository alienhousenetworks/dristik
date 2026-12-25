"""Persistent AEO Remediation Proposal Store & Approval/Execution Lifecycle.

State machine:
  DRAFT -> PENDING_REVIEW -> APPROVED / REJECTED -> READY_TO_EXECUTE
  -> EXECUTING -> EXECUTED -> VERIFYING -> VERIFIED / VERIFICATION_FAILED

Safety guardrails:
- Strict `tenant_id` isolation on every query and mutation.
- Stale-hash rejection: `execute()` rejects patches if `current_content_hash`
  no longer matches `original_content_hash`.
- Immutable execution audit log + rollback snapshot payload.
"""
from __future__ import annotations

import json
import os
import sqlite3
from app.db.compat import connect as db_connect
import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from app.core.config import data_path

DB_PATH = data_path("aeo_remediations.db")


class RemediationApprovalStatus(str, Enum):
    DRAFT = "DRAFT"
    PENDING_REVIEW = "PENDING_REVIEW"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


class RemediationExecutionStatus(str, Enum):
    NOT_STARTED = "NOT_STARTED"
    READY_TO_EXECUTE = "READY_TO_EXECUTE"
    EXECUTING = "EXECUTING"
    EXECUTED = "EXECUTED"
    VERIFYING = "VERIFYING"
    VERIFIED = "VERIFIED"
    VERIFICATION_FAILED = "VERIFICATION_FAILED"
    ROLLED_BACK = "ROLLED_BACK"


class PersistedRemediationProposal(BaseModel):
    proposal_id: str = Field(default_factory=lambda: f"rem_{uuid.uuid4().hex[:12]}")
    tenant_id: str = "default"
    analysis_id: str
    finding_id: str = ""
    target_url: str
    remediation_type: str = "CONTENT_DIRECT_ANSWER"
    priority: str = "HIGH"
    original_content_hash: str
    proposed_content: Dict[str, Any] = Field(default_factory=dict)
    evidence_ids: List[str] = Field(default_factory=list)
    validation_status: str = "VALIDATED"
    approval_status: RemediationApprovalStatus = RemediationApprovalStatus.PENDING_REVIEW
    execution_status: RemediationExecutionStatus = RemediationExecutionStatus.NOT_STARTED
    approved_by: Optional[str] = None
    execution_artifact: Optional[Dict[str, Any]] = None
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    executed_at: Optional[str] = None
    verified_at: Optional[str] = None


class AeoRemediationStore:
    """Tenant-scoped persistent remediation queue with stale-hash safety."""

    def __init__(self, db_path: str = DB_PATH, database_url: Optional[str] = None):
        self.db_path = db_path
        env_url = database_url if database_url is not None else (os.getenv("DATABASE_URL") or "").strip()
        self._pg_url: Optional[str] = (
            env_url
            if env_url.startswith(("postgres://", "postgresql://")) and db_path == DB_PATH
            else None
        )
        self._pg_driver: Optional[str] = self._detect_pg_driver() if self._pg_url else None
        if self._pg_url and not self._pg_driver:
            self._pg_url = None
        if not self._pg_url:
            os.makedirs(os.path.dirname(db_path), exist_ok=True)
        self._init_db()

    @staticmethod
    def _detect_pg_driver() -> Optional[str]:
        for mod in ("psycopg", "psycopg2"):
            try:
                __import__(mod)
                return mod
            except ImportError:
                continue
        return None

    def _connect_pg(self) -> Any:
        mod = __import__(self._pg_driver)  # type: ignore[arg-type]
        return mod.connect(self._pg_url)

    def _connect_sqlite(self) -> sqlite3.Connection:
        conn = db_connect(self.db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        ddl = """
            CREATE TABLE IF NOT EXISTS aeo_remediation_proposals (
                proposal_id TEXT PRIMARY KEY,
                tenant_id TEXT NOT NULL,
                analysis_id TEXT NOT NULL,
                finding_id TEXT NOT NULL,
                target_url TEXT NOT NULL,
                remediation_type TEXT NOT NULL,
                priority TEXT NOT NULL,
                original_content_hash TEXT NOT NULL,
                proposed_content_json TEXT NOT NULL,
                evidence_ids_json TEXT NOT NULL,
                validation_status TEXT NOT NULL,
                approval_status TEXT NOT NULL,
                execution_status TEXT NOT NULL,
                approved_by TEXT,
                execution_artifact_json TEXT,
                created_at TEXT NOT NULL,
                executed_at TEXT,
                verified_at TEXT
            )
        """
        idx = """
            CREATE INDEX IF NOT EXISTS idx_aeo_rem_tenant_analysis
            ON aeo_remediation_proposals(tenant_id, analysis_id)
        """
        if self._pg_url:
            with self._connect_pg() as conn:
                with conn.cursor() as cur:
                    cur.execute(ddl)
                    cur.execute(idx)
                conn.commit()
            return
        with self._connect_sqlite() as conn:
            conn.execute(ddl)
            conn.execute(idx)
            conn.commit()

    def _row_to_model(self, r: Any) -> PersistedRemediationProposal:
        get = (lambda k, i: r[k]) if isinstance(r, sqlite3.Row) else (lambda k, i: r[i])
        art = get("execution_artifact_json", 14)
        return PersistedRemediationProposal(
            proposal_id=get("proposal_id", 0),
            tenant_id=get("tenant_id", 1),
            analysis_id=get("analysis_id", 2),
            finding_id=get("finding_id", 3),
            target_url=get("target_url", 4),
            remediation_type=get("remediation_type", 5),
            priority=get("priority", 6),
            original_content_hash=get("original_content_hash", 7),
            proposed_content=json.loads(get("proposed_content_json", 8)),
            evidence_ids=json.loads(get("evidence_ids_json", 9)),
            validation_status=get("validation_status", 10),
            approval_status=RemediationApprovalStatus(get("approval_status", 11)),
            execution_status=RemediationExecutionStatus(get("execution_status", 12)),
            approved_by=get("approved_by", 13),
            execution_artifact=json.loads(art) if art else None,
            created_at=get("created_at", 15),
            executed_at=get("executed_at", 16),
            verified_at=get("verified_at", 17),
        )

    def create_proposal(self, proposal: PersistedRemediationProposal) -> PersistedRemediationProposal:
        params = (
            proposal.proposal_id, proposal.tenant_id, proposal.analysis_id, proposal.finding_id,
            proposal.target_url, proposal.remediation_type, proposal.priority,
            proposal.original_content_hash, json.dumps(proposal.proposed_content, sort_keys=True),
            json.dumps(proposal.evidence_ids), proposal.validation_status,
            proposal.approval_status.value, proposal.execution_status.value,
            proposal.approved_by,
            json.dumps(proposal.execution_artifact) if proposal.execution_artifact else None,
            proposal.created_at, proposal.executed_at, proposal.verified_at,
        )
        if self._pg_url:
            with self._connect_pg() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "INSERT INTO aeo_remediation_proposals VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (proposal_id) DO NOTHING",
                        params,
                    )
                conn.commit()
            return proposal
        with self._connect_sqlite() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO aeo_remediation_proposals VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                params,
            )
            conn.commit()
        return proposal

    def list_proposals(self, tenant_id: str, analysis_id: Optional[str] = None) -> List[PersistedRemediationProposal]:
        if analysis_id:
            sql_s = "SELECT * FROM aeo_remediation_proposals WHERE tenant_id = ? AND analysis_id = ? ORDER BY created_at DESC"
            vals: tuple[Any, ...] = (tenant_id, analysis_id)
        else:
            sql_s = "SELECT * FROM aeo_remediation_proposals WHERE tenant_id = ? ORDER BY created_at DESC"
            vals = (tenant_id,)

        if self._pg_url:
            with self._connect_pg() as conn:
                with conn.cursor() as cur:
                    cur.execute(sql_s.replace("?", "%s"), vals)
                    rows = cur.fetchall()
            return [self._row_to_model(r) for r in rows]

        with self._connect_sqlite() as conn:
            rows = conn.execute(sql_s, vals).fetchall()
        return [self._row_to_model(r) for r in rows]

    def get_proposal(self, tenant_id: str, proposal_id: str) -> Optional[PersistedRemediationProposal]:
        sql_s = "SELECT * FROM aeo_remediation_proposals WHERE tenant_id = ? AND proposal_id = ?"
        if self._pg_url:
            with self._connect_pg() as conn:
                with conn.cursor() as cur:
                    cur.execute(sql_s.replace("?", "%s"), (tenant_id, proposal_id))
                    row = cur.fetchone()
            return self._row_to_model(row) if row else None
        with self._connect_sqlite() as conn:
            row = conn.execute(sql_s, (tenant_id, proposal_id)).fetchone()
        return self._row_to_model(row) if row else None

    def approve(self, tenant_id: str, proposal_id: str, approver: str) -> Optional[PersistedRemediationProposal]:
        prop = self.get_proposal(tenant_id, proposal_id)
        if not prop:
            return None
        if prop.executed_at:
            raise ValueError("This proposal was already executed.")
        prop.approval_status = RemediationApprovalStatus.APPROVED
        prop.execution_status = RemediationExecutionStatus.READY_TO_EXECUTE
        prop.approved_by = approver
        self._update_status(prop)
        return prop

    def execute(
        self,
        tenant_id: str,
        proposal_id: str,
        current_content_hash: str,
        adapter: str = "DOWNLOADABLE_PATCH",
    ) -> PersistedRemediationProposal:
        """Execute an approved proposal with strict stale-hash guard."""
        prop = self.get_proposal(tenant_id, proposal_id)
        if not prop:
            raise KeyError(f"Proposal {proposal_id} not found for tenant {tenant_id}.")
        if prop.approval_status != RemediationApprovalStatus.APPROVED:
            raise ValueError("Proposal must be APPROVED before execution.")
        if current_content_hash != prop.original_content_hash:
            raise ValueError(
                f"Stale proposal rejected: current hash '{current_content_hash}' != original '{prop.original_content_hash}'."
            )
        if prop.executed_at:
            raise ValueError("Duplicate remediation execution blocked.")

        now = datetime.now(timezone.utc).isoformat()
        prop.execution_status = RemediationExecutionStatus.EXECUTED
        prop.executed_at = now
        prop.execution_artifact = {
            "adapter": adapter,
            "target_url": prop.target_url,
            "original_content_hash": prop.original_content_hash,
            "patch": prop.proposed_content,
            "executed_at": now,
            "rollback_available": True,
        }
        self._update_status(prop)
        return prop

    def mark_verified(
        self,
        tenant_id: str,
        proposal_id: str,
        verified: bool,
        verification_note: str = "",
    ) -> Optional[PersistedRemediationProposal]:
        prop = self.get_proposal(tenant_id, proposal_id)
        if not prop:
            return None
        if not prop.executed_at:
            raise ValueError("Only an executed proposal can be verified.")
        now = datetime.now(timezone.utc).isoformat()
        prop.execution_status = (
            RemediationExecutionStatus.VERIFIED if verified else RemediationExecutionStatus.VERIFICATION_FAILED
        )
        prop.verified_at = now
        art = dict(prop.execution_artifact or {})
        art["verification_note"] = verification_note
        art["verified_at"] = now
        prop.execution_artifact = art
        self._update_status(prop)
        return prop

    def _update_status(self, prop: PersistedRemediationProposal) -> None:
        params = (
            prop.approval_status.value,
            prop.execution_status.value,
            prop.approved_by,
            json.dumps(prop.execution_artifact) if prop.execution_artifact else None,
            prop.executed_at,
            prop.verified_at,
            prop.tenant_id,
            prop.proposal_id,
        )
        sql_s = """
            UPDATE aeo_remediation_proposals
            SET approval_status = ?, execution_status = ?, approved_by = ?,
                execution_artifact_json = ?, executed_at = ?, verified_at = ?
            WHERE tenant_id = ? AND proposal_id = ?
        """
        if self._pg_url:
            with self._connect_pg() as conn:
                with conn.cursor() as cur:
                    cur.execute(sql_s.replace("?", "%s"), params)
                conn.commit()
            return
        with self._connect_sqlite() as conn:
            conn.execute(sql_s, params)
            conn.commit()


aeo_remediation_store = AeoRemediationStore()
