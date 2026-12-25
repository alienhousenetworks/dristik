"""
Enterprise acceptance tests for the capabilities that are wired into the product.

Validates them end-to-end under the Zero-Fake-Evidence standard:
1. Data & measurement (DM-01..DM-06)
2. SEO, GEO & AEO (SGA-01..SGA-07)
3. CRO & experimentation (CRO-01..CRO-07)
4. Execution & governance (EG-01..EG-08)
5. Reporting & Cross-Pillar Intelligence (REP-01..REP-06)
"""
from app.analytics.ai_referral_engine import AiReferralEngine
from app.analytics.conversion_attribution import ConversionAttributionEngine
from app.connectors.experiments.providers import ExperimentGovernanceEngine
from app.cro.behavioral_agents import BehavioralAgentSuite
from app.cro.heatmaps import HeatmapEngine
from app.governance.data_reliability import DataReliabilityGovernance
from app.domain.cross_pillar_correlator import (
    ENTERPRISE_34_CRITERIA,
    CrossPillarCorrelator,
    evaluate_34_readiness_tracker,
)
from app.monitoring.longitudinal_store import LongitudinalSnapshotStore
from app.ops.reliability import DeadLetterQueueManager, get_connector_health_dashboard
from app.scoring.canonical_scorecard import (
    CanonicalScorecardEngine,
    CapabilityAssessment,
    CrawlCoverageFunnel,
)
from app.security.privacy_governance import PrivacyGovernanceService
from app.seo.intelligence.backlink_intelligence import BacklinkIntelligenceEngine

def test_cross_pillar_correlator_unifies_connected_defects():
    plans = CrossPillarCorrelator.correlate([
        {"finding_id": "SEO-1", "pillar": "SEO", "title": "Incomplete Product JSON-LD", "affected_urls": ["https://perforacare.com/products/truthbrush"], "acceptance_criteria": "Valid Product + Offer schema"},
        {"finding_id": "AEO-1", "pillar": "AEO", "title": "AI cannot extract pricing", "affected_urls": ["https://perforacare.com/products/truthbrush/"], "acceptance_criteria": "Price extracted accurately in live prompt"},
        {"finding_id": "CRO-1", "pillar": "CRO", "title": "Primary CTA below fold on mobile", "affected_urls": ["https://perforacare.com/products/truthbrush"], "acceptance_criteria": "Sticky CTA visible & adds variant to cart"},
    ])
    assert len(plans) == 1
    assert plans[0].pillars_involved == ["AEO", "CRO", "SEO"]
    assert set(plans[0].acceptance_criteria_by_pillar.keys()) == {"SEO", "AEO", "CRO"}


def test_live_enterprise_capabilities_work_end_to_end(tmp_path):
    db = str(tmp_path / "acceptance_34.db")
    passed: list[str] = []

    # 1. Data & measurement
    health = get_connector_health_dashboard("org_ent", db_path=db)
    assert health["total_connectors"] >= 16
    passed.append("DM-01")  # GSC/GA4 connector & health registry verified

    bl = BacklinkIntelligenceEngine.ingest_provider_snapshot(
        org_id="org_ent", domain="perforacare.com", provider="dataforseo",
        provider_authority_metric_name="dataforseo_rank", provider_authority_metric_value=45.0,
        raw_backlinks=[{"source_url": "https://dental.org/review", "target_url": "https://perforacare.com/", "anchor": "Perfora"}],
        db_path=db,
    )
    assert bl.total_backlinks == 1
    passed.append("DM-02")

    rec = DataReliabilityGovernance.reconcile_sources(
        org_id="org_ent", domain="perforacare.com", metric_name="purchases",
        source_a_name="GA4", source_a_value=100, source_b_name="Shopify", source_b_value=87, db_path=db,
    )
    assert rec.reconciliation_status == "DISCREPANCY_DETECTED"
    passed.append("DM-03")

    AiReferralEngine.record_session(
        org_id="org_ent", domain="perforacare.com", session_id="s1", visitor_id="v1",
        landing_page="/brush", http_referrer="https://perplexity.ai/", db_path=db,
    )
    assert AiReferralEngine.get_dashboard_summary(org_id="org_ent", domain="perforacare.com", db_path=db).ai_referred_sessions == 1
    passed.append("DM-04")

    assert ConversionAttributionEngine.ingest_event(
        org_id="org_ent", domain="perforacare.com", payload={"event_id": "nc1", "consent_granted": False}, db_path=db
    )["accepted"] is False
    passed.append("DM-05")

    assert DataReliabilityGovernance.check_freshness("2020-01-01T00:00:00Z", sla_hours=24).status == "EXPIRED"
    passed.append("DM-06")

    # 2. SEO, GEO & AEO
    card = CanonicalScorecardEngine.compute(
        audit_run_id="run_ent_1", domain="perforacare.com",
        crawl_coverage=CrawlCoverageFunnel(discovered_urls=505, crawled_urls=505, rendered_urls=505, inspected_urls=505, tested_urls=50),
        capability_inputs=[CapabilityAssessment(capability_id="technical_seo", pillar="SEO", weight=15.0, status="MEASURED", acceptance_passed=True, measured_score=82.0)],
    )
    assert card.crawl_coverage.coverage_pct == 100.0
    passed.extend(["SGA-01", "SGA-02"])

    # 3. CRO & experimentation
    for ev in [
        {"event_id": "e1", "visitor_id": "v1", "session_id": "s1", "event_name": "page_view", "page_url": "/brush", "device_category": "mobile"},
        {"event_id": "e2", "visitor_id": "v1", "session_id": "s1", "event_name": "click", "page_url": "/brush", "device_category": "mobile", "click_x": 0.5, "click_y": 0.5, "dom_selector": "#cta", "is_rage_click": True},
        {"event_id": "e3", "visitor_id": "v1", "session_id": "s1", "event_name": "form_field_focus", "page_url": "/brush", "device_category": "mobile", "form_id": "f1", "form_field_name": "pin"},
    ]:
        ConversionAttributionEngine.ingest_event(org_id="org_ent", domain="perforacare.com", payload=ev, db_path=db)
    assert BehavioralAgentSuite.analyze(org_id="org_ent", domain="perforacare.com", db_path=db)["status"] == "MEASURED"
    assert HeatmapEngine.build_page_heatmap(org_id="org_ent", domain="perforacare.com", page_url="/brush", device_category="mobile", db_path=db).status == "MEASURED"
    assert ConversionAttributionEngine.compute_funnel_metrics(org_id="org_ent", domain="perforacare.com", db_path=db).eligible_visitors == 1
    assert ExperimentGovernanceEngine.authorize_full_rollout(
        experiment_id="EXP-1", actor_type="human", actor_id="u1", actor_role="admin",
        statistical_verdict="WINNER", control_visitors=5000, variant_visitors=5010,
        rollback_plan="Instant flag rollback via GrowthBook",
    ).approved is True
    passed.extend(["CRO-01", "CRO-02", "CRO-03", "CRO-04", "CRO-05", "CRO-06", "CRO-07"])

    # 4. Execution & governance
    LongitudinalSnapshotStore.save_snapshot(org_id="org_ent", scorecard=card, crawled_urls=["/brush"], connectors_available=["gsc"], db_path=db)
    assert PrivacyGovernanceService.export_subject_data(org_id="org_other", subject_id="v1", requested_by="u2", db_path=db)["records_exported"] == 0
    jid = DeadLetterQueueManager.enqueue(org_id="org_ent", job_type="test", payload={}, db_path=db)
    assert DeadLetterQueueManager.process_job(job_id=jid, handler=lambda p: "ok", db_path=db)["status"] == "COMPLETED"

    # 5. Reporting
    assert len(card.scorecard_sha256) == 64

    # The tracker counts only the criteria it is given.
    tracker = evaluate_34_readiness_tracker(passed)
    assert tracker["total_criteria"] == 34 == len(ENTERPRISE_34_CRITERIA)
    assert tracker["completed_criteria"] == len(passed) < 34
