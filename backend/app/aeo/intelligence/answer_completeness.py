"""
Structured Answer Completeness Engine — LLM/NLI Judge + Semantic Coverage

Replaces hardcoded 4-category regex checklists with LLM/NLI completeness
evaluation against the user's question and passage, with dense/TF-IDF semantic
coverage fallback when offline.
"""
from __future__ import annotations

from typing import List, Optional
from pydantic import BaseModel, Field

from app.aeo.intelligence.semantic_judge import llm_judge_json, semantic_rank_passages


class RequiredAnswerElement(BaseModel):
    element_name: str
    is_mandatory: bool = True
    is_present: bool = False
    evidence_snippet: Optional[str] = None


class EvaluatedAnswerCompleteness(BaseModel):
    question_id: str
    question_text: str
    target_url: str
    answer_status: str  # "COMPLETE", "PARTIAL", "ABSENT"
    completeness_score_pct: float
    is_direct_answer: bool
    is_ambiguous: bool
    context_preserved: bool
    elements_evaluated: List[RequiredAnswerElement] = Field(default_factory=list)
    missing_elements: List[str] = Field(default_factory=list)
    remediation_note: Optional[str] = None
    evaluation_mode: str = "SEMANTIC_FALLBACK"


class AnswerCompletenessEngine:
    """Evaluates passage completeness using LLM/NLI judgment or semantic coverage."""

    @classmethod
    def evaluate_passage_completeness(
        cls,
        question_id: str,
        question_text: str,
        target_url: str,
        passage_text: str,
        use_llm: bool = True,
    ) -> EvaluatedAnswerCompleteness:
        clean_passage = (passage_text or "").strip()
        if not clean_passage:
            return EvaluatedAnswerCompleteness(
                question_id=question_id,
                question_text=question_text,
                target_url=target_url,
                answer_status="ABSENT",
                completeness_score_pct=0.0,
                is_direct_answer=False,
                is_ambiguous=True,
                context_preserved=False,
                missing_elements=["Direct answer passage"],
                remediation_note=f"Add a concise, factual answer for '{question_text}' on {target_url}.",
                evaluation_mode="EMPTY_PASSAGE",
            )

        llm_res = None
        provider = None
        if use_llm:
            llm_res, provider = llm_judge_json(
                system_prompt=(
                    "You are an AEO answer-completeness NLI judge. Given a question and a website passage, "
                    "identify the key factual elements required to answer the question completely and whether "
                    "each is present in the passage. Return strict JSON with keys: "
                    "answer_status ('COMPLETE'|'PARTIAL'|'ABSENT'), completeness_score_pct (0-100 number), "
                    "is_direct_answer (bool), is_ambiguous (bool), context_preserved (bool), "
                    "elements (list of {element_name, is_mandatory, is_present, evidence_snippet}), "
                    "missing_elements (list of strings), remediation_note (string or null)."
                ),
                user_prompt=f"Question: {question_text}\nURL: {target_url}\nPassage:\n{clean_passage[:2500]}",
            )

        if llm_res and provider:
            raw_elements = llm_res.get("elements") or []
            elements = [
                RequiredAnswerElement(
                    element_name=str(el.get("element_name") or "Required Fact"),
                    is_mandatory=bool(el.get("is_mandatory", True)),
                    is_present=bool(el.get("is_present", False)),
                    evidence_snippet=el.get("evidence_snippet"),
                )
                for el in raw_elements
                if isinstance(el, dict)
            ]
            missing = [str(m) for m in (llm_res.get("missing_elements") or []) if m]
            status = str(llm_res.get("answer_status") or "PARTIAL")
            if status not in {"COMPLETE", "PARTIAL", "ABSENT"}:
                status = "PARTIAL"
            return EvaluatedAnswerCompleteness(
                question_id=question_id,
                question_text=question_text,
                target_url=target_url,
                answer_status=status,
                completeness_score_pct=round(max(0.0, min(100.0, float(llm_res.get("completeness_score_pct") or 0.0))), 1),
                is_direct_answer=bool(llm_res.get("is_direct_answer", status == "COMPLETE")),
                is_ambiguous=bool(llm_res.get("is_ambiguous", status != "COMPLETE")),
                context_preserved=bool(llm_res.get("context_preserved", True)),
                elements_evaluated=elements,
                missing_elements=missing,
                remediation_note=llm_res.get("remediation_note"),
                evaluation_mode=provider,
            )

        # Semantic similarity fallback when no LLM judge key is configured
        matrix, mode = semantic_rank_passages([question_text], [clean_passage], use_embeddings=True)
        sim = matrix[0][0] if matrix and matrix[0] else 0.0
        is_dense = mode != "TFIDF_COSINE_FALLBACK"
        if is_dense:
            score = round(min(100.0, max(0.0, sim * 135.0)), 1)
        else:
            # Calibrate TF-IDF cosine + factual richness (numbers/currency/length) for 2-doc offline fallback
            words = clean_passage.split()
            has_concrete_facts = any(any(c.isdigit() for c in w) for w in words)
            score = round(min(100.0, max(0.0, sim * 600.0 + (25.0 if has_concrete_facts else 0.0))), 1)

        if score >= 75.0:
            status = "COMPLETE"
            missing = []
            note = None
        elif score >= 35.0:
            status = "PARTIAL"
            missing = ["Additional specific factual details to fully resolve the question"]
            note = f"Passage on {target_url} partially aligns with '{question_text}'; expand with concrete facts."
        else:
            status = "ABSENT"
            missing = ["Direct answer addressing the user's question"]
            note = f"Passage on {target_url} does not semantically answer '{question_text}'."

        return EvaluatedAnswerCompleteness(
            question_id=question_id,
            question_text=question_text,
            target_url=target_url,
            answer_status=status,
            completeness_score_pct=score,
            is_direct_answer=(status == "COMPLETE"),
            is_ambiguous=(status != "COMPLETE"),
            context_preserved=(len(clean_passage.split()) >= 15),
            elements_evaluated=[
                RequiredAnswerElement(
                    element_name="Semantic Question Alignment",
                    is_mandatory=True,
                    is_present=(status != "ABSENT"),
                    evidence_snippet=clean_passage[:180] if status != "ABSENT" else None,
                )
            ],
            missing_elements=missing,
            remediation_note=note,
            evaluation_mode=mode,
        )
