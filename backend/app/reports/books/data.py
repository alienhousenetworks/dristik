"""
Book data model.

Turns an ExecutiveReport into one normalized, evidence-grounded view model that
every audit book (Complete, SEO, GEO, AEO, CRO) renders from.

Rules this module enforces:
- One source of truth for scores (CanonicalScorecardEngine via snapshot metadata).
- Findings are de-duplicated, assigned to pillars, triaged (broken / at risk),
  and sorted broken-first.
- Each of the six finding parts gets distinct text; repeated sentences are dropped.
- Evidence IDs are resolved against the evidence ledger; nothing is invented.
- Internal enums are translated to plain language.
- Placeholder, canned, or malformed content (fallback narratives, broken code
  patches, generic SaaS remedies) is withheld instead of printed.
"""
from __future__ import annotations

import base64
import io
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple
from urllib.parse import urlparse

PILLARS = ("SEO", "GEO", "AEO", "CRO")

PILLAR_NAMES = {
    "SEO": "Technical & On-Page SEO",
    "GEO": "Generative Engine Optimization",
    "AEO": "Answer Engine Visibility",
    "CRO": "Conversion & Experience",
}

SEVERITY_RANK = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3, "INFO": 4}

# --------------------------------------------------------------------------- #
# Generic helpers
# --------------------------------------------------------------------------- #


def g(obj: Any, name: str, default: Any = None) -> Any:
    """Read an attribute or dict key."""
    if obj is None:
        return default
    if isinstance(obj, dict):
        val = obj.get(name, default)
    else:
        val = getattr(obj, name, default)
    return default if val is None else val


def enum_val(v: Any) -> str:
    if v is None:
        return ""
    return str(getattr(v, "value", v))


_WS = re.compile(r"\s+")
_VERIFIED_SUFFIX = re.compile(r"\s*\(Verified across \d+ audited URL\(s\)\)\.?", re.I)
_ENUM_PAREN = re.compile(r"\s*\((?:[A-Z]{2,}(?:_[A-Z0-9]+)+)\)")
_ENUM_TOKEN = re.compile(r"\b[A-Z]{2,}(?:_[A-Z0-9]+)+\b")


_COPY_INLINE = re.compile(r"https?://[^/\s]+(/[^\s]*)?\s+copy\s+[—–-]\s+(h1|meta|title|hero|cta|headline|[\w-]+):\s*", re.I)
_AREA_NAMES = {"h1": "H1", "meta": "Meta description", "title": "Title", "hero": "Hero", "cta": "CTA", "headline": "Headline"}


def _copy_inline_sub(m: "re.Match[str]") -> str:
    path = (m.group(1) or "/").rstrip("/") or "/"
    area = _AREA_NAMES.get(m.group(2).lower(), m.group(2).capitalize())
    return f"{path} · {area}: "


def clean(text: Any, limit: Optional[int] = None) -> str:
    """Collapse whitespace, strip boilerplate suffixes and doubled punctuation."""
    if text is None:
        return ""
    if isinstance(text, (list, tuple)):
        text = "; ".join(clean(t) for t in text if clean(t))
    s = _WS.sub(" ", str(text)).strip()
    if " copy " in s:
        s = _COPY_INLINE.sub(_copy_inline_sub, s)
    s = _VERIFIED_SUFFIX.sub("", s)
    s = _ENUM_PAREN.sub("", s)
    s = _ENUM_TOKEN.sub(lambda m: _HUMAN.get(m.group(0), m.group(0).replace("_", " ").lower()), s)
    s = re.sub(r"\.\.+(?=\s|$)", ".", s)
    s = s.replace("`", "")
    s = re.sub(r":\s*True\b", ": yes", s)
    s = re.sub(r":\s*False\b", ": no", s)
    s = re.sub(r"\.\s*;", ";", s)
    if limit and len(s) > limit:
        cut = s[: limit - 1].rsplit(" ", 1)[0]
        s = cut.rstrip(",;:") + "…"
    return s


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def similar(a: str, b: str) -> bool:
    """True when two texts say essentially the same thing."""
    na, nb = _norm(a), _norm(b)
    if not na or not nb:
        return False
    if na == nb:
        return True
    short, long_ = (na, nb) if len(na) <= len(nb) else (nb, na)
    if len(short) > 40 and short in long_:
        return True
    sa, sb = set(na.split()), set(nb.split())
    if not sa or not sb:
        return False
    overlap = len(sa & sb) / max(1, min(len(sa), len(sb)))
    return overlap > 0.85 and min(len(sa), len(sb)) >= 6


def pick_distinct(candidates: Iterable[Any], used: List[str], limit: Optional[int] = None) -> str:
    """Return the first candidate that does not repeat any already-used text."""
    for c in candidates:
        t = clean(c, limit)
        if not t or len(t) < 8:
            continue
        if any(similar(t, u) for u in used):
            continue
        used.append(t)
        return t
    return ""


def url_path(url: Any, domain: str = "") -> str:
    s = str(url or "").strip()
    if not s:
        return ""
    if not s.startswith("http"):
        return s
    p = urlparse(s)
    path = p.path or "/"
    if p.query:
        path += "?" + p.query
    return path


def fmt_score(v: Any) -> str:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return "—"
    return f"{f:.0f}" if abs(f - round(f)) < 0.05 else f"{f:.1f}"


def grade_for(score: Optional[float]) -> str:
    from app.domain.scoring.grades import letter_grade
    return letter_grade(score)


def band_for(score: Optional[float]) -> str:
    """Triage band for a 0-100 score."""
    if score is None:
        return "unchecked"
    if score >= 75:
        return "pass"
    if score >= 50:
        return "risk"
    return "broken"


# Plain-language translations of internal enums.
_HUMAN = {
    "NOT_CONNECTED": "Not connected",
    "NOT_CONFIGURED": "Not configured",
    "NOT_MEASURED": "Not measured",
    "UNMEASURED": "Not measured",
    "NOT_TESTED": "Not tested",
    "DATA_UNAVAILABLE": "Data unavailable",
    "NOT_APPLICABLE": "Not applicable",
    "NOT_ENOUGH_DATA": "Not enough data",
    "MEASURED": "Measured",
    "PARTIAL": "Partially measured",
    "PASS": "Passing",
    "DEFICIT": "Failing",
    "FAIL": "Failing",
    "SAMPLED_AUDIT": "Sampled audit",
    "SAMPLE_VERIFIED": "Verified on sample",
    "PAGE_VERIFIED": "Verified on page",
    "TECHNICAL_SEO": "Technical SEO",
    "ON_PAGE_SEO": "On-page SEO",
    "UX_CONVERSION": "Conversion & UX",
    "AI_SEARCH": "AI search",
    "COMPETITIVE": "Positioning",
    "CONTENT": "Content",
    "SCHEMA": "Structured data",
    "GEO": "GEO",
    "FULLY_ANSWERED": "Answered",
    "PARTIALLY_ANSWERED": "Partial",
    "UNANSWERED": "Unanswered",
    "SUPPORTED": "Answered",
    "UNSUPPORTED": "Unanswered",
    "CONFLICTING": "Conflicting",
    "HIGHLY_CITABLE": "Highly citable",
    "PARTIALLY_CITABLE": "Partially citable",
    "WEAK": "Weak",
    "NON_COMPLIANT": "Non-compliant",
    "COMPLIANT": "Compliant",
    "INFORMATIONAL": "Informational",
    "TRANSACTIONAL": "Transactional",
    "COMMERCIAL": "Commercial",
    "NAVIGATIONAL": "Navigational",
    "MID_FUNNEL": "Mid-funnel",
    "TOP_FUNNEL": "Top of funnel",
    "BOTTOM_FUNNEL": "Bottom of funnel",
    "ROBUST_AUTHORITY": "Substantial",
    "THIN_CONTENT": "Thin",
}


def human(v: Any) -> str:
    s = enum_val(v).strip()
    if not s:
        return "—"
    if s in _HUMAN:
        return _HUMAN[s]
    if s.isupper() or "_" in s:
        return s.replace("_", " ").lower().capitalize()
    return s


CAPABILITY_LABELS = {
    "technical_seo": "Technical SEO",
    "crawling_and_indexation": "Crawling & indexation",
    "international_seo": "International SEO (hreflang)",
    "on_page_seo": "On-page SEO",
    "content_intelligence": "Content quality",
    "structured_data": "Structured data",
    "internal_linking": "Internal linking",
    "performance": "Field performance (Core Web Vitals)",
    "backlink_intelligence": "Backlinks & authority",
    "search_analytics": "Search Console analytics",
    "historical_and_verification": "Historical trend & retest",
    "ai_crawler_access": "AI crawler accessibility",
    "rendering_compatibility": "JavaScript rendering parity",
    "entity_intelligence": "Entity clarity",
    "claim_verifiability": "Claim verifiability",
    "knowledge_coverage": "Knowledge coverage",
    "content_extractability": "Content extractability",
    "citation_readiness": "Citation readiness",
    "geo_structured_data": "Structured data (entity graph)",
    "source_authority": "External authority",
    "ai_retrieval_testing": "Live retrieval visibility",
    "citation_quality": "Citation quality",
    "competitor_intelligence": "Competitor AI visibility",
    "citation_monitoring_and_verification": "Citation monitoring",
    "question_universe": "Question coverage",
    "prompt_classification": "Question intent classification",
    "answer_quality": "Answer quality",
    "answer_structure": "Answer structure & schema",
    "search_answer_visibility": "Search-result answer visibility",
    "ai_answer_visibility": "AI answer visibility (per question)",
    "multi_engine_execution": "Live answer-engine queries",
    "citation_extraction": "Citation extraction",
    "brand_mention_and_sov": "Brand mentions & share of voice",
    "answer_accuracy": "Answer accuracy",
    "ai_referral_analytics": "AI referral traffic",
    "historical_citation_persistence": "Citation persistence over time",
    "ux_and_accessibility": "UX & accessibility",
    "accessibility_automated": "Accessibility (automated WCAG)",
    "ux_intelligence": "UX intelligence",
    "conversion_paths": "Conversion paths",
    "interactive_testing": "Interactive browser tests",
    "session_replay": "Session replay",
    "heatmaps": "Heatmaps",
    "funnel_analytics": "Funnel analytics",
    "revenue_attribution": "Revenue attribution",
    "form_intelligence": "Form friction",
    "ab_experiments": "A/B experiments",
    "mobile_intelligence": "Mobile usability",
    "remediation_and_verification": "Remediation verification",
}

CAPABILITY_UNLOCK = {
    "backlink_intelligence": "Connect a backlink provider to measure referring domains and authority.",
    "search_analytics": "Connect Google Search Console to see indexed pages, queries, impressions and CTR.",
    "historical_and_verification": "Run a follow-up audit to compare against this baseline.",
    "performance": "Connect PageSpeed Insights / CrUX for field LCP, INP and CLS.",
    "structured_data": "Structured data was observed but not scored; see schema evidence in the SEO chapter.",
    "rendering_compatibility": "Enable JavaScript rendering in the crawl profile to compare raw and rendered HTML.",
    "source_authority": "Connect the external authority connector to measure third-party corroboration.",
    "ai_retrieval_testing": "Connect the Live AI Search connector to run real prompts against AI engines.",
    "citation_quality": "Live answers that cite your pages are checked against the crawled page; needs live AI search.",
    "claim_verifiability": "Crawl pages with factual claims so each can be traced to on-site evidence.",
    "knowledge_coverage": "Evaluate the question graph against crawled content.",
    "competitor_intelligence": "Add competitor domains and connect live AI search to benchmark visibility.",
    "citation_monitoring_and_verification": "Enable citation monitoring to track AI citations over time.",
    "question_universe": "Crawl the site so buyer questions can be matched to answers.",
    "search_answer_visibility": "Connect Google Search Console so buyer questions can be matched to real search queries.",
    "ai_answer_visibility": "Connect live answer engines; the highest-value buyer questions are then asked verbatim.",
    "prompt_classification": "Requires question-level intent classification evidence.",
    "multi_engine_execution": "Connect live answer engines (ChatGPT, Perplexity, Gemini, AI Overviews).",
    "citation_extraction": "Requires live answer-engine runs.",
    "brand_mention_and_sov": "Requires live answer-engine runs.",
    "answer_accuracy": "Requires live answers to compare against site facts.",
    "ai_referral_analytics": "Connect GA4 to measure sessions referred by AI assistants.",
    "historical_citation_persistence": "Requires repeated live AI runs over time.",
    "session_replay": "Connect a session-replay tool to observe real visitor behaviour.",
    "heatmaps": "Connect a heatmap tool to measure scroll and click attention.",
    "funnel_analytics": "Connect GA4 with conversion events to measure funnel drop-off.",
    "revenue_attribution": "Connect analytics with validated conversion tracking.",
    "ab_experiments": "Connect an experimentation platform to verify lift.",
    "mobile_intelligence": "Mobile usability was partially inspected; enable full viewport testing.",
    "remediation_and_verification": "Re-audit after fixes ship to verify outcomes.",
}

# --------------------------------------------------------------------------- #
# Data classes
# --------------------------------------------------------------------------- #


@dataclass
class EvidenceItem:
    eid: str
    path: str
    selector: str
    text: str
    source: str
    tags: str = ""


@dataclass
class Patch:
    title: str
    target: str
    before: str
    after: str
    explanation: str
    withheld_reason: str = ""


@dataclass
class BookFinding:
    source_id: str
    display_id: str = ""
    pillar: str = "SEO"
    pillars: Tuple[str, ...] = ()
    title: str = ""
    severity: str = "MEDIUM"
    triage: str = "risk"  # broken | risk
    priority: str = "P2"
    owner: str = "Engineering"
    effort: str = ""
    hours: str = ""
    window: str = ""
    affected_paths: List[str] = field(default_factory=list)
    affected_count: int = 0
    sample_size: int = 0
    merged_count: int = 1
    merged_ids: List[str] = field(default_factory=list)   # source IDs folded into this finding (G-08)
    evidence_state: str = "OBSERVED"                      # canonical EvidenceState value
    evidence_label: str = "Observed"
    scope: str = "url"                                    # site | template | url (G-10)
    problem: str = ""
    impact: str = ""
    impact_outcomes: List[str] = field(default_factory=list)
    who_affected: str = ""
    expected: str = ""
    evidence: List[EvidenceItem] = field(default_factory=list)
    evidence_ids: List[str] = field(default_factory=list)
    root_cause: str = ""
    related: List[str] = field(default_factory=list)
    confidence: Optional[float] = None
    confidence_label: str = ""
    confidence_basis: str = ""
    action: str = ""
    steps: List[str] = field(default_factory=list)
    patch: Optional[Patch] = None
    verification: List[str] = field(default_factory=list)
    connector_note: str = ""
    agent_id: str = ""
    ai_review: str = ""  # AI reviewer note on this finding (verification_notes), when recorded
    screenshot: str = ""  # data URI (PDF only)
    screenshot_note: str = ""
    screenshot_url: str = ""  # API URL of the capture (frontend)
    full_page_url: str = ""
    screenshot_bbox: Optional[Dict[str, Any]] = None
    screenshot_anchored: bool = False
    page: int = 0
    root_cause_id: str = ""
    limitations: str = ""
    copy_rec: Optional[Dict[str, Any]] = None        # SEO observed -> diagnosis -> recommended copy (finding_analysis.v2)
    review_note: str = ""                            # independent reviewer outcome when not plainly confirmed
    quality: Optional[Dict[str, Any]] = None         # quality-control outcome (finding_quality.v1)

    def standard_12_parts(self) -> Dict[str, str]:
        """Enterprise 12-part finding standard (Part 8.2)."""
        loc = "Site-wide" if self.scope == "site" else (", ".join(self.affected_paths[:5]) or "Audited URLs")
        ev = ", ".join(self.evidence_ids[:5]) if self.evidence_ids else (
            self.evidence[0].summary if self.evidence else "Captured during crawl inspection"
        )
        ver = "; ".join(self.verification) if self.verification else "Re-run audit check and confirm defect is resolved."
        return {
            "Finding": self.title or self.display_id,
            "Observation": self.problem or "Observed during automated inspection.",
            "Location": loc,
            "Evidence": ev,
            "Expected": self.expected or "Meets Dristik pillar quality standard.",
            "Impact": self.impact or "Affects site visibility, extractability, or conversion performance.",
            "Severity": f"{self.severity} ({self.triage})",
            "Confidence": f"{self.evidence_label}" + (f" ({self.confidence:.2f})" if self.confidence is not None else ""),
            "Root cause": (f"[{self.root_cause_id}] " if self.root_cause_id else "") + (self.root_cause or "Underlying template or content defect."),
            "Fix": self.action or ("; ".join(self.steps) if self.steps else "Apply recommended remediation."),
            "Verification": ver,
            "Limitations": self.limitations or self.connector_note or "Limited to inspected URLs and connected data sources.",
        }


@dataclass
class Check:
    pillar: str
    category: str
    name: str
    status: str  # pass | broken | risk | unchecked
    observed: str
    sample: str


@dataclass
class Capability:
    pillar: str
    cid: str
    label: str
    status: str
    score: Optional[float]
    note: str
    unlock: str
    source: str = "crawler"
    affected_urls: int = 0
    formula: str = ""


@dataclass
class PageRow:
    url: str
    path: str
    page_type: str
    http: str
    ttfb: str
    indexable: str
    canonical: str
    title: str
    title_len: str
    title_truncated: bool
    meta: str
    meta_len: str
    h1: str
    h1_count: str
    words: str
    schema: str
    depth: str
    inlinks: str
    findings: List[str] = field(default_factory=list)


@dataclass
class BookData:
    report: Any
    domain: str
    website_url: str
    brand: str
    industry: str
    market: str
    business_model: str
    execution_date: str
    execution_ts: str
    report_ref: str
    run_id: str
    snapshot_id: str
    snapshot_digest: str
    scorecard_sha: str
    methodology: str
    composite: Optional[float]
    composite_grade: str
    pillar_scores: Dict[str, Optional[float]]
    pillar_status: Dict[str, str]
    pages_inspected: int
    urls_discovered: int
    coverage_pct: Optional[float]
    findings: List[BookFinding]
    observations: List[str]
    checks: List[Check]
    capabilities: List[Capability]
    pages: List[PageRow]
    strengths: List[str]
    holding_back: List[str]
    opportunity: str
    ignore: str
    executive_summary: str
    perspectives: Dict[str, str]
    roadmap: Dict[str, List[Dict[str, Any]]]
    top_actions: List[Dict[str, Any]]
    evidence_ledger: List[Dict[str, Any]]
    disclosures: List[str]
    narrative_is_ai: bool
    book_narratives: Dict[str, str] = field(default_factory=dict)
    root_cause_graph: Optional[Dict[str, Any]] = None
    priority_plan: Optional[Dict[str, Any]] = None
    book_narrative_is_ai: Dict[str, bool] = field(default_factory=dict)
    enterprise_extras: Dict[str, Any] = field(default_factory=dict)
    raw: Dict[str, Any] = field(default_factory=dict)
    business_context: List[BookFinding] = field(default_factory=list)
    register: Any = None  # IssueRegister (app.reports.books.issue_register)
    # Publication reconciliation: findings withheld or narratives rejected because they
    # contradicted canonical data. Printed in Appendix J so nothing is dropped silently.
    reconciliation_notes: List[str] = field(default_factory=list)
    withheld_findings: List[BookFinding] = field(default_factory=list)

    def pillar_findings(self, pillar: Optional[str]) -> List[BookFinding]:
        if not pillar:
            return self.findings
        return [f for f in self.findings if f.pillar == pillar or pillar in f.pillars]

    def pillar_checks(self, pillar: Optional[str]) -> List[Check]:
        return [c for c in self.checks if not pillar or c.pillar == pillar]

    def pillar_caps(self, pillar: Optional[str]) -> List[Capability]:
        return [c for c in self.capabilities if not pillar or c.pillar == pillar]


# --------------------------------------------------------------------------- #
# Pillar routing
# --------------------------------------------------------------------------- #


from app.domain.canonical.ownership import classify_pillars  # noqa: E402  (re-exported)


def route_owner(raw_owner: str, pillar: str, category: str, title: str) -> str:
    t = title.lower()
    owner = clean(raw_owner)
    if owner and owner.lower() not in ("engineering", "unassigned", ""):
        return owner
    if "wcag" in t or "accessib" in t:
        return "Engineering / Design"
    cat = category.upper()
    if cat in ("TECHNICAL_SEO",):
        return "Engineering"
    if cat == "SCHEMA":
        return "Engineering / SEO"
    if cat in ("CONTENT", "ON_PAGE_SEO", "COMPETITIVE", "GEO", "AI_SEARCH"):
        if "image" in t or "alt" in t:
            return "Engineering / Content"
        if "claim" in t or "pricing" in t or "business model" in t:
            return "Marketing / Content"
        return "Content / SEO"
    if cat == "UX_CONVERSION":
        return "Product / Design"
    if cat == "TRUST_AUTHORITY":
        return "Marketing / Content"
    if cat == "EXTERNAL_AUTHORITY":
        return "Content / SEO"
    return owner or "Engineering"


# --------------------------------------------------------------------------- #
# Patch sanity
# --------------------------------------------------------------------------- #

_BAD_PATCH = [
    re.compile(r"=\s*\"\s*<\w"),  # attribute value containing a tag
    re.compile(r"their industry", re.I),
    re.compile(r"\{\{|\}\}"),
    re.compile(r"lorem ipsum", re.I),
    re.compile(r"example\.com", re.I),
    re.compile(r"Digital Solutions & Infrastructure", re.I),
    re.compile(r"\.\.\.'?>"),  # truncated attribute
    re.compile(r"\[(?:INSERT|TODO|PLACEHOLDER)", re.I),
]


def sanitize_patch(p: Any) -> Optional[Patch]:
    before = str(g(p, "before_snippet", "") or "").strip()
    after = str(g(p, "after_snippet", "") or "").strip()
    title = clean(g(p, "title", ""))
    target = clean(g(p, "target_file", "") or g(p, "target_url", ""))
    explanation = clean(g(p, "explanation", ""))
    if not after:
        return None
    if g(p, "is_blocked", False):
        return Patch(title, target, "", "", explanation, withheld_reason=clean(g(p, "blocked_reason", "")) or "Patch blocked pending approval.")
    for rx in _BAD_PATCH:
        if rx.search(after) or rx.search(before):
            return Patch(title, target, "", "", explanation,
                         withheld_reason="Auto-generated patch failed quality checks (malformed or placeholder content) and is withheld. Apply the fix described above manually.")
    return Patch(title, target, before[:900], after[:1200], explanation)


# --------------------------------------------------------------------------- #
# Screenshots
# --------------------------------------------------------------------------- #

_SHOT_CACHE: Dict[str, str] = {}
_SHOT_CACHE_MAX = 100  # each entry is an inlined image of roughly 100 KB


def screenshot_data_uri(path: str, max_w: int = 900) -> str:
    if not path:
        return ""
    cached = _SHOT_CACHE.get(path)
    if cached is not None:
        return cached
    p = Path(path)
    if not p.is_file():
        return ""
    try:
        from PIL import Image

        with Image.open(p) as im:
            if im.height < 160 or im.width / max(1, im.height) > 6:
                _SHOT_CACHE[path] = ""
                return ""  # a thin strip proves nothing visually
            im = im.convert("RGB")
            if im.width > max_w:
                h = int(im.height * max_w / im.width)
                im = im.resize((max_w, h))
            if im.height > 1100:
                im = im.crop((0, 0, im.width, 1100))
            buf = io.BytesIO()
            im.save(buf, format="JPEG", quality=72, optimize=True)
        uri = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()
    except Exception:
        uri = ""
    if len(_SHOT_CACHE) >= _SHOT_CACHE_MAX:
        _SHOT_CACHE.pop(next(iter(_SHOT_CACHE), ""), None)
    _SHOT_CACHE[path] = uri
    return uri


def _impact_fallback(title: str) -> str:
    """Never invent generic or templated impact prose when a finding carries none."""
    return ""


_STOP = set(
    "the a an and or of to in on for with is are be by at as this that from page pages site "
    "high low quality product products buy more now explore your our all not has have element elements "
    "detected level lack lacks missing multiple across crawled audited sample sampled non text content "
    "critical initial without each every name names describe describes".split()
)


_URLISH = re.compile(r"(https?://\S+|/[\w\-./?=&%]+)")


def _tokens(s: str) -> set:
    s = _URLISH.sub(" ", s or "")
    return {w for w in _norm(s).split() if len(w) > 2 and w not in _STOP and not w.isdigit()}


def _relevant_evidence(items: List[EvidenceItem], topic: str, brand_tokens: set, limit: int = 25) -> List[EvidenceItem]:
    """Keep only evidence that shares non-brand vocabulary with the finding.

    Returns an empty list rather than unrelated records; the evidence IDs are
    still listed on the finding so the audit trail stays complete.
    """
    tt = _tokens(topic) - brand_tokens
    scored = []
    for i, e in enumerate(items):
        vocab = _tokens(e.tags) if e.tags else _tokens(e.text + " " + e.selector)
        overlap = len(tt & (vocab - brand_tokens))
        if overlap:
            scored.append((overlap, i, e))
    # Prefer stronger matches; among equals, put failing measurements before passing ones.
    scored.sort(key=lambda x: (-x[0], 0 if "NOT " in x[2].text or "truncates" in x[2].text else 1, x[1]))
    return [e for _, _, e in scored[:limit]]


def _scope_sentence(paths: List[str], count: int, sample: int) -> str:
    if not paths and not count:
        return ""
    n = count or len(paths)
    shown = ", ".join(paths[:3]) + (f" and {len(paths) - 3} more" if len(paths) > 3 else "")
    base = f"Seen on {n} of {sample} sampled URL{'s' if sample != 1 else ''}" if sample else f"Seen on {n} URL{'s' if n != 1 else ''}"
    return f"{base}: {shown}." if shown else base + "."


# --------------------------------------------------------------------------- #
# Builders
# --------------------------------------------------------------------------- #

_GENERIC_REMEDY = re.compile(r"VIP Demo|Strategy Report|No credit card|Cancel anytime|free trial", re.I)
_PLACEHOLDER_NARRATIVE = re.compile(
    r"Deterministic fallback|requires completed crawler data|requires a live model|Model offline|Evaluation requires",
    re.I,
)


def _ledger_lookup(ledger: Dict[str, Any], eid: str) -> Optional[Dict[str, Any]]:
    if not eid:
        return None
    for k in (eid, eid.upper(), eid.lower()):
        if k in ledger:
            v = ledger[k]
            return v if isinstance(v, dict) else (v.model_dump() if hasattr(v, "model_dump") else None)
    return None


_SOURCE_LABELS = {
    "layer1_html": "HTML source", "layer1_dom": "Rendered DOM", "html": "HTML source", "dom": "Rendered DOM",
    "performance_analyzer": "Performance probe", "crux": "Chrome UX Report", "performance": "Performance probe",
}


def _source_label(v: Any) -> str:
    k = str(v or "").lower()
    return _SOURCE_LABELS.get(k, human(v))


def _evidence_for(f: Any, ledger: Dict[str, Any], domain: str) -> Tuple[List[EvidenceItem], List[str], str, str, Dict[str, Any]]:
    ids: List[str] = []
    for src in (g(f, "evidence_refs", []), g(f, "evidence_ids", [])):
        for e in src or []:
            if isinstance(e, str) and e not in ids:
                ids.append(e)
    for obs in g(f, "detailed_observations", []) or []:
        for e in g(obs, "evidence_refs", []) or []:
            if isinstance(e, str) and e not in ids:
                ids.append(e)

    items: List[EvidenceItem] = []
    seen: set = set()

    def add(eid: str, url: Any, selector: Any, text: Any, source: str) -> None:
        if isinstance(text, str) and text.strip().startswith("['"):
            parts = re.findall(r"'([^']*)'", text)
            text = " · ".join(x for x in parts if x.strip() and x.strip() != "0") or text
        elif isinstance(text, (list, tuple)):
            text = " · ".join(str(x) for x in text if str(x).strip())
        t = clean(text, 260)
        path = url_path(url, domain)
        if not t:
            return
        key = (path, _norm(t)[:120])
        if key in seen:
            return
        seen.add(key)
        items.append(EvidenceItem(eid, path, clean(selector, 60), t, source))

    for eid in ids:
        rec = _ledger_lookup(ledger, eid)
        if not rec:
            continue
        if (rec.get("metadata") or {}).get("evidence_kind") == "inspection_scope":
            # A scope binding records where a deterministic check looked, not an observation.
            add(eid, rec.get("url"), rec.get("selector"),
                f"Deterministic check of {rec.get('selector') or 'the site'} across the inspected pages",
                "Inspection scope")
            continue
        add(eid, rec.get("url"), rec.get("selector"), rec.get("text") or rec.get("value"), _source_label(rec.get("analyzer") or rec.get("source_type")))

    shot_path, shot_note = "", ""
    shot_meta: Dict[str, Any] = {}
    evs = list(g(f, "evidence", []) or [])
    # Prefer element-anchored captures (section crop with bbox) over whole-viewport fallbacks.
    evs.sort(key=lambda ev: 0 if g(ev, "bbox") and str(g(ev, "visual_anchor_confidence", "")) not in ("", "low") else 1)
    non_visual = {"title", "meta", "link", "script", "head", "style"}
    for ev in evs:
        snip = g(ev, "snippet") or g(ev, "excerpt") or g(ev, "observed_value") or g(ev, "value")
        add("", g(ev, "url"), g(ev, "selector") or g(ev, "element"), snip, human(g(ev, "evidence_subtype") or "DOM"))
        sel = str(g(ev, "selector") or g(ev, "element") or "").lower().split("[")[0]
        if not shot_path and g(ev, "visual_snapshot_path") and sel not in non_visual:
            shot_path = str(g(ev, "visual_snapshot_path"))
            conf = str(g(ev, "visual_anchor_confidence", "") or "")
            shot_meta = {"url": str(g(ev, "visual_snapshot_url", "") or ""), "full": str(g(ev, "full_page_screenshot_url", "") or ""),
                         "bbox": g(ev, "bbox"), "anchored": conf not in ("low", "")}
            if conf in ("low", ""):
                shot_note = f"Viewport capture of {url_path(g(ev, 'url'))} at audit time (page context; not anchored to the exact element)"
            else:
                shot_note = (f"Section of {url_path(g(ev, 'url'))} around the matched <{g(ev, 'selector') or g(ev, 'element') or 'element'}> "
                             f"({human(g(ev, 'section_role') or 'page')} section, auto-anchored with {conf} confidence; captured at audit time)")
    for s in g(f, "surfaces_affected", []) or []:
        add("", g(s, "url"), g(s, "selector") or g(s, "surface"), g(s, "details"), "Surface")
    return items, ids, shot_path, shot_note, shot_meta


def _structured_pool(report: Any, domain: str) -> List[EvidenceItem]:
    """Evidence rows taken from the structured audit rollups (measured values)."""
    pool: List[EvidenceItem] = []
    hr = g(report, "host_and_redirects") or {}
    for name, v in (g(hr, "host_variants", {}) or {}).items():
        hops = g(v, "hops", []) or []
        chain = " → ".join(f"{g(h, 'status')} {g(h, 'url')}" for h in hops)
        ok = "single-hop" if g(v, "proper_canonical_redirect") else "NOT consolidated in one hop"
        pool.append(EvidenceItem("", "site", "", f"{g(v, 'origin_url')}: {g(v, 'hop_count', 0)} hop(s), {ok}. Chain: {chain}", "Redirect probe",
                                 tags="redirect host protocol hop consolidation canonical variant"))
    serp = g(report, "serp_appearance") or {}
    for sn in g(serp, "snippets", []) or []:
        path = url_path(g(sn, "url"))
        if g(sn, "desktop_title_truncated"):
            pool.append(EvidenceItem("", path, "title", f"Desktop title is {g(sn, 'desktop_title_pixel_width')}px wide (limit ≈580px) and truncates: “{clean(g(sn, 'desktop_title'), 90)}”",
                                     "SERP preview", tags="serp title pixel width truncated google desktop"))
        if g(sn, "meta_description_truncated"):
            pool.append(EvidenceItem("", path, "meta description", f"Meta description is {g(sn, 'meta_description_pixel_width')}px wide and truncates: “{clean(g(sn, 'meta_description'), 110)}”",
                                     "SERP preview", tags="serp meta description truncated claim"))
    hh = g(report, "heading_hierarchy") or {}
    for key in ("multiple_h1", "duplicate_h1", "skipped_levels", "heading_skips", "missing_h1"):
        for it in g(hh, key, []) or []:
            pool.append(EvidenceItem("", url_path(g(it, "url")), "h1", clean(g(it, "detail"), 200) + (f" Headings: {', '.join(map(str, (g(it, 'headings', []) or [])[:3]))}" if g(it, "headings") else ""),
                                     "Heading audit", tags="heading h1 outline hierarchy duplicate multiple reuse generic"))
    w = g(report, "wcag_audit") or {}
    for v in g(w, "violations", []) or []:
        pool.append(EvidenceItem("", url_path(g(v, "url")), clean(g(v, "selector"), 50),
                                 f"WCAG {clean(g(v, 'wcag_criterion'))} (level {g(v, 'level', '')}): {clean(g(v, 'description'), 200)}",
                                 "Accessibility scan",
                                 tags=f"wcag accessibility {g(v, 'category', '')} {g(v, 'principle', '')} {g(v, 'wcag_criterion', '')}"))
    fa = g(report, "form_audit") or {}
    for fm in g(fa, "forms", []) or []:
        n = int(g(fm, "input_count", 0) or 0)
        if n < 8:
            continue
        types = g(fm, "input_types", []) or []
        top = ", ".join(f"{t}×{types.count(t)}" for t in dict.fromkeys(types))[:120]
        pool.append(EvidenceItem("", url_path(g(fm, "page_url")), f"form#{g(fm, 'form_id', '')}",
                                 f"Form “{g(fm, 'form_id', 'unnamed')}” has {n} inputs ({top}); submit label “{g(fm, 'submit_button_text', '')}”",
                                 "Form audit", tags="form fields inputs friction"))
    ma = g(report, "media_assets") or {}
    if g(ma, "summary"):
        pool.append(EvidenceItem("", "site", "img", clean(g(ma, "summary"), 260), "Image audit", tags="image alt alternative text dimensions accessibility"))
    sx = g(g(report, "geo_readiness"), "schema_crosscheck") or {}
    if g(sx, "detected_schemas") or g(sx, "missing_recommended_schemas"):
        # Absence alone is not evidence that a type is needed, so the 'missing' list is not printed.
        pool.append(EvidenceItem("", "site", "JSON-LD", f"Detected schema types: {', '.join(g(sx, 'detected_schemas', []) or []) or 'none'}.",
                                 "Schema cross-check", tags="schema faq faqpage structured data json-ld question breadcrumb"))
    return pool


_A11Y_TOPIC = re.compile(r"wcag|accessib|contrast|keyboard|focus|screen reader|aria|label|bypass|skip link|alt text|alternative text", re.I)


def _pool_item_fits(e: EvidenceItem, bf: BookFinding) -> bool:
    """G-07: shared rollup evidence must respect pillar ownership.

    WCAG scan rows share vocabulary ("heading", "label") with SEO/GEO findings, which
    used to attach accessibility violations to e.g. a GEO question-heading finding and
    make the GEO book look like it owned a WCAG defect. Accessibility evidence attaches
    only to CRO-owned findings or findings that are explicitly about accessibility.
    """
    if e.source == "Accessibility scan":
        return bf.pillar == "CRO" or bool(_A11Y_TOPIC.search(bf.title))
    if e.source == "Form audit":
        return bf.pillar == "CRO" or "form" in bf.title.lower()
    # Site-wide probes only belong to findings about that topic (a redirect probe is not
    # evidence for a cannibalisation or sitemap finding).
    if e.source == "Redirect probe":
        return bool(_REDIRECT_TOPIC.search(bf.title))
    if e.source == "Schema cross-check":
        return bool(_SCHEMA_TOPIC.search(bf.title))
    return True


_REDIRECT_TOPIC = re.compile(r"redirect|host|protocol|\bwww\b|http\b|https\b|consolidat|hop", re.I)
_SCHEMA_TOPIC = re.compile(r"schema|structured data|json-?ld|rich (result|snippet)|knowledge graph|entity", re.I)
_COPY_TITLE = re.compile(r"^(https?://\S+?)\s+copy\s+[—–-]\s+([\w /-]+?):\s*(.+)$", re.I)
_SUGGESTED = re.compile(r"\s*Suggested (H1|Title|Meta Description|CTA):\s*(.+)$", re.I)
_REPLACE_COPY = re.compile(r"^Replace (\w[\w /-]*) copy\.\s*", re.I)


def clean_copy_title(title: str, domain: str = "") -> str:
    """'https://site/path copy — h1: H1 reads X' -> '/path · H1: H1 reads X'."""
    m = _COPY_TITLE.match(title or "")
    if not m:
        return title
    area = m.group(2).strip()
    area = {"h1": "H1", "meta": "Meta description", "title": "Title", "hero": "Hero", "cta": "CTA"}.get(area.lower(), area.capitalize())
    issue = m.group(3).strip()
    return f"{url_path(m.group(1), domain)} · {area}: {issue}"


def format_connector_note(v: Any) -> str:
    """Connector verdict dict -> one readable sentence (never a Python dict in the book)."""
    if isinstance(v, str):
        try:
            import ast
            v = ast.literal_eval(v) if v.strip().startswith("{") else v
        except Exception:  # noqa: BLE001
            return clean(v, 220)
    if not isinstance(v, dict):
        return clean(v, 220)
    verdict = str(v.get("resolves_issue") or "").replace("_", " ").strip().upper()
    conn = clean(v.get("needs_connector"))
    why = clean(v.get("why"), 200)
    label = {"YES": "The fix can be confirmed by re-crawl", "PARTIAL": "Re-crawl confirms the change only",
             "CANNOT CONFIRM": "The outcome cannot be confirmed from crawl data"}.get(verdict, "")
    parts = [x for x in (label, f"full outcome needs {conn}" if conn and conn.lower() != "none" else "") if x]
    head = "; ".join(parts)
    return (f"Verification scope: {head}. {why}" if head else why).strip()


def _drop_echo_suggestion(action: str, current_values: List[str], brand_tokens: set) -> Tuple[str, str]:
    """Remove 'Suggested H1: X' when X is the current copy or only adds generic/brand words.

    Returns (action, withheld_suggestion)."""
    m = _SUGGESTED.search(action or "")
    if not m:
        return action, ""
    from app.orchestration.seo_intelligence import copy_rejection
    sugg = m.group(2).strip()
    if any(copy_rejection(sugg, cur, brand_tokens) for cur in current_values if cur):
        return action[:m.start()].strip(), sugg
    return action, ""


_AREA_SELECTORS = {
    "h1": ("h1",), "hero": ("h1",), "title": ("title",),
    "meta description": ('meta[name="description"]', "meta"), "meta": ('meta[name="description"]', "meta"),
}


def _finding_area(title: str) -> str:
    m = re.search(r"·\s*(H1|Title|Meta description|Hero|CTA):", title or "")
    return m.group(1).lower() if m else ""


def _finding_from(f: Any, ctx: Dict[str, Any]) -> Optional[BookFinding]:
    ledger = ctx["ledger"]
    domain = ctx["domain"]
    severity = enum_val(g(f, "severity", "MEDIUM")).upper() or "MEDIUM"
    title = clean(g(f, "title") or g(f, "finding_title") or g(f, "description"), 160)
    if not title:
        return None
    title = clean_copy_title(title, domain)
    category = enum_val(g(f, "category", ""))
    primary, extra = classify_pillars(category, title)
    fid = str(g(f, "finding_id", "") or "")

    bf = BookFinding(source_id=fid, pillar=primary, pillars=extra, title=title, severity=severity)
    bf.triage = "broken" if severity in ("CRITICAL", "HIGH") else "risk"

    urls = [u for u in (g(f, "affected_urls", []) or []) if u]
    bf.affected_paths = [url_path(u, domain) for u in urls]
    bf.affected_count = int(g(f, "affected_url_count", 0) or len(urls) or 0)
    bf.sample_size = int(g(f, "scope_sample_size", 0) or g(f, "sample_size", 0) or ctx["pages_inspected"] or 0)

    # Plan metadata from top actions & roadmap
    plan = ctx["plan"].get(fid, {})
    bf.priority = plan.get("priority") or {"CRITICAL": "P0", "HIGH": "P1", "MEDIUM": "P2", "LOW": "P3"}.get(severity, "P3")
    eff = str(plan.get("effort") or "").lower()
    bf.effort = {"low": "S", "small": "S", "medium": "M", "high": "L", "large": "L"}.get(eff, "")
    bf.hours = str(plan.get("hours") or "")
    bf.window = plan.get("window", "")
    bf.owner = route_owner(plan.get("owner") or g(f, "responsible_role") or g(f, "owner", ""), primary, category, title)

    used: List[str] = [title]
    sa = g(f, "structured_analysis") or {}
    if not isinstance(sa, dict) or not sa.get("version"):
        sa = {}
    # 1. Problem: what was observed. A text is kept unless it only restates the title.
    bf.problem = ""
    for c in [sa.get("observation"), sa.get("problem"), g(f, "description"), g(f, "concise_summary"),
              g(f, "detailed_diagnosis"), g(f, "diagnosis"), g(f, "observed_result")]:
        t = clean(c, 420)
        if not t or len(t) < 8 or _COPY_TITLE.match(t):
            continue
        if any(similar(t, u) for u in used) and len(t) <= int(len(title) * 1.3):
            continue
        if any(_norm(t) == _norm(u) for u in used):
            continue
        used.append(t)
        bf.problem = t
        break
    scope = _scope_sentence(bf.affected_paths, bf.affected_count, bf.sample_size)

    # 2. Impact (v2 analysis keeps business context and potential impact apart)
    sa_imp = sa.get("impact") or {}
    sa_impact = " ".join(x for x in (
        clean(sa.get("business_context"), 300),
        f"Observed: {clean(sa_imp.get('observed'), 220)}" if sa_imp.get("observed") else "",
        f"Measured: {clean(sa_imp.get('measured'), 220)}" if sa_imp.get("measured") else "",
        f"Potential (not measured): {clean(sa_imp.get('potential'), 220)}" if sa_imp.get("potential") else "",
    ) if x)
    bf.impact = pick_distinct(
        [sa_impact, g(f, "why_it_matters"), g(f, "business_impact"), g(f, "user_experience_impact"),
         g(f, "business_context"), g(f, "plain_english_summary"), g(f, "risk_of_inaction")],
        used, 640,
    )
    ci = g(f, "calibrated_impact")
    for o in g(ci, "affected_outcomes", []) or []:
        name = human(g(o, "outcome", "")).lower()
        lvl = human(g(o, "level", "")).lower()
        if name and name != "—":
            bf.impact_outcomes.append(f"{name} ({lvl})" if lvl and lvl != "—" else name)
    if not bf.impact:
        bf.impact = _impact_fallback(title)
    bf.who_affected = clean(g(f, "who_affected"), 140)

    # 3. Proof
    bf.expected = pick_distinct(
        [g(f, "expected_condition"), g(f, "expected_or_reference_behavior")], used, 260
    )
    bf.evidence, bf.evidence_ids, shot_path, shot_note, shot_meta = _evidence_for(f, ledger, domain)
    if shot_path:
        bf.screenshot_note = shot_note
        bf.screenshot_url = shot_meta.get("url", "")
        bf.full_page_url = shot_meta.get("full", "")
        bf.screenshot_bbox = shot_meta.get("bbox") if isinstance(shot_meta.get("bbox"), dict) else None
        bf.screenshot_anchored = bool(shot_meta.get("anchored"))
    scope_paths = set(bf.affected_paths) | {"site"}
    bf.evidence += [e for e in ctx["pool"] if e.path in scope_paths and _pool_item_fits(e, bf)]
    bf.evidence = _relevant_evidence(
        bf.evidence, title + " " + clean(g(f, "description")) + " " + clean(g(f, "recommended_action")), ctx["brand_tokens"]
    )
    if shot_path and ctx.get("embed_screens", True):
        bf.screenshot = screenshot_data_uri(shot_path)
        bf.screenshot_note = shot_note

    if not bf.problem:
        sel = _AREA_SELECTORS.get(_finding_area(title), ("h1", "title", 'meta[name="description"]', "meta", "h2"))
        own = [e for e in bf.evidence if e.path in set(bf.affected_paths) and e.text and e.selector.lower() in sel]
        if own:
            e = own[0]
            bf.problem = f"On {e.path}, the {e.selector} reads “{clean(e.text, 200)}”."
    bf.problem = " ".join(x for x in (bf.problem, scope) if x) or title

    # 4. Intelligence
    rc_id = str(g(f, "root_cause_id", "") or "")
    rc_text = ""
    if rc_id and rc_id in ctx["root_causes"]:
        rc_text = ctx["root_causes"][rc_id]
    rc_src = str(g(f, "root_cause", "") or "").strip()
    rc_raw = "" if re.fullmatch(r"RC_[A-Z0-9_]+", rc_src) else clean(rc_src)
    sa_why = " ".join(x for x in (clean(sa.get("diagnosis"), 360),
                                  f"Root cause: {clean(sa.get('root_cause'), 240)}" if sa.get("root_cause") else "") if x)
    bf.root_cause = pick_distinct(
        [sa_why, rc_text, rc_raw, g(f, "technical_explanation"), g(f, "reasoning"), g(f, "causal_mechanism")], used, 600
    )
    rel_seen: List[str] = []
    for lc in g(f, "linked_consequences", []) or []:
        t = clean_copy_title(clean(g(lc, "title"), 160), domain)[:110]
        if t and not any(similar(t, x) for x in rel_seen + [title]):
            rel_seen.append(t)
    for so in g(f, "sub_observations", []) or []:
        t = clean_copy_title(clean(so, 160), domain)[:110]
        if t and not any(similar(t, x) for x in rel_seen + [title]):
            rel_seen.append(t)
    bf.related = rel_seen[:3]
    conf = g(f, "confidence")
    try:
        bf.confidence = float(conf) if conf is not None else None
    except (TypeError, ValueError):
        bf.confidence = None
    bf.confidence_label = re.sub(r"^\w+Confidence\.", "", clean(g(f, "confidence_display_label") or g(f, "confidence_label"))).replace("_", " ").title()
    basis = clean(g(f, "confidence_basis"), 220)
    basis = re.sub(r"^(CERTAIN|LIKELY|POSSIBLE|UNCERTAIN) because ", "", basis)
    bf.confidence_basis = basis[:1].upper() + basis[1:] if basis else ""

    # 5. Action
    withheld_note = ""
    sel = _AREA_SELECTORS.get(_finding_area(title), ("h1", "title", 'meta[name="description"]', "meta"))
    currents = [e.text for e in bf.evidence if e.selector.lower() in sel and e.path in set(bf.affected_paths)]

    def _rec(v: Any) -> str:
        # Detector shorthand ('Replace h1 copy. Suggested H1: X'): keep the suggestion only when it is new copy.
        nonlocal withheld_note
        t = clean(v)
        if not _REPLACE_COPY.match(t):
            return t
        t, withheld = _drop_echo_suggestion(t, currents, ctx["brand_tokens"])
        if withheld and not withheld_note:
            area = _finding_area(title) or "copy"
            withheld_note = (f"Rewrite the {area} so it states what this page offers and for whom. The automated suggestion "
                             f"(“{clean(withheld, 120)}”) only repeated the current text with generic or brand words and was withheld.")
        m = _SUGGESTED.search(t)
        if not m:
            return ""
        return f"Replace the {m.group(1).lower()} with: “{m.group(2).strip()}”."

    cands = [sa.get("recommendation")] + [_rec(g(f, k)) for k in ("recommendation", "recommended_solution", "recommended_action", "grounded_recommendation")]
    bf.action = pick_distinct([c for c in cands if c] + [withheld_note], used, 520)
    if bf.pillar == "CRO" or "CRO" in (bf.pillars or ()):
        # Safety net for stored text: no unmeasured revenue/lift claims, accessibility is not conversion loss.
        from app.orchestration.cro_intelligence import scrub_cro
        from app.orchestration.finding_ai import has_measured_evidence
        _measured = has_measured_evidence(f)
        for _attr in ("impact", "action", "root_cause"):
            _v = getattr(bf, _attr, "")
            if isinstance(_v, str) and _v:
                setattr(bf, _attr, scrub_cro(_v, analytics_measured=_measured, removed=[]))
    qg = g(f, "quality_gate")
    if isinstance(qg, dict) and qg.get("outcome"):
        bf.quality = qg
    cr = sa.get("copy_recommendation")
    if isinstance(cr, dict) and (cr.get("recommended") or cr.get("further_content_required") or cr.get("diagnosis")):
        bf.copy_rec = cr
    for step in g(f, "implementation_steps", []) or []:
        t = clean(step, 220)
        if t and not any(similar(t, u) for u in used + bf.steps):
            bf.steps.append(t)
    patch_src = ctx["patches"].get(fid)
    if patch_src is not None:
        bf.patch = sanitize_patch(patch_src)

    # 6. Verification
    ver_used: List[str] = list(used)
    for v in [g(f, "acceptance_criteria"), g(f, "validation_criteria")] + list(g(f, "verification_steps", []) or []) + [g(f, "verification_command")]:
        t = clean(v, 260)
        t = re.sub(r"^Deploy the fix and verify acceptance condition:\s*", "", t)
        if not t or len(t) < 8 or re.match(r"^(Resolve all \d+ underlying observations|Verify affected template markup or configuration satisfies)", t):
            continue
        if any(similar(t, u) for u in ver_used):
            continue
        ver_used.append(t)
        bf.verification.append(t)
    bf.verification = bf.verification[:2]
    bf.connector_note = format_connector_note(g(f, "connector_effect"))
    bf.limitations = clean(sa.get("limitations") or g(f, "limitations"), 400)
    crit = sa.get("critique") or {}
    fixc = sa.get("fix_check") or g(f, "fix_verification") or {}
    if crit.get("detection_verdict") and crit.get("detection_verdict") != "confirmed":
        alts = "; ".join(crit.get("alternative_explanations") or [])
        bf.review_note = (f"Independent review: detection {str(crit['detection_verdict']).replace('_', ' ')}. "
                          f"{clean(crit.get('detection_reasoning'), 260)}" + (f" Alternatives: {alts}." if alts else ""))
    elif isinstance(fixc, dict) and fixc.get("status") == "needs_manual_check" and fixc.get("notes"):
        bf.review_note = f"Fix needs manual check: {clean(fixc.get('notes'), 260)}"
    bf.agent_id = str(g(f, "agent_id", "") or "")
    note = clean(g(f, "verification_notes"), 420)
    m = re.match(r"^\[AI Review:\s*(\w+)\]\s*(.*)$", note)
    if m and m.group(2) and not any(similar(m.group(2), u) for u in used):
        bf.ai_review = f"{m.group(1).title()}: {m.group(2)}"
    return bf


_BUSINESS_NOTE = re.compile(
    r"^(declared target audience|buyer and user roles|stated customer problems|external company records|"
    r"geography is not declared|[\w .&'-]{2,60} is an? (b2c|b2b|d2c|dtc)\b)",
    re.I,
)


def is_business_note(bf: BookFinding) -> bool:
    """Business-profile statements (ICP, audience, roles, market) are context, not site defects."""
    return bf.agent_id.startswith("business.icp") or bool(_BUSINESS_NOTE.match(bf.title))


_ELEMENTS = (
    ("meta_description", re.compile(r"meta[ -]?descriptions?|\bdescriptions?\b", re.I)),
    ("og", re.compile(r"open ?graph|\bog:", re.I)),
    ("h1", re.compile(r"\bh1\b", re.I)),
    ("title", re.compile(r"\btitle(?: tag)?\b", re.I)),
)
_DUP_WORDS = re.compile(r"duplicat|identical|repeat|same (?:generic )?(?:meta )?description|reuse", re.I)
_QUOTED = re.compile(r"['‘’“”\"]([^'‘’“”\"]{3,80})['‘’“”\"]")


def defect_signature(bf: BookFinding) -> str:
    """Identity of the underlying defect, independent of how an agent phrased the title.

    RUN_43B3727E printed the homepage H1 'BEYOND IMAGINATION' twice (SEO-01 HIGH, SEO-11
    MEDIUM) and duplicate meta descriptions three times (SEO-06/09/15) because titles were
    worded differently. Same pillar + same element + same defect = one finding.
    """
    t = bf.title
    elem = next((name for name, rx in _ELEMENTS if rx.search(t)), "")
    if not elem:
        return ""
    if _DUP_WORDS.search(t):
        return f"{bf.pillar}|{elem}|duplicate"
    q = _QUOTED.search(t)
    if q:
        return f"{bf.pillar}|{elem}|value:{_norm(q.group(1))}"
    if len(bf.affected_paths) == 1 and elem in ("h1", "title"):
        return f"{bf.pillar}|{elem}|path:{bf.affected_paths[0]}"
    return ""


def _merge_duplicates(items: List[Tuple[BookFinding, str]]) -> List[BookFinding]:
    """Merge findings that describe the same defect (dedup key, title, or defect signature)."""
    out: List[BookFinding] = []
    index: Dict[str, BookFinding] = {}
    sig_index: Dict[str, BookFinding] = {}
    for bf, key in items:
        k = key or _norm(bf.title)
        hit = index.get(k)
        sig = defect_signature(bf)
        if hit is None and sig:
            hit = sig_index.get(sig)
        if hit is None:
            for existing in out:
                if similar(existing.title, bf.title):
                    hit = existing
                    break
        if hit is None:
            index[k] = bf
            if sig:
                sig_index[sig] = bf
            out.append(bf)
            continue
        hit.merged_count += 1
        if bf.source_id and bf.source_id not in hit.merged_ids and bf.source_id != hit.source_id:
            hit.merged_ids.append(bf.source_id)
        for p in bf.affected_paths:
            if p not in hit.affected_paths:
                hit.affected_paths.append(p)
        hit.affected_count = max(hit.affected_count, len(hit.affected_paths))
        for e in bf.evidence:
            if all(e.text != x.text for x in hit.evidence):
                hit.evidence.append(e)
        for e in bf.evidence_ids:
            if e not in hit.evidence_ids:
                hit.evidence_ids.append(e)
        if SEVERITY_RANK.get(bf.severity, 9) < SEVERITY_RANK.get(hit.severity, 9):
            hit.severity, hit.triage = bf.severity, bf.triage
    return out


def _plan_index(report: Any) -> Dict[str, Dict[str, Any]]:
    plan: Dict[str, Dict[str, Any]] = {}
    windows = {"roadmap_7_days": "Days 1–7", "roadmap_30_days": "Days 8–30", "roadmap_90_days": "Days 31–90"}
    for attr, label in windows.items():
        for item in g(report, attr, []) or []:
            fid = g(item, "related_finding_id")
            if not fid:
                continue
            entry = plan.setdefault(fid, {})
            entry.setdefault("window", label)
            badge = str(g(item, "priority_badge", "") or "")
            m = re.match(r"(P\d)", badge)
            if m:
                entry.setdefault("priority", m.group(1))
            entry.setdefault("effort", g(item, "effort"))
            entry.setdefault("owner", g(item, "owner_role"))
            entry.setdefault("hours", g(item, "estimated_hours"))
    top = g(report, "top_10_actions")
    for a in g(top, "actions", []) or []:
        fid = g(a, "related_finding_id")
        if not fid:
            continue
        entry = plan.setdefault(fid, {})
        if g(a, "priority"):
            entry["priority"] = g(a, "priority")
        if g(a, "effort"):
            entry["effort"] = g(a, "effort")
        if g(a, "estimated_engineer_hours"):
            entry["hours"] = f"{g(a, 'estimated_engineer_hours')} h"
        entry["rank"] = g(a, "rank")
    return plan


def _checks(report: Any) -> List[Check]:
    cat_pillar = {
        "TECHNICAL_SEO": "SEO", "ON_PAGE_SEO": "SEO", "CONTENT": "SEO", "SCHEMA": "SEO",
        "GEO": "GEO", "AI_SEARCH": "AEO", "UX_CONVERSION": "CRO", "TRUST_AUTHORITY": "CRO",
        "EXTERNAL_AUTHORITY": "GEO", "COMPETITIVE": "GEO",
    }
    status_map = {"PASS": "pass", "DEFICIT": "broken", "FAIL": "broken", "PARTIAL": "risk", "WARNING": "risk"}
    out: List[Check] = []
    cats = g(g(report, "scores"), "category_scores", {}) or {}
    for cat, v in cats.items():
        pillar = cat_pillar.get(str(cat), "SEO")
        for c in g(v, "check_results", []) or []:
            st = status_map.get(str(g(c, "status", "")).upper(), "unchecked")
            details = [clean(g(e, "detail"), 140) for e in (g(c, "evidence", []) or []) if g(e, "detail")]
            observed = "; ".join(dict.fromkeys(d for d in details if d))[:220]
            sample = ""
            if g(c, "sample_size"):
                sample = f"{g(c, 'passed', 0)}/{g(c, 'sample_size')} pass"
            out.append(Check(pillar, human(cat), clean(g(c, "name")), st, observed, sample))
    return out


def _capabilities(report: Any) -> List[Capability]:
    card = g(report, "canonical_scorecard") or {}
    out: List[Capability] = []
    for pname, p in (g(card, "pillars", {}) or {}).items():
        for c in g(p, "capabilities", []) or []:
            cid = str(g(c, "capability_id", ""))
            out.append(Capability(
                pillar=str(pname),
                cid=cid,
                label=CAPABILITY_LABELS.get(cid, human(cid)),
                status=str(g(c, "status", "")),
                score=g(c, "measured_score"),
                note=clean(g(c, "note"), 160),
                unlock=CAPABILITY_UNLOCK.get(cid, ""),
                source=str(g(c, "data_source", "") or "crawler"),
                affected_urls=int(g(c, "affected_urls", 0) or 0),
                formula=clean(g(c, "formula"), 160),
            ))
    return out


def _pages(report: Any, findings: List[BookFinding], domain: str) -> List[PageRow]:
    rows: List[PageRow] = []
    assessments = g(report, "page_level_assessments", []) or []
    by_url = {}
    for pr in g(report, "page_reports", []) or []:
        by_url[str(g(pr, "url", "")).rstrip("/")] = pr
    for a in assessments:
        url = str(g(a, "url", ""))
        path = url_path(url, domain)
        fids = [f.display_id for f in findings if path in f.affected_paths]
        tlen = g(a, "title_length")
        mlen = g(a, "meta_description_length")
        rows.append(PageRow(
            url=url, path=path, page_type=human(g(a, "page_type", "")),
            http=str(g(a, "http_status", "—")),
            ttfb=f"{float(g(a, 'ttfb_ms')):.0f} ms" if g(a, "ttfb_ms") is not None else "—",
            indexable="Yes" if g(a, "indexable") else "No",
            canonical="Self" if g(a, "canonical_match") else ("Mismatch" if g(a, "canonical_declared") else "Missing"),
            title=clean(g(a, "title"), 90), title_len=str(tlen) if tlen is not None else "—",
            title_truncated=bool(g(a, "title_truncated")),
            meta=clean(g(a, "meta_description"), 110), meta_len=str(mlen) if mlen is not None else "—",
            h1=clean(g(a, "h1"), 70), h1_count=str(g(a, "h1_count", "—")),
            words=f"{int(g(a, 'word_count')):,}" if g(a, "word_count") is not None else "—",
            schema=", ".join(g(a, "schema_types", []) or []) or "None",
            depth=str(g(a, "click_depth", "—")),
            inlinks=str(g(a, "internal_inlinks_count", "—")),
            findings=fids,
        ))
    if not rows:
        for pr in g(report, "page_reports", []) or []:
            url = str(g(pr, "url", ""))
            path = url_path(url, domain)
            seo = g(pr, "seo") or {}
            rows.append(PageRow(
                url=url, path=path, page_type=human(g(pr, "page_type", "")), http="—", ttfb="—",
                indexable="—", canonical=human(g(seo, "canonical_status", "")),
                title=clean(g(pr, "title"), 90), title_len=str(g(seo, "title_length", "—")), title_truncated=False,
                meta="", meta_len=str(g(seo, "meta_length", "—")), h1="", h1_count=human(g(seo, "h1_status", "")),
                words="—", schema=human(g(seo, "schema_status", "")), depth="—", inlinks="—",
                findings=[f.display_id for f in findings if path in f.affected_paths],
            ))
    return rows


def _leaks(text: str) -> bool:
    from app.reports.books.reconcile import _LEAKAGE

    return bool(_LEAKAGE.search(text or ""))


def _narratives(report: Any, data: Dict[str, Any]) -> Tuple[str, Dict[str, str], bool, Dict[str, str], Dict[str, bool]]:
    dn = g(report, "document_narratives", {}) or {}
    mode = str(g(report, "narrative_mode", "") or "")
    doc_keys = {
        "COMPLETE": "executive_pdf",
        "SEO": "seo_pdf",
        "GEO": "geo_pdf",
        "AEO": "aeo_pdf",
        "CRO": "cro_pdf",
    }
    book_narratives: Dict[str, str] = {}
    book_narrative_is_ai: Dict[str, bool] = {}
    for book_key, doc_key in doc_keys.items():
        doc = g(dn, doc_key, {}) or {}
        doc_mode = str(g(doc, "narrative_mode", "") or mode)
        raw_sum = clean(g(doc, "executive_summary"))
        doc_is_ai = bool(raw_sum) and "fallback" not in doc_mode.lower() and not _PLACEHOLDER_NARRATIVE.search(raw_sum)
        if doc_is_ai:
            # G-02/G-03/G-11: AI prose must agree with the canonical register it is printed beside.
            from app.reports.books.reconcile import narrative_contradictions

            problems = narrative_contradictions(
                raw_sum, data["findings"], None if book_key == "COMPLETE" else book_key,
                int(data.get("pages_inspected") or 0), int(data.get("urls_discovered") or 0),
            )
            if problems:
                doc_is_ai = False
                data.setdefault("reconciliation_notes", []).append(
                    f"{book_key.title() if book_key != 'COMPLETE' else 'Complete'} book: AI executive summary replaced by the "
                    f"deterministic summary because it {'; '.join(problems[:3])}."
                )
        book_narrative_is_ai[book_key] = doc_is_ai
        book_narratives[book_key] = raw_sum if doc_is_ai else ""

    ex = g(dn, "executive_pdf", {}) or {}
    is_ai = book_narrative_is_ai.get("COMPLETE", False)
    findings: List[BookFinding] = data["findings"]
    if book_narratives.get("COMPLETE"):
        summary = book_narratives["COMPLETE"]
    else:
        crit_n = sum(1 for f in findings if str(getattr(f, "severity", "")).upper() == "CRITICAL")
        high_n = sum(1 for f in findings if str(getattr(f, "severity", "")).upper() == "HIGH")
        # G-01: the canonical key is "pages_inspected"; "pages_crawled" was never set,
        # so the deterministic summary always printed "0 page(s) inspected".
        pages_n = data.get("pages_inspected") or len(data.get("pages") or [])
        domain_label = data.get("domain") or "the audited site"
        top_titles = [getattr(f, "title", "") for f in findings[:3] if getattr(f, "title", "")]
        top_clause = f" Top priorities: {'; '.join(top_titles)}." if top_titles else ""
        summary = (
            f"Deterministic canonical audit summary for {domain_label}: "
            f"{pages_n} page(s) inspected across SEO, GEO, AEO, and CRO; "
            f"{len(findings)} validated finding(s) recorded ({crit_n} critical, {high_n} high).{top_clause}"
        )

    # Three perspectives
    tw = g(report, "three_way_comparison") or {}
    persp: Dict[str, str] = {}
    for key, attr in (("human", "human_visitor_perspective"), ("search", "search_engine_perspective"), ("ai", "ai_answer_engine_perspective")):
        txt = clean(g(tw, attr)) or clean(g(ex, attr))
        if txt and not _PLACEHOLDER_NARRATIVE.search(txt) and not _leaks(txt):
            persp[key] = txt
    r = report
    if "human" not in persp:
        bits = []
        vp = g(g(r, "cro_audit"), "value_prop") or {}
        if g(vp, "hero_headline"):
            bits.append(f"The homepage hero reads “{clean(g(vp, 'hero_headline'), 80)}”")
        vux = g(r, "visual_ux") or {}
        vps = g(vux, "viewports", {}) or {}
        no_cta = [k for k, v in vps.items() if "No Above-The-Fold Call To Action" in (g(v, "detected_defects", []) or [])]
        if no_cta:
            bits.append(f"no primary call to action is visible above the fold on {len(no_cta)} of {len(vps)} tested viewports")
        hs = g(r, "honest_scores") or {}
        if g(hs, "human_score") is not None:
            bits.append(f"five-second clarity scores {fmt_score(g(hs, 'human_score'))}/100")
        if bits:
            persp["human"] = "; ".join(bits).rstrip(".") + "."
    if "search" not in persp:
        bits = []
        idx = g(r, "indexation_intelligence") or {}
        if g(idx, "total_pages_evaluated"):
            bits.append(f"{g(idx, 'indexable_count', 0)} of {g(idx, 'total_pages_evaluated')} sampled URLs are indexable")
        can = g(r, "canonical_audit") or {}
        if g(can, "total_pages_evaluated"):
            bits.append(f"{g(can, 'self_canonical_count', 0)} self-canonical")
        serp = g(r, "serp_appearance") or {}
        if g(serp, "titles_truncated_count"):
            bits.append(f"{g(serp, 'titles_truncated_count')} titles truncate in desktop results")
        ttfb = next((f for f in findings if "ttfb" in f.title.lower()), None)
        if ttfb:
            bits.append(ttfb.title.rstrip("."))
        if bits:
            persp["search"] = "; ".join(bits) + "."
    if "ai" not in persp:
        bits = []
        geo = g(r, "geo_readiness") or {}
        ar = g(r, "agent_readiness") or {}
        sig = {g(s, "key"): g(s, "status") for s in (g(ar, "signals", []) or [])}
        if sig.get("ai_bot_robots") == "PRESENT":
            bits.append("AI crawlers are allowed in robots.txt")
        gai = g(r, "geo_aeo_intelligence") or {}
        gx = (gai.get("geo") if isinstance(gai, dict) else None) or {}
        claims = gx.get("claims") or []
        passages = gx.get("passages") or []
        names = gx.get("entity_names") or {}
        if names.get("verdict") == "inconsistent":
            bits.append(f"the business appears under {len(names.get('variants') or [])} different names")
        if claims:
            bits.append(f"{sum(1 for c in claims if c.get('status') == 'verified_on_site')} of {len(claims)} key claims are backed by proof on the site")
        if passages:
            bits.append(f"{sum(1 for p in passages if p.get('verdict') == 'citable')} of {len(passages)} reviewed passages are fit to cite accurately")
        live = (gai.get("live") if isinstance(gai, dict) else None) or {}
        if live.get("state") == "failed":
            bits.append("live AI retrieval was attempted but every engine request failed, so live visibility is unknown")
        elif live.get("state") == "measured":
            c = live.get("counts") or {}
            bits.append(f"live AI answers cited the site in {c.get('Cited', 0)} and mentioned it in {c.get('Mentioned', 0)} question-engine pairs")
        if bits:
            persp["ai"] = "; ".join(bits) + "."
    return summary, persp, is_ai, book_narratives, book_narrative_is_ai


_TITLE_SURFACES = {"title", "og:title", "twitter:title"}


def valid_contradictions(report: Any) -> List[Any]:
    """Drop stored name conflicts that compared the brand with an inner page's topic title
    (e.g. Organization.name 'ACME' vs title 'Cybersecurity'). A topic title is not an identity claim."""
    out = []
    for c in (g(report, "contradictions", []) or []):
        if str(g(c, "contradiction_type")) == "schema_identity_conflict" and str(g(c, "detected_type")) in _TITLE_SURFACES:
            ev = [e for e in (g(c, "evidence", []) or []) if str(g(e, "element")) in _TITLE_SURFACES]
            if ev and all((urlparse(str(g(e, "url") or "")).path or "/").rstrip("/") for e in ev):
                continue
        out.append(c)
    return out


_HEAVY_FIELDS = {"crawl_manifest", "telemetry", "url_registry", "dynamic_sandbox_evaluations", "agent_execution_trace", "observatory_records"}


def _as_view(report: Any) -> Any:
    """Plain-dict view of the report (Pydantic models dumped), skipping heavy raw fields."""
    if isinstance(report, dict):
        return {k: v for k, v in report.items() if k not in _HEAVY_FIELDS}
    if hasattr(report, "model_dump"):
        try:
            return report.model_dump(mode="python", exclude=_HEAVY_FIELDS)
        except Exception:
            pass
    return report


def build_book_data(report: Any, *, embed_screens: bool = True) -> BookData:
    from app.reports.snapshot_provenance import format_audit_execution_metadata

    snap = format_audit_execution_metadata(report)
    # Extract lightweight per-page records from crawl_manifest before _as_view strips it.
    _raw_manifest = g(report, "crawl_manifest")
    _manifest_pages = list(g(_raw_manifest, "pages", []) or []) if _raw_manifest is not None else []
    manifest_view = _manifest_view(_raw_manifest, _manifest_pages)
    report = _as_view(report)
    domain = str(g(report, "domain", "") or snap.domain)
    bp = g(report, "business_profile") or {}
    sb = g(report, "semantic_business") or {}
    card = g(report, "canonical_scorecard") or {}

    ledger_raw = g(report, "evidence_ledger", {}) or {}
    ledger = {k: (v.model_dump() if hasattr(v, "model_dump") else v) for k, v in ledger_raw.items()}

    root_causes: Dict[str, str] = {}
    for rc in g(report, "root_cause_links", []) or []:
        rid = str(g(rc, "root_cause_id", ""))
        txt = clean(g(rc, "canonical_observation"))
        if rid and txt:
            root_causes[rid] = txt

    patches: Dict[str, Any] = {}
    for p in (g(report, "remediation_patches", []) or []) + (g(report, "code_patches", []) or []):
        fid = g(p, "finding_id")
        if fid and fid not in patches:
            patches[fid] = p

    pages_inspected = int(snap.pages_inspected or 0)
    ctx = {
        "ledger": ledger, "domain": domain, "plan": _plan_index(report), "root_causes": root_causes,
        "patches": patches, "pages_inspected": pages_inspected, "embed_screens": embed_screens,
        "report": report, "pool": _structured_pool(report, domain),
        "brand_tokens": _tokens(" ".join([domain.split(".")[0], str(g(bp, "business_name", "") or ""),
                                           str(g(bp, "industry", "") or ""), snap.brand_name or ""])),
    }

    built: List[Tuple[BookFinding, str]] = []
    observations: List[str] = []
    for f in g(report, "findings", []) or []:
        if enum_val(g(f, "severity", "")).upper() == "INFO":
            t = clean(g(f, "description") or g(f, "title"), 260)
            if t:
                observations.append(t)
    # Phase 1: defects come from the canonical publishable set, the same set the narrators
    # count and cite. Rejected/contradicted/unmeasured records are disclosed, not printed.
    from app.domain.canonical import publishable_findings

    pub, excluded = publishable_findings(report, with_exclusions=True)
    early_notes: List[str] = [
        f"Not published: “{x.title}” ({x.reason})." for x in excluded if x.title
    ]
    for p in pub:
        bf = _finding_from(p.raw, ctx)
        if bf:
            bf.pillar, bf.pillars = p.owner, p.linked
            bf.evidence_state, bf.evidence_label, bf.scope = p.evidence_state.value, p.evidence_label, p.scope
            if bf.triage == "broken" and p.evidence_state.value == "INCONCLUSIVE":
                # §8.3: a high-severity claim without resolvable evidence is not shown as "broken".
                bf.triage = "risk"
                early_notes.append(
                    f"“{bf.title[:110]}” is {bf.severity.lower()} severity but its evidence does not resolve in the "
                    "evidence ledger; shown as unconfirmed (at risk), not broken."
                )
            if p.scope == "site":
                bf.problem = re.sub(r"\s*Seen on \d+ of \d+ sampled URLs?[^.]*\.", "", bf.problem).strip()
                bf.problem = (bf.problem + " Site-wide: applies to the whole domain, not to individual URLs.").strip()
            built.append((bf, str(g(p.raw, "deduplication_key", "") or "")))
    findings = _merge_duplicates(built)
    business_context = [f for f in findings if is_business_note(f)]
    findings = [f for f in findings if not is_business_note(f)]

    from app.reports.books.reconcile import reconcile_form_claims

    findings, withheld_findings, recon_notes = reconcile_form_claims(
        findings, report, g, lambda u: url_path(u, domain)
    )
    recon_notes = early_notes + recon_notes
    # Quality control: rejected findings leave the chapters but keep their IDs in the withheld register.
    kept = []
    for bf in findings:
        if (bf.quality or {}).get("outcome") == "REJECTED":
            withheld_findings.append(bf)
            recon_notes.append(f"{bf.display_id or bf.source_id} “{bf.title}” was rejected by quality control: "
                               f"{(bf.quality or {}).get('reason', '')}")
        else:
            kept.append(bf)
    findings = kept

    plan = ctx["plan"]
    findings.sort(key=lambda b: (
        0 if b.triage == "broken" else 1,
        b.priority,
        SEVERITY_RANK.get(b.severity, 9),
        -b.affected_count,
        plan.get(b.source_id, {}).get("rank") or 99,
    ))
    counters: Dict[str, int] = {}
    for bf in findings:
        counters[bf.pillar] = counters.get(bf.pillar, 0) + 1
        bf.display_id = f"{bf.pillar}-{counters[bf.pillar]:02d}"
    for i, bf in enumerate(business_context, 1):
        bf.display_id = f"CTX-{i:02d}"

    pillar_scores = {k: snap.section_scores.get(k.lower()) for k in PILLARS}
    pillar_status = {}
    for k in PILLARS:
        p = (g(card, "pillars", {}) or {}).get(k) or {}
        pillar_status[k] = str(g(p, "status", "") or ("MEASURED" if pillar_scores[k] is not None else "UNMEASURED"))

    cov = g(card, "crawl_coverage") or {}
    data: Dict[str, Any] = {
        "findings": findings, "pillar_scores": pillar_scores, "composite": snap.composite_score,
        "composite_grade": snap.composite_grade or grade_for(snap.composite_score),
        "pages_inspected": pages_inspected, "urls_discovered": int(snap.urls_discovered or 0),
        "brand": clean(g(bp, "business_name") or snap.brand_name or domain),
        "reconciliation_notes": recon_notes,
    }
    summary, persp, is_ai, book_narratives, book_narrative_is_ai = _narratives(report, data)

    strengths = [clean(s) for s in (g(report, "what_site_gets_right", []) or []) if clean(s)]
    if isinstance(g(report, "what_site_gets_right"), str):
        strengths = [clean(g(report, "what_site_gets_right"))]
    holding = [clean(s) for s in (g(report, "what_is_holding_it_back", []) or []) if clean(s)]
    if isinstance(g(report, "what_is_holding_it_back"), str):
        holding = [clean(g(report, "what_is_holding_it_back"))]

    opportunity = clean(g(report, "primary_strategic_opportunity"))
    if _PLACEHOLDER_NARRATIVE.search(opportunity) or opportunity.startswith("Act on the highest business-impact finding first"):
        opportunity = ""
    if not opportunity and findings:
        top_f = next((f for f in findings if f.severity in ("CRITICAL", "HIGH")), findings[0])
        opportunity = f"Resolve {top_f.display_id} ({top_f.title}) first to unlock the largest immediate {top_f.pillar} gain."
    ignore = clean(g(report, "consultant_advice_what_to_ignore"))
    if _PLACEHOLDER_NARRATIVE.search(ignore) or ignore.startswith("Focus sprints on resolving"):
        ignore = ""
    if not ignore:
        low_f = [f for f in findings if f.severity in ("LOW", "INFO")]
        if low_f:
            ignore = f"Defer {len(low_f)} low-severity cosmetic/informational item(s) (e.g., {low_f[0].title}) until P0/P1 blockers are verified."
        else:
            ignore = "Defer speculative micro-optimizations and minor cosmetic tweaks until critical crawl, AI-retrieval, and checkout blockers are resolved."

    roadmap = {}
    for attr, label in (("roadmap_7_days", "Days 1–7"), ("roadmap_30_days", "Days 8–30"), ("roadmap_90_days", "Days 31–90")):
        items = []
        for it in g(report, attr, []) or []:
            fid = g(it, "related_finding_id")
            disp = next((f.display_id for f in findings if f.source_id == fid), "")
            items.append({
                "title": clean(g(it, "title"), 140), "description": clean(g(it, "description"), 260),
                "owner": clean(g(it, "owner_role")), "hours": clean(g(it, "estimated_hours")),
                "effort": human(g(it, "effort")), "finding": disp, "priority": clean(g(it, "priority_badge")),
            })
        roadmap[label] = items

    top_actions = []
    for a in g(g(report, "top_10_actions"), "actions", []) or []:
        fid = g(a, "related_finding_id")
        bf = next((f for f in findings if f.source_id == fid), None)
        top_actions.append({
            "rank": g(a, "rank"), "priority": g(a, "priority"), "action": clean(g(a, "action"), 160),
            "impact": human(g(a, "impact")), "effort": human(g(a, "effort")),
            "hours": g(a, "estimated_engineer_hours"), "finding": bf.display_id if bf else "",
            "pillars": " · ".join(dict.fromkeys([bf.pillar, *bf.pillars])) if bf else human(g(a, "category")),
            "owner": bf.owner if bf else "",
        })

    # Global evidence ledger: every evidence item referenced by a finding.
    ev_rows: Dict[str, Dict[str, Any]] = {}
    for bf in findings:
        for e in bf.evidence[:6]:
            key = _norm(e.text)[:140]
            row = ev_rows.setdefault(key, {"ids": [], "path": e.path, "selector": e.selector, "text": e.text, "source": e.source, "findings": [], "paths": []})
            if e.eid and e.eid not in row["ids"]:
                row["ids"].append(e.eid)
            if bf.display_id not in row["findings"]:
                row["findings"].append(bf.display_id)
            if e.path and e.path not in row["paths"]:
                row["paths"].append(e.path)

    disclosures = [clean(d) for d in (g(card, "disclosures", []) or [])]

    industry = clean(g(bp, "industry") or g(sb, "industry"))
    market = clean(g(bp, "market_country") or g(bp, "country") or g(g(report, "geo_readiness"), "market_country"))
    pages_list = _pages(report, findings, domain)
    raw_pages = (
        _manifest_pages
        or g(report, "pages_analyzed", [])
        or g(report, "pages", [])
        or g(report, "page_level_assessments", [])
        or g(report, "page_reports", [])
        or []
    )

    def _template_kind(url_str: str) -> str:
        path = (urlparse(str(url_str or "")).path or "/").lower()
        if path in ("", "/"):
            return "Homepage"
        if any(k in path for k in ("/products/", "/product/", "/p/")):
            return "PDP"
        if any(k in path for k in ("/collections/", "/collection/", "/category/", "/shop")):
            return "Collection"
        return "Other"

    # SEO extras: JS rendering parity, crawl traps, broken internal links, social meta, template CWV
    js_disparity_count = 0
    param_traps: List[str] = []
    pagination_traps: List[str] = []
    template_cwv: Dict[str, Dict[str, List[float]]] = {}
    for rp in raw_pages:
        r_url = str(g(rp, "url") or "")
        rd = g(rp, "rendering_discrepancy") or {}
        if g(rd, "has_disparity") or g(rd, "has_discrepancy") or g(rd, "empty_raw_shell"):
            js_disparity_count += 1
        if any(tok in r_url for tok in ("?filter", "sort_by=", "utm_", "variant=")):
            param_traps.append(url_path(r_url))
        if "/collections/all" in r_url.lower() or "page=" in r_url.lower():
            pagination_traps.append(url_path(r_url))
        tk = _template_kind(r_url)
        bucket = template_cwv.setdefault(tk, {"lcp": [], "inp": [], "cls": []})
        for metric, keys in (("lcp", ("lcp_ms", "p75_lcp_ms")), ("inp", ("inp_ms", "p75_inp_ms")), ("cls", ("cls_score", "p75_cls"))):
            for k in keys:
                v = g(rp, k)
                if v is not None:
                    try:
                        bucket[metric].append(float(v))
                        break
                    except (TypeError, ValueError):
                        pass

    seo_tech = g(report, "seo_technical_audit") or g(report, "technical_seo") or {}
    link_graph = g(report, "internal_linking_graph") or g(seo_tech, "internal_linking_graph") or {}
    orphan_rep = g(report, "orphan_pages") or {}
    orphan_pages = g(link_graph, "orphan_pages", None)
    if orphan_pages is None:
        orphan_pages_count = int(g(orphan_rep, "orphan_count", 0) or len(g(orphan_rep, "orphan_urls", []) or []))
    else:
        orphan_pages_count = len(orphan_pages) if isinstance(orphan_pages, list) else int(orphan_pages or 0)
    broken_links = g(link_graph, "broken_internal_links", None)
    if broken_links is None:
        http_bd = g(report, "http_status_breakdown") or {}
        broken_links_count = int(g(http_bd, "count_4xx", 0) or 0) + int(g(http_bd, "count_5xx", 0) or 0)
    else:
        broken_links_count = len(broken_links) if isinstance(broken_links, list) else int(broken_links or 0)

    geo_read = g(report, "geo_readiness") or {}
    geo_bench = g(report, "geo_benchmark_report") or {}
    cit_pass = g(report, "citation_passages") or g(geo_read, "citation_passages") or {}
    crawler_acc = (
        g(geo_read, "crawler_accessibility")
        or g(g(geo_read, "department_e"), "crawler_accessibility")
        or g(geo_bench, "crawler_accessibility")
        or {}
    )
    ai_ua_probe = g(crawler_acc, "ai_ua_probe") or {}
    ext_auth = g(report, "external_authority") or {}
    offsite_corrob = int(g(ext_auth, "total_corroborating_sources", 0) or 0)
    if not offsite_corrob:
        cov_items = g(ext_auth, "coverage", []) or g(ext_auth, "sources", []) or []
        offsite_corrob = sum(
            1 for c in cov_items
            if str(g(c, "status", "") or g(c, "data_state", "")).upper() in ("MEASURED", "PARTIALLY_MEASURED", "CONNECTED", "OK", "FRESH")
        )
    geo_claims = g(geo_read, "claims_analysis") or {}
    has_verif_stats = bool(g(geo_read, "has_verifiable_stats", False)) or bool(int(g(geo_claims, "citable_claims_count", 0) or 0) > 0)

    aeo_obj = g(report, "aeo_intelligence") or g(report, "aeo_audit") or g(report, "aeo") or {}
    aeo_summary = g(aeo_obj, "summary") or {}
    live_aeo = g(aeo_obj, "live_answer_evaluation") or g(report, "live_answer_evaluation") or {}
    conv_voice = g(aeo_obj, "conversational_voice") or g(report, "conversational_voice") or {}
    conv_score = g(aeo_summary, "avg_conversational_readiness_score")
    if conv_score is None:
        if isinstance(conv_voice, dict):
            conv_score = g(conv_voice, "conversational_readiness_score")
        elif isinstance(conv_voice, list) and conv_voice:
            vals = [float(g(v, "conversational_readiness_score")) for v in conv_voice if g(v, "conversational_readiness_score") is not None]
            conv_score = round(sum(vals) / len(vals), 1) if vals else None
    voice_status = (
        clean(g(aeo_summary, "voice_testing_status"))
        or (clean(g(conv_voice, "voice_testing_status")) if isinstance(conv_voice, dict) else "")
        or "VOICE_SURFACE_UNTESTED"
    )
    serp_feat = g(report, "serp_features") or g(aeo_obj, "serp_features") or {}

    cro_obj = g(report, "cro_audit") or g(report, "cro") or {}
    cro_intel = g(cro_obj, "intelligence") or {}
    comm_intel = g(cro_intel, "commercial_intelligence") or {}
    ecom_flow = (
        g(comm_intel, "ecommerce_audit")
        or g(cro_obj, "ecommerce_audit")
        or g(cro_obj, "ecommerce_flow")
        or g(report, "ecommerce_audit")
        or {}
    )

    enterprise_extras: Dict[str, Any] = {
        "seo": {
            "js_disparity_count": js_disparity_count,
            "pages_checked": len(raw_pages),
            "orphan_pages_count": orphan_pages_count,
            "param_traps": param_traps[:8],
            "pagination_traps": pagination_traps[:8],
            "broken_internal_links_count": broken_links_count,
            "template_cwv": {
                tk: {
                    "lcp_ms": round(sum(m["lcp"]) / len(m["lcp"]), 0) if m["lcp"] else None,
                    "inp_ms": round(sum(m["inp"]) / len(m["inp"]), 0) if m["inp"] else None,
                    "cls": round(sum(m["cls"]) / len(m["cls"]), 3) if m["cls"] else None,
                    "count": max(len(m["lcp"]), len(m["inp"]), len(m["cls"])),
                }
                for tk, m in template_cwv.items()
            },
        },
        "geo": {
            "ai_ua_probe": ai_ua_probe if isinstance(ai_ua_probe, dict) else {},
            "waf_challenges": bool(g(crawler_acc, "cdn_waf_challenges_detected", False)),
            "rewrite_status": clean(g(cit_pass, "rewrite_status")),
            "rewrite_status_detail": clean(g(cit_pass, "rewrite_status_detail")),
            "has_medical_reviewer": bool(g(geo_read, "has_medical_or_expert_reviewer", False)),
            "has_clinical_citations": bool(g(geo_read, "has_clinical_or_doi_citations", False)),
            "has_verifiable_stats": has_verif_stats,
            "offsite_corroboration_count": offsite_corrob,
        },
        "aeo": {
            "live_connection_status": clean(g(live_aeo, "connection_status")) or clean(g(aeo_summary, "live_evaluation_status")) or "CREDENTIALS_NOT_CONFIGURED",
            "live_tested": int(g(live_aeo, "total_questions_tested", 0) or 0),
            "live_citation_rate": g(live_aeo, "citation_correctness_rate_pct"),
            "live_hallucination_rate": g(live_aeo, "hallucination_rate_pct"),
            "serp_features": serp_feat if isinstance(serp_feat, dict) else {},
            "conversational_score": conv_score,
            "voice_status": voice_status,
        },
        "cro": {
            "guest_checkout": g(ecom_flow, "guest_checkout_supported"),
            "coupon_friction": clean(g(ecom_flow, "coupon_field_friction")) or "NONE",
            "payment_methods": list(g(ecom_flow, "payment_methods_detected", []) or []),
            "free_shipping_bar": bool(g(ecom_flow, "free_shipping_threshold_detected", False)),
            "subscription_toggle": bool(g(ecom_flow, "subscription_toggle_detected", False)),
            "delivery_eta": bool(g(ecom_flow, "delivery_eta_detected", False)),
            "cod_or_bnpl": bool(g(ecom_flow, "cod_or_bnpl_detected", False)),
            "review_stars": bool(g(ecom_flow, "review_stars_or_count_detected", False)),
            "returns_policy": bool(g(ecom_flow, "returns_policy_detected", False)),
        },
    }

    bd = BookData(
        report=report, domain=domain, website_url=str(g(report, "website_url", "") or f"https://{domain}"),
        brand=data["brand"], industry=industry or "—", market=market or "—",
        business_model=clean(g(sb, "business_model") or g(bp, "business_model")) or "—",
        execution_date=snap.execution_date, execution_ts=snap.execution_timestamp,
        report_ref=snap.report_ref, run_id=snap.run_id, snapshot_id=snap.snapshot_id,
        snapshot_digest=snap.snapshot_digest, scorecard_sha=str(g(card, "scorecard_sha256", "") or ""),
        methodology=str(g(card, "methodology_version", "") or g(report, "scoring_rubric_version", "")),
        composite=snap.composite_score, composite_grade=data["composite_grade"],
        pillar_scores=pillar_scores, pillar_status=pillar_status,
        pages_inspected=pages_inspected, urls_discovered=data["urls_discovered"],
        coverage_pct=g(cov, "coverage_pct"),
        findings=findings, observations=observations, checks=_checks(report),
        capabilities=_capabilities(report), pages=pages_list,
        strengths=strengths, holding_back=holding, opportunity=opportunity, ignore=ignore,
        executive_summary=summary, perspectives=persp, roadmap=roadmap, top_actions=top_actions,
        evidence_ledger=list(ev_rows.values()), disclosures=disclosures, narrative_is_ai=is_ai,
        book_narratives=book_narratives, book_narrative_is_ai=book_narrative_is_ai,
        enterprise_extras=enterprise_extras,
        raw={"manifest": manifest_view},
        business_context=business_context,
        reconciliation_notes=list(data.get("reconciliation_notes") or []),
        withheld_findings=withheld_findings,
    )
    from app.reports.books.issue_register import build_issue_register

    bd.register = build_issue_register(report, bd)

    # Part 7.1 & 7.3: Attach canonical Root-Cause Graph and 5-lane Priority Plan
    try:
        from app.domain.canonical.root_cause_graph import build_root_cause_graph
        from app.domain.canonical.priority_engine import PriorityEngine

        rc_graph = build_root_cause_graph(bd.findings)
        for bf in bd.findings:
            bf.root_cause_id = rc_graph.finding_to_root_cause.get(bf.display_id) or rc_graph.finding_to_root_cause.get(bf.source_id, "")
        bd.root_cause_graph = rc_graph.to_dict()
        page_demand: Dict[str, Dict[str, float]] = {}
        try:
            from app.monitoring.outcome_measurement import page_search_demand

            page_demand = page_search_demand(str(g(report, "org_id", "") or ""), bd.website_url)
        except Exception:
            page_demand = {}
        plan = PriorityEngine.prioritize(rc_graph, page_demand=page_demand).to_dict()
        plan["ranking_basis"] = (
            "severity, scope, effort and confidence, weighted by measured Search Console demand on the affected pages"
            if page_demand else
            "severity, scope, effort and confidence (connect Search Console to rank by the traffic at stake on each page)"
        )
        bd.priority_plan = plan
    except Exception:
        bd.root_cause_graph = None
        bd.priority_plan = None

    return bd


_PAGE_KEYS = (
    "url", "final_url", "status_code", "redirect_chain", "is_redirected", "is_indexable", "robots_meta", "x_robots_tag",
    "canonical_status", "canonical_url", "viewport", "html_lang", "og_tags", "twitter_tags", "thin_content", "word_count",
    "h1", "rendering_discrepancy", "page_type", "ttfb_ms",
)
_MANIFEST_KEYS = (
    "link_check_summary", "redirect_chains", "orphan_urls", "untested_discovered_urls", "sampling_status",
    "discovery_truncated", "url_inventory", "light_check_summary",
)


def _manifest_view(manifest: Any, pages: List[Any]) -> Dict[str, Any]:
    """Lightweight projection of the crawl manifest (raw HTML and screenshots dropped)."""
    if manifest is None:
        return {}
    out: Dict[str, Any] = {}
    for k in _MANIFEST_KEYS:
        v = g(manifest, k)
        if hasattr(v, "model_dump"):
            v = v.model_dump()
        out[k] = v
    proj = []
    for p in pages:
        row = {}
        for k in _PAGE_KEYS:
            if isinstance(p, dict):
                if k in p:
                    row[k] = p[k]
            elif hasattr(p, k):
                row[k] = getattr(p, k)
        rd = row.get("rendering_discrepancy")
        if hasattr(rd, "model_dump"):
            row["rendering_discrepancy"] = rd.model_dump()
        proj.append(row)
    out["pages"] = proj
    return out


def finding_evidence_view(report: Any, finding_id: str) -> Optional[Dict[str, Any]]:
    """Normalized drill-down for one finding: the same model the PDF books render, untruncated.

    Used by the frontend so the finding drawer and the PDF show identical evidence,
    analysis and remediation. Screenshots are returned as API URLs (with the element
    bounding box when the capture is anchored), not embedded images.
    """
    from dataclasses import asdict

    d = build_book_data(report, embed_screens=False)
    bf = next((f for f in d.findings if f.source_id == finding_id), None)
    if bf is None:
        return None
    out = asdict(bf)
    out.pop("screenshot", None)
    out["pillar_name"] = PILLAR_NAMES.get(bf.pillar, bf.pillar)
    out["merged_into"] = None
    return out
