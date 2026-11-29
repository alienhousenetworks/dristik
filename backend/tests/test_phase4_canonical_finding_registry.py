"""Phase 4 (P1) Canonical Finding Registry & Deduplication Regression Suite.

Covers all 5 Phase 4 workstreams and 6 acceptance criteria:
- 4.1 Deterministic canonical finding identity (rule_id, root_cause_key, page_scope, observation_key — never title-only)
- 4.2 Standardized 17-field CanonicalFindingRecord structure
- 4.3 Lossless merge across multiple agents (evidence sets, URLs, observations, source agents, sub-issues, severity)
- 4.4 CRO imported findings preserve original evidence/verification state (never fabricate Observed / Verified defect)
- 4.5 CRO chapter builder separates page_refs from evidence_refs and normalizes limitations without TypeError
"""
from __future__ import annotations

from types import SimpleNamespace

from app.cro.engine import build_from_executive_report
from app.cro.reports.builder import CROReportBuilder
from app.domain.enums import Category, Severity, VerificationStatus
from app.domain.models import Finding, FindingEvidence
from app.report_finding_registry import (
    CanonicalFindingRecord,
    canonicalize_report_findings,
    compute_canonical_finding_identity,
    to_canonical_finding_record,
)
from app.reports.narrative_validator import verified_findings_for_reporting
from app.seo.audit.findings.deduplicator import FindingDeduplicator


# ---------------------------------------------------------------------------
# 4.1 Deterministic canonical finding identity (NO title-only matching)
# ---------------------------------------------------------------------------

def test_4_1_identity_is_deterministic_and_independent_of_title():
    f1 = {
        "title": "Missing canonical tag on product pages",
        "rule_id": "SEO-001",
        "root_cause_key": "missing_canonical",
        "page_scope": "product_template",
        "observation_key": "canonical_absent",
    }
    f2 = {
        "title": "Product URLs do not declare rel=canonical",
        "rule_id": "SEO-001",
        "root_cause_key": "missing_canonical",
        "page_scope": "product_template",
        "observation_key": "canonical_absent",
    }
    f3_different_scope = {
        "title": "Missing canonical tag on product pages",  # Same title, DIFFERENT scope/rule!
        "rule_id": "SEO-001",
        "root_cause_key": "missing_canonical",
        "page_scope": "blog_template",
        "observation_key": "canonical_absent",
    }

    id1 = compute_canonical_finding_identity(f1)
    id2 = compute_canonical_finding_identity(f2)
    id3 = compute_canonical_finding_identity(f3_different_scope)

    assert id1.canonical_finding_id == id2.canonical_finding_id
    assert id1.canonical_finding_id != id3.canonical_finding_id
    assert id1.canonical_finding_id.startswith("cf_")


# ---------------------------------------------------------------------------
# 4.2 Standardized 17-field finding structure
# ---------------------------------------------------------------------------

def test_4_2_standardized_17_field_canonical_finding_record():
    raw = {
        "finding_id": "find_1",
        "rule_id": "SEO-001",
        "category": "TECHNICAL_SEO",
        "title": "Missing canonical link",
        "description": "No rel=canonical link tag found in document head.",
        "expected_condition": "Self-referencing rel=canonical present",
        "root_cause": "Product template omits canonical head tag",
        "affected_urls": ["https://shop.example/products/a"],
        "affected_templates": ["product_template"],
        "evidence_ids": ["EV_001"],
        "severity": "HIGH",
        "confidence": 0.9,
        "verified_state": "VERIFIED",
        "applicability": {"applicable": True, "mode": "applicable"},
        "recommendation": "Add rel=canonical to product layout.",
        "ai_analysis": "Canonical omission risks duplicate indexing.",
        "limitations": ["Sampled crawl"],
    }
    rec = to_canonical_finding_record(raw)
    assert isinstance(rec, CanonicalFindingRecord)
    assert rec.canonical_finding_id.startswith("cf_")
    assert rec.rule_id == "seo-001"
    assert rec.pillar == "seo"
    assert rec.category == "TECHNICAL_SEO"
    assert rec.observation
    assert rec.expected_condition == "Self-referencing rel=canonical present"
    assert rec.root_cause_diagnosis == "Product template omits canonical head tag"
    assert rec.affected_urls == ["https://shop.example/products/a"]
    assert rec.affected_templates == ["product_template"]
    assert rec.evidence_refs == ["EV_001"]
    assert rec.severity == "HIGH"
    assert rec.confidence == 0.9
    assert rec.verification_state == "VERIFIED"
    assert rec.applicability == {"applicable": True, "mode": "applicable"}
    assert rec.recommendation == "Add rel=canonical to product layout."
    assert rec.ai_analysis_status == "GENERATED"
    assert rec.limitations == ["Sampled crawl"]


# ---------------------------------------------------------------------------
# 4.3 Lossless merge across multiple agents
# ---------------------------------------------------------------------------

def test_4_3_merge_preserves_both_evidence_sets_urls_observations_agents_subissues_and_severity():
    agent_a = {
        "finding_id": "find_seo_canon",
        "rule_id": "SEO-001",
        "root_cause_key": "missing_canonical",
        "page_scope": "product_template",
        "observation_key": "canonical_absent",
        "title": "Product pages missing canonical tag",
        "description": "SEO crawler found no canonical tag on /products/a.",
        "affected_urls": ["https://shop.example/products/a"],
        "evidence_ids": ["EV_SEO_1"],
        "evidence": [{"evidence_id": "EV_SEO_1", "url": "https://shop.example/products/a"}],
        "agent_id": "seo.technical.v3",
        "sub_issues": ["Missing canonical on /products/a"],
        "severity": "MEDIUM",
    }
    agent_b = {
        "finding_id": "find_crawl_canon",
        "rule_id": "SEO-001",
        "root_cause_key": "missing_canonical",
        "page_scope": "product_template",
        "observation_key": "canonical_absent",
        "title": "Duplicate product URLs lack canonical link",
        "description": "Crawl auditor detected missing canonical on /products/b.",
        "affected_urls": ["https://shop.example/products/b"],
        "evidence_ids": ["EV_CRAWL_2"],
        "evidence": [{"evidence_id": "EV_CRAWL_2", "url": "https://shop.example/products/b"}],
        "agent_id": "seo.crawl.v3",
        "sub_issues": ["Missing canonical on /products/b"],
        "severity": "HIGH",
    }

    merged = canonicalize_report_findings([agent_a, agent_b])
    assert len(merged) == 1
    m = merged[0]

    assert set(m["evidence_ids"]) == {"EV_SEO_1", "EV_CRAWL_2"}
    assert len(m["evidence"]) == 2
    assert set(m["affected_urls"]) == {"https://shop.example/products/a", "https://shop.example/products/b"}
    assert len(m["original_observations"]) == 2
    assert set(m["source_agents"]) == {"seo.technical.v3", "seo.crawl.v3"}
    assert set(m["sub_issues"]) == {"Missing canonical on /products/a", "Missing canonical on /products/b"}
    assert m["severity"] == "HIGH"  # Reconciled to higher documented severity
    assert m["duplicate_count"] == 1

    # SEO FindingDeduplicator uses the same canonical registry
    seo_merged = FindingDeduplicator().deduplicate([agent_a, agent_b])
    assert len(seo_merged) == 1
    assert seo_merged[0]["canonical_finding_id"] == m["canonical_finding_id"]
    assert set(seo_merged[0]["evidence_ids"]) == {"EV_SEO_1", "EV_CRAWL_2"}


# ---------------------------------------------------------------------------
# 4.4 CRO imported findings preserve verification state (no fabricated Verified)
# ---------------------------------------------------------------------------

def test_4_4_cro_imported_findings_never_fabricate_observed_or_verified_status():
    unbacked = Finding(
        finding_id="find_unbacked",
        category=Category.UX_CONVERSION,
        severity=Severity.HIGH,
        title="Checkout friction without evidence",
        description="No attached evidence.",
        rule_id="cro_checkout_01",
        verified_state="UNVERIFIED",
        evidence=[],
        evidence_ids=[],
    )
    backed_unverified = Finding(
        finding_id="find_backed_unver",
        category=Category.UX_CONVERSION,
        severity=Severity.MEDIUM,
        title="Checkout friction without evidence",  # Same title, DIFFERENT rule_id -> must NOT collapse!
        description="Different rule defect with evidence.",
        rule_id="cro_checkout_02",
        verified_state="UNVERIFIED",
        evidence=[FindingEvidence(evidence_id="EV_2", url="https://shop.example/checkout", observed_value="Form timeout")],
        evidence_ids=["EV_2"],
    )
    report = SimpleNamespace(
        analysis_id="audit_cro_p4",
        domain="shop.example",
        website_url="https://shop.example",
        findings=[unbacked, backed_unverified],
        crawl_manifest=SimpleNamespace(pages=[], total_pages_discovered=1),
        page_reports=[],
        business_profile=None,
        google_performance=None,
        wcag_report=None,
        competitor_domains=[],
    )
    intel = build_from_executive_report(report)
    imported_by_id = {f.finding_id: f for f in intel.findings}

    assert "find_unbacked" in imported_by_id
    assert "find_backed_unver" in imported_by_id  # Distinct rule_id NOT collapsed by title!

    u = imported_by_id["find_unbacked"]
    assert u.evidence_state == "UNSUPPORTED"
    assert u.verification_state == "UNVERIFIED"
    assert "Verified defect" not in u.confidence

    b = imported_by_id["find_backed_unver"]
    assert b.verification_state == "UNVERIFIED"
    assert "Verified defect" not in b.confidence


# ---------------------------------------------------------------------------
# 4.5 CRO chapter evidence_refs vs page_refs & limitations normalization
# ---------------------------------------------------------------------------

def test_4_5_cro_builder_separates_page_refs_from_evidence_refs_and_handles_none_or_str_limitations():
    builder = CROReportBuilder(store=SimpleNamespace())
    sec = {"num": 1, "part": "Part I", "key": "forms", "title": "Form Optimization", "domain": "forms"}

    # Case 1: Finding has no evidence_ids and limitations=None; pages have page_001
    dataset_none_lim = {
        "audit": {"audit_id": "aud_1", "domain": "shop.example", "limitations": "Sampled crawl only"},
        "profile": {"primary_conversion": "Lead submit"},
        "pages": [{"page_id": "page_001", "url": "https://shop.example/contact"}],
        "interaction_tests": [],
        "verifications": [],
        "findings": [
            {
                "finding_id": "f_form_1",
                "rule_id": "CRO-FORM-1",
                "category": "form_optimization",
                "title": "Missing form label",
                "description": "Email input lacks label.",
                "evidence_ids": [],
                "limitations": None,
            }
        ],
    }
    ch = builder.build_standardized_chapter(sec, dataset_none_lim)
    assert ch["page_refs"] == ["page_001"]
    assert ch["evidence_refs"] == []
    assert "page_001" not in ch["evidence_refs"]
    assert ch["limitations"] == ["Sampled crawl only"]

    # Case 2: Finding has limitations as a plain str (previously raised TypeError on str + list)
    dataset_str_lim = dict(dataset_none_lim)
    dataset_str_lim["findings"] = [
        {
            "finding_id": "f_form_2",
            "rule_id": "CRO-FORM-2",
            "category": "form_optimization",
            "title": "Missing autocomplete",
            "description": "Email input lacks autocomplete.",
            "evidence_ids": ["ev_001"],
            "limitations": "Static DOM check only",
        }
    ]
    ch2 = builder.build_standardized_chapter(sec, dataset_str_lim)
    assert ch2["page_refs"] == ["page_001"]
    assert ch2["evidence_refs"] == ["ev_001"]
    assert ch2["limitations"] == ["Static DOM check only", "Sampled crawl only"]


# ---------------------------------------------------------------------------
# Cross-pillar narrative_validator deduplication consistency
# ---------------------------------------------------------------------------

def test_4_3_verified_findings_for_reporting_deduplicates_canonical_entries():
    f1 = Finding(
        finding_id="find_dup_1",
        audit_id="aud_x",
        category=Category.TECHNICAL_SEO,
        severity=Severity.HIGH,
        title="Missing canonical",
        rule_id="SEO-001",
        root_cause_id="missing_canonical",
        affected_urls=["https://example.com/products/a"],
        evidence_ids=["EV_1"],
        verified_state="VERIFIED",
        verification_status=VerificationStatus.VERIFIED,
    )
    f2 = Finding(
        finding_id="find_dup_2",
        audit_id="aud_x",
        category=Category.TECHNICAL_SEO,
        severity=Severity.HIGH,
        title="Canonical tag absent on product page",
        rule_id="SEO-001",
        root_cause_id="missing_canonical",
        affected_urls=["https://example.com/products/b"],
        evidence_ids=["EV_2"],
        verified_state="VERIFIED",
        verification_status=VerificationStatus.VERIFIED,
    )
    report = SimpleNamespace(
        audit_id="aud_x",
        evidence_ledger={
            "EV_1": {"id": "EV_1", "audit_id": "aud_x"},
            "EV_2": {"id": "EV_2", "audit_id": "aud_x"},
        },
        findings=[f1, f2],
    )
    eligible = verified_findings_for_reporting(report)
    assert len(eligible) == 1
    assert set(eligible[0].evidence_ids) == {"EV_1", "EV_2"}
    assert set(eligible[0].affected_urls) == {"https://example.com/products/a", "https://example.com/products/b"}
