"""
Stage 7b Deterministic Narrative Validator & Placeholder Hydrator

Enforces zero-fabrication guarantees across all 5 PDF + 5 PPTX AI narratives:
1. Canonical scorecard variable map (`{{score.overall}}`, `{{count.critical}}`, etc.) built
   strictly from the single Phase-6 scorecard + Critic-verified findings.
2. Raw-number guard: detects any digit/currency/percentage written by the LLM outside valid
   `{{placeholder}}` tokens. On final sanitization, removes offending sentences WHOLE
   (never leaving broken fragments like "improves by ." or "[metric not in evidence].").
3. Finding ID verification: verifies 100% of `cited_finding_ids` exist in the verified
   finding registry (excluding `held_from_executive` false positives).
4. Epistemic label preservation: preserves `UNKNOWN (Requires GA4)`, `NOT_MEASURED`, and
   `AI_INTERPRETATION` verbatim.
5. PPTX structural guard: enforces slide cap, `<= 4` bullets per slide, `<= 15` words/bullet.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Set, Tuple

from pydantic import BaseModel, Field

from app.core.config import settings
from app.domain.evidence.serializer import contains_python_object_repr
from app.domain.scoring.displayed_score import displayed_composite, rating_for_displayed

_PLACEHOLDER_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_.\-]+)\s*\}\}")
# Any raw digit, currency amount, percentage, or numeric multiplier outside placeholders
_RAW_DIGIT_RE = re.compile(
    r"(?:[\$₹€£¥]\s*\d|\b\d+(?:[.,]\d+)?\s*(?:%|x\b|times\b|hours?\b|days?\b|weeks?\b|months?\b|years?\b)?|\d)",
    re.IGNORECASE,
)
# Allowlist of non-metric domain tokens that legitimately contain digits (never fabricated business metrics)
_ALLOWED_DOMAIN_TOKENS = re.compile(
    r"\b(?:h[1-6]|http/[123]|https?|wcag\s*2(?:\.[012])?|ga4|b2b|b2c|d2c|b2g|iso\s*27001|soc\s*2|"
    r"sha-?256|utf-?8|html5|css3|tls\s*1\.[23]|aes-?256|json-ld|p[0-3]|7/30/90|30/60/90|"
    r"404|301|302|307|308|403|410|500|502|503|200|"
    r"580px|44px|40-60|5-second|6-question|8-dimension|10-step|"
    r"find_\d+|finding-[a-z]+-\d+|acc_wcag_[0-9_a-z]+|root_rc_[0-9_a-z]+|cro-\d+)\b",
    re.IGNORECASE,
)
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+|\n+")
_REQUIRED_LABELS = ("UNKNOWN (Requires GA4)", "NOT_MEASURED", "AI_INTERPRETATION")
_LEAKED_TOKEN_RE = re.compile(
    r"\[\[chapter_ref:[^\]]*\]\]|\[\s*\]|yourdomain\.com|Verified Brand Name|Epistemic Basis:\s*UNKNOWN|"
    r"\[metric not in evidence\]|\[ADD VERIFIED[^\]]*\]|\[INSERT[^\]]*\]|\[TBD\]|\[TODO[^\]]*\]|\[PLACEHOLDER[^\]]*\]",
    re.IGNORECASE,
)
# The model echoing a missing ID: "(evidence IDs null)", "(ev: none)".
_NULL_EVIDENCE_RE = re.compile(
    r"\s*\(\s*(?:evidence(?:\s+ids?)?|ev(?:_?ids?)?)\s*[:=]?\s*(?:null|none|n/?a|unavailable|missing)\s*\)",
    re.IGNORECASE,
)
_RELEASE_BLOCKING_RE = re.compile(
    r"\[metric not in evidence\]|\[\[chapter_ref:[^\]]*\]\]|\{\{[^}]*\}\}|\[\s*\]|"
    r"\[ADD VERIFIED[^\]]*\]|\[INSERT[^\]]*\]|\[TBD\]|\[TODO[^\]]*\]|\[PLACEHOLDER[^\]]*\]|"
    r"yourdomain\.com|Verified Brand Name|Epistemic Basis:\s*UNKNOWN",
    re.IGNORECASE,
)


def detect_release_blocking_tokens(text: Any) -> List[str]:
    """Detect release-blocking placeholders, unresolved tokens, empty citations, and Python object reprs."""
    if not text:
        return []
    raw = str(text)
    hits = [m.group(0) for m in _RELEASE_BLOCKING_RE.finditer(raw)]
    if contains_python_object_repr(raw):
        hits.append("PYTHON_OBJECT_REPR")
    return hits

# Universal site-wide over-generalization patterns rewritten when crawl is sampled
# or when a finding affects only a subset of inspected pages.
_UNIVERSAL_SCOPE_REWRITES: Tuple[Tuple[re.Pattern[str], str, str], ...] = (
    (re.compile(r"\buniversal(?:ly)?\s+across\s+the\s+(?:web)?site\b", re.IGNORECASE), "observed on affected inspected pages", "observed across the inspected sample"),
    (re.compile(r"\bacross\s+the\s+entire\s+(?:web)?site\b", re.IGNORECASE), "across the affected inspected pages", "across the inspected sample"),
    (re.compile(r"\bthe\s+entire\s+(?:web)?site\b", re.IGNORECASE), "the affected inspected pages", "the inspected sample"),
    (re.compile(r"\bthe\s+whole\s+(?:web)?site\b", re.IGNORECASE), "the affected inspected pages", "the inspected sample"),
    (re.compile(r"\bsite[- ]wide\b", re.IGNORECASE), "on affected inspected pages", "across the inspected sample"),
    (re.compile(r"\bevery\s+(?:single\s+)?page\b", re.IGNORECASE), "the affected inspected pages", "every inspected page"),
    (re.compile(r"\bnone\s+of\s+the\s+(?:site\s+|website\s+)?(?:pages|urls)\b", re.IGNORECASE), "none of the affected inspected pages", "none of the inspected pages"),
    (re.compile(r"\ball\s+(?:site\s+|website\s+)?(?:pages|urls)\b", re.IGNORECASE), "the affected inspected pages", "the inspected pages"),
)


def _match_case(original: str, replacement: str) -> str:
    if original and original[0].isupper() and replacement:
        return replacement[0].upper() + replacement[1:]
    return replacement


def enforce_scope_grounding(
    text: str,
    *,
    affected_count: Optional[int] = None,
    crawled_count: Optional[int] = None,
    discovered_count: Optional[int] = None,
) -> Tuple[str, int]:
    """Qualify universal/site-wide claims when evidence only covers a sample or subset of pages.

    Returns ``(grounded_text, rewrites_count)``. When ``crawled_count >= discovered_count``
    and the finding covers all crawled pages (or is audit-wide on a full crawl), universal
    phrasing is left untouched.
    """
    if not text:
        return "", 0
    is_partial_finding = (
        affected_count is not None
        and crawled_count is not None
        and crawled_count > 0
        and 0 < affected_count < crawled_count
    )
    is_sampled_crawl = (
        crawled_count is not None
        and discovered_count is not None
        and discovered_count > crawled_count
    )
    if not is_partial_finding and not is_sampled_crawl:
        return text, 0

    updated = text
    total_rewrites = 0
    for pattern, partial_rep, sample_rep in _UNIVERSAL_SCOPE_REWRITES:
        rep = partial_rep if is_partial_finding else sample_rep
        updated, count = pattern.subn(lambda m, r=rep: _match_case(m.group(0), r), updated)
        total_rewrites += count
    return updated, total_rewrites


def strip_leaked_tokens(text: str) -> str:
    """Remove leaked internal tokens, empty citation brackets, and forbidden placeholders."""
    if not text:
        return ""
    cleaned = _LEAKED_TOKEN_RE.sub("", str(text))
    cleaned = _NULL_EVIDENCE_RE.sub("", cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip()
    return cleaned


def verify_finding_ai_blocks(
    finding: Any,
    valid_evidence_ids: Optional[Set[str]] = None,
    *,
    expected_audit_id: Optional[str] = None,
    crawled_count: Optional[int] = None,
    discovered_count: Optional[int] = None,
) -> Dict[str, Any]:
    """Verify a finding's AI blocks (understanding, analysis, fix_prompt, connector_effect) against evidence.

    - Ensures at least one valid evidence ID backs the finding.
    - Enforces audit ownership when expected_audit_id is provided.
    - Strips leaked tokens/placeholders and enforces fix_prompt <= 60 words.
    - Enforces connector-off honesty: when needs_connector is set, removes ungrounded 'impact confirmed' claims.
    - Qualifies site-wide/universal claims when crawl is sampled or finding only affects a subset of pages.
    """
    issues: List[str] = []
    ev_ids: Set[str] = set()
    for key in ("evidence_ids", "evidence_refs"):
        vals = finding.get(key) if isinstance(finding, dict) else getattr(finding, key, None)
        if isinstance(vals, (list, tuple, set)):
            ev_ids.update(str(v).strip() for v in vals if v)
    for ev in ((finding.get("evidence") if isinstance(finding, dict) else getattr(finding, "evidence", None)) or []):
        eid = ev.get("evidence_id") if isinstance(ev, dict) else getattr(ev, "evidence_id", None)
        if eid:
            ev_ids.add(str(eid).strip())

    if not ev_ids:
        issues.append("missing_evidence_id")
    elif valid_evidence_ids is not None:
        invalid = sorted(ev_ids - valid_evidence_ids)
        if invalid:
            issues.append(f"unknown_evidence_ids:{','.join(invalid)}")

    def _get_f(k: str) -> Any:
        return finding.get(k) if isinstance(finding, dict) else getattr(finding, k, None)

    def _set_f(k: str, v: Any) -> None:
        if isinstance(finding, dict):
            finding[k] = v
        else:
            try:
                setattr(finding, k, v)
            except Exception:
                pass

    if expected_audit_id:
        f_audit = _get_f("audit_id") or _get_f("audit_run_id")
        if f_audit and str(f_audit).strip() != str(expected_audit_id).strip():
            issues.append(f"cross_audit_ownership_mismatch:{f_audit}")

    affected_urls = _get_f("affected_urls")
    affected_count = len(affected_urls) if isinstance(affected_urls, (list, tuple, set)) and affected_urls else None

    for field in ("ai_understanding", "ai_analysis", "fix_prompt"):
        raw = str(_get_f(field) or "").strip()
        if not raw:
            issues.append(f"empty_{field}")
            continue
        if contains_python_object_repr(raw):
            issues.append(f"python_object_repr:{field}")
        cleaned = strip_leaked_tokens(raw)
        if field in ("ai_understanding", "ai_analysis"):
            cleaned, scope_fixes = enforce_scope_grounding(
                cleaned,
                affected_count=affected_count,
                crawled_count=crawled_count,
                discovered_count=discovered_count,
            )
            if scope_fixes:
                issues.append(f"scope_overgeneralization_qualified:{field}:{scope_fixes}")
        if field == "fix_prompt":
            words = cleaned.split()
            if len(words) > 60:
                cleaned = " ".join(words[:60])
                issues.append("fix_prompt_truncated_to_60_words")
        _set_f(field, cleaned)

    ce = _get_f("connector_effect")
    if isinstance(ce, dict) and ce.get("needs_connector"):
        ana = str(_get_f("ai_analysis") or "")
        if re.search(r"\bimpact\s+confirmed\b", ana, re.IGNORECASE):
            ana = re.sub(r"\bimpact\s+confirmed\b", "impact unconfirmed without connector", ana, flags=re.IGNORECASE)
            _set_f("ai_analysis", ana)
            issues.append("connector_off_impact_claim_softened")

    blocking_prefixes = (
        "missing_evidence",
        "unknown_evidence",
        "cross_audit_ownership",
        "python_object_repr",
    )
    verified_state = "VERIFIED" if not any(i.startswith(blocking_prefixes) for i in issues) else "UNVERIFIED"
    _set_f("verified_state", verified_state)
    return {"verified_state": verified_state, "evidence_ids": sorted(ev_ids), "issues": issues}


class NarrativeValidationReport(BaseModel):
    passed: bool = True
    has_raw_digits: bool = False
    raw_digit_matches: List[str] = Field(default_factory=list)
    unknown_placeholders: List[str] = Field(default_factory=list)
    invalid_finding_ids: List[str] = Field(default_factory=list)
    release_blocking_tokens: List[str] = Field(default_factory=list)
    sentences_removed: int = 0
    scope_overgeneralizations_fixed: int = 0
    chapters_dropped: int = 0
    slides_dropped: int = 0
    bullets_trimmed: int = 0
    preserved_labels_found: List[str] = Field(default_factory=list)
    notes: List[str] = Field(default_factory=list)


def _extract_report_audit_id(report: Any) -> Optional[str]:
    for attr in ("audit_id", "analysis_id", "audit_run_id"):
        val = report.get(attr) if isinstance(report, dict) else getattr(report, attr, None)
        if val and str(val).strip():
            return str(val).strip()
    return None


def _extract_report_evidence_registry(report: Any) -> Tuple[Optional[Set[str]], Dict[str, Optional[str]]]:
    """Return (known_evidence_ids_or_None, evidence_id -> audit_id) when report carries a ledger/store."""
    known: Set[str] = set()
    ev_audit_map: Dict[str, Optional[str]] = {}
    has_registry = False

    ledger = report.get("evidence_ledger") if isinstance(report, dict) else getattr(report, "evidence_ledger", None)
    if isinstance(ledger, dict) and ledger:
        has_registry = True
        for k, v in ledger.items():
            eid = str(k).strip()
            if eid:
                known.add(eid)
                if isinstance(v, dict):
                    aid = v.get("audit_id") or v.get("audit_run_id")
                    ev_audit_map[eid] = str(aid).strip() if aid else None

    store = report.get("evidence_store") if isinstance(report, dict) else getattr(report, "evidence_store", None)
    if store is not None and hasattr(store, "get_all"):
        has_registry = True
        for ev in (store.get_all() or []):
            eid = str(getattr(ev, "id", None) or getattr(ev, "evidence_id", "") or "").strip()
            if eid:
                known.add(eid)
                aid = getattr(ev, "audit_run_id", None) or getattr(ev, "audit_id", None)
                ev_audit_map[eid] = str(aid).strip() if aid else None

    return (known if has_registry else None), ev_audit_map


def _finding_evidence_ids(f: Any) -> Tuple[Set[str], List[Any]]:
    ev_ids: Set[str] = set()
    for key in ("evidence_ids", "evidence_refs", "evidence_references"):
        vals = f.get(key) if isinstance(f, dict) else getattr(f, key, None)
        if isinstance(vals, (list, tuple, set)):
            ev_ids.update(str(v).strip() for v in vals if v and str(v).strip())
    ev_objs = list((f.get("evidence") if isinstance(f, dict) else getattr(f, "evidence", None)) or [])
    ev_ref_objs = list((f.get("evidence_ref_objects") if isinstance(f, dict) else getattr(f, "evidence_ref_objects", None)) or [])
    for ev in ev_objs + ev_ref_objs:
        eid = (
            ev.get("evidence_id") or ev.get("id") or ev.get("source_id")
            if isinstance(ev, dict)
            else getattr(ev, "evidence_id", None) or getattr(ev, "id", None) or getattr(ev, "source_id", None)
        )
        if eid and str(eid).strip():
            ev_ids.add(str(eid).strip())
    return ev_ids, ev_objs + ev_ref_objs


def verified_findings_for_reporting(report: Any) -> List[Any]:
    """Return findings eligible for publication ONLY after all 7 integrity gates pass:

    1. Finding ID validation.
    2. Evidence existence validation.
    3. Audit ownership validation.
    4. Evidence-reference validation (no dangling IDs against report ledger/store).
    5. Required rule validation (rule_id, algo_trace, or explicit deterministic provenance).
    6. Required critic review, where applicable (not held/rejected; critic-approved when required).
    7. Explicit verification-state validation (never inferred merely from finding_id existence).
    """
    report_audit_id = _extract_report_audit_id(report)
    known_ev_ids, ev_audit_map = _extract_report_evidence_registry(report)
    critic_required = bool(
        (report.get("critic_review_required") if isinstance(report, dict) else getattr(report, "critic_review_required", False))
        or (report.get("critic_ran") if isinstance(report, dict) else getattr(report, "critic_ran", False))
    )

    from app.report_finding_registry import canonicalize_report_findings

    raw_findings_seq = (report.get("findings") if isinstance(report, dict) else getattr(report, "findings", None)) or []
    findings_seq = canonicalize_report_findings(list(raw_findings_seq))
    out: List[Any] = []
    for f in findings_seq:
        def _gf(key: str, default: Any = None) -> Any:
            return f.get(key, default) if isinstance(f, dict) else getattr(f, key, default)

        # 1. Finding ID validation
        fid = str(_gf("finding_id", "") or _gf("canonical_finding_id", "") or "").strip()
        if not fid or detect_release_blocking_tokens(fid):
            continue

        # 2. Evidence existence validation
        ev_ids, ev_objs = _finding_evidence_ids(f)
        if not ev_ids and not ev_objs:
            continue

        # 3. Audit ownership validation (finding + attached evidence + ledger ownership)
        if report_audit_id:
            f_audit_id = _gf("audit_id") or _gf("audit_run_id")
            if f_audit_id and str(f_audit_id).strip() != report_audit_id:
                continue
            cross_audit = False
            for ev in ev_objs:
                ev_aid = (
                    ev.get("audit_id") or ev.get("audit_run_id")
                    if isinstance(ev, dict)
                    else getattr(ev, "audit_id", None) or getattr(ev, "audit_run_id", None)
                )
                if ev_aid and str(ev_aid).strip() != report_audit_id:
                    cross_audit = True
                    break
            if cross_audit:
                continue
            if any(ev_audit_map.get(eid) and ev_audit_map[eid] != report_audit_id for eid in ev_ids):
                continue

        # 4. Evidence-reference validation (no dangling IDs when ledger/store is present)
        if known_ev_ids is not None:
            if not ev_ids or not ev_ids.issubset(known_ev_ids):
                continue

        # 5. Required rule validation
        rule_id = str(_gf("rule_id", "") or "").strip()
        algo_trace = _gf("algo_trace") or []
        agent_id = str(_gf("agent_id", "") or "").strip()
        if not (rule_id or algo_trace or agent_id):
            continue
        if isinstance(algo_trace, list) and any(
            isinstance(t, dict) and str(t.get("status", "")).upper() in ("REJECTED", "INVALID", "ERROR")
            for t in algo_trace
        ):
            continue

        # 6. Required critic review, where applicable
        if bool(_gf("held_from_executive", False)):
            continue
        ver_status_raw = _gf("verification_status", "")
        ver_status = str(getattr(ver_status_raw, "value", ver_status_raw) or "").upper()
        if ver_status in ("REJECTED", "FAILED", "UNVERIFIED"):
            continue
        if critic_required and not bool(_gf("adversarial_reviewed", False)):
            continue

        # 7. Explicit verification-state validation (never inferred from finding_id)
        verified_state = str(_gf("verified_state", "") or "").strip().upper()
        if verified_state != "VERIFIED":
            continue

        out.append(f)
    return out


def build_scorecard_vars(report: Any) -> Dict[str, str]:
    """Build the single canonical placeholder dictionary from the Phase-6 scorecard & verified findings."""
    comp = displayed_composite(report)
    scores = getattr(report, "scores", None)
    honest = getattr(report, "honest_scores", None)
    geo = getattr(report, "geo_readiness", None)
    vis = getattr(report, "ai_visibility_scorecard", None)
    manifest = getattr(report, "crawl_manifest", None)
    telemetry = getattr(report, "telemetry", None)
    # Phase 1: every count placeholder comes from the canonical publishable set, the same
    # set the books print. The old gated set (verified_findings_for_reporting) was empty in
    # production because nothing sets verified_state=VERIFIED, which made every AI narrative
    # say "0 findings" next to a full register (RUN_43B3727E, G-03).
    from app.domain.canonical import canonical_counts, publishable_findings

    findings = publishable_findings(report)
    counts = canonical_counts(report, findings)

    def _fmt_score(val: Any) -> str:
        if val is None or isinstance(val, bool):
            return "NOT_MEASURED"
        try:
            return f"{int(round(float(val)))}/100"
        except Exception:
            return "NOT_MEASURED"

    from app.reports.snapshot_provenance import format_audit_execution_metadata
    snap = format_audit_execution_metadata(report)
    overall_val = snap.composite_score if snap.composite_score is not None else (comp if comp is not None else getattr(scores, "overall_score", None))
    grade_str, health_label = rating_for_displayed(overall_val)

    cat_scores = getattr(scores, "category_scores", None) or {}

    def _cat_score(keys: Tuple[str, ...]) -> Optional[float]:
        for k, v in cat_scores.items():
            k_up = str(getattr(k, "value", k)).upper()
            if any(target in k_up for target in keys):
                sc = getattr(v, "score", None) if not isinstance(v, dict) else v.get("score")
                if sc is not None:
                    return float(sc)
        return None

    sev_counts = dict(counts.by_severity)
    pillar_counts = {k.lower(): v for k, v in counts.by_owner.items()}
    pages_crawled = counts.pages_inspected
    pages_discovered = counts.urls_discovered
    is_sampled = pages_discovered > pages_crawled and pages_crawled > 0
    scope_phrase = (
        f"the {pages_crawled} inspected pages (out of {pages_discovered} discovered)"
        if is_sampled
        else f"all {pages_crawled} inspected pages"
    )
    sandbox = getattr(report, "dynamic_sandbox_evaluations", None) or []
    aeo_gaps = sum(1 for q in sandbox if not getattr(q, "is_answerable", False))
    patches_count = len(getattr(report, "code_patches", None) or [])

    live_vis_val = None
    if vis is not None and getattr(vis, "status", None) == "MEASURED" and getattr(vis, "citation_rate_pct", None) is not None:
        live_vis_val = getattr(vis, "citation_rate_pct", None)

    total_usd = float(getattr(telemetry, "estimated_cost_usd", 0.0) or 0.0) if telemetry else 0.0
    inr_rate = float(getattr(settings, "USD_TO_INR_RATE", 85.0) or 85.0)
    total_inr = total_usd * inr_rate
    per_page_inr = total_inr / max(1, pages_crawled)

    ga4_connected = False
    gp = getattr(report, "google_performance", None)
    if isinstance(gp, dict):
        ga4_state = str((gp.get("analytics") or {}).get("state") or "").upper()
        ga4_connected = ga4_state in ("CONNECTED", "MEASURED", "OK")

    return {
        "brand.name": str(getattr(getattr(report, "business_profile", None), "business_name", None) or getattr(report, "domain", "Website")),
        "brand.domain": str(getattr(report, "domain", "website")),
        "score.overall": _fmt_score(overall_val),
        "score.grade": grade_str,
        "score.health_label": health_label,
        "score.seo": _fmt_score(snap.score_for_section("seo")),
        "score.geo": _fmt_score(snap.score_for_section("geo")),
        "score.geo_readiness": _fmt_score(getattr(geo, "extractability_score", None) or snap.score_for_section("geo")),
        "score.aeo": _fmt_score(snap.score_for_section("aeo")),
        "score.cro": _fmt_score(snap.score_for_section("cro")),
        "score.human": _fmt_score(getattr(honest, "human_score", None)),
        "score.google": _fmt_score(getattr(honest, "google_score", None)),
        "score.ai_readiness": _fmt_score(getattr(honest, "ai_readiness_score", None)),
        "score.live_visibility": _fmt_score(live_vis_val),
        "count.total_findings": str(counts.findings),
        # Evidence-state counts. "Verified" means independently corroborated, nothing else.
        "count.verified_findings": str(counts.verified_findings),
        "count.observed_findings": str(counts.observed_findings),
        "count.unverified_findings": str(counts.findings - counts.verified_findings),
        "count.site_scope_findings": str(counts.site_scope),
        "count.affected_urls": str(counts.affected_urls),
        "count.critical": str(sev_counts["CRITICAL"]),
        "count.high": str(sev_counts["HIGH"]),
        "count.medium": str(sev_counts["MEDIUM"]),
        "count.low": str(sev_counts["LOW"]),
        "count.seo_findings": str(pillar_counts["seo"]),
        "count.geo_findings": str(pillar_counts["geo"]),
        "count.aeo_findings": str(pillar_counts["aeo"]),
        "count.cro_findings": str(pillar_counts["cro"]),
        "count.pages_crawled": str(pages_crawled),
        "count.pages_discovered": str(pages_discovered),
        "crawl.crawled": str(pages_crawled),
        "crawl.discovered": str(pages_discovered),
        "crawl.is_sampled": "true" if is_sampled else "false",
        "crawl.scope_phrase": scope_phrase,
        "count.aeo_questions": str(len(sandbox)) if sandbox else "NOT_MEASURED",
        "count.aeo_gaps": str(aeo_gaps) if sandbox else "NOT_MEASURED",
        "count.code_patches": str(patches_count),
        # The writer is shown the 7/30/90-day roadmap and counts its items; without these
        # keys every such sentence was stripped as an unknown placeholder.
        "count.roadmap_7_days": str(len(getattr(report, "roadmap_7_days", None) or [])),
        "count.roadmap_30_days": str(len(getattr(report, "roadmap_30_days", None) or [])),
        "count.roadmap_90_days": str(len(getattr(report, "roadmap_90_days", None) or [])),
        "cost.total_usd": f"${total_usd:.2f}",
        "cost.total_inr": f"₹{total_inr:.0f}",
        "cost.blended_per_page_inr": f"₹{per_page_inr:.1f}",
        "label.analytics": "MEASURED" if ga4_connected else "UNKNOWN (Requires GA4)",
        "label.not_measured": "NOT_MEASURED",
        "label.ai_interpretation": "AI_INTERPRETATION",
    }


def detect_raw_digits(text: str) -> List[str]:
    """Detect raw numeric tokens outside `{{placeholder}}` braces and non-metric domain tokens."""
    if not text:
        return []
    without_placeholders = _PLACEHOLDER_RE.sub(" ", text)
    without_domain = _ALLOWED_DOMAIN_TOKENS.sub(" ", without_placeholders)
    # Also allow finding IDs like find_001 or Q-001 if referenced inline
    without_ids = re.sub(r"\b(?:find|det|clm|ev|ext|Q)[_-][a-zA-Z0-9_-]+\b", " ", without_domain)
    return [m.group(0).strip() for m in _RAW_DIGIT_RE.finditer(without_ids)]


def _sanitize_and_hydrate_text(
    text: str,
    scorecard_vars: Dict[str, str],
    report: NarrativeValidationReport,
) -> str:
    """
    Validate placeholders & raw digits sentence-by-sentence, then hydrate.
    If a sentence contains raw ungrounded digits or an unresolved `{{placeholder}}`,
    the ENTIRE offending sentence is removed (never leaving broken fragments like "improves by .").
    """
    if not text or not text.strip():
        return ""

    kept_sentences: List[str] = []
    for raw_sent in _SENTENCE_SPLIT_RE.split(text.strip()):
        sent = raw_sent.strip()
        if not sent:
            continue

        # 1. Check unknown placeholders — remove sentence whole so pre-hydration tokens never leak
        bad_ph = [m.group(1) for m in _PLACEHOLDER_RE.finditer(sent) if m.group(1) not in scorecard_vars]
        if bad_ph:
            report.unknown_placeholders.extend(bad_ph)
            report.sentences_removed += 1
            continue

        # 1b. Check release-blocking placeholders, empty citations, or Python object reprs
        blocking = detect_release_blocking_tokens(_PLACEHOLDER_RE.sub(" ", sent))
        if blocking:
            report.release_blocking_tokens.extend(blocking)
            report.sentences_removed += 1
            continue

        # 2. Check raw digits outside placeholders — remove sentence whole (no partial "improves by .")
        raw_hits = detect_raw_digits(sent)
        if raw_hits:
            report.has_raw_digits = True
            report.raw_digit_matches.extend(raw_hits)
            report.sentences_removed += 1
            continue

        # 3. Hydrate all valid {{placeholders}} strictly from canonical scorecard_vars
        hydrated = _PLACEHOLDER_RE.sub(lambda m: scorecard_vars[m.group(1)], sent)
        # Double-check no unhydrated braces survived
        if "{{" in hydrated or "}}" in hydrated:
            report.sentences_removed += 1
            continue

        # 4. Qualify site-wide/universal claims when crawl is sampled
        if scorecard_vars.get("crawl.is_sampled") == "true":
            try:
                _crawled = int(scorecard_vars.get("crawl.crawled") or 0)
                _discovered = int(scorecard_vars.get("crawl.discovered") or 0)
            except ValueError:
                _crawled, _discovered = 0, 0
            hydrated, scope_fixes = enforce_scope_grounding(
                hydrated,
                crawled_count=_crawled,
                discovered_count=_discovered,
            )
            if scope_fixes:
                report.scope_overgeneralizations_fixed += scope_fixes

        for lbl in _REQUIRED_LABELS:
            if lbl in hydrated and lbl not in report.preserved_labels_found:
                report.preserved_labels_found.append(lbl)

        kept_sentences.append(hydrated)

    return " ".join(kept_sentences).strip()


def _trim_bullet_words(bullet: str, max_words: int = 15) -> Tuple[str, bool]:
    words = bullet.split()
    if len(words) <= max_words:
        return bullet, False
    return " ".join(words[:max_words]).rstrip(",;:") + ".", True


def inspect_bundle_for_raw_digits(bundle_dict: Dict[str, Any]) -> List[str]:
    """Pre-hydration scan used to trigger a single LLM retry if raw digits were written."""
    hits: List[str] = []
    hits.extend(detect_raw_digits(str(bundle_dict.get("executive_summary") or "")))
    for ch in (bundle_dict.get("chapters") or []):
        if isinstance(ch, dict):
            for field in ("title", "executive_takeaway", "body_md", "why_it_matters"):
                hits.extend(detect_raw_digits(str(ch.get(field) or "")))
    for sl in (bundle_dict.get("slides") or []):
        if isinstance(sl, dict):
            for field in ("title", "speaker_notes"):
                hits.extend(detect_raw_digits(str(sl.get(field) or "")))
            for b in (sl.get("bullets") or []):
                hits.extend(detect_raw_digits(str(b or "")))
    return hits


def validate_and_hydrate_bundle(
    bundle_dict: Dict[str, Any],
    *,
    verified_finding_ids: Set[str],
    scorecard_vars: Dict[str, str],
    max_slides: int = 20,
    max_bullets: int = 4,
    max_bullet_words: int = 15,
) -> Tuple[Dict[str, Any], NarrativeValidationReport]:
    """
    Deterministically validate, sanitize (whole-sentence removal on bad digits/placeholders),
    verify finding IDs, enforce PPTX limits, and hydrate all `{{placeholders}}`.
    """
    val = NarrativeValidationReport()
    out = dict(bundle_dict)
    out["executive_summary"] = _sanitize_and_hydrate_text(
        str(out.get("executive_summary") or ""), scorecard_vars, val
    )

    # Validate PDF chapters
    clean_chapters: List[Dict[str, Any]] = []
    for ch in (out.get("chapters") or []):
        if not isinstance(ch, dict):
            continue
        cited = [str(fid).strip() for fid in (ch.get("cited_finding_ids") or []) if str(fid).strip()]
        invalid = [fid for fid in cited if fid not in verified_finding_ids]
        valid_cited = [fid for fid in cited if fid in verified_finding_ids]
        if invalid:
            val.invalid_finding_ids.extend(invalid)
        # If chapter cited findings and NONE of them exist in verified registry, drop the chapter
        if cited and not valid_cited:
            val.chapters_dropped += 1
            continue
        # If verified findings exist in audit, require at least 1 valid cited finding ID per chapter
        if verified_finding_ids and not valid_cited:
            val.chapters_dropped += 1
            continue

        body_clean = _sanitize_and_hydrate_text(str(ch.get("body_md") or ""), scorecard_vars, val)
        takeaway_clean = _sanitize_and_hydrate_text(str(ch.get("executive_takeaway") or ""), scorecard_vars, val)
        why_clean = _sanitize_and_hydrate_text(str(ch.get("why_it_matters") or ""), scorecard_vars, val)
        title_clean = _sanitize_and_hydrate_text(str(ch.get("title") or ""), scorecard_vars, val) or str(ch.get("title") or "")

        if not body_clean and not takeaway_clean:
            val.chapters_dropped += 1
            continue

        clean_ch = dict(ch)
        clean_ch["title"] = title_clean
        clean_ch["executive_takeaway"] = takeaway_clean
        clean_ch["body_md"] = body_clean
        clean_ch["why_it_matters"] = why_clean
        clean_ch["cited_finding_ids"] = valid_cited
        clean_chapters.append(clean_ch)

    out["chapters"] = clean_chapters

    # Validate PPTX slides
    clean_slides: List[Dict[str, Any]] = []
    for sl in (out.get("slides") or [])[:max_slides]:
        if not isinstance(sl, dict):
            continue
        cited = [str(fid).strip() for fid in (sl.get("cited_finding_ids") or []) if str(fid).strip()]
        invalid = [fid for fid in cited if fid not in verified_finding_ids]
        valid_cited = [fid for fid in cited if fid in verified_finding_ids]
        if invalid:
            val.invalid_finding_ids.extend(invalid)
        if cited and not valid_cited:
            val.slides_dropped += 1
            continue
        if verified_finding_ids and not valid_cited:
            val.slides_dropped += 1
            continue

        clean_bullets: List[str] = []
        for raw_b in (sl.get("bullets") or [])[:max_bullets]:
            b_hyd = _sanitize_and_hydrate_text(str(raw_b or ""), scorecard_vars, val)
            if not b_hyd:
                continue
            b_trimmed, was_trimmed = _trim_bullet_words(b_hyd, max_words=max_bullet_words)
            if was_trimmed:
                val.bullets_trimmed += 1
            clean_bullets.append(b_trimmed)

        notes_hyd = _sanitize_and_hydrate_text(str(sl.get("speaker_notes") or ""), scorecard_vars, val)
        title_hyd = _sanitize_and_hydrate_text(str(sl.get("title") or ""), scorecard_vars, val) or str(sl.get("title") or "")

        if not clean_bullets and not notes_hyd:
            val.slides_dropped += 1
            continue

        clean_sl = dict(sl)
        clean_sl["title"] = title_hyd
        clean_sl["bullets"] = clean_bullets
        clean_sl["speaker_notes"] = notes_hyd
        clean_sl["cited_finding_ids"] = valid_cited
        clean_slides.append(clean_sl)

    out["slides"] = clean_slides
    # Final post-hydration scan: fail validation if ANY release-blocking placeholder survived
    for field_text in (
        [out.get("executive_summary", "")]
        + [
            str(ch.get(k) or "")
            for ch in clean_chapters
            for k in ("title", "executive_takeaway", "body_md", "why_it_matters")
        ]
        + [
            str(sl.get(k) or "")
            for sl in clean_slides
            for k in ("title", "speaker_notes")
        ]
        + [str(b or "") for sl in clean_slides for b in (sl.get("bullets") or [])]
    ):
        surviving = detect_release_blocking_tokens(field_text)
        if surviving:
            val.release_blocking_tokens.extend(surviving)

    val.passed = not (
        val.unknown_placeholders
        or val.invalid_finding_ids
        or val.release_blocking_tokens
    )
    out["validation_summary"] = val.model_dump()
    return out, val
