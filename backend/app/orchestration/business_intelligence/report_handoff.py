"""Hand the Business Intelligence layer's single AI run to the report pipeline.

Agents 0-5 run with AI exactly once, inside the layer. Reports, pillar scores, book chapters and
ground-truth checks read findings per agent ID from ``blackboard_state['agent_results']``; instead
of running those agents a second time, ``SpecialistAgent`` turns this handoff into its findings.

Every finding keeps the label the deterministic validator gave it:

==========================  ==============================================================
validator outcome           report finding
==========================  ==============================================================
VERIFIED claim              FACT, full confidence
PENDING claim (inferred)    INFERENCE, lower confidence (needs at least one real evidence ID)
CONFLICTED claims           one "site contradicts itself" finding per conflict
cross-agent contradiction   one "inconsistent business messaging" finding (if Agent 5 left it open)
rejected / unsupported      dropped; counted in observations
crawl blind spot            Agent 0 finding (pages the audit could not see)
canonical profile facts     Agent 5 findings, supported by the verified claims they restate
==========================  ==============================================================
"""
from __future__ import annotations

import json
import re
from typing import Any, Dict, Iterable, List, Optional

from app.orchestration.business_intelligence.contracts import (
    UNKNOWN,
    CanonicalBusinessProfile,
    ClaimContract,
    ConflictRecord,
    ExternalEvidenceItem,
    ValidatorReport,
    VerificationStatus,
)
from app.orchestration.business_intelligence.schemas import (
    AGENT_0, AGENT_1, AGENT_2, AGENT_3, AGENT_4, AGENT_5, iter_list,
)

HANDOFF_KEY = "business_layer_report_handoff"
HANDOFF_AGENTS = (AGENT_0, AGENT_1, AGENT_2, AGENT_3, AGENT_4, AGENT_5)

_SEVERITY = {"critical": "HIGH", "major": "MEDIUM", "moderate": "MEDIUM", "minor": "LOW"}

# Contradictions between agents that describe the site's own messaging, and who reports them.
_CROSS_AGENT_OWNER = {
    "tier_missing_from_pricing": AGENT_4,
    "free_vs_paid": AGENT_4,
    "orphan_segment": AGENT_3,
    "customer_model_mismatch": AGENT_5,
    "geography_currency_mismatch": AGENT_5,
}
_CROSS_AGENT_FIX = {
    "tier_missing_from_pricing": "List every plan named on product pages in the pricing table, or retire the old name.",
    "free_vs_paid": "State one access model: say clearly what is free and what is paid, on both product and pricing pages.",
    "orphan_segment": "Show which product serves this audience, or stop addressing an audience no offering serves.",
    "customer_model_mismatch": "Make it explicit who you sell to (businesses, consumers, or both, with separate paths).",
    "geography_currency_mismatch": "Show prices in the currencies of the markets you say you serve, or state the billing currency.",
}
_PERIOD_RE = re.compile(r"(?:/\s*(?:mo|month|yr|year|user|seat|wk|week|day|hr|hour))|\b(?:per|a|an|each)\s+\w+|"
                        r"\b(?:monthly|annual(?:ly)?|yearly|weekly|daily|hourly|one[- ]time|once|lifetime|forever|"
                        r"billed|month|year|free)\b", re.I)


def _human(dimension: str) -> str:
    return (dimension or "detail").replace("_", " ").strip().capitalize()


def _value_text(value: Any, limit: int = 220) -> str:
    if isinstance(value, (list, tuple)):
        text = ", ".join(_value_text(v, 80) for v in value if v not in (None, "", UNKNOWN))
    elif isinstance(value, dict):
        text = value.get("name") or value.get("value") or json.dumps(value, ensure_ascii=False, default=str)
    else:
        text = str(value if value is not None else "")
    text = re.sub(r"\s+", " ", str(text)).strip()
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _finding(statement: str, *, label: str, claim_type: str, confidence: float, severity: str = "INFO",
             evidence_ids: Iterable[str] = (), external_ids: Iterable[str] = (), recommendation: str = "",
             why: str = "", basis: str = "", source: str = "") -> Dict[str, Any]:
    return {
        "statement": statement, "label": label, "claim_type": claim_type, "confidence": round(confidence, 3),
        "severity": severity, "evidence_ids": list(dict.fromkeys(evidence_ids)),
        "external_ids": list(dict.fromkeys(external_ids)), "recommendation": recommendation,
        "why_it_matters": why, "confidence_basis": basis, "source": source,
    }


def _claim_finding(c: ClaimContract) -> Optional[Dict[str, Any]]:
    value = _value_text(c.value)
    if not value or value == UNKNOWN:
        return None
    quote = _value_text(c.supporting_quote, 160)
    statement = f"{_human(c.dimension)}: {value}"
    if quote and quote.lower() != value.lower():
        statement += f' (site: "{quote}")'
    if c.verification_status == VerificationStatus.VERIFIED:
        return _finding(statement, label="FACT", claim_type="fact", confidence=max(0.85, min(c.confidence or 0.9, 0.95)),
                        evidence_ids=c.evidence_ids,
                        basis="Validated against the cited page text by the business-layer validator.",
                        source=f"claim:{c.claim_id}")
    return _finding(statement, label="INFERENCE", claim_type="inference", confidence=min(c.confidence or 0.55, 0.6),
                    evidence_ids=c.evidence_ids,
                    why="Supported by the cited page but not confirmed word-for-word; treat it as an inference.",
                    basis="Inferred or partly supported; not verified against an exact quote.",
                    source=f"claim:{c.claim_id}")


def _conflict_finding(conf: ConflictRecord, claims_by_id: Dict[str, ClaimContract]) -> Dict[str, Any]:
    severity = _SEVERITY.get(conf.severity, "MEDIUM")
    if conf.conflict_type == "claim_value_conflict":
        claims = [claims_by_id[i] for i in conf.claim_ids if i in claims_by_id]
        dim = _human(claims[0].dimension) if claims else "A business detail"
        values = "; ".join(f'"{_value_text(c.value, 80)}"' for c in claims) or conf.description
        evidence = [e for c in claims for e in c.evidence_ids] or conf.evidence_ids
        return _finding(f"Your site contradicts itself: {dim.lower()} is stated as {values} on different pages.",
                        label="CONFLICT", claim_type="fact", confidence=0.85, severity=severity, evidence_ids=evidence,
                        recommendation=conf.resolution_hint or f"Use one {dim.lower()} everywhere on the site.",
                        why="Buyers, search engines and AI assistants cannot tell which version is true.",
                        basis="Each value is quoted from a different crawled page.",
                        source=f"conflict:{conf.conflict_id}")
    return _finding(f"Inconsistent business messaging: {conf.description}", label="CONFLICT", claim_type="inference",
                    confidence=0.6, severity=severity, evidence_ids=conf.evidence_ids,
                    recommendation=conf.resolution_hint or _CROSS_AGENT_FIX.get(conf.conflict_type, ""),
                    why="Different pages describe the business differently, which weakens trust and AI answers.",
                    basis="Detected by comparing the validated outputs of separate business agents.",
                    source=f"conflict:{conf.conflict_id}")


def _supporting_evidence(text: str, verified: List[ClaimContract], limit: int = 5) -> List[str]:
    low = text.lower()
    out: List[str] = []
    for c in verified:
        v = _value_text(c.value, 120).lower()
        if len(v) >= 3 and v in low:
            out.extend(c.evidence_ids)
        if len(out) >= limit:
            break
    return list(dict.fromkeys(out))[:limit]


def _profile_findings(canonical: CanonicalBusinessProfile, verified: List[ClaimContract]) -> List[Dict[str, Any]]:
    findings: List[Dict[str, Any]] = []
    basis = f"Synthesised by the business strategist from validated agent outputs (profile v{canonical.profile_version})."
    conf_scale = 0.8 if canonical.reduced_confidence else 1.0

    def add(statement: str, ev_hint: str, external: Iterable[str] = ()) -> None:
        evidence = _supporting_evidence(ev_hint, verified)
        findings.append(_finding(statement, label="PROFILE", claim_type="inference",
                                 confidence=(0.75 if evidence else 0.55) * conf_scale,
                                 evidence_ids=evidence, external_ids=external, basis=basis, source="canonical"))

    ident = canonical.company_identity or {}
    for key, label in (("value_proposition", "Value proposition"), ("brand_positioning", "Positioning"),
                       ("positioning", "Positioning")):
        text = _value_text(ident.get(key))
        if text and text != UNKNOWN:
            add(f"{label}: {text}", text)
            break
    cls = canonical.business_classification or {}
    primary = cls.get("primary") if isinstance(cls, dict) else None
    if primary and primary != UNKNOWN:
        add(f"Business model: {_value_text(primary)}", _value_text(primary))
    names = [o.get("name") for o in canonical.canonical_offerings if isinstance(o, dict) and o.get("name")]
    if names:
        add(f"Core offerings: {_value_text(names[:12])}", " ".join(map(str, names)))
    icps = [i for i in canonical.canonical_icps if isinstance(i, dict)]
    if icps:
        top = icps[0]
        desc = _value_text(top.get("description") or top.get("name") or top)
        add(f"Primary ideal customer: {desc}", desc)
    segs = [s.get("name") for s in canonical.canonical_customer_segments if isinstance(s, dict) and s.get("name")]
    if segs:
        add(f"Customer segments served: {_value_text(segs[:10])}", " ".join(map(str, segs)))
    for comp in canonical.competitors[:10]:
        if isinstance(comp, dict) and comp.get("name") and comp.get("evidence_ids"):
            findings.append(_finding(f"Competitor identified: {comp['name']}", label="PROFILE",
                                     claim_type="inference", confidence=0.6 * conf_scale,
                                     external_ids=comp["evidence_ids"],
                                     basis="Seen in market research results collected for this audit.",
                                     source="canonical"))
    for field, kind in (("strengths", "Strength"), ("weaknesses", "Weakness")):
        for item in getattr(canonical, field, None) or []:
            if not isinstance(item, dict):
                continue
            label = str(item.get("label") or "").upper()
            statement = _value_text(item.get("statement") or item.get("description"))
            if not statement or label == "HYPOTHESIS" or not label:
                continue  # hypotheses are not report findings
            is_fact = label == "FACT"
            findings.append(_finding(f"{kind}: {statement}", label="FACT" if is_fact else "INFERENCE",
                                     claim_type="fact" if is_fact else "inference",
                                     confidence=(0.85 if is_fact else 0.6) * conf_scale,
                                     evidence_ids=item.get("evidence_ids") or [], basis=basis, source="canonical"))
    return findings


def _unlabelled_price_findings(report: ValidatorReport) -> List[Dict[str, Any]]:
    out = []
    for rec in iter_list(report.corrected_outputs.get(AGENT_4) or {}, "pricing_records"):
        text = _value_text(rec.get("original_text"), 120)
        if not rec.get("price_verified") or rec.get("amount") in (None, "", UNKNOWN) or not text:
            continue
        if _PERIOD_RE.search(text):
            continue
        name = rec.get("package_name") or "a plan"
        out.append(_finding(f'Price "{text}" for {name} is shown without a billing period or unit.',
                            label="FACT", claim_type="fact", confidence=0.8, severity="LOW",
                            evidence_ids=rec.get("evidence_ids") or [],
                            recommendation="State what the price covers: per month or year, per user or flat.",
                            why="Visitors cannot compare a price whose period or unit is unclear.",
                            basis="The quoted price text on the page carries no period or unit.",
                            source=f"pricing:{rec.get('pricing_id')}"))
    return out


def build_report_handoff(canonical: CanonicalBusinessProfile, report: ValidatorReport,
                         routing: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Per-agent findings, status and observations for the report pipeline (no evidence store yet)."""
    routing = routing or {}
    claims = list(report.verified_claims) + list(report.pending_claims)
    claims_by_id = {c.claim_id: c for c in claims}
    verified = list(report.verified_claims)
    unresolved = {u.get("conflict_id") for u in (canonical.arbitration_log or {}).get("unresolved_conflicts") or []
                  if isinstance(u, dict)}
    meta = canonical.profile_metadata or {}

    agents: Dict[str, Dict[str, Any]] = {}
    for aid in HANDOFF_AGENTS:
        status = report.agent_status.get(aid, "completed")
        agents[aid] = {
            "status": "unavailable" if status == "failed" else status,
            "unavailable_reason": "",
            "findings": [],
            "observations": {"rejected_claims": 0, "inference_claims": 0, "verified_claims": 0,
                             "coverage_ratio": getattr(report.coverage_summary.get(aid), "coverage_ratio", None)},
        }
        if status == "failed":
            agents[aid]["unavailable_reason"] = "business analysis unavailable: the agent failed in the business layer run"

    seen: set = set()
    for c in claims:
        if c.agent_id not in agents or c.verification_status == VerificationStatus.CONFLICTED:
            continue
        if c.verification_status == VerificationStatus.INSUFFICIENT_EVIDENCE or not c.evidence_ids:
            agents[c.agent_id]["observations"]["rejected_claims"] += 1  # nothing on the site supports it
            continue
        f = _claim_finding(c)
        if not f or (c.agent_id, f["statement"]) in seen:
            continue
        seen.add((c.agent_id, f["statement"]))
        agents[c.agent_id]["findings"].append(f)
        agents[c.agent_id]["observations"]["verified_claims" if f["label"] == "FACT" else "inference_claims"] += 1
    for r in report.rejected_claims:
        aid = r.get("agent_id") if isinstance(r, dict) else None
        if aid in agents:
            agents[aid]["observations"]["rejected_claims"] += 1

    for conf in report.conflicts:
        if conf.conflict_type == "claim_value_conflict":
            owner = next((claims_by_id[i].agent_id for i in conf.claim_ids if i in claims_by_id),
                         conf.parties[0] if conf.parties else AGENT_5)
        elif conf.conflict_type in _CROSS_AGENT_OWNER:
            if conf.conflict_id not in unresolved:
                continue  # Agent 5 resolved it with a rationale
            owner = _CROSS_AGENT_OWNER[conf.conflict_type]
        else:
            continue  # agent-output problems (dangling links, numeric "contact sales"): not a site finding
        agents.get(owner, agents[AGENT_5])["findings"].append(_conflict_finding(conf, claims_by_id))

    agents[AGENT_4]["findings"].extend(_unlabelled_price_findings(report))

    for spot in routing.get("crawl_blind_spots") or []:
        if not isinstance(spot, dict) or not spot.get("description"):
            continue
        agents[AGENT_0]["findings"].append(_finding(
            f"Audit blind spot: {spot['description']}", label="BLIND_SPOT", claim_type="fact", confidence=0.8,
            severity=_SEVERITY.get(str(spot.get("severity")), "LOW"),
            recommendation="Make this content crawlable as plain HTML so audits and AI assistants can read it.",
            basis="Detected deterministically from the crawl.", source="routing"))
    if routing.get("routing_degraded"):
        agents[AGENT_0]["status"] = "partial"
        agents[AGENT_0]["observations"]["routing_degraded"] = True

    agents[AGENT_5]["findings"][:0] = _profile_findings(canonical, verified)
    arb = meta.get("arbitration_status")
    if arb and arb != "ok":
        agents[AGENT_5]["status"] = "partial"
        agents[AGENT_5]["unavailable_reason"] = "strategist unavailable; profile assembled deterministically"
    if meta.get("arbitrated_by_fallback"):
        agents[AGENT_5]["observations"]["arbitrated_by_fallback"] = True

    return {
        "profile_version": canonical.profile_version, "audit_id": canonical.audit_id, "mode": canonical.mode,
        "reduced_confidence": canonical.reduced_confidence, "agents": agents, "evidence_map": {},
        "external_map": {},
    }


def materialize_evidence(handoff: Dict[str, Any], evidence_store: Any, wave0: Any,
                         external: Iterable[ExternalEvidenceItem] = ()) -> None:
    """Copy the cited Wave 0 / market evidence into the audit evidence store and attach its IDs.

    Report evidence links (and the ground-truth rubric) resolve IDs from the audit's own store, so
    each cited block is added once and every finding gets ``evidence_refs`` in that ID space.
    """
    by_id = {e.evidence_id: e for e in (getattr(wave0, "evidence_store", None) or [])}
    urls = {p.page_id: p.url for p in (getattr(wave0, "page_index", None) or [])}
    ext_by_id = {e.ext_ev_id: e for e in external}
    emap: Dict[str, str] = handoff.setdefault("evidence_map", {})
    xmap: Dict[str, str] = handoff.setdefault("external_map", {})
    for agent in handoff.get("agents", {}).values():
        for f in agent["findings"]:
            refs: List[str] = []
            for eid in f.get("evidence_ids") or []:
                if eid not in emap and eid in by_id and evidence_store is not None:
                    ev = by_id[eid]
                    stored = evidence_store.add_evidence(
                        source_type="page_section", analyzer="business_intelligence.wave0",
                        url=urls.get(ev.page_id), text=ev.content[:2000],
                        metadata={"bi_evidence_id": eid, "evidence_type": ev.evidence_type,
                                  "heading_path": getattr(ev, "heading_path", None)})
                    emap[eid] = stored.id
                if eid in emap:
                    refs.append(emap[eid])
            for xid in f.get("external_ids") or []:
                if xid not in xmap and xid in ext_by_id and evidence_store is not None:
                    item = ext_by_id[xid]
                    stored = evidence_store.add_evidence(
                        source_type="external", analyzer="business_intelligence.market", url=item.source_url,
                        text=(item.content or "")[:2000],
                        metadata={"bi_external_id": xid, "source_type": item.source_type})
                    xmap[xid] = stored.id
                if xid in xmap:
                    refs.append(xmap[xid])
            f["evidence_refs"] = list(dict.fromkeys(refs))
