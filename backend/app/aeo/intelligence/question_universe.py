"""
Question Universe Intelligence — Demand-Driven Question Discovery

Discovers real user questions from live demand & first-party signals:
1. Live Search Autocomplete (Google Suggest API)
2. Live People Also Ask (Serper / DataForSEO when configured)
3. Live Community / Forum Question Mining (Reddit search JSON)
4. Search Console Query Semantic Clustering (via SemanticQuestionClusterer)
5. Observed Site FAQ sections & headings
6. Customer Support tickets

Never fabricates demand volume. Every question records its exact `origin_stream`
and `has_verified_demand` flag.
"""
from __future__ import annotations

import os
import re
from enum import Enum
from typing import Any, Dict, List, Optional
from urllib.parse import quote_plus

import httpx
from pydantic import BaseModel, Field

from app.aeo.semantic_quality import SemanticQuestionClusterer


class QuestionIntent(str, Enum):
    INFORMATIONAL = "INFORMATIONAL"
    NAVIGATIONAL = "NAVIGATIONAL"
    COMMERCIAL = "COMMERCIAL"
    TRANSACTIONAL = "TRANSACTIONAL"
    COMPARISON = "COMPARISON"
    TROUBLESHOOTING = "TROUBLESHOOTING"
    LOCAL = "LOCAL"
    RECOMMENDATION = "RECOMMENDATION"
    DEFINITION = "DEFINITION"
    TRUST_CREDIBILITY = "TRUST_CREDIBILITY"
    PRICING_POLICY = "PRICING_POLICY"
    CONVERSATIONAL_FOLLOWUP = "CONVERSATIONAL_FOLLOWUP"


class FunnelStage(str, Enum):
    TOP_OF_FUNNEL = "TOP_OF_FUNNEL"
    MID_FUNNEL = "MID_FUNNEL"
    BOTTOM_OF_FUNNEL = "BOTTOM_OF_FUNNEL"


class BusinessImportance(str, Enum):
    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"


class QuestionOriginStream(str, Enum):
    WEBSITE_CONTENT = "WEBSITE_CONTENT"
    PRODUCT_CATALOG = "PRODUCT_CATALOG"
    FAQ_SECTION = "FAQ_SECTION"
    SEARCH_CONSOLE = "SEARCH_CONSOLE"
    CUSTOMER_SUPPORT = "CUSTOMER_SUPPORT"
    SEARCH_SUGGESTIONS = "SEARCH_SUGGESTIONS"
    PEOPLE_ALSO_ASK = "PEOPLE_ALSO_ASK"
    COMMUNITY_FORUM = "COMMUNITY_FORUM"
    COMPETITOR_THEMES = "COMPETITOR_THEMES"
    INDUSTRY_GLOSSARY = "INDUSTRY_GLOSSARY"
    CONVERSATIONAL_PROMPT = "CONVERSATIONAL_PROMPT"
    REGIONAL_MULTILINGUAL = "REGIONAL_MULTILINGUAL"


class BusinessQuestion(BaseModel):
    question_id: str
    question_text: str
    intent: QuestionIntent
    topic_cluster: str
    audience_persona: str
    funnel_stage: FunnelStage
    business_importance: BusinessImportance
    geographic_relevance: str
    required_evidence_type: str  # PRICING_DATA, INGREDIENT_LIST, POLICY_TERMS, CLINICAL_TRIAL, GENERAL_EVIDENCE
    origin_stream: QuestionOriginStream
    target_page_url: Optional[str] = None
    priority_score: float = 75.0
    has_verified_demand: bool = False
    entity_name: Optional[str] = None
    entity_type: Optional[str] = None  # "product" | "category" | "brand"
    question_category: Optional[str] = None


def compute_question_priority(
    intent: QuestionIntent,
    importance: BusinessImportance,
    has_evidence: bool = True,
    is_commercial: bool = False,
    *,
    demand_evidence: Optional[float] = None,
    brand_relevance: Optional[float] = None,
    business_importance_score: Optional[float] = None,
    content_gap: Optional[float] = None,
    competitive_opportunity: Optional[float] = None,
    ai_visibility_opportunity: Optional[float] = None,
) -> float:
    """Enterprise 6-signal prioritization: P = 0.25D + 0.20R + 0.20B + 0.15G + 0.10C + 0.10O.

    When explicit 0-100 signals are supplied, only measured components are weighted
    (re-normalized over measured weights so missing signals are never silently zeroed).
    Falls back to intent/importance heuristics when called with legacy arguments.
    """
    explicit_signals = [
        (0.25, demand_evidence),
        (0.20, brand_relevance),
        (0.20, business_importance_score),
        (0.15, content_gap),
        (0.10, competitive_opportunity),
        (0.10, ai_visibility_opportunity),
    ]
    measured = [(w, float(v)) for w, v in explicit_signals if v is not None]
    if measured:
        total_w = sum(w for w, _ in measured)
        return round(sum(w * max(0.0, min(100.0, v)) for w, v in measured) / total_w, 1)

    intent_weights = {
        QuestionIntent.TRANSACTIONAL: 100.0,
        QuestionIntent.PRICING_POLICY: 95.0,
        QuestionIntent.COMPARISON: 90.0,
        QuestionIntent.RECOMMENDATION: 88.0,
        QuestionIntent.COMMERCIAL: 85.0,
        QuestionIntent.TRUST_CREDIBILITY: 82.0,
        QuestionIntent.TROUBLESHOOTING: 78.0,
        QuestionIntent.LOCAL: 75.0,
        QuestionIntent.CONVERSATIONAL_FOLLOWUP: 70.0,
        QuestionIntent.INFORMATIONAL: 65.0,
        QuestionIntent.DEFINITION: 60.0,
        QuestionIntent.NAVIGATIONAL: 40.0,
    }
    importance_weights = {
        BusinessImportance.CRITICAL: 100.0,
        BusinessImportance.HIGH: 80.0,
        BusinessImportance.MEDIUM: 60.0,
    }
    i_score = intent_weights.get(intent, 60.0)
    b_score = importance_weights.get(importance, 60.0)
    g_score = 90.0 if not has_evidence else 40.0
    c_score = 90.0 if is_commercial else 50.0
    e_score = 75.0
    return round(0.30 * i_score + 0.25 * b_score + 0.20 * g_score + 0.15 * c_score + 0.10 * e_score, 1)


class QuestionUniverseReport(BaseModel):
    domain: str
    brand_name: str
    total_questions_generated: int
    intent_breakdown: Dict[str, int] = Field(default_factory=dict)
    stream_breakdown: Dict[str, int] = Field(default_factory=dict)
    discovery_mode: str = "DEMAND_DRIVEN"
    demand_sources_used: List[str] = Field(default_factory=list)
    questions: List[BusinessQuestion] = Field(default_factory=list)


_INTERROGATIVE_PREFIXES = ("what ", "how ", "why ", "when ", "where ", "which ", "who ", "can ", "does ", "is ", "are ", "should ")


def _normalize_question(text: str) -> str:
    cleaned = re.sub(r"\s+", " ", (text or "").strip())
    if not cleaned:
        return ""
    if not cleaned.endswith("?"):
        cleaned = cleaned.rstrip(".!") + "?"
    return cleaned


def _infer_intent_and_stage(q_text: str) -> tuple[QuestionIntent, FunnelStage, BusinessImportance, str]:
    low = q_text.lower()
    if any(w in low for w in ("price", "cost", "pricing", "buy", "order", "discount", "coupon", "refund", "return", "shipping", "trial", "demo")):
        return QuestionIntent.TRANSACTIONAL, FunnelStage.BOTTOM_OF_FUNNEL, BusinessImportance.CRITICAL, "PRICING_OR_POLICY"
    if any(w in low for w in ("vs", "versus", "compare", "alternative", "best", "worth", "review", "legit", "safe", "better")):
        return QuestionIntent.COMMERCIAL, FunnelStage.MID_FUNNEL, BusinessImportance.HIGH, "COMPARISON_EVIDENCE"
    return QuestionIntent.INFORMATIONAL, FunnelStage.TOP_OF_FUNNEL, BusinessImportance.MEDIUM, "GENERAL_EVIDENCE"


_SEED_STOPWORDS = {"the", "and", "for", "with", "from", "of", "a", "an", "in", "on", "by", "to"}


# Placeholders for facts the crawl could not establish. Searching for the word itself returns unrelated questions.
_UNKNOWN_SEEDS = {"", "unknown", "n/a", "none", "not determinable", "not measured"}


def _mentions_seed(text: str, seed: str) -> bool:
    """True when ``text`` names ``seed`` as whole words (plural/possessive allowed).

    Prefix matches are rejected: autocomplete for brand "Perfora" returns "perforation" and
    "perforated pizza peel", which are not questions about the brand.
    """
    low = (text or "").lower()
    tokens = [t for t in re.findall(r"[a-z0-9]+", (seed or "").lower()) if t not in _SEED_STOPWORDS and len(t) >= 2]
    if not low or not tokens:
        return False
    hits = sum(1 for t in tokens if re.search(r"\b" + re.escape(t) + r"(?:s|es|'s)?\b", low))
    needed = len(tokens) if len(tokens) <= 2 else -(-len(tokens) * 3 // 5)  # all of 1-2 tokens, else 60%
    return hits >= needed


def _relevant_to_seeds(text: str, seeds: List[str]) -> bool:
    return any(_mentions_seed(text, seed) for seed in seeds)


def _fetch_google_autocomplete(seeds: List[str], timeout: float = 4.0, max_results: int = 12) -> List[str]:
    """Fetch real question suggestions from Google Suggest public endpoint."""
    results: List[str] = []
    seen: set[str] = set()
    prefixes = ("what is ", "how does ", "is ", "best ")
    try:
        with httpx.Client(timeout=timeout, headers={"User-Agent": "Mozilla/5.0"}) as http:
            for seed in seeds[:3]:
                for prefix in prefixes:
                    if len(results) >= max_results:
                        return results
                    q = quote_plus(f"{prefix}{seed}")
                    resp = http.get(f"https://suggestqueries.google.com/complete/search?client=firefox&q={q}")
                    if resp.status_code != 200:
                        continue
                    payload = resp.json()
                    suggestions = payload[1] if isinstance(payload, list) and len(payload) > 1 and isinstance(payload[1], list) else []
                    for s in suggestions[:3]:
                        if not isinstance(s, str):
                            continue
                        norm = _normalize_question(s)
                        if norm and norm.lower() not in seen and _mentions_seed(norm, seed):
                            seen.add(norm.lower())
                            results.append(norm)
    except Exception:
        pass
    return results


def _fetch_serper_paa(seeds: List[str], timeout: float = 6.0, max_results: int = 10) -> List[str]:
    """Fetch live People Also Ask (PAA) questions via Serper API if SERPER_API_KEY is configured."""
    api_key = (os.getenv("SERPER_API_KEY") or "").strip()
    if not api_key:
        return []
    results: List[str] = []
    seen: set[str] = set()
    try:
        with httpx.Client(timeout=timeout) as http:
            for seed in seeds[:2]:
                resp = http.post(
                    "https://google.serper.dev/search",
                    headers={"X-API-KEY": api_key, "Content-Type": "application/json"},
                    json={"q": seed, "num": 5},
                )
                if resp.status_code != 200:
                    continue
                for item in resp.json().get("peopleAlsoAsk") or []:
                    q = _normalize_question(str(item.get("question") or ""))
                    if q and q.lower() not in seen and _relevant_to_seeds(q, seeds):
                        seen.add(q.lower())
                        results.append(q)
                        if len(results) >= max_results:
                            return results
    except Exception:
        pass
    return results


def _fetch_reddit_questions(seeds: List[str], timeout: float = 4.0, max_results: int = 8) -> List[str]:
    """Mine real community questions from Reddit public search JSON."""
    results: List[str] = []
    seen: set[str] = set()
    try:
        with httpx.Client(timeout=timeout, headers={"User-Agent": "dristik-aeo-research/1.0"}) as http:
            for seed in seeds[:2]:
                q = quote_plus(seed)
                resp = http.get(f"https://www.reddit.com/search.json?q={q}&sort=relevance&limit=10")
                if resp.status_code != 200:
                    continue
                children = (resp.json().get("data") or {}).get("children") or []
                for child in children:
                    title = str((child.get("data") or {}).get("title") or "").strip()
                    low = title.lower()
                    if "?" in title or low.startswith(_INTERROGATIVE_PREFIXES):
                        norm = _normalize_question(title)
                        if norm and 12 <= len(norm) <= 180 and norm.lower() not in seen and _mentions_seed(norm, seed):
                            seen.add(norm.lower())
                            results.append(norm)
                            if len(results) >= max_results:
                                return results
    except Exception:
        pass
    return results


# Business model -> (live lookup seed suffix, offline fallback question, topic cluster).
# Fallback questions are flagged has_verified_demand=False, like the other entity fallbacks.
_BUSINESS_MODEL_SEEDS: Dict[str, tuple[str, str, str]] = {
    "MARKETPLACE": ("sellers", "How do sellers join {brand} and how are buyers protected?", "Marketplace Trust"),
    "SUBSCRIPTION": ("subscription", "How does {brand} subscription renewal and cancellation work?", "Subscription Policy"),
}


class QuestionUniverseGenerator:
    """Demand-driven Question Universe generator."""

    @classmethod
    def generate_universe(
        cls,
        domain: str,
        brand_name: str,
        category: str,
        products: Optional[List[str]] = None,
        faq_items: Optional[List[Dict[str, str]]] = None,
        gsc_queries: Optional[List[str]] = None,
        support_tickets: Optional[List[str]] = None,
        enable_live_discovery: bool = True,
        business_model: Optional[str] = None,
    ) -> QuestionUniverseReport:
        b = (brand_name or domain or "The company").strip()
        bm = (business_model or "").strip().upper()
        cat = (category or "business").strip()
        prods = [p.strip() for p in (products or []) if isinstance(p, str) and p.strip()]
        faqs = faq_items or []
        gsc = [q.strip() for q in (gsc_queries or []) if isinstance(q, str) and q.strip()]
        support = [t.strip() for t in (support_tickets or []) if isinstance(t, str) and t.strip()]

        q_list: List[BusinessQuestion] = []
        seen_texts: set[str] = set()
        sources_used: List[str] = []

        def _add_q(
            q_text: str,
            stream: QuestionOriginStream,
            topic: str,
            has_verified_demand: bool,
            persona: str = "Prospective Buyer",
            target_url: Optional[str] = None,
            entity_name: Optional[str] = None,
            entity_type: Optional[str] = None,
            q_category: Optional[str] = None,
        ) -> None:
            norm = _normalize_question(q_text)
            if not norm or norm.lower() in seen_texts:
                return
            seen_texts.add(norm.lower())
            intent, stage, importance, evidence = _infer_intent_and_stage(norm)
            q_list.append(
                BusinessQuestion(
                    question_id=f"Q-{len(q_list) + 1:03d}",
                    question_text=norm,
                    intent=intent,
                    topic_cluster=topic,
                    audience_persona=persona,
                    funnel_stage=stage,
                    business_importance=importance,
                    geographic_relevance="Global",
                    required_evidence_type=evidence,
                    origin_stream=stream,
                    target_page_url=target_url,
                    priority_score=compute_question_priority(
                        intent, importance, has_evidence=bool(target_url), is_commercial=(intent != QuestionIntent.INFORMATIONAL)
                    ),
                    has_verified_demand=has_verified_demand,
                    entity_name=entity_name or b,
                    entity_type=entity_type or "brand",
                    question_category=q_category,
                )
            )

        # 1. First-party GSC query semantic clustering (highest demand fidelity)
        if gsc:
            sources_used.append("GSC_SEMANTIC_CLUSTERS")
            clustered = SemanticQuestionClusterer.cluster(gsc, similarity_threshold=0.78, auto_embed=True)
            clusters_list = clustered.get("clusters", []) if isinstance(clustered, dict) else (getattr(clustered, "clusters", None) or [])
            representatives = [
                (c.get("canonical_question") if isinstance(c, dict) else getattr(c, "canonical_question", None))
                for c in clusters_list
            ]
            representatives = [r for r in representatives if r] or gsc[:10]
            for q in representatives[:10]:
                _add_q(q, QuestionOriginStream.SEARCH_CONSOLE, "Search Console Demand", has_verified_demand=True)

        # 2. First-party Site FAQs & observed questions
        if faqs:
            sources_used.append("SITE_FAQ")
            for f in faqs[:10]:
                q_str = (f.get("question") or "").strip() if isinstance(f, dict) else str(f).strip()
                if q_str:
                    _add_q(
                        q_str,
                        QuestionOriginStream.FAQ_SECTION,
                        "Site FAQ",
                        has_verified_demand=True,
                        target_url=f.get("url") if isinstance(f, dict) else None,
                    )

        # 3. Customer support tickets
        if support:
            sources_used.append("CUSTOMER_SUPPORT")
            for t in support[:6]:
                _add_q(t, QuestionOriginStream.CUSTOMER_SUPPORT, "Customer Support", has_verified_demand=True, persona="Existing Customer")

        # 4. Live Demand Discovery (Autocomplete, PAA, Community Forums)
        live_enabled = enable_live_discovery and os.getenv("AEO_DISABLE_LIVE_DISCOVERY", "").lower() not in {"1", "true", "yes"}
        if live_enabled:
            seeds = [b] + prods[:2] + ([cat] if cat.lower() not in {"business", "products", "general"} else [])
            bm_seed = _BUSINESS_MODEL_SEEDS.get(bm)
            if bm_seed:
                # A lookup seed only: questions still come from live demand, never from a template.
                seeds.append(f"{b} {bm_seed[0]}")
            seeds = [s for s in seeds if (s or "").strip().lower() not in _UNKNOWN_SEEDS]
            paa_qs = _fetch_serper_paa(seeds)
            if paa_qs:
                sources_used.append("LIVE_PEOPLE_ALSO_ASK")
                for q in paa_qs:
                    _add_q(q, QuestionOriginStream.PEOPLE_ALSO_ASK, "People Also Ask", has_verified_demand=True)

            auto_qs = _fetch_google_autocomplete(seeds)
            if auto_qs:
                sources_used.append("LIVE_SEARCH_AUTOCOMPLETE")
                for q in auto_qs:
                    _add_q(q, QuestionOriginStream.SEARCH_SUGGESTIONS, "Search Autocomplete", has_verified_demand=True)

            reddit_qs = _fetch_reddit_questions(seeds)
            if reddit_qs:
                sources_used.append("LIVE_COMMUNITY_REDDIT")
                for q in reddit_qs:
                    _add_q(q, QuestionOriginStream.COMMUNITY_FORUM, "Community Forum", has_verified_demand=True, persona="Community Member")

        # 5. Minimal entity-derived fallback ONLY when offline & zero demand signals were collected
        discovery_mode = "DEMAND_DRIVEN" if sources_used else "OFFLINE_ENTITY_SEED_ONLY"
        if not q_list:
            sources_used.append("OBSERVED_ENTITY_FALLBACK")
            for prod in prods[:3]:
                _add_q(
                    f"What are the details and pricing of {prod} from {b}?",
                    QuestionOriginStream.PRODUCT_CATALOG,
                    "Product Details",
                    has_verified_demand=False,
                    entity_name=prod,
                    entity_type="product",
                )
            _add_q(f"What does {b} offer in {cat}?", QuestionOriginStream.WEBSITE_CONTENT, "Brand Overview", has_verified_demand=False)
            bm_seed = _BUSINESS_MODEL_SEEDS.get(bm)
            if bm_seed:
                _add_q(
                    bm_seed[1].format(brand=b),
                    QuestionOriginStream.WEBSITE_CONTENT,
                    bm_seed[2],
                    has_verified_demand=False,
                    q_category=bm,
                )

        intent_counts: Dict[str, int] = {}
        stream_counts: Dict[str, int] = {}
        for q in q_list:
            intent_counts[q.intent.value] = intent_counts.get(q.intent.value, 0) + 1
            stream_counts[q.origin_stream.value] = stream_counts.get(q.origin_stream.value, 0) + 1

        return QuestionUniverseReport(
            domain=domain,
            brand_name=b,
            total_questions_generated=len(q_list),
            intent_breakdown=intent_counts,
            stream_breakdown=stream_counts,
            discovery_mode=discovery_mode,
            demand_sources_used=sources_used,
            questions=q_list,
        )

    @classmethod
    def from_blackboard_discovery(
        cls,
        blackboard: Any = None,
        *,
        domain: Optional[str] = None,
        brand_name: Optional[str] = None,
        category: Optional[str] = None,
        products: Optional[List[str]] = None,
        faq_items: Optional[List[Dict[str, str]]] = None,
        gsc_queries: Optional[List[str]] = None,
        enable_live_discovery: bool = True,
        **_kwargs: Any,
    ) -> QuestionUniverseReport:
        """Build a demand-driven Question Universe from blackboard crawled pages & metadata."""
        resolved_domain = domain or getattr(blackboard, "domain", None) or getattr(blackboard, "url", None) or "unknown"
        bp = _kwargs.get("business_profile") or (getattr(blackboard, "business_profile", None) if blackboard is not None else None)
        bp_name = (bp.get("business_name") or bp.get("name")) if isinstance(bp, dict) else (getattr(bp, "business_name", None) or getattr(bp, "name", None))
        bp_cat = (bp.get("industry") or bp.get("niche")) if isinstance(bp, dict) else (getattr(bp, "industry", None) or getattr(bp, "niche", None))
        resolved_brand = brand_name or bp_name or (resolved_domain.split(".")[0].capitalize() if "." in str(resolved_domain) else resolved_domain)
        resolved_category = category or bp_cat or "business"
        resolved_products = list(products or _kwargs.get("discovered_products") or [])
        if not resolved_products and bp is not None:
            bp_prods = bp.get("products") if isinstance(bp, dict) else getattr(bp, "products", None)
            bp_svcs = bp.get("services") if isinstance(bp, dict) else getattr(bp, "services", None)
            resolved_products = list(bp_prods or []) + list(bp_svcs or [])
        bb_pages = (
            _kwargs.get("crawled_pages")
            or (getattr(blackboard, "crawled_pages", None) if blackboard is not None else None)
            or (getattr(blackboard, "pages", None) if blackboard is not None else None)
            or []
        )
        for p in bb_pages:
            h1s = p.get("h1") if isinstance(p, dict) else getattr(p, "h1", None)
            for h in (h1s or []):
                if isinstance(h, str) and h.strip() and h.strip() not in resolved_products:
                    resolved_products.append(h.strip())

        faqs: List[Dict[str, str]] = list(faq_items or [])
        if blackboard is not None:
            for p in getattr(blackboard, "crawled_pages", None) or []:
                h2s = getattr(p, "h2", None) or []
                p_url = getattr(p, "url", None)
                for h in h2s:
                    if isinstance(h, str) and "?" in h:
                        faqs.append({"question": h.strip(), "url": p_url or ""})

        resolved_gsc = list(gsc_queries or [])
        if not resolved_gsc and blackboard is not None:
            resolved_gsc = [
                str(q.get("query") or q) if isinstance(q, dict) else str(q)
                for q in (getattr(blackboard, "gsc_queries", None) or [])
            ]

        return cls.generate_universe(
            domain=str(resolved_domain),
            brand_name=str(resolved_brand),
            category=str(resolved_category),
            products=resolved_products[:6] or None,
            faq_items=faqs or None,
            gsc_queries=resolved_gsc or None,
            enable_live_discovery=enable_live_discovery,
        )

    @classmethod
    def generate_commerce_shopping_universe(
        cls,
        domain: str,
        brand_name: str,
        category: str,
        products: Optional[List[str]] = None,
        faq_items: Optional[List[Dict[str, str]]] = None,
        gsc_queries: Optional[List[str]] = None,
        enable_live_discovery: bool = True,
        business_model: str = "ECOMMERCE_D2C",
    ) -> QuestionUniverseReport:
        """Commerce-focused wrapper delegating to demand-driven discovery."""
        return cls.generate_universe(
            domain=domain,
            brand_name=brand_name,
            category=category,
            products=products,
            faq_items=faq_items,
            gsc_queries=gsc_queries,
            enable_live_discovery=enable_live_discovery,
            business_model=business_model,
        )
