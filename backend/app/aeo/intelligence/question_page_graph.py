"""
Question-to-Page Graph & Anomaly Intelligence — Semantic Retrieval + LLM Verification

Links questions to crawled pages using dense semantic embeddings (with TF-IDF
cosine fallback when unconfigured) and optional LLM verification for coverage
status, competing pages, and staleness—replacing brittle substring/year regexes.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

from app.aeo.intelligence.question_universe import BusinessQuestion
from app.aeo.intelligence.semantic_judge import llm_judge_json, semantic_rank_passages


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
    retrieval_mode: str = "TFIDF_COSINE_FALLBACK"
    semantic_similarity: float = 0.0


class QuestionPageGraphReport(BaseModel):
    total_questions: int
    fully_answered_count: int
    partially_answered_count: int
    unanswered_count: int
    retrieval_mode: str = "TFIDF_COSINE_FALLBACK"
    nodes: List[QuestionPageNode] = Field(default_factory=list)
    competing_pages_detected: List[Dict[str, Any]] = Field(default_factory=list)
    remediation_recommendations: List[str] = Field(default_factory=list)


def _split_sentences(text: str) -> List[str]:
    cleaned = re.sub(r"\s+", " ", (text or "").strip())
    if not cleaned:
        return []
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", cleaned) if len(s.strip()) >= 20]


def _extract_semantic_passage(question_text: str, body_text: str, use_embeddings: bool = False) -> str:
    sentences = _split_sentences(body_text)
    if not sentences:
        return (body_text or "").strip()[:320]
    matrix, _ = semantic_rank_passages([question_text], sentences[:30], use_embeddings=use_embeddings)
    scores = matrix[0] if matrix else []
    ranked = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)
    top_indices = sorted(ranked[:2])
    return " ".join(sentences[i] for i in top_indices)[:450]


class QuestionPageGraphEngine:
    """Constructs the question-to-page graph via dense semantic retrieval + LLM judgment."""

    @classmethod
    def build_graph(
        cls,
        questions: List[BusinessQuestion],
        crawled_pages: List[Dict[str, Any]],
        use_llm: bool = True,
    ) -> QuestionPageGraphReport:
        nodes: List[QuestionPageNode] = []
        competing: List[Dict[str, Any]] = []
        recs: List[str] = []

        if not questions or not crawled_pages:
            return QuestionPageGraphReport(
                total_questions=len(questions),
                fully_answered_count=0,
                partially_answered_count=0,
                unanswered_count=len(questions),
                retrieval_mode="EMPTY_INPUT",
                nodes=[
                    QuestionPageNode(
                        question_id=q.question_id,
                        question_text=q.question_text,
                        coverage_status=CoverageStatus.UNANSWERED,
                        completeness_pct=0.0,
                        factual_confidence=0.0,
                        detected_anomalies=[MappingAnomalyType.UNANSWERED_QUESTION],
                        entity_name=q.entity_name,
                        entity_type=q.entity_type,
                        question_category=q.question_category,
                    )
                    for q in questions
                ],
            )

        q_texts = [q.question_text for q in questions]
        page_docs = [f"{p.get('title', '')}. {p.get('body_text', '')[:1200]}" for p in crawled_pages]
        sim_matrix, retrieval_mode = semantic_rank_passages(q_texts, page_docs, use_embeddings=True)

        # Thresholds calibrated for dense embeddings vs TF-IDF cosine
        is_dense = retrieval_mode != "TFIDF_COSINE_FALLBACK"
        full_thresh = 0.52 if is_dense else 0.18
        partial_thresh = 0.34 if is_dense else 0.08
        compete_gap = 0.03 if is_dense else 0.02

        full_count = 0
        part_count = 0
        unans_count = 0

        for idx, q in enumerate(questions):
            row = sim_matrix[idx] if idx < len(sim_matrix) else []
            ranked_pages = sorted(range(len(row)), key=lambda j: row[j], reverse=True)
            best_idx = ranked_pages[0] if ranked_pages else -1
            best_sim = row[best_idx] if best_idx >= 0 else 0.0

            anomalies: List[MappingAnomalyType] = []

            if best_idx < 0 or best_sim < partial_thresh:
                unans_count += 1
                anomalies.append(MappingAnomalyType.UNANSWERED_QUESTION)
                recs.append(f"Create a dedicated answer section for '{q.question_text}'.")
                nodes.append(
                    QuestionPageNode(
                        question_id=q.question_id,
                        question_text=q.question_text,
                        coverage_status=CoverageStatus.UNANSWERED,
                        completeness_pct=0.0,
                        factual_confidence=0.0,
                        detected_anomalies=anomalies,
                        entity_name=q.entity_name,
                        entity_type=q.entity_type,
                        question_category=q.question_category,
                        retrieval_mode=retrieval_mode,
                        semantic_similarity=round(best_sim, 4),
                    )
                )
                continue

            best_page = crawled_pages[best_idx]
            target_url = best_page.get("url", "")
            passage = _extract_semantic_passage(q.question_text, best_page.get("body_text", ""), use_embeddings=False)

            # Check competing pages
            if len(ranked_pages) > 1:
                second_idx = ranked_pages[1]
                if row[second_idx] >= partial_thresh and (best_sim - row[second_idx]) <= compete_gap:
                    anomalies.append(MappingAnomalyType.COMPETING_PAGES)
                    competing.append({
                        "question_id": q.question_id,
                        "question": q.question_text,
                        "competing_urls": [target_url, crawled_pages[second_idx].get("url", "")],
                        "similarity_delta": round(best_sim - row[second_idx], 4),
                    })

            # Optional LLM judge for coverage & staleness
            llm_verdict = None
            if use_llm and passage:
                llm_verdict, _ = llm_judge_json(
                    system_prompt=(
                        "You are an AEO answer-coverage judge. Return strict JSON with keys: "
                        "coverage_status ('FULLY_ANSWERED'|'PARTIALLY_ANSWERED'|'UNANSWERED'), "
                        "completeness_pct (0-100 number), is_outdated (boolean), reason (string)."
                    ),
                    user_prompt=f"Question: {q.question_text}\nPage URL: {target_url}\nExtracted Passage: {passage}",
                )

            if llm_verdict and llm_verdict.get("coverage_status") in {
                "FULLY_ANSWERED",
                "PARTIALLY_ANSWERED",
                "UNANSWERED",
            }:
                status = CoverageStatus(llm_verdict["coverage_status"])
                completeness = float(llm_verdict.get("completeness_pct") or (85.0 if status == CoverageStatus.FULLY_ANSWERED else 45.0))
                is_current = not bool(llm_verdict.get("is_outdated", False))
                if not is_current:
                    anomalies.append(MappingAnomalyType.OUTDATED_ANSWER)
            else:
                status = CoverageStatus.FULLY_ANSWERED if best_sim >= full_thresh else CoverageStatus.PARTIALLY_ANSWERED
                completeness = round(min(100.0, max(20.0, best_sim * (120.0 if is_dense else 320.0))), 1)
                is_current = None

            if status == CoverageStatus.FULLY_ANSWERED:
                full_count += 1
            elif status == CoverageStatus.PARTIALLY_ANSWERED:
                part_count += 1
                anomalies.append(MappingAnomalyType.PARTIALLY_ANSWERED)
                recs.append(f"Expand answer on {target_url} to fully address '{q.question_text}'.")
            else:
                unans_count += 1
                anomalies.append(MappingAnomalyType.UNANSWERED_QUESTION)

            nodes.append(
                QuestionPageNode(
                    question_id=q.question_id,
                    question_text=q.question_text,
                    target_url=target_url,
                    answer_passage=passage,
                    supporting_evidence_id=f"EV-{q.question_id}",
                    coverage_status=status,
                    completeness_pct=round(completeness, 1),
                    factual_confidence=round(min(1.0, best_sim * (1.2 if is_dense else 2.5)), 2),
                    detected_anomalies=anomalies,
                    entity_name=q.entity_name,
                    entity_type=q.entity_type,
                    question_category=q.question_category,
                    is_current=is_current,
                    evidence_excerpt=passage[:240],
                    retrieval_mode=retrieval_mode,
                    semantic_similarity=round(best_sim, 4),
                )
            )

        return QuestionPageGraphReport(
            total_questions=len(questions),
            fully_answered_count=full_count,
            partially_answered_count=part_count,
            unanswered_count=unans_count,
            retrieval_mode=retrieval_mode,
            nodes=nodes,
            competing_pages_detected=competing,
            remediation_recommendations=recs[:15],
        )
