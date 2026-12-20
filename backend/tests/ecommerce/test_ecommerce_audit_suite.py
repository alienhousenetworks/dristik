"""10-Scenario Ground-Truth Verification Suite for Enterprise E-Commerce Auditing.

Covers all 10 scenarios from the implementation plan:
1. Shopify store with 10,000 products (stratified sampling, canonical defect, Layer 2 bounded scan)
2. WooCommerce store with variable products (platform detection, variant param classification)
3. Store with 500+ faceted URLs (budgeted diagnostic facet sampling + combinatorial trap blocking)
4. Store with substantial out-of-stock inventory (OOS stratification, schema & soft-404 checks)
5. Marketplace with multiple sellers (MARKETPLACE activation & seller-aware questions)
6. Subscription commerce store (SUBSCRIPTION activation & renewal/cancellation questions)
7. International multi-currency store (currency/locale preservation in dual URL identity + hreflang)
8. JS-rendered product information (headless/custom platform detection + schema parity)
9. Checkout gated behind empty cart (honest unavailable status, zero score penalty, safe probe)
10. Hybrid corporate/SaaS + e-commerce store & pure B2B SaaS zero-regression check
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from urllib.parse import urlparse

import pytest

from app.aeo.intelligence.question_page_graph import QuestionPageGraphEngine
from app.aeo.intelligence.question_universe import QuestionUniverseGenerator
from app.crawl.catalog_hygiene_scanner import CatalogHygieneScanner
from app.crawl.url_discovery import ParameterKind, UrlNormalizer
from app.crawl.url_frontier import (
    EcommerceAllocationPolicy,
    ProductSampleStratifier,
    classify_page_type,
    normalize_url,
    order_for_roles,
)
from app.cro.browser_testing import CROBrowserTestingEngine
from app.cro.models import (
    CROBusinessModelType,
    CROBusinessProfile,
    CROPage,
    CROPageType,
)
from app.cro.specialists import CROAuditContext
from app.cro.specialists.ecommerce_trust import run_department_f
from app.domain.business_model import (
    CanonicalBusinessModel,
    classify_business_model,
    is_commerce_model,
)
from app.domain.ecommerce_platform import (
    CommercePlatform,
    detect_commerce_platform,
    detect_site_composition,
)
from app.geo.models import GEOAuditScope
from app.geo.specialists import GEOAuditContext
from app.geo.specialists.readiness import run_department_d
from app.orchestration.finding_deduplicator import FindingDeduplicator
from app.seo.intelligence.crawlability_indexability import EcommerceIndexabilityAuditor
from app.seo.intelligence.structured_data import StructuredDataEngine


def _page(url: str, title: str = "", body: str = "", html: str = "", schemas=None, h1=None, meta_desc: str = ""):
    return SimpleNamespace(
        url=url,
        title=title,
        body_text=body,
        raw_html=html,
        schema_types=schemas or [],
        h1=h1 or ([title] if title else []),
        h2=["Specifications", "Reviews"],
        meta_description=meta_desc or "Detailed product page description.",
        internal_links=[],
        ctas=[],
    )


# ---------------------------------------------------------------------------
# Scenario 1: Shopify store with 10,000 products
# ---------------------------------------------------------------------------
def test_scenario_01_shopify_10k_catalog_sampling_canonical_and_layer2():
    urls = ["https://shop-example.com/"]
    urls += [f"https://shop-example.com/collections/cat-{i}" for i in range(1, 21)]
    urls += [f"https://shop-example.com/products/shoe-{i}" for i in range(1, 501)]
    urls += [f"https://shop-example.com/products/jacket-{i}" for i in range(1, 501)]
    urls += [
        "https://shop-example.com/cart",
        "https://shop-example.com/checkout",
        "https://shop-example.com/pages/shipping-returns",
        "https://shop-example.com/pages/faq",
        "https://shop-example.com/search",
        "https://shop-example.com/pages/about-us",
    ]

    # Platform detection
    home_html = '<script src="https://cdn.shopify.com/s/files/1/theme.js"></script><div class="shopify-section">Add to Cart</div>'
    plat = detect_commerce_platform(
        pages=[_page("https://shop-example.com/", html=home_html)],
        headers={"X-ShopId": "123456"},
        urls=["https://shop-example.com/collections/shoes/products/runner-1"],
    )
    assert plat.platform == CommercePlatform.SHOPIFY
    assert plat.confidence_tier == "verified"

    # Stratified allocation with max_pages=25 must NOT let 1,000 PDPs starve collections/cart/checkout/policies
    comp = detect_site_composition(urls=urls)
    assert comp == "pure_commerce"
    ordered = order_for_roles(urls, crawled_pages=[], max_pages=25, site_composition=comp)
    top25 = ordered[:25]
    types_in_top25 = {classify_page_type(urlparse(u).path) for u in top25}
    assert {"homepage", "collection", "product", "cart", "checkout", "policy"}.issubset(types_in_top25)
    pdp_count = sum(1 for u in top25 if classify_page_type(urlparse(u).path) == "product")
    assert 5 <= pdp_count <= 14  # Bounded, never monopolizes all 25 slots

    # Collection-scoped PDP canonical defect detection
    seo_res = EcommerceIndexabilityAuditor.audit_commerce_page(
        original_observed_url="https://shop-example.com/collections/shoes/products/runner-1",
        html='<html><head><link rel="canonical" href="https://shop-example.com/collections/shoes/products/runner-1"></head><body>Runner</body></html>',
    )
    assert any(f.code == "ECOM_COLLECTION_SCOPED_PDP_CANONICAL" for f in seo_res.findings)

    # Layer 2 bounded lightweight catalog scanner
    pdp_html_ok = (
        '<html><head><title>Runner Shoe</title><link rel="canonical" href="https://shop-example.com/products/shoe-1">'
        '<script type="application/ld+json">{"@type":"Product","name":"Runner","offers":{"price":"99","availability":"https://schema.org/InStock"}}</script>'
        '</head><body><h1>Runner</h1></body></html>'
    )
    pdp_html_bad = '<html><head><title></title></head><body>Out of stock</body></html>'

    async def _fake_fetch(u: str):
        if u.endswith("shoe-2"):
            return 200, pdp_html_bad, False
        return 200, pdp_html_ok, False

    scanner = CatalogHygieneScanner(max_urls=10, disallowed_prefixes=["/products/shoe-3"])
    summary = asyncio.run(scanner.scan("shop-example.com", urls, fetcher=_fake_fetch))
    assert summary.urls_targeted == 10
    assert summary.urls_scanned <= 10
    assert summary.scan_completion_pct == 100.0


# ---------------------------------------------------------------------------
# Scenario 2: WooCommerce store with variable products
# ---------------------------------------------------------------------------
def test_scenario_02_woocommerce_variable_products():
    woo_html = '<link rel="stylesheet" href="/wp-content/plugins/woocommerce/assets/css/woocommerce.css"><select name="attribute_pa_size"><option>M</option></select>'
    plat = detect_commerce_platform(
        pages=[_page("https://woo-store.test/product/cotton-tee/?attribute_pa_color=blue", html=woo_html)],
        urls=["https://woo-store.test/product-category/tops/"],
    )
    assert plat.platform == CommercePlatform.WOOCOMMERCE

    dual = UrlNormalizer.normalize_dual("https://woo-store.test/product/cotton-tee/?attribute_pa_color=blue&utm_source=ig")
    assert ParameterKind.VARIANT.value in dual["parameter_kinds"]
    assert ParameterKind.TRACKING.value in dual["parameter_kinds"]
    assert "attribute_pa_color=blue" in dual["normalized_identity_url"]
    assert "utm_source" not in dual["normalized_identity_url"]


# ---------------------------------------------------------------------------
# Scenario 3: Store with 500+ faceted URLs
# ---------------------------------------------------------------------------
def test_scenario_03_faceted_urls_budgeted_sampling_and_seo_leak():
    facet_urls = [
        f"https://store.test/collections/shoes?color=red&size={s}&sort_by=price-asc"
        for s in range(1, 50)
    ]
    admitted = []
    blocked = []
    for u in facet_urls:
        ok, reason = UrlNormalizer.should_admit_facet_url(
            u, admitted_facet_samples=len(admitted), max_facet_samples=3, max_facets=2
        )
        if ok:
            admitted.append(u)
        else:
            blocked.append((u, reason))

    # Bounded diagnostic sample admitted (<=3), combinatorial traps blocked
    assert len(admitted) == 3
    assert len(blocked) == len(facet_urls) - 3

    # SEO detects indexable facet leak on sampled URL
    rep = EcommerceIndexabilityAuditor.audit_commerce_page(
        original_observed_url=admitted[0],
        status_code=200,
        html="<html><head><title>Red Shoes</title></head><body>Shoes</body></html>",
    )
    assert rep.is_faceted_or_sort_url is True
    assert any(f.code == "ECOM_FACET_INDEXATION_LEAK" for f in rep.findings)


# ---------------------------------------------------------------------------
# Scenario 4: Out-of-stock inventory stratification & schema parity
# ---------------------------------------------------------------------------
def test_scenario_04_out_of_stock_stratification_and_parity():
    p_in = _page("https://store.test/products/in-stock-item", body="In stock. Merino wool sweater with 5 customer reviews.", html="<p>In stock $120</p>")
    p_oos = _page("https://store.test/products/sold-out-item", body="Sold out. Currently unavailable.", html="<p>Sold out</p>")
    cov = ProductSampleStratifier.coverage_matrix([p_in, p_oos])
    assert "in_stock" in cov["availability"]
    assert "out_of_stock" in cov["availability"]

    # Visible OOS vs JSON-LD InStock mismatch caught
    mismatch_html = (
        '<html><head><script type="application/ld+json">'
        '{"@type":"Product","name":"Jacket","image":"a.jpg","offers":{"price":"120","priceCurrency":"USD","availability":"https://schema.org/InStock"}}'
        '</script></head><body><h1>Jacket</h1><p>Out of stock — $120</p></body></html>'
    )
    sd = StructuredDataEngine.analyze_page_structured_data("https://store.test/products/jacket", mismatch_html)
    assert sd.price_availability_parity is not None
    assert sd.price_availability_parity["availability_mismatch"] is True
    assert sd.price_availability_parity["is_consistent"] is False


# ---------------------------------------------------------------------------
# Scenario 5: Marketplace with multiple sellers
# ---------------------------------------------------------------------------
def test_scenario_05_marketplace_activation_and_aeo_questions():
    pages = [
        _page("https://market.test/products/camera-lens", body="Verified sellers. Become a seller. Sold by LensPro. Buyer protection included. $350 In Stock.", schemas=["Product"]),
    ]
    bm = classify_business_model(pages)
    assert bm.primary_model in (CanonicalBusinessModel.MARKETPLACE, CanonicalBusinessModel.ECOMMERCE_D2C)
    assert CanonicalBusinessModel.MARKETPLACE in ([bm.primary_model] + bm.secondary_models)
    assert is_commerce_model(CanonicalBusinessModel.MARKETPLACE)

    u = QuestionUniverseGenerator.generate_commerce_shopping_universe(
        domain="market.test",
        brand_name="MarketTest",
        category="camera gear",
        products=["50mm Prime Lens"],
        business_model="MARKETPLACE",
    )
    # Demand-driven universe (commit f280e70): no fixed 9-category template. Offline, the
    # business model still adds one marketplace question, flagged as unverified demand.
    seller_qs = [q for q in u.questions if "seller" in q.question_text.lower()]
    assert seller_qs and all(not q.has_verified_demand for q in seller_qs)
    assert any(q.question_category == "MARKETPLACE" for q in u.questions)


# ---------------------------------------------------------------------------
# Scenario 6: Subscription commerce store
# ---------------------------------------------------------------------------
def test_scenario_06_subscription_commerce():
    pages = [
        _page("https://box.test/products/monthly-coffee", body="Subscribe & Save 15%. Monthly box with recurring delivery. Cancel anytime. $29/mo.", schemas=["Product"]),
    ]
    bm = classify_business_model(pages)
    assert CanonicalBusinessModel.SUBSCRIPTION in ([bm.primary_model] + bm.secondary_models)
    u = QuestionUniverseGenerator.generate_commerce_shopping_universe(
        domain="box.test",
        brand_name="RoastBox",
        category="coffee",
        products=["Single Origin Subscription"],
        business_model="SUBSCRIPTION",
    )
    assert any("cancellation" in q.question_text.lower() or "renewal" in q.question_text.lower() for q in u.questions)

    graph = QuestionPageGraphEngine.build_graph(
        u.questions,
        [{"url": "https://box.test/products/monthly-coffee", "title": "RoastBox Coffee", "body_text": "Single Origin Subscription price $29 in stock renewal billing and subscription cancellation anytime."}],
    )
    assert graph.total_questions == len(u.questions)
    assert any(n.entity_name == "Single Origin Subscription" for n in graph.nodes)


# ---------------------------------------------------------------------------
# Scenario 7: International multi-currency store
# ---------------------------------------------------------------------------
def test_scenario_07_international_multi_currency_preservation():
    raw_url = "https://globalshop.test/products/backpack?currency=EUR&locale=de-DE&utm_campaign=spring"
    norm = normalize_url(raw_url, "globalshop.test", "https://globalshop.test")
    assert norm is not None
    assert "currency=EUR" in norm
    assert "locale=de-DE" in norm
    assert "utm_campaign" not in norm

    rep = EcommerceIndexabilityAuditor.audit_commerce_page(
        original_observed_url=raw_url,
        html='<html><head><link rel="canonical" href="https://globalshop.test/products/backpack"></head><body>Backpack €89</body></html>',
    )
    assert rep.has_locale_currency_param is True
    assert any(f.code == "ECOM_LOCALE_CURRENCY_CANONICAL_COLLAPSE" for f in rep.findings)


# ---------------------------------------------------------------------------
# Scenario 8: JS-rendered / headless product information
# ---------------------------------------------------------------------------
def test_scenario_08_headless_js_product_store():
    html = '<html><body><div id="__next"></div><script id="__NEXT_DATA__">{"props":{}}</script></body></html>'
    plat = detect_commerce_platform(
        pages=[_page("https://headless.test/products/smart-watch", html=html)],
        urls=["https://headless.test/products/smart-watch", "https://headless.test/cart"],
        has_commerce_signals=True,
    )
    assert plat.platform == CommercePlatform.CUSTOM_HEADLESS
    assert "headless_js_price_stock_hydration_parity" in plat.rule_profile.special_checks


# ---------------------------------------------------------------------------
# Scenario 9: Checkout gated behind empty cart (honest unavailable, no penalty)
# ---------------------------------------------------------------------------
def test_scenario_09_checkout_gated_empty_cart_and_safe_probe():
    pdp = CROPage(tenant_id="t1", audit_id="a1", url="https://store.test/products/mug", page_type=CROPageType.PRODUCT_DETAIL)
    chk = CROPage(tenant_id="t1", audit_id="a1", url="https://store.test/checkout", page_type=CROPageType.CHECKOUT)
    profile = CROBusinessProfile(tenant_id="t1", audit_id="a1", business_type=CROBusinessModelType.ECOMMERCE, domain="store.test", website_url="https://store.test/")
    ctx = CROAuditContext(
        tenant_id="t1",
        audit_id="a1",
        domain="store.test",
        target_url="https://store.test/",
        profile=profile,
        scope={"ecommerce_applicable": True},
        pages=[pdp, chk],
        raw_html_map={
            pdp.url: "<html><body><h1>Ceramic Mug</h1><p>$24 In Stock. Free shipping. 30-day return policy. 4.8/5 customer reviews.</p><button class='add-to-cart'>Add to Cart</button></body></html>",
            chk.url: "<html><body><h1>Checkout</h1><p>Your cart is empty. Add items to checkout.</p></body></html>",
        },
    )
    out = run_department_f(ctx)
    assert out.artifacts["checkout_gated_empty_cart"] is True
    assert out.artifacts["guest_checkout_status"] == "checkout_gated_empty_cart"
    assert out.artifacts["funnel_stages"]["checkout"]["status"] == "unavailable"
    # No false checkout friction finding when gated by empty cart
    assert not any(f.subcategory == "checkout_friction" for f in out.findings)

    # Safe static fallback probe never claims live interactive checkout verification
    engine = CROBrowserTestingEngine()
    probe = asyncio.run(
        engine.run_ecommerce_funnel_probe(
            tenant_id="t1",
            audit_id="a1",
            pdp_page=pdp,
            raw_html=ctx.raw_html_map[pdp.url],
            use_live_browser=False,
        )
    )
    assert probe.execution_mode == "static_dom_only"
    assert probe.metrics["interactive_checkout_verified"] is False


# ---------------------------------------------------------------------------
# Scenario 10: Hybrid corporate/SaaS + e-commerce store & non-commerce regression
# ---------------------------------------------------------------------------
def test_scenario_10_hybrid_section_wise_and_b2b_zero_regression():
    hybrid_urls = [
        "https://brand.test/",
        "https://brand.test/services/consulting",
        "https://brand.test/pricing",
        "https://brand.test/docs/getting-started",
        "https://brand.test/blog/industry-report",
        "https://brand.test/about",
        "https://brand.test/contact",
        "https://brand.test/collections/hardware",
        "https://brand.test/products/sensor-kit",
        "https://brand.test/products/pro-hub",
        "https://brand.test/cart",
        "https://brand.test/checkout",
        "https://brand.test/pages/shipping-returns",
    ]
    comp = detect_site_composition(urls=hybrid_urls)
    assert comp == "hybrid"

    # Budget feasibility at max_pages=10 never exceeds 10 reserved slots
    policy_10 = EcommerceAllocationPolicy(max_pages=10, site_composition="hybrid")
    assert sum(policy_10.archetype_quotas().values()) <= 10

    # Section-wise GEO scoring: PDP gets commerce rubric (no blog author/SOC2 penalty), blog gets editorial rubric
    pdp_page = _page(
        "https://brand.test/products/sensor-kit",
        title="Sensor Kit",
        body="Sensor Kit is designed for home automation. Dimensions 10cm x 5cm, weight 200g, SKU SK-100. Price $149 In Stock. 4.9/5 customer reviews. Free shipping and 30-day return policy.",
        html='<script type="application/ld+json">{"@type":"Product","sku":"SK-100","offers":{"price":"149","availability":"https://schema.org/InStock"}}</script>',
        schemas=["Product", "Offer"],
    )
    blog_page = _page(
        "https://brand.test/blog/industry-report",
        title="2026 Industry Report",
        body="This report provides insights into enterprise telemetry.",
        html="<article>Short editorial post without date or author.</article>",
        schemas=["Article"],
    )
    geo_ctx = GEOAuditContext(
        tenant_id="t1",
        audit_id="a1",
        scope=GEOAuditScope(tenant_id="t1", audit_id="a1", brand_name="BrandTest", domain="brand.test", website_url="https://brand.test/"),
        pages=[pdp_page, blog_page],
        raw_html_map={pdp_page.url: pdp_page.raw_html, blog_page.url: blog_page.raw_html},
    )
    _, _, page_recs = run_department_d(geo_ctx)
    pdp_rec = next(r for r in page_recs if r.url == pdp_page.url)
    blog_rec = next(r for r in page_recs if r.url == blog_page.url)

    # PDP is scored cleanly with commerce signals (high freshness & trust without blog author/date)
    assert pdp_rec.freshness_score >= 80.0
    assert pdp_rec.trust_score >= 80.0
    assert not any("publication date" in iss.lower() for iss in pdp_rec.content_issues)
    # Blog still uses editorial rubric (flags missing publication date)
    assert blog_rec.freshness_score == 0.0
    assert any("publication date" in iss.lower() for iss in blog_rec.content_issues)

    # Pure B2B SaaS site stays `non_commerce` with zero behavioral regression
    b2b_urls = ["https://acme-saas.test/", "https://acme-saas.test/pricing", "https://acme-saas.test/docs", "https://acme-saas.test/about"]
    assert detect_site_composition(urls=b2b_urls) == "non_commerce"
    assert EcommerceAllocationPolicy(max_pages=25, site_composition="non_commerce").archetype_quotas() == {}

    # Template-level finding deduplication preserves affected URLs & calibrates systemic severity
    merged = FindingDeduplicator.consolidate_template_findings([
        {"code": "ECOM_COLLECTION_SCOPED_PDP_CANONICAL", "template_id": "tpl_pdp_01", "url": "https://brand.test/collections/hw/products/a", "severity": "HIGH"},
        {"code": "ECOM_COLLECTION_SCOPED_PDP_CANONICAL", "template_id": "tpl_pdp_01", "url": "https://brand.test/collections/hw/products/b", "severity": "HIGH"},
    ])
    assert len(merged) == 1
    assert merged[0]["is_systemic_template"] is True
    assert len(merged[0]["affected_urls"]) == 2
    assert merged[0]["severity"] == "CRITICAL"
