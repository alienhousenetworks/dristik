"""
Citation-Ready Passage Detector & AI-Only Factual Rewriter.
Layer 1 Extractability: Evaluates crawled paragraphs deterministically while
preserving original passages untouched.

Rewritten passages are generated ONLY when an AI transformation is configured,
succeeds, and passes deterministic factual-preservation validation. Unconditional
brand-name prefixing (e.g. ``f"{brand_name} provides {body}"``) is prohibited,
and FAQ answers or customer reviews are never converted into company claims.
"""
from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from app.core.config import settings
from app.core.inference.schemas.shared import extract_numeric_claim_spans
from app.domain.models import PageEvidence

logger = logging.getLogger(__name__)

PassageTier = Literal["HIGHLY_CITABLE", "PARTIALLY_CITABLE", "WEAK"]
PassageKind = Literal["standard", "faq_answer", "review_or_testimonial"]
RewriteStatus = Literal[
    "NOT_NEEDED",
    "NOT_CONFIGURED",
    "PENDING_AI",
    "GENERATED",
    "FAILED",
    "REJECTED_DRIFT",
    "EXCLUDED_NON_CLAIM",
]

DANGLING_ANAPHORA = [
    "as mentioned above", "as discussed", "in addition to these",
    "these features", "furthermore we", "additionally we also",
    "our team also does", "as a result of this", "like we said",
]

FLUFF_TERMS = [
    "revolutionize", "revolutionary", "unprecedented", "cutting-edge", "seamless", "seamlessly",
    "next-generation", "next-gen", "unlock growth", "future of business",
    "game-changer", "game-changing", "innovative solutions", "synergy", "synergistic",
    "reimagine", "all-in-one", "world-class", "best-in-class", "supercharge",
    "robust", "state-of-the-art", "paradigm",
]

FACTUAL_INDICATORS = [
    "api", "fastapi", "python", "react", "aws", "cloud", "soc 2", "iso 27001",
    "gdpr", "hipaa", "postgres", "docker", "kubernetes", "%", "$", "sla",
    "b2b", "saas", "enterprise", "startups", "uptime", "latency", "sdk",
]

BOILERPLATE_PATTERNS = [
    re.compile(r"copyright\s*(?:©|\(c\)|&copy;|\d{4})", re.I),
    re.compile(r"all\s+rights\s+reserved", re.I),
    re.compile(r"privacy\s+policy|terms\s+of\s+service|terms\s+of\s+use|cookie\s+settings", re.I),
    re.compile(r"^(?:skip\s+to\s+content|menu|navigation|home\s+about\s+services)", re.I),
]

_FAQ_PATTERN = re.compile(
    r"^(?:q:|a:|faq\b|frequently asked|yes,|no,|you can\b|to\s+\w+,\s+go\s+to\b|how\s+(?:do|can|to)\b|what\s+is\b|why\s+(?:do|should)\b)",
    re.I,
)
_REVIEW_PATTERN = re.compile(
    r"(?:^[\"“].+[\"”]\s*(?:—|-|~|by\b)?|\b(?:5/5|five stars|4\.9/5|verified buyer|verified customer|review by|testimonial)\b|"
    r"\b(?:i\s+loved|i\s+was\s+impressed|best\s+decision\s+we\s+made|highly\s+recommend\s+them|their\s+team\s+helped\s+us)\b)",
    re.I,
)
_FORBIDDEN_NEW_CLAIM_RE = re.compile(
    r"\b(?:soc\s*2(?:\s*type\s*ii?)?|iso\s*27001|gdpr|hipaa|pci\s*dss|tls\s*1\.[23]|aes[- ]?256|99\.\d+%|sla|14[- ]?day\s+trial)\b",
    re.I,
)
_STOPWORDS = frozenset({
    "a", "an", "the", "of", "in", "on", "at", "to", "for", "with", "by", "from", "and", "or",
    "is", "are", "was", "were", "be", "been", "has", "have", "had", "that", "this", "these",
    "those", "it", "its", "as", "we", "our", "they", "their", "you", "your", "can", "will",
})


class CitationPassage(BaseModel):
    passage_id: str
    source_url: str
    raw_text: str
    word_count: int
    passage_kind: PassageKind = "standard"
    standalone_clarity_score: float      # 0 to 25
    subject_attribution_score: float     # 0 to 25
    informational_gain_score: float      # 0 to 25
    factuality_score: float              # 0 to 25
    total_score: float                   # 0 to 100
    readiness_tier: PassageTier
    detected_subject: str = "generic_we"  # "canonical_brand", "generic_we", "unnamed"
    fluff_detected: List[str] = Field(default_factory=list)
    factual_anchors: List[str] = Field(default_factory=list)
    keyword_stuffing_detected: bool = False
    keyword_stuffing_penalty: float = 0.0
    statistics_density_score: float = 0.0
    quotation_density_score: float = 0.0
    citation_anchor_score: float = 0.0
    needs_rewrite: bool = False
    rewrite_status: RewriteStatus = "NOT_NEEDED"
    rewrite_status_detail: Optional[str] = None
    rewrite_recommendation: Optional[str] = None
    rewrite_rationale: Optional[str] = None


class CitationRewriteItem(BaseModel):
    passage_id: str
    source_url: str
    current_passage: str
    recommended_rewrite: str
    why: str
    estimated_score_improvement: str
    category: Optional[str] = "Core Offerings"
    primary_geo_lever: str = "FLUENCY_OPTIMIZATION"
    provenance_tag: str = "AI_REWRITE_GROUNDED"
    provenance_source: Optional[str] = None
    approval_status: str = "DRAFT_PENDING_APPROVAL"
    keyword_stuffing_detected: bool = False
    keyword_stuffing_penalty: float = 0.0
    improvements: List[str] = Field(default_factory=list)
    score_before: Optional[float] = None
    score_after: Optional[float] = None
    all_source_urls: List[str] = Field(default_factory=list)


class CitationPassageAnalysisResult(BaseModel):
    total_passages_scanned: int
    highly_citable_count: int
    partially_citable_count: int
    weak_count: int
    citation_readiness_score: float  # 0 to 100
    rewrite_status: RewriteStatus = "NOT_CONFIGURED"
    rewrite_status_detail: str = "AI passage rewriting not configured; original passages preserved."
    passages: List[CitationPassage] = Field(default_factory=list)
    rewrite_recommendations: List[CitationRewriteItem] = Field(default_factory=list)
    summary: str = ""


def _normalize_passage_key(text: str) -> str:
    """Canonical key to deduplicate identical passages across crawled pages."""
    t = re.sub(r"[^\w\s]", "", text.lower())
    return re.sub(r"\s+", " ", t).strip()


def classify_passage_kind(text: str, source_url: str = "") -> PassageKind:
    """Distinguish FAQ answers and customer reviews/testimonials from first-party company copy."""
    t = (text or "").strip()
    url_low = (source_url or "").lower()
    if _REVIEW_PATTERN.search(t) or any(tok in url_low for tok in ("/reviews", "/testimonials")):
        return "review_or_testimonial"
    if _FAQ_PATTERN.search(t) or "?" in t[:80] or "/faq" in url_low:
        return "faq_answer"
    return "standard"


def validate_factual_preservation(original: str, rewritten: str, brand_name: str = "") -> Tuple[bool, str]:
    """Deterministically verify that an AI rewrite preserves original factual meaning.

    Rejects:
    - Empty or unchanged text.
    - Blind prefixing such as ``"{brand_name} provides {original}"``.
    - Newly introduced numbers, currencies, percentages, durations, dates, or security certifications.
    - Release-blocking placeholders.
    - Severe lexical drift indicating invented claims unrelated to the original passage.
    """
    orig = re.sub(r"\s+", " ", (original or "").strip())
    rew = re.sub(r"\s+", " ", (rewritten or "").strip())
    if not rew:
        return False, "empty_rewrite"

    def _norm(s: str) -> str:
        return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()

    if _norm(orig) == _norm(rew):
        return False, "unchanged_rewrite"

    if re.search(r"\[(?:metric not in evidence|ADD VERIFIED|INSERT|TBD|TODO|PLACEHOLDER)|\{\{", rew, re.I):
        return False, "placeholder_in_rewrite"

    # Reject unconditional brand-name prefixing (e.g. "Brand provides <original>")
    b_low = (brand_name or "").strip().lower()
    if b_low:
        orig_norm = _norm(orig)
        rew_norm = _norm(rew)
        for verb in ("provides", "offers", "delivers", "engineers"):
            prefix = _norm(f"{b_low} {verb}")
            if rew_norm.startswith(prefix) and orig_norm and rew_norm[len(prefix):].strip() == orig_norm:
                return False, "blind_brand_prefixing"

    # Reject any numeric/currency/percent/duration/date claim not present in original
    orig_nums = {(c.unit_kind, c.numeric_value, c.currency_symbol, c.unit_token) for c in extract_numeric_claim_spans(orig)}
    rew_nums = {(c.unit_kind, c.numeric_value, c.currency_symbol, c.unit_token) for c in extract_numeric_claim_spans(rew)}
    if rew_nums - orig_nums:
        return False, "introduced_ungrounded_numeric_claim"

    # Reject newly introduced compliance/security/trial claims absent from original
    orig_certs = {m.lower() for m in _FORBIDDEN_NEW_CLAIM_RE.findall(orig)}
    rew_certs = {m.lower() for m in _FORBIDDEN_NEW_CLAIM_RE.findall(rew)}
    if rew_certs - orig_certs:
        return False, "introduced_ungrounded_compliance_or_trial_claim"

    # Preserve core factual vocabulary (content word recall >= 0.35)
    orig_tokens = {w for w in re.findall(r"[a-zA-Z0-9]{3,}", orig.lower()) if w not in _STOPWORDS and w not in FLUFF_TERMS}
    rew_tokens = {w for w in re.findall(r"[a-zA-Z0-9]{3,}", rew.lower()) if w not in _STOPWORDS}
    if orig_tokens:
        overlap = len(orig_tokens & rew_tokens) / float(len(orig_tokens))
        if overlap < 0.35:
            return False, f"semantic_drift_low_overlap:{overlap:.2f}"

    return True, "ok"


class CitationPassageAnalyzer:
    """Scans paragraphs across crawled pages, scores extractability, and supports AI-only validated rewrites."""

    def __init__(self, brand_name: str = ""):
        self.brand_name = brand_name

    def _extract_paragraphs(self, pages: List[PageEvidence]) -> List[Tuple[str, str, List[str]]]:
        seen: Dict[str, Tuple[str, str, List[str]]] = {}

        for p in pages:
            url = p.url or ""
            body = p.body_text or ""
            blocks = re.split(r"\n\s*\n|\r\n\s*\r\n", body)
            for b in blocks:
                cleaned = re.sub(r"\s+", " ", b).strip()
                words = cleaned.split()
                if not (12 <= len(words) <= 120):
                    continue
                if any(bp.search(cleaned) for bp in BOILERPLATE_PATTERNS):
                    continue
                key = _normalize_passage_key(cleaned)
                if not key or len(key) < 25:
                    continue
                if key in seen:
                    _, _, urls = seen[key]
                    if url and url not in urls:
                        urls.append(url)
                else:
                    seen[key] = (url, cleaned, [url] if url else [])

        def passage_priority(item: Tuple[str, str, List[str]]) -> int:
            txt = item[1].lower()
            score = 0
            if any(term in txt for term in ["service", "platform", "solution", "software", "infrastructure", "ai", "consulting", "engineers", "develops"]):
                score += 10
            if any(term in txt for term in ["we ", "our ", "provide", "delivers", "specializ"]):
                score += 5
            return score

        candidates = list(seen.values())
        candidates.sort(key=passage_priority, reverse=True)
        return candidates

    def _detect_keyword_stuffing(self, text: str, brand: str) -> Tuple[bool, float]:
        words = text.lower().split()
        if len(words) < 8:
            return False, 0.0
        brand_tokens = [t for t in re.findall(r"\b[a-z0-9]+\b", brand.lower()) if len(t) > 2]
        if not brand_tokens:
            return False, 0.0
        for tok in brand_tokens:
            count = sum(1 for w in words if tok in w)
            density = float(count) / float(len(words))
            if (count >= 3 and len(words) <= 45) or density > 0.06:
                return True, 10.0
        return False, 0.0

    def _score_passage(
        self,
        text: str,
        brand: str,
    ) -> Tuple[float, float, float, float, PassageTier, str, List[str], List[str], float, float, float, bool, float]:
        words = text.split()
        word_count = len(words)
        low = text.lower()
        first_15_words = " ".join(words[:15]).lower()

        clarity = 15.0
        if 35 <= word_count <= 75:
            clarity += 10.0
        elif 25 <= word_count <= 95:
            clarity += 5.0
        for dang in DANGLING_ANAPHORA:
            if dang in low:
                clarity = max(5.0, clarity - 10.0)
                break

        brand_clean = brand.lower().strip()
        if brand_clean and brand_clean in first_15_words:
            attribution = 25.0
            detected_subj = "canonical_brand"
        elif brand_clean and brand_clean in low:
            attribution = 18.0
            detected_subj = "canonical_brand"
        elif re.search(r"^(?:we\s+|our\s+team|our\s+company)", first_15_words):
            attribution = 10.0
            detected_subj = "generic_we"
        else:
            attribution = 5.0
            detected_subj = "unnamed"

        info_gain = 8.0
        factual_anchors = []
        for fact in FACTUAL_INDICATORS:
            if re.search(rf"\b{re.escape(fact)}\b", low):
                factual_anchors.append(fact)
        metrics = re.findall(r"(?:\$|€|£|₹|\b\d+[\.,]?\d*%?|\b\d+\+\b)", text)
        factual_anchors.extend(metrics[:2])
        info_gain += min(17.0, len(factual_anchors) * 5.0)

        factuality = 22.0
        fluff_found = [fl for fl in FLUFF_TERMS if fl in low]
        factuality = max(5.0, factuality - min(17.0, len(fluff_found) * 7.0))

        kw_stuffed, kw_penalty = self._detect_keyword_stuffing(text, brand)
        stat_score = min(25.0, len(metrics) * 10.0 + (5.0 if any(c in text for c in ["%", "$", "€", "₹", "ms", "SLA"]) else 0.0))
        quotes = re.findall(r'"([^"]{8,})"', text) or re.findall(r"'([^']{8,})'", text)
        quote_score = min(25.0, len(quotes) * 12.5)
        anchors = [f for f in factual_anchors if any(t in f.lower() for t in ["soc 2", "iso", "api", "gdpr", "hipaa", "aws", "docker"])]
        anchor_score = min(25.0, len(anchors) * 8.0)

        total = max(10.0, min(100.0, clarity + attribution + info_gain + factuality - kw_penalty))
        if total >= 75.0:
            tier: PassageTier = "HIGHLY_CITABLE"
        elif total >= 50.0:
            tier = "PARTIALLY_CITABLE"
        else:
            tier = "WEAK"

        return (
            clarity, attribution, info_gain, factuality, tier, detected_subj,
            fluff_found, factual_anchors, stat_score, quote_score, anchor_score, kw_stuffed, kw_penalty,
        )

    def _same_text(self, left: str, right: str) -> bool:
        def norm(value: str) -> str:
            return re.sub(r"[^a-z0-9]+", " ", (value or "").lower()).strip()
        return norm(left) == norm(right)

    def analyze(
        self,
        pages: List[PageEvidence],
        brand_name: str = "",
    ) -> CitationPassageAnalysisResult:
        """Deterministically scan and score passages while preserving original text.

        Does NOT fabricate deterministic brand-prefixed rewrites. Rewrites are only
        populated when ``enrich_rewrites_with_llm()`` is configured and succeeds.
        """
        brand = brand_name or self.brand_name or "The Company"
        paragraphs = self._extract_paragraphs(pages)

        passages: List[CitationPassage] = []
        passage_idx = 1
        for primary_url, raw_text, _all_urls in paragraphs:
            (
                clarity, attribution, info_gain, factuality, tier, detected_subj,
                fluff_found, factual_anchors, stat_score, quote_score, anchor_score, kw_stuffed, kw_penalty,
            ) = self._score_passage(raw_text, brand)
            total = max(10.0, min(100.0, clarity + attribution + info_gain + factuality - kw_penalty))
            pid = f"PASS-{passage_idx:03d}"
            passage_idx += 1

            p_kind = classify_passage_kind(raw_text, primary_url)
            if p_kind in ("faq_answer", "review_or_testimonial"):
                needs_rewrite = False
                r_status: RewriteStatus = "EXCLUDED_NON_CLAIM"
                r_detail = (
                    "Customer review/testimonial preserved verbatim; never converted into a company claim."
                    if p_kind == "review_or_testimonial"
                    else "FAQ passage preserved verbatim; never prefixed into a company claim."
                )
            else:
                needs_rewrite = (
                    (tier in ("PARTIALLY_CITABLE", "WEAK"))
                    or (detected_subj == "generic_we")
                    or (len(fluff_found) > 0)
                    or kw_stuffed
                )
                r_status = "NOT_CONFIGURED" if needs_rewrite else "NOT_NEEDED"
                r_detail = (
                    "Eligible for AI rewrite when an LLM transformation is configured."
                    if needs_rewrite
                    else None
                )

            passages.append(CitationPassage(
                passage_id=pid,
                source_url=primary_url,
                raw_text=raw_text,
                word_count=len(raw_text.split()),
                passage_kind=p_kind,
                standalone_clarity_score=round(clarity, 1),
                subject_attribution_score=round(attribution, 1),
                informational_gain_score=round(info_gain, 1),
                factuality_score=round(factuality, 1),
                total_score=round(total, 1),
                readiness_tier=tier,
                detected_subject=detected_subj,
                fluff_detected=fluff_found,
                factual_anchors=factual_anchors,
                keyword_stuffing_detected=kw_stuffed,
                keyword_stuffing_penalty=kw_penalty,
                statistics_density_score=round(stat_score, 1),
                quotation_density_score=round(quote_score, 1),
                citation_anchor_score=round(anchor_score, 1),
                needs_rewrite=needs_rewrite,
                rewrite_status=r_status,
                rewrite_status_detail=r_detail,
                rewrite_recommendation=None,
                rewrite_rationale=None,
            ))

        if not passages:
            return CitationPassageAnalysisResult(
                total_passages_scanned=0,
                highly_citable_count=0,
                partially_citable_count=0,
                weak_count=0,
                citation_readiness_score=40.0,
                rewrite_status="NOT_NEEDED",
                rewrite_status_detail="No multi-sentence narrative passages detected across crawled pages.",
                passages=[],
                rewrite_recommendations=[],
                summary="No multi-sentence narrative passages detected across crawled pages.",
            )

        highly_citable = sum(1 for p in passages if p.readiness_tier == "HIGHLY_CITABLE")
        partially_citable = sum(1 for p in passages if p.readiness_tier == "PARTIALLY_CITABLE")
        weak = sum(1 for p in passages if p.readiness_tier == "WEAK")
        avg_score = sum(p.total_score for p in passages) / len(passages)
        eligible_count = sum(1 for p in passages if p.needs_rewrite)

        summary = (
            f"Scanned {len(passages)} unique passages across crawled pages. "
            f"{highly_citable} are highly citation-ready ({round(highly_citable/len(passages)*100)}%), "
            f"{partially_citable} partially citation-ready, and {weak} weak or fluff-heavy. "
            f"{eligible_count} passage(s) eligible for AI rewriting; original passages preserved."
        )

        return CitationPassageAnalysisResult(
            total_passages_scanned=len(passages),
            highly_citable_count=highly_citable,
            partially_citable_count=partially_citable,
            weak_count=weak,
            citation_readiness_score=round(avg_score, 1),
            rewrite_status="NOT_CONFIGURED" if eligible_count else "NOT_NEEDED",
            rewrite_status_detail=(
                "AI passage rewriting is not configured; rewrite cards omitted and original passages preserved."
                if eligible_count
                else "All scanned passages are either citation-ready or non-claim blocks (FAQ/reviews)."
            ),
            passages=passages,
            rewrite_recommendations=[],
            summary=summary,
        )

    async def enrich_rewrites_with_llm(
        self,
        result: CitationPassageAnalysisResult,
        model_router: Any,
        brand_name: str,
        domain: str,
        profile: Optional[Any] = None,
    ) -> CitationPassageAnalysisResult:
        """Generate AI passage rewrites ONLY when configured, succeeding, and factually preserved."""
        eligible_passages = [
            p for p in result.passages
            if p.needs_rewrite and p.passage_kind == "standard"
        ]
        if not eligible_passages:
            result.rewrite_status = "NOT_NEEDED"
            result.rewrite_status_detail = "No eligible standard passages require rewriting."
            result.rewrite_recommendations = []
            return result

        if not model_router or not getattr(settings, "has_active_llm_key", False):
            result.rewrite_status = "NOT_CONFIGURED"
            result.rewrite_status_detail = "AI passage rewriting is not configured; rewrite cards omitted and original passages preserved."
            result.rewrite_recommendations = []
            for p in eligible_passages:
                p.rewrite_status = "NOT_CONFIGURED"
                p.rewrite_recommendation = None
            return result

        targets = sorted(eligible_passages, key=lambda p: p.total_score)[:5]
        brand = brand_name or self.brand_name or domain or "The Company"

        industry = getattr(profile, "industry", "") or getattr(profile, "niche", "") or ""
        services = list(getattr(profile, "services", None) or []) or list(getattr(profile, "products", None) or [])
        service_context = ", ".join(services[:5]) if services else "only facts explicitly present in each passage"

        candidates_payload = [
            {
                "passage_id": p.passage_id,
                "current_passage": p.raw_text,
                "source_url": p.source_url,
            }
            for p in targets
        ]
        evidence_records = [
            {
                "evidence_id": p.passage_id,
                "url": p.source_url,
                "observed_value": p.raw_text,
                "source_type": "crawled_passage",
            }
            for p in targets
        ]

        task_contract = (
            f"You are a Generative Engine Optimization (GEO) editor for '{brand}' ({domain}).\n"
            f"Observed Industry: {industry or 'Not specified'}. Observed Offerings: {service_context}.\n\n"
            "Task: Rewrite each provided passage into a clear, standalone, grammatically sound paragraph (35-65 words).\n"
            "Strict Factual-Preservation Rules:\n"
            "1. Preserve the exact factual meaning of the original passage. DO NOT add any numbers, prices, trials, certifications (SOC 2/ISO/GDPR/HIPAA), SLAs, or capabilities not present in the original passage.\n"
            "2. Remove empty marketing fluff while keeping every concrete fact.\n"
            f"3. Do NOT blindly prefix '{brand} provides' onto the original sentence.\n"
            "4. Never convert an FAQ answer or customer review into a company claim.\n"
        )
        rubric = (
            "1. FACTUAL FIDELITY: Zero invented facts, metrics, prices, or certifications.\n"
            "2. STANDALONE CLARITY: Natural grammar without dangling pronouns.\n"
            "3. ZERO FLUFF: Concise, objective phrasing."
        )
        output_schema_desc = (
            "{\n"
            '  "rewrites": [\n'
            "    {\n"
            '      "passage_id": "string",\n'
            '      "recommended_rewrite": "string",\n'
            '      "why": "string",\n'
            '      "improvements": ["string"]\n'
            "    }\n"
            "  ]\n"
            "}"
        )

        validated_rewrites: List[CitationRewriteItem] = []
        rejected_count = 0
        try:
            llm_res = await model_router.generate_structured(
                capability="content_intelligence",
                agent_role="GEO Citation Editor. Strict factual preservation.",
                task_contract=task_contract,
                evidence_list=evidence_records,
                rubric=rubric,
                output_schema_desc=output_schema_desc,
                additional_context=f"Candidates to rewrite:\n{candidates_payload}",
                allow_fallback=False,
            )

            if not (isinstance(llm_res, dict) and isinstance(llm_res.get("rewrites"), list)):
                result.rewrite_status = "FAILED"
                result.rewrite_status_detail = "AI passage rewrite returned no structured rewrites; rewrite cards omitted."
                result.rewrite_recommendations = []
                for p in targets:
                    p.rewrite_status = "FAILED"
                    p.rewrite_recommendation = None
                return result

            llm_map = {item.get("passage_id"): item for item in llm_res["rewrites"] if isinstance(item, dict)}

            for p in targets:
                item = llm_map.get(p.passage_id)
                if not item:
                    p.rewrite_status = "FAILED"
                    p.rewrite_status_detail = "No rewrite returned by AI."
                    p.rewrite_recommendation = None
                    continue

                new_text = (item.get("recommended_rewrite") or "").strip()
                new_why = (item.get("why") or "Improved standalone clarity while preserving original facts.").strip()
                new_improvements = item.get("improvements") or ["Standalone Clarity", "Factual Preservation"]

                ok, reason = validate_factual_preservation(p.raw_text, new_text, brand)
                if not ok:
                    rejected_count += 1
                    p.rewrite_status = "REJECTED_DRIFT"
                    p.rewrite_status_detail = f"Rewrite rejected by factual-preservation validator ({reason}); original passage preserved."
                    p.rewrite_recommendation = None
                    continue

                rescored = sum(self._score_passage(new_text, brand)[:4])
                p.rewrite_status = "GENERATED"
                p.rewrite_status_detail = "AI rewrite passed factual-preservation validation."
                p.rewrite_recommendation = new_text
                p.rewrite_rationale = new_why

                validated_rewrites.append(CitationRewriteItem(
                    passage_id=p.passage_id,
                    source_url=p.source_url,
                    current_passage=p.raw_text,
                    recommended_rewrite=new_text,
                    why=new_why,
                    estimated_score_improvement=f"{p.total_score:.0f} → {min(100, round(rescored)):.0f}/100",
                    improvements=new_improvements,
                    primary_geo_lever="FLUENCY_OPTIMIZATION",
                    provenance_tag="AI_REWRITE_GROUNDED",
                    provenance_source=p.source_url,
                    approval_status="DRAFT_PENDING_APPROVAL",
                    keyword_stuffing_detected=p.keyword_stuffing_detected,
                    keyword_stuffing_penalty=p.keyword_stuffing_penalty,
                    score_before=round(p.total_score, 1),
                    score_after=round(min(100.0, rescored), 1),
                    all_source_urls=[p.source_url] if p.source_url else [],
                ))

            result.rewrite_recommendations = validated_rewrites
            if validated_rewrites:
                result.rewrite_status = "GENERATED"
                result.rewrite_status_detail = f"Generated {len(validated_rewrites)} factually-validated AI passage rewrite(s)."
            elif rejected_count > 0:
                result.rewrite_status = "REJECTED_DRIFT"
                result.rewrite_status_detail = f"All {rejected_count} AI rewrite candidate(s) failed factual-preservation validation; rewrite cards omitted."
            else:
                result.rewrite_status = "FAILED"
                result.rewrite_status_detail = "AI passage rewrite produced no valid output; rewrite cards omitted."

        except Exception as exc:
            logger.warning("[CitationPassages] AI passage rewriting failed; omitting rewrite cards: %s", exc)
            result.rewrite_status = "FAILED"
            result.rewrite_status_detail = f"AI passage rewriting failed ({type(exc).__name__}); rewrite cards omitted and original passages preserved."
            result.rewrite_recommendations = []
            for p in targets:
                p.rewrite_status = "FAILED"
                p.rewrite_recommendation = None

        return result


passage_analyzer = CitationPassageAnalyzer()
