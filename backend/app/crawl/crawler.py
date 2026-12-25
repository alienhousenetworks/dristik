"""
Dristik AI Async Multi-Page Web Ingestion & Crawler Engine
Performs recursive multi-page crawling, sitemap discovery, robots.txt parsing,
Firecrawl dynamic fallback for SPAs/WAFs, and deterministic multi-page SEO & AI-search evidence extraction.
"""
import time
import json
import math
import statistics
import re
import asyncio
import logging
from datetime import datetime, timezone
import xml.etree.ElementTree as ET
from urllib.parse import urlparse, urljoin
from typing import List, Dict, Any, Set, Tuple, Optional, Callable
import httpx
try:
    from bs4 import BeautifulSoup
except ImportError:
    BeautifulSoup = None

logger = logging.getLogger("dristik.crawler")

from app.core.config import settings
from app.domain.models import PageEvidence, CrawlManifest, TtfbStats
from app.core.security.ssrf import is_safe_url
from app.domain.evidence.store import EvidenceStore
from app.seo.audit.discovery.coverage import calculate_crawl_coverage

# Deterministic Analyzers
from app.crawl.analyzers.html import analyze_html_content, distill_semantic_content
from app.crawl.analyzers.metadata import analyze_meta_tags
from app.crawl.robots import declared_sitemaps
from app.crawl.url_frontier import (
    EcommerceAllocationPolicy,
    ProductSampleStratifier,
    classify_page_type,
    normalize_url,
    order_for_roles,
    page_priority,
    url_role,
)
from app.domain.ecommerce_platform import detect_commerce_platform, detect_site_composition
from app.crawl.analyzers.dom import analyze_dom_structure
from app.crawl.analyzers.schema import analyze_schema_markup
from app.crawl.analyzers.links import analyze_link_graph
from app.crawl.analyzers.performance import analyze_performance_metrics
from app.crawl.analyzers.security import analyze_security_headers
from app.crawl.analyzers.dynamic_content import extract_embedded_cms_content, needs_js_render
from app.crawl.analyzers.visible import extract_visible_page
from app.crawl.browser import BrowserRenderService
from app.crawl.response_limits import (
    ResponseTooLargeError,
    compact_html,
    read_response_limited,
    read_response_prefix,
)
from app.crawl.orchestration import CrawlProfile, CrawlBudgetConfig, CrawlScheduler, coerce_crawl_profile
from app.crawl.url_discovery import UrlDiscoveryEngine, UrlNormalizer
from app.crawl.analyzers.duplicate_canonical import DuplicateCanonicalAuditor
from app.crawl.coverage_reporter import CrawlCoverageReporter
from app.crawl.url_frontier import UrlFrontier
from app.crawl.template_discovery import build_page_template_intelligence, expansion_cap


def compute_ttfb_stats(pages: List[Any]) -> TtfbStats:
    """
    Computes TTFB statistical distribution across crawled pages and isolates single-page/anomalous outliers.
    """
    measurements: Dict[str, float] = {}
    vals: List[float] = []
    for idx, p in enumerate(pages or []):
        if isinstance(p, (int, float)):
            u = f"https://example.com/page-{idx + 1}"
            v = round(float(p), 1)
        elif isinstance(p, dict):
            u = str(p.get("url") or f"https://example.com/page-{idx + 1}")
            v = round(float(p.get("ttfb_ms") or 0.0), 1)
        else:
            u = str(getattr(p, "url", None) or f"https://example.com/page-{idx + 1}")
            v = round(float(getattr(p, "ttfb_ms", 0.0) or 0.0), 1)
        if v <= 0.0:
            continue
        measurements[u] = v
        vals.append(v)

    if not vals:
        return TtfbStats()

    vals_sorted = sorted(vals)
    mean_ms = round(sum(vals) / len(vals), 1)
    median_ms = round(float(statistics.median(vals_sorted)), 1)
    min_ms = round(vals_sorted[0], 1)
    max_ms = round(vals_sorted[-1], 1)
    p90_idx = min(len(vals_sorted) - 1, max(0, int(math.ceil(0.90 * len(vals_sorted))) - 1))
    p90_ms = round(vals_sorted[p90_idx], 1)

    outlier_urls: List[str] = []
    outlier_explanation: Optional[str] = None

    if len(vals) >= 2 and median_ms < 1000.0:
        threshold = max(2000.0, median_ms * 3.0)
        outlier_urls = [u for u, v in measurements.items() if v > threshold]
        if outlier_urls:
            non_outlier_vals = [v for u, v in measurements.items() if u not in outlier_urls]
            if len(outlier_urls) == 1 and non_outlier_vals:
                out_url = outlier_urls[0]
                out_val = measurements[out_url]
                sec = round(out_val / 1000.0, 1)
                rem_min = round(min(non_outlier_vals), 1)
                rem_max = round(max(non_outlier_vals), 1)
                outlier_explanation = (
                    f"One sampled page ({out_url}) recorded an exceptionally high TTFB of "
                    f"{out_val:g} ms (~{sec:g}s), whereas the remaining {len(non_outlier_vals)} sampled URLs "
                    f"recorded {rem_min:g}–{rem_max:g} ms (median {median_ms:g} ms). "
                    f"The mean ({mean_ms:g} ms) is heavily skewed by this isolated outlier."
                )
            elif non_outlier_vals:
                rem_min = round(min(non_outlier_vals), 1)
                rem_max = round(max(non_outlier_vals), 1)
                outlier_explanation = (
                    f"{len(outlier_urls)} sampled pages ({', '.join(outlier_urls)}) recorded exceptionally high TTFB "
                    f"up to {max_ms:g} ms, whereas the remaining {len(non_outlier_vals)} sampled URLs "
                    f"recorded {rem_min:g}–{rem_max:g} ms (median {median_ms:g} ms). "
                    f"The mean ({mean_ms:g} ms) is skewed by these outliers."
                )
            for p in (pages or []):
                if hasattr(p, "url") and hasattr(p, "ttfb_outlier_reason") and getattr(p, "url", None) in outlier_urls:
                    if not getattr(p, "ttfb_outlier_reason", None):
                        p.ttfb_outlier_reason = outlier_explanation

    return TtfbStats(
        mean_ms=mean_ms,
        median_ms=median_ms,
        max_ms=max_ms,
        min_ms=min_ms,
        p90_ms=p90_ms,
        outlier_urls=outlier_urls,
        outlier_explanation=outlier_explanation,
        page_measurements=measurements,
    )

_FILE_EXTENSIONS = (
    ".xml", ".xml.gz", ".rss", ".atom", ".json", ".txt", ".csv", ".pdf", ".zip", ".gz", ".jpg", ".jpeg", ".png", ".gif",
    ".webp", ".avif", ".svg", ".ico", ".css", ".js", ".mjs", ".map", ".woff", ".woff2", ".ttf", ".mp3", ".mp4", ".webm",
    ".mov", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".dmg", ".exe", ".apk",
)


def is_file_url(url: str) -> bool:
    """An address that serves a file (sitemap, feed, image, document), which page checks must not judge."""
    return (urlparse(url).path or "").lower().endswith(_FILE_EXTENSIONS)


def is_xml_document(body: str, headers: Optional[Dict[str, str]]) -> bool:
    content_type = next((str(v).lower() for k, v in (headers or {}).items() if str(k).lower() == "content-type"), "")
    if "html" in content_type:  # includes application/xhtml+xml
        return False
    start = body.lstrip("\ufeff \t\r\n")[:2000].lower()
    if "<html" in start:
        return False
    return "xml" in content_type or start.startswith(("<?xml", "<urlset", "<sitemapindex", "<rss", "<feed"))


class CrawlerService:
    def __init__(self):
        self.headers = {
            "User-Agent": settings.USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
            "Sec-Ch-Ua": '"Chromium";v="124", "Google Chrome";v="124", "Not-A.Brand";v="99"',
            "Sec-Ch-Ua-Mobile": "?0",
            "Sec-Ch-Ua-Platform": '"macOS"',
            "Sec-Fetch-Dest": "document",
            "Sec-Fetch-Mode": "navigate",
            "Sec-Fetch-Site": "none",
            "Sec-Fetch-User": "?1",
            "Upgrade-Insecure-Requests": "1"
        }

    def _classify_page_type(self, path: str) -> str:
        return classify_page_type(path)

    def _url_role(self, url: str) -> str:
        """Role slot used to keep a short crawl representative."""
        return url_role(url)

    def _order_for_roles(self, urls: List[str], crawled_pages: List[Any]) -> List[str]:
        """
        Fill unfilled roles before spending the remaining budget on the priority queue.
        Homepage, primary commercial, high-intent, a second commercial URL, then proof.
        """
        return order_for_roles(urls, crawled_pages)

    def _get_page_priority(self, url: str) -> int:
        return page_priority(url)

    def _normalize_url(self, raw_url: str, base_domain: str, base_origin: str) -> Optional[str]:
        return normalize_url(raw_url, base_domain, base_origin)

    async def _probe_status(self, url: str, client: httpx.AsyncClient) -> str:
        """PRESENT (2xx) | MISSING (404/410) | NOT_MEASURED (anything else, incl. network errors).

        Absence is only ever reported from an explicit 404/410, never from a failed fetch.
        """
        try:
            status_code, _headers, _body = await self._safe_get_limited(client, url, 5.0, 64_000)
            if status_code is not None and 200 <= status_code < 300:
                return "PRESENT"
            if status_code in (404, 410):
                return "MISSING"
        except Exception as exc:
            logger.info("Status probe failed for %s: %s", url, type(exc).__name__)
        return "NOT_MEASURED"

    async def _safe_get_limited(
        self,
        client: httpx.AsyncClient,
        url: str,
        timeout: float,
        max_bytes: int,
        max_redirects: int = 3,
    ) -> Tuple[Optional[int], Dict[str, str], bytes]:
        """GET with bounded body and SSRF-checked redirect hops (client has follow_redirects=False)."""
        current = url
        for _ in range(max_redirects + 1):
            if settings.SSRF_PROTECTION_ENABLED:
                safe, reason = await asyncio.to_thread(is_safe_url, current)
                if not safe:
                    logger.warning("Blocked unsafe URL %s: %s", current, reason)
                    return None, {}, b""
            async with client.stream("GET", current, headers=self.headers, timeout=timeout) as resp:
                if resp.status_code in (301, 302, 303, 307, 308):
                    loc = resp.headers.get("location")
                    if not loc:
                        return resp.status_code, dict(resp.headers), b""
                    current = urljoin(current, loc.strip())
                    continue
                body = await read_response_limited(resp, max_bytes)
                return resp.status_code, dict(resp.headers), body
        return None, {}, b""

    async def _probe_text(self, url: str, client: httpx.AsyncClient, max_bytes: int = 200_000) -> Tuple[str, Optional[str]]:
        """Like ``_probe_status`` but keeps the body, so validity and accuracy can be checked."""
        try:
            status_code, _headers, body = await self._safe_get_limited(client, url, 5.0, max_bytes)
            if status_code is not None and 200 <= status_code < 300:
                return "PRESENT", body.decode("utf-8", errors="replace")
            if status_code in (404, 410):
                return "MISSING", None
        except Exception as exc:
            logger.info("Text probe failed for %s: %s", url, type(exc).__name__)
        return "NOT_MEASURED", None

    async def _fetch_robots_txt(self, base_origin: str, client: httpx.AsyncClient) -> Tuple[bool, Optional[str], List[str]]:
        robots_url = f"{base_origin}/robots.txt"
        sitemap_urls: List[str] = []
        try:
            max_bytes = int(getattr(settings, "CRAWL_MAX_SITEMAP_BYTES", 2 * 1024 * 1024) or 2 * 1024 * 1024)
            status_code, _headers, body = await self._safe_get_limited(client, robots_url, 5.0, max_bytes)
            if status_code == 200:
                content = body.decode("utf-8", errors="replace")
                sitemap_urls.extend(declared_sitemaps(content))
                # Keep enough of the file to evaluate every group's rules (a 2,000-character
                # cut could drop the very AI-crawler group being evaluated).
                return True, content[:100_000], sitemap_urls
        except Exception as exc:
            logger.info("robots.txt fetch failed for %s: %s", robots_url, type(exc).__name__)
        return False, None, sitemap_urls

    async def _fetch_sitemap_urls(
        self,
        base_origin: str,
        base_domain: str,
        declared_sitemaps: List[str],
        client: httpx.AsyncClient,
        max_sitemap_urls: int = 500
    ) -> Tuple[bool, Optional[str], List[str], bool]:
        """Discover same-site URLs from bounded sitemap responses.

        Sitemap bodies are streamed under a byte budget, nested sitemap fetches
        are bounded, and every sitemap URL is checked before it is requested.
        """
        candidate_sitemaps = list(dict.fromkeys(declared_sitemaps + [
            f"{base_origin}/sitemap.xml",
            f"{base_origin}/sitemap_index.xml",
            f"{base_origin}/wp-sitemap.xml",
        ]))
        discovered_urls: List[str] = []
        known_urls: Set[str] = set()  # inventories reach 100k URLs; searching the list is quadratic
        found_sitemap_url: Optional[str] = None
        visited_xml_sitemaps: Set[str] = set()
        truncated = False
        max_sitemap_bytes = int(
            getattr(settings, "CRAWL_MAX_SITEMAP_BYTES", 2 * 1024 * 1024)
            or 2 * 1024 * 1024
        )

        def at_cap() -> bool:
            nonlocal truncated
            if len(discovered_urls) >= max_sitemap_urls:
                truncated = True
                return True
            return False

        def add_page(raw: str) -> None:
            if at_cap():
                return
            norm = self._normalize_url(raw, base_domain, base_origin)
            if norm and norm not in known_urls:
                known_urls.add(norm)
                discovered_urls.append(norm)

        async def read_sitemap(sitemap_url: str, timeout: float) -> Optional[str]:
            try:
                status_code, headers, body = await self._safe_get_limited(
                    client, sitemap_url, timeout, max_sitemap_bytes
                )
                if status_code != 200:
                    logger.info("Sitemap fetch returned HTTP %s for %s", status_code, sitemap_url)
                    return None
                text = body.decode("utf-8", errors="replace")
                content_type = headers.get("content-type", "").lower()
                looks_like_xml = (
                    "xml" in content_type
                    or text.lstrip().startswith("<?xml")
                    or "<urlset" in text.lower()
                    or "<sitemapindex" in text.lower()
                )
                return text if looks_like_xml else None
            except Exception as exc:
                logger.info("Sitemap fetch failed for %s: %s", sitemap_url, type(exc).__name__)
                return None

        for sitemap_url in candidate_sitemaps:
            if sitemap_url in visited_xml_sitemaps or len(visited_xml_sitemaps) >= 25:
                continue
            visited_xml_sitemaps.add(sitemap_url)
            sitemap_text = await read_sitemap(sitemap_url, 6.0)
            if not sitemap_text:
                continue

            try:
                root = ET.fromstring(sitemap_text)
            except ET.ParseError:
                logger.info("Ignoring malformed XML sitemap: %s", sitemap_url)
                continue

            found_sitemap_url = found_sitemap_url or sitemap_url
            locs = [
                (element.text or "").strip()
                for element in root.iter()
                if element.tag.rsplit("}", 1)[-1].lower() == "loc"
            ]
            is_index = root.tag.rsplit("}", 1)[-1].lower() == "sitemapindex"
            for loc in locs:
                if at_cap():
                    break
                if not loc:
                    continue
                if is_index:
                    nested_url = urljoin(sitemap_url, loc)
                    if nested_url in visited_xml_sitemaps or len(visited_xml_sitemaps) >= 25:
                        continue
                    visited_xml_sitemaps.add(nested_url)
                    nested_text = await read_sitemap(nested_url, 5.0)
                    if not nested_text:
                        continue
                    try:
                        nested_root = ET.fromstring(nested_text)
                    except ET.ParseError:
                        logger.info("Ignoring malformed nested sitemap: %s", nested_url)
                        continue
                    for nested_element in nested_root.iter():
                        if nested_element.tag.rsplit("}", 1)[-1].lower() == "loc":
                            nested_loc = (nested_element.text or "").strip()
                            if nested_loc and not (
                                nested_loc.lower().split("?", 1)[0].endswith(".xml")
                                or "sitemap" in nested_loc.lower()
                            ):
                                add_page(nested_loc)
                            if at_cap():
                                break
                else:
                    if not (loc.lower().split("?", 1)[0].endswith(".xml") or "sitemap" in loc.lower()):
                        add_page(loc)
            if at_cap():
                return True, found_sitemap_url, discovered_urls[:max_sitemap_urls], truncated
            # Continue reading all declared sitemaps from robots.txt; only stop probing
            # default fallback paths once URLs have already been discovered.
            if discovered_urls and sitemap_url not in declared_sitemaps:
                return True, found_sitemap_url, discovered_urls[:max_sitemap_urls], truncated

        return found_sitemap_url is not None, found_sitemap_url, discovered_urls[:max_sitemap_urls], truncated

    async def _js_render_page(
        self,
        url: str,
        client: httpx.AsyncClient,
        start_time: float,
    ) -> Tuple[Optional[str], Optional[str], int, float, Dict[str, str], int, Optional[str]]:
        """
        Enterprise 2-Tier Dynamic Rendering:
        Tier 1 (Free / Local): Headless Chromium via Playwright with asset-blocking for fast zero-cost hydration.
        Tier 2 (Cloud Fallback): Firecrawl API with waitFor if local browser is unavailable or cloud WAF blocks it.
        Returns (html, markdown, status, ttfb_ms, headers, bytes, error)
        markdown is Playwright innerText when the local browser rendered the page —
        that is the closest analogue to what a human actually sees.
        """
        # Browser and remote-render paths must validate the initial target too.
        # The browser additionally validates each redirect/subresource in its route hook.
        if settings.SSRF_PROTECTION_ENABLED:
            try:
                safe, reason = await asyncio.wait_for(
                    asyncio.to_thread(is_safe_url, url),
                    timeout=8.0,
                )
            except asyncio.TimeoutError:
                return None, None, 0, (time.time() - start_time) * 1000, {}, 0, "SSRF validation timed out; render target blocked", None
            if not safe:
                return None, None, 0, (time.time() - start_time) * 1000, {}, 0, f"SSRF blocked render target: {reason}", None

        # Tier 1: Local High-Speed Playwright ($0 API cost, fast asset-blocked execution)
        pw_failure_reason: Optional[str] = None
        if BrowserRenderService.is_available():
            try:
                pw_html, pw_status, pw_ttfb, pw_headers, pw_err, pw_text, pw_perf = await BrowserRenderService.render_page(url)
                if pw_err == "ssrf_blocked_browser_request":
                    return None, None, 0, 0.0, {}, 0, "SSRF blocked unsafe browser redirect or subresource", None
                if pw_html:
                    max_response_bytes = int(getattr(settings, "CRAWL_MAX_RESPONSE_BYTES", 5 * 1024 * 1024) or 5 * 1024 * 1024)
                    if len(pw_html.encode("utf-8")) > max_response_bytes:
                        return None, None, 0, 0.0, {}, 0, "rendered_response_too_large", None
                    headers = pw_headers or {"x-crawler": "playwright-local-js"}
                    w3c_ttfb = float(pw_perf.get("ttfb_ms") or 0.0) if isinstance(pw_perf, dict) else (float(pw_ttfb) if pw_ttfb and pw_ttfb > 0 else 0.0)
                    return (
                        pw_html,
                        pw_text,
                        pw_status if pw_status else 0,
                        w3c_ttfb,
                        headers,
                        len(pw_html.encode("utf-8")),
                        None,
                        pw_perf,
                    )
                if pw_err:
                    pw_failure_reason = f"playwright:{pw_err}"
                    logger.warning("[Crawler] Playwright render returned no HTML for %s: %s", url, pw_err)
            except Exception as pw_exc:
                pw_failure_reason = f"playwright:{type(pw_exc).__name__}:{pw_exc}"
                logger.warning("[Crawler] Playwright render failed for %s: %s", url, pw_exc)

        # Tier 2: Cloud Firecrawl Dynamic Rendering Fallback
        if not settings.FIRECRAWL_API_KEY or not settings.FIRECRAWL_API_KEY.strip():
            return None, None, 0, 0.0, {}, 0, pw_failure_reason or "js_render_unavailable", None

        try:
            async with client.stream(
                "POST",
                "https://api.firecrawl.dev/v1/scrape",
                json={
                    "url": url,
                    "formats": ["html", "markdown"],
                    "waitFor": max(800, int(settings.FIRECRAWL_WAIT_MS)),
                    "timeout": 25000,
                    "onlyMainContent": False,
                },
                headers={
                    "Authorization": f"Bearer {settings.FIRECRAWL_API_KEY.strip()}",
                    "Content-Type": "application/json",
                },
                timeout=30.0,
            ) as fc_resp:
                max_response_bytes = int(getattr(settings, "CRAWL_MAX_RESPONSE_BYTES", 5 * 1024 * 1024) or 5 * 1024 * 1024)
                if fc_resp.status_code == 200:
                    fc_body = await read_response_limited(fc_resp, max_response_bytes)
                    import json
                    data = (json.loads(fc_body.decode("utf-8", errors="replace")).get("data") or {})
                    html_content = data.get("html") or ""
                    markdown = data.get("markdown") or ""
                    if html_content or markdown:
                        payload = html_content or f"<html><body><article>{markdown}</article></body></html>"
                        payload_bytes = len(payload.encode("utf-8"))
                        if payload_bytes > max_response_bytes:
                            return None, None, 0, 0.0, {}, 0, "rendered_response_too_large", None
                        wall_clock_ms = round((time.time() - start_time) * 1000, 1)
                        fc_meta = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
                        raw_fc_status = fc_meta.get("statusCode") or fc_meta.get("status_code")
                        try:
                            fc_status = int(raw_fc_status) if raw_fc_status is not None else 200
                        except (TypeError, ValueError):
                            fc_status = 200
                        if fc_status >= 400:
                            return None, None, fc_status, 0.0, {"x-crawler": "firecrawl-js"}, 0, f"HTTP {fc_status}", None
                        return (
                            payload,
                            markdown,
                            fc_status,
                            0.0,
                            {"x-crawler": "firecrawl-js"},
                            payload_bytes,
                            None,
                            {"wall_clock_render_ms": wall_clock_ms, "ttfb_ms": 0.0},
                        )
                return None, None, fc_resp.status_code, 0.0, {}, 0, f"firecrawl HTTP {fc_resp.status_code}", None
        except Exception as exc:
            return None, None, 0, 0.0, {}, 0, str(exc), None

    async def _fetch_page_with_fallbacks(
        self,
        url: str,
        client: httpx.AsyncClient,
        force_js: bool = False,
    ) -> Tuple[Optional[str], int, float, Dict[str, str], int, Optional[str], Optional[str], List[Dict[str, Any]], str, Optional[Dict[str, Any]]]:
        """
        Direct HTTP first following redirects step-by-step with SSRF validation on each hop.
        If blocked or force_js for CMS/SPA shells, render in a browser via Playwright/Firecrawl.
        Returns:
        (html_content, status_code, ttfb_ms, headers, content_bytes, error_msg, markdown, redirect_chain, final_url, timing_data)
        """
        start_time = time.time()
        direct_err = None
        ttfb_ms = 0.0
        redirect_chain: List[Dict[str, Any]] = []
        final_url = url
        timing_data: Optional[Dict[str, Any]] = None

        if not force_js:
            current_url = url
            visited_in_chain: Set[str] = set()

            for _ in range(10):
                if current_url in visited_in_chain:
                    direct_err = f"Redirect loop detected at '{current_url}'"
                    break
                visited_in_chain.add(current_url)

                if settings.SSRF_PROTECTION_ENABLED:
                    try:
                        is_safe, reason = await asyncio.wait_for(
                            asyncio.to_thread(is_safe_url, current_url),
                            timeout=8.0,
                        )
                    except asyncio.TimeoutError:
                        direct_err = f"SSRF blocked redirect validation timeout: {current_url}"
                        break
                    if not is_safe:
                        direct_err = f"SSRF blocked redirect: {current_url} ({reason})"
                        break

                hop_start = time.time()
                try:
                    async with client.stream("GET", current_url) as stream_resp:
                        ttfb_hop = (time.time() - hop_start) * 1000
                        max_response_bytes = int(getattr(settings, "CRAWL_MAX_RESPONSE_BYTES", 5 * 1024 * 1024) or 5 * 1024 * 1024)
                        html_truncated = False
                        compact_stats: Optional[Dict[str, Any]] = None
                        if bool(getattr(settings, "CRAWL_COMPACT_OVERSIZE_HTML", True)):
                            # Oversized HTML: download up to the hard limit, then strip bloat
                            # (scripts, CSS, SVG, base64 images) and keep every bit of content.
                            hard_max = max(
                                max_response_bytes,
                                int(getattr(settings, "CRAWL_HARD_MAX_RESPONSE_BYTES", 25 * 1024 * 1024) or 25 * 1024 * 1024),
                            )
                            content, html_truncated = await read_response_prefix(stream_resp, hard_max)
                        else:
                            content = await read_response_limited(stream_resp, max_response_bytes)
                        hop_latency = (time.time() - hop_start) * 1000
                        status_code = stream_resp.status_code
                        loc = stream_resp.headers.get("location") or stream_resp.headers.get("Location")
                        resp_headers = dict(stream_resp.headers)
                        resp_text = content.decode(stream_resp.encoding or "utf-8", errors="replace")
                        if len(content) > max_response_bytes:
                            resp_text, compact_stats = await asyncio.to_thread(
                                compact_html, resp_text, target_bytes=max_response_bytes
                            )
                            resp_headers["x-dristik-html-compacted"] = json.dumps(
                                {**compact_stats, "download_truncated": html_truncated}
                            )
                except ResponseTooLargeError as e:
                    # Oversized responses are a hard per-URL limit, not a reason to
                    # fetch the same document through a second renderer/provider.
                    direct_err = str(e)
                    break
                except Exception as e:
                    direct_err = f"{type(e).__name__}: {e}"
                    break

                if 300 <= status_code < 400 and loc:
                    next_url = urljoin(current_url, loc)
                    redirect_chain.append({
                        "status": status_code,
                        "url": current_url,
                        "location": next_url,
                        "latency_ms": round(hop_latency, 2)
                    })
                    current_url = next_url
                else:
                    final_url = current_url
                    ttfb_ms = round(ttfb_hop, 1)
                    timing_data = {
                        "ttfb_ms": ttfb_ms,
                        "origin_http_ttfb_ms": ttfb_ms,
                        "instrumentation_overhead_ms": 0.0,
                        "download_ms": round(max(0.0, hop_latency - ttfb_hop), 1),
                        "total_transferred_bytes": len(content),
                    }
                    if status_code < 400 and resp_text:
                        return (
                            resp_text,
                            status_code,
                            ttfb_ms,
                            resp_headers,
                            len(content),
                            None,
                            None,
                            redirect_chain,
                            final_url,
                            timing_data,
                        )
                    direct_err = f"HTTP {status_code}"
                    break

            if direct_err and (
                "Redirect loop" in direct_err
                or "SSRF blocked" in direct_err
                or "response exceeds configured" in direct_err
            ):
                return None, 0, ttfb_ms, {}, 0, direct_err, None, redirect_chain, final_url, None

        origin_http_ttfb_ms = round(float(ttfb_ms), 1) if ttfb_ms and ttfb_ms > 0 else 0.0
        html, markdown, status, js_ttfb, headers, nbytes, js_err, js_perf = await self._js_render_page(url, client, start_time)
        if html:
            w3c_js_ttfb = 0.0
            if isinstance(js_perf, dict) and (js_perf.get("ttfb_ms") or 0) > 0:
                w3c_js_ttfb = round(float(js_perf["ttfb_ms"]), 1)
            elif (headers or {}).get("x-crawler") == "playwright-local-js" and js_ttfb and js_ttfb > 0:
                w3c_js_ttfb = round(float(js_ttfb), 1)

            effective_ttfb = origin_http_ttfb_ms if origin_http_ttfb_ms > 0 else w3c_js_ttfb
            wall_clock_ms = (
                float(js_perf.get("wall_clock_render_ms"))
                if isinstance(js_perf, dict) and js_perf.get("wall_clock_render_ms") is not None
                else round((time.time() - start_time) * 1000, 1)
            )
            overhead_ms = round(max(0.0, wall_clock_ms - effective_ttfb), 1)
            merged_perf = dict(js_perf) if isinstance(js_perf, dict) else {}
            merged_perf["ttfb_ms"] = effective_ttfb
            merged_perf["origin_http_ttfb_ms"] = origin_http_ttfb_ms if origin_http_ttfb_ms > 0 else None
            merged_perf["instrumentation_overhead_ms"] = overhead_ms
            return (
                html,
                status,
                effective_ttfb,
                headers,
                nbytes,
                None,
                markdown,
                redirect_chain,
                final_url,
                merged_perf,
            )
        return None, 0, ttfb_ms, {}, 0, direct_err or js_err, None, redirect_chain, final_url, None

    async def crawl_and_analyze(self, target_url: str, evidence_store: EvidenceStore) -> PageEvidence:
        """
        Backwards-compatible single-page crawl entry point.
        """
        manifest = await self.crawl_site_and_analyze(target_url, evidence_store, max_pages=1)
        if not manifest.pages:
            raise RuntimeError(f"Failed to crawl website '{target_url}'. The target URL is unreachable or offline.")
        return manifest.pages[0]

    @staticmethod
    def _is_priority_visual_page(
        page_url: str,
        normalized_root: str,
        page_type: str,
        captured_count: int,
        max_visual_pages: int,
    ) -> bool:
        """Prioritize homepage, pricing, product, service, contact, and conversion pages within visual budget."""
        if max_visual_pages <= 0 or captured_count >= max_visual_pages:
            return False
        norm_p = (page_url or "").rstrip("/").lower()
        norm_r = (normalized_root or "").rstrip("/").lower()
        if norm_p == norm_r:
            return True
        priority_types = {"homepage", "pricing", "product", "service", "contact", "landing", "about", "features"}
        if (page_type or "").lower() in priority_types:
            return True
        path = (urlparse(page_url).path or "/").lower()
        priority_tokens = ("/pricing", "/plans", "/product", "/features", "/service", "/solution", "/contact", "/demo", "/about", "/faq")
        if any(tok in path for tok in priority_tokens):
            return True
        # Reserve the last 2 slots for priority pages until half the budget is used; otherwise fill representative templates
        return captured_count < max(1, max_visual_pages - 2)

    async def crawl_site_and_analyze(
        self,
        target_url: str,
        evidence_store: EvidenceStore,
        max_pages: Any = 10,
        progress_callback: Optional[Callable[[str, int], Any]] = None,
        profile: Optional[CrawlProfile] = None,
        js_render_mode: str = "auto",
        crawl_depth: int = 5,
        max_pagination_depth: int = 25,
        excluded_path_regexes: Optional[List[str]] = None,
        requests_per_second: float = 5.0,
        resume: bool = True,
        run_id: Optional[str] = None,
        visual_callback: Optional[Callable[[Dict[str, Any]], Any]] = None,
        site_type: Optional[str] = None,
        audit_tier: Optional[str] = None,
        audit_depth: Optional[str] = "light",
        priority_urls: Optional[List[str]] = None,
    ) -> CrawlManifest:
        """
        Executes recursive multi-page crawl across the website.

        ``priority_urls`` (from the whole-site deep crawl: highest-traffic, changed and defect pages) are
        read before the pattern-ordered candidates, within the page budget.
        Supports page limit options: 10, 25, 50, 200, 500, or named tiers ('quick', 'standard', 'deep', 'enterprise', 'full_site').
        Discovers robots.txt, sitemaps, internal links, pagination, ranks URLs, and extracts multi-page SEO evidence.
        """
        if profile:
            effective_profile = coerce_crawl_profile(profile)
        elif str(max_pages).lower() in ("full", "full_site", "all", "0"):
            effective_profile = CrawlProfile.FULL_SITE
        else:
            effective_profile = CrawlProfile.STANDARD
        # The audit job passes None when the client omits the field. An explicit
        # None overrides the "auto" default and then fails CrawlManifest validation.
        js_render_mode = str(js_render_mode or "auto").strip().lower()
        if js_render_mode not in ("auto", "always", "off"):
            js_render_mode = "auto"
        if max_pagination_depth is None:
            max_pagination_depth = 25
        if crawl_depth is None:
            crawl_depth = 5
        if effective_profile == CrawlProfile.FULL_SITE:
            if isinstance(max_pages, int) and max_pages > 0:
                target_max_pages = max_pages
            else:
                target_max_pages = settings.get_max_crawl_pages("full_site")
        else:
            target_max_pages = settings.get_max_crawl_pages(max_pages)

        # Deep/light crawl rules for every tier: page-credit weighting, per-page caps and
        # e-commerce routing. Light checks / PDF audits / template sampling run only on Deep audits.
        from app.domain.commercial.enterprise_packs import (
            COMMERCE_PAGE_CAPS,
            PAGE_CAP_POLICY,
            resolve_crawl_allowances,
        )
        from app.crawl.commerce_scale import cap_commerce_dom, deep_crawl_exclusion_reason
        from app.crawl.pdf_audit import is_pdf_url

        pack_mode = bool(getattr(settings, "CRAWL_SCALE_RULES_ENABLED", True))
        pack_allowances: Optional[Dict[str, Any]] = (
            resolve_crawl_allowances(audit_tier, target_max_pages, audit_depth) if pack_mode else None
        )
        page_policy = PAGE_CAP_POLICY
        credit_weighting = pack_mode and bool(getattr(settings, "PAGE_CREDIT_WEIGHTING", True))
        page_credits_used = 0
        # Keep enough raw text for a 3-credit page (24,000 words); trimmed to the word cap per page.
        body_char_cap = max(100_000, page_policy.max_words_analyzed * 12) if pack_mode else 100_000
        extra_credit_pages: List[Dict[str, Any]] = []
        timed_out_pages: List[str] = []
        inventory_urls: List[str] = []

        raw_url = target_url.strip()
        if not raw_url.startswith(("http://", "https://")):
            raw_url = f"https://{raw_url}"
            
        parsed_target = urlparse(raw_url)
        base_domain = parsed_target.netloc
        base_origin = f"{parsed_target.scheme}://{parsed_target.netloc}"
        normalized_root = self._normalize_url(raw_url, base_domain, base_origin) or raw_url

        effective_run_id = run_id or getattr(evidence_store, "run_id", None) or f"run_{int(time.time())}"
        budget_cfg = CrawlBudgetConfig.from_profile(
            effective_profile,
            max_pages=target_max_pages,
            requests_per_second=requests_per_second,
            excluded_path_regexes=excluded_path_regexes or [],
        )
        scheduler = CrawlScheduler(run_id=effective_run_id, config=budget_cfg)
        frontier = UrlFrontier(base_domain=base_domain, base_origin=base_origin)
        if resume:
            scheduler.restore_from_checkpoint()

        # 1. SSRF Verification. Bound DNS validation so a slow resolver cannot
        # stall the entire audit worker indefinitely; timeout fails closed.
        if settings.SSRF_PROTECTION_ENABLED:
            try:
                is_safe, reason = await asyncio.wait_for(
                    asyncio.to_thread(is_safe_url, normalized_root),
                    timeout=8.0,
                )
            except asyncio.TimeoutError as exc:
                raise ValueError("Security Alert: SSRF validation timed out; crawl blocked.") from exc
            if not is_safe:
                raise ValueError(f"Security Alert: {reason}")

        crawled_pages: List[PageEvidence] = []
        crawled_page_urls: Set[str] = set()
        discovered_urls_pool: Set[str] = {normalized_root}
        discovered_via_sitemap_list: List[str] = []

        from app.crawl.visual_snapshots import VisualSnapshotStore, page_url_hash
        visual_capture_enabled = bool(getattr(settings, "VISUAL_CAPTURE_ENABLED", True)) and BrowserRenderService.is_available()
        max_visual_pages = int(getattr(settings, "VISUAL_CAPTURE_MAX_PAGES", 10) or 0) if visual_capture_enabled else 0
        if visual_capture_enabled and pack_allowances and pack_allowances.get("screenshot_pages") is not None:
            # Screenshot pages come from the tier/depth (2 screenshots per page: viewport + full page).
            max_visual_pages = min(100, int(pack_allowances["screenshot_pages"]))
        visual_store = VisualSnapshotStore(effective_run_id) if max_visual_pages > 0 else None
        visual_captured_count = 0
        visual_budget_lock = asyncio.Lock()
        discovered_via_links_list: List[str] = []
        discovered_via_pagination_list: List[str] = []
        visited_urls: Set[str] = set()
        broken_links: List[Dict[str, str]] = []
        last_fetch_error: Optional[str] = None

        timeout = httpx.Timeout(settings.CRAWL_TIMEOUT_SECONDS, connect=8.0)
        limits = httpx.Limits(max_keepalive_connections=5, max_connections=10)

        async with httpx.AsyncClient(headers=self.headers, timeout=timeout, limits=limits, follow_redirects=False, verify=True) as client:
            
            # Step A: Discover robots.txt & Sitemap
            if progress_callback:
                progress_callback(f"Connecting to {base_origin}...", 15)
                
            robots_found, robots_content, declared_sitemaps = await self._fetch_robots_txt(base_origin, client)
            # Both probes run concurrently so the tri-state check adds one round trip at most.
            _probes = [
                self._probe_text(f"{base_origin}/llms.txt", client),
                self._probe_text(f"{base_origin}/llms-full.txt", client, max_bytes=1_000_000),
            ]
            if not robots_found:
                _probes.append(self._probe_status(f"{base_origin}/robots.txt", client))
            _probe_res = await asyncio.gather(*_probes)
            llms_status, llms_content = _probe_res[0]
            llms_full_status, llms_full_content = _probe_res[1]
            robots_status = "PRESENT" if robots_found else _probe_res[2]
            discovery_cap = max(int(getattr(settings, "CRAWL_PAGE_CAP", 5000) or 5000), target_max_pages)
            deep_pool_cap = discovery_cap
            if pack_allowances:
                # Inventory reads far more of the sitemap than the deep crawl can use; the deep
                # candidate pool stays bounded so URL ordering stays fast on 100k-URL stores.
                deep_pool_cap = max(discovery_cap, min(target_max_pages * 5, 10000))
                discovery_cap = max(deep_pool_cap, int(pack_allowances.get("inventory_cap") or 0))
            sitemap_found, sitemap_url, sitemap_urls, discovery_truncated = await self._fetch_sitemap_urls(
                base_origin, base_domain, declared_sitemaps, client, max_sitemap_urls=discovery_cap
            )
            # SEO-17: "no sitemap" only on an explicit 404/410 for /sitemap.xml and no declared
            # sitemap in robots.txt; a failed or unparseable fetch is NOT_MEASURED.
            if sitemap_found:
                sitemap_status = "PRESENT"
            elif declared_sitemaps:
                sitemap_status = "NOT_MEASURED"
            else:
                sitemap_status = await self._probe_status(f"{base_origin}/sitemap.xml", client)
                if sitemap_status == "PRESENT":
                    sitemap_status = "NOT_MEASURED"  # served, but not a parseable sitemap
            if pack_allowances:
                inventory_urls = list(sitemap_urls)
                sitemap_urls = sitemap_urls[:deep_pool_cap]

            for u in sitemap_urls:
                norm_s = self._normalize_url(u, base_domain, base_origin)
                if norm_s:
                    discovered_urls_pool.add(norm_s)
                    discovered_via_sitemap_list.append(norm_s)
                    frontier.admit(norm_s, depth=1)

            # Pages chosen from the whole-site deep crawl join the pool even when this short discovery
            # did not reach them, and are read first.
            priority_norm: List[str] = []
            for u in priority_urls or []:
                norm_p = self._normalize_url(u, base_domain, base_origin)
                if norm_p and norm_p not in priority_norm:
                    priority_norm.append(norm_p)
                    discovered_urls_pool.add(norm_p)
                    frontier.admit(norm_p, depth=1)

            if progress_callback:
                progress_callback(
                    f"Discovered {len(discovered_urls_pool)} pages ({'Sitemap detected' if sitemap_found else 'Link graph discovery'}). Ingesting key pages...",
                    22
                )

            # Step B: Priority Queue Crawl Loop
            concurrency_val = settings.FULL_SITE_CONCURRENCY if effective_profile == CrawlProfile.FULL_SITE else settings.CRAWL_CONCURRENCY
            semaphore = asyncio.Semaphore(concurrency_val)

            async def fetch_and_analyze_single_page(page_url: str) -> Optional[PageEvidence]:
                nonlocal last_fetch_error
                await scheduler.throttle()
                async with semaphore:
                    effective_force_js = (js_render_mode == "always")
                    html_content, status_code, ttfb_ms, resp_headers, content_bytes, err, markdown, redirect_chain, final_url, timing_data = await self._fetch_page_with_fallbacks(page_url, client, force_js=effective_force_js)
                    
                    if status_code in (429, 503):
                        scheduler.apply_backoff(status_code)
                    elif 200 <= status_code < 300:
                        scheduler.recover_rate()

                    if html_content and is_xml_document(html_content, resp_headers):
                        # A sitemap or feed served without an .xml address: not a page, so no page checks apply.
                        frontier.record_exclusion(page_url, "NON_HTML_MIME")
                        scheduler.excluded_urls.add(page_url)
                        last_fetch_error = "The address returned an XML file, not a web page"
                        return None

                    if not html_content:
                        last_fetch_error = err or "Connection failed"
                        broken_links.append({"url": page_url, "error": last_fetch_error})
                        scheduler.failed_urls[page_url] = last_fetch_error
                        return None

                    soup = BeautifulSoup(html_content, "lxml")
                    page_path = urlparse(page_url).path
                    page_type = self._classify_page_type(page_path)
                    dom_caps_removed: Dict[str, int] = {}
                    if pack_mode and page_type in ("product", "collection"):
                        dom_caps_removed = cap_commerce_dom(soup, COMMERCE_PAGE_CAPS)
                    compacted_raw = (resp_headers or {}).get("x-dristik-html-compacted")
                    if compacted_raw:
                        # Oversized page: bloat (scripts, CSS, SVG, base64) was removed, content kept.
                        try:
                            cinfo = json.loads(compacted_raw)
                        except Exception:
                            cinfo = {}
                        dom_caps_removed["html_bloat_removed_bytes"] = int(sum((cinfo.get("removed") or {}).values()))
                        if cinfo.get("download_truncated"):
                            # Still over the hard download limit: the end of the page was not received.
                            dom_caps_removed["html_download_truncated"] = 1
                    crawler_hdr = (resp_headers or {}).get("x-crawler", "")
                    if crawler_hdr.startswith("playwright"):
                        render_mode = "playwright_js"
                    elif crawler_hdr.startswith("firecrawl"):
                        render_mode = "firecrawl_js"
                    else:
                        render_mode = "static"

                    snapshot = extract_visible_page(soup)
                    visible_text = snapshot["main_text"] or distill_semantic_content(soup)
                    visible_words = snapshot["word_count"] or len(re.findall(r"\b\w+\b", visible_text))
                    embedded = extract_embedded_cms_content(soup)
                    is_thin_shell = needs_js_render(soup, visible_words) or (
                        visible_words < 80 and (soup.find_all("script") and len(soup.find_all("script")) >= 3)
                    )

                    raw_http_content = html_content
                    rendered_dom_content = None
                    rendering_disparity_data = None
                    render_error_msg: Optional[str] = None
                    origin_http_ttfb_ms: Optional[float] = (
                        round(float(timing_data.get("origin_http_ttfb_ms")), 1)
                        if isinstance(timing_data, dict) and timing_data.get("origin_http_ttfb_ms") is not None
                        else (round(float(ttfb_ms), 1) if ttfb_ms and ttfb_ms > 0 else None)
                    )
                    instrumentation_overhead_ms: float = (
                        round(float(timing_data.get("instrumentation_overhead_ms") or 0.0), 1)
                        if isinstance(timing_data, dict)
                        else 0.0
                    )

                    if (
                        js_render_mode != "off"
                        and settings.JS_RENDER_THIN_PAGES
                        and render_mode == "static"
                        and is_thin_shell
                        # Embedded CMS data gives the text but not the menu: without links the crawl stops at this page.
                        and (embedded.get("word_count", 0) < 80 or len(soup.find_all("a", href=True)) < 3)
                    ):
                        js_fallback_start = time.time()
                        js_html, js_status, js_ttfb, js_headers, js_bytes, js_err, js_md, js_chain, js_final, js_timing = await self._fetch_page_with_fallbacks(
                            page_url, client, force_js=True
                        )
                        if js_html:
                            rendered_dom_content = js_html
                            html_content = js_html
                            status_code = js_status or status_code
                            # Preserve valid (>0) HTTP TTFB; never overwrite with total JS/Firecrawl render time
                            if origin_http_ttfb_ms and origin_http_ttfb_ms > 0:
                                ttfb_ms = origin_http_ttfb_ms
                            elif isinstance(js_timing, dict) and (js_timing.get("ttfb_ms") or 0) > 0:
                                ttfb_ms = round(float(js_timing["ttfb_ms"]), 1)
                            elif (js_headers or {}).get("x-crawler") == "playwright-local-js" and js_ttfb and js_ttfb > 0:
                                ttfb_ms = round(float(js_ttfb), 1)

                            wall_clock_js = (
                                float(js_timing.get("wall_clock_render_ms"))
                                if isinstance(js_timing, dict) and js_timing.get("wall_clock_render_ms") is not None
                                else round((time.time() - js_fallback_start) * 1000, 1)
                            )
                            instrumentation_overhead_ms = round(max(0.0, wall_clock_js - float(ttfb_ms or 0.0)), 1)
                            if isinstance(js_timing, dict):
                                timing_data = dict(js_timing)
                                timing_data["ttfb_ms"] = ttfb_ms
                                timing_data["origin_http_ttfb_ms"] = origin_http_ttfb_ms
                                timing_data["instrumentation_overhead_ms"] = instrumentation_overhead_ms
                            elif isinstance(timing_data, dict):
                                timing_data["ttfb_ms"] = ttfb_ms
                                timing_data["origin_http_ttfb_ms"] = origin_http_ttfb_ms
                                timing_data["instrumentation_overhead_ms"] = instrumentation_overhead_ms
                            # Preserve static origin HTTP headers (HSTS, CSP, X-Frame-Options,
                            # X-Robots-Tag) while merging JS crawler metadata headers on top.
                            merged_headers = {str(k).lower(): str(v) for k, v in (resp_headers or {}).items()}
                            for k, v in (js_headers or {}).items():
                                merged_headers[str(k).lower()] = str(v)
                            resp_headers = merged_headers
                            content_bytes = js_bytes or content_bytes
                            markdown = js_md or markdown
                            soup = BeautifulSoup(html_content, "lxml")
                            render_mode = "playwright_js" if (resp_headers or {}).get("x-crawler") == "playwright-local-js" else "firecrawl_js"
                            if js_chain:
                                redirect_chain = js_chain
                            if js_final:
                                final_url = js_final

                            # Perform deep Raw HTML vs Rendered DOM Disparity Evaluation
                            try:
                                from app.seo.analyzers.rendering_disparity import analyze_rendering_disparity
                                rendering_disparity_data, _ = analyze_rendering_disparity(
                                    raw_html=raw_http_content,
                                    rendered_html=rendered_dom_content,
                                    page_url=page_url,
                                    evidence_store=evidence_store,
                                )
                            except Exception as disp_err:
                                logger.warning("Rendering disparity analysis note: %s", disp_err)
                        elif embedded.get("word_count"):
                            render_mode = "embedded_cms"
                            if js_err:
                                render_error_msg = str(js_err)
                        elif js_err:
                            render_error_msg = str(js_err)
                    elif embedded.get("sources"):
                        render_mode = "embedded_cms"

                    fetch_rec = evidence_store.record_fetch(
                        page_url,
                        html_content,
                        source="crawler",
                        source_type="http",
                        media_type="text/html",
                    )
                    snap_id = getattr(fetch_rec, "snapshot_id", None)
                    snap_path = None
                    if snap_id:
                        try:
                            snap_path = str(evidence_store._ensure_snapshots()._path(snap_id))
                        except Exception:
                            pass

                    # Record dynamic content architectural discovery in evidence store
                    if is_thin_shell:
                        evidence_store.add_evidence(
                            source_type="architecture",
                            analyzer="dynamic_content_analyzer",
                            url=page_url,
                            text="Dynamic client-side hydration detected: content relies on JavaScript/API to populate database copy.",
                            value={
                                "render_mode": render_mode,
                                "is_thin_shell": True,
                                "cms_sources": embedded.get("sources", []),
                                "recovered_words": embedded.get("word_count", 0),
                            }
                        )

                    # Run Deterministic Analyzers
                    html_res = analyze_html_content(
                        soup,
                        page_url,
                        evidence_store,
                        extra_text=markdown or snapshot.get("visible_text") or "",
                        extra_h1=embedded.get("h1"),
                        extra_h2=embedded.get("h2"),
                    )
                    meta_res = analyze_meta_tags(soup, page_url, evidence_store, resp_headers=resp_headers)
                    dom_res = analyze_dom_structure(soup, page_url, evidence_store)
                    schema_res = analyze_schema_markup(soup, page_url, evidence_store)
                    links_res = analyze_link_graph(soup, page_url, normalized_root, evidence_store)
                    perf_res = analyze_performance_metrics(
                        page_url,
                        ttfb_ms,
                        content_bytes,
                        resp_headers,
                        evidence_store,
                        soup=soup,
                        timing_data=timing_data,
                        dom_data=dom_res,
                        raw_html=raw_http_content,
                        rendered_html=rendered_dom_content or html_content,
                    )
                    sec_res = analyze_security_headers(page_url, resp_headers, evidence_store)

                    # Phase 1: Structured Page Sections, Forms, Navigation & Footer Extraction
                    from app.crawl.analyzers.sections import (
                        attach_visual_geometry,
                        extract_footer_info,
                        extract_forms_from_soup,
                        extract_nav_items,
                        extract_page_sections,
                    )
                    page_sections = extract_page_sections(soup, page_url=page_url)
                    page_forms = extract_forms_from_soup(soup, page_url=page_url)
                    page_nav_items = extract_nav_items(soup, page_url=page_url)
                    page_footer_info = extract_footer_info(soup, page_url=page_url)

                    # Visual Website Intelligence: bounded Playwright capture & section cropping
                    visual_manifest: Optional[Dict[str, Any]] = None
                    visual_status: Optional[str] = "skipped" if visual_store else "unavailable"
                    visual_error: Optional[str] = None
                    if visual_store is not None and 200 <= status_code < 300:
                        nonlocal visual_captured_count
                        should_capture = False
                        async with visual_budget_lock:
                            if self._is_priority_visual_page(
                                page_url, normalized_root, page_type, visual_captured_count, max_visual_pages
                            ):
                                visual_captured_count += 1
                                should_capture = True
                        if should_capture:
                            try:
                                vb = None
                                if isinstance(timing_data, dict):
                                    vb = timing_data.pop("_visual_bundle", None)
                                if not isinstance(vb, dict) or not vb.get("full_png"):
                                    _, _, _, _, _, _, vis_perf = await BrowserRenderService.render_page(
                                        page_url, capture_visual=True
                                    )
                                    if isinstance(vis_perf, dict):
                                        vb = vis_perf.pop("_visual_bundle", None)
                                if isinstance(vb, dict):
                                    visual_manifest = attach_visual_geometry(
                                        sections=page_sections,
                                        visual_bundle=vb,
                                        analysis_id=effective_run_id,
                                        page_url=page_url,
                                        visual_store=visual_store,
                                    )
                                    visual_status = visual_manifest.get("capture_status") or "completed"
                                    visual_error = visual_manifest.get("capture_error")
                                    if visual_callback and visual_manifest:
                                        try:
                                            cb_res = visual_callback(visual_manifest)
                                            if asyncio.iscoroutine(cb_res):
                                                await cb_res
                                        except Exception:
                                            logger.debug("Visual callback error for %s", page_url, exc_info=True)
                                else:
                                    visual_status = "failed"
                                    visual_error = "visual_bundle_unavailable"
                            except Exception as vis_exc:
                                logger.warning("[Crawler] Visual capture failed for %s (continuing DOM crawl): %s", page_url, vis_exc)
                                visual_status = "failed"
                                visual_error = str(vis_exc)

                    # Register section-level and footer RAW evidence slices for full AI provenance
                    for sec in page_sections:
                        sec_text = f"{sec.heading_text}\n{sec.body_text}".strip() if sec.heading_text else sec.body_text
                        evidence_store.add_evidence(
                            source_type="page_section",
                            analyzer="section_extractor",
                            url=page_url,
                            selector=sec.selector or sec.dom_tag,
                            text=sec_text[:4000],
                            value={
                                "section_id": sec.section_id,
                                "section_role": sec.section_role,
                                "heading": sec.heading_text,
                                "word_count": sec.word_count,
                                "ctas": sec.ctas,
                            },
                            metadata={
                                "section_id": sec.section_id,
                                "section_role": sec.section_role,
                                "heading_text": sec.heading_text,
                                "section_sha256": sec.content_sha256,
                            },
                        )
                    if page_footer_info and page_footer_info.get("text_excerpt"):
                        evidence_store.add_evidence(
                            source_type="footer",
                            analyzer="section_extractor",
                            url=page_url,
                            selector="footer",
                            text=page_footer_info["text_excerpt"][:2000],
                            value={
                                "emails": page_footer_info.get("emails", []),
                                "phones": page_footer_info.get("phones", []),
                                "social_links": page_footer_info.get("social_links", []),
                                "legal_links": [l.get("label") for l in page_footer_info.get("legal_links", [])],
                            },
                            metadata={"section_role": "footer"},
                        )

                    # Merge CTAs from DOM, nav header CTAs, and form submit buttons (deduped)
                    merged_ctas: List[str] = []
                    seen_cta_keys = set()
                    for cand in (
                        list(dom_res.get("cta_candidates", []) or [])
                        + [n["label"] for n in page_nav_items if n.get("is_cta") and n.get("label")]
                        + [s for f in page_forms for s in (f.get("submit_ctas") or [])]
                    ):
                        clean_c = str(cand).strip()
                        if clean_c and clean_c.lower() not in seen_cta_keys:
                            seen_cta_keys.add(clean_c.lower())
                            merged_ctas.append(clean_c)

                    if render_error_msg and render_mode == "static":
                        render_status = "js_render_failed"
                    elif render_mode == "playwright_js":
                        render_status = "playwright_ok"
                    elif render_mode == "firecrawl_js":
                        render_status = "firecrawl_ok"
                    elif render_mode == "embedded_cms":
                        render_status = "embedded_cms_ok"
                    else:
                        render_status = "static_ok"

                    # Extract newly found internal links
                    internal_links = links_res.get("internal_links", [])
                    for link in internal_links:
                        norm = self._normalize_url(link, base_domain, base_origin)
                        if norm:
                            is_trap, trap_reason = UrlNormalizer.is_facet_trap(norm, max_pagination_depth=max_pagination_depth)
                            if is_trap:
                                frontier.record_exclusion(norm, trap_reason)
                                scheduler.excluded_urls.add(norm)
                            elif scheduler.is_path_excluded(norm):
                                frontier.record_exclusion(norm, "USER_REGEX_EXCLUDED")
                                scheduler.excluded_urls.add(norm)
                            else:
                                frontier.record_in_link(norm)
                                discovered_via_links_list.append(norm)
                                discovered_urls_pool.add(norm)

                    # Extract dedicated pagination sequences
                    pag_discovered = UrlDiscoveryEngine.extract_pagination_links(html_content, page_url, base_domain)
                    for p_url in pag_discovered:
                        norm_p = p_url.normalized_url
                        if norm_p:
                            if p_url.is_facet_trap:
                                frontier.record_exclusion(norm_p, "FACET_TRAP_PRUNED")
                                scheduler.excluded_urls.add(norm_p)
                            elif scheduler.is_path_excluded(norm_p):
                                frontier.record_exclusion(norm_p, "USER_REGEX_EXCLUDED")
                                scheduler.excluded_urls.add(norm_p)
                            else:
                                frontier.record_in_link(norm_p)
                                discovered_via_pagination_list.append(norm_p)
                                discovered_urls_pool.add(norm_p)

                    # Compute Industry-Standard SEO Metrics
                    sc_class = "2xx" if 200 <= status_code < 300 else ("3xx" if 300 <= status_code < 400 else ("4xx" if 400 <= status_code < 500 else "5xx"))
                    robots_str = f"{meta_res.get('robots_meta') or ''} {meta_res.get('x_robots_tag') or ''}".lower()
                    is_idx = "noindex" not in robots_str

                    raw_can = meta_res.get("canonical_url")
                    effective_url = (final_url or page_url).rstrip("/")
                    if not raw_can:
                        can_stat = "missing"
                    elif not raw_can.startswith(("http://", "https://")):
                        can_stat = "relative"
                    elif raw_can.rstrip("/") in (effective_url, page_url.rstrip("/")):
                        can_stat = "self"
                    else:
                        can_stat = "canonicalized"

                    from app.crawl.analyzers.pixel_calculator import evaluate_title_pixel_status, evaluate_meta_pixel_status
                    t_px, t_status = evaluate_title_pixel_status(meta_res.get("title") or "")
                    m_px, m_status = evaluate_meta_pixel_status(meta_res.get("meta_description") or "")
                    w_cnt = html_res.get("word_count", 0)
                    is_thin = bool(is_idx and 200 <= status_code < 300 and w_cnt < 250)

                    return PageEvidence(
                        url=page_url,
                        status_code=status_code,
                        title=meta_res.get("title"),
                        meta_description=meta_res.get("meta_description"),
                        h1=html_res.get("h1", []),
                        h2=html_res.get("h2", []),
                        h3=html_res.get("h3", []),
                        word_count=w_cnt,
                        readability_score=html_res.get("readability_score", 0.0),
                        canonical_url=raw_can,
                        robots_meta=meta_res.get("robots_meta"),
                        viewport=meta_res.get("viewport"),
                        og_tags=meta_res.get("og_tags", {}),
                        twitter_tags=meta_res.get("twitter_tags", {}),
                        schema_types=schema_res.get("schema_types", []),
                        raw_schema=schema_res.get("raw_schema", []),
                        internal_links=internal_links,
                        external_links=links_res.get("external_links", []),
                        images_without_alt=dom_res.get("images_without_alt", 0),
                        total_images=dom_res.get("total_images", 0),
                        visual_assets=dom_res.get("visual_assets") or {},
                        resource_origins=dom_res.get("resource_origins") or {},
                        inline_resource_kinds=dom_res.get("inline_resource_kinds") or [],
                        ttfb_ms=perf_res.get("ttfb_ms", 0.0),
                        lab_performance=perf_res.get("lab_performance"),
                        dom_elements_count=dom_res.get("dom_elements_count", 0),
                        scripts_count=dom_res.get("scripts_count", 0),
                        stylesheets_count=dom_res.get("stylesheets_count", 0),
                        page_type=page_type,
                        body_text=(html_res.get("distilled_text") or html_res.get("visible_text") or "")[:body_char_cap] or None,
                        ctas=merged_ctas[:30],
                        forms=page_forms,
                        sections=page_sections,
                        nav_items=page_nav_items,
                        footer_info=page_footer_info,
                        render_mode=render_mode,
                        render_status=render_status,
                        render_error=render_error_msg,
                        extraction_status="ok" if (page_sections or w_cnt > 0) else "partial",
                        response_headers=dict(resp_headers or {}),
                        redirect_chain=redirect_chain,
                        is_redirected=bool(redirect_chain),
                        final_url=final_url if final_url != page_url else None,
                        snapshot_id=snap_id,
                        snapshot_path=snap_path,
                        raw_html=raw_http_content,
                        rendered_html=rendered_dom_content,
                        rendering_discrepancy=rendering_disparity_data,
                        observed_at=datetime.now(timezone.utc).isoformat(),
                        image_assets=dom_res.get("image_assets", []),
                        image_assets_truncated=bool(dom_res.get("image_assets_truncated")),
                        unique_image_urls=int(dom_res.get("unique_image_urls") or 0),
                        video_assets=dom_res.get("video_assets", []),
                        x_robots_tag=meta_res.get("x_robots_tag"),
                        status_code_class=sc_class,
                        is_indexable=is_idx,
                        canonical_status=can_stat,
                        title_pixel_width=t_px,
                        meta_pixel_width=m_px,
                        title_pixel_status=t_status,
                        meta_pixel_status=m_status,
                        thin_content=is_thin,
                        hreflang_tags=meta_res.get("hreflang_tags", {}),
                        html_lang=meta_res.get("html_lang"),
                        nap_data=html_res.get("nap_data"),
                        content_authority=html_res.get("content_authority"),
                        origin_http_ttfb_ms=origin_http_ttfb_ms if origin_http_ttfb_ms is not None else perf_res.get("ttfb_ms", 0.0),
                        instrumentation_overhead_ms=instrumentation_overhead_ms,
                        page_hash=(visual_manifest.get("page_hash") if visual_manifest else page_url_hash(page_url)),
                        capture_id=(visual_manifest.get("capture_id") if visual_manifest else None),
                        full_screenshot_url=(visual_manifest.get("full_page_url") if visual_manifest else None),
                        viewport_screenshot_url=(visual_manifest.get("viewport_url") if visual_manifest else None),
                        full_screenshot_path=(visual_manifest.get("full_page_path") if visual_manifest else None),
                        viewport_screenshot_path=(visual_manifest.get("viewport_path") if visual_manifest else None),
                        dom_snapshot_id=(visual_manifest.get("dom_snapshot_id") if visual_manifest else None),
                        visual_width=(visual_manifest.get("screenshot_width") if visual_manifest else None),
                        visual_height=(visual_manifest.get("screenshot_height") if visual_manifest else None),
                        capture_timestamp=(visual_manifest.get("captured_at") if visual_manifest else None),
                        capture_status=visual_status,
                        capture_error=visual_error,
                        capped_fields=dict(dom_caps_removed),
                    )

            def apply_pack_page_caps(page: PageEvidence) -> PageEvidence:
                """Enforce what one page credit covers (every tier)."""
                from app.crawl.commerce_scale import cap_jsonld, cap_words

                capped = dict(page.capped_fields or {})
                text, cut = cap_words(page.body_text, page_policy.max_words_analyzed)
                if cut:
                    capped["words_over_cap"] = max(0, int(page.word_count or 0) - page_policy.max_words_analyzed)
                    page.body_text = text
                if len(page.internal_links or []) > page_policy.max_links_extracted:
                    capped["internal_links"] = len(page.internal_links) - page_policy.max_links_extracted
                    page.internal_links = list(page.internal_links)[: page_policy.max_links_extracted]
                if len(page.external_links or []) > page_policy.max_links_extracted:
                    capped["external_links"] = len(page.external_links) - page_policy.max_links_extracted
                    page.external_links = list(page.external_links)[: page_policy.max_links_extracted]
                if len(page.image_assets or []) > page_policy.max_images_checked:
                    capped["images"] = len(page.image_assets) - page_policy.max_images_checked
                    page.image_assets = list(page.image_assets)[: page_policy.max_images_checked]
                    page.image_assets_truncated = True
                if len(page.video_assets or []) > page_policy.max_embeds_per_page:
                    capped["embeds"] = len(page.video_assets) - page_policy.max_embeds_per_page
                    page.video_assets = list(page.video_assets)[: page_policy.max_embeds_per_page]
                kept, schema_cut = cap_jsonld(page.raw_schema or [], page_policy.max_jsonld_bytes)
                if schema_cut:
                    capped["jsonld_blocks"] = len(page.raw_schema or []) - len(kept)
                    page.raw_schema = kept
                page.capped_fields = capped
                return page

            async def fetch_within_budget(page_url: str) -> Optional[PageEvidence]:
                if not pack_mode:
                    return await fetch_and_analyze_single_page(page_url)
                # 60 s of work per page; the allowance doubles to cover time queued behind other pages.
                try:
                    return await asyncio.wait_for(
                        fetch_and_analyze_single_page(page_url),
                        timeout=float(page_policy.page_time_budget_s * 2),
                    )
                except asyncio.TimeoutError:
                    timed_out_pages.append(page_url)
                    broken_links.append({"url": page_url, "error": "PAGE_TIME_BUDGET_EXCEEDED"})
                    scheduler.failed_urls[page_url] = "PAGE_TIME_BUDGET_EXCEEDED"
                    return None

            def credits_used_so_far() -> int:
                return page_credits_used if credit_weighting else len(crawled_pages)

            def charge_page(page: PageEvidence) -> None:
                nonlocal page_credits_used
                if pack_mode:
                    apply_pack_page_caps(page)
                if not credit_weighting:
                    page_credits_used += 1
                    return
                wanted = page_policy.credits_for_words(int(page.word_count or 0))
                charged = max(1, min(wanted, target_max_pages - page_credits_used))
                page.page_credits = charged
                page_credits_used += charged
                if charged > 1:
                    extra_credit_pages.append({"url": page.url, "words": int(page.word_count or 0), "credits": charged})

            # Iteratively fetch top priority pages until target_max_pages reached or queue empty
            processed_since_checkpoint = 0
            admitted_facet_samples = 0
            site_composition = detect_site_composition(
                urls=list(discovered_urls_pool),
                pages=crawled_pages,
                site_type=site_type,
            )
            while credits_used_so_far() < target_max_pages and not scheduler.is_cancelled:
                remaining_candidates = [
                    u for u in discovered_urls_pool 
                    if (self._normalize_url(u, base_domain, base_origin) or u) not in visited_urls
                    and (self._normalize_url(u, base_domain, base_origin) or u) not in scheduler.excluded_urls
                ]
                if not remaining_candidates:
                    break
                
                site_composition = detect_site_composition(
                    urls=list(discovered_urls_pool),
                    pages=crawled_pages,
                    site_type=site_type,
                )
                sorted_candidates = order_for_roles(
                    remaining_candidates,
                    crawled_pages,
                    max_pages=target_max_pages,
                    site_composition=site_composition,
                    site_type=site_type,
                )
                if priority_norm:
                    remaining_set = set(remaining_candidates)
                    first = [u for u in priority_norm if u in remaining_set]
                    if first:
                        first_set = set(first)
                        sorted_candidates = first + [u for u in sorted_candidates if u not in first_set]
                concurrency_cap = settings.FULL_SITE_CONCURRENCY * 2 if effective_profile == CrawlProfile.FULL_SITE else settings.CRAWL_CONCURRENCY * 2
                batch_limit = min(concurrency_cap, target_max_pages - credits_used_so_far())
                batch = sorted_candidates[: max(1, batch_limit)]
                
                admitted_batch = []
                for u in batch:
                    norm_b = self._normalize_url(u, base_domain, base_origin) or u
                    visited_urls.add(norm_b)
                    if is_file_url(norm_b) and not (pack_mode and is_pdf_url(norm_b)):
                        frontier.record_exclusion(norm_b, "NON_HTML_MIME")
                        scheduler.excluded_urls.add(norm_b)
                        continue
                    if pack_mode:
                        pack_reason = "PDF_AUDITED_SEPARATELY" if is_pdf_url(norm_b) else (
                            deep_crawl_exclusion_reason(norm_b) if site_composition != "non_commerce" else None
                        )
                        if pack_reason:
                            frontier.record_exclusion(norm_b, pack_reason)
                            scheduler.excluded_urls.add(norm_b)
                            continue
                    if site_composition != "non_commerce":
                        admit_ok, trap_reason = UrlNormalizer.should_admit_facet_url(
                            u,
                            admitted_facet_samples=admitted_facet_samples,
                            max_facet_samples=3,
                            max_facets=2,
                            max_pagination_depth=max_pagination_depth,
                        )
                        if not admit_ok:
                            frontier.record_exclusion(norm_b, trap_reason)
                            scheduler.excluded_urls.add(norm_b)
                            continue
                        dual_info = UrlNormalizer.normalize_dual(u, base_domain)
                        if dual_info["is_faceted"]:
                            admitted_facet_samples += 1
                    else:
                        is_trap, trap_reason = UrlNormalizer.is_facet_trap(norm_b, max_pagination_depth=max_pagination_depth)
                        if is_trap:
                            frontier.record_exclusion(norm_b, trap_reason)
                            scheduler.excluded_urls.add(norm_b)
                            continue
                    if scheduler.is_path_excluded(norm_b):
                        frontier.record_exclusion(norm_b, "USER_REGEX_EXCLUDED")
                        scheduler.excluded_urls.add(norm_b)
                        continue
                    frontier.admit(u)
                    admitted_batch.append(u)

                if not admitted_batch:
                    continue
                    
                tasks = [fetch_within_budget(u) for u in admitted_batch]
                results = await asyncio.gather(*tasks)
                
                for res in results:
                    if res:
                        norm_res = self._normalize_url(res.url, base_domain, base_origin) or res.url
                        if norm_res not in crawled_page_urls and credits_used_so_far() < target_max_pages:
                            crawled_page_urls.add(norm_res)
                            charge_page(res)
                            crawled_pages.append(res)
                            scheduler.crawled_urls.add(norm_res)
                            if progress_callback:
                                active_target = min(target_max_pages, max(len(discovered_urls_pool), len(crawled_pages)))
                                progress_callback(
                                    f"Audited ({len(crawled_pages)}/{active_target}) pages: {res.page_type.upper()} [{res.url}]",
                                    22 + int((len(crawled_pages) / max(active_target, 1)) * 12)
                                )

                processed_since_checkpoint += len(admitted_batch)
                if processed_since_checkpoint >= settings.CRAWL_CHECKPOINT_INTERVAL:
                    scheduler.checkpoint_state(discovered_urls=list(discovered_urls_pool))
                    processed_since_checkpoint = 0

            if progress_callback:
                progress_callback(
                    f"Crawl completed: audited {len(crawled_pages)} eligible pages found on {base_domain} (safety cap: {target_max_pages}).",
                    34
                )

            # Fetch remaining URLs that share a path with a defect seen on at least two fetched pages.
            # shortcut: stops at DRISTIK_TEMPLATE_EXPANSION_CAP, raise it to verify every sibling.
            if crawled_pages and not scheduler.is_cancelled:
                try:
                    preview = build_page_template_intelligence(
                        [page.model_dump() for page in crawled_pages],
                        list(discovered_urls_pool),
                    )
                    pending = []
                    for candidate in preview.get("expansion_urls") or []:
                        norm_c = self._normalize_url(candidate, base_domain, base_origin) or candidate
                        if norm_c not in visited_urls and norm_c not in crawled_page_urls and norm_c not in scheduler.excluded_urls:
                            pending.append(candidate)
                    batch = pending[:expansion_cap()]
                    if batch:
                        for candidate in batch:
                            visited_urls.add(self._normalize_url(candidate, base_domain, base_origin) or candidate)
                        expanded = await asyncio.gather(*[fetch_within_budget(candidate) for candidate in batch])
                        for res in expanded:
                            if not res:
                                continue
                            norm_res = self._normalize_url(res.url, base_domain, base_origin) or res.url
                            if norm_res not in crawled_page_urls:
                                crawled_page_urls.add(norm_res)
                                if pack_mode:
                                    # Template-defect verification pages are on us, not the customer's credits.
                                    apply_pack_page_caps(res)
                                    res.page_credits = 0
                                crawled_pages.append(res)
                                scheduler.crawled_urls.add(norm_res)
                except Exception as exc:
                    logger.warning("[Crawler] Template expansion skipped: %s", exc)

        # Check if any pages could be reached
        if not crawled_pages:
            diag_msg = f"Failed to connect to or crawl website '{target_url}'."
            if last_fetch_error:
                if "nodename nor servname" in last_fetch_error or "NameResolutionError" in last_fetch_error:
                    diag_msg = f"DNS Resolution Error: Could not find domain '{base_domain}'. Please verify the spelling or domain registration."
                elif "403" in last_fetch_error:
                    diag_msg = f"Access Blocked (HTTP 403): The website '{base_domain}' is blocking automated requests. Configure FIRECRAWL_API_KEY in .env to bypass bot protection."
                elif "Timeout" in last_fetch_error:
                    diag_msg = f"Connection Timed Out: '{base_domain}' took too long to respond. The server may be offline or slow."
                else:
                    diag_msg += f" (Detail: {last_fetch_error})"
            raise RuntimeError(diag_msg)

        # Step C: Compute Site-Wide SEO Crawl Metrics
        # 1. State Checkpoint
        scheduler.checkpoint_state(discovered_urls=list(discovered_urls_pool))

        # 2. Duplicate and Canonical Detection across entire crawled corpus
        dup_canon_res = DuplicateCanonicalAuditor.audit_pages(crawled_pages, base_domain=base_domain)

        # 3. Template-Level Intelligence
        template_intel = build_page_template_intelligence(
            [page.model_dump() for page in crawled_pages],
            list(discovered_urls_pool),
            excluded_urls=list(scheduler.excluded_urls),
            failed_urls=[item.get("url", "") for item in broken_links if item.get("url")],
        )
        final_composition = detect_site_composition(
            urls=list(discovered_urls_pool),
            pages=crawled_pages,
            site_type=site_type,
        )
        if final_composition != "non_commerce":
            plat_res = detect_commerce_platform(
                pages=crawled_pages,
                urls=list(discovered_urls_pool),
                has_commerce_signals=True,
            )
            alloc_policy = EcommerceAllocationPolicy(
                max_pages=target_max_pages,
                site_composition=final_composition,
            )
            template_intel["commerce_context"] = {
                "site_composition": final_composition,
                "platform": plat_res.platform.value,
                "platform_confidence": plat_res.confidence_tier,
                "platform_evidence": plat_res.evidence,
                "sampling_coverage_matrix": ProductSampleStratifier.coverage_matrix(crawled_pages),
                "archetype_quotas": alloc_policy.archetype_quotas(),
                "coverage_limitations": alloc_policy.coverage_limitations(crawled_pages),
                "admitted_facet_samples": admitted_facet_samples,
                "original_observed_urls": dict(list(frontier.original_observed_urls.items())[:200]),
            }

        # 4. Crawl Coverage and Exclusion Reporting
        coverage_report_obj, _ = CrawlCoverageReporter.generate_coverage_report(
            audit_run_id=effective_run_id,
            domain=base_domain,
            profile_used=effective_profile,
            discovered_urls=list(discovered_urls_pool),
            crawled_urls=[p.model_dump() for p in crawled_pages],
            failed_urls=[item.get("url", "") for item in broken_links if item.get("url")],
            excluded_urls=list(scheduler.excluded_urls),
            redirected_urls=[p.url for p in crawled_pages if p.is_redirected],
            discovered_via_sitemap=discovered_via_sitemap_list,
            discovered_via_links=discovered_via_links_list,
            discovered_via_pagination=discovered_via_pagination_list,
            exclusion_reasons=frontier.exclusion_reasons,
            duplicate_clusters=dup_canon_res.exact_duplicate_clusters + dup_canon_res.near_duplicate_clusters,
            canonical_conflicts=dup_canon_res.canonical_conflicts,
        )

        manifest = self._build_crawl_manifest(
            base_domain=base_domain,
            base_url=normalized_root,
            crawled_pages=crawled_pages,
            total_discovered=len(discovered_urls_pool),
            sitemap_found=sitemap_found,
            sitemap_url=sitemap_url,
            robots_txt_found=robots_found,
            robots_txt_content=robots_content,
            broken_links=broken_links,
            sitemap_urls=sitemap_urls,
            target_max_pages=target_max_pages,
            discovery_truncated=discovery_truncated,
            discovered_urls=list(discovered_urls_pool),
            discovered_via_pagination=discovered_via_pagination_list,
            discovered_via_links=discovered_via_links_list,
            duplicate_clusters=dup_canon_res.exact_duplicate_clusters + dup_canon_res.near_duplicate_clusters,
            canonical_conflicts=dup_canon_res.canonical_conflicts,
            template_diagnostics=template_intel.get("template_diagnostics", []),
            exclusion_breakdown=coverage_report_obj.exclusion_breakdown,
            coverage_report=coverage_report_obj.model_dump(),
            crawl_profile_used=effective_profile.value,
            js_render_mode_used=js_render_mode,
        )
        manifest.robots_txt_status = robots_status
        manifest.llms_txt_status = llms_status
        manifest.llms_txt_found = {"PRESENT": True, "MISSING": False}.get(llms_status)
        manifest.llms_txt_content = (llms_content or "")[:200_000] or None
        manifest.llms_full_txt_status = llms_full_status
        manifest.llms_full_txt_content = (llms_full_content or "")[:200_000] or None
        manifest.sitemap_status = sitemap_status

        if pack_allowances:
            try:
                await self._run_pack_scale_checks(
                    manifest=manifest,
                    crawled_pages=crawled_pages,
                    pack_allowances=pack_allowances,
                    page_policy=page_policy,
                    inventory_urls=inventory_urls,
                    discovered_urls=list(discovered_urls_pool),
                    excluded_urls=list(scheduler.excluded_urls),
                    discovery_truncated=discovery_truncated,
                    robots_content=robots_content,
                    base_domain=base_domain,
                    base_origin=base_origin,
                    composition=final_composition,
                    evidence_store=evidence_store,
                    requests_per_second=requests_per_second,
                    progress_callback=progress_callback,
                )
            except Exception as exc:
                logger.warning("[Crawler] Enterprise scale checks skipped: %s", exc)
            manifest.commercial_usage = {
                **(manifest.commercial_usage or {}),
                "tier_id": pack_allowances.get("tier_id"),
                "pack_pages": pack_allowances.get("pack_pages"),
                "pack_name": pack_allowances.get("pack_name"),
                "audit_depth": pack_allowances.get("audit_depth"),
                "light_checks_allowed": pack_allowances.get("light_checks"),
                "deep_pdfs_allowed": pack_allowances.get("deep_pdfs"),
                "page_credits_purchased": target_max_pages,
                "page_credits_used": page_credits_used if credit_weighting else len([p for p in crawled_pages if p.page_credits]),
                "deep_pages_analysed": len([p for p in crawled_pages if p.page_credits]),
                "verification_pages_free": len([p for p in crawled_pages if not p.page_credits]),
                "extra_credit_pages": extra_credit_pages[:50],
                "failed_pages_free": len(broken_links),
                "timed_out_pages": timed_out_pages[:50],
                "pages_with_caps_applied": len([p for p in crawled_pages if p.capped_fields]),
                "page_caps": pack_allowances["page_caps"],
            }

        # Step D: Index section-aware page chunks into VectorStore without blocking the async event loop
        def _index_page_vectors() -> None:
            from app.crawl.vector_store import vector_store
            from app.crawl.embeddings import embedding_service
            for page in crawled_pages:
                chunk_records = self._chunk_page_sections(page)
                if chunk_records:
                    chunk_texts = [r["text"] for r in chunk_records]
                    vectors = embedding_service.embed_documents(chunk_texts)
                    if vectors and len(vectors) == len(chunk_texts):
                        vector_store.save_chunks(
                            domain=base_domain,
                            url=page.url,
                            page_type=page.page_type,
                            chunks=chunk_texts,
                            vectors=vectors,
                            analysis_id=getattr(evidence_store, "run_id", None),
                            chunk_metadata=chunk_records,
                        )

        try:
            await asyncio.to_thread(_index_page_vectors)
        except Exception as exc:
            logger.warning("[Crawler] VectorStore indexing error (non-fatal): %s", exc)

        return manifest

    async def _run_pack_scale_checks(
        self,
        *,
        manifest: CrawlManifest,
        crawled_pages: List[PageEvidence],
        pack_allowances: Dict[str, Any],
        page_policy: Any,
        inventory_urls: List[str],
        discovered_urls: List[str],
        excluded_urls: List[str],
        discovery_truncated: bool,
        robots_content: Optional[str],
        base_domain: str,
        base_origin: str,
        composition: str,
        evidence_store: EvidenceStore,
        requests_per_second: float,
        progress_callback: Optional[Callable[[str, int], Any]] = None,
    ) -> None:
        """URL inventory (always), HTTP-only light checks and the PDF audit (pack / add-on allowance)."""
        from collections import Counter

        from app.crawl.catalog_hygiene_scanner import CatalogHygieneScanner
        from app.crawl.commerce_scale import (
            build_url_inventory,
            classify_url_bucket,
            select_light_check_targets,
            url_template_key,
        )
        from app.crawl.pdf_audit import audit_pdfs, collect_pdf_links, is_pdf_url
        from app.domain.commercial.enterprise_packs import COMMERCE_PAGE_CAPS

        deep_urls = [p.url for p in crawled_pages]
        all_known = list(dict.fromkeys(list(inventory_urls) + list(discovered_urls)))
        html_known = [u for u in all_known if not is_pdf_url(u)]
        pdf_links = collect_pdf_links(crawled_pages, extra_urls=all_known)

        manifest.url_inventory = build_url_inventory(
            html_known,
            deep_urls=deep_urls,
            excluded_urls=[u for u in excluded_urls if not is_pdf_url(u)],
            pdf_urls=list(pdf_links),
            inventory_cap=int(pack_allowances["inventory_cap"]),
            discovery_truncated=discovery_truncated,
        )
        manifest.url_inventory["site_composition"] = composition

        # Light checks (HTTP only, no AI)
        light_checked_urls: List[str] = []
        budget = int(pack_allowances.get("light_checks") or 0)
        if budget > 0 and bool(getattr(settings, "ECOMMERCE_LIGHT_CHECKS_ENABLED", True)):
            targets = select_light_check_targets(
                discovered_urls=html_known,
                excluded_urls=[u for u in excluded_urls if not is_pdf_url(u)],
                deep_urls=deep_urls,
                budget=budget,
                samples_per_template=int(pack_allowances.get("samples_per_template") or 0),
                pagination_light_pages=COMMERCE_PAGE_CAPS.pagination_light_pages,
                facet_samples=COMMERCE_PAGE_CAPS.facet_light_samples,
                variant_samples_per_parent=COMMERCE_PAGE_CAPS.variant_light_samples,
            )
            if targets:
                light_checked_urls = [u for u, _ in targets]
                if progress_callback:
                    progress_callback(f"Light-checking {len(targets)} more URLs (HTTP only, no AI)...", 35)
                disallows: List[str] = []
                if robots_content:
                    _sm, disallows = UrlDiscoveryEngine.parse_robots_txt(robots_content, base_origin)
                template_counts = Counter(
                    url_template_key(u) for u in html_known if classify_url_bucket(u) == "regular"
                )
                rps = float(getattr(settings, "LIGHT_CHECK_REQUESTS_PER_SECOND", 0) or max(2.0, min(8.0, requests_per_second)))
                max_rps = float(getattr(settings, "LIGHT_CHECK_MAX_REQUESTS_PER_SECOND", 0) or rps)
                scanner = CatalogHygieneScanner(
                    max_urls=budget,
                    max_concurrency=12,
                    requests_per_second=rps,
                    max_requests_per_second=max_rps,
                    timeout_seconds=10.0,
                    retry_limit=page_policy.failed_page_retries,
                    disallowed_prefixes=disallows,
                )
                summary = await scanner.scan(
                    base_domain,
                    [],
                    targets_with_reasons=targets,
                    template_url_counts=dict(template_counts),
                )
                manifest.light_check_summary = {
                    **summary.model_dump(),
                    "budget": budget,
                    "requests_per_second": rps,
                    "rate": scanner.rate_stats,
                    "credits_equivalent": math.ceil(summary.urls_scanned / COMMERCE_PAGE_CAPS.light_pages_per_credit),
                }

        # Link status checks (every tier): 200 links per page, deduplicated across the site.
        link_budget = int(pack_allowances.get("link_checks") or 0)
        if link_budget > 0 and bool(getattr(settings, "LINK_STATUS_CHECKS_ENABLED", True)):
            from app.crawl.link_checker import check_links, collect_link_candidates

            fetched = list(deep_urls) + light_checked_urls
            candidates = collect_link_candidates(
                crawled_pages, per_page=page_policy.max_links_status_checked, already_known=fetched
            )
            if candidates:
                if progress_callback:
                    progress_callback(f"Checking status of up to {min(link_budget, len(candidates))} linked URLs...", 35)
                manifest.link_check_summary = await check_links(
                    candidates,
                    max_checks=link_budget,
                    base_domain=base_domain,
                    requests_per_second=float(getattr(settings, "LIGHT_CHECK_REQUESTS_PER_SECOND", 6.0) or 6.0),
                    max_requests_per_second=float(getattr(settings, "LIGHT_CHECK_MAX_REQUESTS_PER_SECOND", 15.0) or 15.0),
                )

        # PDF inventory + deep audit (Deep audits only)
        if pdf_links and int(pack_allowances.get("deep_pdfs") or 0) > 0 and bool(getattr(settings, "PDF_AUDIT_ENABLED", True)):
            if progress_callback:
                progress_callback(f"Auditing {len(pdf_links)} linked PDF documents...", 35)
            manifest.pdf_audit = await audit_pdfs(
                pdf_links,
                deep_limit=int(pack_allowances.get("deep_pdfs") or 0),
                policy=page_policy,
                pages_by_url={p.url: p for p in crawled_pages},
                evidence_store=evidence_store,
                user_agent=self.headers.get("User-Agent", "DristikPdfAuditBot/1.0") if isinstance(self.headers, dict) else "DristikPdfAuditBot/1.0",
                ocr_enabled=bool(getattr(settings, "PDF_OCR_ENABLED", True)),
                ocr_max_pages=int(getattr(settings, "PDF_OCR_MAX_PAGES", 20) or 20),
                ocr_languages=str(getattr(settings, "PDF_OCR_LANGUAGES", "eng+hin") or "eng"),
            )
            manifest.pdf_audit["inventory"] = manifest.pdf_audit.get("inventory", [])[:200]

    def _chunk_page_sections(self, page: PageEvidence, chunk_size_words: int = 350, overlap_words: int = 50) -> List[Dict[str, Any]]:
        """Section-aware chunker preserving section_id and section_heading for Hybrid RAG."""
        records: List[Dict[str, Any]] = []
        sections = getattr(page, "sections", None) or []
        if sections:
            for sec in sections:
                header_prefix = f"Title: {page.title or ''} | Section: {sec.heading_text or sec.section_role}".strip()
                sec_body = f"{header_prefix}\n{sec.body_text}".strip()
                words = sec_body.split()
                if not words:
                    continue
                if len(words) <= chunk_size_words:
                    records.append({
                        "text": sec_body,
                        "section_id": sec.section_id,
                        "section_heading": sec.heading_text or sec.section_role,
                    })
                else:
                    step = max(chunk_size_words - overlap_words, 1)
                    i = 0
                    while i < len(words):
                        part = " ".join(words[i:i + chunk_size_words]).strip()
                        if part:
                            records.append({
                                "text": part,
                                "section_id": sec.section_id,
                                "section_heading": sec.heading_text or sec.section_role,
                            })
                        i += step
            return records

        # Fallback when PageEvidence has no structured sections
        return [
            {"text": c, "section_id": None, "section_heading": None}
            for c in self._chunk_page_content(page, chunk_size_words=chunk_size_words, overlap_words=overlap_words)
        ]

    def _chunk_page_content(self, page: PageEvidence, chunk_size_words: int = 350, overlap_words: int = 50) -> List[str]:
        text_parts = []
        if page.title:
            text_parts.append(f"Title: {page.title}")
        if page.meta_description:
            text_parts.append(f"Description: {page.meta_description}")
        if page.h1:
            text_parts.append(f"H1: {', '.join(page.h1)}")
        if page.h2:
            text_parts.append(f"H2: {', '.join(page.h2)}")
        if page.h3:
            text_parts.append(f"H3: {', '.join(page.h3)}")
        if page.body_text:
            text_parts.append(page.body_text)

        full_text = "\n\n".join(text_parts).strip()
        words = full_text.split()
        if not words:
            return []

        chunks = []
        i = 0
        step = max(chunk_size_words - overlap_words, 1)
        while i < len(words):
            chunk = " ".join(words[i:i + chunk_size_words])
            if chunk.strip():
                chunks.append(chunk.strip())
            i += step
        return chunks

    def _build_crawl_manifest(
        self,
        base_domain: str,
        base_url: str,
        crawled_pages: List[PageEvidence],
        total_discovered: int,
        sitemap_found: bool,
        sitemap_url: Optional[str],
        robots_txt_found: bool,
        robots_txt_content: Optional[str],
        broken_links: List[Dict[str, str]],
        sitemap_urls: Optional[List[str]] = None,
        target_max_pages: int = 10,
        discovery_truncated: bool = False,
        discovered_urls: Optional[List[str]] = None,
        discovered_via_pagination: Optional[List[str]] = None,
        discovered_via_links: Optional[List[str]] = None,
        duplicate_clusters: Optional[List[Any]] = None,
        canonical_conflicts: Optional[List[Any]] = None,
        template_diagnostics: Optional[List[Any]] = None,
        exclusion_breakdown: Optional[Dict[str, int]] = None,
        coverage_report: Optional[Dict[str, Any]] = None,
        crawl_profile_used: str = "STANDARD",
        js_render_mode_used: str = "auto",
    ) -> CrawlManifest:
        title_map: Dict[str, List[str]] = {}
        desc_map: Dict[str, List[str]] = {}
        missing_h1: List[str] = []
        missing_meta: List[str] = []
        missing_schema: List[str] = []
        total_words = 0
        total_ttfb = 0.0

        for p in crawled_pages:
            total_words += p.word_count
            total_ttfb += p.ttfb_ms
            if p.title:
                title_map.setdefault(p.title.strip(), []).append(p.url)
            if p.meta_description:
                desc_map.setdefault(p.meta_description.strip(), []).append(p.url)
            else:
                missing_meta.append(p.url)
            if not p.h1:
                missing_h1.append(p.url)
            if not p.schema_types:
                missing_schema.append(p.url)

        duplicate_titles = {t: urls for t, urls in title_map.items() if len(urls) > 1}
        duplicate_descriptions = {d: urls for d, urls in desc_map.items() if len(urls) > 1}

        ttfb_stats = compute_ttfb_stats(crawled_pages)
        avg_ttfb = ttfb_stats.mean_ms

        # Orphan detection: Sitemap HTML URLs that receive 0 internal links from crawled pages.
        # Never assert orphans if the crawled link graph has 0 edges, and never flag utility files.
        from app.domain.evidence.rule_catalog import is_non_html_utility_url
        s_urls = [u for u in (sitemap_urls or []) if not is_non_html_utility_url(u)]
        internal_destinations = {
            link for p in crawled_pages for link in (p.internal_links or [])
            if not is_non_html_utility_url(link)
        }
        if internal_destinations:
            orphan_urls = [u for u in s_urls if u not in internal_destinations and u != base_url]
        else:
            orphan_urls = []

        # Redirect chains collection
        all_redirect_chains = [
            {"initial_url": p.url, "final_url": p.final_url or p.url, "hops": p.redirect_chain, "hop_count": len(p.redirect_chain)}
            for p in crawled_pages if p.redirect_chain
        ]

        # Crawl budget and inventory accounting
        urls_discovered_cnt = max(total_discovered, len(crawled_pages))
        urls_crawled_cnt = len(crawled_pages)
        urls_skipped_cnt = max(0, urls_discovered_cnt - urls_crawled_cnt)
        crawled_urls_set = {p.url for p in crawled_pages}
        all_discovered = list(discovered_urls or []) if discovered_urls else list(crawled_urls_set)
        untested_urls = [u for u in all_discovered if u not in crawled_urls_set]
        url_cov_pct = calculate_crawl_coverage(urls_crawled_cnt, urls_discovered_cnt)
        # A capped/truncated discovery inventory is never a full-site crawl,
        # even when every URL discovered before the cap was analyzed.
        samp_status = (
            "FULL_CRAWL"
            if not discovery_truncated and (
                urls_crawled_cnt >= urls_discovered_cnt
                or (str(crawl_profile_used).upper() in ("FULL_SITE", "FULL") and not untested_urls)
            )
            else "SAMPLED_AUDIT"
        )

        crawl_inventory = {
            "seed_urls": [base_url],
            "discovered_via_sitemap": list(s_urls),
            "discovered_via_sitemap_count": len(s_urls),
            "discovered_via_links": max(0, urls_discovered_cnt - len(s_urls)),
            "discovered_total": urls_discovered_cnt,
            "eligible_total": urls_discovered_cnt,
            "excluded_total": 0,
            "total_unique_discovered": urls_discovered_cnt,
            "total_queued": urls_discovered_cnt,
            "total_attempted": urls_crawled_cnt + len(broken_links),
            "total_crawled_tested": urls_crawled_cnt,
            "tested_pages": urls_crawled_cnt,
            "total_rendered": sum(1 for p in crawled_pages if p.render_mode in ("playwright_js", "firecrawl_js")),
            "rendered_pages": sum(1 for p in crawled_pages if p.render_mode in ("playwright_js", "firecrawl_js")),
            "total_untested": len(untested_urls),
            "untested_pages": len(untested_urls),
            "urls_deeply_inspected": 0,
            "full_site_audit": samp_status == "FULL_CRAWL",
            "total_redirects": len(all_redirect_chains),
            "total_errors": len(broken_links),
            "failed_pages": len(broken_links),
            "failed_total": len(broken_links),
            "url_coverage_pct": url_cov_pct,
            "sample_coverage_pct": url_cov_pct,
            "discovery_coverage_pct": url_cov_pct,
            "discovery_truncated": discovery_truncated,
            "coverage_denominator": "eligible_total",
            "sampling_status": samp_status,
            "seed_urls_count": 1,
            "tested_urls": [p.url for p in crawled_pages],
            "untested_urls": untested_urls[:100],
        }

        crawl_budget = {
            "urls_discovered": urls_discovered_cnt,
            "urls_allowed": target_max_pages,
            "urls_crawled": urls_crawled_cnt,
            "urls_skipped": urls_skipped_cnt,
            "url_coverage_pct": url_cov_pct,
            "sample_coverage_pct": url_cov_pct,
            "discovery_coverage_pct": url_cov_pct,
            "sampling_status": samp_status,
            "skip_reasons": {
                "budget_cap_reached": max(0, urls_skipped_cnt - len(broken_links)),
                "failed_or_broken": len(broken_links)
            },
            "discovery_truncated": discovery_truncated,
        }

        role_labels = {
            "homepage": "homepage",
            "commercial": "primary commercial",
            "high_intent": "high-intent",
            "proof": "proof or about",
            "other": "additional",
        }
        seen_roles: List[str] = []
        commercial_seen = 0
        for page in crawled_pages:
            role = self._url_role(page.url)
            if role == "commercial":
                commercial_seen += 1
                label = "primary commercial" if commercial_seen == 1 else "secondary commercial"
            else:
                label = role_labels.get(role, "additional")
            if label not in seen_roles:
                seen_roles.append(label)
        required_roles = ["homepage", "primary commercial", "high-intent", "secondary commercial", "proof or about"]
        missing_roles = [role for role in required_roles if role not in seen_roles]
        sitemap_count = len(s_urls)
        floor_note = (
            " The sitemap listing stopped at the discovery cap, so the discovered count is a floor, not the size of the site."
            if discovery_truncated else ""
        )
        sampling_note = (
            f"This run analyzed {len(crawled_pages)} URL"
            f"{'' if len(crawled_pages) == 1 else 's'}"
            f" of {urls_discovered_cnt} discovered ({url_cov_pct}% URL coverage).{floor_note} "
            f"Sampling status: {samp_status}. "
            f"Pages were selected for these roles: {', '.join(seen_roles) or 'general pages'}. "
            f"Sitemap listed {sitemap_count} URL{'' if sitemap_count == 1 else 's'}. "
            f"Findings are page-verified, sample-verified, origin-verified, or site-inferred. "
            f"This run does not claim untested URLs were rendered."
        )
        if missing_roles:
            sampling_note += f" Roles not fetched in this budget: {', '.join(missing_roles)}."
        page_template: Dict[str, Any] = {}
        try:
            from app.crawl.template_discovery import build_page_template_intelligence
            page_template = build_page_template_intelligence(
                [page.model_dump() for page in crawled_pages],
                all_discovered,
                failed_urls=[item.get("url", "") for item in broken_links if item.get("url")],
            )
            sampling_note += " " + str(page_template.get("statement") or "")
            crawl_inventory["urls_deeply_inspected"] = int(page_template.get("urls_deeply_analyzed") or 0)
            crawl_inventory["rendered_pages"] = int(page_template.get("urls_rendered") or 0)
            crawl_inventory["total_rendered"] = int(page_template.get("urls_rendered") or 0)
            crawl_inventory["full_site_audit"] = bool(page_template.get("full_site_audit"))
        except Exception as exc:
            logger.warning("[Crawler] Page template coverage skipped: %s", exc)

        crawl_health = {
            "total_pages_crawled": len(crawled_pages),
            "sampling_note": sampling_note,
            "sampling_status": samp_status,
            "url_coverage_pct": url_cov_pct,
            "sample_coverage_pct": url_cov_pct,
            "discovery_coverage_pct": url_cov_pct,
            "crawl_inventory": crawl_inventory,
            "roles_filled": seen_roles,
            "roles_missing": missing_roles,
            "sitemap_url_count": sitemap_count,
            "total_pages_discovered": urls_discovered_cnt,
            "discovery_truncated": discovery_truncated,
            "sitemap_status": "Verified" if sitemap_found else "Missing / Inaccessible",
            "robots_txt_status": "Configured" if robots_txt_found else "Missing / Inaccessible",
            "duplicate_titles_count": len(duplicate_titles),
            "duplicate_titles": duplicate_titles,
            "duplicate_descriptions_count": len(duplicate_descriptions),
            "duplicate_descriptions": duplicate_descriptions,
            "missing_h1_count": len(missing_h1),
            "missing_h1_urls": missing_h1,
            "missing_meta_count": len(missing_meta),
            "missing_meta_urls": missing_meta,
            "missing_schema_count": len(missing_schema),
            "missing_schema_urls": missing_schema,
            "broken_links_count": len(broken_links),
            "broken_links": broken_links,
            "avg_ttfb_ms": avg_ttfb,
            "mean_ttfb_ms": ttfb_stats.mean_ms,
            "median_ttfb_ms": ttfb_stats.median_ms,
            "max_ttfb_ms": ttfb_stats.max_ms,
            "min_ttfb_ms": ttfb_stats.min_ms,
            "p90_ttfb_ms": ttfb_stats.p90_ms,
            "ttfb_outlier_urls": ttfb_stats.outlier_urls,
            "ttfb_outlier_explanation": ttfb_stats.outlier_explanation,
            "ttfb_stats": ttfb_stats.model_dump(),
            "total_words_across_site": total_words,
            "orphan_pages_count": len(orphan_urls),
            "redirect_chains_count": len(all_redirect_chains),
            "crawl_budget": crawl_budget,
            "page_template": page_template,
            "page_breakdown": [
                {
                    "url": p.url,
                    "type": p.page_type,
                    "status": p.status_code,
                    "words": p.word_count,
                    "ttfb_ms": p.ttfb_ms,
                    "origin_http_ttfb_ms": p.origin_http_ttfb_ms,
                    "instrumentation_overhead_ms": p.instrumentation_overhead_ms,
                    "ttfb_outlier_reason": p.ttfb_outlier_reason,
                    "render_blocking_count": p.lab_performance.render_blocking_count if p.lab_performance else 0,
                    "fcp_ms": p.lab_performance.fcp_ms if p.lab_performance else None,
                    "transferred_kb": p.lab_performance.total_transferred_kb if p.lab_performance else 0.0,
                    "schema_count": len(p.schema_types),
                    "has_redirects": p.is_redirected,
                    "redirect_hops": len(p.redirect_chain)
                }
                for p in crawled_pages
            ]
        }

        return CrawlManifest(
            domain=base_domain,
            base_url=base_url,
            total_pages_discovered=urls_discovered_cnt,
            total_pages_crawled=urls_crawled_cnt,
            pages=crawled_pages,
            sitemap_found=sitemap_found,
            sitemap_url=sitemap_url,
            robots_txt_found=robots_txt_found,
            robots_txt_content=robots_txt_content,
            crawl_health=crawl_health,
            redirect_chains=all_redirect_chains,
            crawl_budget=crawl_budget,
            sitemap_urls=s_urls,
            orphan_urls=orphan_urls,
            crawl_inventory=crawl_inventory,
            url_coverage_pct=url_cov_pct,
            sample_coverage_pct=url_cov_pct,
            discovery_coverage_pct=url_cov_pct,
            discovery_truncated=discovery_truncated,
            ttfb_stats=ttfb_stats,
            sampling_status=samp_status,
            discovered_urls=all_discovered,
            discovered_via_sitemap=s_urls,
            discovered_via_links=discovered_via_links or [],
            discovered_via_pagination=discovered_via_pagination or [],
            untested_discovered_urls=untested_urls[:100],
            duplicate_clusters=[c.model_dump() if hasattr(c, "model_dump") else c for c in (duplicate_clusters or [])],
            canonical_conflicts=[c.model_dump() if hasattr(c, "model_dump") else c for c in (canonical_conflicts or [])],
            template_diagnostics=template_diagnostics or [],
            exclusion_breakdown=exclusion_breakdown or {},
            coverage_report=coverage_report,
            crawl_profile_used=crawl_profile_used,
            js_render_mode_used=js_render_mode_used,
        )
