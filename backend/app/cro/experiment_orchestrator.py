"""
CRO Experimentation Orchestrator.

Manages the full conversion experimentation lifecycle:
  Hypothesis + Evan Miller sample size -> GrowthBook / PostHog launch
  -> SRM + statistical power + two-proportion z-test readout
  -> Mandatory human RBAC approval -> Permanent RemediationPatch promotion.
"""
from __future__ import annotations

import json
import math
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from app.connectors.experiments.providers import GrowthBookConnector, PostHogExperimentsConnector
from app.cro.experimentation_engine import (
    _norm_cdf,
    calculate_required_sample_size,
    compute_srm_chi_square_p,
)
from app.domain.enums import Category, PatchApprovalStatus, PatchOperation, PatchRiskLevel
from app.domain.models import RemediationPatch
from app.remediation.store import remediation_store


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _two_proportion_z_p(n1: int, c1: int, n2: int, c2: int) -> tuple[float, float]:
    if n1 <= 0 or n2 <= 0:
        return 0.0, 1.0
    p1 = c1 / n1
    p2 = c2 / n2
    pooled = (c1 + c2) / (n1 + n2)
    se = math.sqrt(max(1e-12, pooled * (1.0 - pooled) * (1.0 / n1 + 1.0 / n2)))
    z = (p2 - p1) / se
    p_value = 2.0 * (1.0 - _norm_cdf(abs(z)))
    return z, p_value


class CROExperimentOrchestrator:
    """Durable SQLite-backed CRO experiment backlog, statistical evaluator, and winner promoter."""

    def __init__(self, database_path: Optional[str] = None):
        if database_path is None:
            from app.core.config import settings
            database_path = settings.AUTH_DATABASE_PATH
        self.database_path = str(database_path)
        Path(self.database_path).parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.database_path, timeout=15)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA busy_timeout=15000")
        return db

    def _init_schema(self) -> None:
        with self._connect() as db:
            db.execute(
                """CREATE TABLE IF NOT EXISTS cro_experiment_runs (
                    exp_id TEXT PRIMARY KEY,
                    analysis_id TEXT NOT NULL,
                    org_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    hypothesis TEXT NOT NULL,
                    target_url TEXT NOT NULL,
                    primary_metric TEXT NOT NULL DEFAULT 'conversion_rate',
                    baseline_cr REAL NOT NULL DEFAULT 0.03,
                    relative_mde REAL NOT NULL DEFAULT 0.15,
                    required_sample_per_variant INTEGER NOT NULL,
                    variant_patch_snippet TEXT,
                    provider TEXT,
                    external_experiment_id TEXT,
                    status TEXT NOT NULL DEFAULT 'DRAFT',
                    readout_json TEXT NOT NULL DEFAULT '{}',
                    promoted_patch_id TEXT,
                    approved_by TEXT,
                    created_by TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )"""
            )
            db.execute(
                "CREATE INDEX IF NOT EXISTS idx_cro_exp_runs_org_analysis ON cro_experiment_runs(org_id, analysis_id)"
            )

    @staticmethod
    def _row_to_dict(row: sqlite3.Row) -> Dict[str, Any]:
        item = dict(row)
        item["readout"] = json.loads(item.pop("readout_json") or "{}")
        return item

    def create_experiment(
        self,
        *,
        analysis_id: str,
        org_id: str,
        name: str,
        hypothesis: str,
        target_url: str,
        primary_metric: str = "conversion_rate",
        baseline_cr: float = 0.03,
        relative_mde: float = 0.15,
        variant_patch_snippet: Optional[str] = None,
        created_by: str = "system",
    ) -> Dict[str, Any]:
        exp_id = f"exp_{uuid.uuid4().hex[:10]}"
        req_sample = calculate_required_sample_size(baseline_cr=baseline_cr, relative_mde=relative_mde)
        now = _now()
        with self._connect() as db:
            db.execute(
                """INSERT INTO cro_experiment_runs
                   (exp_id, analysis_id, org_id, name, hypothesis, target_url, primary_metric,
                    baseline_cr, relative_mde, required_sample_per_variant, variant_patch_snippet,
                    status, readout_json, created_by, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'DRAFT', '{}', ?, ?, ?)""",
                (
                    exp_id,
                    analysis_id,
                    org_id,
                    name.strip(),
                    hypothesis.strip(),
                    target_url.strip(),
                    primary_metric,
                    float(baseline_cr),
                    float(relative_mde),
                    int(req_sample),
                    variant_patch_snippet,
                    created_by,
                    now,
                    now,
                ),
            )
            row = db.execute("SELECT * FROM cro_experiment_runs WHERE exp_id = ?", (exp_id,)).fetchone()
        return self._row_to_dict(row)

    def get_experiment(self, exp_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as db:
            row = db.execute("SELECT * FROM cro_experiment_runs WHERE exp_id = ?", (exp_id,)).fetchone()
        return self._row_to_dict(row) if row else None

    def list_experiments(self, *, analysis_id: str, org_id: str) -> List[Dict[str, Any]]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT * FROM cro_experiment_runs WHERE analysis_id = ? AND org_id = ? ORDER BY created_at DESC",
                (analysis_id, org_id),
            ).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def launch_experiment(
        self,
        exp_id: str,
        *,
        provider: str,
        api_key: Optional[str] = None,
        project_id: Optional[str] = None,
        api_host: Optional[str] = None,
        http_post: Optional[Callable[..., Any]] = None,
    ) -> Dict[str, Any]:
        exp = self.get_experiment(exp_id)
        if not exp:
            return {"success": False, "message": "Experiment not found."}

        prov = provider.lower().strip()
        if prov == "growthbook":
            conn = GrowthBookConnector(api_key=api_key, api_host=api_host)
            res = conn.create_experiment(
                name=exp["name"],
                tracking_key=f"dristik_{exp_id}",
                hypothesis=exp["hypothesis"],
                http_post=http_post,
            )
        elif prov == "posthog":
            conn = PostHogExperimentsConnector(api_key=api_key, project_id=project_id, host=api_host)
            res = conn.create_experiment(
                name=exp["name"],
                feature_flag_key=f"dristik_{exp_id}",
                description=exp["hypothesis"],
                http_post=http_post,
            )
        else:
            return {"success": False, "message": f"Unsupported experiment provider '{provider}'."}

        if res.get("status") != "RUNNING":
            return {"success": False, "provider_result": res, "message": res.get("note") or "Experiment launch failed."}

        with self._connect() as db:
            db.execute(
                """UPDATE cro_experiment_runs
                   SET provider = ?, external_experiment_id = ?, status = 'RUNNING', updated_at = ?
                   WHERE exp_id = ?""",
                (prov, res.get("external_id"), _now(), exp_id),
            )
        return {"success": True, "experiment": self.get_experiment(exp_id), "provider_result": res}

    def evaluate_readout(
        self,
        exp_id: str,
        *,
        control_visitors: int,
        control_conversions: int,
        variant_visitors: int,
        variant_conversions: int,
    ) -> Optional[Dict[str, Any]]:
        """Evaluate statistical integrity: SRM gate -> minimum power gate -> two-proportion z-test."""
        exp = self.get_experiment(exp_id)
        if not exp:
            return None

        srm_p = compute_srm_chi_square_p(control_visitors, variant_visitors)
        c_cr = control_conversions / max(1, control_visitors)
        v_cr = variant_conversions / max(1, variant_visitors)
        rel_lift_pct = ((v_cr - c_cr) / c_cr * 100.0) if c_cr > 0 else 0.0
        z_stat, p_val = _two_proportion_z_p(
            control_visitors, control_conversions, variant_visitors, variant_conversions
        )
        req_n = int(exp["required_sample_per_variant"])
        sufficient_sample = control_visitors >= req_n and variant_visitors >= req_n

        if srm_p < 0.001:
            next_status = "STOPPED_SRM"
            verdict = "Sample Ratio Mismatch detected (p < 0.001); readout invalidated."
        elif not sufficient_sample:
            next_status = "RUNNING"
            verdict = f"Underpowered: requires >= {req_n} visitors per variant before declaring a winner."
        elif p_val < 0.05 and v_cr > c_cr:
            next_status = "WINNER_PENDING_APPROVAL"
            verdict = f"Statistically significant lift (+{rel_lift_pct:.2f}%, p={p_val:.4f}). Requires human approval for 100% rollout."
        else:
            next_status = "INCONCLUSIVE"
            verdict = f"No statistically significant lift detected (p={p_val:.4f})."

        readout = {
            "control_visitors": control_visitors,
            "control_conversions": control_conversions,
            "control_cr": round(c_cr, 5),
            "variant_visitors": variant_visitors,
            "variant_conversions": variant_conversions,
            "variant_cr": round(v_cr, 5),
            "relative_lift_pct": round(rel_lift_pct, 2),
            "z_stat": round(z_stat, 4),
            "p_value": round(p_val, 5),
            "srm_p_value": round(srm_p, 6),
            "sufficient_sample": sufficient_sample,
            "verdict": verdict,
            "evaluated_at": _now(),
        }
        with self._connect() as db:
            db.execute(
                "UPDATE cro_experiment_runs SET status = ?, readout_json = ?, updated_at = ? WHERE exp_id = ?",
                (next_status, json.dumps(readout), _now(), exp_id),
            )
        return self.get_experiment(exp_id)

    def promote_winner_to_patch(
        self,
        exp_id: str,
        *,
        approver_email: str,
        patch_store: Any = None,
    ) -> Dict[str, Any]:
        """Human-approved promotion of a statistically validated winner into a deployable RemediationPatch."""
        exp = self.get_experiment(exp_id)
        if not exp:
            return {"success": False, "code": "NOT_FOUND", "message": "Experiment not found."}
        if exp["status"] != "WINNER_PENDING_APPROVAL":
            return {
                "success": False,
                "code": "NOT_VALIDATED_WINNER",
                "message": "Only a statistically validated winner (WINNER_PENDING_APPROVAL) may be promoted to 100% rollout.",
            }

        store = patch_store or remediation_store
        patch = RemediationPatch(
            patch_id=f"pat_cro_{exp_id}",
            finding_id=exp_id,
            category=Category.UX_CONVERSION,
            title=f"CRO Winner Rollout: {exp['name']}",
            explanation=f"Human-approved 100% rollout of winning experiment {exp_id} ({exp['readout'].get('verdict', '')}).",
            operation=PatchOperation.INSERT_BODY,
            risk_level=PatchRiskLevel.HUMAN_APPROVAL,
            approval_status=PatchApprovalStatus.APPROVED,
            target_url=exp["target_url"],
            after_snippet=exp.get("variant_patch_snippet") or f"<!-- CRO Winner {exp_id}: {exp['hypothesis']} -->",
            metadata_payload={
                "org_id": exp["org_id"],
                "analysis_id": exp["analysis_id"],
                "source_experiment_id": exp_id,
                "approved_by": approver_email,
            },
        )
        store.upsert_patch(patch, analysis_id=exp["analysis_id"], org_id=exp["org_id"])

        with self._connect() as db:
            db.execute(
                """UPDATE cro_experiment_runs
                   SET status = 'ROLLED_OUT', promoted_patch_id = ?, approved_by = ?, updated_at = ?
                   WHERE exp_id = ?""",
                (patch.patch_id, approver_email, _now(), exp_id),
            )
        return {"success": True, "experiment": self.get_experiment(exp_id), "patch": patch.model_dump(mode="json")}


cro_experiment_orchestrator = CROExperimentOrchestrator()
