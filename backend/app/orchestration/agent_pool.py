"""
Specialist workforce pool and dependency DAG executor.

Instantiates every specialist in SPECIALIST_AGENTS_V3 and runs them in
topological waves. Independent agents in a wave run concurrently.
"""
from __future__ import annotations

import asyncio
import logging
import re
from collections import defaultdict, deque
from typing import Any, Awaitable, Callable, Dict, List, Optional, Set, Tuple

from app.core.config import settings
from app.orchestration.runtime.registry import SPECIALIST_AGENTS_V3, AgentDefinition, get_agent_definition
from app.orchestration.runtime.specialist import SpecialistAgent
from app.orchestration.runtime.reasoners import (
    TechnicalReasonerAgent,
    GeoAeoReasonerAgent,
    CroExperienceReasonerAgent,
    CrossAnalystAgent,
    CriticAgent,
    SynthesizerAgent,
)
from app.domain.evidence.coverage import EvidenceCoverageCalculator
from app.domain.models import Finding
from app.orchestration.cognition.blackboard import CognitiveBlackboard
from app.orchestration.agent_contracts import validate_agent_result

logger = logging.getLogger("dristik.agent_pool")

# Failures that say the AI service was busy or slow, not that the agent or its input is wrong.
_TRANSIENT_FAILURE = re.compile(
    r"timeout|timed out|circuit breaker|HTTP (?:429|5\d\d)|rate.?limit|overloaded|connection failed|round-robin", re.IGNORECASE)

ProgressCb = Optional[Callable[[str, int, str, Dict[str, Any]], Awaitable[None]]]


def _analysis_id_of(blackboard: CognitiveBlackboard) -> str:
    """The analysis a blackboard belongs to (blackboards carry it as run_id)."""
    return str(getattr(blackboard, "analysis_id", "") or getattr(blackboard, "run_id", "") or "")


def topological_waves(definitions: Dict[str, AgentDefinition]) -> List[List[str]]:
    """Build deterministic Kahn waves and fail closed on invalid dependencies."""
    ids = list(definitions.keys())
    id_set = set(ids)
    unknown_dependencies = sorted({
        str(dep)
        for defn in definitions.values()
        for dep in (defn.dependencies or [])
        if dep not in id_set
    })
    if unknown_dependencies:
        raise ValueError(
            "agent DAG contains dependencies that are not registered: "
            + ", ".join(unknown_dependencies[:30])
        )

    incoming: Dict[str, int] = {agent_id: 0 for agent_id in ids}
    edges: Dict[str, List[str]] = defaultdict(list)
    for agent_id, definition in definitions.items():
        for dependency in definition.dependencies or []:
            edges[dependency].append(agent_id)
            incoming[agent_id] += 1

    ready = deque([agent_id for agent_id in ids if incoming[agent_id] == 0])
    waves: List[List[str]] = []
    seen_ids: set[str] = set()
    while ready:
        wave = list(ready)
        ready.clear()
        waves.append(wave)
        seen_ids.update(wave)
        next_wave: List[str] = []
        for node in wave:
            for child in edges[node]:
                incoming[child] -= 1
                if incoming[child] == 0:
                    next_wave.append(child)
        ready.extend(next_wave)

    if len(seen_ids) != len(ids):
        cyclic = sorted(set(ids) - seen_ids)
        raise ValueError(
            "agent DAG contains a dependency cycle involving: "
            + ", ".join(cyclic[:30])
        )
    return waves

PILLAR_DOMAINS: Dict[str, Set[str]] = {
    "seo": {"TECHNICAL_SEO", "STRUCTURED_DATA", "CONTENT", "COPYWRITING"},
    "geo": {"GEO"},
    "aeo": {"AI_SEARCH", "AEO"},
    "cro": {"EXPERIENCE", "UX_CONVERSION", "COPYWRITING"},
}
CORE_ALWAYS_DOMAINS: Set[str] = {"BUSINESS", "VERIFICATION", "COMPETITOR", "PRESENTATION"}

# Specialists that analyse live AI-engine answers, the answer simulation, or GA4 AI-referral
# traffic. They run in a second pass, after the AI search simulation and the live AI-visibility
# stage have produced that data; in the first pass the data does not exist yet.
LIVE_DATA_AGENTS: Set[str] = {
    "aeo.live_benchmark.v3",
    "aeo.citation_analysis.v3",
    "aeo.competitive_intelligence.v3",
    "aeo.business_attribution.v3",
    "geo.benchmark_orchestrator.v3",
    "geo.prompt_discovery.v3",
    "geo.brand_mention.v3",
    "geo.recommendation_intelligence.v3",
    "geo.citation_intelligence.v3",
    "geo.citation_gap.v3",
    "geo.brand_hallucination.v3",
    "geo.offsite_evidence.v3",
    "geo.competitive_analyst.v3",
    "geo.measurement_analyst.v3",
    "geo.referral_analyst.v3",
    "geo.remediation_planner.v3",
    "geo.verification_engine.v3",
}


class AgentPool:
    """Creates and runs every specialist registered in SPECIALIST_AGENTS_V3."""

    def __init__(self, model_router):
        self.model_router = model_router
        self.agents: Dict[str, SpecialistAgent] = {
            agent_id: SpecialistAgent(defn, model_router)
            for agent_id, defn in SPECIALIST_AGENTS_V3.items()
        }
        self.waves = topological_waves(SPECIALIST_AGENTS_V3)

        # Streamlined Specialist Reasoner Fleet
        self.tech_reasoner = TechnicalReasonerAgent(model_router)
        self.geo_reasoner = GeoAeoReasonerAgent(model_router)
        self.cro_reasoner = CroExperienceReasonerAgent(model_router)
        self.cross_analyst = CrossAnalystAgent()
        self.critic = CriticAgent()
        self.synthesizer = SynthesizerAgent()
        self.coverage_calc = EvidenceCoverageCalculator()

    def __len__(self) -> int:
        return len(self.agents)

    def get(self, agent_id: str) -> Optional[SpecialistAgent]:
        if agent_id in self.agents:
            return self.agents[agent_id]
        defn = get_agent_definition(agent_id)
        if defn and defn.agent_id in self.agents:
            return self.agents[defn.agent_id]
        return None

    async def execute_all(
        self,
        blackboard: CognitiveBlackboard,
        progress_cb: ProgressCb = None,
        base_progress: int = 40,
        end_progress: int = 88,
        active_pillars: Optional[Set[str]] = None,
        audit_tier: Optional[str] = None,
        only: Optional[Set[str]] = None,
        exclude: Optional[Set[str]] = None,
    ) -> Dict[str, Any]:
        """
        Run the specialist waves. `only` / `exclude` select a subset, so the pipeline can run most
        specialists first and the live-data GEO/AEO specialists after the live AI-visibility stage.
        The returned summary and the blackboard coverage always describe every pass so far.
        """
        blackboard.blackboard_state["pipeline_orchestrated"] = True
        selected = [
            aid for wave in self.waves for aid in wave
            if (only is None or aid in only) and (exclude is None or aid not in exclude)
        ]
        selected_set = set(selected)
        total = max(len(selected), 1)
        completed = 0
        summary: Dict[str, Any] = {
            "agents_declared": total,
            "agents_ran": 0,
            "completed": 0,
            "partial": 0,
            "unavailable": 0,
            "unmeasured": 0,
            "skipped": 0,
            "locked_by_tier": 0,
            "errors": 0,
            "waves": len(self.waves),
            "results": {},
        }

        # Determine active domains if selective pillars specified
        normalized_pillars = {p.lower().strip() for p in (active_pillars or set()) if p}
        allowed_domains: Optional[Set[str]] = None
        if normalized_pillars and normalized_pillars != {"seo", "geo", "aeo", "cro"}:
            allowed_domains = set(CORE_ALWAYS_DOMAINS)
            for p in normalized_pillars:
                allowed_domains.update(PILLAR_DOMAINS.get(p, set()))

        tier_id = (audit_tier or "").strip().lower() or None
        ordered_agent_ids = list(self.agents.keys())
        agent_index_map = {aid: idx for idx, aid in enumerate(ordered_agent_ids)}

        # Limit parallel agent tasks per wave to prevent scheduling bursts
        pool_concurrency = max(2, getattr(settings, "LLM_MAX_CONCURRENCY", 2) * 2)
        sem = asyncio.Semaphore(pool_concurrency)

        async def _bounded_run(aid: str) -> Dict[str, Any]:
            if tier_id:
                from app.domain.commercial.tiers import specialist_allowed_for_tier
                if not specialist_allowed_for_tier(tier_id, aid, agent_index_map.get(aid, 0)):
                    return {
                        "agent_id": aid,
                        "status": "skipped",
                        "unavailable_reason": f"Locked by audit tier '{tier_id}'. Upgrade tier to unlock this specialist.",
                        "locked_by_tier": True,
                        "claims": [],
                    }
            if allowed_domains is not None:
                defn = SPECIALIST_AGENTS_V3.get(aid)
                dom = defn.domain if defn else "UNKNOWN"
                if dom not in allowed_domains:
                    return {
                        "agent_id": aid,
                        "status": "skipped",
                        "unavailable_reason": f"Pillar excluded (active pillars: {', '.join(sorted(normalized_pillars))})",
                        "claims": [],
                    }
            async with sem:
                return await self._run_one(aid, blackboard)

        from app.orchestration.agent_execution_ledger import persist_agent_execution
        analysis_id = _analysis_id_of(blackboard)
        failed_dep_statuses = {"error", "failed", "unavailable", "skipped_dependency"}

        retry_allowed = True
        for wave_index, full_wave in enumerate(self.waves):
            wave = [agent_id for agent_id in full_wave if agent_id in selected_set]
            if not wave:
                continue
            existing_results = blackboard.blackboard_state.setdefault("agent_results", {})
            runnable_wave = []
            for agent_id in wave:
                defn = SPECIALIST_AGENTS_V3[agent_id]
                failed_deps = [
                    dep
                    for dep in (defn.dependencies or ())
                    if dep in selected_set
                    and (existing_results.get(dep) or {}).get("status") in failed_dep_statuses
                ]
                if failed_deps:
                    completed += 1
                    record = {
                        "agent_id": agent_id,
                        "status": "skipped_dependency",
                        "unavailable_reason": f"Blocked by failed dependency: {', '.join(failed_deps)}",
                        "claims": [],
                    }
                    existing_results[agent_id] = record
                    persist_agent_execution(analysis_id, agent_id, record)
                    summary["skipped"] += 1
                    summary["results"][agent_id] = record
                else:
                    runnable_wave.append(agent_id)
            if not runnable_wave:
                continue
            tasks = [_bounded_run(agent_id) for agent_id in runnable_wave]
            packed = await asyncio.gather(*tasks, return_exceptions=True)
            if retry_allowed:
                packed, retry_allowed = await self._retry_transient(runnable_wave, packed, _bounded_run)
            for agent_id, payload in zip(runnable_wave, packed):
                completed += 1
                if isinstance(payload, Exception):
                    record = {
                        "agent_id": agent_id,
                        "status": "error",
                        "unavailable_reason": str(payload),
                        "claims": [],
                    }
                    existing_results[agent_id] = record
                    persist_agent_execution(analysis_id, agent_id, record)
                    summary["errors"] += 1
                    summary["results"][agent_id] = record
                else:
                    payload = validate_agent_result(agent_id, payload)
                    status = payload["status"]
                    existing_results[agent_id] = payload
                    persist_agent_execution(analysis_id, agent_id, payload)
                    summary["agents_ran"] += 1
                    if status in ("unavailable", "failed"):
                        summary["unavailable"] += 1
                    elif status == "unmeasured":
                        summary["unmeasured"] += 1
                    elif status == "skipped":
                        summary["skipped"] += 1
                    elif status in {"error", "failed"}:
                        summary["errors"] += 1
                    elif status == "partial":
                        summary["partial"] += 1
                    elif str(payload.get("mode") or "").upper() == "NOT_APPLICABLE":
                        summary.setdefault("not_applicable", 0)
                        summary["not_applicable"] += 1
                    else:
                        summary["completed"] += 1
                    summary["results"][agent_id] = payload

                if progress_cb:
                    pct = base_progress + int((completed / total) * (end_progress - base_progress))
                    name = SPECIALIST_AGENTS_V3[agent_id].agent_name
                    await progress_cb(
                        "specialist_execution",
                        pct,
                        f"Specialist {completed}/{total}: {name}",
                        {
                            "agent_id": agent_id,
                            "wave": wave_index + 1,
                            "waves": len(self.waves),
                            "status": summary["results"][agent_id].get("status"),
                        },
                    )

        return self._cumulative_summary(blackboard, summary)

    @staticmethod
    async def _retry_transient(wave: List[str], packed: List[Any], run: Callable[[str], Awaitable[Dict[str, Any]]]) -> Tuple[List[Any], bool]:
        """Run agents that failed because the AI service was busy once more, before their dependents are skipped.

        Returns the results and whether later waves may retry too. When the second try fails for most agents the
        service is down, and retrying every wave would only double the wait.
        """
        def reason(res: Any) -> str:
            if isinstance(res, Exception):
                return f"{type(res).__name__}: {res}"
            if not isinstance(res, dict) or str(res.get("status") or "").lower() not in ("unavailable", "failed", "error"):
                return ""
            return str(res.get("unavailable_reason") or res.get("error_code") or "")

        again = [i for i, res in enumerate(packed) if _TRANSIENT_FAILURE.search(reason(res))]
        if not again:
            return packed, True
        from app.core.inference.llm_client import provider_circuit_breaker

        await asyncio.sleep(min(provider_circuit_breaker.longest_wait(), 30.0))
        logger.info("[AgentPool] Retrying %d agent(s) after a temporary AI service failure", len(again))
        second = await asyncio.gather(*[run(wave[i]) for i in again], return_exceptions=True)
        packed = list(packed)
        for i, res in zip(again, second):
            packed[i] = res
        still_failing = sum(1 for res in second if _TRANSIENT_FAILURE.search(reason(res)))
        return packed, still_failing * 2 <= len(again)

    def _cumulative_summary(self, blackboard: CognitiveBlackboard, pass_summary: Dict[str, Any]) -> Dict[str, Any]:
        """Summary and coverage across every pass recorded on the blackboard."""
        all_results = {
            aid: res for aid, res in (blackboard.blackboard_state.get("agent_results") or {}).items()
            if aid in SPECIALIST_AGENTS_V3 and isinstance(res, dict)
        }
        summary: Dict[str, Any] = {
            "agents_declared": len(self.agents),
            "agents_ran": 0, "completed": 0, "partial": 0, "unavailable": 0, "unmeasured": 0,
            "not_applicable": 0, "skipped": 0, "locked_by_tier": 0, "errors": 0,
            "waves": len(self.waves),
            "results": all_results,
            "this_pass": {k: pass_summary.get(k) for k in ("agents_ran", "completed", "unavailable", "unmeasured", "skipped", "errors")},
        }
        for res in all_results.values():
            status = str(res.get("status") or "").lower()
            mode = str(res.get("mode") or "").upper()
            summary["agents_ran"] += 1
            if res.get("locked_by_tier"):
                summary["locked_by_tier"] += 1
            if status in ("unavailable", "failed", "skipped_dependency"):
                # An agent whose input never arrived did no work: it is unavailable, not completed.
                summary["unavailable"] += 1
            elif status == "unmeasured":
                summary["unmeasured"] += 1
            elif status == "skipped":
                summary["skipped"] += 1
            elif status in {"error", "failed"}:
                summary["errors"] += 1
            elif status == "partial":
                summary["partial"] += 1
            elif mode == "NOT_APPLICABLE":
                # Reported separately: "completed" must mean the agent actually audited something.
                summary["not_applicable"] += 1
            else:
                summary["completed"] += 1

        blackboard.blackboard_state["agent_pool_summary"] = {
            k: summary[k] for k in ("agents_declared", "agents_ran", "completed", "partial", "unavailable",
                                    "unmeasured", "not_applicable", "skipped", "errors", "waves")
        }
        skipped_reasons = {
            aid: res.get("unavailable_reason") or "skipped"
            for aid, res in all_results.items()
            if res.get("status") == "skipped"
        }
        unavailable_reasons = {
            aid: (
                res.get("unavailable_reason")
                or res.get("error_code")
                or (res.get("observations") or {}).get("unmeasured_reason")
                or str(res.get("status") or "unavailable")
            )
            for aid, res in all_results.items()
            if str(res.get("status") or "").lower() in ("unavailable", "failed", "error", "skipped_dependency")
        }
        not_applicable_reasons = {
            aid: (res.get("observations") or {}).get("unmeasured_reason") or "not_applicable"
            for aid, res in all_results.items()
            if str(res.get("mode") or "").upper() == "NOT_APPLICABLE"
        }
        all_claims = blackboard.claim_registry.get_all()
        blackboard.blackboard_state["execution_coverage"] = {
            "registered_agents": len(SPECIALIST_AGENTS_V3),
            "eligible_agents": len(self.agents) - len(skipped_reasons),
            "selected_agents": len(self.agents),
            "executed_agents": summary["agents_ran"] - summary["skipped"],
            "completed_agents": summary["completed"],
            "not_applicable_agents": summary["not_applicable"],
            "not_applicable_reasons": not_applicable_reasons,
            "unavailable_agents": summary["unavailable"],
            "unavailable_reasons": unavailable_reasons,
            "unmeasured_agents": summary["unmeasured"],
            "failed_agents": summary["errors"],
            "skipped_agents": summary["skipped"],
            "skipped_reasons": skipped_reasons,
            "claims_generated": len(all_claims),
            "claims_held_for_review": sum(1 for c in all_claims if getattr(c, "held_from_executive", False)),
        }
        return summary


    async def run_agents(
        self,
        agent_ids: List[str],
        blackboard: CognitiveBlackboard,
        *,
        active_pillars: Optional[Set[str]] = None,
        audit_tier: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Run a subset of specialists in global dependency order with the same gates as execute_all.

        Used by standalone step/section execution. Agents in the same dependency wave run
        concurrently (bounded); later waves wait for earlier ones. Unknown IDs fail closed.
        """
        unknown = [aid for aid in agent_ids if aid not in self.agents]
        if unknown:
            raise KeyError(f"Unknown runtime specialist(s): {', '.join(unknown)}")

        wave_of = {aid: idx for idx, wave in enumerate(self.waves) for aid in wave}
        ordered_agent_ids = list(self.agents.keys())
        index_map = {aid: idx for idx, aid in enumerate(ordered_agent_ids)}

        normalized_pillars = {p.lower().strip() for p in (active_pillars or set()) if p}
        allowed_domains: Optional[Set[str]] = None
        if normalized_pillars and normalized_pillars != {"seo", "geo", "aeo", "cro"}:
            allowed_domains = set(CORE_ALWAYS_DOMAINS)
            for p in normalized_pillars:
                allowed_domains.update(PILLAR_DOMAINS.get(p, set()))
        tier_id = (audit_tier or "").strip().lower() or None

        summary: Dict[str, Any] = {
            "requested": len(agent_ids),
            "completed": 0,
            "not_applicable": 0,
            "partial": 0,
            "unavailable": 0,
            "unmeasured": 0,
            "skipped": 0,
            "errors": 0,
            "results": {},
        }
        sem = asyncio.Semaphore(max(2, getattr(settings, "LLM_MAX_CONCURRENCY", 2) * 2))

        async def _gated(aid: str) -> Dict[str, Any]:
            if tier_id:
                from app.domain.commercial.tiers import specialist_allowed_for_tier
                if not specialist_allowed_for_tier(tier_id, aid, index_map.get(aid, 0)):
                    return {
                        "agent_id": aid,
                        "status": "skipped",
                        "unavailable_reason": f"Locked by audit tier '{tier_id}'. Upgrade tier to unlock this specialist.",
                        "locked_by_tier": True,
                        "claims": [],
                    }
            if allowed_domains is not None:
                dom = SPECIALIST_AGENTS_V3[aid].domain
                if dom not in allowed_domains:
                    return {
                        "agent_id": aid,
                        "status": "skipped",
                        "unavailable_reason": f"Pillar excluded (active pillars: {', '.join(sorted(normalized_pillars))})",
                        "claims": [],
                    }
            async with sem:
                return await self._run_one(aid, blackboard)

        groups: Dict[int, List[str]] = defaultdict(list)
        for aid in dict.fromkeys(agent_ids):
            groups[wave_of[aid]].append(aid)

        from app.orchestration.agent_execution_ledger import persist_agent_execution

        for wave_idx in sorted(groups):
            wave = groups[wave_idx]
            packed = await asyncio.gather(*[_gated(aid) for aid in wave], return_exceptions=True)
            for aid, payload in zip(wave, packed):
                if isinstance(payload, Exception):
                    payload = {"agent_id": aid, "status": "error", "unavailable_reason": str(payload), "claims": []}
                else:
                    payload = validate_agent_result(aid, payload)
                blackboard.blackboard_state.setdefault("agent_results", {})[aid] = payload
                persist_agent_execution(_analysis_id_of(blackboard), aid, payload)
                status = payload.get("status")
                if status in {"error", "failed"}:
                    summary["errors"] += 1
                elif status in ("unavailable", "unmeasured", "skipped", "partial"):
                    summary[status] += 1
                elif str(payload.get("mode") or "").upper() == "NOT_APPLICABLE":
                    summary["not_applicable"] += 1
                else:
                    summary["completed"] += 1
                summary["results"][aid] = payload
        return summary

    async def _run_one(self, agent_id: str, blackboard: CognitiveBlackboard) -> Dict[str, Any]:
        """Run one specialist inside a trace scope so its input, model calls, logs and output are replayable."""
        import time as _time
        from app.core.inference.llm_client import use_live_llm_context
        from app.orchestration import pipeline_trace

        agent = self.agents[agent_id]
        analysis_id = _analysis_id_of(blackboard)
        node_id = pipeline_trace.node_for_agent(agent_id)
        try:
            input_snapshot = pipeline_trace.agent_input_snapshot(agent, blackboard)
        except Exception as exc:
            input_snapshot = {"error": f"input snapshot unavailable: {exc}"}
        started = _time.monotonic()
        with pipeline_trace.trace_scope(analysis_id, node_id=node_id, agent_id=agent_id), use_live_llm_context(
            agent_id=agent_id, agent_name=agent.definition.agent_name, sub_phase_id=node_id
        ):
            pipeline_trace.record(analysis_id, "agent.started", node_id=node_id, agent_id=agent_id, payload={"input": input_snapshot})
            result = await self._run_one_inner(agent_id, agent, blackboard)
            pipeline_trace.record(
                analysis_id,
                "agent.finished",
                node_id=node_id,
                agent_id=agent_id,
                payload={
                    "status": (result or {}).get("status"),
                    "duration_ms": int((_time.monotonic() - started) * 1000),
                    "output": pipeline_trace.agent_output_snapshot(result or {}),
                },
            )
        return result

    async def _run_one_inner(self, agent_id: str, agent: Any, blackboard: CognitiveBlackboard) -> Dict[str, Any]:
        active_prov = ""
        if hasattr(self.model_router, "client") and hasattr(self.model_router.client, "provider"):
            active_prov = self.model_router.client.provider or ""
        if not active_prov:
            active_prov = settings.get_active_provider()  # module-level import; a local import here would shadow it

        from app.core.inference.llm_client import brain_pool_uses_nvidia

        if active_prov.lower() == "openrouter" and brain_pool_uses_nvidia():
            active_prov = "nvidia"  # the shared key pool may hand this call to a NVIDIA model, which answers slowly

        # Under Groq free tier (429 backoffs) or NVIDIA NIM (120B reasoning queued behind semaphore),
        # provide a generous outer buffer so agents do not time out while waiting for a slot.
        if (active_prov or "").lower() in ("groq", "nvidia", "nvidiaapi", "nim"):
            timeout_sec = max(float(getattr(settings, "NVIDIA_AGENT_TIMEOUT_SECONDS", 240)) if (active_prov or "").lower() in ("nvidia", "nvidiaapi", "nim") else 60.0,
                              float(getattr(agent.definition, "timeout_sec", 60) or 60) + 35.0)
        else:
            timeout_sec = float(getattr(agent.definition, "timeout_sec", 60) or 60) + 15.0
        try:
            return await asyncio.wait_for(agent.run(blackboard), timeout=timeout_sec)
        except asyncio.TimeoutError:
            logger.warning("[AgentPool] Specialist agent '%s' timed out after %.1fs", agent_id, timeout_sec)
            record = {
                "agent_id": agent_id,
                "status": "unavailable",
                "unavailable_reason": f"timeout_after_{timeout_sec:.0f}s",
                "claims": [],
            }
            blackboard.blackboard_state.setdefault("agent_results", {})[agent_id] = record
            return record
        except Exception as e:
            logger.error("[AgentPool] Specialist agent '%s' failed: %s", agent_id, e)
            record = {
                "agent_id": agent_id,
                "status": "error",
                "unavailable_reason": str(e),
                "claims": [],
            }
            blackboard.blackboard_state.setdefault("agent_results", {})[agent_id] = record
            return record

    async def execute_streamlined_fleet(
        self,
        blackboard: CognitiveBlackboard,
        progress_cb: ProgressCb = None,
        base_progress: int = 46,
        end_progress: int = 78,
    ) -> Dict[str, Any]:
        """
        Executes the streamlined, zero-hallucination specialist workforce:
        1. 3 Specialist Reasoners (Technical, GEO/AEO, CRO/Experience) in parallel.
        2. CrossAnalystAgent for cross-pillar causal bottlenecks.
        3. CriticAgent for adversarial verification against EvidenceRef.
        4. SynthesizerAgent for surface/priority ranking and actionable remediation.
        5. EvidenceCoverageCalculator for transparent observability audit.
        """
        manifest = blackboard.crawl_manifest
        pages = blackboard.pages or (manifest.pages if manifest else [])

        if progress_cb:
            await progress_cb(
                "streamlined_reasoning",
                base_progress,
                "Deploying 3 Specialist Reasoners (Technical, GEO, CRO)...",
                {"reasoners": 3}
            )

        # Step 1: Execute 3 Specialist Reasoners in parallel
        tech_task = self.tech_reasoner.reason(manifest, pages, blackboard.evidence_store)
        geo_task = self.geo_reasoner.reason(manifest, pages, blackboard.evidence_store)
        cro_task = self.cro_reasoner.reason(manifest, pages, blackboard.evidence_store)

        reasoner_results = await asyncio.gather(tech_task, geo_task, cro_task, return_exceptions=True)

        specialist_findings: List[Finding] = []
        for r in reasoner_results:
            if isinstance(r, list):
                specialist_findings.extend(r)
            elif isinstance(r, Exception):
                logger.error("[AgentPool] Reasoner exception: %s", r)

        if progress_cb:
            mid_progress = base_progress + int((end_progress - base_progress) * 0.4)
            await progress_cb(
                "cross_analyst",
                mid_progress,
                "Running CrossAnalystAgent for cross-pillar causal synthesis...",
                {"raw_findings": len(specialist_findings)}
            )

        # Step 2: CrossAnalyst causal synthesis
        cross_findings = await self.cross_analyst.analyze(specialist_findings, manifest)
        all_raw_findings = specialist_findings + cross_findings

        if progress_cb:
            critic_progress = base_progress + int((end_progress - base_progress) * 0.7)
            await progress_cb(
                "adversarial_critic",
                critic_progress,
                "CriticAgent auditing findings against EvidenceRef provenance...",
                {"findings_to_audit": len(all_raw_findings)}
            )

        # Step 3: Critic adversarial verification
        audit_res = self.critic.audit_findings(all_raw_findings)
        verified_findings = audit_res.get("verified", [])

        # Step 4: Synthesizer prioritization
        final_findings = self.synthesizer.synthesize(verified_findings)

        # Step 5: Save findings & register claims onto blackboard
        blackboard.findings = final_findings
        for f in final_findings:
            blackboard.claim_registry.register_claim(
                agent_id=f"reasoner_{f.category.value if hasattr(f.category, 'value') else f.category}",
                statement=f.description or f.title,
                category=f.category,
                severity=f.severity,
                confidence=f.confidence,
                recommendation=f.recommendation,
                evidence_refs=list(f.evidence_refs or []),
            )

        # Step 6: Evidence Coverage Metric
        coverage_report = self.coverage_calc.calculate_coverage(
            run_id=blackboard.run_id,
            manifest=manifest,
            pages=pages,
            evidence_store=blackboard.evidence_store
        )
        blackboard.blackboard_state["evidence_coverage"] = coverage_report.model_dump()

        summary: Dict[str, Any] = {
            "mode": "streamlined_fleet",
            "specialist_reasoners": 3,
            "total_findings_generated": len(all_raw_findings),
            "critic_verified": len(verified_findings),
            "critic_rejected": len(audit_res.get("rejected", [])),
            "critic_demoted": len(audit_res.get("demoted", [])),
            "final_findings_count": len(final_findings),
            "overall_evidence_coverage_pct": coverage_report.overall_coverage_pct,
            "pillars_coverage": {k: v.coverage_pct for k, v in coverage_report.pillars.items()},
        }
        blackboard.blackboard_state["streamlined_fleet_summary"] = summary

        if progress_cb:
            await progress_cb(
                "streamlined_reasoning",
                end_progress,
                f"Streamlined reasoner fleet completed: {len(final_findings)} verified findings ({coverage_report.overall_coverage_pct}% evidence coverage).",
                summary
            )

        return summary
