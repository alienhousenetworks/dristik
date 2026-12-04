"""
Complete issue register.

One evidence-backed list of every problem the audit measured, built from all
report sources, not only the curated findings. The audit books and the
frontend issue-register API both read from it, so counts match everywhere.

Rules:
- Nothing is invented. Every row carries its source and the measured value it
  came from (evidence IDs, diagnostic IDs, rule IDs, per-URL observations).
- A row that describes the same defect as a confirmed finding is linked to that
  finding (``finding_ref``); it adds per-URL detail and is never a second defect.
- Data that could not be verified (for example orphan candidates from a sampled
  crawl, or empty security-header captures) is recorded as coverage or as
  excluded with a reason, never as a defect.
- Unverified hypotheses live in a separate list and never enter the issue list.
- Every source is reconciled: measured = issues + passed + not tested + excluded.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Tuple
from urllib.parse import urlparse

from app.reports.books.data import (
    PILLARS,
    BookData,
    BookFinding,
    _tokens,
    classify_pillars,
    clean,
    enum_val,
    g,
    human,
    similar,
    url_path,
)

TIERS = ("CRITICAL", "HIGH", "MEDIUM", "LOW", "MINOR")
TIER_LABEL = {"CRITICAL": "Critical", "HIGH": "High", "MEDIUM": "Medium", "LOW": "Low", "MINOR": "Minor improvement"}
TIER_RANK = {t: i for i, t in enumerate(TIERS)}
# Affected URLs printed per issue in the PDF appendix; the full list is in the
# frontend register and the CSV export.
URL_CAP_PDF = 100

_SEV_TO_TIER = {"CRITICAL": "CRITICAL", "HIGH": "HIGH", "MEDIUM": "MEDIUM", "LOW": "LOW",
                "INFO": "MINOR", "INFORMATIONAL": "MINOR", "MINOR": "MINOR"}


def to_tier(sev: Any, default: str = "MEDIUM") -> str:
    return _SEV_TO_TIER.get(enum_val(sev).upper(), default)


def tier_triage(tier: str) -> str:
    return "broken" if tier in ("CRITICAL", "HIGH") else "risk"


def template_kind(url: Any) -> str:
    path = (urlparse(str(url or "")).path or "/").lower()
    if not str(url or "").startswith("http") and str(url or "").startswith("/"):
        path = str(url).lower()
    if path in ("", "/"):
        return "Homepage"
    if any(k in path for k in ("/products/", "/product/", "/p/")):
        return "Product page"
    if any(k in path for k in ("/collections/", "/collection/", "/category/", "/categories/", "/shop")):
        return "Collection"
    if any(k in path for k in ("/blogs/", "/blog/", "/articles/", "/news/")):
        return "Article"
    if "/pages/" in path:
        return "Content page"
    return "Other"


# --------------------------------------------------------------------------- #
# Data classes
# --------------------------------------------------------------------------- #


@dataclass
class Instance:
    path: str
    detail: str = ""
    selector: str = ""


@dataclass
class Issue:
    iid: str = ""
    key: str = ""
    pillar: str = "SEO"
    pillars: Tuple[str, ...] = ()
    tier: str = "MEDIUM"
    title: str = ""
    observed: str = ""
    expected: str = ""
    fix: str = ""
    analysis: str = ""
    analysis_is_ai: bool = False
    source: str = ""
    source_refs: List[str] = field(default_factory=list)
    instances: List[Instance] = field(default_factory=list)
    url_count: int = 0
    templates: Dict[str, int] = field(default_factory=dict)
    finding_ref: str = ""
    is_finding: bool = False
    confidence: Optional[float] = None

    @property
    def triage(self) -> str:
        return tier_triage(self.tier)

    def in_pillar(self, pillar: Optional[str]) -> bool:
        return not pillar or self.pillar == pillar or pillar in self.pillars


@dataclass
class PassedCheck:
    pillar: str
    name: str
    source: str
    observed: str = ""


@dataclass
class NotTested:
    pillar: str
    name: str
    source: str
    reason: str = ""
    unlock: str = ""


@dataclass
class Hypothesis:
    hid: str
    statement: str
    pillar: str
    source: str
    supporting: List[str] = field(default_factory=list)
    contradicting: List[str] = field(default_factory=list)
    evidence_ids: List[str] = field(default_factory=list)
    confidence: Optional[float] = None
    confidence_label: str = ""
    why_unverified: List[str] = field(default_factory=list)
    validate_with: List[str] = field(default_factory=list)
    analysis: str = ""
    source_ref: str = ""


@dataclass
class ReconRow:
    source: str
    measured: int = 0
    issues: int = 0
    passed: int = 0
    not_tested: int = 0
    excluded: int = 0
    note: str = ""

    @property
    def balanced(self) -> bool:
        return self.measured == self.issues + self.passed + self.not_tested + self.excluded


@dataclass
class IssueRegister:
    issues: List[Issue] = field(default_factory=list)
    passed: List[PassedCheck] = field(default_factory=list)
    not_tested: List[NotTested] = field(default_factory=list)
    hypotheses: List[Hypothesis] = field(default_factory=list)
    recon: List[ReconRow] = field(default_factory=list)
    coverage: Dict[str, Any] = field(default_factory=dict)

    def for_pillar(self, pillar: Optional[str]) -> List[Issue]:
        return [i for i in self.issues if i.in_pillar(pillar)]

    def passed_for(self, pillar: Optional[str]) -> List[PassedCheck]:
        return [p for p in self.passed if not pillar or p.pillar == pillar]

    def not_tested_for(self, pillar: Optional[str]) -> List[NotTested]:
        return [n for n in self.not_tested if not pillar or n.pillar == pillar]

    def hypotheses_for(self, pillar: Optional[str]) -> List[Hypothesis]:
        return [h for h in self.hypotheses if not pillar or h.pillar == pillar]

    def tier_counts(self, pillar: Optional[str]) -> Dict[str, int]:
        out = {t: 0 for t in TIERS}
        for i in self.for_pillar(pillar):
            if i.finding_ref:
                continue  # detail rows of a confirmed finding are not a second defect
            out[i.tier] += 1
        return out

    def to_dict(self) -> Dict[str, Any]:
        return {
            "issues": [issue_dict(i) for i in self.issues],
            "passed": [asdict(p) for p in self.passed],
            "not_tested": [asdict(n) for n in self.not_tested],
            "hypotheses": [asdict(h) for h in self.hypotheses],
            "recon": [dict(asdict(r), balanced=r.balanced) for r in self.recon],
            "coverage": self.coverage,
        }


def issue_dict(i: Issue) -> Dict[str, Any]:
    d = asdict(i)
    d["tier_label"] = TIER_LABEL[i.tier]
    d["triage"] = i.triage
    return d


# --------------------------------------------------------------------------- #
# Builder
# --------------------------------------------------------------------------- #

_CAT_PILLAR = {
    "TECHNICAL_SEO": "SEO", "ON_PAGE_SEO": "SEO", "CONTENT": "SEO", "SCHEMA": "SEO",
    "GEO": "GEO", "AI_SEARCH": "AEO", "UX_CONVERSION": "CRO", "TRUST_AUTHORITY": "CRO",
    "EXTERNAL_AUTHORITY": "GEO", "COMPETITIVE": "GEO",
}
_GENERIC_STEP = re.compile(r"^(Deploy the fix and verify acceptance condition|Verify affected template markup or configuration satisfies)", re.I)


def _short_url(u: Any, limit: int = 90) -> str:
    s = str(u or "")
    s = re.sub(r"^https?://", "", s)
    return s if len(s) <= limit else s[: limit - 1] + "…"


class _Builder:
    def __init__(self, report: Any, d: BookData):
        self.r = report
        self.d = d
        self.domain = d.domain
        self.reg = IssueRegister()
        self._by_key: Dict[str, Issue] = {}

    # ----------------------------------------------------------------- utils
    def path(self, u: Any) -> str:
        return url_path(u, self.domain) if u else "site"

    def recon(self, source: str, note: str = "") -> ReconRow:
        row = ReconRow(source=source, note=note)
        self.reg.recon.append(row)
        return row

    def issue(self, key: str, **kw: Any) -> Issue:
        """Get or create the issue for ``key`` (one row per distinct defect type)."""
        hit = self._by_key.get(key)
        if hit is not None:
            return hit
        iss = Issue(key=key, **kw)
        self._by_key[key] = iss
        self.reg.issues.append(iss)
        return iss

    def add_instance(self, iss: Issue, url: Any, detail: str = "", selector: str = "") -> None:
        p = self.path(url)
        iss.instances.append(Instance(p, clean(detail, 300), clean(selector, 80)))

    def passed(self, pillar: str, name: str, source: str, observed: str = "") -> None:
        self.reg.passed.append(PassedCheck(pillar, clean(name, 160), source, clean(observed, 220)))

    def untested(self, pillar: str, name: str, source: str, reason: str = "", unlock: str = "") -> None:
        self.reg.not_tested.append(NotTested(pillar, clean(name, 160), source, clean(reason, 240), clean(unlock, 200)))

    # --------------------------------------------------------------- sources
    def findings(self) -> None:
        rc = self.recon("Confirmed findings")
        for f in self.d.findings:
            rc.measured += 1
            rc.issues += 1
            iss = Issue(
                iid=f.display_id, key=f"finding:{f.source_id or f.display_id}", pillar=f.pillar, pillars=f.pillars,
                tier=to_tier(f.severity), title=f.title, observed=f.problem, expected=f.expected, fix=f.action,
                analysis=f.root_cause, analysis_is_ai=bool(f.ai_review), source="Confirmed finding",
                source_refs=list(f.evidence_ids[:8]) or ([f.source_id] if f.source_id else []),
                instances=[Instance(p) for p in f.affected_paths], url_count=f.affected_count or len(f.affected_paths),
                is_finding=True, confidence=f.confidence,
            )
            self.reg.issues.append(iss)
        wh = getattr(self.d, "withheld_findings", None) or []
        if wh:
            row = self.recon("Withheld findings", "Contradicted by canonical measurements; see Publication reconciliation below.")
            row.measured = row.excluded = len(wh)
        bc = self.d.business_context
        if bc:
            row = self.recon("Business-profile notes", "Context about the business, shown in the entity chapter; not counted as defects.")
            row.measured = row.excluded = len(bc)
        obs = self.d.observations
        if obs:
            row = self.recon("Informational observations", "Severity INFO; shown as positioning observations, not defects.")
            row.measured = row.excluded = len(obs)

    def meta(self) -> None:
        mr = g(self.r, "meta_rollup") or {}
        spec = [
            ("missing_titles", "HIGH", "Page has no <title>", "Every indexable page has a unique, descriptive title.", "Write a unique title of 30–60 characters that names the page's subject first."),
            ("duplicate_titles", "MEDIUM", "Same <title> used on several URLs", "Each URL has its own title.", "Rewrite duplicated titles so each states what is unique about the page."),
            ("too_long_titles", "LOW", "Title longer than 60 characters", "30–60 characters and under ≈580px so Google shows it in full.", "Shorten the title and move the brand suffix to the end or drop it."),
            ("too_short_titles", "LOW", "Title shorter than 30 characters", "30–60 characters with the page's main subject.", "Expand the title with the product, category or topic the page covers."),
            ("missing_descriptions", "MEDIUM", "Meta description missing", "Every indexable page has a meta description.", "Write a 120–160 character description summarising the page and its offer."),
            ("duplicate_descriptions", "LOW", "Same meta description on several URLs", "Each URL has its own description.", "Write page-specific descriptions."),
            ("too_long_descriptions", "LOW", "Meta description longer than 160 characters", "120–160 characters and under ≈960px so it is not cut off.", "Trim the description so the key message fits before the cut-off."),
            ("too_short_descriptions", "MINOR", "Meta description shorter than 70 characters", "120–160 characters.", "Expand the description with the page's offer and a reason to click."),
        ]
        rc = self.recon("Metadata audit (titles & descriptions)")
        for key, tier, title, expected, fix in spec:
            items = g(mr, key, []) or []
            if not isinstance(items, list) or not items:
                continue
            iss = self.issue(f"meta:{key}", pillar="SEO", tier=tier, title=title, expected=expected, fix=fix,
                             source="Metadata audit", source_refs=[f"meta_rollup.{key}"])
            for it in items:
                rc.measured += 1
                rc.issues += 1
                if isinstance(it, dict):
                    txt = clean(g(it, "text"), 140)
                    bits = [f"“{txt}”" if txt else "(empty)"]
                    if g(it, "char_length") is not None:
                        bits.append(f"{g(it, 'char_length')} chars")
                    if g(it, "pixel_length") is not None:
                        bits.append(f"{g(it, 'pixel_length')}px")
                    self.add_instance(iss, g(it, "url"), " · ".join(bits))
                else:
                    self.add_instance(iss, it)
            iss.observed = clean(g(mr, "title_summary" if "title" in key else "description_summary"), 300)
        optimal = len(g(mr, "optimal_titles", []) or []) + len(g(mr, "optimal_descriptions", []) or [])
        if optimal:
            rc.measured += optimal
            rc.passed += optimal
            self.passed("SEO", f"{optimal} title/description(s) within recommended length", "Metadata audit")

    def headings(self) -> None:
        hh = g(self.r, "heading_hierarchy") or {}
        spec = [
            ("missing_h1", "MEDIUM", "Page has no H1", "One H1 that names the page's subject."),
            ("multiple_h1", "LOW", "Page has more than one H1", "A single H1 per page."),
            ("duplicate_h1", "LOW", "Same H1 reused across pages", "A page-specific H1 on every URL."),
            ("long_h1", "MINOR", "H1 longer than 80 characters", "A concise H1 under 80 characters."),
            ("short_h1", "MINOR", "H1 too short to describe the page", "An H1 that names the page's subject."),
            ("skipped_levels", "MINOR", "Heading levels skipped (e.g. H2 → H4)", "Headings that descend one level at a time."),
            ("heading_skips", "MINOR", "Heading levels skipped (e.g. H2 → H4)", "Headings that descend one level at a time."),
        ]
        rc = self.recon("Heading audit")
        for key, tier, title, expected in spec:
            items = g(hh, key, []) or []
            if not isinstance(items, list) or not items:
                continue
            iss = self.issue(f"heading:{title}", pillar="SEO", pillars=("GEO",), tier=tier, title=title, expected=expected,
                             fix="Make the H1 state the page's specific subject and demote secondary headings to H2/H3.",
                             source="Heading audit", source_refs=[f"heading_hierarchy.{key}"])
            for it in items:
                rc.measured += 1
                rc.issues += 1
                heads = ", ".join(f"“{clean(h, 60)}”" for h in (g(it, "headings", []) or [])[:3])
                self.add_instance(iss, g(it, "url"), " ".join(x for x in (clean(g(it, "detail"), 160), heads) if x))

    def media(self) -> None:
        ma = g(self.r, "media_assets") or {}
        if not g(ma, "total_images_analyzed"):
            return
        rc = self.recon("Image audit", "Per-image checks: format, alt attribute, dimensions, transport.")
        cls_list = g(ma, "cls_risk_images", []) or []
        miss_dim = int(g(ma, "missing_dimensions_count", 0) or 0)
        if cls_list or miss_dim:
            iss = self.issue("img:dimensions", pillar="SEO", pillars=("CRO",), tier="MEDIUM",
                             title="Images without explicit width and height",
                             observed=f"{miss_dim} image(s) have no width/height attributes; {len(cls_list)} were confirmed as layout-shift (CLS) risks.",
                             expected="Every content image declares width and height (or aspect-ratio) so the layout does not shift while loading.",
                             fix="Add width and height attributes, or a CSS aspect-ratio, to each listed image.",
                             source="Image audit", source_refs=["media_assets.cls_risk_images"])
            for it in cls_list:
                src = str(g(it, "img_src", "")).split('"')[0]
                self.add_instance(iss, g(it, "page_url"), f"{_short_url(src, 80)} · {clean(g(it, 'reason'), 80)}")
            iss.url_count = len({i.path for i in iss.instances}) or 0
            rc.measured += max(miss_dim, len(cls_list))
            rc.issues += max(miss_dim, len(cls_list))
        flagged = g(ma, "flagged_images", []) or []
        groups = [
            ("img:insecure", lambda x: g(x, "is_insecure_http"), "HIGH", "Image loaded over insecure HTTP",
             "All images load over HTTPS.", "Serve the image over HTTPS or update the reference."),
            ("img:no_alt", lambda x: g(x, "has_alt") is False, "MEDIUM", "Image has no alt attribute",
             "Informative images carry descriptive alt text; decorative ones carry alt=\"\".",
             "Add descriptive alt text to informative images and alt=\"\" to decorative ones."),
            ("img:format", lambda x: g(x, "is_modern_format") is False, "MINOR", "Image not served in WebP/AVIF",
             "Content images served as WebP or AVIF.", "Serve WebP/AVIF versions (most CDNs, including Shopify's, can do this automatically)."),
        ]
        placed_any = 0
        for key, test, tier, title, expected, fix in groups:
            hits = [x for x in flagged if test(x)]
            if not hits:
                continue
            iss = self.issue(key, pillar="SEO", pillars=("CRO",) if key == "img:no_alt" else (), tier=tier, title=title,
                             expected=expected, fix=fix, source="Image audit", source_refs=["media_assets.flagged_images"],
                             observed=f"{len(hits)} of {g(ma, 'total_images_analyzed')} analysed images.")
            for x in hits:
                name = _short_url(str(g(x, "url", "")).split("?")[0].rsplit("/", 1)[-1], 70)
                fmt = str(g(x, "format", "") or "").upper()
                alt = clean(g(x, "alt_text"), 60)
                self.add_instance(iss, g(x, "page_url"), " · ".join(b for b in (name, fmt, f"alt “{alt}”" if alt else "") if b))
            iss.url_count = len({i.path for i in iss.instances})
        for x in flagged:
            rc.measured += 1
            if any(test(x) for _, test, *_ in groups):
                rc.issues += 1
                placed_any += 1
            elif g(x, "is_empty_alt"):
                rc.excluded += 1  # empty alt is the correct markup for decorative images
            else:
                rc.passed += 1
        if flagged and rc.excluded:
            rc.note = (rc.note + " Images with alt=\"\" are treated as decorative (compliant).").strip()

    def wcag(self) -> None:
        w = g(self.r, "wcag_audit") or {}
        viol = g(w, "violations", []) or []
        if not viol:
            return
        rc = self.recon("Accessibility scan (WCAG 2.2)")
        for v in viol:
            rc.measured += 1
            rc.issues += 1
            crit = clean(g(v, "wcag_criterion")) or clean(g(v, "rule_id"))
            pillars = ("SEO",) if crit.startswith("1.1.1") or crit.startswith("2.4.6") or crit.startswith("1.3.1") else ()
            tier = to_tier(g(v, "severity") or g(v, "impact"), "MEDIUM")
            iss = self.issue(f"wcag:{crit}", pillar="CRO", pillars=pillars, tier=tier,
                             title=f"WCAG {crit}" + (f" (level {g(v, 'level')})" if g(v, "level") else ""),
                             expected=f"Conformance with WCAG 2.2 success criterion {crit}.",
                             fix=clean(g(v, "recommendation"), 300), source="Accessibility scan",
                             source_refs=[str(g(v, "rule_id", "") or "")])
            if TIER_RANK[tier] < TIER_RANK[iss.tier]:
                iss.tier = tier
            snippet = clean(g(v, "snippet"), 120)
            self.add_instance(iss, g(v, "url"), clean(g(v, "description"), 200) + (f" · {snippet}" if snippet else ""), g(v, "selector"))
        for iss in self.reg.issues:
            if iss.key.startswith("wcag:"):
                iss.url_count = len({i.path for i in iss.instances})
                iss.observed = f"{len(iss.instances)} violation(s) on {iss.url_count} URL(s)."

    def diagnostics(self) -> None:
        di = g(self.r, "diagnostic_inventory") or {}
        recs = g(di, "records", []) or []
        if not recs:
            return
        rc = self.recon("Diagnostic test inventory")
        for x in recs:
            rc.measured += 1
            st = str(g(x, "status", "")).upper()
            chapter = clean(g(x, "chapter_title"))
            pillar = self._chapter_pillar(chapter)
            name = clean(g(x, "subchapter")) or clean(g(x, "test_performed"), 120)
            did = str(g(x, "diagnostic_id", ""))
            reason = clean(g(x, "status_reason"), 240)
            affected = g(x, "affected_urls", []) or []
            n_aff = int(g(x, "affected_count", 0) or 0)
            if st in ("FAILED", "FAIL", "WARNING", "WARN"):
                rc.issues += 1
                tier = to_tier(g(x, "severity"), "MEDIUM" if st.startswith("FAIL") else "LOW")
                observed = " ".join(b for b in (reason, clean(g(x, "observed_value"), 200)) if b)
                iss = self.issue(f"diag:{did or name}", pillar=pillar, tier=tier, title=name,
                                 observed=observed or clean(g(x, "test_performed"), 240),
                                 expected=clean(g(x, "expected_condition") or g(x, "validation_test"), 260),
                                 fix=clean(g(x, "remediation_requirement"), 300),
                                 source="Diagnostic test",
                                 source_refs=[did] + [str(e) for e in (g(x, "evidence_references", []) or [])][:5],
                                 confidence=g(x, "confidence"))
                for u in affected:
                    self.add_instance(iss, u)
                iss.url_count = n_aff or len(affected)
            elif st == "PASSED" or (st == "SAMPLED" and not n_aff):
                rc.passed += 1
                self.passed(pillar, name, "Diagnostic test", reason + (" (on the crawled sample)" if st == "SAMPLED" else ""))
            elif st == "NOT_APPLICABLE":
                rc.excluded += 1
            else:
                rc.not_tested += 1
                label = {"SAMPLED": "Partially tested (sample only)", "INFERRED": "Inferred, not directly measured"}.get(st, human(st))
                self.untested(pillar, name, "Diagnostic test", f"{label}. {reason}".strip(),
                              ", ".join(human(s) for s in (g(x, "required_data_sources", []) or [])))
        if rc.excluded:
            rc.note = "Tests not applicable to this site are excluded."

    @staticmethod
    def _chapter_pillar(chapter: str) -> str:
        c = chapter.lower()
        if "answer" in c or "aeo" in c:
            return "AEO"
        if "ai search" in c or "geo" in c or "generative" in c or "entity" in c:
            return "GEO"
        if "conversion" in c or "accessib" in c or "ux" in c:
            return "CRO"
        return "SEO"

    def checks(self) -> None:
        cats = g(g(self.r, "scores"), "category_scores", {}) or {}
        rc = self.recon("Scoring engine checks")
        for cat, v in cats.items():
            pillar = _CAT_PILLAR.get(str(cat), "SEO")
            for c in g(v, "check_results", []) or []:
                rc.measured += 1
                st = str(g(c, "status", "")).upper()
                name = clean(g(c, "name")) or human(g(c, "check_id"))
                details = [clean(g(e, "detail"), 160) for e in (g(c, "evidence", []) or []) if g(e, "detail")]
                observed = "; ".join(dict.fromkeys(d for d in details if d))[:300]
                sample = f"{g(c, 'passed', 0)}/{g(c, 'sample_size')} pass" if g(c, "sample_size") else ""
                if st == "PASS":
                    rc.passed += 1
                    self.passed(pillar, name, "Scoring check", " · ".join(b for b in (sample, observed) if b))
                elif st in ("DEFICIT", "FAIL", "PARTIAL", "WARNING"):
                    rc.issues += 1
                    tier = "MEDIUM" if st in ("DEFICIT", "FAIL") else "LOW"
                    judge = g(c, "llm_judge") or {}
                    jtxt = clean(g(judge, "rationale") or g(judge, "reasoning") or (judge if isinstance(judge, str) else ""), 300)
                    iss = self.issue(f"check:{g(c, 'check_id') or name}", pillar=pillar, tier=tier, title=name,
                                     observed=" · ".join(b for b in (sample, observed) if b),
                                     expected=f"Passes on every sampled URL ({human(cat)} rule).",
                                     analysis=jtxt, analysis_is_ai=bool(jtxt),
                                     source="Scoring check", source_refs=[str(g(c, "check_id", ""))])
                    for e in g(c, "evidence", []) or []:
                        if str(g(e, "status", "")).upper() not in ("PASS",) and g(e, "url"):
                            self.add_instance(iss, g(e, "url"), clean(g(e, "detail"), 200))
                    iss.url_count = len({i.path for i in iss.instances})
                else:
                    rc.not_tested += 1
                    self.untested(pillar, name, "Scoring check", human(st))

    def pages(self) -> None:
        pages = (self.d.raw.get("manifest") or {}).get("pages") or []
        if not pages:
            return
        rc = self.recon("Per-page crawl checks", "Status, redirects, indexability, canonical, viewport, language, social tags, thin content, render parity.")
        hh_has = bool(g(g(self.r, "heading_hierarchy"), "total_pages_evaluated"))
        for p in pages:
            url = p.get("url")
            code = p.get("status_code")
            checks: List[Tuple[bool, str, str, str, Tuple[str, ...], str, str, str]] = []
            try:
                code_i = int(code) if code is not None else None
            except (TypeError, ValueError):
                code_i = None
            if code_i is not None:
                checks.append((code_i >= 500, "page:5xx", "CRITICAL", "Page returns a server error (5xx)", ("CRO",), f"HTTP {code_i}",
                               "HTTP 200 for every linked, indexable URL.", "Fix the server error or remove links to the URL."))
                checks.append((400 <= code_i < 500, "page:4xx", "HIGH", "Page returns a client error (4xx)", ("CRO",), f"HTTP {code_i}",
                               "HTTP 200 for every linked URL.", "Restore the page or 301-redirect it to the closest live page and update internal links."))
            chain = p.get("redirect_chain") or []
            if isinstance(chain, list):
                checks.append((len(chain) >= 2, "page:redirect_chain", "MEDIUM", "Redirect chain of two or more hops", (), f"{len(chain)} hops: " + " → ".join(_short_url(g(h, "url", h), 50) for h in chain[:4]),
                               "At most one 301 hop.", "Point links and the first redirect straight at the final URL."))
            if p.get("is_indexable") is not None:
                robots = " ".join(str(x) for x in (p.get("robots_meta"), p.get("x_robots_tag")) if x)
                checks.append((p.get("is_indexable") is False, "page:noindex", "MEDIUM", "Page is not indexable", (), robots or "Not indexable",
                               "Pages meant to rank are indexable.", "Remove noindex / robots blocking if the page should rank; otherwise keep it out of the sitemap."))
            cst = str(p.get("canonical_status") or "").lower()
            if cst:
                checks.append((cst in ("mismatch", "cross", "cross_domain", "conflict", "non_self", "other"), "page:canonical_mismatch", "MEDIUM",
                               "Canonical points to a different URL", (), f"canonical → {_short_url(p.get('canonical_url'), 70)}",
                               "A self-referencing canonical on pages meant to rank.", "Point the canonical at the page itself, or confirm the consolidation is intended."))
                checks.append((cst in ("missing", "none", "absent"), "page:canonical_missing", "LOW", "No canonical tag", (), "No rel=canonical",
                               "Every indexable page declares a canonical.", "Add a self-referencing rel=canonical."))
            if "viewport" in p:
                checks.append((not p.get("viewport"), "page:viewport", "HIGH", "No mobile viewport meta tag", ("CRO",), "meta viewport missing",
                               "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">.", "Add the viewport meta tag to the page template."))
            if "html_lang" in p:
                checks.append((not p.get("html_lang"), "page:lang", "LOW", "<html lang> not declared", ("CRO",), "lang attribute missing",
                               "<html lang=\"…\"> declared.", "Declare the page language on the <html> element."))
            if "og_tags" in p:
                checks.append((not p.get("og_tags"), "page:og", "MINOR", "No Open Graph tags", (), "og:* tags missing",
                               "og:title, og:description and og:image set.", "Add Open Graph tags so shared links render a proper preview."))
            if "twitter_tags" in p:
                checks.append((not p.get("twitter_tags"), "page:twitter", "MINOR", "No Twitter/X card tags", (), "twitter:* tags missing",
                               "twitter:card and related tags set.", "Add Twitter/X card tags."))
            if "thin_content" in p:
                checks.append((bool(p.get("thin_content")), "page:thin", "MEDIUM", "Thin content", ("GEO",), f"{p.get('word_count')} words of main content",
                               "Enough unique main content to answer the page's intent.", "Expand the page with unique, specific content or consolidate it."))
            if not hh_has and "h1" in p:
                checks.append((not p.get("h1"), "page:no_h1", "MEDIUM", "Page has no H1", ("GEO",), "no <h1>",
                               "One H1 that names the page's subject.", "Add a single descriptive H1."))
            rd = p.get("rendering_discrepancy") or {}
            if isinstance(rd, dict) and rd:
                bad = bool(g(rd, "has_disparity") or g(rd, "has_discrepancy") or g(rd, "empty_raw_shell"))
                checks.append((bad, "page:render", "MEDIUM", "Rendered page differs from raw HTML", ("GEO", "AEO"),
                               clean(g(rd, "summary") or g(rd, "detail") or "Raw HTML and rendered DOM differ", 160),
                               "Critical content and links present in the raw HTML.", "Server-render the main content and links so crawlers without JavaScript see them."))
            for failed, key, tier, title, extra, detail, expected, fix in checks:
                rc.measured += 1
                if not failed:
                    rc.passed += 1
                    continue
                rc.issues += 1
                iss = self.issue(key, pillar="SEO", pillars=extra, tier=tier, title=title, expected=expected, fix=fix,
                                 source="Crawl page record", source_refs=["crawl_manifest.pages"])
                self.add_instance(iss, url, detail)
        for iss in self.reg.issues:
            if iss.key.startswith("page:"):
                iss.url_count = len({i.path for i in iss.instances})
                iss.observed = f"Found on {iss.url_count} of {len(pages)} crawled URL(s)."
        if rc.passed:
            self.passed("SEO", f"{rc.passed} per-page crawl checks passed across {len(pages)} URL(s)", "Crawl page record")

    def links(self) -> None:
        man = self.d.raw.get("manifest") or {}
        lc = man.get("link_check_summary") or {}
        if lc:
            rc = self.recon("Link checker", f"{lc.get('checked', 0)} links checked of {lc.get('candidates', 0)} found"
                            + (f"; {lc.get('not_checked_over_budget')} not checked (budget)" if lc.get("not_checked_over_budget") else "") + ".")
            spec = [
                ("broken_internal", "broken_internal_count", "HIGH", "Internal link points to a 4xx/5xx page", (),
                 "Every internal link returns 200 or a single 301.", "Update or remove the link, or 301-redirect the dead URL to its closest live page."),
                ("broken_external", "broken_external_count", "LOW", "Outbound link points to a dead page", ("GEO",),
                 "Outbound links return 2xx/3xx.", "Replace the dead reference with a live source or remove it."),
                ("internal_redirects", "internal_redirect_count", "MINOR", "Internal link goes through a redirect", (),
                 "Internal links point at final URLs.", "Update the link to the final destination URL."),
            ]
            for key, count_key, tier, title, extra, expected, fix in spec:
                rows = lc.get(key) or []
                total = int(lc.get(count_key) or len(rows))
                if not total:
                    continue
                iss = self.issue(f"link:{key}", pillar="SEO", pillars=extra, tier=tier, title=title, expected=expected, fix=fix,
                                 source="Link checker (HEAD requests)", source_refs=[f"link_check_summary.{key}"],
                                 observed=f"{total} link target(s) affected" + (f"; first {len(rows)} itemised" if len(rows) < total else "") + ".")
                for r_ in rows:
                    src = ", ".join(self.path(s) for s in (r_.get("linked_from") or [])[:3])
                    self.add_instance(iss, r_.get("url"), f"HTTP {r_.get('status_code', '?')}" + (f" · linked from {src}" if src else ""))
                iss.url_count = total
                rc.measured += total
                rc.issues += total
            checked = int(lc.get("checked", 0) or 0)
            ok = max(0, checked - rc.issues)
            rc.measured += ok
            rc.passed += ok
            if lc.get("not_checked_over_budget"):
                self.untested("SEO", f"{lc.get('not_checked_over_budget')} link(s) not status-checked", "Link checker",
                              "Over the per-run link-check budget.", "Raise the link-check budget for this audit.")
        hb = g(self.r, "http_status_breakdown") or {}
        failed = g(hb, "broken_links", []) or []
        if failed:
            rc = self.recon("Crawler fetch failures")
            iss = self.issue("link:fetch_failed", pillar="SEO", tier="HIGH", title="URL could not be fetched during the crawl",
                             expected="Every discovered URL responds within the crawl time budget.",
                             fix="Check the listed URLs for errors, timeouts or bot blocking.",
                             source="Crawler", source_refs=["http_status_breakdown.broken_links"])
            for b in failed:
                rc.measured += 1
                rc.issues += 1
                self.add_instance(iss, g(b, "url"), clean(g(b, "error") or g(b, "status"), 120))
            iss.url_count = len(iss.instances)
        chains = man.get("redirect_chains") or []
        if chains:
            rc = self.recon("Redirect chains")
            iss = self.issue("page:redirect_chain", pillar="SEO", tier="MEDIUM", title="Redirect chain of two or more hops",
                             expected="At most one 301 hop.", fix="Point links and the first redirect straight at the final URL.",
                             source="Crawl redirect probe", source_refs=["crawl_manifest.redirect_chains"])
            for ch in chains:
                rc.measured += 1
                rc.issues += 1
                hops = g(ch, "hops") or g(ch, "chain") or []
                self.add_instance(iss, g(ch, "url") or g(ch, "start_url") or (hops[0] if hops else ""),
                                  " → ".join(_short_url(g(h, "url", h), 50) for h in hops[:5]) if isinstance(hops, list) else "")
            iss.url_count = len({i.path for i in iss.instances})

    def architecture(self) -> None:
        cd = g(self.r, "click_depth") or {}
        deep = (g(g(cd, "pages_by_depth"), "depth_4_plus", []) or [])
        if g(cd, "total_pages_analyzed"):
            rc = self.recon("Click-depth analysis")
            total = int(g(cd, "total_pages_analyzed") or 0)
            rc.measured = total
            rc.issues = len(deep)
            rc.passed = max(0, total - len(deep))
            if deep:
                iss = self.issue("arch:depth", pillar="SEO", pillars=("CRO",), tier="LOW", title="Page more than 3 clicks from the homepage",
                                 observed=f"{len(deep)} of {total} analysed URLs are 4+ clicks deep (max depth {g(cd, 'max_click_depth')}).",
                                 expected="Important pages reachable within 3 clicks.",
                                 fix="Link the pages from navigation, category hubs or the homepage.",
                                 source="Click-depth analysis", source_refs=["click_depth.pages_by_depth"])
                for u in deep:
                    self.add_instance(iss, u, "4+ clicks from home")
                iss.url_count = len(deep)
        op = g(self.r, "orphan_pages") or {}
        st = str(g(op, "status", "")).upper()
        orphans = g(op, "orphan_urls", []) or []
        if orphans and st not in ("UNMEASURED", "NOT_MEASURED"):
            rc = self.recon("Orphan-page detection")
            iss = self.issue("arch:orphan", pillar="SEO", tier="MEDIUM", title="Orphan page (in sitemap, no internal links)",
                             observed=clean(g(op, "summary"), 260), expected="Every sitemap URL receives internal links.",
                             fix="Link the page from relevant hubs, or remove it from the sitemap if retired.",
                             source="Orphan-page detection", source_refs=["orphan_pages.orphan_urls"])
            for u in orphans:
                rc.measured += 1
                rc.issues += 1
                self.add_instance(iss, u)
            iss.url_count = len(orphans)
        ta = g(self.r, "topical_authority") or {}
        clusters = g(ta, "cannibalization_clusters", []) or []
        if clusters:
            rc = self.recon("Cannibalisation clusters")
            iss = self.issue("content:cannibal", pillar="SEO", pillars=("GEO",), tier="MEDIUM", title="Pages competing for the same topic",
                             expected="Each topic has one primary URL.",
                             fix=clean(g(clusters[0], "recommendation"), 260) or "Consolidate or differentiate the competing pages.",
                             source="Topical-authority analysis", source_refs=["topical_authority.cannibalization_clusters"])
            for c in clusters:
                rc.measured += 1
                rc.issues += 1
                urls = g(c, "urls", []) or []
                sim = g(c, "similarity_score")
                for u in urls:
                    self.add_instance(iss, u, f"topic “{clean(g(c, 'primary_topic'), 60)}”" + (f" · {round(float(sim) * 100)}% similar" if sim is not None else ""))
            iss.url_count = len({i.path for i in iss.instances})

    def schema_security_perf(self) -> None:
        ec = g(self.r, "ecommerce_seo") or {}
        bad = g(ec, "products_with_issues", []) or []
        if bad:
            rc = self.recon("Product schema check")
            iss = self.issue("schema:product", pillar="SEO", pillars=("GEO", "AEO"), tier="HIGH", title="Product schema missing required Offer fields",
                             observed=f"{len(bad)} of {g(ec, 'products_analyzed', len(bad))} product page(s) have incomplete Product/Offer data.",
                             expected="Product JSON-LD with offers.price, priceCurrency, availability, return policy and shipping details.",
                             fix="Complete the Product and Offer properties in the product template's JSON-LD.",
                             source="Product schema check", source_refs=["ecommerce_seo.products_with_issues"])
            for p in bad:
                rc.measured += 1
                rc.issues += 1
                extras = [k for k, label in (("has_merchant_return_policy", "return policy"), ("has_shipping_details", "shipping details")) if g(p, k) is False]
                missing = list(g(p, "missing_fields", []) or []) + [{"has_merchant_return_policy": "hasMerchantReturnPolicy", "has_shipping_details": "shippingDetails"}[k] for k in extras]
                self.add_instance(iss, g(p, "url"), f"{clean(g(p, 'product_name'), 60)}: missing {', '.join(missing)}")
            iss.url_count = len(bad)
        sv = g(self.r, "schema_validation") or {}
        for it in g(sv, "issues", []) or []:
            rc = next((x for x in self.reg.recon if x.source == "Structured-data validation"), None) or self.recon("Structured-data validation")
            rc.measured += 1
            rc.issues += 1
            sev = g(it, "severity", "MEDIUM") if isinstance(it, dict) else "MEDIUM"
            text = clean(g(it, "message") or g(it, "description") or it, 200)
            iss = self.issue(f"schema:{text[:60]}", pillar="SEO", pillars=("GEO",), tier=to_tier(sev), title=text[:120],
                             expected="Valid JSON-LD with all required rich-result properties.", source="Structured-data validation",
                             fix="Fix the property in the page template's JSON-LD.", source_refs=["schema_validation.issues"])
            self.add_instance(iss, g(it, "url") if isinstance(it, dict) else "", g(it, "property") if isinstance(it, dict) else "")
        sec = g(self.r, "security_audit") or {}
        crit = g(sec, "critical_findings", []) or []
        if crit:
            rc = self.recon("Security header scan")
            for c in crit:
                rc.measured += 1
                rc.issues += 1
                txt = clean(c, 240)
                m = re.match(r"^(CRITICAL|HIGH|MEDIUM|LOW|INFO)\s*:\s*(.*)$", txt)
                tier, body = (to_tier(m.group(1)), m.group(2)) if m else ("MEDIUM", txt)
                iss = self.issue(f"sec:{body[:60]}", pillar="SEO", tier=tier, title=body.rstrip("."),
                                 observed=f"Security headers grade {g(sec, 'grade', '—')} ({g(sec, 'score', '—')}/100).",
                                 expected="Recommended security headers configured.",
                                 fix="Set the header as recommended: " + "; ".join(f"{k}: {v}" for k, v in list((g(sec, "recommended_headers", {}) or {}).items())[:2]),
                                 source="Security header scan", source_refs=["security_audit.critical_findings"])
                self.add_instance(iss, "site")
                iss.url_count = 1
        cs = g(self.r, "crawl_summary") or {}
        pb = g(cs, "page_breakdown", []) or []
        if pb:
            rc = self.recon("Lab performance probe")
            for x in pb:
                rc.measured += 2
                ttfb = g(x, "ttfb_ms")
                rb = int(g(x, "render_blocking_count", 0) or 0)
                try:
                    slow = ttfb is not None and float(ttfb) > 800
                except (TypeError, ValueError):
                    slow = False
                if slow:
                    rc.issues += 1
                    iss = self.issue("perf:ttfb", pillar="SEO", pillars=("CRO",), tier="MEDIUM", title="Slow server response (TTFB over 800 ms)",
                                     expected="TTFB under 600 ms (under 300 ms is excellent).",
                                     fix="Cache HTML at the edge/CDN and reduce server work before the first byte.",
                                     source="Lab performance probe", source_refs=["crawl_summary.page_breakdown"])
                    self.add_instance(iss, g(x, "url"), f"TTFB {float(ttfb):.0f} ms · first paint {g(x, 'fcp_ms', '—')} ms")
                else:
                    rc.passed += 1
                if rb:
                    rc.issues += 1
                    iss = self.issue("perf:render_blocking", pillar="SEO", pillars=("CRO",), tier="LOW", title="Render-blocking CSS/JS in the page head",
                                     expected="No render-blocking resources before first paint.",
                                     fix="Defer non-critical scripts, inline critical CSS and load the rest asynchronously.",
                                     source="Lab performance probe", source_refs=["crawl_summary.page_breakdown"])
                    self.add_instance(iss, g(x, "url"), f"{rb} blocking resource(s) · {g(x, 'transferred_kb', '—')} KB transferred")
                else:
                    rc.passed += 1
            for iss in self.reg.issues:
                if iss.key.startswith("perf:"):
                    iss.url_count = len({i.path for i in iss.instances})
                    iss.observed = f"Found on {iss.url_count} of {len(pb)} probed URL(s)."

    def cro(self) -> None:
        fa = g(self.r, "form_audit") or {}
        forms = g(fa, "forms", []) or []
        if forms:
            rc = self.recon("Form audit")
            for fm in forms:
                fid = str(g(fm, "form_id") or g(fm, "form_action") or "unnamed")
                kind = "filter" if re.search(r"filter|search|sort|facet", fid, re.I) else ("cart" if "cart" in fid.lower() else "form")
                n_in = int(g(fm, "input_count", 0) or 0)
                rc.measured += 1
                flagged = False
                if int(g(fm, "missing_labels_count", 0) or 0):
                    flagged = True
                    iss = self.issue("form:labels", pillar="CRO", pillars=("SEO",), tier="MEDIUM", title="Form fields without accessible labels",
                                     expected="Every input has a programmatic label (WCAG 1.3.1 / 3.3.2).",
                                     fix="Add <label for> or aria-label to each listed field; do not rely on placeholders.",
                                     source="Form audit", source_refs=["form_audit.forms"])
                    self.add_instance(iss, g(fm, "page_url"), f"form “{fid}”: {g(fm, 'missing_labels_count')} unlabelled of {n_in}")
                if kind == "form" and n_in >= 3 and g(fm, "privacy_notice_present") is False:
                    flagged = True
                    iss = self.issue("form:privacy", pillar="CRO", tier="LOW", title="Lead form without a privacy notice",
                                     expected="A short privacy note or link next to forms that collect personal data.",
                                     fix="Add a one-line privacy statement with a link to the policy beside the submit button.",
                                     source="Form audit", source_refs=["form_audit.forms"])
                    self.add_instance(iss, g(fm, "page_url"), f"form “{fid}” · {n_in} inputs")
                if flagged:
                    rc.issues += 1
                else:
                    rc.passed += 1
        vux = g(self.r, "visual_ux") or {}
        vps = g(vux, "viewports", {}) or {}
        if vps:
            rc = self.recon("Viewport rendering (above the fold)")
            for name, v in vps.items():
                for defect in g(v, "detected_defects", []) or []:
                    rc.measured += 1
                    rc.issues += 1
                    iss = self.issue(f"vp:{defect}", pillar="CRO", tier="MEDIUM", title=clean(defect),
                                     expected="A clear primary action and working navigation in the first screen on every device.",
                                     fix="Place the primary CTA in the first screen and keep navigation reachable on small screens.",
                                     source="Viewport rendering", source_refs=["visual_ux.viewports"])
                    self.add_instance(iss, "/", f"{human(name)} {g(v, 'width', '?')}×{g(v, 'height', '?')}")
                if not (g(v, "detected_defects", []) or []):
                    rc.measured += 1
                    rc.passed += 1
            for iss in self.reg.issues:
                if iss.key.startswith("vp:"):
                    iss.url_count = 1
                    iss.observed = f"Seen on {len(iss.instances)} of {len(vps)} tested viewports."

    def geo_aeo(self) -> None:
        geo = g(self.r, "geo_readiness") or {}
        ar = g(self.r, "agent_readiness") or {}
        sigs = g(ar, "signals", []) or []
        if sigs:
            rc = self.recon("AI crawler & agent signals")
            spec = {
                "ai_bot_robots": ("GEO", "HIGH", "AI crawlers blocked in robots.txt", "Allow GPTBot, PerplexityBot, Google-Extended and similar crawlers you want citing the site."),
                "llms_txt": ("GEO", "MINOR", "/llms.txt not published", "Publish /llms.txt listing the site's key pages and facts."),
                "llms_full_txt": ("GEO", "MINOR", "/llms-full.txt not published", "Publish /llms-full.txt with the full text of key pages."),
                "faq_schema": ("AEO", "LOW", "No FAQPage / QAPage markup", "Add FAQPage markup only where the page shows the questions and answers."),
                "extractable_definition": ("AEO", "LOW", "No extractable definition heading structure", "Open key pages with a heading and a one-sentence definition of the subject."),
            }
            for s in sigs:
                rc.measured += 1
                key = str(g(s, "key", ""))
                summary = str(g(s, "summary", "") or "")
                if key.startswith("llms"):
                    # Informational only: no evidence /llms.txt changes AI citations.
                    continue
                if key == "ai_bot_robots" and "no robots.txt" in summary.lower():
                    rc.passed += 1
                    self.passed("GEO", "AI crawlers not blocked (no robots.txt published)", "Agent-readiness signal", clean(summary, 200))
                    continue
                pillar, tier, title, fix = spec.get(key, ("GEO", "LOW", f"{human(key)} missing", ""))
                if str(g(s, "status", "")).upper() == "PRESENT":
                    rc.passed += 1
                    self.passed(pillar, title.replace(" not published", " published").replace("No ", "").replace(" blocked", " allowed"), "Agent-readiness signal", clean(g(s, "summary"), 200))
                else:
                    rc.issues += 1
                    iss = self.issue(f"sig:{key}", pillar=pillar, pillars=("AEO",) if pillar == "GEO" else ("GEO",), tier=tier, title=title,
                                     observed=clean(g(s, "summary"), 260), fix=fix, source="Agent-readiness signal", source_refs=[f"agent_readiness.{key}"])
                    self.add_instance(iss, "site")
                    iss.url_count = 1
        from app.reports.books.data import valid_contradictions
        contras = valid_contradictions(self.r)
        if contras:
            rc = self.recon("Entity-graph contradictions")
            for c in contras:
                rc.measured += 1
                rc.issues += 1
                ctype = human(g(c, "contradiction_type"))
                iss = self.issue(f"contra:{g(c, 'contradiction_type')}:{g(c, 'declared_type')}:{g(c, 'detected_type')}", pillar="GEO", pillars=("AEO", "SEO"),
                                 tier="MEDIUM", title=f"{ctype}: {clean(g(c, 'declared_type'))} vs {clean(g(c, 'detected_type'))}",
                                 analysis=clean(g(c, "reason"), 400), expected="The brand and entity names agree across schema, Open Graph and visible copy.",
                                 fix="Use one canonical entity name in Organization schema, og:site_name/og:title and visible headings, or make the difference intentional and consistent.",
                                 source="Entity graph", source_refs=[str(g(c, "id", ""))], confidence=g(c, "confidence"))
                for e in g(c, "evidence", []) or []:
                    self.add_instance(iss, g(e, "url"), f"{clean(g(e, 'element'), 40)} = “{clean(g(e, 'value'), 90)}”")
                iss.url_count = len({i.path for i in iss.instances})
                iss.observed = f"{len(iss.instances)} conflicting value(s)" + (f", confidence {float(g(c, 'confidence')):.2f}" if g(c, "confidence") is not None else "") + "."
        cr = g(self.r, "consistency_report") or {}
        if g(cr, "checks_run"):
            rc = self.recon("Cross-chapter consistency gate")
            det = g(cr, "contradictions_detected", []) or []
            inc = g(cr, "inconclusive_items", []) or []
            rc.measured = int(g(cr, "checks_run") or 0)
            rc.issues = len(det)
            rc.not_tested = min(len(inc), max(0, rc.measured - rc.issues))
            rc.passed = max(0, rc.measured - rc.issues - rc.not_tested)
            for x in det:
                iss = self.issue(f"consistency:{clean(x, 60)}", pillar="GEO", tier="HIGH", title="Report sections disagree on a measured fact",
                                 observed=clean(g(x, "description") or x, 300), source="Consistency gate", source_refs=["consistency_report"])
                self.add_instance(iss, "site")
            for x in inc[: rc.not_tested]:
                self.untested("GEO", clean(g(x, "description") or x, 120), "Consistency gate", "Inconclusive")
            if rc.passed:
                self.passed("GEO", f"{rc.passed} cross-chapter consistency checks agree", "Consistency gate", clean(g(cr, "summary"), 200))
        ca = g(geo, "claims_analysis") or {}
        claims = g(ca, "claims", []) or []
        if claims:
            rc = self.recon("Claim verifiability")
            iss = None
            for c in claims:
                rc.measured += 1
                if g(c, "is_fluff") or not g(c, "machine_citable"):
                    rc.issues += 1
                    iss = self.issue("claims:unverifiable", pillar="GEO", pillars=("CRO",), tier="LOW", title="Claim an AI engine cannot verify",
                                     expected="Claims carry a number, source, date or named proof that an engine can cite.",
                                     fix="Attach a concrete anchor (figure, study, certification, date) to the claim or soften it.",
                                     source="Claim extraction", source_refs=["geo_readiness.claims_analysis"])
                    reasons = []
                    fluff = g(c, "fluff_terms", []) or []
                    if g(c, "is_fluff"):
                        reasons.append(f"marketing fluff ({', '.join(fluff[:3])})" if fluff else "promotional/vague wording")
                    spec = g(c, "specificity_score")
                    if spec is not None and float(spec) < 0.65:
                        reasons.append(f"low specificity ({round(float(spec) * 100)}/100)")
                    vs = g(c, "verifiability_score")
                    if vs is not None and float(vs) < 0.70:
                        reasons.append(f"low verifiability ({round(float(vs) * 100)}/100; no source/metric/date)")
                    why = "; ".join(reasons) or "lacks verifiable anchor"
                    self.add_instance(iss, g(c, "source_url"), f"“{clean(g(c, 'object') or g(c, 'evidence_passage'), 110)}” · {why}")
                else:
                    rc.passed += 1
            if iss:
                iss.url_count = len({i.path for i in iss.instances})
                iss.observed = f"{len(iss.instances)} of {len(claims)} extracted claims are not machine-citable."
        cp = g(geo, "citation_passages") or {}
        passages = g(cp, "passages", []) or []
        if passages:
            rc = self.recon("Citation-passage scoring")
            iss = None
            for p in passages:
                rc.measured += 1
                tier_name = str(g(p, "readiness_tier", "")).upper()
                if "WEAK" in tier_name or "NOT" in tier_name:
                    rc.issues += 1
                    iss = self.issue("passages:weak", pillar="GEO", pillars=("AEO",), tier="MINOR", title="Passage too weak for AI citation",
                                     expected="Passages that name their subject and state a specific, self-contained fact.",
                                     fix="Rewrite the passage to name the subject in the first sentence and add a concrete fact.",
                                     source="Citation-passage scoring", source_refs=["geo_readiness.citation_passages"])
                    failed = [
                        str(k).replace("_", " ")
                        for k, v in (g(p, "checks", {}) or {}).items()
                        if v is False
                    ]
                    why_p = f" · failed: {', '.join(failed[:4])}" if failed else ""
                    self.add_instance(iss, g(p, "source_url"), f"score {g(p, 'total_score', '—')}{why_p} · “{clean(g(p, 'raw_text'), 110)}”")
                else:
                    rc.passed += 1
            if iss:
                iss.url_count = len({i.path for i in iss.instances})
                iss.observed = f"{len(iss.instances)} of {len(passages)} scanned passages are weak."
        sx = g(geo, "schema_crosscheck") or {}
        # Absence of a schema type is not an issue on its own: types are recommended only where the page
        # visibly contains what they describe (handled per page by the SEO intelligence layer).
        miss = []
        if miss:
            rc = self.recon("Schema cross-check")
            iss = self.issue("schema:recommended", pillar="GEO", pillars=("SEO", "AEO"), tier="LOW", title="Recommended schema type not present",
                             observed=f"Detected: {', '.join(g(sx, 'detected_schemas', []) or []) or 'none'}.",
                             expected="Schema types that match the site's content and business model.",
                             fix="Add the missing types only where the page visibly contains that content.",
                             source="Schema cross-check", source_refs=["geo_readiness.schema_crosscheck"])
            for m in miss:
                rc.measured += 1
                rc.issues += 1
                self.add_instance(iss, "site", f"{m} not found")
            iss.url_count = 1
        self._questions(geo)
        self._ai_search()

    def _questions(self, geo: Any) -> None:
        gai = g(self.r, "geo_aeo_intelligence") or {}
        aeo = (gai.get("aeo") if isinstance(gai, dict) else None) or {}
        if aeo.get("status") == "analysed":
            # One question set, one denominator: the AI-evaluated buyer questions.
            rc = self.recon("Buyer questions (AI-evaluated)")
            spec_v = {"unanswered": ("MEDIUM", "Buyer question has no answer on the site"),
                      "partial": ("LOW", "Buyer question only partly answered")}
            for e in aeo.get("evaluations") or []:
                v = e.get("verdict")
                text = clean(e.get("question"), 160)
                rc.measured += 1
                if v == "answered":
                    rc.passed += 1
                    continue
                if v not in spec_v:
                    rc.not_tested += 1
                    self.untested("AEO", text, "Buyer questions", "Not evaluated")
                    continue
                rc.issues += 1
                tier, title = spec_v[v]
                iss = self.issue(f"q:{v}", pillar="AEO", pillars=("GEO",), tier=tier, title=title,
                                 expected="A direct, complete and supported answer on a crawlable page.",
                                 fix="Publish a direct answer using facts the business can verify; see the answer structure in the AEO chapter.",
                                 source="AEO buyer-question evaluation", source_refs=["geo_aeo_intelligence.aeo"])
                gap = clean(e.get("gap"), 160)
                self.add_instance(iss, e.get("best_url") or "site", f"“{text}”" + (f" · {gap}" if gap else ""))
            for v in spec_v:
                iss = self._by_key.get(f"q:{v}")
                if iss:
                    iss.url_count = len({i.path for i in iss.instances})
                    iss.observed = f"{len(iss.instances)} of {rc.measured} buyer questions."
            return
        q50 = g(geo, "question_graph_50") or {}
        sets = [("50-question buyer graph", g(q50, "questions", []) or []), ("Core buyer questions", g(geo, "questions", []) or [])]
        spec = {
            "CONFLICTING": ("HIGH", "Site gives conflicting answers to a buyer question"),
            "UNSUPPORTED": ("MEDIUM", "Buyer question has no answer on the site"),
            "PARTIAL": ("LOW", "Buyer question only partly answered"),
        }
        seen: List[str] = []
        for label, qs in sets:
            if not qs:
                continue
            rc = self.recon(f"Question coverage · {label}")
            for q in qs:
                rc.measured += 1
                text = clean(g(q, "question"), 160)
                st = str(g(q, "status", "")).upper()
                if any(similar(text, s) for s in seen):
                    rc.excluded += 1
                    continue
                seen.append(text)
                if st == "SUPPORTED":
                    rc.passed += 1
                    continue
                if st not in spec:
                    rc.not_tested += 1
                    self.untested("AEO", text, label, human(st) or "Not evaluated")
                    continue
                rc.issues += 1
                tier, title = spec[st]
                iss = self.issue(f"q:{st}", pillar="AEO", pillars=("GEO",), tier=tier, title=title,
                                 expected="A direct, extractable answer on a crawlable page.",
                                 fix="Publish a direct answer (one to three sentences, subject named first) on the most relevant page.",
                                 source="Question coverage", source_refs=[f"geo_readiness.{'question_graph_50' if label.startswith('50') else 'questions'}"])
                rec = clean(g(q, "recommended_answer"), 200)
                self.add_instance(iss, g(q, "evidence_url") or "site",
                                  f"“{text}” ({clean(g(q, 'category'), 40)})" + (f" · publish: {rec}" if rec else ""))
            if rc.excluded:
                rc.note = "Questions already listed from the other question set are counted once."
        for st in spec:
            iss = self._by_key.get(f"q:{st}")
            if iss:
                iss.url_count = len({i.path for i in iss.instances})
                iss.observed = f"{len(iss.instances)} question(s)."
        aeo = g(self.r, "aeo_intelligence") or {}
        # Legal pages and consumable-product templates (ingredients, contraindications) never apply to
        # buyer answers for a non-consumable business; such rows are template noise, not issues.
        ac = [a for a in (g(aeo, "answer_completeness", []) or [])
              if not re.search(r"/(privacy|terms|cookie|legal)", str(g(a, "target_url") or ""))
              and not re.match(r"\s*\d+\.", str(g(a, "question_text") or ""))
              and not any(re.search(r"ingredient|contraindication", str(g(e, "element_name") or ""), re.I)
                          for e in (g(a, "elements_evaluated", []) or []))]
        if ac:
            rc = self.recon("Product answer completeness")
            for a in ac:
                rc.measured += 1
                missing = [g(e, "element_name") for e in (g(a, "elements_evaluated", []) or []) if g(e, "is_mandatory") and not g(e, "is_present")]
                if not missing:
                    rc.passed += 1
                    continue
                rc.issues += 1
                iss = self.issue("aeo:completeness", pillar="AEO", tier="LOW", title="Product answer missing required elements",
                                 expected="Product and service answers cover every mandatory element (identity, specifications, use, price, proof).",
                                 fix="Add the missing elements to the product page copy near the top.",
                                 source="Answer completeness", source_refs=["aeo_intelligence.answer_completeness"])
                self.add_instance(iss, g(a, "target_url"), f"“{clean(g(a, 'question_text'), 100)}” · missing {', '.join(map(str, missing))} · {g(a, 'completeness_score_pct', '—')}% complete")
            iss = self._by_key.get("aeo:completeness")
            if iss:
                iss.url_count = len({i.path for i in iss.instances})
                iss.observed = f"{len(iss.instances)} of {len(ac)} product questions are incomplete."

    def _ai_search(self) -> None:
        rows = g(self.r, "ai_search_matrix", []) or []
        if not rows:
            return
        rc = self.recon("AI answer-quality evaluation", "Model-evaluated buyer queries (score out of 10).")
        for q in rows:
            rc.measured += 1
            try:
                score = float(g(q, "score"))
            except (TypeError, ValueError):
                rc.not_tested += 1
                self.untested("AEO", clean(g(q, "query"), 140), "AI answer-quality evaluation", "Not scored")
                continue
            if score >= 7:
                rc.passed += 1
                self.passed("AEO", clean(g(q, "query"), 140), "AI answer-quality evaluation", f"Answer quality {score:g}/10")
                continue
            rc.issues += 1
            tier = "MEDIUM" if score <= 3 else "LOW"
            iss = self.issue(f"aiq:{tier}", pillar="AEO", pillars=("GEO",), tier=tier,
                             title="Buyer query gets a weak answer from the site's content" if tier == "LOW" else "Buyer query gets a poor answer from the site's content",
                             expected="Answer quality of 7/10 or more: correct, specific and attributable to the site.",
                             fix="Publish the facts named in the gap analysis on the page that should answer the query.",
                             analysis_is_ai=True, source="AI answer-quality evaluation", source_refs=["ai_search_matrix"])
            gap = clean(g(q, "gap_analysis"), 220)
            self.add_instance(iss, "site", f"“{clean(g(q, 'query'), 110)}” · {score:g}/10" + (f" · {gap}" if gap else ""))
        for tier in ("MEDIUM", "LOW"):
            iss = self._by_key.get(f"aiq:{tier}")
            if iss:
                iss.url_count = 1
                iss.observed = f"{len(iss.instances)} of {len(rows)} evaluated queries."
                iss.analysis = "Each row carries the model's gap analysis of what the site's content is missing for that query."

    def opportunities(self) -> None:
        gos = g(self.r, "growth_opportunities", []) or []
        if gos:
            row = self.recon("Growth opportunities", "Opportunities, not defects; shown in the CRO chapter. Placeholder entries are withheld.")
            for o in gos:
                row.measured += 1
                row.excluded += 1

    # ------------------------------------------------------------ hypotheses
    def hypotheses(self) -> None:
        confirmed = [f.title for f in self.d.findings] + [f.title for f in self.d.business_context] + list(self.d.observations)
        confirmed_ids = {f.source_id for f in self.d.findings} | {f.source_id for f in self.d.business_context}
        measured = [(i.title, i.pillar) for i in self.reg.issues if not i.is_finding]

        def is_known(text: str, pillar: str = "") -> bool:
            if any(similar(text, t) or similar(text[:120], t[:120]) for t in confirmed):
                return True
            toks = _tokens(text)
            return any(len(toks & _tokens(t)) >= 2 for t, _p in measured)

        out: List[Hypothesis] = []
        expl = g(self.r, "exploratory_hypotheses", []) or []
        if expl:
            rc = self.recon("Exploratory hypotheses", "Hypotheses that repeat a confirmed finding or a measured issue are counted once, there.")
            for f in expl:
                rc.measured += 1
                title = clean(g(f, "title") or g(f, "finding_title") or g(f, "description"), 200)
                primary, _ = classify_pillars(enum_val(g(f, "category", "")), title)
                if not title or str(g(f, "finding_id", "")) in confirmed_ids or is_known(title, primary):
                    rc.excluded += 1
                    continue
                rc.not_tested += 1
                out.append(self._from_finding(f, title, primary))
        mat = g(self.r, "hypotheses_matrix", []) or []
        if mat:
            rc = self.recon("Hypotheses matrix (Bayesian engine)", "Statements that repeat a confirmed finding or a measured issue are counted once, there.")
            dom = {"CONVERSION": "CRO", "UX": "CRO", "CRO": "CRO", "TRUST": "CRO", "SEO": "SEO", "TECHNICAL": "SEO",
                   "CONTENT": "SEO", "GEO": "GEO", "AI": "GEO", "AI_SEARCH": "AEO", "AEO": "AEO", "ENTITY": "GEO"}
            for h in mat:
                rc.measured += 1
                stmt = clean(g(h, "statement"), 240)
                if not stmt or is_known(stmt) or any(similar(stmt, x.statement) for x in out):
                    rc.excluded += 1
                    continue
                rc.not_tested += 1
                post, prior = g(h, "posterior_confidence"), g(h, "prior_probability")
                why = []
                status_ = human(g(h, "status")).lower()
                if status_ in ("validated", "supported", "confirmed"):
                    why.append(f"The hypothesis engine marked it {status_}, but no direct evidence record backs it, so it is not a confirmed finding.")
                elif status_:
                    why.append(f"Hypothesis engine status: {status_}.")
                if post is not None:
                    why.append(f"Posterior confidence {float(post):.2f}" + (f" (prior {float(prior):.2f})" if prior is not None else "") + " is below the confirmation threshold.")
                if not (g(h, "supporting_evidence_refs") or g(h, "supporting_summaries")):
                    why.append("No supporting evidence record was found in this run.")
                if g(h, "contradicting_summaries"):
                    why.append("Recorded evidence partly contradicts it.")
                validate = [f"Connect {human(t)}" if not str(t).lower().startswith(("connect", "run")) else clean(t) for t in (g(h, "required_telemetry", []) or [])]
                if g(h, "recommended_action"):
                    validate.append(clean(g(h, "recommended_action"), 220))
                out.append(Hypothesis(
                    hid="", statement=stmt, pillar=dom.get(str(g(h, "domain", "")).upper(), "CRO"), source="Hypotheses matrix",
                    supporting=[clean(s, 260) for s in (g(h, "supporting_summaries", []) or []) if clean(s)],
                    contradicting=[clean(s, 260) for s in (g(h, "contradicting_summaries", []) or []) if clean(s)],
                    evidence_ids=[str(x) for x in (g(h, "supporting_evidence_refs", []) or []) + (g(h, "contradicting_evidence_refs", []) or [])],
                    confidence=float(post) if post is not None else None, confidence_label="posterior",
                    why_unverified=why, validate_with=validate, source_ref=str(g(h, "id", "")),
                ))
        out.sort(key=lambda h: (["SEO", "GEO", "AEO", "CRO"].index(h.pillar) if h.pillar in PILLARS else 9, -(h.confidence or 0)))
        for i, h in enumerate(out, 1):
            h.hid = f"HYP-{i:02d}"
        self.reg.hypotheses = out

    def _from_finding(self, f: Any, title: str, pillar: str) -> Hypothesis:
        supporting: List[str] = []
        for t in (g(f, "description"), g(f, "observed_result"), g(f, "diagnosis")):
            t = clean(t, 260)
            if t and t != title and not any(similar(t, s) for s in supporting):
                supporting.append(t)
        for o in g(f, "detailed_observations", []) or []:
            t = clean(g(o, "description"), 220)
            if t and not any(similar(t, s) for s in supporting):
                supporting.append(t + (f" ({url_path(g(o, 'url'), self.domain)})" if g(o, "url") else ""))
        for ev in (g(f, "evidence", []) or [])[:3]:
            t = clean(g(ev, "snippet") or g(ev, "excerpt") or g(ev, "observed_value"), 160)
            if t and not any(similar(t, s) for s in supporting):
                supporting.append(f"{url_path(g(ev, 'url'), self.domain)}: {t}")
        ids = [str(e) for e in (g(f, "evidence_refs", []) or []) + (g(f, "evidence_ids", []) or []) if isinstance(e, str)]
        conf = g(f, "confidence")
        why: List[str] = []
        sil = enum_val(g(f, "source_integrity_label", "")).upper()
        vst = str(g(f, "verification_status", "") or "").lower()
        if "SINGLE_SOURCE" in sil or "single_source" in vst:
            why.append("Reported by a single detector; no second source corroborated it.")
        if isinstance(conf, (int, float)) and conf < 0.6:
            why.append(f"Confidence {conf:.2f} is below the 0.60 confirmation threshold.")
        if not (g(f, "evidence") or ids):
            why.append("No direct evidence record was captured for it.")
        ec = enum_val(g(f, "evidence_class", "")).upper()
        if "INFER" in ec or "MODEL" in ec:
            why.append("Inferred by the analysis model rather than observed directly on the page.")
        lim = clean(g(f, "data_limitations") or g(f, "limitations"), 220)
        if lim:
            why.append(lim)
        if str(g(f, "release_status", "")).upper() == "PENDING_APPROVAL":
            why.append("Pending reviewer approval.")
        if not why:
            why.append("It did not pass the evidence gate for confirmed findings (direct evidence or corroboration) in this run.")
        validate: List[str] = []
        for v in [g(f, "acceptance_criteria"), g(f, "validation_criteria")] + list(g(f, "verification_steps", []) or []):
            t = clean(v, 220)
            if t and not _GENERIC_STEP.match(t) and not any(similar(t, x) for x in validate):
                validate.append(t)
        if g(f, "connector_effect"):
            from app.reports.books.data import format_connector_note
            validate.append(format_connector_note(g(f, "connector_effect")))
        note = clean(g(f, "verification_notes"), 360)
        note = re.sub(r"^\[AI Review:\s*(\w+)\]\s*", lambda m: f"AI review ({m.group(1).lower()}): ", note)
        label = re.sub(r"^\w+Confidence\.", "", clean(g(f, "confidence_display_label") or g(f, "confidence_label"))).replace("_", " ")
        return Hypothesis(hid="", statement=title, pillar=pillar, source="Exploratory analysis", supporting=supporting[:5],
                          evidence_ids=list(dict.fromkeys(ids))[:8], confidence=float(conf) if isinstance(conf, (int, float)) else None,
                          confidence_label=label, why_unverified=why, validate_with=validate[:4], analysis=note,
                          source_ref=str(g(f, "finding_id", "")))

    # --------------------------------------------------------------- linking
    # Register rows whose finding counterpart uses different vocabulary.
    _LINK_HINTS = (
        ("content:cannibal", r"cannibal|near-duplicate"),
        ("meta:missing_descriptions", r"missing (a )?meta description|meta description(s)? (is |are )?missing"),
        ("meta:missing_titles", r"missing (a )?title|title (tag )?missing"),
        ("meta:too_long_titles", r"title.*(pixel|width|truncat|too long)"),
        ("meta:too_long_descriptions", r"description.*(pixel|width|truncat|too long)"),
        ("perf:ttfb", r"ttfb|time to first byte"),
        ("perf:render_blocking", r"render-blocking"),
        ("heading:Page has more than one H1", r"\bh1\b|heading"),
        ("heading:Same H1 reused across pages", r"\bh1\b"),
        ("img:no_alt", r"\balt\b|alternative text"),
        ("img:dimensions", r"dimension|layout shift|\bcls\b"),
        ("schema:product", r"product schema|offer"),
        ("sig:faq_schema", r"\bfaq\b"),
        ("arch:depth", r"click depth|buried|clicks? (from|deep)"),
        ("arch:orphan", r"orphan"),
        ("link:broken_internal", r"broken internal|internal links? pointing"),
        ("link:broken_external", r"outbound links?|broken outbound"),
        ("q:UNSUPPORTED", r"unanswered|no (direct )?answer"),
    )

    def link_findings(self) -> None:
        findings = self.d.findings
        for iss in self.reg.issues:
            if iss.is_finding:
                continue
            best: Optional[BookFinding] = None
            best_score = 0
            itoks = _tokens(iss.title)
            ipaths = {i.path for i in iss.instances}
            crit = iss.title[5:].split(" ")[0] if iss.key.startswith("wcag:") else ""
            hint = next((rx for k, rx in self._LINK_HINTS if iss.key == k), "")
            if not hint:
                topic_rx = next((rx for t, rx in self._TOPICS if re.search(rx, iss.title, re.I)), "")
                hint = topic_rx
            for f in findings:
                if iss.pillar != f.pillar and iss.pillar not in f.pillars and f.pillar not in iss.pillars:
                    continue
                if crit and any(f"WCAG {crit}" in e.text for e in f.evidence):
                    best, best_score = f, 99
                    break
                if hint and re.search(hint, f.title, re.I):
                    best, best_score = f, 50
                    break
                score = len(itoks & _tokens(f.title))
                if score < 2:
                    continue
                if ipaths & set(f.affected_paths):
                    score += 0.5  # tie-break only
                if score > best_score:
                    best, best_score = f, score
            if best is not None and best_score >= 2:
                iss.finding_ref = best.display_id
                if not iss.analysis and best.root_cause:
                    iss.analysis = best.root_cause
                    iss.analysis_is_ai = bool(best.ai_review)

    # ---------------------------------------------------------------- merging
    # Different detectors that measure the same defect. Rows of one topic (same
    # pillar, not confirmed findings) become one issue with every source and URL.
    _TOPICS = (
        ("product_schema", r"product.*(schema|offer)|offer.*schema"),
        ("img_dimensions", r"dimension|layout shift|width and height"),
        ("cannibal", r"cannibal|competing for the same topic|url conflict cluster"),
        ("multiple_h1", r"more than one h1|multiple h1|exactly one non-empty h1|h1 structure"),
        ("missing_h1", r"has no h1|missing h1"),
        ("meta_desc_missing", r"meta description (missing|presence)|missing (a )?meta description"),
        ("title_length", r"title (longer|length)|title.*pixel|serp title|serp pixel"),
        ("ttfb", r"\bttfb\b|time to first byte|server response"),
        ("render_blocking", r"render-blocking"),
        ("click_depth", r"click depth|clicks? from the homepage"),
        ("faq", r"\bfaq"),
        ("alt_text", r"\balt\b|alternative text|non-text content"),
    )

    def merge_topics(self) -> None:
        groups: Dict[str, List[Issue]] = {}
        for iss in self.reg.issues:
            if iss.is_finding or iss.key.startswith("wcag:"):
                continue
            topic = next((t for t, rx in self._TOPICS if re.search(rx, iss.title, re.I)), "")
            if topic:
                groups.setdefault(topic, []).append(iss)
        drop = set()
        for rows in groups.values():
            if len(rows) < 2:
                continue
            rows.sort(key=lambda i: (-len(i.instances), TIER_RANK[i.tier]))
            keep = rows[0]
            for o in rows[1:]:
                keep.tier = min(keep.tier, o.tier, key=lambda t: TIER_RANK[t])
                keep.instances += o.instances
                keep.url_count = max(keep.url_count, o.url_count)
                for attr in ("expected", "fix", "analysis"):
                    if not getattr(keep, attr) and getattr(o, attr):
                        setattr(keep, attr, getattr(o, attr))
                if o.analysis_is_ai and keep.analysis == o.analysis:
                    keep.analysis_is_ai = True
                if o.observed and not similar(o.observed, keep.observed):
                    keep.observed = " ".join(x for x in (keep.observed, o.observed) if x)
                keep.source_refs += [r for r in o.source_refs if r not in keep.source_refs]
                if o.source not in keep.source.split(" + "):
                    keep.source = f"{keep.source} + {o.source}"
                keep.pillars = tuple(p for p in dict.fromkeys(keep.pillars + o.pillars + (o.pillar,)) if p != keep.pillar)
                if keep.confidence is None:
                    keep.confidence = o.confidence
                drop.add(id(o))
        self.reg.issues = [i for i in self.reg.issues if id(i) not in drop]

    # -------------------------------------------------------------- finalize
    def finalize(self) -> None:
        for iss in self.reg.issues:
            seen = set()
            uniq = []
            for inst in iss.instances:
                k = (inst.path, inst.detail)
                if k not in seen:
                    seen.add(k)
                    uniq.append(inst)
            iss.instances = uniq
            if not iss.url_count:
                iss.url_count = len({i.path for i in iss.instances})
            tmpl: Dict[str, int] = {}
            for p in {i.path for i in iss.instances}:
                kind = "Site-wide" if p == "site" else template_kind(p)
                tmpl[kind] = tmpl.get(kind, 0) + 1
            iss.templates = tmpl
        self.reg.issues.sort(key=lambda i: (TIER_RANK[i.tier], 0 if i.is_finding else 1, -i.url_count, i.title))
        counters: Dict[str, int] = {}
        for iss in self.reg.issues:
            if iss.is_finding:
                continue
            counters[iss.pillar] = counters.get(iss.pillar, 0) + 1
            iss.iid = f"{iss.pillar}-R{counters[iss.pillar]:03d}"
        man = self.d.raw.get("manifest") or {}
        op = g(self.r, "orphan_pages") or {}
        orphan_measured = str(g(op, "status", "")).upper() not in ("UNMEASURED", "NOT_MEASURED", "")
        cands = man.get("orphan_urls") or []
        untested = man.get("untested_discovered_urls") or []
        self.reg.coverage = {
            "pages_inspected": self.d.pages_inspected,
            "urls_discovered": self.d.urls_discovered,
            "coverage_pct": self.d.coverage_pct,
            "sampling_status": man.get("sampling_status") or "",
            "discovery_truncated": bool(man.get("discovery_truncated")),
            "untested_discovered_urls": [url_path(u, self.domain) for u in untested],
            "orphan_candidates": [] if orphan_measured else [url_path(u, self.domain) for u in cands],
            "orphan_candidates_note": "" if orphan_measured or not cands else (
                "Sitemap URLs that no crawled page links to. Not verified as orphans: the crawl inspected a sample, so links from "
                "uncrawled pages are unknown."),
            "link_check": {k: man.get("link_check_summary", {}).get(k) for k in ("candidates", "checked", "not_checked_over_budget", "unreachable_count")}
            if man.get("link_check_summary") else {},
        }
        if cands and not orphan_measured:
            row = self.recon("Orphan candidates (sampled crawl)", "Not verified: orphan detection needs the full crawl; listed under coverage.")
            row.measured = row.excluded = len(cands)


def build_issue_register(report: Any, d: BookData) -> IssueRegister:
    b = _Builder(report, d)
    b.findings()
    b.meta()
    b.headings()
    b.media()
    b.wcag()
    b.diagnostics()
    b.checks()
    b.pages()
    b.links()
    b.architecture()
    b.schema_security_perf()
    b.cro()
    b.geo_aeo()
    b.opportunities()
    b.merge_topics()
    b.hypotheses()
    b.link_findings()
    b.finalize()
    return b.reg


def filter_issues(issues: Iterable[Issue], *, pillar: Optional[str] = None, tier: Optional[str] = None,
                  template: Optional[str] = None, source: Optional[str] = None, q: Optional[str] = None) -> List[Issue]:
    out = []
    qq = (q or "").lower().strip()
    for i in issues:
        if pillar and not i.in_pillar(pillar.upper()):
            continue
        if tier and i.tier != tier.upper():
            continue
        if template and template not in i.templates:
            continue
        if source and source.lower() not in i.source.lower():
            continue
        if qq and qq not in (i.title + " " + i.observed + " " + " ".join(x.path for x in i.instances)).lower():
            continue
        out.append(i)
    return out
