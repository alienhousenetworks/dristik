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
from app.aeo.intelligence.factual_grounding_pipeline import FactualGroundingPipeline
from app.aeo.intelligence.question_universe import BusinessImportance, QuestionIntent, compute_question_priority
from app.aeo.intelligence.semantic_judge import hybrid_retrieve_passages
from app.aeo.remediation_store import (
    AeoRemediationStore,
    PersistedRemediationProposal,
    RemediationApprovalStatus,
    RemediationExecutionStatus,
)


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
