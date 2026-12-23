"""
Managed Agency Fulfillment Desk & Client Approval Portal API.

Supports Done-For-You Monthly Retainer delivery:
  - Internal Agency Fulfillment Queue (QA sign-off, SLA tracking, client packets)
  - Token-scoped Client Approval Portal (review monthly fixes, articles, CRO tests & PR targets -> 1-click Approve or Request Revision).
"""
from __future__ import annotations

import json
import secrets
import sqlite3
from app.db.compat import connect as db_connect
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from app.authority_growth.campaign_engine import authority_campaign_engine
from app.content_studio.pipeline import content_studio
from app.cro.experiment_orchestrator import cro_experiment_orchestrator
from app.domain.enums import PatchApprovalStatus
from app.identity.access import require_analysis
from app.identity.authorizer import Authorizer, UserIdentity
from app.identity.deps import get_current_user, require_permission
from app.remediation.approval import approval_manager
from app.remediation.store import remediation_store

router = APIRouter(prefix="/agency-desk", tags=["Managed Agency Fulfillment Desk"])


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


class AgencyDeskStore:
    """Durable SQLite store for Managed Agency monthly deliverable packets and client sign-offs."""

    def __init__(self, database_path: Optional[str] = None):
        if database_path is None:
            from app.core.config import settings
            database_path = settings.AUTH_DATABASE_PATH
        self.database_path = str(database_path)
        Path(self.database_path).parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        db = db_connect(self.database_path, timeout=15)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA busy_timeout=15000")
        return db

    def _init_schema(self) -> None:
        with self._connect() as db:
            db.execute(
                """CREATE TABLE IF NOT EXISTS agency_approval_packets (
                    packet_id TEXT PRIMARY KEY,
                    share_token TEXT UNIQUE NOT NULL,
                    analysis_id TEXT NOT NULL,
                    org_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'AWAITING_CLIENT',
                    sla_due_at TEXT NOT NULL,
                    qa_reviewer TEXT NOT NULL,
                    snapshot_json TEXT NOT NULL,
                    client_decision_by TEXT,
                    client_notes TEXT,
                    decided_at TEXT,
                    expires_at TEXT,
                    revoked_at TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )"""
            )
            cols = {r["name"] for r in db.execute("PRAGMA table_info(agency_approval_packets)").fetchall()}
            if "expires_at" not in cols:
                db.execute("ALTER TABLE agency_approval_packets ADD COLUMN expires_at TEXT")
            if "revoked_at" not in cols:
                db.execute("ALTER TABLE agency_approval_packets ADD COLUMN revoked_at TEXT")
            db.execute(
                "CREATE INDEX IF NOT EXISTS idx_agency_packets_org ON agency_approval_packets(org_id, created_at)"
            )

    @staticmethod
    def _row_to_dict(row: sqlite3.Row) -> Dict[str, Any]:
        item = dict(row)
        item["snapshot"] = json.loads(item.pop("snapshot_json") or "{}")
        return item

    def create_packet(
        self,
        *,
        analysis_id: str,
        org_id: str,
        title: str,
        qa_reviewer: str,
        snapshot: Dict[str, Any],
        sla_days: int = 3,
    ) -> Dict[str, Any]:
        packet_id = f"pkt_{uuid.uuid4().hex[:10]}"
        token = f"drk_{secrets.token_urlsafe(24)}"
        now = _now()
        sla_due = _iso(now + timedelta(days=max(1, sla_days)))
        expires_at = _iso(now + timedelta(days=14))
        now_s = _iso(now)
        with self._connect() as db:
            db.execute(
                """INSERT INTO agency_approval_packets
                   (packet_id, share_token, analysis_id, org_id, title, status, sla_due_at,
                    qa_reviewer, snapshot_json, expires_at, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, 'AWAITING_CLIENT', ?, ?, ?, ?, ?, ?)""",
                (
                    packet_id,
                    token,
                    analysis_id,
                    org_id,
                    title.strip(),
                    sla_due,
                    qa_reviewer,
                    json.dumps(snapshot, default=str),
                    expires_at,
                    now_s,
                    now_s,
                ),
            )
            row = db.execute("SELECT * FROM agency_approval_packets WHERE packet_id = ?", (packet_id,)).fetchone()
        return self._row_to_dict(row)

    def get_by_token(self, share_token: str) -> Optional[Dict[str, Any]]:
        with self._connect() as db:
            row = db.execute(
                "SELECT * FROM agency_approval_packets WHERE share_token = ?", (share_token,)
            ).fetchone()
        return self._row_to_dict(row) if row else None

    def revoke_packet(self, packet_id: str, org_id: str) -> bool:
        now_s = _iso(_now())
        with self._connect() as db:
            cur = db.execute(
                "UPDATE agency_approval_packets SET revoked_at = ?, updated_at = ? "
                "WHERE packet_id = ? AND org_id = ? AND revoked_at IS NULL",
                (now_s, now_s, packet_id, org_id),
            )
            return cur.rowcount > 0

    def list_packets(self, *, org_id: Optional[str] = None) -> List[Dict[str, Any]]:
        with self._connect() as db:
            if org_id:
                rows = db.execute(
                    "SELECT * FROM agency_approval_packets WHERE org_id = ? ORDER BY created_at DESC LIMIT 100",
                    (org_id,),
                ).fetchall()
            else:
                rows = db.execute(
                    "SELECT * FROM agency_approval_packets ORDER BY created_at DESC LIMIT 100"
                ).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def record_decision(
        self,
        share_token: str,
        *,
        decision: str,
        client_name_or_email: str,
        notes: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        status = "APPROVED" if decision.upper() == "APPROVE" else "REVISION_REQUESTED"
        now_s = _iso(_now())
        with self._connect() as db:
            db.execute(
                """UPDATE agency_approval_packets
                   SET status = ?, client_decision_by = ?, client_notes = ?, decided_at = ?, updated_at = ?
                   WHERE share_token = ?""",
                (status, client_name_or_email.strip(), notes, now_s, now_s, share_token),
            )
            row = db.execute(
                "SELECT * FROM agency_approval_packets WHERE share_token = ?", (share_token,)
            ).fetchone()
        return self._row_to_dict(row) if row else None

    def revoke_packet(self, packet_id: str, org_id: str) -> bool:
        now_s = _iso(_now())
        with self._connect() as db:
            cur = db.execute(
                "UPDATE agency_approval_packets SET revoked_at = ?, updated_at = ? "
                "WHERE packet_id = ? AND org_id = ? AND revoked_at IS NULL",
                (now_s, now_s, packet_id, org_id),
            )
            return cur.rowcount > 0


agency_desk_store = AgencyDeskStore()


class CreatePacketRequest(BaseModel):
    title: str = Field(..., min_length=3, max_length=160)
    sla_days: int = Field(default=3, ge=1, le=30)


class ClientDecisionRequest(BaseModel):
    decision: str = Field(..., description="APPROVE | REQUEST_REVISION")
    reviewer_email: str = Field(..., min_length=3, max_length=160)
    notes: Optional[str] = None


@router.get("/queue")
def get_agency_fulfillment_queue(user: UserIdentity = Depends(get_current_user)):
    """Return Managed Agency fulfillment queue scoped to the caller's organization (or all orgs for admins)."""
    is_admin = Authorizer.is_system(user)
    packets = agency_desk_store.list_packets(org_id=None if is_admin else user.org_id)
    summary = {
        "total": len(packets),
        "awaiting_client": sum(1 for p in packets if p["status"] == "AWAITING_CLIENT"),
        "approved": sum(1 for p in packets if p["status"] == "APPROVED"),
        "revision_requested": sum(1 for p in packets if p["status"] == "REVISION_REQUESTED"),
    }
    return {"summary": summary, "packets": packets}


@router.post("/{analysis_id}/packets")
def create_client_approval_packet(
    analysis_id: str,
    req: CreatePacketRequest,
    user: UserIdentity = Depends(require_permission("patches:approve")),
):
    """Bundle QA-reviewed fixes, content drafts, CRO experiments, and authority pitches into a Client Approval Packet."""
    run = require_analysis(analysis_id, user)
    patches = remediation_store.list_patches(analysis_id=run.analysis_id, org_id=run.org_id)
    sprints = remediation_store.list_sprints(analysis_id=run.analysis_id, org_id=run.org_id)
    content_items = content_studio.list_items(analysis_id=run.analysis_id, org_id=run.org_id)
    experiments = cro_experiment_orchestrator.list_experiments(analysis_id=run.analysis_id, org_id=run.org_id)
    authority_targets = authority_campaign_engine.list_targets(analysis_id=run.analysis_id, org_id=run.org_id)

    snapshot = {
        "website_url": run.website_url,
        "patch_ids": [p.patch_id for p in patches],
        "patches_preview": [
            {"patch_id": p.patch_id, "title": p.title, "risk_level": p.risk_level.value, "status": p.approval_status.value}
            for p in patches[:25]
        ],
        "sprints_count": len(sprints),
        "content_item_ids": [c["item_id"] for c in content_items],
        "content_preview": [{"item_id": c["item_id"], "title": c["title"], "status": c["status"]} for c in content_items[:15]],
        "experiments_count": len(experiments),
        "authority_targets_count": len(authority_targets),
    }

    packet = agency_desk_store.create_packet(
        analysis_id=run.analysis_id,
        org_id=run.org_id,
        title=req.title,
        qa_reviewer=user.email or user.user_id,
        snapshot=snapshot,
        sla_days=req.sla_days,
    )
    return {"packet": packet}


def _assert_portal_token_valid(packet: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not packet:
        raise HTTPException(status_code=404, detail="Approval packet not found")
    if packet.get("revoked_at"):
        raise HTTPException(status_code=410, detail="This approval link has been revoked.")
    if packet.get("expires_at") and str(packet["expires_at"]) < _iso(_now()):
        raise HTTPException(status_code=410, detail="This approval link has expired.")
    return packet


@router.post("/packets/{packet_id}/revoke")
def revoke_client_approval_packet(
    packet_id: str,
    user: UserIdentity = Depends(require_permission("patches:approve")),
):
    if not agency_desk_store.revoke_packet(packet_id, user.org_id):
        raise HTTPException(status_code=404, detail="Approval packet not found or already revoked.")
    return {"revoked": True, "packet_id": packet_id}


@router.get("/portal/{share_token}")
def view_client_approval_portal(share_token: str):
    """Read-only token-scoped Client Approval Portal with white-label branding & expiry enforcement."""
    from app.identity.tenancy.white_label import get_persisted_white_label

    packet = _assert_portal_token_valid(agency_desk_store.get_by_token(share_token))
    wl = get_persisted_white_label(packet["org_id"])
    return {"packet": packet, "branding": wl}


@router.post("/portal/{share_token}/decide")
async def decide_client_approval_packet(share_token: str, req: ClientDecisionRequest):
    """Record client sign-off (APPROVE or REQUEST_REVISION) and cascade approval to included pending patches/content."""
    # Many blocking database writes: keep them off the event loop.
    return await run_in_threadpool(_decide_packet, share_token, req)


def _decide_packet(share_token: str, req: ClientDecisionRequest) -> Dict[str, Any]:
    packet = _assert_portal_token_valid(agency_desk_store.get_by_token(share_token))
    decision = req.decision.strip().upper()
    if decision not in {"APPROVE", "REQUEST_REVISION"}:
        raise HTTPException(status_code=400, detail="decision must be APPROVE or REQUEST_REVISION")

    updated = agency_desk_store.record_decision(
        share_token,
        decision=decision,
        client_name_or_email=req.reviewer_email,
        notes=req.notes,
    )

    approved_patches = 0
    approved_content = 0
    if decision == "APPROVE":
        snap = packet.get("snapshot") or {}
        for pid in snap.get("patch_ids") or []:
            p = remediation_store.get_patch(pid)
            if p and p.approval_status == PatchApprovalStatus.PENDING:
                p = approval_manager.approve_patch(p, approver=req.reviewer_email, notes=req.notes)
                remediation_store.upsert_patch(p, analysis_id=packet["analysis_id"], org_id=packet["org_id"])
                approved_patches += 1
        for cid in snap.get("content_item_ids") or []:
            item = content_studio.get_item(cid)
            if item and item["status"] == "DRAFT_READY":
                content_studio.approve_item(cid)
                approved_content += 1

    return {
        "packet": updated,
        "cascaded_approvals": {"patches": approved_patches, "content_items": approved_content},
    }
