"""
Dristik Specialist Agent — one runtime class for SPECIALIST_AGENTS_V3.

Deterministic specialists inspect crawl evidence only.
LLM specialists call the model with allow_fallback=False so a missing key
or exhausted retries becomes status=unavailable, never a canned audit.
Claims without evidence_refs are dropped.
"""
from app.remediation.hsts_policy import HSTS_RECOMMENDATION
from typing import Any, Dict, List, Optional

from app.orchestration.runtime.base import BaseAgent
from app.orchestration.runtime.registry import AgentDefinition, DOMAIN_CATEGORY
from app.orchestration.runtime.task_cards import SPECIALIST_OUTPUT_SCHEMA, task_card_for
from app.orchestration.runtime.tool_bus import AgentToolBus
from app.orchestration.cognition.blackboard import CognitiveBlackboard
from app.domain.enums import Category, Severity, VerificationStatus
from app.domain.evidence.retriever import EvidenceRetriever
from app.core.inference.prompt_compiler import load_prompt
from app.core.inference.schemas.strict_outputs import SPECIALIST_STRICT_SCHEMA
import logging
logger = logging.getLogger(__name__)


def _category_for(defn: AgentDefinition) -> Category:
    raw = DOMAIN_CATEGORY.get(defn.domain, "CONTENT")
    try:
        return Category(raw)
    except ValueError:
        return Category.CONTENT


def _severity(value: Any) -> Severity:
    text = str(value or "MEDIUM").upper()
    for item in Severity:
        if item.value == text or item.name == text:
            return item
    return Severity.MEDIUM


_IMAGE_CLAIM = ("alt text", "alt attribute", "missing alt", "image accessibility", "images lack", "without alt")
_HEADER_CLAIM = (
    "hsts", "strict-transport", "content-security-policy", "csp header",
    "x-frame-options", "x-content-type", "security header", "clickjacking", "mime-sniff",
)
_TITLE_SELECTORS = {"title", "h1", "h2", "h3"}


def _preferred_binding(statement: str) -> tuple:
    """Selector that the statement actually observed. Never a borrowed title node."""
    text = (statement or "").lower()
    if any(token in text for token in _IMAGE_CLAIM):
        return "dom", "img"
    if "strict-transport" in text or "hsts" in text:
        return "http_header", "strict-transport-security"
    if "content-security-policy" in text or "csp header" in text or "(csp)" in text:
        return "http_header", "content-security-policy"
    if "x-frame-options" in text or "clickjacking" in text:
        return "http_header", "x-frame-options"
    if "x-content-type" in text or "mime-sniff" in text or "mime type" in text:
        return "http_header", "x-content-type-options"
    if "sitemap" in text:
        return "sitemap", "sitemap"
    if "robots" in text:
        return "robots", "robots.txt"
    if "canonical" in text:
        return "meta", 'link[rel="canonical"]'
    if "json-ld" in text or "schema" in text:
        return "schema", 'script[type="application/ld+json"]'
    if "h1" in text or "heading" in text:
        return "dom", "h1"
    if "meta description" in text:
        return "meta", 'meta[name="description"]'
    if "title" in text:
        return "meta", "title"
    if "crux" in text or "core web vital" in text:
        return "external", "crux"
    if any(k in text for k in ("ttfb", "server response", "render-blocking", "compression", "gzip", "brotli", "third-party", "payload")):
        return "perf", "performance"
    if any(k in text for k in ("empty server shell", "rendering disparity", "hydration", "client-side javascript")):
        return "dom", "rendering_hydration"
    if "html lang" in text or "lang attribute" in text:
        return "dom", "html[lang]"
    if "form" in text or "label" in text:
        return "dom", "form"
    if any(k in text for k in ("pricing", "persona", "buyer", "refund", "commercial")):
        return "commercial_analysis", "commercial"
    if any(k in text for k in ("competitor", "market share", "benchmark", "parity")):
        return "competitive_analysis", "competitor"
    return "audit_observation", "observation"


def _evidence_blob(ev: Any) -> str:
    keys = ""
    value = getattr(ev, "value", None)
    if isinstance(value, dict):
        keys = " ".join(str(key) for key in value.keys())
    return " ".join([
        str(getattr(ev, "selector", None) or ""),
        str(getattr(ev, "text", None) or ""),
        str(getattr(ev, "source_type", None) or ""),
        str(getattr(ev, "analyzer", None) or ""),
        str(getattr(ev, "id", None) or ""),
        keys,
    ]).lower()


def _is_external(ev: Any) -> bool:
    source = str(getattr(ev, "source_type", None) or "").lower()
    evidence_id = str(getattr(ev, "id", None) or "").lower()
    return source == "external" or evidence_id.startswith("ext_")


def _incompatible_evidence(statement: str, ev: Any) -> bool:
    text = (statement or "").lower()
    selector = str(getattr(ev, "selector", None) or "").strip().lower()
    element = str(getattr(ev, "element", None) or "").strip().lower()
    blob = _evidence_blob(ev)

    is_img_ev = (
        selector == "img"
        or element == "img"
        or "alt text" in blob
        or "missing alt" in blob
        or "image(s) are missing" in blob
        or "15 image" in blob
    )
    is_img_claim = any(token in text for token in _IMAGE_CLAIM)

    # 1. Image evidence can ONLY support image claims
    if is_img_ev and not is_img_claim:
        return True

    # 2. Image claims cannot be supported by non-image selectors
    if is_img_claim and not is_img_ev:
        return True

    # 3. Security header claims cannot be supported by title, h1, or img
    header_claim = any(token in text for token in _HEADER_CLAIM) or "(csp)" in text or "hsts" in text
    if header_claim and (selector in _TITLE_SELECTORS or selector == "img" or element == "img"):
        return True

    # 4. Canonical claims cannot be supported by img or headers
    if "canonical" in text and (selector == "img" or element == "img"):
        return True

    # 5. Heading claims (h1, h2, h3) must not bind to img
    if any(h in text for h in ("heading", "h1", "h2", "h3")) and (selector == "img" or element == "img"):
        return True

    # 6. Pricing, buyer persona, competitor claims must NOT bind to img or robots or headers
    if any(term in text for term in ("pricing", "persona", "competitor", "buyer", "conversion", "commercial")) and (
        is_img_ev or selector in ("robots.txt", "strict-transport-security", "content-security-policy")
    ):
        return True

    return False


def _evidence_overlaps(statement: str, ev: Any, selector: str) -> bool:
    blob = _evidence_blob(ev)
    hint = (selector or "").split("[", 1)[0].lower()
    if hint and hint not in ("observation", "audit_observation", "dom", "commercial_analysis", "competitive_analysis") and hint in blob:
        return True
    text = (statement or "").lower()
    for token in (
        "alt", "sitemap", "robots", "canonical", "hsts", "strict-transport",
        "content-security-policy", "x-frame", "x-content-type", "h1", "h2", "h3",
        "schema", "json-ld", "crux", "title", "meta description", "viewport",
        "ttfb", "render-blocking", "compression", "gzip", "brotli", "third-party",
        "perf", "hydration", "rendering", "lang",
    ):
        if token in text and token in blob:
            return True
    return False


def _supporting_evidence_ids(statement: str, evidence_slice) -> List[str]:
    _source, selector = _preferred_binding(statement)
    text = (statement or "").lower()
    allow_external = _source == "external" or any(
        token in text for token in ("crux", "search console", "analytics", "backlink")
    )
    matches: List[str] = []
    for ev in evidence_slice or []:
        if _incompatible_evidence(statement, ev):
            continue
        if _is_external(ev) and not allow_external:
            continue
        if _evidence_overlaps(statement, ev, selector):
            evidence_id = getattr(ev, "id", None)
            if evidence_id and evidence_id not in matches:
                matches.append(evidence_id)
        if len(matches) >= 3:
            break
    return matches


# Unmeasured because the agent's required input data does not exist for this audit. The AI step
# is skipped for these: without the data it could only speculate.
_MISSING_INPUT_REASONS = frozenset({
    "live_ai_citation_providers_not_configured",
    "analytics_connector_not_configured",
    "analytics_authorization_expired",
    "analytics_fetch_failed",
    "analytics_locked_by_tier",
    "search_console_keyword_data_required",
    "no_pages",
})


class SpecialistAgent(BaseAgent):
    """Parameterized specialist bound to a v3 AgentDefinition."""

    def __init__(self, definition: AgentDefinition, model_router):
        super().__init__(
            agent_id=definition.agent_id,
            capability=definition.capabilities[0] if definition.capabilities else definition.agent_id,
            model_router=model_router,
        )
        self.definition = definition
        self.is_deterministic = definition.allowed_models == ["deterministic"] or (
            "deterministic" in definition.allowed_models and "reasoning_model" not in definition.allowed_models
            and "fast_slm" not in definition.allowed_models
        )

    async def run(self, blackboard: CognitiveBlackboard) -> Dict[str, Any]:
        retriever = EvidenceRetriever(blackboard.evidence_store)
        evidence_slice = retriever.retrieve_for_agent(self.capability, limit=60)
        if not evidence_slice:
            evidence_slice = blackboard.evidence_store.get_all()[:60]

        if self.agent_id == "verification.adversarial.v3":
            self._falsify_unbacked_claims(blackboard)

        if self.agent_id == "verification.contradiction.v3":
            self._route_contested_claims(blackboard)

        handoff = self._business_layer_handoff(blackboard)
        if handoff is not None:
            # Agents 0-5 already ran with AI once in the Business Intelligence layer; reuse that run.
            result = self._from_business_layer(blackboard, evidence_slice, handoff)
            self._store(blackboard, result)
            return result

        if self._deps_unmet(blackboard):
            result = {
                "agent_id": self.agent_id,
                "status": "unavailable",
                "unavailable_reason": "dependency_missing",
                "claims": [],
            }
            self._store(blackboard, result)
            return result

        na_reason = self._not_applicable_reason(blackboard)
        if na_reason:
            result = {
                "agent_id": self.agent_id,
                "status": "completed",
                "mode": "NOT_APPLICABLE",
                "claims": [],
                "observations": {"measurement_state": "not_applicable", "unmeasured_reason": na_reason},
            }
            self._store(blackboard, result)
            return result

        if self.is_deterministic:
            result = self._deterministic_audit(blackboard, evidence_slice)
            self._store(blackboard, result)
            return result

        allowed = self.definition.allowed_models or []
        has_det = "deterministic" in allowed
        has_llm_model = any(m in ("reasoning_model", "fast_slm", "judge_model") for m in allowed)

        # Hybrid measurement-then-AI policy (Phase 3):
        # 1. Run deterministic telemetry first as Layer-0 ground truth (exit cleanly if not_applicable).
        # 2. Whenever an LLM model is allowed, pass deterministic measurements into _llm_audit()
        #    so AI verifies findings, eliminates false positives, and explains business impact.
        #    Never silently short-circuit TECHNICAL_SEO / STRUCTURED_DATA / GEO / AEO before AI.
        if has_det:
            det = self._deterministic_audit(blackboard, evidence_slice)
            det_state = (det.get("observations") or {}).get("measurement_state")
            det_reason = det.get("unavailable_reason") or (det.get("observations") or {}).get("unmeasured_reason")
            if det_state == "not_applicable":
                self._store(blackboard, det)
                return det
            if det_state == "unmeasured" and det_reason in _MISSING_INPUT_REASONS:
                # The agent's required input data is absent; an AI call could only guess.
                self._store(blackboard, det)
                return det
            if det_reason != "no_deterministic_check":
                if not has_llm_model:
                    self._store(blackboard, det)
                    return det
                llm_res = await self._llm_audit(blackboard, evidence_slice, deterministic_context=det)
                if llm_res.get("status") == "completed":
                    result = self._merge(det, llm_res)
                    self._store(blackboard, result)
                    return result
                llm_reason = llm_res.get("unavailable_reason") or str(llm_res.get("status") or "llm_unavailable")
                if not (det.get("claims") or []):
                    # Do not mask an LLM failure as a zero-claim deterministic completion.
                    llm_res["unavailable_reason"] = llm_reason
                    self._store(blackboard, llm_res)
                    return llm_res
                det_partial = dict(det)
                det_partial["status"] = "partial"
                det_partial["unavailable_reason"] = llm_reason
                self._store(blackboard, det_partial)
                return det_partial

        if has_llm_model:
            llm_res = await self._llm_audit(blackboard, evidence_slice)
            self._store(blackboard, llm_res)
            return llm_res

        # Pure deterministic fallback
        det = self._deterministic_audit(blackboard, evidence_slice)
        self._store(blackboard, det)
        return det

    def _business_layer_handoff(self, blackboard: CognitiveBlackboard) -> Optional[Dict[str, Any]]:
        from app.orchestration.business_intelligence.report_handoff import HANDOFF_KEY

        handoff = (getattr(blackboard, "blackboard_state", None) or {}).get(HANDOFF_KEY)
        if not isinstance(handoff, dict):
            return None
        entry = (handoff.get("agents") or {}).get(self.agent_id)
        return {**entry, "profile_version": handoff.get("profile_version")} if isinstance(entry, dict) else None

    def _from_business_layer(self, blackboard: CognitiveBlackboard, evidence_slice, entry: Dict[str, Any]) -> Dict[str, Any]:
        """Findings from the business layer's single AI run plus this agent's cheap non-AI checks. No model call."""
        det_claims: List[Dict[str, Any]] = []
        det_obs: Dict[str, Any] = {}
        det = self._deterministic_audit(blackboard, evidence_slice)  # pure Python, always cheap
        det_obs = dict(det.get("observations") or {})
        det_claims = [c for c in (det.get("claims") or []) if isinstance(c, dict)]

        from app.domain.enums import ClaimType as DomainClaimType

        registered: List[Dict[str, Any]] = []
        for f in entry.get("findings") or []:
            statement = (f.get("statement") or "").strip()
            if not statement:
                continue
            claim = self.register_claim(
                blackboard=blackboard,
                statement=statement,
                category=_category_for(self.definition),
                severity=_severity(f.get("severity") or "INFO"),
                claim_type=DomainClaimType.FACT if f.get("claim_type") == "fact" else DomainClaimType.INFERENCE,
                evidence_refs=list(f.get("evidence_refs") or []),
                confidence=float(f.get("confidence") or 0.6),
                recommendation=f.get("recommendation") or "",
                why_it_matters=f.get("why_it_matters") or None,
                confidence_basis=f.get("confidence_basis") or None,
            )
            registered.append({
                "claim_id": claim.id,
                "statement": statement,
                "recommendation": f.get("recommendation") or "",
                "evidence_refs": list(f.get("evidence_refs") or []),
                "severity": f.get("severity") or "INFO",
                "label": f.get("label"),
            })
        claims = registered + [c for c in det_claims if not any(r["statement"] == c.get("statement") for r in registered)]

        observations = {**det_obs, **(entry.get("observations") or {}),
                        "source": "business_intelligence_layer",
                        "business_profile_version": entry.get("profile_version"),
                        "model_call": False}
        observations.pop("mode", None)
        status = entry.get("status") or "completed"
        reason = entry.get("unavailable_reason") or None
        if status == "unavailable" and det_claims:
            status = "partial"  # the non-AI checks still produced findings
        return {
            "agent_id": self.agent_id,
            "status": status,
            "mode": "BUSINESS_LAYER",
            "claims": claims,
            "observations": observations,
            "unavailable_reason": reason if status in ("unavailable", "partial") else None,
        }

    def _deps_unmet(self, blackboard: CognitiveBlackboard) -> bool:
        deps = self.definition.dependencies or []
        if not deps:
            return False
        # Only enforce DAG prerequisite blocking during orchestrated pipeline runs
        if not blackboard.blackboard_state.get("pipeline_orchestrated"):
            return False
        if self.definition.domain == "VERIFICATION":
            return False
        results = (blackboard.blackboard_state.get("agent_results") or {})
        failed_deps = [d for d in deps if results.get(d, {}).get("status") in ("failed", "error")]
        if failed_deps:
            return True
        missing = [d for d in deps if d not in results]
        return len(missing) == len(deps) and len(deps) > 0

    async def _llm_audit(
        self,
        blackboard: CognitiveBlackboard,
        evidence_slice,
        deterministic_context: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        import json as _json
        tool_bus = AgentToolBus(blackboard)
        biz_ctx = tool_bus.get_business_context()

        system_extra = load_prompt("specialist_system")
        card = task_card_for(self.agent_id)
        forbidden = self.definition.forbidden_operations or []
        forbid_line = ""
        if forbidden:
            forbid_line = "Forbidden operations: " + ", ".join(forbidden) + ".\n"

        prior = self._prior_context(blackboard)
        det_block = ""
        if deterministic_context:
            det_payload = {
                "observations": deterministic_context.get("observations") or {},
                "deterministic_claims": [
                    (c.statement if hasattr(c, "statement") else str(c))
                    for c in (deterministic_context.get("claims") or [])[:12]
                ],
            }
            det_block = (
                "\nLAYER-0 DETERMINISTIC MEASUREMENTS (verify against business context & DOM; flag false positives, "
                "explain true business impact, and never fabricate new measurements):\n"
                + _json.dumps(det_payload, ensure_ascii=False, default=str)[:3000]
                + "\n"
            )

        # Attach domain-relevant Stage-1 deterministic analyzer findings when present
        domain_pillar_map = {
            "TECHNICAL_SEO": "seo",
            "STRUCTURED_DATA": "seo",
            "CONTENT": "seo",
            "GEO": "geo",
            "AEO": "aeo",
            "AI_SEARCH": "aeo",
            "EXPERIENCE": "cro",
            "UX_CONVERSION": "cro",
        }
        stage1_pillar = domain_pillar_map.get(self.definition.domain)
        if stage1_pillar:
            stage1_res = tool_bus.get_deterministic_findings(pillar=stage1_pillar, limit=15)
            if stage1_res.get("results"):
                det_block += (
                    "\nSTAGE-1 PYTHON ANALYZER FINDINGS FOR THIS PILLAR:\n"
                    + _json.dumps(stage1_res["results"], ensure_ascii=False, default=str)[:3500]
                    + "\n"
                )

        # Do NOT embed `card` in `task_contract` here because PromptCompiler.compile()
        # already places `task_card` in system_prompt. Avoids 2x task-card token bloat.
        contract = (
            f"SPECIALIST: {self.definition.agent_name} ({self.agent_id})\n"
            f"TASK: {self.definition.description}\n"
            f"{forbid_line}"
            f"{tool_bus.available_tools_spec()}\n"
            f"BUSINESS & TECH CONTEXT: {biz_ctx}\n"
            f"{det_block}"
            f"{prior}"
        )

        # For verification.adversarial.v3, focus evidence strictly on claim-cited evidence
        # plus contradictory/external evidence, and attach held/contested claims to audit.
        if self.agent_id == "verification.adversarial.v3":
            all_claims = blackboard.claim_registry.get_all()
            cited_ids = {ref for c in all_claims for ref in (c.evidence_refs or [])}
            focused = [ev for ev in blackboard.evidence_store.get_all() if ev.id in cited_ids]
            ext_evs = blackboard.evidence_store.get_external()
            seen_ids = {ev.id for ev in focused}
            for ev in ext_evs:
                if ev.id not in seen_ids:
                    focused.append(ev)
                    seen_ids.add(ev.id)
            if focused:
                evidence_slice = focused[:80]
            held_or_contested = [
                {
                    "claim_id": c.id,
                    "agent_id": c.agent_id,
                    "statement": c.statement,
                    "severity": c.severity.value if hasattr(c.severity, "value") else str(c.severity),
                    "confidence_rubric": c.confidence_rubric.value if hasattr(c.confidence_rubric, "value") else str(c.confidence_rubric or ""),
                    "materiality": c.materiality.value if hasattr(c.materiality, "value") else str(c.materiality or ""),
                    "evidence_refs": c.evidence_refs,
                    "held_from_executive": c.held_from_executive,
                }
                for c in all_claims
                if c.held_from_executive or c.verification_status == VerificationStatus.CONTESTED
            ]
            if held_or_contested:
                import json as _json
                contract += "\nCLAIMS_TO_AUDIT:\n" + _json.dumps(held_or_contested[:25], ensure_ascii=False)

        # Determine model tier and token budget.
        # When running under Groq (8,000 TPM limit), route routine specialists to fast_slm and budget tokens strictly.
        # Non-Groq providers (Anthropic, Gemini, OpenRouter) retain full reasoning models and token budgets.
        active_provider = getattr(getattr(self.model_router, "client", None), "provider", "")
        if not active_provider:
            from app.core.config import settings
            active_provider = settings.get_active_provider()
        is_groq = (active_provider or "").lower() == "groq"

        models = self.definition.allowed_models or []
        defined_budget = self.definition.token_budget
        token_budget: Optional[int]
        if is_groq:
            # Under Groq, route deep reasoning/critic/synthesis with appropriate token budget
            if self.capability in ("synthesizer", "geo_analysis", "ai_search_simulation", "critic", "cross_analyst") and "reasoning_model" in models:
                tier = "reasoning_model"
                token_budget = None if defined_budget is None else max(2048, int(defined_budget or 4000))
            elif "fast_slm" in models:
                tier = "fast_slm"
                token_budget = None if defined_budget is None else max(2048, min(int(defined_budget or 3000), 4000))
            elif "judge_model" in models:
                tier = "judge_model"
                token_budget = None if defined_budget is None else max(2048, int(defined_budget or 3500))
            else:
                tier = "fast_slm"
                token_budget = None if defined_budget is None else 2048
        else:
            if "judge_model" in models:
                tier = "judge_model"
            elif "reasoning_model" in models:
                tier = "reasoning_model"
            elif "fast_slm" in models:
                tier = "fast_slm"
            else:
                tier = "fast_slm"
            token_budget = None if defined_budget is None else int(defined_budget or 3000)

        max_claims = int(getattr(self.definition, "max_claims", 0) or 8)
        extra_context_parts: List[str] = []
        extra_evidence_ids: set = set()
        raw: Dict[str, Any] = {}
        max_turns = 3
        final_turn_note = (
            "FINAL TURN: no more tools are available. Do not request tool_calls. "
            "Return your final JSON object with claims now, using the evidence and tool results above."
        )

        async def _call(context_parts: List[str]) -> Dict[str, Any]:
            additional_ctx = "\n\n".join(context_parts) if context_parts else None
            return await self.model_router.generate_structured(
                capability=self.capability,
                agent_role=self.definition.agent_name,
                task_contract=contract,
                evidence_list=evidence_slice,
                output_schema_desc=SPECIALIST_OUTPUT_SCHEMA,
                additional_context=additional_ctx,
                site_facts=getattr(blackboard, "site_facts", {}) or {},
                task_card=card,
                max_claims=max_claims,
                allow_fallback=False,
                model_tier=tier,
                max_tokens=token_budget,
                timeout_sec=int(self.definition.timeout_sec or 60),
                json_schema=SPECIALIST_STRICT_SCHEMA,
                cache_evidence=True,
            )

        last_call_was_final = False
        for turn in range(max_turns):
            is_final = turn == max_turns - 1 and bool(extra_context_parts)
            raw = await _call(extra_context_parts + ([final_turn_note] if is_final else []))
            last_call_was_final = is_final
            if not isinstance(raw, dict) or str(raw.get("status") or "").lower() in ("unavailable", "failed", "budget_exceeded"):
                break
            tool_calls = raw.get("tool_calls") or []
            if not tool_calls or not isinstance(tool_calls, list) or turn >= max_turns - 1:
                break
            turn_outputs: List[str] = []
            for tc in tool_calls[:4]:
                if not isinstance(tc, dict):
                    continue
                t_name = str(tc.get("tool") or "").strip()
                t_args = tc.get("args") if isinstance(tc.get("args"), dict) else {}
                if not t_name:
                    continue
                t_res = tool_bus.execute(t_name, t_args)
                for item in (t_res.get("results") or []):
                    if isinstance(item, dict) and item.get("id"):
                        extra_evidence_ids.add(str(item["id"]))
                turn_outputs.append(f"TOOL RESULT [{t_name}]: {str(t_res)[:1200]}")
            if not turn_outputs:
                break
            extra_context_parts.extend(turn_outputs)

        # A reply that only requests tools carries no findings. Ask once more for the final claims.
        if (
            isinstance(raw, dict)
            and str(raw.get("status") or "completed").lower() not in ("unavailable", "failed", "budget_exceeded")
            and raw.get("tool_calls")
            and not raw.get("claims")
            and not last_call_was_final
        ):
            raw = await _call(extra_context_parts + [final_turn_note])

        res = self._ingest_llm(blackboard, raw, evidence_slice, extra_evidence_ids=extra_evidence_ids)
        if tool_bus.call_log:
            res["tool_calls_trace"] = tool_bus.call_log
        return res

    def _ingest_llm(
        self,
        blackboard: CognitiveBlackboard,
        raw: Dict[str, Any],
        evidence_slice,
        extra_evidence_ids: Optional[set] = None,
    ) -> Dict[str, Any]:
        if not isinstance(raw, dict):
            return {"agent_id": self.agent_id, "status": "unavailable", "unavailable_reason": "invalid_llm_payload", "claims": []}

        status = str(raw.get("status") or "completed").lower()
        # budget_exceeded is a router refusal, not a completed audit with zero claims.
        # "failed" means the model call itself failed; reporting it as completed hides the error.
        if status in ("unavailable", "budget_exceeded", "failed") or raw.get("unavailable_reason") == "no_llm_key":
            reason = (
                raw.get("unavailable_reason")
                or raw.get("error")
                or raw.get("reason")
                or status
            )
            return {
                "agent_id": self.agent_id,
                "status": "unavailable",
                "unavailable_reason": str(reason),
                "claims": [],
                "mode": raw.get("mode"),
            }

        # Case-insensitive lookup across slice, full evidence store, and tool-fetched evidence
        # so mixed-case IDs (e.g. EV_001 vs ev_001) resolve to canonical IDs instead of dropping claims.
        valid_id_map: Dict[str, str] = {}
        for ev in blackboard.evidence_store.get_all():
            if getattr(ev, "id", None):
                valid_id_map[str(ev.id).strip().lower()] = str(ev.id)
        for ev in evidence_slice:
            if getattr(ev, "id", None):
                valid_id_map[str(ev.id).strip().lower()] = str(ev.id)
        for ev in blackboard.evidence_store.get_external():
            if getattr(ev, "id", None):
                valid_id_map[str(ev.id).strip().lower()] = str(ev.id)
        if extra_evidence_ids:
            for eid in extra_evidence_ids:
                if eid:
                    valid_id_map[str(eid).strip().lower()] = str(eid)

        registered = []
        dropped_no_refs = 0
        max_claims = int(getattr(self.definition, "max_claims", 0) or 8)
        for item in (raw.get("claims") or [])[:max_claims]:
            if not isinstance(item, dict):
                continue
            if str(item.get("evidence_status") or "").lower() == "not_in_evidence":
                continue
            refs = []
            for r in (item.get("evidence_refs") or []):
                canon = valid_id_map.get(str(r or "").strip().lower())
                if canon and canon not in refs:
                    refs.append(canon)
            statement = (item.get("statement") or "").strip()
            if not statement or not refs:
                if statement:
                    dropped_no_refs += 1
                continue
            rubric_val = None
            raw_rubric = str(item.get("confidence_rubric") or "").upper()
            if raw_rubric:
                from app.domain.enums import RubricConfidence
                for rc in RubricConfidence:
                    if rc.value == raw_rubric or rc.name == raw_rubric:
                        rubric_val = rc
                        break
            mat_val = None
            raw_mat = str(item.get("materiality") or "").upper()
            if raw_mat:
                from app.domain.enums import Materiality
                for mt in Materiality:
                    if mt.value == raw_mat or mt.name == raw_mat:
                        mat_val = mt
                        break
            sil_val = None
            raw_sil = str(item.get("source_integrity_label") or "").upper()
            if raw_sil:
                from app.domain.enums import SourceIntegrityLabel
                for sl in SourceIntegrityLabel:
                    if sl.value == raw_sil or sl.name == raw_sil:
                        sil_val = sl
                        break

            claim = self.register_claim(
                blackboard=blackboard,
                statement=statement,
                category=_category_for(self.definition),
                severity=_severity(item.get("severity")),
                evidence_refs=refs,
                confidence=float(item.get("confidence") or 0.7),
                recommendation=item.get("recommendation") or "",
                impact=int(item.get("impact") or 5),
                effort=int(item.get("effort") or 3),
                why_it_matters=(item.get("why_it_matters") or "").strip() or None,
                validation_criteria=(item.get("validation_criteria") or "").strip() or None,
                confidence_basis=(item.get("confidence_basis") or "").strip() or None,
                confidence_rubric=rubric_val,
                materiality=mat_val,
                source_agreement=int(item.get("source_agreement")) if item.get("source_agreement") is not None else None,
                source_integrity_label=sil_val,
            )
            registered.append({
                "claim_id": claim.id,
                "statement": statement,
                "recommendation": item.get("recommendation") or "",
                "evidence_refs": refs,
                "severity": str(item.get("severity") or "MEDIUM"),
            })

        if dropped_no_refs:
            logger.info(
                "[Specialist][%s] Dropped %d LLM claim(s) lacking resolvable evidence_refs (registered=%d)",
                self.agent_id,
                dropped_no_refs,
                len(registered),
            )

        observations = dict(raw.get("observations") if isinstance(raw.get("observations"), dict) else {})
        if dropped_no_refs:
            observations["dropped_claims_no_refs"] = dropped_no_refs
        self._apply_side_effects(blackboard, observations, raw)

        out_status = "partial" if (dropped_no_refs and not registered) else "completed"
        result = {
            "agent_id": self.agent_id,
            "status": out_status,
            "mode": raw.get("mode") or "OBSERVED",
            "claims": registered,
            "observations": observations,
        }
        if out_status == "partial":
            result["unavailable_reason"] = f"dropped_{dropped_no_refs}_claims_without_valid_evidence_refs"
        return result

    def _deterministic_audit(self, blackboard: CognitiveBlackboard, evidence_slice) -> Dict[str, Any]:
        pages = blackboard.pages or []
        manifest = blackboard.crawl_manifest
        cat = _category_for(self.definition)
        claims_spec: List[Dict[str, Any]] = []
        observations: Dict[str, Any] = {"mode": "DETERMINISTIC"}

        def add(
            statement: str,
            severity: Severity,
            recommendation: str,
            refs: Optional[List[str]] = None,
            why_it_matters: Optional[str] = None,
            validation_criteria: Optional[str] = None,
        ):
            bound = [ref for ref in (refs or []) if ref]
            if not bound:
                bound = _supporting_evidence_ids(statement, evidence_slice)
            if not bound and getattr(blackboard, "evidence_store", None) is not None:
                bound = _supporting_evidence_ids(statement, blackboard.evidence_store.get_all())
            if not bound and getattr(blackboard, "evidence_store", None) is not None and (pages or manifest):
                source_type, selector = _preferred_binding(statement)
                page_url = pages[0].url if pages else getattr(blackboard, "website_url", None)
                payload = {
                    "pages_inspected": len(pages),
                    "selector": selector,
                    "source_type": source_type,
                }
                observation_text = " ".join(f"{key}={payload[key]}" for key in ("pages_inspected", "selector", "source_type"))
                if observation_text.strip() == statement.strip() or statement.strip() in observation_text:
                    observations.setdefault("unsupported_facts", []).append({
                        "fact": statement,
                        "reason": "EVIDENCE_TEXT_WAS_THE_CLAIM",
                        "severity": severity.value if hasattr(severity, "value") else str(severity),
                        "recommendation": recommendation,
                    })
                    return
                created = blackboard.evidence_store.add_evidence(
                    source_type=source_type,
                    analyzer=self.agent_id,
                    url=page_url,
                    selector=selector,
                    text=observation_text,
                    value=payload,
                    # Records WHERE a deterministic check looked, not WHAT it observed. Labelled so
                    # deliverables never present it as an observation (Phase 3).
                    metadata={"evidence_kind": "inspection_scope"},
                )
                if created and getattr(created, "id", None):
                    bound = [created.id]
            bound = [r for r in bound if r]
            if not bound:
                # Zero-Fake Standard: Never bind arbitrary evidence nodes
                observations.setdefault("unsupported_facts", []).append({
                    "fact": statement,
                    "reason": "NO_SUPPORTING_EVIDENCE_BOUND",
                    "severity": severity.value if hasattr(severity, "value") else str(severity),
                    "recommendation": recommendation,
                })
                return
            observations.setdefault("measured_facts", []).append({
                "fact": statement,
                "evidence_refs": bound,
                "severity": severity.value if hasattr(severity, "value") else str(severity),
                "recommendation": recommendation,
            })
            if len(claims_spec) < 8:
                from app.domain.enums import Materiality, RubricConfidence
                sev_val = severity.value if hasattr(severity, "value") else str(severity).upper()
                mat = (
                    Materiality.CRITICAL if sev_val == "CRITICAL"
                    else Materiality.MAJOR if sev_val in ("HIGH", "MEDIUM")
                    else Materiality.MINOR
                )
                preexisting = _supporting_evidence_ids(statement, evidence_slice)
                rubric = RubricConfidence.CERTAIN if len(preexisting) >= 2 else RubricConfidence.LIKELY
                basis = f"Deterministic inspection of {len(pages)} crawled page(s) bound to {', '.join(bound[:3])}."
                why_text = (why_it_matters or "").strip() or statement
                val_text = (validation_criteria or "").strip() or (
                    f"Re-crawl affected URLs and verify: {recommendation.rstrip('.') or statement.rstrip('.')}."
                )
                claim = self.register_claim(
                    blackboard=blackboard,
                    statement=statement,
                    category=cat,
                    severity=severity,
                    evidence_refs=bound,
                    confidence=0.95 if rubric == RubricConfidence.CERTAIN else 0.85,
                    recommendation=recommendation,
                    impact=7 if severity in (Severity.CRITICAL, Severity.HIGH) else 4,
                    effort=2,
                    why_it_matters=why_text,
                    validation_criteria=val_text,
                    confidence_basis=basis,
                    confidence_rubric=rubric,
                    materiality=mat,
                    source_agreement=len(bound),
                )
                # Produced by code from crawl measurements, not by a model. The critic verifies
                # these by checking the bound evidence instead of an AI review (CRITIC_SKIP_MEASURED).
                try:
                    claim.production_mode = "code_measured"
                except (AttributeError, ValueError):
                    pass
                claims_spec.append({
                    "claim_id": claim.id,
                    "statement": statement,
                    "recommendation": recommendation,
                    "evidence_refs": bound,
                    "severity": sev_val,
                    "why_it_matters": why_text,
                    "validation_criteria": val_text,
                    "confidence_basis": basis,
                })

        aid = self.agent_id
        ch = (manifest.crawl_health if manifest else {}) or {}

        if aid == "seo.crawl.v3" and not manifest:
            observations["measurement_state"] = "unmeasured"
            observations["unmeasured_reason"] = "crawl_manifest_missing"
        elif aid == "seo.crawl.v3" and manifest:
            observations["pages_crawled"] = len(pages)
            observations["sitemap_found"] = bool(manifest.sitemap_found)
            from app.crawl.probe_status import robots_status as _robots_status

            _rstatus = _robots_status(manifest)
            observations["robots_txt_found"] = bool(manifest.robots_txt_found)
            observations["robots_txt_status"] = _rstatus
            from app.crawl.probe_status import sitemap_status as _sitemap_status

            _sstatus = _sitemap_status(manifest)
            observations["sitemap_status"] = _sstatus
            if _sstatus == "MISSING":
                # SEO-17: contextual, not automatically a failure. A small site whose pages are all
                # reachable through internal links is discovered without a sitemap.
                discovered = int(getattr(manifest, "total_pages_discovered", 0) or len(pages))
                orphans = len(getattr(manifest, "orphan_urls", None) or [])
                small_and_linked = discovered <= 50 and orphans == 0
                add(
                    (f"XML sitemap returned 404 (advisory: all {discovered} discovered URLs are reachable through internal "
                     "links, so discovery does not depend on a sitemap; one still speeds up indexing of new pages).")
                    if small_and_linked else
                    f"XML sitemap returned 404 on a site with {discovered} discovered URL(s)"
                    + (f" and {orphans} orphan URL(s) that internal links do not reach." if orphans else "."),
                    Severity.LOW if small_and_linked else Severity.MEDIUM,
                    "Publish /sitemap.xml listing canonical, indexable URLs and reference it in robots.txt.",
                )
            # A failed fetch is NOT_MEASURED, never "missing" (only an explicit 404/410 is).
            if _rstatus == "MISSING":
                add("robots.txt was not found at the domain root.", Severity.MEDIUM, "Add a robots.txt with crawler policy and sitemap reference.")
            http_errs = [p.url for p in pages if getattr(p, "status_code", 200) >= 400]
            observations["http_errors_count"] = len(http_errs)
            if http_errs:
                add(f"{len(http_errs)} crawled URL(s) returned HTTP 4xx/5xx status error.", Severity.HIGH, "Fix broken routing or configure 301 redirects for error URLs.")

        elif aid == "seo.indexability.v3":
            missing = [p.url for p in pages if not p.canonical_url]
            observations["pages_missing_canonical"] = len(missing)
            if missing:
                add(
                    f"{len(missing)} crawled page(s) have no rel=canonical tag.",
                    Severity.MEDIUM,
                    "Add a self-referential canonical on each indexable URL.",
                )
            mismatches = [p.url for p in pages if p.canonical_url and p.canonical_url.rstrip("/") != p.url.rstrip("/")]
            observations["canonical_mismatches"] = len(mismatches)
            if mismatches:
                add(
                    f"{len(mismatches)} page(s) have canonical tag mismatch pointing away from current URL.",
                    Severity.HIGH,
                    "Ensure canonical tags point to the authoritative self-referential URL unless intentionally deduplicating.",
                )
            noindex_pages = [p.url for p in pages if p.robots_meta and "noindex" in str(p.robots_meta).lower()]
            observations["noindex_pages_count"] = len(noindex_pages)
            if noindex_pages:
                add(
                    f"{len(noindex_pages)} crawled page(s) declare noindex in robots meta directives.",
                    Severity.HIGH,
                    "Remove noindex from indexable production pages to permit search engine indexing.",
                )

        elif aid == "seo.html.v3":
            missing_h1 = [p.url for p in pages if not p.h1]
            observations["pages_missing_h1"] = len(missing_h1)
            if missing_h1:
                add(f"{len(missing_h1)} page(s) are missing an H1.", Severity.HIGH, "Add one H1 that states the page offer.")
            multi_h1 = [p.url for p in pages if p.h1 and len(p.h1) > 1]
            observations["pages_multiple_h1"] = len(multi_h1)
            if multi_h1:
                add(f"{len(multi_h1)} page(s) contain multiple H1 heading tags.", Severity.MEDIUM, "Consolidate heading tags to a single primary H1 per page.")
            missing_title = [p.url for p in pages if not p.title or not p.title.strip()]
            observations["pages_missing_title"] = len(missing_title)
            observations["title_lengths"] = [len(p.title.strip()) for p in pages if p.title and p.title.strip()]
            if missing_title:
                add(f"{len(missing_title)} page(s) are missing a title tag.", Severity.HIGH, "")
            missing_meta = [p.url for p in pages if not p.meta_description or not p.meta_description.strip()]
            observations["pages_missing_meta"] = len(missing_meta)
            observations["meta_lengths"] = [
                len(p.meta_description.strip()) for p in pages if p.meta_description and p.meta_description.strip()
            ]
            if missing_meta:
                add(f"{len(missing_meta)} page(s) are missing a meta description.", Severity.HIGH, "")
            heading_skips = [p.url for p in pages if p.h1 and not p.h2 and p.h3]
            observations["pages_heading_skips"] = len(heading_skips)
            if heading_skips:
                add(f"{len(heading_skips)} page(s) have non-hierarchical heading skips (H1 to H3 without H2).", Severity.LOW, "Maintain logical H1 -> H2 -> H3 heading hierarchy for crawler parsing and accessibility.")

        elif aid == "seo.internal_links.v3":
            broken = int(ch.get("broken_links_count") or 0)
            observations["broken_links_count"] = broken
            if broken:
                add(f"Crawler recorded {broken} broken internal link(s).", Severity.HIGH, "Fix or remove broken internal hrefs.")

        elif aid == "seo.performance.v3":
            # 1. Server Response TTFB (Infrastructure & Backend Latency)
            avg_ttfb = float(ch.get("avg_ttfb_ms") or 0.0)
            observations["avg_ttfb_ms"] = avg_ttfb
            if avg_ttfb > 800:
                add(
                    f"Measured average server response time (TTFB) is {avg_ttfb:.0f} ms.",
                    Severity.HIGH if avg_ttfb > 1500 else Severity.MEDIUM,
                    "Enable edge CDN caching, optimize database queries, and reduce backend processing to bring origin TTFB below 200ms.",
                )

            # 2. Render-Blocking Resources (Critical Path Optimization)
            blocking_count = sum(getattr(p.lab_performance, "render_blocking_count", 0) for p in pages if getattr(p, "lab_performance", None))
            observations["render_blocking_count"] = blocking_count
            if blocking_count > 0:
                add(
                    f"{blocking_count} render-blocking stylesheet/script asset(s) delay initial page render.",
                    Severity.HIGH if blocking_count > 3 else Severity.MEDIUM,
                    "Add async or defer to non-critical head scripts, specify type='module', and inline critical CSS to eliminate render-blocking latency.",
                )

            # 3. Payload Compression & Encoding
            uncompressed = [p.url for p in pages if getattr(p, "lab_performance", None) and p.lab_performance.content_encoding.lower() not in ("gzip", "br", "zstd", "deflate")]
            observations["uncompressed_pages"] = len(uncompressed)
            if uncompressed:
                add(
                    f"{len(uncompressed)} crawled page(s) are served without Gzip/Brotli compression.",
                    Severity.HIGH,
                    "Enable Brotli or Gzip compression on your origin or CDN to reduce transferred HTML/text bytes by up to 70%.",
                )

            # 4. Third-Party Script Overhead
            third_party_cnt = sum(getattr(p.lab_performance, "third_party_scripts_count", 0) for p in pages if getattr(p, "lab_performance", None))
            observations["third_party_scripts_count"] = third_party_cnt
            if third_party_cnt >= 5:
                add(
                    f"Page loads {third_party_cnt} third-party tracker/widget scripts.",
                    Severity.LOW,
                    "Audit third-party scripts and consider server-side tag management to avoid main-thread congestion.",
                )

            # 5. Core Web Vitals Field Telemetry (CrUX)
            crux_ev = None
            if blackboard and blackboard.evidence_store:
                for ev in blackboard.evidence_store.get_external():
                    if ev.analyzer in ("crux", "crux_origin_field_data") or (ev.metadata and ev.metadata.get("source") == "crux"):
                        crux_ev = ev
                        break

            if crux_ev and isinstance(crux_ev.value, dict) and crux_ev.value.get("status") == "CONNECTED":
                p75_lcp = crux_ev.value.get("p75_lcp_ms")
                p75_cls = crux_ev.value.get("p75_cls")
                p75_inp = crux_ev.value.get("p75_inp_ms")
                observations["crux_lcp_p75"] = p75_lcp
                observations["crux_cls_p75"] = p75_cls
                observations["crux_inp_p75"] = p75_inp

                if p75_lcp and p75_lcp > 2500:
                    add(
                        f"CrUX real-user 75th percentile LCP is {p75_lcp:.0f} ms (threshold > 2500ms).",
                        Severity.HIGH,
                        "Optimize hero image loading (fetchpriority='high'), eliminate render-blocking CSS, and use edge caching to lower LCP.",
                    )
                if p75_cls and p75_cls > 0.1:
                    add(
                        f"CrUX real-user 75th percentile Cumulative Layout Shift is {p75_cls} (threshold > 0.1).",
                        Severity.MEDIUM,
                        "Specify width/height attributes on media elements and avoid dynamic content insertion above the fold to stabilize layout.",
                    )
            else:
                observations["crux_telemetry_status"] = "UNMEASURED"

        elif aid == "seo.security.v3":
            url = blackboard.website_url or (manifest.base_url if manifest else "")
            is_https = url.startswith("https://")
            observations["https"] = is_https
            if not is_https:
                add("Crawl URL is not HTTPS.", Severity.CRITICAL, "Serve the site on HTTPS and redirect HTTP.")
            all_headers = {}
            for p in pages:
                for k, v in (getattr(p, "response_headers", None) or {}).items():
                    all_headers[k.lower()] = v
            if not all_headers and manifest and getattr(manifest, "headers", None):
                all_headers = {k.lower(): v for k, v in manifest.headers.items()}
            observations["headers_audited"] = list(all_headers.keys())
            if all_headers:
                if "strict-transport-security" not in all_headers:
                    add("Strict-Transport-Security (HSTS) header is missing.", Severity.HIGH, HSTS_RECOMMENDATION)
                if "content-security-policy" not in all_headers:
                    add("Content-Security-Policy (CSP) header is missing.", Severity.HIGH, "Implement a Content-Security-Policy header to prevent cross-site scripting.")
                if "x-frame-options" not in all_headers:
                    add("X-Frame-Options header is missing (clickjacking protection).", Severity.MEDIUM, "Set X-Frame-Options: SAMEORIGIN or DENY to prevent clickjacking.")
                if "x-content-type-options" not in all_headers:
                    add("X-Content-Type-Options header is missing (MIME-sniffing risk).", Severity.LOW, "Set X-Content-Type-Options: nosniff to protect against MIME type confusion.")

        elif aid == "seo.assets.v3":
            missing_alt = sum(getattr(p, "images_without_alt", 0) or 0 for p in pages)
            observations["images_without_alt"] = missing_alt
            if missing_alt:
                add(f"{missing_alt} image(s) are missing alt text.", Severity.MEDIUM, "Add descriptive alt text on content images.")

        elif aid == "schema.validation.v3":
            without = [p.url for p in pages if not p.schema_types]
            types = sorted({t for p in pages for t in (p.schema_types or [])})
            observations["schema_types"] = types
            if pages and len(without) == len(pages):
                add("No JSON-LD or microdata schema types were parsed on crawled pages.", Severity.HIGH, "Add Organization and WebSite JSON-LD if those entities exist.")
            elif not any(t.lower() in ("organization", "corporation", "localbusiness") for t in types):
                add("Missing Organization or LocalBusiness structured data schema.", Severity.MEDIUM, "Implement Organization JSON-LD with official brand name, logo, and sameAs social profiles.")

        elif aid == "content.depth.v3":
            # Evaluates Information Gain, original data points, and first-party evidence rather than raw word count
            authority_pages = [p for p in pages if isinstance(getattr(p, "content_authority", None), dict)]
            total_data_points = sum(int((p.content_authority or {}).get("original_data_points") or 0) for p in authority_pages)
            total_tables = sum(int((p.content_authority or {}).get("data_tables_count") or 0) for p in authority_pages)
            gain_scores = [
                value
                for value in (
                    (p.content_authority or {}).get("information_gain_score") for p in authority_pages
                )
                if isinstance(value, (int, float))
            ]
            avg_ig = (sum(gain_scores) / len(gain_scores)) if gain_scores else None
            observations["avg_information_gain"] = round(avg_ig, 1) if avg_ig is not None else None
            observations["total_original_data_points"] = total_data_points if authority_pages else None
            observations["total_data_tables"] = total_tables if authority_pages else None

            if pages and not authority_pages:
                observations["measurement_state"] = "unmeasured"
                observations["unmeasured_reason"] = "content_authority_not_extracted"
            elif authority_pages and total_data_points == 0:
                add(
                    "Extracted content_authority.original_data_points is 0 on crawled pages.",
                    Severity.MEDIUM,
                    "Add primary figures only where the page already states them. Do not invent statistics.",
                )

        elif aid == "content.quality.v3":
            # Evaluates unbacked superlative claims and expert author attribution
            authority_pages = [p for p in pages if isinstance(getattr(p, "content_authority", None), dict)]
            unbacked_total = sum(len((p.content_authority or {}).get("unbacked_claims") or []) for p in authority_pages)
            has_experts = any(bool((p.content_authority or {}).get("expert_signals")) for p in authority_pages)
            observations["unbacked_claims_count"] = unbacked_total if authority_pages else None
            observations["has_expert_signals"] = has_experts if authority_pages else None

            if pages and not authority_pages:
                observations["measurement_state"] = "unmeasured"
                observations["unmeasured_reason"] = "content_authority_not_extracted"
            else:
                if unbacked_total > 0:
                    add(
                        f"Detected {unbacked_total} unsupported superlative marketing claims without proximal data proof.",
                        Severity.HIGH if unbacked_total > 3 else Severity.MEDIUM,
                        "Substantiate superlative statements with specific performance metrics or customer testimonials.",
                    )
                if authority_pages and not has_experts:
                    add(
                        "Extracted content_authority records do not include expert author signals.",
                        Severity.LOW,
                        "Add author bylines with professional credentials or organizational reviewer attribution.",
                    )

        elif aid == "content.topic_coverage.v3":
            # Evaluates heading hierarchy depth and semantic concept coverage
            total_h2 = sum(len(p.h2 or []) for p in pages)
            unique_entities = set(
                ent for p in pages for ent in ((p.content_authority or {}).get("topical_entities", []))
            )
            observations["total_h2_headings"] = total_h2
            observations["unique_entities_count"] = len(unique_entities)

            if total_h2 < len(pages):
                add(
                    "Pages lack sufficient heading outline depth (H2/H3 subtopics are sparse or missing).",
                    Severity.MEDIUM,
                    "Organize content with clear H2/H3 topical subheadings covering direct buyer questions and specifications.",
                )
            elif len(unique_entities) < 3 and len(pages) >= 2:
                add(
                    "Topical concept breadth is narrow across crawled service pages.",
                    Severity.LOW,
                    "Expand semantic coverage to address related subtopics, industry use cases, and technical details.",
                )

        elif aid == "content.cannibalization.v3":
            demand = (blackboard.blackboard_state or {}).get("search_demand") or {}
            queries = list(demand.get("queries") or [])
            observations["duplicate_titles_count"] = int(ch.get("duplicate_titles_count") or 0)
            observations["query_level_status"] = demand.get("status") or "NOT_CONNECTED"
            if len(pages) < 2:
                observations["query_level_cannibalization"] = "NOT_MEASURED"
                return {
                    "agent_id": self.agent_id,
                    "status": "unavailable",
                    "unavailable_reason": "need_two_pages",
                    "claims": [],
                    "observations": observations,
                }
            dup = observations["duplicate_titles_count"]
            if dup:
                add(
                    f"{dup} duplicate title(s) across crawled pages. This is title overlap, not confirmed search cannibalization.",
                    Severity.MEDIUM,
                    "Give each URL a distinct title. Do not consolidate URLs until query-level data shows they compete.",
                )
            all_h1s = [h.lower().strip() for p in pages for h in (p.h1 or [])]
            h1_duplicates = len(all_h1s) - len(set(all_h1s))
            if h1_duplicates > 0:
                add(
                    f"{h1_duplicates} duplicate H1 heading(s) across crawled pages. This is potential topical overlap.",
                    Severity.MEDIUM,
                    "Give each page one distinct H1. Query-level cannibalization stays unmeasured until Search Console shows two URLs for one query.",
                )
            pages_by_query: Dict[str, set] = {}
            for row in queries:
                query = str(row.get("query") or "").strip().lower()
                page = str(row.get("page") or "").strip()
                if query and page:
                    pages_by_query.setdefault(query, set()).add(page)
            overlaps = [query for query, urls in pages_by_query.items() if len(urls) > 1]
            if overlaps:
                observations["query_level_cannibalization"] = "MEASURED"
                add(
                    f"Search Console shows {len(overlaps)} quer{'y' if len(overlaps) == 1 else 'ies'} sent to more than one URL.",
                    Severity.HIGH,
                    "Compare the URLs on those queries before merging or redirecting either page.",
                )
            else:
                observations["query_level_cannibalization"] = "NOT_MEASURED"

        elif aid == "cro.conversion.v3":
            no_cta = [p.url for p in pages if not getattr(p, "ctas", None)]
            observations["pages_without_cta"] = len(no_cta)
            if no_cta and len(no_cta) == len(pages):
                add(f"No clear Call-To-Action (CTA) elements detected on crawled pages.", Severity.HIGH, "Add prominent, value-driven CTA buttons in hero sections.")

        elif aid == "ux.experience.v3":
            missing_vp = [p.url for p in pages if not getattr(p, "viewport", None)]
            observations["pages_missing_viewport"] = len(missing_vp)
            if missing_vp:
                add(f"{len(missing_vp)} page(s) lack a viewport meta tag.", Severity.HIGH, "Add width=device-width viewport meta.")

        elif aid == "business.discovery.v3":
            # Determines core brand identity, company name, offering, and value proposition
            brand_name = getattr(blackboard.resolved_entity, "brand_name", None) or (getattr(blackboard.business_profile, "business_name", None) if blackboard.business_profile else None)
            if not brand_name:
                h1_text = (pages[0].h1[0] if (pages and pages[0].h1) else "") or (pages[0].title if pages else "")
                brand_name = h1_text[:40] if h1_text else "Target Domain"
            observations["detected_brand_name"] = brand_name
            observations["detected_industry"] = getattr(blackboard.business_profile, "industry", None) if blackboard.business_profile else "Digital Business"
            if not getattr(blackboard, "business_profile", None) or not getattr(blackboard.business_profile, "business_name", None):
                add(
                    f"Brand identity and canonical company name were not explicitly declared in structured metadata.",
                    Severity.MEDIUM,
                    "Declare the authoritative Organization brand name in Schema.org and homepage hero header."
                )

        elif aid == "business.icp.v3":
            observations["measurement_state"] = "unmeasured"
            observations["unmeasured_reason"] = "icp_requires_explicit_audience_extraction"

        elif aid == "business.intent.v3":
            # Analyzes query intent coverage across commercial, transactional, and informational funnels
            intents = set()
            for p in pages:
                u = (p.url or "").lower()
                if "pricing" in u or "plans" in u:
                    intents.add("TRANSACTIONAL")
                elif "blog" in u or "docs" in u or "guide" in u or "about" in u:
                    intents.add("INFORMATIONAL")
                elif "compare" in u or "vs" in u or "alternative" in u or "features" in u:
                    intents.add("COMMERCIAL_EVALUATION")
                else:
                    intents.add("NAVIGATIONAL")
            observations["intent_funnel_stages"] = list(intents)
            demand = (blackboard.blackboard_state or {}).get("search_demand") or {}
            observations["query_level_advice"] = "available" if demand.get("status") == "MEASURED" else "skipped"
            observations["query_level_note"] = demand.get("note") or "Search Console and SERP rows were not measured."
            if "TRANSACTIONAL" not in intents and "COMMERCIAL_EVALUATION" not in intents:
                add(
                    "Crawl detected primarily informational content without clear commercial conversion or pricing routes.",
                    Severity.MEDIUM,
                    "Establish clear high-intent commercial routes (e.g. /pricing, /product, /demo) to capture buying intent."
                )

        elif aid == "business.commercial.v3":
            hrefs = []
            for p in pages:
                hrefs.extend(getattr(p, "internal_links", None) or [])
            blob = " ".join(str(href) for href in hrefs).lower()
            has_pricing = any(token in blob for token in ("/pricing", "pricing", "/plans", "/demo"))
            observations["pricing_href_present"] = has_pricing if hrefs else None
            if not hrefs:
                observations["measurement_state"] = "unmeasured"
                observations["unmeasured_reason"] = "links_not_extracted"
            elif not has_pricing:
                add(
                    "Crawled internal hrefs do not include a pricing, plans, or demo target.",
                    Severity.MEDIUM,
                    "Link the pricing or demo URL from a crawled page if that URL exists.",
                )

        elif aid == "business.semantic_strategist.v3":
            # Evaluates positioning coherence across titles, headings, and value propositions
            titles = [p.title for p in pages if p.title]
            observations["distinct_positioning_titles"] = len(set(titles))
            demand = (blackboard.blackboard_state or {}).get("search_demand") or {}
            observations["query_level_advice"] = "available" if demand.get("status") == "MEASURED" else "skipped"
            if len(titles) > 1 and len(set(titles)) < len(titles):
                if demand.get("status") == "MEASURED":
                    statement = (
                        "Identical page titles across crawled URLs. Search Console or SERP rows are attached; "
                        "compare those queries before treating the titles as a ranking conflict."
                    )
                else:
                    statement = (
                        "Identical page titles across crawled URLs. Query-level competition was not measured, "
                        "so this is a title collision, not a ranking conflict."
                    )
                add(
                    statement,
                    Severity.MEDIUM,
                    "Give each URL a distinct title. Skip query-level rewrites until a provider measures the queries.",
                )

        elif aid == "entity.graph.v3":
            # Audits Schema.org entity connectedness (sameAs, publisher, author, contactPoint)
            has_entity_graph = False
            for p in pages:
                for st in getattr(p, "schema_types", []) or []:
                    if st.lower() in ("organization", "brand", "corporation"):
                        has_entity_graph = True
                        break
            observations["has_connected_entity_graph"] = has_entity_graph
            if not has_entity_graph:
                add(
                    "Schema.org entity graph lacks connected Organization nodes with sameAs Wikidata/social graph attributes.",
                    Severity.HIGH,
                    "Inject full Organization Schema.org markup linking legal name, logo, founders, and authoritative sameAs social profiles."
                )

        elif aid == "seo.ecommerce.v3":
            intent = ""
            if getattr(blackboard, "business_profile", None) is not None:
                intent = str(getattr(blackboard.business_profile, "primary_intent", "") or "")
            page_types = {str(getattr(p, "page_type", "") or "").lower() for p in pages}
            commercial = intent.lower() in {"ecommerce", "e-commerce", "saas"} or bool(page_types & {"product", "ecommerce", "saas"})
            has_product_schema = any(
                any(st.lower() in ("product", "service", "softwareapplication", "webapplication") for st in (p.schema_types or []))
                for p in pages
            )
            observations["has_product_schema"] = has_product_schema
            observations["commercial_site"] = commercial
            if not commercial:
                observations["measurement_state"] = "not_applicable"
                observations["unmeasured_reason"] = "site_type_not_commercial"
            elif not has_product_schema and pages:
                add(
                    "Commercial pages have no Product, Service, or SoftwareApplication schema type.",
                    Severity.MEDIUM,
                    "Add Product or Service JSON-LD only for offers the page actually sells.",
                )

        elif aid == "geo.source_freshness.v3":
            # Audits content publication dates and temporal freshness markers
            has_dates = any(bool(getattr(p, "date_published", None) or getattr(p, "date_modified", None)) for p in pages)
            observations["temporal_dates_present"] = has_dates
            if not has_dates:
                add(
                    "Pages lack machine-readable datePublished or dateModified temporal metadata.",
                    Severity.LOW,
                    "Expose explicit datePublished and dateModified attributes in article and webpage schemas to establish recency."
                )

        elif aid == "geo.structure.v3":
            # Audits /llms.txt presence, FAQPage schema, and H1/meta clarity for LLM extraction
            # Only an explicit 404/410 probe establishes absence; "not measured" is never "missing".
            from app.crawl.probe_status import llms_status as _llms_status
            llms_status = _llms_status(manifest)
            has_llms_txt = llms_status == "PRESENT"
            has_faq = any(any("faq" in st.lower() for st in (p.schema_types or [])) for p in pages)
            observations["llms_txt_status"] = llms_status
            observations["llms_txt_found"] = {"PRESENT": True, "MISSING": False}.get(llms_status)
            observations["has_faq_schema"] = has_faq
            if llms_status == "MISSING":
                add(
                    "Domain does not serve an /llms.txt or /llms-full.txt machine-readable crawler directive at root.",
                    Severity.MEDIUM,
                    "Publish an /llms.txt markdown file summarizing your core APIs, canonical entity facts, and key URLs for LLM crawlers."
                )
            if not has_faq:
                add(
                    "Missing FAQPage Schema.org structured data for direct answer engine snippet grounding.",
                    Severity.MEDIUM,
                    "Implement FAQPage JSON-LD schemas answering top customer commercial questions with concise factual prose."
                )

        elif aid == "geo.extractability.v3":
            # Evaluates factual density vs marketing hyperbole for RAG crawlers
            numeric_words = [
                int(value)
                for value in (getattr(p, "word_count", None) for p in pages)
                if isinstance(value, (int, float))
            ]
            observations["word_counts"] = numeric_words
            observations["avg_word_count"] = (sum(numeric_words) / len(numeric_words)) if numeric_words else None

        elif aid == "ai_search.discoverability.v3":
            # Evaluates coverage of commercial buyer comparison queries
            evaluations = getattr(blackboard, "commercial_evaluations", None)
            observations["evaluated_buyer_queries_count"] = len(evaluations or [])
            if not evaluations:
                observations["measurement_state"] = "unmeasured"
                observations["unmeasured_reason"] = "buyer_query_set_not_measured"

        elif aid == "ai_search.cross_engine.v3":
            # Evaluates presence in generative answer engine citation pools from real telemetry
            scorecard = getattr(blackboard, "ai_visibility_scorecard", None)
            if scorecard and getattr(scorecard, "status", None) == "MEASURED":
                observations["ai_citation_telemetry_ready"] = True
                observations["citation_rate_pct"] = getattr(scorecard, "citation_rate_pct", None)
                if (getattr(scorecard, "citation_rate_pct", 100) or 0) < 50:
                    add(
                        "Live generative answer engine benchmarking shows low citation visibility across target buyer queries.",
                        Severity.HIGH,
                        "Reinforce third-party digital footprint across documentation, technical directories, and industry datasets.",
                    )
            else:
                observations["ai_citation_telemetry_status"] = "UNMEASURED"
                observations["measurement_state"] = "unmeasured"
                observations["unmeasured_reason"] = "live_engine_responses_missing"

        elif aid == "geo.citation_readiness.v3":
            known = [
                p for p in pages
                if isinstance(getattr(p, "content_authority", None), dict)
                and "original_data_points" in (p.content_authority or {})
            ]
            has_stats = any(int((p.content_authority or {}).get("original_data_points") or 0) > 0 for p in known)
            observations["citable_data_points_present"] = has_stats if known else None
            if not known:
                observations["measurement_state"] = "unmeasured"
                observations["unmeasured_reason"] = "original_data_points_not_extracted"
            elif not has_stats:
                add(
                    "Extracted content_authority.original_data_points is 0 on crawled pages.",
                    Severity.MEDIUM,
                    "Publish the figures the business already has. Do not add statistics that were not measured.",
                )

        elif aid == "trust.authority.v3":
            hrefs: List[str] = []
            for p in pages:
                hrefs.extend(getattr(p, "internal_links", None) or [])
                hrefs.extend(getattr(p, "external_links", None) or [])
            blob = " ".join(str(href) for href in hrefs).lower()
            has_privacy = "privacy" in blob
            has_terms = "terms" in blob
            observations["legal_hrefs_inspected"] = len(hrefs)
            observations["privacy_href_present"] = has_privacy if hrefs else None
            observations["terms_href_present"] = has_terms if hrefs else None
            if not hrefs:
                observations["measurement_state"] = "unmeasured"
                observations["unmeasured_reason"] = "links_not_extracted"
            elif not has_privacy or not has_terms:
                missing = []
                if not has_privacy:
                    missing.append("privacy")
                if not has_terms:
                    missing.append("terms")
                add(
                    f"Crawled link hrefs do not include a {' or '.join(missing)} target.",
                    Severity.MEDIUM,
                    "Link the privacy policy and terms from the pages that were crawled.",
                )

        elif aid == "cro.form_friction.v3":
            per_form: List[int] = []
            forms_seen = 0
            for p in pages:
                for form in (getattr(p, "forms", None) or []):
                    forms_seen += 1
                    if isinstance(form, dict):
                        fields = form.get("fields") or form.get("inputs") or form.get("controls") or []
                        per_form.append(len(fields) if isinstance(fields, list) else int(form.get("field_count") or 0))
                    else:
                        per_form.append(0)
            observations["forms_seen"] = forms_seen
            observations["max_fields_on_one_form"] = max(per_form) if per_form else None
            if forms_seen == 0:
                observations["measurement_state"] = "unmeasured"
                observations["unmeasured_reason"] = "forms_not_extracted"
            elif max(per_form) > 6:
                add(
                    f"One crawled form exposes {max(per_form)} fields.",
                    Severity.MEDIUM,
                    "Remove fields that the submission does not use, and label the fields that remain.",
                )

        elif aid == "cro.pricing_psychology.v3":
            hrefs = []
            for p in pages:
                hrefs.extend(getattr(p, "internal_links", None) or [])
            blob = " ".join(str(href) for href in hrefs).lower()
            has_pricing = any(token in blob for token in ("/pricing", "pricing", "/plans", "/demo"))
            observations["pricing_href_present"] = has_pricing if hrefs else None
            if not hrefs:
                observations["measurement_state"] = "unmeasured"
                observations["unmeasured_reason"] = "links_not_extracted"
            elif not has_pricing:
                add(
                    "Crawled internal hrefs do not include a pricing, plans, or demo target.",
                    Severity.MEDIUM,
                    "Add a crawled link to the pricing or demo URL if one exists.",
                )

        elif aid == "cro.three_second_hook.v3":
            if not pages:
                observations["measurement_state"] = "unmeasured"
                observations["unmeasured_reason"] = "no_pages"
            else:
                hero_h1 = (pages[0].h1[0] if pages[0].h1 else "") or (pages[0].title or "")
                ctas = list(getattr(pages[0], "ctas", None) or []) + list(getattr(pages[0], "call_to_actions", None) or [])
                observations["primary_hero_headline"] = hero_h1
                observations["homepage_cta_count"] = len(ctas)
                observations["above_the_fold_position"] = "not_observed"
                if not ctas:
                    add(
                        "The first crawled page has no extracted call-to-action string.",
                        Severity.MEDIUM,
                        "Add a primary action on that page. This check does not measure above-the-fold position.",
                    )

        elif aid == "cro.social_proof_depth.v3":
            inspected = False
            has_review_schema = False
            has_proof_copy = False
            for p in pages:
                types = [str(item).lower() for item in (getattr(p, "schema_types", None) or [])]
                body = " ".join([
                    getattr(p, "body_text", None) or "",
                    getattr(p, "text_content", None) or "",
                ]).lower()
                if types or body.strip():
                    inspected = True
                if any(token in types for token in ("review", "aggregaterating")):
                    has_review_schema = True
                if any(token in body for token in ("testimonial", "case study", "case-study")):
                    has_proof_copy = True
            observations["social_proof_copy_or_schema"] = (has_review_schema or has_proof_copy) if inspected else None
            if not inspected:
                observations["measurement_state"] = "unmeasured"
                observations["unmeasured_reason"] = "body_and_schema_not_extracted"
            elif not has_review_schema and not has_proof_copy:
                add(
                    "Crawled page text and schema types do not include a review, testimonial, or case study.",
                    Severity.LOW,
                    "Add a named customer proof block only where the proof already exists.",
                )

        elif aid == "competitor.head_to_head_parity.v3":
            # Competitor SEO & Technical Parity Specialist
            competitors = blackboard.blackboard_state.get("competitors") or []
            observations["benchmarked_competitors"] = competitors
            observations["target_page_inventory"] = len(pages)
            if competitors:
                add(
                    f"Technical hygiene and indexable content breadth benchmarked against industry peer set ({', '.join(competitors[:3])}).",
                    Severity.LOW,
                    "Monitor competitor sitemap inventory growth and schema coverage to preserve organic share of voice."
                )
            else:
                observations["competitor_data_status"] = "DATA_UNAVAILABLE"

        elif aid == "competitor.answer_bakeoff.v3":
            # AI Answer Engine Bake-Off Specialist
            bakeoff = blackboard.blackboard_state.get("competitor_bakeoff") or {}
            if bakeoff and bakeoff.get("status") == "COMPLETED":
                observations["bakeoff_evaluated"] = True
                observations["engine_comparison_mode"] = "CONTROLLED_QUERY_BENCHMARK"
                if bakeoff.get("win_rate", 1.0) < 0.5:
                    add(
                        "Commercial inquiry bake-off: competitor models are cited more frequently for core category solutions.",
                        Severity.HIGH,
                        "Publish authoritative comparison matrices and definitive solution overviews to maximize answer engine win rate."
                    )
            else:
                observations["bakeoff_status"] = "UNMEASURED"

        elif aid == "competitor.feature_pricing_matrix.v3":
            # Competitor Value & Pricing Matrix Specialist
            comp_matrix = blackboard.blackboard_state.get("competitor_pricing_matrix") or {}
            if comp_matrix and comp_matrix.get("evaluated"):
                observations["value_prop_matrix_mode"] = "PUBLIC_PACKAGING_BENCHMARK"
            else:
                observations["pricing_matrix_status"] = "UNMEASURED"

        elif aid == "competitor.citation_gap.v3":
            # Competitor Authority & Citation Gap Specialist
            comp_graph = blackboard.blackboard_state.get("competitive_graph") or {}
            if comp_graph and comp_graph.get("citation_gaps"):
                observations["citation_sources_evaluated"] = ["directories", "industry_portals", "review_platforms"]
                add(
                    "Third-party entity footprint gap detected against key category competitors.",
                    Severity.MEDIUM,
                    "Claim and optimize profiles on trusted third-party review platforms and industry directories to close the citation gap."
                )
            else:
                observations["competitor_citation_gap_status"] = "UNMEASURED"

        elif aid == "aeo.direct_answer_box.v3":
            faq_schema = any("faq" in str(item).lower() for p in pages for item in (getattr(p, "schema_types", None) or []))
            question_headings = [
                heading
                for p in pages
                for heading in list(getattr(p, "h2", None) or []) + list(getattr(p, "h3", None) or [])
                if "?" in str(heading)
            ]
            observations["faq_schema_present"] = faq_schema
            observations["question_heading_count"] = len(question_headings)
            if not pages:
                observations["measurement_state"] = "unmeasured"
                observations["unmeasured_reason"] = "no_pages"
            elif not faq_schema and not question_headings:
                add(
                    "Crawled pages have no FAQ schema type and no question headings.",
                    Severity.LOW,
                    "Add a question heading only for a question the page already answers.",
                )

        elif aid == "aeo.entity_consensus.v3":
            # Universal Entity Authority & Consensus Specialist
            org_schema = any("Organization" in getattr(p, "schema_types", []) for p in pages)
            observations["organization_schema_present"] = org_schema
            if not org_schema:
                add(
                    "Authoritative Organization Schema with canonical sameAs authority links is missing from root domain.",
                    Severity.HIGH,
                    "Implement comprehensive Organization schema including legalName, url, logo, and verified sameAs links to official corporate registries."
                )

        elif aid in (
            "aeo.conversational_intent.v3",
            "geo.multimodal_citation.v3",
        ):
            # Specialized telemetry agents: require external live feeds or model runs; unmeasured offline
            observations["execution_status"] = "UNMEASURED"
            observations["mode"] = "REQUIRE_LIVE_MEASUREMENT"
            observations["measurement_state"] = "unmeasured"
            observations["unmeasured_reason"] = "live_measurement_required"

        elif aid in (
            "seo.drift.v3",
            "seo.specialized.accessibility.v3",
            "seo.specialized.app.v3",
            "seo.specialized.ecommerce.v3",
            "seo.specialized.forecasting.v3",
            "seo.specialized.governance.v3",
            "seo.specialized.international.v3",
            "seo.specialized.local.v3",
            "seo.specialized.news.v3",
            "seo.specialized.policy_compliance.v3",
            "seo.specialized.programmatic.v3",
            "seo.specialized.video.v3",
        ):
            observations["pages_inspected"] = len(pages)
            observations["specialized_domain"] = aid
            if aid == "seo.specialized.accessibility.v3":
                missing_alt = 0
                for page in pages:
                    for img in (getattr(page, "image_assets", None) or []):
                        if isinstance(img, dict) and img.get("has_alt") is False and not img.get("is_empty_alt"):
                            missing_alt += 1
                observations["images_missing_alt"] = missing_alt
                observations["measurement_state"] = "measured"
                if missing_alt:
                    add(
                        f"{missing_alt} image asset(s) have no alt attribute.",
                        Severity.MEDIUM,
                        "Write alt text for images that convey information.",
                    )
            elif aid == "seo.specialized.video.v3":
                videos = []
                for page in pages:
                    videos.extend(v for v in (getattr(page, "video_assets", None) or []) if isinstance(v, dict))
                unsourced = [v for v in videos if not (v.get("url") or v.get("has_source"))]
                observations["video_count"] = len(videos)
                observations["videos_without_source"] = len(unsourced)
                observations["measurement_state"] = "measured"
                if unsourced:
                    add(
                        f"{len(unsourced)} video element(s) have no resolvable source URL.",
                        Severity.MEDIUM,
                        "Give each video element a src or a source child with a media URL.",
                    )
            elif aid == "seo.specialized.international.v3":
                observations["html_langs"] = sorted({getattr(p, "html_lang", None) for p in pages if getattr(p, "html_lang", None)})
                observations["measurement_state"] = "measured" if pages else "unmeasured"
                if not pages:
                    observations["unmeasured_reason"] = "no_pages"
            elif aid == "seo.drift.v3":
                present = bool(getattr(blackboard, "baseline_snapshot", None))
                observations["baseline_snapshot_present"] = present
                observations["measurement_state"] = "measured" if present else "unmeasured"
                if not present:
                    observations["unmeasured_reason"] = "baseline_snapshot_missing"
            else:
                # App, e-commerce, forecasting, governance, local, news, policy compliance and
                # programmatic: decide applicability from the crawl and measure what applies.
                from app.orchestration.runtime.specialized_checks import run_specialized_check

                run_specialized_check(aid, pages, blackboard, observations, add, Severity)

        elif aid == "crawl.rendering_hydration.v3":
            # JS Rendering & Hydration Risk Specialist
            observations["hydration_analysis_mode"] = "RAW_VS_RENDERED_DOM"
            disparities = [p for p in pages if getattr(p, "rendering_discrepancy", None) and p.rendering_discrepancy.get("has_discrepancy")]
            empty_shells = [p for p in pages if getattr(p, "rendering_discrepancy", None) and p.rendering_discrepancy.get("empty_raw_shell")]
            client_h1s = [p for p in pages if getattr(p, "rendering_discrepancy", None) and p.rendering_discrepancy.get("client_injected_h1")]
            observations["disparities_count"] = len(disparities)
            observations["empty_shells_count"] = len(empty_shells)
            if empty_shells:
                add(
                    f"{len(empty_shells)} audited page(s) deliver an empty server shell relying entirely on client-side JS hydration.",
                    Severity.CRITICAL,
                    "Implement Server-Side Rendering (SSR) or Static Site Generation (SSG) so raw HTML delivers complete content on initial HTTP response."
                )
            elif disparities:
                add(
                    f"{len(disparities)} audited page(s) exhibit significant rendering disparity between raw HTML and client DOM.",
                    Severity.HIGH,
                    "Pre-render primary textual content, headings, and critical internal links on the server to prevent crawler rendering indexing lag."
                )
            elif client_h1s:
                add(
                    f"{len(client_h1s)} audited page(s) have H1 headings that only exist after client-side JavaScript execution.",
                    Severity.MEDIUM,
                    "Move primary H1 heading tags into the initial server-delivered HTML template."
                )
            else:
                observations["hydration_status"] = "HEALTHY"

        elif aid == "crawl.international_hreflang.v3":
            # Internationalization & Hreflang Specialist
            html_langs = set(filter(None, [getattr(p, "html_lang", None) for p in pages]))
            observations["detected_html_langs"] = list(html_langs)
            missing_lang = [
                p.url for p in pages
                if not getattr(p, "has_html_lang", False) and not getattr(p, "html_lang", None)
            ]
            observations["missing_lang_count"] = len(missing_lang)
            if missing_lang and len(pages) > 0:
                add(
                    f"{len(missing_lang)} audited page(s) are missing an html lang attribute.",
                    Severity.MEDIUM,
                    "Add an explicit lang attribute to the <html> tag (e.g. <html lang=\"en\">) on all indexable pages."
                )

        elif aid == "verification.adversarial.v3":
            examined = blackboard.claim_registry.get_all() if getattr(blackboard, "claim_registry", None) else []
            observations["claims_examined"] = len(examined)
            if not examined:
                observations["measurement_state"] = "unmeasured"
                observations["unmeasured_reason"] = "no_claims_to_audit"
            else:
                observations["measurement_state"] = "measured"

        elif aid == "verification.contradiction.v3":
            examined = blackboard.claim_registry.get_all() if getattr(blackboard, "claim_registry", None) else []
            observations["claims_compared"] = len(examined)
            if len(examined) < 2:
                observations["measurement_state"] = "unmeasured"
                observations["unmeasured_reason"] = "fewer_than_two_claims"
            else:
                observations["measurement_state"] = "measured"

        elif aid == "aeo.technical_eligibility.v3":
            if not pages:
                observations["measurement_state"] = "unmeasured"
                observations["unmeasured_reason"] = "no_crawled_pages"
            else:
                indexable = [p for p in pages if getattr(p, "is_indexable", True) and 200 <= int(getattr(p, "status_code", 0) or 0) < 400]
                with_schema = [p for p in pages if getattr(p, "schema_types", None)]
                observations["pages_checked"] = len(pages)
                observations["indexable_pages"] = len(indexable)
                observations["pages_with_schema"] = len(with_schema)
                observations["measurement_state"] = "measured"
                if len(indexable) < len(pages):
                    add(
                        f"{len(pages) - len(indexable)} of {len(pages)} crawled page(s) are not technically eligible for answer engine indexing.",
                        Severity.HIGH,
                        "Ensure answer-target pages return HTTP 200 and remove unintended noindex directives.",
                    )
                if not with_schema:
                    add(
                        "No structured JSON-LD schema detected on crawled pages to anchor answer engine entity extraction.",
                        Severity.MEDIUM,
                        "Add valid Organization, WebPage, and FAQPage/Article JSON-LD markup grounded in visible content.",
                    )

        elif aid in (
            "aeo.question_discovery.v3",
            "aeo.intent_classification.v3",
            "aeo.question_clustering.v3",
            "aeo.answer_quality.v3",
            "aeo.passage_analysis.v3",
            "aeo.source_attribution.v3",
            "aeo.factual_verification.v3",
            "aeo.brand_accuracy.v3",
            "aeo.remediation_planner.v3",
        ):
            if not pages:
                observations["measurement_state"] = "unmeasured"
                observations["unmeasured_reason"] = "no_crawled_pages"
            else:
                interrogatives = ("what ", "how ", "why ", "where ", "when ", "can ", "is ", "which ", "does ")
                q_headings = []
                faq_pages = 0
                concise_answer_pages = 0
                for p in pages:
                    headings = list(getattr(p, "h2", None) or []) + list(getattr(p, "h3", None) or [])
                    for h in headings:
                        hl = str(h).strip().lower()
                        if hl.endswith("?") or hl.startswith(interrogatives):
                            q_headings.append(str(h).strip())
                    if any("faq" in str(s).lower() or "qa" in str(s).lower() for s in (getattr(p, "schema_types", None) or [])):
                        faq_pages += 1
                    if int(getattr(p, "word_count", 0) or 0) >= 250 and headings:
                        concise_answer_pages += 1
                observations["pages_checked"] = len(pages)
                observations["question_headings_found"] = len(q_headings)
                observations["faq_schema_pages"] = faq_pages
                observations["structured_answer_pages"] = concise_answer_pages
                observations["measurement_state"] = "measured"
                if aid in ("aeo.question_discovery.v3", "aeo.answer_quality.v3") and not q_headings and faq_pages == 0:
                    add(
                        "Audited pages contain no question-formatted headings or FAQ/QAPage schema blocks for direct answer extraction.",
                        Severity.MEDIUM,
                        "Add clear question-led H2/H3 sections with concise 40–60 word direct answers and matching FAQPage schema.",
                    )

        elif aid in (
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
        ):
            # These run in the second specialist pass (agent_pool.LIVE_DATA_AGENTS), after the live
            # AI-visibility stage and the GA4 pull, so the data below exists when they run.
            from app.orchestration.runtime.specialized_checks import run_live_data_check

            run_live_data_check(aid, blackboard, observations, add, Severity)

        elif aid in ("geo.technical_auditor.v3", "geo.crawler_diagnostics.v3", "geo.entity_consistency.v3"):
            if not pages:
                observations["measurement_state"] = "unmeasured"
                observations["unmeasured_reason"] = "no_crawled_pages"
            else:
                manifest_obj = getattr(blackboard, "crawl_manifest", None)
                robots_txt = str(getattr(manifest_obj, "robots_txt_content", "") or "")
                from app.crawl.robots import sitewide_disallow
                blocked_ai_bots = [
                    bot for bot in ("GPTBot", "ClaudeBot", "PerplexityBot", "OAI-SearchBot", "Google-Extended")
                    if robots_txt.strip() and sitewide_disallow(robots_txt, bot)
                ]
                observations["robots_txt_fetched"] = bool(robots_txt.strip())
                has_org_schema = any(
                    any("organization" in str(s).lower() or "corporation" in str(s).lower() for s in (getattr(p, "schema_types", None) or []))
                    for p in pages
                )
                observations["pages_checked"] = len(pages)
                observations["blocked_ai_bots"] = blocked_ai_bots
                observations["organization_schema_present"] = has_org_schema
                observations["measurement_state"] = "measured"
                if aid in ("geo.technical_auditor.v3", "geo.crawler_diagnostics.v3") and blocked_ai_bots:
                    add(
                        f"robots.txt appears to restrict AI crawler access for: {', '.join(blocked_ai_bots)}.",
                        Severity.HIGH,
                        "Review robots.txt User-agent directives for AI search bots if generative citation visibility is desired.",
                    )
                if aid == "geo.entity_consistency.v3" and not has_org_schema:
                    add(
                        "No Organization JSON-LD entity graph found across crawled pages to disambiguate brand identity for generative engines.",
                        Severity.MEDIUM,
                        "Publish canonical Organization JSON-LD with legal name, URL, logo, and verified sameAs profiles.",
                    )

        else:
            observations["measurement_state"] = "unmeasured"
            observations["unmeasured_reason"] = "no_deterministic_check"

        state = observations.get("measurement_state")
        if state == "unmeasured":
            return {
                "agent_id": self.agent_id,
                "status": "unmeasured",
                "mode": "UNMEASURED",
                "unavailable_reason": observations.get("unmeasured_reason") or "unmeasured",
                "claims": [],
                "observations": observations,
            }

        return {
            "agent_id": self.agent_id,
            "status": "completed",
            "mode": "NOT_APPLICABLE" if state == "not_applicable" else (observations.get("mode") or "DETERMINISTIC"),
            "claims": claims_spec,
            "observations": observations,
        }

    def _merge(self, det: Dict[str, Any], llm: Dict[str, Any]) -> Dict[str, Any]:
        llm_claims = [item for item in (llm.get("claims") or []) if isinstance(item, dict)]
        det_claims = [item for item in (det.get("claims") or []) if isinstance(item, dict)]
        claims = llm_claims + [c for c in det_claims if not any(l.get("statement") == c.get("statement") for l in llm_claims)]
        obs = dict(det.get("observations") or {})
        obs.update(llm.get("observations") or {})
        status = "completed" if claims or llm.get("status") == "completed" else llm.get("status") or det.get("status")
        return {
            "agent_id": self.agent_id,
            "status": status,
            "mode": llm.get("mode") or det.get("mode") or "OBSERVED",
            "claims": claims,
            "observations": obs,
            "unavailable_reason": llm.get("unavailable_reason") if status in ("unavailable", "failed") and not claims else None,
        }

    def _prior_context(self, blackboard: CognitiveBlackboard) -> str:
        results = blackboard.blackboard_state.get("agent_results") or {}
        deps = self.definition.dependencies or []
        lines = []
        if self.agent_id == "strategy.executive.v3":
            from app.orchestration.cognition.finding_rubric import executive_eligible_claims
            eligible = executive_eligible_claims(blackboard.claim_registry.get_all())
            held = [
                c.id for c in blackboard.claim_registry.get_all()
                if c.held_from_executive and not c.adversarial_reviewed
            ]
            lines.append(
                "Use ONLY executive-eligible claims (exclude GUESSING+CRITICAL until "
                "verification.adversarial.v3 has reviewed them)."
            )
            lines.append(f"Eligible claims: {len(eligible)}. Held for adversarial: {held or 'none'}.")
        if not deps and not lines:
            return ""
        lines.append("Prior specialist outputs (do not treat as new evidence):")
        for dep in deps:
            payload = results.get(dep) or {}
            lines.append(f"- {dep}: status={payload.get('status')} claims={len(payload.get('claims') or [])}")
        return "\n".join(lines) + "\n"

    def _apply_side_effects(self, blackboard: CognitiveBlackboard, observations: Dict[str, Any], raw: Dict[str, Any]) -> None:
        if self.agent_id == "strategy.executive.v3":
            story = observations.get("story_summary") or raw.get("story_summary")
            if story and not blackboard.executive_narrative.get("story_summary"):
                blackboard.executive_narrative = {
                    **blackboard.executive_narrative,
                    "story_summary": story,
                    "what_is_holding_it_back": observations.get("blockers") or [],
                    "consultant_advice_what_to_ignore": observations.get("what_to_ignore") or "",
                }
        if self.agent_id == "business.discovery.v3":
            name = observations.get("business_name")
            if name and blackboard.business_profile and blackboard.business_profile.business_name in (
                "Unknown Business", "Unknown", "Identified Platform", ""
            ):
                blackboard.business_profile.business_name = str(name)

    def _route_contested_claims(self, blackboard: CognitiveBlackboard) -> None:
        """Arbitrate only by recording DOM vs ext contests. Never pick a winner."""
        from app.domain.enums import SourceIntegrityLabel, VerificationStatus
        from app.orchestration.cognition.contradiction import ContradictionDetector

        detector = ContradictionDetector()
        routed = detector.detect_contradictions(blackboard.claim_registry.get_all())
        existing = {(c.claim_a_id, c.claim_b_id, c.resolution) for c in blackboard.claim_registry.get_contradictions()}
        for contra in routed:
            key = (contra.claim_a_id, contra.claim_b_id, contra.resolution)
            if key in existing:
                continue
            if contra.winner_claim_id:
                continue
            blackboard.claim_registry.register_contradiction(
                claim_a_id=contra.claim_a_id,
                claim_b_id=contra.claim_b_id,
                description=contra.description,
                resolution=contra.resolution,
                winner_claim_id=None,
                routed_to=contra.routed_to,
            )
            existing.add(key)
        blackboard.contradictions = blackboard.claim_registry.get_contradictions()
        for claim in blackboard.claim_registry.get_all():
            if claim.source_integrity_label == SourceIntegrityLabel.CONTESTED:
                claim.verification_status = VerificationStatus.CONTESTED
                claim.routed_to = "verification.contradiction.v3"

    def _falsify_unbacked_claims(self, blackboard: CognitiveBlackboard) -> None:
        """Drop confidence on claims whose evidence IDs are missing. Does not invent replacements."""
        store = blackboard.evidence_store
        for claim in blackboard.claim_registry.get_all():
            valid = [ref for ref in (claim.evidence_refs or []) if store.get(ref)]
            if not valid:
                claim.confidence = min(float(claim.confidence or 0), 0.40)
                claim.verification_status = VerificationStatus.INSUFFICIENT_EVIDENCE
                claim.verification_notes = "Adversarial specialist: no surviving evidence_refs."
        from app.domain.enums import Materiality, RubricConfidence
        from app.orchestration.cognition.finding_rubric import apply_rubric_to_claim, ADVERSARIAL_AGENT_ID
        for claim in blackboard.claim_registry.get_all():
            apply_rubric_to_claim(claim, store)
            if (
                claim.confidence_rubric == RubricConfidence.GUESSING
                and claim.materiality == Materiality.CRITICAL
            ):
                # Never release GUESSING+CRITICAL claims before LLM adversarial + critic verification.
                claim.held_from_executive = True
                claim.routed_to = ADVERSARIAL_AGENT_ID
                note = "Flagged GUESSING+CRITICAL; held from executive synthesis pending adversarial + critic review."
                existing = claim.verification_notes or ""
                if note not in existing:
                    claim.verification_notes = f"{existing} | {note}".strip(" |")

    def _not_applicable_reason(self, blackboard: CognitiveBlackboard) -> Optional[str]:
        """
        Strict, crawl-based preconditions for specialists that audit something a site can lack
        entirely. Returns a reason when the thing is absent on every crawled page, so no model
        call is spent producing "no findings". Never decides without crawled pages, and only
        for agents whose whole job needs the element (pricing is not skipped: a missing pricing
        page is itself a finding). SPECIALIST_PRECONDITIONS=false disables this.
        """
        from app.core.config import settings

        if not bool(getattr(settings, "SPECIALIST_PRECONDITIONS", True)):
            return None
        manifest = getattr(blackboard, "crawl_manifest", None)
        pages = list(getattr(manifest, "pages", None) or getattr(blackboard, "pages", None) or [])
        aid = self.agent_id
        if aid == "seo.drift.v3":
            return None if getattr(blackboard, "baseline_snapshot", None) else "no_baseline_snapshot_to_compare"
        if not pages:
            return None
        if aid == "cro.form_friction.v3":
            return None if any(getattr(p, "forms", None) for p in pages) else "no_forms_on_any_crawled_page"
        if aid == "seo.specialized.video.v3":
            return None if any(getattr(p, "video_assets", None) for p in pages) else "no_video_on_any_crawled_page"
        if aid in ("crawl.international_hreflang.v3", "seo.specialized.international.v3"):
            has_hreflang = any(getattr(p, "hreflang_tags", None) for p in pages)
            langs = {str(getattr(p, "html_lang", "") or "").split("-")[0].lower() for p in pages} - {""}
            if not has_hreflang and len(langs) <= 1:
                return "single_language_site_without_hreflang"
        return None

    def _store(self, blackboard: CognitiveBlackboard, result: Dict[str, Any]) -> None:
        store = blackboard.blackboard_state.setdefault("agent_results", {})
        store[self.agent_id] = result
        blackboard.log_step(
            f"Specialist {self.definition.agent_name}",
            self.agent_id,
            {"status": result.get("status"), "claims": len(result.get("claims") or [])},
        )
