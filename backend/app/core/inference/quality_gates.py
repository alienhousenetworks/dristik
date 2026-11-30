"""Quantitative quality-gate evaluator for comparing candidate optimization runs against the Week 1 baseline."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List


@dataclass(frozen=True)
class AuditQualityMetrics:
    finding_correctness_pct: float
    issue_coverage_pct: float
    critic_rejection_rate_pct: float
    copy_tie_or_win_pct: float
    copy_factual_errors: int
    citation_grounded_pct: float
    first_try_parse_pct: float


def evaluate_quality_gates(
    baseline: AuditQualityMetrics,
    candidate: AuditQualityMetrics,
    *,
    min_first_try_parse_pct: float = 99.0,
) -> Dict[str, object]:
    """Evaluate all 6 optimization quality gates and return per-gate results + overall pass."""
    checks: Dict[str, bool] = {
        "finding_correctness": candidate.finding_correctness_pct >= (baseline.finding_correctness_pct - 2.0),
        "issue_coverage": candidate.issue_coverage_pct >= (baseline.issue_coverage_pct - 3.0),
        "critic_rejection_rate": abs(candidate.critic_rejection_rate_pct - baseline.critic_rejection_rate_pct) <= 3.0,
        "copy_quality": candidate.copy_tie_or_win_pct >= 80.0 and candidate.copy_factual_errors == 0,
        "citation_integrity": candidate.citation_grounded_pct >= 100.0,
        "output_validity": candidate.first_try_parse_pct >= min_first_try_parse_pct,
    }
    failed: List[str] = [name for name, ok in checks.items() if not ok]
    return {
        "passed": len(failed) == 0,
        "failed_gates": failed,
        "checks": checks,
    }
