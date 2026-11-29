"""Phase 3 (P0/P1) Business Intelligence & Applicability Regression Suite.

Covers all 5 Phase 3 workstreams and 7 acceptance criteria:
- 3.1 Canonical evidence-backed business-model classifier (12 models, confidence=None, no single weak keyword, e-commerce with /contact works)
- 3.2 Central rule applicability resolver (applicable/conditional/excluded + explicit reasons)
- 3.3 Page-type-aware SEO schema recommendations & no mechanical severity downgrade
- 3.4 Preserve valid e-commerce findings on e-commerce sites; filter only when inapplicable
- 3.5 Separate page type, content intent (INFERRED), search-query intent (NOT_MEASURED), commercial intent, and conversion intent
"""
from __future__ import annotations

from app.cro.business_models import detect_business_model
from app.cro.models import CROBusinessModelType
from app.domain.applicability import resolve_rule_applicability
from app.domain.business_model import (
    BusinessModelClassification,
    CanonicalBusinessModel,
    classify_business_model,
)
from app.domain.models import PageEvidence
from app.orchestration.cognition.blackboard import CognitiveBlackboard
from app.seo.business.understanding import BusinessUnderstandingOrchestrator
from app.seo.reporting.seo_book_renderer import (
    _reconcile_and_deduplicate_raw_findings,
    analyze_page_intents,
)


# ---------------------------------------------------------------------------
# 3.1 Canonical business-model classifier
# ---------------------------------------------------------------------------

def test_3_1_ecommerce_with_contact_page_classified_correctly_everywhere():
    pages = [
        PageEvidence(
            url="https://shop.example.com/products/running-shoe",
            title="Trail Running Shoe — Example Shop",
            h1=["Trail Running Shoe"],
            schema_types=["Product", "Offer"],
            body_text="Trail Running Shoe $120. In stock. Free shipping. Add to cart.",
            internal_links=["https://shop.example.com/cart", "https://shop.example.com/contact"],
            ctas=["Add to Cart"],
        ),
        PageEvidence(
            url="https://shop.example.com/contact",
            title="Contact Us",
            h1=["Contact Support"],
            body_text="Reach out to our customer support team using the contact form below.",
            ctas=["Submit"],
        ),
    ]

    # 1. Canonical classifier
    cls_res = classify_business_model(pages)
    assert cls_res.primary_model == CanonicalBusinessModel.ECOMMERCE_D2C
    assert cls_res.status == "classified"
    assert cls_res.confidence is None  # Never emit uncalibrated sample confidence
    assert cls_res.user_confirmed is False
    assert len(cls_res.evidence_ids) >= 2

    # 2. CRO business model detector delegates to canonical classifier
    cro_model, _basis = detect_business_model(pages)
    assert cro_model == CROBusinessModelType.ECOMMERCE

    # 3. SEO offline fallback no longer fails when /contact exists
    bb = CognitiveBlackboard(run_id="r1", website_url="https://shop.example.com")
    bb.pages = pages
    orch = BusinessUnderstandingOrchestrator(None)
    rep = orch._build_offline_fallback(bb, {}, [])
    assert rep.website_type == "E-commerce"
    assert "E-Commerce" in rep.business_model


def test_3_1_hybrid_secondary_model_and_weak_keyword_rejection():
    hybrid_pages = [
        PageEvidence(
            url="https://beans.example.com/products/espresso",
            schema_types=["Product"],
            body_text="Espresso roast $24. Add to cart or Subscribe & Save with monthly recurring delivery and cancel anytime.",
            internal_links=["https://beans.example.com/cart"],
        )
    ]
    hybrid = classify_business_model(hybrid_pages)
    assert hybrid.primary_model == CanonicalBusinessModel.ECOMMERCE_D2C
    assert CanonicalBusinessModel.SUBSCRIPTION in hybrid.secondary_models
    assert hybrid.confidence is None

    # Single weak keyword must NOT conclusively classify a business
    weak_pages = [
        PageEvidence(
            url="https://mystery.example.com/",
            title="Welcome",
            body_text="We are a modern team focused on quality consulting for our partners.",
        )
    ]
    weak = classify_business_model(weak_pages)
    assert weak.primary_model == CanonicalBusinessModel.UNKNOWN_MIXED
    assert weak.status == "insufficient_evidence"

    # User-confirmed business model
    confirmed = classify_business_model(weak_pages, user_confirmed_type="b2b_saas")
    assert confirmed.primary_model == CanonicalBusinessModel.B2B_SAAS
    assert confirmed.user_confirmed is True
    assert confirmed.status == "user_confirmed"


# ---------------------------------------------------------------------------
# 3.2 Central rule applicability resolver
# ---------------------------------------------------------------------------

def test_3_2_applicability_matrix_across_business_models():
    ecom_cls = BusinessModelClassification(primary_model=CanonicalBusinessModel.ECOMMERCE_D2C, status="classified")
    saas_cls = BusinessModelClassification(primary_model=CanonicalBusinessModel.B2B_SAAS, status="classified")
    local_cls = BusinessModelClassification(primary_model=CanonicalBusinessModel.LOCAL_BUSINESS, status="classified")
    edu_cls = BusinessModelClassification(primary_model=CanonicalBusinessModel.EDUCATION, status="classified")

    assert resolve_rule_applicability("product_schema", classification=ecom_cls).applicable is True
    assert resolve_rule_applicability("cart_checkout", classification=ecom_cls).applicable is True
    assert resolve_rule_applicability("cart_checkout", classification=saas_cls).applicable is False
    assert resolve_rule_applicability("cart_checkout", classification=local_cls).applicable is False

    assert resolve_rule_applicability("course_enrollment", classification=edu_cls).applicable is True
    assert resolve_rule_applicability("course_enrollment", classification=ecom_cls).applicable is False
    assert resolve_rule_applicability("course_enrollment", classification=saas_cls).applicable is False

    assert resolve_rule_applicability("appointment_booking", classification=local_cls).applicable is True
    assert resolve_rule_applicability("api_documentation", classification=saas_cls).applicable is True
    assert resolve_rule_applicability("api_documentation", classification=local_cls).applicable is False

    # Conditional rule becomes applicable when supporting evidence exists
    cond_no_ev = resolve_rule_applicability("appointment_booking", classification=ecom_cls)
    assert cond_no_ev.applicable is False
    cond_with_ev = resolve_rule_applicability(
        "appointment_booking",
        classification=ecom_cls,
        page_evidence_signals=["booking_ui"],
    )
    assert cond_with_ev.applicable is True
    assert cond_with_ev.mode == "conditional_matched"


# ---------------------------------------------------------------------------
# 3.3 Page-type-aware SEO schema recommendations & no mechanical downgrade
# ---------------------------------------------------------------------------

def test_3_3_product_page_gets_product_offer_schema_and_preserves_severity():
    pages = [
        PageEvidence(
            url="https://shop.example.com/products/jacket",
            schema_types=[],
            body_text="Winter Jacket $180. Add to cart.",
            internal_links=["https://shop.example.com/cart"],
        )
    ]
    findings = [
        {
            "id": "find_schema_prod",
            "title": "Missing Structured Data Schema on Product Page",
            "description": "Product page lacks JSON-LD schema markup.",
            "severity": "CRITICAL",
            "priority": 9,
            "affected_urls": ["https://shop.example.com/products/jacket"],
            "recommendation": "",
        }
    ]
    out = _reconcile_and_deduplicate_raw_findings(findings, pages)
    assert len(out) == 1
    f = out[0]
    assert "schema.org/Product" in f["recommendation"]
    assert "schema.org/Offer" in f["recommendation"]
    assert "schema.org/Service" not in f["recommendation"]
    # Severity and priority must NOT be mechanically downgraded
    assert f["severity"] == "CRITICAL"
    assert f["priority"] == 9


# ---------------------------------------------------------------------------
# 3.4 Preserve valid e-commerce findings on e-commerce sites
# ---------------------------------------------------------------------------

def test_3_4_ecommerce_findings_preserved_on_ecommerce_and_filtered_on_services():
    ecom_pages = [
        PageEvidence(
            url="https://shop.example.com/products/shoe",
            schema_types=["Product"],
            body_text="Running Shoe $95. Add to cart. Out of stock sizes.",
            internal_links=["https://shop.example.com/cart"],
        )
    ]
    service_pages = [
        PageEvidence(
            url="https://firm.example.com/services/advisory",
            schema_types=["ProfessionalService"],
            body_text="Financial advisory and consulting case studies across our practice areas.",
        )
    ]
    ecom_findings = [
        {
            "id": "f_facet",
            "title": "Crawlable faceted navigation parameter combinations",
            "description": "Faceted navigation generates duplicate indexable URLs.",
            "affected_urls": ["https://shop.example.com/products/shoe"],
        },
        {
            "id": "f_oos",
            "title": "Out-of-stock product pages missing ItemAvailability schema",
            "description": "Out-of-stock product variant pages omit ItemAvailability.",
            "affected_urls": ["https://shop.example.com/products/shoe"],
        },
    ]

    kept_on_ecom = _reconcile_and_deduplicate_raw_findings(ecom_findings, ecom_pages)
    assert len(kept_on_ecom) == 2

    filtered_on_services = _reconcile_and_deduplicate_raw_findings(ecom_findings, service_pages)
    assert len(filtered_on_services) == 0


# ---------------------------------------------------------------------------
# 3.5 Separate page intent from search intent
# ---------------------------------------------------------------------------

def test_3_5_url_keywords_do_not_prove_commercial_or_search_intent():
    tech_page = PageEvidence(
        url="https://corp.example.com/technology/architecture-solutions",
        title="Platform Architecture Overview",
        body_text="This technical overview explains how our distributed storage layer replicates blocks.",
        ctas=[],
        forms=[],
    )
    intents = analyze_page_intents(tech_page, search_query_data=None)

    assert intents["search_query_intent"] == "NOT_MEASURED"
    assert intents["content_intent"].startswith("INFERRED:")
    # URL containing 'technology' and 'solutions' must NOT produce observed commercial intent
    assert intents["commercial_intent"] == "NOT_OBSERVED"
    assert intents["conversion_intent"] == "NONE_OBSERVED"
    assert intents["page_type"] == "general"
