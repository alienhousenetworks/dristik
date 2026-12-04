"""
Dristik AI Patch Rollback Engine
Maintains durable pre-application snapshots in remediation_store and supports
real remote reversions of applied fixes.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Optional

from app.domain.enums import PatchApprovalStatus
from app.domain.models import RemediationPatch
from app.remediation.store import RemediationStore, remediation_store


class PatchRollbackEngine:
    """Tracks durable pre-patch snapshots and coordinates rollback state transitions."""

    def __init__(self, store: Optional[RemediationStore] = None):
        self._store = store

    @property
    def store(self) -> RemediationStore:
        return self._store or remediation_store

    def capture_pre_patch_snapshot(
        self,
        patch: RemediationPatch,
        original_state: Dict[str, Any],
        *,
        deployment_id: Optional[str] = None,
    ) -> str:
        meta = patch.metadata_payload or {}
        return self.store.save_snapshot(
            patch_id=patch.patch_id,
            deployment_id=deployment_id,
            org_id=meta.get("org_id"),
            platform=str(original_state.get("platform") or "unknown"),
            target_url=patch.target_url,
            target_file=patch.target_file,
            original_state=original_state,
        )

    def get_latest_snapshot(self, patch_id: str) -> Optional[Dict[str, Any]]:
        return self.store.get_latest_snapshot(patch_id)

    def rollback(
        self,
        patch: RemediationPatch,
        *,
        remote_confirmed: bool = False,
        message: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Record a rollback once the remote connector confirms reversion (or report missing snapshot/confirmation)."""
        snapshot = self.get_latest_snapshot(patch.patch_id)
        now = datetime.now(timezone.utc).isoformat()
        if not remote_confirmed:
            return {
                "patch_id": patch.patch_id,
                "success": False,
                "rolled_back_at": now,
                "restored_state": snapshot["original_state"] if snapshot else {},
                "message": message or "Remote platform did not confirm rollback; patch status unchanged.",
            }

        patch.approval_status = PatchApprovalStatus.ROLLED_BACK
        return {
            "patch_id": patch.patch_id,
            "success": True,
            "rolled_back_at": now,
            "restored_state": snapshot["original_state"] if snapshot else {},
            "message": message or f"Successfully reverted changes for {patch.title}",
        }


rollback_engine = PatchRollbackEngine()
