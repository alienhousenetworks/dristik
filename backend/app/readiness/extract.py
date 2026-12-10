"""HTML → a plain, JSON-serialisable document the grader and the citation engine read.

The extraction is deterministic (same HTML, same document) and keeps what is needed to explain every
score: where the main content was found, each block of text in reading order, headings, lists, tables,
question-and-answer pairs, JSON-LD (with parse errors), meta tags, dates, author signals, links and
the size of the markup around the content.

Token counts are estimates: one token per four characters, the usual rule of thumb for English text with
GPT-style tokenisers. They are used for ratios and comparisons, not billing.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup, Comment, NavigableString, Tag

EXTRACTOR_VERSION = "extract-1.0"
MAX_HTML = 3_000_000
DROP = ("script", "style", "noscript", "template", "svg", "iframe", "canvas", "object", "embed")
BOILER = ("nav", "header", "footer", "aside")
BLOCKS = ("p", "li", "dt", "dd", "td", "th", "blockquote", "pre", "figcaption", "summary", "caption")
HEADINGS = ("h1", "h2", "h3", "h4", "h5", "h6")
_WS = re.compile(r"\s+")
_QUESTION = re.compile(r"^(what|how|why|when|where|which|who|whom|whose|is|are|can|could|do|does|did|should|will|would|"
                       r"was|were|has|have)\b.*|.*\?\s*$", re.I)
_SPA = ('id="root"></div>', 'id="app"></div>', 'id="__next"></div>', "__NEXT_DATA__", "ng-version=", "data-reactroot",
        "window.__NUXT__", "data-server-rendered", "id=\"___gatsby\"")
_SOCIAL = ("facebook.com", "twitter.com", "x.com", "linkedin.com", "instagram.com", "youtube.com", "tiktok.com",
           "pinterest.com", "t.co", "wa.me", "whatsapp.com", "threads.net")


def tokens(text: Optional[str]) -> int:
    """Estimated tokens: one per four characters."""
    return math.ceil(len(text or "") / 4)


def clean(text: Optional[str]) -> str:
    return re.sub(r"\s+([,.;:!?)])", r"\1", _WS.sub(" ", text or "")).strip()


def words(text: Optional[str]) -> int:
    return len((text or "").split())


def is_question(text: str) -> bool:
    t = clean(text)
    return 8 <= len(t) <= 220 and bool(_QUESTION.match(t))


def _host(url: str) -> str:
    return (urlsplit(url).hostname or "").lower().removeprefix("www.")


def _hidden(el: Tag) -> bool:
    if el.has_attr("hidden") or (el.get("aria-hidden") == "true" and el.name not in ("html", "body")):
        return True
    style = (el.get("style") or "").replace(" ", "").lower()
    return "display:none" in style or "visibility:hidden" in style


def _text(el: Tag) -> str:
    return clean(el.get_text(" ", strip=True))


def _jsonld(soup: BeautifulSoup) -> List[Dict[str, Any]]:
    out = []
    for i, s in enumerate(soup.find_all("script", attrs={"type": re.compile(r"application/ld\+json", re.I)})):
        raw = (s.string or s.get_text() or "").strip()
        entry: Dict[str, Any] = {"index": i, "chars": len(raw), "ok": False, "error": None, "items": []}
        try:
            data = json.loads(raw)
            entry["ok"] = True
            entry["items"] = _flatten(data)
        except (ValueError, TypeError) as exc:
            entry["error"] = str(exc)[:200]
            entry["excerpt"] = raw[:300]
        out.append(entry)
    return out


def _flatten(data: Any) -> List[Dict[str, Any]]:
    """Top-level JSON-LD objects with an @type, including those inside @graph and arrays."""
    items: List[Dict[str, Any]] = []

    def walk(x: Any, depth: int = 0) -> None:
        if depth > 3:
            return
        if isinstance(x, list):
            for y in x:
                walk(y, depth + 1)
        elif isinstance(x, dict):
            if "@graph" in x:
                walk(x["@graph"], depth + 1)
            if x.get("@type"):
                items.append(x)

    walk(data)
    return items[:60]


def types_of(item: Dict[str, Any]) -> List[str]:
    t = item.get("@type")
    return [str(x) for x in (t if isinstance(t, list) else [t]) if x]


def _main(body: Tag) -> Tuple[Tag, str]:
    m = body.find("main") or body.find(attrs={"role": "main"})
    total = words(_text(body)) or 1
    if m is not None and (words(_text(m)) >= 40 or words(_text(m)) / total >= 0.5):
        return m, "main_element"
    arts = [a for a in body.find_all("article") if words(_text(a)) >= 40]
    if arts:
        return max(arts, key=lambda a: len(_text(a))), "article_element"
    return body, "body_without_boilerplate"


def _blocks(root: Tag, skip_boiler: bool) -> List[Dict[str, Any]]:
    """Text blocks in reading order: headings, paragraphs, list items, table cells, Q&A parts."""
    out: List[Dict[str, Any]] = []
    for el in root.find_all(list(HEADINGS) + list(BLOCKS) + ["div"]):
        if skip_boiler and el.find_parent(list(BOILER)) is not None:
            continue
        if any(p.name in BLOCKS for p in el.parents if isinstance(p, Tag)) and el.name not in HEADINGS:
            continue  # nested block: its text is already in the parent block
        if el.name == "div":
            # A div holding text directly (no block children) is a paragraph in practice.
            if el.find(list(HEADINGS) + list(BLOCKS) + ["div"]):
                continue
            direct = clean(" ".join(str(c) for c in el.children if isinstance(c, NavigableString) and not isinstance(c, Comment)))
            t = _text(el)
            if words(t) < 6 or len(direct) < 20:
                continue
            out.append({"type": "p", "text": t[:4000], "tag": "div"})
            continue
        t = _text(el)
        if not t:
            continue
        b: Dict[str, Any] = {"type": "heading" if el.name in HEADINGS else el.name, "text": t[:4000]}
        if el.name in HEADINGS:
            b["level"] = int(el.name[1])
        if el.name == "p":
            b["links"] = [a.get("href") for a in el.find_all("a", href=True)][:10]
        out.append(b)
    return out


def _tables(root: Tag) -> List[Dict[str, Any]]:
    out = []
    for t in root.find_all("table")[:30]:
        rows = t.find_all("tr")
        cols = max((len(r.find_all(["td", "th"])) for r in rows), default=0)
        headers = [_text(th)[:80] for th in t.find_all("th")][:12]
        out.append({"rows": len(rows), "cols": cols, "headers": headers, "has_header": bool(t.find("th") or t.find("thead")),
                    "caption": _text(t.find("caption"))[:120] if t.find("caption") else None,
                    "nested": t.find("table") is not None, "text": _text(t)[:600]})
    return out


def _lists(root: Tag) -> List[Dict[str, Any]]:
    out = []
    for lst in root.find_all(["ul", "ol"])[:80]:
        if lst.find_parent(list(BOILER)) is not None or lst.find_parent("nav") is not None:
            continue
        items = [_text(li)[:300] for li in lst.find_all("li", recursive=False)]
        if items:
            out.append({"ordered": lst.name == "ol", "items": items[:30], "count": len(items)})
    for dl in root.find_all("dl")[:20]:
        out.append({"ordered": False, "definition": True, "items": [_text(dt)[:200] for dt in dl.find_all("dt")][:30],
                    "count": len(dl.find_all("dt"))})
    return out


def _faq(root: Tag, blocks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Question-and-answer pairs and how each question is marked up."""
    out: List[Dict[str, Any]] = []
    for d in root.find_all("details")[:40]:
        s = d.find("summary")
        if s is not None:
            q = _text(s)
            a = clean(_text(d)[len(q):])
            out.append({"q": q[:220], "a": a[:600], "markup": "details"})
    for dl in root.find_all("dl")[:20]:
        for dt in dl.find_all("dt"):
            dd = dt.find_next_sibling("dd")
            if is_question(_text(dt)) and dd is not None:
                out.append({"q": _text(dt)[:220], "a": _text(dd)[:600], "markup": "definition_list"})
    seen = {x["q"] for x in out}
    for i, b in enumerate(blocks):
        if b["type"] == "heading" and is_question(b["text"]) and b["text"] not in seen:
            nxt = next((x for x in blocks[i + 1:i + 4] if x["type"] != "heading" and words(x["text"]) >= 6), None)
            if nxt is not None:
                out.append({"q": b["text"][:220], "a": nxt["text"][:600], "markup": "heading"})
        elif b["type"] == "p" and re.match(r"^(q[:.)]|question[:.])\s*", b["text"], re.I):
            out.append({"q": b["text"][:220], "a": "", "markup": "paragraph"})
    return out[:60]


def _dates(soup: BeautifulSoup, metas: Dict[str, str]) -> Dict[str, Any]:
    times = []
    for t in soup.find_all("time")[:20]:
        v = t.get("datetime") or _text(t)
        if v:
            times.append({"value": v[:40], "itemprop": t.get("itemprop"), "text": _text(t)[:60]})
    return {"published_meta": metas.get("article:published_time") or metas.get("date") or metas.get("dc.date")
            or metas.get("publish_date") or metas.get("pubdate"),
            "modified_meta": metas.get("article:modified_time") or metas.get("og:updated_time") or metas.get("last-modified"),
            "time_tags": times}


def _byline(soup: BeautifulSoup, metas: Dict[str, str]) -> Dict[str, Any]:
    found: List[Dict[str, str]] = []
    if metas.get("author"):
        found.append({"source": "meta author", "value": metas["author"][:120]})
    for a in soup.find_all(["a", "link"], rel=lambda r: r and "author" in (r if isinstance(r, list) else [r]))[:3]:
        found.append({"source": "rel=author", "value": (_text(a) or a.get("href") or "")[:120]})
    for el in soup.find_all(attrs={"itemprop": "author"})[:3]:
        found.append({"source": "itemprop=author", "value": _text(el)[:120]})
    for el in soup.find_all(class_=re.compile(r"(^|[-_ ])(author|byline)([-_ ]|$)", re.I))[:3]:
        t = _text(el)
        if 2 <= words(t) <= 25:
            found.append({"source": "byline element", "value": t[:120]})
    return {"candidates": found[:8]}


def _resources(soup: BeautifulSoup, base: str) -> Dict[str, Any]:
    scripts = soup.find_all("script")
    ext = [urljoin(base, s["src"]) for s in scripts if s.get("src")]
    css = [urljoin(base, link["href"]) for link in soup.find_all("link", href=True)
           if "stylesheet" in (link.get("rel") or [])]
    inline = sum(len(s.get_text() or "") for s in scripts if not s.get("src")
                 and not re.search(r"ld\+json", s.get("type") or "", re.I))
    styles = sum(len(s.get_text() or "") for s in soup.find_all("style"))
    return {"script_count": len(scripts), "script_srcs": ext[:80], "stylesheets": css[:40],
            "inline_script_chars": inline, "inline_style_chars": styles}


def _overhead(soup: BeautifulSoup) -> Dict[str, int]:
    """Characters of markup that carry no content: style/class attributes and inline SVG repeated on the page."""
    attr = 0
    for el in soup.find_all(True):
        for k in ("class", "style"):
            v = el.get(k)
            if v:
                attr += len(" ".join(v) if isinstance(v, list) else str(v)) + len(k) + 3
        for k, v in el.attrs.items():
            if k.startswith("data-") and isinstance(v, str):
                attr += len(v) + len(k) + 3
    svgs: Dict[str, int] = {}
    for s in soup.find_all("svg"):
        h = str(s)
        svgs[h] = svgs.get(h, 0) + 1
    repeated_svg = sum(len(h) * (n - 1) for h, n in svgs.items() if n > 1)
    all_svg = sum(len(h) * n for h, n in svgs.items())
    return {"attribute_chars": attr, "svg_chars": all_svg, "repeated_svg_chars": repeated_svg}


def simhash(text: str) -> int:
    toks = re.findall(r"[a-z0-9]+", text.lower())
    grams = [" ".join(toks[i:i + 3]) for i in range(max(0, len(toks) - 2))] or toks
    v = [0] * 64
    for g in grams:
        h = int(hashlib.md5(g.encode()).hexdigest()[:16], 16)
        for i in range(64):
            v[i] += 1 if (h >> i) & 1 else -1
    return sum(1 << i for i in range(64) if v[i] > 0)


def hamming(a: int, b: int) -> int:
    return bin(a ^ b).count("1")


def extract(html: str, url: str) -> Dict[str, Any]:
    """Parse ``html`` (as served at ``url``) into a document. Never raises on bad HTML."""
    html = (html or "")[:MAX_HTML]
    soup = BeautifulSoup(html, "lxml")
    metas: Dict[str, str] = {}
    for m in soup.find_all("meta"):
        k = (m.get("name") or m.get("property") or m.get("http-equiv") or m.get("itemprop") or "").strip().lower()
        if k and m.get("content") is not None and k not in metas:
            metas[k] = clean(m.get("content"))[:500]
    canon = [urljoin(url, link["href"]) for link in soup.find_all("link", href=True)
             if "canonical" in [r.lower() for r in (link.get("rel") or [])]]
    jsonld = _jsonld(soup)
    micro = sorted({str(e.get("itemtype")).rstrip("/").split("/")[-1] for e in soup.find_all(attrs={"itemtype": True})})[:20]
    title = _text(soup.title) if soup.title else ""
    resources = _resources(soup, url)
    spa = [m for m in _SPA if m in html]
    full_raw_text = clean(soup.get_text(" ", strip=True)) if soup.body else ""
    try:
        overhead = _overhead(soup)
    except Exception:  # noqa: BLE001 - overhead is a statistic, never a reason to fail the grade
        overhead = {"attribute_chars": 0, "svg_chars": 0, "repeated_svg_chars": 0}

    for el in soup.find_all(DROP):
        el.decompose()
    for el in [e for e in soup.find_all(True) if _hidden(e)]:
        if not el.decomposed:
            el.decompose()
    body = soup.body or soup
    nav_text = " ".join(_text(n) for n in body.find_all(list(BOILER)) if n.find_parent(list(BOILER)) is None)
    full_text = _text(body)
    main, method = _main(body)
    skip = method == "body_without_boilerplate"
    blocks = _blocks(main, skip)
    if skip:
        main_text = clean(" ".join(b["text"] for b in blocks))
    else:
        main_text = _text(main)
    headings = [{"level": int(h.name[1]), "text": _text(h)[:300]} for h in body.find_all(HEADINGS)
                if not (skip and h.find_parent(list(BOILER)) is not None)]

    page_host = _host(url)
    ext_links: List[Dict[str, str]] = []
    int_links = 0
    for a in main.find_all("a", href=True):
        if skip and a.find_parent(list(BOILER)) is not None:
            continue
        href = urljoin(url, a["href"])
        if not href.startswith("http"):
            continue
        h = _host(href)
        if h and h != page_host and not h.endswith("." + page_host):
            if not any(h == s or h.endswith("." + s) for s in _SOCIAL):
                ext_links.append({"href": href[:300], "text": _text(a)[:120]})
        else:
            int_links += 1
    nav_links = sum(len(n.find_all("a")) for n in body.find_all("nav"))

    para_texts = [b["text"] for b in blocks if b["type"] == "p"]
    dup = {}
    for p in para_texts:
        if words(p) >= 12:
            k = p.lower()
            dup[k] = dup.get(k, 0) + 1
    repeated = [{"text": k[:160], "times": n} for k, n in dup.items() if n > 1][:10]
    semantic = {t: len(body.find_all(t)) for t in ("main", "article", "section", "header", "nav", "footer", "aside",
                                                   "time", "figure", "address")}
    semantic["div"] = len(body.find_all("div"))

    return {
        "extractor_version": EXTRACTOR_VERSION,
        "url": url,
        "lang": (soup.html.get("lang") if soup.html else None),
        "title": title[:300],
        "meta_description": metas.get("description"),
        "metas": {k: v for k, v in metas.items() if k in (
            "description", "robots", "googlebot", "author", "article:published_time", "article:modified_time",
            "og:updated_time", "og:type", "og:title", "date", "dc.date", "publish_date", "pubdate", "last-modified",
            "article:author", "generator")},
        "canonicals": canon[:5],
        "jsonld": jsonld,
        "microdata_types": micro,
        "main_method": method,
        "blocks": blocks[:1500],
        "headings": headings[:300],
        "tables": _tables(main),
        "lists": _lists(main),
        "faq": _faq(main, blocks),
        "dates": _dates(soup, metas),
        "byline": _byline(soup, metas),
        "external_links": ext_links[:80],
        "internal_links_in_content": int_links,
        "nav_link_count": nav_links,
        "repeated_paragraphs": repeated,
        "semantic": semantic,
        "resources": resources,
        "spa_markers": spa,
        "stats": {
            "html_chars": len(html),
            "html_tokens": tokens(html),
            "full_text_tokens": tokens(full_text),
            "main_text_tokens": tokens(main_text),
            "nav_text_tokens": tokens(nav_text),
            "raw_text_words": words(full_raw_text),
            "main_words": words(main_text),
            "main_start_token": _start(full_text, blocks),
            **overhead,
        },
        "main_text": main_text[:200_000],
        "content_sha256": hashlib.sha256(clean(main_text).lower().encode()).hexdigest(),
        "simhash": str(simhash(main_text)),
    }


def _start(full_text: str, blocks: List[Dict[str, Any]]) -> Optional[int]:
    """Token offset in the whole page text where the first real paragraph of main content appears."""
    first = next((b["text"] for b in blocks if b["type"] == "p" and words(b["text"]) >= 12), None)
    if not first:
        return None
    i = full_text.find(first[:80])
    return None if i < 0 else tokens(full_text[:i])


def from_text(text: str, title: str = "", url: str = "draft:") -> Dict[str, Any]:
    """A draft written as Markdown or plain text, converted to minimal HTML and extracted like a page."""
    out: List[str] = []
    for raw in (text or "").replace("\r\n", "\n").split("\n\n"):
        chunk = raw.strip()
        if not chunk:
            continue
        lines = chunk.split("\n")
        m = re.match(r"^(#{1,6})\s+(.*)", lines[0])
        if m:
            out.append(f"<h{len(m.group(1))}>{_esc(m.group(2))}</h{len(m.group(1))}>")
            lines = lines[1:]
            if not lines:
                continue
        if all(re.match(r"^\s*([-*+]|\d+[.)])\s+", ln) for ln in lines):
            tag = "ol" if re.match(r"^\s*\d", lines[0]) else "ul"
            out.append(f"<{tag}>" + "".join(f"<li>{_esc(re.sub(r'^\s*([-*+]|[0-9]+[.)])\s+', '', ln))}</li>" for ln in lines) + f"</{tag}>")
        elif all(ln.strip().startswith("|") for ln in lines) and len(lines) >= 2:
            rows = [[c.strip() for c in ln.strip().strip("|").split("|")] for ln in lines if not re.match(r"^\s*\|?\s*:?-{2,}", ln)]
            head, *rest = rows
            out.append("<table><thead><tr>" + "".join(f"<th>{_esc(c)}</th>" for c in head) + "</tr></thead><tbody>"
                       + "".join("<tr>" + "".join(f"<td>{_esc(c)}</td>" for c in r) + "</tr>" for r in rest) + "</tbody></table>")
        else:
            out.append(f"<p>{_esc(' '.join(lines))}</p>")
    html = f"<!DOCTYPE html><html><head><title>{_esc(title)}</title></head><body><main>{''.join(out)}</main></body></html>"
    return extract(html, url)


def _esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def sentences(text: str) -> List[str]:
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])", clean(text))
    return [p for p in parts if words(p) >= 3]
