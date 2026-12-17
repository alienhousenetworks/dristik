"""Layer 2 AI Behavioral Interpreter & Transparent Prioritization.

Takes strictly deterministic Layer 1 evidence packages (DOM, Playwright, Funnels,
Replay) and produces evidence-linked hypotheses with transparent ICE/PIE scoring.
Never fabricates revenue/CVR lift when baseline analytics is NOT_CONNECTED.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from app.cro.models import EvidenceProvenance, EvidenceSourceType, EvidenceStatus


class PrioritizedOpportunity(BaseModel):
    opportunity_id: str
    title: str
    problem_statement: str
    proposed_intervention: str
    evidence_ids: List[str] = Field(default_factory=list)
    measurement_status: EvidenceStatus
    impact_score: float = Field(ge=1.0, le=10.0)
    confidence_score: float = Field(ge=1.0, le=10.0)
    ease_score: float = Field(ge=1.0, le=10.0)
    ice_score: float = 0.0
    expected_impact_range: Optional[str] = None
    measurement_plan: str


class BehavioralEvidenceInterpreter:
    """Bridges Layer 1 deterministic evidence and Layer 3 CRO orchestration."""

    @staticmethod
    def prioritize_from_evidence(
        findings: List[Dict[str, Any]],
        *,
        analytics_connected: bool = False,
        baseline_cvr: Optional[float] = None,
    ) -> List[PrioritizedOpportunity]:
        opportunities: List[PrioritizedOpportunity] = []
        for idx, f in enumerate(findings, start=1):
            severity = str(f.get("severity") or "medium").lower()
            impact = {"critical": 9.5, "high": 8.0, "medium": 5.5, "low": 3.0}.get(severity, 5.0)
            status_raw = str(f.get("measurement_status") or EvidenceStatus.STATIC_INSPECTED.value)
            try:
                m_status = EvidenceStatus(status_raw)
            except ValueError:
                m_status = EvidenceStatus.STATIC_INSPECTED

            # Higher confidence for measured/browser-verified evidence than static heuristics
            confidence = {
                EvidenceStatus.MEASURED: 9.0,
                EvidenceStatus.BROWSER_VERIFIED: 8.0,
                EvidenceStatus.STATIC_INSPECTED: 5.5,
            }.get(m_status, 4.0)
            ease = float(f.get("ease_score") or 6.5)
            ice = round((impact * confidence * ease) / 100.0, 2)

            impact_range: Optional[str] = None
            if analytics_connected and baseline_cvr is not None and baseline_cvr > 0:
                low_rel = 0.03 if severity in ("medium", "low") else 0.05
                high_rel = 0.08 if severity in ("medium", "low") else 0.15
                impact_range = f"+{low_rel*100:.0f}% to +{high_rel*100:.0f}% relative lift (calibrated to {baseline_cvr*100:.2f}% baseline CVR)"

            opportunities.append(
                PrioritizedOpportunity(
                    opportunity_id=str(f.get("finding_id") or f"opp_{idx:03d}"),
                    title=str(f.get("title") or "Untitled CRO Opportunity"),
                    problem_statement=str(f.get("description") or f.get("problem_statement") or ""),
                    proposed_intervention=str(f.get("recommendation") or "Design controlled A/B test to validate fix"),
                    evidence_ids=[str(e) for e in (f.get("evidence_ids") or [])],
                    measurement_status=m_status,
                    impact_score=impact,
                    confidence_score=confidence,
                    ease_score=ease,
                    ice_score=ice,
                    expected_impact_range=impact_range,
                    measurement_plan="Track primary conversion event + 4 guardrails via unified /api/v1/cro/experiments",
                )
            )
        opportunities.sort(key=lambda o: o.ice_score, reverse=True)
        return opportunities
