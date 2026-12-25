"""
Dristik AI Advanced Autonomous Website Intelligence & Growth OS Orchestrator
Coordinates the 4-level cognitive architecture, dynamic cognitive teams, Evidence Graph 2.0,
hypothesis formulation, causal bottleneck discovery, AI search simulation, and validated remediation.
"""
import asyncio
import logging
import os
import time
import contextlib
import uuid
from datetime import datetime, timezone
from urllib.parse import urlparse
from typing import Dict, Any, Optional, AsyncGenerator, List, Set

logger = logging.getLogger(__name__)

_PRIOR_AUDIT_SKIP_STATUS = {"queued", "running", "failed", "error", "cancelled", "canceled"}


def _sha256_hex(value: Any) -> bool:
    text = str(value or "").strip().lower()
    return len(text) == 64 and all(ch in "0123456789abcdef" for ch in text)


def _stored_evidence_is_linkable(row: Any) -> bool:
    """A stored row can be cited. A minted hash_ or sha_ prefix cannot."""
    if row is None:
        return False
    content_sha = str(getattr(row, "content_sha256", "") or "")
    digest = str(getattr(row, "hash", "") or "")
    if content_sha.startswith(("sha_", "hash_")) or digest.startswith(("sha_", "hash_")):
        return False
    if content_sha and not _sha256_hex(content_sha):
        return False
    return bool(getattr(row, "id", None))


def _prior_audit_snapshots(repository: Any, org_id: Any, domain: str, analysis_id: str) -> List[Any]:
    """Completed scores for this org and domain. A new process has no in-memory twin."""
    from app.domain.models import AuditSnapshot

    clean = str(org_id or "").strip()
    if not clean or clean in FORBIDDEN_TENANT_IDENTIFIERS or clean in {"org_default", "default"}:
        return []
    try:
        rows = repository.list_runs(clean, limit=30)
    except Exception:
        logger.info("prior audit scores were not loaded")
        return []
    snapshots = []
    for row in reversed(rows or []):
        if str(row.get("analysis_id") or "") == str(analysis_id or ""):
            continue
        if str(row.get("domain") or "").lower() != str(domain or "").lower():
            continue
        if str(row.get("status") or "").lower() in _PRIOR_AUDIT_SKIP_STATUS:
            continue
        score = row.get("score_overall")
        if isinstance(score, bool) or not isinstance(score, (int, float)):
            continue
        raw_date = str(row.get("completed_at") or row.get("created_at") or "")
        label = None
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
            try:
                label = datetime.strptime(raw_date[:19], fmt).strftime("%b %d, %Y")
                break
            except ValueError:
                continue
        if label is None:
            continue
        run_id = str(row.get("analysis_id") or "")
        snapshots.append(AuditSnapshot(
            snapshot_id=run_id or f"prior_{domain}",
            run_label=run_id or "Prior run",
            date=label,
            score=float(score),
            category_scores={},
            evidence_seal=str(row.get("output_hash") or run_id),
            verified_schema_types=[],
            findings_count=0,
            status="HEALTHY",
        ))
    return snapshots

from app.core.config import settings
from app.core.constants import FORBIDDEN_TENANT_IDENTIFIERS

from app.aeo.scoring import AeoMetricsCalculator
from app.domain.models import AnalysisRun, ExecutiveReport, CrawlManifest, Finding, FindingEvidence
from app.db.models import StageCheckpoint
from app.domain.enums import AnalysisStage, Category, Severity
from app.orchestration.cognition.blackboard import CognitiveBlackboard
from app.orchestration.cognition.decision_engine import DecisionEngine
from app.orchestration.cognition.hypotheses import HypothesisEngine
from app.orchestration.cognition.causal import CausalReasoningEngine
from app.orchestration.cognition.confidence import CalibratedConfidenceEngine
from app.domain.evidence.graph import GraphNodeType, GraphEdgeType
from app.domain.evidence.validation import EvidenceGapDetector
from app.seo.business.website_twin import WebsiteDigitalTwin
from app.seo.business.intent_graph import SearchIntentGraph
from app.seo.business.opportunity import OpportunityDetector
from app.geo.citations.simulation import AISearchSimulationEngine
from app.core.monitoring.timeline import WebsiteIntelligenceTimeline
from app.core.inference.model_router import ModelRouter
from app.core.inference.telemetry import TelemetryTracker
from app.crawl.crawler import CrawlerService
from app.orchestration.mission.director import MissionDirector
from app.orchestration.team_orchestrator import TeamOrchestrator
from app.orchestration.agent_pool import AgentPool
from app.domain.scoring.engine import ScoringEngine
from app.remediation.planner import RemediationPlanner
from app.reports.narrative import NarrativeGenerator
from app.reports.roadmap import RoadmapBuilder
from app.crawl.page_intelligence import PageIntelligenceAgent
from app.domain.evidence.site_facts import extract_site_facts
from app.remediation.patch_pack import generate_character_safe_copy, generate_whatsapp_summary
from app.seo.competitive.bakeoff import CommercialBakeoffEngine
from app.seo.business.understanding import BusinessUnderstandingOrchestrator
from app.orchestration.integrity_gate import integrity_gate
from app.orchestration.pipeline_trace import start_worker as _wspan, spans_guard as _spans_guard
from app.orchestration.pipeline_dag import (
    get_pipeline_controller,
    GraphNodeStatus,
    NODES_REGISTRY,
    SECTIONS_REGISTRY,
    PILLAR_TO_SECTION,
    SECTION_TO_PILLAR,
    PIPELINE_ONLY_NODES,
    NODE_AGENT_MAP,
    LEGACY_WAVE_NODE_RANGES,
)
from app.orchestration.agent_pool import topological_waves
from app.orchestration.runtime.registry import SPECIALIST_AGENTS_V3
from app.reporting.contracts.subphase_contract import (
    ConfidenceLevel,
    ExecutionStatus,
    SubPhaseReportContract,
)
from app.reporting.engines.report_registry import get_report_registry
from app.reporting.engines.subphase_report_builder import SubPhaseReportBuilder

_TERMINAL_STAGES = frozenset({AnalysisStage.COMPLETED, AnalysisStage.FAILED, AnalysisStage.STOPPED})
# Finished audits are reloaded from the database when asked for, so only a bounded number stays in memory.
_MAX_CACHED_RUNS = 100
_MAX_CACHED_BLACKBOARDS = 16


class AnalysisOrchestrator:
    def __init__(self):
        self.runs: Dict[str, AnalysisRun] = {}
        self.blackboards: Dict[str, CognitiveBlackboard] = {}
        self.event_queues: Dict[str, asyncio.Queue] = {}
        # One queue per open browser stream. A single shared queue drops events
        # when a reload opens a second connection.
        self.event_subscribers: Dict[str, List[asyncio.Queue]] = {}
        self.event_snapshots: Dict[str, Dict[str, Any]] = {}
        self._progress_persist_at: Dict[str, float] = {}
        self._progress_persist_status: Dict[str, str] = {}
        self.crawler = CrawlerService()
        self.mission_director = MissionDirector()
        self.decision_engine = DecisionEngine()
        self.hypothesis_engine = HypothesisEngine()
        self.causal_engine = CausalReasoningEngine()
        self.confidence_engine = CalibratedConfidenceEngine()
        self.gap_detector = EvidenceGapDetector()
        self.opportunity_detector = OpportunityDetector()
        self.ai_simulator = AISearchSimulationEngine()
        self.intent_graph = SearchIntentGraph()
        self.scoring_engine = ScoringEngine()
        self.remediation_planner = RemediationPlanner()
        self.narrative_gen = NarrativeGenerator()
        self.roadmap_builder = RoadmapBuilder()
        self.model_router = ModelRouter()
        self.bakeoff_engine = CommercialBakeoffEngine(model_router=self.model_router)
        # Manual pillar, section, and node runs are queued per audit so the HTTP
        # request can return before a model call finishes. One worker per audit
        # keeps those runs from overlapping each other.
        self._pipeline_queue: Dict[str, List[tuple]] = {}
        self._pipeline_active: Dict[str, str] = {}
        self._pipeline_worker: Dict[str, asyncio.Task] = {}
        self._pipeline_last_result: Dict[str, Dict[str, Any]] = {}
        self.digital_twins: Dict[str, WebsiteDigitalTwin] = {}
        self.timelines: Dict[str, WebsiteIntelligenceTimeline] = {}
        # Audits whose pipeline runs in this process: their in-memory run is the newest copy.
        self._local_executions: Dict[str, int] = {}
        # Stored version (status, updated_at) each cached run was last in step with.
        self._run_versions: Dict[str, tuple] = {}
        self._background_tasks: Set[asyncio.Task] = set()
        from app.db.repository import get_audit_repository
        self.repository = get_audit_repository()

    def create_run(
        self,
        website_url: str,
        org_id: str,
        created_by: Optional[str] = None,
        target_pillars: Optional[List[str]] = None,
        workspace_id: Optional[str] = None,
        audit_tier: str = "basic",
        credits_charged: int = 0,
        project_id: Optional[str] = None,
        max_pages: Optional[int] = None,
    ) -> AnalysisRun:
        if not org_id or not isinstance(org_id, str) or not org_id.strip():
            raise ValueError("Tenant org_id is required and cannot be empty.")
        clean_org = org_id.strip()
        if clean_org.lower() in FORBIDDEN_TENANT_IDENTIFIERS:
            raise ValueError(f"Disallowed tenant identifier '{clean_org}'.")

        clean_ws = None
        if workspace_id is not None:
            if not isinstance(workspace_id, str) or not workspace_id.strip():
                raise ValueError("Tenant workspace_id cannot be empty or whitespace-only.")
            clean_ws = workspace_id.strip()
            if clean_ws.lower() in FORBIDDEN_TENANT_IDENTIFIERS:
                raise ValueError(f"Disallowed workspace identifier '{clean_ws}'.")
        else:
            clean_ws = f"ws_default_{clean_org}"

        analysis_id = f"run_{uuid.uuid4().hex[:10]}"
        now_str = datetime.now().isoformat()
        norm_pillars = [p.strip().lower() for p in target_pillars if p and p.strip().lower() in PILLAR_TO_SECTION] if target_pillars else None

        run = AnalysisRun(
            analysis_id=analysis_id,
            org_id=clean_org,
            workspace_id=clean_ws,
            project_id=project_id,
            website_url=website_url,
            status=AnalysisStage.QUEUED,
            progress_percentage=0,
            current_step="Analysis Queued",
            created_at=now_str,
            updated_at=now_str,
            target_pillars=norm_pillars,
            audit_tier=audit_tier,
            credits_charged=int(credits_charged or 0),
            max_pages=max(1, int(max_pages or 1)),
        )
        self.runs[analysis_id] = run
        self.event_queues[analysis_id] = asyncio.Queue()
        try:
            self.repository.save_run(run)
        except Exception as e:
            logger.warning(f"Failed to persist initial audit run {analysis_id}: {e}")
        self._remember_version(analysis_id)
        self._trim_caches(keep=analysis_id)
        return run

    @staticmethod
    def domain_key(org_id: str, domain: str) -> str:
        """Key of the per-domain caches. Two organisations may audit the same domain."""
        return f"{org_id}:{domain}"

    def _spawn(self, coro: Any, *, name: Optional[str] = None) -> asyncio.Task:
        """Start a task on the server's event loop and keep a reference until it ends.

        Sync endpoints run in a worker thread with no loop of their own; the task is started on the
        loop that dispatched the thread.
        """
        def start() -> asyncio.Task:
            task = asyncio.create_task(coro, name=name)
            self._background_tasks.add(task)
            task.add_done_callback(self._background_tasks.discard)
            return task

        try:
            asyncio.get_running_loop()
        except RuntimeError:
            import anyio.from_thread
            try:
                return anyio.from_thread.run_sync(start)
            except RuntimeError:
                coro.close()
                raise
        return start()

    def _emit_soon(self, *args: Any, **kwargs: Any) -> None:
        """Publish an event without waiting for it. Without an event loop there is no live viewer to tell."""
        try:
            self._spawn(self._emit_event(*args, **kwargs))
        except RuntimeError:
            logger.debug("No event loop for a live event of %s", args[0] if args else "?")

    @contextlib.contextmanager
    def _executing_locally(self, analysis_id: str):
        self._local_executions[analysis_id] = self._local_executions.get(analysis_id, 0) + 1
        try:
            yield
        finally:
            left = self._local_executions[analysis_id] - 1
            if left:
                self._local_executions[analysis_id] = left
            else:
                self._local_executions.pop(analysis_id, None)
                self._remember_version(analysis_id)

    def _runs_here(self, analysis_id: str) -> bool:
        return analysis_id in self._local_executions or analysis_id in self._pipeline_active

    def _stored_state(self, analysis_id: str) -> Optional[Dict[str, Any]]:
        """The audit's live columns, without its (large) report."""
        sql = "SELECT status, progress, stage, error_message, updated_at FROM audits WHERE analysis_id = ?"
        try:
            with self.repository._lock, contextlib.closing(self.repository._get_conn()) as conn:
                row = conn.execute(sql, (analysis_id,)).fetchone()
                return dict(row) if row else None
        except Exception:
            logger.debug("Stored state lookup failed for %s", analysis_id, exc_info=True)
            return None

    @staticmethod
    def _version_of(stored: Dict[str, Any]) -> tuple:
        return (str(stored.get("status")), str(stored.get("updated_at")))

    def _remember_version(self, analysis_id: str) -> None:
        stored = self._stored_state(analysis_id)
        if stored:
            self._run_versions[analysis_id] = self._version_of(stored)

    def _current_cached_run(self, analysis_id: str) -> Optional[AnalysisRun]:
        """The cached run, or None when another process has written a newer result.

        The API and the worker are separate processes: without this check the API would show the
        copy it cached when the audit was queued for as long as it lives.
        """
        run = self.runs.get(analysis_id)
        if run is None or self._runs_here(analysis_id):
            return run
        stored = self._stored_state(analysis_id)
        if stored is None:
            return run  # never persisted: memory is the only copy
        version = self._version_of(stored)
        known = self._run_versions.setdefault(analysis_id, version)
        if version == known:
            return run
        try:
            stage = AnalysisStage(str(stored["status"]))
        except ValueError:
            return None
        if stage in _TERMINAL_STAGES:
            return None  # finished elsewhere: reload with the report
        run.status = stage
        run.progress_percentage = int(stored.get("progress") or 0)
        run.current_step = stored.get("stage") or run.current_step
        run.error = stored.get("error_message")
        run.updated_at = str(stored.get("updated_at") or run.updated_at)
        self._run_versions[analysis_id] = version
        return run

    def _trim_caches(self, keep: str) -> None:
        """Drop the oldest finished audits from memory; the database still has them."""
        def drop(cache: Dict[str, Any], limit: int, also: tuple = ()) -> None:
            for aid in list(cache):
                if len(cache) <= limit:
                    return
                run = self.runs.get(aid)
                if aid == keep or self._runs_here(aid) or (run is not None and run.status not in _TERMINAL_STAGES):
                    continue
                if cache is self.runs and aid not in self._run_versions:
                    continue  # not known to be stored
                cache.pop(aid, None)
                for other in also:
                    other.pop(aid, None)

        drop(self.runs, _MAX_CACHED_RUNS, (
            self.blackboards, self.event_queues, self.event_snapshots, self._run_versions,
            self._progress_persist_at, self._progress_persist_status, self._pipeline_last_result,
        ))
        drop(self.blackboards, _MAX_CACHED_BLACKBOARDS)

    def _original_job_payload(self, analysis_id: str) -> Dict[str, Any]:
        """Settings the audit was ordered with; the audits table does not store all of them."""
        try:
            from app.workers.queue import task_queue
            job = task_queue.get_latest_job_for_analysis(analysis_id)
            return dict((job or {}).get("payload") or {})
        except Exception as exc:
            logger.debug("Original job payload unavailable for %s: %s", analysis_id, exc)
            return {}

    def get_run(self, analysis_id: str) -> Optional[AnalysisRun]:
        # Support lookup by run ID or report ID
        previous = self.runs.get(analysis_id)
        cached = self._current_cached_run(analysis_id)
        if cached is not None:
            return cached
        for r in list(self.runs.values()):
            if r is previous:
                continue
            if r.report and (r.report.report_id == analysis_id or getattr(r.report, "analysis_id", None) == analysis_id):
                return r
        # Durable DB fallback
        try:
            stored = self.repository.get_run(analysis_id)
            if stored:
                report_obj = None
                raw_json = stored.get("raw_report_json")
                if raw_json:
                    try:
                        report_obj = ExecutiveReport.model_validate_json(raw_json)
                    except Exception as e:
                        logger.warning(f"Failed to deserialize report for {analysis_id}: {e}")
                if report_obj is not None:
                    # Reports stored before scores were unified still carry legacy totals; show canonical ones.
                    try:
                        from app.domain.scoring.canonical_view import reconcile_report_scores
                        reconcile_report_scores(report_obj)
                    except Exception as e:
                        logger.warning(f"Score reconciliation failed for {analysis_id}: {e}")

                status_val = stored["status"]
                stage_enum = AnalysisStage.QUEUED
                for s in AnalysisStage:
                    if s.value == status_val or str(s) == status_val:
                        stage_enum = s
                        break

                if report_obj is None and previous is not None:
                    report_obj = previous.report  # finished here, but the report could not be stored
                if previous is not None:
                    kept = {
                        "audit_tier": previous.audit_tier,
                        "target_pillars": previous.target_pillars,
                        "credits_charged": previous.credits_charged,
                        "telemetry": previous.telemetry,
                    }
                else:
                    payload = self._original_job_payload(analysis_id)
                    kept = {
                        "target_pillars": payload.get("target_pillars"),
                        "credits_charged": int(payload.get("credits_charged") or 0),
                    }
                    if payload.get("audit_tier"):
                        kept["audit_tier"] = str(payload["audit_tier"])
                run = AnalysisRun(
                    **kept,
                    max_pages=max(1, int(stored.get("max_pages") or 1)),
                    analysis_id=stored["analysis_id"],
                    org_id=stored["org_id"],
                    workspace_id=stored.get("workspace_id"),
                    project_id=stored.get("project_id"),
                    website_url=stored["website_url"],
                    status=stage_enum,
                    progress_percentage=stored.get("progress", 100 if report_obj else 0),
                    current_step=stored.get("stage", "Completed" if report_obj else "Queued"),
                    score_band=(getattr(getattr(report_obj, "honest_scores", None), "score_band", None)
                                or stored.get("score_band") or "Pending Evaluation"),
                    created_at=stored.get("started_at") or stored.get("created_at") or datetime.now().isoformat(),
                    updated_at=stored.get("completed_at") or stored.get("started_at") or datetime.now().isoformat(),
                    completed_at=stored.get("completed_at"),
                    error=stored.get("error_message"),
                    report=report_obj
                )
                self.runs[analysis_id] = run
                self._run_versions[analysis_id] = self._version_of(stored)
                self._trim_caches(keep=analysis_id)
                return run
        except Exception as err:
            logger.warning(f"Error loading stored run {analysis_id}: {err}")
        return previous

    def _status_snapshot(self, analysis_id: str) -> Dict[str, Any]:
        cached = self.event_snapshots.get(analysis_id)
        run = self.runs.get(analysis_id)
        if run is not None and not self._runs_here(analysis_id):
            # Running in another process: the last event seen here can be old, the stored state is not.
            run = self.get_run(analysis_id) or run
            if cached and run.status in _TERMINAL_STAGES and cached.get("stage") != run.status.value:
                cached = None
            elif cached and int(run.progress_percentage or 0) > int(cached.get("progress") or 0):
                cached = None
        if cached:
            return cached
        if not run:
            # The audit may be running in another worker; read the progress it persists.
            stored = None
            try:
                stored = self.repository.get_run(analysis_id)
            except Exception:
                logger.debug("Status snapshot lookup failed for %s", analysis_id, exc_info=True)
            if stored:
                return {
                    "stage": str(stored.get("status") or "heartbeat"),
                    "progress": int(stored.get("progress") or 0),
                    "message": str(stored.get("stage") or ""),
                    "timestamp": str(stored.get("updated_at") or datetime.now().isoformat()),
                    "data": {"report_ready": bool(stored.get("raw_report_json"))},
                }
            return {
                "stage": "heartbeat",
                "progress": 0,
                "message": "Waiting for the audit",
                "timestamp": datetime.now().isoformat(),
                "data": {},
            }
        status = run.status.value if hasattr(run.status, "value") else str(run.status)
        return {
            "stage": status,
            "progress": int(run.progress_percentage or 0),
            "message": run.current_step or "",
            "timestamp": run.updated_at or datetime.now().isoformat(),
            "data": {"report_ready": run.report is not None},
        }

    def _publish_event(self, analysis_id: str, event_payload: Dict[str, Any], *, from_bridge: bool = False) -> None:
        if not from_bridge:
            from app.orchestration.event_bridge import event_bridge
            event_bridge.publish(analysis_id, event_payload)
        self.event_snapshots[analysis_id] = event_payload
        for subscriber in list(self.event_subscribers.get(analysis_id, [])):
            try:
                subscriber.put_nowait(event_payload)
            except asyncio.QueueFull:
                try:
                    subscriber.get_nowait()
                except asyncio.QueueEmpty:
                    pass
                try:
                    subscriber.put_nowait(event_payload)
                except asyncio.QueueFull:
                    pass

    def _maybe_persist_progress(self, run: AnalysisRun, force: bool = False) -> None:
        now = time.monotonic()
        status = run.status.value if hasattr(run.status, "value") else str(run.status)
        last = self._progress_persist_at.get(run.analysis_id, 0.0)
        status_changed = self._progress_persist_status.get(run.analysis_id) != status
        # Progress ticks are throttled. A stage change is written immediately so a reload
        # shows the same stage the live page is on.
        if not force and not status_changed and now - last < 3:
            return
        self._progress_persist_at[run.analysis_id] = now
        try:
            self.repository.update_run_progress(
                run.analysis_id,
                status=status,
                progress=int(run.progress_percentage or 0),
                stage=run.current_step or status,
            )
            self._progress_persist_status[run.analysis_id] = status
        except Exception:
            self._progress_persist_at[run.analysis_id] = last
            logger.debug("Could not persist live progress for %s", run.analysis_id, exc_info=True)

    async def _emit_event(self, analysis_id: str, stage: str, progress: int, message: str, data: Optional[Dict[str, Any]] = None):
        run = self.runs.get(analysis_id)
        if run:
            run.progress_percentage = progress
            if message and stage != "heartbeat":
                run.current_step = message
            run.updated_at = datetime.now().isoformat()
            self._maybe_persist_progress(
                run,
                force=stage in (AnalysisStage.COMPLETED.value, AnalysisStage.FAILED.value, AnalysisStage.STOPPED.value, AnalysisStage.PAUSED.value),
            )

        payload_data = dict(data or {})
        # The full report makes the SSE frame large enough that the browser drops the connection
        # and never applies the completed state. The client refetches the report instead.
        if "report" in payload_data:
            payload_data.pop("report", None)
            payload_data["report_ready"] = True
        telemetry_snapshot = None
        if run and getattr(run, "telemetry", None):
            try:
                telemetry_snapshot = run.telemetry.model_dump(mode="json")
                if "telemetry" not in payload_data:
                    payload_data["telemetry"] = telemetry_snapshot
            except Exception:
                pass

        event_payload = {
            "stage": stage,
            "phase_id": payload_data.get("phase_id") or stage,
            "progress": progress,
            "message": message,
            "timestamp": datetime.now().isoformat(),
            "status": payload_data.get("status") or stage,
            "stream": payload_data.get("stream"),
            "pillar": payload_data.get("pillar"),
            "agent_id": payload_data.get("agent_id"),
            "agent_name": payload_data.get("agent_name"),
            "task_id": payload_data.get("task_id"),
            "model": payload_data.get("model"),
            "tool": payload_data.get("tool"),
            "page_url": payload_data.get("page_url") or payload_data.get("active_page_url"),
            "page_hash": payload_data.get("page_hash"),
            "section_id": payload_data.get("section_id"),
            "finding_id": payload_data.get("finding_id"),
            "evidence_ids": payload_data.get("evidence_ids"),
            "data": payload_data,
            "telemetry": telemetry_snapshot,
        }
        # Persist durable sequenced execution event (skip heartbeats)
        if stage != "heartbeat":
            try:
                from app.orchestration.execution_events import execution_event_store
                evt_type = str(payload_data.get("event_type") or "")
                if not evt_type:
                    if stage == AnalysisStage.COMPLETED.value:
                        evt_type = "audit_completed"
                    elif stage == AnalysisStage.FAILED.value:
                        evt_type = "audit_failed"
                    else:
                        evt_type = "agent_progress"
                persisted = execution_event_store.record(
                    analysis_id=analysis_id,
                    event_type=evt_type,
                    message=message,
                    stage=stage,
                    pillar=payload_data.get("pillar"),
                    agent_id=payload_data.get("agent_id"),
                    agent_name=payload_data.get("agent_name"),
                    task_id=payload_data.get("task_id"),
                    page_url=payload_data.get("page_url") or payload_data.get("active_page_url"),
                    page_hash=payload_data.get("page_hash"),
                    section_id=payload_data.get("section_id"),
                    finding_id=payload_data.get("finding_id"),
                    progress=float(progress) if progress is not None else None,
                    payload=payload_data,
                )
                event_payload["event_id"] = persisted.event_id
                event_payload["sequence"] = persisted.sequence
                event_payload["event_type"] = persisted.event_type
            except Exception:
                logger.debug("Durable event recording skipped for %s", analysis_id, exc_info=True)
        self._publish_event(analysis_id, event_payload)

    async def _emit_live_activity(
        self,
        analysis_id: str,
        *,
        event_type: str,
        message: str,
        stage: Optional[str] = None,
        progress: Optional[int] = None,
        pillar: Optional[str] = None,
        agent_id: Optional[str] = None,
        agent_name: Optional[str] = None,
        task_id: Optional[str] = None,
        page_url: Optional[str] = None,
        page_hash: Optional[str] = None,
        section_id: Optional[str] = None,
        finding_id: Optional[str] = None,
        payload: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Emit a standardized, durable live-activity event over SSE + RedisEventBridge."""
        run = self.runs.get(analysis_id)
        eff_stage = stage or (
            run.status.value if (run and hasattr(run.status, "value")) else (str(run.status) if run else "specialist_execution")
        )
        eff_progress = int(progress if progress is not None else (run.progress_percentage if run else 0))
        data: Dict[str, Any] = dict(payload or {})
        data.update(
            {
                "event_type": event_type,
                "pillar": pillar,
                "agent_id": agent_id,
                "agent_name": agent_name,
                "task_id": task_id,
                "page_url": page_url,
                "page_hash": page_hash,
                "section_id": section_id,
                "finding_id": finding_id,
            }
        )
        await self._emit_event(analysis_id, eff_stage, eff_progress, message, data=data)

    async def _record_progressive_subphase(
        self,
        contract: SubPhaseReportContract,
        filename_slug: str,
        generate_pdf_now: bool = True,
    ) -> Dict[str, Any]:
        """Records subphase output to disk, generates PDF, and emits a live stream notification."""
        registry = get_report_registry()
        entry = await registry.register_and_generate_subphase(
            contract, filename_slug, generate_pdf_now=generate_pdf_now
        )
        run = self.runs.get(contract.run_id)
        current_pct = run.progress_percentage if run else 50
        await self._emit_event(
            contract.run_id,
            "progressive_report_ready",
            current_pct,
            f"Progressive Report Ready: Sub-Phase {contract.subphase_id} - {contract.subphase_title}",
            {
                "report_type": "subphase",
                "phase_id": contract.phase_id,
                "subphase_id": contract.subphase_id,
                "title": contract.subphase_title,
                "status": contract.status.value,
                "confidence": contract.confidence.value,
                "content_hash": contract.content_hash,
                "pdf_ready": entry.get("pdf_ready", False),
                "download_url": entry.get("download_url"),
                "json_url": entry.get("json_url"),
            },
        )
        return entry

    async def _consolidate_progressive_phase(
        self,
        analysis_id: str,
        phase_id: str,
        filename_slug: str,
        generate_pdf_now: bool = True,
    ) -> Optional[Dict[str, Any]]:
        """Consolidates all completed subphases of a phase into a Phase PDF and emits live event."""
        registry = get_report_registry()
        entry = await registry.consolidate_and_generate_phase(
            analysis_id, phase_id, filename_slug, generate_pdf_now=generate_pdf_now
        )
        if entry:
            run = self.runs.get(analysis_id)
            current_pct = run.progress_percentage if run else 50
            await self._emit_event(
                analysis_id,
                "progressive_report_ready",
                current_pct,
                f"Consolidated Phase Report Ready: {entry.get('phase_name', phase_id)}",
                {
                    "report_type": "phase",
                    "phase_id": phase_id,
                    "phase_name": entry.get("phase_name"),
                    "status": entry.get("status"),
                    "content_hash": entry.get("content_hash"),
                    "pdf_ready": entry.get("pdf_ready", False),
                    "download_url": entry.get("download_url"),
                },
            )
        return entry

    async def stream_events(self, analysis_id: str, since_sequence: int = 0) -> AsyncGenerator[Dict[str, Any], None]:
        """Broadcast live progress. Supports durable event replay via `since_sequence` / `Last-Event-ID`.

        A missing in-memory queue used to end the response immediately. The browser
        then reconnected in a loop and the run looked frozen.
        """
        queue: asyncio.Queue = asyncio.Queue(maxsize=100)
        self.event_subscribers.setdefault(analysis_id, []).append(queue)
        from app.orchestration.event_bridge import event_bridge
        from app.orchestration.execution_events import execution_event_store
        event_bridge.ensure_listener(self)
        terminal = {
            AnalysisStage.COMPLETED.value,
            AnalysisStage.FAILED.value,
            AnalysisStage.STOPPED.value,
        }
        last_sent_seq = max(0, int(since_sequence or 0))
        try:
            yield self._status_snapshot(analysis_id)
            # Replay missed durable events on reconnect (Last-Event-ID / since_sequence > 0)
            if last_sent_seq > 0:
                replayed, _, _ = execution_event_store.list_events(
                    analysis_id,
                    since_sequence=last_sent_seq,
                    limit=200,
                )
                for evt in replayed:
                    if evt.sequence > last_sent_seq:
                        last_sent_seq = evt.sequence
                    yield {
                        "event_id": evt.event_id,
                        "sequence": evt.sequence,
                        "event_type": evt.event_type,
                        "stage": evt.stage or "specialist_execution",
                        "progress": int(evt.progress or 0),
                        "message": evt.message,
                        "timestamp": evt.timestamp,
                        "data": {
                            **(evt.payload or {}),
                            "event_type": evt.event_type,
                            "pillar": evt.pillar,
                            "agent_id": evt.agent_id,
                            "agent_name": evt.agent_name,
                            "page_url": evt.page_url,
                            "page_hash": evt.page_hash,
                            "section_id": evt.section_id,
                            "finding_id": evt.finding_id,
                            "replayed": True,
                        },
                    }
            heartbeat_s = int(getattr(settings, "LIVE_STREAM_HEARTBEAT_SECONDS", 12) or 12)
            while True:
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=heartbeat_s)
                except asyncio.TimeoutError:
                    snap = self._status_snapshot(analysis_id)
                    if snap.get("stage") in terminal:
                        # Finished in a process whose events do not reach this one.
                        yield snap
                        break
                    yield {
                        "stage": "heartbeat",
                        "progress": snap.get("progress", 0),
                        "message": snap.get("message", ""),
                        "timestamp": datetime.now().isoformat(),
                        "data": snap.get("data") or {},
                    }
                    continue
                ev_seq = event.get("sequence")
                if isinstance(ev_seq, int) and ev_seq <= last_sent_seq:
                    continue
                if isinstance(ev_seq, int):
                    last_sent_seq = ev_seq
                yield event
                if event.get("stage") in terminal:
                    break
        finally:
            subscribers = self.event_subscribers.get(analysis_id, [])
            if queue in subscribers:
                subscribers.remove(queue)
            if not subscribers:
                self.event_subscribers.pop(analysis_id, None)

    async def execute_analysis_pipeline(
        self,
        analysis_id: str,
        website_url: str,
        max_pages: Optional[int] = None,
        site_type: Optional[str] = None,
        declared_site_type_notes: Optional[str] = None,
        country: Optional[str] = None,
        language: Optional[str] = None,
        target_pillars: Optional[List[str]] = None,
        audit_tier: Optional[str] = None,
        credits_charged: int = 0,
        crawl_profile: Optional[str] = None,
        js_render_mode: Optional[str] = None,
        excluded_paths: Optional[List[str]] = None,
        max_pagination_depth: Optional[int] = None,
        crawl_depth: Optional[int] = None,
        credit_reference_id: Optional[str] = None,
        competitors: Optional[List[str]] = None,
        audit_depth: Optional[str] = "light",
    ):
        """
        Cognitive OS mission execution across all 4 cognitive levels.
        """
        run = self.get_run(analysis_id)

        clean_org = run.org_id.strip() if (run and isinstance(run.org_id, str)) else ""
        if not run or not clean_org or clean_org.lower() in FORBIDDEN_TENANT_IDENTIFIERS:
            raise ValueError(f"Cannot execute pipeline for analysis {analysis_id}: valid tenant org_id required, 'org_default' rejected.")

        resolved_tier = audit_tier or getattr(run, "audit_tier", None) or "premium"
        resolved_credits = int(credits_charged or getattr(run, "credits_charged", 0) or 0)
        from app.core.inference.llm_client import use_tenant_context, use_live_llm_sink, use_correlation_id
        from app.data_platform.ai_ledger import ai_context

        def _live_llm_sink(payload: Dict[str, Any]) -> None:
            evt_type = str(payload.get("event_type") or "llm_call.event")
            active_run = self.runs.get(analysis_id)
            eff_stage = str(payload.get("phase_id") or (getattr(active_run, "current_stage", None) if active_run else None) or "specialist_execution")
            eff_progress = int(getattr(active_run, "progress_percentage", 0) or 0) if active_run else 0
            model_label = payload.get("model") or "unknown"
            prov_label = payload.get("provider") or "unknown"
            msg = f"[{prov_label}/{model_label}] {evt_type}"
            enriched = {**payload, "phase_id": eff_stage, "event_type": evt_type}
            self._emit_soon(analysis_id, eff_stage, eff_progress, msg, data=enriched)

        run.audit_tier = resolved_tier
        run.credits_charged = resolved_credits
        if target_pillars:
            run.target_pillars = target_pillars

        with self._executing_locally(analysis_id), use_tenant_context(clean_org), use_correlation_id(analysis_id), ai_context(clean_org, feature="site_audit", execution_id=analysis_id), use_live_llm_sink(_live_llm_sink), _spans_guard(analysis_id):
            return await self._execute_analysis_pipeline_scoped(
                run=run,
                analysis_id=analysis_id,
                website_url=website_url,
                max_pages=max_pages,
                site_type=site_type,
                declared_site_type_notes=declared_site_type_notes,
                country=country,
                language=language,
                target_pillars=target_pillars,
                audit_tier=resolved_tier,
                credits_charged=resolved_credits,
                crawl_profile=crawl_profile,
                js_render_mode=js_render_mode,
                excluded_paths=excluded_paths,
                max_pagination_depth=max_pagination_depth,
                crawl_depth=crawl_depth,
                credit_reference_id=credit_reference_id,
                competitors=competitors,
                audit_depth=audit_depth,
            )

    async def _enrich_findings_with_ai(
        self,
        *,
        findings: List[Any],
        model_router: Any,
        business_profile: Any,
        site_facts: Dict[str, Any],
        website_url: str,
        pages: Optional[List[Any]] = None,
        batch_size: Optional[int] = None,
        seo_intelligence: Optional[Dict[str, Any]] = None,
        brief: Optional[Dict[str, Any]] = None,
    ) -> int:
        """
        Gives every final finding (Stage-1 deterministic findings and ROOT_RC_* clusters included)
        a grounded, site-specific diagnosis and a fix that is checked against the crawled pages
        before it is shown. See app.orchestration.finding_ai.
        Preserves finding_id, severity, evidence_refs, affected_urls, and scores.
        """
        from app.orchestration.finding_ai import DIAGNOSE_BATCH_SIZE, enrich_findings

        return await enrich_findings(
            findings=findings,
            model_router=model_router,
            business_profile=business_profile,
            site_facts=site_facts,
            website_url=website_url,
            pages=pages,
            batch_size=batch_size or DIAGNOSE_BATCH_SIZE,
            seo_intelligence=seo_intelligence,
            brief=brief,
        )

    @staticmethod
    def _pack_allowance(tier_id: Optional[str], pages: Optional[int], key: str) -> Optional[int]:
        """An Enterprise page-pack allowance (None for other tiers)."""
        from app.domain.commercial.enterprise_packs import is_enterprise_tier, resolve_pack_allowances

        if not is_enterprise_tier(tier_id):
            return None
        value = resolve_pack_allowances(int(pages or 1)).get(key)
        return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None

    @staticmethod
    def _normalize_competitors(competitors: Optional[List[str]], website_url: str) -> List[str]:
        """Clean declared competitor domains: hostnames only, no duplicates, never the audited site itself."""
        own = urlparse(website_url if "://" in (website_url or "") else f"https://{website_url}").netloc.lower().replace("www.", "")
        seen: List[str] = []
        for raw in competitors or []:
            text = str(raw or "").strip().lower()
            if not text:
                continue
            host = urlparse(text if "://" in text else f"https://{text}").netloc.replace("www.", "")
            if host and "." in host and host != own and host not in seen:
                seen.append(host)
        return seen[:10]

    @staticmethod
    def _populate_evidence_graph(blackboard: CognitiveBlackboard, manifest: CrawlManifest, website_url: str) -> None:
        """Populate Evidence Graph 2.0 with site, pages, H1 DOM elements and all stored observations."""
        domain = manifest.domain
        site_node_id = f"site_{domain.replace('.', '_')}"
        blackboard.evidence_graph.add_node(
            node_id=site_node_id,
            node_type=GraphNodeType.WEBSITE,
            label=domain,
            url=website_url
        )
        for idx, p in enumerate(manifest.pages):
            page_node_id = f"page_{idx}"
            blackboard.evidence_graph.add_node(
                node_id=page_node_id,
                node_type=GraphNodeType.PAGE,
                label=p.title or p.url,
                url=p.url,
                properties={"word_count": p.word_count, "status_code": p.status_code}
            )
            blackboard.evidence_graph.add_edge(site_node_id, page_node_id, GraphEdgeType.CONTAINS)
            for h in (p.h1 or []):
                h_node_id = f"h1_{idx}_{uuid.uuid4().hex[:4]}"
                blackboard.evidence_graph.add_node(
                    node_id=h_node_id,
                    node_type=GraphNodeType.DOM_ELEMENT,
                    label=f"H1: {h}",
                    url=p.url,
                    selector="h1"
                )
                blackboard.evidence_graph.add_edge(page_node_id, h_node_id, GraphEdgeType.CONTAINS)
        # All deterministic observations, SHA-256 hashes, and DOM selectors
        blackboard.evidence_graph.populate_from_evidence_store(blackboard.evidence_store, manifest)

    @staticmethod
    def _record_deep_crawl_sample(manifest: Any, plan: Dict[str, Any]) -> None:
        """Note in the crawl summary which audited pages were chosen from the whole-site crawl, and why."""
        if not manifest or not plan or not plan.get("job_id"):
            return
        read = {str(getattr(p, "url", "") or "").rstrip("/") for p in (getattr(manifest, "pages", None) or [])}
        chosen = [s for s in plan.get("sample") or [] if str(s.get("url", "")).rstrip("/") in read]
        try:
            manifest.crawl_health["deep_crawl_sample"] = {
                "job_id": plan["job_id"], "crawled_at": plan.get("crawled_at"),
                "chosen": len(plan.get("sample") or []), "audited": len(chosen),
                "by_reason": {r: sum(1 for s in chosen if r in s.get("reasons", [])) for r in ("traffic", "changed", "defect", "sitemap")},
                "site_findings": len(plan.get("site_findings") or []),
                "pages": chosen[:50],
            }
        except Exception:  # noqa: BLE001
            pass

    @staticmethod
    async def _deep_crawl_plan(org_id: Any, website_url: str, max_pages: Any) -> Dict[str, Any]:
        """Pages to audit first and site-wide findings, from the latest whole-site deep crawl (empty if none)."""
        try:
            budget = max_pages if isinstance(max_pages, int) and max_pages > 0 else settings.get_max_crawl_pages(max_pages)
            from app.crawl.audit_sampling import plan_for_audit

            return await asyncio.to_thread(plan_for_audit, str(org_id or ""), website_url, int(budget))
        except Exception as exc:  # noqa: BLE001 - the audit runs without it
            logger.warning("Deep-crawl plan skipped: %s", exc)
            return {"urls": [], "sample": [], "site_findings": [], "job_id": None, "reason": str(exc)}

    async def _run_deterministic_analyzers(
        self,
        *,
        eval_pages: List[Any],
        manifest: Optional[CrawlManifest],
        blackboard: CognitiveBlackboard,
        domain: str,
        website_url: str,
    ) -> Dict[str, Any]:
        """Stage 1 ($0.00): Execute all 18 deterministic Python analyzers before AI specialists."""
        from app.cro.visual_ux_tester import visual_ux_tester
        from app.seo.analyzers.canonical_auditor import analyze_canonicals
        from app.seo.analyzers.http_status_auditor import analyze_http_statuses
        from app.seo.analyzers.heading_analyzer import HeadingAnalyzer, analyze_heading_hierarchy
        from app.seo.analyzers.media_asset_analyzer import MediaAssetAnalyzer, analyze_media_assets
        from app.seo.analyzers.link_depth import LinkDepthAnalyzer, analyze_link_depth_and_orphans
        from app.seo.analyzers.meta_rollup import analyze_meta_rollup
        from app.cro.form_analyzer import analyze_forms
        from app.cro import analyze_cro
        from app.crawl.analyzers.security_analyzer import analyze_security_headers
        from app.seo.analyzers.schema_validator import analyze_schema_rich_results
        from app.seo.analyzers.local_seo_analyzer import analyze_local_seo
        from app.seo.analyzers.international_seo_analyzer import analyze_international_seo
        from app.seo.analyzers.topical_authority_analyzer import analyze_topical_authority
        from app.seo.analyzers.ecommerce_seo import analyze_ecommerce_seo
        from app.seo.analyzers.serp_appearance import analyze_serp_appearance
        from app.cro.accessibility.wcag_auditor import DeepWcagAuditor
        from app.crawl.indexation.classifier import indexation_classifier
        from app.seo.competitive.benchmark import build_competitor_seo_parity_matrix
        from app.seo.analyzers.host_and_redirects import probe_host_and_redirects

        cro_finding = visual_ux_tester.generate_grounded_cro_finding(
            domain=domain,
            website_url=website_url,
            pages=eval_pages or getattr(blackboard, "pages", None),
        )
        canonical_audit_rep, can_findings = analyze_canonicals(eval_pages)
        broken_raw = manifest.crawl_health.get("broken_links") if manifest and manifest.crawl_health else []
        http_status_rep, http_findings = analyze_http_statuses(eval_pages, broken_links_raw=broken_raw)

        heading_hierarchy_rep = analyze_heading_hierarchy(eval_pages)
        heading_findings = HeadingAnalyzer.generate_findings(heading_hierarchy_rep)

        media_assets_rep = analyze_media_assets(eval_pages)
        media_findings = MediaAssetAnalyzer.generate_findings(media_assets_rep)

        # Orphan detection needs the URLs listed in the sitemap, not the sitemap file's own address.
        _inv = getattr(manifest, "crawl_inventory", None) if manifest else None
        _listed = (_inv.get("discovered_via_sitemap") if isinstance(_inv, dict)
                   else getattr(_inv, "discovered_via_sitemap", None))
        sitemap_urls_sample = [u for u in _listed if isinstance(u, str) and u.strip()] if isinstance(_listed, list) else []
        _full_crawl = str(getattr(manifest, "sampling_status", "") or "").upper() == "FULL_CRAWL" if manifest else False
        click_depth_rep, orphan_pages_rep, anchor_text_audit_rep = analyze_link_depth_and_orphans(
            eval_pages, sitemap_urls=sitemap_urls_sample, homepage_url=website_url, full_crawl=_full_crawl
        )
        link_findings = LinkDepthAnalyzer.generate_findings(click_depth_rep, orphan_pages_rep, anchor_text_audit_rep)

        meta_rollup_rep = analyze_meta_rollup(eval_pages)
        form_audit_rep = analyze_forms(eval_pages)
        cro_audit_rep, cro_findings = analyze_cro(
            eval_pages,
            raw_html_map=getattr(blackboard, "raw_html_map", None),
            business_profile=blackboard.business_profile,
        )
        schema_validation_rep = analyze_schema_rich_results(eval_pages)
        wcag_audit_rep, wcag_findings = DeepWcagAuditor.audit_pages(eval_pages)

        local_seo_rep, local_findings = analyze_local_seo(eval_pages, target_domain=domain)
        intl_seo_rep, intl_findings = analyze_international_seo(eval_pages, target_domain=domain)
        topical_auth_rep, topical_findings = analyze_topical_authority(eval_pages, target_domain=domain)
        ecom_seo_rep, ecom_findings = analyze_ecommerce_seo(eval_pages, target_domain=domain)
        try:
            from app.seo.analyzers.catalog_scale import analyze_catalog_scale

            catalog_scale_findings = analyze_catalog_scale(
                manifest,
                eval_pages,
                country=getattr(blackboard, "country", None) or (blackboard.blackboard_state or {}).get("country"),
            )
        except Exception as exc:
            logger.warning("Catalog scale findings skipped: %s", exc)
            catalog_scale_findings = []
        serp_app_rep, serp_findings = analyze_serp_appearance(eval_pages, target_domain=domain)

        indexation_rollup_rep, indexation_findings = indexation_classifier.audit(
            manifest=manifest,
            pages=eval_pages,
        )
        if manifest:
            manifest.indexation_rollup = indexation_rollup_rep

        declared = blackboard.blackboard_state.get("competitors") or list(
            getattr(blackboard.business_profile, "competitors", None) or []
        )
        competitor_seo_parity_rep = build_competitor_seo_parity_matrix(
            target_pages=eval_pages,
            target_domain=domain,
            competitors=declared or None,
            manifest=manifest,
        )

        first_page_headers = {}
        if eval_pages and getattr(eval_pages[0], "response_headers", None):
            first_page_headers = eval_pages[0].response_headers
        security_audit_rep = analyze_security_headers(
            url=website_url,
            response_headers=first_page_headers,
        )
        # SEO-02: replace the generic CSP with a report-only policy built from the origins the
        # crawled pages actually load; keep the generic one only when no inventory exists.
        try:
            from app.remediation.csp_policy import build_report_only_csp
            _csp = build_report_only_csp(eval_pages or [])
            if security_audit_rep is not None and _csp["site_specific"]:
                rh = dict(getattr(security_audit_rep, "recommended_headers", None) or {})
                rh.pop("Content-Security-Policy", None)
                rh[_csp["header"]] = _csp["value"]
                security_audit_rep.recommended_headers = rh
        except Exception as csp_err:
            logger.info("Site-specific CSP recommendation unavailable: %s", csp_err)

        try:
            host_and_redirects_rep = await probe_host_and_redirects(domain_or_url=website_url, canonical_target=website_url)
        except Exception:
            from app.domain.models import RedirectAuditReport
            host_and_redirects_rep = RedirectAuditReport(
                target_domain=domain,
                canonical_destination=website_url,
                summary="Host variant probe did not complete. www, apex, and protocol variants were not measured.",
            )

        # Emit structured findings from Stage-1 analyzers that previously returned report objects only
        # so ALL of them pass through Stage-1b _verify_deterministic_findings_with_ai().
        extra_det_findings: List[Finding] = []
        if meta_rollup_rep and (
            getattr(meta_rollup_rep, "missing_title_count", 0) > 0
            or getattr(meta_rollup_rep, "duplicate_title_count", 0) > 0
            or getattr(meta_rollup_rep, "missing_meta_description_count", 0) > 0
        ):
            extra_det_findings.append(Finding(
                finding_id="det_meta_rollup_001",
                title="Metadata Hygiene Defects Detected (Missing/Duplicate Titles or Meta Descriptions)",
                category=Category.ON_PAGE_SEO,
                severity=Severity.HIGH if getattr(meta_rollup_rep, "missing_title_count", 0) > 0 else Severity.MEDIUM,
                description=(
                    f"Meta rollup detected {getattr(meta_rollup_rep, 'missing_title_count', 0)} missing titles, "
                    f"{getattr(meta_rollup_rep, 'duplicate_title_count', 0)} duplicate titles, and "
                    f"{getattr(meta_rollup_rep, 'missing_meta_description_count', 0)} missing meta descriptions."
                ),
                recommendation="Author unique, intent-aligned title tags (50-60 chars) and meta descriptions (140-155 chars) for every indexable URL.",
                affected_urls=[website_url],
                confidence=0.9,
            ))
        if schema_validation_rep and (
            getattr(schema_validation_rep, "invalid_schema_count", 0) > 0
            or getattr(schema_validation_rep, "pages_without_schema", 0) > 0
        ):
            extra_det_findings.append(Finding(
                finding_id="det_schema_validation_001",
                title="Structured Data Coverage & Rich Result Validation Gaps",
                category=Category.STRUCTURED_DATA,
                severity=Severity.HIGH if getattr(schema_validation_rep, "invalid_schema_count", 0) > 0 else Severity.MEDIUM,
                description=(
                    f"Schema validation recorded {getattr(schema_validation_rep, 'invalid_schema_count', 0)} invalid JSON-LD blocks "
                    f"and {getattr(schema_validation_rep, 'pages_without_schema', 0)} pages lacking structured data."
                ),
                recommendation="Fix schema validation errors and deploy complete Organization, BreadcrumbList, and page-type JSON-LD markup.",
                affected_urls=[website_url],
                confidence=0.9,
            ))
        if security_audit_rep and getattr(security_audit_rep, "missing_headers", None):
            missing_hdrs = list(getattr(security_audit_rep, "missing_headers", None) or [])
            if missing_hdrs:
                extra_det_findings.append(Finding(
                    finding_id="det_security_headers_001",
                    title="HTTP Security Hardening Headers Missing",
                    category=Category.TECHNICAL_SEO,
                    severity=Severity.LOW,
                    description=f"Response headers for {website_url} are missing: {', '.join(str(h) for h in missing_hdrs[:8])}.",
                    recommendation="Configure HSTS, Content-Security-Policy, X-Content-Type-Options, and Referrer-Policy at the edge/CDN.",
                    affected_urls=[website_url],
                    confidence=0.95,
                ))
        if host_and_redirects_rep and getattr(host_and_redirects_rep, "proper_301_consolidation", True) is False:
            extra_det_findings.append(Finding(
                finding_id="det_host_redirects_001",
                title="Host / Protocol Redirect Consolidation Defect",
                category=Category.TECHNICAL_SEO,
                severity=Severity.HIGH,
                description=str(getattr(host_and_redirects_rep, "summary", None) or "Host variants (www/apex/HTTP) do not cleanly 301-consolidate to a single canonical host."),
                recommendation="Enforce single-hop 301 redirects from all non-canonical host and protocol variants to the canonical HTTPS origin.",
                affected_urls=[website_url],
                confidence=0.9,
            ))

        analyzer_finding_groups = [
            [cro_finding] if cro_finding is not None else [],
            extra_det_findings,
            can_findings,
            http_findings,
            heading_findings,
            media_findings,
            link_findings,
            cro_findings,
            wcag_findings,
            local_findings,
            intl_findings,
            topical_findings,
            ecom_findings,
            catalog_scale_findings,
            serp_findings,
            indexation_findings,
        ]
        store = blackboard.evidence_store if hasattr(blackboard, "evidence_store") else None
        all_stored = store.get_all() if store is not None else []
        deterministic_findings: List[Any] = []
        seen_ids: set = set()
        for group in analyzer_finding_groups:
            for f in (group or []):
                if not f or not getattr(f, "finding_id", None) or f.finding_id in seen_ids:
                    continue
                ev_refs = []
                for ev in (getattr(f, "evidence", []) or []):
                    ev_id = getattr(ev, "evidence_id", None) or (ev.get("evidence_id") if isinstance(ev, dict) else None)
                    stored = store.get(ev_id) if store is not None and ev_id else None
                    if _stored_evidence_is_linkable(stored):
                        ev_refs.append(str(ev_id))
                if not ev_refs and all_stored:
                    page_target = (getattr(f, "affected_urls", []) or [None])[0]
                    if page_target:
                        for existing in all_stored:
                            if _stored_evidence_is_linkable(existing) and existing.url and page_target in existing.url:
                                ev_refs.append(existing.id)
                                break
                # Leave evidence_refs empty when nothing stored has a real hash.
                f.evidence_refs = list(dict.fromkeys((f.evidence_refs or []) + ev_refs))
                deterministic_findings.append(f)
                seen_ids.add(f.finding_id)

        # Site-wide defects measured by the latest whole-site deep crawl (every page, not just the sample)
        # join the deterministic findings, so they reach the report, the priority plan and the fix queue.
        plan = blackboard.blackboard_state.get("deep_crawl_plan") or {}
        if plan.get("site_findings"):
            try:
                from app.crawl.audit_sampling import as_findings

                for f in as_findings(plan["site_findings"], plan.get("job_id") or ""):
                    if f.finding_id not in seen_ids:
                        deterministic_findings.append(f)
                        seen_ids.add(f.finding_id)
            except Exception as site_err:  # noqa: BLE001
                logger.warning("Deep-crawl site findings not added: %s", site_err)

        bundle = {
            "cro_finding": cro_finding,
            "canonical_audit_rep": canonical_audit_rep,
            "http_status_rep": http_status_rep,
            "heading_hierarchy_rep": heading_hierarchy_rep,
            "media_assets_rep": media_assets_rep,
            "click_depth_rep": click_depth_rep,
            "orphan_pages_rep": orphan_pages_rep,
            "anchor_text_audit_rep": anchor_text_audit_rep,
            "meta_rollup_rep": meta_rollup_rep,
            "form_audit_rep": form_audit_rep,
            "cro_audit_rep": cro_audit_rep,
            "schema_validation_rep": schema_validation_rep,
            "wcag_audit_rep": wcag_audit_rep,
            "local_seo_rep": local_seo_rep,
            "intl_seo_rep": intl_seo_rep,
            "topical_auth_rep": topical_auth_rep,
            "ecom_seo_rep": ecom_seo_rep,
            "serp_app_rep": serp_app_rep,
            "indexation_rollup_rep": indexation_rollup_rep,
            "competitor_seo_parity_rep": competitor_seo_parity_rep,
            "security_audit_rep": security_audit_rep,
            "host_and_redirects_rep": host_and_redirects_rep,
            "deterministic_findings": deterministic_findings,
        }
        blackboard.blackboard_state["deterministic_findings"] = deterministic_findings
        blackboard.blackboard_state["deterministic_reports"] = {
            k: v for k, v in bundle.items() if k != "deterministic_findings"
        }
        return bundle

    async def _verify_deterministic_findings_with_ai(
        self,
        *,
        model_router: ModelRouter,
        blackboard: CognitiveBlackboard,
    ) -> Dict[str, Any]:
        """Stage 1b: Frontier AI reviews deterministic Python findings against business context & page sections."""
        import json as _json
        from typing import Literal
        from pydantic import BaseModel, Field

        det_findings = list(blackboard.blackboard_state.get("deterministic_findings") or [])
        if not det_findings:
            ledger = {
                "deterministic_findings_total": 0,
                "deterministic_findings_ai_reviewed": 0,
                "confirmed_count": 0,
                "false_positive_count": 0,
                "downgraded_count": 0,
                "needs_context_count": 0,
                "ai_review_status": "completed",
            }
            blackboard.blackboard_state["coverage_ledger"] = ledger
            return ledger

        class _FindingVerificationItem(BaseModel):
            finding_id: str
            verdict: Literal["CONFIRMED", "FALSE_POSITIVE", "DOWNGRADED", "NEEDS_CONTEXT"]
            adjusted_severity: Optional[Literal["CRITICAL", "HIGH", "MEDIUM", "LOW", "INFO"]] = None
            business_impact_rationale: str = Field(..., min_length=5)
            root_cause_note: str = ""

        class _FindingVerificationBatch(BaseModel):
            verifications: List[_FindingVerificationItem] = Field(default_factory=list)

        bp = blackboard.business_profile
        biz_summary = (
            f"Business: {getattr(bp, 'business_name', None) or blackboard.website_url} | "
            f"Industry: {getattr(bp, 'industry', None) or 'Unknown'} | "
            f"Model: {getattr(bp, 'business_model', None) or 'Unknown'} | "
            f"ICP: {getattr(bp, 'target_audience', None) or 'Unknown'}"
        )
        page_index = {p.url: p for p in (blackboard.pages or []) if getattr(p, "url", None)}
        store = blackboard.evidence_store

        batch_size = 15
        batches = [det_findings[i : i + batch_size] for i in range(0, len(det_findings), batch_size)]
        sem = asyncio.Semaphore(3)
        verifications_map: Dict[str, Dict[str, Any]] = {}
        finding_by_id = {f.finding_id: f for f in det_findings}
        sev_order = {
            Severity.CRITICAL: 5,
            Severity.HIGH: 4,
            Severity.MEDIUM: 3,
            Severity.LOW: 2,
            Severity.INFO: 1,
        }
        sev_lookup = {s.value.upper(): s for s in Severity}
        calibration = {"canaries": 0, "caught": 0, "missed": 0}

        async def _review_batch(batch_idx: int, batch: List[Any]) -> int:
            async with sem:
                items_payload = []
                batch_ev = []
                seen_ev_ids = set()
                relevant_page_snippets = []
                seen_urls = set()

                for f in batch:
                    items_payload.append({
                        "finding_id": f.finding_id,
                        "category": f.category.value if hasattr(f.category, "value") else str(f.category),
                        "severity": f.severity.value if hasattr(f.severity, "value") else str(f.severity),
                        "title": (f.title or f.finding or "")[:240],
                        "description": (f.description or "")[:360],
                        "affected_urls": (f.affected_urls or [])[:5],
                        "recommendation": (f.recommendation or "")[:240],
                    })
                    for ref in (f.evidence_refs or [])[:3]:
                        if ref not in seen_ev_ids and store:
                            ev = store.get(ref)
                            if ev is not None:
                                batch_ev.append(ev)
                                seen_ev_ids.add(ref)
                    for u in (f.affected_urls or [])[:2]:
                        if u in page_index and u not in seen_urls:
                            seen_urls.add(u)
                            p = page_index[u]
                            sec_heads = [
                                getattr(s, "heading_text", None) or getattr(s, "heading", None)
                                for s in (getattr(p, "sections", None) or [])[:6]
                                if getattr(s, "heading_text", None) or getattr(s, "heading", None)
                            ]
                            relevant_page_snippets.append({
                                "url": u,
                                "title": p.title or "",
                                "status_code": p.status_code,
                                "word_count": p.word_count,
                                "sections": sec_heads,
                            })

                # Calibration canary: a planted finding the page context plainly contradicts (the page
                # has a title). A reviewer that confirms it is not discriminating, so the batch's
                # verdicts are discarded instead of being reported as AI-verified.
                canary_id = None
                canary_page = next((p for p in (blackboard.pages or [])
                                    if getattr(p, "url", None) and (getattr(p, "title", "") or "").strip()
                                    and int(getattr(p, "status_code", 0) or 0) == 200), None)
                if canary_page is not None:
                    import random as _random
                    import uuid as _uuid
                    canary_id = f"det_{_uuid.uuid4().hex[:8]}"
                    items_payload.insert(_random.randrange(len(items_payload) + 1), {
                        "finding_id": canary_id,
                        "category": "seo",
                        "severity": "high",
                        "title": "Page has no <title> element",
                        "description": "The page returns HTML without any <title> tag, so search engines show no title.",
                        "affected_urls": [canary_page.url],
                        "recommendation": "Add a unique <title> element to the page.",
                    })
                    if canary_page.url not in seen_urls:
                        seen_urls.add(canary_page.url)
                        relevant_page_snippets.insert(0, {
                            "url": canary_page.url,
                            "title": canary_page.title or "",
                            "status_code": canary_page.status_code,
                            "word_count": canary_page.word_count,
                            "sections": [],
                        })
                    calibration["canaries"] += 1

                task_contract = (
                    f"{biz_summary}\n\n"
                    f"AFFECTED PAGES CONTEXT:\n{_json.dumps(relevant_page_snippets[:10], indent=2)}\n\n"
                    f"DETERMINISTIC PYTHON FINDINGS (Batch {batch_idx + 1}/{len(batches)}):\n"
                    f"{_json.dumps(items_payload, indent=2)}\n\n"
                    "Evaluate EVERY finding_id above. Mark FALSE_POSITIVE only when the site's business model, page type, "
                    "or observed page structure proves the deterministic rule does not apply (e.g., ecommerce check on a pure "
                    "B2B SaaS page, or local address check on a global online-only tool). Mark DOWNGRADED if real but minor. "
                    "Explain the concrete business impact for every finding. Never invent metrics or URLs."
                )
                try:
                    res = await model_router.generate_structured(
                        capability="seo_verification",
                        agent_role="Principal SEO/CRO/GEO Verification Auditor",
                        task_contract=task_contract,
                        evidence_list=batch_ev[:25],
                        output_schema_desc=_json.dumps(_FindingVerificationBatch.model_json_schema(), indent=2),
                        site_facts=getattr(blackboard, "site_facts", None),
                        max_claims=len(items_payload),
                        allow_fallback=False,
                        model_tier="reasoning_model",
                    )
                except Exception as err:
                    logger.warning("Deterministic finding AI verification batch %d failed: %s", batch_idx + 1, err)
                    return 0

                if not isinstance(res, dict) or str(res.get("status") or "").lower() in ("unavailable", "budget_exceeded"):
                    return 0

                raw_items = res.get("verifications") or []
                if not isinstance(raw_items, list) or not raw_items:
                    return 0

                if canary_id is not None:
                    canary_verdict = next((str((ri.get("verdict") if isinstance(ri, dict) else getattr(ri, "verdict", "")) or "").upper()
                                           for ri in raw_items
                                           if (ri.get("finding_id") if isinstance(ri, dict) else getattr(ri, "finding_id", None)) == canary_id), None)
                    if canary_verdict == "FALSE_POSITIVE":
                        calibration["caught"] += 1
                    else:
                        calibration["missed"] += 1
                        logger.warning("AI review batch %d failed calibration (planted false finding judged %s); "
                                       "discarding its verdicts", batch_idx + 1, canary_verdict or "MISSING")
                        return 0

                reviewed_here = 0
                for raw_item in raw_items:
                    try:
                        item = (
                            raw_item
                            if isinstance(raw_item, _FindingVerificationItem)
                            else _FindingVerificationItem.model_validate(raw_item)
                        )
                    except Exception:
                        continue
                    target = finding_by_id.get(item.finding_id)
                    if target is None:
                        continue
                    reviewed_here += 1
                    verdict_dict = item.model_dump()
                    verifications_map[item.finding_id] = verdict_dict
                    target.adversarial_reviewed = True
                    note_prefix = f"[AI Review: {item.verdict}] {item.business_impact_rationale}"
                    target.verification_notes = (
                        f"{target.verification_notes}\n{note_prefix}".strip()
                        if target.verification_notes
                        else note_prefix
                    )
                    if not target.business_impact:
                        target.business_impact = item.business_impact_rationale
                    if not target.why_it_matters:
                        target.why_it_matters = item.business_impact_rationale
                    if item.root_cause_note and not target.reasoning:
                        target.reasoning = item.root_cause_note

                    if item.verdict == "FALSE_POSITIVE":
                        target.severity = Severity.INFO
                        target.confidence = min(float(target.confidence or 0.5), 0.35)
                        target.held_from_executive = True
                    elif item.verdict == "DOWNGRADED" and item.adjusted_severity:
                        adj = sev_lookup.get(item.adjusted_severity.upper())
                        if adj and sev_order.get(adj, 0) < sev_order.get(target.severity, 0):
                            target.severity = adj
                return reviewed_here

        counts = await asyncio.gather(*[_review_batch(i, b) for i, b in enumerate(batches)])
        reviewed_total = sum(counts)

        # Single targeted retry pass for deterministic findings omitted by Pass 1
        missed_det = [f for f in det_findings if f.finding_id not in verifications_map]
        if missed_det and reviewed_total > 0:
            retry_batches = [missed_det[i:i + batch_size] for i in range(0, len(missed_det), batch_size)]
            retry_counts = await asyncio.gather(*[_review_batch(len(batches) + i, b) for i, b in enumerate(retry_batches)])
            reviewed_total += sum(retry_counts)

        verdict_vals = [v.get("verdict") for v in verifications_map.values()]
        status = (
            "completed"
            if reviewed_total >= len(det_findings)
            else ("partial" if reviewed_total > 0 else "unavailable")
        )
        if calibration["missed"]:
            status = "uncalibrated" if reviewed_total == 0 else "partial"
        ledger = {
            "calibration": dict(calibration),
            "deterministic_findings_total": len(det_findings),
            "deterministic_findings_ai_reviewed": reviewed_total,
            "confirmed_count": verdict_vals.count("CONFIRMED"),
            "false_positive_count": verdict_vals.count("FALSE_POSITIVE"),
            "downgraded_count": verdict_vals.count("DOWNGRADED"),
            "needs_context_count": verdict_vals.count("NEEDS_CONTEXT"),
            "ai_review_status": status,
        }
        blackboard.blackboard_state["deterministic_verifications"] = verifications_map
        blackboard.blackboard_state["coverage_ledger"] = ledger
        return ledger

    async def _execute_analysis_pipeline_scoped(
        self,
        *,
        run: AnalysisRun,
        analysis_id: str,
        website_url: str,
        max_pages: Optional[int] = None,
        site_type: Optional[str] = None,
        declared_site_type_notes: Optional[str] = None,
        country: Optional[str] = None,
        language: Optional[str] = None,
        target_pillars: Optional[List[str]] = None,
        audit_tier: str = "premium",
        credits_charged: int = 0,
        crawl_profile: Optional[str] = None,
        js_render_mode: Optional[str] = None,
        excluded_paths: Optional[List[str]] = None,
        max_pagination_depth: Optional[int] = None,
        crawl_depth: Optional[int] = None,
        credit_reference_id: Optional[str] = None,
        competitors: Optional[List[str]] = None,
        audit_depth: Optional[str] = "light",
    ):
        from app.domain.commercial.tiers import get_tier_spec, normalize_tier_id
        tier_id = normalize_tier_id(audit_tier, default="premium")
        tier_spec = get_tier_spec(tier_id)
        tier_features = tier_spec.features
        crawl_completed = False


        if target_pillars is None and run and run.target_pillars:
            target_pillars = run.target_pillars

        effective_pillars: Optional[Set[str]] = (
            {p.strip().lower() for p in target_pillars if p and p.strip().lower() in PILLAR_TO_SECTION}
            if target_pillars
            else None
        )
        telemetry_tracker = TelemetryTracker()
        model_router = ModelRouter(telemetry_tracker=telemetry_tracker)
        if run:
            run.telemetry = telemetry_tracker.telemetry
        controller = get_pipeline_controller(analysis_id)
        # The step states may have been reset by the API process since this process last saw them.
        controller.reload_from_store()

        # Mark unselected pillar nodes as SKIPPED right away
        all_pillars = {"seo", "geo", "aeo", "cro"}
        if effective_pillars is not None and effective_pillars != all_pillars:
            skipped_pillars = all_pillars - effective_pillars
            for sp in skipped_pillars:
                sp_sec_id = PILLAR_TO_SECTION.get(sp)
                sp_sec = next((s for s in SECTIONS_REGISTRY if s.section_id == sp_sec_id), None)
                if sp_sec:
                    for nid in sp_sec.node_ids:
                        controller.mark_node_status(nid, GraphNodeStatus.SKIPPED)
                        controller.log_activity(nid, "info", f"{sp}.skipped", f"{sp.upper()} pillar skipped in selective execution")

        blackboard = self.blackboards.get(analysis_id)
        if blackboard is not None and blackboard.pages and controller.get_node_status("node_crawl") != GraphNodeStatus.COMPLETED:
            blackboard = None  # left from an earlier execution: this one crawls afresh
        if blackboard is None:
            blackboard = CognitiveBlackboard(run_id=analysis_id, website_url=website_url)
            self.blackboards[analysis_id] = blackboard
            self._trim_caches(keep=analysis_id)

        blackboard.user_declared_site_type = site_type
        blackboard.user_declared_site_type_notes = declared_site_type_notes
        if country:
            blackboard.blackboard_state["country"] = country
        # User-declared competitors feed the competitor specialists, the parity matrix and CRO comparisons.
        declared_competitors = self._normalize_competitors(competitors, website_url)
        competitor_cap = self._pack_allowance(tier_id, max_pages, "competitors")
        if competitor_cap is not None:
            declared_competitors = declared_competitors[:competitor_cap]
        if declared_competitors:
            blackboard.blackboard_state["competitors"] = declared_competitors
            if blackboard.business_profile is not None and not blackboard.business_profile.competitors:
                blackboard.business_profile.competitors = list(declared_competitors)
        team_orchestrator = TeamOrchestrator(model_router)

        crawl_limit = max_pages or settings.MAX_CRAWL_PAGES
        if run is not None:
            run.max_pages = int(crawl_limit)

        async def _check_pause() -> bool:
            if controller.is_pause_requested():
                if controller.is_stop_requested():
                    if run:
                        run.status = AnalysisStage.STOPPED
                        run.current_step = "Audit stopped by user"
                    await self._emit_event(analysis_id, "stopped", run.progress_percentage if run else 0, "Audit stopped by user")
                    return True
                if run:
                    run.status = AnalysisStage.PAUSED
                    run.current_step = "Audit paused by user"
                await self._emit_event(analysis_id, "paused", run.progress_percentage if run else 0, "Audit paused by user")
                return True
            return False

        try:
            if await _check_pause():
                return

            # 1. Mission Director Initialization
            controller.mark_node_status("node_mission_planning", GraphNodeStatus.RUNNING)
            _ws = _wspan(analysis_id, "node_mission_planning", "mission_director", {"target_url": website_url, "max_pages": crawl_limit, "audit_type": "standard_growth"})
            mission_state = self.mission_director.create_mission(
                target_url=website_url,
                org_id=run.org_id,
                workspace_id=run.workspace_id,
                audit_type="standard_growth",
                max_pages=crawl_limit,
            )
            _ws.done(summary="Mission created for audit type standard_growth", result=mission_state)

            # 2. Level 0: Ingestion & Multi-Page Crawl
            model_router.set_active_stage("crawl_and_ingest", "Crawl & Ingestion")
            run.status = AnalysisStage.INGESTING

            if controller.get_node_status("node_crawl") == GraphNodeStatus.COMPLETED and blackboard.pages:
                manifest = blackboard.crawl_manifest or CrawlManifest(
                    domain=urlparse(website_url).netloc.replace("www.", ""),
                    pages=blackboard.pages,
                    total_pages=len(blackboard.pages),
                )
                domain = manifest.domain
                page_ev = manifest.pages[0] if manifest.pages else None
                controller.log_activity("node_crawl", "info", "crawl.reused", f"Reusing {len(blackboard.pages)} persisted pages from checkpoint")
                await self._emit_event(analysis_id, "ingesting", 15, f"Loaded {len(blackboard.pages)} crawled pages from checkpoint for {website_url}")
            else:
                controller.mark_node_status("node_crawl", GraphNodeStatus.RUNNING)
                controller.log_activity("node_crawl", "running", "crawl.start", f"Multi-page crawler scanning {website_url} (up to {crawl_limit} pages)...")
                await self._emit_event(analysis_id, "ingesting", 10, f"Initializing multi-page crawler for {website_url}...")

                def on_crawl_progress(msg: str, progress_pct: int):
                    controller.log_activity("node_crawl", "info", "crawl.progress", msg)
                    self._emit_soon(analysis_id, "ingesting", progress_pct, msg)

                async def on_page_visual_captured(visual_manifest: Dict[str, Any]):
                    v_url = visual_manifest.get("url") or website_url
                    v_hash = visual_manifest.get("page_hash")
                    sec_list = visual_manifest.get("sections") or []
                    await self._emit_live_activity(
                        analysis_id,
                        event_type="page_visual_captured",
                        message=f"Captured visual layout and {len(sec_list)} sections for {v_url}",
                        stage="ingesting",
                        pillar="crawl",
                        agent_name="Visual Crawler",
                        page_url=v_url,
                        page_hash=v_hash,
                        payload={
                            "capture_id": visual_manifest.get("capture_id"),
                            "capture_status": visual_manifest.get("capture_status"),
                            "viewport_url": visual_manifest.get("viewport_url"),
                            "full_page_url": visual_manifest.get("full_page_url"),
                            "section_count": len(sec_list),
                            "sections": [
                                {
                                    "section_id": s.get("section_id"),
                                    "role": s.get("role"),
                                    "heading": s.get("heading"),
                                    "bbox": s.get("bbox"),
                                    "screenshot_url": s.get("screenshot_url"),
                                }
                                for s in sec_list[:16]
                            ],
                        },
                    )

                deep_plan = await self._deep_crawl_plan(run.org_id, website_url, crawl_limit)
                blackboard.blackboard_state["deep_crawl_plan"] = deep_plan
                _ws = _wspan(analysis_id, "node_crawl", "crawler", {"target_url": website_url, "max_pages": crawl_limit, "js_render_mode": js_render_mode, "crawl_depth": crawl_depth, "excluded_paths": excluded_paths})
                manifest = await self.crawler.crawl_site_and_analyze(
                    target_url=website_url,
                    evidence_store=blackboard.evidence_store,
                    max_pages=crawl_limit,
                    priority_urls=deep_plan.get("urls") or None,
                    progress_callback=on_crawl_progress,
                    profile=crawl_profile,
                    js_render_mode=js_render_mode,
                    crawl_depth=crawl_depth,
                    max_pagination_depth=max_pagination_depth,
                    excluded_path_regexes=excluded_paths,
                    run_id=analysis_id,
                    visual_callback=on_page_visual_captured,
                    site_type=site_type,
                    audit_tier=tier_id,
                    audit_depth=audit_depth,
                )
                _ws.done(summary=f"{len(manifest.pages)} pages crawled", result={"total_pages": len(manifest.pages), "urls": [p.url for p in manifest.pages[:25]], "crawl_health": getattr(manifest, "crawl_health", None)})
                self._record_deep_crawl_sample(manifest, deep_plan)
                blackboard.pages = manifest.pages
                blackboard.crawl_manifest = manifest
                if not manifest.pages:
                    controller.mark_node_status("node_crawl", GraphNodeStatus.FAILED, error_message="No pages crawled")
                    raise RuntimeError(f"No pages could be crawled from {website_url}. Please ensure the URL is valid, accessible, and public.")
                page_ev = manifest.pages[0]
                domain = manifest.domain
                controller.mark_node_status("node_crawl", GraphNodeStatus.COMPLETED, evidence_count=len(manifest.pages), output_summary=f"{len(manifest.pages)} pages")
                controller.log_activity("node_crawl", "success", "crawl.success", f"Crawled {len(manifest.pages)} pages from {website_url}")

            # Apply dynamic page-tiered Frontier AI budget scoped to the selected 5-tier depth
            crawl_completed = True
            from dataclasses import asdict as _asdict
            budget_plan = model_router.apply_page_budget(
                len(manifest.pages),
                depth_mode=tier_features.ai_depth_mode,
                tier_id=tier_id,
            )
            blackboard.blackboard_state["budget_plan"] = _asdict(budget_plan)
            blackboard.blackboard_state["audit_tier"] = tier_id
            blackboard.blackboard_state["tier_features"] = _asdict(tier_features)
            logger.info(
                "Applied %s-tier AI limits for %d page(s): %d planned calls, stops at %d, mode=%s",
                tier_id,
                budget_plan.pages_count,
                budget_plan.max_model_calls,
                budget_plan.call_limit,
                budget_plan.depth_mode,
            )

            if await _check_pause():
                return

            controller.mark_node_status("node_dom_extraction", GraphNodeStatus.RUNNING)
            controller.log_activity("node_dom_extraction", "running", "dom.populate", f"Extracting DOM AST & headings for {domain}...")

            _ws = _wspan(analysis_id, "node_dom_extraction", "evidence_graph", {"pages": len(manifest.pages)})
            self._populate_evidence_graph(blackboard, manifest, website_url)
            _ws.done(summary=f"{blackboard.evidence_store.count()} observations, {len(blackboard.evidence_graph.nodes)} graph nodes")
            model_router.set_active_stage("deterministic_analysis", "Deterministic Analysis & External Evidence")

            controller.mark_node_status("node_dom_extraction", GraphNodeStatus.COMPLETED, evidence_count=blackboard.evidence_store.count(), output_summary=f"{blackboard.evidence_store.count()} observations")
            controller.log_activity("node_dom_extraction", "success", "dom.complete", f"Extracted {blackboard.evidence_store.count()} observations into Evidence Graph 2.0")

            await self._emit_event(
                analysis_id,
                "deterministic_analysis",
                25,
                f"Crawled {len(manifest.pages)} pages across {domain}. Extracted {blackboard.evidence_store.count()} observations into Evidence Graph 2.0.",
                {
                    "evidence_count": blackboard.evidence_store.count(),
                    "pages_crawled": len(manifest.pages),
                    "graph_nodes": len(blackboard.evidence_graph.nodes)
                }
            )

            # Durable Checkpoint 1: Crawl & DOM observations complete
            try:
                self.repository.persist_crawl_pages(analysis_id, manifest.pages)
                self.repository.persist_evidence_items(analysis_id, blackboard.evidence_store.get_all())
                self.repository.save_checkpoint(StageCheckpoint(
                    analysis_id=analysis_id,
                    stage=AnalysisStage.INGESTING,
                    step_number=1,
                    status="COMPLETED",
                    crawled_count=len(manifest.pages),
                    evidence_count=blackboard.evidence_store.count(),
                    state_payload={"domain": domain, "pages_crawled": len(manifest.pages)}
                ))
            except Exception as pe:
                logger.warning(f"Persistence error after crawl: {pe}")

            if await _check_pause():
                return

            # Extract Wave-0 deterministic site facts ($0 inference)
            blackboard.site_facts = extract_site_facts(manifest, blackboard.evidence_store)

            # Layer 1 — Record Machine Observations into EvidenceStore
            for p in manifest.pages:
                if p.title:
                    blackboard.evidence_store.add_observation("title", p.title, source="html", url=p.url, selector="title")
                if p.h1:
                    blackboard.evidence_store.add_observation("h1", p.h1, source="dom", url=p.url, selector="h1")
                if p.h2:
                    blackboard.evidence_store.add_observation("h2", p.h2, source="dom", url=p.url, selector="h2")
                if p.meta_description:
                    blackboard.evidence_store.add_observation("meta_description", p.meta_description, source="html", url=p.url, selector='meta[name="description"]')
                if p.status_code:
                    blackboard.evidence_store.add_observation("status_code", p.status_code, source="http_header", url=p.url)
                if p.ttfb_ms:
                    blackboard.evidence_store.add_observation("ttfb_ms", p.ttfb_ms, source="http_header", url=p.url)
                if p.schema_types:
                    blackboard.evidence_store.add_observation("schema_types", p.schema_types, source="html", url=p.url, selector='script[type="application/ld+json"]')
                if p.ctas:
                    blackboard.evidence_store.add_observation("cta_texts", p.ctas, source="dom", url=p.url)

            if blackboard.site_facts:
                sf = blackboard.site_facts
                if sf.get("sameas_urls"):
                    blackboard.evidence_store.add_observation("sameas_urls", sf.get("sameas_urls"), source="schema", url=website_url)
                if sf.get("visible_pricing_text"):
                    blackboard.evidence_store.add_observation("visible_pricing_text", sf.get("visible_pricing_text"), source="html", url=website_url)
                if sf.get("faq_questions"):
                    blackboard.evidence_store.add_observation("faq_questions", sf.get("faq_questions"), source="html", url=website_url)
                if sf.get("nav_labels"):
                    blackboard.evidence_store.add_observation("nav_labels", sf.get("nav_labels"), source="dom", url=website_url)
                blackboard.evidence_store.add_observation("pricing_signals", sf.get("pricing_signals_present", False), source="html", url=website_url)

            # Phase 2: Operationalize External Evidence Plane (ext_NNN)
            from app.domain.evidence.enrichment import ExternalEvidenceEnricher
            enricher = ExternalEvidenceEnricher()
            controller.mark_node_status("node_dns_ssl_headers", GraphNodeStatus.RUNNING)
            controller.log_activity("node_dns_ssl_headers", "running", "external.enrich", f"Enriching external evidence plane (DNS, SSL/TLS, Security Headers, CruX) for {domain}...")

            await self._emit_event(
                analysis_id,
                "deterministic_analysis",
                32,
                f"Enriching external evidence plane (DNS, SSL/TLS, Security Headers, CruX, Registries)...",
                {"domain": domain}
            )
            ext_items = []
            try:
                _ws = _wspan(analysis_id, "node_dns_ssl_headers", "external_evidence", {"domain": domain})
                ext_items = await enricher.enrich_domain(domain, blackboard.evidence_store)
                _ws.done(summary=f"{len(ext_items)} external evidence items", result=ext_items)
                logger.info(f"External evidence enrichment yielded {len(ext_items)} items for {domain}")
                # Durable Checkpoint 2: External Evidence Plane complete
                self.repository.persist_evidence_items(analysis_id, blackboard.evidence_store.get_all())
                self.repository.save_checkpoint(StageCheckpoint(
                    analysis_id=analysis_id,
                    stage=AnalysisStage.DETERMINISTIC_ANALYSIS,
                    step_number=2,
                    status="COMPLETED",
                    evidence_count=blackboard.evidence_store.count(),
                    state_payload={"external_evidence_count": len(ext_items)}
                ))
                controller.mark_node_status("node_dns_ssl_headers", GraphNodeStatus.COMPLETED, evidence_count=len(ext_items), output_summary=f"{len(ext_items)} external items")
                controller.log_activity("node_dns_ssl_headers", "success", "external.complete", f"Enriched {len(ext_items)} external evidence items")
            except Exception as enrich_err:
                logger.warning(f"External evidence enrichment encountered error: {enrich_err}")
                _ws.fail(enrich_err)
                controller.mark_node_status("node_dns_ssl_headers", GraphNodeStatus.FAILED, error_message=str(enrich_err))
                controller.log_activity("node_dns_ssl_headers", "warning", "external.warning", f"External enrichment note: {enrich_err}")

            # ── Progressive Reporting: Phase 1 — Business Ingestion ─────────────
            try:
                # 1.1 SSRF Security
                p1_1 = SubPhaseReportBuilder.build_p1_1_ssrf(
                    run_id=analysis_id,
                    website_url=website_url,
                    resolved_ip=None,
                    is_safe=True,
                    redirect_chain=[website_url],
                )
                await self._record_progressive_subphase(p1_1, "ssrf_security")

                # 1.2 Crawler Execution
                status_dist: Dict[str, int] = {}
                for pg in manifest.pages:
                    code_str = str(pg.status_code)
                    status_dist[code_str] = status_dist.get(code_str, 0) + 1
                p1_2 = SubPhaseReportBuilder.build_p1_2_crawler(
                    run_id=analysis_id,
                    website_url=website_url,
                    pages_crawled=len(manifest.pages),
                    manifest_data={"status_codes": status_dist, "urls": [pg.url for pg in manifest.pages]},
                )
                await self._record_progressive_subphase(p1_2, "crawler_execution")

                # 1.3 DOM Evidence
                h1_total = sum(len(pg.h1) for pg in manifest.pages)
                h2_total = sum(len(pg.h2) for pg in manifest.pages)
                p1_3 = SubPhaseReportBuilder.build_p1_3_dom_evidence(
                    run_id=analysis_id,
                    website_url=website_url,
                    dom_metrics={
                        "pages_count": len(manifest.pages),
                        "h1_count": h1_total,
                        "h2_count": h2_total,
                        "observations_count": blackboard.evidence_store.count(),
                    },
                )
                await self._record_progressive_subphase(p1_3, "dom_evidence")

                # 1.4 Snapshot Integrity
                cas_hashes = [pg.content_hash for pg in manifest.pages if getattr(pg, "content_hash", None)]
                p1_4 = SubPhaseReportBuilder.build_p1_4_snapshot_integrity(
                    run_id=analysis_id,
                    snapshot_count=len(manifest.pages),
                    cas_hashes=cas_hashes,
                )
                await self._record_progressive_subphase(p1_4, "snapshot_integrity")

                # 1.5 External Telemetry
                resp_hdrs = getattr(manifest.pages[0], "response_headers", {}) if manifest.pages else {}
                p1_5 = SubPhaseReportBuilder.build_p1_5_telemetry(
                    run_id=analysis_id,
                    website_url=website_url,
                    telemetry_data={"external_evidence_count": len(ext_items), "security_headers": resp_hdrs},
                )
                await self._record_progressive_subphase(p1_5, "external_telemetry")

                # 1.6 Deterministic Site Facts
                p1_6 = SubPhaseReportBuilder.build_p1_6_site_facts(
                    run_id=analysis_id,
                    site_facts=blackboard.site_facts or {},
                )
                await self._record_progressive_subphase(p1_6, "deterministic_site_facts")

                # Phase 1 Consolidated
                await self._consolidate_progressive_phase(analysis_id, "phase_01_ingestion", "phase_01_consolidated")
            except Exception as rep1_err:
                logger.warning(f"Progressive reporting error for Phase 1: {rep1_err}", exc_info=True)

            if await _check_pause():
                return

            # 3. Dynamic Capability Scheduling
            model_router.set_active_stage("planning", "Capability Scheduling & Hypotheses")
            model_router.set_active_sub_stage("capability_scheduling", "Dynamic Capability Scheduling & Wave Planning")
            run.status = AnalysisStage.PLANNING
            mission_caps = self.mission_director.select_capabilities_for_mission(mission_state)

            # 4. Formulate Pre-Reasoning Hypotheses
            _ws = _wspan(analysis_id, "node_mission_planning", "hypothesis_seed", {"domain": domain, "pages": len(manifest.pages), "capabilities": mission_caps})
            initial_hypotheses = self.hypothesis_engine.generate_initial_hypotheses(domain, manifest.pages)
            _ws.done(summary=f"{len(initial_hypotheses or [])} hypotheses pre-registered", result=initial_hypotheses)
            controller.mark_node_status("node_mission_planning", GraphNodeStatus.COMPLETED, output_summary=f"{len(initial_hypotheses or [])} hypotheses")
            mission_state.hypotheses = initial_hypotheses

            # 5. Execute Level 0 Deterministic Technical Foundation ($0 inference)
            controller.mark_node_status("node_schema_ld_json", GraphNodeStatus.RUNNING)
            controller.log_activity("node_schema_ld_json", "running", "schema.wave", "Executing Deterministic Technical, DOM & Schema Capabilities ($0 inference)...")
            await self._emit_event(analysis_id, "deterministic_analysis", 38, "Executing Deterministic Technical, DOM & Schema Capabilities ($0 inference)...")
            _ws = _wspan(analysis_id, "node_schema_ld_json", "capability_wave", {"capabilities": mission_caps.get("tier_1_deterministic"), "pages": len(manifest.pages)})
            await team_orchestrator.execute_capability_wave(mission_caps["tier_1_deterministic"], manifest, blackboard)
            _ws.done(summary=f"{len(mission_caps.get('tier_1_deterministic') or [])} code-only capabilities executed")
            controller.mark_node_status("node_schema_ld_json", GraphNodeStatus.COMPLETED)
            controller.log_activity("node_schema_ld_json", "success", "schema.complete", "Deterministic technical & schema capabilities completed ($0 inference)")

            # Stage 1: Execute all 18 deterministic Python analyzers ($0.00) BEFORE Business Understanding & Specialist DAG
            _ws = _wspan(analysis_id, "node_schema_ld_json", "deterministic_analyzers", {"pages": len(manifest.pages) if manifest else 0})
            eval_pages = (manifest.pages if manifest else None) or blackboard.pages or []
            det_bundle = await self._run_deterministic_analyzers(
                eval_pages=eval_pages,
                manifest=manifest,
                blackboard=blackboard,
                domain=domain,
                website_url=website_url,
            )
            controller.log_activity(
                "node_schema_ld_json",
                "success",
                "deterministic.analyzers.complete",
                f"Stage-1 deterministic analyzers completed ({len(det_bundle['deterministic_findings'])} raw findings ready for AI review)",
            )
            _ws.done(summary=f"{len(det_bundle['deterministic_findings'])} raw findings", result=[getattr(f, "title", None) or str(f) for f in det_bundle["deterministic_findings"][:20]])

            if await _check_pause():
                return

            # 6. Business identity (declared vs detected) before the 50-agent DAG
            controller.mark_node_status("node_entity_resolution", GraphNodeStatus.RUNNING)
            controller.log_activity("node_entity_resolution", "running", "entity.resolve", f"Resolving canonical entity for {domain}...")

            from app.seo.business.entity_resolver import UniversalEntityResolver
            _ws = _wspan(analysis_id, "node_entity_resolution", "entity_resolver", {"website_url": website_url, "pages": len(manifest.pages)})
            blackboard.resolved_entity = UniversalEntityResolver.resolve_from_evidence(
                website_url=website_url,
                pages=manifest.pages,
                profile=blackboard.business_profile
            )
            blackboard.business_profile.business_name = blackboard.resolved_entity.name
            if blackboard.resolved_entity.category and not blackboard.business_profile.industry:
                blackboard.business_profile.industry = blackboard.resolved_entity.category

            if blackboard.resolved_entity and blackboard.resolved_entity.name:
                blackboard.evidence_store.add_observation("business_name", blackboard.resolved_entity.name, source="html", url=website_url)

            _ws.done(summary=f"Canonical entity: {getattr(blackboard.resolved_entity, 'name', None) or 'unresolved'}", result=blackboard.resolved_entity)
            controller.mark_node_status("node_entity_resolution", GraphNodeStatus.COMPLETED, output_summary=blackboard.resolved_entity.name if blackboard.resolved_entity else None)
            controller.log_activity("node_entity_resolution", "success", "entity.complete", f"Canonical entity resolved: {blackboard.resolved_entity.name if blackboard.resolved_entity else domain}")

            if await _check_pause():
                return

            controller.mark_node_status("node_icp_offer_profile", GraphNodeStatus.RUNNING)
            controller.log_activity("node_icp_offer_profile", "running", "icp.resolve", "Extracting business identity, ICP, and value proposition...")

            model_router.set_active_stage("business_understanding", "Business Identity Resolution")
            model_router.set_active_sub_stage("brand_identity_extraction", "Brand Identity, ICP & Value Prop Resolution")
            run.status = AnalysisStage.SPECIALIST_EXECUTION
            await self._emit_event(
                analysis_id,
                "specialist_execution",
                42,
                "Resolving business identity from crawled evidence...",
            )
            biz_understanding = BusinessUnderstandingOrchestrator(model_router)
            _ws = _wspan(analysis_id, "node_icp_offer_profile", "business_understanding", {"declared_site_type": getattr(blackboard, "user_declared_site_type", None), "pages": len(blackboard.pages or [])})
            semantic_rep = await biz_understanding.execute_business_understanding(blackboard)
            _ws.done(summary=f"Industry: {getattr(blackboard.business_profile, 'industry', None) or 'unknown'}; {len(blackboard.identity_contradictions or [])} identity contradiction(s)", result=blackboard.business_profile)
            controller.mark_node_status("node_icp_offer_profile", GraphNodeStatus.COMPLETED)
            controller.log_activity("node_icp_offer_profile", "success", "icp.complete", "Extracted buyer ICP and core value proposition")

            if blackboard.identity_contradictions:
                contra = blackboard.identity_contradictions[0]
                await self._emit_event(
                    analysis_id,
                    "specialist_execution",
                    44,
                    f"Business Identity Conflict Detected: {contra.reason}",
                    {
                        "declared": contra.declared_type,
                        "detected": contra.detected_type,
                        "confidence": contra.confidence,
                        "contradiction_id": contra.id
                    }
                )

            # ── Progressive Reporting: Phase 2 — Business Understanding ─────────
            try:
                # 2.1 Entity Resolution
                ent_name = blackboard.resolved_entity.name if blackboard.resolved_entity else domain
                ent_ind = blackboard.resolved_entity.category if blackboard.resolved_entity else None
                p2_1 = SubPhaseReportBuilder.build_p2_1_entity_resolution(
                    run_id=analysis_id,
                    entity_data={"canonical_name": ent_name, "industry": ent_ind, "official_domain": domain},
                )
                await self._record_progressive_subphase(p2_1, "entity_resolution")

                # 2.2 ICP Intelligence
                target_aud = getattr(blackboard.business_profile, "target_audience", None) or "Business Decision Makers"
                p2_2 = SubPhaseReportBuilder.build_p2_2_icp_intelligence(
                    run_id=analysis_id,
                    icp_data={"target_audience": target_aud, "industry": ent_ind},
                )
                await self._record_progressive_subphase(p2_2, "icp_intelligence")

                # 2.3 Search Intent
                page_intents = [{"url": pg.url, "title": pg.title} for pg in manifest.pages[:10]]
                p2_3 = SubPhaseReportBuilder.build_p2_3_search_intent(
                    run_id=analysis_id,
                    intent_data={"page_intents": page_intents},
                )
                await self._record_progressive_subphase(p2_3, "search_intent")

                # 2.4 Identity Arbitration
                contra_list = [c.reason for c in (blackboard.identity_contradictions or [])]
                sealed_prof = (
                    blackboard.business_profile.model_dump(mode="json")
                    if hasattr(blackboard.business_profile, "model_dump")
                    else {"name": ent_name, "industry": ent_ind}
                )
                p2_4 = SubPhaseReportBuilder.build_p2_4_identity_arbitration(
                    run_id=analysis_id,
                    arbitration_data={"conflicts": contra_list, "sealed_profile": sealed_prof},
                )
                await self._record_progressive_subphase(p2_4, "identity_arbitration")

                # Phase 2 Consolidated
                await self._consolidate_progressive_phase(analysis_id, "phase_02_business", "phase_02_consolidated")
            except Exception as rep2_err:
                logger.warning(f"Progressive reporting error for Phase 2: {rep2_err}", exc_info=True)

            # Stage 1b: Frontier AI verification of Stage-1 deterministic Python findings against Business Context
            if tier_features.enable_ai_verifier:
                try:
                    model_router.set_active_stage("deterministic_verification", "Frontier AI Finding Verification")
                    model_router.set_active_sub_stage("finding_verification", "AI Review of Deterministic Findings")
                    ver_ledger = await self._verify_deterministic_findings_with_ai(
                        model_router=model_router,
                        blackboard=blackboard,
                    )
                    controller.log_activity(
                        "node_specialist_wave_1",
                        "info",
                        "deterministic.ai_verified",
                        (
                            f"AI reviewed {ver_ledger.get('deterministic_findings_ai_reviewed', 0)}/"
                            f"{ver_ledger.get('deterministic_findings_total', 0)} deterministic findings "
                            f"({ver_ledger.get('confirmed_count', 0)} confirmed, "
                            f"{ver_ledger.get('false_positive_count', 0)} false positives, "
                            f"{ver_ledger.get('downgraded_count', 0)} downgraded)."
                        ),
                    )
                except Exception as ver_err:
                    logger.warning("Stage 1b deterministic finding AI verification note: %s", ver_err)
            else:
                controller.log_activity(
                    "node_specialist_wave_1",
                    "info",
                    "deterministic.ai_verifier_locked",
                    f"Stage 1b AI finding verification skipped (locked by tier '{tier_id}').",
                )

            if await _check_pause():
                return

            # Search Console and SERP rows, when a provider already measured them and tier unlocks GA4/GSC.
            if tier_features.enable_ga4_gsc:
                try:
                    from app.seo.search_demand import attach_search_demand
                    demand = attach_search_demand(blackboard, domain, org_id=run.org_id)
                    controller.log_activity(
                        "node_specialist_wave_1",
                        "info",
                        "search_demand",
                        demand.get("note") or "Search demand was not measured.",
                    )
                except Exception as exc:
                    logger.info("Search demand was not attached: %s", exc)
            else:
                blackboard.blackboard_state["search_demand_status"] = "LOCKED_BY_TIER"
                controller.log_activity(
                    "node_specialist_wave_1",
                    "info",
                    "search_demand.locked",
                    f"GA4/GSC connector enrichment locked by tier '{tier_id}'.",
                )

            # 7. Full specialist DAG (dependency waves, no canned fallbacks)
            agent_pool = AgentPool(model_router)
            model_router.set_active_stage("specialist_execution", f"{len(agent_pool)}-Agent Specialist DAG")
            model_router.set_active_sub_stage("specialist_agents_dag", f"{len(agent_pool)}-Agent Multi-Disciplinary Analysis Waves")

            active_pillars_set = effective_pillars if effective_pillars is not None else all_pillars
            # Mark active pillar nodes as RUNNING
            for ap in active_pillars_set:
                ap_sec_id = PILLAR_TO_SECTION.get(ap)
                ap_sec = next((s for s in SECTIONS_REGISTRY if s.section_id == ap_sec_id), None)
                if ap_sec:
                    for nid in ap_sec.node_ids:
                        if nid in NODE_AGENT_MAP:
                            controller.mark_node_status(nid, GraphNodeStatus.RUNNING)

            for w_node in ["node_specialist_wave_1", "node_specialist_wave_2", "node_specialist_wave_3", "node_specialist_wave_4"]:
                controller.mark_node_status(w_node, GraphNodeStatus.RUNNING)

            controller.log_activity("node_specialist_wave_1", "running", "specialists.start", f"Deploying specialist agents across active pillars ({', '.join(sorted(active_pillars_set)).upper()})...")

            await self._emit_event(
                analysis_id,
                "specialist_execution",
                46,
                f"Deploying specialist agents across active pillars ({', '.join(sorted(active_pillars_set)).upper()})...",
                {"agents": len(agent_pool), "waves": len(agent_pool.waves), "active_pillars": list(active_pillars_set)},
            )

            def _map_agent_to_node(aid: Optional[str]) -> Optional[str]:
                if not aid:
                    return None
                aid_low = aid.lower()
                if "seo.crawl" in aid_low or "seo.indexability" in aid_low or "seo.drift" in aid_low:
                    return "node_seo_crawl_indexing"
                if "seo.security" in aid_low or "seo.performance" in aid_low or "seo.assets" in aid_low:
                    return "node_seo_technical_health"
                if "seo.html" in aid_low or "seo.internal_links" in aid_low or "seo.cluster" in aid_low or "seo.sxo" in aid_low or aid_low.startswith("content."):
                    return "node_seo_onpage_content"
                if aid_low.startswith("schema.") or "seo.ecommerce" in aid_low:
                    return "node_seo_schema_ast"
                if "geo.brand_identity" in aid_low or "geo.wikidata" in aid_low or "geo.entity" in aid_low:
                    return "node_geo_entity_grounding"
                if "geo.local" in aid_low or "geo.citations" in aid_low or "geo.extractability" in aid_low or "maps_intelligence" in aid_low:
                    return "node_geo_local_signals"
                if "geo.llms_txt" in aid_low or "geo.synthesis" in aid_low or "agentic_readiness" in aid_low:
                    return "node_geo_llm_footprint"
                if "ai_search.citability" in aid_low:
                    return "node_aeo_citability_matrix"
                if "ai_search.query_coverage" in aid_low or "ai_search.faq" in aid_low or "ai_search.competitor" in aid_low:
                    return "node_aeo_qa_readiness"
                if "cro.three_second_hook" in aid_low or "cro.conversion" in aid_low or aid_low.startswith("ux."):
                    return "node_cro_cta_visibility"
                if "cro.pricing_psychology" in aid_low or aid_low.startswith("business."):
                    return "node_cro_value_clarity"
                if "cro.form_friction" in aid_low or "cro.social_proof" in aid_low or aid_low.startswith("trust."):
                    return "node_cro_trust_and_forms"
                return None

            async def _agent_progress(stage: str, progress: int, message: str, data: Dict[str, Any]):
                if run and telemetry_tracker:
                    run.telemetry = telemetry_tracker.telemetry
                aid = data.get("agent_id")
                wave = data.get("wave", 1)
                w_node = f"node_specialist_wave_{min(max(wave, 1), 4)}"
                controller.log_activity(w_node, "info", f"specialist.{aid or 'agent'}", message, details=data)
                sub_node = _map_agent_to_node(aid)
                if sub_node:
                    controller.log_activity(sub_node, "info", f"specialist.{aid or 'agent'}", message, details=data)
                await self._emit_event(analysis_id, stage, progress, message, data)

            _copy_active = effective_pillars is None or "seo" in effective_pillars
            controller.mark_node_status("node_copywriting_fleet", GraphNodeStatus.RUNNING if _copy_active else GraphNodeStatus.SKIPPED)
            t_pool_start = time.perf_counter()
            from app.orchestration.agent_pool import LIVE_DATA_AGENTS

            # Pass 1: every specialist except the live-data GEO/AEO ones, which run after the
            # live AI-visibility stage (see "Pass 2" below) because their data does not exist yet.
            pool_summary = await agent_pool.execute_all(
                blackboard,
                progress_cb=_agent_progress,
                base_progress=46,
                end_progress=78,
                active_pillars=effective_pillars,
                audit_tier=tier_id,
                exclude=LIVE_DATA_AGENTS,
            )
            pool_elapsed_ms = max(50, int((time.perf_counter() - t_pool_start) * 1000))
            if _copy_active:
                _copy_done = sum(1 for a in NODE_AGENT_MAP["node_copywriting_fleet"] if ((pool_summary or {}).get("results") or {}).get(a, {}).get("status") in ("completed", "partial"))
                controller.mark_node_status("node_copywriting_fleet", GraphNodeStatus.COMPLETED, output_summary=f"{_copy_done} of {len(NODE_AGENT_MAP['node_copywriting_fleet'])} copywriters ran")
            pillar_dur_ms = max(10, int(pool_elapsed_ms / 4))

            for w_node in ["node_specialist_wave_1", "node_specialist_wave_2", "node_specialist_wave_3", "node_specialist_wave_4"]:
                controller.mark_node_status(w_node, GraphNodeStatus.COMPLETED, claims_count=len(blackboard.claim_registry.get_all()))

            for ap in active_pillars_set:
                ap_sec_id = PILLAR_TO_SECTION.get(ap)
                ap_sec = next((s for s in SECTIONS_REGISTRY if s.section_id == ap_sec_id), None)
                if ap_sec:
                    for nid in ap_sec.node_ids:
                        if nid in NODE_AGENT_MAP:
                            controller.mark_node_status(nid, GraphNodeStatus.COMPLETED, claims_count=len(blackboard.claim_registry.get_all()))

            controller.log_activity(
                "node_specialist_wave_4",
                "success",
                "specialists.complete",
                f"{pool_summary['agents_ran']} of {len(agent_pool)} specialists finished ({len(LIVE_DATA_AGENTS)} live-data GEO/AEO specialists run after the live AI-visibility stage): {pool_summary['completed']} completed, {pool_summary.get('not_applicable', 0)} not applicable, {pool_summary.get('skipped', 0)} skipped, {pool_summary['unavailable'] + pool_summary.get('unmeasured', 0)} unavailable, {pool_summary['errors']} errors."
            )

            await self._emit_event(
                analysis_id,
                "specialist_execution",
                78,
                (
                    f"{pool_summary['agents_ran']} of {len(agent_pool)} specialists finished (live-data GEO/AEO specialists follow later): {pool_summary['completed']} completed, {pool_summary.get('not_applicable', 0)} not applicable, "
                    f"{pool_summary.get('skipped', 0)} skipped, "
                    f"{pool_summary['unavailable']} unavailable (no invented fill), "
                    f"{pool_summary['errors']} errors."
                ),
                pool_summary,
            )

            # Durable Checkpoint 3: Specialist analysis complete
            try:
                self.repository.persist_claims(analysis_id, blackboard.claim_registry.get_all())
                self.repository.save_checkpoint(StageCheckpoint(
                    analysis_id=analysis_id,
                    stage=AnalysisStage.SPECIALIST_EXECUTION,
                    step_number=3,
                    status="COMPLETED",
                    claims_count=len(blackboard.claim_registry.get_all()),
                    state_payload={"claims_count": len(blackboard.claim_registry.get_all()), "pool_summary": pool_summary}
                ))
            except Exception as pe:
                logger.warning(f"Persistence error after specialists: {pe}")

            # ── Progressive Reporting: Phase 3 — Four Strategic Pillars ─────────
            try:
                seo_claims = [c for c in blackboard.claim_registry.get_all() if c.category in (Category.TECHNICAL_SEO, Category.ON_PAGE_SEO, Category.CONTENT)]
                geo_claims = [c for c in blackboard.claim_registry.get_all() if c.category in (Category.GEO, Category.AI_SEARCH)]
                aeo_claims = [c for c in blackboard.claim_registry.get_all() if c.category in (Category.AI_SEARCH, Category.SCHEMA)]
                cro_claims = [c for c in blackboard.claim_registry.get_all() if c.category in (Category.UX_CONVERSION, Category.TRUST_AUTHORITY)]

                # SEO Pillar Sub-phase
                p3_seo = SubPhaseReportBuilder.build_generic(
                    run_id=analysis_id,
                    phase_id="phase_03_pillars",
                    phase_name="3. Four Strategic Pillars",
                    subphase_id="3.1",
                    subphase_title="Search Engine Optimization (SEO) Specialist Analysis",
                    objective="Evaluate crawlability, technical Core Web Vitals, on-page content, and Schema.org structured data.",
                    agent_id="seo.specialist_workforce",
                    agent_model="multi_specialist_pool",
                    execution_mode="hybrid",
                    duration_ms=pillar_dur_ms,
                    status=ExecutionStatus.COMPLETED if "seo" in active_pillars_set else ExecutionStatus.NOT_CONFIGURED,
                    input_summary={"active": "seo" in active_pillars_set, "pages_evaluated": len(manifest.pages)},
                    processing_steps=["Technical indexation audit", "Core Web Vitals diagnostic", "Schema JSON-LD graph inspection"],
                    structured_output={"pillar": "SEO", "status": "COMPLETED" if "seo" in active_pillars_set else "SKIPPED"},
                    evidence_tokens=[],
                    findings=list(seo_claims[:5]),
                    confidence=ConfidenceLevel.VERIFIED if ("seo" in active_pillars_set and seo_claims) else (ConfidenceLevel.INFERRED if "seo" in active_pillars_set else ConfidenceLevel.UNMEASURED),
                )
                await self._record_progressive_subphase(p3_seo, "seo_pillar")

                # GEO Pillar Sub-phase
                p3_geo = SubPhaseReportBuilder.build_generic(
                    run_id=analysis_id,
                    phase_id="phase_03_pillars",
                    phase_name="3. Four Strategic Pillars",
                    subphase_id="3.2",
                    subphase_title="Generative Engine Optimization (GEO) Knowledge Grounding",
                    objective="Audit Wikidata triples, local NAP signals, and brand citability across Generative LLM architectures.",
                    agent_id="geo.specialist_workforce",
                    agent_model="multi_specialist_pool",
                    execution_mode="hybrid",
                    duration_ms=pillar_dur_ms,
                    status=ExecutionStatus.COMPLETED if "geo" in active_pillars_set else ExecutionStatus.NOT_CONFIGURED,
                    input_summary={"active": "geo" in active_pillars_set},
                    processing_steps=["Entity knowledge graph mapping", "NAP consistency verification", "LLMs.txt and citation footprint probe"],
                    structured_output={"pillar": "GEO", "status": "COMPLETED" if "geo" in active_pillars_set else "SKIPPED"},
                    evidence_tokens=[],
                    findings=list(geo_claims[:5]),
                    confidence=ConfidenceLevel.VERIFIED if ("geo" in active_pillars_set and geo_claims) else (ConfidenceLevel.INFERRED if "geo" in active_pillars_set else ConfidenceLevel.UNMEASURED),
                )
                await self._record_progressive_subphase(p3_geo, "geo_pillar")

                # AEO Pillar Sub-phase
                p3_aeo = SubPhaseReportBuilder.build_generic(
                    run_id=analysis_id,
                    phase_id="phase_03_pillars",
                    phase_name="3. Four Strategic Pillars",
                    subphase_id="3.3",
                    subphase_title="Answer Engine Optimization (AEO) Citability Matrix",
                    objective="Test direct Q&A density, FAQ schema readiness, and conversational query citability.",
                    agent_id="aeo.specialist_workforce",
                    agent_model="multi_specialist_pool",
                    execution_mode="hybrid",
                    duration_ms=pillar_dur_ms,
                    status=ExecutionStatus.COMPLETED if "aeo" in active_pillars_set else ExecutionStatus.NOT_CONFIGURED,
                    input_summary={"active": "aeo" in active_pillars_set},
                    processing_steps=["Direct answer density scoring", "FAQPage schema verification", "Hallucination defense testing"],
                    structured_output={"pillar": "AEO", "status": "COMPLETED" if "aeo" in active_pillars_set else "SKIPPED"},
                    evidence_tokens=[],
                    findings=list(aeo_claims[:5]),
                    confidence=ConfidenceLevel.VERIFIED if ("aeo" in active_pillars_set and aeo_claims) else (ConfidenceLevel.INFERRED if "aeo" in active_pillars_set else ConfidenceLevel.UNMEASURED),
                )
                await self._record_progressive_subphase(p3_aeo, "aeo_pillar")

                # CRO Pillar Sub-phase
                p3_cro = SubPhaseReportBuilder.build_generic(
                    run_id=analysis_id,
                    phase_id="phase_03_pillars",
                    phase_name="3. Four Strategic Pillars",
                    subphase_id="3.4",
                    subphase_title="Conversion Rate Optimization (CRO & UX) Analysis",
                    objective="Measure primary CTA prominence, 5-second headline comprehension, social proof, and form friction.",
                    agent_id="cro.specialist_workforce",
                    agent_model="multi_specialist_pool",
                    execution_mode="hybrid",
                    duration_ms=pillar_dur_ms,
                    status=ExecutionStatus.COMPLETED if "cro" in active_pillars_set else ExecutionStatus.NOT_CONFIGURED,
                    input_summary={"active": "cro" in active_pillars_set},
                    processing_steps=["Visual CTA hierarchy scan", "5-second value proposition clarity test", "Trust proof and form ergonomics audit"],
                    structured_output={"pillar": "CRO", "status": "COMPLETED" if "cro" in active_pillars_set else "SKIPPED"},
                    evidence_tokens=[],
                    findings=list(cro_claims[:5]),
                    confidence=ConfidenceLevel.VERIFIED if ("cro" in active_pillars_set and cro_claims) else (ConfidenceLevel.INFERRED if "cro" in active_pillars_set else ConfidenceLevel.UNMEASURED),
                )
                await self._record_progressive_subphase(p3_cro, "cro_pillar")

                # Phase 3 Consolidated
                await self._consolidate_progressive_phase(analysis_id, "phase_03_pillars", "four_pillars_consolidated")
            except Exception as rep3_err:
                logger.warning(f"Progressive reporting error for Phase 3: {rep3_err}", exc_info=True)

            if await _check_pause():
                return

            # -----------------------------------------------------------------
            # Stage 3: Commercial AI Query Simulation, Entity Graph, Live AI Visibility,
            # GEO Readiness, Competitive Intelligence, External Authority & 100-Q AEO Sandbox
            # (Runs BEFORE PageIntelligenceAgent copywriting & Adversarial Critic so
            #  copywriting sees all 4-pillar gaps + 100-Q AEO gaps, and every claim is verified: the AI critic
            #  reviews judgement claims, measured counts are checked against their evidence)
            # -----------------------------------------------------------------
            eval_pages = (manifest.pages if manifest else None) or blackboard.pages or []
            if not det_bundle:
                det_bundle = await self._run_deterministic_analyzers(
                    eval_pages=eval_pages,
                    manifest=manifest,
                    blackboard=blackboard,
                    domain=domain,
                    website_url=website_url,
                )
            cro_finding = det_bundle["cro_finding"]
            canonical_audit_rep = det_bundle["canonical_audit_rep"]
            http_status_rep = det_bundle["http_status_rep"]
            heading_hierarchy_rep = det_bundle["heading_hierarchy_rep"]
            media_assets_rep = det_bundle["media_assets_rep"]
            click_depth_rep = det_bundle["click_depth_rep"]
            orphan_pages_rep = det_bundle["orphan_pages_rep"]
            anchor_text_audit_rep = det_bundle["anchor_text_audit_rep"]
            meta_rollup_rep = det_bundle["meta_rollup_rep"]
            form_audit_rep = det_bundle["form_audit_rep"]
            cro_audit_rep = det_bundle["cro_audit_rep"]
            schema_validation_rep = det_bundle["schema_validation_rep"]
            wcag_audit_rep = det_bundle["wcag_audit_rep"]
            local_seo_rep = det_bundle["local_seo_rep"]
            intl_seo_rep = det_bundle["intl_seo_rep"]
            topical_auth_rep = det_bundle["topical_auth_rep"]
            ecom_seo_rep = det_bundle["ecom_seo_rep"]
            serp_app_rep = det_bundle["serp_app_rep"]
            indexation_rollup_rep = det_bundle["indexation_rollup_rep"]
            competitor_seo_parity_rep = det_bundle["competitor_seo_parity_rep"]
            security_audit_rep = det_bundle["security_audit_rep"]
            host_and_redirects_rep = det_bundle["host_and_redirects_rep"]
            deterministic_findings = list(det_bundle.get("deterministic_findings") or [])

            # 3A. AI Answer Engine Discoverability & Commercial Query Simulation
            if effective_pillars is None or "aeo" in effective_pillars:
                controller.mark_node_status("node_aeo_search_simulation", GraphNodeStatus.RUNNING)
                controller.mark_node_status("node_ai_search_simulation", GraphNodeStatus.RUNNING)
                controller.log_activity("node_aeo_search_simulation", "running", "ai_sim.eval", "Simulating AI Answer Engine evaluations across 6 Canonical Commercial Inquiries...")

                model_router.set_active_stage("ai_search_simulation", "AI Answer Engine Simulation")
                model_router.set_active_sub_stage("buyer_query_simulation", "Synthetic Commercial Query Simulation")
                await self._emit_event(
                    analysis_id,
                    "specialist_execution",
                    79,
                    "Simulating AI Answer Engine evaluations across 6 Canonical Commercial Inquiries (ChatGPT, Perplexity, Gemini, Claude)...",
                    {"evaluating_queries": 6}
                )
                try:
                    _ws = _wspan(analysis_id, "node_aeo_search_simulation", "search_simulator", {"queries": 6})
                    await team_orchestrator.worker_simulator.execute_task("ai_search_simulation", blackboard)
                    _ws.done(summary=f"{len(getattr(blackboard, 'ai_search_evaluations', None) or [])} simulated evaluations", result=getattr(blackboard, "ai_search_evaluations", None))
                    controller.mark_node_status("node_aeo_search_simulation", GraphNodeStatus.COMPLETED)
                    controller.mark_node_status("node_ai_search_simulation", GraphNodeStatus.COMPLETED)
                    controller.log_activity("node_aeo_search_simulation", "success", "ai_sim.complete", "Completed AI search queries simulation with citations")
                except Exception as sim_err:
                    logger.error("AI Search simulation error: %s", sim_err)
                    _ws.fail(sim_err)
                    controller.mark_node_status("node_aeo_search_simulation", GraphNodeStatus.FAILED, error_message=str(sim_err))
                    controller.mark_node_status("node_ai_search_simulation", GraphNodeStatus.FAILED, error_message=str(sim_err))
                    controller.log_activity("node_aeo_search_simulation", "warning", "ai_sim.error", f"Simulation note: {sim_err}")
            else:
                controller.mark_node_status("node_aeo_search_simulation", GraphNodeStatus.SKIPPED)
                controller.mark_node_status("node_ai_search_simulation", GraphNodeStatus.SKIPPED)
                controller.log_activity("node_aeo_search_simulation", "info", "ai_sim.skipped", "AEO search simulation skipped by selective execution")

            if await _check_pause():
                return

            # 3B. Entity Graph, Live AI Visibility, GEO Readiness, Agent Readiness, Competitive & External Authority
            from app.geo.entity_graph import evaluate_entity_graph
            profile_name = ""
            if blackboard.business_profile and blackboard.business_profile.business_name:
                profile_name = blackboard.business_profile.business_name
            entity_graph_report, _entity_graph_findings, entity_graph_contradictions = evaluate_entity_graph(
                eval_pages,
                brand_name=profile_name,
            )
            if entity_graph_contradictions:
                blackboard.identity_contradictions.extend(entity_graph_contradictions)

            model_router.set_active_stage("ai_visibility_monitor", "Live AI Citation & Search Visibility")
            from app.geo.readiness import evaluate_geo_readiness
            visibility_measured = False
            visibility_detail = None
            live_citation_score = None
            ai_visibility_scorecard = None
            geo_readiness = None
            agent_readiness = None
            geo_bench_report = None
            ai_citation_dash = None
            geo_in_scope = effective_pillars is None or bool(effective_pillars.intersection({"geo", "aeo"}))
            # Live engine questions are sold with the plans that carry this flag; others are not billed for them.
            should_run_geo_live = geo_in_scope and tier_features.enable_live_geo_probes
            # §5.2/§5.5: preliminary buyer-question pass. It selects the questions to ask live
            # engines verbatim and raises AEO-01 deterministically from the crawled headings.
            aeo_live_questions = None
            try:
                from app.aeo.question_intelligence import build_question_intelligence, heading_findings, live_test_selection
                prelim_q_intel = build_question_intelligence(
                    eval_pages,
                    brand=getattr(blackboard.business_profile, "business_name", None) or domain,
                    profile=blackboard.business_profile,
                )
                aeo_live_questions = live_test_selection(prelim_q_intel) or None
                if effective_pillars is None or "aeo" in effective_pillars:
                    for f in heading_findings(prelim_q_intel):
                        if not any(getattr(x, "finding_id", None) == f.finding_id for x in deterministic_findings):
                            deterministic_findings.append(f)
            except Exception as aeo_sel_err:
                logger.info("AEO question pre-pass skipped: %s", type(aeo_sel_err).__name__)
            if should_run_geo_live:
                controller.mark_node_status("node_geo_live_visibility", GraphNodeStatus.RUNNING)
                _vis_ws = _wspan(analysis_id, "node_geo_live_visibility", "ai_visibility_monitor", {"domain": domain, "questions": len(aeo_live_questions or [])})
            else:
                controller.mark_node_status("node_geo_live_visibility", GraphNodeStatus.SKIPPED)
            if should_run_geo_live:
                try:
                    from app.geo.audit_monitor import run_audit_visibility
                    profile = blackboard.business_profile
                    b_name = getattr(profile, "business_name", None) or domain
                    b_ind = getattr(profile, "industry", None) or getattr(profile, "niche", None) or "General Business"
                    vis_res = await run_audit_visibility(
                        domain=domain,
                        brand_name=b_name,
                        industry=b_ind,
                        services=list(getattr(profile, "services", None) or []) or list(getattr(profile, "products", None) or []),
                        locations=[profile.geography] if getattr(profile, "geography", None) else None,
                        audience=getattr(profile, "target_audience", None),
                        # Share of voice compares the brand with these competitors inside the
                        # same answers to the same queries (equivalent by construction).
                        competitors=list(getattr(profile, "competitors", None) or []) or None,
                        max_pages=max_pages,
                        max_queries_override=self._pack_allowance(tier_id, max_pages, "geo_questions"),
                        page_text_by_url={
                            p.url: (p.body_text or "") for p in (blackboard.pages or [])
                            if getattr(p, "url", None)
                        },
                        aeo_questions=aeo_live_questions,
                    )
                    if isinstance(vis_res, tuple):
                        monitored, geo_bench_obj = vis_res
                    else:
                        monitored, geo_bench_obj = vis_res, None

                    if monitored is not None:
                        ai_visibility_scorecard = monitored
                        if monitored.status == "MEASURED" and monitored.citation_rate_pct is not None:
                            visibility_measured = True
                            live_citation_score = float(monitored.citation_rate_pct)
                            visibility_detail = (
                                f"Live AI citation visibility {live_citation_score:.0f}/100 "
                                f"from {monitored.discovery_runs} unbranded-question responses "
                                f"({monitored.successful_runs} successful responses in total) "
                                f"across {monitored.engines_measured} engine(s), "
                                f"{monitored.queries} queries, {monitored.repeats} run(s). "
                                "This is not the on-page GEO Readiness score."
                            )
                    if geo_bench_obj is not None:
                        geo_bench_report = geo_bench_obj.model_dump() if hasattr(geo_bench_obj, "model_dump") else geo_bench_obj
                except Exception as e:
                    logger.warning("run_audit_visibility error: %s", e)
                    ai_visibility_scorecard = None
                    geo_bench_report = None

                try:
                    from app.geo.citations.tracker import ai_citation_tracker
                    profile = blackboard.business_profile
                    b_name = getattr(profile, "business_name", None) or domain
                    b_ind = getattr(profile, "industry", None) or getattr(profile, "niche", None) or "General Business"
                    ai_citation_dash_obj = await ai_citation_tracker.track_buyer_queries(
                        domain=domain,
                        biz_name=b_name,
                        niche=b_ind,
                        analysis_id=analysis_id,
                    )
                    if ai_citation_dash_obj is not None:
                        ai_citation_dash = ai_citation_dash_obj.model_dump() if hasattr(ai_citation_dash_obj, "model_dump") else ai_citation_dash_obj
                except Exception as cit_e:
                    logger.warning("ai_citation_tracker runtime execution note: %s", cit_e)
                    ai_citation_dash = None
            else:
                visibility_detail = (
                    f"Live AI visibility checks are not part of the {tier_spec.name} plan." if geo_in_scope
                    else "Live AI visibility benchmark skipped in selective non-GEO execution."
                )

            blackboard.blackboard_state["geo_benchmark_report"] = geo_bench_report
            blackboard.blackboard_state["ai_citation_dashboard"] = ai_citation_dash
            if should_run_geo_live:
                _vis_ws.done(summary=visibility_detail or "Live AI visibility could not be measured", result={"measured": visibility_measured, "citation_score": live_citation_score, "scorecard": ai_visibility_scorecard, "citation_dashboard": ai_citation_dash}, status="completed" if visibility_measured else "partial")
                controller.mark_node_status("node_geo_live_visibility", GraphNodeStatus.COMPLETED, output_summary=(f"Citation score {live_citation_score:.0f}/100" if visibility_measured else "Not measured"))
            # Hand the live monitor's scorecard to the specialists (it used to stay in a local variable).
            blackboard.ai_visibility_scorecard = ai_visibility_scorecard
            blackboard.blackboard_state["ai_visibility_scorecard"] = (
                ai_visibility_scorecard.model_dump(mode="json") if hasattr(ai_visibility_scorecard, "model_dump") else ai_visibility_scorecard
            )

            # GA4 AI referrals and Search Console, for the attribution specialists in pass 2.
            if getattr(tier_features, "enable_ga4_gsc", False):
                try:
                    from app.connectors.google.ai_referrals import load_ai_referrals_for_org
                    blackboard.blackboard_state["ga4_ai_referrals"] = await load_ai_referrals_for_org(run.org_id)
                except Exception as ga_exc:
                    logger.info("GA4 AI referral pull skipped: %s", ga_exc)
                    blackboard.blackboard_state["ga4_ai_referrals"] = {"state": "FETCH_FAILED"}
                try:
                    from app.connectors.google.google_report import collect_google_performance
                    blackboard.blackboard_state["google_performance"] = await asyncio.to_thread(
                        collect_google_performance, domain, None, None, run.org_id
                    )
                except Exception as gp_exc:
                    logger.info("Google performance pull skipped: %s", gp_exc)
            else:
                blackboard.blackboard_state["ga4_ai_referrals"] = {"state": "LOCKED_BY_TIER"}

            # Pass 2: live-data GEO/AEO specialists, now that the simulation, live monitor,
            # citation tracker and GA4 data are on the blackboard.
            model_router.set_active_stage("specialist_execution", "Live-Data GEO/AEO Specialists")
            model_router.set_active_sub_stage("live_data_specialists", "Live AI Visibility & Attribution Specialists")
            pool_summary = await agent_pool.execute_all(
                blackboard,
                progress_cb=_agent_progress,
                base_progress=79,
                end_progress=80,
                active_pillars=effective_pillars,
                audit_tier=tier_id,
                only=LIVE_DATA_AGENTS,
            )
            blackboard.blackboard_state["agent_pool_summary_final"] = {
                k: pool_summary.get(k) for k in ("agents_declared", "agents_ran", "completed", "not_applicable", "unavailable", "unmeasured", "skipped", "errors")
            }

            geo_readiness = evaluate_geo_readiness(
                website_url=website_url,
                pages=blackboard.pages,
                manifest=manifest,
                profile=blackboard.business_profile,
                visibility_measured=visibility_measured,
                visibility_detail=visibility_detail,
                visibility_score=live_citation_score,
                country=country,
                language=language,
                entity_graph=entity_graph_report,
            )
            try:
                from app.geo.readiness import enrich_geo_readiness_citations
                brand_name = getattr(blackboard.business_profile, "business_name", None) or domain
                geo_readiness = await enrich_geo_readiness_citations(
                    geo_readiness,
                    model_router=model_router,
                    brand_name=brand_name,
                    domain=domain,
                    profile=blackboard.business_profile,
                )
            except Exception as e:
                logger.warning("Failed to enrich GEO readiness citations with LLM: %s", e)
            blackboard.geo_readiness = geo_readiness

            try:
                from app.geo.agent_readiness import evaluate_agent_readiness
                agent_readiness = await evaluate_agent_readiness(
                    website_url=website_url,
                    pages=blackboard.pages,
                    manifest=manifest,
                )
            except Exception as e:
                logger.warning("Failed to evaluate agent readiness: %s", e)
                agent_readiness = None
            blackboard.agent_readiness = agent_readiness

            from app.seo.competitive.evidence_graph import competitive_evidence_graph_engine
            controller.mark_node_status("node_competitive_intelligence", GraphNodeStatus.RUNNING)
            _ws = _wspan(analysis_id, "node_competitive_intelligence", "competitive_graph", {"domain": domain, "competitors": list(getattr(blackboard.business_profile, "competitors", None) or [])})
            comp_graph_res = competitive_evidence_graph_engine.build_graph(
                target_profile=blackboard.business_profile,
                target_domain=domain,
                target_evals=blackboard.commercial_evaluations,
                observatory_records=(ai_visibility_scorecard.observatory_records if ai_visibility_scorecard else []),
            )

            _ws.done(summary="Competitive evidence graph built", result=comp_graph_res)
            _ws = _wspan(analysis_id, "node_competitive_intelligence", "competitive_report", {"domain": domain, "pages": len(eval_pages or [])})
            from app.seo.competitive.engine import competitive_intelligence_engine
            comp_report_obj = competitive_intelligence_engine.build_competitive_report(
                target_domain=domain,
                business_profile=blackboard.business_profile,
                target_pages=eval_pages,
                competitor_domains=getattr(blackboard.business_profile, "competitors", []) if blackboard.business_profile else [],
                commercial_evaluations=blackboard.commercial_evaluations,
                observatory_records=(ai_visibility_scorecard.observatory_records if ai_visibility_scorecard else []),
                audit_id=analysis_id,
            )
            _ws.done(summary="Competitive report built", result=comp_report_obj)
            controller.mark_node_status("node_competitive_intelligence", GraphNodeStatus.COMPLETED)
            # Hand a compact competitive brief to the page copywriter (Stage 4).
            try:
                from app.crawl.copy_analysis_brief import compact_competitive_brief

                blackboard.blackboard_state["copy_competitive_brief"] = compact_competitive_brief(comp_report_obj)
            except Exception as brief_err:  # never block the audit on the copy brief
                logger.info("copy competitive brief skipped: %s", type(brief_err).__name__)

            external_authority_payload = {
                "title": "External Authority & Entity Intelligence",
                "universal_authority_score": None,
                "coverage": [],
                "findings": [],
                "notes": ["External authority was not attached. The crawl audit is unchanged."],
            }
            external_authority_findings: List[Any] = []
            has_external_authority_connected = False
            try:
                from app.connectors.authority.audit_bridge import build_audit_attachment

                # Strict tenant context resolution: avoid leaking or querying shared "org_default" bucket
                tenant_project_id = getattr(run, "org_id", None)
                clean_tenant = tenant_project_id.strip().lower() if isinstance(tenant_project_id, str) else ""
                if not clean_tenant or clean_tenant in FORBIDDEN_TENANT_IDENTIFIERS:
                    tenant_project_id = blackboard.blackboard_state.get("org_id") or getattr(blackboard, "org_id", None)

                clean_tenant = tenant_project_id.strip().lower() if isinstance(tenant_project_id, str) else ""
                if clean_tenant and clean_tenant not in FORBIDDEN_TENANT_IDENTIFIERS:
                    attachment = build_audit_attachment(
                        project_id=tenant_project_id,
                        domain=domain,
                        pages=eval_pages,
                        evidence_store=getattr(blackboard, "evidence_store", None),
                    )
                    external_authority_payload = attachment.get("report", external_authority_payload)
                    external_authority_findings = list(attachment.get("domain_findings", []) or [])

                    cov_items = external_authority_payload.get("coverage", [])
                    for c in cov_items:
                        conn_status = c.get("connection_status") if isinstance(c, dict) else getattr(c, "connection_status", None)
                        data_state = c.get("data_state") if isinstance(c, dict) else getattr(c, "data_state", None)
                        legacy_status = c.get("status") if isinstance(c, dict) else getattr(c, "status", None)
                        if (conn_status == "CONNECTED" or legacy_status == "CONNECTED") and data_state in ("MEASURED", "PARTIALLY_MEASURED", "OK", "FRESH", "STALE"):
                            has_external_authority_connected = True
                            break
                        if data_state in ("MEASURED", "PARTIALLY_MEASURED"):
                            has_external_authority_connected = True
                            break
                        if legacy_status == "CONNECTED" and data_state is None:
                            has_external_authority_connected = True
                            break

                    if not has_external_authority_connected:
                        if external_authority_payload.get("data_state") in ("MEASURED", "PARTIALLY_MEASURED", "OK", "FRESH", "STALE") or external_authority_payload.get("status") in ("CONNECTED", "PARTIALLY_MEASURED"):
                            has_external_authority_connected = True
                        elif len(external_authority_findings) > 0:
                            has_external_authority_connected = True
                else:
                    logger.info("External authority attachment skipped: missing tenant org context (refusing 'org_default' fallback)")
                    external_authority_payload["notes"] = ["External authority was not attached: valid tenant context required."]
            except Exception as exc:
                logger.info("external authority attachment skipped: %s", type(exc).__name__)
                external_authority_payload["error"] = type(exc).__name__

            # §4.2: re-run the cross-surface entity comparison now that directory listings
            # (if any) are attached. Consistency stays separate from authority.
            if has_external_authority_connected and geo_readiness is not None:
                try:
                    from app.geo.entity_surfaces import evaluate_entity_surfaces
                    geo_readiness.entity_surfaces = evaluate_entity_surfaces(
                        eval_pages,
                        brand_name=getattr(geo_readiness, "entity_name", "") or profile_name,
                        external_authority=external_authority_payload,
                    ).model_dump()
                except Exception as exc:
                    logger.info("entity surface comparison with directories skipped: %s", type(exc).__name__)

            # 3C. Dynamic Sandbox Questions & KIE Knowledge Graph (tier-gated: 0 / 25 / 100 Q)
            kie_summary = None
            five_dim_visibility = None
            if (effective_pillars is None or "aeo" in effective_pillars) and tier_features.aeo_question_count > 0:
                try:
                    from app.geo.dynamic_sandbox import DynamicQuestionSandboxEngine
                    from app.crawl.knowledge.website_knowledge_graph import WebsiteKnowledgeGraph
                    from app.crawl.knowledge.grounded_simulator import AiVisibilityIndexCalculator
                    from app.crawl.knowledge.primitives import GroundedAnswerSimulation, KieAnswerRisk

                    model_router.set_active_stage("aeo_sandbox", "100-Question Dynamic AEO Sandbox & Hybrid RAG")
                    eval_pages_for_kg = eval_pages or blackboard.pages or []
                    _ws = _wspan(analysis_id, "node_aeo_qa_readiness", "question_sandbox", {"pages": len(eval_pages_for_kg), "questions": tier_features.aeo_question_count})
                    if not getattr(blackboard, "dynamic_sandbox_evaluations", None):
                        sandbox_engine = DynamicQuestionSandboxEngine(model_router=model_router)
                        blackboard.dynamic_sandbox_evaluations = await sandbox_engine.generate_and_evaluate_100_questions(
                            pages=eval_pages_for_kg,
                            website_url=website_url,
                            resolved_entity=blackboard.resolved_entity,
                            profile=blackboard.business_profile,
                        )

                    _ws.done(summary=f"{len(blackboard.dynamic_sandbox_evaluations or [])} buyer questions evaluated", result=blackboard.dynamic_sandbox_evaluations)
                    brand_for_kg = blackboard.resolved_entity.name if blackboard.resolved_entity else domain
                    kg = WebsiteKnowledgeGraph(brand=brand_for_kg, domain=domain)
                    kg.build_from_pages(eval_pages_for_kg)
                    kie_summary = kg.summary()

                    sim_list = []
                    for ev in (blackboard.dynamic_sandbox_evaluations or []):
                        grounding = ev.grounding_ratio or 0.0
                        risk = ev.answer_risk or "LOW"
                        if isinstance(risk, str):
                            try:
                                risk = KieAnswerRisk(risk)
                            except Exception:
                                risk = KieAnswerRisk.LOW
                        sim_obj = GroundedAnswerSimulation(
                            question_id=ev.question_id,
                            candidate_answer=ev.crawled_answer or "",
                            grounding_ratio=grounding,
                            retrieval_evidence_count=ev.retrieval_evidence_count or 0,
                            answer_risk=risk,
                        )
                        sim_list.append(sim_obj)

                    _ws = _wspan(analysis_id, "node_geo_live_visibility", "visibility_index", {"grounded_simulations": len(sim_list)})
                    dims = AiVisibilityIndexCalculator().compute(kg, sim_list)
                    _ws.done(summary="AI visibility index computed", result=dims)
                    five_dim_visibility = dims.model_dump()
                except Exception as kie_err:
                    logger.info("KIE Graph / Sandbox assembly note: %s", kie_err)
                    _ws.fail(kie_err)

            # Populate preliminary blackboard.findings BEFORE PageIntelligenceAgent so per-page
            # copywriting sees verified SEO/GEO/AEO/CRO findings & AEO 100-Q gaps.
            from app.remediation.deduplicator import FindingDeduplicator
            prelim_claims = blackboard.claim_registry.get_all()
            prelim_raw_findings = self.decision_engine.synthesize_findings(prelim_claims, blackboard.evidence_store)
            for det_f in deterministic_findings:
                if not any(x.finding_id == det_f.finding_id for x in prelim_raw_findings):
                    prelim_raw_findings.append(det_f)
            for ext_f in external_authority_findings:
                if not any(x.finding_id == ext_f.finding_id for x in prelim_raw_findings):
                    prelim_raw_findings.append(ext_f)
            blackboard.findings = FindingDeduplicator.deduplicate(prelim_raw_findings)

            if await _check_pause():
                return

            # -----------------------------------------------------------------
            # Stage 4: Per-Page, Per-Section SEO & Copywriting Intelligence
            # (Runs AFTER all 4 pillars + AEO + GEO Readiness; tier-gated by copywriting_page_cap)
            # -----------------------------------------------------------------
            if (effective_pillars is None or "seo" in effective_pillars) and tier_features.copywriting_page_cap != 0:
                controller.mark_node_status("node_seo_page_intelligence", GraphNodeStatus.RUNNING)
                controller.mark_node_status("node_page_intelligence", GraphNodeStatus.RUNNING)
                controller.log_activity("node_seo_page_intelligence", "running", "page.rewrites", f"Writing detailed SEO and copy reports for {len(manifest.pages)} crawled page(s)...")

                model_router.set_active_stage("page_intelligence", "Page-Level SEO & Copywriting")
                model_router.set_active_sub_stage("page_copy_and_hero", "Page-by-Page SEO & Copywriting Rewrites")
                await self._emit_event(
                    analysis_id,
                    "specialist_execution",
                    82,
                    f"Writing detailed SEO and copy reports for {len(manifest.pages)} crawled page(s)...",
                )
                t_page_start = time.perf_counter()
                page_agent = PageIntelligenceAgent(model_router)
                _ws = _wspan(analysis_id, "node_seo_page_intelligence", "page_intelligence", {"pages": len(manifest.pages), "findings": len(blackboard.findings or []), "page_cap": tier_features.copywriting_page_cap})
                await page_agent.run(blackboard)
                _ws.done(summary=f"Page reports for {len(getattr(blackboard, 'page_reports', None) or [])} page(s)", result=getattr(blackboard, "page_reports", None))
                page_elapsed_ms = max(50, int((time.perf_counter() - t_page_start) * 1000))
                copy_dur_ms = max(10, int(page_elapsed_ms / 6))
                controller.mark_node_status("node_seo_page_intelligence", GraphNodeStatus.COMPLETED)
                controller.mark_node_status("node_page_intelligence", GraphNodeStatus.COMPLETED)
                controller.log_activity("node_seo_page_intelligence", "success", "page.complete", f"Completed page-level intelligence for {len(manifest.pages)} page(s)")
            else:
                page_elapsed_ms = 0
                copy_dur_ms = 0
                controller.mark_node_status("node_seo_page_intelligence", GraphNodeStatus.SKIPPED)
                controller.mark_node_status("node_page_intelligence", GraphNodeStatus.SKIPPED)
                controller.log_activity("node_seo_page_intelligence", "info", "page.skipped", "SEO page intelligence skipped by selective execution")

            # ── Progressive Reporting: Phase 4 — Copywriting & Page Intelligence ─
            try:
                page_intel_reports = (
                    getattr(blackboard, "page_reports", None)
                    or getattr(blackboard, "page_intelligence_reports", None)
                    or {}
                )
                copy_status = ExecutionStatus.COMPLETED if (effective_pillars is None or "seo" in effective_pillars) else ExecutionStatus.NOT_CONFIGURED
                copy_conf = ConfidenceLevel.VERIFIED if page_intel_reports else ConfidenceLevel.UNMEASURED

                p4_1 = SubPhaseReportBuilder.build_generic(
                    run_id=analysis_id,
                    phase_id="phase_04_copywriting",
                    phase_name="4. Copywriting & Page Intelligence",
                    subphase_id="4.1",
                    subphase_title="Page Intelligence & Copywriting Synthesis",
                    objective="Compile URL-by-URL SEO/GEO/CRO audits, title upgrades, and character-safe hero copy rewrites.",
                    agent_id="agent.page_intelligence",
                    agent_model="hybrid_pipeline",
                    execution_mode="hybrid",
                    duration_ms=page_elapsed_ms,
                    status=copy_status,
                    input_summary={"pages_analyzed": len(manifest.pages)},
                    processing_steps=["Compile per-page SEO & copy audits", "Assemble character-safe rewrite payload"],
                    structured_output={"pages_analyzed": len(manifest.pages), "reports_count": len(page_intel_reports)},
                    evidence_tokens=[],
                    findings=[],
                    confidence=copy_conf,
                )
                await self._record_progressive_subphase(p4_1, "page_intelligence_consolidated")

                # Phase 4 Consolidated
                await self._consolidate_progressive_phase(analysis_id, "phase_04_copywriting", "phase_04_consolidated")
            except Exception as rep4_err:
                logger.warning(f"Progressive reporting error for Phase 4: {rep4_err}", exc_info=True)

            if await _check_pause():
                return

            # -----------------------------------------------------------------
            # Stage 5: Adversarial Critic (Batched 100% Claim Audit) + Zero-Fake
            # Integrity Gate + Contradiction Engine + Causal Bottlenecks
            # (Runs AFTER Specialists, AEO 100-Q, and Copywriting)
            # -----------------------------------------------------------------
            controller.mark_node_status("node_adversarial_critic", GraphNodeStatus.RUNNING)
            controller.log_activity("node_adversarial_critic", "running", "critic.audit", "Verifying every claim: AI critic for judgement claims, evidence check for code-measured counts...")

            model_router.set_active_stage("adversarial_verification", "Adversarial Verification & Integrity Gate")
            model_router.set_active_sub_stage("critic_verification", "Adversarial Critic & Ground Truth Gate")
            run.status = AnalysisStage.ADVERSARIAL_VERIFICATION
            await self._emit_event(
                analysis_id,
                "adversarial_verification",
                85,
                "Adversarial critic cross-examining all specialist, AEO, and copywriting claims...",
            )

            if tier_features.critic_mode != "none":
                try:
                    _ws = _wspan(analysis_id, "node_adversarial_critic", "critic", {"claims": len(blackboard.claim_registry.get_all()), "mode": tier_features.critic_mode})
                    critic_res = await team_orchestrator.worker_critic.execute_task("34_adversarial_verification", blackboard)
                    _ws.done(summary=f"Audited {critic_res.get('total_audited', 0)} claims: {len(critic_res.get('rejected_claims') or [])} rejected, {len(critic_res.get('deflated_claims') or [])} deflated", result={k: critic_res.get(k) for k in ("verified_claims", "rejected_claims", "deflated_claims", "contradictions", "total_audited")})
                    blackboard.blackboard_state["critic_gate"] = {
                        "status": "completed",
                        "mode": tier_features.critic_mode,
                        "verified_count": len(critic_res.get("verified_claims") or []),
                        "rejected_count": len(critic_res.get("rejected_claims") or []),
                        "deflated_count": len(critic_res.get("deflated_claims") or []),
                        "contradictions_count": len(critic_res.get("contradictions") or []),
                        "batches_executed": critic_res.get("batches_executed", 1),
                        "total_audited": critic_res.get("total_audited", 0),
                    }
                except Exception as critic_err:
                    logger.error("Mandatory CognitiveCriticWorker gate failed for %s: %s", analysis_id, critic_err)
                    _ws.fail(critic_err)
                    blackboard.blackboard_state["critic_gate"] = {
                        "status": "failed",
                        "error": str(critic_err),
                    }
            else:
                blackboard.blackboard_state["critic_gate"] = {
                    "status": "locked_by_tier",
                    "mode": "none",
                    "note": f"Adversarial AI critic is not included in tier '{tier_id}'.",
                }

            # Zero-Fake Evidence Integrity Gate (authoritative final claim gate)
            if await _check_pause():
                return
            controller.mark_node_status("node_integrity_gate", GraphNodeStatus.RUNNING)
            controller.log_activity("node_integrity_gate", "running", "integrity.gate", "Enforcing Zero-Fake Evidence cryptographic provenance...")

            current_claims = blackboard.claim_registry.get_all()
            _ws = _wspan(analysis_id, "node_integrity_gate", "integrity_gate", {"claims": len(current_claims), "evidence": blackboard.evidence_store.count()})
            gate_res = integrity_gate.validate_claims_and_evidence(
                current_claims, blackboard.evidence_store, blackboard.claim_registry
            )
            blackboard.blackboard_state["integrity_gate"] = gate_res.model_dump()
            _ws.done(summary="Integrity gate passed", result=gate_res)
            controller.mark_node_status("node_integrity_gate", GraphNodeStatus.COMPLETED)
            controller.log_activity("node_integrity_gate", "success", "integrity.complete", "Zero-Fake Evidence integrity gate passed")

            from app.domain.enums import Materiality, RubricConfidence
            from app.orchestration.cognition.finding_rubric import apply_rubric_to_claim
            for _claim in current_claims:
                apply_rubric_to_claim(_claim, blackboard.evidence_store)
            held_guesses = [
                c for c in current_claims
                if c.confidence_rubric == RubricConfidence.GUESSING
                and c.materiality == Materiality.CRITICAL
                and not c.adversarial_reviewed
            ]
            if held_guesses:
                adv = agent_pool.get("verification.adversarial.v3")
                if adv:
                    await adv.run(blackboard)
                    await self._emit_event(
                        analysis_id,
                        "adversarial_verification",
                        86,
                        f"Escalated {len(held_guesses)} GUESSING+CRITICAL claim(s) to verification.adversarial.v3 before executive use.",
                    )

            # Mandatory Contradiction Engine Gate
            try:
                from app.orchestration.cognition.contradiction_engine import ContradictionEngine
                contra_engine = ContradictionEngine()
                _ws = _wspan(analysis_id, "node_adversarial_critic", "contradiction_engine", {"claims": len(blackboard.claim_registry.get_all())})
                claim_contradictions = contra_engine.detect_contradictions(
                    blackboard.claim_registry.get_all()
                )
                blackboard.blackboard_state["contradiction_report"] = {
                    "status": "completed",
                    "conflicts_detected": len(claim_contradictions or []),
                    "conflicts": claim_contradictions[:20],
                }
                _ws.done(summary=f"{len(claim_contradictions or [])} contradictions", result=claim_contradictions)
            except Exception as ce_err:
                logger.warning("ContradictionEngine gate note for %s: %s", analysis_id, ce_err)
                _ws.fail(ce_err)
                blackboard.blackboard_state["contradiction_report"] = {
                    "status": "error",
                    "error": str(ce_err),
                }

            controller.mark_node_status("node_adversarial_critic", GraphNodeStatus.COMPLETED)
            controller.log_activity("node_adversarial_critic", "success", "critic.complete", "Adversarial cross-examination complete")

            # Detect uncorroborated marketing claims (Evidence Gaps)
            _ws = _wspan(analysis_id, "node_adversarial_critic", "gap_detector", {"claims": len(current_claims)})
            evidence_gaps = self.gap_detector.detect_gaps(current_claims, blackboard.evidence_store, blackboard.pages)
            _ws.done(summary=f"{len(evidence_gaps)} evidence gaps", result=evidence_gaps)
            blackboard.blackboard_state["evidence_gaps"] = [g.model_dump() for g in evidence_gaps]

            if await _check_pause():
                return

            # Causal Reasoning & Root-Cause Bottleneck Discovery
            controller.mark_node_status("node_causal_bottlenecks", GraphNodeStatus.RUNNING)
            controller.log_activity("node_causal_bottlenecks", "running", "causal.roots", "Causal Reasoning Engine isolating primary root-cause growth bottlenecks...")

            model_router.set_active_stage("causal_reasoning", "Causal Reasoning & Bottlenecks")
            model_router.set_active_sub_stage("causal_bottlenecks", "Causal Graph & Bottleneck Isolation")
            await self._emit_event(analysis_id, "specialist_execution", 88, "Causal Reasoning Engine isolating primary root-cause growth bottlenecks...")
            _ws = _wspan(analysis_id, "node_causal_bottlenecks", "causal_engine", {"claims": len(current_claims)})
            bottlenecks = await self.causal_engine.analyze_root_causes_ai(
                claims=current_claims,
                business_profile=blackboard.business_profile,
                crawl_summary=manifest.crawl_health if manifest else None,
                model_router=model_router,
            )
            blackboard.blackboard_state["root_causes"] = [b.model_dump() for b in bottlenecks]
            _ws.done(summary=f"{len(bottlenecks)} root-cause bottlenecks", result=bottlenecks)
            controller.mark_node_status("node_causal_bottlenecks", GraphNodeStatus.COMPLETED)
            controller.log_activity("node_causal_bottlenecks", "success", "causal.complete", f"Isolated {len(bottlenecks)} primary growth bottlenecks")

            # Update Hypotheses & Opportunities with accumulated evidence
            _ws = _wspan(analysis_id, "node_causal_bottlenecks", "hypothesis_evaluator", {"hypotheses": len(initial_hypotheses or [])})
            evaluated_hypotheses = self.hypothesis_engine.evaluate_hypotheses_against_evidence(
                initial_hypotheses, current_claims, blackboard.evidence_store
            )
            mission_state.hypotheses = evaluated_hypotheses
            _ws.done(summary=f"{len(evaluated_hypotheses or [])} hypotheses evaluated", result=evaluated_hypotheses)

            _ws = _wspan(analysis_id, "node_causal_bottlenecks", "opportunity_detector", {"claims": len(current_claims)})
            opportunities = self.opportunity_detector.detect_opportunities(
                blackboard.business_profile, blackboard.pages, current_claims
            )
            blackboard.blackboard_state["opportunities"] = [o.model_dump() for o in opportunities]
            _ws.done(summary=f"{len(opportunities)} opportunities", result=opportunities)

            if await _check_pause():
                return

            # -----------------------------------------------------------------
            # Stage 6: Authoritative Finding Deduplication & Executive Narrative
            # -----------------------------------------------------------------
            _ws = _wspan(analysis_id, "node_honest_scoring", "decision_engine", {"claims": len(current_claims), "deterministic_findings": len(deterministic_findings)})
            raw_findings = self.decision_engine.synthesize_findings(current_claims, blackboard.evidence_store)
            _ws.done(summary=f"{len(raw_findings)} findings synthesised from claims", result=[getattr(f, "title", None) for f in raw_findings[:20]])
            if cro_finding is not None:
                raw_findings = [f for f in raw_findings if f.finding_id != "find_cro_001"]
                raw_findings.append(cro_finding)
            for det_f in deterministic_findings:
                if not any(x.finding_id == det_f.finding_id for x in raw_findings):
                    raw_findings.append(det_f)
            for ext_f in external_authority_findings:
                if not any(x.finding_id == ext_f.finding_id for x in raw_findings):
                    raw_findings.append(ext_f)

            final_findings = FindingDeduplicator.deduplicate(raw_findings)
            if getattr(tier_features, "ai_depth_mode", None) != "deterministic_only":
                seo_intel = None
                brief = None
                if not target_pillars or "seo" in [str(p).lower() for p in target_pillars]:
                    try:
                        from app.orchestration.finding_ai import build_business_brief
                        from app.orchestration.seo_intelligence import build_seo_intelligence
                        _sf = getattr(blackboard, "site_facts", None) or {}
                        brief = await build_business_brief(model_router, blackboard.business_profile, list(eval_pages or []), website_url, _sf)
                        seo_intel = await build_seo_intelligence(
                            model_router=model_router,
                            pages=eval_pages,
                            website_url=website_url,
                            brief=brief,
                            site_facts=_sf,
                            blackboard_state=blackboard.blackboard_state,
                            declared_competitors=blackboard.blackboard_state.get("competitors")
                            or list(getattr(blackboard.business_profile, "competitors", None) or []),
                        )
                        blackboard.blackboard_state["seo_intelligence"] = seo_intel
                    except Exception as exc:  # noqa: BLE001 - the audit must continue without it
                        logger.warning("SEO search-intent & content intelligence failed: %s", exc, exc_info=True)
                        blackboard.blackboard_state["seo_intelligence"] = {
                            "version": "seo_intelligence.v1", "status": "failed",
                            "error": str(exc)[:300], "pages": [],
                        }
                _tp = [str(p).lower() for p in (target_pillars or [])]
                _run_geo = not _tp or "geo" in _tp
                _run_aeo = not _tp or "aeo" in _tp
                if _run_geo or _run_aeo:
                    try:
                        from app.orchestration.finding_ai import build_business_brief
                        from app.orchestration.geo_aeo_intelligence import build_geo_aeo_intelligence
                        _sf = getattr(blackboard, "site_facts", None) or {}
                        if brief is None:
                            brief = await build_business_brief(model_router, blackboard.business_profile, list(eval_pages or []), website_url, _sf)
                        blackboard.blackboard_state["geo_aeo_intelligence"] = await build_geo_aeo_intelligence(
                            model_router=model_router,
                            pages=eval_pages,
                            website_url=website_url,
                            brief=brief,
                            site_facts=_sf,
                            blackboard_state=blackboard.blackboard_state,
                            agent_readiness=agent_readiness,
                            geo_readiness=geo_readiness,
                            competitors=[str(c) for c in (list(getattr(blackboard.business_profile, "competitors", None) or []))],
                            run_geo=_run_geo,
                            run_aeo=_run_aeo,
                            sandbox_questions=list(getattr(blackboard, "dynamic_sandbox_evaluations", None) or []),
                            **_search_demand_inputs(getattr(run, "org_id", None), website_url),
                        )
                    except Exception as exc:  # noqa: BLE001 - the audit must continue without it
                        logger.warning("GEO/AEO intelligence failed: %s", exc, exc_info=True)
                        blackboard.blackboard_state["geo_aeo_intelligence"] = {
                            "version": "geo_aeo_intelligence.v1", "status": "failed", "error": str(exc)[:300],
                        }
                if brief:
                    blackboard.blackboard_state["business_brief"] = brief
                await self._enrich_findings_with_ai(
                    findings=final_findings,
                    model_router=model_router,
                    business_profile=blackboard.business_profile,
                    site_facts=getattr(blackboard, "site_facts", None) or {},
                    website_url=website_url,
                    pages=eval_pages,
                    seo_intelligence=seo_intel,
                    brief=brief,
                )
            # Quality control on every finding before it reaches the report (code checks; the AI review is one input).
            try:
                from app.orchestration.finding_quality import apply_quality_gate
                _qbrief = locals().get("brief") or blackboard.blackboard_state.get("business_brief") or {}
                blackboard.blackboard_state["finding_quality"] = apply_quality_gate(final_findings, _qbrief)
                logger.info("Finding quality gate: %s", blackboard.blackboard_state["finding_quality"])
            except Exception as qc_err:  # noqa: BLE001
                logger.warning("Finding quality gate failed: %s", qc_err, exc_info=True)
            from app.domain.evidence.taxonomy import assign_evidence_scope
            for f in final_findings:
                assign_evidence_scope(f, sample_size=len(eval_pages))
            blackboard.findings = final_findings

            # Synthesize final Causal Diagnostic Chains with multi-source evidence
            causal_diagnostic_chains = self.causal_engine.analyze_root_causes(
                claims=current_claims,
                business_profile=blackboard.business_profile,
                findings=final_findings,
                ai_search_evaluations=blackboard.ai_search_evaluations,
                competitor_bakeoff=blackboard.competitor_bakeoff,
                crawl_summary=manifest.crawl_health,
                observatory_records=(ai_visibility_scorecard.observatory_records if ai_visibility_scorecard else []),
                competitive_graph=comp_graph_res,
            )

            # Executive Strategy Narrative Synthesis (runs AFTER Critic, Integrity Gate & Final Findings)
            controller.mark_node_status("node_executive_narrative", GraphNodeStatus.RUNNING)
            controller.log_activity("node_executive_narrative", "running", "narrative.compile", "Synthesizer compiling C-Suite narrative from verified specialist claims...")

            model_router.set_active_stage("executive_synthesis", "Executive Strategy Narrative Synthesis")
            model_router.set_active_sub_stage("narrative_synthesis", "C-Suite Strategic Narrative Compilation")
            run.status = AnalysisStage.EXECUTIVE_SYNTHESIS
            await self._emit_event(analysis_id, "executive_synthesis", 90, "Synthesizer compiling C-Suite narrative from verified specialist claims...")
            if not blackboard.executive_narrative.get("story_summary"):
                _ws = _wspan(analysis_id, "node_executive_narrative", "synthesizer", {"findings": len(final_findings)})
                await team_orchestrator.worker_synthesizer.execute_task("synthesis", blackboard)
                _ws.done(summary="Executive story written", result=blackboard.executive_narrative)
            controller.mark_node_status("node_executive_narrative", GraphNodeStatus.COMPLETED)
            controller.log_activity("node_executive_narrative", "success", "narrative.complete", "Executive narrative synthesis completed")

            if await _check_pause():
                return

            # -----------------------------------------------------------------
            # Step 15: Scoring Engine (Single Source of Truth over complete findings)
            # -----------------------------------------------------------------
            controller.mark_node_status("node_honest_scoring", GraphNodeStatus.RUNNING)
            controller.log_activity("node_honest_scoring", "running", "scoring.calc", "Deterministic Scoring Engine computing intent-adjusted category scores...")

            model_router.set_active_stage("scoring_and_remediation", "Scoring & Remediation Blueprints")
            model_router.set_active_sub_stage("deterministic_scoring", "Deterministic Category & Honest Scoring")
            if run:
                run.status = AnalysisStage.SCORING
            await self._emit_event(analysis_id, "scoring", 93, "Deterministic Scoring Engine computing intent-adjusted category scores...")

            live_bench = None
            completed_runs = int(getattr(ai_visibility_scorecard, "successful_runs", 0) or 0) if ai_visibility_scorecard is not None else 0
            if visibility_measured and completed_runs > 0 and ai_visibility_scorecard is not None:
                live_bench = {"total_queries": completed_runs}
                if ai_visibility_scorecard.mention_rate_pct is not None:
                    live_bench["overall_mention_rate_pct"] = float(ai_visibility_scorecard.mention_rate_pct)
                if ai_visibility_scorecard.citation_rate_pct is not None:
                    live_bench["overall_first_party_citation_rate_pct"] = float(ai_visibility_scorecard.citation_rate_pct)
                if geo_bench_report and isinstance(geo_bench_report, dict) and "share_of_model" in geo_bench_report:
                    live_bench["share_of_model"] = geo_bench_report["share_of_model"]

            eval_pages_val = blackboard.pages or []
            has_schema_val = any(len(getattr(p, "schema_types", []) or []) > 0 for p in eval_pages_val) if eval_pages_val else False
            is_https_val = website_url.startswith("https://") if website_url else False
            readability_val = page_ev.readability_score if page_ev else blackboard.blackboard_state.get("readability_score")
            commercial_evals_val = blackboard.commercial_evaluations or blackboard.ai_search_evaluations or []

            cwv_data_val = blackboard.blackboard_state.get("cwv_data") or {}
            if not cwv_data_val and manifest and getattr(manifest, "crawl_health", None):
                avg_ttfb_ms = manifest.crawl_health.get("avg_ttfb_ms")
                if isinstance(avg_ttfb_ms, (int, float)) and avg_ttfb_ms > 0:
                    cwv_data_val = {"ttfb": float(avg_ttfb_ms) / 1000.0}

            _ws = _wspan(analysis_id, "node_honest_scoring", "scoring_engine", {"findings": len(final_findings), "live_citation_score": live_citation_score})
            overall_scores = self.scoring_engine.calculate_scores(
                findings=final_findings,
                business_profile=blackboard.business_profile,
                has_schema=has_schema_val,
                is_https=is_https_val,
                readability=readability_val,
                external_authority_connected=has_external_authority_connected,
                live_citation_score=live_citation_score,
                live_benchmark_data=live_bench,
                manifest=manifest,
                cwv_data=cwv_data_val,
                form_audit=form_audit_rep,
                pages=eval_pages_val,
            )
            extractability = getattr(geo_readiness, "extractability_score", None)
            if overall_scores is not None and extractability is not None:
                self.scoring_engine.apply_measured_geo_score(overall_scores, extractability)
            blackboard.scores = overall_scores

            # Human, Google, and on-page AI readiness (honest specialized views)
            honest_scores = self.scoring_engine.calculate_honest_scores(
                findings=final_findings,
                business_profile=blackboard.business_profile,
                commercial_evals=commercial_evals_val,
                has_schema=has_schema_val,
                is_https=is_https_val,
                readability=readability_val,
                geo_readiness=geo_readiness,
                live_citation_score=live_citation_score,
                live_benchmark_data=live_bench,
                external_authority_connected=has_external_authority_connected,
                cwv_data=cwv_data_val,
                form_audit=form_audit_rep,
                manifest=manifest,
                pages=eval_pages_val,
            )
            blackboard.honest_scores = honest_scores
            _ws.done(summary=f"Overall {overall_scores.overall_score:.0f}/100 ({overall_scores.grade})", result={"scores": overall_scores, "honest_scores": honest_scores})
            scoring_methodology_appendix = self.scoring_engine.build_scoring_methodology_appendix(
                scores=overall_scores,
                honest_scores=honest_scores,
                geo_readiness=geo_readiness,
                crawl_inventory=getattr(manifest, "crawl_inventory", None) if manifest else None,
            )

            # Persist environmental scoring context for downstream nodes / re-runs
            blackboard.blackboard_state["external_authority_connected"] = has_external_authority_connected
            blackboard.blackboard_state["live_citation_score"] = live_citation_score
            blackboard.blackboard_state["live_bench"] = live_bench
            blackboard.blackboard_state["has_schema"] = has_schema_val
            blackboard.blackboard_state["readability_score"] = readability_val

            # Calibrated Confidence
            _ws = _wspan(analysis_id, "node_honest_scoring", "confidence_engine", {"claims": len(current_claims)})
            confidence_result = self.confidence_engine.calculate_confidence(
                claims=current_claims,
                evidence_store=blackboard.evidence_store,
                pages=blackboard.pages,
                contradictions_count=len(blackboard.claim_registry.get_contradictions())
            )
            overall_scores.overall_confidence = confidence_result.confidence_score
            overall_scores.evidence_coverage = confidence_result.evidence_coverage
            _ws.done(summary=f"Confidence {confidence_result.confidence_score}", result=confidence_result)

            controller.mark_node_status("node_honest_scoring", GraphNodeStatus.COMPLETED)
            controller.log_activity("node_honest_scoring", "success", "scoring.complete", f"Honest scores computed: Overall {overall_scores.overall_score:.0f}/100 ({overall_scores.grade})")

            if await _check_pause():
                return

            # -----------------------------------------------------------------
            # Step 16: Digital Twin, Timeline & Preliminary Narrative Synthesis
            # (Unified Remediation Pack is deferred to Step 25b post-4-pillars & post-competitor analysis)
            # -----------------------------------------------------------------
            # Digital Twin & Temporal Timeline Update
            twin_key = self.domain_key(run.org_id, domain)
            if twin_key not in self.digital_twins:
                self.digital_twins[twin_key] = WebsiteDigitalTwin(
                    twin_id=f"twin_{domain.replace('.', '_')}",
                    domain=domain,
                    base_url=website_url
                )
            twin = self.digital_twins[twin_key]
            if not twin.historical_snapshots:
                twin.historical_snapshots = _prior_audit_snapshots(
                    self.repository,
                    getattr(run, "org_id", None),
                    domain,
                    analysis_id,
                )

            if twin_key not in self.timelines:
                self.timelines[twin_key] = WebsiteIntelligenceTimeline(domain)
            timeline = self.timelines[twin_key]
            timeline.record_audit(analysis_id, overall_scores, final_findings)

            # Narrative Synthesis
            _ws = _wspan(analysis_id, "node_executive_narrative", "narrative_generator", {"findings": len(final_findings)})
            narrative_data = self.narrative_gen.build_narrative(
                business_profile=blackboard.business_profile,
                findings=final_findings,
                scores=overall_scores,
                synthesizer_output=blackboard.executive_narrative
            )
            _ws.done(summary="Report narrative assembled", result=narrative_data)

            try:
                from app.domain.scoring.displayed_score import align_story_score, displayed_composite
                score_payload = {
                    "scores": overall_scores.model_dump(mode="json") if hasattr(overall_scores, "model_dump") else {},
                    "honest_scores": honest_scores.model_dump(mode="json") if hasattr(honest_scores, "model_dump") else {},
                    "geo_readiness": geo_readiness.model_dump(mode="json") if geo_readiness is not None and hasattr(geo_readiness, "model_dump") else {},
                    "ai_visibility_scorecard": (
                        ai_visibility_scorecard.model_dump(mode="json")
                        if ai_visibility_scorecard is not None and hasattr(ai_visibility_scorecard, "model_dump")
                        else None
                    ),
                    "observatory_records": list(getattr(ai_visibility_scorecard, "observatory_records", None) or []),
                }
                dossier_composite = displayed_composite(score_payload)
                if dossier_composite is not None and narrative_data.get("story_summary"):
                    narrative_data["story_summary"] = align_story_score(
                        narrative_data["story_summary"],
                        getattr(overall_scores, "overall_score", None),
                        dossier_composite,
                    )
            except Exception:
                logger.info("displayed score alignment skipped")

            # Character-Safe Copy and C-Suite WhatsApp 1-Pager
            character_copy = generate_character_safe_copy(
                blackboard.business_profile,
                website_url
            )
            blackboard.character_safe_copy = character_copy

            _root_causes = blackboard.blackboard_state.get("root_causes") or []
            _top_bottleneck = (
                blackboard.blackboard_state.get("causal_root_cause", {}).get("bottleneck", "")
                or (_root_causes[0].get("title", "") if _root_causes and isinstance(_root_causes[0], dict) else "")
            )
            wa_summary = generate_whatsapp_summary(
                domain=domain,
                honest_scores=honest_scores,
                what_to_ignore=narrative_data.get("consultant_advice_what_to_ignore", ""),
                top_bottleneck=_top_bottleneck,
                top_actions=[r.title for r in (blackboard.roadmap_7_days or [])[:3]] if getattr(blackboard, "roadmap_7_days", None) else [f.title for f in final_findings[:3]],
                report_url=website_url
            )

            # Re-sync Evidence Graph 2.0 with all evidence, findings, and claims
            blackboard.evidence_graph.populate_from_evidence_store(blackboard.evidence_store, manifest)

            # Ensure all findings carry verified FindingEvidence with real DOM selectors and SHA-256 hashes
            for f in final_findings:
                if not f.evidence and f.evidence_refs:
                    for ref in f.evidence_refs:
                        ev = blackboard.evidence_store.get(ref)
                        if ev:
                            f.evidence.append(
                                FindingEvidence(
                                    evidence_id=ev.id,
                                    url=ev.url,
                                    selector=ev.selector or "body",
                                    element=ev.selector or ev.source_type,
                                    value=str(ev.value)[:200] if ev.value is not None else "",
                                    snippet=(ev.text or "")[:200]
                                )
                            )
                            if not f.provenance_hash:
                                f.provenance_hash = ev.hash

            # Confidence follows evidence: cap each finding by its verification status and linked evidence.
            from app.domain.evidence.confidence_policy import apply_finding_confidence
            apply_finding_confidence(final_findings)

            blackboard.evidence_graph.link_findings_and_claims(final_findings, current_claims)
            from app.domain.evidence.fusion import multi_plane_fusion
            multi_plane_fusion.fuse_all_planes(
                graph=blackboard.evidence_graph,
                domain=domain,
                manifest=manifest,
                evidence_store=blackboard.evidence_store,
                observatory_records=(ai_visibility_scorecard.observatory_records if ai_visibility_scorecard else []),
            )
            graph_summary = blackboard.evidence_graph.export_graph_summary()

            from app.crawl.audit.manifest import build_run_manifest, seal_manifest
            graph_snap = blackboard.evidence_store._ensure_snapshots().put(
                source="evidence_graph",
                body=blackboard.evidence_graph.export_graph_data(),
                source_type="graph",
                media_type="application/json",
            )
            report_uuid = str(uuid.uuid4())
            telemetry_data = telemetry_tracker.get_data()
            run_manifest = build_run_manifest(
                analysis_id=analysis_id,
                website_url=website_url,
                report_id=report_uuid,
                evidence_store=blackboard.evidence_store,
                findings=final_findings,
                telemetry=telemetry_data,
                snapshots=blackboard.evidence_store.snapshots,
                evidence_graph_snapshot_id=graph_snap.snapshot_id,
                app_version=settings.APP_VERSION,
            )
            # Manifest sealing is deferred until the final report passes integrity gates.
            # The IDs are available to report assembly, but the run is not sealed yet.
            run.manifest_id = run_manifest.manifest_id
            run.report_id = report_uuid
            run.is_sealed = False

            from app.core.monitoring.visual_intelligence import visual_intelligence_engine
            visual_intel = visual_intelligence_engine.synthesize_visual_intelligence(
                domain=domain,
                business_profile=blackboard.business_profile,
                scores=overall_scores,
                honest_scores=honest_scores,
                manifest=manifest,
                findings=final_findings,
                ai_search_matrix=blackboard.ai_search_evaluations,
                commercial_evaluations=blackboard.commercial_evaluations,
                geo_readiness=geo_readiness,
                competitor_bakeoff=blackboard.competitor_bakeoff,
            )

            # Build cryptographic evidence ledger map for client verification
            evidence_ledger_map = {}
            if hasattr(blackboard, "evidence_store") and blackboard.evidence_store:
                for ev in blackboard.evidence_store.get_all():
                    evidence_ledger_map[ev.id] = {
                        "id": ev.id,
                        "source_type": ev.source_type,
                        "analyzer": ev.analyzer,
                        "url": ev.url,
                        "selector": ev.selector,
                        "text": ev.text,
                        "value": ev.value,
                        "hash": ev.hash,
                        "content_sha256": ev.content_sha256,
                        "raw_snapshot_id": ev.raw_snapshot_id,
                        "fetched_at": ev.fetched_at.isoformat() if hasattr(ev.fetched_at, "isoformat") else str(ev.fetched_at or ""),
                        "captured_at": (ev.captured_at or ev.timestamp).isoformat() if hasattr(ev.captured_at or ev.timestamp, "isoformat") else str(ev.captured_at or ev.timestamp or ""),
                        "audit_run_id": getattr(ev, "audit_run_id", None),
                        "metadata": ev.metadata or {},
                    }
            # Phase 3: seal the ledger so any later edit, insertion or removal is detectable.
            from app.domain.evidence.ledger_seal import seal_ledger
            evidence_ledger_root = seal_ledger(evidence_ledger_map) if evidence_ledger_map else ""

            # Evaluate regressions against historical cryptographic snapshots
            from app.core.monitoring.regression_detector import regression_detector
            controller.mark_node_status("node_regression_check", GraphNodeStatus.RUNNING)
            _ws = _wspan(analysis_id, "node_regression_check", "regression_detector", {"domain": domain, "historical_snapshots": len(getattr(twin, "historical_snapshots", None) or [])})
            reg_report = regression_detector.evaluate_audit_run(
                domain=domain,
                current_scores=overall_scores,
                findings=final_findings,
                evidence_ledger=evidence_ledger_map,
                snapshot_id=graph_snap.snapshot_id,
                historical_snapshots=twin.historical_snapshots,
            )
            twin.historical_snapshots = reg_report.historical_timeline
            _ws.done(summary="Regression check complete", result=reg_report)
            controller.mark_node_status("node_regression_check", GraphNodeStatus.COMPLETED)

            # Run Visual UX Inspection across Desktop, Tablet, and Mobile viewports
            from app.cro.visual_ux_tester import visual_ux_tester
            controller.mark_node_status("node_cro_visual_ux", GraphNodeStatus.RUNNING)
            _ws = _wspan(analysis_id, "node_cro_visual_ux", "visual_ux", {"website_url": website_url})
            visual_ux_rep = visual_ux_tester.inspect_website_visual_ux(
                domain=domain,
                website_url=website_url,
                dom_evidence=evidence_ledger_map,
            )
            _ws.done(summary="Visual UX inspected across desktop, tablet and mobile", result=visual_ux_rep)
            controller.mark_node_status("node_cro_visual_ux", GraphNodeStatus.COMPLETED)

            # Synthesize Lifecycle Revenue Intelligence with genuine provider connection states
            from app.connectors.lifecycle_revenue import lifecycle_service
            coverage_rows = external_authority_payload.get("coverage", [])
            gsc_conn = any(
                (isinstance(c, dict) and c.get("provider") == "google_search_console" and c.get("status") == "CONNECTED")
                for c in coverage_rows
            )
            ga4_conn = any(
                (isinstance(c, dict) and c.get("provider") == "google_analytics_4" and c.get("status") == "CONNECTED")
                for c in coverage_rows
            )
            crm_conn = any(
                isinstance(c, dict)
                and str(c.get("provider") or "").lower() in {"crm", "hubspot", "salesforce"}
                and c.get("status") == "CONNECTED"
                for c in coverage_rows
            )
            controller.mark_node_status("node_lifecycle_revenue", GraphNodeStatus.RUNNING)
            _ws = _wspan(analysis_id, "node_lifecycle_revenue", "lifecycle", {"gsc_connected": gsc_conn, "ga4_connected": ga4_conn, "crm_connected": crm_conn})
            lifecycle_rep = lifecycle_service.synthesize_lifecycle_intelligence(
                domain=domain,
                gsc_connected=gsc_conn,
                ga4_connected=ga4_conn,
                crm_connected=crm_conn,
            )
            _ws.done(summary="Lifecycle revenue signals synthesised", result=lifecycle_rep)
            controller.mark_node_status("node_lifecycle_revenue", GraphNodeStatus.COMPLETED)

            # Synthesize first-class Evidence Taxonomy & Epistemic Hierarchy report
            from app.domain.evidence.taxonomy import generate_evidence_taxonomy_report
            evidence_taxonomy_rep = generate_evidence_taxonomy_report(
                findings=final_findings,
                evidence_ledger=evidence_ledger_map,
                sample_size=len(blackboard.pages or []),
            )

            # Synthesize per-engine AI evaluations
            from app.geo.per_engine_evaluator import evaluate_per_engine_ai
            per_engine_geo_rep = evaluate_per_engine_ai(
                pages=eval_pages,
                manifest=manifest,
                profile=blackboard.business_profile,
                website_url=website_url
            )

            # Layer 3 — Derived Intelligence Engine evaluation
            from app.domain.evidence.derived import DerivedIntelligenceEngine
            derived_engine = DerivedIntelligenceEngine()
            derived_intel_metrics = derived_engine.compute_all(blackboard.evidence_store, manifest)

            # 100 Dynamic Sandbox Questions & KIE Knowledge Graph already executed in Stage 3
            # (before PageIntelligenceAgent copywriting & Adversarial Critic).

            try:
                from app.connectors.google.google_report import collect_google_performance
                # Already fetched before the live-data specialists; fetch only if that step was skipped.
                google_performance = blackboard.blackboard_state.get("google_performance") or collect_google_performance(domain, org_id=run.org_id)
            except Exception:
                logger.info("google performance seal skipped")
                google_performance = {
                    "search_console": {
                        "state": "FETCH_FAILED",
                        "source": "google_search_console",
                        "notice": "Google Search Console could not be retrieved. No clicks or impressions are shown.",
                    },
                    "analytics": {
                        "state": "FETCH_FAILED",
                        "source": "google_analytics_4",
                        "notice": "Google Analytics could not be retrieved. No sessions are shown.",
                    },
                }

            # Visitor behaviour (PostHog heatmaps, Microsoft Clarity) from the org's own connected tools.
            behavior_analytics = None
            try:
                from app.connectors.behavior import collect_behavior_analytics
                behavior_analytics = await asyncio.to_thread(
                    collect_behavior_analytics,
                    run.org_id,
                    [str(getattr(p, "url", "") or "") for p in (manifest.pages or [])],
                )
            except Exception as exc:
                logger.info("behavior analytics skipped: %s", exc)

            conversion_intel_payload: Optional[Dict[str, Any]] = None
            try:
                from app.cro import build_cro_intelligence
                from app.cro.analyzer import evaluate_conversion_journey
                competitor_domains = []
                if competitor_seo_parity_rep is not None:
                    for competitor in getattr(competitor_seo_parity_rep, "competitors", []) or []:
                        if not getattr(competitor, "is_target", False) and getattr(competitor, "domain", None):
                            competitor_domains.append(competitor.domain)

                # Conversion lab (§6.1-§6.7): static discovery on every page, live Playwright tests on the
                # most important ones. Safe by construction: mutating requests and analytics collection are
                # blocked, and form submit probes run with every request blocked.
                cro_browser_summary: Optional[Dict[str, Any]] = None
                _cro_lab_span = None
                if (effective_pillars is None or "cro" in effective_pillars) and eval_pages:
                    controller.mark_node_status("node_cro_conversion_lab", GraphNodeStatus.RUNNING)
                    _cro_lab_span = _wspan(analysis_id, "node_cro_conversion_lab", "conversion_lab", {"pages": len(eval_pages)})
                if (effective_pillars is None or "cro" in effective_pillars) and eval_pages:
                    try:
                        from app.core.config import data_path
                        from app.cro.conversion_intelligence import build_conversion_intelligence
                        from app.cro.conversion_lab import merge_static, run_lab, static_page_result

                        raw_map = getattr(blackboard, "raw_html_map", None) or {}
                        status_by_url = {
                            str(getattr(p, "url", "")).split("#")[0].rstrip("/"): int(getattr(p, "status_code", 200) or 200)
                            for p in eval_pages if getattr(p, "url", None)
                        }
                        page_by_url = {getattr(p, "url", ""): p for p in eval_pages if getattr(p, "url", None)}
                        statics = {}
                        for pg in eval_pages[:25]:
                            html = raw_map.get(pg.url) or getattr(pg, "raw_html", None) or getattr(pg, "rendered_html", None) or ""
                            if html:
                                statics[pg.url] = static_page_result(html, pg, status_by_url)
                        # Live candidates: the homepage, then pages with lead forms or commercial routes.
                        ranked = sorted(statics.values(), key=lambda r: (
                            0 if r.url == eval_pages[0].url else 1,
                            -sum(1 for f in r.forms if f.purpose not in ("search", "login", "other")),
                            -len(r.actions)))
                        live_urls = [r.url for r in ranked[:3]] or [eval_pages[0].url]
                        run_live = (not os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("DRISTIK_CRO_BROWSER_IN_TESTS") == "1")
                        labs = dict(statics)
                        if run_live:
                            from app.core.security.ssrf import is_safe_url
                            from app.crawl.browser import BrowserRenderService

                            from app.cro.conversion_lab import login_state, persist_artifacts

                            org_key = str(getattr(run, "org_id", None) or "default")
                            # An org admin's explicit, unexpired authorisation enables real sandbox
                            # submissions and logged-in testing; without one every probe stays blocked.
                            lab_auth = None
                            try:
                                from app.cro.lab_store import get_lab_store
                                lab_auth = get_lab_store().active_for(org_key, domain)
                            except Exception as auth_err:
                                logger.info("CRO test authorization unavailable: %s", type(auth_err).__name__)
                            guard = lambda u: bool(is_safe_url(u)[0])  # noqa: E731
                            art_dir = data_path("cro_artifacts", analysis_id)
                            browser = await BrowserRenderService.get_browser() if BrowserRenderService.is_available() else None
                            if browser is not None:
                                for lu in live_urls:
                                    try:
                                        lab = await asyncio.wait_for(run_lab(
                                            browser, lu,
                                            viewports=("desktop", "mobile"),
                                            artifact_dir=art_dir,
                                            url_guard=guard,
                                            authorization=lab_auth,
                                            record_video=True,
                                        ), timeout=120.0)
                                        persist_artifacts(lab, org_key, analysis_id)
                                        labs[lu] = merge_static(lab, page_by_url.get(lu), status_by_url)
                                    except Exception as lab_err:
                                        logger.info("conversion lab skipped for %s: %s", lu, type(lab_err).__name__)
                                # Logged-in paths: only with an authorised test account.
                                if lab_auth and lab_auth.get("post_login_urls"):
                                    state, login_detail = await login_state(browser, lab_auth, url_guard=guard)
                                    logger.info("CRO login journey: %s", login_detail)
                                    for lu in (lab_auth.get("post_login_urls") or [])[:3] if state else []:
                                        try:
                                            lab = await asyncio.wait_for(run_lab(
                                                browser, lu, viewports=("desktop",), artifact_dir=art_dir, url_guard=guard,
                                                authorization=lab_auth, storage_state=state, record_video=True,
                                            ), timeout=120.0)
                                            persist_artifacts(lab, org_key, analysis_id)
                                            labs[f"{lu}#logged_in"] = merge_static(lab, page_by_url.get(lu), status_by_url)
                                        except Exception as lab_err:
                                            logger.info("logged-in lab skipped for %s: %s", lu, type(lab_err).__name__)
                        prev_cro = None
                        try:
                            from app.aeo.analytics_history import aeo_analytics_history_store
                            prev_rows = [r for r in aeo_analytics_history_store.get_domain_history(domain, limit=500)
                                         if r.get("formula_version") == "cro-conversion-v1"]
                            prev_cro = prev_rows[-1]["scorecard"] if prev_rows else None
                        except Exception:
                            prev_cro = None
                        # Tag Manager: inspect the published container(s) the pages load.
                        measurement_cov = None
                        try:
                            from app.cro.gtm_inspector import container_ids, fetch_and_parse, measurement_coverage
                            ids = {"gtm": set(), "ga4": set()}
                            for pg in eval_pages[:25]:
                                html = raw_map.get(pg.url) or getattr(pg, "raw_html", None) or ""
                                found = container_ids(html)
                                ids["gtm"].update(found["gtm"])
                                ids["ga4"].update(found["ga4"])
                            containers = [fetch_and_parse(cid) for cid in sorted(ids["gtm"])[:3]] if run_live else [
                                {"container_id": cid, "status": "NOT_FETCHED"} for cid in sorted(ids["gtm"])]
                            ga_channel = google_performance.get("analytics") if isinstance(google_performance, dict) else None
                            measurement_cov = measurement_coverage(
                                containers, sorted(ids["ga4"]),
                                lead_forms=sum(1 for r in labs.values() for f in r.forms if f.purpose not in ("search", "login", "other")),
                                cta_actions=sum(1 for r in labs.values() for a in r.actions if a.element in ("a", "button")),
                                ga4_events_seen=list(((ga_channel or {}).get("events") or {}).keys()),
                            )
                        except Exception as gtm_err:
                            logger.info("GTM inspection skipped: %s", type(gtm_err).__name__)
                        conversion_intel_payload = build_conversion_intelligence(
                            list(labs.values()), pages=eval_pages,
                            analytics=google_performance.get("analytics") if isinstance(google_performance, dict) else None,
                            previous=prev_cro,
                            measurement=measurement_cov,
                        )
                        try:
                            from app.aeo.analytics_history import aeo_analytics_history_store
                            aeo_analytics_history_store.record_snapshot(
                                f"{analysis_id}:cro", domain,
                                {"conversion_rate_pct": conversion_intel_payload["funnel"]["conversion_rate_pct"],
                                 "issues_by_evidence_level": conversion_intel_payload["issues_by_evidence_level"]},
                                formula_version="cro-conversion-v1",
                            )
                        except Exception:
                            pass
                        try:
                            from app.cro.conversion_intelligence import conversion_findings
                            new_f = conversion_findings(conversion_intel_payload)
                            known = {getattr(x, "finding_id", None) for x in final_findings}
                            final_findings.extend(f for f in new_f if f.finding_id not in known)
                            blackboard.findings = final_findings
                        except Exception as cf_err:
                            logger.info("conversion findings skipped: %s", type(cf_err).__name__)
                        live_done = conversion_intel_payload["pages_tested_live"]
                        cro_browser_summary = {
                            "rendered_pages": len(live_done),
                            "interaction_tests_executed": sum(len(t) for t in conversion_intel_payload["transcripts"].values()),
                            "journey_execution_status": "EXECUTED_SAFE_MODE" if live_done else "STATIC_DOM_ONLY",
                            # Rendered measurements (CTA placement, tap targets, console errors, axe) for the CRO rules.
                            "conversion_intelligence": conversion_intel_payload,
                        }
                    except Exception as cro_lab_err:
                        logger.info("conversion lab failed open: %s", type(cro_lab_err).__name__)

                rebuilt_cro_intel = build_cro_intelligence(
                    pages=eval_pages,
                    raw_html_map=getattr(blackboard, "raw_html_map", None),
                    business_profile=blackboard.business_profile,
                    analytics=google_performance.get("analytics") if isinstance(google_performance, dict) else None,
                    search_console=google_performance.get("search_console") if isinstance(google_performance, dict) else None,
                    wcag=wcag_audit_rep,
                    competitor_domains=competitor_domains,
                    discovered_urls=getattr(manifest, "total_pages_discovered", None) if manifest else None,
                    browser_tests=cro_browser_summary,
                ).model_dump()
                journey_eval = evaluate_conversion_journey(eval_pages, blackboard.business_profile)
                existing_cro_intel = (
                    dict(cro_audit_rep.intelligence)
                    if isinstance(getattr(cro_audit_rep, "intelligence", None), dict)
                    else {}
                )
                merged_cro_intel = {**existing_cro_intel, **rebuilt_cro_intel}
                merged_cro_intel["conversion_journey"] = journey_eval
                merged_cro_intel["journey_stages"] = journey_eval["journey_stages"]
                merged_cro_intel["dropoff_friction_points"] = journey_eval["dropoff_friction_points"]
                cro_audit_rep.intelligence = merged_cro_intel
            except Exception as cro_intel_err:
                logger.info("CRO intelligence rebuild kept the pre-analytics snapshot: %s", cro_intel_err)

            _cro_lab_span = locals().get("_cro_lab_span")
            if _cro_lab_span is not None:
                _cro_lab_span.done(summary="Conversion lab finished", result=locals().get("cro_browser_summary"))
                controller.mark_node_status("node_cro_conversion_lab", GraphNodeStatus.COMPLETED)
            else:
                controller.mark_node_status("node_cro_conversion_lab", GraphNodeStatus.SKIPPED)

            # Pre-synthesize chapter narratives for enterprise audit book
            chapter_narratives_map: Dict[str, Dict[str, Any]] = {}
            controller.mark_node_status("node_report_documents", GraphNodeStatus.RUNNING)
            _book_ws = _wspan(analysis_id, "node_report_documents", "book_narratives", {"findings": len(final_findings)})
            try:
                from app.reports.agentic_chapter_synthesizer import AgenticChapterSynthesizer
                from app.seo.reporting.seo_book_renderer import CORE_CHAPTERS, AGENT_ROUTING_MAP

                synth_book = {
                    "domain": domain,
                    "pages": eval_pages,
                    "business_profile": blackboard.business_profile,
                }
                ch_sem = asyncio.Semaphore(4)

                async def _synth_ch(ch_idx: int, ch: Dict[str, Any]):
                    ch_num = f"{ch_idx + 3:02d}"
                    ch_agent_ids = {aid for aid, cid in AGENT_ROUTING_MAP.items() if cid == ch["id"]}
                    ch_findings = [
                        f for f in final_findings
                        if (getattr(f, "agent_id", None) in ch_agent_ids) or (getattr(f, "routed_to", None) == ch["id"])
                    ]
                    async with ch_sem:
                        narr = await AgenticChapterSynthesizer.synthesize_chapter_narrative_ai(
                            book=synth_book,
                            number=ch_num,
                            section=ch,
                            findings=ch_findings,
                            is_geo=False,
                            client=getattr(model_router, "client", None),
                            tier_id=tier_id,
                        )
                    return ch["id"], ch_num, narr

                from app.core.inference.llm_client import report_batch_mode

                # REPORTS_VIA_BATCH: book chapters are generated through Message Batches at half price.
                with report_batch_mode():
                    ch_results = await asyncio.gather(*[_synth_ch(i, ch) for i, ch in enumerate(CORE_CHAPTERS)])
                for ch_id, ch_num, narr in ch_results:
                    chapter_narratives_map[ch_id] = narr
                    chapter_narratives_map[ch_num] = narr
            except Exception as ch_synth_err:
                logger.info("Chapter narratives pre-synthesis note: %s", ch_synth_err)
            _book_ws.done(summary=f"{len(chapter_narratives_map) // 2} chapter narratives", status="completed" if chapter_narratives_map else "partial")

            from app.reports.evidence_ledger import merge_finding_evidence
            merge_finding_evidence(evidence_ledger_map, final_findings)
            if evidence_ledger_map:
                # Finding evidence merged after the first seal is part of the report, not tampering.
                from app.domain.evidence.ledger_seal import seal_new_entries
                evidence_ledger_root = seal_new_entries(evidence_ledger_map)

            # -----------------------------------------------------------------
            # Step 25b: Unified Remediation Pack & Multi-Pillar Action Roadmap
            # (Generated strictly AFTER SEO, GEO, AEO, CRO and Competitors are understood by AI)
            # -----------------------------------------------------------------
            controller.mark_node_status("node_code_patch_pack", GraphNodeStatus.RUNNING)
            controller.log_activity(
                "node_code_patch_pack",
                "running",
                "patches.start",
                "Synthesizing unified remediation pack across SEO, GEO, AEO, CRO, and Competitor insights..."
            )

            all_strategic_findings = list(final_findings)
            if hasattr(blackboard, "competitor_findings") and blackboard.competitor_findings:
                for cf in blackboard.competitor_findings:
                    if cf not in all_strategic_findings:
                        all_strategic_findings.append(cf)

            competitor_ctx = {
                "parity_matrix": competitor_seo_parity_rep if "competitor_seo_parity_rep" in locals() else None,
                "bakeoff": getattr(blackboard, "competitor_bakeoff", None),
                "domains": competitor_domains if "competitor_domains" in locals() else [],
            }

            from app.remediation.ai_remediation_synthesizer import AiRemediationSynthesizer
            from app.remediation.patch_engine import patch_engine

            controller.mark_node_status("node_ai_remediation", GraphNodeStatus.RUNNING)
            _ws = _wspan(analysis_id, "node_ai_remediation", "ai_remediation", {"findings": len(all_strategic_findings), "pages": len(eval_pages or []), "competitors": competitor_ctx.get("domains")})
            ai_remediator = AiRemediationSynthesizer(model_router)
            ai_code_patches, ai_rem_patches = [], []
            if tier_features.remediation_mode in ("ai_patch_pack", "ai_pr_sync"):
                ai_code_patches, ai_rem_patches = await ai_remediator.synthesize_patches(
                    findings=all_strategic_findings,
                    business_profile=blackboard.business_profile,
                    website_url=website_url,
                    pages=eval_pages,
                    page_reports=getattr(blackboard, "page_reports", None),
                    competitor_context=competitor_ctx,
                )

            _ws.done(summary=f"{len(ai_code_patches)} AI code patches, {len(ai_rem_patches)} AI remediation patches", result={"code_patches": [p.title for p in ai_code_patches[:20]], "remediation_patches": len(ai_rem_patches)})
            _ws = _wspan(analysis_id, "node_ai_remediation", "remediation_planner", {"findings": len(all_strategic_findings)})
            remediation_plan = self.remediation_planner.build_remediation_plan(
                findings=all_strategic_findings,
                business_profile=blackboard.business_profile,
                target_url=website_url,
                pages=eval_pages,
                competitor_context=competitor_ctx,
            )
            # AI-synthesized tech-stack-aware patches take priority; append deterministic fallback patches for uncovered targets
            _ws.done(summary=f"{len(remediation_plan.patches)} deterministic patches", result=remediation_plan)
            controller.mark_node_status("node_ai_remediation", GraphNodeStatus.COMPLETED, output_summary=f"{len(ai_code_patches)} AI patches")
            seen_cp_titles = {p.title.strip().lower() for p in ai_code_patches}
            merged_code_patches = list(ai_code_patches) + [
                p for p in remediation_plan.patches if p.title.strip().lower() not in seen_cp_titles
            ]
            remediation_plan.patches = merged_code_patches
            blackboard.code_patches = merged_code_patches

            _ws = _wspan(analysis_id, "node_code_patch_pack", "patch_engine", {"findings": len(all_strategic_findings)})
            det_remediation_patches = patch_engine.generate_patches(
                findings=all_strategic_findings,
                business_profile=blackboard.business_profile,
                website_url=website_url,
                commercial_evals=getattr(blackboard, "commercial_evaluations", None),
                pages=eval_pages,
                resolved_entity=blackboard.resolved_entity,
                competitor_context=competitor_ctx,
            )
            try:
                from app.remediation.learning import learn

                det_remediation_patches = learn(det_remediation_patches, getattr(run, "org_id", None))
            except Exception:
                pass
            seen_rp_fids = {(p.finding_id, p.target_file) for p in ai_rem_patches}
            remediation_patches = list(ai_rem_patches) + [
                p for p in det_remediation_patches if (p.finding_id, p.target_file) not in seen_rp_fids
            ]
            blackboard.remediation_patches = remediation_patches
            _ws.done(summary=f"{len(merged_code_patches)} code patches, {len(remediation_patches)} remediation patches", result={"code_patches": [p.title for p in merged_code_patches[:25]]})

            controller.mark_node_status("node_code_patch_pack", GraphNodeStatus.COMPLETED)
            controller.log_activity(
                "node_code_patch_pack",
                "success",
                "patches.complete",
                f"Generated {len(merged_code_patches)} code patches ({len(ai_code_patches)} AI) and {len(remediation_patches)} remediation patches"
            )

            controller.mark_node_status("node_action_roadmap", GraphNodeStatus.RUNNING)
            _ws = _wspan(analysis_id, "node_action_roadmap", "roadmap_ai", {"findings": len(all_strategic_findings)})
            ai_roadmap_res = await ai_remediator.synthesize_roadmap(
                findings=all_strategic_findings,
                business_profile=blackboard.business_profile,
                website_url=website_url,
                narrative=blackboard.executive_narrative,
            )
            if ai_roadmap_res is not None:
                r7, r30, r90, top_10_plan = ai_roadmap_res
                _ws.done(summary="AI roadmap written", result={"7_days": r7, "30_days": r30, "90_days": r90, "top_10": top_10_plan})
            else:
                _ws.skip("AI roadmap unavailable; deterministic roadmap builder used")
                _ws = _wspan(analysis_id, "node_action_roadmap", "roadmap_builder", {"findings": len(all_strategic_findings)})
                r7, r30, r90 = self.roadmap_builder.build_roadmap(all_strategic_findings, blackboard.executive_narrative)
                top_10_plan = self.roadmap_builder.build_top_10_actions(
                    all_strategic_findings,
                    blackboard.business_profile,
                    honest_scores if honest_scores is not None else overall_scores,
                    blackboard.executive_narrative,
                    crawl_summary=manifest.crawl_health if manifest else None,
                )
            blackboard.roadmap_7_days = r7
            blackboard.roadmap_30_days = r30
            blackboard.roadmap_90_days = r90
            _ws.done(summary=f"Roadmap: {len(r7 or [])}/{len(r30 or [])}/{len(r90 or [])} items (7/30/90 days)", result={"top_10": top_10_plan})
            controller.mark_node_status("node_action_roadmap", GraphNodeStatus.COMPLETED, output_summary=f"{len(r7 or [])}/{len(r30 or [])}/{len(r90 or [])} roadmap items")

            if "twin" in locals() and twin is not None:
                twin.update_from_mission(
                    blackboard.business_profile,
                    blackboard.pages,
                    overall_scores,
                    all_strategic_findings,
                    remediation_plan.patches,
                )

            controller.mark_node_status("node_final_report_assembly", GraphNodeStatus.RUNNING)
            controller.log_activity("node_final_report_assembly", "running", "report.assemble", "Assembling executive report and enforcing Validation Gate...")

            aeo_intelligence_rep = None
            try:
                from app.aeo.intelligence import run_aeo_intelligence_suite
                bp = blackboard.business_profile
                aeo_products = (list(getattr(bp, "products", None) or []) + list(getattr(bp, "services", None) or [])) if bp else []
                # Live answers only. blackboard.ai_search_evaluations are SIMULATED answers from
                # the simulator worker and must never be presented as live answer-engine tests.
                live_log = list(getattr(ai_visibility_scorecard, "query_log", None) or []) if ai_visibility_scorecard else []
                tested_queries = [
                    {
                        "question_id": row.get("query_id") or f"Q-{idx + 1:03d}",
                        "question": row.get("query") or "",
                        "surface": row.get("engine") or row.get("engine_id") or "",
                        "response": row.get("answer") or "",
                        "citations": list(row.get("citations") or []),
                    }
                    for idx, row in enumerate(live_log)
                    if row.get("answer")
                ]
                aeo_intelligence_rep = run_aeo_intelligence_suite(
                    domain=domain,
                    brand_name=(getattr(bp, "business_name", None) if bp else None) or domain,
                    category=(getattr(bp, "industry", None) or getattr(bp, "niche", None) or "") if bp else "",
                    pages=(manifest.pages if manifest and getattr(manifest, "pages", None) else blackboard.pages),
                    products=aeo_products or None,
                    tested_queries=tested_queries or None,
                )
                # §5.2-§5.6: question universe, intent, canonical answer URL, answer quality,
                # live question-level results and run-to-run coverage.
                try:
                    from app.aeo.question_intelligence import (
                        build_question_intelligence, load_previous_snapshot, record_question_snapshot,
                    )
                    gsc_channel = (google_performance or {}).get("search_console") if isinstance(google_performance, dict) else None
                    gsc_queries = list((gsc_channel or {}).get("queries") or []) if str((gsc_channel or {}).get("state", "")).upper() == "MEASURED" else []
                    q_intel = build_question_intelligence(
                        (manifest.pages if manifest and getattr(manifest, "pages", None) else blackboard.pages) or [],
                        brand=(getattr(bp, "business_name", None) if bp else None) or domain,
                        profile=bp,
                        question_graph=getattr(geo_readiness, "question_graph_50", None) if geo_readiness else None,
                        search_queries=gsc_queries,
                        query_log=live_log,
                        referral=blackboard.blackboard_state.get("ai_referral_analytics"),
                        previous=load_previous_snapshot(domain),
                    )
                    record_question_snapshot(analysis_id, domain, q_intel)
                    if isinstance(aeo_intelligence_rep, dict):
                        aeo_intelligence_rep["question_intelligence"] = q_intel.model_dump(mode="json")
                except Exception as q_err:
                    logger.warning("AEO question intelligence failed for %s: %s", analysis_id, type(q_err).__name__)
            except Exception as aeo_intel_err:
                logger.warning("AEO intelligence suite failed for %s: %s", analysis_id, type(aeo_intel_err).__name__)

            cro_intel_payload = None
            if (effective_pillars is None or "cro" in effective_pillars) and getattr(tier_features, "ai_depth_mode", None) != "deterministic_only":
                try:
                    from app.orchestration.cro_intelligence import build_cro_intelligence
                    _cbrief = blackboard.blackboard_state.get("business_brief")
                    if not _cbrief:
                        from app.orchestration.finding_ai import build_business_brief
                        _cbrief = await build_business_brief(model_router, blackboard.business_profile, list(eval_pages or []),
                                                             website_url, getattr(blackboard, "site_facts", None) or {})
                    cro_intel_payload = await build_cro_intelligence(
                        model_router=model_router,
                        pages=eval_pages,
                        website_url=website_url,
                        brief=_cbrief or {},
                        conversion_intelligence=conversion_intel_payload,
                        cro_audit=cro_audit_rep,
                        visual_ux=visual_ux_rep,
                        seo_intelligence=blackboard.blackboard_state.get("seo_intelligence"),
                        site_facts=getattr(blackboard, "site_facts", None) or {},
                    )
                except Exception as cro_err:  # noqa: BLE001 - the audit must continue without it
                    logger.warning("CRO intelligence failed: %s", cro_err, exc_info=True)
                    cro_intel_payload = {"version": "cro_intelligence.v1", "status": "failed", "error": str(cro_err)[:300]}

            search_demand_payload = None
            try:
                from app.seo.search_demand import seal_search_demand
                search_demand_payload = seal_search_demand(
                    blackboard,
                    google_performance,
                    tier_locked=not bool(getattr(tier_features, "enable_ga4_gsc", False)),
                )
            except Exception:
                logger.info("search demand seal skipped")
                search_demand_payload = None

            report = ExecutiveReport(
                chapter_narratives=chapter_narratives_map,
                report_id=report_uuid,
                analysis_id=analysis_id,
                org_id=run.org_id,
                workspace_id=run.workspace_id,
                manifest_id=run_manifest.manifest_id,
                sealed_evidence_snapshot_id=graph_snap.snapshot_id,
                evidence_ledger=evidence_ledger_map,
                regression_report=reg_report,
                evidence_taxonomy=evidence_taxonomy_rep,
                visual_ux=visual_ux_rep,
                lifecycle_revenue=lifecycle_rep,
                website_url=website_url,
                domain=domain,
                generated_at=datetime.now(timezone.utc).strftime("%B %d, %Y - %H:%M UTC"),
                business_profile=blackboard.business_profile,
                resolved_entity=blackboard.resolved_entity,
                scores=overall_scores,
                honest_scores=honest_scores,
                geo_readiness=geo_readiness,
                ai_visibility_scorecard=ai_visibility_scorecard,
                agent_readiness=agent_readiness,
                aeo_intelligence=aeo_intelligence_rep,
                commercial_evaluations=blackboard.commercial_evaluations,
                dynamic_sandbox_evaluations=getattr(blackboard, "dynamic_sandbox_evaluations", []),
                kie_graph_summary=kie_summary,
                five_dimension_ai_visibility=five_dim_visibility,
                competitor_bakeoff=blackboard.competitor_bakeoff,
                character_safe_copy=character_copy,
                whatsapp_summary=wa_summary,
                evidence_graph=graph_summary,
                story_summary=narrative_data["story_summary"],
                what_site_gets_right=narrative_data["what_site_gets_right"],
                what_is_holding_it_back=narrative_data["what_is_holding_it_back"],
                primary_strategic_opportunity=narrative_data["primary_strategic_opportunity"],
                consultant_advice_what_to_ignore=narrative_data["consultant_advice_what_to_ignore"],
                three_way_comparison=narrative_data["three_way_comparison"],
                ai_search_matrix=blackboard.ai_search_evaluations,
                findings=final_findings,
                claims=current_claims,
                code_patches=remediation_plan.patches,
                remediation_patches=getattr(blackboard, "remediation_patches", []),
                exploratory_hypotheses=narrative_data.get("exploratory_hypotheses", []),
                hypotheses_matrix=self.hypothesis_engine.build_hypotheses_matrix(
                    hypotheses=evaluated_hypotheses,
                    claims=current_claims,
                    exploratory_hypotheses=narrative_data.get("exploratory_hypotheses", []),
                    google_performance=google_performance,
                ),
                scoring_rubric_version="enterprise_web_intel_v4",
                roadmap_7_days=r7,
                roadmap_30_days=r30,
                roadmap_90_days=r90,
                top_10_actions=top_10_plan,
                telemetry=telemetry_data,
                crawl_manifest=manifest,
                page_reports=blackboard.page_reports,
                page_reports_unavailable_reason=(
                    None
                    if blackboard.page_reports
                    else (
                        "SEO pillar was not selected for this audit, so per-page reports were not generated."
                        if effective_pillars is not None and "seo" not in effective_pillars
                        else "Per-page copywriting is disabled for this audit tier (copywriting_page_cap=0)."
                        if tier_features.copywriting_page_cap == 0
                        else f"Page intelligence ran over {len(manifest.pages)} crawled page(s) but produced 0 page reports "
                        "(no crawled pages, or the AI provider returned no usable output)."
                    )
                ),
                crawl_summary={
                    "total_pages_crawled": len(manifest.pages),
                    "total_pages_discovered": manifest.total_pages_discovered,
                    "sitemap_found": manifest.sitemap_found,
                    "sitemap_url": manifest.sitemap_url,
                    "robots_txt_found": manifest.robots_txt_found,
                    "avg_ttfb_ms": manifest.crawl_health.get("avg_ttfb_ms", page_ev.ttfb_ms if page_ev else 0),
                    "total_words": manifest.crawl_health.get("total_words_across_site", page_ev.word_count if page_ev else 0),
                    "duplicate_titles_count": manifest.crawl_health.get("duplicate_titles_count", 0),
                    "duplicate_descriptions_count": manifest.crawl_health.get("duplicate_descriptions_count", 0),
                    "missing_h1_count": manifest.crawl_health.get("missing_h1_count", 0),
                    "broken_links_count": manifest.crawl_health.get("broken_links_count", 0),
                    "page_breakdown": manifest.crawl_health.get("page_breakdown", []),
                    "evidence_graph_nodes": len(blackboard.evidence_graph.nodes),
                    "evidence_graph_edges": len(blackboard.evidence_graph.edges),
                    "sha256_verified_nodes": graph_summary.get("sha256_verified_nodes", 0),
                    "dom_selectors_count": graph_summary.get("dom_selectors_count", 0),
                    "evidence_gaps_count": len(evidence_gaps),
                    "growth_opportunities_count": len(opportunities),
                    "root_cause_bottlenecks_count": len(causal_diagnostic_chains),
                    "page_reports_count": len(blackboard.page_reports),
                },
                agent_execution_trace=blackboard.execution_trace,
                semantic_business=blackboard.semantic_business,
                contradictions=blackboard.identity_contradictions,
                visual_intelligence=visual_intel,
                meta_rollup=meta_rollup_rep,
                heading_hierarchy=heading_hierarchy_rep,
                host_and_redirects=host_and_redirects_rep,
                click_depth=click_depth_rep,
                orphan_pages=orphan_pages_rep,
                anchor_text_audit=anchor_text_audit_rep,
                form_audit=form_audit_rep,
                cro_audit=cro_audit_rep,
                conversion_intelligence=conversion_intel_payload,
                media_assets=media_assets_rep,
                per_engine_geo=per_engine_geo_rep,
                security_audit=security_audit_rep,
                schema_validation=schema_validation_rep,
                canonical_audit=canonical_audit_rep,
                http_status_breakdown=http_status_rep,
                competitor_seo_parity=competitor_seo_parity_rep,
                wcag_audit=wcag_audit_rep,
                external_authority=external_authority_payload,
                google_performance=google_performance,
                behavior_analytics=behavior_analytics,
                search_demand=search_demand_payload,
                causal_diagnostic_chains=causal_diagnostic_chains,
                observatory_records=(ai_visibility_scorecard.observatory_records if ai_visibility_scorecard else []),
                competitive_evidence_graph=comp_graph_res.model_dump(),
                competitive_report=comp_report_obj.model_dump(),
                indexation_intelligence=indexation_rollup_rep,
                local_seo=local_seo_rep,
                international_seo=intl_seo_rep,
                topical_authority=topical_auth_rep,
                ecommerce_seo=ecom_seo_rep,
                serp_appearance=serp_app_rep,
                derived_intelligence=derived_intel_metrics,
                geo_benchmark_report=geo_bench_report,
                ai_citation_dashboard=ai_citation_dash,
                deterministic_verifications=dict(blackboard.blackboard_state.get("deterministic_verifications") or {}),
                coverage_ledger=blackboard.blackboard_state.get("coverage_ledger"),
                growth_opportunities=list(blackboard.blackboard_state.get("opportunities") or []),
                evidence_gaps=list(blackboard.blackboard_state.get("evidence_gaps") or []),
                seo_intelligence=blackboard.blackboard_state.get("seo_intelligence"),
                geo_aeo_intelligence=blackboard.blackboard_state.get("geo_aeo_intelligence"),
                cro_intelligence=cro_intel_payload,
                finding_quality=blackboard.blackboard_state.get("finding_quality"),
            )

            # Phase 2 — Build Claim Ledger with strict source provenance
            from app.domain.evidence.claim_ledger import ClaimLedgerBuilder
            ledger_builder = ClaimLedgerBuilder(run_id=analysis_id)
            controller.mark_node_status("node_claim_ledger", GraphNodeStatus.RUNNING)
            _ws = _wspan(analysis_id, "node_claim_ledger", "claim_ledger", {"findings": len(getattr(report, "findings", None) or [])})
            report.claim_ledger = ledger_builder.build_ledger(
                report=report,
                store=blackboard.evidence_store,
                derived_metrics=derived_intel_metrics,
            )
            _ws.done(summary="Claim ledger built", result=report.claim_ledger)
            controller.mark_node_status("node_claim_ledger", GraphNodeStatus.COMPLETED)

            # -------------------------------------------------------------
            # Stage 4A: Page-Level Dossiers & Assessment Compilation
            # -------------------------------------------------------------
            try:
                from app.crawl.audit.page_analysis import PageLevelAnalysisEngine
                report.page_level_assessments = PageLevelAnalysisEngine.compile_page_assessments(
                    pages=manifest.pages,
                    report=report,
                    manifest=manifest,
                )
            except Exception as pe_err:
                logger.warning("PageLevelAnalysisEngine assessment compilation error: %s", pe_err)

            # -------------------------------------------------------------
            # Stage 4B: Diagnostic Coverage Matrix (20-Chapter Inventory)
            # -------------------------------------------------------------
            try:
                from app.crawl.audit.diagnostic_inventory import DiagnosticInventoryEngine
                report.diagnostic_inventory = DiagnosticInventoryEngine.build_inventory(
                    report=report,
                    manifest=manifest,
                    eval_pages=manifest.pages,
                )
            except Exception as diag_err:
                logger.warning("DiagnosticInventoryEngine compilation error: %s", diag_err)

            # -------------------------------------------------------------
            # Stage 4C: Cross-Chapter Consistency Audit & Reconciliation
            # -------------------------------------------------------------
            try:
                from app.crawl.audit.consistency_engine import CrossChapterConsistencyEngine
                report, consistency_rep = CrossChapterConsistencyEngine.audit_and_reconcile(report)
                report.consistency_report = consistency_rep
            except Exception as conc_err:
                logger.warning("CrossChapterConsistencyEngine reconciliation error: %s", conc_err)

            # Prune remediation patches & roadmap items strictly to post-reconciliation finding IDs
            # (single-pass synthesis — never overwrites Frontier AI patches/roadmaps with deterministic templates).
            try:
                reconciled_fids = {f.finding_id for f in (report.findings or []) if getattr(f, "finding_id", None)}
                if reconciled_fids:
                    report.remediation_patches = [
                        p for p in (report.remediation_patches or [])
                        if not getattr(p, "finding_id", None) or p.finding_id in reconciled_fids
                    ]
                    if report.top_10_actions and getattr(report.top_10_actions, "actions", None):
                        kept_actions = [
                            a for a in report.top_10_actions.actions
                            if not getattr(a, "related_finding_id", None) or a.related_finding_id in reconciled_fids
                        ]
                        for idx_a, act in enumerate(kept_actions, start=1):
                            act.rank = idx_a
                        report.top_10_actions.actions = kept_actions
                        report.top_10_actions.total_engineer_hours = sum(a.estimated_engineer_hours for a in kept_actions)
            except Exception as resync_err:
                logger.warning("Remediation roadmap post-reconciliation sync note: %s", resync_err)

            # Phase 3: deterministic claim-vs-measurement checks. Absence claims ("no contact
            # form", "robots.txt missing", "no structured data", …) are compared with measured
            # inventories BEFORE narratives are written: contradicted findings become
            # CONTRADICTED (never published), corroborated ones become VERIFIED by code_check.
            try:
                from app.verification.claim_inventory import apply_claim_inventory_checks
                claim_summary = apply_claim_inventory_checks(report)
                report.quality_gate_results = {**(report.quality_gate_results or {}), "claim_inventory_check": claim_summary}
                if claim_summary["contradicted"]:
                    logger.info("Claim check contradicted %d finding(s): %s", len(claim_summary["contradicted"]),
                                [c["finding_id"] for c in claim_summary["contradicted"]])
            except Exception as claim_err:
                logger.warning("Claim-vs-measurement check failed: %s", claim_err)

            # One score set: rewrite every duplicate score field (legacy rollup, honest lens total,
            # CRO element audit, regression snapshot, story and summary text) to the canonical scorecard.
            try:
                from app.domain.scoring.canonical_view import reconcile_report_scores
                reconcile_report_scores(report)
            except Exception as score_sync_err:
                logger.warning("Canonical score reconciliation failed: %s", score_sync_err)

            # -------------------------------------------------------------
            # Stage 7b: AI Report & Deck Narrative Synthesis (5 PDFs + 5 PPTXs)
            # Runs strictly AFTER Critic (Stage 5), Synthesizer (Stage 6) & Remediation (Stage 7)
            # Gated by tier_features.report_documents_mode
            # -------------------------------------------------------------
            if tier_features.report_documents_mode in ("exec_pair_ai", "full_5_5_standard", "full_5_5_deep"):
                try:
                    from app.reports.ai_report_narrator import (
                        narrate_all_documents,
                        sync_seo_chapter_narratives_map,
                    )
                    from app.seo.reporting.seo_book_renderer import CORE_CHAPTERS as _SEO_CORE_CHAPTERS

                    _ws = _wspan(analysis_id, "node_report_documents", "deck_agents", {"mode": tier_features.report_documents_mode})
                    doc_narrs, overall_narr_mode, narr_tier = await narrate_all_documents(
                        report=report,
                        model_router=model_router,
                        active_pillars=effective_pillars,
                    )
                    report.document_narratives = doc_narrs
                    report.narrative_mode = overall_narr_mode
                    report.narrative_tier = narr_tier
                    report.chapter_narratives = sync_seo_chapter_narratives_map(
                        doc_narrs.get("seo_pdf"),
                        report.chapter_narratives,
                        _SEO_CORE_CHAPTERS,
                    )
                    _ws.done(summary=f"{len(doc_narrs or {})} report documents narrated ({overall_narr_mode})", result=list((doc_narrs or {}).keys()))
                    report.telemetry = telemetry_tracker.get_data()
                except Exception as narr7b_err:
                    logger.warning("Stage 7b AI report narrative synthesis note: %s", narr7b_err)
                    _ws.fail(narr7b_err)
            else:
                # Not a failure: this plan has no AI-written summaries. The page says so instead of "unavailable".
                report.narrative_mode = "excluded"
                report.narrative_tier = tier_id
            controller.mark_node_status("node_report_documents", GraphNodeStatus.COMPLETED, output_summary=str(report.narrative_mode))

            # -------------------------------------------------------------
            # Enforce VALIDATION GATE with Certified Zero-Fake Check
            # -------------------------------------------------------------
            from app.reports.validation_gate import ValidationGate
            _ws = _wspan(analysis_id, "node_final_report_assembly", "validation_gate", {"findings": len(getattr(report, "findings", None) or [])})
            report, gate_result = ValidationGate.enforce_gate(report, manifest=manifest)
            _ws.done(summary="Validation gate passed" if gate_result.is_valid else f"Validation gate failed: {', '.join(gate_result.failed_checks)}", status="completed" if gate_result.is_valid else "failed", result={"failed_checks": getattr(gate_result, "failed_checks", None)})
            if not gate_result.is_valid:
                # The report is kept with its reasons and marked QA_FAILED, so the publication gate blocks the PDFs
                # while the customer still sees the audit they paid for. Dropping it lost completed work.
                logger.error("Validation gate failed for run %s:\n%s", analysis_id, gate_result.summary())

            # Re-reconcile after ValidationGate.enforce_gate so finding totals, severity counts,
            # url_registry, root_cause_links, and scoring_methodology_appendix never drift.
            try:
                from app.crawl.audit.consistency_engine import CrossChapterConsistencyEngine
                from app.crawl.audit.inventory_helper import build_canonical_url_registry
                from app.remediation.deduplicator import build_root_cause_links

                report, consistency_rep = CrossChapterConsistencyEngine.audit_and_reconcile(report)
                report.consistency_report = consistency_rep
                report.scoring_methodology_appendix = scoring_methodology_appendix
                report.url_registry = build_canonical_url_registry(report)
                report.root_cause_links = build_root_cause_links(report.findings)
                from app.reports.narrative import refresh_headline_finding
                refresh_headline_finding(report)
            except Exception as post_gate_err:
                logger.warning("Post-gate consistency & registry synchronization note: %s", post_gate_err)

            # Final customer-facing integrity gate: after report validation, before sealing
            # the manifest or persisting the report. Keep evidence gaps explicit rather than
            # certifying findings whose evidence is absent.
            from app.report_integrity_gate import validate_final_report
            from app.crawl.audit.manifest import FindingPin
            run_manifest.findings = [
                FindingPin(
                    finding_id=str(getattr(f, "finding_id", "")),
                    finding=str(getattr(f, "title", "") or getattr(f, "finding", "")),
                    severity=str(getattr(getattr(f, "severity", ""), "value", getattr(f, "severity", ""))),
                    materiality=str(getattr(getattr(f, "materiality", ""), "value", getattr(f, "materiality", ""))) or None,
                    confidence_rubric=str(getattr(getattr(f, "confidence_rubric", ""), "value", getattr(f, "confidence_rubric", ""))) or None,
                    evidence_refs=sorted({
                        str(ref)
                        for field in ("evidence_refs", "evidence_ids", "evidence_references")
                        for ref in (getattr(f, field, None) or [])
                        if ref
                    } | {
                        str(getattr(ev, "evidence_id"))
                        for ev in (getattr(f, "evidence", None) or [])
                        if getattr(ev, "evidence_id", None)
                    }),
                    source_agreement=int(getattr(f, "source_agreement", 0) or 0),
                )
                for f in (report.findings or [])
            ]
            integrity_result = validate_final_report(report, run_manifest)
            report.quality_gate_results = {
                **(report.quality_gate_results or {}),
                "final_report_integrity": integrity_result,
                "execution_coverage": blackboard.blackboard_state.get("execution_coverage") or {},
                "critic_gate": blackboard.blackboard_state.get("critic_gate") or {},
                "contradiction_report": blackboard.blackboard_state.get("contradiction_report") or {},
                "evidence_gaps_count": len(blackboard.blackboard_state.get("evidence_gaps") or []),
                "evidence_ledger_root": evidence_ledger_root,
            }
            try:
                from app.domain.evidence.ledger_seal import verify_ledger
                _lv = verify_ledger(report.evidence_ledger or {}, evidence_ledger_root or None)
                report.quality_gate_results["evidence_ledger_verification"] = {
                    "ok": _lv.ok, "entries": _lv.entries, "tampered": _lv.tampered[:50],
                    "unsealed": len(_lv.unsealed), "stale": len(_lv.stale),
                }
                if not _lv.ok:
                    logger.warning("Evidence ledger changed after sealing: %d entries", len(_lv.tampered))
            except Exception as ledger_err:
                logger.warning("Evidence ledger verification failed to run: %s", ledger_err)
            from app.verification.ai_stage_health import assess as assess_ai_stages
            ai_health = assess_ai_stages(report, {
                **(blackboard.blackboard_state.get("execution_coverage") or {}),
                "review_ledger": blackboard.blackboard_state.get("coverage_ledger") or {},
            })
            report.quality_gate_results["ai_stage_health"] = ai_health
            if report.certification_status == "QA_FAILED":
                pass
            elif not ai_health["ok"]:
                report.certification_status = "PARTIAL"
                report.withheld_sections = list(report.withheld_sections or [])
                for item in ai_health["reasons"]:
                    report.withheld_sections.append({
                        "section": item["stage"],
                        "reason": f"{item['reason']} The report cannot be CERTIFIED.",
                    })
            elif integrity_result["certified"]:
                report.certification_status = "CERTIFIED"
            else:
                report.certification_status = "NOT_CERTIFIED"
            if not integrity_result["certified"]:
                report.withheld_sections = list(report.withheld_sections or [])
                report.withheld_sections.append({
                    "section": "Evidence certification",
                    "reason": "One or more findings lack linked evidence; these findings must not be treated as verified.",
                })
            if blackboard.blackboard_state.get("evidence_gaps"):
                report.withheld_sections = list(report.withheld_sections or [])
                report.withheld_sections.append({
                    "section": "Evidence gaps & uncorroborated claims",
                    "reason": f"{len(blackboard.blackboard_state['evidence_gaps'])} marketing or audit claim(s) lacked corroborating evidence and are flagged as unverified.",
                })

            # Attach deterministic visual anchors across SEO, GEO, AEO, CRO findings & Copywriting sections
            try:
                from app.reports.visual_anchor import attach_visual_anchors
                anchor_stats = attach_visual_anchors(report, blackboard.pages, analysis_id)
                logger.info(
                    "[%s] Visual anchors attached: anchored=%d unresolved=%d copy_sections=%d",
                    analysis_id,
                    anchor_stats.get("anchored", 0),
                    anchor_stats.get("unresolved", 0),
                    anchor_stats.get("copy_sections_anchored", 0),
                )
            except Exception as _va_err:
                logger.warning("Visual anchor attachment skipped for %s: %s", analysis_id, _va_err)

            # Seal canonical enterprise scorecard before persistence so API, UI, PDFs, and PPTX share one source of truth.
            try:
                from app.domain.scoring.canonical_scorecard import CanonicalScorecardEngine
                CanonicalScorecardEngine.evaluate_from_report(report, force_recompute=True)
            except Exception as _cs_err:
                logger.warning("Canonical scorecard seal skipped for %s: %s", analysis_id, _cs_err)
            # The gate and post-gate passes ran after the first reconciliation; apply the sealed
            # scorecard once more so every duplicate field (appendix, regression delta, CRO grade) matches it.
            try:
                from app.domain.scoring.canonical_view import reconcile_report_scores
                reconcile_report_scores(report)
            except Exception as _rs_err:
                logger.warning("Final score reconciliation failed for %s: %s", analysis_id, _rs_err)

            # Persist a validated report in a non-terminal state first. Only mark the
            # audit completed after the manifest is sealed and the terminal state is durable.
            telemetry_data = telemetry_tracker.get_data()
            report.telemetry = telemetry_data
            run.status = AnalysisStage.EXECUTIVE_SYNTHESIS
            run.current_step = "Persisting validated report and findings"
            run.report = report
            run.telemetry = telemetry_data
            final_findings = report.findings or final_findings

            try:
                self.repository.save_run(run, findings=final_findings)
            except Exception as pe:
                logger.exception("Durable report persistence failed for %s", analysis_id)
                # The durable write failed; do not let a retry of the failed run expose
                # a report as certified when its final report/finding transaction did not commit.
                report.certification_status = "NOT_CERTIFIED"
                report.quality_gate_results = {
                    **(report.quality_gate_results or {}),
                    "report_persistence": {
                        "status": "FAILED",
                        "error_type": type(pe).__name__,
                    },
                }
                run.report = report
                run.status = AnalysisStage.FAILED
                run.error = "REPORT_PERSISTENCE_FAILED"
                run.current_step = "Validated report could not be durably persisted"
                run.is_sealed = False
                try:
                    # Clear any stale findings for a reused run ID while recording the
                    # failed, uncertified state. The replacement is transactional.
                    self.repository.save_run(run, findings=[])
                except Exception:
                    logger.exception("Could not persist failure state for %s", analysis_id)
                await self._emit_event(
                    analysis_id,
                    "failed",
                    100,
                    "The audit findings were validated but could not be durably saved. This run is not certified as complete.",
                    {"error_code": "REPORT_PERSISTENCE_FAILED", "error_type": type(pe).__name__},
                )
                return

            try:
                controller.mark_node_status("node_manifest_seal", GraphNodeStatus.RUNNING)
                _ws = _wspan(analysis_id, "node_manifest_seal", "manifest_seal", {"evidence": blackboard.evidence_store.count()})
                seal_manifest(run_manifest, snapshots=blackboard.evidence_store.snapshots)
                _ws.done(summary="Evidence manifest sealed")
                controller.mark_node_status("node_manifest_seal", GraphNodeStatus.COMPLETED)
            except Exception as seal_err:
                logger.exception("Manifest sealing failed for %s", analysis_id)
                _ws.fail(seal_err)
                controller.mark_node_status("node_manifest_seal", GraphNodeStatus.FAILED, error_message=type(seal_err).__name__)
                # A report must never remain certified when its evidence manifest could
                # not be sealed. The report may already have been written, so persist an
                # explicit downgrade together with the failed terminal state.
                report.certification_status = "NOT_CERTIFIED"
                report.quality_gate_results = {
                    **(report.quality_gate_results or {}),
                    "manifest_seal": {
                        "status": "FAILED",
                        "error_type": type(seal_err).__name__,
                    },
                }
                run.report = report
                run.status = AnalysisStage.FAILED
                run.error = "MANIFEST_SEAL_FAILED"
                run.current_step = "Validated report persisted but manifest sealing failed"
                run.is_sealed = False
                try:
                    self.repository.save_run(run)
                except Exception:
                    logger.exception("Could not persist manifest-seal failure state for %s", analysis_id)
                await self._emit_event(
                    analysis_id,
                    "failed",
                    100,
                    "The report was saved, but its evidence manifest could not be sealed. This run is not certified as complete.",
                    {"error_code": "MANIFEST_SEAL_FAILED", "error_type": type(seal_err).__name__},
                )
                return

            run.is_sealed = True
            run.status = AnalysisStage.COMPLETED
            run.completed_at = datetime.now(timezone.utc)
            run.current_step = "Completed"
            try:
                self.repository.save_run(run)
                self.repository.save_checkpoint(StageCheckpoint(
                    analysis_id=analysis_id,
                    stage=AnalysisStage.COMPLETED,
                    step_number=5,
                    status="COMPLETED",
                    findings_count=len(final_findings),
                    state_payload={"overall_score": overall_scores.overall_score},
                ))
                # Auxiliary analytics history must never invalidate a sealed audit.
                try:
                    aeo_scorecard = AeoMetricsCalculator.calculate(report).to_dict()
                    aeo_analytics_history_store.record_snapshot(
                        analysis_id=analysis_id,
                        domain=getattr(report, "domain", None) or run.website_url,
                        scorecard=aeo_scorecard,
                    )
                except Exception:
                    logger.exception("Could not persist AEO analytics history for %s", analysis_id)
            except Exception as pe:
                logger.exception("Could not persist terminal completion state for %s", analysis_id)
                run.status = AnalysisStage.FAILED
                run.error = "COMPLETION_STATE_PERSISTENCE_FAILED"
                run.current_step = "Completion state could not be durably saved"
                # The manifest file was sealed successfully; retain that fact even if
                # the terminal database state could not be committed.
                try:
                    self.repository.save_run(run)
                except Exception:
                    logger.exception("Could not persist completion-state failure for %s", analysis_id)
                await self._emit_event(
                    analysis_id,
                    "failed",
                    100,
                    "The report was validated, but the terminal completion state could not be durably saved.",
                    {"error_code": "COMPLETION_STATE_PERSISTENCE_FAILED", "error_type": type(pe).__name__},
                )
                return

            try:
                from app.domain.commercial.store import get_outcome_store
                controller.mark_node_status("node_outcome_monitoring", GraphNodeStatus.RUNNING)
                _ws = _wspan(analysis_id, "node_outcome_monitoring", "outcome_scheduler", {"website_url": website_url, "horizons_days": [30, 60, 90]})
                get_outcome_store().schedule(
                    analysis_id=analysis_id,
                    website_url=website_url,
                    org_id=getattr(run, "org_id", None),
                )
                _ws.done(summary="Rechecks scheduled at 30, 60 and 90 days")
                controller.mark_node_status("node_outcome_monitoring", GraphNodeStatus.COMPLETED, output_summary="30/60/90-day rechecks scheduled")
            except Exception as schedule_err:
                logger.warning("Outcome monitoring schedule failed for %s: %s", analysis_id, type(schedule_err).__name__)
                controller.mark_node_status("node_outcome_monitoring", GraphNodeStatus.FAILED, error_message=type(schedule_err).__name__)

            # ── Progressive Reporting: Phase 5 — Remediation ────────────────────
            try:
                t_p5 = time.perf_counter()
                def _p5_dur():
                    return max(5, int((time.perf_counter() - t_p5) * 1000))

                # 5.1 Finding Deduplication
                p5_1 = SubPhaseReportBuilder.build_generic(
                    run_id=analysis_id,
                    phase_id="phase_05_remediation",
                    phase_name="5. Remediation & Action Roadmaps",
                    subphase_id="5.1",
                    subphase_title="Cross-Specialist Finding Deduplication",
                    objective="Cluster related issues across specialists into root-cause causal findings.",
                    agent_id="remediation.deduplicator",
                    agent_model="deterministic_clustering",
                    execution_mode="deterministic",
                    duration_ms=_p5_dur(),
                    status=ExecutionStatus.COMPLETED,
                    input_summary={"raw_findings_count": len(raw_findings)},
                    processing_steps=["Group by affected URL, selector, and issue category", "Deduplicate overlapping specialist claims"],
                    structured_output={"raw_count": len(raw_findings), "deduplicated_count": len(final_findings)},
                    evidence_tokens=[],
                    findings=list(final_findings[:5]),
                    confidence=ConfidenceLevel.VERIFIED if final_findings else ConfidenceLevel.INFERRED,
                )
                await self._record_progressive_subphase(p5_1, "finding_deduplication")

                # 5.2 Patch Generation
                patches_count = len(remediation_plan.patches) if hasattr(remediation_plan, "patches") else 0
                p5_2 = SubPhaseReportBuilder.build_generic(
                    run_id=analysis_id,
                    phase_id="phase_05_remediation",
                    phase_name="5. Remediation & Action Roadmaps",
                    subphase_id="5.2",
                    subphase_title="Autonomous Code Patch Pack Generation",
                    objective="Generate production-ready JSON-LD schema, semantic FAQ, and HTML code patches.",
                    agent_id="remediation.patch_engine",
                    agent_model="deterministic_patcher",
                    execution_mode="deterministic",
                    duration_ms=_p5_dur(),
                    status=ExecutionStatus.COMPLETED,
                    input_summary={"findings_remediated": len(final_findings)},
                    processing_steps=["Compile JSON-LD Schema patches", "Generate character-safe title and heading replacements"],
                    structured_output={"patches_count": patches_count},
                    evidence_tokens=[],
                    findings=[],
                    confidence=ConfidenceLevel.VERIFIED if patches_count > 0 else ConfidenceLevel.INFERRED,
                )
                await self._record_progressive_subphase(p5_2, "patch_generation")

                # 5.3 7-Day Roadmap
                p5_3 = SubPhaseReportBuilder.build_generic(
                    run_id=analysis_id,
                    phase_id="phase_05_remediation",
                    phase_name="5. Remediation & Action Roadmaps",
                    subphase_id="5.3",
                    subphase_title="7-Day Critical Blocker Roadmap",
                    objective="Immediate 1-week fixes targeting indexation blockers, missing tags, and critical HTTP errors.",
                    agent_id="roadmap.builder.7d",
                    agent_model="deterministic_sequencer",
                    execution_mode="deterministic",
                    duration_ms=_p5_dur(),
                    status=ExecutionStatus.COMPLETED,
                    input_summary={"items_count": len(r7)},
                    processing_steps=["Filter critical and high severity findings", "Sequence by implementation effort vs impact"],
                    structured_output={"items": r7},
                    evidence_tokens=[],
                    findings=[],
                    confidence=ConfidenceLevel.VERIFIED if r7 else ConfidenceLevel.INFERRED,
                )
                await self._record_progressive_subphase(p5_3, "roadmap_7_days")

                # 5.4 30-Day Roadmap
                p5_4 = SubPhaseReportBuilder.build_generic(
                    run_id=analysis_id,
                    phase_id="phase_05_remediation",
                    phase_name="5. Remediation & Action Roadmaps",
                    subphase_id="5.4",
                    subphase_title="30-Day Structural Remediation Roadmap",
                    objective="1-month architectural changes for schema graphs, heading hierarchies, and Core Web Vitals.",
                    agent_id="roadmap.builder.30d",
                    agent_model="deterministic_sequencer",
                    execution_mode="deterministic",
                    duration_ms=_p5_dur(),
                    status=ExecutionStatus.COMPLETED,
                    input_summary={"items_count": len(r30)},
                    processing_steps=["Sequence medium-priority items", "Group by engineering ownership domain"],
                    structured_output={"items": r30},
                    evidence_tokens=[],
                    findings=[],
                    confidence=ConfidenceLevel.VERIFIED if r30 else ConfidenceLevel.INFERRED,
                )
                await self._record_progressive_subphase(p5_4, "roadmap_30_days")

                # 5.5 90-Day Roadmap
                p5_5 = SubPhaseReportBuilder.build_generic(
                    run_id=analysis_id,
                    phase_id="phase_05_remediation",
                    phase_name="5. Remediation & Action Roadmaps",
                    subphase_id="5.5",
                    subphase_title="90-Day Strategic Authority Roadmap",
                    objective="Quarterly strategic roadmap for generative search citability, link authority, and conversion rate optimization.",
                    agent_id="roadmap.builder.90d",
                    agent_model="deterministic_sequencer",
                    execution_mode="deterministic",
                    duration_ms=_p5_dur(),
                    status=ExecutionStatus.COMPLETED,
                    input_summary={"items_count": len(r90)},
                    processing_steps=["Plan long-term topical authority expansion", "Establish ongoing AI citability monitoring"],
                    structured_output={"items": r90},
                    evidence_tokens=[],
                    findings=[],
                    confidence=ConfidenceLevel.VERIFIED if r90 else ConfidenceLevel.INFERRED,
                )
                await self._record_progressive_subphase(p5_5, "roadmap_90_days")

                # 5.6 Top 10 Action Plan
                p5_6 = SubPhaseReportBuilder.build_generic(
                    run_id=analysis_id,
                    phase_id="phase_05_remediation",
                    phase_name="5. Remediation & Action Roadmaps",
                    subphase_id="5.6",
                    subphase_title="Top 10 Executive Action Plan",
                    objective="Prioritized list of the 10 highest-ROI engineering actions ranked by impact-to-effort ratio.",
                    agent_id="roadmap.builder.top10",
                    agent_model="deterministic_sequencer",
                    execution_mode="deterministic",
                    duration_ms=_p5_dur(),
                    status=ExecutionStatus.COMPLETED,
                    input_summary={"actions_ranked": len(top_10_plan.actions if hasattr(top_10_plan, "actions") else top_10_plan)},
                    processing_steps=["Calculate ROI leverage score for all findings", "Rank top 10 actionable remediation tickets"],
                    structured_output={"actions": [a.model_dump(mode="json") if hasattr(a, "model_dump") else a for a in (top_10_plan.actions if hasattr(top_10_plan, "actions") else top_10_plan)[:10]]},
                    evidence_tokens=[],
                    findings=[],
                    confidence=ConfidenceLevel.VERIFIED if (top_10_plan.actions if hasattr(top_10_plan, "actions") else top_10_plan) else ConfidenceLevel.UNMEASURED,
                )
                await self._record_progressive_subphase(p5_6, "top_10_action_plan")

                # Phase 5 Consolidated
                await self._consolidate_progressive_phase(analysis_id, "phase_05_remediation", "phase_05_consolidated")
            except Exception as rep5_err:
                logger.warning(f"Progressive reporting error for Phase 5: {rep5_err}", exc_info=True)

            # ── Progressive Reporting: Phase 6 — Verification & Sealing ─────────
            try:
                t_p6 = time.perf_counter()
                def _p6_dur():
                    return max(5, int((time.perf_counter() - t_p6) * 1000))

                # 6.1 Adversarial Critic
                critic_gate_info = blackboard.blackboard_state.get("critic_gate") or {}
                critic_status_str = str(critic_gate_info.get("status") or "UNMEASURED").upper()
                p6_1 = SubPhaseReportBuilder.build_generic(
                    run_id=analysis_id,
                    phase_id="phase_06_reporting",
                    phase_name="6. Reporting, Verification & Sealing",
                    subphase_id="6.1",
                    subphase_title="Adversarial Critic Cross-Examination",
                    objective="Cross-examine specialist claims against ground truth DOM evidence to eliminate hallucinations.",
                    agent_id="critic.adversarial.v3",
                    agent_model="judge_model",
                    execution_mode="reasoning_agent",
                    duration_ms=_p6_dur(),
                    status=ExecutionStatus.FAILED if critic_status_str == "FAILED" else ExecutionStatus.COMPLETED,
                    input_summary={"claims_evaluated": len(current_claims)},
                    processing_steps=["Check every specialist claim against evidence ledger", "Downgrade unsupported assertions to GUESSING"],
                    structured_output={"status": critic_status_str, **critic_gate_info},
                    evidence_tokens=[],
                    findings=[],
                    confidence=ConfidenceLevel.VERIFIED if critic_status_str in {"PASSED", "PASS", "VERIFIED"} else ConfidenceLevel.INFERRED,
                )
                await self._record_progressive_subphase(p6_1, "adversarial_critic")

                # 6.2 Evidence Integrity Gate
                integrity_certified = bool(integrity_result.get("certified")) if isinstance(integrity_result, dict) else False
                p6_2 = SubPhaseReportBuilder.build_generic(
                    run_id=analysis_id,
                    phase_id="phase_06_reporting",
                    phase_name="6. Reporting, Verification & Sealing",
                    subphase_id="6.2",
                    subphase_title="Zero-Fake Evidence Integrity Gate",
                    objective="Enforce zero-fabrication standards, ensuring all findings link to measured DOM/telemetry hashes.",
                    agent_id="gate.integrity.v3",
                    agent_model="deterministic_gate",
                    execution_mode="deterministic",
                    duration_ms=_p6_dur(),
                    status=ExecutionStatus.COMPLETED,
                    input_summary={"findings_inspected": len(final_findings)},
                    processing_steps=["Verify SHA-256 evidence tokens", "Block unmeasured vanity metrics from publication"],
                    structured_output={
                        "zero_fake_enforced": True,
                        "certified": integrity_certified,
                        "gate_status": integrity_result.get("status") if isinstance(integrity_result, dict) else "UNKNOWN",
                    },
                    evidence_tokens=[],
                    findings=[],
                    confidence=ConfidenceLevel.VERIFIED if integrity_certified else ConfidenceLevel.INFERRED,
                )
                await self._record_progressive_subphase(p6_2, "integrity_gate")

                # 6.3 Causal Bottlenecks
                p6_3 = SubPhaseReportBuilder.build_generic(
                    run_id=analysis_id,
                    phase_id="phase_06_reporting",
                    phase_name="6. Reporting, Verification & Sealing",
                    subphase_id="6.3",
                    subphase_title="Causal Graph & Bottleneck Isolation",
                    objective="Identify the primary systemic constraint holding back search visibility and organic conversions.",
                    agent_id="engine.causal_reasoning",
                    agent_model="causal_dag_evaluator",
                    execution_mode="deterministic",
                    duration_ms=_p6_dur(),
                    status=ExecutionStatus.COMPLETED,
                    input_summary={"chains_evaluated": len(causal_diagnostic_chains)},
                    processing_steps=["Build causal dependency graph", "Isolate root constraint holding back pipeline growth"],
                    structured_output={"chains_count": len(causal_diagnostic_chains)},
                    evidence_tokens=[],
                    findings=[],
                    confidence=ConfidenceLevel.VERIFIED if causal_diagnostic_chains else ConfidenceLevel.UNMEASURED,
                )
                await self._record_progressive_subphase(p6_3, "causal_bottlenecks")

                # 6.4 Honest Multi-Pillar Scoring
                p6_4 = SubPhaseReportBuilder.build_generic(
                    run_id=analysis_id,
                    phase_id="phase_06_reporting",
                    phase_name="6. Reporting, Verification & Sealing",
                    subphase_id="6.4",
                    subphase_title="Honest Multi-Pillar Scoring Engine",
                    objective="Compute transparent 0-100 scores for Human Ease, Google Search Code, and AI Citability.",
                    agent_id="engine.honest_scoring",
                    agent_model="scoring_calibration_kernel",
                    execution_mode="deterministic",
                    duration_ms=_p6_dur(),
                    status=ExecutionStatus.COMPLETED,
                    input_summary={"overall_score": overall_scores.overall_score, "grade": overall_scores.grade},
                    processing_steps=["Apply strict formulaic deductions based on measured evidence only", "Assign final letter grade"],
                    structured_output=overall_scores.model_dump(mode="json") if hasattr(overall_scores, "model_dump") else {},
                    evidence_tokens=[],
                    findings=[],
                    confidence=ConfidenceLevel.VERIFIED if overall_scores.overall_score is not None else ConfidenceLevel.UNMEASURED,
                )
                await self._record_progressive_subphase(p6_4, "honest_scoring")

                # 6.5 Executive Strategy Narrative
                story_summary_text = narrative_data.get("story_summary", "")
                p6_5 = SubPhaseReportBuilder.build_generic(
                    run_id=analysis_id,
                    phase_id="phase_06_reporting",
                    phase_name="6. Reporting, Verification & Sealing",
                    subphase_id="6.5",
                    subphase_title="C-Suite Executive Strategy Narrative",
                    objective="Synthesize board-ready narrative, trade-offs, strengths, and what to ignore.",
                    agent_id="narrative.synthesizer.v3",
                    agent_model="reasoning_model",
                    execution_mode="reasoning_agent",
                    duration_ms=_p6_dur(),
                    status=ExecutionStatus.COMPLETED,
                    input_summary={"domain": domain},
                    processing_steps=["Compile executive summary", "Draft strategic trade-offs and what to ignore"],
                    structured_output={"story_summary": story_summary_text[:500]},
                    evidence_tokens=[],
                    findings=[],
                    confidence=ConfidenceLevel.INFERRED if story_summary_text else ConfidenceLevel.UNMEASURED,
                )
                await self._record_progressive_subphase(p6_5, "executive_narrative")

                # 6.6 Cryptographic Sealing & Manifest
                p6_6 = SubPhaseReportBuilder.build_generic(
                    run_id=analysis_id,
                    phase_id="phase_06_reporting",
                    phase_name="6. Reporting, Verification & Sealing",
                    subphase_id="6.6",
                    subphase_title="Validation & Cryptographic Manifest Seal",
                    objective="Generate cryptographic SHA-256 manifest sealing all evidence, outputs, and progressive reports.",
                    agent_id="manifest.sealer.v3",
                    agent_model="cryptographic_hasher",
                    execution_mode="deterministic",
                    duration_ms=_p6_dur(),
                    status=ExecutionStatus.COMPLETED,
                    input_summary={"manifest_id": run.manifest_id},
                    processing_steps=["Compute SHA-256 digests across all audit artifacts", "Sign tamper-evident manifest"],
                    structured_output={"manifest_id": run.manifest_id, "is_sealed": bool(run.manifest_id)},
                    evidence_tokens=[],
                    findings=[],
                    confidence=ConfidenceLevel.VERIFIED if run.manifest_id else ConfidenceLevel.UNMEASURED,
                )
                await self._record_progressive_subphase(p6_6, "cryptographic_seal")

                # Phase 6 Consolidated
                await self._consolidate_progressive_phase(analysis_id, "phase_06_reporting", "phase_06_consolidated")
            except Exception as rep6_err:
                logger.warning(f"Progressive reporting error for Phase 6: {rep6_err}", exc_info=True)

            controller.mark_node_status("node_final_report_assembly", GraphNodeStatus.COMPLETED)
            controller.log_activity("node_final_report_assembly", "success", "report.final", f"Multi-page audit completed across {len(manifest.pages)} pages. Overall Score: {overall_scores.overall_score:.0f}/100 ({overall_scores.grade}).")

            await self._emit_event(
                analysis_id,
                "completed",
                100,
                f"Multi-page audit completed across {len(manifest.pages)} pages. Total AI Cost: ${telemetry_data.estimated_cost_usd:.4f}. Overall Score: {overall_scores.overall_score:.0f}/100 ({overall_scores.grade}).",
                {
                    "report": report.model_dump(mode="json"),
                    "telemetry": telemetry_data.model_dump(mode="json"),
                }
            )

        except Exception as e:
            import traceback
            traceback.print_exc()
            run.status = AnalysisStage.FAILED
            run.error = str(e)

            if not crawl_completed and not credit_reference_id:  # a re-run is paid separately; its voucher was already used
                try:
                    from app.domain.commercial.payments.store import get_payment_store

                    if get_payment_store().release_voucher(analysis_id):
                        logger.info("Gave back the voucher used for failed run %s", analysis_id)
                except Exception as voucher_err:
                    logger.warning("Could not give back the voucher for %s: %s", analysis_id, voucher_err)

            # Automatic credit refund if fatal failure occurred before crawl/Stage 1 completed
            if credits_charged > 0 and not crawl_completed:
                try:
                    from app.identity.store import get_store as _get_id_store
                    _get_id_store().add_credits(
                        run.org_id,
                        credits_charged,
                        entry_type="AUDIT_REFUND",
                        # Re-runs carry their own reference so a refund is not deduplicated
                        # against the refund of an earlier execution of the same analysis.
                        reference_id=credit_reference_id or analysis_id,
                        note=f"Automatic refund: audit failed before crawl completed ({type(e).__name__})",
                    )
                    logger.info("Auto-refunded %d credits to org %s for failed run %s", credits_charged, run.org_id, analysis_id)
                except Exception as ref_err:
                    logger.warning("Credit auto-refund failed for %s: %s", analysis_id, ref_err)

            failed_node = "node_final_report_assembly"
            for nid in NODES_REGISTRY:
                if controller.get_node_status(nid) == GraphNodeStatus.RUNNING:
                    failed_node = nid
                    break
            controller.mark_node_status(failed_node, GraphNodeStatus.FAILED, error_message=str(e))
            controller.log_activity(failed_node, "error", "step.error", f"Error during step '{failed_node}': {str(e)}", details={"error": str(e)})

            if run and telemetry_tracker:
                try:
                    run.telemetry = telemetry_tracker.get_data()
                except Exception:
                    pass
            try:
                self.repository.save_run(run)
                self.repository.save_checkpoint(StageCheckpoint(
                    analysis_id=analysis_id,
                    stage=AnalysisStage.FAILED,
                    step_number=99,
                    status="FAILED",
                    state_payload={"error": str(e), "failed_node": failed_node}
                ))
            except Exception as pe:
                logger.warning(f"Persistence error on failure: {pe}")

            await self._emit_event(
                analysis_id,
                "failed",
                100,
                f"Analysis failed: {str(e)}",
                {"error": str(e)}
            )

    async def resume_analysis_pipeline(self, analysis_id: str) -> bool:
        """Continue a paused, stopped or failed audit with the settings it was ordered with.

        The audit goes back on the durable queue, so it runs in a worker and survives a restart.
        The crawl is reused when that worker still holds it; otherwise the site is crawled again.
        """
        run = self.get_run(analysis_id)
        if run is None:
            logger.warning(f"Cannot resume analysis {analysis_id}: not found in repository.")
            return False
        if run.status == AnalysisStage.COMPLETED:
            logger.info(f"Analysis {analysis_id} is already completed.")
            return True

        controller = get_pipeline_controller(analysis_id)
        controller.clear_pause()
        if self._full_run_active(analysis_id):
            # The pipeline had not reached a pause point yet; lifting the pause is all it needs.
            controller.log_activity("node_crawl", "info", "pipeline.resume", "Pause lifted; the audit continues")
            return True

        ctx = self._run_context(analysis_id)
        payload = {
            **ctx["payload"],
            "analysis_id": analysis_id,
            "website_url": ctx["website_url"],
            "org_id": ctx["org_id"],
            "max_pages": ctx["max_pages"],
            "target_pillars": ctx["target_pillars"],
            "audit_tier": ctx["audit_tier"],
            "credits_charged": ctx["credits_charged"],
        }
        import app.workers.audit_tasks  # noqa: F401  ensure 'audit.execute' handler is registered
        from app.workers.queue import task_queue
        task_queue.enqueue_job("audit.execute", payload, org_id=ctx["org_id"], analysis_id=analysis_id)

        run.status = AnalysisStage.QUEUED
        run.error = None
        run.current_step = "Resuming the audit"
        controller.log_activity("node_crawl", "info", "pipeline.resume", f"Audit of {ctx['website_url']} queued to resume")
        await self._emit_event(analysis_id, "queued", run.progress_percentage, "Resuming the audit")
        return True

    def pause_analysis_pipeline(self, analysis_id: str) -> bool:
        """Cooperatively pauses a running analysis. False when it has already finished."""
        run = self.get_run(analysis_id)
        if run is not None and run.status in _TERMINAL_STAGES:
            return False
        controller = get_pipeline_controller(analysis_id)
        controller.request_pause()
        if run:
            run.status = AnalysisStage.PAUSED
            run.current_step = "Audit paused by user"
            self._maybe_persist_progress(run, force=True)
        controller.log_activity("node_crawl", "warning", "pipeline.pause", "Audit paused by user")
        self._emit_soon(analysis_id, "paused", run.progress_percentage if run else 0, "Audit paused by user", {"event_type": "audit.paused", "stream": "SYSTEM"})
        return True

    def stop_analysis_pipeline(self, analysis_id: str) -> bool:
        """Cooperatively stops a running or paused analysis. False when it has already finished."""
        run = self.get_run(analysis_id)
        if run is not None and run.status in _TERMINAL_STAGES:
            return run.status == AnalysisStage.STOPPED
        controller = get_pipeline_controller(analysis_id)
        controller.request_stop()
        if run:
            run.status = AnalysisStage.STOPPED
            run.current_step = "Audit stopped by user"
            self._maybe_persist_progress(run, force=True)
        controller.log_activity("node_crawl", "warning", "pipeline.stop", "Audit stopped by user")
        self._emit_soon(analysis_id, "stopped", run.progress_percentage if run else 0, "Audit stopped by user", {"event_type": "audit.stopped", "stream": "SYSTEM"})
        return True

    def get_pipeline_graph(self, analysis_id: str) -> Dict[str, Any]:
        """Returns the full DAG execution topology, statuses, live activity and job queue state."""
        controller = get_pipeline_controller(analysis_id)
        state = controller.get_full_graph_state()
        state["jobs"] = {
            "active": self._pipeline_active.get(analysis_id),
            "queued": [self._pipeline_job_label(k, t) for k, t in self._pipeline_queue.get(analysis_id, [])],
            "last_result": self._pipeline_last_result.get(analysis_id),
            "full_run_active": self._full_run_active(analysis_id),
        }
        return state

    # ------------------------------------------------------------------
    # Standalone execution context (manual step / section / pillar runs)
    # ------------------------------------------------------------------

    def _full_run_active(self, analysis_id: str) -> bool:
        """True while a full pipeline job for this analysis is queued or running on the durable queue."""
        try:
            from app.workers.queue import task_queue
            return task_queue.has_active_job_for_analysis(analysis_id)
        except Exception as exc:  # queue storage unavailable must not break graph reads
            logger.debug("Full-run state lookup failed for %s: %s", analysis_id, exc)
            return False

    def _run_context(self, analysis_id: str) -> Dict[str, Any]:
        """Resolve the original audit parameters (tier, pillars, crawl options, provider) for an analysis.

        The durable job payload that started the audit is the source of truth; the run record
        fills any gaps. Manual runs and full re-runs both execute under these parameters.
        """
        run = self.runs.get(analysis_id)
        stored = self.repository.get_run(analysis_id) or {}
        if run is None and stored:
            run = self.get_run(analysis_id)
        payload = self._original_job_payload(analysis_id)

        target_pillars = payload.get("target_pillars") or getattr(run, "target_pillars", None)
        active_pillars = (
            {p.strip().lower() for p in target_pillars if p and p.strip().lower() in PILLAR_TO_SECTION}
            if target_pillars else None
        )
        return {
            "analysis_id": analysis_id,
            "payload": payload,
            "website_url": payload.get("website_url") or getattr(run, "website_url", None) or stored.get("website_url"),
            "org_id": str(payload.get("org_id") or getattr(run, "org_id", None) or stored.get("org_id") or "").strip(),
            "audit_tier": payload.get("audit_tier") or getattr(run, "audit_tier", None) or "premium",
            "target_pillars": target_pillars,
            "active_pillars": active_pillars or None,
            "max_pages": payload.get("max_pages") or stored.get("max_pages") or settings.MAX_CRAWL_PAGES,
            "site_type": payload.get("site_type"),
            "declared_site_type_notes": payload.get("declared_site_type_notes"),
            "crawl_profile": payload.get("crawl_profile"),
            "js_render_mode": payload.get("js_render_mode") or "auto",
            "excluded_paths": payload.get("excluded_paths") or [],
            "max_pagination_depth": payload.get("max_pagination_depth") or 25,
            "crawl_depth": payload.get("crawl_depth") or 5,
            "audit_depth": payload.get("audit_depth") or "light",
            "model_provider_id": payload.get("model_provider_id"),
            "credits_charged": int(payload.get("credits_charged") or getattr(run, "credits_charged", 0) or 0),
        }

    @contextlib.contextmanager
    def _tenant_scope(self, ctx: Dict[str, Any]):
        """Bind tenant isolation (and the tenant-selected model provider) exactly as the full pipeline does."""
        from app.core.inference.llm_client import use_tenant_context
        from app.core.inference.model_router import use_provider_override
        with contextlib.ExitStack() as stack:
            if ctx.get("model_provider_id"):
                stack.enter_context(use_provider_override(str(ctx["model_provider_id"]), ctx["org_id"]))
            else:
                stack.enter_context(use_tenant_context(ctx["org_id"]))
            yield

    def _rehydrate_blackboard(self, analysis_id: str, website_url: str) -> CognitiveBlackboard:
        """Return the in-memory blackboard, rebuilding it from persisted pages, evidence and claims if needed."""
        blackboard = self.blackboards.get(analysis_id)
        if blackboard is not None:
            return blackboard
        blackboard = CognitiveBlackboard(run_id=analysis_id, website_url=website_url)
        persisted_pages = self.repository.get_persisted_crawl_pages(analysis_id)
        if persisted_pages:
            blackboard.pages = persisted_pages
            domain = urlparse(website_url).netloc.replace("www.", "")
            blackboard.crawl_manifest = CrawlManifest(domain=domain, pages=persisted_pages, total_pages=len(persisted_pages))
        for ev in self.repository.get_persisted_evidence_items(analysis_id):
            blackboard.evidence_store.add_observation(ev.analyzer, ev.text or ev.value, source=ev.source_type, url=ev.url, selector=ev.selector)
        for c in self.repository.get_persisted_claims(analysis_id):
            blackboard.claim_registry.add_claim(c)
        self.blackboards[analysis_id] = blackboard
        return blackboard

    @staticmethod
    def _require_manifest(blackboard: CognitiveBlackboard) -> CrawlManifest:
        if not blackboard.crawl_manifest or not blackboard.pages:
            raise RuntimeError("No crawled pages are available for this analysis. Run the crawl step first.")
        return blackboard.crawl_manifest

    # ------------------------------------------------------------------
    # Standalone step execution
    # ------------------------------------------------------------------

    # Steps with bespoke executors. Steps in NODE_AGENT_MAP that are not listed here run
    # their mapped specialists only. PIPELINE_ONLY_NODES are refused. Every registered
    # step must resolve to one of these (enforced by tests/test_pipeline_node_contract.py).
    _SPECIAL_NODE_HANDLERS: Dict[str, str] = {
        "node_crawl": "_node_crawl",
        "node_dom_extraction": "_node_dom_extraction",
        "node_dns_ssl_headers": "_node_dns_ssl_headers",
        "node_schema_ld_json": "_node_deterministic_analyzers",
        "node_entity_resolution": "_node_entity_resolution",
        "node_icp_offer_profile": "_node_business_understanding",
        "node_seo_page_intelligence": "_node_page_intelligence",
        "node_page_intelligence": "_node_page_intelligence",
        "node_aeo_search_simulation": "_node_ai_search_simulation",
        "node_ai_search_simulation": "_node_ai_search_simulation",
        "node_adversarial_critic": "_node_adversarial_critic",
        "node_integrity_gate": "_node_integrity_gate",
        "node_causal_bottlenecks": "_node_causal_bottlenecks",
        "node_honest_scoring": "_node_honest_scoring",
        "node_outcome_monitoring": "_node_outcome_monitoring",
    }
    # The worker each standalone handler runs as, so a single-step run shows it on the canvas.
    _STANDALONE_WORKER: Dict[str, str] = {
        "node_crawl": "crawler",
        "node_dom_extraction": "evidence_graph",
        "node_dns_ssl_headers": "external_evidence",
        "node_schema_ld_json": "deterministic_analyzers",
        "node_entity_resolution": "entity_resolver",
        "node_seo_page_intelligence": "page_intelligence",
        "node_page_intelligence": "page_intelligence",
        "node_aeo_search_simulation": "search_simulator",
        "node_ai_search_simulation": "search_simulator",
        "node_adversarial_critic": "critic",
        "node_integrity_gate": "integrity_gate",
        "node_causal_bottlenecks": "causal_engine",
        "node_honest_scoring": "scoring_engine",
        "node_outcome_monitoring": "outcome_scheduler",
    }

    async def _node_outcome_monitoring(
        self, analysis_id: str, node_id: str, blackboard: CognitiveBlackboard, ctx: Dict[str, Any], env: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Schedule (or re-schedule) the 30/60/90-day outcome rechecks for this audit."""
        from app.domain.commercial.store import get_outcome_store
        run = self.get_run(analysis_id)
        website_url = getattr(run, "website_url", None) or ctx.get("website_url")
        if not website_url:
            raise RuntimeError("The audit has no website URL to monitor.")
        get_outcome_store().schedule(
            analysis_id=analysis_id,
            website_url=website_url,
            org_id=getattr(run, "org_id", None) or ctx.get("org_id"),
        )
        return {"summary": "Outcome rechecks scheduled at 30, 60 and 90 days", "claims": []}

    async def run_pipeline_node(self, analysis_id: str, node_id: str) -> Dict[str, Any]:
        """Execute one DAG step standalone with the audit's tenant, tier, pillar and crawl settings.

        Fails closed: unknown steps, unmet prerequisites, pipeline-only steps and executor errors
        are reported as failures and never marked completed.
        """
        if node_id not in NODES_REGISTRY:
            return {"success": False, "node_id": node_id, "error": f"Step '{node_id}' not found."}
        controller = get_pipeline_controller(analysis_id)
        node_title = NODES_REGISTRY[node_id].title

        if node_id in PIPELINE_ONLY_NODES:
            msg = (
                f"'{node_title}' only runs inside a full pipeline execution, where its output is "
                "validated, sealed and published to the report. Use Run All to regenerate it."
            )
            controller.log_activity(node_id, "info", "node.pipeline_only", msg)
            return {"success": False, "node_id": node_id, "code": "FULL_PIPELINE_REQUIRED", "deferred": True, "error": msg}

        if not controller.are_dependencies_met(node_id):
            missing = controller.get_missing_dependencies(node_id)
            msg = f"Prerequisites not met for step '{node_id}'. Missing completed dependencies: {missing}"
            controller.log_activity(node_id, "warning", "node.blocked", msg, details={"missing_dependencies": missing})
            return {"success": False, "node_id": node_id, "error": msg, "missing_dependencies": missing}

        ctx = self._run_context(analysis_id)
        if not ctx["website_url"]:
            return {"success": False, "node_id": node_id, "error": f"Analysis run '{analysis_id}' not found."}
        if not ctx["org_id"] or ctx["org_id"].lower() in FORBIDDEN_TENANT_IDENTIFIERS:
            return {"success": False, "node_id": node_id, "error": "A valid tenant is required to execute this step."}

        section_pillar = SECTION_TO_PILLAR.get(NODES_REGISTRY[node_id].section_id)
        if section_pillar and ctx["active_pillars"] and section_pillar not in ctx["active_pillars"]:
            msg = f"{section_pillar.upper()} pillar is not part of this audit (selected: {', '.join(sorted(ctx['active_pillars'])).upper()})."
            controller.mark_node_status(node_id, GraphNodeStatus.SKIPPED)
            controller.log_activity(node_id, "info", "node.skipped", msg)
            return {"success": True, "node_id": node_id, "status": "skipped", "summary": msg}

        blackboard = self._rehydrate_blackboard(analysis_id, ctx["website_url"])
        controller.mark_node_status(node_id, GraphNodeStatus.RUNNING)
        controller.log_activity(node_id, "running", "node.manual_run", f"Running step '{node_title}' independently...")
        await self._emit_event(analysis_id, "specialist_execution", 50, f"Executing step: {node_title}")

        try:
            from app.orchestration.pipeline_trace import trace_scope
            with self._tenant_scope(ctx), trace_scope(analysis_id, node_id=node_id):
                outcome = await self._execute_node(analysis_id, node_id, blackboard, ctx)
        except Exception as err:
            logger.error("Standalone step %s failed for %s: %s", node_id, analysis_id, err, exc_info=True)
            controller.mark_node_status(node_id, GraphNodeStatus.FAILED, error_message=str(err))
            controller.log_activity(node_id, "error", "node.manual_failed", f"Step '{node_title}' failed: {err}")
            await self._emit_event(analysis_id, "specialist_execution", 0, f"Step '{node_title}' failed: {err}", {"node_id": node_id, "error": str(err)})
            return {"success": False, "node_id": node_id, "error": str(err)}

        summary = outcome.get("summary") or ""
        if outcome.get("status") == "skipped":
            controller.mark_node_status(node_id, GraphNodeStatus.SKIPPED)
            controller.log_activity(node_id, "info", "node.skipped", summary or f"Step '{node_title}' skipped")
            return {"success": True, "node_id": node_id, "status": "skipped", "summary": summary}

        claims = blackboard.claim_registry.get_all()
        try:
            self.repository.persist_claims(analysis_id, claims)
        except Exception as pe:
            logger.warning("Could not persist claims after step %s for %s: %s", node_id, analysis_id, pe)
        controller.mark_node_status(node_id, GraphNodeStatus.COMPLETED, output_summary=summary or None, claims_count=len(claims))
        controller.log_activity(node_id, "success", "node.manual_complete", f"Step '{node_title}' completed. {summary}".strip())
        await self._emit_event(analysis_id, "specialist_execution", 65, f"Step '{node_title}' finished. {summary}".strip())
        return {"success": True, "node_id": node_id, "status": "completed", "summary": summary}

    def _node_env(self, blackboard: CognitiveBlackboard, ctx: Dict[str, Any]) -> Dict[str, Any]:
        """Tier, tier features and a page-budgeted model router for a standalone step or agent run."""
        from app.domain.commercial.tiers import get_tier_spec, normalize_tier_id
        tier_id = normalize_tier_id(ctx["audit_tier"], default="premium")
        tier_features = get_tier_spec(tier_id).features
        model_router = ModelRouter(telemetry_tracker=TelemetryTracker())
        if blackboard.pages:
            from dataclasses import asdict

            plan = model_router.apply_page_budget(len(blackboard.pages), depth_mode=tier_features.ai_depth_mode, tier_id=tier_id)
            blackboard.blackboard_state["budget_plan"] = asdict(plan)
        return {"tier_id": tier_id, "tier_features": tier_features, "model_router": model_router}

    async def _execute_node(
        self, analysis_id: str, node_id: str, blackboard: CognitiveBlackboard, ctx: Dict[str, Any]
    ) -> Dict[str, Any]:
        env = self._node_env(blackboard, ctx)

        handler_name = self._SPECIAL_NODE_HANDLERS.get(node_id)
        if handler_name:
            worker_key = self._STANDALONE_WORKER.get(node_id)
            if not worker_key:
                return await getattr(self, handler_name)(analysis_id, node_id, blackboard, ctx, env)
            span_node = {"node_ai_search_simulation": "node_aeo_search_simulation", "node_page_intelligence": "node_seo_page_intelligence"}.get(node_id, node_id)
            span = _wspan(analysis_id, span_node, worker_key, {
                "standalone": True,
                "pages": len(blackboard.pages or []),
                "claims": len(blackboard.claim_registry.get_all()),
                "tier": env.get("tier_id"),
            })
            try:
                result = await getattr(self, handler_name)(analysis_id, node_id, blackboard, ctx, env)
            except Exception as exc:
                span.fail(exc)
                raise
            summary = (result or {}).get("summary") if isinstance(result, dict) else None
            span.done(summary=summary, result={k: v for k, v in (result or {}).items() if k != "claims"} if isinstance(result, dict) else result)
            return result
        if node_id in NODE_AGENT_MAP:
            return await self._run_node_agents(NODE_AGENT_MAP[node_id], blackboard, ctx, env)
        if node_id in LEGACY_WAVE_NODE_RANGES:
            first, last = LEGACY_WAVE_NODE_RANGES[node_id]
            waves = topological_waves(SPECIALIST_AGENTS_V3)
            agent_ids = [aid for wave in waves[first:(last + 1 if last is not None else None)] for aid in wave]
            return await self._run_node_agents(agent_ids, blackboard, ctx, env)
        raise RuntimeError(f"No standalone executor is registered for step '{node_id}'.")

    async def _hydrate_live_data(self, blackboard: CognitiveBlackboard, ctx: Dict[str, Any], env: Dict[str, Any]) -> None:
        """
        Give a re-run of a live-data GEO/AEO step the live results the full run produced. A
        blackboard rebuilt from storage has pages, evidence and claims but not these, so the
        agents would otherwise report the data as missing.
        """
        state = blackboard.blackboard_state
        run = self.get_run(blackboard.run_id) if getattr(blackboard, "run_id", None) else None
        report = getattr(run, "report", None) if run is not None else None
        if getattr(blackboard, "ai_visibility_scorecard", None) is None and report is not None:
            card = getattr(report, "ai_visibility_scorecard", None)
            if card is not None:
                blackboard.ai_visibility_scorecard = card
                state["ai_visibility_scorecard"] = card.model_dump(mode="json") if hasattr(card, "model_dump") else card
        if not state.get("ai_citation_dashboard") and report is not None and getattr(report, "ai_citation_dashboard", None):
            state["ai_citation_dashboard"] = report.ai_citation_dashboard
        if not getattr(blackboard, "commercial_evaluations", None) and report is not None and getattr(report, "commercial_evaluations", None):
            blackboard.commercial_evaluations = list(report.commercial_evaluations)
        tier_features = env.get("tier_features")
        if "ga4_ai_referrals" not in state:
            if tier_features is not None and getattr(tier_features, "enable_ga4_gsc", False):
                try:
                    from app.connectors.google.ai_referrals import load_ai_referrals_for_org
                    state["ga4_ai_referrals"] = await load_ai_referrals_for_org(ctx.get("org_id"))
                except Exception:
                    state["ga4_ai_referrals"] = {"state": "FETCH_FAILED"}
            else:
                state["ga4_ai_referrals"] = {"state": "LOCKED_BY_TIER"}

    async def _run_node_agents(
        self, agent_ids: List[str], blackboard: CognitiveBlackboard, ctx: Dict[str, Any], env: Dict[str, Any]
    ) -> Dict[str, Any]:
        if not agent_ids:
            return {"summary": "No specialists assigned to this step."}
        from app.orchestration.agent_pool import LIVE_DATA_AGENTS
        if LIVE_DATA_AGENTS.intersection(agent_ids):
            await self._hydrate_live_data(blackboard, ctx, env)
        pool = AgentPool(env["model_router"])
        res = await pool.run_agents(
            agent_ids, blackboard, active_pillars=ctx["active_pillars"], audit_tier=env["tier_id"]
        )
        attempted = res["requested"] - res["skipped"]
        if attempted > 0 and res["errors"] == attempted:
            reasons = "; ".join(
                f"{aid}: {r.get('unavailable_reason')}" for aid, r in list(res["results"].items())[:3]
            )
            raise RuntimeError(f"All {attempted} specialist(s) failed ({reasons})")
        return {
            "summary": (
                f"{res['requested']} specialists: {res['completed']} completed, {res.get('not_applicable', 0)} not applicable, {res['partial']} partial, "
                f"{res['unavailable'] + res['unmeasured']} unavailable, {res['skipped']} skipped, {res['errors']} errors."
            )
        }

    async def _node_crawl(self, analysis_id, node_id, blackboard, ctx, env) -> Dict[str, Any]:
        if blackboard.crawl_manifest and blackboard.pages:
            return {"summary": f"Reused {len(blackboard.pages)} persisted pages (Run All performs a fresh crawl)."}
        deep_plan = await self._deep_crawl_plan(ctx.get("org_id"), ctx["website_url"], ctx["max_pages"])
        blackboard.blackboard_state["deep_crawl_plan"] = deep_plan
        manifest = await self.crawler.crawl_site_and_analyze(
            target_url=ctx["website_url"],
            evidence_store=blackboard.evidence_store,
            max_pages=ctx["max_pages"],
            priority_urls=deep_plan.get("urls") or None,
            profile=ctx["crawl_profile"],
            js_render_mode=ctx["js_render_mode"],
            crawl_depth=ctx["crawl_depth"],
            max_pagination_depth=ctx["max_pagination_depth"],
            excluded_path_regexes=ctx["excluded_paths"],
            run_id=analysis_id,
            site_type=ctx.get("site_type"),
            audit_tier=env.get("tier_id"),
            audit_depth=ctx.get("audit_depth") or "light",
        )
        self._record_deep_crawl_sample(manifest, deep_plan)
        if not manifest.pages:
            raise RuntimeError(f"No pages could be crawled from {ctx['website_url']}.")
        blackboard.crawl_manifest = manifest
        blackboard.pages = manifest.pages
        self.repository.persist_crawl_pages(analysis_id, manifest.pages)
        self.repository.persist_evidence_items(analysis_id, blackboard.evidence_store.get_all())
        return {"summary": f"Crawled {len(manifest.pages)} pages."}

    async def _node_dom_extraction(self, analysis_id, node_id, blackboard, ctx, env) -> Dict[str, Any]:
        manifest = self._require_manifest(blackboard)
        self._populate_evidence_graph(blackboard, manifest, ctx["website_url"])
        blackboard.site_facts = extract_site_facts(manifest, blackboard.evidence_store)
        return {"summary": f"{blackboard.evidence_store.count()} observations in the evidence graph."}

    async def _node_dns_ssl_headers(self, analysis_id, node_id, blackboard, ctx, env) -> Dict[str, Any]:
        from app.domain.evidence.enrichment import ExternalEvidenceEnricher
        domain = urlparse(ctx["website_url"]).netloc.replace("www.", "")
        items = await ExternalEvidenceEnricher().enrich_domain(domain, blackboard.evidence_store)
        self.repository.persist_evidence_items(analysis_id, blackboard.evidence_store.get_all())
        return {"summary": f"{len(items)} external evidence items (DNS, TLS, headers, CrUX)."}

    async def _node_deterministic_analyzers(self, analysis_id, node_id, blackboard, ctx, env) -> Dict[str, Any]:
        manifest = self._require_manifest(blackboard)
        bundle = await self._run_deterministic_analyzers(
            eval_pages=manifest.pages,
            manifest=manifest,
            blackboard=blackboard,
            domain=manifest.domain,
            website_url=ctx["website_url"],
        )
        return {"summary": f"{len(bundle['deterministic_findings'])} deterministic findings."}

    async def _node_entity_resolution(self, analysis_id, node_id, blackboard, ctx, env) -> Dict[str, Any]:
        from app.seo.business.entity_resolver import UniversalEntityResolver
        manifest = self._require_manifest(blackboard)
        entity = UniversalEntityResolver.resolve_from_evidence(
            website_url=ctx["website_url"],
            pages=manifest.pages,
            profile=blackboard.business_profile,
        )
        blackboard.resolved_entity = entity
        if entity and entity.name:
            blackboard.business_profile.business_name = entity.name
            if entity.category and not blackboard.business_profile.industry:
                blackboard.business_profile.industry = entity.category
            blackboard.evidence_store.add_observation("business_name", entity.name, source="html", url=ctx["website_url"])
        return {"summary": f"Canonical entity: {entity.name if entity and entity.name else 'unresolved'}."}

    async def _node_business_understanding(self, analysis_id, node_id, blackboard, ctx, env) -> Dict[str, Any]:
        if ctx.get("site_type") and not blackboard.user_declared_site_type:
            blackboard.user_declared_site_type = ctx["site_type"]
            blackboard.user_declared_site_type_notes = ctx.get("declared_site_type_notes")
        span = _wspan(analysis_id, node_id, "business_understanding", {"standalone": True, "pages": len(blackboard.pages or []), "declared_site_type": blackboard.user_declared_site_type})
        try:
            await BusinessUnderstandingOrchestrator(env["model_router"]).execute_business_understanding(blackboard)
        except Exception as exc:
            span.fail(exc)
            raise
        span.done(summary=f"Industry: {getattr(blackboard.business_profile, 'industry', None) or 'unknown'}", result=blackboard.business_profile)
        span = _wspan(analysis_id, node_id, "business_intelligence_layer", {"pages": len(blackboard.pages or [])})
        try:
            from app.orchestration.business_intelligence.runtime_bridge import run_business_intelligence_into_blackboard
            await run_business_intelligence_into_blackboard(
                analysis_id=analysis_id,
                blackboard=blackboard,
                model_router=env["model_router"],
                org_id=str(ctx.get("org_id") or ""),
            )
            span.done(summary="Business profile handed to the business specialists", result=blackboard.blackboard_state.get("business_layer_report_handoff"))
        except Exception as exc:
            logger.warning("BusinessIntelligenceLayer bridge skipped for %s: %s", analysis_id, exc)
            span.done(status="unavailable", reason=f"Layer skipped: {exc}")
        # Agents 0-5 ran with AI once in the layer above. Here they make no model call: each one
        # turns the layer's validated findings (business_layer_report_handoff) into its report
        # results and adds its non-AI checks. business.intent.v3 is not in the layer and keeps its
        # own model call. If the layer did not run at all, the agents fall back to one normal run.
        agents = await self._run_node_agents(NODE_AGENT_MAP[node_id], blackboard, ctx, env)
        return {"summary": f"Business identity resolved. {agents['summary']}"}

    async def _node_page_intelligence(self, analysis_id, node_id, blackboard, ctx, env) -> Dict[str, Any]:
        if env["tier_features"].copywriting_page_cap == 0:
            return {"status": "skipped", "summary": f"Page copywriting is not included in tier '{env['tier_id']}'."}
        self._require_manifest(blackboard)
        await PageIntelligenceAgent(env["model_router"]).run(blackboard)
        return {"summary": f"Page-level SEO and copy reports for {len(blackboard.pages)} page(s)."}

    async def _node_ai_search_simulation(self, analysis_id, node_id, blackboard, ctx, env) -> Dict[str, Any]:
        team = TeamOrchestrator(env["model_router"])
        await team.worker_simulator.execute_task("ai_search_simulation", blackboard)
        return {"summary": "AI answer-engine simulation completed."}

    async def _node_adversarial_critic(self, analysis_id, node_id, blackboard, ctx, env) -> Dict[str, Any]:
        tier_features = env["tier_features"]
        if tier_features.critic_mode != "none":
            team = TeamOrchestrator(env["model_router"])
            critic_res = await team.worker_critic.execute_task("34_adversarial_verification", blackboard)
            blackboard.blackboard_state["critic_gate"] = {
                "status": "completed",
                "mode": tier_features.critic_mode,
                "verified_count": len(critic_res.get("verified_claims") or []),
                "rejected_count": len(critic_res.get("rejected_claims") or []),
                "deflated_count": len(critic_res.get("deflated_claims") or []),
                "contradictions_count": len(critic_res.get("contradictions") or []),
                "batches_executed": critic_res.get("batches_executed", 1),
                "total_audited": critic_res.get("total_audited", 0),
            }
            critic_note = f"critic audited {critic_res.get('total_audited', 0)} claim(s)"
        else:
            blackboard.blackboard_state["critic_gate"] = {
                "status": "locked_by_tier",
                "mode": "none",
                "note": f"Adversarial AI critic is not included in tier '{env['tier_id']}'.",
            }
            critic_note = "AI critic locked by tier"
        agents = await self._run_node_agents(NODE_AGENT_MAP[node_id], blackboard, ctx, env)
        from app.orchestration.cognition.contradiction_engine import ContradictionEngine
        conflicts = ContradictionEngine().detect_contradictions(blackboard.claim_registry.get_all()) or []
        blackboard.blackboard_state["contradiction_report"] = {
            "status": "completed",
            "conflicts_detected": len(conflicts),
            "conflicts": conflicts[:20],
        }
        return {"summary": f"{critic_note}; {len(conflicts)} contradiction(s). {agents['summary']}"}

    async def _node_integrity_gate(self, analysis_id, node_id, blackboard, ctx, env) -> Dict[str, Any]:
        from app.orchestration.cognition.finding_rubric import apply_rubric_to_claim
        current_claims = blackboard.claim_registry.get_all()
        gate_res = integrity_gate.validate_claims_and_evidence(
            current_claims, blackboard.evidence_store, blackboard.claim_registry
        )
        blackboard.blackboard_state["integrity_gate"] = gate_res.model_dump()
        for claim in current_claims:
            apply_rubric_to_claim(claim, blackboard.evidence_store)
        return {"summary": f"Integrity gate evaluated {len(current_claims)} claim(s)."}

    async def _node_causal_bottlenecks(self, analysis_id, node_id, blackboard, ctx, env) -> Dict[str, Any]:
        agents = await self._run_node_agents(NODE_AGENT_MAP[node_id], blackboard, ctx, env)
        current_claims = blackboard.claim_registry.get_all()
        gaps = self.gap_detector.detect_gaps(current_claims, blackboard.evidence_store, blackboard.pages)
        blackboard.blackboard_state["evidence_gaps"] = [g.model_dump() for g in gaps]
        bottlenecks = await self.causal_engine.analyze_root_causes_ai(
            claims=current_claims,
            business_profile=blackboard.business_profile,
            crawl_summary=blackboard.crawl_manifest.crawl_health if blackboard.crawl_manifest else None,
            model_router=env["model_router"],
        )
        blackboard.blackboard_state["root_causes"] = [b.model_dump() for b in bottlenecks]
        return {"summary": f"{len(bottlenecks)} root-cause bottleneck(s), {len(gaps)} evidence gap(s). {agents['summary']}"}

    async def _node_honest_scoring(self, analysis_id, node_id, blackboard, ctx, env) -> Dict[str, Any]:
        from app.remediation.deduplicator import FindingDeduplicator
        eval_pages = blackboard.pages or []
        website_url = blackboard.website_url or ""
        domain_val = blackboard.crawl_manifest.domain if blackboard.crawl_manifest else ""
        if not domain_val and website_url:
            domain_val = urlparse(website_url).netloc.replace("www.", "")

        # Score over findings derived from the current claims and deterministic results, as the
        # full pipeline does, rather than over whatever findings a previous execution left behind.
        current_claims = blackboard.claim_registry.get_all()
        raw_findings = self.decision_engine.synthesize_findings(current_claims, blackboard.evidence_store)
        for det_f in blackboard.blackboard_state.get("deterministic_findings") or []:
            if not any(x.finding_id == det_f.finding_id for x in raw_findings):
                raw_findings.append(det_f)
        blackboard.findings = FindingDeduplicator.deduplicate(raw_findings)

        has_ext_authority = bool(blackboard.blackboard_state.get("external_authority_connected", False))
        if not has_ext_authority and ctx["org_id"] and domain_val:
            try:
                from app.connectors.authority.audit_bridge import build_audit_attachment
                att = build_audit_attachment(
                    project_id=ctx["org_id"],
                    domain=domain_val,
                    pages=eval_pages,
                    evidence_store=getattr(blackboard, "evidence_store", None),
                )
                for c in att.get("report", {}).get("coverage", []):
                    c_status = c.get("connection_status") if isinstance(c, dict) else getattr(c, "connection_status", None)
                    c_data = c.get("data_state") if isinstance(c, dict) else getattr(c, "data_state", None)
                    legacy_status = c.get("status") if isinstance(c, dict) else getattr(c, "status", None)
                    if (c_status == "CONNECTED" or legacy_status == "CONNECTED") and c_data in ("MEASURED", "PARTIALLY_MEASURED", "OK", "FRESH", "STALE"):
                        has_ext_authority = True
                        break
                    if c_data in ("MEASURED", "PARTIALLY_MEASURED"):
                        has_ext_authority = True
                        break
                    if legacy_status == "CONNECTED" and c_data is None:
                        has_ext_authority = True
                        break
                if not has_ext_authority and len(att.get("domain_findings", [])) > 0:
                    has_ext_authority = True
            except Exception as ea_err:
                logger.debug("External authority check in node_honest_scoring: %s", ea_err)

        has_schema = any(len(getattr(p, "schema_types", []) or []) > 0 for p in eval_pages) if eval_pages else blackboard.blackboard_state.get("has_schema", False)
        is_https = website_url.startswith("https://") if website_url else False
        readability = blackboard.blackboard_state.get("readability_score")
        live_citation = blackboard.blackboard_state.get("live_citation_score")
        live_bench = blackboard.blackboard_state.get("live_bench")
        geo_readiness = getattr(blackboard, "geo_readiness", None)
        evaluations = blackboard.commercial_evaluations or blackboard.ai_search_evaluations or []

        scores = self.scoring_engine.calculate_scores(
            manifest=blackboard.crawl_manifest,
            findings=blackboard.findings or [],
            claims=current_claims,
            evidence_store=blackboard.evidence_store,
            pages=eval_pages,
            evaluations=evaluations,
            business_profile=blackboard.business_profile,
            has_schema=has_schema,
            is_https=is_https,
            readability=readability,
            external_authority_connected=has_ext_authority,
            live_citation_score=live_citation,
            live_benchmark_data=live_bench,
        )
        extractability = getattr(geo_readiness, "extractability_score", None) if geo_readiness is not None else None
        if scores is not None and extractability is not None:
            self.scoring_engine.apply_measured_geo_score(scores, extractability)
        blackboard.scores = scores
        blackboard.honest_scores = self.scoring_engine.calculate_honest_scores(
            findings=blackboard.findings or [],
            business_profile=blackboard.business_profile,
            commercial_evals=evaluations,
            has_schema=has_schema,
            is_https=is_https,
            readability=readability,
            geo_readiness=geo_readiness,
            live_citation_score=live_citation,
            live_benchmark_data=live_bench,
            external_authority_connected=has_ext_authority,
            manifest=blackboard.crawl_manifest,
            pages=eval_pages,
        )
        return {"summary": f"Scored {len(blackboard.findings or [])} finding(s). Preview only: Run All publishes scores to the report."}

    # ------------------------------------------------------------------
    # Manual run queue
    # ------------------------------------------------------------------

    def _pipeline_job_label(self, kind: str, target_id: str) -> str:
        return f"{kind}:{target_id}"

    def _analysis_has_running_node(self, analysis_id: str) -> bool:
        controller = get_pipeline_controller(analysis_id)
        controller.refresh_from_store()  # another worker may be running a step
        return any(state.status == GraphNodeStatus.RUNNING for state in controller.nodes_state.values())

    def _ensure_pipeline_worker(self, analysis_id: str) -> None:
        current = self._pipeline_worker.get(analysis_id)
        if current is not None and not current.done():
            return
        self._pipeline_worker[analysis_id] = self._spawn(
            self._drain_pipeline_queue(analysis_id),
            name=f"pipeline-queue:{analysis_id}",
        )

    def _record_job_result(self, analysis_id: str, label: str, result: Dict[str, Any]) -> None:
        self._pipeline_last_result[analysis_id] = {
            "job": label,
            "success": bool(result.get("success")),
            "error": result.get("error"),
            "code": result.get("code"),
            "failed_node": result.get("failed_node"),
            "deferred_nodes": result.get("deferred_nodes") or [],
            "finished_at": datetime.now(timezone.utc).isoformat(),
        }

    async def _drain_pipeline_queue(self, analysis_id: str) -> None:
        from app.orchestration.pipeline_state_store import pipeline_state_store
        try:
            while True:
                queue = self._pipeline_queue.get(analysis_id) or []
                if not queue:
                    break
                kind, target_id = queue.pop(0)
                label = self._pipeline_job_label(kind, target_id)
                # Cross-worker lock: only one process runs manual steps for an audit at a time.
                if not pipeline_state_store.acquire_lease(analysis_id):
                    self._record_job_result(analysis_id, label, {
                        "success": False,
                        "error": "Another server is already running steps for this audit. Try again when it finishes.",
                    })
                    self._pipeline_queue.pop(analysis_id, None)
                    break
                self._pipeline_active[analysis_id] = label
                try:
                    if kind == "section":
                        result = await self.run_pipeline_section(analysis_id, target_id)
                    elif kind == "agent":
                        result = await self.run_pipeline_agent(analysis_id, target_id)
                    elif kind == "plan":
                        mode, _, plan_node = target_id.partition(":")
                        result = await self.run_pipeline_plan(analysis_id, plan_node, mode)
                    else:
                        result = await self.run_pipeline_node(analysis_id, target_id)
                    self._record_job_result(analysis_id, label, result or {"success": False, "error": "No result returned."})
                except Exception as exc:
                    logger.exception("Queued %s failed for %s", label, analysis_id)
                    self._record_job_result(analysis_id, label, {"success": False, "error": str(exc)})
                finally:
                    if self._pipeline_active.get(analysis_id) == label:
                        self._pipeline_active.pop(analysis_id, None)
        finally:
            if not self._pipeline_queue.get(analysis_id):
                pipeline_state_store.release_lease(analysis_id)
            current = self._pipeline_worker.get(analysis_id)
            if current is asyncio.current_task():
                self._pipeline_worker.pop(analysis_id, None)
            if self._pipeline_queue.get(analysis_id):
                self._ensure_pipeline_worker(analysis_id)

    def _queue_pipeline_job(self, analysis_id: str, kind: str, target_id: str) -> str:
        """Queue a section or node run. Returns 'started', 'already_running' or 'full_run_active'."""
        label = self._pipeline_job_label(kind, target_id)
        active = self._pipeline_active.get(analysis_id)
        queued = [self._pipeline_job_label(item_kind, item_id) for item_kind, item_id in self._pipeline_queue.get(analysis_id, [])]
        if label == active or label in queued:
            return "already_running"
        from app.orchestration.pipeline_state_store import pipeline_state_store
        if pipeline_state_store.lease_held_elsewhere(analysis_id):
            return "already_running"
        # The main audit owns the blackboard while one of its nodes is running.
        # A second AEO execution on that same run is what the gateway was killing at 180s.
        if active is None and not queued and self._analysis_has_running_node(analysis_id):
            return "already_running"
        if self._full_run_active(analysis_id):
            return "full_run_active"
        self._pipeline_queue.setdefault(analysis_id, []).append((kind, target_id))
        self._ensure_pipeline_worker(analysis_id)
        return "started"

    _FULL_RUN_ACTIVE_ERROR = "A full pipeline run is queued or in progress for this audit. Wait for it to finish."

    def enqueue_pipeline_section(self, analysis_id: str, section_id: str) -> Dict[str, Any]:
        """Accept a section run without waiting for its model calls."""
        section_id = PILLAR_TO_SECTION.get(section_id.lower(), section_id)
        sec_def = next((s for s in SECTIONS_REGISTRY if s.section_id == section_id), None)
        if not sec_def:
            return {"success": False, "error": f"Section '{section_id}' not found in registry."}
        status = self._queue_pipeline_job(analysis_id, "section", section_id)
        if status == "full_run_active":
            return {"success": False, "code": "FULL_RUN_ACTIVE", "error": self._FULL_RUN_ACTIVE_ERROR}
        return {
            "success": True,
            "status": status,
            "section_id": section_id,
            "title": sec_def.title,
        }

    def enqueue_pipeline_node(self, analysis_id: str, node_id: str) -> Dict[str, Any]:
        """Accept a single-step run without waiting for its model calls."""
        if node_id not in NODES_REGISTRY:
            return {"success": False, "error": f"Step '{node_id}' not found."}
        if node_id in PIPELINE_ONLY_NODES:
            return {
                "success": False,
                "code": "FULL_PIPELINE_REQUIRED",
                "error": f"'{NODES_REGISTRY[node_id].title}' only runs inside a full pipeline execution. Use Run All.",
            }
        controller = get_pipeline_controller(analysis_id)
        controller.refresh_from_store()  # a worker process may have completed the prerequisites
        if not controller.are_dependencies_met(node_id):
            missing = controller.get_missing_dependencies(node_id)
            return {
                "success": False,
                "error": f"Prerequisites not met for step '{node_id}'. Missing completed dependencies: {missing}",
                "missing_dependencies": missing,
            }
        status = self._queue_pipeline_job(analysis_id, "node", node_id)
        if status == "full_run_active":
            return {"success": False, "code": "FULL_RUN_ACTIVE", "error": self._FULL_RUN_ACTIVE_ERROR}
        return {"success": True, "status": status, "node_id": node_id}

    async def run_pipeline_section(self, analysis_id: str, section_id: str) -> Dict[str, Any]:
        """Execute a section's steps in order. Stops at the first failure; defers pipeline-only steps."""
        section_id = PILLAR_TO_SECTION.get(section_id.lower(), section_id)
        controller = get_pipeline_controller(analysis_id)
        sec_def = next((s for s in SECTIONS_REGISTRY if s.section_id == section_id), None)
        if not sec_def:
            return {"success": False, "error": f"Section '{section_id}' not found in registry."}

        executed_nodes = []
        deferred_nodes = [nid for nid in sec_def.node_ids if nid in PIPELINE_ONLY_NODES]
        for nid in sec_def.node_ids:
            if nid in PIPELINE_ONLY_NODES:
                continue
            res = await self.run_pipeline_node(analysis_id, nid)
            executed_nodes.append({"node_id": nid, "result": res})
            if not res.get("success"):
                msg = f"{sec_def.title} stopped at '{NODES_REGISTRY[nid].title}': {res.get('error')}"
                controller.log_activity(nid, "error", "section.failed", msg)
                return {
                    "success": False,
                    "section_id": section_id,
                    "failed_node": nid,
                    "error": res.get("error"),
                    "executed_nodes": executed_nodes,
                    "deferred_nodes": deferred_nodes,
                }

        if deferred_nodes:
            controller.log_activity(
                deferred_nodes[0],
                "info",
                "section.deferred",
                f"{len(deferred_nodes)} step(s) in {sec_def.title} only run in a full pipeline execution (Run All): "
                + ", ".join(NODES_REGISTRY[n].title for n in deferred_nodes),
            )
        return {
            "success": True,
            "section_id": section_id,
            "title": sec_def.title,
            "executed_nodes": executed_nodes,
            "deferred_nodes": deferred_nodes,
        }

    # ------------------------------------------------------------------
    # Pipeline Canvas: single-agent runs and run-from-here / run-up-to-here plans
    # ------------------------------------------------------------------

    _FAILED_AGENT_STATUSES = frozenset({"error", "failed"})

    def agent_results_for(self, analysis_id: str) -> Dict[str, Dict[str, Any]]:
        """Durable specialist results merged with the live blackboard (live wins)."""
        from app.orchestration.agent_execution_ledger import load_agent_executions
        durable = load_agent_executions(analysis_id)
        blackboard = self.blackboards.get(analysis_id)
        live = (blackboard.blackboard_state.get("agent_results") if blackboard else {}) or {}
        return {**durable, **live}

    def agent_missing_prerequisites(
        self, analysis_id: str, agent_id: str, results: Optional[Dict[str, Dict[str, Any]]] = None
    ) -> Dict[str, List[str]]:
        """Steps and specialists that must finish before this specialist may run on its own."""
        from app.orchestration.pipeline_trace import node_for_agent
        defn = SPECIALIST_AGENTS_V3[agent_id]
        node_id = node_for_agent(agent_id)
        controller = get_pipeline_controller(analysis_id)
        missing_steps = controller.get_missing_dependencies(node_id) if node_id else []
        results = results if results is not None else self.agent_results_for(analysis_id)
        missing_agents = [
            dep for dep in (defn.dependencies or [])
            if dep not in results or str((results.get(dep) or {}).get("status") or "") in self._FAILED_AGENT_STATUSES
        ]
        return {"steps": missing_steps, "agents": missing_agents}

    def enqueue_pipeline_agent(self, analysis_id: str, agent_id: str) -> Dict[str, Any]:
        """Accept a single-specialist run without waiting for its model calls."""
        if agent_id not in SPECIALIST_AGENTS_V3:
            return {"success": False, "error": f"Specialist '{agent_id}' not found."}
        missing = self.agent_missing_prerequisites(analysis_id, agent_id)
        if missing["steps"] or missing["agents"]:
            return {
                "success": False,
                "error": self._missing_message(agent_id, missing),
                "missing_dependencies": missing["steps"] + missing["agents"],
            }
        status = self._queue_pipeline_job(analysis_id, "agent", agent_id)
        if status == "full_run_active":
            return {"success": False, "code": "FULL_RUN_ACTIVE", "error": self._FULL_RUN_ACTIVE_ERROR}
        return {"success": True, "status": status, "agent_id": agent_id}

    @staticmethod
    def _missing_message(agent_id: str, missing: Dict[str, List[str]]) -> str:
        parts = []
        if missing["steps"]:
            parts.append("steps " + ", ".join(missing["steps"]))
        if missing["agents"]:
            parts.append("specialists " + ", ".join(missing["agents"]))
        return f"Prerequisites not met for specialist '{agent_id}'. Finish first: {'; '.join(parts)}."

    async def run_pipeline_agent(self, analysis_id: str, agent_id: str) -> Dict[str, Any]:
        """Execute one specialist standalone. Fails closed on unmet prerequisites; never marks its step completed."""
        from app.orchestration.pipeline_trace import node_for_agent, trace_scope
        if agent_id not in SPECIALIST_AGENTS_V3:
            return {"success": False, "agent_id": agent_id, "error": f"Specialist '{agent_id}' not found."}
        defn = SPECIALIST_AGENTS_V3[agent_id]
        node_id = node_for_agent(agent_id) or "node_crawl"
        controller = get_pipeline_controller(analysis_id)

        missing = self.agent_missing_prerequisites(analysis_id, agent_id)
        if missing["steps"] or missing["agents"]:
            msg = self._missing_message(agent_id, missing)
            controller.log_activity(node_id, "warning", "agent.blocked", msg, details={"agent_id": agent_id, **missing})
            return {"success": False, "agent_id": agent_id, "error": msg}

        ctx = self._run_context(analysis_id)
        if not ctx["website_url"]:
            return {"success": False, "agent_id": agent_id, "error": f"Analysis run '{analysis_id}' not found."}
        if not ctx["org_id"] or ctx["org_id"].lower() in FORBIDDEN_TENANT_IDENTIFIERS:
            return {"success": False, "agent_id": agent_id, "error": "A valid tenant is required to execute this specialist."}

        blackboard = self._rehydrate_blackboard(analysis_id, ctx["website_url"])
        # Give the specialist the upstream results earlier runs produced (the rebuilt blackboard has none).
        live_results = blackboard.blackboard_state.setdefault("agent_results", {})
        for aid, rec in self.agent_results_for(analysis_id).items():
            live_results.setdefault(aid, rec)

        controller.log_activity(node_id, "running", "agent.manual_run", f"Running specialist '{defn.agent_name}' ({agent_id}) independently...", details={"agent_id": agent_id})
        try:
            with self._tenant_scope(ctx), trace_scope(analysis_id, node_id=node_id):
                env = self._node_env(blackboard, ctx)
                await self._run_node_agents([agent_id], blackboard, ctx, env)
        except Exception as err:
            logger.error("Standalone specialist %s failed for %s: %s", agent_id, analysis_id, err, exc_info=True)
            controller.log_activity(node_id, "error", "agent.manual_failed", f"Specialist '{defn.agent_name}' failed: {err}", details={"agent_id": agent_id})
            return {"success": False, "agent_id": agent_id, "error": str(err)}

        result = blackboard.blackboard_state.get("agent_results", {}).get(agent_id) or {}
        try:
            self.repository.persist_claims(analysis_id, blackboard.claim_registry.get_all())
        except Exception as pe:
            logger.warning("Could not persist claims after specialist %s for %s: %s", agent_id, analysis_id, pe)
        status = str(result.get("status") or "unknown")
        claims = len(result.get("claims") or [])
        reason = result.get("unavailable_reason")
        level = "success" if status == "completed" else ("warning" if status in ("partial", "skipped", "unavailable", "unmeasured") else "error")
        controller.log_activity(
            node_id, level, "agent.manual_complete",
            f"Specialist '{defn.agent_name}' finished: {status}, {claims} claim(s)" + (f" ({reason})" if reason else ""),
            details={"agent_id": agent_id, "status": status, "claims": claims},
        )
        return {"success": status not in self._FAILED_AGENT_STATUSES, "agent_id": agent_id, "status": status, "claims": claims, "error": reason if status in self._FAILED_AGENT_STATUSES else None}

    @staticmethod
    def _node_topological_order() -> List[str]:
        """Every pipeline step in dependency order (registry order breaks ties)."""
        order: List[str] = []
        indeg = {nid: len([d for d in n.dependencies if d in NODES_REGISTRY]) for nid, n in NODES_REGISTRY.items()}
        children: Dict[str, List[str]] = {nid: [] for nid in NODES_REGISTRY}
        for nid, n in NODES_REGISTRY.items():
            for d in n.dependencies:
                if d in children:
                    children[d].append(nid)
        ready = [nid for nid in NODES_REGISTRY if indeg[nid] == 0]
        while ready:
            nid = ready.pop(0)
            order.append(nid)
            for c in children[nid]:
                indeg[c] -= 1
                if indeg[c] == 0:
                    ready.append(c)
        order.extend(nid for nid in NODES_REGISTRY if nid not in order)  # cycles: keep registry order
        return order

    def pipeline_plan(self, analysis_id: str, node_id: str, mode: str) -> Dict[str, Any]:
        """Steps a run-up-to-here (upstream) or run-from-here (downstream) request executes, in order."""
        if node_id not in NODES_REGISTRY:
            raise LookupError(f"Step '{node_id}' not found.")
        if mode not in ("upstream", "downstream"):
            raise ValueError("mode must be 'upstream' or 'downstream'.")
        controller = get_pipeline_controller(analysis_id)
        controller.refresh_from_store()
        selected = {node_id}
        if mode == "upstream":
            stack = [node_id]
            while stack:
                for dep in NODES_REGISTRY[stack.pop()].dependencies:
                    if dep in NODES_REGISTRY and dep not in selected and controller.get_node_status(dep) != GraphNodeStatus.COMPLETED:
                        selected.add(dep)
                        stack.append(dep)
        else:
            changed = True
            while changed:
                changed = False
                for nid, n in NODES_REGISTRY.items():
                    if nid not in selected and any(d in selected for d in n.dependencies):
                        selected.add(nid)
                        changed = True
        ordered = [nid for nid in self._node_topological_order() if nid in selected]
        runnable = [nid for nid in ordered if nid not in PIPELINE_ONLY_NODES]
        deferred = [nid for nid in ordered if nid in PIPELINE_ONLY_NODES]
        blocked = sorted({
            dep for nid in runnable for dep in NODES_REGISTRY[nid].dependencies
            if dep not in selected and controller.get_node_status(dep) != GraphNodeStatus.COMPLETED
        })
        # A deferred (pipeline-only) step cannot satisfy a later step in the same plan.
        blocked += [d for d in deferred if any(d in NODES_REGISTRY[n].dependencies for n in runnable)]
        return {"node_id": node_id, "mode": mode, "steps": runnable, "deferred": deferred, "blocked_by": blocked}

    def enqueue_pipeline_plan(self, analysis_id: str, node_id: str, mode: str) -> Dict[str, Any]:
        try:
            plan = self.pipeline_plan(analysis_id, node_id, mode)
        except (LookupError, ValueError) as exc:
            return {"success": False, "error": str(exc)}
        if not plan["steps"]:
            return {"success": False, "code": "FULL_PIPELINE_REQUIRED", "error": "Every step in this plan only runs inside a full pipeline execution. Use Run All.", "plan": plan}
        if plan["blocked_by"]:
            return {"success": False, "error": f"Steps outside this plan must complete first: {', '.join(plan['blocked_by'])}", "missing_dependencies": plan["blocked_by"], "plan": plan}
        status = self._queue_pipeline_job(analysis_id, "plan", f"{mode}:{node_id}")
        if status == "full_run_active":
            return {"success": False, "code": "FULL_RUN_ACTIVE", "error": self._FULL_RUN_ACTIVE_ERROR}
        return {"success": True, "status": status, "plan": plan}

    async def run_pipeline_plan(self, analysis_id: str, node_id: str, mode: str) -> Dict[str, Any]:
        """Run a plan's steps in dependency order; stop at the first failure."""
        try:
            plan = self.pipeline_plan(analysis_id, node_id, mode)
        except (LookupError, ValueError) as exc:
            return {"success": False, "error": str(exc)}
        controller = get_pipeline_controller(analysis_id)
        label = "Run up to" if mode == "upstream" else "Run from"
        controller.log_activity(node_id, "info", "plan.started", f"{label} '{NODES_REGISTRY[node_id].title}': {len(plan['steps'])} step(s)", details=plan)
        executed = []
        for nid in plan["steps"]:
            res = await self.run_pipeline_node(analysis_id, nid)
            executed.append({"node_id": nid, "result": res})
            if not res.get("success"):
                controller.log_activity(nid, "error", "plan.failed", f"{label} '{NODES_REGISTRY[node_id].title}' stopped at '{NODES_REGISTRY[nid].title}': {res.get('error')}")
                return {"success": False, "failed_node": nid, "error": res.get("error"), "executed_nodes": executed, "deferred_nodes": plan["deferred"]}
        return {"success": True, "executed_nodes": executed, "deferred_nodes": plan["deferred"]}

    # ------------------------------------------------------------------
    # Full pipeline re-run ("Run All")
    # ------------------------------------------------------------------

    def full_rerun_conflict(self, analysis_id: str) -> Optional[str]:
        """Return a human-readable reason a full re-run cannot start now, or None."""
        if self._full_run_active(analysis_id):
            return self._FULL_RUN_ACTIVE_ERROR
        if self._pipeline_active.get(analysis_id) or self._pipeline_queue.get(analysis_id):
            return "Individual steps are still running for this audit. Wait for them to finish."
        if self._analysis_has_running_node(analysis_id):
            return "A pipeline step is still running for this audit. Wait for it to finish or pause the audit."
        return None

    def full_rerun_plan(self, analysis_id: str) -> Dict[str, Any]:
        """Parameters a full re-run will use: the original audit's tier, page count and options."""
        ctx = self._run_context(analysis_id)
        if not ctx["website_url"]:
            raise LookupError(f"Analysis run '{analysis_id}' not found.")
        return ctx

    def start_full_rerun(
        self,
        analysis_id: str,
        *,
        credits_charged: int = 0,
        credit_reference_id: Optional[str] = None,
    ) -> str:
        """Reset step state and enqueue the canonical pipeline on the durable job queue.

        The re-run uses exactly the original audit's parameters, crawls afresh and, on success,
        replaces the published report. Returns the durable job id.
        """
        conflict = self.full_rerun_conflict(analysis_id)
        if conflict:
            raise RuntimeError(conflict)
        ctx = self.full_rerun_plan(analysis_id)
        if not ctx["org_id"] or ctx["org_id"].lower() in FORBIDDEN_TENANT_IDENTIFIERS:
            raise ValueError("A valid tenant is required to re-run this audit.")

        payload = dict(ctx["payload"])
        payload.update({
            "analysis_id": analysis_id,
            "website_url": ctx["website_url"],
            "org_id": ctx["org_id"],
            "max_pages": ctx["max_pages"],
            "target_pillars": ctx["target_pillars"],
            "audit_tier": ctx["audit_tier"],
            "credits_charged": int(credits_charged or 0),
            "credit_reference_id": credit_reference_id,
            "crawl_profile": ctx["crawl_profile"] or "standard",
            "js_render_mode": ctx["js_render_mode"],
            "excluded_paths": ctx["excluded_paths"],
            "max_pagination_depth": ctx["max_pagination_depth"],
            "crawl_depth": ctx["crawl_depth"],
            "rerun": True,
        })

        # Start from a clean slate: a stale blackboard would duplicate claims and evidence.
        self.blackboards.pop(analysis_id, None)
        self._pipeline_queue.pop(analysis_id, None)
        self._pipeline_last_result.pop(analysis_id, None)
        get_pipeline_controller(analysis_id).reset_all("Full pipeline re-run queued with the original audit settings.")

        run = self.get_run(analysis_id)
        if run is not None:
            run.status = AnalysisStage.QUEUED
            run.progress_percentage = 0
            run.current_step = "Full re-run queued"
            run.error = None
            run.credits_charged = int(credits_charged or 0)
            self.runs[analysis_id] = run
            self.event_queues.setdefault(analysis_id, asyncio.Queue())
            try:
                self.repository.save_run(run)
            except Exception as exc:
                logger.warning("Could not persist queued state for re-run %s: %s", analysis_id, exc)

        import app.workers.audit_tasks  # noqa: F401  ensure 'audit.execute' handler is registered
        from app.workers.queue import task_queue
        job_id = task_queue.enqueue_job("audit.execute", payload, org_id=ctx["org_id"], analysis_id=analysis_id)
        logger.info("Queued full pipeline re-run %s for %s", job_id, analysis_id)
        return job_id


orchestrator = AnalysisOrchestrator()



def _search_demand_inputs(org_id, website_url):
    """Search Console questions and stored AI-surface checks for this domain (stored data only)."""
    from urllib.parse import urlparse

    from app.orchestration.search_demand import ai_search_surfaces, search_console_questions

    host = (urlparse(website_url).hostname or "").lower().removeprefix("www.")
    try:
        return {"search_console": search_console_questions(org_id, host),
                "ai_search_surfaces": ai_search_surfaces(org_id, host)}
    except Exception as exc:  # noqa: BLE001 - optional inputs never fail the audit
        logger.info("search demand inputs unavailable: %s", type(exc).__name__)
        return {}
