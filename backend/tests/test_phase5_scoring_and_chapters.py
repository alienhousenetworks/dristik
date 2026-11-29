"""Phase 5 (P1) Scoring & Chapter Verification Regression Suite.

Covers all 4 Phase 5 workstreams and 6 acceptance criteria:
- 5.1 8-state ChapterStatus contract (VERIFIED_PASS, VERIFIED_FAIL, PARTIALLY_MEASURED, NOT_MEASURED, NOT_APPLICABLE, EXECUTION_FAILED, AI_NOT_AVAILABLE, AI_FAILED_VALIDATION)
- 5.2 Explicit check-ledger pass conditions (empty findings NEVER mean pass; every VERIFIED_PASS has actual executed & passed checks)
- 5.3 Reproducible score provenance across AEO, GEO, and CRO (missing data never treated as 0; missing AI never becomes low/passing score)
- 5.4 Canonical report counts reconciliation & report_integrity_gate enforcement
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.aeo.scoring import AeoMetricsCalculator
from app.domain.enums import Category, Severity
from app.domain.models import Finding
from app.domain.scoring.chapter_verification import (
    ChapterStatus,
    build_score_provenance,
    evaluate_chapter_status,
)
from app.geo.intelligence.geo_scorecard import GeoScorecardEngine
from app.report_finding_registry import compute_canonical_report_counts
from app.report_integrity_gate import validate_final_report
from app.reports.agentic_chapter_synthesizer import AgenticChapterSynthesizer
from app.reports.plain_english_engine import generate_section_explanation


# ---------------------------------------------------------------------------
# 5.1 & 5.2 Chapter status contract & explicit pass conditions
# ---------------------------------------------------------------------------

def test_5_1_all_8_chapter_states_and_empty_findings_never_pass():
    assert evaluate_chapter_status(
        chapter_id="c_na", applicable_checks=0, executed_checks=0, passed_checks=0, failed_checks=0
    ).status == ChapterStatus.NOT_APPLICABLE

    # Empty findings with 0 executed checks MUST be NOT_MEASURED (NEVER VERIFIED_PASS)
    assert evaluate_chapter_status(
        chapter_id="c_nm", applicable_checks=4, executed_checks=0, passed_checks=0, failed_checks=0
    ).status == ChapterStatus.NOT_MEASURED

    assert evaluate_chapter_status(
        chapter_id="c_ef", applicable_checks=4, executed_checks=1, passed_checks=0, failed_checks=0, execution_failed_checks=1
    ).status == ChapterStatus.EXECUTION_FAILED

    assert evaluate_chapter_status(
        chapter_id="c_ai_na", applicable_checks=4, executed_checks=4, passed_checks=4, failed_checks=0, ai_required=True, ai_status="NOT_AVAILABLE"
    ).status == ChapterStatus.AI_NOT_AVAILABLE

    assert evaluate_chapter_status(
        chapter_id="c_ai_fv", applicable_checks=4, executed_checks=4, passed_checks=4, failed_checks=0, ai_required=True, ai_status="FAILED_VALIDATION"
    ).status == ChapterStatus.AI_FAILED_VALIDATION

    assert evaluate_chapter_status(
        chapter_id="c_fail", applicable_checks=4, executed_checks=4, passed_checks=3, failed_checks=1
    ).status == ChapterStatus.VERIFIED_FAIL

    assert evaluate_chapter_status(
        chapter_id="c_part", applicable_checks=4, executed_checks=2, passed_checks=2, failed_checks=0, unmeasured_checks=2
    ).status == ChapterStatus.PARTIALLY_MEASURED

    assert evaluate_chapter_status(
        chapter_id="c_pass", applicable_checks=4, executed_checks=4, passed_checks=4, failed_checks=0
    ).status == ChapterStatus.VERIFIED_PASS


def test_5_2_synthesizer_and_plain_english_never_claim_compliance_from_empty_findings():
    # Plain-English engine reflects real chapter state, not SAMPLE_TESTED_CLEAN on empty findings
    nm_exp = generate_section_explanation("sec-technical-seo", "Technical SEO", findings=[], pages_crawled=5)
    assert nm_exp.evidence_status == "NOT_MEASURED"

    ai_exp = generate_section_explanation(
        "sec-geo", "GEO", findings=[], pages_crawled=5, chapter_status="AI_NOT_AVAILABLE"
    )
    assert ai_exp.evidence_status == "AI_NOT_AVAILABLE"

    pass_exp = generate_section_explanation(
        "sec-technical-seo",
        "Technical SEO",
        findings=[],
        pages_crawled=5,
        chapter_status="VERIFIED_PASS",
        executed_checks=4,
        passed_checks=4,
        applicable_checks=4,
    )
    assert pass_exp.evidence_status == "VERIFIED_PASS"

    # Chapter synthesizer does not emit generic "remain compliant" when defects is empty
    book = SimpleNamespace(
        domain="example.com",
        business_name="Example Corp",
        target_audience="Buyers",
        crawled_pages_count=5,
        total_pages_discovered=5,
    )
    narr = AgenticChapterSynthesizer.synthesize_narrative(
        book=book,
        number="06",
        section={"id": "sec-technical-seo", "title": "Technical SEO & Security"},
        findings=[],
        is_geo=False,
    )
    blob = f"{narr.get('executive_summary', '')} {narr.get('business_risk', '')}".lower()
    assert "remain compliant" not in blob
    assert "adhere to optimal" not in blob


# ---------------------------------------------------------------------------
# 5.3 Reproducible scores across AEO & GEO (missing data never 0)
# ---------------------------------------------------------------------------

def test_5_3_reproducible_score_provenance_on_aeo_and_geo():
    geo_sc = GeoScorecardEngine.calculate_two_layer_scorecard(
        entity_clarity_score=80.0,
        content_extractability_score=70.0,
        crawler_accessibility_score=90.0,
        factual_grounding_score=60.0,
        live_connectors_ran=False,
    )
    assert "geo_layer_1_readiness" in geo_sc.score_provenance
    assert "geo_layer_2_visibility" in geo_sc.score_provenance
    l1 = geo_sc.score_provenance["geo_layer_1_readiness"]
    l2 = geo_sc.score_provenance["geo_layer_2_visibility"]
    assert l1["formula"] and l1["calculation_version"] and l1["measured_at"] and l1["weights"]
    assert l1["score_value"] == geo_sc.layer_1_readiness_score
    assert l2["status"] == "NOT_MEASURED" and l2["score_value"] is None

    aeo_sc = AeoMetricsCalculator.calculate(SimpleNamespace(page_reports=[], findings=[]))
    assert "aeo_content_readiness" in aeo_sc.score_provenance
    assert "aeo_technical_eligibility" in aeo_sc.score_provenance
    assert aeo_sc.score_provenance["aeo_content_readiness"]["score_value"] is None
    assert aeo_sc.score_provenance["aeo_technical_eligibility"]["score_value"] is None

    # Missing AI analysis never becomes a numeric score
    ai_prov = build_score_provenance(
        score_name="ai_narrative_quality",
        score_value=75.0,
        formula="ai_eval",
        metric_definition="AI quality score",
        weights={"ai": 1.0},
        status="AI_NOT_AVAILABLE",
    )
    assert ai_prov.score_value is None


# ---------------------------------------------------------------------------
# 5.4 Canonical counts reconciliation & report_integrity_gate enforcement
# ---------------------------------------------------------------------------

def test_5_4_canonical_counts_and_integrity_gate_block_false_pass_and_drift():
    f1 = Finding(
        finding_id="find_c1",
        category=Category.TECHNICAL_SEO,
        severity=Severity.CRITICAL,
        title="Missing canonical",
        rule_id="SEO-001",
        affected_urls=["https://example.com/a", "https://example.com/b"],
        evidence_ids=["EV_1"],
        verified_state="VERIFIED",
    )
    f2 = Finding(
        finding_id="find_h1",
        category=Category.UX_CONVERSION,
        severity=Severity.HIGH,
        title="Broken checkout CTA",
        rule_id="CRO-002",
        affected_urls=["https://example.com/b"],
        evidence_ids=["EV_2"],
        verified_state="VERIFIED",
    )
    led_pass = evaluate_chapter_status(
        chapter_id="ch_1", applicable_checks=3, executed_checks=3, passed_checks=3, failed_checks=0
    )
    counts = compute_canonical_report_counts(
        SimpleNamespace(findings=[f1, f2]),
        chapter_ledgers=[led_pass],
    )
    assert counts.critical == 1
    assert counts.high == 1
    assert counts.total_findings == 2
    assert counts.affected_pages == 2
    assert counts.evidence_references == 2
    assert counts.passed_checks == 3
    assert counts.executed_checks == 3

    # Integrity gate MUST block a chapter falsely marked VERIFIED_PASS with 0 executed checks
    bad_pass_report = SimpleNamespace(
        findings=[f1],
        evidence_ledger={"EV_1": {"id": "EV_1"}},
        scores=SimpleNamespace(overall_score=80.0, category_scores={}),
        chapter_ledgers=[{"chapter_id": "ch_fake", "status": "VERIFIED_PASS", "executed_checks": 0, "applicable_checks": 3, "failed_checks": 0}],
    )
    with pytest.raises(ValueError, match="VERIFIED_PASS with 0 executed checks"):
        validate_final_report(bad_pass_report)

    # Integrity gate MUST block summary_counts drift against canonical registry
    drift_report = SimpleNamespace(
        findings=[f1, f2],
        evidence_ledger={"EV_1": {"id": "EV_1"}, "EV_2": {"id": "EV_2"}},
        scores=SimpleNamespace(overall_score=80.0, category_scores={}),
        summary_counts={"critical": 99},
    )
    with pytest.raises(ValueError, match="disagrees with canonical registry"):
        validate_final_report(drift_report)
