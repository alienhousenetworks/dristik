"""
Tests for Phases 5, 6, 7: Strategy Simulation, Patch Validation, Remediation Planning, and Security Trust Boundary.
"""
from app.intelligence.business.opportunity import OpportunityDetector
from app.remediation.planner import RemediationPlanner
from app.domain.models import Finding, BusinessProfile, PageEvidence
from app.domain.enums import Category, Severity


def test_opportunity_detector():
    detector = OpportunityDetector()
    bp = BusinessProfile(business_name="TestCo", niche="Security AI")
    pages = [PageEvidence(url="https://testco.com/", title="Home")]

    opps = detector.detect_opportunities(bp, pages, [])
    assert len(opps) >= 2
    assert any("pricing" in op.title.lower() for op in opps)
    assert any(op.strategic_value in ["Critical", "High"] for op in opps)
    assert all(op.opportunity_score is None or op.opportunity_score >= 0 for op in opps)

def test_patch_validator_and_planner():
    planner = RemediationPlanner()
    bp = BusinessProfile(business_name="Acme Inc", niche="DevOps Workflow", value_proposition="AI workflow engine")
    findings = [
        Finding(
            finding_id="f1",
            category=Category.SCHEMA,
            severity=Severity.HIGH,
            title="Missing Schema",
            description="",
            recommendation=""
        )
    ]

    plan = planner.build_remediation_plan(findings, bp, "https://acme.com")
    assert plan.total_patches >= 1
    assert plan.all_patches_validated is True
    assert plan.status == "PENDING_APPROVAL"

