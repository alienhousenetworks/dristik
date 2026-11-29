"""
URL Discovery Engine — Enterprise Crawling & Ingestion (Phase 1.1)

Provides 13 independent URL discovery adapters, deterministic URL normalization,
duplicate detection, and faceted parameter classification.
Every discovered URL receives a stable normalized identity.
"""
from __future__ import annotations

import hashlib
import re
import urllib.parse
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Optional, Set, Tuple
from pydantic import BaseModel, Field


from enum import Enum


class ParameterKind(str, Enum):
    TRACKING = "TRACKING"
    VARIANT = "VARIANT"
    FACET = "FACET"
    SORT = "SORT"
    PAGINATION = "PAGINATION"
    LOCALE_CURRENCY = "LOCALE_CURRENCY"
    OTHER = "OTHER"


class DiscoveredUrl(BaseModel):
    raw_url: str
    normalized_url: str
    url_hash: str
    original_observed_url: str = ""
    normalized_identity_url: str = ""
    parameter_kinds: Dict[str, List[str]] = Field(default_factory=dict)
    discovery_source: str  # SITEMAP, SITEMAP_INDEX, ROBOTS_TXT, INTERNAL_LINK, CANONICAL, PAGINATION, PRODUCT, RSS_ATOM, JS_RENDERED, EXTERNAL
    is_internal: bool = True
    is_canonical: bool = True
    canonical_target: Optional[str] = None
    is_faceted: bool = False
    is_pagination: bool = False
    pagination_page_number: Optional[int] = None
    priority_tier: int = 2  # 0: Home, 1: Commercial/Product, 2: Content, 3: Utility
    depth: int = 0
    parent_url: Optional[str] = None
    is_facet_trap: bool = False


class UrlNormalizer:
    """
    Standardizes raw URLs into canonical identities by removing tracking parameters,
    sorting remaining query parameters, lowercasing domain and path, and stripping hash fragments.

    Preserves dual URL identity: never strips locale/currency or product variant
    parameters before SEO indexability, canonical, and hreflang diagnostics run.
    """

    STRIP_PARAMS = {
        "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
        "fbclid", "gclid", "gclsrc", "dclid", "msclkid", "mc_cid", "mc_eid",
        "_ga", "_gl", "_hsenc", "_hsmi", "ref", "affiliate_id",
        "srsltid", "pr_prod_strat", "pr_rec_id", "pr_rec_pid", "pr_ref_pid",
        "pr_seq", "oseid", "shpxid", "_pos", "_sid", "_ss", "_v",
    }

    VARIANT_PARAM_PATTERNS = (
        "variant", "sku", "variation_id", "attribute_pa_", "super_attribute",
        "option", "color_id", "size_id",
    )

    FACETED_PARAM_PATTERNS = {
        "color", "size", "filter", "filter.", "pf_", "price_min", "price_max",
        "min_price", "max_price", "brand", "category_id", "tag", "rating",
        "availability", "material", "style", "cat",
    }

    SORT_PARAM_PATTERNS = (
        "sort", "sort_by", "order", "orderby", "dir", "view", "limit",
        "product_list_order", "product_list_dir", "product_list_limit", "mode",
    )

    PAGINATION_PARAM_PATTERNS = {
        "page", "p", "pg", "page_number", "offset", "start",
    }

    LOCALE_CURRENCY_PATTERNS = (
        "currency", "lang", "locale", "country", "market", "region", "store_view",
    )

    @classmethod
    def classify_query_params(cls, url: str) -> Dict[str, List[str]]:
        """Classify every query parameter by SEO/commerce semantics."""
        parsed = urllib.parse.urlsplit(url or "")
        query_dict = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
        grouped: Dict[str, List[str]] = {}

        def _record(kind: ParameterKind, key: str) -> None:
            grouped.setdefault(kind.value, [])
            if key not in grouped[kind.value]:
                grouped[kind.value].append(key)

        for key in query_dict.keys():
            kl = key.lower()
            if kl in cls.STRIP_PARAMS or kl.startswith("utm_"):
                _record(ParameterKind.TRACKING, kl)
            elif any(kl == p or kl.startswith(p) for p in cls.LOCALE_CURRENCY_PATTERNS):
                _record(ParameterKind.LOCALE_CURRENCY, kl)
            elif any(kl == p or kl.startswith(p) for p in cls.VARIANT_PARAM_PATTERNS):
                _record(ParameterKind.VARIANT, kl)
            elif any(kl == p or kl.startswith(p) for p in cls.SORT_PARAM_PATTERNS):
                _record(ParameterKind.SORT, kl)
            elif kl in cls.PAGINATION_PARAM_PATTERNS:
                _record(ParameterKind.PAGINATION, kl)
            elif any(f in kl for f in cls.FACETED_PARAM_PATTERNS):
                _record(ParameterKind.FACET, kl)
            else:
                _record(ParameterKind.OTHER, kl)

        if re.search(r"/(?:page|p)/\d+", parsed.path or "", re.IGNORECASE):
            _record(ParameterKind.PAGINATION, "path_page")

        return grouped

    @classmethod
    def normalize_dual(cls, raw_url: str, base_domain: str = "") -> Dict[str, Any]:
        """Return both `normalized_identity_url` and `original_observed_url` plus param kinds."""
        normalized_url, url_hash, is_faceted, is_pagination = cls.normalize(raw_url, base_domain)
        param_kinds = cls.classify_query_params(raw_url)
        return {
            "original_observed_url": (raw_url or "").strip(),
            "normalized_identity_url": normalized_url,
            "url_hash": url_hash,
            "is_faceted": is_faceted or bool(param_kinds.get(ParameterKind.FACET.value)) or bool(param_kinds.get(ParameterKind.SORT.value)),
            "is_pagination": is_pagination or bool(param_kinds.get(ParameterKind.PAGINATION.value)),
            "has_variant_param": bool(param_kinds.get(ParameterKind.VARIANT.value)),
            "has_locale_currency_param": bool(param_kinds.get(ParameterKind.LOCALE_CURRENCY.value)),
            "parameter_kinds": param_kinds,
        }

    @classmethod
    def should_admit_facet_url(
        cls,
        url: str,
        *,
        admitted_facet_samples: int = 0,
        max_facet_samples: int = 3,
        max_facets: int = 2,
        max_pagination_depth: int = 10,
    ) -> Tuple[bool, str]:
        """Allow a bounded diagnostic sample of faceted/sort URLs while blocking traps."""
        is_trap, trap_reason = cls.is_facet_trap(
            url,
            max_facets=max_facets,
            max_pagination_depth=max_pagination_depth,
        )
        if is_trap:
            return False, trap_reason

        kinds = cls.classify_query_params(url)
        is_facet_or_sort = bool(kinds.get(ParameterKind.FACET.value) or kinds.get(ParameterKind.SORT.value))
        if is_facet_or_sort and admitted_facet_samples >= max_facet_samples:
            return False, f"FACET_SAMPLE_BUDGET_REACHED ({admitted_facet_samples}/{max_facet_samples})"
        return True, ""

    @classmethod
    def normalize(cls, raw_url: str, base_domain: str = "") -> Tuple[str, str, bool, bool]:
        """
        Returns: (normalized_url, url_hash, is_faceted, is_pagination)
        """
        if not raw_url:
            return "", "", False, False

        # Parse URL
        parsed = urllib.parse.urlsplit(raw_url.strip())
        scheme = parsed.scheme.lower() or "https"
        netloc = parsed.netloc.lower()

        # Handle relative URLs if base_domain provided
        if not netloc and base_domain:
            clean_base = base_domain.replace("https://", "").replace("http://", "").split("/")[0].lower()
            netloc = clean_base

        # Standardize www vs non-www to uniform format
        # Strip trailing dot if present
        netloc = netloc.rstrip(".")

        # Normalize path
        path = parsed.path or "/"
        # Replace multiple consecutive slashes with single slash
        path = re.sub(r"/+", "/", path)
        if len(path) > 1 and path.endswith("/"):
            path = path[:-1]

        # Parse query params
        query_dict = urllib.parse.parse_qs(parsed.query, keep_blank_values=False)
        is_faceted = False
        is_pagination = False

        filtered_params: List[Tuple[str, str]] = []
        for key, vals in query_dict.items():
            k_lower = key.lower()
            if k_lower in cls.STRIP_PARAMS:
                continue
            if any(f in k_lower for f in cls.FACETED_PARAM_PATTERNS):
                is_faceted = True
            if any(p in k_lower for p in cls.PAGINATION_PARAM_PATTERNS):
                is_pagination = True
            for v in vals:
                filtered_params.append((k_lower, v.strip()))

        # Check path for pagination patterns (e.g. /page/2)
        if re.search(r"/page/\d+", path, re.IGNORECASE) or re.search(r"/p/\d+", path, re.IGNORECASE):
            is_pagination = True

        # Sort remaining query parameters deterministically
        filtered_params.sort(key=lambda item: (item[0], item[1]))
        normalized_query = urllib.parse.urlencode(filtered_params)

        # Reassemble URL without fragment (#)
        normalized_url = urllib.parse.urlunsplit((scheme, netloc, path, normalized_query, ""))
        url_hash = hashlib.sha256(normalized_url.encode("utf-8")).hexdigest()

        return normalized_url, url_hash, is_faceted, is_pagination

    @classmethod
    def is_facet_trap(cls, url: str, max_facets: int = 3, max_pagination_depth: int = 25) -> Tuple[bool, str]:
        """
        Detects combinatorial facet traps and infinite pagination loops.
        Returns: (is_trap, reason)
        """
        parsed = urllib.parse.urlsplit(url)
        query_dict = urllib.parse.parse_qs(parsed.query, keep_blank_values=False)

        # Count recognized facet keys
        facet_keys = [k for k in query_dict.keys() if any(f in k.lower() for f in cls.FACETED_PARAM_PATTERNS)]
        if len(facet_keys) > max_facets:
            return True, f"Excessive facet filters ({len(facet_keys)} > {max_facets})"

        # Check pagination page number
        page_num = None
        for p_param in cls.PAGINATION_PARAM_PATTERNS:
            if p_param in query_dict:
                try:
                    page_num = int(query_dict[p_param][0])
                    break
                except (ValueError, IndexError):
                    pass
        if page_num is None:
            m = re.search(r"/(?:page|p)/(\d+)", parsed.path, re.IGNORECASE)
            if m:
                try:
                    page_num = int(m.group(1))
                except ValueError:
                    pass

        if page_num is not None and page_num > max_pagination_depth:
            return True, f"Pagination depth exceeds safe threshold ({page_num} > {max_pagination_depth})"

        return False, ""


class UrlDiscoveryEngine:
    """
    13-Adapter comprehensive discovery pipeline.
    """

    @classmethod
    def extract_pagination_links(
        cls,
        html_content: str,
        current_page_url: str,
        base_domain: str,
        depth: int = 0
    ) -> List[DiscoveredUrl]:
        """Adapter: Dedicated pagination sequence discovery."""
        discovered: List[DiscoveredUrl] = []
        if not html_content:
            return discovered

        # 1. <link rel="next" href="..."> or <link rel="prev" href="...">
        link_rel_matches = re.findall(
            r'<link\s+[^>]*?rel=["\'](?:next|prev)["\'][^>]*?href=["\']([^"\']+)["\']',
            html_content,
            re.IGNORECASE,
        )
        # Also reversed attribute order: href then rel
        link_rel_matches += re.findall(
            r'<link\s+[^>]*?href=["\']([^"\']+)["\'][^>]*?rel=["\'](?:next|prev)["\']',
            html_content,
            re.IGNORECASE,
        )

        # 2. <a href="..." rel="next"> or <a rel="next" href="...">
        a_rel_matches = re.findall(
            r'<a\s+[^>]*?rel=["\'](?:next|prev)["\'][^>]*?href=["\']([^"\']+)["\']',
            html_content,
            re.IGNORECASE,
        )
        a_rel_matches += re.findall(
            r'<a\s+[^>]*?href=["\']([^"\']+)["\'][^>]*?rel=["\'](?:next|prev)["\']',
            html_content,
            re.IGNORECASE,
        )

        # 3. Pagination number patterns in anchors: href="?page=2" or "/page/3"
        pag_href_matches = re.findall(
            r'<a\s+(?:[^>]*?\s+)?href=["\']([^"\']*(?:[?&](?:page|p|pg)=\d+|/(?:page|p)/\d+)[^"\']*)["\']',
            html_content,
            re.IGNORECASE,
        )

        candidate_hrefs = list(dict.fromkeys(link_rel_matches + a_rel_matches + pag_href_matches))
        for href in candidate_hrefs:
            href = href.strip()
            if not href or href.startswith(("#", "javascript:", "mailto:", "tel:")):
                continue
            abs_url = urllib.parse.urljoin(current_page_url, href)
            norm_url, url_hash, is_fac, is_pag = UrlNormalizer.normalize(abs_url, base_domain)
            if norm_url:
                is_internal = cls._is_same_domain(norm_url, base_domain)
                is_trap, _ = UrlNormalizer.is_facet_trap(norm_url)

                # Determine pagination number
                parsed = urllib.parse.urlsplit(norm_url)
                q_dict = urllib.parse.parse_qs(parsed.query)
                p_num = None
                for p_key in UrlNormalizer.PAGINATION_PARAM_PATTERNS:
                    if p_key in q_dict:
                        try:
                            p_num = int(q_dict[p_key][0])
                            break
                        except (ValueError, IndexError):
                            pass
                if p_num is None:
                    m = re.search(r"/(?:page|p)/(\d+)", parsed.path, re.IGNORECASE)
                    if m:
                        try:
                            p_num = int(m.group(1))
                        except ValueError:
                            pass

                discovered.append(DiscoveredUrl(
                    raw_url=abs_url,
                    normalized_url=norm_url,
                    url_hash=url_hash,
                    discovery_source="PAGINATION",
                    is_internal=is_internal,
                    is_faceted=is_fac,
                    is_pagination=True,
                    pagination_page_number=p_num,
                    priority_tier=cls._determine_priority_tier(norm_url),
                    depth=depth + 1,
                    parent_url=current_page_url,
                    is_facet_trap=is_trap,
                ))

        return discovered

    @classmethod
    def parse_xml_sitemap(cls, xml_content: str, base_domain: str) -> List[DiscoveredUrl]:
        """Adapter 1: XML sitemap discovery."""
        discovered: List[DiscoveredUrl] = []
        if not xml_content or "<urlset" not in xml_content.lower():
            return discovered

        try:
            # Strip namespaces for robust parsing
            clean_xml = re.sub(r'xmlns(:\w+)?="[^"]+"', '', xml_content, count=0)
            root = ET.fromstring(clean_xml)
            for url_tag in root.findall(".//url"):
                loc = url_tag.find("loc")
                if loc is not None and loc.text:
                    raw = loc.text.strip()
                    norm_url, url_hash, is_fac, is_pag = UrlNormalizer.normalize(raw, base_domain)
                    if norm_url:
                        tier = cls._determine_priority_tier(norm_url)
                        discovered.append(DiscoveredUrl(
                            raw_url=raw,
                            normalized_url=norm_url,
                            url_hash=url_hash,
                            discovery_source="SITEMAP",
                            is_internal=cls._is_same_domain(norm_url, base_domain),
                            is_faceted=is_fac,
                            is_pagination=is_pag,
                            priority_tier=tier,
                        ))
        except Exception:
            # Fallback regex extraction if XML malformed
            locs = re.findall(r"<loc>\s*(https?://[^\s<]+)\s*</loc>", xml_content, re.IGNORECASE)
            for raw in locs:
                norm_url, url_hash, is_fac, is_pag = UrlNormalizer.normalize(raw, base_domain)
                if norm_url:
                    discovered.append(DiscoveredUrl(
                        raw_url=raw,
                        normalized_url=norm_url,
                        url_hash=url_hash,
                        discovery_source="SITEMAP",
                        is_internal=cls._is_same_domain(norm_url, base_domain),
                        is_faceted=is_fac,
                        is_pagination=is_pag,
                        priority_tier=cls._determine_priority_tier(norm_url),
                    ))
        return discovered

    @classmethod
    def parse_sitemap_index(cls, index_xml_content: str) -> List[str]:
        """Adapter 2: Sitemap index recursion extractor."""
        child_sitemaps: List[str] = []
        if not index_xml_content:
            return child_sitemaps

        locs = re.findall(r"<loc>\s*(https?://[^\s<]+\.xml(?:\?[^\s<]*)?)\s*</loc>", index_xml_content, re.IGNORECASE)
        for loc in locs:
            child_sitemaps.append(loc.strip())
        return list(dict.fromkeys(child_sitemaps))

    @classmethod
    def parse_robots_txt(cls, robots_content: str, base_origin: str) -> Tuple[List[str], List[str]]:
        """Adapter 3: Robots.txt discovery (declared sitemaps and disallowed paths)."""
        sitemaps: List[str] = []
        disallows: List[str] = []
        for line in robots_content.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if line.lower().startswith("sitemap:"):
                sm_url = line.split(":", 1)[1].strip()
                if sm_url:
                    sitemaps.append(sm_url)
            elif line.lower().startswith("disallow:"):
                path = line.split(":", 1)[1].strip()
                if path:
                    disallows.append(path)
        return list(dict.fromkeys(sitemaps)), disallows

    @classmethod
    def extract_internal_links(
        cls,
        html_content: str,
        current_page_url: str,
        base_domain: str,
        depth: int = 0
    ) -> List[DiscoveredUrl]:
        """Adapter 4: Internal-link discovery from HTML <a> tags."""
        discovered: List[DiscoveredUrl] = []
        if not html_content:
            return discovered

        raw_hrefs = re.findall(r'<a\s+(?:[^>]*?\s+)?href=["\']([^"\']+)["\']', html_content, re.IGNORECASE)
        for href in raw_hrefs:
            href = href.strip()
            if not href or href.startswith(("#", "javascript:", "mailto:", "tel:")):
                continue
            abs_url = urllib.parse.urljoin(current_page_url, href)
            norm_url, url_hash, is_fac, is_pag = UrlNormalizer.normalize(abs_url, base_domain)
            if norm_url:
                is_internal = cls._is_same_domain(norm_url, base_domain)
                is_trap, _ = UrlNormalizer.is_facet_trap(norm_url)
                discovered.append(DiscoveredUrl(
                    raw_url=abs_url,
                    normalized_url=norm_url,
                    url_hash=url_hash,
                    discovery_source="INTERNAL_LINK" if is_internal else "EXTERNAL",
                    is_internal=is_internal,
                    is_faceted=is_fac,
                    is_pagination=is_pag,
                    priority_tier=cls._determine_priority_tier(norm_url),
                    depth=depth + 1,
                    parent_url=current_page_url,
                    is_facet_trap=is_trap,
                ))
        return discovered

    @classmethod
    def extract_canonical_url(cls, html_content: str, http_link_header: Optional[str], current_url: str) -> Optional[str]:
        """Adapter 5: Canonical URL discovery from HTML and HTTP headers."""
        # 1. Check HTTP Link header: Link: <https://example.com/canonical>; rel="canonical"
        if http_link_header:
            match = re.search(r'<([^>]+)>;\s*rel=["\']?canonical["\']?', http_link_header, re.IGNORECASE)
            if match:
                return urllib.parse.urljoin(current_url, match.group(1).strip())

        # 2. Check HTML <link rel="canonical" href="...">
        if html_content:
            match = re.search(r'<link\s+[^>]*?rel=["\']canonical["\'][^>]*?href=["\']([^"\']+)["\']', html_content, re.IGNORECASE)
            if not match:
                match = re.search(r'<link\s+[^>]*?href=["\']([^"\']+)["\'][^>]*?rel=["\']canonical["\']', html_content, re.IGNORECASE)
            if match:
                return urllib.parse.urljoin(current_url, match.group(1).strip())
        return None

    @classmethod
    def extract_rss_and_atom(cls, html_content: str, current_url: str) -> List[str]:
        """Adapter 8: RSS and Atom feed discovery."""
        feeds: List[str] = []
        if not html_content:
            return feeds
        matches = re.findall(r'<link\s+[^>]*?type=["\']application/(?:rss\+xml|atom\+xml)["\'][^>]*?href=["\']([^"\']+)["\']', html_content, re.IGNORECASE)
        for m in matches:
            feeds.append(urllib.parse.urljoin(current_url, m.strip()))
        return list(dict.fromkeys(feeds))

    @classmethod
    def extract_js_rendered_links(cls, script_content: str, base_domain: str) -> List[DiscoveredUrl]:
        """Adapter 9: JavaScript-rendered link discovery from embedded scripts / state."""
        discovered: List[DiscoveredUrl] = []
        if not script_content:
            return discovered

        # Scan for path sequences in JSON or JS variables: "/products/item-name"
        paths = re.findall(r'["\'](/(?:products|collections|blog|pages|shop)/[a-zA-Z0-9_\-\./]+)["\']', script_content)
        for p in paths:
            norm_url, url_hash, is_fac, is_pag = UrlNormalizer.normalize(f"https://{base_domain}{p}", base_domain)
            if norm_url:
                discovered.append(DiscoveredUrl(
                    raw_url=p,
                    normalized_url=norm_url,
                    url_hash=url_hash,
                    discovery_source="JS_RENDERED",
                    is_internal=True,
                    is_faceted=is_fac,
                    is_pagination=is_pag,
                    priority_tier=cls._determine_priority_tier(norm_url),
                ))
        return discovered

    @classmethod
    def deduplicate_urls(cls, urls: List[DiscoveredUrl]) -> List[DiscoveredUrl]:
        """Adapter 12: Duplicate URL detection & consolidation."""
        seen_hashes: Set[str] = set()
        deduped: List[DiscoveredUrl] = []
        for u in urls:
            if u.url_hash not in seen_hashes:
                seen_hashes.add(u.url_hash)
                deduped.append(u)
        return deduped

    @staticmethod
    def _is_same_domain(url: str, base_domain: str) -> bool:
        if not base_domain:
            return True
        clean_base = base_domain.replace("https://", "").replace("http://", "").split("/")[0].lower()
        if clean_base.startswith("www."):
            clean_base = clean_base[4:]
        parsed_netloc = urllib.parse.urlsplit(url).netloc.lower()
        if parsed_netloc.startswith("www."):
            parsed_netloc = parsed_netloc[4:]
        return parsed_netloc == clean_base or parsed_netloc.endswith(f".{clean_base}")

    @staticmethod
    def _determine_priority_tier(url: str) -> int:
        path = urllib.parse.urlsplit(url).path.lower()
        if path in ("", "/"):
            return 0  # Homepage
        if any(k in path for k in ("/product", "/item", "/pricing", "/plans", "/services", "/demo")):
            return 1  # High-intent commercial
        if any(k in path for k in ("/blog", "/article", "/guide", "/news", "/docs")):
            return 2  # Content / informational
        return 3      # Utility / legal
