"""Tests for Part 7 (Master Intelligence) and Part 8 (Enterprise Reporting)."""
from __future__ import annotations

import io
import pytest

from app.domain.canonical.root_cause_graph import build_root_cause_graph
from app.domain.canonical.priority_engine import PriorityEngine
from app.domain.canonical.states import LifecycleState
from app.domain.change_intelligence import compare_audit_runs
from app.executive.business_impact import BusinessImpactEvaluator, BusinessPriority, PillarImpactLevel
from app.remediation.remediation_engine import evaluate_remediation_readiness
from app.reports.books.data import BookFinding
from app.reports.books.pdf_qa_gate import evaluate_rendered_pdf
from app.reports.deck.linter import DeckQualityLinter
from app.reports.deck.outline_planner import DECK_PURPOSE_STANDARDS, plan_purpose_deck
from app.verification.state_machine import transition_canonical_lifecycle


def test_root_cause_graph_collapses_cross_pillar_findings_and_wires_dependencies():
    findings = [
        {"finding_id": "SEO-01", "owner": "SEO", "severity": "HIGH", "title": "Vague homepage H1", "affected_urls": ["https://example.com/"], "evidence_ids": ["ev_1"]},
        {"finding_id": "GEO-01", "owner": "GEO", "severity": "HIGH", "title": "Weak heading extractability", "affected_urls": ["https://example.com/"], "evidence_ids": ["ev_2"]},
        {"finding_id": "CRO-01", "owner": "CRO", "severity": "MEDIUM", "title": "Unclear messaging and value prop", "affected_urls": ["https://example.com/"], "evidence_ids": ["ev_3"]},
        {"finding_id": "SEO-02", "owner": "SEO", "severity": "CRITICAL", "title": "robots.txt blocks crawler", "scope": "site", "evidence_ids": ["ev_4"]},
    ]
    graph = build_root_cause_graph(findings)
    assert len(graph.nodes) == 2
    content_rc = next(n for n in graph.nodes if n.category == "content_architecture_headings")
    crawl_rc = next(n for n in graph.nodes if n.category == "crawl_indexation_block")

    assert set(content_rc.affected_pillars) == {"SEO", "GEO", "CRO"}
    assert set(content_rc.related_findings) == {"SEO-01", "GEO-01", "CRO-01"}
    assert content_rc.confirmed_impact is None
    assert crawl_rc.root_cause_id in content_rc.dependency_graph["blocked_by"]
    assert content_rc.root_cause_id in crawl_rc.dependency_graph["blocks"]
    assert crawl_rc.affected_urls == []  # site-scope excluded from URL counts


def test_business_impact_separates_pillar_impacts_and_guards_unmeasured_revenue():
    class _F:
        id = "F-1"
        title = "Checkout form friction blocks order completion"
        severity = "CRITICAL"
        owner = "CRO"
        linked = ("SEO",)
        evidence_state = "VERIFIED"

    imp = BusinessImpactEvaluator.evaluate_finding(_F(), analytics_connected=False)
    assert imp.cro_impact == PillarImpactLevel.HIGH
    assert imp.seo_impact == PillarImpactLevel.HIGH
    assert imp.geo_impact == PillarImpactLevel.NONE
    assert imp.business_priority == BusinessPriority.P0_IMMEDIATE
    assert imp.financial_exposure.is_measured is False
    assert imp.financial_exposure.status == "NOT_MEASURED"


def test_priority_engine_produces_five_lanes_with_rationale():
    findings = [
        {"finding_id": "SEO-01", "owner": "SEO", "severity": "CRITICAL", "title": "robots.txt blocks crawler", "scope": "site"},
        {"finding_id": "GEO-01", "owner": "GEO", "linked": ["SEO", "CRO"], "severity": "HIGH", "title": "Vague homepage H1", "affected_urls": ["/"]},
        {"finding_id": "SEC-01", "owner": "SEO", "severity": "LOW", "title": "Missing HSTS header", "scope": "site"},
    ]
    graph = build_root_cause_graph(findings)
    plan = PriorityEngine.prioritize(graph)
    assert len(plan.immediate_critical_fixes) >= 1
    assert plan.immediate_critical_fixes[0].why_first
    assert plan.immediate_critical_fixes[0].success_criteria
    assert set(plan.to_dict().keys()) == {
        "immediate_critical_fixes",
        "high_value_fixes",
        "technical_improvements",
        "content_improvements",
        "long_term_growth_opportunities",
    }


def test_change_intelligence_and_strict_lifecycle_transition():
    prev = {
        "analysis_id": "run_1",
        "pages": [{"url": "https://ex.com/", "status_code": 200, "title": "Old", "word_count": 500, "schema_types": ["Organization"], "ttfb_ms": 200}],
        "findings": [{"rule_id": "r1", "title": "Missing H1", "severity": "MEDIUM"}],
        "pillar_scores": {"SEO": 70},
        "evidence_ledger": {"ev_1": {}},
    }
    curr = {
        "analysis_id": "run_2",
        "pages": [{"url": "https://ex.com/", "status_code": 500, "title": "New", "word_count": 300, "schema_types": [], "ttfb_ms": 450}],
        "findings": [{"rule_id": "r1", "title": "Missing H1", "severity": "HIGH"}, {"rule_id": "r2", "title": "Broken CTA", "severity": "HIGH"}],
        "pillar_scores": {"SEO": 60},
        "evidence_ledger": {"ev_1": {}, "ev_2": {}},
    }
    diff = compare_audit_runs(prev, curr)
    assert diff.has_regressions is True
    assert len(diff.findings["regressions"]) == 1
    assert len(diff.findings["new"]) == 1
    assert diff.scores["SEO"] == -10.0

    # Developer marking FIXED cannot jump directly to VERIFIED_FIXED
    with pytest.raises(ValueError):
        transition_canonical_lifecycle(LifecycleState.FIXED, LifecycleState.VERIFIED_FIXED, retest_passed=True)
    # Must pass through RETESTED with passing retest
    s = transition_canonical_lifecycle(LifecycleState.FIXED, LifecycleState.RETESTED)
    assert transition_canonical_lifecycle(s, LifecycleState.VERIFIED_FIXED, retest_passed=True) == LifecycleState.VERIFIED_FIXED


def test_remediation_missing_info_workflow():
    finding = {"title": "Vague homepage H1 and value proposition"}
    r_missing = evaluate_remediation_readiness(finding, business_profile={}, framework="nextjs")
    assert r_missing.ready_for_patch is False
    assert len(r_missing.missing_fields) == 3
    assert r_missing.automatable_steps and r_missing.manual_only_steps

    r_ready = evaluate_remediation_readiness(
        finding,
        business_profile={"brand_name": "Acme", "target_audience": "CTOs", "primary_offer": "Cloud DNS"},
        framework="nextjs",
    )
    assert r_ready.ready_for_patch is True


def test_book_finding_12_part_standard():
    bf = BookFinding(source_id="f1", display_id="SEO-01", title="Vague H1", root_cause_id="RC-001")
    parts = bf.standard_12_parts()
    assert list(parts.keys()) == [
        "Finding", "Observation", "Location", "Evidence", "Expected", "Impact",
        "Severity", "Confidence", "Root cause", "Fix", "Verification", "Limitations",
    ]
    assert "[RC-001]" in parts["Root cause"]


def test_pdf_qa_gate_catches_blank_page():
    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.add_blank_page(width=595, height=842)
    buf = io.BytesIO()
    writer.write(buf)
    res = evaluate_rendered_pdf(buf.getvalue(), book="COMPLETE", analytics_connected=False)
    assert res.passed is False
    assert any("Blank page" in b for b in res.blockers)


def test_five_purpose_built_decks_pass_linter():
    for deck_type in DECK_PURPOSE_STANDARDS:
        spec = plan_purpose_deck(deck_type, "alienhousenetworks.com", "2026-12-03")
        errors = DeckQualityLinter.lint_purpose_deck(spec)
        assert errors == [], f"{deck_type} deck failed lint: {errors}"
