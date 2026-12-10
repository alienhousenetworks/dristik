"""Agent Page compiler: a crawled page → clean HTML, Markdown, JSON-LD, metadata, hashes, plus an exact
record of what was removed and what was preserved, and a token analysis.

The compiler never writes new prose. Everything in the artifact is taken from the page itself (or, for
the publisher node, from the approved Brand Knowledge Vault profile, marked as such). Optional
improvements (``OPTIONS``) only restructure what is already on the page.
"""
from __future__ import annotations

import copy
import hashlib
import html as html_mod
import json
import math
import re
from collections import Counter
from typing import Any, Dict, List, Optional, Set, Tuple
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup, Comment, NavigableString, Tag

COMPILER_VERSION = "axp-compiler/1.0"
OPTIONS = {
    "fix_heading_hierarchy": "Make headings start at H1 and never skip a level (in the Agent Page only).",
    "add_faq_schema": "Add FAQPage JSON-LD for question-and-answer pairs that are visible on the page.",
    "add_article_schema": "Add Article JSON-LD with the author and dates shown on the page.",
    "add_description": "Use the page's first paragraph as the description when it has none.",
    "add_key_facts": "Repeat up to five sentences from the page that state figures, at the top (copied verbatim).",
    "add_publisher_from_vault": "Add the publisher Organization from the approved Brand Knowledge Vault profile.",
}

TRACKING = re.compile(r"google-analytics|googletagmanager|gtag/js|doubleclick|facebook\.net|connect\.facebook|hotjar|clarity\.ms|"
                      r"segment\.(com|io)|mixpanel|amplitude|snap\.licdn|ads-twitter|analytics\.tiktok|hs-scripts|hs-analytics|"
                      r"matomo|plausible|fullstory|mouseflow|criteo|taboola|outbrain|bat\.bing|quantserve|scorecardresearch", re.I)
# Always chrome, wherever it appears.
CHROME_RE = re.compile(r"(^|[\s_-])(cookie|cookies|consent|gdpr|modal|popup|pop-up|overlay|newsletter|subscribe|signup-form|share|sharing|"
                       r"social-share|advert|advertisement|ads?|sponsor|sponsored|chat-widget|intercom|drift|skip-link|skip-to-content)([\s_-]|$)", re.I)
# Often chrome, but sites also use these names for real content: removed only when the block is mostly links.
SOFT_CHROME_RE = re.compile(r"(^|[\s_-])(menu|mega-menu|sidebar|widget|toolbar|related|related-posts|recommended|you-may-also|"
                            r"pagination|pager|breadcrumbs?|promo-bar|announcement|tags|tag-cloud)([\s_-]|$)", re.I)


def _link_density(el: Tag) -> float:
    t = len(_txt(el)) or 1
    return sum(len(_txt(a)) for a in el.find_all("a")) / t


KEEP_ATTRS = {"a": {"href", "title"}, "img": {"src", "alt", "width", "height"}, "td": {"colspan", "rowspan"},
              "th": {"colspan", "rowspan", "scope"}, "time": {"datetime"}, "ol": {"start"}, "abbr": {"title"},
              "blockquote": {"cite"}, "q": {"cite"}, "html": {"lang"}}
BLOCKS = {"p", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "li", "table", "thead", "tbody", "tfoot", "tr", "td", "th", "caption",
          "blockquote", "pre", "code", "figure", "figcaption", "img", "a", "strong", "b", "em", "i", "dl", "dt", "dd", "time", "address",
          "br", "hr", "sup", "sub", "abbr", "q", "cite", "mark", "small", "details", "summary"}
PRICE_RE = re.compile(r"(?:[₹€£$¥]|\b(?:rs\.?|inr|usd|eur|gbp)\s?)\s?\d[\d,]*(?:\.\d{1,2})?|\b\d[\d,]*(?:\.\d{1,2})?\s?(?:USD|EUR|GBP|INR)\b", re.I)
NUM_RE = re.compile(r"\b\d[\d,]*(?:\.\d+)?%?")
WORD_RE = re.compile(r"[a-z0-9]+(?:['’][a-z]+)?", re.I)


# ------------------------------------------------------------------------------ tokens
_PIECE = re.compile(r"'s|'t|'re|'ve|'m|'ll|'d| ?[^\W\d_]+| ?\d{1,3}| ?[^\s\w]+|\s+", re.U)
TOKEN_METHOD = "estimated: BPE-style pre-tokenisation (cl100k-like); long pieces counted at ~4 characters per token"


def tokens(text: str) -> int:
    n = 0
    for m in _PIECE.finditer(text or ""):
        p = m.group(0)
        if p.isspace():
            n += 1 if len(p) > 1 else 0
            continue
        n += max(1, math.ceil(len(p.strip()) / 4)) if len(p) > 7 else 1
    return n


def sha(s: str) -> str:
    return hashlib.sha256((s or "").encode("utf-8")).hexdigest()


def norm_text(s: str) -> str:
    return " ".join(w.lower() for w in WORD_RE.findall(s or ""))


# ------------------------------------------------------------------------------ helpers
def _txt(el: Any) -> str:
    return re.sub(r"\s+", " ", el.get_text(" ", strip=True) if hasattr(el, "get_text") else str(el)).strip()


def _sample(el: Any, n: int = 140) -> str:
    t = _txt(el)
    return (t[:n] + "…") if len(t) > n else t


def _abs(base: str, href: Optional[str]) -> Optional[str]:
    if not href or href.startswith(("javascript:", "data:", "#")):
        return None if not href or not href.startswith("#") else href
    try:
        return urljoin(base, href)
    except ValueError:
        return None


def _host(u: Optional[str]) -> str:
    try:
        return (urlsplit(u or "").hostname or "").lower().removeprefix("www.")
    except ValueError:
        return ""


def _attrs_text(el: Tag) -> str:
    return " ".join([str(el.get("id") or ""), " ".join(el.get("class") or []), str(el.get("role") or ""), str(el.get("aria-label") or "")])


class Removal:
    def __init__(self) -> None:
        self.cats: Dict[str, Dict[str, Any]] = {}
        self.words: Counter = Counter()  # visible words removed on purpose (widgets, navigation, hidden, repeated)

    def add(self, cat: str, label: str, el: Any, extra: Optional[str] = None) -> None:
        raw = str(el)
        if isinstance(el, Tag) and cat in ("navigation", "widgets", "link_lists", "hidden", "repeated", "forms"):
            self.words.update(norm_text(_txt(el)).split())
        c = self.cats.setdefault(cat, {"category": cat, "label": label, "count": 0, "bytes": 0, "tokens": 0, "samples": []})
        c["count"] += 1
        c["bytes"] += len(raw.encode("utf-8", "ignore"))
        c["tokens"] += tokens(raw)
        s = extra or _sample(el)
        if s and len(c["samples"]) < 4 and s not in c["samples"]:
            c["samples"].append(s)

    def out(self) -> List[Dict[str, Any]]:
        return sorted(self.cats.values(), key=lambda c: -c["tokens"])


# ------------------------------------------------------------------------------ structured data
def jsonld(soup: BeautifulSoup) -> List[Any]:
    out = []
    for s in soup.find_all("script", attrs={"type": re.compile(r"ld\+json", re.I)}):
        raw = (s.string or s.get_text() or "").strip()
        if not raw:
            continue
        try:
            out.append(json.loads(raw))
        except ValueError:
            try:
                out.append(json.loads(re.sub(r",\s*([}\]])", r"\1", raw)))
            except ValueError:
                out.append({"_unparsed": raw[:2000]})
    return out


def _nodes(data: Any) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    if isinstance(data, list):
        for x in data:
            out += _nodes(x)
    elif isinstance(data, dict):
        out.append(data)
        for k in ("@graph", "mainEntity", "hasPart", "itemListElement"):
            if k in data:
                out += _nodes(data[k])
    return out


def _types(n: Dict[str, Any]) -> List[str]:
    t = n.get("@type")
    return [str(x) for x in (t if isinstance(t, list) else [t]) if x]


def _name(v: Any) -> Optional[str]:
    if isinstance(v, list):
        names = [_name(x) for x in v]
        return ", ".join(x for x in names if x) or None
    if isinstance(v, dict):
        return v.get("name")
    return str(v) if v else None


# ------------------------------------------------------------------------------ cleaning
def _main_root(soup: BeautifulSoup) -> Tuple[Tag, str]:
    for sel, how in (("main", "main element"), ("[role=main]", "role=main"), ("article", "article element")):
        found = soup.select(sel)
        if found:
            return max(found, key=lambda e: len(_txt(e))), how
    best, score = soup.body or soup, -1.0
    for el in (soup.body or soup).find_all(["div", "section"]):
        t = len(_txt(el))
        if t < 200:
            continue
        link_t = sum(len(_txt(a)) for a in el.find_all("a"))
        paras = len(el.find_all("p"))
        s = (t - link_t * 1.5) * (1 + min(paras, 20) / 10)
        if s > score:
            best, score = el, s
    return best, "text-density heuristic"


def _hidden(el: Tag) -> bool:
    st = str(el.get("style") or "").replace(" ", "").lower()
    return el.has_attr("hidden") or str(el.get("aria-hidden") or "").lower() == "true" or "display:none" in st or "visibility:hidden" in st


def _clean(root: Tag, base: str, rm: Removal) -> Tag:
    root = copy.copy(root)
    for c in root.find_all(string=lambda s: isinstance(s, Comment)):
        rm.add("comments", "HTML comments", c, "comment")
        c.extract()
    for el in list(root.find_all(True)):
        if el.parent is None or not isinstance(el, Tag) or el.decomposed:
            continue
        name = el.name
        if name == "script":
            if "ld+json" in str(el.get("type") or "").lower():
                el.decompose()  # already captured as structured data
                continue
            src = str(el.get("src") or "")
            if TRACKING.search(src) or TRACKING.search(el.get_text() or ""):
                rm.add("tracking_scripts", "Tracking scripts", el, _host(src) or "inline tracking code")
            else:
                rm.add("scripts", "Other scripts", el, _host(src) or "inline script")
            el.decompose()
        elif name in ("style", "link", "meta", "noscript", "template"):
            rm.add("styling", "Styles and style sheets" if name in ("style", "link") else f"<{name}> elements", el, name)
            el.decompose()
        elif name in ("svg", "canvas", "picture") and not el.find("img", alt=True):
            rm.add("decorative", "Decorative graphics (SVG, canvas)", el, name)
            el.decompose()
        elif name in ("iframe", "object", "embed", "video", "audio"):
            src = str(el.get("src") or "")
            rm.add("embeds", "Embedded frames and media players", el, src[:120] or name)
            el.decompose()
        elif name in ("nav", "header", "footer", "aside") or str(el.get("role") or "") in ("navigation", "banner", "contentinfo", "complementary", "search"):
            rm.add("navigation", "Navigation, header, footer and sidebars", el)
            el.decompose()
        elif name in ("form", "input", "button", "select", "textarea", "label") :
            rm.add("forms", "Forms and buttons", el)
            el.decompose()
        elif name == "img" and (str(el.get("width")) in ("0", "1") or str(el.get("height")) in ("0", "1") or re.search(r"pixel|track|beacon", str(el.get("src") or ""), re.I)):
            rm.add("tracking_pixels", "Tracking pixels", el, _host(str(el.get("src") or "")))
            el.decompose()
        elif _hidden(el):
            rm.add("hidden", "Hidden elements", el)
            el.decompose()
        elif name not in ("html", "body", "main", "article") and CHROME_RE.search(_attrs_text(el)) and len(_txt(el)) < 1500:
            rm.add("widgets", "Cookie notices, pop-ups, newsletter, share and ad blocks", el)
            el.decompose()
        elif name not in ("html", "body", "main", "article") and SOFT_CHROME_RE.search(_attrs_text(el)) and _link_density(el) >= 0.6:
            rm.add("link_lists", "Menus and link lists (mostly links)", el)
            el.decompose()
    # Repeated widgets: identical blocks of text that appear more than once (keep the first).
    seen: Counter = Counter()
    for el in list(root.find_all(["div", "section", "ul", "p", "aside"])):
        if el.decomposed or el.parent is None:
            continue
        t = norm_text(_txt(el))
        if len(t) < 40:
            continue
        seen[t] += 1
        if seen[t] > 1:
            rm.add("repeated", "Repeated blocks", el)
            el.decompose()
    # Strip attributes, absolutise links, unwrap layout wrappers.
    styled = 0
    for el in list(root.find_all(True)):
        if el.decomposed:
            continue
        keep = KEEP_ATTRS.get(el.name, set())
        for a in list(el.attrs):
            if a not in keep:
                if a in ("class", "style") or a.startswith("data-"):
                    styled += len(str(el.attrs[a]))
                del el.attrs[a]
        if el.name == "a" and el.get("href"):
            h = _abs(base, el["href"])
            if h:
                el["href"] = h
            else:
                del el["href"]
        if el.name == "img":
            if not el.get("alt"):
                rm.add("decorative", "Decorative images (no alt text)", el, str(el.get("src") or "")[:120])
                el.decompose()
                continue
            src = _abs(base, el.get("src"))
            if src:
                el["src"] = src
        if el.name not in BLOCKS and el.name not in ("html", "body", "main", "article", "section", "div", "span"):
            el.unwrap()
    if styled:
        rm.cats.setdefault("attributes", {"category": "attributes", "label": "Class, style and data-* attributes", "count": 0,
                                          "bytes": 0, "tokens": 0, "samples": []})
        rm.cats["attributes"]["bytes"] += styled
        rm.cats["attributes"]["tokens"] += styled // 4
        rm.cats["attributes"]["count"] += 1
    for el in list(root.find_all(["div", "section", "span", "article", "main"])):
        el.unwrap()
    for el in list(root.find_all(True)):
        if el.name not in ("img", "br", "hr", "td", "th") and not _txt(el) and not el.find("img"):
            el.decompose()
    return root


# ------------------------------------------------------------------------------ extraction
def _headings(root: Tag) -> List[Dict[str, Any]]:
    return [{"level": int(h.name[1]), "text": _txt(h)} for h in root.find_all(re.compile(r"^h[1-6]$")) if _txt(h)]


def _tables(root: Tag) -> List[Dict[str, Any]]:
    out = []
    for t in root.find_all("table"):
        rows = [[_txt(c) for c in tr.find_all(["th", "td"])] for tr in t.find_all("tr")]
        rows = [r for r in rows if any(r)]
        if rows:
            cap = t.find("caption")
            out.append({"caption": _txt(cap) if cap else None, "header": rows[0], "rows": rows[1:][:200]})
    return out


def _lists(root: Tag) -> List[Dict[str, Any]]:
    return [{"ordered": l.name == "ol", "items": [_txt(li) for li in l.find_all("li", recursive=False) if _txt(li)][:100]}
            for l in root.find_all(["ul", "ol"]) if l.find_parent(["ul", "ol"]) is None]


def _faqs(root: Tag, ld_nodes: List[Dict[str, Any]]) -> List[Dict[str, str]]:
    out: List[Dict[str, str]] = []
    for n in ld_nodes:
        if "Question" in _types(n):
            a = n.get("acceptedAnswer") or {}
            a = a[0] if isinstance(a, list) and a else a
            if n.get("name") and isinstance(a, dict) and a.get("text"):
                out.append({"question": str(n["name"]).strip(), "answer": re.sub(r"<[^>]+>", " ", str(a["text"])).strip(), "source": "structured_data"})
    for d in root.find_all("details"):
        s = d.find("summary")
        if s:
            ans = _txt(d).replace(_txt(s), "", 1).strip()
            if ans:
                out.append({"question": _txt(s), "answer": ans, "source": "details"})
    for h in root.find_all(re.compile(r"^h[2-6]$")):
        q = _txt(h)
        if not q.endswith("?"):
            continue
        parts = []
        for sib in h.find_next_siblings():
            if re.match(r"^h[1-6]$", sib.name or ""):
                break
            parts.append(_txt(sib))
        ans = " ".join(p for p in parts if p).strip()
        if ans:
            out.append({"question": q, "answer": ans[:1500], "source": "heading"})
    seen, uniq = set(), []
    for f in out:
        k = norm_text(f["question"])
        if k not in seen:
            seen.add(k)
            uniq.append(f)
    return uniq[:50]


def _links(root: Tag, own_hosts: Set[str]) -> Tuple[List[Dict[str, str]], List[Dict[str, str]]]:
    internal, external, seen = [], [], set()
    for a in root.find_all("a", href=True):
        h = a["href"]
        if not h.startswith("http") or h in seen:
            continue
        seen.add(h)
        row = {"url": h, "text": _txt(a)[:160]}
        (internal if _host(h) in own_hosts else external).append(row)
    return internal[:300], external[:300]


def _entities(ld_nodes: List[Dict[str, Any]], text: str, brand: Optional[str]) -> List[Dict[str, str]]:
    out: Dict[str, Dict[str, str]] = {}
    for n in ld_nodes:
        for t in _types(n):
            if t in ("Organization", "LocalBusiness", "Corporation", "Person", "Product", "Place", "Brand", "Event", "SoftwareApplication", "Service") and n.get("name"):
                out.setdefault(str(n["name"]).lower(), {"name": str(n["name"]), "type": t, "source": "structured_data"})
    if brand and brand.lower() in text.lower():
        out.setdefault(brand.lower(), {"name": brand, "type": "Brand", "source": "brand_profile"})
    caps = Counter(m.group(0) for m in re.finditer(r"\b[A-Z][a-zA-Z0-9&]+(?:\s+[A-Z][a-zA-Z0-9&]+){1,3}\b", text))
    for name, n in caps.most_common(30):
        if n >= 2 and name.lower() not in out and len(out) < 25:
            out[name.lower()] = {"name": name, "type": "Mentioned", "source": "text", "mentions": str(n)}
    return list(out.values())


def _product(ld_nodes: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    from app.shopping.catalog import schema_offer

    for n in ld_nodes:
        if set(_types(n)) & {"Product", "ProductGroup", "IndividualProduct"}:
            offer = schema_offer(n)
            rating = n.get("aggregateRating") if isinstance(n.get("aggregateRating"), dict) else {}
            return {"name": n.get("name"), "brand": _name(n.get("brand")), "sku": n.get("sku"),
                    "gtin": next((n.get(k) for k in ("gtin", "gtin13", "gtin12", "gtin14", "gtin8") if n.get(k)), None),
                    "price": offer["price"], "currency": offer["currency"], "availability": offer["availability"],
                    "rating": rating.get("ratingValue"), "review_count": rating.get("reviewCount") or rating.get("ratingCount")}
    return None


def _author_dates(soup: BeautifulSoup, ld_nodes: List[Dict[str, Any]]) -> Dict[str, Any]:
    out: Dict[str, Any] = {"author": None, "author_url": None, "published": None, "modified": None, "sources": {}}
    for n in ld_nodes:
        if set(_types(n)) & {"Article", "BlogPosting", "NewsArticle", "TechArticle", "WebPage", "Report", "HowTo"}:
            if n.get("author") and not out["author"]:
                out["author"], out["sources"]["author"] = _name(n["author"]), "structured_data"
                a = n["author"][0] if isinstance(n["author"], list) and n["author"] else n["author"]
                if isinstance(a, dict) and a.get("url"):
                    out["author_url"] = a["url"]
            for k, f in (("datePublished", "published"), ("dateModified", "modified")):
                if n.get(k) and not out[f]:
                    out[f], out["sources"][f] = str(n[k]), "structured_data"
    metas = {"author": [("name", "author"), ("property", "article:author")],
             "published": [("property", "article:published_time"), ("name", "date"), ("itemprop", "datePublished")],
             "modified": [("property", "article:modified_time"), ("property", "og:updated_time"), ("itemprop", "dateModified")]}
    for f, pairs in metas.items():
        if out[f]:
            continue
        for attr, val in pairs:
            m = soup.find("meta", attrs={attr: val})
            if m and m.get("content"):
                out[f], out["sources"][f] = m["content"].strip(), "meta"
                break
    if not out["author"]:
        el = soup.find(attrs={"rel": "author"}) or soup.find(class_=re.compile(r"\b(author|byline)\b", re.I))
        if el and 2 < len(_txt(el)) < 120:
            out["author"], out["sources"]["author"] = re.sub(r"^(by|written by)\s+", "", _txt(el), flags=re.I), "byline"
    if not out["published"]:
        t = soup.find("time", attrs={"datetime": True})
        if t:
            out["published"], out["sources"]["published"] = t["datetime"], "time element"
    return out


# ------------------------------------------------------------------------------ markdown
def _md_inline(el: Any) -> str:
    if isinstance(el, NavigableString):
        return re.sub(r"\s+", " ", str(el))
    if not isinstance(el, Tag):
        return ""
    inner = "".join(_md_inline(c) for c in el.children)
    if el.name == "a" and el.get("href", "").startswith("http"):
        return f"[{inner.strip()}]({el['href']})" if inner.strip() else ""
    if el.name in ("strong", "b"):
        return f"**{inner.strip()}**" if inner.strip() else ""
    if el.name in ("em", "i"):
        return f"*{inner.strip()}*" if inner.strip() else ""
    if el.name == "code":
        return f"`{inner.strip()}`"
    if el.name == "br":
        return "  \n"
    if el.name == "img":
        return f"![{el.get('alt', '')}]({el.get('src', '')})"
    return inner


def _md_block(el: Any, depth: int = 0) -> List[str]:
    if isinstance(el, NavigableString):
        t = str(el).strip()
        return [t] if t else []
    if not isinstance(el, Tag):
        return []
    n = el.name
    if re.match(r"^h[1-6]$", n or ""):
        return [f"{'#' * int(n[1])} {_md_inline(el).strip()}"]
    if n in ("ul", "ol"):
        lines = []
        for i, li in enumerate(el.find_all("li", recursive=False), start=int(el.get("start") or 1)):
            sub = [c for c in li.children if isinstance(c, Tag) and c.name in ("ul", "ol")]
            for s in sub:
                s.extract()
            mark = f"{i}." if n == "ol" else "-"
            lines.append(f"{'  ' * depth}{mark} {_md_inline(li).strip()}")
            for s in sub:
                lines += _md_block(s, depth + 1)
        return ["\n".join(lines)] if lines else []
    if n == "table":
        rows = [[_md_inline(c).strip().replace("|", "\\|") for c in tr.find_all(["th", "td"])] for tr in el.find_all("tr")]
        rows = [r for r in rows if any(r)]
        if not rows:
            return []
        w = max(len(r) for r in rows)
        rows = [r + [""] * (w - len(r)) for r in rows]
        cap = el.find("caption")
        out = ([f"*{_txt(cap)}*"] if cap else []) + ["| " + " | ".join(rows[0]) + " |", "|" + " --- |" * w]
        out += ["| " + " | ".join(r) + " |" for r in rows[1:]]
        return ["\n".join(out)]
    if n == "blockquote":
        return ["\n".join("> " + l for l in " ".join(_md_inline(el).split()).splitlines())]
    if n == "pre":
        return ["```\n" + el.get_text() + "\n```"]
    if n in ("p", "figcaption", "dd", "dt", "address", "summary", "caption"):
        t = _md_inline(el).strip()
        return [t] if t else []
    if n == "hr":
        return ["---"]
    if n == "details":
        summ = el.find("summary")
        q = _md_inline(summ).strip() if summ else ""
        if summ:
            summ.extract()
        rest = [b for c in el.children for b in _md_block(c, depth)]
        if summ:
            el.insert(0, summ)  # leave the tree as it was
        return ([f"**{q}**"] if q else []) + rest
    if n == "img":
        return [_md_inline(el)]
    out: List[str] = []
    inline_buf = ""
    for c in el.children:
        if isinstance(c, Tag) and (c.name in ("p", "ul", "ol", "table", "blockquote", "pre", "figure", "dl", "details", "hr", "img")
                                   or re.match(r"^h[1-6]$", c.name or "")):
            if inline_buf.strip():
                out.append(inline_buf.strip())
                inline_buf = ""
            out += _md_block(c, depth)
        else:
            inline_buf += _md_inline(c)
    if inline_buf.strip():
        out.append(inline_buf.strip())
    return out


def to_markdown(root: Tag) -> str:
    return re.sub(r"\n{3,}", "\n\n", "\n\n".join(b for b in _md_block(root) if b.strip())).strip() + "\n"


# ------------------------------------------------------------------------------ compile
def _heading_issues(hs: List[Dict[str, Any]]) -> List[str]:
    out = []
    h1 = [h for h in hs if h["level"] == 1]
    if not h1:
        out.append("no H1")
    elif len(h1) > 1:
        out.append(f"{len(h1)} H1 headings")
    prev = 0
    for h in hs:
        if prev and h["level"] > prev + 1:
            out.append(f"skips from H{prev} to H{h['level']} at “{h['text'][:60]}”")
            break
        prev = h["level"]
    return out


def _fix_headings(root: Tag) -> int:
    changed, prev = 0, 0
    hs = root.find_all(re.compile(r"^h[1-6]$"))
    for i, h in enumerate(hs):
        lvl = int(h.name[1])
        want = 1 if i == 0 else max(2, min(lvl, prev + 1))
        if want != lvl:
            h.name = f"h{want}"
            changed += 1
        prev = want
    return changed


def compile_page(html: str, url: str, *, final_url: Optional[str] = None, status_code: Optional[int] = None,
                 project: Optional[Dict[str, Any]] = None, brand_profile: Optional[Dict[str, Any]] = None,
                 options: Optional[Set[str]] = None) -> Dict[str, Any]:
    options = set(options or ()) & set(OPTIONS)
    page_url = final_url or url
    soup = BeautifulSoup(html or "", "lxml")
    own_hosts = {_host(page_url)} | {d.get("hostname", "").lower().removeprefix("www.") for d in (project or {}).get("domains") or []}
    if project and project.get("primary_domain"):
        own_hosts.add(project["primary_domain"].lower().removeprefix("www."))
    brand = ((project or {}).get("brand") or {}).get("brand_name")

    ld_raw = jsonld(soup)
    ld_nodes = [n for d in ld_raw for n in _nodes(d)]
    title_el = soup.find("title")
    title = _txt(title_el) if title_el else None
    canon_el = soup.find("link", rel=lambda v: v and "canonical" in (v if isinstance(v, list) else [v]))
    canonical_src = _abs(page_url, canon_el.get("href")) if canon_el and canon_el.get("href") else None
    canonical = canonical_src or page_url.split("#")[0]
    desc_el = soup.find("meta", attrs={"name": re.compile("^description$", re.I)})
    description = (desc_el.get("content") or "").strip() if desc_el else ""
    lang = (soup.html.get("lang") if soup.html else None) or None
    robots_el = soup.find("meta", attrs={"name": re.compile("^robots$", re.I)})
    robots = (robots_el.get("content") or "").lower() if robots_el else ""
    meta_ad = _author_dates(soup, ld_nodes)

    body_text_full = _txt(soup.body or soup)
    rm = Removal()
    root, root_how = _main_root(soup)
    # Text outside the main content (other than chrome) is recorded, not silently dropped.
    if soup.body and root is not soup.body:
        for el in soup.body.find_all(["nav", "header", "footer", "aside"]):
            if el.find_parent(["nav", "header", "footer", "aside"]) or el is root:
                continue
            if any(p is el for p in root.parents) or any(p is root for p in el.parents):
                continue  # contains the main content, or is inside it (handled while cleaning)
            rm.add("navigation", "Navigation, header, footer and sidebars", el)
    # Everything outside the main content that is code or styling (most of it lives in <head>).
    for el in soup.find_all(["script", "style", "link", "noscript", "iframe"]):
        if any(p is root for p in el.parents):
            continue
        if el.name == "script":
            if "ld+json" in str(el.get("type") or "").lower():
                continue  # captured as structured data
            src = str(el.get("src") or "")
            if TRACKING.search(src) or TRACKING.search(el.get_text() or ""):
                rm.add("tracking_scripts", "Tracking scripts", el, _host(src) or "inline tracking code")
            else:
                rm.add("scripts", "Other scripts", el, _host(src) or "inline script")
        elif el.name == "iframe":
            rm.add("embeds", "Embedded frames and media players", el, str(el.get("src") or "")[:120] or "iframe")
        elif el.name == "link" and not {"stylesheet", "preload", "prefetch", "preconnect", "dns-prefetch", "modulepreload"} & set(el.get("rel") or []):
            continue  # canonical, alternate and similar are kept as metadata
        else:
            rm.add("styling", "Styles and style sheets" if el.name in ("style", "link") else f"<{el.name}> elements", el, el.name)
    original_main_html = str(root)
    original_main_text = _txt(root)
    clean = _clean(root, page_url, rm)

    heading_fixes = _fix_headings(clean) if "fix_heading_hierarchy" in options else 0
    hs = _headings(clean)
    faqs = _faqs(clean, ld_nodes)
    internal, external = _links(clean, own_hosts)
    clean_text = _txt(clean)
    prices = sorted(set(m.group(0).strip() for m in PRICE_RE.finditer(original_main_text)))
    product = _product(ld_nodes)
    if not description and "add_description" in options:
        first = clean.find("p")
        description = _txt(first)[:300] if first else ""
        desc_generated = bool(description)
    else:
        desc_generated = False

    key_facts: List[str] = []
    if "add_key_facts" in options:
        for block in clean.find_all(["p", "li"]):
            for sent in re.split(r"(?<=[.!?])\s+", _txt(block)):
                sent = sent.strip()
                if NUM_RE.search(sent) and 30 < len(sent) < 260 and sent not in key_facts:
                    key_facts.append(sent)
            if len(key_facts) >= 5:
                key_facts = key_facts[:5]
                break

    md = to_markdown(clean)
    body_md = md
    if key_facts:
        md = "## Key facts\n\n" + "\n".join(f"- {k}" for k in key_facts) + "\n\n" + md
    if title and not md.lstrip().startswith("# "):
        md = f"# {title}\n\n{md}" if not hs or hs[0]["level"] != 1 else md

    # JSON-LD: the page's own nodes are preserved as-is; generated nodes are marked.
    generated: List[Dict[str, Any]] = []
    webpage = {"@context": "https://schema.org", "@type": "WebPage", "@id": canonical + "#agentpage", "url": canonical, "name": title,
               "description": description or None, "inLanguage": lang, "isBasedOn": page_url,
               "datePublished": meta_ad["published"], "dateModified": meta_ad["modified"]}
    if meta_ad["author"]:
        webpage["author"] = {"@type": "Person", "name": meta_ad["author"], **({"url": meta_ad["author_url"]} if meta_ad["author_url"] else {})}
    generated.append({k: v for k, v in webpage.items() if v})
    src_types = {t for n in ld_nodes for t in _types(n)}
    if "add_faq_schema" in options and faqs and "FAQPage" not in src_types:
        generated.append({"@context": "https://schema.org", "@type": "FAQPage", "url": canonical,
                          "mainEntity": [{"@type": "Question", "name": f["question"], "acceptedAnswer": {"@type": "Answer", "text": f["answer"]}} for f in faqs]})
    if "add_article_schema" in options and (meta_ad["author"] or meta_ad["published"]) and not src_types & {"Article", "BlogPosting", "NewsArticle"}:
        generated.append({k: v for k, v in {"@context": "https://schema.org", "@type": "Article", "headline": (hs[0]["text"] if hs else title),
                          "url": canonical, "author": webpage.get("author"), "datePublished": meta_ad["published"],
                          "dateModified": meta_ad["modified"]}.items() if v})
    if "add_publisher_from_vault" in options and brand_profile and brand_profile.get("brand_name"):
        generated.append({k: v for k, v in {"@context": "https://schema.org", "@type": "Organization", "name": brand_profile["brand_name"],
                          "legalName": brand_profile.get("legal_name"), "url": brand_profile.get("website"),
                          "sameAs": brand_profile.get("official_social_profiles") or None,
                          "description": brand_profile.get("official_description"),
                          "x-source": "Brand Knowledge Vault (approved profile)"}.items() if v})
    ld_out = {"source": ld_raw, "generated": generated}

    # Clean HTML document.
    esc = html_mod.escape
    jsonld_tags = "".join(f'<script type="application/ld+json">{json.dumps(x, ensure_ascii=False)}</script>' for x in [*ld_raw, *generated])
    kf = ("<section><h2>Key facts</h2><ul>" + "".join(f"<li>{esc(k)}</li>" for k in key_facts) + "</ul></section>") if key_facts else ""
    body_inner = "".join(str(c) for c in clean.contents) if clean.contents else ""
    clean_html = (f'<!DOCTYPE html><html lang="{esc(lang or "en")}"><head><meta charset="utf-8"><title>{esc(title or "")}</title>'
                  f'<link rel="canonical" href="{esc(canonical)}">'
                  + (f'<meta name="description" content="{esc(description)}">' if description else "")
                  + (f'<meta name="author" content="{esc(meta_ad["author"])}">' if meta_ad["author"] else "")
                  + f'<meta name="generator" content="{COMPILER_VERSION}"><meta name="x-source-url" content="{esc(page_url)}">'
                  + f"{jsonld_tags}</head><body><main>{kf}{body_inner}</main></body></html>")

    # Preservation: how much of the page's visible main text reaches the Markdown.
    src_words = Counter(norm_text(original_main_text).split())
    out_words = Counter(norm_text(re.sub(r"\]\([^)]*\)", "]", body_md)).split())
    expected = src_words - rm.words
    total = sum(expected.values()) or 1
    kept = sum(min(n, out_words.get(w, 0)) for w, n in expected.items())
    raw_total = sum(src_words.values()) or 1
    raw_kept = sum(min(n, out_words.get(w, 0)) for w, n in src_words.items())
    added = sum(max(0, n - src_words.get(w, 0)) for w, n in out_words.items())
    md_prices = set(m.group(0).strip() for m in PRICE_RE.finditer(md))
    src_nums = set(NUM_RE.findall(original_main_text))
    md_nums = set(NUM_RE.findall(md))
    tok = {"original_html": tokens(html), "main_content_html": tokens(original_main_html), "extracted_content": tokens(clean_text),
           "clean_html": tokens(clean_html), "markdown": tokens(md), "jsonld": tokens(json.dumps(ld_out)), "method": TOKEN_METHOD}
    tok["removed_markup_overhead"] = max(0, tok["original_html"] - tok["markdown"])
    tok["content_to_markup_ratio"] = round(tok["extracted_content"] / tok["original_html"], 4) if tok["original_html"] else None
    tok["token_reduction_pct"] = round((1 - tok["markdown"] / tok["original_html"]) * 100, 1) if tok["original_html"] else None
    tok["content_preservation_pct"] = round(kept / total * 100, 1)
    tok["main_text_kept_pct"] = round(raw_kept / raw_total * 100, 1)

    preserved = {
        "headings": len(hs), "paragraphs": len(clean.find_all("p")), "lists": len(_lists(clean)), "tables": len(_tables(clean)),
        "faqs": len(faqs), "internal_links": len(internal), "external_references": len(external),
        "images_with_alt": len(clean.find_all("img")), "prices": sorted(md_prices & set(prices)) if prices else [],
        "prices_missing": sorted(set(prices) - {p for p in prices if p in md}),
        "numbers_missing": sorted(n for n in src_nums - md_nums if len(n) > 1)[:30],
        "author": meta_ad["author"], "published": meta_ad["published"], "modified": meta_ad["modified"],
        "structured_data_types": sorted(src_types), "structured_data_blocks": len(ld_raw),
        "provenance": {"source_url": page_url, "canonical": canonical, "source_html_sha256": sha(html), "compiler": COMPILER_VERSION},
    }
    extraction = {
        "title": title, "canonical": canonical, "canonical_declared": canonical_src, "description": description, "description_generated": desc_generated,
        "lang": lang, "robots": robots, "main_content_source": root_how, "headings": hs, "heading_issues": _heading_issues(hs),
        "heading_fixes": heading_fixes, "entities": _entities(ld_nodes, clean_text, brand), "product": product,
        "tables": _tables(clean), "lists": _lists(clean)[:60], "faqs": faqs, "internal_links": internal, "external_references": external,
        "author": meta_ad["author"], "author_url": meta_ad["author_url"], "published": meta_ad["published"], "modified": meta_ad["modified"],
        "date_sources": meta_ad["sources"], "structured_data_types": sorted(src_types), "prices": prices, "key_facts": key_facts,
        "word_count": len(original_main_text.split()), "page_word_count": len(body_text_full.split()),
    }
    metadata = {"title": title, "description": description or None, "canonical": canonical, "source_url": url, "final_url": page_url,
                "http_status": status_code, "lang": lang, "author": meta_ad["author"], "published": meta_ad["published"],
                "modified": meta_ad["modified"], "robots": robots or None, "compiler": COMPILER_VERSION, "options": sorted(options),
                "word_count": len(clean_text.split())}
    content_hash = sha(norm_text(original_main_text))
    artifact_hash = sha(clean_html + "\n" + md)
    return {
        "source_url": page_url, "source_html_sha256": sha(html), "content_hash": content_hash, "artifact_hash": artifact_hash,
        "clean_html": clean_html, "markdown": md, "jsonld": ld_out, "metadata": metadata, "extraction": extraction,
        "report": {"removed": rm.out(), "preserved": preserved, "added": {"words_not_in_source": added, "key_facts": len(key_facts),
                   "generated_structured_data": [g["@type"] for g in generated], "description_generated": desc_generated,
                   "heading_levels_changed": heading_fixes},
                   "hashes": {"source_html": sha(html), "content": content_hash, "clean_html": sha(clean_html), "markdown": sha(md),
                              "jsonld": sha(json.dumps(ld_out, sort_keys=True)), "artifact": artifact_hash}},
        "tokens": tok, "added_words": added, "source_words": total, "main_text": original_main_text,
    }


def page_issues(art: Dict[str, Any]) -> List[Dict[str, str]]:
    """Why a page is weak for AI interpretation (used to pick pages to improve)."""
    ex, tok, out = art["extraction"], art["tokens"], []

    def add(code: str, sev: str, msg: str, fix: Optional[str] = None) -> None:
        out.append({"code": code, "severity": sev, "message": msg, **({"fix": fix} if fix else {})})

    for h in ex["heading_issues"]:
        add("heading_hierarchy", "medium", f"Heading structure: {h}.", "fix_heading_hierarchy")
    if not ex["description"]:
        add("missing_description", "medium", "No meta description.", "add_description")
    if not ex["canonical_declared"]:
        add("missing_canonical", "medium", "The page declares no canonical URL; the Agent Page uses the page URL.")
    if not ex["structured_data_types"]:
        add("no_structured_data", "high", "No structured data (JSON-LD) on the page.", "add_article_schema" if ex["author"] or ex["published"] else None)
    if ex["faqs"] and "FAQPage" not in ex["structured_data_types"]:
        add("faq_without_schema", "medium", f"{len(ex['faqs'])} visible questions with answers but no FAQPage schema.", "add_faq_schema")
    if ex["word_count"] < 150:
        add("thin_content", "high", f"Only {ex['word_count']} words of main content.")
    if (tok.get("content_to_markup_ratio") or 1) < 0.05:
        add("markup_heavy", "medium", f"Content is {round((tok['content_to_markup_ratio'] or 0) * 100, 1)}% of the HTML tokens.")
    if not ex["author"] and ex["published"]:
        add("no_author", "low", "A publication date but no author is shown.")
    if not ex["modified"] and not ex["published"]:
        add("no_dates", "low", "No publication or modification date.")
    if ex["prices"] and not ex["key_facts"]:
        add("facts_buried", "low", "Prices or figures appear only deep in the page.", "add_key_facts")
    return out
