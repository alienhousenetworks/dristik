"""URL normalization, page roles, and the crawl frontier.

These functions are the crawler's own URL rules. The crawler calls them so
there is one implementation of normalization and role ordering.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
import re
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple
from urllib.parse import urldefrag, urljoin, urlparse


class UrlCrawlState(str, Enum):
    """Explicit lifecycle status for every discoverable URL in an audit."""
    DISCOVERED = "DISCOVERED"
    QUEUED = "QUEUED"
    FETCHED = "FETCHED"
    RENDERED = "RENDERED"
    PARSED = "PARSED"
    ANALYZED = "ANALYZED"
    BLOCKED = "BLOCKED"
    TIMEOUT = "TIMEOUT"
    HTTP_ERROR = "HTTP_ERROR"
    ROBOTS_DENIED = "ROBOTS_DENIED"
    RENDER_FAILED = "RENDER_FAILED"
    PARSE_FAILED = "PARSE_FAILED"
    DUPLICATE = "DUPLICATE"
    EXCLUDED = "EXCLUDED"


def classify_page_type(path: str) -> str:
    p = path.lower().strip("/")
    if not p or p == "":
        return "homepage"
    segments = [seg for seg in p.split("/") if seg]
    first = segments[0] if segments else ""

    if any(k in p for k in ["privacy", "terms", "legal", "cookie", "gdpr", "compliance"]):
        return "legal"
    if any(k in p for k in ["checkout", "order/pay", "onepage"]) or first in ("checkouts", "checkout"):
        return "checkout"
    if first in ("cart", "basket", "bag") or p.endswith(("/cart", "/cart.php", "/basket", "/bag")):
        return "cart"
    if any(k in p for k in ["shipping", "returns", "return-policy", "refund", "warranty", "delivery-policy", "exchange-policy"]):
        return "policy"
    if first in ("search", "find") or p.endswith("/search"):
        return "search"
    if any(k in p for k in ["faq", "frequently-asked"]):
        return "faq"
    # Collection-scoped PDP (e.g. /collections/shoes/products/runner) is a product page
    if "/products/" in f"/{p}/" or "/product/" in f"/{p}/" or first in ("products", "product", "p", "dp", "item", "sku"):
        return "product"
    if any(f"/{k}/" in f"/{p}/" or p == k for k in ("collections", "collection", "categories", "category", "product-category", "product-tag", "shop", "store", "c")):
        return "collection"
    if any(k in p for k in ["blog", "news", "articles", "posts", "insights", "resources"]):
        return "blog"
    if any(k in p for k in ["pricing", "price", "plans", "tier", "subscription", "cost"]):
        return "pricing"
    if any(k in p for k in ["docs", "documentation", "guide", "learn", "developer"]):
        return "docs"
    if any(k in p for k in ["contact", "support", "help", "sales", "demo"]):
        return "contact"
    if any(k in p for k in ["features", "product", "solutions", "platform", "integrations", "services"]):
        return "product"
    if any(k in p for k in ["about", "team", "story", "mission", "leadership", "careers"]):
        return "about"
    return "general"


def url_role(url: str) -> str:
    """Role slot used to keep a short crawl representative."""
    parsed = urlparse(url)
    ptype = classify_page_type(parsed.path)
    if ptype == "homepage":
        return "homepage"
    if ptype in ("product", "collection"):
        return "commercial"
    if ptype in ("pricing", "contact", "cart", "checkout"):
        return "high_intent"
    if ptype in ("about", "policy", "faq"):
        return "proof"
    return "other"


def page_priority(url: str) -> int:
    parsed = urlparse(url)
    ptype = classify_page_type(parsed.path)
    weights = {
        "homepage": 100,
        "pricing": 95,
        "collection": 90,
        "product": 85,
        "cart": 84,
        "checkout": 83,
        "policy": 82,
        "about": 80,
        "faq": 78,
        "contact": 75,
        "search": 72,
        "docs": 70,
        "blog": 55,
        "legal": 45,
        "general": 40,
    }
    return weights.get(ptype, 30)


@dataclass
class EcommerceAllocationPolicy:
    """Single configurable allocation policy scaling archetype slots to max_pages.

    Supports three site compositions:
    - `non_commerce`: returns empty dict (existing B2B/general frontier runs unchanged).
    - `pure_commerce`: prioritizes Home, Collections, diverse PDPs, Cart, Checkout, Policies, FAQ, Search, About.
    - `hybrid`: splits slots between core website sections (Home, Services/Pricing, About, Blog/Docs, Contact)
      and e-commerce store sections (Collections, PDPs, Cart, Checkout, Policies) so neither side starves.
    """

    max_pages: int = 25
    site_composition: str = "pure_commerce"

    def archetype_quotas(self) -> Dict[str, int]:
        budget = max(1, int(self.max_pages or 25))
        if self.site_composition == "non_commerce":
            return {}

        if self.site_composition == "hybrid":
            if budget <= 10:
                base = [
                    ("homepage", 1), ("product", 2), ("collection", 1), ("pricing", 1),
                    ("cart", 1), ("policy", 1), ("about", 1), ("blog", 1), ("contact", 1),
                ]
            elif budget <= 25:
                base = [
                    ("homepage", 1), ("collection", 2), ("product", 5), ("cart", 1),
                    ("checkout", 1), ("policy", 2), ("pricing", 1), ("docs", 2),
                    ("blog", 2), ("about", 1), ("contact", 1), ("faq", 1), ("search", 1),
                ]
            else:
                pdp_quota = min(20, max(6, int(budget * 0.28)))
                col_quota = min(8, max(3, int(budget * 0.12)))
                base = [
                    ("homepage", 1), ("collection", col_quota), ("product", pdp_quota),
                    ("cart", 1), ("checkout", 1), ("policy", 2), ("faq", 1), ("search", 1),
                    ("pricing", 2), ("docs", 3), ("blog", 3), ("about", 1), ("contact", 1),
                ]
        else:
            # pure_commerce
            if budget <= 10:
                base = [
                    ("homepage", 1), ("collection", 2), ("product", 3), ("cart", 1),
                    ("policy", 1), ("checkout", 1), ("about", 1),
                ]
            elif budget <= 25:
                base = [
                    ("homepage", 1), ("collection", 4), ("product", 9), ("cart", 1),
                    ("checkout", 1), ("policy", 2), ("faq", 1), ("search", 1),
                    ("about", 1), ("blog", 1),
                ]
            else:
                pdp_quota = min(30, max(10, int(budget * 0.40)))
                col_quota = min(10, max(5, int(budget * 0.16)))
                base = [
                    ("homepage", 1), ("collection", col_quota), ("product", pdp_quota),
                    ("cart", 1), ("checkout", 1), ("policy", 3), ("faq", 1), ("search", 1),
                    ("about", 1), ("contact", 1), ("blog", 2),
                ]

        # Enforce hard feasibility: total reserved slots NEVER exceed max_pages
        quotas: Dict[str, int] = {}
        remaining = budget
        for archetype, want in base:
            if remaining <= 0:
                break
            take = min(want, remaining)
            if take > 0:
                quotas[archetype] = take
                remaining -= take
        return quotas

    def coverage_limitations(self, crawled_pages: Sequence[Any]) -> List[str]:
        """Report archetypes that could not be sampled due to budget or discovery limits."""
        quotas = self.archetype_quotas()
        if not quotas:
            return []
        observed: Dict[str, int] = {}
        for page in crawled_pages or ():
            u = getattr(page, "url", "") or (page.get("url", "") if isinstance(page, dict) else "")
            pt = classify_page_type(urlparse(u).path)
            observed[pt] = observed.get(pt, 0) + 1
        limitations: List[str] = []
        for archetype, target in quotas.items():
            got = observed.get(archetype, 0)
            if got < target:
                limitations.append(
                    f"Archetype '{archetype}' sampled {got}/{target} target page(s) within max_pages={self.max_pages}."
                )
        return limitations


class ProductSampleStratifier:
    """Stratifies PDP sampling across 6 product characteristics rather than URL prefix alone.

    Dimensions tracked:
    - category: distinct collection/category path or slug family
    - variants: size/color/configuration options
    - availability: in_stock vs out_of_stock vs preorder
    - pricing: discounted/sale vs regular vs premium
    - trust: customer reviews/ratings present vs unreviewed
    - content: rich description (>=150 words) vs thin (<80 words)
    """

    DIMENSIONS = ("category", "variants", "availability", "pricing", "trust", "content")

    @classmethod
    def extract_page_traits(cls, page: Any) -> Dict[str, str]:
        u = str(getattr(page, "url", "") or (page.get("url", "") if isinstance(page, dict) else ""))
        html = str(getattr(page, "raw_html", "") or (page.get("raw_html", "") if isinstance(page, dict) else ""))
        body = str(getattr(page, "body_text", "") or (page.get("body_text", "") if isinstance(page, dict) else ""))
        low = f"{html[:15000]} {body[:5000]}".lower()

        # Category / slug bucket
        segs = [s for s in urlparse(u).path.strip("/").split("/") if s]
        cat_bucket = segs[1] if len(segs) >= 3 and segs[0] in ("collections", "categories", "category", "shop") else (segs[-1].split("-")[0] if segs else "root")

        has_variants = bool(re.search(r"(?:variant|swatch|select\s+size|select\s+color|choose\s+an\s+option|attribute_pa_)", low))
        if any(k in low for k in ("out of stock", "sold out", "currently unavailable", "outofstock")):
            avail = "out_of_stock"
        elif any(k in low for k in ("pre-order", "preorder", "coming soon")):
            avail = "preorder"
        else:
            avail = "in_stock"

        if any(k in low for k in ("compare-at", "was $", "save ", "% off", "sale price", "discounted")):
            pricing = "discounted"
        else:
            pricing = "regular"

        trust = "reviewed" if re.search(r"(?:customer\s+reviews?|verified\s+buyer|aggregaterating|\d\.\d\s*(?:/\s*5|stars))", low) else "unreviewed"
        wc = len(body.split()) if body else len(re.sub(r"<[^>]+>", " ", html).split())
        content = "rich" if wc >= 150 else ("thin" if wc < 80 else "standard")

        return {
            "category": cat_bucket,
            "variants": "multi_variant" if has_variants else "single_sku",
            "availability": avail,
            "pricing": pricing,
            "trust": trust,
            "content": content,
        }

    @classmethod
    def coverage_matrix(cls, crawled_pages: Sequence[Any]) -> Dict[str, List[str]]:
        matrix: Dict[str, Set[str]] = {d: set() for d in cls.DIMENSIONS}
        for page in crawled_pages or ():
            u = str(getattr(page, "url", "") or (page.get("url", "") if isinstance(page, dict) else ""))
            if classify_page_type(urlparse(u).path) != "product":
                continue
            traits = cls.extract_page_traits(page)
            for dim, val in traits.items():
                matrix[dim].add(val)
        return {dim: sorted(vals) for dim, vals in matrix.items()}

    @classmethod
    def score_candidate_diversity(
        cls,
        url: str,
        seen_categories: Set[str],
        coverage: Dict[str, List[str]],
        hint_text: str = "",
    ) -> int:
        """Higher score favors PDPs from unseen categories/slug families and uncovered traits."""
        score = 0
        segs = [s for s in urlparse(url).path.strip("/").split("/") if s]
        slug = segs[-1].lower() if segs else ""
        family = segs[1].lower() if len(segs) >= 3 and segs[0] in ("collections", "categories", "shop") else (slug.split("-")[0] if slug else "")
        if family and family not in seen_categories:
            score += 40
        low_hint = f"{url} {hint_text}".lower()
        if "out_of_stock" not in coverage.get("availability", []) and any(k in low_hint for k in ("sold-out", "out-of-stock", "clearance")):
            score += 20
        if "discounted" not in coverage.get("pricing", []) and any(k in low_hint for k in ("sale", "deal", "discount", "outlet")):
            score += 15
        if "multi_variant" not in coverage.get("variants", []) and any(k in low_hint for k in ("variant=", "size", "color", "shirt", "shoe", "jacket")):
            score += 15
        if "single_sku" not in coverage.get("variants", []) and any(k in low_hint for k in ("accessory", "bag", "cap", "gift", "card")):
            score += 10
        return score


def order_for_roles(
    urls: List[str],
    crawled_pages: List[Any],
    *,
    max_pages: Optional[int] = None,
    site_composition: str = "non_commerce",
    site_type: Optional[str] = None,
) -> List[str]:
    """
    Fill unfilled roles before spending the remaining budget on the priority queue.

    - For `non_commerce` sites: preserves the exact existing B2B/general role ordering
      (Homepage, primary commercial, high-intent, second commercial, proof).
    - For `pure_commerce` and `hybrid` sites: enforces `EcommerceAllocationPolicy`
      quotas scaled to `max_pages` and uses `ProductSampleStratifier` so PDPs are
      diversified across categories/traits and never starve collections, cart, checkout,
      policies, or core non-store pages.
    """
    effective_comp = site_composition
    if effective_comp == "non_commerce" and site_type:
        st_low = site_type.lower()
        if "hybrid" in st_low:
            effective_comp = "hybrid"
        elif any(k in st_low for k in ("ecommerce", "e-commerce", "d2c", "dtc", "shop", "store", "retail", "marketplace", "subscription", "b2b_commerce", "digital_product")):
            effective_comp = "pure_commerce"

    if effective_comp in ("pure_commerce", "hybrid"):
        policy = EcommerceAllocationPolicy(
            max_pages=max_pages or max(25, len(crawled_pages) + len(urls)),
            site_composition=effective_comp,
        )
        quotas = policy.archetype_quotas()
        crawled_counts: Dict[str, int] = {}
        seen_pdp_families: Set[str] = set()
        for page in crawled_pages:
            u = getattr(page, "url", "") or (page.get("url", "") if isinstance(page, dict) else "")
            pt = classify_page_type(urlparse(u).path)
            crawled_counts[pt] = crawled_counts.get(pt, 0) + 1
            if pt == "product":
                segs = [s for s in urlparse(u).path.strip("/").split("/") if s]
                fam = segs[1].lower() if len(segs) >= 3 and segs[0] in ("collections", "categories", "shop") else (segs[-1].split("-")[0].lower() if segs else "")
                if fam:
                    seen_pdp_families.add(fam)

        cov_matrix = ProductSampleStratifier.coverage_matrix(crawled_pages)

        # Reserve slots for every archetype that has remaining quota
        remaining = list(urls)
        slot_bonus: Dict[str, int] = {}
        priority_order = [
            "homepage", "collection", "cart", "checkout", "policy",
            "pricing", "product", "faq", "search", "about", "contact", "docs", "blog",
        ]
        tier_base = 10000
        for idx, archetype in enumerate(priority_order):
            quota = quotas.get(archetype, 0)
            needed = max(0, quota - crawled_counts.get(archetype, 0))
            if needed <= 0:
                continue
            candidates = [u for u in remaining if classify_page_type(urlparse(u).path) == archetype]
            if not candidates:
                continue
            if archetype == "product":
                # Diversify across unseen categories/slug families and uncovered traits
                chosen_list: List[str] = []
                local_seen = set(seen_pdp_families)
                pool = list(candidates)
                for _ in range(min(needed, len(pool))):
                    best = max(
                        pool,
                        key=lambda u: ProductSampleStratifier.score_candidate_diversity(u, local_seen, cov_matrix),
                    )
                    chosen_list.append(best)
                    pool.remove(best)
                    segs = [s for s in urlparse(best).path.strip("/").split("/") if s]
                    fam = segs[1].lower() if len(segs) >= 3 and segs[0] in ("collections", "categories", "shop") else (segs[-1].split("-")[0].lower() if segs else "")
                    if fam:
                        local_seen.add(fam)
            else:
                chosen_list = candidates[:needed]

            bonus = tier_base - idx * 500
            for rank_offset, chosen in enumerate(chosen_list):
                slot_bonus[chosen] = bonus - rank_offset
                if chosen in remaining:
                    remaining.remove(chosen)

        # Soft-demote overflow PDPs when other non-PDP archetypes still exist in remaining
        pdp_quota = quotas.get("product", 5)
        pdp_already = crawled_counts.get("product", 0)

        def _commerce_rank(url: str) -> int:
            if url in slot_bonus:
                return slot_bonus[url] + page_priority(url)
            pt = classify_page_type(urlparse(url).path)
            base = page_priority(url)
            if pt == "product" and pdp_already >= pdp_quota:
                return base - 50
            return base

        return sorted(urls, key=_commerce_rank, reverse=True)

    # --- Existing non-commerce role ordering (100% preserved) ---
    commercial_count = 0
    filled = set()
    for page in crawled_pages:
        role = url_role(getattr(page, "url", "") or "")
        if role == "commercial":
            commercial_count += 1
            filled.add("commercial")
            if commercial_count >= 2:
                filled.add("secondary_commercial")
        elif role != "other":
            filled.add(role)

    # Slot bonuses are 1000 apart. page_priority is at most 100, so a reserved
    # role stays ahead of every later role and of the unreserved remainder.
    open_slots = []
    if "homepage" not in filled:
        open_slots.append(("homepage", 5000))
    if "commercial" not in filled:
        open_slots.append(("commercial", 4000))
    if "high_intent" not in filled:
        open_slots.append(("high_intent", 3000))
    if "secondary_commercial" not in filled:
        open_slots.append(("commercial", 2000))
    if "proof" not in filled:
        open_slots.append(("proof", 1000))

    remaining = list(urls)
    slot_bonus = {}
    for role, bonus in open_slots:
        candidates = [url for url in remaining if url_role(url) == role]
        if not candidates:
            continue
        # Equal priority keeps the earlier discovered URL.
        chosen = sorted(candidates, key=page_priority, reverse=True)[0]
        slot_bonus[chosen] = bonus
        remaining.remove(chosen)

    def rank(url: str) -> int:
        return slot_bonus.get(url, 0) + page_priority(url)

    return sorted(urls, key=rank, reverse=True)


def normalize_url(raw_url: str, base_domain: str, base_origin: str) -> Optional[str]:
    if not raw_url or raw_url.startswith(("javascript:", "mailto:", "tel:", "#", "data:")):
        return None
    joined = urljoin(base_origin, raw_url)
    clean_url, _ = urldefrag(joined)
    parsed = urlparse(clean_url)
    if parsed.scheme.lower() not in ["http", "https"]:
        return None

    netloc = parsed.netloc.lower()
    if ":" in netloc:
        parts = netloc.split(":", 1)
        if (parsed.scheme.lower() == "http" and parts[1] == "80") or (parsed.scheme.lower() == "https" and parts[1] == "443"):
            netloc = parts[0]

    def _host(value: str) -> str:
        host = (value or "").lower().split(":")[0]
        return host[4:] if host.startswith("www.") else host

    base_dom = _host(base_domain)
    if _host(netloc) != base_dom and not _host(netloc).endswith("." + base_dom):
        return None

    path = parsed.path
    if path.endswith(("/index.html", "/index.htm", "/index.php")):
        path = path.rsplit("/", 1)[0]

    path = path.rstrip("/")

    query = parsed.query
    if query:
        tracking_prefixes = (
            "utm_", "fbclid", "gclid", "gclsrc", "dclid", "msclkid", "ref",
            "mc_cid", "mc_eid", "srsltid", "pr_prod_strat", "pr_rec_id",
            "pr_rec_pid", "pr_ref_pid", "pr_seq", "oseid", "shpxid", "_pos", "_sid", "_ss",
        )
        filtered_params = []
        for param in query.split("&"):
            k = param.split("=")[0].lower()
            # Never strip locale/currency or product variant params before SEO evaluation
            if not any(k == p or k.startswith(p) for p in tracking_prefixes):
                filtered_params.append(param)
        query = "&".join(filtered_params)

    normalized = f"{parsed.scheme.lower()}://{netloc}{path}"
    if query:
        normalized += f"?{query}"
    return normalized


class UrlFrontier:
    """Normalized, de-duplicated URL queue with explicit discovery & sampling state tracking."""

    def __init__(self, base_domain: str, base_origin: str):
        self.base_domain = base_domain
        self.base_origin = base_origin
        self._seen: set[str] = set()
        self.url_states: Dict[str, UrlCrawlState] = {}
        self.discovered_urls: Set[str] = set()
        self.crawled_urls: Set[str] = set()
        self.failed_urls: Dict[str, str] = {}
        self.excluded_urls: Set[str] = set()
        self.exclusion_reasons: Dict[str, str] = {}
        self.url_depths: Dict[str, int] = {}
        self.in_links_counts: Dict[str, int] = {}
        self.original_observed_urls: Dict[str, str] = {}

    def normalize(self, raw_url: str) -> Optional[str]:
        return normalize_url(raw_url, self.base_domain, self.base_origin)

    def record_in_link(self, target_url: str) -> None:
        norm = self.normalize(target_url) or target_url
        self.in_links_counts[norm] = self.in_links_counts.get(norm, 0) + 1

    def record_exclusion(self, url: str, reason: str) -> None:
        norm = self.normalize(url) or url
        self.excluded_urls.add(norm)
        self.exclusion_reasons[norm] = reason
        self.url_states[norm] = UrlCrawlState.EXCLUDED

    def admit(self, raw_url: str, depth: int = 0) -> Optional[str]:
        """Return the normalized URL the first time it is admitted."""
        normalized = self.normalize(raw_url)
        if not normalized:
            return None
        self.original_observed_urls.setdefault(normalized, raw_url)
        self.discovered_urls.add(normalized)
        if normalized not in self.url_depths or depth < self.url_depths[normalized]:
            self.url_depths[normalized] = depth
        if normalized in self._seen:
            self.url_states[normalized] = UrlCrawlState.DUPLICATE
            return None
        self._seen.add(normalized)
        self.url_states[normalized] = UrlCrawlState.QUEUED
        return normalized

    def mark_state(self, url: str, state: UrlCrawlState, error: Optional[str] = None) -> None:
        """Track explicit transition through the crawl state machine."""
        normalized = self.normalize(url) or url
        self.url_states[normalized] = state
        if state in (UrlCrawlState.FETCHED, UrlCrawlState.RENDERED, UrlCrawlState.PARSED, UrlCrawlState.ANALYZED):
            self.crawled_urls.add(normalized)
        elif state in (UrlCrawlState.BLOCKED, UrlCrawlState.TIMEOUT, UrlCrawlState.HTTP_ERROR, UrlCrawlState.ROBOTS_DENIED, UrlCrawlState.RENDER_FAILED, UrlCrawlState.PARSE_FAILED):
            if error:
                self.failed_urls[normalized] = error

    def get_coverage_summary(self) -> Dict[str, Any]:
        """Return honest coverage metrics distinguishing discovered URLs from crawled sample."""
        disc = len(self.discovered_urls)
        crawled = len(self.crawled_urls)
        scope = "EXHAUSTIVE" if disc > 0 and crawled >= disc else "REPRESENTATIVE" if crawled > 0 else "EMPTY"
        pct = round((crawled / disc) * 100, 1) if disc > 0 else 0.0
        return {
            "discovered_count": disc,
            "inspected_count": crawled,
            "failed_count": len(self.failed_urls),
            "coverage_percentage": pct,
            "sampling_scope": scope,
            "is_representative_sample": disc > crawled,
            "sampling_note": f"Sampled {crawled} of {disc} discovered URLs ({pct}% coverage; {scope} scope)" if disc > crawled else f"Inspected all {crawled} discovered URLs ({scope} scope)",
        }

    def order(self, urls: List[str], crawled_pages: List[Any]) -> List[str]:
        return order_for_roles(urls, crawled_pages)

    def export_technical_inventory_csv(self, crawled_pages: List[Any]) -> str:
        """Stream an enterprise technical inventory CSV containing all crawled and discovered URLs."""
        import csv
        import io

        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow([
            "URL",
            "Crawl State",
            "Page Role",
            "HTTP Status",
            "Title",
            "Title Length",
            "Meta Description",
            "H1 Count",
            "First H1",
            "Canonical",
            "Indexable",
            "Discovered At",
        ])

        page_by_url = {getattr(p, "url", ""): p for p in crawled_pages if getattr(p, "url", None)}

        # Process crawled pages first, then queued/uninspected discovered URLs
        all_urls = list(dict.fromkeys(list(page_by_url.keys()) + list(self.discovered_urls)))

        for u in all_urls:
            p = page_by_url.get(u)
            state = self.url_states.get(u, UrlCrawlState.DISCOVERED).value
            role = url_role(u)
            if p:
                status = getattr(p, "status_code", 200) or 200
                title = getattr(p, "title", "") or ""
                desc = getattr(p, "meta_description", "") or ""
                h1s = getattr(p, "h1_tags", []) or []
                h1_count = len(h1s)
                first_h1 = h1s[0] if h1s else ""
                canonical = getattr(p, "canonical_url", "") or ""
                indexable = getattr(p, "is_indexable", True)
                discovered = getattr(p, "discovered_at", "") or ""
            else:
                status = 0
                title = ""
                desc = ""
                h1_count = 0
                first_h1 = ""
                canonical = ""
                indexable = True
                discovered = ""

            writer.writerow([
                u,
                state,
                role,
                status,
                title,
                len(title),
                desc,
                h1_count,
                first_h1,
                canonical,
                indexable,
                discovered,
            ])

        return output.getvalue()
