"""Layer 2 — Bounded Lightweight Catalog-Wide Technical Hygiene Scanner.

Fast HTTP-only (no Playwright, no LLM) catalog scanner for `DEEP` / `ENTERPRISE` /
`FULL_SITE` commerce audits. Evaluates sitemap product and collection URLs within
strict concurrency, rate-limit, retry/backoff, robots.txt, and SSRF bounds, and
produces a compact `CatalogHygieneSummary` without bloating `PageEvidence`.
"""
from __future__ import annotations

import asyncio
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
    sample_defective_urls: Dict[str, List[str]] = Field(default_factory=dict)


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

    return CatalogUrlCheck(
        url=url,
        page_type=pt,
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
    ):
        self.max_urls = max(1, int(max_urls))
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
    ) -> CatalogHygieneSummary:
        """Scan product & collection URLs within strict bounds and return compact summary."""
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

        sem = asyncio.Semaphore(self.max_concurrency)
        min_interval = 1.0 / self.requests_per_second
        last_req = [0.0]
        rate_lock = asyncio.Lock()

        async def _throttle() -> None:
            async with rate_lock:
                now = time.monotonic()
                wait = min_interval - (now - last_req[0])
                if wait > 0:
                    await asyncio.sleep(wait)
                last_req[0] = time.monotonic()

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
                        resp = await client.get(url, follow_redirects=True, timeout=self.timeout_seconds)
                        if resp.status_code in (429, 503) and attempt < self.retry_limit:
                            await asyncio.sleep(0.5 * (2 ** attempt))
                            continue
                        body = resp.content[: self.max_bytes].decode("utf-8", errors="replace")
                        return _inspect_lightweight_html(url, resp.status_code, bool(resp.history), body)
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

        return self._aggregate(
            domain=domain,
            discovered=len(commerce_targets),
            targeted=len(targets),
            skipped_robots=skipped_robots,
            skipped_ssrf=skipped_ssrf,
            checks=checks,
        )

    @staticmethod
    def _aggregate(
        *,
        domain: str,
        discovered: int,
        targeted: int,
        skipped_robots: int,
        skipped_ssrf: int,
        checks: List[CatalogUrlCheck],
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
            sample_defective_urls=defects,
        )
