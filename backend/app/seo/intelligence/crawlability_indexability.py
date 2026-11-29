"""
Crawlability & Indexability Intelligence — Phase 3.1

Sub-phases:
- 3.1.1: Robots and crawl policy (robots.txt, UA rules, sitemaps, disallowed paths, conflicting directives, robots meta, X-Robots-Tag, blocked resources)
- 3.1.2: Indexability analysis (noindex, canonical validation, conflicts, self-referencing, redirect chains, duplicate groups, pagination, parameterized, orphans, soft 404)
- 3.1.3: URL architecture (hierarchy, depth, slug quality, parameter pollution, duplicate paths, redirect chains, HTTP/HTTPS, WWW/non-WWW, trailing slash, language/regional)
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Set
from urllib.parse import urlparse, parse_qs
from pydantic import BaseModel, Field


# ============================================================================
# 3.1.1: Robots and Crawl Policy
# ============================================================================

class RobotsRule(BaseModel):
    user_agent: str
    directive: str  # "allow" or "disallow"
    path: str


class RobotsPolicyReport(BaseModel):
    has_robots_txt: bool
    sitemap_declarations: List[str] = Field(default_factory=list)
    rules: List[RobotsRule] = Field(default_factory=list)
    conflicting_directives: List[str] = Field(default_factory=list)
    blocked_critical_resources: List[str] = Field(default_factory=list)
    googlebot_allowed: bool = True
    observations: List[str] = Field(default_factory=list)


class RobotsPolicyAnalyzer:
    @classmethod
    def parse_robots_txt(
        cls,
        robots_txt_content: str,
        resource_urls: Optional[List[str]] = None,
    ) -> RobotsPolicyReport:
        if not robots_txt_content or not robots_txt_content.strip():
            return RobotsPolicyReport(
                has_robots_txt=False,
                observations=["No robots.txt file declared; search crawlers default to full crawl access."],
            )

        sitemaps: List[str] = []
        rules: List[RobotsRule] = []
        conflicts: List[str] = []
        blocked_resources: List[str] = []
        current_ua = "*"

        lines = robots_txt_content.splitlines()
        for raw_line in lines:
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue

            if ":" in line:
                key, val = [p.strip() for p in line.split(":", 1)]
                key_lower = key.lower()

                if key_lower == "user-agent":
                    current_ua = val
                elif key_lower == "sitemap":
                    sitemaps.append(val)
                elif key_lower in ("disallow", "allow"):
                    rules.append(RobotsRule(user_agent=current_ua, directive=key_lower, path=val))

        # Check for conflicting directives
        paths_seen: Dict[str, Set[str]] = {}
        for r in rules:
            if r.user_agent in ("*", "Googlebot"):
                if r.path not in paths_seen:
                    paths_seen[r.path] = set()
                paths_seen[r.path].add(r.directive)
        
        for p, dirs in paths_seen.items():
            if len(dirs) > 1 and p != "":
                conflicts.append(f"Conflicting Allow/Disallow rule for path: '{p}'")

        # Check for blocked critical resources (CSS, JS)
        resources = resource_urls or []
        for res in resources:
            for r in rules:
                if r.directive == "disallow" and r.path and r.path in res:
                    if any(res.endswith(ext) for ext in [".css", ".js", ".mjs"]):
                        blocked_resources.append(res)
                        break

        # Check googlebot access
        googlebot_blocked = any(
            r.user_agent.lower() in ("googlebot", "*") and r.directive == "disallow" and r.path in ("/", "/*")
            for r in rules
        )

        obs = [
            f"Parsed {len(rules)} directives across declared user agents.",
            f"Found {len(sitemaps)} sitemap reference(s).",
        ]
        if googlebot_blocked:
            obs.append("CRITICAL: Root path is disallowed for Googlebot or general crawlers.")

        return RobotsPolicyReport(
            has_robots_txt=True,
            sitemap_declarations=sitemaps,
            rules=rules,
            conflicting_directives=conflicts,
            blocked_critical_resources=list(set(blocked_resources)),
            googlebot_allowed=not googlebot_blocked,
            observations=obs,
        )


# ============================================================================
# 3.1.2: Indexability Analysis
# ============================================================================

class PageIndexabilityResult(BaseModel):
    url: str
    is_indexable: bool
    status_code: int
    noindex_detected: bool
    noindex_source: Optional[str] = None  # "HTML_META" or "X_ROBOTS_TAG"
    canonical_url: Optional[str] = None
    is_self_canonical: bool = True
    canonical_conflict: Optional[str] = None
    is_soft_404: bool = False
    is_orphan: bool = False
    reasons_non_indexable: List[str] = Field(default_factory=list)


class IndexabilityAnalyzer:
    @classmethod
    def evaluate_page(
        cls,
        url: str,
        status_code: int = 200,
        headers: Optional[Dict[str, str]] = None,
        html: str = "",
        canonical_tag: Optional[str] = None,
        inbound_links_count: int = 1,
    ) -> PageIndexabilityResult:
        hdrs = {k.lower(): v for k, v in (headers or {}).items()}
        reasons: List[str] = []
        noindex = False
        noindex_src = None

        # 1. Status Code
        if status_code != 200:
            reasons.append(f"HTTP status is {status_code} (non-200).")

        # 2. X-Robots-Tag Header
        x_robots = hdrs.get("x-robots-tag", "").lower()
        if "noindex" in x_robots:
            noindex = True
            noindex_src = "X_ROBOTS_TAG"
            reasons.append("X-Robots-Tag response header contains 'noindex'.")

        # 3. HTML Meta Robots
        meta_match = re.search(r'<meta[^>]*name=["\']robots["\'][^>]*content=["\']([^"\']+)["\']', html, re.IGNORECASE)
        if meta_match:
            content = meta_match.group(1).lower()
            if "noindex" in content:
                noindex = True
                noindex_src = "HTML_META"
                reasons.append("HTML <meta name='robots'> contains 'noindex'.")

        # 4. Canonical Evaluation
        is_self_can = True
        canonical_conflict = None
        clean_url = url.split("?")[0].rstrip("/")
        if canonical_tag:
            clean_can = canonical_tag.split("?")[0].rstrip("/")
            if clean_can and clean_can != clean_url:
                is_self_can = False
                canonical_conflict = f"Canonicalized to alternate destination: {canonical_tag}"
                reasons.append(f"Points canonical to external/alternate URL: {canonical_tag}")

        # 5. Soft 404 Detection
        is_soft_404 = False
        if status_code == 200:
            low_html = html.lower()
            if any(phrase in low_html for phrase in ["page not found", "404 not found", "item does not exist", "product unavailable"]):
                if len(html.strip()) < 1500 or "not found" in low_html[:500]:
                    is_soft_404 = True
                    reasons.append("Detected Soft 404: Returns 200 OK but content indicates missing page.")

        # 6. Orphan Check
        is_orphan = inbound_links_count == 0
        if is_orphan:
            reasons.append("Orphan page: Discovered in sitemap/input but has zero internal inbound links.")

        is_indexable = (status_code == 200) and (not noindex) and is_self_can and (not is_soft_404)

        return PageIndexabilityResult(
            url=url,
            is_indexable=is_indexable,
            status_code=status_code,
            noindex_detected=noindex,
            noindex_source=noindex_src,
            canonical_url=canonical_tag,
            is_self_canonical=is_self_can,
            canonical_conflict=canonical_conflict,
            is_soft_404=is_soft_404,
            is_orphan=is_orphan,
            reasons_non_indexable=reasons,
        )


# ============================================================================
# 3.1.3: URL Architecture
# ============================================================================

class UrlArchitectureReport(BaseModel):
    url: str
    folder_depth: int
    slug: str
    slug_quality_score: float  # 0.0 to 1.0
    has_parameter_pollution: bool
    parameters_found: List[str] = Field(default_factory=list)
    has_trailing_slash: bool
    is_https: bool
    is_www: bool
    language_prefix: Optional[str] = None
    architectural_defects: List[str] = Field(default_factory=list)


class UrlArchitectureAuditor:
    @classmethod
    def audit_url(cls, url: str) -> UrlArchitectureReport:
        parsed = urlparse(url)
        path = parsed.path or "/"
        defects: List[str] = []

        # 1. Depth & Slug
        segments = [s for s in path.split("/") if s]
        depth = len(segments)
        slug = segments[-1] if segments else ""

        # 2. Slug Quality
        slug_score = 1.0
        if "_" in slug:
            slug_score -= 0.2
            defects.append("Slug uses underscores instead of hyphens.")
        if any(c.isupper() for c in slug):
            slug_score -= 0.2
            defects.append("Slug contains uppercase characters.")
        if len(slug) > 80:
            slug_score -= 0.3
            defects.append("Excessively long slug (>80 characters).")
        if depth > 4:
            defects.append(f"Excessive folder depth ({depth} levels). Recommend flattening hierarchy.")

        # 3. Parameter Pollution
        params = list(parse_qs(parsed.query).keys())
        has_pollution = any(p.startswith("utm_") or p in ("gclid", "fbclid", "sessionid", "phpsessid") for p in params)
        if has_pollution:
            defects.append("Tracking or session parameters present in canonical URL.")

        # 4. Trailing Slash Consistency
        has_slash = path.endswith("/") if path != "/" else True

        # 5. HTTPS and Host
        is_https = parsed.scheme.lower() == "https"
        if not is_https:
            defects.append("Insecure HTTP protocol used in URL.")
        is_www = parsed.netloc.lower().startswith("www.")

        # 6. Language Prefix
        lang_match = re.match(r"^/([a-z]{2}(?:-[a-z]{2})?)/", path)
        lang_prefix = lang_match.group(1) if lang_match else None

        return UrlArchitectureReport(
            url=url,
            folder_depth=depth,
            slug=slug,
            slug_quality_score=max(0.0, round(slug_score, 2)),
            has_parameter_pollution=has_pollution,
            parameters_found=params,
            has_trailing_slash=has_slash,
            is_https=is_https,
            is_www=is_www,
            language_prefix=lang_prefix,
            architectural_defects=defects,
        )


# ============================================================================
# 3.1.4: E-Commerce Indexability, Facets, Variants & International Diagnostics
# ============================================================================

class EcommerceIndexabilityFinding(BaseModel):
    code: str
    severity: str  # "HIGH", "MEDIUM", "LOW"
    url: str
    detail: str
    recommendation: str


class EcommerceIndexabilityReport(BaseModel):
    original_observed_url: str
    normalized_identity_url: str
    parameter_kinds: Dict[str, List[str]] = Field(default_factory=dict)
    is_collection_scoped_pdp: bool = False
    is_faceted_or_sort_url: bool = False
    is_variant_url: bool = False
    has_locale_currency_param: bool = False
    hreflang_locales: List[str] = Field(default_factory=list)
    has_x_default_hreflang: bool = False
    is_out_of_stock_soft_404: bool = False
    findings: List[EcommerceIndexabilityFinding] = Field(default_factory=list)


class EcommerceIndexabilityAuditor:
    """Evaluates e-commerce SEO indexability on `original_observed_url` (never stripped)."""

    @classmethod
    def audit_commerce_page(
        cls,
        *,
        original_observed_url: str,
        status_code: int = 200,
        html: str = "",
        canonical_tag: Optional[str] = None,
        headers: Optional[Dict[str, str]] = None,
    ) -> EcommerceIndexabilityReport:
        from app.crawl.url_discovery import ParameterKind, UrlNormalizer

        dual = UrlNormalizer.normalize_dual(original_observed_url)
        param_kinds = dual["parameter_kinds"]
        parsed = urlparse(original_observed_url)
        path = parsed.path or "/"
        low_html = (html or "").lower()

        # Detect noindex
        hdrs = {k.lower(): v.lower() for k, v in (headers or {}).items()}
        has_noindex = "noindex" in hdrs.get("x-robots-tag", "")
        meta_robots = re.search(r'<meta[^>]*name=["\']robots["\'][^>]*content=["\']([^"\']+)["\']', html or "", re.I)
        if meta_robots and "noindex" in meta_robots.group(1).lower():
            has_noindex = True

        # Extract canonical from HTML if not explicitly passed
        effective_canonical = canonical_tag
        if not effective_canonical and html:
            can_m = re.search(r'<link[^>]*rel=["\']canonical["\'][^>]*href=["\']([^"\']+)["\']', html, re.I)
            if can_m:
                effective_canonical = can_m.group(1).strip()

        findings: List[EcommerceIndexabilityFinding] = []

        # 1. Collection-scoped PDP duplicate check (Shopify /collections/<cat>/products/<slug>)
        col_pdp_m = re.search(r"/collections/[^/]+(/products/[^/?#]+)", path, re.I)
        is_col_pdp = bool(col_pdp_m)
        if is_col_pdp and col_pdp_m:
            expected_clean_pdp = col_pdp_m.group(1).rstrip("/")
            if not effective_canonical or "/collections/" in effective_canonical.lower():
                findings.append(EcommerceIndexabilityFinding(
                    code="ECOM_COLLECTION_SCOPED_PDP_CANONICAL",
                    severity="HIGH",
                    url=original_observed_url,
                    detail=f"Collection-scoped product URL does not canonicalize to canonical PDP path '{expected_clean_pdp}'.",
                    recommendation=f"Set <link rel='canonical'> to the root product URL ({expected_clean_pdp}) to prevent duplicate PDP indexation.",
                ))

        # 2. Faceted / sort URL indexability leak
        is_facet_or_sort = bool(param_kinds.get(ParameterKind.FACET.value) or param_kinds.get(ParameterKind.SORT.value))
        clean_base_path = f"{parsed.scheme}://{parsed.netloc}{path}".rstrip("/")
        canon_points_clean = bool(effective_canonical and effective_canonical.split("?")[0].rstrip("/") == clean_base_path and "?" not in effective_canonical)
        if is_facet_or_sort and status_code == 200 and not has_noindex and not canon_points_clean:
            findings.append(EcommerceIndexabilityFinding(
                code="ECOM_FACET_INDEXATION_LEAK",
                severity="HIGH",
                url=original_observed_url,
                detail="Faceted or sorted URL is indexable (200 OK without noindex or canonical to clean collection URL).",
                recommendation="Add canonical to the base collection URL or apply meta robots noindex,follow on non-strategic filter/sort combinations.",
            ))

        # 3. Variant URL canonical / indexability check
        is_variant = bool(param_kinds.get(ParameterKind.VARIANT.value))
        if is_variant and status_code == 200 and not effective_canonical:
            findings.append(EcommerceIndexabilityFinding(
                code="ECOM_VARIANT_MISSING_CANONICAL",
                severity="MEDIUM",
                url=original_observed_url,
                detail="Product variant URL has no declared canonical tag, risking duplicate SKU indexation.",
                recommendation="Declare canonical pointing to the parent PDP (or self-canonical only when the variant has unique search demand and distinct Product JSON-LD).",
            ))

        # 4. Out-of-stock / discontinued PDP handling
        visible_text = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", html or "", flags=re.I | re.S)
        visible_text = re.sub(r"<[^>]+>", " ", visible_text).strip()
        is_oos = any(k in visible_text.lower() for k in ("out of stock", "sold out", "currently unavailable", "discontinued"))
        has_oos_schema = "outofstock" in low_html or "discontinued" in low_html
        is_oos_soft_404 = bool(is_oos and status_code == 200 and len(visible_text.split()) < 60)
        if is_oos_soft_404:
            findings.append(EcommerceIndexabilityFinding(
                code="ECOM_OOS_THIN_SOFT_404",
                severity="MEDIUM",
                url=original_observed_url,
                detail="Out-of-stock product page returns HTTP 200 with thin content (<60 words), risking soft-404 classification.",
                recommendation="Retain full product specs + related alternatives with schema.org/OutOfStock for temporary stockouts, or return 410/301 for permanently discontinued SKUs.",
            ))
        elif is_oos and status_code == 200 and not has_oos_schema:
            findings.append(EcommerceIndexabilityFinding(
                code="ECOM_OOS_MISSING_SCHEMA_AVAILABILITY",
                severity="LOW",
                url=original_observed_url,
                detail="Page displays out-of-stock status but does not declare schema.org/OutOfStock in Product Offer JSON-LD.",
                recommendation="Sync offers.availability to https://schema.org/OutOfStock when inventory is depleted.",
            ))

        # 5. International commerce: hreflang + locale/currency canonical preservation
        hreflang_matches = re.findall(r'<link[^>]*rel=["\']alternate["\'][^>]*hreflang=["\']([^"\']+)["\']', html or "", re.I)
        hreflang_locales = list(dict.fromkeys(h.lower() for h in hreflang_matches))
        has_x_default = "x-default" in hreflang_locales
        has_locale_currency = bool(param_kinds.get(ParameterKind.LOCALE_CURRENCY.value))
        if has_locale_currency and effective_canonical and "?" not in effective_canonical and not hreflang_locales:
            findings.append(EcommerceIndexabilityFinding(
                code="ECOM_LOCALE_CURRENCY_CANONICAL_COLLAPSE",
                severity="MEDIUM",
                url=original_observed_url,
                detail="Currency/locale parameterized URL collapses canonical to base URL without hreflang alternates.",
                recommendation="Use dedicated regional URLs or self-referencing canonicals with reciprocal hreflang (including x-default) for international storefronts.",
            ))

        return EcommerceIndexabilityReport(
            original_observed_url=original_observed_url,
            normalized_identity_url=dual["normalized_identity_url"],
            parameter_kinds=param_kinds,
            is_collection_scoped_pdp=is_col_pdp,
            is_faceted_or_sort_url=is_facet_or_sort,
            is_variant_url=is_variant,
            has_locale_currency_param=has_locale_currency,
            hreflang_locales=hreflang_locales,
            has_x_default_hreflang=has_x_default,
            is_out_of_stock_soft_404=is_oos_soft_404,
            findings=findings,
        )
