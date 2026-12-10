"""Runtime bridges: BusinessIntelligenceLayer <-> ModelRouter, DataForSEO, crawl pages and the audit blackboard.

- ``pages_from_blackboard``: maps the crawler's ``PageEvidence`` records (body_text / text_content,
  rendered_html / raw_html, nav_items, footer_info, structured_data, render_status, ...) into Wave 0 input.
- ``make_model_router_runner``: one agent call through ``ModelRouter.generate_structured`` with the
  spec prompt and output contract, per task mode (main, classify_batch, repair, domain_reconcile,
  final_assembly). Evidence travels in full inside the context (never through the router's 12k
  evidence pack) and is passed as ``grounding_text`` so published prices are not stripped as
  "ungrounded numbers".
- ``run_business_intelligence_into_blackboard``: runs the layer for an audit, persists the profile and
  wires it into the audit blackboard (``site_facts`` and the legacy ``business_profile``) so every
  downstream SEO / GEO / AEO / CRO / Search Intent agent reads the same canonical version.
"""
from __future__ import annotations

import json
import logging
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from app.orchestration.business_intelligence import prompts
from app.orchestration.business_intelligence.contracts import (
    NOT_APPLICABLE,
    UNKNOWN,
    AuditContext,
    CanonicalBusinessProfile,
    SharedInputEnvelope,
    SharedOutputEnvelope,
    parse_envelope,
)
from app.orchestration.business_intelligence.layer import (
    AgentRunner,
    AgentUnavailable,
    BusinessIntelligenceLayer,
)
from app.orchestration.business_intelligence.market import make_market_collector  # noqa: F401 - re-export
from app.orchestration.business_intelligence.schemas import AGENT_0, AGENT_5, output_contract

logger = logging.getLogger(__name__)

SMALL_CONTEXT_PROVIDERS = {"groq", "local", "ollama", "lmstudio", "llamacpp"}
SMALL_CONTEXT_EVIDENCE_CAP = 6000
DEFAULT_OUTPUT_TOKENS = {"main": 16000, "classify_batch": 6000, "repair": 16000, "domain_reconcile": 12000,
                         "final_assembly": 16000}
AGENT_TIMEOUTS = {AGENT_0: 120, AGENT_5: 300}
SPECIALIST_TIMEOUT = 180


def _active_provider(model_router: Any) -> str:
    try:
        from app.core.config import settings

        return (getattr(getattr(model_router, "client", None), "provider", "") or settings.get_active_provider() or "").lower()
    except Exception:  # noqa: BLE001
        return ""


def fallback_model_capable(model_router: Any) -> bool:
    """Capability check for the Agent 5 fallback: long context and structured output."""
    return _active_provider(model_router) not in SMALL_CONTEXT_PROVIDERS


def _context_payload(agent_id: str, env: SharedInputEnvelope) -> Dict[str, Any]:
    base = {"audit_context": env.audit_context.model_dump(),
            "execution_constraints": env.execution_constraints.model_dump()}
    mode = env.task_mode
    if mode == "classify_batch":
        return {**base, "batch": env.task_payload.get("batch") or []}
    if mode == "repair":
        return {**base, "previous_output": env.task_payload.get("previous_output"),
                "schema_errors": env.task_payload.get("schema_errors")}
    if agent_id == AGENT_0:
        return {**base, **env.agent0_inputs}
    if agent_id == AGENT_5:
        return {**base, "mode_and_domain_status": env.task_payload,
                "agent_0_thesis_hypothesis": env.master_business_context,
                "entity_registry": env.entity_registry.model_dump() if env.entity_registry else None,
                "upstream_outputs": env.upstream_outputs,
                "external_evidence": [e.model_dump() for e in env.external_evidence],
                "opened_evidence": [e.model_dump() for e in env.routed_evidence],
                "evidence_requests_log": env.evidence_requests_log,
                "evidence_requests_remaining": env.evidence_requests_remaining}
    return {**base,
            "master_business_context": env.master_business_context,
            "routing_notes": env.routing_notes,
            "entity_registry": env.entity_registry.model_dump() if env.entity_registry else None,
            "page_index": env.task_payload.get("page_index_light")
            or [{"page_id": p.page_id, "url": p.url, "title": p.title, "h1": p.h1} for p in env.page_index],
            "helper_hints": env.helper_hints,
            "routed_evidence": [e.model_dump() for e in env.routed_evidence],
            "evidence_requests_log": env.evidence_requests_log,
            "evidence_requests_remaining": env.evidence_requests_remaining}


def _system_card(agent_id: str, env: SharedInputEnvelope) -> str:
    n = env.execution_constraints.max_evidence_requests
    mode = env.task_mode
    if mode == "classify_batch":
        return prompts.AGENT_0_BATCH_PROMPT.strip()
    if mode == "repair":
        errors = "\n".join(f"- {e}" for e in env.task_payload.get("schema_errors") or [])
        return prompts.REPAIR_PROMPT.format(agent_id=agent_id, errors=errors).strip() + "\n\n" + output_contract(agent_id)
    if mode == "domain_reconcile":
        return prompts.AGENT_5_STAGE_PROMPT.format(domain=env.task_payload.get("domain") or "unknown").strip()
    card = prompts.system_prompt(agent_id, max_evidence_requests=n)
    if mode == "final_assembly":
        card += ("\n\nSTAGED SYNTHESIS: upstream_outputs.domain_reconciliations holds per-domain reconciliations "
                 "made from the full records. Assemble the final canonical profile from them.")
    return card + "\n\n" + output_contract(agent_id, max_evidence_requests=n)


def _grounding_text(env: SharedInputEnvelope) -> str:
    """Source text that numbers in the model output may legitimately come from.

    The router blanks numbers it cannot find in the grounding text, so everything the agent was
    shown (evidence, excerpts, upstream records, the output being repaired) must be included.
    """
    parts = [e.content for e in env.routed_evidence] + [e.content for e in env.external_evidence]
    if env.agent0_inputs:
        parts.append(json.dumps({k: env.agent0_inputs.get(k) for k in
                                 ("homepage_full_evidence", "top_pages_excerpts", "structured_data", "site_inventory")},
                                ensure_ascii=False, default=str))
    if env.upstream_outputs:
        parts.append(json.dumps(env.upstream_outputs, ensure_ascii=False, default=str))
    if env.task_payload.get("previous_output"):
        parts.append(json.dumps(env.task_payload["previous_output"], ensure_ascii=False, default=str))
    if env.task_payload.get("batch"):
        parts.append(json.dumps(env.task_payload["batch"], ensure_ascii=False, default=str))
    if env.helper_hints:
        parts.append(json.dumps(env.helper_hints, ensure_ascii=False, default=str))
    return "\n".join(parts)


def make_model_router_runner(model_router: Any) -> AgentRunner:
    """Adapt ``ModelRouter.generate_structured`` to the layer's AgentRunner contract."""
    from app.orchestration.runtime.registry import SPECIALIST_AGENTS_V3

    async def _runner(agent_id: str, env: SharedInputEnvelope) -> SharedOutputEnvelope:
        defn = SPECIALIST_AGENTS_V3[agent_id]
        models = defn.allowed_models or ["reasoning_model"]
        tier = env.model_tier_override or (
            "judge_model" if "judge_model" in models else "reasoning_model" if "reasoning_model" in models else models[0])
        if agent_id == AGENT_5 and env.model_tier_override == "reasoning_model" and not fallback_model_capable(model_router):
            raise AgentUnavailable("fallback model fails the long-context/structured-output capability check")
        payload = _context_payload(agent_id, env)
        grounding = _grounding_text(env)
        raw = await model_router.generate_structured(
            capability="business_intelligence",
            agent_role=defn.agent_name,
            task_contract=(f"{defn.description} Follow the task card and return the JSON output contract exactly. "
                           "Values must be UNKNOWN or NOT_APPLICABLE instead of null."),
            additional_context=json.dumps(payload, ensure_ascii=False, default=str),
            task_card=_system_card(agent_id, env),
            max_claims=1000,
            allow_fallback=False,
            model_tier=tier,
            max_tokens=DEFAULT_OUTPUT_TOKENS.get(env.task_mode, 16000),
            timeout_sec=int(AGENT_TIMEOUTS.get(agent_id, SPECIALIST_TIMEOUT)),
            grounding_text=grounding,
        )
        if not isinstance(raw, dict) or not raw:
            raise AgentUnavailable("empty structured response")
        status = str(raw.get("status") or "").lower()
        if status in ("budget_exceeded", "unavailable", "failed"):
            raise AgentUnavailable(str(raw.get("unavailable_reason") or status))
        env_out, _ = parse_envelope(agent_id, env.audit_context.audit_id, raw)
        env_out.provenance.model_tier = tier
        return env_out

    return _runner


# ------------------------------------------------------------------ crawl -> Wave 0 input
def _attr(obj: Any, *names: str) -> Any:
    for n in names:
        val = obj.get(n) if isinstance(obj, dict) else getattr(obj, n, None)
        if val not in (None, "", [], {}):
            return val
    return None


def pages_from_blackboard(blackboard: Any) -> List[Dict[str, Any]]:
    pages = list(getattr(blackboard, "pages", None) or [])
    manifest = getattr(blackboard, "crawl_manifest", None)
    if not pages and manifest is not None:
        pages = list(getattr(manifest, "pages", None) or [])
    out: List[Dict[str, Any]] = []
    for p in pages:
        url = str(_attr(p, "url", "final_url") or "")
        if not url:
            continue
        text = str(_attr(p, "body_text", "text_content", "visible_text", "text") or "")
        footer = _attr(p, "footer_info") or {}
        if isinstance(footer, dict) and footer.get("text_excerpt") and footer["text_excerpt"][:200] not in text:
            text = f"{text}\n\nFooter:\n{footer['text_excerpt']}" if text else f"Footer:\n{footer['text_excerpt']}"
        nav_items = _attr(p, "nav_items") or []
        header = [{"label": i.get("label") or "", "url": i.get("href") or ""} for i in nav_items
                  if isinstance(i, dict) and i.get("href")]
        footer_links = [{"label": l.get("label") or "", "url": l.get("href") or ""}
                        for l in (footer.get("legal_links") or [] if isinstance(footer, dict) else []) if l.get("href")]
        render_status = str(_attr(p, "render_status") or "")
        hidden = ["script_loaded_content"] if render_status == "js_render_failed" else []
        status = int(_attr(p, "status_code") or 200)
        if render_status == "js_render_failed" or str(_attr(p, "extraction_status") or "") == "failed":
            status = max(status, 520) if not text else status
        out.append({
            "url": url,
            "title": str(_attr(p, "title") or ""),
            "h1": list(_attr(p, "h1") or []),
            "h2": list(_attr(p, "h2") or []),
            "meta_description": str(_attr(p, "meta_description") or ""),
            "text": text,
            "html": str(_attr(p, "rendered_html", "raw_html", "html") or ""),
            "structured_data": list(_attr(p, "structured_data", "raw_schema") or []),
            "json_ld_types": list(_attr(p, "schema_types") or []),
            "internal_links": list(_attr(p, "internal_links") or []),
            "ctas": list(_attr(p, "ctas", "call_to_actions") or []),
            "language": str(_attr(p, "html_lang") or "en"),
            "status_code": status,
            "collected_at": _attr(p, "observed_at"),
            "navigation_tree": {"header": header, "footer": footer_links} if header or footer_links else None,
            "hidden_content_flags": hidden,
        })
    return out


def crawl_scope(blackboard: Any, crawled: int) -> Dict[str, Any]:
    manifest = getattr(blackboard, "crawl_manifest", None)
    website_url = str(getattr(blackboard, "website_url", None) or getattr(manifest, "base_url", None) or "")
    domain = str(getattr(manifest, "domain", None) or urlparse(website_url).hostname or "").lower().removeprefix("www.")
    discovered = 0
    if manifest is not None:
        discovered = max(int(getattr(manifest, "total_pages_discovered", 0) or 0),
                         len(getattr(manifest, "discovered_urls", None) or []))
    discovered = max(discovered, crawled)
    # A deliberate page cap is still a partial crawl of the site, so it is reported as partial.
    completeness = min(1.0, crawled / discovered) if discovered else 1.0
    return {"domain": domain or "unknown", "website_url": website_url or f"https://{domain}",
            "pages_discovered": discovered, "crawl_completeness": round(completeness, 3)}


# ------------------------------------------------------------------ downstream wiring (Phase 8)
def _clean(value: Any) -> Any:
    return None if value in (None, "", UNKNOWN, NOT_APPLICABLE, [], {}) else value


BRIEF_MAX_CHARS = 8000


def downstream_brief(canonical: CanonicalBusinessProfile, max_chars: int = BRIEF_MAX_CHARS) -> Dict[str, Any]:
    """Compact, versioned brief that every downstream agent receives in ``site_facts``.

    site_facts goes into every specialist prompt, so the brief is size-capped: lists are shortened
    first, then the free-text summary is truncated. The full profile stays in
    ``blackboard_state['business_canonical']`` and in the store.
    """
    ident = canonical.company_identity or {}
    pricing = canonical.pricing_structure or {}
    limits = {"offerings": 25, "segments": 12, "icps": 6, "pricing": 20, "terminology": 40, "competitors": 15}

    def build() -> Dict[str, Any]:
        return {
            "source": "business.canonical",
            "version": canonical.profile_version,
            "audit_id": canonical.audit_id,
            "mode": canonical.mode,
            "reduced_confidence": canonical.reduced_confidence,
            "domain_status": canonical.domain_status,
            "company": {k: ident.get(k) for k in ("brand_name", "legal_name", "headquarters", "founding_history") if _clean(ident.get(k))},
            "classification": canonical.business_classification,
            "industries": canonical.industries[:10],
            "geographic_markets": canonical.geographic_markets[:15],
            "offerings": [{k: o.get(k) for k in ("offering_id", "name", "offering_type", "availability", "no_public_price")
                           if k in o} for o in canonical.canonical_offerings][:limits["offerings"]],
            "segments": [{k: s.get(k) for k in ("segment_id", "name", "segment_type", "orphan") if k in s}
                         for s in canonical.canonical_customer_segments][:limits["segments"]],
            "icps": [{k: i.get(k) for k in ("icp_id", "priority", "description") if k in i}
                     for i in canonical.canonical_icps][:limits["icps"]],
            "pricing": [{k: r.get(k) for k in ("package_name", "amount", "currency", "billing_unit", "billing_frequency",
                                               "price_visibility") if k in r}
                        for r in (pricing.get("records") or []) if isinstance(r, dict)][:limits["pricing"]],
            "revenue_models": canonical.revenue_models[:10],
            "competitors": [c.get("name") for c in canonical.competitors if c.get("name")][:limits["competitors"]],
            "terminology": canonical.terminology_and_vocabulary[:limits["terminology"]],
            "downstream_context_summary": canonical.downstream_context_summary,
            "completeness": canonical.completeness_scores,
        }

    brief = build()
    for _ in range(4):
        if len(json.dumps(brief, ensure_ascii=False, default=str)) <= max_chars:
            return brief
        limits = {k: max(3, v // 2) for k, v in limits.items()}
        brief = build()
    summary = json.dumps(brief.pop("downstream_context_summary"), ensure_ascii=False, default=str)
    room = max(500, max_chars - len(json.dumps(brief, ensure_ascii=False, default=str)) - 100)
    brief["downstream_context_summary_excerpt"] = summary[:room]
    brief["truncated"] = True
    return brief


def apply_canonical_to_blackboard(blackboard: Any, canonical: CanonicalBusinessProfile, *, validator_report: Any = None) -> None:
    """Make the canonical profile the single business source for downstream agents.

    - ``blackboard_state['business_canonical']`` and ``site_facts['business_canonical']`` carry one version.
    - The legacy ``business_profile`` fields that downstream agents already read are overwritten from
      the canonical profile wherever it has a value, so there is one business truth per audit.
    """
    state = getattr(blackboard, "blackboard_state", None)
    brief = downstream_brief(canonical)
    if isinstance(state, dict):
        state["business_canonical"] = canonical.model_dump()
        state["business_canonical_version"] = canonical.profile_version
        state["downstream_context_summary"] = canonical.downstream_context_summary
        if validator_report is not None:
            state["business_validator_report"] = validator_report.model_dump()
    facts = getattr(blackboard, "site_facts", None)
    if isinstance(facts, dict):
        facts["business_canonical"] = brief
    profile = getattr(blackboard, "business_profile", None)
    if profile is None:
        return
    ident = canonical.company_identity or {}
    cls = canonical.business_classification or {}

    def set_if(field: str, value: Any) -> None:
        value = _clean(value)
        if value is not None and hasattr(profile, field):
            try:
                setattr(profile, field, value)
            except Exception:  # noqa: BLE001 - type mismatch keeps the legacy value
                pass

    set_if("business_name", ident.get("brand_name"))
    set_if("industry", canonical.industries[0] if canonical.industries else None)
    offerings = canonical.canonical_offerings
    services = [o.get("name") for o in offerings if "service" in str(o.get("offering_type") or "").lower() or
                str(o.get("offering_type") or "").lower() in ("consulting", "professional", "managed")]
    products = [o.get("name") for o in offerings if o.get("name") and o.get("name") not in services]
    set_if("products", [str(p) for p in products if p])
    set_if("services", [str(s) for s in services if s])
    set_if("geography", ", ".join(canonical.geographic_markets) if canonical.geographic_markets else None)
    primary = cls.get("primary") or (cls.get("customer_models") or [None])[0] if isinstance(cls, dict) else None
    set_if("business_model", str(primary) if primary else None)
    set_if("value_proposition", ident.get("value_proposition"))
    set_if("positioning", ident.get("brand_positioning") or ident.get("positioning"))
    set_if("competitors", [str(c.get("name")) for c in canonical.competitors if c.get("name")])
    segments = [str(s.get("name")) for s in canonical.canonical_customer_segments if s.get("name")]
    set_if("target_audience", "; ".join(segments) if segments else None)
    set_if("personas", [str(p.get("title") or p.get("role")) for p in canonical.buyer_personas if p.get("title") or p.get("role")])
    if hasattr(profile, "confidence"):
        try:
            profile.confidence = canonical.completeness_scores.get("overall")
        except Exception:  # noqa: BLE001
            pass
    if isinstance(state, dict):
        state["business_profile_source"] = f"business.canonical v{canonical.profile_version}"


def get_canonical_for_blackboard(blackboard: Any) -> Optional[Dict[str, Any]]:
    """Versioned read for downstream code: the exact canonical version published for this audit."""
    state = getattr(blackboard, "blackboard_state", None) or {}
    return state.get("business_canonical")


# ------------------------------------------------------------------ entry point used by the orchestrator
async def run_business_intelligence_into_blackboard(
    *,
    analysis_id: str,
    blackboard: Any,
    model_router: Any,
    org_id: str = "",
    persist: bool = True,
) -> Optional[CanonicalBusinessProfile]:
    """Run Waves 0-5 for an audit, persist the profile and publish it to the audit blackboard."""
    pages = pages_from_blackboard(blackboard)
    if not pages:
        logger.info("BusinessIntelligenceLayer skipped for %s: no crawled pages", analysis_id)
        return None
    scope = crawl_scope(blackboard, len(pages))
    ctx = AuditContext(
        audit_id=str(analysis_id), tenant_id=str(org_id or ""), domain=scope["domain"],
        website_url=scope["website_url"], crawl_id=f"crawl_{analysis_id}",
        crawl_completeness=scope["crawl_completeness"], pages_crawled=len(pages),
        pages_discovered=scope["pages_discovered"],
        languages_detected=sorted({p["language"].split("-")[0].lower() for p in pages if p.get("language")}),
    )
    cap = SMALL_CONTEXT_EVIDENCE_CAP if _active_provider(model_router) in SMALL_CONTEXT_PROVIDERS else None
    layer = BusinessIntelligenceLayer(
        agent_runner=make_model_router_runner(model_router),
        market_collector=make_market_collector(org_id=org_id) if org_id else None,
        persist=persist, org_id=org_id, evidence_token_cap=cap,
    )
    canonical, _, report = await layer.run(audit_context=ctx, crawled_pages=pages,
                                           allow_external_research=bool(org_id), homepage_url=scope["website_url"])
    apply_canonical_to_blackboard(blackboard, canonical, validator_report=report)
    publish_report_handoff(blackboard, layer, canonical, report)
    return canonical


def publish_report_handoff(blackboard: Any, layer: BusinessIntelligenceLayer, canonical: CanonicalBusinessProfile,
                           report: Any) -> Optional[Dict[str, Any]]:
    """Give the report pipeline this run's findings so Agents 0-5 are never run a second time."""
    from app.orchestration.business_intelligence.report_handoff import (
        HANDOFF_KEY, build_report_handoff, materialize_evidence,
    )

    state = getattr(blackboard, "blackboard_state", None)
    if not isinstance(state, dict):
        return None
    handoff = build_report_handoff(canonical, report, routing=(layer.diagnostics or {}).get("routing"))
    materialize_evidence(handoff, getattr(blackboard, "evidence_store", None), layer.wave0, layer.external_evidence)
    state[HANDOFF_KEY] = handoff
    return handoff
