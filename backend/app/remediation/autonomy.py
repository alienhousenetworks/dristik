"""Earned-autonomy policy gate and self-healing circuit breaker for Dristik remediation.

Turns Dristik's existing organs (rollback_engine, learning.track_record, verification_loop,
and real connector writes) into one safe, durable state machine:

    POLICY GATE -> BUDGET CHECK -> PRE-PATCH SNAPSHOT -> APPLY -> VERIFY -> (CERTIFY | AUTO-ROLLBACK + PAUSE)

Zero fabricated outcomes: if a pre-snapshot or verification fails, the gate fails closed
and never marks an action autonomous-certified.
"""
from __future__ import annotations

import inspect
import json
import os
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from app.db.compat import connect as db_connect
from app.domain.models import RemediationPatch
from app.remediation import learning
from app.remediation.rollback import PatchRollbackEngine, rollback_engine


class AutonomyLevel(str, Enum):
    L0_OBSERVE = "L0_OBSERVE"          # Observe & report only
    L1_DRAFT_PR = "L1_DRAFT_PR"        # Open draft / PR / patch pack; human approves
    L2_BOUNDED_AUTO = "L2_BOUNDED_AUTO"  # Auto-apply low-blast-radius reversible fixes
    L3_CANARY_AUTO = "L3_CANARY_AUTO"  # Reserved for canary experiments with live GSC/GA4
    L4_HARD_BLOCKED = "L4_HARD_BLOCKED"  # Permanent human-only safety floor


# Permanent human-only safety floor: never eligible for autonomous live execution.
HARD_BLOCKED_KEYWORDS = (
    "robots",
    "redirect",
    "noindex",
    "dns",
    "configuration",
    "canonical_sitewide",
    "htaccess",
    "pricing",
    "legal",
)

# Only low-blast-radius, directly reversible fix types may earn L2 auto-apply.
ALLOWLISTED_AUTO_FIX_TYPES = frozenset({
    "meta_description",
    "alt_text",
    "faqpage",
    "organization",
    "llms_txt",
    "schema",
    "title",
})


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def is_hard_blocked(fix_type_label: str) -> bool:
    ft = (fix_type_label or "").lower()
    return any(kw in ft for kw in HARD_BLOCKED_KEYWORDS)


def is_allowlisted_for_auto(fix_type_label: str) -> bool:
    ft = (fix_type_label or "").lower()
    return any(token in ft for token in ALLOWLISTED_AUTO_FIX_TYPES)


@dataclass
class AutonomyDecision:
    level: AutonomyLevel
    allowed_auto_apply: bool
    reason: str
    fix_type: str
    daily_remaining: int = 0


class AutonomyControlPlane:
    """Durable policy, budget, kill-switch, and circuit-breaker store for autonomous actions."""

    def __init__(
        self,
        database_path: Optional[str] = None,
        rb_engine: Optional[PatchRollbackEngine] = None,
    ):
        if database_path is None:
            from app.core.config import settings
            database_path = settings.AUTH_DATABASE_PATH
        self.database_path = str(database_path)
        self.rollback_engine = rb_engine or rollback_engine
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
                """CREATE TABLE IF NOT EXISTS autonomy_policies (
                    org_id TEXT PRIMARY KEY,
                    enabled INTEGER NOT NULL DEFAULT 0,
                    max_auto_edits_per_day INTEGER NOT NULL DEFAULT 5,
                    paused_fix_types_json TEXT NOT NULL DEFAULT '[]',
                    updated_at TEXT NOT NULL
                )"""
            )
            db.execute(
                """CREATE TABLE IF NOT EXISTS autonomy_actions (
                    action_id TEXT PRIMARY KEY,
                    org_id TEXT NOT NULL,
                    patch_id TEXT NOT NULL,
                    fix_type TEXT NOT NULL,
                    level TEXT NOT NULL,
                    status TEXT NOT NULL,
                    action_date TEXT NOT NULL,
                    snapshot_id TEXT,
                    rolled_back INTEGER NOT NULL DEFAULT 0,
                    remote_confirmed_rollback INTEGER NOT NULL DEFAULT 0,
                    reason TEXT NOT NULL DEFAULT '',
                    details_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL
                )"""
            )
            db.execute(
                "CREATE INDEX IF NOT EXISTS idx_autonomy_actions_org_date "
                "ON autonomy_actions(org_id, action_date, status)"
            )

    # ------------------------------------------------------------ Policy CRUD
    def get_policy(self, org_id: str) -> Dict[str, Any]:
        with self._connect() as db:
            row = db.execute(
                "SELECT * FROM autonomy_policies WHERE org_id = ?",
                (org_id,),
            ).fetchone()
        if not row:
            return {
                "org_id": org_id,
                "enabled": False,
                "max_auto_edits_per_day": 5,
                "paused_fix_types": [],
                "updated_at": None,
            }
        return {
            "org_id": row["org_id"],
            "enabled": bool(row["enabled"]),
            "max_auto_edits_per_day": int(row["max_auto_edits_per_day"]),
            "paused_fix_types": json.loads(row["paused_fix_types_json"] or "[]"),
            "updated_at": row["updated_at"],
        }

    def set_policy(
        self,
        org_id: str,
        *,
        enabled: bool,
        max_auto_edits_per_day: int = 5,
        paused_fix_types: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        existing = self.get_policy(org_id)
        paused = sorted(set(existing["paused_fix_types"] if paused_fix_types is None else paused_fix_types))
        now = _now()
        with self._connect() as db:
            db.execute(
                """INSERT INTO autonomy_policies
                   (org_id, enabled, max_auto_edits_per_day, paused_fix_types_json, updated_at)
                   VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT(org_id) DO UPDATE SET
                     enabled = excluded.enabled,
                     max_auto_edits_per_day = excluded.max_auto_edits_per_day,
                     paused_fix_types_json = excluded.paused_fix_types_json,
                     updated_at = excluded.updated_at""",
                (org_id, int(bool(enabled)), max(0, int(max_auto_edits_per_day)), json.dumps(paused), now),
            )
        return self.get_policy(org_id)

    def pause_fix_type(self, org_id: str, fix_type_label: str) -> Dict[str, Any]:
        policy = self.get_policy(org_id)
        paused = list(policy["paused_fix_types"])
        if fix_type_label not in paused:
            paused.append(fix_type_label)
        return self.set_policy(
            org_id,
            enabled=policy["enabled"],
            max_auto_edits_per_day=policy["max_auto_edits_per_day"],
            paused_fix_types=paused,
        )

    def auto_edits_used_today(self, org_id: str, day: Optional[str] = None) -> int:
        day = day or _today()
        with self._connect() as db:
            row = db.execute(
                "SELECT COUNT(*) AS cnt FROM autonomy_actions "
                "WHERE org_id = ? AND action_date = ? AND status IN ('CERTIFIED', 'ROLLED_BACK', 'APPLY_FAILED')",
                (org_id, day),
            ).fetchone()
        return int(row["cnt"]) if row else 0

    # ------------------------------------------------------------ Policy Gate
    def evaluate_policy(
        self,
        org_id: str,
        patch: RemediationPatch,
        *,
        track_record: Optional[Dict[str, Dict[str, Any]]] = None,
    ) -> AutonomyDecision:
        ft = learning.fix_type(patch)
        if is_hard_blocked(ft):
            return AutonomyDecision(
                level=AutonomyLevel.L4_HARD_BLOCKED,
                allowed_auto_apply=False,
                reason=f"Fix type '{ft}' is permanently hard-blocked for autonomous live execution.",
                fix_type=ft,
            )

        # Global emergency kill switch
        if os.getenv("DRISTIK_AUTONOMY_KILL_SWITCH", "").lower() in {"1", "true", "yes"}:
            return AutonomyDecision(
                level=AutonomyLevel.L0_OBSERVE,
                allowed_auto_apply=False,
                reason="Global DRISTIK_AUTONOMY_KILL_SWITCH is active.",
                fix_type=ft,
            )

        policy = self.get_policy(org_id)
        if not policy["enabled"]:
            return AutonomyDecision(
                level=AutonomyLevel.L1_DRAFT_PR,
                allowed_auto_apply=False,
                reason="Autonomous live edits are disabled for this organization (draft/PR mode).",
                fix_type=ft,
            )

        if ft in policy["paused_fix_types"]:
            return AutonomyDecision(
                level=AutonomyLevel.L1_DRAFT_PR,
                allowed_auto_apply=False,
                reason=f"Fix type '{ft}' is paused after a previous verification failure or regression.",
                fix_type=ft,
            )

        remaining = max(0, policy["max_auto_edits_per_day"] - self.auto_edits_used_today(org_id))
        if remaining <= 0:
            return AutonomyDecision(
                level=AutonomyLevel.L1_DRAFT_PR,
                allowed_auto_apply=False,
                reason="Daily autonomous edit budget reached.",
                fix_type=ft,
                daily_remaining=0,
            )

        if not is_allowlisted_for_auto(ft):
            return AutonomyDecision(
                level=AutonomyLevel.L1_DRAFT_PR,
                allowed_auto_apply=False,
                reason=f"Fix type '{ft}' is not on the reversible L2 allowlist; requires human approval.",
                fix_type=ft,
                daily_remaining=remaining,
            )

        records = track_record if track_record is not None else learning.record_for_org(org_id)
        rec = records.get(ft)
        if not rec or rec.get("measured", 0) < learning.MIN_SAMPLES:
            return AutonomyDecision(
                level=AutonomyLevel.L1_DRAFT_PR,
                allowed_auto_apply=False,
                reason=(
                    f"Needs at least {learning.MIN_SAMPLES} measured outcomes before earning L2 auto-apply "
                    f"(have {rec.get('measured', 0) if rec else 0})."
                ),
                fix_type=ft,
                daily_remaining=remaining,
            )

        harm = rec.get("harm_rate") or 0.0
        if harm > 0.0:
            return AutonomyDecision(
                level=AutonomyLevel.L1_DRAFT_PR,
                allowed_auto_apply=False,
                reason=f"Historical harm rate ({harm:.0%}) blocks autonomous execution; requires human approval.",
                fix_type=ft,
                daily_remaining=remaining,
            )

        return AutonomyDecision(
            level=AutonomyLevel.L2_BOUNDED_AUTO,
            allowed_auto_apply=True,
            reason=f"Earned L2 autonomy: {rec['improved']}/{rec['measured']} measured wins, 0 harms.",
            fix_type=ft,
            daily_remaining=remaining,
        )

    # ------------------------------------------------- Circuit-Breaker Runner
    async def execute_with_circuit_breaker(
        self,
        *,
        org_id: str,
        patch: RemediationPatch,
        pre_state: Dict[str, Any],
        apply_fn: Callable[[], Any],
        verify_fn: Callable[[], Any],
        rollback_fn: Callable[[], Any],
        track_record: Optional[Dict[str, Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """Execute one autonomous action with snapshot -> apply -> verify -> auto-rollback safety."""
        decision = self.evaluate_policy(org_id, patch, track_record=track_record)
        if not decision.allowed_auto_apply:
            return self._record_action(
                org_id=org_id,
                patch_id=patch.patch_id,
                fix_type=decision.fix_type,
                level=decision.level.value,
                status="BLOCKED_BY_POLICY",
                reason=decision.reason,
            )

        # 1. Fail-closed pre-patch snapshot
        snapshot_id = self.rollback_engine.capture_pre_patch_snapshot(patch, pre_state)
        if not snapshot_id:
            return self._record_action(
                org_id=org_id,
                patch_id=patch.patch_id,
                fix_type=decision.fix_type,
                level=decision.level.value,
                status="BLOCKED_NO_SNAPSHOT",
                reason="Pre-patch snapshot could not be captured; live write aborted.",
            )

        # 2. Apply via real connector callback
        apply_result = await _maybe_await(apply_fn())
        if isinstance(apply_result, dict) and apply_result.get("success") is False:
            return self._record_action(
                org_id=org_id,
                patch_id=patch.patch_id,
                fix_type=decision.fix_type,
                level=decision.level.value,
                status="APPLY_FAILED",
                snapshot_id=snapshot_id,
                reason=str(apply_result.get("message") or "Remote apply failed."),
                details={"apply_result": apply_result},
            )

        # 3. Verify live outcome
        verify_result = await _maybe_await(verify_fn())
        passed = bool(verify_result.get("passed")) if isinstance(verify_result, dict) else bool(verify_result)
        if passed:
            return self._record_action(
                org_id=org_id,
                patch_id=patch.patch_id,
                fix_type=decision.fix_type,
                level=decision.level.value,
                status="CERTIFIED",
                snapshot_id=snapshot_id,
                reason="Live verification passed after apply.",
                details={"verify_result": verify_result if isinstance(verify_result, dict) else {"passed": True}},
            )

        # 4. Circuit breaker tripped: automatic remote rollback + pause fix_type for org
        rb_call = await _maybe_await(rollback_fn())
        remote_confirmed = bool(rb_call.get("success")) if isinstance(rb_call, dict) else bool(rb_call)
        rb_record = self.rollback_engine.rollback(
            patch,
            remote_confirmed=remote_confirmed,
            message=str(rb_call.get("message")) if isinstance(rb_call, dict) and rb_call.get("message") else None,
        )
        self.pause_fix_type(org_id, decision.fix_type)
        return self._record_action(
            org_id=org_id,
            patch_id=patch.patch_id,
            fix_type=decision.fix_type,
            level=decision.level.value,
            status="ROLLED_BACK" if remote_confirmed else "ROLLBACK_FAILED",
            snapshot_id=snapshot_id,
            rolled_back=True,
            remote_confirmed_rollback=remote_confirmed,
            reason=f"Verification failed; auto-rollback {'confirmed' if remote_confirmed else 'NOT confirmed'}. Fix type paused.",
            details={"verify_result": verify_result, "rollback": rb_record},
        )

    def _record_action(
        self,
        *,
        org_id: str,
        patch_id: str,
        fix_type: str,
        level: str,
        status: str,
        reason: str,
        snapshot_id: Optional[str] = None,
        rolled_back: bool = False,
        remote_confirmed_rollback: bool = False,
        details: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        action_id = f"auto_{uuid.uuid4().hex[:12]}"
        now = _now()
        day = _today()
        with self._connect() as db:
            db.execute(
                """INSERT INTO autonomy_actions
                   (action_id, org_id, patch_id, fix_type, level, status, action_date,
                    snapshot_id, rolled_back, remote_confirmed_rollback, reason, details_json, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    action_id,
                    org_id,
                    patch_id,
                    fix_type,
                    level,
                    status,
                    day,
                    snapshot_id,
                    int(rolled_back),
                    int(remote_confirmed_rollback),
                    reason,
                    json.dumps(details or {}, default=str),
                    now,
                ),
            )
        return {
            "action_id": action_id,
            "org_id": org_id,
            "patch_id": patch_id,
            "fix_type": fix_type,
            "level": level,
            "status": status,
            "action_date": day,
            "snapshot_id": snapshot_id,
            "rolled_back": rolled_back,
            "remote_confirmed_rollback": remote_confirmed_rollback,
            "reason": reason,
            "details": details or {},
            "created_at": now,
        }

    def list_actions(self, org_id: str, limit: int = 50) -> List[Dict[str, Any]]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT * FROM autonomy_actions WHERE org_id = ? ORDER BY created_at DESC LIMIT ?",
                (org_id, max(1, min(limit, 200))),
            ).fetchall()
        out: List[Dict[str, Any]] = []
        for r in rows:
            item = dict(r)
            item["rolled_back"] = bool(item["rolled_back"])
            item["remote_confirmed_rollback"] = bool(item["remote_confirmed_rollback"])
            item["details"] = json.loads(item.pop("details_json") or "{}")
            out.append(item)
        return out


async def _maybe_await(value: Any) -> Any:
    return await value if inspect.isawaitable(value) else value


autonomy_control_plane = AutonomyControlPlane()
