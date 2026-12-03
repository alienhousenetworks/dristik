"""Tests for Part 9: 17-Area Enterprise Capabilities & Ecommerce/SaaS/Local Verticals."""
from __future__ import annotations

from app.domain.business_model import CanonicalBusinessModel
from app.domain.enterprise_capabilities import evaluate_enterprise_capabilities
from app.domain.verticals import VerticalProfile, select_vertical_profile
from app.domain.verticals.ecommerce_audit import run_ecommerce_audit
from app.domain.verticals.local_audit import run_local_audit
from app.domain.verticals.saas_audit import run_saas_audit


def test_auto_vertical_selection_and_customer_override():
    s_ecom = select_vertical_profile({"primary_model": CanonicalBusinessModel.ECOMMERCE_D2C})
    assert s_ecom.selected_profile == VerticalProfile.ECOMMERCE
    assert s_ecom.override_applied is False

    s_saas = select_vertical_profile({"primary_model": "B2B_SAAS"})
    assert s_saas.selected_profile == VerticalProfile.SAAS

    s_local = select_vertical_profile({"primary_model": CanonicalBusinessModel.LOCAL_BUSINESS})
    assert s_local.selected_profile == VerticalProfile.LOCAL_BUSINESS

    s_override = select_vertical_profile(
        {"primary_model": CanonicalBusinessModel.ECOMMERCE_D2C},
        customer_override="SAAS",
    )
    assert s_override.selected_profile == VerticalProfile.SAAS
    assert s_override.auto_detected_profile == VerticalProfile.ECOMMERCE
    assert s_override.override_applied is True


def test_ecommerce_vertical_runs_all_23_checks_and_respects_connectors():
    pages = [
        {
            "url": "https://shop.example.com/products/widget-pro",
            "title": "Widget Pro — Industrial Widget",
            "h1": "Widget Pro",
            "meta_description": "Buy Widget Pro with free shipping.",
            "word_count": 200,
            "canonical": "https://shop.example.com/products/widget-pro",
            "schema_types": ["Product", "Offer", "AggregateRating"],
            "image_count": 4,
            "status_code": 200,
            "viewport": True,
            "text": "In stock. Add to cart. Free shipping and 30-day return policy. Verified reviews.",
        },
        {"url": "https://shop.example.com/collections/widgets", "title": "Widgets", "h1": "Widgets"},
        {"url": "https://shop.example.com/cart", "title": "Cart", "h1": "Cart"},
        {"url": "https://shop.example.com/checkout", "title": "Checkout", "h1": "Checkout"},
    ]
    report = run_ecommerce_audit(pages, connectors={})
    assert len(report.checks) == 23
    by_id = {c.check_id: c for c in report.checks}
    assert by_id["ecom_pdp_completeness"].status == "PASS"
    assert by_id["ecom_merchant_feed_consistency"].status == "NOT_CONNECTED"
    assert by_id["ecom_payment_errors"].status == "NOT_CONNECTED"
    assert by_id["ecom_purchase_event_tracking"].status == "NOT_CONNECTED"


def test_saas_vertical_runs_all_15_checks():
    pages = [
        {
            "url": "https://saas.example.com/",
            "h1": "Enterprise Cloud Security Built for Teams",
            "text": "Built for enterprise teams. Book a demo or start free trial. SOC 2 compliant. Trusted by 500 customers. Unlike legacy tools, sign up free.",
        },
        {"url": "https://saas.example.com/features", "text": "Features and use cases"},
        {"url": "https://saas.example.com/pricing", "text": "$49 per month, annual plans, enterprise contact sales, work email"},
        {"url": "https://saas.example.com/docs", "text": "API documentation"},
        {"url": "https://saas.example.com/integrations", "text": "Slack and GitHub integrations"},
        {"url": "https://saas.example.com/compare/vs-legacy", "text": "Comparison"},
        {"url": "https://saas.example.com/signup", "text": "Sign up"},
        {"url": "https://saas.example.com/support", "text": "Help center"},
    ]
    report = run_saas_audit(pages)
    assert len(report.checks) == 15
    assert report.summary["PASS"] == 15


def test_local_business_vertical_runs_all_11_checks():
    pages = [
        {
            "url": "https://clinic.example.com/locations/austin",
            "title": "Austin Dental Clinic",
            "word_count": 250,
            "schema_types": ["LocalBusiness"],
            "text": "123 Main Street, Austin TX. Call +1 (512) 555-0199. Get directions on google.com/maps. tel:+15125550199 Book now.",
        }
    ]
    report = run_local_audit(pages, connectors={"gbp": False, "gsc": False})
    assert len(report.checks) == 11
    by_id = {c.check_id: c for c in report.checks}
    assert by_id["local_business_schema"].status == "PASS"
    assert by_id["local_nap_consistency"].status == "PASS"
    assert by_id["local_gbp_integration"].status == "NOT_CONNECTED"
    assert by_id["local_keyword_visibility"].status == "NOT_CONNECTED"
    assert by_id["local_ai_visibility"].status == "NOT_CONNECTED"


def test_17_area_enterprise_capabilities_registry():
    res = evaluate_enterprise_capabilities({"ga4": True, "gsc": False})
    assert res["total_areas"] == 17
    by_id = {a["area_id"]: a for a in res["areas"]}
    assert by_id["ecommerce"]["status"] == "READY"
    assert by_id["analytics"]["status"] == "PARTIAL"
    assert by_id["analytics"]["missing_connectors"] == ["gsc"]
    assert by_id["backlinks"]["status"] == "NOT_CONNECTED"
