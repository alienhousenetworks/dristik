"""Wave 3.5: independent market evidence collection (no LLM interpretation).

Seeds come only from the validator's output (verified claims and validated specialist records),
never from Agent 5. Sources: search results for category and alternatives queries, review sites
and directories found in them, and competitor websites (home, pricing, about) fetched with the
SSRF guard, robots.txt and a polite rate limit. Every item is stored as external evidence with an
ext_ev_id, source type and source-quality score. Pages that cannot be fetched are logged as
unreachable, never guessed.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple
from urllib.parse import urljoin, urlparse

from app.orchestration.business_intelligence.contracts import (
    AuditContext,
    ExternalEvidenceItem,
    ValidatorReport,
    VerificationStatus,
)
from app.orchestration.business_intelligence.geo_data import country_code
from app.orchestration.business_intelligence.schemas import AGENT_2, AGENT_3, as_list, iter_list

logger = logging.getLogger(__name__)

REVIEW_SITES = {"g2.com", "capterra.com", "trustpilot.com", "getapp.com", "softwareadvice.com", "trustradius.com",
                "gartner.com", "yelp.com", "tripadvisor.com", "glassdoor.com", "producthunt.com", "sitejabber.com",
                "reviews.io", "consumeraffairs.com", "bbb.org", "google.com", "facebook.com"}
DIRECTORIES = {"crunchbase.com", "clutch.co", "goodfirms.co", "alternativeto.net", "saasworthy.com", "slashdot.org",
               "sourceforge.net", "yellowpages.com", "justdial.com", "indiamart.com", "thomasnet.com",
               "angel.co", "wellfound.com", "zoominfo.com", "owler.com", "similarweb.com", "builtwith.com",
               "linkedin.com", "pitchbook.com", "tracxn.com", "f6s.com", "appsumo.com", "apps.apple.com",
               "play.google.com", "chrome.google.com", "amazon.com", "etsy.com"}
REGISTRIES = {"opencorporates.com", "find-and-update.company-information.service.gov.uk", "sec.gov", "mca.gov.in",
              "zaubacorp.com", "companieshouse.gov.uk", "bizapedia.com", "northdata.com", "dnb.com"}
NEWS = {"techcrunch.com", "forbes.com", "bloomberg.com", "reuters.com", "businessinsider.com", "venturebeat.com",
        "theverge.com", "wired.com", "economictimes.indiatimes.com", "yourstory.com", "inc42.com", "cnbc.com",
        "wsj.com", "ft.com", "nytimes.com", "medium.com", "prnewswire.com", "businesswire.com"}
REPORTS = {"statista.com", "mckinsey.com", "deloitte.com", "pwc.com", "bcg.com", "grandviewresearch.com",
           "marketsandmarkets.com", "mordorintelligence.com", "idc.com", "forrester.com"}
FORUMS = {"reddit.com", "quora.com", "stackexchange.com", "stackoverflow.com", "news.ycombinator.com",
          "community.", "forum."}
SOURCE_QUALITY = {"competitor_site": 0.9, "registry": 0.9, "report": 0.8, "review_site": 0.7, "directory": 0.6,
                  "news": 0.6, "search_result": 0.5, "forum": 0.4}
SEED_DIMENSIONS = {"category": {"primary_industry", "subcategories", "secondary_industries", "market_category",
                                "business_type", "specializations"},
                   "geo": {"countries", "geographic_markets", "headquarters"},
                   "brand": {"brand_name"}}
COMPETITOR_PATHS = ("", "/pricing", "/about")
MAX_QUERIES = 8

SerpFn = Callable[[str, int, str], Awaitable[List[Dict[str, Any]]]]
FetchFn = Callable[[str], Awaitable[Tuple[Optional[int], str]]]


@dataclass
class MarketEvidenceBundle:
    items: List[ExternalEvidenceItem] = field(default_factory=list)
    competitor_candidates: List[Dict[str, Any]] = field(default_factory=list)
    unreachable: List[Dict[str, Any]] = field(default_factory=list)
    queries: List[Dict[str, Any]] = field(default_factory=list)
    seeds: Dict[str, Any] = field(default_factory=dict)
    mode: str = "full"  # full | internal_only
    reason: str = ""

    def log(self) -> Dict[str, Any]:
        return {"competitor_candidates": self.competitor_candidates, "unreachable": self.unreachable,
                "queries": self.queries, "seeds": self.seeds, "mode": self.mode, "reason": self.reason,
                "items": len(self.items)}


def _host(url: str) -> str:
    return (urlparse(url).hostname or "").lower().removeprefix("www.")


def _matches(host: str, domains: set) -> bool:
    return any(host == d or host.endswith("." + d) or (d.endswith(".") and host.startswith(d)) for d in domains)


def classify_source(url: str) -> str:
    host = _host(url)
    if _matches(host, REGISTRIES) or host.endswith(".gov"):
        return "registry"
    if _matches(host, REVIEW_SITES):
        return "review_site"
    if _matches(host, DIRECTORIES):
        return "directory"
    if _matches(host, NEWS):
        return "news"
    if _matches(host, REPORTS):
        return "report"
    if _matches(host, FORUMS):
        return "forum"
    return "competitor_site"


def market_seeds(report: ValidatorReport, ctx: AuditContext) -> Dict[str, Any]:
    """Seeds from validated claims and validated specialist records only."""
    seeds: Dict[str, List[str]] = {"category": [], "geo": [], "brand": [], "offerings": [], "segments": []}
    for c in report.verified_claims:
        if c.verification_status != VerificationStatus.VERIFIED:
            continue
        for kind, dims in SEED_DIMENSIONS.items():
            if c.dimension in dims:
                for v in as_list(c.value):
                    text = str(v.get("name") if isinstance(v, dict) else v).strip()
                    if text and len(text) <= 80:
                        seeds[kind].append(text)
    a2 = report.corrected_outputs.get(AGENT_2) or {}
    flagship = [o for o in iter_list(a2, "offerings") if str(o.get("priority_tier") or "").lower() in ("flagship", "core")]
    for off in (flagship or list(iter_list(a2, "offerings")))[:3]:
        if off.get("evidence_ids") and off.get("name"):
            seeds["offerings"].append(str(off["name"]))
    a3 = report.corrected_outputs.get(AGENT_3) or {}
    for seg in list(iter_list(a3, "customer_segments"))[:3]:
        if seg.get("evidence_ids") and seg.get("name") and seg.get("validated_status") != "not_confirmed":
            seeds["segments"].append(str(seg["name"]))
    out = {k: list(dict.fromkeys(v))[:4] for k, v in seeds.items()}
    out["brand"] = out["brand"] or [ctx.domain.split(".")[0]]
    out["country_codes"] = [c for c in (country_code(g) for g in out["geo"]) if c][:2]
    return out


def build_queries(seeds: Dict[str, Any]) -> List[Dict[str, Any]]:
    brand = seeds["brand"][0]
    countries = seeds.get("country_codes") or ["US"]
    queries: List[Dict[str, Any]] = []

    def add(q: str, country: str) -> None:
        if q and all(q.lower() != x["query"].lower() for x in queries):
            queries.append({"query": q, "country": country})

    add(f"alternatives to {brand}", countries[0])
    add(f"{brand} competitors", countries[0])
    for cat in seeds["category"][:2]:
        for country in countries[:2]:
            add(f"best {cat} companies", country)
        if seeds["segments"]:
            add(f"{cat} for {seeds['segments'][0]}", countries[0])
    for off in seeds["offerings"][:2]:
        if off.lower() != brand.lower():
            add(f"{off} alternatives", countries[0])
    return queries[:MAX_QUERIES]


def _location(country: str) -> Tuple[int, str]:
    try:
        from app.workspace.markets import COUNTRIES, location_code

        return location_code(country), COUNTRIES[country.upper()][2]
    except Exception:  # noqa: BLE001 - unknown market falls back to US English
        return 2840, "en"


def _dataforseo_serp(org_id: str) -> SerpFn:
    async def serp(query: str, location_code: int, language: str) -> List[Dict[str, Any]]:
        from app.research import client as research_client

        res = await asyncio.to_thread(
            research_client.call, org_id, "/v3/serp/google/organic/live/advanced",
            [{"keyword": query, "location_code": location_code, "language_code": language, "depth": 10}],
        )
        status = str(res.get("status") or "").upper()
        if status in ("NOT_MEASURED", "BUDGET_EXCEEDED", "FAILED", "NOT_CONNECTED", "NOT_CONFIGURED", "UNAVAILABLE"):
            raise RuntimeError(f"serp {status}: {res.get('reason')}")
        return [i for i in research_client.first_items(res) if i.get("type") in (None, "organic")]

    return serp


def _http_fetch() -> Tuple[FetchFn, Callable[[], Awaitable[None]]]:
    import httpx

    from app.crawl.rate_limit import AdaptiveRateLimiter
    from app.research.link_verifier import USER_AGENT, _Fetcher

    client = httpx.AsyncClient(timeout=15.0, headers={"User-Agent": USER_AGENT})
    fetcher = _Fetcher(client, AdaptiveRateLimiter(start_rps=1.0, max_rps=2.0, min_rps=0.5))

    async def fetch(url: str) -> Tuple[Optional[int], str]:
        if not await fetcher.allowed(url):
            raise PermissionError("robots_blocked")
        status, _, html = await fetcher.get(url)
        return status, html

    return fetch, client.aclose


async def collect_market_evidence(
    ctx: AuditContext,
    report: ValidatorReport,
    *,
    org_id: str = "",
    serp_fn: Optional[SerpFn] = None,
    fetch_fn: Optional[FetchFn] = None,
    max_competitor_sites: int = 6,
) -> MarketEvidenceBundle:
    seeds = market_seeds(report, ctx)
    bundle = MarketEvidenceBundle(seeds=seeds)
    if serp_fn is None:
        if not org_id:
            bundle.mode, bundle.reason = "internal_only", "no organisation for search access"
            return bundle
        from app.research import client as research_client

        if not research_client.connected(org_id):
            bundle.mode, bundle.reason = "internal_only", "search data provider not connected"
            return bundle
        serp_fn = _dataforseo_serp(org_id)

    own = _host(ctx.website_url) or ctx.domain.lower().removeprefix("www.")
    seen_urls: set = set()
    domain_hits: Counter = Counter()
    domain_rank: Dict[str, float] = defaultdict(float)
    domain_queries: Dict[str, set] = defaultdict(set)

    def add_item(url: str, content: str, source_type: str, query: str, publisher: str = "",
                 published: Optional[str] = None) -> None:
        h = hashlib.sha256(f"{url}|{content}".encode("utf-8")).hexdigest()[:12]
        bundle.items.append(ExternalEvidenceItem(
            ext_ev_id=f"ext_ev_{h}", source_url=url, source_type=source_type, content=content, content_hash=h,
            publisher=publisher or _host(url), publication_date=published, query=query,
            source_quality_score=SOURCE_QUALITY.get(source_type, 0.5)))

    for q in build_queries(seeds):
        loc, lang = _location(q["country"])
        try:
            results = await serp_fn(q["query"], loc, lang)
        except Exception as exc:  # noqa: BLE001 - a failed query is logged, never guessed
            bundle.queries.append({**q, "location_code": loc, "status": "failed", "error": type(exc).__name__})
            continue
        bundle.queries.append({**q, "location_code": loc, "status": "ok", "results": len(results)})
        for rank, item in enumerate(results[:10], start=1):
            url = str(item.get("url") or "").strip()
            host = _host(url)
            if not url or not host or host == own or host.endswith("." + own) or url in seen_urls:
                continue
            seen_urls.add(url)
            stype = classify_source(url)
            content = "\n".join(x for x in (str(item.get("title") or ""), str(item.get("description") or "")) if x)
            add_item(url, content, stype if stype != "competitor_site" else "search_result", q["query"],
                     publisher=str(item.get("domain") or host), published=item.get("timestamp"))
            if stype == "competitor_site":
                domain_hits[host] += 1
                domain_rank[host] += 1.0 / rank
                domain_queries[host].add(q["query"])

    if not bundle.items and all(x.get("status") == "failed" for x in bundle.queries):
        bundle.mode, bundle.reason = "internal_only", "all market searches failed"
        return bundle

    ranked = sorted(domain_hits, key=lambda d: (domain_hits[d], domain_rank[d]), reverse=True)
    bundle.competitor_candidates = [
        {"domain": d, "frequency": domain_hits[d], "relevance": round(domain_rank[d], 3),
         "queries": sorted(domain_queries[d]),
         "ext_ev_ids": [i.ext_ev_id for i in bundle.items if _host(i.source_url) == d]}
        for d in ranked
    ]

    close: Optional[Callable[[], Awaitable[None]]] = None
    if fetch_fn is None:
        try:
            fetch_fn, close = _http_fetch()
        except Exception as exc:  # noqa: BLE001
            bundle.reason = f"competitor fetch unavailable: {type(exc).__name__}"
            return bundle
    from app.orchestration.business_intelligence.pre_classifier import _parse_html

    try:
        for cand in bundle.competitor_candidates[:max_competitor_sites]:
            base = f"https://{cand['domain']}"
            for path in COMPETITOR_PATHS:
                url = urljoin(base + "/", path.lstrip("/")) if path else base + "/"
                try:
                    status, html = await fetch_fn(url)
                except PermissionError as exc:
                    bundle.unreachable.append({"url": url, "reason": str(exc) or "blocked"})
                    continue
                except Exception as exc:  # noqa: BLE001
                    bundle.unreachable.append({"url": url, "reason": type(exc).__name__})
                    continue
                if not status or status >= 400 or not html:
                    bundle.unreachable.append({"url": url, "reason": f"http_{status}" if status else "no_response"})
                    continue
                text = _parse_html(html, url)["text"]
                if text:
                    add_item(url, " ".join(text.split())[:20000], "competitor_site", "competitor_site_fetch")
                    cand["ext_ev_ids"].append(bundle.items[-1].ext_ev_id)
    finally:
        if close:
            await close()
    return bundle


def make_market_collector(org_id: str = "", **kwargs: Any) -> Callable[[AuditContext, ValidatorReport], Awaitable[MarketEvidenceBundle]]:
    async def _collect(ctx: AuditContext, report: ValidatorReport) -> MarketEvidenceBundle:
        return await collect_market_evidence(ctx, report, org_id=org_id, **kwargs)

    return _collect
