"""Layer 2 — Bounded Lightweight Catalog-Wide Technical Hygiene Scanner.

Fast HTTP-only (no Playwright, no LLM) catalog scanner for `DEEP` / `ENTERPRISE` /
`FULL_SITE` commerce audits. Evaluates sitemap product and collection URLs within
strict concurrency, rate-limit, retry/backoff, robots.txt, and SSRF bounds, and
produces a compact `CatalogHygieneSummary` without bloating `PageEvidence`.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import re
import time
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple
from urllib.parse import urlparse

import httpx
from pydantic import BaseModel, Field

from app.core.security.ssrf import is_safe_url
from app.crawl.url_frontier import classify_page_type


class CatalogUrlCheck(BaseModel):
    url: str
    page_type: str
    status_code: int = 0
    redirected: bool = False
    title: str = ""
    h1_count: int = 0
    canonical: str = ""
    canonical_is_self: bool = False
    has_product_schema: bool = False
    has_offer_price: bool = False
    has_offer_availability: bool = False
    is_out_of_stock: bool = False
    is_soft_404: bool = False
    is_noindex: bool = False
    word_count: int = 0
    meta_description: str = ""
    description_fingerprint: str = ""
    has_gtin_or_mpn: bool = False
    has_brand: bool = False
    has_rating: bool = False
    has_shipping_details: bool = False
    has_return_policy: bool = False
    light_reason: str = ""
    template: str = ""
    error: Optional[str] = None


class CatalogHygieneSummary(BaseModel):
    domain: str
    sitemap_urls_discovered: int = 0
    urls_targeted: int = 0
    urls_scanned: int = 0
    urls_skipped_robots: int = 0
    urls_skipped_ssrf: int = 0
    urls_failed: int = 0
    scan_completion_pct: float = 0.0
    status_code_distribution: Dict[str, int] = Field(default_factory=dict)
    redirect_count: int = 0
    missing_title_count: int = 0
    duplicate_title_count: int = 0
    missing_h1_count: int = 0
    missing_canonical_count: int = 0
    non_self_canonical_count: int = 0
    collection_scoped_pdp_canonical_defect_count: int = 0
    product_pages_scanned: int = 0
    missing_product_schema_count: int = 0
    missing_offer_fields_count: int = 0
    out_of_stock_count: int = 0
    soft_404_count: int = 0
    noindex_count: int = 0
    thin_content_count: int = 0
    missing_meta_description_count: int = 0
    duplicate_description_count: int = 0
    duplicate_description_groups: int = 0
    missing_gtin_or_mpn_count: int = 0
    missing_brand_count: int = 0
    missing_shipping_details_count: int = 0
    missing_return_policy_count: int = 0
    indexable_search_pages: int = 0
    pagination_pages_checked: int = 0
    pagination_canonical_to_page_one: int = 0
    pagination_duplicate_title: int = 0
    checks_by_reason: Dict[str, int] = Field(default_factory=dict)
    template_defect_rates: List[Dict[str, Any]] = Field(default_factory=list)
    sample_defective_urls: Dict[str, List[str]] = Field(default_factory=dict)


def _meta_content(html: str, name: str) -> str:
    """content="" of <meta name=NAME>, whatever the attribute order."""
    for tag in re.findall(r"<meta\b[^>]*>", html, re.I):
        if re.search(r'name\s*=\s*["\']%s["\']' % re.escape(name), tag, re.I):
            m = re.search(r'content\s*=\s*["\']([^"\']*)["\']', tag, re.I)
            return m.group(1) if m else ""
    return ""


def _inspect_lightweight_html(url: str, status_code: int, redirected: bool, html: str) -> CatalogUrlCheck:
    pt = classify_page_type(urlparse(url).path)
    title_m = re.search(r"<title[^>]*>(.*?)</title>", html, re.I | re.S)
    title = re.sub(r"\s+", " ", title_m.group(1)).strip() if title_m else ""
    h1_count = len(re.findall(r"<h1\b", html, re.I))
    can_m = re.search(r'<link[^>]*rel=["\']canonical["\'][^>]*href=["\']([^"\']+)["\']', html, re.I)
    canonical = can_m.group(1).strip() if can_m else ""

    norm_u = url.split("?")[0].rstrip("/").lower()
    norm_c = canonical.split("?")[0].rstrip("/").lower()
    can_is_self = bool(canonical) and norm_c == norm_u

    has_prod_schema = False
    has_offer_price = False
    has_offer_avail = False
    has_gtin = has_brand = has_rating = has_shipping = has_return = False
    for block in re.findall(r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', html, re.I | re.S):
        try:
            data = json.loads(block.strip())
        except Exception:
            continue
        items = data.get("@graph", [data]) if isinstance(data, dict) else (data if isinstance(data, list) else [])
        for it in items:
            if not isinstance(it, dict):
                continue
            t = it.get("@type", "")
            t_list = t if isinstance(t, list) else [t]
            if "Product" in t_list:
                has_prod_schema = True
                offers = it.get("offers")
                o_list = offers if isinstance(offers, list) else ([offers] if isinstance(offers, dict) else [])
                for o in o_list:
                    if isinstance(o, dict):
                        if o.get("price") not in (None, "") or o.get("lowPrice") not in (None, ""):
                            has_offer_price = True
                        if o.get("availability"):
                            has_offer_avail = True
                if any(it.get(k) for k in ("gtin", "gtin8", "gtin12", "gtin13", "gtin14", "mpn", "isbn")) or any(
                    isinstance(o, dict) and any(o.get(k) for k in ("gtin", "gtin13", "gtin12", "mpn"))
                    for o in o_list
                ):
                    has_gtin = True
                if it.get("brand"):
                    has_brand = True
                if it.get("aggregateRating") or it.get("review"):
                    has_rating = True
                if it.get("shippingDetails") or any(isinstance(o, dict) and o.get("shippingDetails") for o in o_list):
                    has_shipping = True
                if it.get("hasMerchantReturnPolicy") or any(
                    isinstance(o, dict) and o.get("hasMerchantReturnPolicy") for o in o_list
                ):
                    has_return = True

    visible = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", html, flags=re.I | re.S)
    visible = re.sub(r"<[^>]+>", " ", visible).strip()
    low_vis = visible.lower()
    is_oos = any(k in low_vis for k in ("out of stock", "sold out", "currently unavailable"))
    is_soft_404 = bool(
        status_code == 200
        and (
            (is_oos and len(visible.split()) < 50)
            or any(p in low_vis[:600] for p in ("page not found", "404 not found", "product not found"))
        )
    )

    robots_content = _meta_content(html, "robots")
    is_noindex = "noindex" in robots_content.lower()
    meta_desc = re.sub(r"\s+", " ", _meta_content(html, "description")).strip()
    # Main copy without header / nav / footer boilerplate, for word count and duplicate detection.
    main_html = re.sub(r"<(script|style|noscript|header|nav|footer|aside)[^>]*>.*?</\1>", " ", html, flags=re.I | re.S)
    words = re.sub(r"<[^>]+>", " ", main_html).split()
    # Fingerprint the longest text block (where product/category descriptions live), so the
    # per-page title and H1 do not hide copy pasted across many pages.
    main_body = re.sub(r"<head\b.*?</head>", " ", main_html, flags=re.I | re.S)
    blocks = [b.split() for b in re.split(r"<[^>]+>", main_body)]
    longest = max(blocks, key=len) if blocks else []
    body_sample = " ".join(w.lower() for w in longest[:200]) if len(longest) >= 30 else ""
    fingerprint = hashlib.sha1(body_sample.encode("utf-8")).hexdigest()[:16] if body_sample else ""

    return CatalogUrlCheck(
        url=url,
        page_type=pt,
        is_noindex=is_noindex,
        word_count=len(words),
        meta_description=meta_desc[:300],
        description_fingerprint=fingerprint,
        has_gtin_or_mpn=has_gtin,
        has_brand=has_brand,
        has_rating=has_rating,
        has_shipping_details=has_shipping,
        has_return_policy=has_return,
        status_code=status_code,
        redirected=redirected,
        title=title,
        h1_count=h1_count,
        canonical=canonical,
        canonical_is_self=can_is_self,
        has_product_schema=has_prod_schema,
        has_offer_price=has_offer_price,
        has_offer_availability=has_offer_avail,
        is_out_of_stock=is_oos,
        is_soft_404=is_soft_404,
    )


class CatalogHygieneScanner:
    """Bounded async HTTP-only scanner for Layer 2 catalog technical hygiene."""

    def __init__(
        self,
        *,
        max_urls: int = 500,
        max_concurrency: int = 8,
        requests_per_second: float = 8.0,
        timeout_seconds: float = 10.0,
        retry_limit: int = 2,
        max_bytes: int = 512 * 1024,
        disallowed_prefixes: Optional[Sequence[str]] = None,
        max_requests_per_second: Optional[float] = None,
    ):
        self.max_urls = max(1, int(max_urls))
        # Adaptive: starts at requests_per_second, speeds up to max_requests_per_second while the
        # site answers fast, halves on 429/503/timeouts.
        self.max_requests_per_second = float(max_requests_per_second or requests_per_second)
        self.rate_stats: Dict[str, Any] = {}
        self.max_concurrency = max(1, int(max_concurrency))
        self.requests_per_second = max(0.5, float(requests_per_second))
        self.timeout_seconds = float(timeout_seconds)
        self.retry_limit = max(0, int(retry_limit))
        self.max_bytes = max_bytes
        self.disallowed_prefixes = [p.strip() for p in (disallowed_prefixes or ()) if p and p.strip()]

    def _is_robots_disallowed(self, url: str) -> bool:
        path = urlparse(url).path or "/"
        return any(path.startswith(pref) for pref in self.disallowed_prefixes)

    async def scan(
        self,
        domain: str,
        candidate_urls: Sequence[str],
        *,
        fetcher: Optional[Callable[[str], Any]] = None,
        targets_with_reasons: Optional[Sequence[Tuple[str, str]]] = None,
        template_url_counts: Optional[Dict[str, int]] = None,
    ) -> CatalogHygieneSummary:
        """Scan URLs within strict bounds and return a compact summary.

        By default only product & collection URLs from `candidate_urls` are scanned. When
        `targets_with_reasons` is given, exactly those URLs are scanned (any page type) and
        each check records why it was picked (pagination, facet_sample, template_sample, ...).
        `template_url_counts` (template -> URLs in the inventory) turns per-template defect
        rates into labelled estimates for the whole template.
        """
        reasons: Dict[str, str] = {}
        if targets_with_reasons is not None:
            for u, why in targets_with_reasons:
                if u and u not in reasons:
                    reasons[u] = why
            commerce_targets = list(reasons)
        else:
            deduped = list(dict.fromkeys(u for u in candidate_urls if u))
            commerce_targets = [
                u for u in deduped
                if classify_page_type(urlparse(u).path) in ("product", "collection")
            ]
        targets = commerce_targets[: self.max_urls]

        skipped_robots = 0
        skipped_ssrf = 0
        admitted: List[str] = []
        for u in targets:
            if self._is_robots_disallowed(u):
                skipped_robots += 1
                continue
            if fetcher is None:
                ok, _ = is_safe_url(u)
                if not ok:
                    skipped_ssrf += 1
                    continue
            admitted.append(u)

        from app.crawl.rate_limit import AdaptiveRateLimiter

        sem = asyncio.Semaphore(self.max_concurrency)
        limiter = AdaptiveRateLimiter(
            start_rps=self.requests_per_second,
            max_rps=max(self.requests_per_second, self.max_requests_per_second),
        )

        async def _throttle() -> None:
            await limiter.wait()

        async def _check_one(url: str, client: Optional[httpx.AsyncClient]) -> CatalogUrlCheck:
            async with sem:
                for attempt in range(self.retry_limit + 1):
                    try:
                        if fetcher is not None:
                            res = fetcher(url)
                            if asyncio.iscoroutine(res):
                                res = await res
                            status_code, html, redirected = res
                            return _inspect_lightweight_html(url, int(status_code), bool(redirected), str(html or ""))
                        await _throttle()
                        assert client is not None
                        t0 = time.monotonic()
                        try:
                            status_code, body, redirected = await self._fetch_bounded(client, url)
                        except httpx.TimeoutException:
                            limiter.report(None)
                            raise
                        limiter.report(status_code, time.monotonic() - t0)
                        if status_code in (429, 503) and attempt < self.retry_limit:
                            await asyncio.sleep(0.5 * (2 ** attempt))
                            continue
                        return _inspect_lightweight_html(url, status_code, redirected, body)
                    except Exception as exc:
                        if attempt >= self.retry_limit:
                            return CatalogUrlCheck(url=url, page_type=classify_page_type(urlparse(url).path), error=type(exc).__name__)
                        await asyncio.sleep(0.25 * (2 ** attempt))
            return CatalogUrlCheck(url=url, page_type=classify_page_type(urlparse(url).path), error="ExhaustedRetries")

        checks: List[CatalogUrlCheck] = []
        if admitted:
            if fetcher is not None:
                checks = list(await asyncio.gather(*[_check_one(u, None) for u in admitted]))
            else:
                async with httpx.AsyncClient(headers={"User-Agent": "DristikCatalogHygieneBot/1.0"}) as client:
                    checks = list(await asyncio.gather(*[_check_one(u, client) for u in admitted]))

        self.rate_stats = limiter.stats()
        if reasons:
            from app.crawl.commerce_scale import url_template_key

            for c in checks:
                c.light_reason = reasons.get(c.url, "")
                c.template = url_template_key(c.url)
        return self._aggregate(
            domain=domain,
            discovered=len(commerce_targets),
            targeted=len(targets),
            skipped_robots=skipped_robots,
            skipped_ssrf=skipped_ssrf,
            checks=checks,
            template_url_counts=template_url_counts,
        )

    async def _fetch_bounded(self, client: httpx.AsyncClient, url: str) -> Tuple[int, str, bool]:
        """GET with manual redirects (each hop SSRF-checked, max 5) and a byte cap on the body."""
        from urllib.parse import urljoin

        current = url
        redirected = False
        for _hop in range(6):
            async with client.stream("GET", current, follow_redirects=False, timeout=self.timeout_seconds) as resp:
                if resp.status_code in (301, 302, 303, 307, 308) and resp.headers.get("location"):
                    nxt = urljoin(current, resp.headers["location"])
                    ok, _ = await asyncio.to_thread(is_safe_url, nxt)
                    if not ok:
                        raise ValueError("SSRF blocked redirect")
                    current = nxt
                    redirected = True
                    continue
                body = bytearray()
                async for chunk in resp.aiter_bytes():
                    body.extend(chunk)
                    if len(body) >= self.max_bytes:
                        break
                return resp.status_code, bytes(body[: self.max_bytes]).decode("utf-8", errors="replace"), redirected
        raise ValueError("TooManyRedirects")

    @staticmethod
    def _aggregate(
        *,
        domain: str,
        discovered: int,
        targeted: int,
        skipped_robots: int,
        skipped_ssrf: int,
        checks: List[CatalogUrlCheck],
        template_url_counts: Optional[Dict[str, int]] = None,
    ) -> CatalogHygieneSummary:
        status_dist: Dict[str, int] = {}
        title_counts: Dict[str, int] = {}
        defects: Dict[str, List[str]] = {}

        def _cap(key: str, url: str) -> None:
            arr = defects.setdefault(key, [])
            if len(arr) < 20 and url not in arr:
                arr.append(url)

        scanned = 0
        failed = 0
        redirects = 0
        missing_title = 0
        missing_h1 = 0
        missing_canon = 0
        non_self_canon = 0
        col_pdp_canon_defect = 0
        pdp_scanned = 0
        missing_prod_schema = 0
        missing_offer = 0
        oos = 0
        soft_404 = 0

        for c in checks:
            if c.error:
                failed += 1
                _cap("failed", c.url)
                continue
            scanned += 1
            sc_key = str(c.status_code)
            status_dist[sc_key] = status_dist.get(sc_key, 0) + 1
            if c.redirected:
                redirects += 1
            if not c.title:
                missing_title += 1
                _cap("missing_title", c.url)
            else:
                title_counts[c.title.lower()] = title_counts.get(c.title.lower(), 0) + 1
            if c.h1_count == 0:
                missing_h1 += 1
                _cap("missing_h1", c.url)
            if not c.canonical:
                missing_canon += 1
                _cap("missing_canonical", c.url)
            elif not c.canonical_is_self:
                non_self_canon += 1
            if "/collections/" in c.url.lower() and "/products/" in c.url.lower():
                if not c.canonical or "/collections/" in c.canonical.lower():
                    col_pdp_canon_defect += 1
                    _cap("collection_scoped_pdp_canonical", c.url)
            if c.page_type == "product":
                pdp_scanned += 1
                if not c.has_product_schema:
                    missing_prod_schema += 1
                    _cap("missing_product_schema", c.url)
                elif not (c.has_offer_price and c.has_offer_availability):
                    missing_offer += 1
                    _cap("missing_offer_fields", c.url)
            if c.is_out_of_stock:
                oos += 1
            if c.is_soft_404:
                soft_404 += 1
                _cap("soft_404", c.url)

        # Extended light-check signals (Enterprise e-commerce mode)
        noindex = thin = missing_desc = 0
        missing_gtin = missing_brand = missing_ship = missing_ret = 0
        indexable_search = 0
        pag_checked = pag_canon_p1 = 0
        pag_titles: Dict[str, int] = {}
        by_reason: Dict[str, int] = {}
        fingerprints: Dict[str, List[str]] = {}
        tmpl: Dict[str, Dict[str, int]] = {}
        for c in checks:
            if c.error:
                continue
            ok_page = 200 <= c.status_code < 300 and not c.is_soft_404
            by_reason[c.light_reason or "catalog"] = by_reason.get(c.light_reason or "catalog", 0) + 1
            if c.is_noindex:
                noindex += 1
            if ok_page and not c.is_noindex and c.light_reason not in ("pagination", "search_noindex") and c.word_count < 250:
                thin += 1
                _cap("thin_content", c.url)
            if ok_page and not c.meta_description:
                missing_desc += 1
                _cap("missing_meta_description", c.url)
            if ok_page and c.description_fingerprint and c.light_reason not in ("pagination", "facet_sample", "variant_sample", "search_noindex"):
                fingerprints.setdefault(c.description_fingerprint, []).append(c.url)
            if c.page_type == "product" and c.has_product_schema:
                if not c.has_gtin_or_mpn:
                    missing_gtin += 1
                    _cap("missing_gtin_or_mpn", c.url)
                if not c.has_brand:
                    missing_brand += 1
                if not c.has_shipping_details:
                    missing_ship += 1
                if not c.has_return_policy:
                    missing_ret += 1
            if c.light_reason == "search_noindex" and ok_page and not c.is_noindex:
                indexable_search += 1
                _cap("indexable_internal_search", c.url)
            if c.light_reason == "pagination":
                pag_checked += 1
                from app.crawl.commerce_scale import pagination_root

                root = pagination_root(c.url).rstrip("/").lower()
                if c.canonical and c.canonical.split("#")[0].rstrip("/").lower() == root:
                    pag_canon_p1 += 1
                    _cap("pagination_canonical_to_page_one", c.url)
                if c.title:
                    pag_titles[c.title.lower()] = pag_titles.get(c.title.lower(), 0) + 1
            if c.template and c.light_reason == "template_sample":
                row = tmpl.setdefault(c.template, {"checked": 0, "missing_product_schema": 0, "missing_gtin_or_mpn": 0,
                                                   "noindex": 0, "non_self_canonical": 0, "thin_content": 0, "not_200": 0})
                row["checked"] += 1
                if not (200 <= c.status_code < 300):
                    row["not_200"] += 1
                if c.page_type == "product" and not c.has_product_schema:
                    row["missing_product_schema"] += 1
                if c.page_type == "product" and c.has_product_schema and not c.has_gtin_or_mpn:
                    row["missing_gtin_or_mpn"] += 1
                if c.is_noindex:
                    row["noindex"] += 1
                if c.canonical and not c.canonical_is_self:
                    row["non_self_canonical"] += 1
                if ok_page and c.word_count < 250:
                    row["thin_content"] += 1
        dup_groups = [urls for urls in fingerprints.values() if len(urls) > 1]
        for grp in dup_groups[:5]:
            for u in grp[:4]:
                _cap("duplicate_description", u)
        template_rates: List[Dict[str, Any]] = []
        counts = template_url_counts or {}
        for key, row in sorted(tmpl.items(), key=lambda kv: -kv[1]["checked"]):
            checked = row["checked"]
            population = int(counts.get(key, 0))
            rates = {}
            for metric, val in row.items():
                if metric == "checked" or val == 0:
                    continue
                pct = round(val / checked * 100.0, 1)
                est = round(pct / 100.0 * population) if population > checked else None
                rates[metric] = {
                    "observed": val,
                    "observed_pct": pct,
                    "estimated_in_template": est,
                    "label": "EXTRAPOLATED" if est is not None else "SAMPLED",
                }
            template_rates.append({"template": key, "checked": checked, "template_urls": population, "defects": rates})
        pag_dup_titles = sum(cnt - 1 for cnt in pag_titles.values() if cnt > 1)

        dup_titles = sum(cnt - 1 for cnt in title_counts.values() if cnt > 1)
        denom = max(1, targeted - skipped_robots - skipped_ssrf)
        completion_pct = round((scanned / denom) * 100.0, 1) if targeted > 0 else 0.0

        return CatalogHygieneSummary(
            domain=domain,
            sitemap_urls_discovered=discovered,
            urls_targeted=targeted,
            urls_scanned=scanned,
            urls_skipped_robots=skipped_robots,
            urls_skipped_ssrf=skipped_ssrf,
            urls_failed=failed,
            scan_completion_pct=completion_pct,
            status_code_distribution=status_dist,
            redirect_count=redirects,
            missing_title_count=missing_title,
            duplicate_title_count=dup_titles,
            missing_h1_count=missing_h1,
            missing_canonical_count=missing_canon,
            non_self_canonical_count=non_self_canon,
            collection_scoped_pdp_canonical_defect_count=col_pdp_canon_defect,
            product_pages_scanned=pdp_scanned,
            missing_product_schema_count=missing_prod_schema,
            missing_offer_fields_count=missing_offer,
            out_of_stock_count=oos,
            soft_404_count=soft_404,
            noindex_count=noindex,
            thin_content_count=thin,
            missing_meta_description_count=missing_desc,
            duplicate_description_count=sum(len(g) for g in dup_groups),
            duplicate_description_groups=len(dup_groups),
            missing_gtin_or_mpn_count=missing_gtin,
            missing_brand_count=missing_brand,
            missing_shipping_details_count=missing_ship,
            missing_return_policy_count=missing_ret,
            indexable_search_pages=indexable_search,
            pagination_pages_checked=pag_checked,
            pagination_canonical_to_page_one=pag_canon_p1,
            pagination_duplicate_title=pag_dup_titles,
            checks_by_reason=by_reason,
            template_defect_rates=template_rates[:30],
            sample_defective_urls=defects,
        )
