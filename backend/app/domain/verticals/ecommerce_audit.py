"""9.1 Ecommerce-Specific Audit Vertical (23 dedicated checks)."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence

from app.domain.verticals.models import (
    VerticalAuditReport,
    VerticalCheckResult,
    VerticalProfile,
    VerticalSelection,
)

_PDP_RX = re.compile(r"/(?:product|products|item|p)/", re.I)
_CAT_RX = re.compile(r"/(?:collection|collections|category|categories|shop)/", re.I)
_FACET_RX = re.compile(r"[?&](?:filter|sort|orderby|price|min_price|max_price|color|size|page)=", re.I)
_DUP_PDP_RX = re.compile(r"/collections/[^/]+/products/|add-to-cart=|/catalog/product/view/", re.I)
_VARIANT_RX = re.compile(r"[?&](?:variant|variation_id|attribute_pa_|sku)=", re.I)
_CART_RX = re.compile(r"/cart\b", re.I)
_CHECKOUT_RX = re.compile(r"/checkouts?\b|/onepage\b", re.I)


def _g(o: Any, k: str, d: Any = None) -> Any:
    return o.get(k, d) if isinstance(o, dict) else getattr(o, k, d)


def _text(p: Any) -> str:
    return " ".join(str(_g(p, k, "") or "") for k in ("title", "h1", "meta_description", "text", "html")).lower()


def run_ecommerce_audit(
    pages: Sequence[Any],
    *,
    selection: Optional[VerticalSelection] = None,
    connectors: Optional[Dict[str, bool]] = None,
) -> VerticalAuditReport:
    """Execute all 23 Ecommerce-specific checks against crawled pages and connector state."""
    conns = connectors or {}
    sel = selection or VerticalSelection(VerticalProfile.ECOMMERCE, VerticalProfile.ECOMMERCE)
    urls = [str(_g(p, "url", "") or "") for p in pages]
    pdps = [p for p in pages if _PDP_RX.search(str(_g(p, "url", "") or "")) or "Product" in (_g(p, "schema_types") or [])]
    cats = [p for p in pages if _CAT_RX.search(str(_g(p, "url", "") or ""))]
    all_text = " ".join(_text(p) for p in pages)
    all_schemas = {s for p in pages for s in (_g(p, "schema_types") or [])}

    checks: List[VerticalCheckResult] = []

    def _add(cid: str, name: str, status: str, sev: str, ev: str, rec: str, aff: Optional[List[str]] = None, hint: str = ""):
        checks.append(VerticalCheckResult(cid, name, status, sev, ev, aff or [], rec, hint))

    # 1. Product page completeness
    incomplete_pdps = [str(_g(p, "url", "")) for p in pdps if not (_g(p, "title") and _g(p, "h1") and int(_g(p, "word_count", 0) or 0) >= 80)]
    _add(
        "ecom_pdp_completeness", "Product page completeness",
        "UNMEASURED" if not pdps else ("FAIL" if incomplete_pdps else "PASS"),
        "HIGH", f"{len(pdps)} PDP(s) inspected; {len(incomplete_pdps)} incomplete.",
        "Ensure every PDP includes title, H1, specifications, pricing, and primary add-to-cart CTA.", incomplete_pdps,
    )
    # 2. Product title & description quality
    weak_td = [str(_g(p, "url", "")) for p in pdps if len(str(_g(p, "title", ""))) < 15 or not _g(p, "meta_description")]
    _add(
        "ecom_pdp_title_description", "Product title and description quality",
        "UNMEASURED" if not pdps else ("FAIL" if weak_td else "PASS"),
        "MEDIUM", f"{len(weak_td)} PDP(s) with weak title or missing description.",
        "Write unique, attribute-rich product titles and descriptions.", weak_td,
    )
    # 3. Product schema
    has_prod_schema = "Product" in all_schemas
    _add(
        "ecom_product_schema", "Product schema",
        "PASS" if has_prod_schema else "FAIL", "HIGH",
        f"Schema types observed: {sorted(all_schemas)[:8]}.",
        "Publish valid Product + Offer JSON-LD on all product detail pages.",
    )
    # 4. Product variants
    variant_urls = [u for u in urls if _VARIANT_RX.search(u)]
    _add(
        "ecom_product_variants", "Product variants",
        "PASS" if not variant_urls else "PARTIAL", "MEDIUM",
        f"{len(variant_urls)} variant-parameter URL(s) observed.",
        "Canonicalize variant URLs or use structured ProductGroup / hasVariant markup.", variant_urls,
    )
    # 5. Price consistency
    price_mismatch = [str(_g(p, "url", "")) for p in pdps if _g(p, "price_mismatch")]
    _add(
        "ecom_price_consistency", "Price consistency",
        "UNMEASURED" if not pdps else ("FAIL" if price_mismatch else "PASS"),
        "CRITICAL", f"{len(price_mismatch)} PDP(s) with DOM-vs-schema price mismatch.",
        "Keep visible price, currency, and Offer.price JSON-LD synchronized.", price_mismatch,
    )
    # 6. Availability
    has_avail = any(k in all_text for k in ("in stock", "out of stock", "availability", "sold out"))
    _add(
        "ecom_availability", "Availability",
        "PASS" if has_avail else "PARTIAL", "MEDIUM",
        "Availability text detected." if has_avail else "No explicit stock/availability indicator detected.",
        "Display clear stock status in visible copy and Offer.availability schema.",
    )
    # 7. Merchant feed consistency
    _add(
        "ecom_merchant_feed_consistency", "Merchant feed consistency",
        "PASS" if conns.get("merchant_center") else "NOT_CONNECTED", "HIGH",
        "Merchant Center connected." if conns.get("merchant_center") else "Merchant feed connector not connected.",
        "Reconcile Google Merchant Center feed prices and availability with live PDPs.",
        hint="Connect Google Merchant Center to measure feed parity.",
    )
    # 8. Category hierarchy
    _add(
        "ecom_category_hierarchy", "Category hierarchy",
        "PASS" if cats else "FAIL", "MEDIUM",
        f"{len(cats)} category/collection page(s) discovered.",
        "Maintain clean, crawlable category hierarchies with BreadcrumbList schema.",
    )
    # 9. Faceted navigation
    facet_urls = [u for u in urls if _FACET_RX.search(u)]
    _add(
        "ecom_faceted_navigation", "Faceted navigation",
        "PARTIAL" if facet_urls else "PASS", "MEDIUM",
        f"{len(facet_urls)} faceted/filtered URL(s) crawled.",
        "Control faceted URL indexation with canonicals, noindex, or robots rules.", facet_urls,
    )
    # 10. Filter URL crawl traps
    _add(
        "ecom_filter_crawl_traps", "Filter URL crawl traps",
        "FAIL" if len(facet_urls) >= 5 else "PASS", "HIGH",
        f"{len(facet_urls)} parameterized filter URL(s) in crawl.",
        "Block multi-facet crawl traps from consuming crawl budget.", facet_urls,
    )
    # 11. Duplicate product URLs
    dup_pdps = [u for u in urls if _DUP_PDP_RX.search(u)]
    _add(
        "ecom_duplicate_product_urls", "Duplicate product URLs",
        "FAIL" if dup_pdps else "PASS", "HIGH",
        f"{len(dup_pdps)} duplicate/collection-scoped PDP URL(s) found.",
        "Link internally to canonical /products/ URLs rather than collection-scoped paths.", dup_pdps,
    )
    # 12. Canonical product URLs
    bad_canon = [str(_g(p, "url", "")) for p in pdps if not _g(p, "canonical")]
    _add(
        "ecom_canonical_product_urls", "Canonical product URLs",
        "UNMEASURED" if not pdps else ("FAIL" if bad_canon else "PASS"), "HIGH",
        f"{len(bad_canon)} PDP(s) missing canonical tag.",
        "Emit self-referencing or parent canonical tags on every product URL.", bad_canon,
    )
    # 13. Reviews and ratings
    has_reviews = "AggregateRating" in all_schemas or "review" in all_text
    _add(
        "ecom_reviews_ratings", "Reviews and ratings",
        "PASS" if has_reviews else "FAIL", "MEDIUM",
        "Review/rating signals present." if has_reviews else "No product reviews or AggregateRating schema found.",
        "Publish verified customer reviews with AggregateRating JSON-LD.",
    )
    # 14. Product images
    no_img_pdps = [str(_g(p, "url", "")) for p in pdps if int(_g(p, "image_count", 1) or 0) == 0]
    _add(
        "ecom_product_images", "Product images",
        "UNMEASURED" if not pdps else ("FAIL" if no_img_pdps else "PASS"), "MEDIUM",
        f"{len(no_img_pdps)} PDP(s) without product images.",
        "Provide high-resolution product images with descriptive alt attributes.", no_img_pdps,
    )
    # 15. Out-of-stock handling
    oos_404 = [str(_g(p, "url", "")) for p in pdps if int(_g(p, "status_code", 200) or 200) == 404]
    _add(
        "ecom_out_of_stock_handling", "Out-of-stock handling",
        "FAIL" if oos_404 else "PASS", "MEDIUM",
        f"{len(oos_404)} PDP(s) returning 404.",
        "Keep temporarily out-of-stock PDPs live (HTTP 200) with back-in-stock alerts and alternatives.", oos_404,
    )
    # 16. Cart usability
    has_cart = any(_CART_RX.search(u) for u in urls) or "add to cart" in all_text
    _add(
        "ecom_cart_usability", "Cart usability",
        "PASS" if has_cart else "PARTIAL", "HIGH",
        "Cart route/CTA detected." if has_cart else "No cart route or add-to-cart CTA observed.",
        "Ensure cart is keyboard-accessible, persistent, and displays totals clearly.",
    )
    # 17. Checkout friction
    has_checkout = any(_CHECKOUT_RX.search(u) for u in urls) or "checkout" in all_text
    _add(
        "ecom_checkout_friction", "Checkout friction",
        "PASS" if has_checkout else "UNMEASURED", "HIGH",
        "Checkout flow observed." if has_checkout else "Checkout route not reached in crawl.",
        "Minimize checkout fields, support guest checkout, and surface shipping/tax upfront.",
    )
    # 18. Payment errors
    _add(
        "ecom_payment_errors", "Payment errors",
        "PASS" if conns.get("commerce_telemetry") else "NOT_CONNECTED", "CRITICAL",
        "Commerce telemetry connected." if conns.get("commerce_telemetry") else "Payment gateway telemetry not connected.",
        "Monitor payment failure rates and gateway errors in real time.",
        hint="Connect Shopify/Stripe/GA4 ecommerce telemetry.",
    )
    # 19. Shipping information
    has_ship = any(k in all_text for k in ("shipping", "delivery", "free shipping"))
    _add(
        "ecom_shipping_info", "Shipping information",
        "PASS" if has_ship else "FAIL", "MEDIUM",
        "Shipping disclosures found." if has_ship else "No shipping/delivery information detected.",
        "Display shipping costs, regions, and delivery timelines on PDPs and cart.",
    )
    # 20. Returns and refund policies
    has_ret = any(k in all_text for k in ("return policy", "refund", "returns"))
    _add(
        "ecom_returns_refund_policy", "Returns and refund policies",
        "PASS" if has_ret else "FAIL", "MEDIUM",
        "Returns/refund policy found." if has_ret else "No returns or refund policy detected.",
        "Link clear returns and refund policies from PDPs, cart, and footer.",
    )
    # 21. Mobile shopping experience
    no_vp = [str(_g(p, "url", "")) for p in pdps if _g(p, "viewport") is False]
    _add(
        "ecom_mobile_shopping", "Mobile shopping experience",
        "UNMEASURED" if not pdps else ("FAIL" if no_vp else "PASS"), "HIGH",
        f"{len(no_vp)} PDP(s) missing mobile viewport configuration.",
        "Ensure sticky mobile add-to-cart, responsive images, and accessible tap targets.", no_vp,
    )
    # 22. Structured product data
    has_offer = "Offer" in all_schemas or has_prod_schema
    _add(
        "ecom_structured_product_data", "Structured product data",
        "PASS" if has_offer else "FAIL", "HIGH",
        "Structured product/offer markup present." if has_offer else "Missing Offer/GTIN/SKU structured product attributes.",
        "Include SKU, GTIN/MPN, brand, priceCurrency, and returnPolicy in Product JSON-LD.",
    )
    # 23. Purchase event tracking
    _add(
        "ecom_purchase_event_tracking", "Purchase event tracking",
        "PASS" if conns.get("ga4") else "NOT_CONNECTED", "HIGH",
        "GA4 connected for purchase event verification." if conns.get("ga4") else "GA4 not connected.",
        "Verify GA4 purchase, begin_checkout, and add_to_cart events fire with accurate revenue.",
        hint="Connect Google Analytics 4 to verify purchase event tracking.",
    )

    return VerticalAuditReport(profile=VerticalProfile.ECOMMERCE, selection=sel, checks=checks)
