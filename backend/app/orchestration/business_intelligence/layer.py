"""Waves 0-5 Business Intelligence & Understanding Layer orchestrator.

- Wave 0: deterministic crawl normalization and pre-classifier -> crawl.site_inventory / crawl.evidence_store
- Wave 1: Agent 0 (two passes for large sites, classification cache, 2 retries, deterministic fallback),
          then deterministic routing post-processing (safety net, completeness, budgets) -> business.master
- Wave 2: Agents 1-4 in parallel, each with an evidence-request loop, 1 retry on timeout and 1
          structure-only repair retry -> business.identity / offerings / customers / commercial
- Wave 3: deterministic validator -> business.claims / conflicts / coverage / unknowns
- Wave 3.5: independent market evidence (seeded from validated claims) -> market.external_evidence
- Wave 4: Agent 5 (judge model; staged synthesis for large payloads; capability-checked fallback to the
          reasoning model, marked arbitrated_by_fallback; deterministic assembly if both fail)
- Wave 5: deterministic post-processing and immutable, versioned publication -> business.canonical
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import uuid
from typing import Any, Awaitable, Callable, Dict, List, Optional, Sequence, Tuple, Union

from app.orchestration.business_intelligence.blackboard import BusinessBlackboard
from app.orchestration.business_intelligence.contracts import (
    NOT_APPLICABLE,
    UNKNOWN,
    AuditContext,
    CanonicalBusinessProfile,
    EvidenceItem,
    EvidenceRequest,
    ExecutionConstraints,
    ExternalEvidenceItem,
    SharedInputEnvelope,
    SharedOutputEnvelope,
    UnknownRecord,
    ValidatorReport,
    utc_now_iso,
)
from app.orchestration.business_intelligence.market import MarketEvidenceBundle
from app.orchestration.business_intelligence.pre_classifier import Wave0Result, run_wave0
from app.orchestration.business_intelligence.routing import (
    LARGE_SITE_PAGES,
    RoutingPlan,
    build_agent0_inputs,
    classification_batches,
    deterministic_plan,
    estimate_tokens,
    finalize_routing,
    routed_evidence,
    search_evidence,
)
from app.orchestration.business_intelligence.schemas import (
    AGENT_0,
    AGENT_1,
    AGENT_2,
    AGENT_3,
    AGENT_4,
    AGENT_5,
    PROMPT_VERSION,
    REQUIRED_DIMENSIONS,
    SCHEMA_VERSION,
    as_list,
    iter_list,
    validate_result,
)
from app.orchestration.business_intelligence.validator import DeterministicValidator, grounding_summary

logger = logging.getLogger(__name__)

AgentRunner = Callable[[str, SharedInputEnvelope], Awaitable[SharedOutputEnvelope]]
MarketCollector = Callable[[AuditContext, ValidatorReport],
                           Awaitable[Union[List[ExternalEvidenceItem], MarketEvidenceBundle]]]

WAVE2_AGENTS: Dict[str, Tuple[str, str]] = {
    AGENT_1: ("agent_1_discovery", "business.identity"),
    AGENT_2: ("agent_2_offering", "business.offerings"),
    AGENT_3: ("agent_3_customer", "business.customers"),
    AGENT_4: ("agent_4_commercial", "business.commercial"),
}
DOMAIN_OF_AGENT = {AGENT_1: "identity", AGENT_2: "offerings", AGENT_3: "customers", AGENT_4: "commercial"}
EVIDENCE_REQUEST_ROUNDS = 2
STATEMENT_LABELS = {"FACT", "SUPPORTED INFERENCE", "HYPOTHESIS"}
_TIMEOUTS = (asyncio.TimeoutError, TimeoutError)


class AgentUnavailable(RuntimeError):
    """The runner reports that the model call did not produce output (budget, no key, provider failure)."""


def _agent5_token_limit() -> int:
    return int(os.environ.get("BI_AGENT5_MAX_PAYLOAD_TOKENS", "120000") or 120000)


class BusinessIntelligenceLayer:
    """Orchestrates the full Waves 0-5 Business Intelligence & Understanding Layer."""

    def __init__(
        self,
        *,
        agent_runner: AgentRunner,
        market_collector: Optional[MarketCollector] = None,
        validator: Optional[DeterministicValidator] = None,
        persist: bool = False,
        org_id: str = "",
        timeout_retries: int = 1,
        evidence_token_cap: Optional[int] = None,
        specialist_fallback_tier: Optional[str] = "fast_slm",
    ):
        self.agent_runner = agent_runner
        self.market_collector = market_collector
        self.validator = validator or DeterministicValidator()
        self.persist = persist
        self.org_id = org_id
        self.timeout_retries = timeout_retries
        self.evidence_token_cap = evidence_token_cap
        # A specialist that still fails after its normal retries gets one more try on this tier,
        # inside this single run (reports never re-run the agents). None disables it.
        self.specialist_fallback_tier = specialist_fallback_tier
        self.wave0: Optional[Wave0Result] = None
        self.external_evidence: List[ExternalEvidenceItem] = []
        self.run_log: List[Dict[str, Any]] = []
        self.diagnostics: Dict[str, Any] = {}

    # ================================================================== agent calls
    async def _invoke(self, agent_id: str, env: SharedInputEnvelope, *, retries: int,
                      retry_any_error: bool = False) -> Tuple[Optional[SharedOutputEnvelope], int, List[str]]:
        errors: List[str] = []
        attempts = 0
        for _ in range(retries + 1):
            attempts += 1
            try:
                out = await self.agent_runner(agent_id, env)
            except _TIMEOUTS as exc:
                errors.append(f"timeout: {exc or 'timed out'}")
                continue
            except AgentUnavailable as exc:
                errors.append(f"unavailable: {exc}")
                if retry_any_error:
                    continue
                break
            except Exception as exc:  # noqa: BLE001 - reported on the envelope
                errors.append(f"{type(exc).__name__}: {exc}")
                if retry_any_error:
                    continue
                break
            if not isinstance(out, SharedOutputEnvelope):
                errors.append("runner returned no envelope")
                continue
            if out.status == "failed":
                errors.extend(out.errors or ["agent reported failure"])
                if retry_any_error:
                    continue
                return out, attempts, errors
            out.agent_id = agent_id
            out.audit_id = env.audit_context.audit_id
            return out, attempts, errors
        return None, attempts, errors

    @staticmethod
    def _facts(env: SharedOutputEnvelope) -> set:
        facts = set()
        for c in env.claims:
            facts.add((c.dimension, json.dumps(c.value, sort_keys=True, default=str), tuple(sorted(c.evidence_ids)),
                       c.supporting_quote))
        return facts

    async def _call(self, agent_id: str, env: SharedInputEnvelope, *, retries: Optional[int] = None,
                    retry_any_error: bool = False, validate: bool = True) -> SharedOutputEnvelope:
        """One agent call: retries on timeout, then one structure-only repair retry on schema errors."""
        started = utc_now_iso()
        run_id = f"birun_{uuid.uuid4().hex[:12]}"
        out, attempts, errors = await self._invoke(agent_id, env, retries=self.timeout_retries if retries is None else retries,
                                                   retry_any_error=retry_any_error)
        repair_attempts = 0
        if out is None:
            out = SharedOutputEnvelope(agent_id=agent_id, audit_id=env.audit_context.audit_id, status="failed",
                                       errors=errors or ["agent produced no output"])
        elif validate and out.status != "needs_evidence":
            schema_errors = validate_result(agent_id, out.result)
            if schema_errors:
                repair_attempts = 1
                repair_env = env.model_copy(update={
                    "task_mode": "repair",
                    "task_payload": {"previous_output": out.model_dump(), "schema_errors": schema_errors},
                })
                repaired, _, repair_errors = await self._invoke(agent_id, repair_env, retries=0)
                if repaired is not None and repaired.status != "failed":
                    new_errors = validate_result(agent_id, repaired.result)
                    if not (self._facts(repaired) - self._facts(out)) and len(new_errors) < len(schema_errors):
                        repaired.warnings.append("structure repaired by the repair retry (content unchanged)")
                        out, schema_errors = repaired, new_errors
                    elif self._facts(repaired) - self._facts(out):
                        out.warnings.append("repair retry rejected: it changed claimed facts")
                else:
                    errors.extend(repair_errors)
                if schema_errors:
                    out.status = "partial"
                    out.warnings.extend(f"schema: {e}" for e in schema_errors[:30])
        out.errors = list(dict.fromkeys(list(out.errors) + errors))
        out.provenance.run_id = run_id
        out.provenance.started_at = started
        out.provenance.finished_at = utc_now_iso()
        out.provenance.attempts = attempts
        out.provenance.repair_attempts = repair_attempts
        out.provenance.prompt_version = PROMPT_VERSION
        out.provenance.schema_version = SCHEMA_VERSION
        out.provenance.model_tier = out.provenance.model_tier or (env.model_tier_override or "")
        out.provenance.input_evidence_ids = [e.evidence_id for e in env.routed_evidence]
        entry = {"run_id": run_id, "audit_id": env.audit_context.audit_id, "agent_id": agent_id,
                 "task_mode": env.task_mode, "model_tier": out.provenance.model_tier, "status": out.status,
                 "attempts": attempts, "repair_attempts": repair_attempts, "started_at": started,
                 "finished_at": out.provenance.finished_at, "input_evidence_ids": out.provenance.input_evidence_ids,
                 "errors": out.errors, "token_usage": out.provenance.token_usage}
        self.run_log.append(entry)
        if self.persist:
            try:
                from app.orchestration.business_intelligence import store

                store.log_agent_run(entry)
            except Exception as exc:  # noqa: BLE001
                logger.warning("BI agent run log not persisted: %s", exc)
        return out

    async def _call_with_evidence(self, agent_id: str, env: SharedInputEnvelope, w0: Wave0Result,
                                  external: Optional[List[ExternalEvidenceItem]] = None,
                                  **kwargs: Any) -> SharedOutputEnvelope:
        """Evidence-request tool: grant requested pages / evidence IDs / semantic queries, then call again."""
        remaining = env.execution_constraints.max_evidence_requests
        log: List[EvidenceRequest] = []
        ev_by_id = {e.evidence_id: e for e in w0.evidence_store}
        ext_by_id = {e.ext_ev_id: e for e in (external or [])}
        pages_valid = {p.page_id for p in w0.page_index}
        env = env.model_copy(update={"evidence_requests_remaining": remaining})
        out: Optional[SharedOutputEnvelope] = None
        for rnd in range(EVIDENCE_REQUEST_ROUNDS + 1):
            final_round = rnd == EVIDENCE_REQUEST_ROUNDS or remaining <= 0
            if final_round and rnd > 0:
                env = env.model_copy(update={"evidence_requests_remaining": 0})
            out = await self._call(agent_id, env, validate=False, **kwargs)
            wants = [r for r in out.evidence_requests if not r.granted]
            needs = out.status == "needs_evidence" or (not out.result and not out.claims)
            if not wants or not needs or final_round or out.status == "failed":
                break
            have_pages = {e.page_id for e in env.routed_evidence}
            have_ev = {e.evidence_id for e in env.routed_evidence}
            new_items: List[EvidenceItem] = []
            for req in wants:
                req.round = rnd + 1
                if remaining <= 0:
                    req.denied_reason = "evidence request limit reached"
                    log.append(req)
                    continue
                remaining -= 1
                pids = [p for p in req.requested_page_ids if p in pages_valid and p not in have_pages]
                if req.semantic_query and not pids:
                    pids = search_evidence(req.semantic_query, w0, exclude_pages=have_pages)
                for pid in pids:
                    items = [e for e in w0.evidence_store if e.page_id == pid]
                    new_items.extend(items)
                    have_pages.add(pid)
                    req.granted_page_ids.append(pid)
                    req.granted_evidence_ids.extend(e.evidence_id for e in items)
                for eid in req.requested_evidence_ids:
                    if eid in ev_by_id and eid not in have_ev:
                        new_items.append(ev_by_id[eid])
                        have_ev.add(eid)
                        req.granted_evidence_ids.append(eid)
                    elif eid in ext_by_id:
                        req.granted_evidence_ids.append(eid)
                req.granted = bool(req.granted_evidence_ids)
                if not req.granted:
                    req.denied_reason = req.denied_reason or "nothing matched the request"
                log.append(req)
            env = env.model_copy(update={
                "routed_evidence": list(env.routed_evidence) + new_items,
                "evidence_requests_log": [r.model_dump() for r in log],
                "evidence_requests_remaining": remaining,
            })
        assert out is not None
        if out.status not in ("failed",):
            schema_errors = validate_result(agent_id, out.result)
            if schema_errors or out.status == "needs_evidence":
                out = await self._call(agent_id, env.model_copy(update={"evidence_requests_remaining": 0}), **kwargs) \
                    if out.status == "needs_evidence" else await self._repair_only(agent_id, env, out, schema_errors)
        logged = [x.model_dump() for x in log]
        for r in out.evidence_requests:
            if not r.granted and r.model_dump() not in logged:
                r.denied_reason = r.denied_reason or "agent returned its final answer without waiting for the evidence"
                log.append(r)
        out.evidence_requests = log
        out.provenance.input_evidence_ids = [e.evidence_id for e in env.routed_evidence]
        return out

    async def _repair_only(self, agent_id: str, env: SharedInputEnvelope, out: SharedOutputEnvelope,
                           schema_errors: List[str]) -> SharedOutputEnvelope:
        repair_env = env.model_copy(update={"task_mode": "repair", "task_payload": {
            "previous_output": out.model_dump(), "schema_errors": schema_errors}})
        repaired, _, errs = await self._invoke(agent_id, repair_env, retries=0)
        out.provenance.repair_attempts += 1
        if repaired is not None and repaired.status != "failed":
            new_errors = validate_result(agent_id, repaired.result)
            if not (self._facts(repaired) - self._facts(out)) and len(new_errors) < len(schema_errors):
                repaired.provenance = out.provenance
                repaired.warnings.append("structure repaired by the repair retry (content unchanged)")
                out, schema_errors = repaired, new_errors
            elif self._facts(repaired) - self._facts(out):
                out.warnings.append("repair retry rejected: it changed claimed facts")
        else:
            out.errors.extend(errs)
        if schema_errors:
            out.status = "partial"
            out.warnings.extend(f"schema: {e}" for e in schema_errors[:30])
        return out

    # ================================================================== run
    async def run(
        self,
        *,
        audit_context: AuditContext,
        crawled_pages: Sequence[Dict[str, Any]],
        allow_external_research: bool = True,
        homepage_url: Optional[str] = None,
        constraints: Optional[ExecutionConstraints] = None,
    ) -> Tuple[CanonicalBusinessProfile, BusinessBlackboard, ValidatorReport]:
        ctx = audit_context
        constraints = constraints or ExecutionConstraints(allow_external_research=allow_external_research)
        constraints.allow_external_research = allow_external_research and constraints.allow_external_research
        bb = BusinessBlackboard(audit_id=ctx.audit_id, crawl_id=ctx.crawl_id, persist=self.persist)

        # ---------------- Wave 0 ----------------
        w0 = run_wave0(crawled_pages, homepage_url=homepage_url or ctx.website_url)
        if not ctx.pages_crawled:
            ctx.pages_crawled = len(w0.page_index)
        if not ctx.languages_detected:
            ctx.languages_detected = w0.crawl_stats.get("languages", [])
        bb.write("crawl.site_inventory", "wave_0", {
            "pages": [p.model_dump() for p in w0.page_index], "price_candidates": w0.price_candidates,
            "navigation_tree": w0.navigation_tree, "structured_data": w0.structured_data,
            "crawl_stats": w0.crawl_stats, "safety_net_routes": w0.safety_net_routes,
            "homepage_page_id": w0.homepage_page_id})
        bb.write("crawl.evidence_store", "wave_0", [e.model_dump() for e in w0.evidence_store])
        self.wave0 = w0

        # ---------------- Wave 1 ----------------
        plan, agent0_out = await self._wave1(ctx, w0, constraints)
        bb.write("business.master", "wave_1_fallback" if plan.routing_degraded else AGENT_0,
                 {**agent0_out.model_dump(), "result": {**(agent0_out.result or {}), **plan.as_dict()}})

        # ---------------- Wave 2 ----------------
        thesis_ctx = {**plan.thesis, "label": "HYPOTHESIS - test it, do not assume it"}
        page_index_light = [{"page_id": p.page_id, "url": p.url, "title": p.title, "h1": p.h1,
                             "nav_location": p.nav_location, "dropped_for_budget": p.dropped_for_budget}
                            for p in w0.page_index]

        async def specialist(agent_id: str) -> Tuple[str, SharedOutputEnvelope]:
            key, namespace = WAVE2_AGENTS[agent_id]
            evidence = routed_evidence(plan, key, w0, cap=self.evidence_token_cap)
            env = SharedInputEnvelope(
                audit_context=ctx, master_business_context=thesis_ctx,
                routing_notes=self._routing_notes(plan, key), routed_evidence=evidence,
                page_index=[p for p in w0.page_index],
                entity_registry=plan.entity_registry, execution_constraints=constraints,
                helper_hints=self._helper_hints(agent_id, w0, evidence),
                evidence_token_budget=sum(estimate_tokens(e.content) for e in evidence),
                task_payload={"page_index_light": page_index_light},
            )
            out = await self._call_with_evidence(agent_id, env, w0)
            if out.status == "failed" and self.specialist_fallback_tier:
                first_errors = list(out.errors)
                retry = await self._call_with_evidence(
                    agent_id, env.model_copy(update={"model_tier_override": self.specialist_fallback_tier}), w0)
                if retry.status != "failed":
                    retry.warnings.append(f"primary model failed ({'; '.join(first_errors)[:300]}); "
                                          f"result produced by fallback tier {self.specialist_fallback_tier}")
                    out = retry
                else:
                    out.errors = list(dict.fromkeys(first_errors + list(retry.errors)))
            bb.write(namespace, agent_id, out.model_dump())
            return agent_id, out

        results = await asyncio.gather(*(specialist(a) for a in WAVE2_AGENTS))
        outputs: Dict[str, SharedOutputEnvelope] = {AGENT_0: agent0_out}
        outputs.update(dict(results))

        # ---------------- Wave 3 ----------------
        report = self.validator.validate(
            outputs=outputs, evidence_store=w0.evidence_store, crawl_completeness=ctx.crawl_completeness,
            page_index=w0.page_index, entity_registry=plan.entity_registry, routes=plan.routes,
            agent0_thesis=plan.thesis,
        )
        for aid, env in outputs.items():  # system-computed numbers replace anything the model reported
            if aid in report.coverage_summary:
                env.coverage = report.coverage_summary[aid]
            if aid in report.agent_quality:
                env.quality = report.agent_quality[aid]
        bb.write("business.claims", "validator", {
            "verified": [c.model_dump() for c in report.verified_claims],
            "pending": [c.model_dump() for c in report.pending_claims],
            "rejected": report.rejected_claims, "id_mappings": [m.model_dump() for m in report.id_mappings]})
        bb.write("business.conflicts", "validator", [c.model_dump() for c in report.conflicts])
        bb.write("business.coverage", "validator", {
            "coverage": {k: v.model_dump() for k, v in report.coverage_summary.items()},
            "quality": {k: v.model_dump() for k, v in report.agent_quality.items()},
            "dimension_status": report.dimension_status, "schema_report": report.schema_report,
            "rule_violations": report.rule_violations, "freshness": report.freshness_report,
            "routing_quality": report.routing_quality_report, "grounding": grounding_summary(report)})
        bb.write("business.unknowns", "validator", self._unknowns(outputs, report))

        # ---------------- Wave 3.5 ----------------
        bundle = await self._wave35(ctx, report, constraints)
        self.external_evidence = list(bundle.items)
        bb.write("market.external_evidence", "wave_3_5",
                 {"items": [e.model_dump() for e in bundle.items], **bundle.log()})

        # ---------------- Wave 4 ----------------
        domain_status = self._domain_status(outputs, report, bundle)
        res5, arbitration = await self._wave4(ctx, w0, plan, outputs, report, bundle, domain_status, constraints)

        # ---------------- Wave 5 ----------------
        canonical = self._publish(ctx, w0, plan, outputs, report, bundle, domain_status, res5, arbitration)
        if self.persist:
            try:
                from app.orchestration.business_intelligence import store

                saved = store.save_canonical(self.org_id or ctx.tenant_id, ctx.domain, canonical.model_dump(),
                                             validator_summary=self._validator_summary(report),
                                             prompt_version=PROMPT_VERSION, schema_version=SCHEMA_VERSION)
                canonical.profile_version = saved["version"]
                canonical.profile_metadata["version"] = saved["version"]
                canonical.profile_metadata["profile_id"] = saved["profile_id"]
            except Exception as exc:  # noqa: BLE001
                logger.warning("canonical profile not persisted: %s", exc)
                canonical.profile_metadata["persisted"] = False
        else:
            canonical.profile_version = bb.latest_version("business.canonical") + 1
            canonical.profile_metadata["version"] = canonical.profile_version
        bb.write("business.canonical", AGENT_5, canonical.model_dump())
        self.diagnostics = {"routing": plan.as_dict(), "market": bundle.log(), "runs": self.run_log,
                            "grounding": grounding_summary(report)}
        return canonical, bb, report

    # ================================================================== Wave 1
    async def _wave1(self, ctx: AuditContext, w0: Wave0Result,
                     constraints: ExecutionConstraints) -> Tuple[RoutingPlan, SharedOutputEnvelope]:
        cached: Dict[str, Dict[str, Any]] = {}
        if self.persist:
            try:
                from app.orchestration.business_intelligence import store

                cached = store.cached_classifications([p.content_hash for p in w0.page_index], PROMPT_VERSION)
            except Exception as exc:  # noqa: BLE001
                logger.warning("classification cache unavailable: %s", exc)
        inputs = build_agent0_inputs(ctx, w0, cached)
        hash_of = {p.page_id: p.content_hash for p in w0.page_index}
        new_cache: List[Dict[str, Any]] = []

        if len(w0.page_index) > LARGE_SITE_PAGES:  # pass 1: batch classification on the fast model
            batch_rows: List[Dict[str, Any]] = []
            for batch in classification_batches(w0, cached):
                env = SharedInputEnvelope(audit_context=ctx, page_index=[], task_mode="classify_batch",
                                          task_payload={"batch": batch}, model_tier_override="fast_slm",
                                          execution_constraints=constraints)
                out = await self._call(AGENT_0, env, validate=False)
                rows = [r for r in (out.result or {}).get("page_classification_table") or [] if isinstance(r, dict)]
                batch_rows.extend(rows)
                for r in rows:
                    if r.get("page_id") in hash_of:
                        new_cache.append({"content_hash": hash_of[r["page_id"]], "classification": r})
            pid_of_hash = {v: k for k, v in hash_of.items()}
            batch_rows.extend({**v, "page_id": pid_of_hash[h], "cached": True} for h, v in cached.items() if h in pid_of_hash)
            inputs["batch_classifications"] = batch_rows

        env0 = SharedInputEnvelope(audit_context=ctx, page_index=w0.page_index, agent0_inputs=inputs,
                                   routed_evidence=[], execution_constraints=constraints)
        out = await self._call(AGENT_0, env0, retries=2, retry_any_error=True)
        res0 = out.result or {}
        usable = out.status != "failed" and any(
            res0.get(k) for k in ("semantic_routing_table", "page_classification_table", "excluded_pages"))
        if not usable:
            reason = "; ".join(out.errors[-3:]) or "Agent 0 returned no usable routing"
            logger.warning("Agent 0 unusable after retries (%s); deterministic routing.", reason)
            plan = deterministic_plan(ctx, w0, reason=reason)
            if inputs.get("batch_classifications"):
                plan.classification_table = inputs["batch_classifications"] + [
                    r for r in plan.classification_table
                    if r["page_id"] not in {b.get("page_id") for b in inputs["batch_classifications"]}]
            out.status = "partial" if out.status != "failed" else "failed"
            out.warnings.append("routing_degraded")
            out.result = {**(out.result or {}), "routing_degraded": True}
        else:
            merged = dict(out.result)
            if inputs.get("batch_classifications"):
                have = {r.get("page_id") for r in merged.get("page_classification_table") or [] if isinstance(r, dict)}
                merged["page_classification_table"] = list(merged.get("page_classification_table") or []) + [
                    r for r in inputs["batch_classifications"] if r.get("page_id") not in have]
            plan = finalize_routing(ctx, w0, merged)
            out.warnings.extend(plan.warnings)
            if not new_cache:
                new_cache = [{"content_hash": hash_of[r["page_id"]], "url": None, "classification": r}
                             for r in plan.classification_table
                             if r.get("page_id") in hash_of and r.get("source") is None]
        if self.persist and new_cache:
            try:
                from app.orchestration.business_intelligence import store

                store.save_classifications(new_cache, PROMPT_VERSION)
            except Exception as exc:  # noqa: BLE001
                logger.warning("classification cache not saved: %s", exc)
        return plan, out

    @staticmethod
    def _routing_notes(plan: RoutingPlan, key: str) -> str:
        route = plan.routes.get(key) or {}
        notes = [str(route.get("routing_notes") or "")]
        low = route.get("low_confidence_pages") or []
        if low:
            notes.append(f"Low-confidence pages (included for recall): {', '.join(low[:30])}")
        dropped = plan.dropped_for_budget.get(key) or []
        if dropped:
            notes.append(f"{len(dropped)} lower-ranked page(s) were left out for the token budget; request them by "
                         f"page_id if needed: {', '.join(dropped[:40])}")
        if plan.routing_degraded:
            notes.append("Routing is degraded (Agent 0 unavailable): evidence was routed on deterministic signals only.")
        return "\n".join(n for n in notes if n)

    @staticmethod
    def _helper_hints(agent_id: str, w0: Wave0Result, evidence: List[EvidenceItem]) -> Dict[str, Any]:
        """Deterministic pre-extraction hints (labelled as hints; agents must still cite evidence)."""
        import re

        ev_ids = {e.evidence_id for e in evidence}
        pages = {e.page_id for e in evidence}
        hints: Dict[str, Any] = {"note": "Deterministic helper hints. Verify against evidence text before using."}
        if agent_id == AGENT_4:
            hints["price_candidates"] = [c for c in w0.price_candidates if c["evidence_id"] in ev_ids]
            hints["pages_with_price_toggle"] = [p.page_id for p in w0.page_index
                                                if p.page_id in pages and "price_toggle_detected" in p.hidden_content_flags]
            hints["currencies_seen"] = sorted({c["currency"] for c in w0.price_candidates if c.get("currency")})
            hints["regional_pricing_unknown"] = len(hints["currencies_seen"]) <= 1
        if agent_id in (AGENT_1, AGENT_4):
            legal = re.compile(r"(?:©|\(c\)|copyright)[^\n]{0,120}", re.I)
            hints["legal_lines"] = list(dict.fromkeys(m.group(0).strip() for e in evidence for m in legal.finditer(e.content)))[:20]
        if agent_id == AGENT_3:
            attrib = re.compile(r"[\"“]([^\"”]{20,300})[\"”]\s*[-—–]\s*([A-Z][\w.'-]+(?:\s+[A-Z][\w.'-]+){0,3})(?:,\s*([^\n]{2,80}))?")
            hints["testimonial_attributions"] = [
                {"quote": m.group(1)[:160], "name": m.group(2), "title_or_company": (m.group(3) or "").strip(),
                 "evidence_id": e.evidence_id} for e in evidence for m in attrib.finditer(e.content)][:40]
        if agent_id == AGENT_2:
            hints["structured_offerings"] = [s for s in w0.structured_data
                                             if s["page_id"] in pages and set(t.lower() for t in s["types"]) &
                                             {"product", "service", "softwareapplication", "offer", "course"}][:40]
        hints["hidden_content_pages"] = [{"page_id": p.page_id, "flags": p.hidden_content_flags}
                                         for p in w0.page_index if p.page_id in pages and p.hidden_content_flags]
        return hints

    # ================================================================== Wave 3 helpers
    @staticmethod
    def _unknowns(outputs: Dict[str, SharedOutputEnvelope], report: ValidatorReport) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        for aid, env in outputs.items():
            rows = [u.model_dump() for u in env.unknowns]
            for dim, status in (report.dimension_status.get(aid) or {}).items():
                if status in ("not_evaluated", "unknown", "insufficient_evidence") and dim not in {r["dimension"] for r in rows}:
                    rows.append(UnknownRecord(dimension=dim, reason="not_found",
                                              detail=f"system: {status}").model_dump())
            out[aid] = rows
        return out

    @staticmethod
    def _validator_summary(report: ValidatorReport) -> Dict[str, Any]:
        return {"coverage": {k: v.model_dump() for k, v in report.coverage_summary.items()},
                "conflicts": len(report.conflicts),
                "open_conflicts": sum(1 for c in report.conflicts if c.status in ("open", "unresolved")),
                "rule_violations": len(report.rule_violations), "grounding": grounding_summary(report),
                "crawl_completeness_capped": report.crawl_completeness_capped}

    # ================================================================== Wave 3.5
    async def _wave35(self, ctx: AuditContext, report: ValidatorReport,
                      constraints: ExecutionConstraints) -> MarketEvidenceBundle:
        if not constraints.allow_external_research:
            return MarketEvidenceBundle(mode="internal_only", reason="external research disabled for this tenant")
        if self.market_collector is None:
            return MarketEvidenceBundle(mode="internal_only", reason="no market evidence collector configured")
        try:
            got = await self.market_collector(ctx, report)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Wave 3.5 market collector failed: %s", exc)
            return MarketEvidenceBundle(mode="internal_only", reason=f"collector failed: {type(exc).__name__}")
        bundle = got if isinstance(got, MarketEvidenceBundle) else MarketEvidenceBundle(items=list(got or []))
        if not bundle.items:
            bundle.mode = "internal_only"
            bundle.reason = bundle.reason or "no external evidence collected"
        return bundle

    # ================================================================== Wave 4
    @staticmethod
    def _domain_status(outputs: Dict[str, SharedOutputEnvelope], report: ValidatorReport,
                       bundle: MarketEvidenceBundle) -> Dict[str, str]:
        status: Dict[str, str] = {}
        for aid, domain in DOMAIN_OF_AGENT.items():
            env = outputs.get(aid)
            if env is None or env.status == "failed":
                status[domain] = "unavailable"
            elif env.status == "partial" or aid in report.schema_report:
                status[domain] = "partial"
            else:
                status[domain] = "available"
        status["market"] = "available" if bundle.items else "unavailable"
        return status

    @staticmethod
    def _compact_claims(report: ValidatorReport) -> List[List[Any]]:
        header = ["claim_id", "agent_id", "entity_type", "entity_id", "dimension", "value", "claim_type", "status",
                  "evidence_ids", "supporting_quote"]
        rows: List[List[Any]] = [header]
        for c in report.verified_claims + report.pending_claims:
            rows.append([c.claim_id, c.agent_id, c.entity_type.value, c.entity_id, c.dimension, c.value,
                         c.claim_type.value, c.verification_status.value, c.evidence_ids, c.supporting_quote[:200]])
        return rows

    def _agent5_upstream(self, outputs: Dict[str, SharedOutputEnvelope], report: ValidatorReport,
                         only: Optional[List[str]] = None) -> Dict[str, Any]:
        upstream: Dict[str, Any] = {}
        for aid, env in outputs.items():
            if only and aid not in only:
                continue
            dump = env.model_dump(exclude={"claims"})
            dump["result"] = report.corrected_outputs.get(aid, env.result) if aid != AGENT_0 else env.result
            upstream[aid] = dump
        upstream["validator_report"] = {
            **report.model_dump(exclude={"verified_claims", "pending_claims", "corrected_outputs"}),
            "claims_table": self._compact_claims(report),
        }
        return upstream

    async def _wave4(self, ctx: AuditContext, w0: Wave0Result, plan: RoutingPlan,
                     outputs: Dict[str, SharedOutputEnvelope], report: ValidatorReport,
                     bundle: MarketEvidenceBundle, domain_status: Dict[str, str],
                     constraints: ExecutionConstraints) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        external = [e.model_copy(update={"content": e.content[:2000]}) for e in bundle.items]
        mode_note = {"mode": "full" if bundle.items else "internal_only", "domain_status": domain_status,
                     "routing_degraded": plan.routing_degraded, "market_collection": bundle.log()}
        base = SharedInputEnvelope(
            audit_context=ctx, master_business_context=plan.thesis, page_index=w0.page_index,
            entity_registry=plan.entity_registry, external_evidence=external, execution_constraints=constraints,
            task_payload=mode_note,
        )
        upstream = self._agent5_upstream(outputs, report)
        staged = estimate_tokens(json.dumps(upstream, default=str)) + sum(estimate_tokens(e.content) for e in external) > _agent5_token_limit()
        arbitration: Dict[str, Any] = {"staged": staged, "arbitrated_by_fallback": False, "status": "ok"}

        async def judge(env: SharedInputEnvelope) -> SharedOutputEnvelope:
            out = await self._call_with_evidence(AGENT_5, env, w0, external=bundle.items)
            if out.status == "failed":
                logger.warning("Agent 5 judge failed (%s); trying the reasoning model.", out.errors[-1:] or "")
                out = await self._call_with_evidence(AGENT_5, env.model_copy(update={"model_tier_override": "reasoning_model"}),
                                                     w0, external=bundle.items)
                if out.status != "failed":
                    arbitration["arbitrated_by_fallback"] = True
            return out

        if staged:
            groups = {"identity": [AGENT_0, AGENT_1], "offerings_pricing": [AGENT_2, AGENT_4],
                      "customers": [AGENT_3], "market": []}
            subs: Dict[str, Any] = {}
            for domain, agents in groups.items():
                env = base.model_copy(update={
                    "task_mode": "domain_reconcile",
                    "task_payload": {**mode_note, "domain": domain},
                    "upstream_outputs": self._agent5_upstream(outputs, report, only=agents or ["__none__"]),
                    "external_evidence": external if domain == "market" else [],
                })
                sub = await judge(env)
                subs[domain] = sub.result if sub.status != "failed" else {"status": "failed", "errors": sub.errors}
            final_env = base.model_copy(update={
                "task_mode": "final_assembly", "task_payload": {**mode_note},
                "upstream_outputs": {"domain_reconciliations": subs, "validator_report": {
                    "conflicts": [c.model_dump() for c in report.conflicts],
                    "id_mappings": [m.model_dump() for m in report.id_mappings],
                    "coverage_summary": {k: v.model_dump() for k, v in report.coverage_summary.items()},
                    "thesis_deltas": report.thesis_deltas}},
            })
            out5 = await judge(final_env)
            arbitration["domain_reconciliations"] = {k: ("failed" if isinstance(v, dict) and v.get("status") == "failed" else "ok")
                                                     for k, v in subs.items()}
        else:
            out5 = await judge(base.model_copy(update={"upstream_outputs": upstream}))

        if out5.status == "failed":
            arbitration["status"] = "unavailable"
            arbitration["errors"] = out5.errors
            return self._deterministic_canonical(ctx, plan, report), arbitration
        if out5.status == "partial":
            arbitration["status"] = "partial"
        arbitration["agent5_claims"] = [c.model_dump() for c in out5.claims]
        arbitration["agent5_warnings"] = out5.warnings
        return out5.result or {}, arbitration

    @staticmethod
    def _deterministic_canonical(ctx: AuditContext, plan: RoutingPlan, report: ValidatorReport) -> Dict[str, Any]:
        """Profile assembled from validated specialist records when Agent 5 is unavailable (no arbitration)."""
        a1 = report.corrected_outputs.get(AGENT_1) or {}
        a2 = report.corrected_outputs.get(AGENT_2) or {}
        a3 = report.corrected_outputs.get(AGENT_3) or {}
        a4 = report.corrected_outputs.get(AGENT_4) or {}
        verified = {}
        for c in report.verified_claims:
            if c.entity_type.value == "company":
                verified.setdefault(c.dimension, c.value)
        pricing = list(iter_list(a4, "pricing_records"))
        offerings = []
        for o in iter_list(a2, "offerings"):
            oid = str(o.get("offering_id") or "")
            linked = [str(p.get("pricing_id")) for p in pricing if p.get("resolved_offering_id") == oid]
            offerings.append({"offering_id": oid, "name": o.get("name"), "linked_pricing_ids": linked,
                              "no_public_price": not linked, "availability": o.get("availability_status"),
                              "linked_segment_ids": [], "linked_icp_ids": []})
        return {
            "canonical_business_profile": {
                "company_identity": {**(a1.get("identity") or {}), "verified": verified},
                "business_classification": a1.get("classification") or {},
                "canonical_offerings": offerings,
                "canonical_customer_segments": list(iter_list(a3, "customer_segments")),
                "canonical_icps": list(iter_list(a3, "icps")),
                "pricing_structure": {"records": pricing, "range_summaries": list(iter_list(a4, "price_range_summaries"))},
                "market_profile": {"status": UNKNOWN, "reason": "Agent 5 unavailable"},
                "competitors": [],
            },
            "arbitration_log": {"unresolved_conflicts": [], "resolved_conflicts": [],
                                "note": "Agent 5 unavailable: no arbitration was performed."},
            "epistemic_ledger": {"confirmed_facts": [c.claim_id for c in report.verified_claims],
                                 "supported_inferences": [], "strategic_hypotheses": [], "unknowns": []},
            "downstream_context_summary": {"note": "Assembled deterministically without arbitration; reduced confidence."},
        }

    # ================================================================== Wave 5
    def _publish(self, ctx: AuditContext, w0: Wave0Result, plan: RoutingPlan,
                 outputs: Dict[str, SharedOutputEnvelope], report: ValidatorReport, bundle: MarketEvidenceBundle,
                 domain_status: Dict[str, str], res5: Dict[str, Any], arbitration: Dict[str, Any]) -> CanonicalBusinessProfile:
        raw = dict(res5.get("canonical_business_profile") or {})
        integrity: Dict[str, Any] = {"dropped_competitors": [], "removed_price_comparisons": [],
                                     "dropped_links": [], "orphan_segments": [], "relabelled_statements": [],
                                     "internal_only_sections": []}
        ext_ids = {e.ext_ev_id for e in bundle.items}
        int_ids = {e.evidence_id for e in w0.evidence_store}
        internal_only = not bundle.items

        # Competitors: external evidence required; price comparisons need comparability fields.
        competitors = []
        for comp in raw.get("competitors") or []:
            if not isinstance(comp, dict):
                continue
            cited = [e for e in as_list(comp.get("evidence_ids")) if e in ext_ids]
            if not cited:
                integrity["dropped_competitors"].append({"name": comp.get("name"), "reason": "no ext_ev evidence"})
                continue
            comp = {**comp, "evidence_ids": cited}
            pc = comp.get("price_comparison")
            if isinstance(pc, dict) and pc and not all(pc.get(k) not in (None, "", UNKNOWN) for k in
                                                        ("currency", "billing_unit", "billing_frequency", "scope")):
                integrity["removed_price_comparisons"].append({"competitor": comp.get("name"),
                                                               "reason": "missing comparability fields"})
                comp.pop("price_comparison", None)
            competitors.append(comp)

        # Entity links: offerings <-> pricing / ICPs / segments.
        a4 = report.corrected_outputs.get(AGENT_4) or {}
        pricing_ids = {str(r.get("pricing_id")) for r in iter_list(a4, "pricing_records") if r.get("pricing_id")}
        pricing_struct = dict(raw.get("pricing_structure")) if isinstance(raw.get("pricing_structure"), dict) else {}
        if not [r for r in as_list(pricing_struct.get("records")) if isinstance(r, dict)] and a4.get("pricing_records"):
            # Prices are owned by Agent 4; when Agent 5 does not restate them, publish the validated records.
            pricing_struct = {"records": list(iter_list(a4, "pricing_records")),
                              "range_summaries": list(iter_list(a4, "price_range_summaries")),
                              "unresolved_price_links": report.unresolved_price_links,
                              "source": "business.commercial.v3 (validated)"}
        pricing_ids |= {str(r.get("pricing_id")) for r in iter_list(pricing_struct, "records") if r.get("pricing_id")}
        icp_ids = {str(i.get("icp_id")) for i in as_list(raw.get("canonical_icps")) if isinstance(i, dict) and i.get("icp_id")}
        segments = [s for s in as_list(raw.get("canonical_customer_segments")) if isinstance(s, dict)]
        seg_ids = {str(s.get("segment_id")) for s in segments if s.get("segment_id")}
        offerings = []
        for off in as_list(raw.get("canonical_offerings")):
            if not isinstance(off, dict):
                continue
            off = dict(off)
            for field, valid in (("linked_pricing_ids", pricing_ids), ("linked_icp_ids", icp_ids),
                                 ("linked_segment_ids", seg_ids)):
                vals = [str(v) for v in as_list(off.get(field))]
                bad = [v for v in vals if v not in valid]
                if bad:
                    integrity["dropped_links"].append({"offering_id": off.get("offering_id"), "field": field, "ids": bad})
                off[field] = [v for v in vals if v in valid]
            if not off["linked_pricing_ids"]:
                off["no_public_price"] = True
            offerings.append(off)
        off_ids = {str(o.get("offering_id")) for o in offerings if o.get("offering_id")}
        for seg in segments:
            served = [str(v) for v in as_list(seg.get("served_by_offering_ids")) if str(v) in off_ids]
            linked_from = [o["offering_id"] for o in offerings if seg.get("segment_id") in o.get("linked_segment_ids", [])]
            seg["served_by_offering_ids"] = list(dict.fromkeys(served + linked_from))
            seg["orphan"] = not seg["served_by_offering_ids"]
            if seg["orphan"]:
                integrity["orphan_segments"].append(seg.get("segment_id") or seg.get("name"))

        # Statements must carry a label; FACT needs resolvable evidence.
        def labelled(items: Any, section: str) -> List[Dict[str, Any]]:
            out = []
            for it in as_list(items):
                it = dict(it) if isinstance(it, dict) else {"statement": str(it)}
                label = str(it.get("label") or "").upper().replace("_", " ")
                ev = [e for e in as_list(it.get("evidence_ids")) if e in ext_ids or e in int_ids]
                if label not in STATEMENT_LABELS:
                    integrity["relabelled_statements"].append({"section": section, "from": label or None, "to": "HYPOTHESIS"})
                    label = "HYPOTHESIS"
                if label == "FACT" and not ev:
                    integrity["relabelled_statements"].append({"section": section, "from": "FACT", "to": "HYPOTHESIS",
                                                               "reason": "no resolvable evidence"})
                    label = "HYPOTHESIS"
                it["label"] = label
                it["evidence_ids"] = ev
                out.append(it)
            return out

        market_profile = raw.get("market_profile") if isinstance(raw.get("market_profile"), dict) else {}
        positioning = raw.get("competitive_positioning") if isinstance(raw.get("competitive_positioning"), dict) else {}
        if internal_only:
            if market_profile and market_profile.get("status") != UNKNOWN:
                integrity["internal_only_sections"].append("market_profile")
                market_profile = {"status": UNKNOWN, "reason": "internal_only: no external market evidence",
                                  "unsupported_hypotheses": market_profile}
            if positioning:
                integrity["internal_only_sections"].append("competitive_positioning")
                positioning = {"status": UNKNOWN, "reason": "internal_only: no external market evidence",
                               "unsupported_hypotheses": positioning}

        # Conflicts stay traceable until resolved with a recorded rationale.
        arb = dict(res5.get("arbitration_log") or {})
        resolved_ok, unresolved = [], list(as_list(arb.get("unresolved_conflicts")))
        for r in as_list(arb.get("resolved_conflicts")):
            if isinstance(r, dict) and r.get("rationale") and r.get("decision"):
                resolved_ok.append(r)
            elif isinstance(r, dict):
                unresolved.append({**r, "note": "moved to unresolved: no decision/rationale recorded"})
        mentioned = {str(x.get("conflict_id")) for x in resolved_ok + unresolved if isinstance(x, dict)}
        for c in report.conflicts:
            if c.conflict_id not in mentioned:
                unresolved.append({"conflict_id": c.conflict_id, "conflict_type": c.conflict_type,
                                   "sides": c.parties, "description": c.description,
                                   "what_would_resolve": c.resolution_hint, "severity": c.severity,
                                   "note": "not addressed by Agent 5"})
        arb["resolved_conflicts"], arb["unresolved_conflicts"] = resolved_ok, unresolved

        ledger = dict(res5.get("epistemic_ledger") or {})
        ledger["validator_verified_claim_ids"] = [c.claim_id for c in report.verified_claims]
        ledger["validator_pending_claim_ids"] = [c.claim_id for c in report.pending_claims]

        # Deterministic completeness (system value wins over the agent's).
        cov = report.coverage_summary
        scores = {d: round(cov[a].coverage_ratio, 3) if a in cov and domain_status.get(d) != "unavailable" else 0.0
                  for a, d in DOMAIN_OF_AGENT.items()}
        md = raw.get("market_dimensions") if isinstance(raw.get("market_dimensions"), dict) else {}
        required5 = REQUIRED_DIMENSIONS[AGENT_5]
        filled = sum(1 for d in required5 if md.get(d) not in (None, "", UNKNOWN, NOT_APPLICABLE, [], {}))
        scores["market"] = 0.0 if internal_only else round(0.5 * min(1.0, len(competitors) / 3) + 0.5 * filled / len(required5), 3)
        critical_open = [u for u in unresolved if isinstance(u, dict) and u.get("severity") == "critical"]
        for key in list(scores):
            if critical_open:
                scores[key] = min(scores[key], 0.6)
            if ctx.crawl_completeness < self.validator.partial_crawl_threshold:
                scores[key] = min(scores[key], ctx.crawl_completeness)
        scores["overall"] = round(sum(scores.values()) / len(scores), 3)
        if critical_open:
            scores["overall"] = min(scores["overall"], 0.7)
        if ctx.crawl_completeness < self.validator.partial_crawl_threshold:
            scores["overall"] = min(scores["overall"], ctx.crawl_completeness)
        integrity["agent_reported_completeness"] = res5.get("completeness_scores") or {}

        partial = (ctx.crawl_completeness < self.validator.partial_crawl_threshold or plan.routing_degraded
                   or any(v == "unavailable" for k, v in domain_status.items() if k != "market")
                   or arbitration.get("status") == "unavailable")
        mode = "partial" if partial else ("internal_only" if internal_only else "full")
        reduced = partial or arbitration.get("arbitrated_by_fallback") or any(v != "available" for k, v in domain_status.items() if k != "market")

        def lst(key: str) -> List[Any]:
            return list(as_list(raw.get(key)))

        downstream = dict(res5.get("downstream_context_summary") or {})
        downstream["profile_flags"] = {"mode": mode, "reduced_confidence": bool(reduced), "domain_status": domain_status}
        profile = CanonicalBusinessProfile(
            audit_id=ctx.audit_id, crawl_id=ctx.crawl_id, mode=mode,  # type: ignore[arg-type]
            crawl_completeness=ctx.crawl_completeness,
            company_identity=raw.get("company_identity") if isinstance(raw.get("company_identity"), dict) else {},
            business_classification=raw.get("business_classification") if isinstance(raw.get("business_classification"), dict) else {},
            operating_model=raw.get("operating_model") if isinstance(raw.get("operating_model"), dict) else {},
            industries=[str(x) for x in lst("industries")],
            geographic_markets=[str(x) for x in lst("geographic_markets")],
            canonical_offerings=offerings,
            canonical_customer_segments=segments,
            canonical_icps=[i for i in lst("canonical_icps") if isinstance(i, dict)],
            buyer_personas=[p for p in lst("buyer_personas") if isinstance(p, dict)],
            pricing_structure=pricing_struct,
            revenue_models=[str(x) for x in lst("revenue_models")],
            sales_model=raw.get("sales_model") if isinstance(raw.get("sales_model"), dict) else {},
            market_profile={**market_profile, **({"market_dimensions": md} if md and not internal_only else {})},
            competitors=competitors,
            competitive_positioning=positioning,
            strengths=labelled(raw.get("strengths"), "strengths"),
            weaknesses=labelled(raw.get("weaknesses"), "weaknesses"),
            opportunities=labelled(raw.get("opportunities"), "opportunities"),
            risks=labelled(raw.get("risks"), "risks"),
            terminology_and_vocabulary=[str(x) for x in lst("terminology_and_vocabulary")],
            regulatory_context=[str(x) for x in lst("regulatory_context")],
            arbitration_log=arb,
            epistemic_ledger=ledger,
            completeness_scores=scores,
            downstream_context_summary=downstream,
            domain_status=domain_status,
            reduced_confidence=bool(reduced),
            integrity_report=integrity,
            profile_metadata={
                "audit_id": ctx.audit_id, "crawl_id": ctx.crawl_id, "crawl_completeness": ctx.crawl_completeness,
                "mode": mode, "generated_at": utc_now_iso(), "prompt_version": PROMPT_VERSION,
                "schema_version": SCHEMA_VERSION, "routing_degraded": plan.routing_degraded,
                "arbitrated_by_fallback": bool(arbitration.get("arbitrated_by_fallback")),
                "arbitration_status": arbitration.get("status"), "staged_synthesis": bool(arbitration.get("staged")),
                "external_research": {"mode": bundle.mode, "reason": bundle.reason, "items": len(bundle.items)},
                "input_run_ids": [r["run_id"] for r in self.run_log],
            },
        )
        return profile
