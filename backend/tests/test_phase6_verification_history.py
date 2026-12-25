"""Tests for Phase 6: Closed-Loop Verification SHA-256 Proof & Historical Snapshot Comparability."""

from app.monitoring.longitudinal_store import LongitudinalSnapshotStore
from app.scoring.canonical_scorecard import (
    CanonicalScorecardEngine,
    CapabilityAssessment,
    CrawlCoverageFunnel,
)


def test_historical_snapshot_flags_coverage_jump_and_tracks_finding_lifecycle(tmp_path):
    db = str(tmp_path / "hist.db")
    c1 = CanonicalScorecardEngine.compute(
        audit_run_id="run_5pages", domain="perforacare.com",
        crawl_coverage=CrawlCoverageFunnel(discovered_urls=505, crawled_urls=5, inspected_urls=5),
        capability_inputs=[CapabilityAssessment(capability_id="technical_seo", pillar="SEO", weight=15.0, status="MEASURED", acceptance_passed=True, measured_score=55.0)],
    )
    c2 = CanonicalScorecardEngine.compute(
        audit_run_id="run_500pages", domain="perforacare.com",
        crawl_coverage=CrawlCoverageFunnel(discovered_urls=505, crawled_urls=500, inspected_urls=500),
        capability_inputs=[CapabilityAssessment(capability_id="technical_seo", pillar="SEO", weight=15.0, status="MEASURED", acceptance_passed=True, measured_score=78.0)],
    )
    LongitudinalSnapshotStore.save_snapshot(
        org_id="org_1", scorecard=c1, crawled_urls=["/a", "/b", "/c", "/d", "/e"],
        connectors_available=["gsc"], findings=[{"signature": "F-OLD"}, {"signature": "F-RECUR"}], db_path=db,
    )
    LongitudinalSnapshotStore.save_snapshot(
        org_id="org_1", scorecard=c2, crawled_urls=["/a", "/b", "/c"] + [f"/p{i}" for i in range(497)],
        connectors_available=["gsc", "ga4"], findings=[{"signature": "F-RECUR"}, {"signature": "F-NEW"}], db_path=db,
    )

    comp = LongitudinalSnapshotStore.compare_runs(
        org_id="org_1", baseline_audit_run_id="run_5pages", current_audit_run_id="run_500pages", db_path=db
    )
    assert comp.coverage_changed is True
    assert comp.is_directly_comparable is False
    assert comp.comparable_url_overlap_count == 3
    assert comp.connectors_added == ["ga4"]
    assert comp.finding_lifecycle == {"new": ["F-NEW"], "fixed": ["F-OLD"], "recurring": ["F-RECUR"]}
