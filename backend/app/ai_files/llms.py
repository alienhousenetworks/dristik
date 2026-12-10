"""llms.txt and llms-full.txt generation with reviewable page selection.

Every crawled page becomes a candidate with a score and, when it is left out, the reasons. Nothing is
invented: titles and descriptions come from the page itself (or the customer's override), and the
header comes from the approved Brand Knowledge profile when there is one.

Score (0-100) = 35% business importance (page type) + 25% content quality + 15% relevance to the
brand's products and services + 10% freshness (sitemap lastmod) + 15% AI citation history. A signal
that was not measured contributes its neutral midpoint and is reported as not measured.

Format follows https://llmstxt.org: H1 name, blockquote summary, then H2 sections of
``- [Title](url): description`` links; an ``## Optional`` section holds links that can be skipped.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple
from urllib.parse import urlsplit

from app.agent_pages.service import url_key
from app.crawl.robots import evaluate_robots

TYPE_WEIGHT = {"home": 100, "pricing": 92, "product": 88, "service": 88, "docs": 78, "faq": 76, "about": 66,
               "case_study": 62, "resource": 56, "article": 46, "category": 40, "contact": 40, "careers": 18,
               "legal": 10, "other": 30}
SECTION = {"home": "Overview", "pricing": "Pricing", "product": "Products", "service": "Services", "docs": "Documentation",
           "faq": "FAQ", "about": "Company", "case_study": "Customers", "contact": "Company", "resource": "Resources",
           "article": "Resources", "category": "Products", "careers": "Company", "legal": "Policies", "other": "Pages"}
SECTION_ORDER = ["Overview", "Products", "Services", "Pricing", "Documentation", "FAQ", "Customers", "Company",
                 "Resources", "Pages", "Policies"]
REASONS = {
    "http_error": "Did not return 200 when crawled.",
    "parameterised": "URL has query parameters (a variant of another page).",
    "duplicate": "Duplicate of a page already selected (same URL or same title and description).",
    "canonicalised": "Its canonical tag points to a different URL.",
    "noindex": "Marked noindex.",
    "private": "Account, cart, checkout, admin or login page.",
    "sensitive": "Contains what looks like personal data or credentials.",
    "thin": "Too little content to be useful.",
    "irrelevant": "Utility page (tag, author, pagination, search, thank-you, feed).",
    "blocked_for_ai_search": "The robots policy stops AI search crawlers from fetching it.",
    "low_rank": "Below the link limit for llms.txt.",
    "excluded_by_you": "You excluded it.",
}

_PRIVATE = re.compile(r"/(login|log-in|signin|sign-in|signup|sign-up|register|logout|account|my-account|profile|"
                      r"cart|basket|checkout|order|orders|wishlist|admin|wp-admin|wp-login|dashboard|user|users|"
                      r"password|reset|auth|oauth|preview|staging|internal|unsubscribe|confirm|verify)(/|$|\.)", re.I)
_IRRELEVANT = re.compile(r"/(tag|tags|author|authors|page/\d+|feed|rss|search|thank-you|thanks|404|wp-json|"
                         r"cdn-cgi|amp)(/|$)|\.(xml|json|pdf|jpg|png|zip)$", re.I)
_SECRET = re.compile(r"(?:sk|pk|rk)_(?:live|test)_[A-Za-z0-9]{12,}|AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{30,}|"
                     r"xox[abp]-[A-Za-z0-9-]{10,}|-----BEGIN [A-Z ]*PRIVATE KEY-----|\b\d{3}-\d{2}-\d{4}\b")
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_TYPE_RULES: List[Tuple[str, re.Pattern]] = [
    ("pricing", re.compile(r"/(pricing|prices|plans|plan|cost|quote)(/|$)", re.I)),
    ("docs", re.compile(r"/(docs|documentation|developers?|api|guide|guides|help|support|kb|knowledge-base|manual|reference)(/|$)", re.I)),
    ("faq", re.compile(r"/(faq|faqs|questions)(/|$)", re.I)),
    ("product", re.compile(r"/(products?|shop|store|collections?|features?|platform|solutions?|integrations?)(/|$)", re.I)),
    ("service", re.compile(r"/(services?|what-we-do|offerings?|consulting|treatments?)(/|$)", re.I)),
    ("case_study", re.compile(r"/(case-studies|case-study|customers|success-stories|testimonials|reviews)(/|$)", re.I)),
    ("about", re.compile(r"/(about|about-us|company|team|who-we-are|mission|press|newsroom)(/|$)", re.I)),
    ("contact", re.compile(r"/(contact|contact-us|locations?|support/contact)(/|$)", re.I)),
    ("careers", re.compile(r"/(careers|jobs|hiring)(/|$)", re.I)),
    ("legal", re.compile(r"/(privacy|terms|legal|cookies?|gdpr|imprint|disclaimer|accessibility|security)([-/]|$)", re.I)),
    ("resource", re.compile(r"/(resources?|whitepapers?|ebooks?|webinars?|reports?|research|glossary|learn)(/|$)", re.I)),
    ("article", re.compile(r"/(blog|news|articles?|insights|posts?|stories)(/|$)", re.I)),
    ("category", re.compile(r"/(category|categories)(/|$)", re.I)),
]
_SCHEMA_TYPES = {"product": "product", "offer": "product", "service": "service", "faqpage": "faq", "article": "article",
                 "blogposting": "article", "newsarticle": "article", "techarticle": "docs", "aboutpage": "about",
                 "contactpage": "contact", "howto": "docs"}


def _g(obj: Any, key: str, default: Any = None) -> Any:
    return obj.get(key, default) if isinstance(obj, dict) else getattr(obj, key, default)


def classify(url: str, page: Any = None) -> str:
    path = urlsplit(url).path or "/"
    if path in ("", "/") or re.fullmatch(r"/(index\.html?|home|[a-z]{2}(-[a-z]{2})?/?)", path, re.I):
        return "home"
    for t in (_g(page, "schema_types") or []) if page is not None else []:
        mapped = _SCHEMA_TYPES.get(str(t).lower())
        if mapped:
            return mapped
    for name, rx in _TYPE_RULES:
        if rx.search(path):
            return name
    pt = str(_g(page, "page_type") or "").lower() if page is not None else ""
    for key in ("pricing", "product", "service", "faq", "about", "contact", "docs", "article", "blog", "legal"):
        if key in pt:
            return "article" if key == "blog" else key
    return "other"


def _clean(text: Optional[str], limit: int) -> str:
    t = re.sub(r"\s+", " ", str(text or "")).strip()
    t = t.replace("[", "(").replace("]", ")")
    return t if len(t) <= limit else t[: limit - 1].rsplit(" ", 1)[0] + "…"


def _first_sentence(text: Optional[str]) -> str:
    t = re.sub(r"\s+", " ", str(text or "")).strip()
    m = re.match(r"(.{40,220}?[.!?])(\s|$)", t)
    return m.group(1) if m else t[:200]


def _words(text: str) -> set:
    return {w for w in re.findall(r"[a-z0-9]{4,}", (text or "").lower())}


def _days_since(iso: Optional[str]) -> Optional[float]:
    if not iso:
        return None
    try:
        dt = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
        dt = dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        return max(0.0, (datetime.now(timezone.utc) - dt).total_seconds() / 86400)
    except ValueError:
        return None


def score_page(page: Any, ptype: str, *, brand_terms: set, lastmod: Optional[str], citations: int) -> Dict[str, Any]:
    wc = int(_g(page, "word_count") or 0)
    quality = min(1.0, wc / 800) * 45
    quality += 15 if _g(page, "title") else 0
    quality += 15 if _g(page, "meta_description") else 0
    quality += 10 if _g(page, "h1") else 0
    quality += 15 if (_g(page, "schema_types") or []) else 0
    text = " ".join([str(_g(page, "title") or ""), " ".join(_g(page, "h1") or []), str(_g(page, "meta_description") or "")])
    if brand_terms:
        overlap = len(_words(text) & brand_terms)
        relevance: Optional[float] = min(100.0, overlap * 25.0)
    else:
        relevance = None
    age = _days_since(lastmod)
    freshness: Optional[float] = None if age is None else (100.0 if age <= 90 else 70.0 if age <= 365 else 40.0 if age <= 730 else 15.0)
    cite = min(100.0, citations * 34.0)
    total = (0.35 * TYPE_WEIGHT.get(ptype, 30) + 0.25 * quality + 0.15 * (50.0 if relevance is None else relevance)
             + 0.10 * (50.0 if freshness is None else freshness) + 0.15 * cite)
    return {"importance": TYPE_WEIGHT.get(ptype, 30), "quality": round(quality), "relevance": None if relevance is None else round(relevance),
            "freshness": None if freshness is None else round(freshness), "lastmod": lastmod, "citations": citations,
            "total": round(total, 1)}


def _exclusions(page: Any, url: str, ptype: str, own_hosts: set) -> List[str]:
    reasons: List[str] = []
    status = int(_g(page, "status_code") or 200)
    if status != 200:
        reasons.append("http_error")
    parts = urlsplit(url)
    if parts.query:
        reasons.append("parameterised")
    robots_meta = f"{_g(page, 'robots_meta') or ''} {_g(page, 'x_robots_tag') or ''}".lower()
    if "noindex" in robots_meta:
        reasons.append("noindex")
    canonical = _g(page, "canonical_url")
    if canonical:
        try:
            if url_key(canonical if "://" in canonical else f"{parts.scheme}://{parts.netloc}{canonical}") != url_key(url):
                reasons.append("canonicalised")
        except ValueError:
            pass
    if _PRIVATE.search(parts.path or "/"):
        reasons.append("private")
    body = str(_g(page, "body_text") or "")
    if _SECRET.search(body):
        reasons.append("sensitive")
    if _IRRELEVANT.search(parts.path or "/"):
        reasons.append("irrelevant")
    wc = int(_g(page, "word_count") or 0)
    if wc and wc < 120 and ptype not in ("home", "pricing", "contact", "faq"):
        reasons.append("thin")
    return reasons


def select(pages: Sequence[Any], *, own_hosts: set, brand: Optional[Dict[str, Any]], sitemap_lastmod: Dict[str, str],
           citations: Dict[str, int], overrides: Dict[str, Dict[str, Any]], extra_urls: Iterable[str] = (),
           robots_txt: Optional[str] = None, max_links: int = 60, ai_search_agents: Sequence[str] = ()) -> Dict[str, Any]:
    """Rank every candidate page. The customer reviews this list (and overrides any row) before publishing."""
    brand_terms: set = set()
    if brand:
        for f in ("brand_name", "official_description"):
            brand_terms |= _words(str(brand.get(f) or ""))
        for f in ("products", "services", "approved_terminology"):
            for item in brand.get(f) or []:
                brand_terms |= _words(str(item))
    rows: List[Dict[str, Any]] = []
    seen_keys: Dict[str, int] = {}
    by_url: Dict[str, Any] = {}
    for p in pages:
        u = _g(p, "final_url") or _g(p, "url")
        if u:
            by_url.setdefault(u, p)
    for u in extra_urls:
        by_url.setdefault(u, {"url": u, "status_code": 200, "title": None, "word_count": 0})
    for u, p in by_url.items():
        host = (urlsplit(u).hostname or "").lower().removeprefix("www.")
        if host not in own_hosts:
            continue
        key = url_key(u)
        ptype = classify(u, p)
        ov = overrides.get(key) or {}
        reasons = _exclusions(p, u, ptype, own_hosts)
        clean_key = key.split("?")[0]
        if robots_txt is not None and ai_search_agents:
            path = (urlsplit(u).path or "/") + (f"?{urlsplit(u).query}" if urlsplit(u).query else "")
            if all(not evaluate_robots(robots_txt, path, user_agent=a).allowed for a in ai_search_agents):
                reasons.append("blocked_for_ai_search")
        score = score_page(p, ptype, brand_terms=brand_terms, lastmod=sitemap_lastmod.get(clean_key),
                           citations=citations.get(clean_key, 0))
        title = _clean(ov.get("title") or _g(p, "title") or (_g(p, "h1") or [None])[0] or urlsplit(u).path or u, 120)
        desc = _clean(ov.get("description") or _g(p, "meta_description") or _first_sentence(_g(p, "body_text")), 200)
        rows.append({"url": u, "url_key": key, "type": ptype, "section": ov.get("section") or SECTION[ptype],
                     "title": title, "description": desc, "word_count": int(_g(p, "word_count") or 0),
                     "in_sitemap": clean_key in sitemap_lastmod, "score": score, "reasons": reasons,
                     "override": ov.get("include"), "optional": bool(ov.get("optional")), "manual": u in set(extra_urls),
                     "has_text": bool(_g(p, "body_text"))})
    rows.sort(key=lambda r: (-1 if r["override"] is True else 0, -r["score"]["total"]))
    # duplicates: same url_key, or same title + description as a better-ranked page
    fingerprints: Dict[Tuple[str, str], str] = {}
    for r in rows:
        fp = (r["title"].lower(), r["description"].lower())
        if r["url_key"] in seen_keys or (r["description"] and fp in fingerprints):
            r["reasons"].append("duplicate")
            r["duplicate_of"] = fingerprints.get(fp)
        seen_keys.setdefault(r["url_key"], 1)
        if not r["reasons"]:
            fingerprints.setdefault(fp, r["url"])
    included = 0
    for r in rows:
        if r["override"] is False:
            r["included"], r["reasons"] = False, r["reasons"] + ["excluded_by_you"]
        elif r["override"] is True:
            r["included"] = "duplicate" not in r["reasons"] or r.get("duplicate_of") is None
        elif r["reasons"]:
            r["included"] = False
        elif included >= max_links:
            r["included"], r["reasons"] = False, ["low_rank"]
        else:
            r["included"] = True
        if r["included"]:
            included += 1
            if r["type"] == "legal" and r["override"] is not True:
                r["optional"] = True
    for r in rows:
        r["reason_text"] = [REASONS.get(c, c) for c in r["reasons"]]
    return {"rows": rows, "included": included, "excluded": len(rows) - included, "reasons": REASONS,
            "signals": {"relevance": "measured" if brand_terms else "not measured: no approved brand profile",
                        "freshness": "measured" if sitemap_lastmod else "not measured: no sitemap lastmod",
                        "citations": "measured" if citations else "not measured: no AI answers with citations yet"}}


# ------------------------------------------------------------------------------ rendering
def header(brand: Optional[Dict[str, Any]], project: Dict[str, Any], home: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if brand and brand.get("brand_name"):
        lines = []
        if brand.get("products"):
            lines.append("Products: " + ", ".join(_clean(x, 80) for x in brand["products"][:12]) + ".")
        if brand.get("services"):
            lines.append("Services: " + ", ".join(_clean(x, 80) for x in brand["services"][:12]) + ".")
        if brand.get("official_domains"):
            lines.append("Official domains: " + ", ".join(brand["official_domains"][:6]) + ".")
        return {"name": _clean(brand["brand_name"], 120), "summary": _clean(brand.get("official_description"), 500),
                "details": lines, "source": "approved_brand_profile", "brand_version": brand.get("_version")}
    name = project.get("brand_name") or project.get("name") or project.get("primary_domain") or "Website"
    summary = (home or {}).get("description") or ""
    return {"name": _clean(name, 120), "summary": _clean(summary, 500), "details": [], "source": "homepage",
            "brand_version": None}


def render_llms(head: Dict[str, Any], rows: Sequence[Dict[str, Any]]) -> str:
    out = [f"# {head['name']}", ""]
    if head.get("summary"):
        out += [f"> {head['summary']}", ""]
    if head.get("details"):
        out += [*head["details"], ""]
    chosen = [r for r in rows if r.get("included")]
    main = [r for r in chosen if not r.get("optional")]
    optional = [r for r in chosen if r.get("optional")]
    sections: Dict[str, List[Dict[str, Any]]] = {}
    for r in main:
        sections.setdefault(r["section"], []).append(r)
    order = SECTION_ORDER + sorted(s for s in sections if s not in SECTION_ORDER)
    for s in order:
        if s in sections:
            out.append(f"## {s}")
            out += [_link(r) for r in sections[s]]
            out.append("")
    if optional:
        out.append("## Optional")
        out += [_link(r) for r in optional]
        out.append("")
    return "\n".join(out).rstrip() + "\n"


def _link(r: Dict[str, Any]) -> str:
    return f"- [{r['title']}]({r['url']})" + (f": {r['description']}" if r.get("description") else "")


def _scrub(text: str) -> str:
    text = _SECRET.sub("[removed]", text)
    return text


def render_llms_full(head: Dict[str, Any], rows: Sequence[Dict[str, Any]], texts: Dict[str, str], *,
                     max_pages: int = 40, max_chars_per_page: int = 12000, max_total_chars: int = 600_000) -> Tuple[str, Dict[str, Any]]:
    out = [f"# {head['name']}", ""]
    if head.get("summary"):
        out += [f"> {head['summary']}", ""]
    if head.get("details"):
        out += [*head["details"], ""]
    total = sum(len(x) for x in out)
    included, skipped_no_text, truncated = [], [], []
    for r in [r for r in rows if r.get("included") and not r.get("optional")][:max_pages]:
        body = re.sub(r"\n{3,}", "\n\n", _scrub(texts.get(r["url"]) or "")).strip()
        if not body:
            skipped_no_text.append(r["url"])
            continue
        if len(body) > max_chars_per_page:
            body = body[:max_chars_per_page].rsplit(" ", 1)[0] + " …"
            truncated.append(r["url"])
        block = f"## {r['title']}\n\nSource: {r['url']}\n\n{body}\n"
        if total + len(block) > max_total_chars:
            break
        out.append(block)
        total += len(block)
        included.append(r["url"])
    return "\n".join(out).rstrip() + "\n", {"pages": len(included), "skipped_no_text": skipped_no_text,
                                            "truncated": truncated, "chars": total}


def validate(text: str, own_hosts: set, *, full: bool = False) -> Dict[str, Any]:
    issues: List[Dict[str, Any]] = []
    t = (text or "").strip()

    def add(sev: str, msg: str) -> None:
        issues.append({"severity": sev, "message": msg})

    if not t:
        add("error", "File is empty.")
        return {"valid": False, "issues": issues, "links": 0}
    if re.match(r"\s*<(?:!doctype|html)", t, re.I):
        add("error", "This is HTML, not Markdown (often a soft 404).")
        return {"valid": False, "issues": issues, "links": 0}
    lines = t.splitlines()
    if not lines[0].startswith("# "):
        add("error", "The first line must be a Markdown H1 with the site or brand name.")
    if sum(1 for line in lines if line.startswith("# ")) > 1 and not full:
        add("warning", "More than one H1; the format expects exactly one.")
    if not any(line.startswith("> ") for line in lines[:6]):
        add("warning", "No blockquote summary after the title.")
    links = re.findall(r"\]\((\S+?)\)", t) if not full else re.findall(r"^Source: (\S+)$", t, re.M)
    bad = [u for u in links if not re.match(r"^https?://", u)]
    if bad:
        add("error", f"{len(bad)} link(s) are not absolute URLs.")
    foreign = [u for u in links if (urlsplit(u).hostname or "").lower().removeprefix("www.") not in own_hosts]
    if foreign and own_hosts:
        add("warning", f"{len(foreign)} link(s) point outside the project's domains.")
    dupes = len(links) - len(set(links))
    if dupes:
        add("warning", f"{dupes} duplicate link(s).")
    if not links:
        add("error" if not full else "warning", "No page links.")
    size = len(t.encode())
    if not full and size > 200 * 1024:
        add("warning", f"llms.txt is {size // 1024} KiB; keep it short and put page content in llms-full.txt.")
    if _SECRET.search(t):
        add("error", "Contains what looks like a credential or personal identifier.")
    emails = set(_EMAIL.findall(t))
    if len(emails) > 5:
        add("warning", f"Contains {len(emails)} email addresses; check none are personal.")
    return {"valid": not any(i["severity"] == "error" for i in issues), "issues": issues, "links": len(links),
            "bytes": size}
