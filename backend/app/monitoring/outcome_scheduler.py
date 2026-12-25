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

import asyncio
import inspect
import json
import sqlite3
from app.db.compat import connect as db_connect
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


MAX_GO_LIVE_CHECKS = 14


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _parse_iso(value: Any) -> Optional[datetime]:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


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
        db = db_connect(self.database_path, timeout=15)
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
            cols = {r[1] for r in db.execute("PRAGMA table_info(outcome_attribution_jobs)")}
            # live_at: when the fix was confirmed live (GitHub: merged and served), the measurement pivot.
            if "live_at" not in cols:
                db.execute("ALTER TABLE outcome_attribution_jobs ADD COLUMN live_at TEXT")
            if "attempts" not in cols:
                db.execute("ALTER TABLE outcome_attribution_jobs ADD COLUMN attempts INTEGER NOT NULL DEFAULT 0")
            # fix_type: the kind of change (see remediation.learning), so outcomes teach future fixes.
            if "fix_type" not in cols:
                db.execute("ALTER TABLE outcome_attribution_jobs ADD COLUMN fix_type TEXT")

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
        kind: Optional[str] = None
        try:
            from app.remediation.learning import fix_type
            from app.remediation.store import remediation_store

            patch = remediation_store.get_patch(patch_id)
            kind = fix_type(patch) if patch else None
        except Exception:
            kind = None
        with self._connect() as db:
            for milestone, offset_days, tier in MILESTONE_SCHEDULE:
                job_id = f"out_{uuid.uuid4().hex[:12]}"
                due_at = _iso(base + timedelta(days=offset_days))
                db.execute(
                    """INSERT INTO outcome_attribution_jobs
                       (job_id, deployment_id, patch_id, analysis_id, org_id, target_url,
                        milestone, tier, due_at, status, result_json, created_at, fix_type)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'SCHEDULED', '{}', ?, ?)""",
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
                        kind,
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

    def list_all_jobs(self, *, org_id: str, limit: int = 20000) -> List[Dict[str, Any]]:
        """Every measured job of an organisation (for learning across analyses)."""
        with self._connect() as db:
            rows = db.execute(
                "SELECT * FROM outcome_attribution_jobs WHERE org_id = ? AND status = 'COMPLETED' "
                "AND fix_type IS NOT NULL ORDER BY due_at DESC LIMIT ?",
                (org_id, limit),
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

    def _reschedule(self, job_id: str, *, delay_days: float, result: Dict[str, Any]) -> Dict[str, Any]:
        """Keep the job SCHEDULED and try again later (fix not live yet, or window too short)."""
        due_at = _iso(_now() + timedelta(days=delay_days))
        with self._connect() as db:
            db.execute(
                "UPDATE outcome_attribution_jobs SET due_at = ?, attempts = attempts + 1, result_json = ?, executed_at = ? "
                "WHERE job_id = ?",
                (due_at, json.dumps(result, default=str), _iso(_now()), job_id),
            )
            row = db.execute("SELECT * FROM outcome_attribution_jobs WHERE job_id = ?", (job_id,)).fetchone()
        return self._row_to_dict(row)

    def record_error(self, job: Dict[str, Any], exc: Exception) -> Dict[str, Any]:
        """An evaluation that raised: try again tomorrow, and give up after as many days as a fix may take to go live."""
        result = {"tier": job["tier"], "observed": False, "error": f"Evaluation failed: {type(exc).__name__}: {str(exc)[:200]}"}
        if int(job.get("attempts") or 0) + 1 >= MAX_GO_LIVE_CHECKS:
            return self._update_job(job["job_id"], status="FAILED", result=result)
        return self._reschedule(job["job_id"], delay_days=1, result=result)

    def mark_live(self, deployment_id: str, live_at: datetime) -> None:
        """Record when a fix actually went live and move its outcome milestones to count from then.

        For a GitHub PR the deploy call only opened the PR; measuring from that date would credit or
        blame the fix for weeks in which it was not on the site.
        """
        with self._connect() as db:
            rows = db.execute(
                "SELECT job_id, milestone, status FROM outcome_attribution_jobs WHERE deployment_id = ?",
                (deployment_id,),
            ).fetchall()
            offsets = {m: d for m, d, _ in MILESTONE_SCHEDULE}
            for r in rows:
                if r["milestone"] == "T+1d" or r["status"] not in ("SCHEDULED", "AWAITING_GO_LIVE"):
                    db.execute("UPDATE outcome_attribution_jobs SET live_at = ? WHERE job_id = ?", (_iso(live_at), r["job_id"]))
                    continue
                due = _iso(live_at + timedelta(days=offsets.get(r["milestone"], 14)))
                db.execute(
                    "UPDATE outcome_attribution_jobs SET live_at = ?, due_at = ? WHERE job_id = ?",
                    (_iso(live_at), due, r["job_id"]),
                )

    def _hold_until_live(self, deployment_id: str) -> None:
        """Later milestones wait while the fix is not yet live (they are re-dated by mark_live)."""
        with self._connect() as db:
            db.execute(
                "UPDATE outcome_attribution_jobs SET status = 'AWAITING_GO_LIVE' "
                "WHERE deployment_id = ? AND milestone != 'T+1d' AND status = 'SCHEDULED'",
                (deployment_id,),
            )

    def _release_after_live(self, deployment_id: str) -> None:
        with self._connect() as db:
            db.execute(
                "UPDATE outcome_attribution_jobs SET status = 'SCHEDULED' "
                "WHERE deployment_id = ? AND status = 'AWAITING_GO_LIVE'",
                (deployment_id,),
            )

    def _cancel_unlaunched(self, deployment_id: str, reason: str) -> None:
        with self._connect() as db:
            db.execute(
                "UPDATE outcome_attribution_jobs SET status = 'CANCELLED', result_json = ? "
                "WHERE deployment_id = ? AND status IN ('SCHEDULED', 'AWAITING_GO_LIVE') AND milestone != 'T+1d'",
                (json.dumps({"observed": False, "reason": reason}), deployment_id),
            )

    async def evaluate_job(
        self,
        job_id: str,
        *,
        technical_verifier: Optional[Callable[[Dict[str, Any]], Any]] = None,
        telemetry_reader: Optional[Callable[[Dict[str, Any]], Any]] = None,
        connected_override: Optional[Dict[str, bool]] = None,
    ) -> Optional[Dict[str, Any]]:
        """Evaluate a single outcome milestone strictly from live verification / connected telemetry.

        Readers and verifiers may be sync or async. With neither given, the real ones run: a live
        re-check of the page for T+1d, and the page-level before/after measurement for later milestones.
        """
        job = self.get_job(job_id)
        if not job:
            return None

        tier = job["tier"]
        attempts = int(job.get("attempts") or 0)
        if tier == "TECHNICAL_SUCCESS":
            if technical_verifier is not None:
                res = technical_verifier(job)
                if inspect.isawaitable(res):
                    res = await res
                passed = bool(res.get("verified"))
                if passed:
                    live_at = _parse_iso(res.get("live_at")) or _now()
                    self.mark_live(job["deployment_id"], live_at)
                    self._release_after_live(job["deployment_id"])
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

            from app.remediation.store import remediation_store
            from app.remediation.verifier import verification_engine

            patch = remediation_store.get_patch(job["patch_id"])
            if not patch:
                return self._update_job(
                    job_id,
                    status="FAILED",
                    result={"tier": "TECHNICAL_SUCCESS", "verified": False, "reason": "Patch not found in store."},
                )
            deployment = remediation_store.get_deployment(job["deployment_id"]) or {}
            v = await verification_engine.verify_remediation(patch, deployment=deployment)
            v_dict = v.model_dump(mode="json") if hasattr(v, "model_dump") else dict(v)
            status_text = str(v_dict.get("status", "")).upper()
            passed = status_text in {"VERIFIED", "FIXED", "PASSED"}
            if passed:
                live_at = _parse_iso(v_dict.get("live_at")) or _now()
                self.mark_live(job["deployment_id"], live_at)
                self._release_after_live(job["deployment_id"])
                try:
                    remediation_store.upsert_patch(
                        patch,
                        analysis_id=job["analysis_id"],
                        org_id=job["org_id"],
                    )
                except Exception:
                    pass
                recrawl: Dict[str, Any] = {"state": "NOT_REQUESTED"}
                try:
                    from app.monitoring.outcome_measurement import _analysis_context, absolute_url, request_recrawl

                    page_url = absolute_url(job.get("target_url"),
                                            _analysis_context(str(job.get("analysis_id") or "")).get("website_url"))
                    if page_url:
                        recrawl = await asyncio.to_thread(request_recrawl, job["org_id"], page_url)
                except Exception as exc:  # never let the recrawl request fail the verification
                    recrawl = {"state": "FAILED", "reason": type(exc).__name__}
                return self._update_job(
                    job_id,
                    status="COMPLETED",
                    result={"tier": "TECHNICAL_SUCCESS", "verified": True, "zero_fabrication_confirmed": True,
                            **v_dict, "recrawl_request": recrawl},
                )
            if status_text in {"PR_CLOSED", "NOT_DEPLOYED"}:
                self._cancel_unlaunched(job["deployment_id"], v_dict.get("details") or "Fix never went live.")
                return self._update_job(
                    job_id,
                    status="FAILED",
                    result={"tier": "TECHNICAL_SUCCESS", "verified": False, **v_dict},
                )
            # Not live yet (PR awaiting merge, CDN cache, deploy pipeline): check again daily for two weeks.
            self._hold_until_live(job["deployment_id"])
            if attempts + 1 >= MAX_GO_LIVE_CHECKS:
                self._cancel_unlaunched(job["deployment_id"], "Fix was not detected on the live site within 14 days.")
                return self._update_job(
                    job_id,
                    status="FAILED",
                    result={"tier": "TECHNICAL_SUCCESS", "verified": False, "attempts": attempts + 1, **v_dict,
                            "reason": f"Fix not detected on the live page after {attempts + 1} daily checks."},
                )
            return self._reschedule(
                job_id,
                delay_days=1,
                result={"tier": "TECHNICAL_SUCCESS", "verified": False, "attempts": attempts + 1, **v_dict},
            )

        # Tier 2 / Tier 3: Search/AI and Commercial outcomes require empirical telemetry (never fabricated).
        connected = connected_override if connected_override is not None else self._connected_telemetry_providers(job["org_id"])
        missing: List[str] = []
        if not connected.get("google_search_console"):
            missing.append("google_search_console")
        if tier == "COMMERCIAL_OUTCOME" and not connected.get("google_analytics_4"):
            missing.append("google_analytics_4")

        reader = telemetry_reader
        if reader is None and connected_override is None:
            from app.monitoring.outcome_measurement import measure_job_async

            reader = measure_job_async

        observed = None
        if reader is not None:
            from app.monitoring.outcome_measurement import WindowNotReady

            try:
                observed = reader(job)
                if inspect.isawaitable(observed):
                    observed = await observed
            except WindowNotReady as wait:
                return self._reschedule(
                    job_id,
                    delay_days=wait.retry_after_days,
                    result={"tier": tier, "observed": False, "waiting": wait.reason},
                )
            except Exception as exc:
                observed = None
                missing_reason = f"Measurement failed: {type(exc).__name__}: {str(exc)[:200]}"
                if attempts + 1 < 3:
                    return self._reschedule(
                        job_id, delay_days=1, result={"tier": tier, "observed": False, "error": missing_reason}
                    )
                return self._update_job(
                    job_id,
                    status="FAILED",
                    result={"tier": tier, "observed": False, "error": missing_reason, "missing_connectors": missing},
                )

        if observed:
            result = {
                "tier": tier,
                "observed": bool(observed.get("observed", True)),
                "zero_fabrication_confirmed": True,
                "missing_connectors": missing,
                **{k: v for k, v in observed.items() if k != "observed"},
            }
            if telemetry_reader is None:
                # Real runs only: check the fix is still live, and alert when it hurt or vanished.
                result.update(await self._after_measurement(job, result))
            return self._update_job(
                job_id,
                status="COMPLETED" if result["observed"] else "INCONCLUSIVE",
                result=result,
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

        # Connectors are present but nothing could be read: that is not a completed measurement.
        return self._update_job(
            job_id,
            status="INCONCLUSIVE",
            result={
                "tier": tier,
                "observed": False,
                "zero_fabrication_confirmed": True,
                "missing_connectors": [],
                "message": "Connectors are linked but returned no data for this page in the measurement window.",
            },
        )

    async def _after_measurement(self, job: Dict[str, Any], result: Dict[str, Any]) -> Dict[str, Any]:
        """Persistence re-check and regression alerts. Failures here never block the measurement."""
        extra: Dict[str, Any] = {}
        try:
            from app.remediation.store import remediation_store
            from app.remediation.verifier import verification_engine

            patch = remediation_store.get_patch(job["patch_id"])
            if patch is not None:
                v = await verification_engine.verify_remediation(
                    patch, deployment=remediation_store.get_deployment(job["deployment_id"]) or {},
                    pr_state={"state": "MERGED"} if patch.applied_via == "github" else None,
                )
                still_live = str(v.status).upper() == "VERIFIED"
                extra["fix_still_live"] = still_live
                if not still_live:
                    extra["persistence_note"] = (
                        "The fix is no longer served on the live page (overwritten by a theme update, redeploy or "
                        "manual edit); the measured change may not reflect it."
                    )
        except Exception as exc:
            extra["fix_still_live"] = None
            extra["persistence_error"] = type(exc).__name__

        alerts = []
        verdict = result.get("overall_verdict")
        if verdict in ("DECLINED", "MIXED"):
            search = result.get("search") or {}
            clicks = (search.get("clicks") or {})
            alerts.append({
                "rule": "fix_regression",
                "severity": "high" if verdict == "DECLINED" else "medium",
                "fingerprint": f"fix_regression:{job['deployment_id']}:{job['milestone']}",
                "title": f"A deployed fix is associated with a decline ({job['milestone']})",
                "detail": (
                    f"{result.get('page_url') or job.get('target_url')}: net clicks {clicks.get('net_lift')} vs expected "
                    f"{clicks.get('expected_without_fix')}. Review the change and roll it back from the remediation "
                    "queue if it is the cause."
                ),
                "evidence": {"deployment_id": job["deployment_id"], "patch_id": job["patch_id"], "verdict": verdict,
                             "suggested_action": "rollback", "windows": result.get("windows")},
            })
        if extra.get("fix_still_live") is False:
            alerts.append({
                "rule": "fix_reverted",
                "severity": "medium",
                "fingerprint": f"fix_reverted:{job['deployment_id']}",
                "title": "A deployed fix is no longer on the live site",
                "detail": f"{result.get('page_url') or job.get('target_url')} no longer serves fix {job['patch_id']}. "
                          "Re-apply it or find what overwrote it.",
                "evidence": {"deployment_id": job["deployment_id"], "patch_id": job["patch_id"], "suggested_action": "reapply"},
            })
        if alerts:
            extra["alerts_raised"] = [a["rule"] for a in alerts]
            try:
                self._raise_alerts(job, alerts)
            except Exception as exc:
                extra["alert_error"] = type(exc).__name__
        return extra

    def _raise_alerts(self, job: Dict[str, Any], alerts: List[Dict[str, Any]]) -> None:
        from app.monitoring.outcome_measurement import _analysis_context
        from app.workspace import monitoring as ws_monitoring
        from app.workspace.store import get_registry

        project_id = _analysis_context(job["analysis_id"]).get("project_id")
        if not project_id:
            return
        project = get_registry().get_project(job["org_id"], project_id)
        store = ws_monitoring.get_monitor_store()
        for alert in alerts:
            created = store.insert(job["org_id"], project_id, alert)
            if created:
                ws_monitoring.deliver_alert(job["org_id"], project, created)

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

        impact = self.measured_impact(jobs)
        return {
            "analysis_id": analysis_id,
            "org_id": org_id,
            "measured_impact": impact,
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


    @staticmethod
    def measured_impact(jobs: List[Dict[str, Any]]) -> Dict[str, Any]:
        """What the deployed fixes actually changed, from the latest measured milestone of each deployment.

        Only statistically significant changes are summed; everything else is counted, not added.
        """
        order = {"T+14d": 1, "T+30d": 2, "T+60d": 3}
        latest: Dict[str, Dict[str, Any]] = {}
        for j in jobs:
            if j.get("status") != "COMPLETED" or not (j.get("result") or {}).get("observed"):
                continue
            rank = order.get(j.get("milestone"), 0)
            if rank and rank >= order.get(latest.get(j["deployment_id"], {}).get("milestone"), 0):
                latest[j["deployment_id"]] = j
        verdicts: Dict[str, int] = {}
        clicks = impressions = key_events = 0.0
        revenue = 0.0
        revenue_basis = set()
        pages = []
        for j in latest.values():
            r = j["result"]
            v = r.get("overall_verdict") or "NOT_MEASURED"
            verdicts[v] = verdicts.get(v, 0) + 1
            search = r.get("search") or {}
            if search.get("state") == "MEASURED":
                if (search.get("clicks") or {}).get("significant"):
                    clicks += search["clicks"]["net_lift"]
                if (search.get("impressions") or {}).get("significant"):
                    impressions += search["impressions"]["net_lift"]
            conv = r.get("conversions") or {}
            if conv.get("state") == "MEASURED" and (conv.get("key_events") or {}).get("significant"):
                key_events += conv["key_events"]["net_lift"]
            value = r.get("value") or {}
            if value.get("state") in ("MEASURED", "DERIVED") and value.get("incremental_revenue") is not None:
                revenue += float(value["incremental_revenue"])
                revenue_basis.add(value.get("basis"))
            pages.append({
                "deployment_id": j["deployment_id"],
                "patch_id": j["patch_id"],
                "page_url": r.get("page_url"),
                "milestone": j["milestone"],
                "verdict": v,
                "clicks_net_lift": (search.get("clicks") or {}).get("net_lift"),
                "position_change": (search.get("average_position") or {}).get("change"),
                "ai_citation_rate_change_pct_points": (r.get("ai_citations") or {}).get("citation_rate_change_pct_points"),
                "incremental_revenue": value.get("incremental_revenue"),
                "confounded_by": (r.get("confounders") or {}).get("other_fixes_on_page") or [],
            })
        return {
            "deployments_measured": len(latest),
            "verdicts": verdicts,
            "significant_net_click_lift": round(clicks, 1),
            "significant_net_impression_lift": round(impressions, 1),
            "significant_net_key_event_lift": round(key_events, 1),
            "incremental_revenue": round(revenue, 2) if revenue_basis else None,
            "incremental_revenue_basis": sorted(b for b in revenue_basis if b),
            "per_fix": sorted(pages, key=lambda p: -(p.get("clicks_net_lift") or 0)),
            "method": "difference-in-differences per page vs rest of site; only significant (95%) changes are summed",
        }


outcome_scheduler = OutcomeAttributionScheduler()
