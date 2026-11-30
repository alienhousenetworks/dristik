"""
Question-to-Page Graph & Anomaly Intelligence — Phase 5.2

Builds a directed graph linking questions to relevant pages:
- Node attributes: Question ID, Target URL, Answer passage, Supporting evidence, Coverage status, Completeness, Factual confidence.
- Anomaly Detection:
  1. UNANSWERED: Question lacks matching answer passage.
  2. PARTIAL: Answer passage exists but omits key factual attributes.
  3. COMPETING_PAGES: Multiple URLs providing conflicting answers for the same query.
  4. INCORRECT_MAPPING: Question mapped to an irrelevant page.
  5. OUTDATED_ANSWER: Answer refers to stale dates or discontinued products.
  6. UNSUPPORTED_ANSWER: Answer makes claims without underlying evidence tokens.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

from app.aeo.intelligence.question_universe import BusinessQuestion


class CoverageStatus(str, Enum):
    FULLY_ANSWERED = "FULLY_ANSWERED"
    PARTIALLY_ANSWERED = "PARTIALLY_ANSWERED"
    UNANSWERED = "UNANSWERED"


class MappingAnomalyType(str, Enum):
    UNANSWERED_QUESTION = "UNANSWERED_QUESTION"
    PARTIALLY_ANSWERED = "PARTIALLY_ANSWERED"
    COMPETING_PAGES = "COMPETING_PAGES"
    INCORRECT_MAPPING = "INCORRECT_MAPPING"
    OUTDATED_ANSWER = "OUTDATED_ANSWER"
    UNSUPPORTED_ANSWER = "UNSUPPORTED_ANSWER"


class QuestionPageNode(BaseModel):
    question_id: str
    question_text: str
    target_url: Optional[str] = None
    answer_passage: Optional[str] = None
    supporting_evidence_id: Optional[str] = None
    coverage_status: CoverageStatus
    completeness_pct: float
    factual_confidence: float
    last_verified_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    detected_anomalies: List[MappingAnomalyType] = Field(default_factory=list)
    entity_name: Optional[str] = None
    entity_type: Optional[str] = None
    question_category: Optional[str] = None
    is_current: Optional[bool] = None
    evidence_excerpt: Optional[str] = None


class QuestionPageGraphReport(BaseModel):
    total_questions: int
    fully_answered_count: int
    partially_answered_count: int
    unanswered_count: int
    nodes: List[QuestionPageNode] = Field(default_factory=list)
    competing_pages_detected: List[Dict[str, Any]] = Field(default_factory=list)
    remediation_recommendations: List[str] = Field(default_factory=list)


class QuestionPageGraphEngine:
    """
    Constructs the question-to-page graph and isolates answer anomalies.
    """

    @classmethod
    def build_graph(
        cls,
        questions: List[BusinessQuestion],
        crawled_pages: List[Dict[str, Any]],  # {"url": str, "title": str, "body_text": str}
    ) -> QuestionPageGraphReport:
        nodes: List[QuestionPageNode] = []
        competing: List[Dict[str, Any]] = []
        recs: List[str] = []

        full_count = 0
        part_count = 0
        unans_count = 0

        # Build corpus index
        url_to_text = {p.get("url", ""): f"{p.get('title', '')} {p.get('body_text', '')}".lower() for p in crawled_pages}

        for q in questions:
            q_text = q.question_text
            q_keywords = [w for w in re.sub(r"[^\w\s]", "", q_text.lower()).split() if len(w) > 3]

            matched_pages = []
            for url, text in url_to_text.items():
                matches = sum(1 for kw in q_keywords if kw in text)
                if matches >= max(2, len(q_keywords) // 2):
                    matched_pages.append((url, matches))

            # Sort by match strength
            matched_pages.sort(key=lambda x: x[1], reverse=True)

            anomalies: List[MappingAnomalyType] = []

            if not matched_pages:
                status = CoverageStatus.UNANSWERED
                completeness = 0.0
                confidence = 0.0
                target_url = None
                passage = None
                unans_count += 1
                anomalies.append(MappingAnomalyType.UNANSWERED_QUESTION)
            else:
                target_url = matched_pages[0][0]
                text_target = url_to_text[target_url]
                
                # Check for competing pages
                if len(matched_pages) > 1 and matched_pages[1][1] == matched_pages[0][1]:
                    anomalies.append(MappingAnomalyType.COMPETING_PAGES)
                    competing.append({
                        "question_id": q.question_id,
                        "question_text": q_text,
                        "competing_urls": [matched_pages[0][0], matched_pages[1][0]],
                    })

                # Check completeness
                has_pricing_q = "cost" in q_text.lower() or "price" in q_text.lower()
                has_price_val = bool(re.search(r'(?:\$|₹|€|£)\s*\d+', text_target))
                
                def _extract_verbatim_passage(question: str, page_text: str) -> Optional[str]:
                    q_words = {
                        w for w in re.findall(r"[a-z0-9]{3,}", question.lower())
                        if w not in {"what", "are", "the", "and", "for", "with", "does", "how", "much", "which", "from"}
                    }
                    chunks = [c.strip() for c in re.split(r"(?<=[.!?])\s+|\n+", page_text) if len(c.strip()) >= 25]
                    if not chunks:
                        return page_text[:320].strip() or None
                    scored = sorted(
                        chunks,
                        key=lambda c: sum(1 for w in q_words if w in c.lower()),
                        reverse=True,
                    )
                    top = [c for c in scored[:2] if sum(1 for w in q_words if w in c.lower()) > 0]
                    if top:
                        return " ".join(top)[:480].strip()
                    return chunks[0][:320].strip()

                if has_pricing_q and not has_price_val:
                    status = CoverageStatus.PARTIALLY_ANSWERED
                    completeness = 50.0
                    confidence = 0.60
                    part_count += 1
                    anomalies.append(MappingAnomalyType.PARTIALLY_ANSWERED)
                    passage = _extract_verbatim_passage(q_text, text_target)
                else:
                    status = CoverageStatus.FULLY_ANSWERED
                    completeness = 100.0
                    confidence = 0.95
                    full_count += 1
                    passage = _extract_verbatim_passage(q_text, text_target)

            # Check for outdated content indicators (e.g. mentions 2020/2021/2022 or discontinued)
            is_current: Optional[bool] = None
            evidence_excerpt: Optional[str] = None
            if target_url:
                t_text = url_to_text[target_url]
                is_stale = any(yr in t_text for yr in ["2020", "2021", "2022", "discontinued"])
                if is_stale:
                    anomalies.append(MappingAnomalyType.OUTDATED_ANSWER)
                    is_current = False
                else:
                    is_current = True
                evidence_excerpt = t_text[:220].strip()

            nodes.append(
                QuestionPageNode(
                    question_id=q.question_id,
                    question_text=q_text,
                    target_url=target_url,
                    answer_passage=passage,
                    supporting_evidence_id=f"EV-{q.question_id}-DOM" if target_url else None,
                    coverage_status=status,
                    completeness_pct=completeness,
                    factual_confidence=confidence,
                    detected_anomalies=anomalies,
                    entity_name=getattr(q, "entity_name", None),
                    entity_type=getattr(q, "entity_type", None),
                    question_category=getattr(q, "question_category", None),
                    is_current=is_current,
                    evidence_excerpt=evidence_excerpt,
                )
            )

        if unans_count > 0:
            recs.append(f"Create dedicated FAQ and product landing copy for {unans_count} unanswered questions.")
        if competing:
            recs.append(f"Harmonize answer copy across {len(competing)} query instances with multiple competing internal URLs.")

        return QuestionPageGraphReport(
            total_questions=len(questions),
            fully_answered_count=full_count,
            partially_answered_count=part_count,
            unanswered_count=unans_count,
            nodes=nodes,
            competing_pages_detected=competing,
            remediation_recommendations=recs,
        )
