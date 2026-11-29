"""
Independent AI Critic Review (Phase 6.6).

Distinct from both specialist generation and deterministic Python evidence
verification. Challenges specialist diagnoses for unsupported conclusions,
missing evidence, incorrect root causes, unsupported numbers, irrelevant
recommendations, inconsistent severity, missing implementation details,
contradictions, and unjustified business impact.

A critic's approval NEVER marks a finding evidence-verified on its own.
"""
from __future__ import annotations

import json
import logging
from typing import Any, Dict, List, Literal, Optional, Sequence

from pydantic import BaseModel, Field

from app.domain.ai.execution_contract import (
    AIFailureCode,
    AIOperationResult,
    AIOperationStatus,
    classify_ai_exception,
    utc_iso_now,
)

logger = logging.getLogger("dristik.ai.independent_critic")


class CriticReviewResult(BaseModel):
    """Structured output of an independent AI critic review."""

    review_status: AIOperationStatus = AIOperationStatus.PENDING
    decision: Literal["approved", "needs_revision", "rejected", "not_reviewed"] = "not_reviewed"
    issues: List[str] = Field(default_factory=list)
    unsupported_claims: List[str] = Field(default_factory=list)
    missing_evidence: List[str] = Field(default_factory=list)
    required_revisions: List[str] = Field(default_factory=list)
    reviewer_model: Optional[str] = None
    operation: AIOperationResult
    evidence_verified_by_critic: bool = False  # Always False: deterministic verification is separate.


_CRITIC_SYSTEM_PROMPT = (
    "You are an independent adversarial audit critic reviewing a specialist's finding.\n"
    "Challenge the specialist's work strictly against the attached original evidence:\n"
    "1. Unsupported conclusions\n"
    "2. Missing evidence references\n"
    "3. Incorrect root causes\n"
    "4. Unsupported numerical claims\n"
    "5. Irrelevant recommendations for the business model/page type\n"
    "6. Inconsistent or inflated severity\n"
    "7. Missing implementation details\n"
    "8. Contradictions with other findings\n"
    "9. Unjustified business impact claims\n\n"
    'Return valid JSON ONLY: {"decision": "approved|needs_revision|rejected", '
    '"issues": [...], "unsupported_claims": [...], "missing_evidence": [...], '
    '"required_revisions": [...]}'
)


def _as_str_list(value: Any) -> List[str]:
    if not isinstance(value, list):
        return []
    return [str(v).strip() for v in value if str(v or "").strip()]


async def review_specialist_finding_with_critic(
    *,
    finding: Any,
    evidence_records: Sequence[Any],
    specialist_diagnosis: str,
    specialist_recommendation: str = "",
    severity_justification: str = "",
    business_impact_explanation: str = "",
    other_findings: Sequence[Any] = (),
    client: Optional[Any] = None,
    tier_id: Optional[str] = None,
    operation_id: str = "independent_critic_review",
) -> CriticReviewResult:
    """Run an independent AI critic pass without silently fabricating approval."""
    # Check tier entitlement first (Basic / Starter have critic_mode='none')
    if tier_id:
        from app.domain.commercial.tiers import get_tier_spec

        spec = get_tier_spec(tier_id)
        if spec.features.critic_mode == "none":
            op = AIOperationResult.not_included(
                operation_id,
                reason=f"Tier '{spec.id}' does not include independent AI critic review (critic_mode=none).",
            )
            return CriticReviewResult(
                review_status=op.status,
                decision="not_reviewed",
                reviewer_model=None,
                operation=op,
            )

    if client is None:
        try:
            from app.core.inference.llm_client import LLMClient

            client = LLMClient()
        except Exception as exc:
            code, reason = classify_ai_exception(exc)
            op = AIOperationResult.not_available(operation_id, failure_code=code, reason=reason)
            return CriticReviewResult(review_status=op.status, decision="not_reviewed", operation=op)

    provider = getattr(client, "provider", None) or "configured_provider"
    model = getattr(client, "model", None) or "configured_model"
    if not getattr(client, "available", True):
        op = AIOperationResult.not_available(
            operation_id,
            failure_code=AIFailureCode.MISSING_API_KEY,
            reason="Required AI provider API key is not configured for independent critic review.",
            provider=provider,
            model=model,
        )
        return CriticReviewResult(review_status=op.status, decision="not_reviewed", reviewer_model=None, operation=op)

    payload = {
        "finding": {
            "finding_id": getattr(finding, "finding_id", None) if not isinstance(finding, dict) else finding.get("finding_id"),
            "title": getattr(finding, "title", None) if not isinstance(finding, dict) else finding.get("title"),
            "severity": str(getattr(finding, "severity", "")) if not isinstance(finding, dict) else str(finding.get("severity", "")),
        },
        "specialist_diagnosis": specialist_diagnosis,
        "specialist_recommendation": specialist_recommendation,
        "severity_justification": severity_justification,
        "business_impact_explanation": business_impact_explanation,
        "evidence": [
            (e.model_dump() if hasattr(e, "model_dump") else (e if isinstance(e, dict) else str(e)))
            for e in (evidence_records or [])[:10]
        ],
        "other_findings": [
            str(getattr(f, "title", f) if not isinstance(f, dict) else f.get("title", ""))
            for f in (other_findings or [])[:10]
        ],
    }
    user_prompt = json.dumps(payload, ensure_ascii=False, default=str)
    started_at = utc_iso_now()

    try:
        if hasattr(client, "generate_chat_completion"):
            resp = await client.generate_chat_completion(
                model=model,
                system_prompt=_CRITIC_SYSTEM_PROMPT,
                user_prompt=user_prompt,
                temperature=0.1,
                max_tokens=700,
                response_format="DEFAULT",
            )
            raw_text = (resp.get("content") or resp.get("text") or "") if isinstance(resp, dict) else str(resp)
        elif hasattr(client, "complete"):
            raw_text = await client.complete(prompt=f"{_CRITIC_SYSTEM_PROMPT}\n\n{user_prompt}", max_tokens=700)
        else:
            op = AIOperationResult.not_available(
                operation_id,
                failure_code=AIFailureCode.PROVIDER_NOT_CONFIGURED,
                reason="AI client does not expose a supported completion method.",
                provider=provider,
                model=model,
            )
            return CriticReviewResult(review_status=op.status, decision="not_reviewed", operation=op)

        from app.core.inference.json_repair import repair_and_parse_json

        parsed = repair_and_parse_json(raw_text)
        if not isinstance(parsed, dict):
            op = AIOperationResult.failed_validation(
                operation_id,
                failure_code=AIFailureCode.INVALID_MODEL_RESPONSE,
                reason="Independent critic returned non-JSON or unparseable output.",
                provider=provider,
                model=model,
                started_at=started_at,
            )
            return CriticReviewResult(review_status=op.status, decision="not_reviewed", reviewer_model=model, operation=op)

        raw_decision = str(parsed.get("decision") or "").strip().lower()
        if raw_decision not in ("approved", "needs_revision", "rejected"):
            op = AIOperationResult.failed_validation(
                operation_id,
                failure_code=AIFailureCode.INVALID_OUTPUT_SCHEMA,
                reason=f"Independent critic returned invalid decision '{raw_decision}'.",
                provider=provider,
                model=model,
                started_at=started_at,
            )
            return CriticReviewResult(review_status=op.status, decision="not_reviewed", reviewer_model=model, operation=op)

        op = AIOperationResult.completed(
            operation_id,
            provider=provider,
            model=model,
            started_at=started_at,
            output_id=f"critic_{payload['finding'].get('finding_id') or 'unknown'}",
            validation_status="passed",
        )
        return CriticReviewResult(
            review_status=op.status,
            decision=raw_decision,  # type: ignore[arg-type]
            issues=_as_str_list(parsed.get("issues")),
            unsupported_claims=_as_str_list(parsed.get("unsupported_claims")),
            missing_evidence=_as_str_list(parsed.get("missing_evidence")),
            required_revisions=_as_str_list(parsed.get("required_revisions")),
            reviewer_model=model,
            operation=op,
            evidence_verified_by_critic=False,
        )
    except Exception as exc:
        code, reason = classify_ai_exception(exc)
        op = AIOperationResult.failed(
            operation_id,
            failure_code=code,
            reason=reason,
            provider=provider,
            model=model,
            started_at=started_at,
        )
        return CriticReviewResult(
            review_status=op.status,
            decision="not_reviewed",
            reviewer_model=model,
            operation=op,
        )
