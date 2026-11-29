"""Canonical Chapter Verification Contract & Reproducible Score Provenance (Phase 5).

Enforces two core invariants across SEO, GEO, AEO, CRO, and Complete Audit books:
1. A chapter NEVER passes merely because zero findings were generated; every
   ``VERIFIED_PASS`` requires explicit applicable, executed, and passed checks
   backed by evidence, accounting for execution failures and AI availability.
2. Every score carries deterministic, reproducible provenance (formula, metric
   definition, input findings, input evidence, weights, scope, missing-data
   handling, timestamp, and calculation version). Missing inputs and missing AI
   analysis are NEVER silently replaced with zero or a passing score.
"""
from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Literal, Optional, Sequence

from pydantic import BaseModel, ConfigDict, Field


CALCULATION_VERSION = "dristik_scoring_v5.0"


class ChapterStatus(str, Enum):
    VERIFIED_PASS = "VERIFIED_PASS"
    VERIFIED_FAIL = "VERIFIED_FAIL"
    PARTIALLY_MEASURED = "PARTIALLY_MEASURED"
    NOT_MEASURED = "NOT_MEASURED"
    NOT_APPLICABLE = "NOT_APPLICABLE"
    EXECUTION_FAILED = "EXECUTION_FAILED"
    AI_NOT_AVAILABLE = "AI_NOT_AVAILABLE"
    AI_FAILED_VALIDATION = "AI_FAILED_VALIDATION"


AIExecutionStatus = Literal[
    "NOT_REQUIRED",
    "SUCCEEDED",
    "NOT_AVAILABLE",
    "FAILED_VALIDATION",
]


class ChapterCheckLedger(BaseModel):
    """Explicit check accounting for a report chapter."""

    model_config = ConfigDict(frozen=True)

    chapter_id: str
    applicable_checks: int = 0
    executed_checks: int = 0
    passed_checks: int = 0
    failed_checks: int = 0
    skipped_checks: int = 0
    unmeasured_checks: int = 0
    execution_failed_checks: int = 0
    evidence_ids: List[str] = Field(default_factory=list)
    ai_required: bool = False
    ai_status: AIExecutionStatus = "NOT_REQUIRED"
    status: ChapterStatus = ChapterStatus.NOT_MEASURED
    reason: str = ""


def evaluate_chapter_status(
    *,
    chapter_id: str,
    applicable_checks: int,
    executed_checks: int,
    passed_checks: int,
    failed_checks: int,
    skipped_checks: int = 0,
    unmeasured_checks: int = 0,
    execution_failed_checks: int = 0,
    evidence_ids: Optional[Sequence[str]] = None,
    ai_required: bool = False,
    ai_status: AIExecutionStatus = "NOT_REQUIRED",
    require_evidence_for_pass: bool = False,
) -> ChapterCheckLedger:
    """Deterministically compute ChapterStatus from explicit check counts and AI state.

    Empty findings alone NEVER produce VERIFIED_PASS: at least one applicable check
    must have executed and passed, with all applicable checks executed and zero failures.
    """
    ev_list = list(dict.fromkeys(str(e).strip() for e in (evidence_ids or []) if str(e).strip()))

    if applicable_checks <= 0:
        status = ChapterStatus.NOT_APPLICABLE
        reason = "No applicable checks for this business model / page scope."
    elif execution_failed_checks > 0:
        status = ChapterStatus.EXECUTION_FAILED
        reason = f"{execution_failed_checks} required check(s) failed to execute."
    elif ai_required and ai_status == "NOT_AVAILABLE":
        status = ChapterStatus.AI_NOT_AVAILABLE
        reason = "AI-required analysis could not run because no AI provider was available."
    elif ai_required and ai_status == "FAILED_VALIDATION":
        status = ChapterStatus.AI_FAILED_VALIDATION
        reason = "AI responded for this chapter but failed output validation."
    elif failed_checks > 0:
        status = ChapterStatus.VERIFIED_FAIL
        reason = f"{failed_checks} of {executed_checks} executed applicable check(s) failed."
    elif executed_checks <= 0:
        status = ChapterStatus.NOT_MEASURED
        reason = "Zero applicable checks were executed with sufficient evidence."
    elif executed_checks < applicable_checks or unmeasured_checks > 0 or skipped_checks > 0:
        status = ChapterStatus.PARTIALLY_MEASURED
        reason = (
            f"{executed_checks} of {applicable_checks} applicable check(s) executed "
            f"({unmeasured_checks} unmeasured, {skipped_checks} skipped)."
        )
    elif passed_checks < applicable_checks:
        status = ChapterStatus.PARTIALLY_MEASURED
        reason = f"Only {passed_checks} of {applicable_checks} applicable check(s) verified passing."
    elif require_evidence_for_pass and not ev_list:
        status = ChapterStatus.NOT_MEASURED
        reason = "Checks lacked backing evidence IDs required for VERIFIED_PASS."
    else:
        status = ChapterStatus.VERIFIED_PASS
        reason = f"All {applicable_checks} applicable check(s) executed and passed."

    return ChapterCheckLedger(
        chapter_id=chapter_id,
        applicable_checks=max(0, int(applicable_checks)),
        executed_checks=max(0, int(executed_checks)),
        passed_checks=max(0, int(passed_checks)),
        failed_checks=max(0, int(failed_checks)),
        skipped_checks=max(0, int(skipped_checks)),
        unmeasured_checks=max(0, int(unmeasured_checks)),
        execution_failed_checks=max(0, int(execution_failed_checks)),
        evidence_ids=ev_list,
        ai_required=ai_required,
        ai_status=ai_status,
        status=status,
        reason=reason,
    )


class ReproducibleScoreProvenance(BaseModel):
    """Full audit trail making every numeric score deterministically reproducible."""

    model_config = ConfigDict(frozen=True)

    score_name: str
    score_value: Optional[float] = None
    formula: str
    metric_definition: str
    input_finding_ids: List[str] = Field(default_factory=list)
    input_evidence_ids: List[str] = Field(default_factory=list)
    weights: Dict[str, float] = Field(default_factory=dict)
    applicable_scope: str = "audited_sample"
    missing_data_handling: str = "unmeasured_inputs_remain_none_never_zero"
    measured_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    calculation_version: str = CALCULATION_VERSION
    status: Literal["MEASURED", "PARTIALLY_MEASURED", "NOT_MEASURED", "AI_NOT_AVAILABLE", "AI_FAILED_VALIDATION"] = "NOT_MEASURED"


def build_score_provenance(
    *,
    score_name: str,
    score_value: Optional[float],
    formula: str,
    metric_definition: str,
    weights: Dict[str, float],
    input_finding_ids: Optional[Sequence[str]] = None,
    input_evidence_ids: Optional[Sequence[str]] = None,
    applicable_scope: str = "audited_sample",
    missing_data_handling: str = "unmeasured_inputs_remain_none_never_zero",
    status: Optional[str] = None,
    calculation_version: str = CALCULATION_VERSION,
) -> ReproducibleScoreProvenance:
    """Construct reproducible score provenance; missing inputs or unavailable AI stay None."""
    resolved_status = status
    if resolved_status is None:
        resolved_status = "MEASURED" if score_value is not None else "NOT_MEASURED"
    # Never emit a numeric score when status indicates unmeasured or AI unavailable
    if resolved_status in ("NOT_MEASURED", "AI_NOT_AVAILABLE", "AI_FAILED_VALIDATION"):
        score_value = None

    return ReproducibleScoreProvenance(
        score_name=score_name,
        score_value=round(float(score_value), 2) if score_value is not None else None,
        formula=formula,
        metric_definition=metric_definition,
        input_finding_ids=list(dict.fromkeys(str(x).strip() for x in (input_finding_ids or []) if str(x).strip())),
        input_evidence_ids=list(dict.fromkeys(str(x).strip() for x in (input_evidence_ids or []) if str(x).strip())),
        weights={str(k): round(float(v), 4) for k, v in (weights or {}).items()},
        applicable_scope=applicable_scope,
        missing_data_handling=missing_data_handling,
        measured_at=datetime.now(timezone.utc).isoformat(),
        calculation_version=calculation_version,
        status=resolved_status,  # type: ignore[arg-type]
    )
