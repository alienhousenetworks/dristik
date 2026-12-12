"""Regression: pages with no parsed <h1> must not crash the WCAG auditor."""
from app.cro.accessibility.wcag_auditor import DeepWcagAuditor
from app.domain.models import PageEvidence
from app.reporting.contracts.subphase_contract import ExecutionStatus, ReportFinding, coerce_report_findings
from app.reporting.engines.subphase_report_builder import SubPhaseReportBuilder


def test_audit_pages_uses_evidence_h1_when_html_has_none():
    html = "<html><head><title>Home</title></head><body><p>No heading tag here.</p></body></html>"
    pages = [
        PageEvidence(
            url="https://example.com/",
            title="Home",
            raw_html=html,
            h1=["Measured evidence heading"],
        )
    ]

    summary, findings = DeepWcagAuditor.audit_pages(pages)

    heading_violations = [v for v in summary.violations if v.rule_id == "WCAG_1_3_1_HEADING_ORDER"]
    assert heading_violations == []
    assert all(getattr(f, "rule_id", None) != "WCAG_1_3_1_HEADING_ORDER" for f in findings)


def test_audit_pages_reports_missing_h1_without_raising():
    html = "<html><head><title>Home</title></head><body><p>No heading tag here.</p></body></html>"
    pages = [PageEvidence(url="https://example.com/empty", title="Home", raw_html=html, h1=[])]

    summary, _findings = DeepWcagAuditor.audit_pages(pages)

    assert any(v.rule_id == "WCAG_1_3_1_HEADING_ORDER" for v in summary.violations)


def test_build_generic_accepts_claim_statement_strings():
    contract = SubPhaseReportBuilder.build_generic(
        run_id="run_test",
        phase_id="phase_03_pillars",
        phase_name="3. Four Strategic Pillars",
        subphase_id="3.1",
        subphase_title="SEO",
        objective="Evaluate crawlability.",
        agent_id="seo.specialist_workforce",
        agent_model="multi_specialist_pool",
        execution_mode="hybrid",
        duration_ms=10,
        status=ExecutionStatus.COMPLETED,
        input_summary={},
        processing_steps=["Technical indexation audit"],
        structured_output={"pillar": "SEO"},
        evidence_tokens=[],
        findings=["5 page(s) contain multiple H1 heading tags."],
    )

    assert len(contract.findings) == 1
    assert isinstance(contract.findings[0], ReportFinding)
    assert "multiple H1" in contract.findings[0].description
    assert contract.content_hash


def test_coerce_report_findings_keeps_existing_models():
    existing = ReportFinding(
        finding_id="KEEP",
        severity="low",
        title="Already structured",
        description="Already structured",
    )
    coerced = coerce_report_findings([existing, "  ", "Plain statement"])
    assert coerced[0] is existing
    assert len(coerced) == 2  # the blank string is dropped, not turned into a placeholder finding
    observed = ReportFinding.model_validate(coerced[1])
    assert observed.finding_id.startswith("obs_")
    assert observed.description == "Plain statement"
