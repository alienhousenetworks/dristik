"""
Factual Grounding & NLI Entailment Pipeline — Phase 5.5

Verifies claims against ground-truth `empirical_catalog` / `brand_facts` using
LLM NLI entailment judgment (with dense/TF-IDF semantic entailment fallback when
offline) and cross-page contradiction detection via `ContradictionDetector`.
"""
from __future__ import annotations

from enum import Enum
import json
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

from app.aeo.intelligence.contradiction_detector import ContradictionDetector
from app.aeo.intelligence.semantic_judge import llm_judge_json, semantic_rank_passages


class ClaimVerificationStatus(str, Enum):
    SUPPORTED = "SUPPORTED"
    PARTIALLY_SUPPORTED = "PARTIALLY_SUPPORTED"
    CONTRADICTED = "CONTRADICTED"
    UNVERIFIED = "UNVERIFIED"
    OUTDATED = "OUTDATED"
    CONFLICTING_SOURCES = "CONFLICTING_SOURCES"
    NOT_TESTED = "NOT_TESTED"


class AnswerabilityState(str, Enum):
    ANSWERABLE = "ANSWERABLE"
    PARTIAL = "PARTIAL"
    UNANSWERABLE = "UNANSWERABLE"
    CONFLICTING = "CONFLICTING"
    OUT_OF_SCOPE = "OUT_OF_SCOPE"
    NOT_TESTED = "NOT_TESTED"
    ERROR = "ERROR"


class FactualValidationResult(BaseModel):
    claim_text: str
    verified_against_source: str  # "NLI_LLM_JUDGE", "SEMANTIC_CATALOG_MATCH", "UNVERIFIED"
    is_factually_grounded: bool
    empirical_reference_value: Any
    observed_text_value: Any
    discrepancy_note: Optional[str] = None
    entailment_label: str = "UNVERIFIED"  # "ENTAILED" | "CONTRADICTED" | "UNVERIFIED"


class CrossPageContradiction(BaseModel):
    topic: str
    page_a_url: str
    page_a_statement: str
    page_b_url: str
    page_b_statement: str
    conflict_severity: str  # "HIGH", "MEDIUM"


class AnswerabilityEvaluationResult(BaseModel):
    question: str
    answerability_state: AnswerabilityState
    relevance_passed: bool
    relevance_rejection_reason: Optional[str] = None
    grounding_score_pct: float = 0.0
    total_claims: int = 0
    supported_claims: int = 0
    first_party_citation_url: Optional[str] = None
    first_party_passage_snippet: Optional[str] = None
    validations: List[FactualValidationResult] = Field(default_factory=list)
    contradictions: List[CrossPageContradiction] = Field(default_factory=list)


class FactualGroundingPipelineReport(BaseModel):
    total_claims_evaluated: int
    grounded_claims_count: int
    unsupported_claims_count: int
    factual_grounding_score_pct: float
    validations: List[FactualValidationResult] = Field(default_factory=list)
    contradictions_detected: List[CrossPageContradiction] = Field(default_factory=list)
    critic_verdict: str
    evaluation_mode: str = "SEMANTIC_FALLBACK"


class FactualGroundingPipeline:
    """Verifies claims via NLI/LLM entailment against ground-truth facts + contradiction checks."""

    @classmethod
    def decompose_atomic_claims(cls, answer_text: str) -> List[str]:
        """Decompose a multi-clause answer into independent atomic claims."""
        import re
        cleaned = re.sub(r"\s+", " ", (answer_text or "").strip())
        if not cleaned:
            return []
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", cleaned) if s.strip()]
        atomic: List[str] = []
        for sent in sentences:
            parts = [p.strip(" ,;") for p in re.split(r"\s+(?:and|while|whereas|but)\s+", sent, flags=re.IGNORECASE) if len(p.strip()) >= 12]
            if len(parts) > 1:
                atomic.extend(parts)
            else:
                atomic.append(sent)
        return atomic[:20]

    @classmethod
    def verify_against_brand_facts(
        cls,
        claims: List[str],
        brand_facts: List[Any],
    ) -> List[Dict[str, Any]]:
        """Deterministic precedence check against canonical temporal BrandFact records.

        Flags OUTDATED if a claim matches a superseded fact (`valid_until` set),
        CONTRADICTED if numeric values conflict with an active fact for the same predicate,
        or SUPPORTED if it matches an active verified fact.
        """
        import re
        results: List[Dict[str, Any]] = []
        num_re = re.compile(r"\b\d+(?:[.,]\d+)?\b")

        for claim in claims:
            c_low = claim.lower()
            c_nums = set(num_re.findall(claim))
            matched_status = ClaimVerificationStatus.UNVERIFIED
            matched_fact_id: Optional[str] = None
            requires_human_review = False
            note: Optional[str] = None

            for fact in brand_facts:
                pred = str(getattr(fact, "predicate", "") or "").lower().replace("_", " ")
                val = str(getattr(fact, "value", "") or "").strip()
                valid_until = getattr(fact, "valid_until", None)
                fid = getattr(fact, "fact_id", None)
                pred_tokens = [t for t in pred.split() if len(t) > 2]
                if pred_tokens and not any(t in c_low for t in pred_tokens):
                    continue

                if val and val.lower() in c_low:
                    if valid_until:
                        matched_status = ClaimVerificationStatus.OUTDATED
                        matched_fact_id = fid
                        requires_human_review = True
                        note = f"Claim matches superseded brand fact {fid} (valid_until={valid_until})."
                        break
                    else:
                        matched_status = ClaimVerificationStatus.SUPPORTED
                        matched_fact_id = fid
                        note = f"Verified against active canonical brand fact {fid}."
                        break
                elif not valid_until and c_nums and val and num_re.findall(val):
                    f_nums = set(num_re.findall(val))
                    if c_nums and f_nums and not (c_nums & f_nums):
                        matched_status = ClaimVerificationStatus.CONTRADICTED
                        matched_fact_id = fid
                        requires_human_review = True
                        note = f"Claim numeric value {sorted(c_nums)} contradicts active canonical fact {fid} ({val})."
                        break

            results.append({
                "claim": claim,
                "status": matched_status.value,
                "fact_id": matched_fact_id,
                "requires_human_review": requires_human_review,
                "note": note,
            })
        return results

    @classmethod
    def validate_stage_a_relevance(
        cls,
        question: str,
        passage: str = "",
        passage_text: Optional[str] = None,
        threshold: float = 0.12,
        **_kwargs: Any,
    ) -> tuple[bool, Optional[str]]:
        """Stage A semantic relevance gate rejecting off-topic passages before grounding."""
        text = passage_text if passage_text is not None else passage
        if not (question or "").strip() or not (text or "").strip():
            return False, "Empty question or passage."
        matrix, mode = semantic_rank_passages([question], [text], use_embeddings=True)
        sim = matrix[0][0] if matrix and matrix[0] else 0.0
        eff_thresh = 0.35 if mode != "TFIDF_COSINE_FALLBACK" else threshold
        if sim < eff_thresh:
            return False, f"Stage A Relevance Failed: passage semantic similarity ({sim:.2f}) below threshold ({eff_thresh:.2f})."
        return True, None

    @classmethod
    def evaluate_grounded_answerability(
        cls,
        question: str,
        passage_text: Optional[str] = None,
        candidate_passages: Optional[List[Dict[str, Any]]] = None,
        claims: Optional[List[str]] = None,
        empirical_catalog: Optional[Dict[str, Any]] = None,
        source_url: Optional[str] = None,
        use_llm: bool = True,
        **_kwargs: Any,
    ) -> AnswerabilityEvaluationResult:
        """Two-stage evaluation: Stage A semantic relevance gate -> Stage B NLI grounding."""
        best_text = passage_text or ""
        best_url = source_url
        if not best_text and candidate_passages:
            best_text = str(candidate_passages[0].get("text") or "")
            best_url = best_url or candidate_passages[0].get("url")

        passed, reason = cls.validate_stage_a_relevance(question=question, passage_text=best_text)
        if not passed:
            return AnswerabilityEvaluationResult(
                question=question,
                answerability_state=AnswerabilityState.UNANSWERABLE,
                relevance_passed=False,
                relevance_rejection_reason=reason,
                grounding_score_pct=0.0,
            )
        eval_claims = claims if claims is not None else [best_text[:400]]
        report = cls.run_grounding_pipeline(
            claims=eval_claims,
            empirical_catalog=empirical_catalog or {},
            pages_content_map={best_url or "page": best_text},
            use_llm=use_llm,
        )
        state = (
            AnswerabilityState.ANSWERABLE
            if report.factual_grounding_score_pct >= 70.0
            else AnswerabilityState.PARTIAL
        )
        return AnswerabilityEvaluationResult(
            question=question,
            answerability_state=state,
            relevance_passed=True,
            grounding_score_pct=report.factual_grounding_score_pct,
            total_claims=report.total_claims_evaluated,
            supported_claims=report.grounded_claims_count,
            first_party_citation_url=best_url,
            first_party_passage_snippet=best_text[:240],
            validations=report.validations,
            contradictions=report.contradictions_detected,
        )

    @classmethod
    def run_grounding_pipeline(
        cls,
        claims: List[str],
        empirical_catalog: Dict[str, Any],
        pages_content_map: Optional[Dict[str, str]] = None,
        use_llm: bool = True,
    ) -> FactualGroundingPipelineReport:
        validations: List[FactualValidationResult] = []
        grounded_count = 0
        unsupported_count = 0
        used_mode = "SEMANTIC_FALLBACK"

        # Flatten empirical catalog into readable ground-truth facts
        fact_strings: List[str] = []
        for k, v in (empirical_catalog or {}).items():
            if isinstance(v, list):
                for item in v:
                    if item:
                        fact_strings.append(f"{k}: {item}")
            elif v is not None and str(v).strip():
                fact_strings.append(f"{k}: {v}")

        # Precompute semantic similarity against ground-truth facts for offline fallback
        sim_matrix, sem_mode = (
            semantic_rank_passages(claims, fact_strings, use_embeddings=True)
            if claims and fact_strings
            else ([], "EMPTY_CATALOG")
        )
        is_dense = sem_mode not in {"TFIDF_COSINE_FALLBACK", "EMPTY_CATALOG"}
        entail_thresh = 0.55 if is_dense else 0.18

        for idx, claim in enumerate(claims):
            if not fact_strings:
                unsupported_count += 1
                validations.append(
                    FactualValidationResult(
                        claim_text=claim,
                        verified_against_source="UNVERIFIED",
                        is_factually_grounded=False,
                        empirical_reference_value=None,
                        observed_text_value=claim,
                        discrepancy_note="No ground-truth brand facts or empirical catalog supplied.",
                        entailment_label="UNVERIFIED",
                    )
                )
                continue

            llm_res = None
            provider = None
            if use_llm:
                llm_res, provider = llm_judge_json(
                    system_prompt=(
                        "You are a strict NLI factual-grounding judge. Compare the Claim against the Ground Truth Facts. "
                        "Return strict JSON with keys: entailment ('ENTAILED'|'CONTRADICTED'|'UNVERIFIED'), "
                        "matched_fact (string or null), discrepancy_note (string or null)."
                    ),
                    user_prompt=f"Claim: {claim}\nGround Truth Facts:\n{json.dumps(fact_strings[:30])}",
                )

            if llm_res and provider:
                used_mode = provider
                label = str(llm_res.get("entailment") or "UNVERIFIED").upper()
                if label not in {"ENTAILED", "CONTRADICTED", "UNVERIFIED"}:
                    label = "UNVERIFIED"
                is_grounded = label == "ENTAILED"
                if is_grounded:
                    grounded_count += 1
                else:
                    unsupported_count += 1
                validations.append(
                    FactualValidationResult(
                        claim_text=claim,
                        verified_against_source=provider,
                        is_factually_grounded=is_grounded,
                        empirical_reference_value=llm_res.get("matched_fact"),
                        observed_text_value=claim,
                        discrepancy_note=llm_res.get("discrepancy_note"),
                        entailment_label=label,
                    )
                )
            else:
                used_mode = sem_mode
                row = sim_matrix[idx] if idx < len(sim_matrix) else []
                best_j = max(range(len(row)), key=lambda j: row[j]) if row else -1
                best_sim = row[best_j] if best_j >= 0 else 0.0
                if best_j >= 0 and best_sim >= entail_thresh:
                    grounded_count += 1
                    validations.append(
                        FactualValidationResult(
                            claim_text=claim,
                            verified_against_source=sem_mode,
                            is_factually_grounded=True,
                            empirical_reference_value=fact_strings[best_j],
                            observed_text_value=claim,
                            entailment_label="ENTAILED",
                        )
                    )
                else:
                    unsupported_count += 1
                    validations.append(
                        FactualValidationResult(
                            claim_text=claim,
                            verified_against_source=sem_mode,
                            is_factually_grounded=False,
                            empirical_reference_value=None,
                            observed_text_value=claim,
                            discrepancy_note="Claim could not be semantically entailed by supplied brand facts.",
                            entailment_label="UNVERIFIED",
                        )
                    )

        # Cross-page contradiction detection
        contradictions: List[CrossPageContradiction] = []
        if pages_content_map:
            c_report = ContradictionDetector.audit_pages(pages_content_map=pages_content_map, domain="site")
            for c in getattr(c_report, "conflicts", None) or []:
                sev = getattr(c, "severity", "MEDIUM")
                sev_str = sev.value if hasattr(sev, "value") else str(sev)
                contradictions.append(
                    CrossPageContradiction(
                        topic=getattr(c, "field", "Policy/Fact Conflict"),
                        page_a_url=getattr(c, "left_surface", ""),
                        page_a_statement=getattr(c, "left_value", ""),
                        page_b_url=getattr(c, "right_surface", ""),
                        page_b_statement=getattr(c, "right_value", ""),
                        conflict_severity=sev_str,
                    )
                )

        total = len(claims)
        score = round((grounded_count / total) * 100.0, 1) if total else 0.0
        if contradictions:
            verdict = f"CONFLICTS_DETECTED ({len(contradictions)} cross-page contradictions; {grounded_count}/{total} claims grounded)"
        elif total == 0:
            verdict = "NO_CLAIMS_EVALUATED"
        elif score >= 80.0:
            verdict = f"HIGH_GROUNDING ({grounded_count}/{total} claims verified)"
        else:
            verdict = f"INSUFFICIENT_GROUNDING ({unsupported_count}/{total} claims unverified)"

        return FactualGroundingPipelineReport(
            total_claims_evaluated=total,
            grounded_claims_count=grounded_count,
            unsupported_claims_count=unsupported_count,
            factual_grounding_score_pct=score,
            validations=validations,
            contradictions_detected=contradictions,
            critic_verdict=verdict,
            evaluation_mode=used_mode,
        )
