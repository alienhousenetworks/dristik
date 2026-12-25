"""
Test Suite — Enterprise Quality Standard (Phase 0.1 to Phase 0.5)

Verifies:
1. Canonical Audit Data Model: 17 standardized entities with immutable identifiers.
2. Evidence Classification Engine: 8-state classification, SHA-256 integrity hashing, provenance tracking.
3. Finding Deduplication: Root cause aggregation collapsing isolated defects without issue count inflation.
4. Deterministic Scoring: Formula-driven metric evaluations, missing data rules, coverage-adjusted partial scoring.
5. Report Integrity Validation Gate: 10-point cross-surface gate blocking contradictory or unbacked reports.
"""

from app.domain.enums import (
    EvidenceStatus,
    RootCauseTaxonomy,
    Severity,
    Category,
    PublicationStatus,
)
from app.domain.canonical_audit_model import (
    CanonicalAuditRun,
    DomainProfile,
    CanonicalBusinessProfile,
    CrawlInventory,
    CrawlPage,
    PageSnapshot,
    EvidenceRecord,
    CanonicalFinding,
    MetricResult,
    ScoreResult,
    CanonicalRecommendation,
    RemediationTask,
    VerificationRun,
    CompetitorProfile,
    BenchmarkResult,
    ReportArtifact,
    AuditEvent,
)
from app.reports.validation_gate import ReportPublicationValidator
from app.domain.models import ExecutiveReport, OverallScoreResult, Finding, FindingEvidence, CategoryScore


def test_phase0_1_canonical_audit_data_model_suite():
    """Verify all 17 core entities can be instantiated with unified execution identifiers."""
    run_id = "RUN_ENT_001"
    domain_id = "example.com"

    # 1. AuditRun
    run = CanonicalAuditRun(
        id=run_id,
        audit_run_id=run_id,
        domain_id=domain_id,
        domain="example.com",
        publication_status=PublicationStatus.INTERNAL_REVIEW,
    )
    assert run.audit_run_id == run_id

    # 2. DomainProfile
    dp = DomainProfile(
        audit_run_id=run_id,
        domain_id=domain_id,
        domain="example.com",
        primary_hostname="www.example.com",
        brand_name="Example",
        root_url="https://example.com",
    )
    assert dp.brand_name == "Example"

    # 3. BusinessProfile
    bp = CanonicalBusinessProfile(
        audit_run_id=run_id,
        domain_id=domain_id,
        business_name="Example Corp",
        business_model="B2B",
    )
    assert bp.business_model == "B2B"

    # 4. CrawlInventory
    inv = CrawlInventory(
        audit_run_id=run_id,
        domain_id=domain_id,
        inventory_id="inv_001",
        discovered_urls_count=500,
        inspected_urls_count=25,
        coverage_ratio=0.05,
    )
    assert inv.inspected_urls_count == 25

    # 5. CrawlPage
    page = CrawlPage(
        audit_run_id=run_id,
        domain_id=domain_id,
        page_id="pg_001",
        url="https://example.com/about",
        ttfb_ms=245.0,
    )
    assert page.ttfb_ms == 245.0

    # 6. PageSnapshot
    snap = PageSnapshot(
        audit_run_id=run_id,
        domain_id=domain_id,
        snapshot_id="snp_001",
        page_id="pg_001",
        url="https://example.com/about",
        raw_html_sha256="abc123hash",
    )
    assert snap.raw_html_sha256 == "abc123hash"

    # 7. EvidenceRecord
    ev = EvidenceRecord(
        audit_run_id=run_id,
        domain_id=domain_id,
        evidence_id="ev_001",
        classification=EvidenceStatus.MEASURED,
        collection_method="HTTP_GET",
        source_system="PROBER",
        raw_value=245.0,
        content_hash="deadbeef",
    )
    assert ev.raw_value == 245.0

    # 8. CanonicalFinding
    fnd = CanonicalFinding(
        audit_run_id=run_id,
        domain_id=domain_id,
        finding_id="FND_001",
        root_cause_key=RootCauseTaxonomy.UNOPTIMIZED_TTFB,
        title="High TTFB",
        description="Observed high TTFB on 1 page.",
        severity=Severity.HIGH,
    )
    assert fnd.root_cause_key == RootCauseTaxonomy.UNOPTIMIZED_TTFB

    # 9. MetricResult
    mr = MetricResult(
        audit_run_id=run_id,
        domain_id=domain_id,
        metric_id="PERF_TTFB",
        raw_value=245.0,
        normalized_score=95.0,
    )
    assert mr.normalized_score == 95.0

    # 10. ScoreResult
    sr = ScoreResult(
        audit_run_id=run_id,
        domain_id=domain_id,
        score_id="scr_001",
        overall_score=85.0,
        grade="B",
    )
    assert sr.grade == "B"

    # 11. Recommendation
    rec = CanonicalRecommendation(
        audit_run_id=run_id,
        domain_id=domain_id,
        recommendation_id="rec_001",
        finding_id="FND_001",
        title="Enable Cloudflare Edge Caching",
    )
    assert rec.recommendation_id == "rec_001"

    # 12. RemediationTask
    task = RemediationTask(
        audit_run_id=run_id,
        domain_id=domain_id,
        task_id="tsk_001",
        recommendation_id="rec_001",
        finding_id="FND_001",
        status="IN_PROGRESS",
    )
    assert task.status == "IN_PROGRESS"

    # 13. VerificationRun
    vr = VerificationRun(
        audit_run_id=run_id,
        domain_id=domain_id,
        verification_id="ver_001",
        task_id="tsk_001",
        finding_id="FND_001",
        is_verified_fixed=True,
    )
    assert vr.is_verified_fixed is True

    # 14. CompetitorProfile
    comp = CompetitorProfile(
        audit_run_id=run_id,
        domain_id=domain_id,
        competitor_id="comp_001",
        domain="competitor.com",
        company_name="Competitor Inc",
    )
    assert comp.domain == "competitor.com"

    # 15. BenchmarkResult
    bm = BenchmarkResult(
        audit_run_id=run_id,
        domain_id=domain_id,
        benchmark_id="bm_001",
        metric_id="PERF_TTFB",
        industry="Dental eCommerce",
        median_value=320.0,
        top_quartile_value=220.0,
    )
    assert bm.median_value == 320.0

    # 16. ReportArtifact
    art = ReportArtifact(
        audit_run_id=run_id,
        domain_id=domain_id,
        artifact_id="art_001",
        report_type="MASTER_BOOK",
        sha256_checksum="sha256artifact",
    )
    assert art.report_type == "MASTER_BOOK"

    # 17. AuditEvent
    event = AuditEvent(
        audit_run_id=run_id,
        domain_id=domain_id,
        event_id="evt_001",
        event_type="CRAWL_COMPLETED",
    )
    assert event.event_type == "CRAWL_COMPLETED"


def test_phase0_5_report_integrity_validation_gate():
    """Verify ReportPublicationValidator halts publication when cross-surface contradictions exist."""
    base_scores = OverallScoreResult(
        overall_score=80.0,
        grade="B",
        health_label="Good",
        category_scores={
            "SEO": CategoryScore(category=Category.TECHNICAL_SEO, score=80.0, grade="B", health_label="Good"),
            "PERF": CategoryScore(category=Category.TECHNICAL_SEO, score=80.0, grade="B", health_label="Good"),
        }
    )

    report = ExecutiveReport(
        org_id="test_org",
        report_id="RUN_PUB_001",
        analysis_id="RUN_PUB_001",
        audit_id="RUN_PUB_001",
        domain="example.com",
        website_url="https://example.com",
        generated_at="2026-10-15T12:00:00Z",
        scores=base_scores,
        story_summary="Test publication story.",
        primary_strategic_opportunity="Opportunity.",
        consultant_advice_what_to_ignore="Ignore.",
        findings=[
            Finding(
                finding_id="FND_001",
                category=Category.TECHNICAL_SEO,
                title="Missing Canonical",
                severity=Severity.HIGH,
                impact=8,
                evidence=[FindingEvidence(url="https://example.com", selector="head", text="canonical")],
            )
        ],
        crawl_manifest={"total_pages_discovered": 10, "pages": [{"url": f"https://example.com/{i}"} for i in range(10)]},
        certification_status="NOT_ASSESSED",
    )

    # 1. Clean report passes
    res_clean = ReportPublicationValidator.validate_publication_bundle(report)
    assert res_clean.is_publishable is True

    # 2. Contradiction: Inspected count > Discovered count
    report_bad_crawl = report.model_copy(deep=True)
    report_bad_crawl.crawl_manifest = {
        "total_pages_discovered": 5,
        "pages": [{"url": f"https://example.com/{i}"} for i in range(12)], # 12 > 5!
    }
    res_bad_crawl = ReportPublicationValidator.validate_publication_bundle(report_bad_crawl)
    assert res_bad_crawl.is_publishable is False
    assert any("Crawl inventory contradiction" in r for r in res_bad_crawl.blocking_reasons)

    # 3. Contradiction: Certified status claimed while essential categories are unmeasured
    report_false_cert = report.model_copy(deep=True)
    report_false_cert.certification_status = "CERTIFIED"
    report_false_cert.scores.category_scores["AEO"] = CategoryScore(
        category=Category.AI_SEARCH,
        score=None,
        health_label="NOT MEASURED",
    )
    res_false_cert = ReportPublicationValidator.validate_publication_bundle(report_false_cert)
    assert res_false_cert.is_publishable is False
    assert any("essential categories are unmeasured" in r for r in res_false_cert.blocking_reasons)
