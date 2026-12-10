"""AI Readiness Grader: six dimensions, each a list of explained checks.

Every check has a status (``pass``, ``warn``, ``fail``, ``not_applicable`` or ``not_measured``), a score
between 0 and 1, a weight, a plain-language detail and the evidence it was decided on. A dimension's score
is the weighted mean of its measured, applicable checks; the overall score is the weighted mean of the
measured dimensions. Checks that could not run are shown and left out of the arithmetic, never counted
as failures. Same document + same context + same ``SCORING_VERSION`` = same result.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlsplit

from app.readiness.extract import clean, is_question, sentences, types_of, words

SCORING_VERSION = "readiness-1.0"
DIMENSIONS: Dict[str, Dict[str, Any]] = {
    "crawlability": {"label": "Crawlability", "weight": 20,
                     "about": "Can search and AI crawlers reach this URL and are they allowed to use it?"},
    "parseability": {"label": "Parseability", "weight": 15,
                     "about": "Can a machine find the main content and follow its structure?"},
    "structured_data": {"label": "Structured data", "weight": 15,
                        "about": "Is schema.org markup valid, complete and consistent with what the page shows?"},
    "token_efficiency": {"label": "Token efficiency", "weight": 10,
                         "about": "How much of what a crawler downloads is content rather than markup?"},
    "trust": {"label": "Trust and evidence", "weight": 20,
              "about": "Who wrote it, when, and are its claims supported?"},
    "quotability": {"label": "Quotability", "weight": 20,
                    "about": "Does the page contain passages an AI answer can lift and attribute?"},
}
STATUS_SCORE = {"pass": 1.0, "warn": 0.5, "fail": 0.0}
SEARCH_AGENTS = ("Googlebot", "Bingbot")
AI_RETRIEVAL_AGENTS = ("OAI-SearchBot", "ChatGPT-User", "Claude-SearchBot", "PerplexityBot", "Applebot", "DuckAssistBot")
ARTICLE_TYPES = {"article", "docs"}
_STAT = re.compile(r"(\d+(?:[.,]\d+)?\s?(%|percent|x\b|×|times|million|billion|thousand|k\b|m\b|bn\b|hours?|days?|minutes?|"
                   r"seconds?|ms\b|users|customers|companies|teams|countries)|[$€£₹¥]\s?\d|\b(19|20)\d{2}\b)", re.I)
_ATTRIB = re.compile(r"\b(according to|source[sd]?:|reported by|study|survey|research by|data from|per the|cited in|"
                     r"published by|found that|report(?:ed)? (?:by|from))\b", re.I)
_HYPE = re.compile(r"\b(best|leading|#1|number one|no\. ?1|world'?s (?:best|leading|first|largest|most)|fastest|cheapest|"
                   r"guaranteed|revolutionary|unparalleled|unmatched|industry[- ]leading|cutting[- ]edge|best[- ]in[- ]class|"
                   r"most (?:trusted|popular|advanced|powerful|reliable)|state[- ]of[- ]the[- ]art|game[- ]chang\w*|top[- ]rated)\b", re.I)
_DEFINE = re.compile(r"^[A-Z0-9][\w\s\-'’().,&/]{1,80}?\s(is|are|refers to|means|describes|is defined as)\s(a|an|the|one|any|how|when|what)\b", re.I)
_PRONOUN_START = re.compile(r"^(this|it|they|these|those|that|he|she|we|its|their|such|here)\b", re.I)
_SELF = re.compile(r"^(we|i|you|our|my|your|it|this|they|these|that)\b", re.I)


# ------------------------------------------------------------------------------ helpers
def check(cid: str, label: str, status: str, *, detail: str, evidence: Any = None, score: Optional[float] = None,
          weight: float = 1.0) -> Dict[str, Any]:
    if score is None:
        score = STATUS_SCORE.get(status)
    return {"id": cid, "label": label, "status": status, "score": None if score is None else round(score, 4),
            "weight": weight, "detail": detail, "evidence": evidence}


def _na(cid: str, label: str, why: str, weight: float = 1.0) -> Dict[str, Any]:
    return check(cid, label, "not_applicable", detail=why, weight=weight)


def _nm(cid: str, label: str, why: str, weight: float = 1.0) -> Dict[str, Any]:
    return check(cid, label, "not_measured", detail=why, weight=weight)


def _by_ratio(x: float, good: float, ok: float) -> str:
    return "pass" if x >= good else "warn" if x >= ok else "fail"


def _path(url: str) -> str:
    return (urlsplit(url).path or "/").lower()


def _host(url: str) -> str:
    return (urlsplit(url).hostname or "").lower().removeprefix("www.")


def _parse_date(v: Any) -> Optional[datetime]:
    if not v or not isinstance(v, str):
        return None
    s = v.strip()
    for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S.%f%z", "%Y-%m-%dT%H:%M%z", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d",
                "%Y-%m", "%B %d, %Y", "%b %d, %Y", "%d %B %Y", "%d %b %Y"):
        try:
            d = datetime.strptime(s.replace("Z", "+00:00") if "%z" in fmt else s, fmt)
            return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    m = re.match(r"^(\d{4}-\d{2}-\d{2})", s)
    if m:
        return datetime.strptime(m.group(1), "%Y-%m-%d").replace(tzinfo=timezone.utc)
    return None


def _overlap(a: str, b: str) -> float:
    ta = set(re.findall(r"[a-z0-9]+", (a or "").lower()))
    tb = set(re.findall(r"[a-z0-9]+", (b or "").lower()))
    return len(ta & tb) / max(1, min(len(ta), len(tb))) if ta and tb else 0.0


def _visible(needle: Any, text_lower: str) -> bool:
    if not isinstance(needle, (str, int, float)):
        return False
    n = clean(str(needle)).lower()
    if not n:
        return False
    if n in text_lower:
        return True
    if re.fullmatch(r"[\d.,]+", n):  # 49.00 shown as 49 or 49.0
        try:
            f = float(n.replace(",", ""))
            alts = {f"{f:g}", f"{f:.2f}", f"{f:,.2f}", f"{f:,.0f}", f"{int(f)}" if f == int(f) else f"{f:g}"}
            return any(a in text_lower for a in alts)
        except ValueError:
            return False
    return False


def page_type(doc: Dict[str, Any], override: Optional[str] = None) -> str:
    if override:
        return override
    path = _path(doc.get("url") or "")
    types = {t.lower() for e in doc.get("jsonld") or [] for it in e.get("items") or [] for t in types_of(it)}
    og = (doc.get("metas") or {}).get("og:type", "").lower()
    if path in ("", "/") or re.fullmatch(r"/(index\.html?|home)?", path):
        return "home"
    if re.search(r"(-vs-|/vs/|/compare|/comparison|alternatives?)", path):
        return "comparison"
    if re.search(r"/(pricing|plans)(/|$)", path):
        return "pricing"
    if re.search(r"/(faq|faqs)(/|$)", path):
        return "faq"
    if types & {"product"} or re.search(r"/(products?|shop|store|p)/", path):
        return "product"
    if re.search(r"/(docs?|documentation|help|support|kb|knowledge-base|guides?/api)(/|$)", path):
        return "docs"
    if types & {"article", "blogposting", "newsarticle", "techarticle"} or og == "article" or \
            re.search(r"/(blog|news|articles?|guides?|insights|resources|learn|posts?)/", path):
        return "article"
    if types & {"service"} or re.search(r"/(services?|solutions?)(/|$)", path):
        return "service"
    if re.search(r"/(about|company|team)(/|$)", path):
        return "about"
    return "other"


# ------------------------------------------------------------------------------ A. crawlability
def crawlability(doc: Dict[str, Any], ctx: Dict[str, Any]) -> List[Dict[str, Any]]:
    if ctx.get("source") == "draft":
        why = "A draft has no URL yet. Crawlability is checked once it is published."
        return [_na(c, label, why) for c, label in (("http_status", "HTTP response"), ("redirects", "Redirect chain"))]
    out: List[Dict[str, Any]] = []
    status = ctx.get("status_code")
    url = ctx.get("final_url") or doc.get("url") or ""
    if status is None:
        out.append(_nm("http_status", "HTTP response", ctx.get("fetch_error") or "The URL was not fetched.", 3))
    else:
        st = "pass" if status == 200 else "warn" if 200 < status < 300 else "fail"
        out.append(check("http_status", "HTTP response", st, weight=3, evidence={"status": status, "url": url},
                         detail=f"The page answered HTTP {status}." + ("" if st == "pass" else
                                " Crawlers only use pages that answer 200.")))
    chain = ctx.get("redirect_chain") or []
    hops = len(chain)
    hosts = {_host(h.get("url") or "") for h in chain} | {_host(url)}
    if ctx.get("redirect_chain") is None:
        out.append(_nm("redirects", "Redirect chain", "Redirects were not recorded for this source."))
    else:
        st = "pass" if hops <= 1 else "warn" if hops == 2 else "fail"
        out.append(check("redirects", "Redirect chain", st, evidence={"hops": chain, "final_url": url},
                         detail="No redirects." if hops == 0 else f"{hops} redirect{'s' if hops > 1 else ''} before the page"
                         + (" (across hosts)" if len(hosts) > 1 else "") + "." + (" Each hop costs crawl budget and some "
                         "fetchers stop after a few." if hops > 1 else "")))

    # Indexing directives: meta robots and X-Robots-Tag.
    directives = " ".join(filter(None, [(doc.get("metas") or {}).get("robots"), (doc.get("metas") or {}).get("googlebot"),
                                        (ctx.get("headers") or {}).get("x-robots-tag")])).lower()
    if "noindex" in directives:
        out.append(check("indexing", "Indexing directives", "fail", weight=3, evidence={"directives": directives},
                         detail="The page asks not to be indexed (noindex). Search engines and the AI answers built on "
                                "them will drop it."))
    elif "nosnippet" in directives or re.search(r"max-snippet\s*:\s*0\b", directives):
        out.append(check("indexing", "Indexing directives", "fail", weight=2, evidence={"directives": directives},
                         detail="nosnippet / max-snippet:0 forbids quoting this page. Google applies it to AI Overviews too."))
    else:
        out.append(check("indexing", "Indexing directives", "pass", weight=2, evidence={"directives": directives or None},
                         detail="No noindex or nosnippet directive."))

    robots = ctx.get("robots_txt")
    if robots is None:
        out.append(_nm("robots_search", "Robots permissions", ctx.get("robots_note") or "robots.txt was not checked.", 3))
        out.append(_nm("ai_crawlers", "AI crawler accessibility", "robots.txt was not checked.", 2))
        out.append(_nm("blocked_resources", "Blocked resources", "robots.txt was not checked."))
    else:
        from app.crawl.robots import evaluate_robots

        path = urlsplit(url).path or "/"
        if urlsplit(url).query:
            path += "?" + urlsplit(url).query
        decide = {a: evaluate_robots(robots, path, a) for a in SEARCH_AGENTS + AI_RETRIEVAL_AGENTS}
        blocked_search = [a for a in SEARCH_AGENTS if not decide[a].allowed]
        blocked_ai = [a for a in AI_RETRIEVAL_AGENTS if not decide[a].allowed]
        ev = {a: {"allowed": d.allowed, "group": d.matched_group, "rule": d.matched_rule} for a, d in decide.items()}
        if blocked_search:
            out.append(check("robots_search", "Robots permissions", "fail", weight=3, evidence=ev,
                             detail=f"robots.txt blocks {', '.join(blocked_search)} from this URL. AI Overviews, Copilot "
                                    "and many AI answers draw on these search indexes."))
        else:
            out.append(check("robots_search", "Robots permissions", "pass", weight=3, evidence=ev,
                             detail="Googlebot and Bingbot may crawl this URL."))
        ai_share = 1 - len(blocked_ai) / len(AI_RETRIEVAL_AGENTS)
        out.append(check("ai_crawlers", "AI crawler accessibility", _by_ratio(ai_share, 1.0, 0.5), score=ai_share, weight=2,
                         evidence=ev, detail="All AI search and answer crawlers may fetch this URL." if not blocked_ai else
                         f"Blocked for {', '.join(blocked_ai)}. Those assistants cannot read this page to cite it. "
                         "Training crawlers (GPTBot, ClaudeBot, Google-Extended) are not counted here: blocking them is a "
                         "policy choice that does not stop citation."))
        own = _host(url)
        res = [r for r in ((doc.get("resources") or {}).get("script_srcs") or []) + ((doc.get("resources") or {}).get("stylesheets") or [])
               if _host(r) == own]
        blocked_res = [r for r in res if not evaluate_robots(robots, urlsplit(r).path or "/", "Googlebot").allowed]
        if not res:
            out.append(_na("blocked_resources", "Blocked resources", "The page loads no scripts or stylesheets from its own host."))
        else:
            out.append(check("blocked_resources", "Blocked resources", "pass" if not blocked_res else "warn",
                             evidence={"checked": len(res), "blocked": blocked_res[:20]},
                             detail="Scripts and stylesheets on this host are crawlable." if not blocked_res else
                             f"{len(blocked_res)} script or stylesheet URL(s) are blocked by robots.txt, so Google cannot "
                             "render the page as visitors see it."))

    canon = doc.get("canonicals") or []
    if not canon:
        out.append(check("canonical", "Canonical URL", "warn", evidence={"canonicals": []},
                         detail="No canonical link. Engines must guess which URL represents this content."))
    elif len({c.rstrip("/") for c in canon}) > 1:
        out.append(check("canonical", "Canonical URL", "fail", evidence={"canonicals": canon},
                         detail="Several different canonical links; engines ignore all of them."))
    else:
        from app.agent_pages.service import url_key

        try:
            same = url_key(canon[0]) == url_key(url)
        except ValueError:
            same = False
        out.append(check("canonical", "Canonical URL", "pass" if same else "warn", evidence={"canonical": canon[0], "url": url},
                         detail="The canonical points to this URL." if same else
                         f"The canonical points to {canon[0]}. Engines will treat that URL as the source and cite it instead."))

    sm = ctx.get("sitemap_urls")
    if sm is None:
        out.append(_nm("sitemap", "Sitemap inclusion", ctx.get("sitemap_note") or "The sitemap was not read."))
    else:
        from app.agent_pages.service import url_key

        try:
            key = url_key(url).split("?")[0]
        except ValueError:
            key = url
        found = key in set(sm)
        out.append(check("sitemap", "Sitemap inclusion", "pass" if found else "warn",
                         evidence={"sitemap_urls": len(sm), "url_key": key},
                         detail="Listed in the sitemap." if found else
                         f"Not in the sitemap ({len(sm)} URLs read). Sitemaps are how crawlers find and refresh pages."))

    st = doc.get("stats") or {}
    raw_words = st.get("main_words", 0)
    scripts = (doc.get("resources") or {}).get("script_count", 0)
    rendered = ctx.get("rendered_words")
    spa = doc.get("spa_markers") or []
    ev = {"words_in_html": raw_words, "scripts": scripts, "framework_markers": spa, "words_after_rendering": rendered}
    if rendered and rendered >= 80 and raw_words < 0.5 * rendered:
        out.append(check("rendering", "Rendering dependencies", "fail", weight=3, evidence=ev,
                         detail=f"Only {raw_words} of {rendered} words are in the HTML; the rest appear after JavaScript runs. "
                                "GPTBot, ClaudeBot and PerplexityBot do not run JavaScript."))
    elif raw_words < 60 and (spa or scripts >= 5):
        out.append(check("rendering", "Rendering dependencies", "fail", weight=3, evidence=ev,
                         detail=f"The HTML holds only {raw_words} words of content and {scripts} scripts"
                                + (f" ({', '.join(spa[:2])})" if spa else "") + ". The content is probably drawn by JavaScript, "
                                "which most AI crawlers do not run."))
    elif rendered and raw_words < 0.8 * rendered:
        out.append(check("rendering", "Rendering dependencies", "warn", weight=3, evidence=ev,
                         detail=f"{raw_words} of {rendered} words are in the HTML. Some content needs JavaScript."))
    else:
        out.append(check("rendering", "Rendering dependencies", "pass", weight=3, evidence=ev,
                         detail="The content is in the HTML without running JavaScript."))
    return out


# ------------------------------------------------------------------------------ B. parseability
def parseability(doc: Dict[str, Any], ctx: Dict[str, Any]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    st = doc.get("stats") or {}
    mw = st.get("main_words", 0)
    method = doc.get("main_method")
    label = {"main_element": "a <main> element", "article_element": "an <article> element",
             "body_without_boilerplate": "the body with header, navigation and footer removed"}.get(method, method)
    s = "pass" if method != "body_without_boilerplate" and mw >= 150 else "warn" if mw >= 150 else "fail"
    out.append(check("main_content", "Main content extraction", s, weight=2, evidence={"method": method, "words": mw},
                     detail=f"Main content found in {label}: {mw} words."
                     + (" Too little text to answer questions from." if mw < 150 else "")
                     + (" Without <main> or <article>, extractors guess where the content is." if method == "body_without_boilerplate" else "")))
    sem = doc.get("semantic") or {}
    have = [t for t in ("main", "article", "section", "header", "nav", "footer", "time", "figure") if sem.get(t)]
    score = min(1.0, len(have) / 5)
    out.append(check("semantic_html", "Semantic HTML", _by_ratio(score, 0.8, 0.4), score=score,
                     evidence={"elements": sem}, detail=f"Uses {', '.join('<' + t + '>' for t in have) or 'no semantic elements'}"
                     f" alongside {sem.get('div', 0)} <div> elements."))

    hs = doc.get("headings") or []
    h1 = [h for h in hs if h["level"] == 1]
    skips = [f"h{a['level']}→h{b['level']}" for a, b in zip(hs, hs[1:]) if b["level"] > a["level"] + 1]
    empty = [h for h in hs if not h["text"]]
    problems = []
    if not h1:
        problems.append("no H1")
    elif len(h1) > 1:
        problems.append(f"{len(h1)} H1 headings")
    if skips:
        problems.append(f"skipped levels ({', '.join(sorted(set(skips))[:4])})")
    if empty:
        problems.append(f"{len(empty)} empty heading(s)")
    if len(hs) < 2 and mw > 400:
        problems.append("long content with almost no headings")
    s = "fail" if not h1 or (len(hs) < 2 and mw > 400) else "warn" if problems else "pass"
    out.append(check("headings", "Heading hierarchy", s, weight=2, evidence={"outline": hs[:40]},
                     detail="One H1 and a clean outline." if not problems else "Problems: " + "; ".join(problems) + "."))

    paras = [b["text"] for b in doc.get("blocks") or [] if b["type"] == "p"]
    if not paras:
        out.append(check("paragraphs", "Paragraph structure", "fail", detail="No paragraphs found in the main content.", evidence={}))
    else:
        lens = [words(p) for p in paras]
        walls = [p[:120] for p, n in zip(paras, lens) if n > 200]
        avg = sum(lens) / len(lens)
        s = "pass" if not walls and avg <= 120 else "warn" if len(walls) <= 2 else "fail"
        out.append(check("paragraphs", "Paragraph structure", s, evidence={"paragraphs": len(paras), "average_words": round(avg),
                         "over_200_words": walls[:5]}, detail=f"{len(paras)} paragraphs, {round(avg)} words on average"
                         + (f"; {len(walls)} run over 200 words, which is hard to quote." if walls else ".")))

    tables = doc.get("tables") or []
    if not tables:
        out.append(_na("tables", "Table readability", "No tables."))
    else:
        bad = [t for t in tables if not t["has_header"] or t["nested"] or t["cols"] < 2]
        s = "pass" if not bad else "warn" if len(bad) < len(tables) else "fail"
        out.append(check("tables", "Table readability", s, evidence={"tables": tables[:10]},
                         detail=f"{len(tables)} table(s)" + ("; all have header cells." if not bad else
                         f"; {len(bad)} lack header cells, are nested or have one column, so rows lose their meaning when extracted.")))

    lists = [x for x in doc.get("lists") or [] if not x.get("definition")]
    fake = [p[:100] for p in paras if re.match(r"^\s*(•|·|▪|–|-|\*|\d+[.)])\s", p)]
    if not lists and not fake:
        out.append(_na("lists", "List readability", "No lists."))
    else:
        s = "pass" if not fake else "warn"
        out.append(check("lists", "List readability", s, evidence={"lists": len(lists), "paragraphs_that_look_like_list_items": fake[:5]},
                         detail=f"{len(lists)} real list(s)" + (f"; {len(fake)} paragraph(s) are typed as bullets rather than "
                                                                "marked up as <ul>/<ol>." if fake else ".")))

    faq = doc.get("faq") or []
    if not faq:
        out.append(_na("faq_structure", "FAQ structure", "No question-and-answer content."))
    else:
        weak = [f for f in faq if f["markup"] == "paragraph" or not f["a"]]
        s = "pass" if not weak else "warn" if len(weak) < len(faq) else "fail"
        out.append(check("faq_structure", "FAQ structure", s, evidence={"pairs": faq[:12]},
                         detail=f"{len(faq)} question(s); " + ("each is a heading, <summary> or <dt> followed by its answer."
                                                               if not weak else f"{len(weak)} are plain paragraphs or have no answer next to them.")))

    full, nav = st.get("full_text_tokens", 0), st.get("nav_text_tokens", 0)
    if full:
        share = nav / full
        s = "pass" if share <= 0.25 else "warn" if share <= 0.5 else "fail"
        out.append(check("navigation_overhead", "Navigation overhead", s, score=max(0.0, 1 - share * 1.5),
                         evidence={"navigation_tokens": nav, "page_text_tokens": full, "nav_links": doc.get("nav_link_count")},
                         detail=f"Header, navigation and footer are {share:.0%} of the page text ({doc.get('nav_link_count', 0)} navigation links)."))
    rep = doc.get("repeated_paragraphs") or []
    dups = ctx.get("duplicates")
    ev = {"repeated_in_page": rep, "near_duplicate_pages": dups}
    if dups:
        out.append(check("duplicate_content", "Duplicate content", "fail", evidence=ev,
                         detail=f"Near-identical to {len(dups)} other graded page(s), e.g. {dups[0]['url']}. Engines pick one and ignore the rest."))
    elif rep:
        out.append(check("duplicate_content", "Duplicate content", "warn", evidence=ev,
                         detail=f"{len(rep)} paragraph(s) appear more than once on the page."))
    else:
        out.append(check("duplicate_content", "Duplicate content", "pass", evidence=ev,
                         detail="No repeated paragraphs" + ("; no near-duplicate pages among those graded." if dups is not None else ".")))
    return out


# ------------------------------------------------------------------------------ C. structured data
REQUIRED: Dict[str, Tuple[List[str], List[str]]] = {
    # type: (required, recommended)
    "Organization": (["name"], ["url", "logo", "sameAs"]),
    "Product": (["name"], ["image", "description", "offers", "brand", "sku"]),
    "Article": (["headline"], ["author", "datePublished", "dateModified", "image", "publisher"]),
    "BreadcrumbList": (["itemListElement"], []),
    "Service": (["name"], ["provider", "serviceType", "areaServed", "description"]),
    "FAQPage": (["mainEntity"], []),
    "AggregateRating": (["ratingValue"], ["ratingCount", "reviewCount", "bestRating"]),
    "Review": (["reviewRating", "author"], ["itemReviewed"]),
}
FAMILY = {"organization": "Organization", "corporation": "Organization", "localbusiness": "Organization",
          "onlinestore": "Organization", "ngo": "Organization", "educationalorganization": "Organization",
          "product": "Product", "productgroup": "Product", "softwareapplication": "Product",
          "article": "Article", "blogposting": "Article", "newsarticle": "Article", "techarticle": "Article",
          "scholarlyarticle": "Article", "report": "Article",
          "breadcrumblist": "BreadcrumbList", "service": "Service", "professionalservice": "Service",
          "faqpage": "FAQPage", "aggregaterating": "AggregateRating", "review": "Review"}
EXPECTED = {"home": ["Organization"], "about": ["Organization"], "product": ["Product", "BreadcrumbList"],
            "article": ["Article", "BreadcrumbList"], "docs": ["BreadcrumbList"], "service": ["Service", "BreadcrumbList"],
            "pricing": ["BreadcrumbList"], "comparison": ["BreadcrumbList"], "faq": [], "other": []}


def _name(v: Any) -> Optional[str]:
    if isinstance(v, str):
        return v
    if isinstance(v, dict):
        return v.get("name") if isinstance(v.get("name"), str) else None
    if isinstance(v, list) and v:
        return _name(v[0])
    return None


def _items(doc: Dict[str, Any]) -> List[Tuple[str, Dict[str, Any]]]:
    out = []
    for e in doc.get("jsonld") or []:
        for it in e.get("items") or []:
            for t in types_of(it):
                fam = FAMILY.get(t.lower())
                if fam:
                    out.append((fam, it))
                    for nested in ("aggregateRating", "review"):
                        v = it.get(nested)
                        for n in (v if isinstance(v, list) else [v] if isinstance(v, dict) else []):
                            out.append(("AggregateRating" if nested == "aggregateRating" else "Review", {**n, "_parent": t}))
                    break
    return out


def _agreement(fam: str, it: Dict[str, Any], doc: Dict[str, Any], vis: str) -> Tuple[List[str], List[str]]:
    """What in the markup the page shows (ok) and what it does not (mismatches)."""
    ok, bad = [], []
    h1 = next((h["text"] for h in doc.get("headings") or [] if h["level"] == 1), "")
    title = doc.get("title") or ""
    if fam in ("Organization", "Product", "Service"):
        n = _name(it.get("name"))
        (ok if n and (_visible(n, vis) or _overlap(n, title) >= 0.6) else bad).append(f"name “{n}”")
    if fam == "Product":
        offers = it.get("offers")
        for o in (offers if isinstance(offers, list) else [offers] if isinstance(offers, dict) else [])[:3]:
            price = o.get("price") or o.get("lowPrice")
            if price is not None:
                (ok if _visible(price, vis) else bad).append(f"price {price}")
    if fam == "Article":
        hl = it.get("headline") if isinstance(it.get("headline"), str) else ""
        (ok if hl and max(_overlap(hl, h1), _overlap(hl, title)) >= 0.6 else bad).append(f"headline “{hl[:60]}”")
        a = _name(it.get("author"))
        if a:
            (ok if _visible(a, vis) else bad).append(f"author “{a}”")
        pub, mod = _parse_date(it.get("datePublished")), _parse_date(it.get("dateModified"))
        if pub and mod and mod < pub:
            bad.append("dateModified is earlier than datePublished")
    if fam == "FAQPage":
        ents = it.get("mainEntity")
        qs = [q for q in (ents if isinstance(ents, list) else [ents]) if isinstance(q, dict)]
        shown = [q for q in qs if isinstance(q.get("name"), str) and _overlap(q["name"], vis[:200000]) >= 0.8
                 and q["name"].lower()[:40] in vis]
        if qs:
            (ok if len(shown) == len(qs) else bad).append(f"{len(shown)} of {len(qs)} questions visible")
    if fam == "AggregateRating":
        rv = it.get("ratingValue")
        if rv is not None:
            (ok if _visible(rv, vis) else bad).append(f"rating {rv}")
    if fam == "BreadcrumbList":
        el = it.get("itemListElement")
        last = (el[-1] if isinstance(el, list) and el else {}) or {}
        n = _name(last.get("item")) or last.get("name") if isinstance(last, dict) else None
        if isinstance(n, str):
            (ok if max(_overlap(n, h1), _overlap(n, title)) >= 0.5 else bad).append(f"last crumb “{n}”")
    return ok, bad


def structured_data(doc: Dict[str, Any], ctx: Dict[str, Any], ptype: str) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    blocks = doc.get("jsonld") or []
    errors = [b for b in blocks if not b["ok"]]
    if not blocks:
        out.append(check("schema_syntax", "Schema syntax", "not_applicable", detail="No JSON-LD on the page."
                         + (f" Microdata types: {', '.join(doc['microdata_types'])}." if doc.get("microdata_types") else "")))
    else:
        out.append(check("schema_syntax", "Schema syntax", "fail" if errors else "pass", weight=2,
                         evidence={"blocks": len(blocks), "errors": [{"index": e["index"], "error": e["error"], "excerpt": e.get("excerpt")} for e in errors]},
                         detail=f"{len(blocks)} JSON-LD block(s)" + (f"; {len(errors)} cannot be parsed, so engines ignore them entirely."
                                                                     if errors else "; all parse.")))
    items = _items(doc)
    fams = sorted({f for f, _ in items})
    expected = EXPECTED.get(ptype, [])
    missing = [t for t in expected if t not in fams]
    if expected:
        score = 1 - len(missing) / len(expected)
        out.append(check("schema_coverage", "Expected schema for this page type", _by_ratio(score, 1.0, 0.5), score=score, weight=2,
                         evidence={"page_type": ptype, "expected": expected, "found": fams},
                         detail=f"A {ptype} page is expected to carry {', '.join(expected)}." + (f" Missing: {', '.join(missing)}." if missing else " All present.")))
    vis = (doc.get("main_text") or "").lower() + " " + (doc.get("title") or "").lower() + " " + \
          " ".join(h["text"] for h in doc.get("headings") or []).lower()
    vis_full = vis + " " + " ".join(b["text"] for b in doc.get("blocks") or []).lower()
    for fam in ("Organization", "Product", "Article", "BreadcrumbList", "Service", "FAQPage", "AggregateRating", "Review"):
        group = [it for f, it in items if f == fam]
        if not group:
            continue
        req, rec = REQUIRED[fam]
        it = group[0]
        miss_req = [k for k in req if it.get(k) in (None, "", [], {})]
        miss_rec = [k for k in rec if it.get(k) in (None, "", [], {})]
        if fam == "Product" and not any(it.get(k) for k in ("offers", "review", "aggregateRating")):
            miss_req.append("offers, review or aggregateRating (one is required for product results)")
        ok, bad = _agreement(fam, it, doc, vis_full)
        notes = []
        eligible = True
        if fam == "FAQPage":
            notes.append("Google shows FAQ rich results only for well-known government and health sites; the markup "
                         "still helps machines read the questions.")
        if fam in ("AggregateRating", "Review") and str(it.get("_parent", "")).lower() in ("organization", "localbusiness", "corporation"):
            eligible = False
            notes.append("Reviews of your own business marked up on your own site are not eligible for review stars "
                         "(self-serving reviews).")
        s = "fail" if miss_req or (bad and not ok) else "warn" if bad or miss_rec or not eligible else "pass"
        out.append(check(f"schema_{fam.lower()}", f"{fam} markup", s, weight=1.5 if fam in expected else 1,
                         evidence={"type": types_of(it), "missing_required": miss_req, "missing_recommended": miss_rec,
                                   "matches_page": ok, "not_on_page": bad, "eligible_for_rich_results": eligible,
                                   "markup": {k: v for k, v in it.items() if k != "_parent"}},
                         detail=("Missing required: " + ", ".join(miss_req) + ". " if miss_req else "")
                         + ("Not on the visible page: " + ", ".join(bad) + ". " if bad else "")
                         + ("Recommended but missing: " + ", ".join(miss_rec) + ". " if miss_rec else "")
                         + (" ".join(notes) + " " if notes else "")
                         + ("Valid and consistent with the page." if s == "pass" else "")))
    if not items and not expected and blocks:
        out.append(_na("schema_types", "Schema types", "The JSON-LD uses types this grader does not validate."))
    return out


# ------------------------------------------------------------------------------ D. token efficiency
def token_efficiency(doc: Dict[str, Any], ctx: Dict[str, Any]) -> List[Dict[str, Any]]:
    st = doc.get("stats") or {}
    html, main, full, nav = st.get("html_tokens", 0), st.get("main_text_tokens", 0), st.get("full_text_tokens", 0), st.get("nav_text_tokens", 0)
    out: List[Dict[str, Any]] = []
    if ctx.get("source") == "draft":
        return [_na("content_ratio", "Content-to-markup ratio", "A draft has no page markup yet.")]
    if not html:
        return [_nm("content_ratio", "Content-to-markup ratio", "No HTML.")]
    ratio = main / html
    out.append(check("content_ratio", "Content-to-markup ratio", _by_ratio(ratio, 0.10, 0.03), score=min(1.0, ratio / 0.10), weight=2,
                     evidence={"html_tokens": html, "content_tokens": main, "ratio": round(ratio, 4)},
                     detail=f"{main:,} content tokens in {html:,} HTML tokens ({ratio:.1%}). Every token of markup is one a crawler "
                            "with a size limit does not spend on content."))
    s = "pass" if html <= 100_000 else "warn" if html <= 250_000 else "fail"
    out.append(check("html_size", "Raw HTML size", s, evidence={"html_tokens": html, "html_chars": st.get("html_chars")},
                     detail=f"About {html:,} tokens of HTML." + ("" if s == "pass" else " Some AI fetchers truncate large pages, "
                                                                 "so content late in the HTML may never be read.")))
    if full:
        share = nav / full
        out.append(check("nav_tokens", "Navigation overhead (tokens)", _by_ratio(1 - share, 0.75, 0.5), score=1 - share,
                         evidence={"navigation_tokens": nav, "page_text_tokens": full},
                         detail=f"{nav:,} of {full:,} text tokens are header, navigation and footer."))
    rep = st.get("attribute_chars", 0) + (doc.get("resources") or {}).get("inline_script_chars", 0) \
        + (doc.get("resources") or {}).get("inline_style_chars", 0) + st.get("repeated_svg_chars", 0)
    share = rep / max(1, st.get("html_chars", 1))
    out.append(check("repeated_markup", "Repeated and decorative markup", _by_ratio(1 - share, 0.7, 0.4), score=1 - share,
                     evidence={"class_style_data_attribute_chars": st.get("attribute_chars", 0),
                               "inline_script_chars": (doc.get("resources") or {}).get("inline_script_chars", 0),
                               "inline_style_chars": (doc.get("resources") or {}).get("inline_style_chars", 0),
                               "repeated_svg_chars": st.get("repeated_svg_chars", 0)},
                     detail=f"{share:.0%} of the HTML is class/style attributes, inline scripts and styles, and repeated SVG."))
    start = st.get("main_start_token")
    if start is None or not full:
        out.append(_nm("content_position", "Important content extraction efficiency", "No main paragraph to locate."))
    else:
        s = "pass" if start <= 500 or start / full <= 0.25 else "warn" if start / full <= 0.5 else "fail"
        out.append(check("content_position", "Important content extraction efficiency", s,
                         evidence={"tokens_before_content": start, "page_text_tokens": full},
                         detail=f"The first paragraph of main content starts after {start:,} tokens of page text ({start / full:.0%})."
                                + ("" if s == "pass" else " Readers that take the first part of a page see mostly navigation.")))
    return out


# ------------------------------------------------------------------------------ E. trust and evidence
def _schema_dates(doc: Dict[str, Any]) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    pub = mod = author = None
    for e in doc.get("jsonld") or []:
        for it in e.get("items") or []:
            pub = pub or (it.get("datePublished") if isinstance(it.get("datePublished"), str) else None)
            mod = mod or (it.get("dateModified") if isinstance(it.get("dateModified"), str) else None)
            author = author or _name(it.get("author"))
    return pub, mod, author


def _paragraphs(doc: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [b for b in doc.get("blocks") or [] if b["type"] in ("p", "li", "dd", "blockquote")]


def trust(doc: Dict[str, Any], ctx: Dict[str, Any], ptype: str) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    editorial = ptype in ARTICLE_TYPES
    s_pub, s_mod, s_author = _schema_dates(doc)
    by = (doc.get("byline") or {}).get("candidates") or []
    if s_author:
        by = [{"source": "schema author", "value": s_author}] + by
    org = any(f == "Organization" for f, _ in _items(doc))
    if by:
        out.append(check("author", "Author information", "pass", evidence={"found": by[:5]},
                         detail=f"Author: {by[0]['value']} (from {by[0]['source']})."))
    elif editorial:
        out.append(check("author", "Author information", "fail", evidence={"found": []},
                         detail="No author on an editorial page. Answer engines weigh who stands behind a claim."))
    else:
        out.append(check("author", "Author or publisher", "pass" if org else "warn", evidence={"organization_schema": org},
                         detail="Publisher identified by Organization markup." if org else
                         "Neither an author nor Organization markup identifies who publishes this page."))
    dates = doc.get("dates") or {}
    tt = dates.get("time_tags") or []
    pub = s_pub or dates.get("published_meta") or next((t["value"] for t in tt if (t.get("itemprop") or "").lower() == "datepublished"), None) \
        or (tt[0]["value"] if tt else None)
    mod = s_mod or dates.get("modified_meta") or next((t["value"] for t in tt if (t.get("itemprop") or "").lower() == "datemodified"), None)
    ev = {"published": pub, "modified": mod, "time_tags": tt[:5]}
    if pub:
        out.append(check("published_date", "Publication date", "pass", evidence=ev, detail=f"Published {pub}."))
    elif editorial:
        out.append(check("published_date", "Publication date", "fail", evidence=ev, detail="No publication date on an editorial page."))
    else:
        out.append(_na("published_date", "Publication date", "Not expected on this page type."))
    if mod:
        out.append(check("modified_date", "Modification date", "pass", evidence=ev, detail=f"Last modified {mod}."))
    elif editorial:
        out.append(check("modified_date", "Modification date", "warn", evidence=ev,
                         detail="No modification date. Engines prefer content they can tell is current."))
    else:
        out.append(_na("modified_date", "Modification date", "Not expected on this page type."))
    now = _parse_date(ctx.get("now")) or datetime.now(timezone.utc)
    latest = max(filter(None, [_parse_date(pub), _parse_date(mod)]), default=None)
    if latest is None:
        out.append(_nm("freshness", "Freshness", "The page states no date, so its age cannot be measured.") if editorial
                   else _na("freshness", "Freshness", "No date on the page; not expected on this page type."))
    else:
        age = (now - latest).days
        s = "pass" if age <= 365 else "warn" if age <= 730 else "fail"
        if latest > now:
            s, age = "warn", 0
        out.append(check("freshness", "Freshness", s, evidence={"latest_date": latest.date().isoformat(), "age_days": age},
                         detail=f"Most recent date on the page: {latest.date().isoformat()} ({age} days old)."
                         + ("" if s == "pass" else " Older than a year: engines prefer recent sources for changing topics.")))

    ext = doc.get("external_links") or []
    n = len({_host(e["href"]) for e in ext})
    s = "pass" if n >= 2 else "warn" if n == 1 or not editorial else "fail"
    out.append(check("external_references", "External references", s, evidence={"links": ext[:15], "distinct_domains": n},
                     detail=f"Links to {n} external domain(s) from the main content." + ("" if n >= 2 else
                            " Citing sources lets engines and readers verify the page.")))
    paras = _paragraphs(doc)
    stat_paras = [p for p in paras if _STAT.search(p["text"])]
    stats_n = sum(len(_STAT.findall(p["text"])) for p in paras)
    s = "pass" if stats_n >= 3 else "warn" if stats_n >= 1 else ("fail" if editorial else "warn")
    out.append(check("statistics", "Supporting statistics", s,
                     evidence={"examples": [p["text"][:200] for p in stat_paras[:5]], "count": stats_n},
                     detail=f"{stats_n} figure(s) (numbers, percentages, amounts, years) in the content."))
    if not stat_paras:
        out.append(_na("attribution", "Claim attribution", "No figures to attribute."))
    else:
        attributed = [p for p in stat_paras if p.get("links") or _ATTRIB.search(p["text"])]
        share = len(attributed) / len(stat_paras)
        out.append(check("attribution", "Claim attribution", _by_ratio(share, 0.5, 0.2), score=share,
                         evidence={"with_source": [p["text"][:200] for p in attributed[:5]],
                                   "without_source": [p["text"][:200] for p in stat_paras if p not in attributed][:5]},
                         detail=f"{len(attributed)} of {len(stat_paras)} passages with figures name or link a source."))
    hype = []
    for p in paras:
        for snt in sentences(p["text"]):
            if _HYPE.search(snt) and not _STAT.search(snt) and not p.get("links") and not _ATTRIB.search(snt):
                hype.append(snt[:220])
    s = "pass" if not hype else "warn" if len(hype) <= 2 else "fail"
    out.append(check("unsupported_claims", "Unsupported statements", s, evidence={"sentences": hype[:10], "count": len(hype)},
                     detail="No superlatives without support." if not hype else
                     f"{len(hype)} claim(s) like “best” or “leading” with no figure or source next to them. Engines tend to skip "
                     "promotional claims they cannot verify."))
    return out


# ------------------------------------------------------------------------------ F. quotability
def passages(doc: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Heading-scoped passages: the heading they sit under and their text, in reading order."""
    out, heading = [], doc.get("title") or ""
    for b in doc.get("blocks") or []:
        if b["type"] == "heading":
            heading = b["text"]
            continue
        if b["type"] in ("p", "li", "dd", "blockquote", "summary", "td") and words(b["text"]) >= 8:
            out.append({"heading": heading, "text": b["text"], "type": b["type"], "links": b.get("links") or []})
    return out


def is_definition(text: str) -> bool:
    return bool(_DEFINE.match(text)) and not _SELF.match(text)


def quotable_reasons(p: Dict[str, Any]) -> Tuple[float, List[str], List[str]]:
    t = p["text"]
    n = words(t)
    good, bad = [], []
    if 25 <= n <= 120:
        good.append("self-contained length")
    elif n > 200:
        bad.append("too long to quote")
    elif n < 15:
        bad.append("too short to stand alone")
    if _PRONOUN_START.match(t):
        bad.append("starts with a pronoun, so it needs the text before it")
    if is_definition(t):
        good.append("defines a term")
    if _STAT.search(t):
        good.append("contains a specific figure")
    if p.get("links") or _ATTRIB.search(t):
        good.append("names or links a source")
    if is_question(p["heading"]):
        good.append("answers the question in its heading")
    if _HYPE.search(t) and not _STAT.search(t):
        bad.append("promotional wording")
    score = max(0.0, min(1.0, 0.2 * len(good) + (0.2 if 25 <= n <= 120 else 0) - 0.25 * len(bad)))
    return score, good, bad


def quotability(doc: Dict[str, Any], ctx: Dict[str, Any], ptype: str) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    ps = passages(doc)
    out: List[Dict[str, Any]] = []
    first = [p for p in ps[:6]]
    defs = [p["text"][:240] for p in ps if is_definition(p["text"])]
    out.append(check("definitions", "Clear definitions", "pass" if defs else "warn", evidence={"examples": defs[:5]},
                     detail=f"{len(defs)} passage(s) define a term (“X is a …”)." if defs else
                     "No passage states plainly what the subject is. Definitions are the most quoted kind of sentence."))
    qh = [i for i, p in enumerate(ps) if is_question(p["heading"])]
    answered: List[Dict[str, str]] = []
    firsts: Dict[str, Dict[str, Any]] = {}
    for i in qh:  # the first passage under each question heading is its answer
        firsts.setdefault(ps[i]["heading"], ps[i])
    for q, p in firsts.items():
        first_s = (sentences(p["text"]) or [p["text"]])[0]
        if words(first_s) <= 40 and not _PRONOUN_START.match(first_s):
            answered.append({"question": q, "answer": first_s[:240]})
    seen_q = {a["question"] for a in answered}
    if qh:
        qs = len({ps[i]["heading"] for i in qh})
        share = min(1.0, len(seen_q) / qs)
        out.append(check("direct_answers", "Direct answers", _by_ratio(share, 0.7, 0.3), score=share, weight=2,
                         evidence={"answered": answered[:8], "questions": qs},
                         detail=f"{len(seen_q)} of {qs} question heading(s) are answered in the first sentence (40 words or fewer)."))
    else:
        lead = next((p for p in first if words(p["text"]) >= 15), None)
        ok = bool(lead and words((sentences(lead["text"]) or [lead["text"]])[0]) <= 40 and not _PRONOUN_START.match(lead["text"]))
        out.append(check("direct_answers", "Direct answers", "pass" if ok else "warn", weight=2,
                         evidence={"opening": lead["text"][:300] if lead else None},
                         detail="The opening paragraph says what the page is about in one short sentence." if ok else
                         "No question headings, and the opening paragraph does not answer the page's subject in a short first sentence."))
    all_s = [snt for p in ps for snt in sentences(p["text"])]
    facts = [snt for snt in all_s if _STAT.search(snt)]
    share = len(facts) / len(all_s) if all_s else 0.0
    out.append(check("specific_facts", "Specific factual statements", _by_ratio(share, 0.15, 0.05), score=min(1.0, share / 0.15),
                     evidence={"examples": [f[:200] for f in facts[:6]], "sentences": len(all_s), "with_figures": len(facts)},
                     detail=f"{len(facts)} of {len(all_s)} sentences contain a specific figure, date or amount."))
    tables = [t for t in doc.get("tables") or [] if t["cols"] >= 2 and t["rows"] >= 3 and t["has_header"]]
    compare = ptype == "comparison" or re.search(r"\b(vs\.?|versus|compare|comparison|alternatives?)\b", (doc.get("title") or ""), re.I)
    if tables:
        out.append(check("comparisons", "Structured comparisons", "pass", evidence={"tables": tables[:5]},
                         detail=f"{len(tables)} table(s) with headers that compare items side by side."))
    elif compare:
        out.append(check("comparisons", "Structured comparisons", "fail", evidence={},
                         detail="A comparison page without a comparison table. Engines lift tables directly into answers."))
    else:
        out.append(_na("comparisons", "Structured comparisons", "This page does not compare things."))
    sup = [p for p in ps if 25 <= words(p["text"]) <= 160]
    backed = [p for p in sup if _STAT.search(p["text"]) or p["links"] or _ATTRIB.search(p["text"])]
    share = len(backed) / len(sup) if sup else 0.0
    out.append(check("supporting_evidence", "Supporting evidence", _by_ratio(share, 0.3, 0.1), score=min(1.0, share / 0.3),
                     evidence={"examples": [p["text"][:200] for p in backed[:5]]},
                     detail=f"{len(backed)} of {len(sup)} passages carry a figure or a source."))
    concise = [p for p in ps if 25 <= words(p["text"]) <= 120 and not _PRONOUN_START.match(p["text"])]
    share = len(concise) / len(ps) if ps else 0.0
    s = "pass" if len(concise) >= 3 and share >= 0.4 else "warn" if concise else "fail"
    out.append(check("concise_passages", "Concise explanatory passages", s, score=min(1.0, share / 0.4) if ps else 0.0, weight=2,
                     evidence={"count": len(concise), "of": len(ps)},
                     detail=f"{len(concise)} of {len(ps)} passages are 25–120 words and stand on their own."))
    ranked = []
    for i, p in enumerate(ps):
        sc, good, bad = quotable_reasons(p)
        ranked.append({"index": i, "heading": p["heading"][:200], "text": p["text"][:900], "words": words(p["text"]),
                       "score": round(sc, 3), "strengths": good, "weaknesses": bad})
    ranked.sort(key=lambda r: (-r["score"], r["index"]))
    return out, ranked[:12]


# ------------------------------------------------------------------------------ scoring
def _dim_score(checks: List[Dict[str, Any]]) -> Optional[float]:
    m = [c for c in checks if c["score"] is not None and c["status"] in ("pass", "warn", "fail")]
    w = sum(c["weight"] for c in m)
    return round(100 * sum(c["score"] * c["weight"] for c in m) / w, 1) if w else None


def combine(dims: Dict[str, Dict[str, Any]]) -> Optional[float]:
    m = [(DIMENSIONS[k]["weight"], d["score"]) for k, d in dims.items() if d["score"] is not None]
    if len(m) < 4:
        return None
    w = sum(x for x, _ in m)
    return round(sum(x * s for x, s in m) / w, 1)


def band(score: Optional[float]) -> str:
    if score is None:
        return "not_scored"
    return "strong" if score >= 80 else "fair" if score >= 60 else "weak" if score >= 40 else "poor"


def grade(doc: Dict[str, Any], ctx: Dict[str, Any]) -> Dict[str, Any]:
    """Grade one extracted document in one context. Pure: no I/O, no clock (``ctx['now']`` is the clock)."""
    ptype = page_type(doc, ctx.get("page_type"))
    q_checks, top = quotability(doc, ctx, ptype)
    raw = {
        "crawlability": crawlability(doc, ctx),
        "parseability": parseability(doc, ctx),
        "structured_data": structured_data(doc, ctx, ptype),
        "token_efficiency": token_efficiency(doc, ctx),
        "trust": trust(doc, ctx, ptype),
        "quotability": q_checks,
    }
    dims = {}
    for k, checks in raw.items():
        sc = _dim_score(checks)
        dims[k] = {"key": k, "label": DIMENSIONS[k]["label"], "about": DIMENSIONS[k]["about"], "weight": DIMENSIONS[k]["weight"],
                   "score": sc, "band": band(sc), "checks": checks,
                   "counts": {s: sum(1 for c in checks if c["status"] == s) for s in ("pass", "warn", "fail", "not_applicable", "not_measured")}}
    overall = combine(dims)
    st = doc.get("stats") or {}
    return {
        "scoring_version": SCORING_VERSION,
        "extractor_version": doc.get("extractor_version"),
        "page_type": ptype,
        "overall": overall,
        "band": band(overall),
        "dimensions": dims,
        "quotable_passages": top,
        "tokens": {k: st.get(k) for k in ("html_tokens", "full_text_tokens", "main_text_tokens", "nav_text_tokens", "main_start_token")},
        "note": "Readiness measures how accessible and usable the page is to AI systems. It is not a probability of being cited.",
    }


def what_if(result: Dict[str, Any], check_id: str, dim_key: str) -> Optional[float]:
    """Overall score if one check passed: the measurable outcome of fixing it."""
    dims = {}
    for k, d in result["dimensions"].items():
        checks = [dict(c, status="pass", score=1.0) if (k == dim_key and c["id"] == check_id) else c for c in d["checks"]]
        dims[k] = {"score": _dim_score(checks)}
    return combine(dims)
