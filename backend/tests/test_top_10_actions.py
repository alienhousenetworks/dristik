"""Tests for Top 10 Actions executive roadmap generation."""
import pytest
from app.domain.enums import Category, Severity, BusinessIntent
from app.domain.models import BusinessProfile, Finding, OverallScoreResult
from app.reports.roadmap import RoadmapBuilder


def test_build_top_10_actions():
    builder = RoadmapBuilder()
    profile = BusinessProfile(
        primary_intent=BusinessIntent.LEAD_GENERATION,
        offering_type="B2B AI Platform",
    )

    findings = [
        Finding(
            finding_id="find_009",
            category=Category.UX_CONVERSION,
            severity=Severity.HIGH,
            title="Homepage H1 does not communicate service category",
            finding="H1 is generic.",
            description="H1 lacks clear category statement.",
            recommendation="Rewrite homepage H1 positioning.",
        ),
        Finding(
            finding_id="find_014",
            category=Category.SCHEMA,
            severity=Severity.HIGH,
            title="Missing Service and Organization schema",
            finding="No schema found.",
            description="No structured data found in DOM.",
            recommendation="Add Service schema.",
        ),
    ]

    plan = builder.build_top_10_actions(
        findings=findings,
        business_profile=profile,
        scores=OverallScoreResult(
            overall_score=45.0,
            overall_confidence=0.9,
            evidence_coverage=0.85,
            grade="D",
            health_label="Needs Attention",
        ),
    )

    assert plan is not None
    # One action per real finding; the plan is never padded to 10 with generic actions.
    assert len(plan.actions) == len(findings)
    assert [a.rank for a in plan.actions] == list(range(1, len(findings) + 1))
    assert all(a.related_finding_id for a in plan.actions)
    assert {a.priority for a in plan.actions} <= {"P0", "P1", "P2", "P3"}

    # Check each action has impact, effort, expected outcome, hours, validation
    for action in plan.actions:
        assert action.action
        assert action.impact in ("Very High", "High", "Medium", "Low")
        assert action.effort in ("Low", "Medium", "High")
        assert action.expected_outcome
        assert action.estimated_engineer_hours > 0
        # Each validation step is tied to its own finding, not a generic "Automated retest".
        assert action.related_finding_id in action.validation

    # Hours are the sum of per-action estimates for the real findings only.
    assert plan.total_engineer_hours == sum(a.estimated_engineer_hours for a in plan.actions) > 0

    # Dependency flow is built from the actual findings (not a fixed template), in rank order.
    by_id = {a.related_finding_id: a for a in plan.actions}
    assert set(by_id) == {"find_009", "find_014"}
    flow = plan.dependencies_flow
    assert by_id["find_009"].action in flow and "schema" in flow.lower()
    assert flow.index(by_id["find_009"].action) < flow.lower().index("schema")
