"""
Enterprise SERP-Grounded Content Brief & Competitor Term Frequency Engine
Analyzes top-ranking search competitors for a target query to compute optimal word counts,
essential headings, required semantic entities (TF-IDF/BM25), and FAQ structures for the copywriting fleet.
"""
from __future__ import annotations

import collections
import math
import re
from typing import Any, Dict, List, Optional, Set, Tuple
from pydantic import BaseModel, Field

STOP_WORDS = {
    "a", "about", "above", "after", "again", "against", "all", "am", "an", "and", "any", "are",
    "as", "at", "be", "because", "been", "before", "being", "below", "between", "both", "but",
    "by", "can", "did", "do", "does", "doing", "don", "down", "during", "each", "few", "for",
    "from", "further", "had", "has", "have", "having", "he", "her", "here", "hers", "herself",
    "him", "himself", "his", "how", "i", "if", "in", "into", "is", "it", "its", "itself", "just",
    "me", "more", "most", "my", "myself", "no", "nor", "not", "now", "of", "off", "on", "once",
    "only", "or", "other", "our", "ours", "ourselves", "out", "over", "own", "s", "same", "she",
    "should", "so", "some", "such", "t", "than", "that", "the", "their", "theirs", "them",
    "themselves", "then", "there", "these", "they", "this", "those", "through", "to", "too",
    "under", "until", "up", "very", "was", "we", "were", "what", "when", "where", "which",
    "while", "who", "whom", "why", "will", "with", "you", "your", "yours", "yourself", "yourselves"
}


class SemanticTermRecommendation(BaseModel):
    term: str
    importance: str  # CRITICAL, RECOMMENDED, OPTIONAL
    recommended_min_count: int
    recommended_max_count: int
    competitor_usage_pct: float


class SerpCompetitorPageData(BaseModel):
    url: str
    rank: int = 1
    title: str = ""
    word_count: int = 0
    headings_h2: List[str] = Field(default_factory=list)
    headings_h3: List[str] = Field(default_factory=list)
    faq_questions: List[str] = Field(default_factory=list)
    body_text: str = ""


class SerpContentBrief(BaseModel):
    target_keyword: str
    # "serp_competitors" when built from the competitor pages given; "template" when none were given,
    # in which case headings, FAQs and word counts are a generic starting point, not measured.
    basis: str = "serp_competitors"
    basis_note: Optional[str] = None
    competitor_sample_size: int = 0
    recommended_word_count_min: int = 1200
    recommended_word_count_max: int = 2200
    target_reading_level: str = "Grade 7 - 9 (Flesch-Kincaid)"
    essential_headings: List[str] = Field(default_factory=list)
    suggested_faqs: List[str] = Field(default_factory=list)
    semantic_terms: List[SemanticTermRecommendation] = Field(default_factory=list)
    copywriter_directive: str = ""


class ContentBriefEngine:
    """Builds actionable, data-backed content briefs from top-ranking SERP competitor pages."""

    @classmethod
    def generate_brief(
        cls,
        target_keyword: str,
        competitor_pages: List[SerpCompetitorPageData],
    ) -> SerpContentBrief:
        kw = target_keyword.strip()
        if not competitor_pages:
            # Fallback baseline when no live competitor pages are provided
            return SerpContentBrief(
                target_keyword=kw,
                basis="template",
                basis_note="No competitor pages were given, so this is a generic outline, not one measured from ranking pages. "
                           "Pass competitor_pages to get word counts, headings and terms from the pages that rank.",
                competitor_sample_size=0,
                essential_headings=[
                    f"What is {kw.title()}?",
                    f"Key Benefits of {kw.title()}",
                    f"How to Choose the Best {kw.title()}",
                    "Pricing and Implementation",
                ],
                suggested_faqs=[
                    f"How does {kw} work?",
                    f"What are the top alternatives for {kw}?",
                    f"How much does {kw} typically cost?",
                ],
                copywriter_directive=(
                    f"Focus on practical clarity, structured H2/H3 definitions, and answering '{kw}' "
                    "without filler words. Keep title 50-60 chars and meta description 140-160 chars."
                ),
            )

        # 1. Word counts
        word_counts = [p.word_count for p in competitor_pages if p.word_count > 100]
        if word_counts:
            avg_words = sum(word_counts) // len(word_counts)
            min_words = int(max(600, avg_words * 0.85))
            max_words = int(avg_words * 1.25)
        else:
            min_words, max_words = 1200, 2000

        # 2. Heading aggregation & FAQ discovery
        all_h2s: List[str] = []
        all_faqs: List[str] = []
        doc_tokens: List[List[str]] = []

        for page in competitor_pages:
            all_h2s.extend(page.headings_h2)
            all_faqs.extend(page.faq_questions)
            # Tokenize body for TF-IDF
            words = re.findall(r"\b[a-zA-Z]{3,}\b", page.body_text.lower())
            filtered = [w for w in words if w not in STOP_WORDS]
            doc_tokens.append(filtered)

        # Find most common headings (preserving clean phrasing)
        heading_counts = collections.Counter(h.strip() for h in all_h2s if len(h.strip()) > 5)
        top_headings = [h for h, _ in heading_counts.most_common(6)]

        # Find most common FAQs
        faq_counts = collections.Counter(q.strip() for q in all_faqs if len(q.strip()) > 10)
        top_faqs = [q for q, _ in faq_counts.most_common(5)]

        # 3. TF-IDF Semantic Terms
        n_docs = len(doc_tokens)
        df: Dict[str, int] = collections.defaultdict(int)
        for d in doc_tokens:
            for term in set(d):
                df[term] += 1

        term_recommendations: List[SemanticTermRecommendation] = []
        for term, doc_freq in df.items():
            if term in kw.lower():
                continue
            usage_pct = round((doc_freq / n_docs) * 100, 1) if n_docs > 0 else 0
            if usage_pct >= 60.0:
                importance = "CRITICAL"
                min_c, max_c = 3, 8
            elif usage_pct >= 40.0:
                importance = "RECOMMENDED"
                min_c, max_c = 2, 5
            else:
                continue

            term_recommendations.append(
                SemanticTermRecommendation(
                    term=term,
                    importance=importance,
                    recommended_min_count=min_c,
                    recommended_max_count=max_c,
                    competitor_usage_pct=usage_pct,
                )
            )

        # Sort terms by importance and usage
        term_recommendations.sort(key=lambda x: (x.importance != "CRITICAL", -x.competitor_usage_pct))
        top_terms = term_recommendations[:12]

        directive = (
            f"Draft a comprehensive landing page or guide for '{kw}' targeting {min_words}–{max_words} words. "
            f"Incorporate key competitor entities: {', '.join([t.term for t in top_terms[:6]])}. "
            "Ensure titles stay between 50-60 characters and meta descriptions between 140-160 characters."
        )

        return SerpContentBrief(
            target_keyword=kw,
            competitor_sample_size=len(competitor_pages),
            recommended_word_count_min=min_words,
            recommended_word_count_max=max_words,
            essential_headings=top_headings or [f"Overview of {kw.title()}", "Key Features", "Pricing"],
            suggested_faqs=top_faqs or [f"What is {kw}?", f"How to get started with {kw}?"],
            semantic_terms=top_terms,
            copywriter_directive=directive,
        )
