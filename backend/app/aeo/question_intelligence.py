"""Buyer question intelligence and answer quality (remediation plan §5.2-§5.6).

Question -> answer -> visibility, measured in that order and never merged:

1. Question universe. Questions come from named sources, each reported as OBSERVED
   or NOT_CONNECTED: site headings and FAQ schema, the offering (services and
   products), Search Console queries, search suggestions, support conversations,
   sales objections, competitor FAQs, public industry questions and customer
   research. The 50-question buyer graph is included and labelled as a template
   source: its questions are generic until a real source confirms them.
2. Every question is classified (informational, commercial, transactional,
   navigational, comparative, troubleshooting), consolidated with its near
   duplicates, given a business value, and mapped to one canonical answer URL.
3. Every located answer is scored on ten dimensions. A dimension that cannot be
   judged from the evidence is None, never a guess.
4. Live answers are matched to questions only when that exact question was asked
   of a live engine. Six visibility metrics stay separate: on-site coverage,
   search-result visibility, AI answer visibility, citation presence, citation
   correctness and referral traffic.
"""
from __future__ import annotations

import hashlib
import math
import re
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple
from urllib.parse import urlparse

from pydantic import BaseModel, Field

INTENTS = ("informational", "commercial", "transactional", "navigational", "comparative", "troubleshooting")

SOURCES: Dict[str, Tuple[str, float]] = {
    # source id: (label, demand weight). Real demand signals weigh more than inferred ones.
    "site_headings": ("Website question headings", 0.8),
    "faq_schema": ("FAQ / Q&A structured data", 0.8),
    "offering": ("Product and service descriptions", 0.7),
    "search_console": ("Search Console queries", 1.0),
    "search_suggestions": ("Search suggestions", 0.9),
    "support": ("Customer support conversations", 1.0),
    "sales_objections": ("Sales objections", 1.0),
    "competitor_faqs": ("Competitor FAQs", 0.8),
    "industry": ("Public industry questions", 0.7),
    "customer_research": ("Customer research", 1.0),
    "buyer_graph": ("50-question buyer graph (template)", 0.5),
}
_INTENT_VALUE = {"transactional": 1.0, "commercial": 0.9, "comparative": 0.8, "troubleshooting": 0.6,
                 "navigational": 0.5, "informational": 0.55}
_EXPECTED_ELEMENTS: Dict[str, List[str]] = {
    "informational": ["definition", "example_or_scope"],
    "commercial": ["options_or_criteria", "price_or_model", "differentiator"],
    "transactional": ["steps", "action_link", "prerequisites"],
    "navigational": ["destination_link"],
    "comparative": ["both_options", "criteria", "when_to_choose"],
    "troubleshooting": ["cause", "steps", "verification"],
}
_STOP = frozenset("""a an the of in on at to for with by from and or is are was were be been do does did can could
should would will what which who whom how why when where your you our we us it its this that these those i my me
there their they them about into than then if any some get have has had""".split())
_QUESTION_START = re.compile(r"^(?:what|which|who|whom|whose|how|why|when|where|can|could|should|would|will|is|are|"
                             r"do|does|did|was|were|has|have)\b", re.I)


# --------------------------------------------------------------------------- #
# Models
# --------------------------------------------------------------------------- #

class AnswerQuality(BaseModel):
    dimensions: Dict[str, Optional[float]] = Field(default_factory=dict)
    notes: Dict[str, str] = Field(default_factory=dict)
    score: Optional[float] = None


class SchemaAssessment(BaseModel):
    types: List[str] = Field(default_factory=list)
    faq_or_qa_schema: bool = False
    faq_schema_matches_visible: Optional[bool] = None
    howto_schema: bool = False
    offering_schema: bool = False
    organization_schema: bool = False
    breadcrumb_schema: bool = False
    author_and_dates: bool = False
    canonical_is_self: Optional[bool] = None
    notes: List[str] = Field(default_factory=list)


class LiveAnswer(BaseModel):
    engine: str
    timestamp: Optional[str] = None
    answer_excerpt: str = ""
    answer_sha256: str = ""
    site_appears: bool = False
    cited_page: Optional[str] = None
    cited_page_is_canonical: Optional[bool] = None
    correct: Optional[bool] = None
    competitors_mentioned: List[str] = Field(default_factory=list)


class QuestionRecord(BaseModel):
    question_id: str
    question: str
    sources: List[str] = Field(default_factory=list)
    merged_variants: List[str] = Field(default_factory=list)
    intent: str = "informational"
    intent_confidence: float = 0.6
    audience: str = "general buyer"
    expected_answer: List[str] = Field(default_factory=list)
    status: str = "UNANSWERED"  # COVERED | PARTIAL | UNANSWERED
    canonical_url: Optional[str] = None
    canonical_reason: str = ""
    competing_urls: List[str] = Field(default_factory=list)
    answer_heading: Optional[str] = None
    existing_answer: Optional[str] = None
    missing_information: List[str] = Field(default_factory=list)
    supporting_evidence: List[str] = Field(default_factory=list)
    competitor_coverage: Optional[List[str]] = None  # None = no competitor source connected
    business_value: float = 0.0
    gap_priority: Optional[int] = None
    quality: Optional[AnswerQuality] = None
    answer_schema: Optional[SchemaAssessment] = None
    search_visibility: Optional[Dict[str, Any]] = None  # from Search Console only
    live_answers: List[LiveAnswer] = Field(default_factory=list)
    live_status: str = "NOT_TESTED"


class AeoQuestionIntelligence(BaseModel):
    method: str = (
        "Questions are gathered from named sources, classified by intent, consolidated, valued and mapped to "
        "one canonical answer URL. Answers are scored on ten dimensions. Live results are attached only to the "
        "questions that were actually asked of a live engine."
    )
    disclaimers: List[str] = Field(default_factory=lambda: [
        "On-site coverage shows whether the site answers a question. It is not search or AI visibility.",
        "FAQ, Q&A and HowTo schema do not guarantee enhanced results; search engines decide how results are shown, "
        "and structured data must match visible content.",
        "Factual accuracy is checked against the site's own evidence. External fact-checking is not performed.",
    ])
    sources: Dict[str, Dict[str, Any]] = Field(default_factory=dict)
    questions: List[QuestionRecord] = Field(default_factory=list)
    duplicates_consolidated: int = 0
    intent_distribution: Dict[str, int] = Field(default_factory=dict)
    metrics: Dict[str, Dict[str, Any]] = Field(default_factory=dict)
    prioritized_gaps: List[Dict[str, Any]] = Field(default_factory=list)
    heading_issues: List[Dict[str, Any]] = Field(default_factory=list)
    comparison: Optional[Dict[str, Any]] = None
    template_only: bool = False


# --------------------------------------------------------------------------- #
# Text helpers
# --------------------------------------------------------------------------- #

def _get(obj: Any, key: str, default: Any = None) -> Any:
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip())


def _stem(word: str) -> str:
    for suf in ("ings", "ing", "ies", "es", "s"):
        if len(word) > 4 and word.endswith(suf):
            return word[: -len(suf)] + ("y" if suf == "ies" else "")
    return word


def focus_terms(text: str) -> set:
    return {_stem(w) for w in re.findall(r"[a-z0-9][a-z0-9+#.-]*", (text or "").lower()) if w not in _STOP and len(w) > 2}


def _overlap(question: str, text: str) -> float:
    q = focus_terms(question)
    if not q:
        return 0.0
    return len(q & focus_terms(text)) / len(q)


def _jaccard(a: str, b: str) -> float:
    ta, tb = focus_terms(a), focus_terms(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def is_question(text: str) -> bool:
    t = _norm(text)
    return 3 <= len(t.split()) <= 25 and (t.endswith("?") or bool(_QUESTION_START.match(t)))


def _sentences(text: str) -> List[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text or "") if s.strip()]


def _syllables(word: str) -> int:
    w = re.sub(r"[^a-z]", "", word.lower())
    if not w:
        return 0
    groups = re.findall(r"[aeiouy]+", w)
    n = len(groups) - (1 if w.endswith("e") and len(groups) > 1 else 0)
    return max(1, n)


def flesch_reading_ease(text: str) -> Optional[float]:
    words = re.findall(r"[A-Za-z']+", text or "")
    sents = _sentences(text) or ([text] if text else [])
    if len(words) < 8 or not sents:
        return None
    syl = sum(_syllables(w) for w in words)
    return round(206.835 - 1.015 * (len(words) / len(sents)) - 84.6 * (syl / len(words)), 1)


# --------------------------------------------------------------------------- #
# Classification
# --------------------------------------------------------------------------- #

_INTENT_RULES: List[Tuple[str, re.Pattern]] = [
    ("comparative", re.compile(r"\b(?:vs\.?|versus|compare[ds]?|comparison|alternatives?\s+to|better\s+than|(?:more|less)\s+\w+\s+than|cheaper\s+than|difference\s+between|or\s+in-house)\b", re.I)),
    ("troubleshooting", re.compile(r"\b(?:fix|solve|troubleshoot|error|fail(?:ed|ure|ing|s)?|not\s+working|broken|issue|problem|outage|recover)\b", re.I)),
    ("navigational", re.compile(r"\b(?:where\s+(?:is|can\s+i\s+find|do\s+i\s+find)|log\s?in|sign\s?in\s+page|contact\s+page|official\s+(?:site|website)|careers\s+page|address\s+of)\b", re.I)),
    ("transactional", re.compile(r"\b(?:how\s+(?:can|do)\s+(?:i|we)\s+(?:buy|hire|book|order|subscribe|sign\s+up|get\s+started|start|contact|schedule|request|engage|work\s+with)|buy|hire|book\s+a|order|subscribe|sign\s+up|free\s+trial|request\s+a\s+(?:quote|demo)|get\s+a\s+quote|schedule\s+a)\b", re.I)),
    ("commercial", re.compile(r"\b(?:best|top|which\s+\w+(?:\s+\w+)?\s+(?:company|companies|agency|agencies|provider|providers|tool|tools|vendor|vendors|platform|firm)|cost|costs|price|prices|pricing|how\s+much|reviews?|worth\s+it|recommended|affordable|cheapest|plans?)\b", re.I)),
]


def classify_intent(question: str) -> Tuple[str, float]:
    for intent, rx in _INTENT_RULES:
        if rx.search(question or ""):
            return intent, 0.9
    return "informational", 0.6 if not re.match(r"^(?:what|why|how\s+does|how\s+do|who|when)\b", question or "", re.I) else 0.85


_AUDIENCE_RX = re.compile(r"\bfor\s+((?:small|mid-?sized?|large|growing|early-stage)?\s*(?:businesses|startups|enterprises?|"
                          r"teams|developers|agencies|retailers|schools|hospitals|clinics|founders|marketers|ecommerce\s+stores))\b", re.I)


def detect_audience(question: str, default: str = "") -> str:
    m = _AUDIENCE_RX.search(question or "")
    if m:
        return _norm(m.group(1)).lower()
    return (default or "general buyer").strip() or "general buyer"


# --------------------------------------------------------------------------- #
# Answer location and quality
# --------------------------------------------------------------------------- #

def _page_sections(page: Any) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for s in _get(page, "sections", None) or []:
        body = _norm(_get(s, "body_text", "") or "")
        items = [str(x) for x in (_get(s, "list_items", None) or [])]
        out.append({
            "heading": _norm(_get(s, "heading_text", "") or ""),
            "body": body,
            "lists": items,
            "tables": len(_get(s, "tables", None) or []),
            "role": _get(s, "section_role", "body"),
        })
    if not out:
        # No DOM sections: treat each blank-line paragraph as a headless passage.
        for block in re.split(r"\n\s*\n", _get(page, "body_text", "") or ""):
            body = _norm(block)
            if len(body.split()) >= 8:
                out.append({"heading": "", "body": body, "lists": [], "tables": 0, "role": "body"})
    return out


def _element_present(element: str, answer: str, section: Dict[str, Any], page: Any, question: str) -> bool:
    low = (answer or "").lower()
    if element == "definition":
        return bool(re.search(r"\b(?:is|are|means|refers\s+to|describes|consists\s+of)\b", low))
    if element == "example_or_scope":
        return bool(re.search(r"\b(?:for\s+example|such\s+as|including|includes|e\.g\.|like)\b", low)) or len(section["lists"]) >= 2
    if element == "options_or_criteria":
        return len(section["lists"]) >= 2 or bool(re.search(r"\b(?:depends\s+on|consider|criteria|factors|options)\b", low))
    if element == "price_or_model":
        return bool(re.search(r"(?:[$€£₹]\s?\d|\b\d+\s?(?:usd|eur|gbp|inr)\b|per\s+(?:month|hour|user|year)|pricing|fixed[- ]price|retainer|quote)", low))
    if element == "differentiator":
        return bool(re.search(r"\b(?:unlike|only|unique|specialis|specializ|focus(?:es)?\s+on|because)\b", low))
    if element in ("steps",):
        return len(section["lists"]) >= 2 or bool(re.search(r"\b(?:step\s+\d|first,|then\b|next,|finally)\b", low))
    if element in ("action_link", "destination_link"):
        links = [str(x).lower() for x in (_get(page, "internal_links", None) or [])]
        return bool(re.search(r"https?://|/[a-z0-9-]+", low)) or any(
            k in link for link in links for k in ("contact", "book", "demo", "quote", "pricing", "signup", "sign-up", "start"))
    if element == "prerequisites":
        return bool(re.search(r"\b(?:you\s+need|require[sd]?|before\s+you|prerequisite|have\s+ready)\b", low))
    if element == "both_options":
        parts = re.split(r"\b(?:vs\.?|versus|or|compared\s+to)\b", question, flags=re.I)
        return len(parts) >= 2 and all(_overlap(p, answer) >= 0.5 for p in parts[:2] if focus_terms(p))
    if element == "criteria":
        return bool(re.search(r"\b(?:cost|speed|control|quality|risk|scale|time|expertise|depends\s+on)\b", low))
    if element == "when_to_choose":
        return bool(re.search(r"\b(?:choose|best\s+when|better\s+(?:for|when)|if\s+you)\b", low))
    if element == "cause":
        return bool(re.search(r"\b(?:because|caused\s+by|due\s+to|usually|common\s+cause)\b", low))
    if element == "verification":
        return bool(re.search(r"\b(?:verify|confirm|check|test|should\s+now)\b", low))
    return False


def _freshness(page: Any, answer: str, current_year: int) -> Tuple[Optional[float], str]:
    headers = {str(k).lower(): v for k, v in (_get(page, "response_headers", None) or {}).items()}
    schema = str(_get(page, "raw_schema", None) or _get(page, "structured_data", None) or "")
    # Founding and "since" years describe history, not how current the answer is.
    history = re.compile(r"\b(?:since|founded|established|incorporated|started)\s+(?:in\s+)?(20\d{2})\b", re.I)
    historic = set(history.findall(answer or ""))
    years = [int(y) for y in re.findall(r"\b(20\d{2})\b", answer or "") if y not in historic]
    declared = "last-modified" in headers or "datemodified" in schema.lower()
    if years:
        newest = max(years)
        age = current_year - newest
        if age <= 1:
            return 100.0, f"answer cites {newest}"
        if age <= 3:
            return 60.0, f"newest year in the answer is {newest}"
        return 20.0, f"newest year in the answer is {newest}; may be out of date"
    if declared:
        return 70.0, "page declares a modification date; the answer itself has no date"
    return None, "no date in the answer or page metadata"


def score_answer(
    question: str,
    intent: str,
    answer: str,
    section: Dict[str, Any],
    page: Any,
    brand: str,
    *,
    contradicted: bool = False,
    current_year: int = 2026,
) -> Tuple[AnswerQuality, List[str]]:
    """Ten §5.3 dimensions, each 0-100 or None when it cannot be judged."""
    from app.geo.citation_passages import evaluate_passage_checks

    dims: Dict[str, Optional[float]] = {}
    notes: Dict[str, str] = {}
    sents = _sentences(answer)
    first = sents[0] if sents else answer
    first_words = len(first.split())

    # 1. Directness: the first sentence addresses the question.
    lead = _overlap(question, first)
    dims["directness"] = 100.0 if lead >= 0.4 and first_words <= 35 else 50.0 if lead >= 0.2 else 0.0
    notes["directness"] = f"first sentence covers {round(lead * 100)}% of the question's terms ({first_words} words)"

    # 2. Completeness: the elements this intent needs.
    expected = _EXPECTED_ELEMENTS.get(intent, [])
    present = [e for e in expected if _element_present(e, answer, section, page, question)]
    missing = [e for e in expected if e not in present]
    dims["completeness"] = round(len(present) / len(expected) * 100.0, 1) if expected else None
    notes["completeness"] = f"{len(present)} of {len(expected)} expected elements" + (f"; missing {', '.join(missing)}" if missing else "")

    checks, _cn, signals = evaluate_passage_checks(answer, brand, page_external_links=len(_get(page, "external_links", None) or []))

    # 3. Factual accuracy against first-party evidence.
    if contradicted:
        dims["factual_accuracy"] = 0.0
        notes["factual_accuracy"] = "contradicted by another page on the site"
    elif checks.get("factually_supported") is not None:
        dims["factual_accuracy"] = 100.0 if checks["factually_supported"] else 40.0
        notes["factual_accuracy"] = "claims carry a source" if checks["factually_supported"] else "claims have no supporting source"
    else:
        dims["factual_accuracy"] = None
        notes["factual_accuracy"] = "no checkable claim"

    # 4. Clarity: sentence length and vague language.
    from app.geo.citation_passages import FLUFF_TERMS
    avg_len = (len(answer.split()) / len(sents)) if sents else len(answer.split())
    fluff = [f for f in FLUFF_TERMS if f in answer.lower()]
    clarity = 100.0 - max(0.0, avg_len - 22.0) * 3.0 - len(fluff) * 15.0
    dims["clarity"] = round(max(0.0, min(100.0, clarity)), 1)
    notes["clarity"] = f"{round(avg_len)} words per sentence; {len(fluff)} vague term(s)"

    # 5. Readability: Flesch reading ease, clamped to 0-100.
    fre = flesch_reading_ease(answer)
    # Flesch 60+ (plain English) = 100; 10 or below (very hard) = 0; linear between.
    dims["readability"] = None if fre is None else round(max(0.0, min(100.0, (fre - 10.0) / 50.0 * 100.0)), 1)
    notes["readability"] = "too short to measure" if fre is None else f"Flesch reading ease {fre}"

    # 6. Specificity.
    dims["specificity"] = 100.0 if checks.get("specific_claim") else (50.0 if signals else 0.0)
    notes["specificity"] = f"{len(signals)} specific detail(s)"

    # 7. Evidence quality.
    ev = [checks.get("factually_supported"), checks.get("sources_linked")]
    ev = [x for x in ev if x is not None]
    dims["evidence_quality"] = round(sum(1 for x in ev if x) / len(ev) * 100.0, 1) if ev else None
    notes["evidence_quality"] = "no claim that needs evidence" if not ev else "attribution and linked source checked"

    # 8. Freshness.
    dims["freshness"], notes["freshness"] = _freshness(page, answer, current_year)

    # 9. Question alignment: the whole answer covers the question's terms.
    align = _overlap(question, (section.get("heading") or "") + " " + answer)
    dims["question_alignment"] = round(min(1.0, align / 0.7) * 100.0, 1)
    notes["question_alignment"] = f"{round(align * 100)}% of the question's terms appear in the heading and answer"

    # 10. Extractability.
    wc = len(answer.split())
    under_heading = bool(section.get("heading")) and _overlap(question, section["heading"]) >= 0.5
    extract = sum([bool(checks.get("self_contained")), 25 <= wc <= 160, under_heading, bool(checks.get("quotable"))])
    dims["extractability"] = extract * 25.0
    notes["extractability"] = (f"{'under a matching heading; ' if under_heading else ''}{wc} words; "
                               f"{'self-contained' if checks.get('self_contained') else 'depends on other text'}")

    vals = [v for v in dims.values() if v is not None]
    return AnswerQuality(dimensions=dims, notes=notes, score=round(sum(vals) / len(vals), 1) if vals else None), missing


def assess_schema(page: Any, question: str) -> SchemaAssessment:
    blob = _get(page, "raw_schema", None) or _get(page, "structured_data", None) or []
    nodes: List[Dict[str, Any]] = []
    for item in blob if isinstance(blob, list) else [blob]:
        if isinstance(item, dict):
            graph = item.get("@graph")
            nodes.extend([g for g in graph if isinstance(g, dict)] if isinstance(graph, list) else [item])
    types: List[str] = []
    for n in nodes:
        t = n.get("@type")
        types.extend([str(x) for x in t] if isinstance(t, list) else [str(t)] if t else [])
    tset = set(types)
    a = SchemaAssessment(types=sorted(tset))
    a.faq_or_qa_schema = bool(tset & {"FAQPage", "QAPage"})
    if a.faq_or_qa_schema:
        names = []
        for n in nodes:
            ents = n.get("mainEntity")
            for e in ents if isinstance(ents, list) else [ents] if ents else []:
                if isinstance(e, dict) and e.get("name"):
                    names.append(str(e["name"]))
        visible = " ".join([_get(page, "body_text", "") or ""] + [s["heading"] for s in _page_sections(page)]).lower()
        matched = [n for n in names if _norm(n).lower()[:60] in visible]
        a.faq_schema_matches_visible = bool(names) and len(matched) == len(names)
        if names and not a.faq_schema_matches_visible:
            a.notes.append(f"{len(names) - len(matched)} schema question(s) are not visible on the page")
    a.howto_schema = "HowTo" in tset
    a.offering_schema = bool(tset & {"Service", "Product", "SoftwareApplication", "Offer"})
    a.organization_schema = bool(tset & {"Organization", "LocalBusiness", "Corporation"})
    a.breadcrumb_schema = "BreadcrumbList" in tset
    a.author_and_dates = any(n.get("author") and (n.get("datePublished") or n.get("dateModified")) for n in nodes)
    status = str(_get(page, "canonical_status", "") or "").lower()
    a.canonical_is_self = None if not status else status in ("self", "none")
    return a


# --------------------------------------------------------------------------- #
# Universe building
# --------------------------------------------------------------------------- #

def _collect(
    pages: Sequence[Any],
    brand: str,
    offering: Sequence[str],
    question_graph: Any,
    search_queries: Sequence[Dict[str, Any]],
    external: Dict[str, Sequence[str]],
) -> Tuple[List[Tuple[str, str, Optional[str]]], Dict[str, Dict[str, Any]], List[Dict[str, Any]]]:
    raw: List[Tuple[str, str, Optional[str]]] = []  # (question, source, url)
    status: Dict[str, Dict[str, Any]] = {k: {"label": v[0], "status": "NOT_CONNECTED", "questions": 0} for k, v in SOURCES.items()}
    heading_issues: List[Dict[str, Any]] = []

    def add(q: str, src: str, url: Optional[str] = None) -> None:
        q = _norm(q)
        if q:
            q = q[0].upper() + q[1:]
            raw.append((q if q.endswith("?") else q + "?" if _QUESTION_START.match(q) else q, src, url))
            status[src]["questions"] += 1

    status["site_headings"]["status"] = "OBSERVED" if pages else "NOT_CONNECTED"
    status["faq_schema"]["status"] = "OBSERVED" if pages else "NOT_CONNECTED"
    for page in pages:
        url = _get(page, "url", "")
        headings = list(_get(page, "h1", None) or []) + list(_get(page, "h2", None) or []) + list(_get(page, "h3", None) or [])
        sections = _page_sections(page)
        for h in headings:
            text = _norm(str(h))
            looks_like = text.endswith("?") or bool(re.match(r"^(?:let'?s|lets|ready\s+to|want\s+to|need\s+)", text, re.I))
            if is_question(text):
                add(text, "site_headings", url)
            if looks_like or is_question(text):
                sec = next((s for s in sections if s["heading"].lower() == text.lower()), None)
                words = len((sec or {}).get("body", "").split())
                if not is_question(text) or words < 15:
                    heading_issues.append({
                        "url": url, "heading": text,
                        "issue": ("question-like heading that does not state a question" if not is_question(text)
                                  else "question heading with no answer passage beneath it"),
                        "answer_words": words,
                    })
        for item in _get(page, "raw_schema", None) or _get(page, "structured_data", None) or []:
            nodes = item.get("@graph") if isinstance(item, dict) and isinstance(item.get("@graph"), list) else [item]
            for n in nodes:
                if isinstance(n, dict) and str(n.get("@type")) in ("FAQPage", "QAPage"):
                    ents = n.get("mainEntity")
                    for e in ents if isinstance(ents, list) else [ents] if ents else []:
                        if isinstance(e, dict) and e.get("name"):
                            add(str(e["name"]), "faq_schema", url)

    if offering:
        status["offering"]["status"] = "OBSERVED"
        for item in offering[:12]:
            name = _norm(str(item))
            if not name:
                continue
            add(f"What is {name}?", "offering")
            add(f"How much does {name} from {brand} cost?", "offering")
            add(f"How can I hire {brand} for {name}?", "offering")

    if search_queries:
        status["search_console"]["status"] = "OBSERVED"
        for row in search_queries:
            q = _norm(str(_get(row, "query", "") or ""))
            if is_question(q) or len(q.split()) >= 4:
                add(q, "search_console", _get(row, "page") or _get(row, "target_page"))

    for key in ("search_suggestions", "support", "sales_objections", "competitor_faqs", "industry", "customer_research"):
        items = list(external.get(key) or [])
        if items:
            status[key]["status"] = "OBSERVED"
            for q in items:
                add(str(q), key)

    graph_qs = list(_get(question_graph, "questions", None) or [])
    if graph_qs:
        status["buyer_graph"]["status"] = "OBSERVED"
        for q in graph_qs:
            add(str(_get(q, "question", "") or ""), "buyer_graph", _get(q, "evidence_url"))
    return raw, status, heading_issues


def consolidate(raw: List[Tuple[str, str, Optional[str]]], threshold: float = 0.6) -> Tuple[List[Dict[str, Any]], int]:
    """Merge near-duplicate questions; the variant from the strongest source leads."""
    clusters: List[Dict[str, Any]] = []
    merged = 0
    for q, src, url in raw:
        target = next((c for c in clusters if _jaccard(c["question"], q) >= threshold
                       or _norm(c["question"]).lower() == _norm(q).lower()), None)
        if target is None:
            clusters.append({"question": q, "sources": [src], "variants": [], "urls": [u for u in [url] if u]})
            continue
        merged += 1
        if q.lower() != target["question"].lower() and q not in target["variants"]:
            target["variants"].append(q)
        if src not in target["sources"]:
            target["sources"].append(src)
        if url and url not in target["urls"]:
            target["urls"].append(url)
        if SOURCES[src][1] > SOURCES[target["sources"][0]][1]:
            # A stronger demand source (e.g. Search Console) supplies the leading wording.
            target["variants"].append(target["question"])
            target["question"] = q
            target["sources"].insert(0, target["sources"].pop(target["sources"].index(src)))
    return clusters, merged


def _business_value(intent: str, sources: Sequence[str], question: str, offering: Sequence[str], impressions: int = 0) -> float:
    demand = max(SOURCES[s][1] for s in sources) if sources else 0.5
    value = _INTENT_VALUE.get(intent, 0.5) * 0.6 + demand * 0.4
    if any(_overlap(o, question) >= 0.5 for o in offering):
        value += 0.1
    if len(sources) > 1:
        value += 0.05 * min(len(sources) - 1, 3)
    if impressions:
        value += min(0.15, math.log10(impressions + 1) * 0.04)
    return round(min(1.0, value) * 100.0, 1)


# --------------------------------------------------------------------------- #
# Main entry
# --------------------------------------------------------------------------- #

def build_question_intelligence(
    pages: Sequence[Any],
    *,
    brand: str = "",
    profile: Any = None,
    question_graph: Any = None,
    search_queries: Optional[Sequence[Dict[str, Any]]] = None,
    external_sources: Optional[Dict[str, Sequence[str]]] = None,
    competitor_faqs: Optional[Dict[str, Sequence[str]]] = None,
    query_log: Optional[Sequence[Dict[str, Any]]] = None,
    referral: Any = None,
    previous: Optional[Dict[str, Any]] = None,
    max_questions: int = 120,
    current_year: int = 2026,
) -> AeoQuestionIntelligence:
    pages = [p for p in (pages or []) if _get(p, "url")]
    offering = [str(x) for x in (list(_get(profile, "services", None) or []) + list(_get(profile, "products", None) or [])) if x]
    default_audience = str(_get(profile, "target_audience", "") or "")
    external = dict(external_sources or {})
    comp_faqs = {k: list(v) for k, v in (competitor_faqs or {}).items() if v}
    if comp_faqs:
        external["competitor_faqs"] = [q for qs in comp_faqs.values() for q in qs]
    gsc = list(search_queries or [])

    raw, source_status, heading_issues = _collect(pages, brand or "the company", offering, question_graph, gsc, external)
    clusters, merged = consolidate(raw)
    clusters = clusters[:max_questions]

    # Cross-page contradiction set, so an answer contradicted elsewhere loses accuracy.
    from app.geo.citation_passages import find_contradictions
    all_sections = [(f"{_get(p, 'url')}#{i}", s["body"]) for p in pages for i, s in enumerate(_page_sections(p)) if s["body"]]
    contradicted_ids, _records = find_contradictions(all_sections)

    gsc_by_q = {_norm(str(_get(r, "query", ""))).lower().rstrip("?"): r for r in gsc}
    records: List[QuestionRecord] = []
    for idx, c in enumerate(clusters, start=1):
        q = c["question"]
        intent, conf = classify_intent(q)
        rec = QuestionRecord(
            question_id=f"Q-{hashlib.sha1(_norm(q).lower().encode()).hexdigest()[:8]}",
            question=q, sources=c["sources"], merged_variants=c["variants"],
            intent=intent, intent_confidence=conf,
            audience=detect_audience(q, default_audience),
            expected_answer=list(_EXPECTED_ELEMENTS.get(intent, [])),
        )

        # Locate the best answer across all pages.
        best: Optional[Tuple[float, Any, Dict[str, Any], str]] = None
        candidates: List[Tuple[float, str]] = []
        for page in pages:
            for i, sec in enumerate(_page_sections(page)):
                body = sec["body"] or " ".join(sec["lists"])
                if not body:
                    continue
                head_match = _overlap(q, sec["heading"]) if sec["heading"] else 0.0
                body_match = _overlap(q, body)
                score = head_match * 0.6 + body_match * 0.4
                if score >= 0.35:
                    candidates.append((score, _get(page, "url")))
                if best is None or score > best[0]:
                    best = (score, page, sec, f"{_get(page, 'url')}#{i}")
        if best and best[0] >= 0.35:
            score, page, sec, sec_id = best
            answer = sec["body"] or "; ".join(sec["lists"])
            quality, missing = score_answer(q, intent, answer, sec, page, brand,
                                            contradicted=sec_id in contradicted_ids, current_year=current_year)
            rec.canonical_url = _get(page, "url")
            rec.canonical_reason = (f"heading “{sec['heading']}” matches the question" if sec["heading"] and _overlap(q, sec["heading"]) >= 0.5
                                    else "best-matching passage on the site")
            rec.competing_urls = sorted({u for s, u in candidates if u != rec.canonical_url and s >= score - 0.1})
            rec.answer_heading = sec["heading"] or None
            rec.existing_answer = answer[:600]
            rec.quality = quality
            rec.missing_information = missing
            rec.supporting_evidence = [f"{rec.canonical_url}: “{answer[:160]}”"]
            rec.answer_schema = assess_schema(page, q)
            dims = quality.dimensions
            covered = (dims.get("directness") or 0) >= 50 and (dims.get("question_alignment") or 0) >= 60 and (
                dims.get("completeness") is None or dims["completeness"] >= 50)
            rec.status = "COVERED" if covered else "PARTIAL"
        else:
            rec.missing_information = list(rec.expected_answer)

        # Competitor coverage: only when a competitor FAQ source was supplied.
        if comp_faqs:
            rec.competitor_coverage = sorted(name for name, qs in comp_faqs.items() if any(_jaccard(q, x) >= 0.5 for x in qs))

        # Search-result visibility: only from Search Console rows for this question.
        row = gsc_by_q.get(_norm(q).lower().rstrip("?"))
        if row is not None:
            rec.search_visibility = {
                "source": "search_console",
                "position": _get(row, "position") or _get(row, "current_position"),
                "impressions": _get(row, "impressions") or _get(row, "monthly_impressions"),
                "clicks": _get(row, "clicks") or _get(row, "monthly_clicks"),
                "page": _get(row, "page") or _get(row, "target_page"),
            }

        impressions = int((rec.search_visibility or {}).get("impressions") or 0)
        rec.business_value = _business_value(intent, rec.sources, q, offering, impressions)
        records.append(rec)

    _attach_live(records, query_log or [], pages, brand)

    gaps = sorted([r for r in records if r.status != "COVERED"],
                  key=lambda r: -(r.business_value * (1.0 if r.status == "UNANSWERED" else 0.6)))
    for rank, r in enumerate(gaps, start=1):
        r.gap_priority = rank

    out = AeoQuestionIntelligence(
        sources=source_status,
        questions=records,
        duplicates_consolidated=merged,
        intent_distribution={i: sum(1 for r in records if r.intent == i) for i in INTENTS},
        heading_issues=heading_issues,
        prioritized_gaps=[{"rank": r.gap_priority, "question_id": r.question_id, "question": r.question,
                           "intent": r.intent, "status": r.status, "business_value": r.business_value,
                           "missing": r.missing_information, "sources": r.sources} for r in gaps[:25]],
    )
    real = [k for k, v in source_status.items() if v["status"] == "OBSERVED" and k != "buyer_graph" and v["questions"] > 0]
    out.template_only = not real
    out.metrics = _metrics(records, referral)
    out.comparison = compare_runs(previous, out) if previous else None
    return out


def _attach_live(records: List[QuestionRecord], log: Sequence[Dict[str, Any]], pages: Sequence[Any], brand: str) -> None:
    """Attach live answers to questions that were asked verbatim (or near-verbatim)."""
    from app.geo.live_visibility_metrics import _host, _norm_url, page_supports_answer

    texts = {_norm_url(_get(p, "url")): (_get(p, "body_text", "") or " ".join(
        f"{x['heading']} {x['body']} {' '.join(x['lists'])}" for x in _page_sections(p))) for p in pages}
    site = _host(_get(pages[0], "url")) if pages else ""
    for rec in records:
        rows = [r for r in log if r.get("query") and (
            _norm(str(r["query"])).lower().rstrip("?") == _norm(rec.question).lower().rstrip("?")
            or _jaccard(str(r["query"]), rec.question) >= 0.85)]
        if not rows:
            continue
        rec.live_status = "TESTED"
        for r in rows:
            first_party = [u for u in (r.get("citations") or []) if site and (_host(u) == site or _host(u).endswith("." + site))]
            cited = first_party[0] if first_party else None
            correct = None
            if cited and _norm_url(cited) in texts:
                correct = page_supports_answer(r.get("answer") or "", brand, texts[_norm_url(cited)])
            rec.live_answers.append(LiveAnswer(
                engine=str(r.get("engine") or r.get("engine_id") or ""),
                timestamp=r.get("timestamp"),
                answer_excerpt=(r.get("answer") or "")[:400],
                answer_sha256=r.get("answer_sha256") or "",
                site_appears=bool(r.get("brand_mentioned") or r.get("brand_cited")),
                cited_page=cited,
                cited_page_is_canonical=(None if not cited or not rec.canonical_url
                                         else _norm_url(cited) == _norm_url(rec.canonical_url)),
                correct=correct,
                competitors_mentioned=list(r.get("competitors_mentioned") or []),
            ))


def _pct(n: int, d: int) -> Optional[float]:
    return round(n / d * 100.0, 1) if d else None


def _metrics(records: List[QuestionRecord], referral: Any) -> Dict[str, Dict[str, Any]]:
    """Six visibility metrics, each with its own denominator and source (§5.5)."""
    total = len(records)
    covered = sum(1 for r in records if r.status == "COVERED")
    with_gsc = [r for r in records if r.search_visibility]
    gsc_visible = [r for r in with_gsc if (r.search_visibility.get("position") or 99) <= 10]
    tested = [r for r in records if r.live_status == "TESTED"]
    answers = [a for r in tested for a in r.live_answers]
    cited = [a for a in answers if a.cited_page]
    judged = [a for a in cited if a.correct is not None]
    ref_status = str(_get(referral, "status", "") or "").upper()
    sessions = _get(referral, "ai_sessions") or _get(referral, "sessions")
    return {
        "on_site_coverage": {"value_pct": _pct(covered, total), "basis": f"{covered} of {total} questions answered on the site",
                             "source": "crawl"},
        "search_result_visibility": {"value_pct": _pct(len(gsc_visible), len(with_gsc)) if with_gsc else None,
                                     "basis": (f"{len(gsc_visible)} of {len(with_gsc)} questions with Search Console data rank in the top 10"
                                               if with_gsc else "no Search Console query matches a question"),
                                     "source": "search_console"},
        "ai_answer_visibility": {"value_pct": _pct(sum(1 for a in answers if a.site_appears), len(answers)) if answers else None,
                                 "basis": (f"{len(answers)} live answer(s) to {len(tested)} question(s)" if answers
                                           else "no question was asked of a live engine"),
                                 "source": "live_engine"},
        "citation_presence": {"value_pct": _pct(len(cited), len(answers)) if answers else None,
                              "basis": f"{len(cited)} answer(s) cite a first-party page" if answers else "not tested",
                              "source": "live_engine"},
        "citation_correctness": {"value_pct": _pct(sum(1 for a in judged if a.correct), len(judged)) if judged else None,
                                 "basis": f"{len(judged)} cited page(s) checked against the crawled text" if judged else "no cited page could be checked",
                                 "source": "live_engine + crawl"},
        "referral_traffic": {"value": sessions if ref_status in ("MEASURED", "CONNECTED") else None,
                             "basis": "AI referral sessions from analytics" if ref_status in ("MEASURED", "CONNECTED") else "analytics connector not measured",
                             "source": "analytics"},
    }


def snapshot(intel: AeoQuestionIntelligence) -> Dict[str, Any]:
    """A compact per-question state for run-to-run comparison."""
    return {r.question_id: {"question": r.question, "status": r.status, "canonical_url": r.canonical_url,
                            "quality": r.quality.score if r.quality else None} for r in intel.questions}


def compare_runs(previous: Dict[str, Any], current: AeoQuestionIntelligence) -> Dict[str, Any]:
    prev = previous.get("questions_snapshot") if "questions_snapshot" in previous else previous
    now = snapshot(current)
    common = set(prev) & set(now)
    newly_covered = [now[q]["question"] for q in common if prev[q]["status"] != "COVERED" and now[q]["status"] == "COVERED"]
    lost = [now[q]["question"] for q in common if prev[q]["status"] == "COVERED" and now[q]["status"] != "COVERED"]
    moved = [now[q]["question"] for q in common if prev[q].get("canonical_url") and now[q].get("canonical_url")
             and prev[q]["canonical_url"] != now[q]["canonical_url"]]
    prev_cov = _pct(sum(1 for v in prev.values() if v["status"] == "COVERED"), len(prev))
    return {
        "comparable_questions": len(common),
        "new_questions": len(set(now) - set(prev)),
        "dropped_questions": len(set(prev) - set(now)),
        "newly_covered": newly_covered[:20],
        "lost_coverage": lost[:20],
        "canonical_url_changed": moved[:20],
        "previous_coverage_pct": prev_cov,
        "current_coverage_pct": current.metrics.get("on_site_coverage", {}).get("value_pct"),
    }


# --------------------------------------------------------------------------- #
# History (§5.6: question coverage comparable across runs)
# --------------------------------------------------------------------------- #

QUESTION_SNAPSHOT_VERSION = "aeo-question-coverage-v1"


def load_previous_snapshot(domain: str) -> Optional[Dict[str, Any]]:
    try:
        from app.aeo.analytics_history import aeo_analytics_history_store
        rows = [r for r in aeo_analytics_history_store.get_domain_history(domain, limit=500)
                if r.get("formula_version") == QUESTION_SNAPSHOT_VERSION]
    except Exception:
        return None
    return rows[-1]["scorecard"] if rows else None


def record_question_snapshot(analysis_id: str, domain: str, intel: AeoQuestionIntelligence) -> bool:
    try:
        from app.aeo.analytics_history import aeo_analytics_history_store
        return aeo_analytics_history_store.record_snapshot(
            f"{analysis_id}:questions", domain, {"questions_snapshot": snapshot(intel)},
            formula_version=QUESTION_SNAPSHOT_VERSION,
        )
    except Exception:
        return False


_INTENT_TO_BENCHMARK = {"informational": "services", "commercial": "commercial", "transactional": "high_intent",
                        "navigational": "entity", "comparative": "comparative", "troubleshooting": "problem"}


def live_test_selection(intel: AeoQuestionIntelligence, limit: int = 8) -> List[Dict[str, str]]:
    """The priority questions to ask live engines verbatim: highest business value first,
    excluding template-only questions (they say nothing about real demand)."""
    pool = [q for q in intel.questions if q.sources and q.sources != ["buyer_graph"]]
    pool.sort(key=lambda q: -q.business_value)
    return [{"question_id": q.question_id, "question": q.question, "intent": q.intent,
             "category": _INTENT_TO_BENCHMARK.get(q.intent, "services")} for q in pool[:limit]]


# --------------------------------------------------------------------------- #
# AEO-01 (deterministic): question headings without a canonical answer
# --------------------------------------------------------------------------- #

def heading_findings(intel: AeoQuestionIntelligence) -> List[Any]:
    """One finding per issue type, with every affected heading as evidence.

    A question heading is a promise of an answer. When the page does not deliver
    one, the fix is either a real answer under the heading or a link to the page
    that already answers it (its canonical answer URL, when one exists).
    """
    from app.domain.enums import Category, EvidenceClass, RubricConfidence, Severity
    from app.domain.models import Finding, FindingEvidence

    by_q = {_norm(r.question).lower().rstrip("?"): r for r in intel.questions}
    groups: Dict[str, List[Dict[str, Any]]] = {}
    for issue in intel.heading_issues:
        groups.setdefault(issue["issue"], []).append(issue)
    findings: List[Any] = []
    for issue_type, items in groups.items():
        evidence = []
        mapping = []
        for it in items[:10]:
            rec = by_q.get(_norm(it["heading"]).lower().rstrip("?"))
            elsewhere = rec.canonical_url if rec and rec.canonical_url and rec.canonical_url != it["url"] else None
            mapping.append(f"“{it['heading']}” on {it['url']}" + (f" → answered at {elsewhere}" if elsewhere else " → no page answers it"))
            evidence.append(FindingEvidence(
                url=it["url"], element="heading", value=it["heading"],
                snippet=f"{it['answer_words']} word(s) beneath the heading" + (f"; canonical answer: {elsewhere}" if elsewhere else ""),
                source="crawl", evidence_class=EvidenceClass.OBSERVED, evidence_subtype="DOM",
            ))
        not_question = issue_type.startswith("question-like")
        findings.append(Finding(
            finding_id=f"aeo_question_heading_{'not_question' if not_question else 'no_answer'}",
            category=Category.AI_SEARCH,
            severity=Severity.MEDIUM,
            title=("Question-like heading that names no question or canonical answer URL" if not_question
                   else "Question heading without a canonical answer"),
            description=("; ".join(mapping)),
            recommendation=(
                "Rewrite the heading as the buyer question it stands for and answer it directly beneath, or link it to "
                "the page that answers it. Keep one canonical answer URL per question."
            ),
            why_it_matters=("Answer engines extract the passage under a question heading. A heading with no answer, "
                            "or an answer spread over several pages, leaves them nothing reliable to quote."),
            validation_criteria="Each question heading is followed by a direct answer of at least 25 words, or links to the one canonical answer URL.",
            evidence=evidence,
            evidence_refs=["aeo_question_intelligence"],
            rule_id="aeo_question_heading",
            confidence=0.9,
            confidence_rubric=RubricConfidence.VERIFIED,
            evidence_class=EvidenceClass.OBSERVED,
            evidence_subtype="DOM",
            impact=5, effort=2, priority=6,
        ))
    return findings
