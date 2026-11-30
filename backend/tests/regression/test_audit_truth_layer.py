"""
System-level regression tests for Sprint 1 (Audit Truth Layer):
1. Canonical URL normalization & tested_pages cap in FindingDeduplicator (prevents "6 of 5 URLs") + impact_id.
2. Mutually-exclusive meta description classification (missing vs empty vs internal_crm_leak vs truncated vs optimal)
   and attribute-order-independent <meta content="..." name="description"> parsing.
3. Normalized token-overlap schema-to-text grounding (prevents punctuation/whitespace false positives).
4. First-class FindingImpact model in canonical_audit_model.
"""
from app.domain.canonical_audit_model import FindingImpact
from app.domain.enums import Category, Severity
from app.domain.models import Finding, FindingEvidence, PageEvidence
from app.geo.schema_crosscheck import SchemaContentCrosschecker
from app.remediation.deduplicator import FindingDeduplicator
from app.seo.intelligence.on_page import OnPageSeoEngine


def test_deduplicator_enforces_canonical_url_normalization_and_tested_cap():
    tested = [
        "https://example.com/",
        "https://example.com/products/a",
        "https://example.com/products/b",
    ]
    f1 = Finding(
        finding_id="F1",
        category=Category.TECHNICAL_SEO,
        severity=Severity.HIGH,
        title="Slow TTFB and server response latency",
        description="High TTFB observed",
        recommendation="Improve caching",
        affected_urls=[
            "https://Example.com/#top",
            "https://example.com/",
            "https://example.com/products/a/",
            "https://example.com/untested-page",
        ],
        evidence=[
            FindingEvidence(
                evidence_id="EV1",
                url="https://example.com/products/b/#section",
                snippet="TTFB 2400ms",
            )
        ],
    )
    f2 = Finding(
        finding_id="F2",
        category=Category.GEO,
        severity=Severity.MEDIUM,
        title="Slow response time impacting AI crawler retrieval",
        description="High latency",
        recommendation="Reduce latency",
        affected_urls=["https://example.com/products/a"],
    )

    out = FindingDeduplicator.deduplicate([f1, f2], tested_urls=tested)
    assert len(out) >= 1
    canonical = out[0]
    assert len(canonical.affected_urls) <= len(tested)
    assert "https://example.com/untested-page" not in canonical.affected_urls
    assert canonical.affected_url_count == len(canonical.affected_urls)
    assert any(lc.get("impact_id", "").startswith("IMP_") for lc in (canonical.linked_consequences or []))


def test_on_page_meta_description_mutually_exclusive_classification():
    # Attribute order reversed (content before name) must NOT be misclassified as missing
    html_reversed = '<html><head><title>Optimal Page Title For Testing SEO</title><meta content="Shop verified oral care essentials designed for daily enamel protection, gentle whitening, and fresh breath with transparent ingredient lists." name="description"></head><body><h1>Oral Care</h1><p>Content</p></body></html>'
    rep_opt = OnPageSeoEngine.evaluate_page("https://example.com/", html_reversed)
    meta_vec = next(v for v in rep_opt.diagnostics if v.vector_name == "Meta Description")
    assert meta_vec.status == "PASS"
    assert meta_vec.observed_value["classification"] == "optimal"

    # Missing tag -> missing
    html_missing = "<html><head><title>Title</title></head><body><h1>Hi</h1></body></html>"
    rep_miss = OnPageSeoEngine.evaluate_page("https://example.com/", html_missing)
    meta_miss = next(v for v in rep_miss.diagnostics if v.vector_name == "Meta Description")
    assert meta_miss.observed_value["classification"] == "missing"

    # Empty content -> empty
    html_empty = '<html><head><meta name="description" content="   "></head><body><h1>Hi</h1></body></html>'
    rep_empty = OnPageSeoEngine.evaluate_page("https://example.com/", html_empty)
    meta_empty = next(v for v in rep_empty.diagnostics if v.vector_name == "Meta Description")
    assert meta_empty.observed_value["classification"] == "empty"

    # Internal CRM leak -> internal_crm_leak
    html_crm = '<html><head><meta name="description" content="active from 4th april 2026 for crm"></head><body><h1>Hi</h1></body></html>'
    rep_crm = OnPageSeoEngine.evaluate_page("https://example.com/", html_crm)
    meta_crm = next(v for v in rep_crm.diagnostics if v.vector_name == "Meta Description")
    assert meta_crm.observed_value["classification"] == "internal_crm_leak"
    assert meta_crm.status == "FAIL"

    # Excessively long -> truncated (never missing)
    long_desc = "A" * 200
    html_long = f'<html><head><meta name="description" content="{long_desc}"></head><body><h1>Hi</h1></body></html>'
    rep_long = OnPageSeoEngine.evaluate_page("https://example.com/", html_long)
    meta_long = next(v for v in rep_long.diagnostics if v.vector_name == "Meta Description")
    assert meta_long.observed_value["classification"] == "truncated"


def test_schema_crosscheck_handles_punctuation_and_whitespace_without_false_unmatched():
    page = PageEvidence(
        url="https://example.com/product",
        title="Acme Pro — Toothbrush",
        h1=["Acme Pro Toothbrush"],
        body_text="Acme Pro Toothbrush delivers gentle sonic cleaning for sensitive gums and daily enamel care.",
        raw_schema=[
            {
                "@type": "Product",
                "name": "Acme Pro - Toothbrush!",
                "description": "Gentle sonic cleaning for sensitive gums & daily enamel care.",
            }
        ],
    )
    res = SchemaContentCrosschecker().crosscheck([page])
    statuses = {c.property_name: c.status for c in res.checks}
    assert statuses["name"] == "VERIFIED"
    assert statuses["description"] == "VERIFIED"


def test_finding_impact_canonical_model():
    imp = FindingImpact(
        audit_run_id="audit_1",
        domain_id="example.com",
        impact_id="IMP_RC_TTFB_SEO_1",
        root_cause_id="RC_TTFB",
        finding_id="F1",
        pillar="SEO",
        capability="performance_cwv",
        severity="HIGH",
        business_consequence="Delayed document delivery",
        affected_urls=["https://example.com"],
    )
    assert imp.impact_id == "IMP_RC_TTFB_SEO_1"
    assert imp.root_cause_id == "RC_TTFB"
