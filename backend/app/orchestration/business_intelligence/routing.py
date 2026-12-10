"""Agent 0 inputs, routing post-processing and the deterministic routing fallback.

Everything here is deterministic. Agent 0's routing is checked against the real page inventory,
widened for recall (tag-implied routes, safety-net pages with strong signals, pages Agent 0 forgot),
and trimmed to each specialist's token budget by dropping whole low-ranked pages, never by cutting
a page mid-text.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set

from app.orchestration.business_intelligence.contracts import (
    AuditContext,
    EntityRegistry,
    EvidenceItem,
    OfferingCandidate,
    PageIndexEntry,
    SegmentCandidate,
    mint_stable_id,
)
from app.orchestration.business_intelligence.pre_classifier import (
    AGENT_KEYS,
    DOMAIN_TO_AGENT,
    Wave0Result,
    excerpt,
    page_signal_score,
)
from app.orchestration.business_intelligence.schemas import DOMAIN_TAGS, norm_enum

AGENT_KEY_TO_ID = {
    "agent_1_discovery": "business.discovery.v3",
    "agent_2_offering": "business.offering.v3",
    "agent_3_customer": "business.icp.v3",
    "agent_4_commercial": "business.commercial.v3",
}
AGENT_ID_TO_KEY = {v: k for k, v in AGENT_KEY_TO_ID.items()}

# Spec evidence budgets (tokens). Overridable by BI_EVIDENCE_TOKEN_CAP for small-context providers.
EVIDENCE_TOKEN_BUDGETS = {
    "agent_1_discovery": 70_000,
    "agent_2_offering": 90_000,
    "agent_3_customer": 90_000,
    "agent_4_commercial": 80_000,
}
LARGE_SITE_PAGES = 300
FULL_RECORD_PAGES = 150
BATCH_SIZE = 100

# Domain tag -> agents that need such pages (recall-first: a tag implies a route).
TAG_TO_AGENTS: Dict[str, List[str]] = {
    "identity": ["agent_1_discovery"],
    "offering": ["agent_2_offering"],
    "customer": ["agent_3_customer"],
    "commercial": ["agent_4_commercial"],
    "legal_terms": ["agent_4_commercial", "agent_1_discovery"],
    "trust_proof": ["agent_3_customer", "agent_1_discovery"],
    "market_context": ["agent_1_discovery"],
    "support_docs": ["agent_2_offering"],
    "irrelevant": [],
}
SIGNAL_TO_TAG = {"identity": "identity", "offering": "offering", "customer": "customer",
                 "commercial": "commercial", "legal_terms": "legal_terms"}


def estimate_tokens(text: str) -> int:
    return max(1, len(text or "") // 4)


def evidence_budget(agent_key: str) -> int:
    cap = int(os.environ.get("BI_EVIDENCE_TOKEN_CAP", "0") or 0)
    budget = EVIDENCE_TOKEN_BUDGETS.get(agent_key, 60_000)
    return min(budget, cap) if cap > 0 else budget


@dataclass
class RoutingPlan:
    routes: Dict[str, Dict[str, Any]]
    classification_table: List[Dict[str, Any]]
    excluded_pages: List[Dict[str, Any]]
    entity_registry: EntityRegistry
    thesis: Dict[str, Any]
    blind_spots: List[Dict[str, Any]]
    safety_net_additions: List[Dict[str, Any]] = field(default_factory=list)
    dropped_for_budget: Dict[str, List[str]] = field(default_factory=dict)
    warnings: List[str] = field(default_factory=list)
    routing_degraded: bool = False

    def as_dict(self) -> Dict[str, Any]:
        return {
            "semantic_routing_table": self.routes,
            "page_classification_table": self.classification_table,
            "excluded_pages": self.excluded_pages,
            "entity_registry": self.entity_registry.model_dump(),
            "holistic_business_thesis": self.thesis,
            "crawl_blind_spots": self.blind_spots,
            "safety_net_additions": self.safety_net_additions,
            "dropped_for_budget": self.dropped_for_budget,
            "routing_warnings": self.warnings,
            "routing_degraded": self.routing_degraded,
        }


# ------------------------------------------------------------------ Agent 0 input
def build_agent0_inputs(ctx: AuditContext, w0: Wave0Result,
                        cached_classifications: Optional[Dict[str, Dict[str, Any]]] = None) -> Dict[str, Any]:
    ranked = sorted(w0.page_index, key=page_signal_score, reverse=True)
    large = len(ranked) > LARGE_SITE_PAGES
    full = ranked[:FULL_RECORD_PAGES] if large else ranked

    def record(p: PageIndexEntry) -> Dict[str, Any]:
        return {
            "page_id": p.page_id, "url": p.url, "nav_location": p.nav_location, "title": p.title,
            "meta_description": p.meta_description, "h1_list": p.h1_list, "h2_list": p.h2_list,
            "word_count": p.word_count, "language": p.language, "detected_signals": p.detected_signals,
            "json_ld_types": p.json_ld_types, "evidence_ids": p.evidence_ids,
            "inbound_internal_links": p.inbound_internal_links, "outbound_internal_links": p.outbound_internal_links,
            "depth": p.depth, "hidden_content_flags": p.hidden_content_flags, "render_failed": p.render_failed,
        }

    full_ids = {p.page_id for p in full}
    inventory = [record(p) for p in full]
    inventory += [{"page_id": p.page_id, "url": p.url, "title": p.title, "compact": True,
                   "retrieval": "full record available on request by page_id"}
                  for p in ranked if p.page_id not in full_ids]
    ev_by_id = {e.evidence_id: e for e in w0.evidence_store}
    home = next((p for p in w0.page_index if p.page_id == w0.homepage_page_id), None)
    homepage_full = [ev_by_id[e].model_dump() for e in (home.evidence_ids if home else []) if e in ev_by_id]
    strong = [p for p in ranked if any(v >= 1.0 for v in p.signal_strength.values()) or p.json_ld_types]
    excerpts = [{"page_id": p.page_id, "url": p.url, "excerpt": excerpt(w0.page_text.get(p.page_id, ""))}
                for p in strong[:FULL_RECORD_PAGES]]
    crawl_stats = dict(w0.crawl_stats)
    crawl_stats.update({"pages_crawled": ctx.pages_crawled or len(w0.page_index),
                        "pages_discovered": ctx.pages_discovered, "crawl_completeness": ctx.crawl_completeness})
    return {
        "site_inventory": inventory,
        "large_site": large,
        "navigation_tree": w0.navigation_tree,
        "homepage_full_evidence": homepage_full,
        "top_pages_excerpts": excerpts,
        "structured_data": w0.structured_data[:200],
        "crawl_stats": crawl_stats,
        "cached_classifications": cached_classifications or {},
    }


def classification_batches(w0: Wave0Result, cached: Dict[str, Dict[str, Any]]) -> List[List[Dict[str, Any]]]:
    """Pass 1 inputs for large sites: compact records in batches of ~100, skipping cached hashes."""
    todo = [p for p in w0.page_index if p.content_hash not in cached]
    rows = [{"page_id": p.page_id, "url": p.url, "title": p.title, "h1_list": p.h1_list, "h2_list": p.h2_list[:6],
             "nav_location": p.nav_location, "detected_signals": p.detected_signals,
             "excerpt": excerpt(w0.page_text.get(p.page_id, ""), 120)} for p in todo]
    return [rows[i:i + BATCH_SIZE] for i in range(0, len(rows), BATCH_SIZE)]


# ------------------------------------------------------------------ Post-processing
def _tags_from_signals(page: PageIndexEntry) -> List[str]:
    tags = [SIGNAL_TO_TAG[d] for d in page.detected_signals if d in SIGNAL_TO_TAG]
    return tags or ["market_context"]


def _deterministic_blind_spots(ctx: AuditContext, w0: Wave0Result) -> List[Dict[str, Any]]:
    spots: List[Dict[str, Any]] = []

    def has(domain: str) -> bool:
        return any(domain in p.detected_signals for p in w0.page_index)

    checks = [
        ("commercial", "No page with pricing signals was crawled (no pricing page, or prices hidden).", "critical",
         ["agent_4_commercial"]),
        ("identity", "No about/company page with identity signals was crawled.", "moderate", ["agent_1_discovery"]),
        ("customer", "No case studies, testimonials or customer pages were crawled.", "moderate", ["agent_3_customer"]),
        ("legal_terms", "No terms, refund or billing policy page was crawled.", "moderate", ["agent_4_commercial"]),
    ]
    for domain, text, sev, agents in checks:
        if not has(domain):
            spots.append({"description": text, "severity": sev, "affected_agents": agents, "source": "deterministic"})
    failed = [p.page_id for p in w0.page_index if p.render_failed]
    if failed:
        spots.append({"description": f"{len(failed)} page(s) failed to render or returned no text.",
                      "severity": "moderate", "affected_agents": list(AGENT_KEYS), "page_ids": failed[:50],
                      "source": "deterministic"})
    hidden = [p.page_id for p in w0.page_index if p.hidden_content_flags]
    if hidden:
        spots.append({"description": "Accordion, tab, modal, toggle or script-loaded content may be incompletely captured.",
                      "severity": "minor", "affected_agents": list(AGENT_KEYS), "page_ids": hidden[:50],
                      "source": "deterministic"})
    if ctx.crawl_completeness < 0.8:
        spots.append({"description": f"Crawl completeness is {ctx.crawl_completeness:.0%}; conclusions are limited.",
                      "severity": "critical" if ctx.crawl_completeness < 0.5 else "moderate",
                      "affected_agents": list(AGENT_KEYS), "source": "deterministic"})
    return spots


def _candidates_from_structured_data(w0: Wave0Result, company_id: str) -> List[OfferingCandidate]:
    seen: Dict[str, OfferingCandidate] = {}
    for sd in w0.structured_data:
        data = sd.get("data") or {}
        nodes = data if isinstance(data, list) else [data]
        for node in nodes:
            if not isinstance(node, dict):
                continue
            types = {str(t).lower() for t in (node.get("@type") if isinstance(node.get("@type"), list) else [node.get("@type")])}
            if types & {"product", "service", "softwareapplication", "webapplication", "course"} and node.get("name"):
                name = str(node["name"]).strip()
                key = name.lower()
                if key not in seen:
                    seen[key] = OfferingCandidate(candidate_id=f"off_c{len(seen) + 1:02d}", name=name, page_ids=[sd["page_id"]])
                elif sd["page_id"] not in seen[key].page_ids:
                    seen[key].page_ids.append(sd["page_id"])
    return list(seen.values())


def deterministic_plan(ctx: AuditContext, w0: Wave0Result, *, reason: str) -> RoutingPlan:
    """Fallback when Agent 0 fails: route on pre-classifier tags only (any signal, for recall)."""
    company_id = mint_stable_id("comp", ctx.domain)
    table = [{"page_id": p.page_id, "domain_tags": _tags_from_signals(p), "tag_confidence": {},
              "reason": "pre-classifier signals (Agent 0 unavailable)", "is_noise": False, "source": "deterministic"}
             for p in w0.page_index]
    routes = {k: {"page_ids": list(w0.signal_routes.get(k, [])), "evidence_ids": [],
                  "routing_notes": "Deterministic routing on pre-classifier signals; Agent 0 was unavailable.",
                  "routing_confidence": 0.3, "low_confidence_pages": list(w0.signal_routes.get(k, []))}
              for k in AGENT_KEYS}
    plan = RoutingPlan(
        routes=routes, classification_table=table, excluded_pages=[],
        entity_registry=EntityRegistry(company_id=company_id,
                                       offering_candidates=_candidates_from_structured_data(w0, company_id)),
        thesis={"company_name": ctx.domain, "thesis_confidence": 0.0, "supporting_page_ids": [],
                "hypothesis_note": "No thesis: Agent 0 failed; specialists work from evidence alone.",
                "routing_degraded_reason": reason},
        blind_spots=_deterministic_blind_spots(ctx, w0), routing_degraded=True,
        warnings=[f"routing_degraded: {reason}"],
    )
    return plan


def finalize_routing(ctx: AuditContext, w0: Wave0Result, agent0_result: Dict[str, Any]) -> RoutingPlan:
    """Check Agent 0's routing against the inventory and widen it for recall."""
    valid_pages = {p.page_id for p in w0.page_index}
    pages_by_id = {p.page_id: p for p in w0.page_index}
    ev_page = {e.evidence_id: e.page_id for e in w0.evidence_store}
    warnings: List[str] = []

    # Classification table: real page_ids only, tags normalized to the enum.
    table: Dict[str, Dict[str, Any]] = {}
    for row in agent0_result.get("page_classification_table") or []:
        if not isinstance(row, dict):
            continue
        pid = str(row.get("page_id") or "")
        if pid not in valid_pages:
            warnings.append(f"classification references unknown page_id '{pid}' (dropped)")
            continue
        tags = [norm_enum(t) for t in (row.get("domain_tags") or [])]
        bad = [t for t in tags if t not in DOMAIN_TAGS]
        if bad:
            warnings.append(f"page {pid}: unknown domain tags {bad} (dropped)")
        table[pid] = {**row, "domain_tags": [t for t in tags if t in DOMAIN_TAGS]}

    excluded: Dict[str, Dict[str, Any]] = {}
    for row in agent0_result.get("excluded_pages") or []:
        pid = str((row or {}).get("page_id") or "") if isinstance(row, dict) else str(row)
        if pid not in valid_pages:
            warnings.append(f"excluded_pages references unknown page_id '{pid}' (dropped)")
            continue
        if pid in table and table[pid]["domain_tags"] and table[pid]["domain_tags"] != ["irrelevant"]:
            warnings.append(f"page {pid} was both classified and excluded; kept as classified")
            continue
        table.pop(pid, None)
        excluded[pid] = {"page_id": pid, "reason": str((row or {}).get("reason") or "no reason given") if isinstance(row, dict) else "no reason given"}

    # Every page appears in exactly one of: classification table, excluded list.
    for pid in valid_pages - set(table) - set(excluded):
        table[pid] = {"page_id": pid, "domain_tags": _tags_from_signals(pages_by_id[pid]), "tag_confidence": {},
                      "reason": "not classified by Agent 0; pre-classifier tags used", "is_noise": False,
                      "source": "deterministic_completion"}
        warnings.append(f"page {pid} missing from Agent 0 output; classified from pre-classifier tags")

    # Routes: explicit Agent 0 routes + tag-implied routes, real IDs only.
    raw_routes = agent0_result.get("semantic_routing_table") or {}
    routes: Dict[str, Dict[str, Any]] = {}
    for key in AGENT_KEYS:
        entry = raw_routes.get(key) or {}
        pids: List[str] = []
        for pid in entry.get("page_ids") or []:
            if pid in valid_pages:
                pids.append(pid)
            else:
                warnings.append(f"{key}: unknown page_id '{pid}' in route (dropped)")
        for eid in entry.get("evidence_ids") or []:
            if eid in ev_page:
                pids.append(ev_page[eid])
            else:
                warnings.append(f"{key}: unknown evidence_id '{eid}' in route (dropped)")
        low = [p for p in entry.get("low_confidence_pages") or [] if p in valid_pages]
        for pid, row in table.items():
            if pid in excluded:
                continue
            if any(key in TAG_TO_AGENTS.get(t, []) for t in row["domain_tags"]) and pid not in pids:
                pids.append(pid)
        routes[key] = {
            "page_ids": list(dict.fromkeys(pids)),
            "evidence_ids": [e for e in entry.get("evidence_ids") or [] if e in ev_page],
            "routing_notes": str(entry.get("routing_notes") or ""),
            "routing_confidence": entry.get("routing_confidence"),
            "low_confidence_pages": low,
        }

    # Safety net: strong deterministic signals are force-added even if Agent 0 excluded the page.
    additions: List[Dict[str, Any]] = []
    for key, pids in w0.safety_net_routes.items():
        for pid in pids:
            if pid not in routes[key]["page_ids"]:
                routes[key]["page_ids"].append(pid)
                page = pages_by_id[pid]
                additions.append({"agent": key, "page_id": pid, "url": page.url,
                                  "signals": {d: s for d, s in page.detected_signals.items()
                                              if DOMAIN_TO_AGENT.get(d) == key},
                                  "was_excluded_by_agent0": pid in excluded})

    # Entity registry: candidates must cite at least one real page.
    raw_reg = agent0_result.get("entity_registry") or {}
    company_id = str(raw_reg.get("company_id") or mint_stable_id("comp", ctx.domain))
    offerings: List[OfferingCandidate] = []
    for idx, c in enumerate(raw_reg.get("offering_candidates") or [], start=1):
        if not isinstance(c, dict) or not c.get("name"):
            continue
        pages = [p for p in (c.get("page_ids") or []) if p in valid_pages]
        if not pages:
            warnings.append(f"offering candidate '{c.get('name')}' cites no crawled page")
        offerings.append(OfferingCandidate(candidate_id=str(c.get("candidate_id") or f"off_c{idx:02d}"),
                                           name=str(c["name"]), page_ids=pages))
    segments: List[SegmentCandidate] = []
    for idx, c in enumerate(raw_reg.get("segment_candidates") or [], start=1):
        if not isinstance(c, dict) or not c.get("name"):
            continue
        segments.append(SegmentCandidate(candidate_id=str(c.get("candidate_id") or f"seg_c{idx:02d}"),
                                         name=str(c["name"]),
                                         page_ids=[p for p in (c.get("page_ids") or []) if p in valid_pages]))
    if not offerings:
        offerings = _candidates_from_structured_data(w0, company_id)

    thesis = dict(agent0_result.get("holistic_business_thesis") or {})
    if not thesis.get("thesis_confidence") and thesis.get("thesis_confidence") != 0:
        warnings.append("thesis has no confidence")
    support = [p for p in thesis.get("supporting_page_ids") or [] if p in valid_pages]
    if not support:
        warnings.append("thesis cites no real supporting page")
    thesis["supporting_page_ids"] = support
    thesis["hypothesis_note"] = "This thesis is a HYPOTHESIS for the specialists to test, not a fact."

    blind = [dict(b, source=b.get("source") or "agent_0") for b in agent0_result.get("crawl_blind_spots") or []
             if isinstance(b, dict)]
    blind += _deterministic_blind_spots(ctx, w0)

    return RoutingPlan(
        routes=routes, classification_table=list(table.values()), excluded_pages=list(excluded.values()),
        entity_registry=EntityRegistry(company_id=company_id, offering_candidates=offerings,
                                       segment_candidates=segments),
        thesis=thesis, blind_spots=blind, safety_net_additions=additions, warnings=warnings,
    )


def routed_evidence(plan: RoutingPlan, agent_key: str, w0: Wave0Result, cap: Optional[int] = None) -> List[EvidenceItem]:
    """Whole pages for one agent, highest-ranked first, until the token budget is spent."""
    ev_by_page: Dict[str, List[EvidenceItem]] = {}
    for ev in w0.evidence_store:
        ev_by_page.setdefault(ev.page_id, []).append(ev)
    pages_by_id = {p.page_id: p for p in w0.page_index}
    domain_for_agent = {v: k for k, v in DOMAIN_TO_AGENT.items() if k != "legal_terms"}[agent_key]
    route = plan.routes.get(agent_key) or {}
    pids = [p for p in route.get("page_ids") or [] if p in pages_by_id]
    explicit = set(route.get("page_ids") or [])

    def rank(pid: str) -> tuple:
        page = pages_by_id[pid]
        own = page.signal_strength.get(domain_for_agent, 0.0)
        if agent_key == "agent_4_commercial":
            own = max(own, page.signal_strength.get("legal_terms", 0.0))
        return (page.depth == 0, own, page_signal_score(page), pid in explicit)

    budget = evidence_budget(agent_key)
    if cap:
        budget = min(budget, int(cap))
    used = 0
    chosen: List[EvidenceItem] = []
    dropped: List[str] = []
    for pid in sorted(pids, key=rank, reverse=True):
        items = ev_by_page.get(pid, [])
        cost = sum(estimate_tokens(e.content) for e in items)
        if chosen and used + cost > budget:
            dropped.append(pid)
            if agent_key not in pages_by_id[pid].dropped_for_budget:
                pages_by_id[pid].dropped_for_budget.append(agent_key)
            continue
        used += cost
        chosen.extend(items)
    if dropped:
        plan.dropped_for_budget[agent_key] = dropped
    return chosen


def search_evidence(query: str, w0: Wave0Result, *, exclude_pages: Set[str], limit_pages: int = 3) -> List[str]:
    """Semantic-query fallback for evidence requests: page_ids ranked by term overlap."""
    terms = {t for t in norm_enum(query).split("_") if len(t) > 2}
    if not terms:
        return []
    scores: Dict[str, int] = {}
    for p in w0.page_index:
        if p.page_id in exclude_pages:
            continue
        hay = " ".join([p.url, p.title, " ".join(p.h1_list), " ".join(p.h2_list), w0.page_text.get(p.page_id, "")]).lower()
        score = sum(hay.count(t) for t in terms)
        if score:
            scores[p.page_id] = score
    return [pid for pid, _ in sorted(scores.items(), key=lambda kv: kv[1], reverse=True)[:limit_pages]]
