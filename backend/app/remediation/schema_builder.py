"""
Page-specific structured data built only from what the page itself shows.

Each builder returns (json_ld, None) or (None, reason). A builder never invents a fact: a Product
without a visible price, or an Article without a publication date, is refused with the reason, because
markup that disagrees with the page is a Google structured-data policy violation and misleads AI engines.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence, Tuple
from urllib.parse import urlparse

from bs4 import BeautifulSoup

Result = Tuple[Optional[Dict[str, Any]], Optional[str]]

_WS = re.compile(r"\s+")


def _attr(page: Any, name: str) -> Any:
    if page is None:
        return None
    return page.get(name) if isinstance(page, dict) else getattr(page, name, None)


def _text(node: Any) -> str:
    return _WS.sub(" ", node.get_text(" ", strip=True) if node is not None else "").strip()


def _soup(page: Any) -> Optional[BeautifulSoup]:
    html = _attr(page, "rendered_html") or _attr(page, "raw_html") or _attr(page, "html")
    return BeautifulSoup(html, "html.parser") if html else None


def _meta(soup: BeautifulSoup, *names: str) -> Optional[str]:
    for n in names:
        tag = soup.find("meta", attrs={"property": n}) or soup.find("meta", attrs={"name": n}) \
            or soup.find("meta", attrs={"itemprop": n})
        if tag and tag.get("content"):
            return tag["content"].strip()
    return None


def faq_page(page: Any) -> Result:
    """FAQPage from visible question headings (or <details>/<dt>) and the text that answers them."""
    soup = _soup(page)
    if soup is None:
        return None, "The page HTML was not captured, so its questions cannot be read."
    for tag in soup(["script", "style", "nav", "footer", "header"]):
        tag.decompose()
    pairs: List[Tuple[str, str]] = []
    for d in soup.find_all("details"):
        q = _text(d.find("summary"))
        a = _text(d).replace(q, "", 1).strip()
        if q.endswith("?") and len(a) >= 20:
            pairs.append((q, a))
    for dt in soup.find_all("dt"):
        q, dd = _text(dt), dt.find_next_sibling("dd")
        if q.endswith("?") and dd is not None and len(_text(dd)) >= 20:
            pairs.append((q, _text(dd)))
    for h in soup.find_all(["h2", "h3", "h4", "button"]):
        q = _text(h)
        if not q.endswith("?") or len(q) > 200:
            continue
        parts = []
        for sib in h.find_next_siblings():
            if sib.name in ("h1", "h2", "h3", "h4") or (sib.name == "button" and _text(sib).endswith("?")):
                break
            parts.append(_text(sib))
            if sum(len(p) for p in parts) > 600:
                break
        a = " ".join(p for p in parts if p).strip()
        if len(a) >= 20:
            pairs.append((q, a))
    seen, unique = set(), []
    for q, a in pairs:
        if q.lower() not in seen:
            seen.add(q.lower())
            unique.append((q, a[:1000]))
    if len(unique) < 2:
        return None, "The page does not show at least two visible questions with answers; FAQPage markup must match visible content."
    return {
        "@context": "https://schema.org",
        "@type": "FAQPage",
        "mainEntity": [{"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in unique[:20]],
    }, None


def breadcrumb_list(page: Any, live_urls: Sequence[str], website_url: str) -> Result:
    """BreadcrumbList from the URL hierarchy, using only ancestor pages that exist."""
    url = str(_attr(page, "url") or "")
    p = urlparse(url)
    segments = [s for s in p.path.split("/") if s]
    if not segments:
        return None, "The homepage has no breadcrumb trail."
    origin = f"{p.scheme or 'https'}://{p.netloc or urlparse(website_url).netloc}"
    live = {(urlparse(u).path.rstrip("/") or "/") for u in live_urls}
    items = [{"@type": "ListItem", "position": 1, "name": "Home", "item": origin + "/"}]
    for i in range(1, len(segments)):
        path = "/" + "/".join(segments[:i])
        if path in live:
            items.append({"@type": "ListItem", "position": len(items) + 1,
                          "name": segments[i - 1].replace("-", " ").replace("_", " ").title(), "item": origin + path})
    h1 = (_attr(page, "h1") or [None])[0] or str(_attr(page, "title") or "").split("|")[0].strip()
    if not h1:
        return None, "The page has no H1 or title to name its breadcrumb."
    items.append({"@type": "ListItem", "position": len(items) + 1, "name": h1, "item": origin + p.path})
    return {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": items}, None


def article(page: Any, publisher: str, kind: str = "Article") -> Result:
    soup = _soup(page)
    if soup is None:
        return None, "The page HTML was not captured."
    headline = (_attr(page, "h1") or [None])[0] or _text(soup.find("h1"))
    published = _meta(soup, "article:published_time", "datePublished", "date", "pubdate")
    if not published:
        t = soup.find("time", attrs={"datetime": True})
        published = t["datetime"] if t else None
    if not headline or not published:
        missing = [n for n, v in (("headline (H1)", headline), ("publication date", published)) if not v]
        return None, f"The page does not show its {' and '.join(missing)}; Article markup cannot be built without them."
    data: Dict[str, Any] = {"@context": "https://schema.org", "@type": kind, "headline": headline[:110],
                            "datePublished": published, "mainEntityOfPage": str(_attr(page, "url") or "")}
    modified = _meta(soup, "article:modified_time", "dateModified")
    if modified:
        data["dateModified"] = modified
    author = _meta(soup, "author", "article:author")
    if author:
        data["author"] = {"@type": "Person", "name": author}
    image = _meta(soup, "og:image")
    if image:
        data["image"] = image
    if publisher:
        data["publisher"] = {"@type": "Organization", "name": publisher}
    return data, None


def product(page: Any, brand: str) -> Result:
    soup = _soup(page)
    if soup is None:
        return None, "The page HTML was not captured."
    name = (_attr(page, "h1") or [None])[0] or _text(soup.find("h1"))
    price = _meta(soup, "product:price:amount", "og:price:amount", "price")
    currency = _meta(soup, "product:price:currency", "og:price:currency", "priceCurrency")
    if not price:
        el = soup.find(attrs={"itemprop": "price"})
        price = (el.get("content") or _text(el)) if el else None
    if price:
        price = re.sub(r"[^\d.]", "", price.replace(",", "")) or None
    if not (name and price and currency):
        missing = [n for n, v in (("product name", name), ("price", price), ("currency", currency)) if not v]
        return None, (f"The page markup does not state the {', '.join(missing)}. Product structured data must match "
                      "the visible offer, so add these to the page (or its product meta tags) first.")
    data: Dict[str, Any] = {
        "@context": "https://schema.org", "@type": "Product", "name": name,
        "offers": {"@type": "Offer", "price": price, "priceCurrency": currency.upper(),
                   "url": str(_attr(page, "url") or "")},
    }
    avail = _meta(soup, "product:availability", "og:availability", "availability")
    if avail:
        data["offers"]["availability"] = ("https://schema.org/InStock" if "in" in avail.lower() and "out" not in avail.lower()
                                          else "https://schema.org/OutOfStock")
    desc = _attr(page, "meta_description") or _meta(soup, "description", "og:description")
    if desc:
        data["description"] = desc
    image = _meta(soup, "og:image")
    if image:
        data["image"] = image
    if brand:
        data["brand"] = {"@type": "Brand", "name": brand}
    return data, None


def build(schema_type: str, page: Any, *, brand: str, website_url: str, live_urls: Sequence[str]) -> Result:
    if page is None:
        return None, "The affected page was not in the crawl, so its content cannot be read."
    if schema_type == "FAQPage":
        return faq_page(page)
    if schema_type == "BreadcrumbList":
        return breadcrumb_list(page, live_urls, website_url)
    if schema_type in ("Article", "BlogPosting", "NewsArticle"):
        return article(page, brand, schema_type)
    if schema_type in ("Product", "Offer"):
        return product(page, brand)
    return None, None  # not supported here: caller explains
