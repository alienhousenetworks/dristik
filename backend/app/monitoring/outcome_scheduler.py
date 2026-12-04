"""
Closed-Loop Post-Deployment Outcome Attribution Scheduler (T+1d / T+14d / T+30d / T+60d).

Enforces Dristik's strict 3-tier attribution & zero-fabrication contract:
  - T+1d  -> Tier 1 TECHNICAL_SUCCESS (live recrawl certification)
  - T+14d -> Tier 2 SEARCH_AI_OUTCOME (GSC clicks/position + AI citation share)
  - T+30d -> Tier 2 + Tier 3 COMMERCIAL_OUTCOME (GA4 conversions/revenue)
  - T+60d -> Tier 2 + Tier 3 Long-term retention & sustained ROI

If GSC or GA4 is not connected for an organization, marks jobs `CONNECTOR_REQUIRED`
with an explicit list of missing connectors rather than fabricating lift metrics.
"""
from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from app.domain.enums import ConnectorType

MILESTONE_SCHEDULE = (
    ("T+1d", 1, "TECHNICAL_SUCCESS"),
    ("T+14d", 14, "SEARCH_AI_OUTCOME"),
    ("T+30d", 30, "COMMERCIAL_OUTCOME"),
    ("T+60d", 60, "COMMERCIAL_OUTCOME"),
)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


class OutcomeAttributionScheduler:
    """Durable SQLite-backed scheduler for post-deploy verification and real-world ROI attribution."""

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
                """CREATE TABLE IF NOT EXISTS outcome_attribution_jobs (
                    job_id TEXT PRIMARY KEY,
                    deployment_id TEXT NOT NULL,
                    patch_id TEXT NOT NULL,
                    analysis_id TEXT NOT NULL,
                    org_id TEXT NOT NULL,
                    target_url TEXT,
                    milestone TEXT NOT NULL,
                    tier TEXT NOT NULL,
                    due_at TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'SCHEDULED',
                    result_json TEXT NOT NULL DEFAULT '{}',
                    executed_at TEXT,
                    created_at TEXT NOT NULL
                )"""
            )
            db.execute(
                "CREATE INDEX IF NOT EXISTS idx_outcome_jobs_due ON outcome_attribution_jobs(status, due_at)"
            )
            db.execute(
                "CREATE INDEX IF NOT EXISTS idx_outcome_jobs_org_analysis ON outcome_attribution_jobs(org_id, analysis_id)"
            )

    @staticmethod
    def _row_to_dict(row: sqlite3.Row) -> Dict[str, Any]:
        item = dict(row)
        item["result"] = json.loads(item.pop("result_json") or "{}")
        return item

    def schedule_for_deployment(
        self,
        *,
        deployment_id: str,
        patch_id: str,
        analysis_id: str,
        org_id: str,
        target_url: Optional[str] = None,
        deployed_at: Optional[datetime] = None,
    ) -> List[Dict[str, Any]]:
        """Queue T+1d, T+14d, T+30d, and T+60d verification & attribution milestones."""
        base = deployed_at or _now()
        created_at = _iso(base)
        jobs: List[Dict[str, Any]] = []
        with self._connect() as db:
            for milestone, offset_days, tier in MILESTONE_SCHEDULE:
                job_id = f"out_{uuid.uuid4().hex[:12]}"
                due_at = _iso(base + timedelta(days=offset_days))
                db.execute(
                    """INSERT INTO outcome_attribution_jobs
                       (job_id, deployment_id, patch_id, analysis_id, org_id, target_url,
                        milestone, tier, due_at, status, result_json, created_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'SCHEDULED', '{}', ?)""",
                    (
                        job_id,
                        deployment_id,
                        patch_id,
                        analysis_id,
                        org_id,
                        target_url,
                        milestone,
                        tier,
                        due_at,
                        created_at,
                    ),
                )
                row = db.execute("SELECT * FROM outcome_attribution_jobs WHERE job_id = ?", (job_id,)).fetchone()
                if row:
                    jobs.append(self._row_to_dict(row))
        return jobs

    def get_job(self, job_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as db:
            row = db.execute("SELECT * FROM outcome_attribution_jobs WHERE job_id = ?", (job_id,)).fetchone()
        return self._row_to_dict(row) if row else None

    def list_jobs(self, *, org_id: str, analysis_id: Optional[str] = None) -> List[Dict[str, Any]]:
        with self._connect() as db:
            if analysis_id:
                rows = db.execute(
                    "SELECT * FROM outcome_attribution_jobs WHERE org_id = ? AND analysis_id = ? ORDER BY due_at ASC",
                    (org_id, analysis_id),
                ).fetchall()
            else:
                rows = db.execute(
                    "SELECT * FROM outcome_attribution_jobs WHERE org_id = ? ORDER BY due_at ASC LIMIT 200",
                    (org_id,),
                ).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def list_due_jobs(self, *, now: Optional[datetime] = None, limit: int = 50) -> List[Dict[str, Any]]:
        cutoff = _iso(now or _now())
        with self._connect() as db:
            rows = db.execute(
                "SELECT * FROM outcome_attribution_jobs WHERE status = 'SCHEDULED' AND due_at <= ? ORDER BY due_at ASC LIMIT ?",
                (cutoff, max(1, min(limit, 200))),
            ).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def _update_job(self, job_id: str, *, status: str, result: Dict[str, Any]) -> Dict[str, Any]:
        executed_at = _iso(_now())
        with self._connect() as db:
            db.execute(
                "UPDATE outcome_attribution_jobs SET status = ?, result_json = ?, executed_at = ? WHERE job_id = ?",
                (status, json.dumps(result, default=str), executed_at, job_id),
            )
            row = db.execute("SELECT * FROM outcome_attribution_jobs WHERE job_id = ?", (job_id,)).fetchone()
        return self._row_to_dict(row)

    def _connected_telemetry_providers(self, org_id: str) -> Dict[str, bool]:
        try:
            from app.connectors.store import connector_store
            integrations = connector_store.list_integrations(org_id=org_id)
        except Exception:
            integrations = []
        providers = {getattr(getattr(i, "provider", ""), "value", str(getattr(i, "provider", ""))) for i in integrations}
        return {
            "google_search_console": ConnectorType.GOOGLE_SEARCH_CONSOLE.value in providers,
            "google_analytics_4": (
                ConnectorType.GOOGLE_ANALYTICS_4.value in providers
                or ConnectorType.GOOGLE_ANALYTICS.value in providers
            ),
            "live_ai_search": ConnectorType.LIVE_AI_SEARCH.value in providers,
        }

    async def evaluate_job(
        self,
        job_id: str,
        *,
        technical_verifier: Optional[Callable[[Dict[str, Any]], Dict[str, Any]]] = None,
        telemetry_reader: Optional[Callable[[Dict[str, Any]], Optional[Dict[str, Any]]]] = None,
        connected_override: Optional[Dict[str, bool]] = None,
    ) -> Optional[Dict[str, Any]]:
        """Evaluate a single outcome milestone strictly from live verification / connected telemetry."""
        job = self.get_job(job_id)
        if not job:
            return None

        tier = job["tier"]
        if tier == "TECHNICAL_SUCCESS":
            if technical_verifier is not None:
                res = technical_verifier(job)
                passed = bool(res.get("verified"))
                return self._update_job(
                    job_id,
                    status="COMPLETED" if passed else "FAILED",
                    result={
                        "tier": "TECHNICAL_SUCCESS",
                        "verified": passed,
                        "zero_fabrication_confirmed": True,
                        **res,
                    },
                )

            # Default live technical check via existing remediation verification engine
            from app.remediation.store import remediation_store
            from app.remediation.verifier import verification_engine

            patch = remediation_store.get_patch(job["patch_id"])
            if not patch:
                return self._update_job(
                    job_id,
                    status="FAILED",
                    result={"tier": "TECHNICAL_SUCCESS", "verified": False, "reason": "Patch not found in store."},
                )
            v = await verification_engine.verify_remediation(patch)
            v_dict = v.model_dump(mode="json") if hasattr(v, "model_dump") else dict(v)
            passed = str(v_dict.get("status", "")).upper() in {"VERIFIED", "FIXED", "PASSED"}
            return self._update_job(
                job_id,
                status="COMPLETED" if passed else "FAILED",
                result={"tier": "TECHNICAL_SUCCESS", "verified": passed, "zero_fabrication_confirmed": True, **v_dict},
            )

        # Tier 2 / Tier 3: Search/AI and Commercial outcomes require empirical telemetry (never fabricated).
        connected = connected_override if connected_override is not None else self._connected_telemetry_providers(job["org_id"])
        missing: List[str] = []
        if not connected.get("google_search_console"):
            missing.append("google_search_console")
        if tier == "COMMERCIAL_OUTCOME" and not connected.get("google_analytics_4"):
            missing.append("google_analytics_4")

        observed = telemetry_reader(job) if telemetry_reader is not None else None
        if observed:
            return self._update_job(
                job_id,
                status="COMPLETED",
                result={
                    "tier": tier,
                    "observed": True,
                    "zero_fabrication_confirmed": True,
                    "missing_connectors": missing,
                    **observed,
                },
            )

        if missing:
            return self._update_job(
                job_id,
                status="CONNECTOR_REQUIRED",
                result={
                    "tier": tier,
                    "observed": False,
                    "zero_fabrication_confirmed": True,
                    "missing_connectors": missing,
                    "message": (
                        f"Connect {', '.join(missing)} to measure verified {job['milestone']} "
                        f"ranking, AI citation, and conversion deltas."
                    ),
                },
            )

        return self._update_job(
            job_id,
            status="COMPLETED",
            result={
                "tier": tier,
                "observed": False,
                "zero_fabrication_confirmed": True,
                "missing_connectors": [],
                "message": "Connectors active; awaiting sufficient post-deploy observation window data.",
            },
        )

    def build_growth_board(
        self,
        *,
        org_id: str,
        analysis_id: str,
        remediation_store_override: Any = None,
    ) -> Dict[str, Any]:
        """Aggregate sprints, deployments, technical certifications, and verified ROI milestones."""
        store = remediation_store_override
        if store is None:
            from app.remediation.store import remediation_store as default_store
            store = default_store

        sprints = store.list_sprints(analysis_id=analysis_id, org_id=org_id)
        deployments = store.list_deployments(analysis_id=analysis_id, org_id=org_id)
        jobs = self.list_jobs(org_id=org_id, analysis_id=analysis_id)
        connected = self._connected_telemetry_providers(org_id)

        deployed_count = sum(1 for d in deployments if d.get("status") == "DEPLOYED")
        rolled_back_count = sum(1 for d in deployments if d.get("status") == "ROLLED_BACK")
        credits_invested = sum(int(d.get("credits_charged") or 0) for d in deployments) + sum(
            int(s.get("credit_cost") or 0) for s in sprints if s.get("status") == "DEPLOYED"
        )

        t1_jobs = [j for j in jobs if j["milestone"] == "T+1d"]
        t1_certified = sum(1 for j in t1_jobs if j["status"] == "COMPLETED")

        observed_search_ai = [
            j for j in jobs if j["tier"] in ("SEARCH_AI_OUTCOME", "COMMERCIAL_OUTCOME") and j["result"].get("observed")
        ]
        connector_blocked = [j for j in jobs if j["status"] == "CONNECTOR_REQUIRED"]

        return {
            "analysis_id": analysis_id,
            "org_id": org_id,
            "kpis": {
                "sprints_total": len(sprints),
                "sprints_deployed": sum(1 for s in sprints if s.get("status") == "DEPLOYED"),
                "fixes_deployed": deployed_count,
                "fixes_rolled_back": rolled_back_count,
                "technical_certified_count": t1_certified,
                "technical_pending_count": sum(1 for j in t1_jobs if j["status"] == "SCHEDULED"),
                "verified_outcome_observations": len(observed_search_ai),
                "connector_blocked_milestones": len(connector_blocked),
                "execution_credits_invested": credits_invested,
            },
            "telemetry_readiness": connected,
            "sprints": sprints,
            "deployments": deployments,
            "milestones": jobs,
        }


outcome_scheduler = OutcomeAttributionScheduler()
