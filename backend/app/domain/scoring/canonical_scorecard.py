"""
Canonical Enterprise Scorecard Engine (see METHODOLOGY_VERSION)

Single source of truth for scoring, crawl coverage, and capability acceptance
across all 4 audit pillars (SEO, GEO, AEO, CRO) and all 5 PDF publications
(SEO, GEO, AEO, CRO, Complete Audit).

Enforces three separate enterprise scores:
1. Capability Completeness (0-100): whether required enterprise functionality
   exists AND passes its acceptance tests (disconnected/failing connectors fail).
2. Evidence Coverage (0-100): how much of the intended scope was actually
   measured, with explicit 5-stage crawl accounting
   (discovered -> crawled -> rendered -> inspected -> tested).
3. Optimization Effectiveness (0-100 or None / NOT_ENOUGH_DATA): whether
   implemented remediations or controlled experiments improved measured outcomes.

Zero-Fake-Evidence invariant:
- Unmeasured capabilities remain explicitly UNMEASURED (excluded from the
  health denominator; never coerced to 0 or 100).
- Disconnected or failing external providers never pass acceptance tests.
"""
from __future__ import annotations

import hashlib
import html
import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple
from pydantic import BaseModel, Field

# v4.1: own-measurement capabilities, International SEO (applicable only with hreflang),
# NOT_APPLICABLE leaves the denominator, affected URLs and data source per capability.
# v4.2: GEO split into ten independent capabilities (§4.6); no readiness composite fallback.
# v4.3: AEO scored per buyer question (§5.5); brand-level GEO rates are not reused in AEO.
# v4.4: CRO from the conversion lab (§6): axe-core, conversion paths, browser interactions, four-state forms.
METHODOLOGY_VERSION = "dristik_enterprise_v4.4"

from app.domain.scoring.geo_capabilities import geo_capabilities  # noqa: E402
from app.domain.scoring.aeo_capabilities import aeo_capabilities  # noqa: E402
from app.domain.scoring.cro_capabilities import cro_capabilities  # noqa: E402

PILLAR_WEIGHTS: Dict[str, float] = {
    "SEO": 25.0,
    "GEO": 25.0,
    "AEO": 25.0,
    "CRO": 25.0,
}

# Capability weights inside each pillar (each pillar sums to 100.0)
PILLAR_CAPABILITY_WEIGHTS: Dict[str, Dict[str, float]] = {
    "SEO": {
        "technical_seo": 15.0,
        "crawling_and_indexation": 15.0,
        "on_page_seo": 10.0,
        "content_intelligence": 10.0,
        "structured_data": 10.0,
        "internal_linking": 10.0,
        "performance": 10.0,
        "backlink_intelligence": 5.0,
        "international_seo": 5.0,  # NOT_APPLICABLE (excluded) on single-locale sites
        "search_analytics": 5.0,
        "historical_and_verification": 5.0,
    },
    # GEO §4.6: ten independent scores. Readiness (the first seven) and observed
    # visibility (live retrieval, citation quality) are separate capabilities, and
    # entity consistency (entity_intelligence) is separate from external authority.
    "GEO": {
        "entity_intelligence": 15.0,      # entity clarity / cross-surface consistency
        "claim_verifiability": 10.0,
        "knowledge_coverage": 10.0,
        "content_extractability": 10.0,
        "citation_readiness": 10.0,
        "geo_structured_data": 10.0,
        "ai_crawler_access": 10.0,        # AI crawler accessibility
        "source_authority": 10.0,         # external authority (connector only)
        "ai_retrieval_testing": 10.0,     # live retrieval visibility
        "citation_quality": 5.0,
    },
    # AEO §5.5: question coverage, classification, answer quality and structure (on-site),
    # then search, AI answer, citation and accuracy measurements (each only when measured).
    "AEO": {
        "question_universe": 15.0,          # on-site coverage of the buyer question universe
        "prompt_classification": 5.0,
        "answer_quality": 15.0,
        "answer_structure": 10.0,
        "search_answer_visibility": 10.0,   # Search Console only
        "ai_answer_visibility": 15.0,       # buyer questions asked live, verbatim
        "citation_extraction": 10.0,
        "answer_accuracy": 10.0,
        "ai_referral_analytics": 5.0,
        "historical_citation_persistence": 5.0,
    },
    # CRO §6: what the conversion lab and analytics actually measured.
    "CRO": {
        "accessibility_automated": 10.0,
        "ux_intelligence": 10.0,
        "conversion_paths": 15.0,
        "interactive_testing": 10.0,
        "form_intelligence": 10.0,
        "mobile_intelligence": 5.0,
        "funnel_analytics": 15.0,
        "revenue_attribution": 5.0,
        "session_replay": 5.0,
        "heatmaps": 5.0,
        "ab_experiments": 5.0,
        "remediation_and_verification": 5.0,
    },
}


def _esc(val: Any) -> str:
    return html.escape("" if val is None else str(val), quote=True)


def _get(obj: Any, key: str, default: Any = None) -> Any:
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _valid_score(val: Any) -> Optional[float]:
    if isinstance(val, bool) or val is None:
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    if num != num:  # NaN
        return None
    return round(max(0.0, min(100.0, num)), 1)


# --------------------------------------------------------------------------- #
# Per-capability measurements (Phase 2, blueprint §2.3)
#
# Each capability is scored ONLY from its own measurement. A score borrowed from another
# capability (the old seo_tech -> crawling/internal-linking, cro_score -> forms/mobile)
# counts one observation several times and hides what was not measured. When the
# capability's own data is absent the capability is UNMEASURED and leaves the denominator.
# Every function returns (score | None, evidence_count, formula).
# --------------------------------------------------------------------------- #

CAPABILITY_FORMULAS: Dict[str, str] = {
    "crawling_and_indexation": "indexable URLs / evaluated URLs x 100 (indexation rollup)",
    "internal_linking": "URLs within 3 clicks / analysed URLs x 100, x (1 - orphan share)",
    "accessibility_automated": "100 - 4 x impact-weighted axe-core rule violations (critical 4, serious 3, moderate 2, minor 1)",
    "ux_intelligence": "measured UX category score",
    "conversion_paths": "mean pass rate of the ten conversion-path dimensions over discovered conversion actions",
    "interactive_testing": "browser interactions that worked / browser interactions tested",
    "funnel_analytics": "funnel stages measured by analytics / 4 (measurement coverage, not conversion performance)",
    "revenue_attribution": "GA4 revenue attribution dimensions available (channel, device, landing page) / 3, only when revenue is tracked",
    "form_intelligence": "per lead form: visible, operable, submit response, labels, input types; static friction only when the lab did not run",
    "mobile_intelligence": "mean of: share of crawled pages with a device-width viewport meta; share of forms with mobile keyboards",
    "content_extractability": "GEO content_extractability dimension (never the readiness composite)",
    "international_seo": "pages with valid, reciprocal hreflang / pages with hreflang x 100 (x-default required)",
    "entity_intelligence": "GEO entity_clarity dimension",
    "ai_crawler_access": "GEO ai_crawler_accessibility / retrieval_accessibility dimension",
    "claim_verifiability": "GEO factual_grounding dimension: claims traceable to on-site evidence",
    "knowledge_coverage": "GEO answerability dimension: share of the question graph answered on-site",
    "citation_readiness": "mean citation-passage score over inspectable passages (specificity, directness, self-containment, attribution)",
    "geo_structured_data": "GEO structured_data_quality dimension (entity graph completeness and grounding)",
    "source_authority": "vendor authority metric, only when the external authority connector returned MEASURED",
    "ai_retrieval_testing": "mean of brand mention rate and first-party citation rate over successful live answers (query, answer, citations and timestamp recorded)",
    "citation_quality": "cited first-party URLs whose page supports the answer / cited first-party URLs checked",
}


def measure_indexation(report: Any) -> Tuple[Optional[float], int, str]:
    idx = _get(report, "indexation_intelligence")
    total = int(_get(idx, "total_pages_evaluated", 0) or 0)
    if total <= 0:
        return None, 0, "No indexation evaluation recorded."
    indexable = int(_get(idx, "indexable_count", 0) or 0)
    return _valid_score(indexable / total * 100.0), total, f"{indexable}/{total} evaluated URLs indexable."


def measure_internal_linking(report: Any) -> Tuple[Optional[float], int, str]:
    cd = _get(report, "click_depth")
    total = int(_get(cd, "total_pages_analyzed", 0) or 0)
    if total <= 1:
        return None, total, "Click-depth analysis needs at least two linked URLs."
    deep = int(_get(cd, "depth_4_plus_count", 0) or 0)
    share = (total - deep) / total
    lg = _get(_get(report, "seo_intelligence"), "link_graph")
    if lg is not None and _get(lg, "measured"):
        # Link graph among crawled pages: orphans and pages reached only through site-wide navigation.
        n = max(1, int(_get(lg, "pages", 0) or total))
        orphans = len(_get(lg, "orphans", []) or [])
        weak = len(_get(lg, "weakly_connected", []) or [])
        score = share * (1.0 - orphans / n) * (1.0 - 0.5 * weak / n) * 100.0
        return _valid_score(score), total, (
            f"{total - deep}/{total} URLs within 3 clicks; {orphans} orphan and {weak} navigation-only "
            f"(no in-content links) of {n} crawled pages."
        )
    orphan = _get(report, "orphan_pages")
    orphan_status = str(_get(orphan, "status", "") or "").upper()
    orphan_measured = orphan is not None and orphan_status not in ("UNMEASURED", "NOT_MEASURED") and bool(
        _get(orphan, "total_sitemap_urls", 0) or _get(orphan, "link_graph_edges", 0)
    )
    if not orphan_measured:
        return _valid_score(share * 100.0), total, (
            f"{total - deep}/{total} URLs within 3 clicks. Orphan and contextual-link analysis not measured "
            "(no sitemap or link graph); score reflects click depth only."
        )
    orphan_pct = float(_get(orphan, "orphan_percentage", 0.0) or 0.0)
    score = share * (1.0 - max(0.0, min(100.0, orphan_pct)) / 100.0) * 100.0
    return _valid_score(score), total, f"{total - deep}/{total} URLs within 3 clicks; orphan share {orphan_pct:.1f}%."


def measure_accessibility(report: Any, ux_score: Optional[float]) -> Tuple[Optional[float], int, str]:
    parts: List[float] = []
    notes: List[str] = []
    w = _get(report, "wcag_audit")
    checks = int(_get(w, "total_checks_performed", 0) or 0)
    if checks > 0:
        comp = _valid_score(_get(w, "compliance_score"))
        if comp is not None:
            parts.append(comp)
            notes.append(f"WCAG automated compliance {comp:.1f} over {checks} checks")
    if ux_score is not None:
        parts.append(ux_score)
        notes.append(f"UX score {ux_score:.1f}")
    if not parts:
        return None, 0, "No UX or automated accessibility measurement recorded."
    return _valid_score(sum(parts) / len(parts)), checks, "; ".join(notes) + "."


def measure_forms(report: Any) -> Tuple[Optional[float], int, str]:
    fa = _get(report, "form_audit")
    n = int(_get(fa, "total_forms_detected", 0) or 0)
    if n <= 0:
        return None, 0, "No forms detected, so form quality was not measured."
    friction = float(_get(fa, "friction_score", 0.0) or 0.0)
    return _valid_score(100.0 - friction), n, f"{n} form(s); friction score {friction:.1f}."


def measure_mobile(report: Any) -> Tuple[Optional[float], int, str]:
    manifest = _get(report, "crawl_manifest")
    pages = list(_get(manifest, "pages", None) or [])
    parts: List[float] = []
    notes: List[str] = []
    observed = [p for p in pages if _get(p, "viewport", None) is not None]
    if observed:
        ok = sum(1 for p in observed if "device-width" in str(_get(p, "viewport", "")).lower())
        parts.append(ok / len(observed) * 100.0)
        notes.append(f"{ok}/{len(observed)} pages declare a device-width viewport")
    fa = _get(report, "form_audit")
    n_forms = int(_get(fa, "total_forms_detected", 0) or 0)
    if n_forms > 0:
        mk = int(_get(fa, "forms_with_mobile_keyboards", 0) or 0)
        parts.append(min(mk, n_forms) / n_forms * 100.0)
        notes.append(f"{mk}/{n_forms} forms trigger mobile keyboards")
    if not parts:
        return None, 0, "No mobile viewport or mobile form measurement recorded."
    return _valid_score(sum(parts) / len(parts)), len(observed) + n_forms, "; ".join(notes) + "."


def measure_international(report: Any) -> Tuple[Optional[float], str, str]:
    """(score, status, note). NOT_APPLICABLE when the site declares no hreflang."""
    intl = _get(report, "international_seo")
    if intl is None:
        return None, "UNMEASURED", "International SEO audit did not run."
    n = int(_get(intl, "total_pages_with_hreflang", 0) or 0)
    if n == 0 and not _get(intl, "is_multilingual", False):
        return None, "NOT_APPLICABLE", "No hreflang annotations: single-locale site; excluded from the denominator."
    issues = list(_get(intl, "issues", []) or [])
    bad_pages = {str(_get(i, "url", "") or _get(i, "page_url", "") or idx) for idx, i in enumerate(issues)}
    score = max(0.0, (n - min(len(bad_pages), n)) / max(n, 1) * 100.0)
    if not _get(intl, "has_x_default", False):
        score = min(score, 90.0)
    return _valid_score(score), "MEASURED", f"{n} page(s) with hreflang; {len(issues)} validation issue(s); x-default {'present' if _get(intl, 'has_x_default') else 'missing'}."


# Finding category -> capability, for per-capability affected-URL counts (§3.4).
_CATEGORY_TO_CAPABILITY = {
    "TECHNICAL_SEO": "technical_seo", "ON_PAGE_SEO": "on_page_seo", "CONTENT": "content_intelligence",
    "SCHEMA": "structured_data", "PERFORMANCE": "performance", "UX_CONVERSION": "conversion_paths",
    "GEO": "content_extractability", "AI_SEARCH": "content_extractability",
}


def affected_urls_by_capability(report: Any) -> Dict[str, int]:
    try:
        from app.domain.canonical import publishable_findings
        items = publishable_findings(report)
    except Exception:
        return {}
    urls: Dict[str, set] = {}
    for p in items:
        cat = str(getattr(_get(p.raw, "category"), "value", _get(p.raw, "category")) or "").upper()
        cap = _CATEGORY_TO_CAPABILITY.get(cat)
        title = str(_get(p.raw, "title", "") or "").lower()
        if "hreflang" in title:
            cap = "international_seo"
        elif "canonical" in title or "noindex" in title or "robots" in title or "indexab" in title:
            cap = "crawling_and_indexation"
        elif "internal link" in title or "orphan" in title or "click depth" in title:
            cap = "internal_linking"
        if cap and p.scope != "site":
            urls.setdefault(cap, set()).update(u.rstrip("/").lower() for u in p.affected_urls)
    return {k: len(v) for k, v in urls.items()}


def core_web_vitals_measured(report: Any) -> Tuple[bool, str]:
    """True when field (CrUX) or lab LCP/INP/CLS exists, not just TTFB (blueprint §3.3)."""
    ledger = _get(report, "evidence_ledger") or {}
    if isinstance(ledger, dict) and any(str(_get(v, "analyzer", "")).lower() == "crux" for v in ledger.values()):
        return True, "Field Core Web Vitals from Chrome UX Report."
    pages = list(_get(_get(report, "crawl_manifest"), "pages", None) or [])
    for p in pages:
        if any(_get(p, k) is not None for k in ("lcp_ms", "inp_ms", "cls_score", "p75_lcp_ms")):
            return True, "Lab Core Web Vitals (LCP/INP/CLS) measured."
        lab = _get(p, "lab_performance")
        if lab and any(_get(lab, k) is not None for k in ("lcp_ms", "cls", "cls_score", "tbt_ms", "inp_ms")):
            return True, "Lab Core Web Vitals (LCP/INP/CLS) measured."
    return False, "TTFB/server timing only; field Core Web Vitals (LCP, INP, CLS) were not measured."


def _connection_only_status(connected: bool) -> str:
    """Connection proves availability, not measurement or performance."""
    return "CONNECTED_NOT_MEASURED" if connected else "NOT_CONNECTED"


class CrawlCoverageFunnel(BaseModel):
    """Explicit 5-stage URL accounting — discovering 505 URLs never implies 505 audited."""
    discovered_urls: int = 0
    crawled_urls: int = 0
    rendered_urls: int = 0
    inspected_urls: int = 0
    tested_urls: int = 0
    coverage_pct: float = 0.0
    scope_label: str = "UNMEASURED"

    def compute_coverage(self) -> "CrawlCoverageFunnel":
        denom = max(self.discovered_urls, self.crawled_urls, self.inspected_urls, 0)
        if denom == 0:
            self.coverage_pct = 0.0
            self.scope_label = "NO_URLS_MEASURED"
            return self
        audited = self.inspected_urls or self.crawled_urls
        self.coverage_pct = round(min(100.0, (audited / denom) * 100.0), 1)
        if self.coverage_pct >= 90.0:
            self.scope_label = "FULL_SITE_COVERAGE"
        elif self.coverage_pct >= 25.0:
            self.scope_label = "PARTIAL_SITE_COVERAGE"
        else:
            self.scope_label = "SAMPLED_AUDIT"
        return self


class CapabilityAssessment(BaseModel):
    capability_id: str
    pillar: str
    weight: float
    status: str = "UNMEASURED"  # MEASURED | PARTIAL | NOT_CONNECTED | FAILED | UNMEASURED
    acceptance_passed: bool = False
    measured_score: Optional[float] = None  # 0-100 only when MEASURED/PARTIAL
    provider: Optional[str] = None
    evidence_count: int = 0
    note: str = ""
    formula: str = ""  # how measured_score was computed (published with the score)
    data_source: str = "crawler"  # crawler | gsc | crux | provider | live_engine | analytics
    affected_urls: int = 0        # distinct URLs referenced by findings mapped to this capability


def score_confidence(measured_weight_pct: float, url_coverage_pct: float) -> str:
    """Confidence band for a score, from how much of it was measured and over how many URLs.

    HIGH   >= 70% of capability weight measured and >= 90% of discovered URLs inspected
    MEDIUM >= 40% of capability weight measured and >= 25% of discovered URLs inspected
    LOW    anything less. A score is never shown without its band.
    """
    if measured_weight_pct >= 70.0 and url_coverage_pct >= 90.0:
        return "HIGH"
    if measured_weight_pct >= 40.0 and url_coverage_pct >= 25.0:
        return "MEDIUM"
    return "LOW"


class PillarCanonicalScore(BaseModel):
    pillar: str
    pillar_weight: float
    capability_completeness_score: float = 0.0
    evidence_coverage_score: float = 0.0
    measured_health_score: Optional[float] = None
    measured_capabilities: int = 0
    total_capabilities: int = 0
    status: str = "UNMEASURED"  # MEASURED | PARTIAL | UNMEASURED
    capabilities: List[CapabilityAssessment] = Field(default_factory=list)
    # Published denominator: health = sum(score x weight) / measured_weight over measured capabilities only.
    measured_weight: float = 0.0
    total_weight: float = 100.0
    unmeasured_capabilities: List[str] = Field(default_factory=list)
    confidence: str = "LOW"  # HIGH | MEDIUM | LOW (see score_confidence)


class CanonicalEnterpriseScorecard(BaseModel):
    audit_run_id: str
    domain: str
    methodology_version: str = METHODOLOGY_VERSION
    generated_at_utc: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )

    # The 3 separated enterprise scores
    capability_completeness_score: float = 0.0
    evidence_coverage_score: float = 0.0
    optimization_effectiveness_score: Optional[float] = None
    optimization_effectiveness_status: str = "NOT_ENOUGH_DATA"  # MEASURED | NOT_ENOUGH_DATA

    # Measured health composite (computed strictly across measured pillars only)
    composite_health_score: Optional[float] = None
    composite_grade: str = "UNGRADED"

    crawl_coverage: CrawlCoverageFunnel = Field(default_factory=CrawlCoverageFunnel)
    pillars: Dict[str, PillarCanonicalScore] = Field(default_factory=dict)
    disclosures: List[str] = Field(default_factory=list)
    score_basis: str = "SAMPLE"  # SAMPLE | FULL_SITE: whether scores describe a sample or the whole site
    composite_confidence: str = "LOW"
    composite_formula: str = (
        "sum(pillar health x pillar weight) / sum(weights of pillars with a measured health score)"
    )
    scorecard_sha256: str = ""

    def seal(self) -> "CanonicalEnterpriseScorecard":
        payload = self.model_dump(exclude={"scorecard_sha256", "generated_at_utc"})
        raw = json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
        self.scorecard_sha256 = hashlib.sha256(raw).hexdigest()
        return self


def _grade(score: Optional[float], coverage_pct: float) -> str:
    if score is None or coverage_pct <= 0.0:
        return "UNGRADED"
    from app.domain.scoring.grades import letter_grade
    return letter_grade(score)


class CanonicalScorecardEngine:
    """Computes one immutable, versioned enterprise scorecard for an audit run."""

    @classmethod
    def compute(
        cls,
        *,
        audit_run_id: str,
        domain: str,
        crawl_coverage: CrawlCoverageFunnel,
        capability_inputs: Sequence[CapabilityAssessment],
        verified_remediations_passed: int = 0,
        verified_remediations_total: int = 0,
        winning_experiments_count: int = 0,
        concluded_experiments_count: int = 0,
    ) -> CanonicalEnterpriseScorecard:
        crawl_coverage.compute_coverage()
        by_pillar_cap: Dict[str, Dict[str, CapabilityAssessment]] = {
            p: {} for p in PILLAR_WEIGHTS
        }
        for cap in capability_inputs:
            p = cap.pillar.upper()
            if p in by_pillar_cap:
                by_pillar_cap[p][cap.capability_id] = cap

        pillars: Dict[str, PillarCanonicalScore] = {}
        disclosures: List[str] = []

        weighted_cap_complete = 0.0
        weighted_ev_cov = 0.0
        measured_health_num = 0.0
        measured_health_den = 0.0

        for pillar, p_weight in PILLAR_WEIGHTS.items():
            cap_weights = PILLAR_CAPABILITY_WEIGHTS[pillar]
            resolved_caps: List[CapabilityAssessment] = []
            passed_weight = 0.0
            measured_weight = 0.0
            health_num = 0.0
            health_den = 0.0
            measured_cnt = 0

            for cap_id, c_weight in cap_weights.items():
                provided = by_pillar_cap[pillar].get(cap_id)
                if provided is None:
                    cap = CapabilityAssessment(
                        capability_id=cap_id,
                        pillar=pillar,
                        weight=c_weight,
                        status="UNMEASURED",
                        acceptance_passed=False,
                        measured_score=None,
                        note="Capability not executed or connector not configured.",
                    )
                else:
                    # Disconnected or failed integrations can NEVER pass acceptance
                    st = str(provided.status or "UNMEASURED").upper()
                    passed = bool(provided.acceptance_passed) and st in {"MEASURED", "PARTIAL"}
                    m_score = _valid_score(provided.measured_score) if st in {"MEASURED", "PARTIAL"} else None
                    cap = CapabilityAssessment(
                        capability_id=cap_id,
                        pillar=pillar,
                        weight=c_weight,
                        status=st,
                        acceptance_passed=passed,
                        measured_score=m_score,
                        provider=provided.provider,
                        evidence_count=max(0, int(provided.evidence_count or 0)),
                        note=provided.note,
                        formula=provided.formula or CAPABILITY_FORMULAS.get(cap_id, ""),
                        data_source=provided.data_source,
                        affected_urls=provided.affected_urls,
                    )

                resolved_caps.append(cap)
                if cap.acceptance_passed:
                    passed_weight += c_weight
                if cap.status in {"MEASURED", "PARTIAL"} and cap.measured_score is not None:
                    measured_cnt += 1
                    measured_weight += c_weight
                    health_num += cap.measured_score * c_weight
                    health_den += c_weight
                elif cap.status in {"NOT_CONNECTED", "FAILED"}:
                    disclosures.append(
                        f"{pillar}.{cap_id}: {cap.status} ({cap.note or 'provider unavailable'})"
                    )

            # NOT_APPLICABLE capabilities (e.g. International SEO on a single-locale site) leave
            # the denominator entirely, both for completeness and coverage.
            total_w = sum(c.weight for c in resolved_caps if c.status != "NOT_APPLICABLE") or 100.0
            p_cap_complete = round((passed_weight / total_w) * 100.0, 1)
            p_ev_cov = round((measured_weight / total_w) * 100.0, 1)
            p_health = round(health_num / health_den, 1) if health_den > 0 else None
            if measured_cnt == 0:
                p_status = "UNMEASURED"
            elif measured_cnt == len([c for c in resolved_caps if c.status != "NOT_APPLICABLE"]):
                p_status = "MEASURED"
            else:
                p_status = "PARTIAL"

            # Strict Zero-Fake rule: AEO requires live answer engine execution to produce a measured health score
            if pillar == "AEO":
                has_live_exec = any(
                    c.capability_id in ("multi_engine_execution", "citation_extraction") and c.status == "MEASURED"
                    for c in resolved_caps
                )
                if not has_live_exec:
                    p_health = None
                    p_status = "UNMEASURED"
                    disclosures.append("AEO: Live answer engines not queried; overall AEO health score is UNMEASURED.")

            pillars[pillar] = PillarCanonicalScore(
                pillar=pillar,
                pillar_weight=p_weight,
                capability_completeness_score=p_cap_complete,
                evidence_coverage_score=p_ev_cov,
                measured_health_score=p_health,
                measured_capabilities=measured_cnt,
                total_capabilities=len(cap_weights),
                status=p_status,
                capabilities=resolved_caps,
                measured_weight=round(measured_weight, 1),
                total_weight=round(total_w, 1),
                unmeasured_capabilities=[
                    c.capability_id for c in resolved_caps
                    if c.status != "NOT_APPLICABLE" and not (c.status in {"MEASURED", "PARTIAL"} and c.measured_score is not None)
                ],
                confidence=score_confidence(p_ev_cov, crawl_coverage.coverage_pct) if p_health is not None else "LOW",
            )

            weighted_cap_complete += p_cap_complete * (p_weight / 100.0)
            weighted_ev_cov += p_ev_cov * (p_weight / 100.0)
            if p_health is not None:
                measured_health_num += p_health * p_weight
                measured_health_den += p_weight

        # Optimization effectiveness: only scored when actual post-change outcomes exist
        opt_eff: Optional[float] = None
        opt_status = "NOT_ENOUGH_DATA"
        eff_parts: List[float] = []
        if verified_remediations_total > 0:
            eff_parts.append((verified_remediations_passed / verified_remediations_total) * 100.0)
        if concluded_experiments_count > 0:
            eff_parts.append((winning_experiments_count / concluded_experiments_count) * 100.0)
        if eff_parts:
            opt_eff = round(sum(eff_parts) / len(eff_parts), 1)
            opt_status = "MEASURED"
        else:
            disclosures.append(
                "Optimization Effectiveness is NOT_ENOUGH_DATA: no verified remediations or concluded A/B experiments recorded yet."
            )

        if crawl_coverage.discovered_urls > 0 and crawl_coverage.coverage_pct < 90.0:
            disclosures.append(
                f"Crawl scope disclosure: {crawl_coverage.inspected_urls or crawl_coverage.crawled_urls} of "
                f"{crawl_coverage.discovered_urls} discovered URLs inspected ({crawl_coverage.coverage_pct:.1f}% coverage)."
            )

        composite_health = round(measured_health_num / measured_health_den, 1) if measured_health_den > 0 else None
        ev_cov_overall = round(weighted_ev_cov, 1)

        card = CanonicalEnterpriseScorecard(
            audit_run_id=audit_run_id,
            domain=domain,
            capability_completeness_score=round(weighted_cap_complete, 1),
            evidence_coverage_score=ev_cov_overall,
            optimization_effectiveness_score=opt_eff,
            optimization_effectiveness_status=opt_status,
            composite_health_score=composite_health,
            composite_grade=_grade(composite_health, ev_cov_overall),
            crawl_coverage=crawl_coverage,
            pillars=pillars,
            disclosures=disclosures,
            score_basis="FULL_SITE" if crawl_coverage.coverage_pct >= 90.0 else "SAMPLE",
            composite_confidence=(
                score_confidence(ev_cov_overall, crawl_coverage.coverage_pct) if composite_health is not None else "LOW"
            ),
        )
        return card.seal()

    @classmethod
    def evaluate_from_report(cls, report: Any, *, force_recompute: bool = False) -> CanonicalEnterpriseScorecard:
        """Deterministically builds the canonical scorecard from any sealed ExecutiveReport or dict."""
        if not force_recompute:
            cached = getattr(report, "_canonical_enterprise_scorecard", None)
            if isinstance(cached, CanonicalEnterpriseScorecard):
                return cached
            existing_payload = _get(report, "canonical_scorecard")
            if isinstance(existing_payload, CanonicalEnterpriseScorecard):
                return existing_payload
            if isinstance(existing_payload, dict) and existing_payload.get("methodology_version") == METHODOLOGY_VERSION:
                try:
                    hydrated = CanonicalEnterpriseScorecard.model_validate(existing_payload)
                    try:
                        object.__setattr__(report, "_canonical_enterprise_scorecard", hydrated)
                    except Exception:
                        pass
                    return hydrated
                except Exception:
                    pass

        audit_run_id = str(
            _get(report, "analysis_id")
            or _get(report, "audit_id")
            or _get(report, "run_id")
            or "run_unknown"
        )
        domain = str(_get(report, "domain") or _get(report, "website_url") or "unspecified")

        manifest = _get(report, "crawl_manifest")
        pages = list(_get(manifest, "pages", None) or _get(report, "page_reports", None) or [])
        crawled = len(pages)
        discovered = int(_get(manifest, "total_pages_discovered", 0) or _get(report, "discovered_urls_count", 0) or crawled)
        rendered = sum(1 for p in pages if _get(p, "rendered_dom") or _get(p, "screenshot_path") or _get(p, "has_browser_render"))
        inspected = crawled
        tested = int(_get(report, "tested_urls_count", 0) or sum(1 for p in pages if _get(p, "interaction_tests") or _get(p, "lighthouse_score") is not None))

        funnel = CrawlCoverageFunnel(
            discovered_urls=max(discovered, crawled),
            crawled_urls=crawled,
            rendered_urls=rendered,
            inspected_urls=inspected,
            tested_urls=tested,
        ).compute_coverage()

        scores = _get(report, "scores")
        cat_scores = _get(scores, "category_scores", {}) if scores is not None else {}
        if not isinstance(cat_scores, dict):
            cat_scores = {}

        def _cat_val(*keys: str) -> Optional[float]:
            for k in keys:
                for variant in (k, k.upper(), k.lower()):
                    if variant in cat_scores:
                        raw = cat_scores[variant]
                        st = str(_get(raw, "status", "") or "").upper()
                        if st in {"NOT_MEASURED", "NOT_TESTED", "UNAVAILABLE", "NOT_APPLICABLE"}:
                            continue
                        val = _get(raw, "score", raw)
                        v = _valid_score(val)
                        if v is not None:
                            return v
            return None

        honest = _get(report, "honest_scores")
        seo_tech = _cat_val("TECHNICAL_SEO", "SEO")
        if seo_tech is None:
            # Measured Google-perspective score from the honest scorer, when category scores are absent.
            seo_tech = _valid_score(_get(honest, "google_score")) if honest is not None else None
        # No cross-fallback: on-page and content are separate measurements.
        seo_onpage = _cat_val("ON_PAGE_SEO")
        seo_content = _cat_val("CONTENT")
        seo_schema = _cat_val("SCHEMA", "STRUCTURED_DATA")
        if seo_schema is None or seo_schema == 0.0:
            # Derive deterministic schema score from schema_validation when category_scores reports 0/None despite valid entities
            _sv = _get(report, "schema_validation")
            _sv_total = int(_get(_sv, "total_entities_detected", 0) or 0) if _sv else 0
            _sv_valid = int(_get(_sv, "valid_entities_count", 0) or 0) if _sv else 0
            if _sv_total > 0 and _sv_valid > 0:
                _sv_pages = int(_get(_sv, "total_pages_with_schema", 0) or 0)
                _sv_warns = int(_get(_sv, "entities_with_warnings_count", 0) or 0)
                _sv_types = len(_get(_sv, "detected_types", []) or [])
                _cov = min(1.0, _sv_pages / max(1, crawled))
                _val = min(1.0, _sv_valid / _sv_total)
                seo_schema = round(max(0.0, min(100.0, _cov * 50.0 + _val * 40.0 + min(10.0, _sv_types * 5.0) - min(15.0, _sv_warns * 3.0))), 1)
        seo_perf = _cat_val("PERFORMANCE")

        ext_auth = _get(report, "external_authority")
        ext_connected = bool(ext_auth) and str(_get(ext_auth, "status", "") or "").upper() in {"MEASURED", "CONNECTED", "PARTIALLY_MEASURED"}
        ext_status = str(_get(ext_auth, "status", "") or "").upper()
        ext_authority_score = _valid_score(_get(ext_auth, "authority_score"))
        ext_authority_measured = (ext_status == "MEASURED" and ext_authority_score is not None)
        gsc = _get(report, "google_performance")
        gsc_connected = bool(gsc) and bool(_get(gsc, "gsc_connected", False) or _get(gsc, "is_connected", False))
        ga4_connected = bool(gsc) and bool(_get(gsc, "ga4_connected", False))


        cro_score = _cat_val("UX_CONVERSION", "CRO", "EXPERIENCE")
        if cro_score is None and honest is not None:
            cro_score = _valid_score(_get(honest, "human_score"))
        form_score, form_n, form_note = measure_forms(report)
        mob_score, mob_n, mob_note = measure_mobile(report)
        idx_score, idx_n, idx_note = measure_indexation(report)
        link_score, link_n, link_note = measure_internal_linking(report)
        cwv_ok, cwv_note = core_web_vitals_measured(report)
        intl_score, intl_status, intl_note = measure_international(report)
        ai_ref = _get(report, "ai_referral_analytics")
        ai_ref_connected = bool(ai_ref) and str(_get(ai_ref, "status", "")).upper() in {"MEASURED", "CONNECTED"}
        replay_data = _get(report, "session_replay_summary")
        replay_connected = bool(replay_data) and str(_get(replay_data, "status", "")).upper() in {"MEASURED", "CONNECTED"}
        heatmap_data = _get(report, "heatmap_summary")
        heatmap_connected = bool(heatmap_data) and str(_get(heatmap_data, "status", "")).upper() in {"MEASURED", "CONNECTED"}
        # Behaviour connectors (PostHog heatmaps, Clarity metrics): measured only when real data came back.
        behavior = _get(report, "behavior_analytics") or {}
        b_prov = _get(behavior, "providers") or {}
        ph_state = str(_get(_get(b_prov, "posthog") or {}, "state", "NOT_CONNECTED")).upper()
        cl_state = str(_get(_get(b_prov, "clarity") or {}, "state", "NOT_CONNECTED")).upper()
        heatmap_measured = ph_state == "MEASURED"
        replay_measured = cl_state == "MEASURED" or ph_state == "MEASURED"
        heatmap_connected = heatmap_connected or ph_state != "NOT_CONNECTED"
        replay_connected = replay_connected or cl_state != "NOT_CONNECTED" or ph_state != "NOT_CONNECTED"
        exp_data = _get(report, "experiments_summary")
        exp_connected = bool(exp_data) and str(_get(exp_data, "status", "")).upper() in {"MEASURED", "CONNECTED"}
        hist_data = _get(report, "historical_comparison")
        hist_connected = bool(hist_data) and str(_get(hist_data, "status", "")).upper() in {"MEASURED", "COMPARABLE"}

        caps: List[CapabilityAssessment] = [
            # SEO
            CapabilityAssessment(
                capability_id="technical_seo", pillar="SEO", weight=15.0,
                status="MEASURED" if (seo_tech is not None and crawled > 0) else "UNMEASURED",
                acceptance_passed=bool(seo_tech is not None and crawled > 0),
                measured_score=seo_tech, evidence_count=crawled,
            ),
            CapabilityAssessment(
                capability_id="crawling_and_indexation", pillar="SEO", weight=15.0,
                status=("MEASURED" if funnel.coverage_pct >= 90.0 else "PARTIAL") if idx_score is not None else "UNMEASURED",
                acceptance_passed=idx_score is not None and funnel.coverage_pct >= 90.0,
                measured_score=idx_score,
                evidence_count=idx_n,
                note=f"{idx_note} {crawled}/{funnel.discovered_urls} URLs crawled ({funnel.coverage_pct:.1f}% coverage; coverage is reported separately, not as health).",
            ),
            CapabilityAssessment(
                capability_id="on_page_seo", pillar="SEO", weight=10.0,
                status="MEASURED" if (seo_onpage is not None and crawled > 0) else "UNMEASURED",
                acceptance_passed=bool(seo_onpage is not None and crawled > 0),
                measured_score=seo_onpage, evidence_count=crawled,
            ),
            CapabilityAssessment(
                capability_id="content_intelligence", pillar="SEO", weight=10.0,
                status="MEASURED" if (seo_content is not None and crawled > 0) else "UNMEASURED",
                acceptance_passed=bool(seo_content is not None and crawled > 0),
                measured_score=seo_content, evidence_count=crawled,
            ),
            CapabilityAssessment(
                capability_id="structured_data", pillar="SEO", weight=10.0,
                status="MEASURED" if (seo_schema is not None and crawled > 0) else "UNMEASURED",
                acceptance_passed=bool(seo_schema is not None and crawled > 0),
                measured_score=seo_schema, evidence_count=crawled,
            ),
            CapabilityAssessment(
                capability_id="internal_linking", pillar="SEO", weight=10.0,
                status="MEASURED" if link_score is not None else "UNMEASURED",
                acceptance_passed=link_score is not None,
                measured_score=link_score, evidence_count=link_n, note=link_note,
            ),
            CapabilityAssessment(
                capability_id="performance", pillar="SEO", weight=10.0,
                # TTFB alone is not a Core Web Vitals assessment: PARTIAL until LCP/INP/CLS exist.
                status=("MEASURED" if cwv_ok else "PARTIAL") if seo_perf is not None else "UNMEASURED",
                acceptance_passed=seo_perf is not None and cwv_ok,
                measured_score=seo_perf, evidence_count=tested, note=cwv_note,
            ),
            CapabilityAssessment(
                capability_id="backlink_intelligence", pillar="SEO", weight=5.0, data_source="provider",
                status="MEASURED" if ext_authority_measured else _connection_only_status(ext_connected),
                acceptance_passed=ext_authority_measured,
                measured_score=ext_authority_score if ext_authority_measured else None,
                provider=_get(ext_auth, "provider"),
                note="" if ext_authority_measured else "Backlink provider connection does not establish measured authority.",
            ),
            CapabilityAssessment(
                capability_id="international_seo", pillar="SEO", weight=5.0,
                status=intl_status,
                acceptance_passed=intl_status == "MEASURED",
                measured_score=intl_score, note=intl_note,
            ),
            CapabilityAssessment(
                capability_id="search_analytics", pillar="SEO", weight=5.0, data_source="gsc",
                status=_connection_only_status(gsc_connected),
                acceptance_passed=False,
                measured_score=None,
                provider="Google Search Console",
                evidence_count=0,
                note=(
                    "GSC is connected, but provider measurements have not "
                    "been independently validated in this scorecard."
                    if gsc_connected
                    else "GSC not connected"
                ),
            ),
            CapabilityAssessment(
                capability_id="historical_and_verification", pillar="SEO", weight=5.0,
                status=_connection_only_status(hist_connected),
                acceptance_passed=False,
                measured_score=None,
                evidence_count=0,
                note=(
                    "Historical data is available or connected, but "
                    "verified improvement measurements are not established."
                    if hist_connected
                    else "Historical comparison data unavailable"
                ),
            ),
            # GEO (§4.6): ten independent scores. Each comes from its own measurement or is
            # UNMEASURED. The readiness composite is never copied into a capability, and no
            # readiness value is ever used as live visibility.
            *[CapabilityAssessment(**c) for c in geo_capabilities(report, crawled=crawled, hist_connected=hist_connected)],
            # AEO (§5.5): question-level capabilities; six visibility measurements stay separate.
            *[CapabilityAssessment(**c) for c in aeo_capabilities(report, hist_connected=hist_connected)],
            # CRO
            # CRO §6: accessibility, UX, conversion paths, interactive tests, forms and funnel are
            # separate measurements from the conversion lab; none estimates conversions or revenue.
            *[CapabilityAssessment(**c) for c in cro_capabilities(
                report, ux_score=cro_score, legacy_forms=(form_score, form_n, form_note))],
            CapabilityAssessment(
                capability_id="session_replay", pillar="CRO", weight=10.0,
                status="MEASURED" if replay_measured else _connection_only_status(replay_connected),
                acceptance_passed=replay_measured,
                measured_score=None,
                evidence_count=1 if replay_measured else 0,
                note=("Visitor behaviour metrics retrieved for the audited pages." if replay_measured
                      else "Connection is not proof of measured user behaviour."),
            ),
            CapabilityAssessment(
                capability_id="heatmaps", pillar="CRO", weight=10.0,
                status="MEASURED" if heatmap_measured else _connection_only_status(heatmap_connected),
                acceptance_passed=heatmap_measured,
                measured_score=None,
                evidence_count=1 if heatmap_measured else 0,
                note=("Real visitor click data retrieved for the audited pages." if heatmap_measured
                      else "Connection is not proof of collected heatmap data."),
            ),
            CapabilityAssessment(
                capability_id="ab_experiments", pillar="CRO", weight=10.0,
                status=_connection_only_status(exp_connected),
                acceptance_passed=False,
                measured_score=None,
                evidence_count=0,
                note="Experimentation provider connection does not prove executed or statistically significant tests.",
            ),
            CapabilityAssessment(
                capability_id="mobile_intelligence", pillar="CRO", weight=5.0,
                status="MEASURED" if mob_score is not None else "UNMEASURED",
                acceptance_passed=mob_score is not None,
                measured_score=mob_score,
                evidence_count=mob_n,
                note=mob_note,
            ),
            CapabilityAssessment(
                capability_id="remediation_and_verification", pillar="CRO", weight=10.0,
                status=_connection_only_status(hist_connected),
                acceptance_passed=False,
                measured_score=None,
                evidence_count=0,
                note="Requires independently verified remediation outcomes.",
            ),
        ]

        # §3.5: disclose any discovered URL that is not accounted for.
        try:
            from app.seo.crawl_accounting import account_crawl
            _acc = account_crawl(manifest) if manifest is not None else None
        except Exception:
            _acc = None

        # §3.4: every capability carries its data source and the URLs its findings affect.
        _aff = affected_urls_by_capability(report)
        _sources = {
            "performance": "crux" if "Chrome UX" in cwv_note else "crawler",
            "ai_retrieval_testing": "live_engine", "multi_engine_execution": "live_engine",
            "citation_extraction": "live_engine", "brand_mention_and_sov": "live_engine",
            "answer_accuracy": "live_engine", "citation_monitoring_and_verification": "live_engine",
            "historical_citation_persistence": "live_engine", "source_authority": "provider",
            "citation_quality": "live_engine", "ai_answer_visibility": "live_engine",
            "search_answer_visibility": "gsc",
            "funnel_analytics": "analytics", "revenue_attribution": "analytics", "ai_referral_analytics": "analytics",
            "session_replay": "analytics", "heatmaps": "analytics", "ab_experiments": "provider",
            "accessibility_automated": "browser", "interactive_testing": "browser", "funnel_analytics": "analytics",
        }
        for c in caps:
            c.affected_urls = _aff.get(c.capability_id, 0)
            if c.capability_id in _sources:
                c.data_source = _sources[c.capability_id]

        card = cls.compute(
            audit_run_id=audit_run_id,
            domain=domain,
            crawl_coverage=funnel,
            capability_inputs=caps,
        )
        if _acc is not None:
            card.disclosures.append(f"Crawl accounting: {_acc.summary()}.")
            card.disclosures.extend(f"Crawl accounting gap: {p}" for p in _acc.problems)
            card.seal()
        try:
            object.__setattr__(report, "_canonical_enterprise_scorecard", card)
        except Exception:
            pass
        try:
            dumped = card.model_dump(mode="json")
            if isinstance(report, dict):
                report["canonical_scorecard"] = dumped
            elif hasattr(report, "canonical_scorecard"):
                setattr(report, "canonical_scorecard", dumped)
        except Exception:
            pass
        return card


def render_canonical_scorecard_html(
    scorecard: CanonicalEnterpriseScorecard,
    pillar_filter: Optional[str] = None,
) -> str:
    """Print-safe HTML summary block embedded across all 5 PDFs for 100% score consistency."""
    opt_display = (
        f"{scorecard.optimization_effectiveness_score:.1f}/100"
        if scorecard.optimization_effectiveness_score is not None
        else "NOT ENOUGH DATA"
    )
    health_display = (
        f"{scorecard.composite_health_score:.1f}/100 ({scorecard.composite_grade})"
        if scorecard.composite_health_score is not None
        else "UNMEASURED"
    )
    cc = scorecard.crawl_coverage
    pillar_rows = []
    for p_name in ("SEO", "GEO", "AEO", "CRO"):
        if pillar_filter and pillar_filter.upper() != "COMPLETE" and p_name != pillar_filter.upper():
            continue
        p = scorecard.pillars.get(p_name)
        if not p:
            continue
        h_txt = f"{p.measured_health_score:.1f}/100" if p.measured_health_score is not None else "UNMEASURED"
        pillar_rows.append(
            f"<tr>"
            f"<td><strong>{_esc(p.pillar)}</strong> ({p.pillar_weight:.0f}%)</td>"
            f"<td>{p.capability_completeness_score:.1f}/100</td>"
            f"<td>{p.evidence_coverage_score:.1f}%</td>"
            f"<td>{_esc(h_txt)}</td>"
            f"<td>{p.measured_capabilities}/{p.total_capabilities} ({_esc(p.status)})</td>"
            f"</tr>"
        )
    disclosures_html = "".join(
        f"<li>{_esc(d)}</li>" for d in scorecard.disclosures[:8]
    ) or "<li>All configured checks passed acceptance criteria.</li>"

    return (
        '<div class="canonical-enterprise-scorecard" '
        'style="border:1px solid #cbd5e1;border-radius:6px;padding:12px 14px;margin:12px 0;background:#f8fafc;">'
        '<div style="display:flex;justify-content:space-between;align-items:center;border-bottom:1px solid #e2e8f0;padding-bottom:6px;margin-bottom:8px;">'
        f'<strong style="font-size:10pt;color:#0f172a;">CANONICAL ENTERPRISE SCORECARD · {_esc(scorecard.methodology_version)}</strong>'
        f'<span style="font-family:monospace;font-size:7.5pt;color:#475569;">SEAL: {_esc(scorecard.scorecard_sha256[:16])}</span>'
        '</div>'
        '<table class="print-table" style="width:100%;margin-bottom:8px;">'
        '<thead><tr>'
        '<th>Capability Completeness</th><th>Evidence Coverage</th>'
        '<th>Optimization Effectiveness</th><th>Measured Health</th>'
        '</tr></thead><tbody><tr>'
        f'<td><strong>{scorecard.capability_completeness_score:.1f}/100</strong></td>'
        f'<td><strong>{scorecard.evidence_coverage_score:.1f}%</strong></td>'
        f'<td><strong>{_esc(opt_display)}</strong></td>'
        f'<td><strong>{_esc(health_display)}</strong></td>'
        '</tr></tbody></table>'
        '<div style="font-size:8pt;color:#334155;margin-bottom:8px;">'
        f'<strong>Crawl Scope Funnel ({_esc(cc.scope_label)}):</strong> '
        f'Discovered: <strong>{cc.discovered_urls}</strong> · '
        f'Crawled: <strong>{cc.crawled_urls}</strong> · '
        f'Rendered: <strong>{cc.rendered_urls}</strong> · '
        f'Inspected: <strong>{cc.inspected_urls}</strong> · '
        f'Tested: <strong>{cc.tested_urls}</strong> '
        f'({cc.coverage_pct:.1f}% coverage)'
        '</div>'
        '<table class="print-table" style="width:100%;margin-bottom:8px;">'
        '<thead><tr><th>Pillar</th><th>Capability</th><th>Evidence Coverage</th><th>Measured Health</th><th>Status</th></tr></thead>'
        f'<tbody>{"".join(pillar_rows)}</tbody></table>'
        f'<div style="font-size:7.5pt;color:#475569;"><strong>Coverage &amp; Integrity Disclosures:</strong><ul style="margin:4px 0 0 16px;">{disclosures_html}</ul></div>'
        '</div>'
    )
