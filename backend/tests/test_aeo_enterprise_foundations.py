"""Enterprise AEO Foundation Tests:
- Tenant isolation across EvidenceStore, BrandFact, AnalyticsHistory, RemediationStore
- Temporal BrandFact superseding & OUTDATED/CONTRADICTED/SUPPORTED verification
- Hybrid RRF retrieval & content-hash embedding cache
- 12-intent taxonomy & 6-signal prioritization without silent zeroing
- Atomic claim decomposition
- Remediation lifecycle state machine + stale-hash & duplicate-execution guards
"""
from __future__ import annotations

import pytest

from app.aeo.analytics_history import AeoAnalyticsHistoryStore
from app.aeo.evidence_store import AeoEvidenceStore, BrandFact, EvidenceProvenance, EvidenceRecord
from app.aeo.intelligence.factual_grounding_pipeline import FactualGroundingPipeline
from app.aeo.intelligence.question_universe import BusinessImportance, QuestionIntent, compute_question_priority
from app.aeo.intelligence.semantic_judge import hybrid_retrieve_passages
from app.aeo.remediation_store import (
    AeoRemediationStore,
    PersistedRemediationProposal,
    RemediationApprovalStatus,
    RemediationExecutionStatus,
)


def test_evidence_and_temporal_brand_facts_tenant_isolation(tmp_path):
    store = AeoEvidenceStore(db_path=str(tmp_path / "ev.db"))

    ev_a = store.save_evidence(
        EvidenceRecord(
            analysis_id="an_1",
            tenant_id="tenant_a",
            evidence_type="BRAND_FACT",
            source_type="PRICING_PAGE",
            source_url="https://acme.com/pricing",
            extracted_value={"price": 4999, "currency": "INR"},
            provenance=EvidenceProvenance.RAW,
        )
    )
    assert ev_a.content_hash is not None

    # Tenant B cannot read Tenant A's evidence
    assert len(store.list_evidence("tenant_a", "an_1")) == 1
    assert len(store.list_evidence("tenant_b", "an_1")) == 0

    # Record temporal brand facts: Dec price superseded by Jan price
    f1 = store.record_brand_fact(
        BrandFact(
            tenant_id="tenant_a",
            entity_id="ent_acme",
            predicate="product_price",
            value="4999",
            unit="INR",
            evidence_id=ev_a.evidence_id,
            valid_from="2025-12-01T00:00:00Z",
        )
    )
    f2 = store.record_brand_fact(
        BrandFact(
            tenant_id="tenant_a",
            entity_id="ent_acme",
            predicate="product_price",
            value="5499",
            unit="INR",
            evidence_id=ev_a.evidence_id,
            valid_from="2026-01-01T00:00:00Z",
        )
    )

    active = store.get_brand_facts("tenant_a", "ent_acme", active_only=True)
    all_hist = store.get_brand_facts("tenant_a", "ent_acme", active_only=False)
    assert len(active) == 1 and active[0].value == "5499"
    assert len(all_hist) == 2
    assert all_hist[0].valid_until == "2026-01-01T00:00:00Z"
    assert store.get_brand_facts("tenant_b", "ent_acme", active_only=False) == []

    # Verify atomic claims against temporal brand facts
    verdicts = FactualGroundingPipeline.verify_against_brand_facts(
        claims=[
            "The product price is 4999 INR.",  # Matches superseded fact -> OUTDATED
            "The product price is 5499 INR.",  # Matches active fact -> SUPPORTED
            "The product price is 9999 INR.",  # Conflicts with active fact -> CONTRADICTED
        ],
        brand_facts=all_hist,
    )
    assert verdicts[0]["status"] == "OUTDATED"
    assert verdicts[0]["requires_human_review"] is True
    assert verdicts[1]["status"] == "SUPPORTED"
    assert verdicts[2]["status"] == "CONTRADICTED"
    assert verdicts[2]["requires_human_review"] is True


def test_analytics_history_tenant_isolation(tmp_path):
    store = AeoAnalyticsHistoryStore(db_path=str(tmp_path / "hist.db"))
    store.record_snapshot("an_1", "acme.com", {"score": 80}, tenant_id="org_1")
    store.record_snapshot("an_2", "acme.com", {"score": 40}, tenant_id="org_2")

    h1 = store.get_domain_history("acme.com", tenant_id="org_1")
    h2 = store.get_domain_history("acme.com", tenant_id="org_2")
    assert len(h1) == 1 and h1[0]["analysis_id"] == "an_1"
    assert len(h2) == 1 and h2[0]["analysis_id"] == "an_2"


def test_12_intent_taxonomy_and_6_signal_priority():
    assert len(QuestionIntent) == 12
    # Missing signals (None) are excluded rather than silently zeroed
    p_partial = compute_question_priority(
        QuestionIntent.PRICING_POLICY,
        BusinessImportance.CRITICAL,
        demand_evidence=90.0,
        brand_relevance=80.0,
    )
    assert p_partial == round((0.25 * 90.0 + 0.20 * 80.0) / 0.45, 1)


def test_hybrid_rrf_retrieval_and_atomic_claims():
    docs = [
        "Our enterprise SLA guarantees 99.99% uptime with 24/7 support.",
        "Free shipping is available on orders above $50 with 3-day delivery.",
    ]
    ranked, mode = hybrid_retrieve_passages(
        queries=["What is the free shipping minimum order?"],
        documents=docs,
        top_k=2,
        use_embeddings=False,
    )
    assert mode == "TFIDF_COSINE_FALLBACK"
    assert ranked[0][0][0] == 1  # shipping doc ranked first

    claims = FactualGroundingPipeline.decompose_atomic_claims(
        "Company X offers free shipping on orders above $50 and provides delivery within 3 days."
    )
    assert len(claims) == 2


def test_remediation_lifecycle_and_safety_guards(tmp_path):
    store = AeoRemediationStore(db_path=str(tmp_path / "rem.db"))
    prop = store.create_proposal(
        PersistedRemediationProposal(
            tenant_id="org_1",
            analysis_id="an_1",
            finding_id="F-001",
            target_url="https://acme.com/pricing",
            original_content_hash="sha256_orig",
            proposed_content={"html": "<section class='direct-answer'>Price is $99.</section>"},
            evidence_ids=["ev_1"],
        )
    )
    assert prop.approval_status == RemediationApprovalStatus.PENDING_REVIEW

    # Cannot execute before approval
    with pytest.raises(ValueError, match="APPROVED"):
        store.execute("org_1", prop.proposal_id, current_content_hash="sha256_orig")

    # Cross-tenant approval blocked
    assert store.approve("org_2", prop.proposal_id, approver="hacker") is None

    # Approve as org_1
    approved = store.approve("org_1", prop.proposal_id, approver="admin@acme.com")
    assert approved is not None and approved.execution_status == RemediationExecutionStatus.READY_TO_EXECUTE

    # Stale hash rejected
    with pytest.raises(ValueError, match="Stale proposal"):
        store.execute("org_1", prop.proposal_id, current_content_hash="sha256_changed")

    # Valid execution succeeds
    executed = store.execute("org_1", prop.proposal_id, current_content_hash="sha256_orig", adapter="GITHUB_PR")
    assert executed.execution_status == RemediationExecutionStatus.EXECUTED
    assert executed.execution_artifact["rollback_available"] is True

    # Duplicate execution blocked
    with pytest.raises(ValueError, match="Duplicate"):
        store.execute("org_1", prop.proposal_id, current_content_hash="sha256_orig")

    # Verify post-execution
    verified = store.mark_verified("org_1", prop.proposal_id, verified=True, verification_note="Re-crawl confirmed.")
    assert verified is not None and verified.execution_status == RemediationExecutionStatus.VERIFIED
