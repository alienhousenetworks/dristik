"""Deterministic E-Commerce Platform Detection & Platform-Aware Rule Registry.

Identifies the underlying commerce platform (Shopify, WooCommerce, Magento /
Adobe Commerce, BigCommerce, or Custom / Headless) from HTML, HTTP headers,
script/CDN fingerprints, and URL structure, and exposes platform-specific
audit rule profiles plus site composition (`non_commerce` | `pure_commerce` |
`hybrid`).

100% additive: non-commerce sites return `CommercePlatform.UNKNOWN` and
`site_composition = "non_commerce"` without altering existing audit paths.
"""
from __future__ import annotations

import re
from enum import Enum
from typing import Any, Dict, List, Literal, Mapping, Optional, Sequence
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field

from app.domain.business_model import (
    BusinessModelClassification,
    CanonicalBusinessModel,
    has_commerce_component,
    is_commerce_model,
)


class CommercePlatform(str, Enum):
    SHOPIFY = "SHOPIFY"
    WOOCOMMERCE = "WOOCOMMERCE"
    MAGENTO = "MAGENTO"
    BIGCOMMERCE = "BIGCOMMERCE"
    CUSTOM_HEADLESS = "CUSTOM_HEADLESS"
    UNKNOWN = "UNKNOWN"


SiteComposition = Literal["non_commerce", "pure_commerce", "hybrid"]


class PlatformRuleProfile(BaseModel):
    model_config = ConfigDict(frozen=True)

    platform: CommercePlatform
    duplicate_pdp_patterns: List[str] = Field(default_factory=list)
    variant_params: List[str] = Field(default_factory=list)
    facet_params: List[str] = Field(default_factory=list)
    checkout_paths: List[str] = Field(default_factory=list)
    cart_paths: List[str] = Field(default_factory=list)
    collection_paths: List[str] = Field(default_factory=list)
    pdp_paths: List[str] = Field(default_factory=list)
    special_checks: List[str] = Field(default_factory=list)


PLATFORM_RULE_REGISTRY: Dict[CommercePlatform, PlatformRuleProfile] = {
    CommercePlatform.SHOPIFY: PlatformRuleProfile(
        platform=CommercePlatform.SHOPIFY,
        duplicate_pdp_patterns=[r"/collections/[^/]+/products/[^/]+"],
        variant_params=["variant"],
        facet_params=["filter.v.", "filter.p.", "sort_by"],
        checkout_paths=["/checkouts", "/checkout"],
        cart_paths=["/cart"],
        collection_paths=["/collections/"],
        pdp_paths=["/products/"],
        special_checks=[
            "shopify_collection_scoped_pdp_canonical",
            "shopify_variant_canonical_consistency",
            "shopify_liquid_render_parity",
            "shopify_checkout_boundary",
        ],
    ),
    CommercePlatform.WOOCOMMERCE: PlatformRuleProfile(
        platform=CommercePlatform.WOOCOMMERCE,
        duplicate_pdp_patterns=[r"\?add-to-cart="],
        variant_params=["attribute_pa_", "variation_id"],
        facet_params=["filter_", "orderby", "min_price", "max_price"],
        checkout_paths=["/checkout"],
        cart_paths=["/cart"],
        collection_paths=["/product-category/", "/product-tag/", "/shop"],
        pdp_paths=["/product/"],
        special_checks=[
            "woocommerce_add_to_cart_param_indexability",
            "woocommerce_plugin_duplicate_schema",
            "woocommerce_variation_attribute_handling",
            "woocommerce_permalink_canonical",
        ],
    ),
    CommercePlatform.MAGENTO: PlatformRuleProfile(
        platform=CommercePlatform.MAGENTO,
        duplicate_pdp_patterns=[r"/catalog/product/view/"],
        variant_params=["super_attribute"],
        facet_params=["product_list_order", "product_list_dir", "product_list_limit", "cat", "price"],
        checkout_paths=["/checkout", "/onepage"],
        cart_paths=["/checkout/cart"],
        collection_paths=["/catalog/category/", "/category/"],
        pdp_paths=["/catalog/product/", ".html"],
        special_checks=[
            "magento_layered_navigation_facet_trap",
            "magento_configurable_vs_simple_canonical",
            "magento_store_view_hreflang",
        ],
    ),
    CommercePlatform.BIGCOMMERCE: PlatformRuleProfile(
        platform=CommercePlatform.BIGCOMMERCE,
        duplicate_pdp_patterns=[],
        variant_params=["sku", "attribute"],
        facet_params=["sort", "price_min", "price_max", "brand", "mode"],
        checkout_paths=["/checkout"],
        cart_paths=["/cart.php", "/cart"],
        collection_paths=["/categories/", "/brands/"],
        pdp_paths=["/products/"],
        special_checks=[
            "bigcommerce_faceted_search_indexability",
            "bigcommerce_variant_schema_parity",
            "bigcommerce_checkout_boundary",
        ],
    ),
    CommercePlatform.CUSTOM_HEADLESS: PlatformRuleProfile(
        platform=CommercePlatform.CUSTOM_HEADLESS,
        duplicate_pdp_patterns=[],
        variant_params=["variant", "sku", "option", "color", "size"],
        facet_params=["filter", "sort", "sort_by", "color", "size", "brand", "price_min", "price_max"],
        checkout_paths=["/checkout", "/order/pay"],
        cart_paths=["/cart", "/bag", "/basket"],
        collection_paths=["/collections/", "/categories/", "/category/", "/shop/", "/store/", "/c/"],
        pdp_paths=["/products/", "/product/", "/p/", "/dp/", "/item/", "/sku/"],
        special_checks=[
            "headless_js_price_stock_hydration_parity",
            "headless_ssr_product_schema_presence",
        ],
    ),
    CommercePlatform.UNKNOWN: PlatformRuleProfile(
        platform=CommercePlatform.UNKNOWN,
        variant_params=["variant", "sku"],
        facet_params=["filter", "sort", "sort_by", "color", "size"],
        checkout_paths=["/checkout"],
        cart_paths=["/cart", "/bag", "/basket"],
        collection_paths=["/collections/", "/categories/", "/category/", "/shop/", "/store/"],
        pdp_paths=["/products/", "/product/", "/p/", "/item/"],
    ),
}


class PlatformDetectionResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    platform: CommercePlatform = CommercePlatform.UNKNOWN
    evidence: List[str] = Field(default_factory=list)
    confidence_tier: Literal["verified", "inferred", "unavailable"] = "unavailable"
    rule_profile: PlatformRuleProfile = Field(
        default_factory=lambda: PLATFORM_RULE_REGISTRY[CommercePlatform.UNKNOWN]
    )


def _get(obj: Any, key: str, default: Any = None) -> Any:
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def detect_commerce_platform(
    pages: Sequence[Any] = (),
    headers: Optional[Mapping[str, str]] = None,
    urls: Optional[Sequence[str]] = None,
    has_commerce_signals: bool = False,
) -> PlatformDetectionResult:
    """Detect commerce platform from headers, HTML/DOM fingerprints, and URLs."""
    hdrs = {str(k).lower(): str(v).lower() for k, v in (headers or {}).items()}
    html_chunks: List[str] = []
    all_urls: List[str] = [str(u) for u in (urls or []) if u]
    has_js_hydration_hint = False

    for page in pages or ():
        u = str(_get(page, "url", "") or "")
        if u:
            all_urls.append(u)
        raw = str(_get(page, "raw_html", "") or _get(page, "rendered_html", "") or "")
        if raw:
            html_chunks.append(raw[:25000].lower())
        p_hdrs = _get(page, "response_headers") or _get(page, "headers") or {}
        if isinstance(p_hdrs, Mapping):
            for k, v in p_hdrs.items():
                hdrs[str(k).lower()] = str(v).lower()
        if str(_get(page, "render_mode", "") or "") in ("playwright_js", "firecrawl_js"):
            has_js_hydration_hint = True

    html_blob = "\n".join(html_chunks)
    url_blob = "\n".join(u.lower() for u in all_urls)

    scores: Dict[CommercePlatform, List[str]] = {
        CommercePlatform.SHOPIFY: [],
        CommercePlatform.WOOCOMMERCE: [],
        CommercePlatform.MAGENTO: [],
        CommercePlatform.BIGCOMMERCE: [],
    }

    # Shopify fingerprints
    if "x-shopid" in hdrs or "x-shopify-stage" in hdrs or "shopify" in hdrs.get("powered-by", ""):
        scores[CommercePlatform.SHOPIFY].append("Shopify HTTP response header detected")
    if "cdn.shopify.com" in html_blob or "shopify.theme" in html_blob or "shopify-section" in html_blob:
        scores[CommercePlatform.SHOPIFY].append("Shopify CDN/theme script fingerprint detected")
    if re.search(r"/collections/[^/\s]+/products/", url_blob) or "/checkouts/" in url_blob:
        scores[CommercePlatform.SHOPIFY].append("Shopify URL convention (/collections/*/products/ or /checkouts/)")

    # WooCommerce fingerprints
    if "woocommerce" in html_blob or "/wp-content/plugins/woocommerce" in html_blob or "wc-blocks" in html_blob:
        scores[CommercePlatform.WOOCOMMERCE].append("WooCommerce HTML/plugin asset fingerprint detected")
    if "/product-category/" in url_blob or "add-to-cart=" in url_blob or "attribute_pa_" in url_blob:
        scores[CommercePlatform.WOOCOMMERCE].append("WooCommerce URL/query convention detected")

    # Magento / Adobe Commerce fingerprints
    if "mage/cookies" in html_blob or "magento_" in html_blob or "x-magento-init" in html_blob or "static/version" in html_blob:
        scores[CommercePlatform.MAGENTO].append("Magento/Adobe Commerce script/init fingerprint detected")
    if "x-magento-vary" in hdrs or "x-magento-cache-debug" in hdrs:
        scores[CommercePlatform.MAGENTO].append("Magento HTTP cache header detected")
    if "/catalog/product/" in url_blob or "product_list_order=" in url_blob:
        scores[CommercePlatform.MAGENTO].append("Magento catalog/layered-nav URL convention detected")

    # BigCommerce fingerprints
    if "cdn11.bigcommerce.com" in html_blob or "bigcommerce" in hdrs.get("x-bc-storefront-type", "") or "stencil-utils" in html_blob:
        scores[CommercePlatform.BIGCOMMERCE].append("BigCommerce CDN/Stencil fingerprint detected")
    if "/cart.php" in url_blob:
        scores[CommercePlatform.BIGCOMMERCE].append("BigCommerce /cart.php route detected")

    ranked = sorted(
        ((plat, ev) for plat, ev in scores.items() if ev),
        key=lambda item: len(item[1]),
        reverse=True,
    )
    if ranked:
        plat, ev = ranked[0]
        return PlatformDetectionResult(
            platform=plat,
            evidence=ev,
            confidence_tier="verified" if len(ev) >= 2 or any("header" in e.lower() or "cdn" in e.lower() for e in ev) else "inferred",
            rule_profile=PLATFORM_RULE_REGISTRY[plat],
        )

    # Custom / headless storefront if commerce signals exist without a SaaS CMS fingerprint
    commerce_url_signal = bool(
        re.search(r"/(?:products?|collections?|categories?|shop|store|cart|checkout|bag|basket)(?:/|$)", url_blob)
    )
    if has_commerce_signals or commerce_url_signal:
        ev = ["Commerce storefront signals detected without standard SaaS platform fingerprint"]
        if "__next_data__" in html_blob or "__nuxt__" in html_blob or has_js_hydration_hint:
            ev.append("SPA/headless hydration markers detected (__NEXT_DATA__/__NUXT__/JS render)")
        return PlatformDetectionResult(
            platform=CommercePlatform.CUSTOM_HEADLESS,
            evidence=ev,
            confidence_tier="inferred",
            rule_profile=PLATFORM_RULE_REGISTRY[CommercePlatform.CUSTOM_HEADLESS],
        )

    return PlatformDetectionResult()


_STORE_PATH_RE = re.compile(
    r"/(?:products?|collections?|categor(?:y|ies)|shop|store|cart|checkout|bag|basket|p|dp|item|sku)(?:/|$)",
    re.I,
)
_NON_STORE_SECTION_RE = re.compile(
    r"/(?:services?|solutions?|pricing|plans|docs|documentation|api|developers|case-stud|clients|agency|consulting|platform|features)(?:/|$)",
    re.I,
)


def detect_site_composition(
    classification: Optional[BusinessModelClassification] = None,
    urls: Optional[Sequence[str]] = None,
    pages: Optional[Sequence[Any]] = None,
    site_type: Optional[str] = None,
) -> SiteComposition:
    """Classify site as `non_commerce`, `pure_commerce`, or `hybrid`.

    Hybrid means the domain contains BOTH a substantial non-store site
    (e.g., B2B/SaaS/services/docs/editorial) AND an e-commerce store section.
    """
    all_urls: List[str] = [str(u) for u in (urls or []) if u]
    for p in pages or ():
        u = str(_get(p, "url", "") or "")
        if u:
            all_urls.append(u)

    store_urls = 0
    non_store_section_urls = 0
    for u in dict.fromkeys(all_urls):
        path = urlparse(u).path.lower()
        if _STORE_PATH_RE.search(path):
            store_urls += 1
        elif _NON_STORE_SECTION_RE.search(path):
            non_store_section_urls += 1

    st_low = (site_type or "").strip().lower()
    explicit_commerce = any(
        k in st_low for k in ("ecommerce", "e-commerce", "d2c", "dtc", "shop", "store", "retail", "marketplace", "subscription", "b2b_commerce", "digital_product")
    )
    explicit_hybrid = "hybrid" in st_low

    has_commerce = explicit_commerce or (store_urls >= 2)
    has_non_commerce = non_store_section_urls >= 2

    if classification is not None:
        if has_commerce_component(classification):
            has_commerce = True
        non_commerce_models = [
            m
            for m in ([classification.primary_model] + list(classification.secondary_models))
            if not is_commerce_model(m) and m != CanonicalBusinessModel.UNKNOWN_MIXED
        ]
        if non_commerce_models:
            has_non_commerce = True

    if explicit_hybrid or (has_commerce and has_non_commerce):
        return "hybrid"
    if has_commerce:
        return "pure_commerce"
    return "non_commerce"


def is_store_page_type(page_type: Optional[str]) -> bool:
    """Return True when a page archetype belongs to the e-commerce store section."""
    pt = (page_type or "").strip().lower()
    return pt in {
        "product",
        "product_detail",
        "product_page",
        "collection",
        "category",
        "category_page",
        "cart",
        "checkout",
        "policy",
        "search_results",
        "search",
    }
