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
from app.db.compat import connect as db_connect
import uuid
from datetime import datetime, timedelta, timezone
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


READOUT_MAX_AGE_DAYS = 7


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
        db = db_connect(self.database_path, timeout=15)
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
            cols = {r[1] for r in db.execute("PRAGMA table_info(cro_experiment_runs)").fetchall()}
            if "authorization_json" not in cols:
                db.execute("ALTER TABLE cro_experiment_runs ADD COLUMN authorization_json TEXT")
            # control_snippet: the exact markup the variant replaces, so the rollout swaps it instead of appending.
            if "control_snippet" not in cols:
                db.execute("ALTER TABLE cro_experiment_runs ADD COLUMN control_snippet TEXT")

    @staticmethod
    def _row_to_dict(row: sqlite3.Row) -> Dict[str, Any]:
        item = dict(row)
        item["readout"] = json.loads(item.pop("readout_json") or "{}")
        item["authorization"] = json.loads(item.pop("authorization_json", None) or "null")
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
        control_snippet: Optional[str] = None,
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
            if control_snippet:
                db.execute("UPDATE cro_experiment_runs SET control_snippet = ? WHERE exp_id = ?", (control_snippet, exp_id))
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
        source: str = "manual_entry",
        evaluated_by: Optional[str] = None,
        source_detail: Optional[Dict[str, Any]] = None,
        guardrails: Optional[Dict[str, Any]] = None,
    ) -> Optional[Dict[str, Any]]:
        """Evaluate statistical integrity: SRM gate -> minimum power gate -> two-proportion z-test.

        ``source`` is ``first_party_sdk`` when the counts were measured from Dristik events, otherwise
        ``manual_entry`` (numbers typed in by a user, labelled as such in the readout)."""
        exp = self.get_experiment(exp_id)
        if not exp:
            return None
        if exp["status"] in ("ROLLED_OUT",):
            return exp
        if control_conversions > control_visitors or variant_conversions > variant_visitors:
            raise ValueError("Conversions cannot exceed visitors.")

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
        elif guardrails and guardrails.get("any_breached"):
            # Measured harm stops the test whatever the primary metric says: more clicks that cost revenue
            # or break the form are not a win.
            next_status = "STOPPED_GUARDRAIL"
            verdict = ("Guardrail breached (" + ", ".join(guardrails.get("breached") or []) +
                       "): the variant measurably hurts the site and must not be rolled out.")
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
            "source": source,
            "evidence_class": "OBSERVED" if source == "first_party_sdk" else "USER_REPORTED",
            "evaluated_by": evaluated_by,
            "source_detail": source_detail or {},
            "guardrails": guardrails or {"metrics": {}, "measured": [], "breached": [], "any_breached": False,
                                         "source": "not_measured",
                                         "rule": "Guardrails are computed only from first-party site events."},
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
        rollback_plan: Optional[str] = None,
        guardrail_breached: bool = False,
        acknowledge_manual_readout: bool = False,
        acknowledge_unmeasured_guardrails: bool = False,
    ) -> Dict[str, Any]:
        """Human-approved promotion of a statistically validated winner into a deployable RemediationPatch.

        The authorization is refused unless the readout is a validated winner, at most
        ``READOUT_MAX_AGE_DAYS`` old, no guardrail metric was breached, a rollback plan is given, and
        (for typed-in numbers) the approver explicitly accepts that the readout is user-reported."""
        exp = self.get_experiment(exp_id)
        if not exp:
            return {"success": False, "code": "NOT_FOUND", "message": "Experiment not found."}
        if exp["status"] != "WINNER_PENDING_APPROVAL":
            return {
                "success": False,
                "code": "NOT_VALIDATED_WINNER",
                "message": "Only a statistically validated winner (WINNER_PENDING_APPROVAL) may be promoted to 100% rollout.",
            }
        readout = exp.get("readout") or {}
        evaluated = readout.get("evaluated_at")
        try:
            age = datetime.now(timezone.utc) - datetime.fromisoformat(str(evaluated))
        except ValueError:
            age = timedelta(days=9999)
        if age > timedelta(days=READOUT_MAX_AGE_DAYS):
            return {"success": False, "code": "STALE_READOUT",
                    "message": f"The readout is older than {READOUT_MAX_AGE_DAYS} days. Re-evaluate before rollout."}
        computed = readout.get("guardrails") or {}
        if computed.get("any_breached"):
            return {"success": False, "code": "GUARDRAIL_BREACHED",
                    "message": "Measured guardrail breach: " + ", ".join(computed.get("breached") or []) +
                               ". Rollout is blocked; the approver cannot override a measured breach."}
        if guardrail_breached:
            return {"success": False, "code": "GUARDRAIL_BREACHED",
                    "message": "A guardrail metric was reported as breached; rollout is blocked."}
        if not rollback_plan or len(rollback_plan.strip()) < 10:
            return {"success": False, "code": "ROLLBACK_PLAN_REQUIRED",
                    "message": "Describe how to roll back (at least 10 characters) before authorizing rollout."}
        if readout.get("evidence_class") != "OBSERVED" and not acknowledge_manual_readout:
            return {"success": False, "code": "MANUAL_READOUT_NOT_ACKNOWLEDGED",
                    "message": "This readout uses numbers typed in by a user. Confirm you verified them in the "
                               "testing tool before rollout."}
        if not computed.get("measured") and not acknowledge_unmeasured_guardrails:
            return {"success": False, "code": "GUARDRAILS_NOT_MEASURED",
                    "message": "No guardrail (revenue per visitor, form errors, frustration, refunds) could be measured "
                               "for this test. Confirm you checked them in your analytics before rollout."}
        authorization = {"approved_by": approver_email, "approved_at": _now(), "rollback_plan": rollback_plan.strip()[:2000],
                         "readout_source": readout.get("source"), "readout_evaluated_at": evaluated,
                         "p_value": readout.get("p_value"), "relative_lift_pct": readout.get("relative_lift_pct"),
                         "manual_readout_acknowledged": bool(acknowledge_manual_readout),
                         "guardrails_measured": list(computed.get("measured") or []),
                         "unmeasured_guardrails_acknowledged": bool(acknowledge_unmeasured_guardrails)}

        store = patch_store or remediation_store
        variant = (exp.get("variant_patch_snippet") or "").strip()
        control = (exp.get("control_snippet") or "").strip()
        meta = {"org_id": exp["org_id"], "analysis_id": exp["analysis_id"], "source_experiment_id": exp_id,
                "approved_by": approver_email, "experiment_lift_pct": readout.get("relative_lift_pct"),
                "experiment_p_value": readout.get("p_value")}
        common = dict(patch_id=f"pat_cro_{exp_id}", finding_id=exp_id, category=Category.UX_CONVERSION,
                      title=f"CRO Winner Rollout: {exp['name']}", target_url=exp["target_url"], metadata_payload=meta,
                      explanation=f"Human-approved 100% rollout of winning experiment {exp_id} ({readout.get('verdict', '')}).")
        if not variant:
            # The winning change lives in the testing tool (visual editor, feature flag). Dristik has no markup to
            # deploy, so it must not pretend to: this becomes a developer task, and outcome tracking starts when
            # it is marked deployed.
            patch = RemediationPatch(
                **common, operation=PatchOperation.UPDATE_FILE, risk_level=PatchRiskLevel.DEVELOPER_REQUIRED,
                approval_status=PatchApprovalStatus.PENDING, after_snippet="", is_blocked=True,
                blocked_reason=(f"The winning variant's markup is not stored in Dristik. Ship it in the site's code, or set "
                                f"the experiment to 100% in {exp.get('provider') or 'the testing tool'}, then mark this deployed."),
            )
        elif control:
            patch = RemediationPatch(**common, operation=PatchOperation.REPLACE, risk_level=PatchRiskLevel.HUMAN_APPROVAL,
                                     approval_status=PatchApprovalStatus.APPROVED, before_snippet=control, after_snippet=variant)
        else:
            patch = RemediationPatch(**common, operation=PatchOperation.INSERT_BODY, risk_level=PatchRiskLevel.HUMAN_APPROVAL,
                                     approval_status=PatchApprovalStatus.APPROVED, after_snippet=variant)
        store.upsert_patch(patch, analysis_id=exp["analysis_id"], org_id=exp["org_id"])

        with self._connect() as db:
            db.execute(
                """UPDATE cro_experiment_runs
                   SET status = 'ROLLED_OUT', promoted_patch_id = ?, approved_by = ?, authorization_json = ?,
                       updated_at = ?
                   WHERE exp_id = ?""",
                (patch.patch_id, approver_email, json.dumps(authorization), _now(), exp_id),
            )
        return {"success": True, "experiment": self.get_experiment(exp_id), "patch": patch.model_dump(mode="json")}


cro_experiment_orchestrator = CROExperimentOrchestrator()
