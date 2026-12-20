"""Durable tenant-scoped storage for remediation patches, sprints, deployments, and rollback snapshots."""
from __future__ import annotations

import json
import sqlite3
from app.db.compat import connect as db_connect
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.domain.models import RemediationPatch


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class RemediationStore:
    """SQLite-backed store replacing the ephemeral in-memory _PATCH_REGISTRY and _snapshots dicts."""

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
                """CREATE TABLE IF NOT EXISTS remediation_patches (
                    patch_id TEXT PRIMARY KEY,
                    analysis_id TEXT NOT NULL,
                    org_id TEXT NOT NULL,
                    finding_id TEXT,
                    approval_status TEXT NOT NULL,
                    patch_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )"""
            )
            db.execute(
                "CREATE INDEX IF NOT EXISTS idx_rem_patches_analysis_org ON remediation_patches(analysis_id, org_id)"
            )
            db.execute(
                """CREATE TABLE IF NOT EXISTS remediation_sprints (
                    sprint_id TEXT PRIMARY KEY,
                    analysis_id TEXT NOT NULL,
                    org_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'DRAFT',
                    integration_id TEXT,
                    patch_ids_json TEXT NOT NULL DEFAULT '[]',
                    credit_cost INTEGER NOT NULL DEFAULT 0,
                    deployment_summary_json TEXT NOT NULL DEFAULT '{}',
                    created_by TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )"""
            )
            db.execute(
                "CREATE INDEX IF NOT EXISTS idx_rem_sprints_org ON remediation_sprints(org_id, analysis_id)"
            )
            db.execute(
                """CREATE TABLE IF NOT EXISTS remediation_deployments (
                    deployment_id TEXT PRIMARY KEY,
                    patch_id TEXT NOT NULL,
                    sprint_id TEXT,
                    analysis_id TEXT NOT NULL,
                    org_id TEXT NOT NULL,
                    integration_id TEXT NOT NULL,
                    provider TEXT NOT NULL,
                    execution_mode TEXT NOT NULL,
                    status TEXT NOT NULL,
                    target_resource TEXT,
                    pr_url TEXT,
                    pr_number INTEGER,
                    credits_charged INTEGER NOT NULL DEFAULT 0,
                    diff_summary_json TEXT NOT NULL DEFAULT '{}',
                    message TEXT,
                    deployed_by TEXT,
                    deployed_at TEXT NOT NULL,
                    rolled_back_at TEXT
                )"""
            )
            db.execute(
                "CREATE INDEX IF NOT EXISTS idx_rem_deployments_patch ON remediation_deployments(patch_id, deployed_at)"
            )
            db.execute(
                """CREATE TABLE IF NOT EXISTS remediation_snapshots (
                    snapshot_id TEXT PRIMARY KEY,
                    patch_id TEXT NOT NULL,
                    deployment_id TEXT,
                    org_id TEXT,
                    platform TEXT NOT NULL,
                    target_url TEXT,
                    target_file TEXT,
                    original_state_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )"""
            )
            db.execute(
                "CREATE INDEX IF NOT EXISTS idx_rem_snapshots_patch ON remediation_snapshots(patch_id, created_at)"
            )

    # ------------------------------------------------------------------ Patches
    def upsert_patch(self, patch: RemediationPatch, *, analysis_id: str, org_id: str) -> RemediationPatch:
        patch.metadata_payload["analysis_id"] = analysis_id
        patch.metadata_payload["org_id"] = org_id
        payload = patch.model_dump(mode="json")
        with self._connect() as db:
            db.execute(
                """INSERT INTO remediation_patches
                   (patch_id, analysis_id, org_id, finding_id, approval_status, patch_json, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(patch_id) DO UPDATE SET
                     approval_status = excluded.approval_status,
                     patch_json = excluded.patch_json,
                     updated_at = excluded.updated_at""",
                (
                    patch.patch_id,
                    analysis_id,
                    org_id,
                    patch.finding_id,
                    patch.approval_status.value,
                    json.dumps(payload),
                    _now(),
                ),
            )
        return patch

    def get_patch(self, patch_id: str) -> Optional[RemediationPatch]:
        with self._connect() as db:
            row = db.execute(
                "SELECT patch_json FROM remediation_patches WHERE patch_id = ?",
                (patch_id,),
            ).fetchone()
        if not row:
            return None
        return RemediationPatch.model_validate(json.loads(row["patch_json"]))

    def list_patches(self, *, analysis_id: str, org_id: str) -> List[RemediationPatch]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT patch_json FROM remediation_patches WHERE analysis_id = ? AND org_id = ? ORDER BY rowid ASC",
                (analysis_id, org_id),
            ).fetchall()
        return [RemediationPatch.model_validate(json.loads(r["patch_json"])) for r in rows]

    # ------------------------------------------------------------------ Snapshots
    def save_snapshot(
        self,
        *,
        patch_id: str,
        platform: str,
        original_state: Dict[str, Any],
        target_url: Optional[str] = None,
        target_file: Optional[str] = None,
        org_id: Optional[str] = None,
        deployment_id: Optional[str] = None,
    ) -> str:
        snapshot_id = f"snap_{patch_id}_{uuid.uuid4().hex[:8]}"
        with self._connect() as db:
            db.execute(
                """INSERT INTO remediation_snapshots
                   (snapshot_id, patch_id, deployment_id, org_id, platform, target_url, target_file, original_state_json, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    snapshot_id,
                    patch_id,
                    deployment_id,
                    org_id,
                    platform,
                    target_url,
                    target_file,
                    json.dumps(original_state, default=str),
                    _now(),
                ),
            )
        return snapshot_id

    def get_latest_snapshot(self, patch_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as db:
            row = db.execute(
                "SELECT * FROM remediation_snapshots WHERE patch_id = ? ORDER BY created_at DESC, rowid DESC LIMIT 1",
                (patch_id,),
            ).fetchone()
        if not row:
            return None
        item = dict(row)
        item["original_state"] = json.loads(item.pop("original_state_json") or "{}")
        return item

    # ------------------------------------------------------------------ Deployments
    def record_deployment(
        self,
        *,
        patch_id: str,
        analysis_id: str,
        org_id: str,
        integration_id: str,
        provider: str,
        execution_mode: str,
        status: str,
        target_resource: Optional[str] = None,
        pr_url: Optional[str] = None,
        pr_number: Optional[int] = None,
        credits_charged: int = 0,
        diff_summary: Optional[Dict[str, Any]] = None,
        message: str = "",
        deployed_by: str = "",
        sprint_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        deployment_id = f"dep_{uuid.uuid4().hex[:12]}"
        now = _now()
        with self._connect() as db:
            db.execute(
                """INSERT INTO remediation_deployments
                   (deployment_id, patch_id, sprint_id, analysis_id, org_id, integration_id, provider,
                    execution_mode, status, target_resource, pr_url, pr_number, credits_charged,
                    diff_summary_json, message, deployed_by, deployed_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    deployment_id,
                    patch_id,
                    sprint_id,
                    analysis_id,
                    org_id,
                    integration_id,
                    provider,
                    execution_mode,
                    status,
                    target_resource,
                    pr_url,
                    pr_number,
                    int(credits_charged or 0),
                    json.dumps(diff_summary or {}, default=str),
                    message,
                    deployed_by,
                    now,
                ),
            )
        return self.get_deployment(deployment_id) or {"deployment_id": deployment_id}

    def get_deployment(self, deployment_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as db:
            row = db.execute(
                "SELECT * FROM remediation_deployments WHERE deployment_id = ?",
                (deployment_id,),
            ).fetchone()
        if not row:
            return None
        item = dict(row)
        item["diff_summary"] = json.loads(item.pop("diff_summary_json") or "{}")
        return item

    def list_deployments(self, *, analysis_id: str, org_id: str) -> List[Dict[str, Any]]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT * FROM remediation_deployments WHERE analysis_id = ? AND org_id = ? ORDER BY deployed_at DESC",
                (analysis_id, org_id),
            ).fetchall()
        out = []
        for row in rows:
            item = dict(row)
            item["diff_summary"] = json.loads(item.pop("diff_summary_json") or "{}")
            out.append(item)
        return out

    def mark_deployment_rolled_back(self, deployment_id: str, message: str = "") -> None:
        now = _now()
        with self._connect() as db:
            db.execute(
                "UPDATE remediation_deployments SET status = 'ROLLED_BACK', rolled_back_at = ?, message = ? WHERE deployment_id = ?",
                (now, message, deployment_id),
            )

    # ------------------------------------------------------------------ Sprints
    def create_sprint(
        self,
        *,
        analysis_id: str,
        org_id: str,
        name: str,
        patch_ids: List[str],
        credit_cost: int,
        created_by: str,
        integration_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        sprint_id = f"spr_{uuid.uuid4().hex[:10]}"
        now = _now()
        with self._connect() as db:
            db.execute(
                """INSERT INTO remediation_sprints
                   (sprint_id, analysis_id, org_id, name, status, integration_id, patch_ids_json,
                    credit_cost, deployment_summary_json, created_by, created_at, updated_at)
                   VALUES (?, ?, ?, ?, 'READY', ?, ?, ?, '{}', ?, ?, ?)""",
                (
                    sprint_id,
                    analysis_id,
                    org_id,
                    name,
                    integration_id,
                    json.dumps(patch_ids),
                    int(credit_cost),
                    created_by,
                    now,
                    now,
                ),
            )
        return self.get_sprint(sprint_id) or {"sprint_id": sprint_id}

    def get_sprint(self, sprint_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as db:
            row = db.execute(
                "SELECT * FROM remediation_sprints WHERE sprint_id = ?",
                (sprint_id,),
            ).fetchone()
        if not row:
            return None
        item = dict(row)
        item["patch_ids"] = json.loads(item.pop("patch_ids_json") or "[]")
        item["deployment_summary"] = json.loads(item.pop("deployment_summary_json") or "{}")
        return item

    def list_sprints(self, *, analysis_id: str, org_id: str) -> List[Dict[str, Any]]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT * FROM remediation_sprints WHERE analysis_id = ? AND org_id = ? ORDER BY created_at DESC",
                (analysis_id, org_id),
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["patch_ids"] = json.loads(item.pop("patch_ids_json") or "[]")
            item["deployment_summary"] = json.loads(item.pop("deployment_summary_json") or "{}")
            result.append(item)
        return result

    def update_sprint_status(
        self,
        sprint_id: str,
        *,
        status: str,
        integration_id: Optional[str] = None,
        deployment_summary: Optional[Dict[str, Any]] = None,
    ) -> Optional[Dict[str, Any]]:
        now = _now()
        with self._connect() as db:
            db.execute(
                """UPDATE remediation_sprints
                   SET status = ?,
                       integration_id = COALESCE(?, integration_id),
                       deployment_summary_json = COALESCE(?, deployment_summary_json),
                       updated_at = ?
                   WHERE sprint_id = ?""",
                (
                    status,
                    integration_id,
                    json.dumps(deployment_summary, default=str) if deployment_summary is not None else None,
                    now,
                    sprint_id,
                ),
            )
        return self.get_sprint(sprint_id)


remediation_store = RemediationStore()
