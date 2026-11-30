"""E-commerce scale rules for Enterprise page packs.

Large stores have far more URLs than any audit can deep-analyse (filters, sort orders,
pagination, variants). This module decides what each URL gets:

- **Inventory**: every discovered URL is counted and grouped by template (free, no fetch).
- **Light check**: HTTP-only fetch, no browser, no AI (pagination 2-5, facet / variant /
  out-of-stock samples, internal search pages, and a per-template sample of the rest).
- **Deep analysis**: the normal crawler + agents (one page credit).

It also trims the heavy, repetitive parts of store pages (reviews, Q&A, product cards,
gallery images, variant lists) before analysis, so one page credit stays one page credit.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple
from urllib.parse import parse_qs, urlparse

from app.crawl.url_frontier import classify_page_type

_PAGINATION_QUERY_RE = re.compile(r"(?:^|&)(?:page|p|pg|paged|pagenum)=(\d+)(?:&|$)", re.I)
_PAGINATION_PATH_RE = re.compile(r"/(?:page|p)/(\d+)/?$", re.I)
_VARIANT_PARAMS = {"variant", "variant_id", "sku", "option", "options", "attribute_pa_color", "attribute_pa_size"}
_SEARCH_PARAMS = {"q", "s", "query", "search", "keyword", "keywords", "term"}
_ACCOUNT_PATH_RE = re.compile(
    r"/(?:account|my-account|login|log-in|signin|sign-in|register|signup|sign-up|wishlist|logout|password|orders)(?:/|$)",
    re.I,
)
_SEARCH_PATH_RE = re.compile(r"/(?:search|catalogsearch|find)(?:/|$)", re.I)
_SLUG_SEGMENT_RE = re.compile(r"^(?:\d+|[a-z0-9]+(?:-[a-z0-9]+){1,}|[a-f0-9]{8,}|[a-z0-9_]{12,})$", re.I)


def pagination_number(url: str) -> Optional[int]:
    """Page number of a paginated listing URL (None when the URL is not paginated)."""
    parsed = urlparse(url)
    m = _PAGINATION_QUERY_RE.search(parsed.query or "")
    if m:
        return int(m.group(1))
    m = _PAGINATION_PATH_RE.search(parsed.path or "")
    if m:
        return int(m.group(1))
    return None


def pagination_root(url: str) -> str:
    """Page-1 URL for a paginated listing (query page param and /page/N removed)."""
    parsed = urlparse(url)
    path = _PAGINATION_PATH_RE.sub("/", parsed.path or "/")
    query = "&".join(
        part for part in (parsed.query or "").split("&")
        if part and part.split("=", 1)[0].lower() not in {"page", "p", "pg", "paged", "pagenum"}
    )
    return f"{parsed.scheme}://{parsed.netloc}{path}" + (f"?{query}" if query else "")


def is_internal_search_url(url: str) -> bool:
    parsed = urlparse(url)
    if _SEARCH_PATH_RE.search(parsed.path or ""):
        return True
    keys = {k.lower() for k in parse_qs(parsed.query or "").keys()}
    return bool(keys & _SEARCH_PARAMS)


def is_account_url(url: str) -> bool:
    return bool(_ACCOUNT_PATH_RE.search(urlparse(url).path or ""))


def is_variant_url(url: str) -> bool:
    parsed = urlparse(url)
    if classify_page_type(parsed.path) != "product" or not parsed.query:
        return False
    keys = {k.lower() for k in parse_qs(parsed.query).keys()}
    return bool(keys & _VARIANT_PARAMS)


def variant_parent(url: str) -> str:
    parsed = urlparse(url)
    return f"{parsed.scheme}://{parsed.netloc}{parsed.path}"


def is_facet_url(url: str) -> bool:
    parsed = urlparse(url)
    if not parsed.query or is_variant_url(url) or is_internal_search_url(url):
        return False
    keys = {k.lower() for k in parse_qs(parsed.query).keys()}
    keys -= {"page", "p", "pg", "paged", "pagenum", "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "gclid", "fbclid"}
    return bool(keys)


def url_template_key(url: str) -> str:
    """Template signature from the URL path: slug/ID segments collapse to '*'.

    /products/blue-running-shoe -> /products/*
    /collections/men/shoes      -> /collections/men/shoes (short words stay, they name categories)
    """
    parsed = urlparse(url)
    segments = [s for s in (parsed.path or "/").split("/") if s]
    if not segments:
        return "/"
    out = []
    for i, seg in enumerate(segments):
        if i == 0:
            out.append(seg.lower())
        elif _SLUG_SEGMENT_RE.match(seg) or i >= 3:
            out.append("*")
        else:
            out.append(seg.lower())
    # Collapse trailing duplicates like /blog/*/* -> /blog/*/*
    return "/" + "/".join(out)


def classify_url_bucket(url: str) -> str:
    """Which treatment a URL gets in e-commerce mode."""
    if is_account_url(url):
        return "account"
    if is_internal_search_url(url):
        return "search"
    n = pagination_number(url)
    if n is not None and n > 1:
        return "pagination"
    if is_variant_url(url):
        return "variant"
    if is_facet_url(url):
        return "facet"
    return "regular"


def deep_crawl_exclusion_reason(url: str) -> Optional[str]:
    """Reason a URL must not use a deep page credit in e-commerce mode (None = allowed)."""
    bucket = classify_url_bucket(url)
    return {
        "account": "ECOM_ACCOUNT_EXCLUDED",
        "search": "ECOM_INTERNAL_SEARCH_LIGHT_ONLY",
        "pagination": "ECOM_PAGINATION_LIGHT_ONLY",
        "variant": "ECOM_VARIANT_LIGHT_ONLY",
    }.get(bucket)


def build_url_inventory(
    discovered_urls: Iterable[str],
    *,
    deep_urls: Iterable[str] = (),
    excluded_urls: Iterable[str] = (),
    pdf_urls: Iterable[str] = (),
    inventory_cap: int = 5000,
    discovery_truncated: bool = False,
) -> Dict[str, Any]:
    """Count every known URL by page type, template and e-commerce bucket (no fetching)."""
    all_urls: List[str] = list(dict.fromkeys(list(discovered_urls) + list(excluded_urls)))
    truncated = discovery_truncated or len(all_urls) > inventory_cap
    counted = all_urls[:inventory_cap]
    by_type: Counter = Counter()
    by_bucket: Counter = Counter()
    by_template: Counter = Counter()
    template_type: Dict[str, str] = {}
    variant_parents: Set[str] = set()
    for u in counted:
        bucket = classify_url_bucket(u)
        by_bucket[bucket] += 1
        if bucket == "variant":
            variant_parents.add(variant_parent(u))
        pt = classify_page_type(urlparse(u).path)
        by_type[pt] += 1
        if bucket == "regular":
            key = url_template_key(u)
            by_template[key] += 1
            template_type.setdefault(key, pt)
    deep_set = set(deep_urls)
    pdfs = list(dict.fromkeys(pdf_urls))
    return {
        "inventory_cap": inventory_cap,
        "urls_inventoried": len(counted),
        "inventory_truncated": truncated,
        "deep_analysed": len(deep_set),
        "by_page_type": dict(by_type.most_common()),
        "by_bucket": dict(by_bucket),
        "templates": [
            {"template": k, "page_type": template_type.get(k, "general"), "url_count": v}
            for k, v in by_template.most_common(50)
        ],
        "template_count": len(by_template),
        "variant_parents": len(variant_parents),
        "pdf_documents": len(pdfs),
        "label": "OBSERVED" if not truncated else "OBSERVED_PARTIAL",
    }


def select_light_check_targets(
    *,
    discovered_urls: Sequence[str],
    excluded_urls: Sequence[str],
    deep_urls: Iterable[str],
    budget: int,
    samples_per_template: int = 0,
    pagination_light_pages: int = 4,
    facet_samples: int = 20,
    variant_samples_per_parent: int = 3,
    search_samples: int = 5,
) -> List[Tuple[str, str]]:
    """Pick (url, reason) pairs for light checks within `budget`.

    Order: pagination 2..(1+N) -> facet samples -> variant samples -> search pages ->
    a round-robin sample across templates of the URLs that were not deep-analysed.
    """
    if budget <= 0:
        return []
    deep = set(deep_urls)
    pool = list(dict.fromkeys(list(discovered_urls) + list(excluded_urls)))
    picked: List[Tuple[str, str]] = []
    seen: Set[str] = set(deep)

    def take(url: str, reason: str) -> bool:
        if len(picked) >= budget:
            return False
        if url in seen:
            return True
        seen.add(url)
        picked.append((url, reason))
        return True

    pag_by_root: Dict[str, List[Tuple[int, str]]] = defaultdict(list)
    facets: List[str] = []
    variants_by_parent: Dict[str, List[str]] = defaultdict(list)
    searches: List[str] = []
    regular: List[str] = []
    for u in pool:
        bucket = classify_url_bucket(u)
        if bucket == "pagination":
            n = pagination_number(u) or 0
            if 2 <= n <= 1 + pagination_light_pages:
                pag_by_root[pagination_root(u)].append((n, u))
        elif bucket == "facet":
            facets.append(u)
        elif bucket == "variant":
            variants_by_parent[variant_parent(u)].append(u)
        elif bucket == "search":
            searches.append(u)
        elif bucket == "regular":
            regular.append(u)

    for root in pag_by_root:
        for _, u in sorted(pag_by_root[root]):
            if not take(u, "pagination"):
                return picked
    for u in facets[:facet_samples]:
        if not take(u, "facet_sample"):
            return picked
    for parent, urls in variants_by_parent.items():
        for u in urls[:variant_samples_per_parent]:
            if not take(u, "variant_sample"):
                return picked
    for u in searches[:search_samples]:
        if not take(u, "search_noindex"):
            return picked

    by_template: Dict[str, List[str]] = defaultdict(list)
    for u in regular:
        if u not in seen:
            by_template[url_template_key(u)].append(u)
    # Templates with the most URLs first; each round takes one URL per template.
    order = sorted(by_template, key=lambda k: len(by_template[k]), reverse=True)
    per_template_cap = samples_per_template if samples_per_template > 0 else None
    taken_per_template: Counter = Counter()
    progressed = True
    while progressed and len(picked) < budget:
        progressed = False
        for key in order:
            bucket = by_template[key]
            if not bucket:
                continue
            if per_template_cap is not None and taken_per_template[key] >= per_template_cap * 10:
                continue
            u = bucket.pop(0)
            if not take(u, "template_sample"):
                return picked
            taken_per_template[key] += 1
            progressed = True
    return picked


# ---------------------------------------------------------------------------
# DOM caps for heavy store-page blocks
# ---------------------------------------------------------------------------
_REVIEW_HINT = re.compile(r"(?:^|[-_ ])(review|reviews|testimonial|rating-item|spr-review|jdgm-rev|yotpo-review)(?:$|[-_ ])", re.I)
_QA_HINT = re.compile(r"(?:^|[-_ ])(question|questions|qa-item|faq-item|answer-item)(?:$|[-_ ])", re.I)
_CARD_HINT = re.compile(r"(?:^|[-_ ])(product-card|product-item|productitem|grid-product|product-tile|product-grid-item|card-product|grid__item)(?:$|[-_ ])", re.I)
_GALLERY_HINT = re.compile(r"(?:^|[-_ ])(product-gallery|product__media|product-media|thumbnail|slide|swiper-slide|gallery-item)(?:$|[-_ ])", re.I)
_VARIANT_HINT = re.compile(r"(?:^|[-_ ])(variant|swatch|option-value)(?:$|[-_ ])", re.I)
_CAROUSEL_HINT = re.compile(r"(?:^|[-_ ])(related|recommend|recommendations|upsell|cross-sell|also-like|recently-viewed)(?:$|[-_ ])", re.I)


def _attr_text(el: Any) -> str:
    try:
        cls = el.get("class") or []
        if isinstance(cls, str):
            cls = [cls]
        return " ".join(list(cls) + [str(el.get("id") or ""), str(el.get("itemprop") or ""), str(el.get("data-section-type") or "")])
    except Exception:
        return ""


def cap_commerce_dom(soup: Any, caps: Any) -> Dict[str, int]:
    """Trim repeated store blocks in place. Returns how many elements were removed per kind.

    Keeps the first N siblings of each repeated block so the page's structure stays
    observable (and the counts are reported), but analysis text stays bounded.
    """
    removed: Counter = Counter()
    if soup is None:
        return {}
    rules = [
        ("reviews", _REVIEW_HINT, int(getattr(caps, "max_reviews", 20))),
        ("qa_items", _QA_HINT, int(getattr(caps, "max_qa_items", 20))),
        ("product_cards", _CARD_HINT, int(getattr(caps, "max_product_cards", 48))),
        ("gallery_images", _GALLERY_HINT, int(getattr(caps, "max_gallery_images", 15))),
        ("variants", _VARIANT_HINT, int(getattr(caps, "max_variants", 10))),
    ]
    try:
        # itemprop=review is the strongest signal; class hints cover common themes.
        for kind, pattern, cap in rules:
            matches = [el for el in soup.find_all(True) if pattern.search(_attr_text(el))]
            match_ids = {id(el) for el in matches}
            if kind == "reviews":
                for el in soup.find_all(attrs={"itemprop": "review"}):
                    if id(el) not in match_ids:
                        matches.append(el)
                        match_ids.add(id(el))
            # Group repeated blocks by parent (identity checks: bs4 Tag equality compares whole
            # subtrees). A container like <section class="reviews"> is a group of one and is kept;
            # its 60 <div class="review"> children form a group and get capped.
            by_parent: Dict[int, List[Any]] = defaultdict(list)
            for el in matches:
                if el.parent is not None:
                    by_parent[id(el.parent)].append(el)
            for siblings in by_parent.values():
                for el in siblings[cap:]:
                    if not getattr(el, "decomposed", False):
                        el.decompose()
                        removed[kind] += 1
        # Recommendation carousels: keep links countable, drop their text.
        for el in [e for e in soup.find_all(True) if _CAROUSEL_HINT.search(_attr_text(e))]:
            if getattr(el, "decomposed", False):
                continue
            links = el.find_all("a", href=True)
            if len(links) >= 4:
                for child in list(el.find_all(True)):
                    if child.name != "a" and not getattr(child, "decomposed", False) and child.find("a") is None:
                        child.string = ""
                removed["carousel_blocks_text_trimmed"] += 1
    except Exception:
        return dict(removed)
    return dict(removed)


def cap_words(text: Optional[str], max_words: int) -> Tuple[Optional[str], bool]:
    """Keep the first `max_words` words of `text`. Returns (text, truncated)."""
    if not text or max_words <= 0:
        return text, False
    parts = text.split()
    if len(parts) <= max_words:
        return text, False
    return " ".join(parts[:max_words]), True


def cap_jsonld(raw_schema: Sequence[Any], max_bytes: int) -> Tuple[List[Any], bool]:
    """Keep JSON-LD blocks until `max_bytes` of serialized JSON."""
    import json

    kept: List[Any] = []
    used = 0
    truncated = False
    for block in raw_schema or []:
        try:
            size = len(json.dumps(block, default=str))
        except Exception:
            size = 0
        if used + size > max_bytes:
            truncated = True
            continue
        used += size
        kept.append(block)
    return kept, truncated
