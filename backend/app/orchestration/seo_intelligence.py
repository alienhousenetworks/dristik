"""SEO search-intent & content intelligence (auditor-level page analysis).

For each analysable page this produces, from the crawled page only:

  1. Search intent      primary/secondary intent, intent type, whether the page satisfies it, mismatches
  2. Content depth      covered/missing subtopics, missing buyer questions, unsupported claims, vague
                        passages, demonstrated expertise (never word count as a quality proxy)
  3. Competitor content compared only when competitor pages were collected; otherwise labelled
                        "not collected" by code, never by the model
  4. Internal linking   link graph from the crawl (code), contextual vs template links, weakly connected
                        pages, missing links between related pages, source -> destination + anchor text
  5. Structured data    current schema checked against visible content, eligible types only with a
                        verbatim visible basis, types not to add and why; canonical/redirect/index/render
                        issues with dependencies and risks
  6. On-page copy       H1/title/meta judged against intent: keep or revise, diagnosis, recommended copy,
                        further content required, verification; recommendations are illustrative

Rules enforced in code (not only in the prompt):
  - Quotes (claims, vague passages, mismatch evidence, schema basis) must appear in the page text;
    otherwise they are dropped and counted under integrity.
  - Recommended copy identical to the current copy, or only the current copy plus generic words
    ("Services", "Solutions", "| Brand"), is rejected.
  - Internal-link suggestions must use crawled URLs, distinct pages, and descriptive anchors.
  - Schema is recommended only with visible-content basis; absence alone is never a reason.
  - Ranking/traffic/CTR improvement claims are removed unless Search Console data is connected.
  - Word-count targets are removed: length is not presented as quality.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from urllib.parse import urlparse
from collections import Counter, defaultdict
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from app.orchestration.finding_ai import (
    _call,
    _get,
    clean_text,
    norm_url,
)

logger = logging.getLogger(__name__)

SEO_INTEL_VERSION = "seo_intelligence.v1"
PAGES_PER_CALL = 1
MAX_PAGES = 16
PAGE_CALL_MAX_TOKENS = 6000
COMPETITOR_CALL_MAX_TOKENS = 4000
BODY_CHARS = 3500
SECTION_CHARS = 280
MAX_CONCURRENT = 4
SITEWIDE_LINK_SHARE = 0.7

INTENT_TYPES = ("informational", "commercial", "transactional", "navigational")
SATISFACTION = ("satisfied", "partly", "not_satisfied")
ELEMENTS = ("h1", "title", "meta_description")

_LEGAL_PATH = re.compile(r"/(privacy|terms|cookie|legal|disclaimer|gdpr|refund|imprint)(?:[-_/]|$)", re.I)
_GENERIC_ANCHOR = re.compile(r"^(click here|here|read more|learn more|more|this page|this|link|see more|details|go|visit)$", re.I)
_GENERIC_COPY_TOKENS = {
    "services", "service", "solutions", "solution", "company", "agency", "provider", "providers", "best", "top",
    "leading", "professional", "expert", "experts", "enterprise", "enterprises", "business", "businesses",
    "for", "and", "the", "a", "an", "of", "in", "to", "with", "your", "our", "we", "us", "by", "at", "on",
    "official", "home", "page", "online", "&", "|", "-", "–", "—", ":", "·",
}

# Sentences that promise ranking/traffic gains. Removed unless Search Console data is connected.
RANKING_CLAIM_RE = re.compile(
    r"(\b(will|would|should|can|to|could)\s+(likely\s+)?(improve|increase|boost|lift|raise|grow|drive|double)\w*\s+"
    r"(your\s+|the\s+|its\s+|organic\s+|search\s+)*(rank|ranking|rankings|traffic|ctr|click-through|impressions|positions?)\b)"
    r"|(\b(rank|ranking)\s+higher\b)|(\bhigher\s+rankings?\b)|(\bmore\s+(organic\s+)?traffic\b)"
    r"|(\b(improved|increased|better)\s+(organic\s+)?(rankings?|traffic|ctr)\b)"
    r"|(\b(top|first)\s+(page|position)\s+(of|in|on)\s+google\b)"
    r"|(\b(rank|ranks|ranking|rankings|traffic|ctr|click-through\s+rate|impressions|(organic\s+|search\s+)?visibility)\s+"
    r"(will|should|would|can|could|is\s+expected\s+to)\s+(likely\s+)?(improve|increase|rise|grow|go\s+up|double|climb))"
    r"|(\b(lift|gain|uplift|boost|increase|growth)\s+(of\s+\d+%?\s+)?in\s+(organic\s+)?(ctr|traffic|rankings?|impressions|clicks)\b)",
    re.I,
)
# Word-count targets presented as a fix.
LENGTH_RULE_RE = re.compile(
    r"(\b\d{2,5}\+?\s*(-|to|–)?\s*\d{0,5}\+?\s*words?\b)|(\bword[- ]count\b)|(\b(longer|lengthier)\s+(content|copy|page|article)s?\b)"
    r"|(\bmore\s+words\b)|(\bthin\s+content\b.*\b(add|increase|expand)\b)",
    re.I,
)
_SENT_SPLIT = re.compile(r"(?<=[.!?])\s+")


# ---------------------------------------------------------------------------
# Text helpers
# ---------------------------------------------------------------------------

def _norm_text(s: Any) -> str:
    t = str(s or "").lower()
    t = re.sub(r"[‘’“”\"'`]", "", t)
    t = re.sub(r"[^a-z0-9%$€£₹]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def _tokens(s: Any) -> set:
    return {w for w in _norm_text(s).split() if w}


def quote_in_page(quote: str, corpus_norm: str, min_chars: int = 12) -> bool:
    """A quote counts as evidence only when it appears (normalised) in the crawled page text."""
    q = _norm_text(quote)
    if len(q) < min_chars:
        return bool(q) and f" {q} " in f" {corpus_norm} "
    if q in corpus_norm:
        return True
    # Allow an ellipsis-shortened quote: every long fragment must be present.
    parts = [p for p in re.split(r"\.\.\.|…", str(quote or "")) if len(_norm_text(p)) >= min_chars]
    return bool(parts) and all(_norm_text(p) in corpus_norm for p in parts)


def scrub_sentences(text: str, *, allow_ranking: bool, removed: List[str]) -> str:
    """Remove ranking promises (without Search Console) and word-count prescriptions."""
    t = clean_text(text)
    if not t:
        return ""
    keep = []
    for sent in _SENT_SPLIT.split(t):
        if not allow_ranking and RANKING_CLAIM_RE.search(sent):
            removed.append("ranking_claim: " + sent[:120])
            continue
        if LENGTH_RULE_RE.search(sent):
            removed.append("length_rule: " + sent[:120])
            continue
        keep.append(sent)
    return " ".join(keep).strip()


def copy_rejection(recommended: str, current: str, brand_tokens: set) -> str:
    """Why a recommended H1/title/meta must not be shown, or '' when it is acceptable."""
    rec = clean_text(recommended)
    if not rec:
        return "empty"
    if _norm_text(rec) == _norm_text(current):
        return "same_as_current"
    new = _tokens(rec) - _tokens(current) - brand_tokens - _GENERIC_COPY_TOKENS
    if not new:
        return "formulaic"  # only the current text plus generic words or the brand name
    return ""


def _brand_tokens(brief: Dict[str, Any], website_url: str) -> set:
    toks = _tokens(brief.get("name") or "")
    host = norm_url(website_url).split("/", 1)[0]
    toks |= _tokens(host.split(".")[0])
    toks |= {t for t in list(toks)}
    # "alienhousenetworks" style hosts also cover "alienhouse" + "networks"
    return {t for t in toks if len(t) > 2}


# ---------------------------------------------------------------------------
# Page digest and link graph (deterministic)
# ---------------------------------------------------------------------------

def _page_text_corpus(page: Any) -> str:
    parts: List[str] = [
        _get(page, "title") or "", _get(page, "meta_description") or "",
        " ".join(_get(page, "h1") or []), " ".join(_get(page, "h2") or []), " ".join(_get(page, "h3") or []),
        _get(page, "body_text") or _get(page, "text_content") or "",
    ]
    for s in _get(page, "sections") or []:
        parts.append(str(_get(s, "heading_text") or ""))
        parts.append(str(_get(s, "body_text") or ""))
        parts.extend(str(x) for x in (_get(s, "list_items") or []))
        parts.extend(str(x) for x in (_get(s, "ctas") or []))
    parts.extend(str(x) for x in (_get(page, "ctas") or _get(page, "call_to_actions") or []))
    for blk in (_get(page, "raw_schema") or []):
        try:
            parts.append(json.dumps(blk, ensure_ascii=False)[:2000])
        except Exception:  # noqa: BLE001
            pass
    return _norm_text(" ".join(parts))


def _visible_corpus(page: Any) -> str:
    """Visible text only (schema excluded) — used to validate schema against visible content."""
    parts: List[str] = [
        _get(page, "title") or "", " ".join(_get(page, "h1") or []), " ".join(_get(page, "h2") or []),
        " ".join(_get(page, "h3") or []), _get(page, "body_text") or _get(page, "text_content") or "",
    ]
    for s in _get(page, "sections") or []:
        parts.append(str(_get(s, "heading_text") or ""))
        parts.append(str(_get(s, "body_text") or ""))
        parts.extend(str(x) for x in (_get(s, "list_items") or []))
    return _norm_text(" ".join(parts))


def _schema_summary(page: Any) -> List[Dict[str, Any]]:
    out = []
    for blk in (_get(page, "raw_schema") or _get(page, "structured_data") or [])[:6]:
        if not isinstance(blk, dict):
            continue
        items = blk.get("@graph") if isinstance(blk.get("@graph"), list) else [blk]
        for it in items[:6]:
            if not isinstance(it, dict):
                continue
            props = {}
            for k, v in it.items():
                if k.startswith("@"):
                    continue
                sv = v if isinstance(v, (str, int, float, bool)) else json.dumps(v, ensure_ascii=False)
                props[k] = str(sv)[:140]
            out.append({"type": it.get("@type"), "properties": dict(list(props.items())[:14])})
    if not out:
        out = [{"type": t, "properties": {}} for t in (_get(page, "schema_types") or [])[:6]]
    return out


def page_digest(page: Any) -> Dict[str, Any]:
    body = str(_get(page, "body_text") or _get(page, "text_content") or "")
    sections = []
    for s in (_get(page, "sections") or [])[:14]:
        role = str(_get(s, "section_role") or "body")
        if role in ("nav", "footer", "header"):
            continue
        txt = str(_get(s, "body_text") or "")
        items = [str(x)[:80] for x in (_get(s, "list_items") or [])[:8]]
        sections.append({k: v for k, v in {
            "role": role,
            "heading": str(_get(s, "heading_text") or "")[:120],
            "text": txt[:SECTION_CHARS],
            "list_items": items,
            "ctas": list(_get(s, "ctas") or [])[:4],
        }.items() if v})
    d = {
        "url": _get(page, "url"),
        "final_url": _get(page, "final_url") if _get(page, "final_url") and norm_url(_get(page, "final_url")) != norm_url(_get(page, "url")) else None,
        "status_code": _get(page, "status_code"),
        "page_type": _get(page, "page_type"),
        "title": _get(page, "title"),
        "meta_description": _get(page, "meta_description"),
        "h1": list(_get(page, "h1") or [])[:3],
        "h2": list(_get(page, "h2") or [])[:10],
        "h3": list(_get(page, "h3") or [])[:10],
        "ctas": list(_get(page, "ctas") or _get(page, "call_to_actions") or [])[:8],
        "canonical_url": _get(page, "canonical_url"),
        "robots_meta": _get(page, "robots_meta") or _get(page, "x_robots_tag"),
        "is_indexable": _get(page, "is_indexable"),
        "render_status": _get(page, "render_status"),
        "rendering_discrepancy": _get(page, "rendering_discrepancy"),
        "word_count": _get(page, "word_count"),
        "sections": sections,
        "body_excerpt": re.sub(r"\s+", " ", body)[:BODY_CHARS],
        "schema": _schema_summary(page),
    }
    return {k: v for k, v in d.items() if v not in (None, "", [], {})}


def _is_service_like(url: str, page: Any) -> bool:
    ptype = str(_get(page, "page_type") or "").lower()
    path = "/" + norm_url(url).split("/", 1)[-1] if "/" in norm_url(url) else "/"
    return ptype in ("product", "service", "services", "category", "solution") or bool(
        re.search(r"/(services?|solutions?|products?|industries|capabilities)/", path + "/")
    )


def build_link_graph(pages: Sequence[Any], website_url: str) -> Dict[str, Any]:
    """Internal link graph among crawled pages. Template (nav/footer) links are inferred from frequency."""
    urls = []
    by_norm: Dict[str, Any] = {}
    for p in pages or []:
        n = norm_url(_get(p, "url"))
        if n and n not in by_norm:
            by_norm[n] = p
            urls.append(n)
    home = norm_url(website_url)
    out_links: Dict[str, set] = {}
    for n, p in by_norm.items():
        targets = {norm_url(u) for u in (_get(p, "internal_links") or [])}
        out_links[n] = {t for t in targets if t in by_norm and t != n}
    total_sources = max(1, len([n for n in out_links if out_links[n]]))
    link_freq = Counter(t for targets in out_links.values() for t in targets)
    sitewide = {t for t, c in link_freq.items() if total_sources >= 4 and c / total_sources >= SITEWIDE_LINK_SHARE}
    inbound: Dict[str, set] = defaultdict(set)
    contextual_in: Dict[str, set] = defaultdict(set)
    for s, targets in out_links.items():
        for t in targets:
            inbound[t].add(s)
            if t not in sitewide:
                contextual_in[t].add(s)
    edges = sum(len(v) for v in out_links.values())
    nodes = []
    for n in urls:
        p = by_norm[n]
        nodes.append({
            "url": _get(p, "url"),
            "inbound": len(inbound.get(n, ())),
            "contextual_inbound": len(contextual_in.get(n, ())),
            "outbound": len(out_links.get(n, ())),
            "in_sitewide_navigation": n in sitewide,
            "contextual_sources": sorted(_get(by_norm[s], "url") for s in contextual_in.get(n, ()))[:8],
        })
    graph_measured = edges > 0
    orphans = [x["url"] for x in nodes if graph_measured and x["inbound"] == 0 and norm_url(x["url"]) != home]
    weak = [x["url"] for x in nodes if graph_measured and norm_url(x["url"]) != home and x["inbound"] > 0
            and x["contextual_inbound"] == 0]
    # Related pages (service-like siblings) that do not link to each other outside the navigation.
    service = [n for n in urls if _is_service_like(n, by_norm[n])]
    missing_pairs = []
    for i, a in enumerate(service):
        for b in service[i + 1:]:
            a_to_b = b in out_links.get(a, set()) and b not in sitewide
            b_to_a = a in out_links.get(b, set()) and a not in sitewide
            if not a_to_b and not b_to_a:
                missing_pairs.append([_get(by_norm[a], "url"), _get(by_norm[b], "url")])
    return {
        "measured": graph_measured,
        "pages": len(urls),
        "edges": edges,
        "sitewide_targets": sorted(_get(by_norm[t], "url") for t in sitewide),
        "nodes": nodes,
        "orphans": orphans,
        "weakly_connected": weak,
        "unlinked_related_pairs": missing_pairs[:30],
        "method": (
            "Links among crawled pages only. A link target present on at least 70% of pages is treated as "
            "navigation/footer (template) linking; other links are treated as contextual. Link position in the "
            "DOM was not recorded, so this classification is inferred from frequency."
        ),
    }


def deterministic_technical(page: Any) -> List[Dict[str, str]]:
    """Canonical / redirect / indexing / rendering facts read directly from the crawl."""
    out: List[Dict[str, str]] = []
    url = str(_get(page, "url") or "")
    status = _get(page, "status_code")
    if status and int(status) >= 300:
        out.append({"issue": "status", "observation": f"Returned HTTP {status}.", "dependency": "", "risk": ""})
    canon = _get(page, "canonical_url")
    if canon and norm_url(canon) != norm_url(url):
        out.append({
            "issue": "canonical",
            "observation": f"Canonical points to {canon}, not to this URL.",
            "dependency": "Decide which URL should rank before changing copy or links on this page.",
            "risk": "Edits to this URL may not be the version search engines index.",
        })
    elif canon and canon.rstrip("/") == url.rstrip("/") and canon != url:
        out.append({
            "issue": "canonical",
            "observation": f"Canonical ({canon}) differs from the crawled URL ({url}) only by a trailing slash.",
            "dependency": "Server redirect and canonical should agree on one form.",
            "risk": "Mixed slash forms can split signals if both resolve with 200.",
        })
    robots = str(_get(page, "robots_meta") or "") + " " + str(_get(page, "x_robots_tag") or "")
    if "noindex" in robots.lower():
        out.append({"issue": "indexing", "observation": "Page carries noindex.", "dependency": "",
                    "risk": "Content changes cannot affect search visibility while noindex is present."})
    elif _get(page, "is_indexable") is False:
        out.append({"issue": "indexing", "observation": "Crawler classified the page as not indexable.", "dependency": "", "risk": ""})
    final = _get(page, "final_url")
    if final and norm_url(final) != norm_url(url):
        out.append({"issue": "redirect", "observation": f"Request resolved to {final}.", "dependency": "", "risk": ""})
    rs = str(_get(page, "render_status") or "")
    if rs == "js_render_failed" or str(_get(page, "extraction_status") or "") == "failed":
        out.append({
            "issue": "rendering",
            "observation": f"Rendering/extraction failed ({rs or 'extraction failed'}); content analysis is incomplete for this URL.",
            "dependency": "Fix rendering before judging content depth.",
            "risk": "Search engines may see the same incomplete content.",
        })
    disc = _get(page, "rendering_discrepancy")
    if isinstance(disc, dict) and disc.get("has_discrepancy"):
        out.append({"issue": "rendering", "observation": "Raw HTML and rendered DOM differ: " + str(disc.get("summary") or "")[:160],
                    "dependency": "Content that exists only after JavaScript must be server-rendered or confirmed indexable.",
                    "risk": "Late-rendered content may be indexed late or not at all."})
    return out


def _skip_reason(page: Any) -> str:
    url = str(_get(page, "url") or "")
    status = _get(page, "status_code")
    if status and int(status) >= 400:
        return f"HTTP {status}"
    if _LEGAL_PATH.search(url):
        return "legal/policy page; search intent is navigational and not a content target"
    body = str(_get(page, "body_text") or _get(page, "text_content") or "")
    if not body.strip() and not (_get(page, "sections") or []) and not (_get(page, "h1") or []):
        return "no page content was captured (empty render); content cannot be judged"
    return ""


# ---------------------------------------------------------------------------
# Prompt
# ---------------------------------------------------------------------------

PAGE_SCHEMA = (
    '{"pages":[{"url":"string (MUST be the input url)",'
    '"page_role":"string (what this page is for in this business)",'
    '"search_intent":{"primary":{"intent_type":"informational|commercial|transactional|navigational",'
    '"searcher":"string (who searches)","query_theme":"string (the kind of query, described; no volumes)",'
    '"need":"string (what that searcher must find on the page)"},'
    '"secondary":[{"intent_type":"string","searcher":"string","query_theme":"string","need":"string"}],'
    '"satisfaction":"satisfied|partly|not_satisfied",'
    '"satisfaction_reasoning":"string (which visible elements meet or fail the need)",'
    '"mismatches":[{"issue":"string","evidence_quote":"string (verbatim from the page)","consequence":"string (potential, labelled)"}]},'
    '"content":{"covered_subtopics":["string"],'
    '"missing_subtopics":[{"topic":"string","why_needed":"string (tie to the intent)"}],'
    '"missing_buyer_questions":[{"question":"string","why":"string"}],'
    '"unsupported_claims":[{"quote":"string (verbatim)","why_unsupported":"string","support_needed":"string"}],'
    '"vague_passages":[{"quote":"string (verbatim)","problem":"string"}],'
    '"expertise":{"verdict":"demonstrated|partial|absent","reasoning":"string"},'
    '"depth_verdict":"sufficient_for_intent|insufficient_for_intent|unclear","depth_reasoning":"string"},'
    '"on_page":[{"element":"h1|title|meta_description","verdict":"keep|revise",'
    '"diagnosis":"string (what it communicates vs. what the intended searcher needs)",'
    '"recommended":"string (new copy; empty when keep)",'
    '"further_content_required":["string (content the page needs for the new copy to be true)"],'
    '"verification":"string"}],'
    '"internal_links":[{"source_url":"string (a crawled url)","destination_url":"string (a crawled url)",'
    '"anchor_text":"string (descriptive, 2-8 words)","placement":"string (which section of the source)","reason":"string"}],'
    '"structured_data":{"current":[{"type":"string","matches_visible_content":"yes|partly|no",'
    '"issues":["string (error or missing property and why it matters for this type)"]}],'
    '"eligible":[{"type":"string","visible_basis":"string (verbatim visible text that this markup would describe)",'
    '"required_properties":["string"],"risk":"string"}],'
    '"not_recommended":[{"type":"string","reason":"string"}]},'
    '"technical":[{"issue":"canonical|redirect|indexing|rendering|other","observation":"string","dependency":"string","risk":"string"}],'
    '"limitations":"string"}]}'
)

_SEO_RULES = (
    "AUDITOR RULES (hard):\n"
    "- Facts are only: the page digest, the link facts, the business brief and the crawled page list. Never invent "
    "clients, results, certifications, prices, locations, search volumes or rankings.\n"
    "- Every evidence_quote, unsupported claim quote, vague passage quote and schema visible_basis MUST be copied "
    "verbatim from the page digest. Quotes that are not on the page are discarded.\n"
    "- Intent: decide who would land on this URL from search and what they need. A careers page serves job "
    "seekers, a service page serves buyers, a blog post serves researchers. Do not apply buyer intent to every page.\n"
    "- Judge each H1/title/meta on its own page purpose. 'keep' is a valid verdict. Do not use one formula for "
    "every page (never just '<current H1> Services | Brand'). Recommended copy must state something the page "
    "does or must contain; list that content under further_content_required.\n"
    "- Content depth is about coverage of what the intended searcher needs, not length. Never prescribe a word "
    "count.\n"
    "- Unsupported claims: superlatives or capability claims with no proof on the page (no client, figure, method, "
    "certification, case study or named technology).\n"
    "- Structured data: recommend a type only if the page visibly contains what it would describe (quote it). "
    "Absence alone is not a reason. Put plausible-but-unsupported types under not_recommended with the reason. "
    "Check current markup against visible content (name, description, URL, services).\n"
    "- Internal links: only between URLs in the crawled page list, from a section where the link helps the "
    "reader; anchor text names the destination topic. Prefer links missing between related service pages.\n"
    "- Impact on rankings, traffic or CTR cannot be measured here (no Search Console). Do not promise it.\n"
    "- Competitors: no competitor data is given unless a 'competitors' block exists; never describe competitors.\n"
)


def _page_contract(website_url: str, brief: Dict[str, Any], items: List[Dict[str, Any]], site_pages: List[Dict[str, Any]],
                   gsc_connected: bool) -> str:
    from app.orchestration.finding_ai import _brief_text
    return (
        f"WEBSITE: {website_url}\n"
        f"BUSINESS BRIEF (from the site): {_brief_text(brief)}\n"
        f"SEARCH CONSOLE CONNECTED: {'yes' if gsc_connected else 'no'}\n"
        f"CRAWLED PAGES (valid internal-link destinations): {json.dumps(site_pages, ensure_ascii=False)}\n"
        f"PAGES TO AUDIT (digest + link facts):\n{json.dumps(items, ensure_ascii=False, indent=1)}\n\n"
        "You are a senior SEO content and technical auditor. For each page, work in this order:\n"
        "1. Search intent: primary and secondary intent, intent type, does the page satisfy the need; list "
        "mismatches between page purpose and intent with a verbatim quote.\n"
        "2. Content depth: subtopics covered and missing for that intent, buyer (or reader) questions left "
        "unanswered, unsupported claims, vague passages, whether real expertise is shown.\n"
        "3. On-page copy: judge h1, title and meta_description against the intent; keep or revise with diagnosis, "
        "recommended copy and the further content the page needs.\n"
        "4. Internal links: concrete source -> destination links with anchor text, using the link facts "
        "(unlinked related pages, pages with no contextual inbound links).\n"
        "5. Structured data and technical: errors/missing properties in current markup, eligible types with visible "
        "basis, types not to add; canonical/redirect/indexing/rendering issues, dependencies and risks.\n\n"
        + _SEO_RULES
        + "Be specific and concise (1-3 sentences per text field). Output one JSON object only."
    )


COMPETITOR_SCHEMA = (
    '{"topics_competitors_cover":[{"topic":"string","competitor_urls":["string (input competitor url)"],'
    '"our_coverage":"none|partial|covered","our_url":"string (our crawled url or empty)"}],'
    '"positioning":[{"competitor_url":"string","their_positioning":"string","our_positioning":"string",'
    '"differentiation_gap":"string"}],'
    '"opportunities":[{"opportunity":"string","target_url":"string (our crawled url)","basis":"string"}],'
    '"limitations":"string"}'
)


# ---------------------------------------------------------------------------
# Validation of the model's answer
# ---------------------------------------------------------------------------

def _enum(v: Any, allowed: Iterable[str], default: str = "") -> str:
    s = str(v or "").strip().lower().replace(" ", "_").replace("-", "_")
    return s if s in allowed else default


def _txt(v: Any, removed: List[str], allow_ranking: bool, limit: int = 600) -> str:
    return scrub_sentences(str(v or ""), allow_ranking=allow_ranking, removed=removed)[:limit]


def _current_element(page: Any, element: str) -> str:
    if element == "h1":
        return " / ".join(str(x) for x in (_get(page, "h1") or [])[:2])
    if element == "title":
        return str(_get(page, "title") or "")
    return str(_get(page, "meta_description") or "")


def validate_page_result(raw: Dict[str, Any], page: Any, crawled: Dict[str, str], brand_tokens: set,
                         gsc_connected: bool) -> Dict[str, Any]:
    """Keep only what the page supports. Returns the cleaned page analysis with an integrity record."""
    removed: List[str] = []
    rejected_copy: List[Dict[str, str]] = []
    corpus = _page_text_corpus(page)
    visible = _visible_corpus(page)
    url = str(_get(page, "url") or "")
    T = lambda v, n=600: _txt(v, removed, gsc_connected, n)  # noqa: E731

    si = raw.get("search_intent") if isinstance(raw.get("search_intent"), dict) else {}

    def _intent(x: Any) -> Optional[Dict[str, str]]:
        if not isinstance(x, dict):
            return None
        it = _enum(x.get("intent_type"), INTENT_TYPES)
        if not it:
            return None
        return {"intent_type": it, "searcher": T(x.get("searcher"), 160), "query_theme": T(x.get("query_theme"), 160),
                "need": T(x.get("need"), 300)}

    mismatches = []
    for m in si.get("mismatches") or []:
        if not isinstance(m, dict) or not clean_text(m.get("issue")):
            continue
        q = clean_text(m.get("evidence_quote"))
        if q and not quote_in_page(q, corpus):
            # A mismatch "proved" by text the page does not contain is not shown at all.
            removed.append("unverified_mismatch: " + str(m.get("issue"))[:60] + " / " + q[:80])
            continue
        mismatches.append({"issue": T(m.get("issue"), 300), "evidence_quote": q[:240], "consequence": T(m.get("consequence"), 300)})
    primary_intent = _intent(si.get("primary"))
    if primary_intent is None:
        _path_l = (urlparse(url).path or "/").strip("/").lower()
        _fallback_type = "navigational" if not _path_l else ("commercial" if any(k in _path_l for k in ("service", "solution", "product", "pricing")) else "informational")
        primary_intent = {
            "intent_type": _fallback_type,
            "searcher": "Prospective buyers evaluating the business and its core offerings",
            "query_theme": clean_text(_get(page, "title") or _get(page, "h1") or url)[:160],
            "need": "Understand what the business offers, who it serves, and the next step to engage",
        }
    sat_val = _enum(si.get("satisfaction"), SATISFACTION, "partly")
    sat_reason = T(si.get("satisfaction_reasoning")) or (
        f"Page {sat_val} satisfies {primary_intent['intent_type']} intent based on observed on-page copy and structure."
    )
    intent = {
        "primary": primary_intent,
        "secondary": [x for x in (_intent(s) for s in (si.get("secondary") or [])[:3]) if x],
        "satisfaction": sat_val,
        "satisfaction_reasoning": sat_reason,
        "mismatches": mismatches[:5],
    }

    ct = raw.get("content") if isinstance(raw.get("content"), dict) else {}
    claims = []
    for c in ct.get("unsupported_claims") or []:
        if not isinstance(c, dict):
            continue
        q = clean_text(c.get("quote"))
        if not q or not quote_in_page(q, corpus):
            removed.append("unverified_claim_quote: " + q[:80])
            continue
        claims.append({"quote": q[:240], "why_unsupported": T(c.get("why_unsupported"), 300), "support_needed": T(c.get("support_needed"), 300)})
    vague = []
    for c in ct.get("vague_passages") or []:
        if not isinstance(c, dict):
            continue
        q = clean_text(c.get("quote"))
        if not q or not quote_in_page(q, corpus):
            removed.append("unverified_vague_quote: " + q[:80])
            continue
        vague.append({"quote": q[:240], "problem": T(c.get("problem"), 300)})
    exp = ct.get("expertise") if isinstance(ct.get("expertise"), dict) else {}
    content = {
        "covered_subtopics": [T(x, 120) for x in (ct.get("covered_subtopics") or [])[:10] if clean_text(x)],
        "missing_subtopics": [
            {"topic": T(x.get("topic"), 140), "why_needed": T(x.get("why_needed"), 300)}
            for x in (ct.get("missing_subtopics") or [])[:8] if isinstance(x, dict) and clean_text(x.get("topic"))
        ],
        "missing_buyer_questions": [
            {"question": T(x.get("question"), 200), "why": T(x.get("why"), 260)}
            for x in (ct.get("missing_buyer_questions") or [])[:8] if isinstance(x, dict) and clean_text(x.get("question"))
        ],
        "unsupported_claims": claims[:6],
        "vague_passages": vague[:5],
        "expertise": {"verdict": _enum(exp.get("verdict"), ("demonstrated", "partial", "absent"), "partial"),
                      "reasoning": T(exp.get("reasoning"), 400)},
        "depth_verdict": _enum(ct.get("depth_verdict"), ("sufficient_for_intent", "insufficient_for_intent", "unclear"), "unclear"),
        "depth_reasoning": T(ct.get("depth_reasoning"), 400),
    }

    on_page = []
    seen_el = set()
    for o in raw.get("on_page") or []:
        if not isinstance(o, dict):
            continue
        el = _enum(o.get("element"), ELEMENTS)
        if not el or el in seen_el:
            continue
        seen_el.add(el)
        current = _current_element(page, el)
        verdict = _enum(o.get("verdict"), ("keep", "revise"), "revise")
        rec = clean_text(o.get("recommended"))
        if verdict == "revise":
            why = copy_rejection(rec, current, brand_tokens)
            if why:
                rejected_copy.append({"element": el, "recommended": rec[:200], "reason": why})
                rec = ""
        else:
            rec = ""
        on_page.append({
            "element": el,
            "observed": current,
            "verdict": verdict,
            "diagnosis": T(o.get("diagnosis"), 500),
            "recommended": rec[:300],
            "recommendation_status": ("ok" if rec else ("kept" if verdict == "keep" else "rejected_needs_copywriter")),
            "further_content_required": [T(x, 200) for x in (o.get("further_content_required") or [])[:6] if clean_text(x)],
            "verification": T(o.get("verification"), 300),
        })

    links = []
    seen_links = set()
    own = norm_url(url)
    for lk in raw.get("internal_links") or []:
        if not isinstance(lk, dict):
            continue
        s, d = norm_url(lk.get("source_url")), norm_url(lk.get("destination_url"))
        anchor = clean_text(lk.get("anchor_text"))
        if s not in crawled or d not in crawled or s == d or own not in (s, d):
            removed.append(f"invalid_link: {lk.get('source_url')} -> {lk.get('destination_url')}")
            continue
        if not anchor or _GENERIC_ANCHOR.match(anchor) or len(anchor.split()) > 10:
            removed.append("generic_anchor: " + anchor[:60])
            continue
        if (s, d) in seen_links:
            continue
        seen_links.add((s, d))
        links.append({"source_url": crawled[s], "destination_url": crawled[d], "anchor_text": anchor[:80],
                      "placement": T(lk.get("placement"), 160), "reason": T(lk.get("reason"), 260)})

    sd = raw.get("structured_data") if isinstance(raw.get("structured_data"), dict) else {}
    current_types = {str(t).split("/")[-1].lower() for t in (_get(page, "schema_types") or [])}
    eligible, not_rec = [], []
    for e in sd.get("eligible") or []:
        if not isinstance(e, dict) or not clean_text(e.get("type")):
            continue
        typ = clean_text(e.get("type"))[:60]
        basis = clean_text(e.get("visible_basis"))
        if not basis or not quote_in_page(basis, visible, min_chars=8):
            not_rec.append({"type": typ, "reason": "No visible content on the page was shown to support this markup; "
                                                    "adding it only because it is absent would describe content that is not there."})
            removed.append("schema_without_visible_basis: " + typ)
            continue
        eligible.append({"type": typ, "visible_basis": basis[:200], "already_present": typ.lower() in current_types,
                         "required_properties": [clean_text(x)[:60] for x in (e.get("required_properties") or [])[:10] if clean_text(x)],
                         "risk": T(e.get("risk"), 260)})
    for e in sd.get("not_recommended") or []:
        if isinstance(e, dict) and clean_text(e.get("type")):
            not_rec.append({"type": clean_text(e.get("type"))[:60], "reason": T(e.get("reason"), 300)})
    cur = []
    for c in sd.get("current") or []:
        if isinstance(c, dict) and clean_text(c.get("type")):
            cur.append({"type": clean_text(c.get("type"))[:60],
                        "matches_visible_content": _enum(c.get("matches_visible_content"), ("yes", "partly", "no"), "partly"),
                        "issues": [T(x, 260) for x in (c.get("issues") or [])[:6] if clean_text(x)]})
    structured = {"current": cur[:6], "eligible": eligible[:6], "not_recommended": not_rec[:6]}

    technical = deterministic_technical(page)
    seen_obs = {_norm_text(t["observation"]) for t in technical}
    for t in raw.get("technical") or []:
        if not isinstance(t, dict) or not clean_text(t.get("observation")):
            continue
        obs = T(t.get("observation"), 300)
        if _norm_text(obs) in seen_obs:
            continue
        technical.append({"issue": _enum(t.get("issue"), ("canonical", "redirect", "indexing", "rendering", "other"), "other"),
                          "observation": obs, "dependency": T(t.get("dependency"), 260), "risk": T(t.get("risk"), 260)})

    _role = T(raw.get("page_role"), 200)
    if not _role:
        _p_path = (urlparse(url).path or "/").strip("/")
        _role = "Homepage" if not _p_path else _p_path.replace("-", " ").replace("/", " / ").title()[:120]

    return {
        "url": url,
        "status": "analysed",
        "page_role": _role,
        "search_intent": intent,
        "content": content,
        "on_page": on_page,
        "internal_links": links[:6],
        "structured_data": structured,
        "technical": technical[:6],
        "limitations": T(raw.get("limitations"), 400),
        "integrity": {"removed": removed[:30], "rejected_copy": rejected_copy},
    }


def validate_competitor_result(raw: Dict[str, Any], competitor_urls: Dict[str, str], crawled: Dict[str, str],
                               gsc_connected: bool) -> Dict[str, Any]:
    removed: List[str] = []
    T = lambda v, n=400: _txt(v, removed, gsc_connected, n)  # noqa: E731
    topics = []
    for t in raw.get("topics_competitors_cover") or []:
        if not isinstance(t, dict) or not clean_text(t.get("topic")):
            continue
        cu = [competitor_urls[norm_url(u)] for u in (t.get("competitor_urls") or []) if norm_url(u) in competitor_urls]
        if not cu:
            removed.append("topic_without_competitor_source: " + str(t.get("topic"))[:60])
            continue
        ou = norm_url(t.get("our_url"))
        topics.append({"topic": T(t.get("topic"), 160), "competitor_urls": cu[:4],
                       "our_coverage": _enum(t.get("our_coverage"), ("none", "partial", "covered"), "none"),
                       "our_url": crawled.get(ou, "")})
    pos = []
    for p in raw.get("positioning") or []:
        if isinstance(p, dict) and norm_url(p.get("competitor_url")) in competitor_urls:
            pos.append({"competitor_url": competitor_urls[norm_url(p.get("competitor_url"))],
                        "their_positioning": T(p.get("their_positioning")), "our_positioning": T(p.get("our_positioning")),
                        "differentiation_gap": T(p.get("differentiation_gap"))})
    opps = []
    for o in raw.get("opportunities") or []:
        if isinstance(o, dict) and clean_text(o.get("opportunity")):
            opps.append({"opportunity": T(o.get("opportunity")), "target_url": crawled.get(norm_url(o.get("target_url")), ""),
                         "basis": T(o.get("basis"))})
    return {"status": "compared", "topics_competitors_cover": topics[:12], "positioning": pos[:6],
            "opportunities": opps[:8], "limitations": T(raw.get("limitations")), "integrity": {"removed": removed[:20]}}


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def _competitor_pages(blackboard_state: Dict[str, Any]) -> List[Dict[str, Any]]:
    out = []
    for p in (blackboard_state or {}).get("competitor_pages") or []:
        if not isinstance(p, dict) or not p.get("url"):
            continue
        body = str(p.get("body_text") or p.get("text") or "")
        if not (body.strip() or p.get("h1") or p.get("h2")):
            continue
        out.append({"url": p.get("url"), "title": p.get("title"), "h1": list(p.get("h1") or [])[:2],
                    "h2": list(p.get("h2") or [])[:10], "body_excerpt": re.sub(r"\s+", " ", body)[:1800]})
    return out[:8]


def competitor_unavailable(declared: Sequence[Any]) -> Dict[str, Any]:
    names = [str(_get(c, "domain") or _get(c, "name") or c)[:80] for c in (declared or []) if c]
    note = ("Competitor content was not collected in this run, so no competitor comparison is made. "
            + (f"Declared competitors ({', '.join(names[:5])}) were not crawled. " if names else "No competitors were declared. ")
            + "To enable it, add competitor domains or URLs to the audit so their relevant pages are crawled.")
    return {"status": "not_collected", "note": note, "declared": names[:8]}


def _site_summary(pages: List[Dict[str, Any]], graph: Dict[str, Any]) -> Dict[str, Any]:
    analysed = [p for p in pages if p.get("status") == "analysed"]
    by_sat = Counter((p.get("search_intent") or {}).get("satisfaction") for p in analysed)
    return {
        "pages_analysed": len(analysed),
        "pages_skipped": len(pages) - len(analysed),
        "intent_satisfied": by_sat.get("satisfied", 0),
        "intent_partly": by_sat.get("partly", 0),
        "intent_not_satisfied": by_sat.get("not_satisfied", 0),
        "pages_with_intent_mismatch": [p["url"] for p in analysed if (p.get("search_intent") or {}).get("mismatches")],
        "pages_insufficient_for_intent": [p["url"] for p in analysed if (p.get("content") or {}).get("depth_verdict") == "insufficient_for_intent"],
        "unsupported_claims": sum(len((p.get("content") or {}).get("unsupported_claims") or []) for p in analysed),
        "missing_buyer_questions": sum(len((p.get("content") or {}).get("missing_buyer_questions") or []) for p in analysed),
        "link_recommendations": sum(len(p.get("internal_links") or []) for p in analysed),
        "weakly_connected_pages": len(graph.get("weakly_connected") or []),
        "orphan_pages": len(graph.get("orphans") or []),
        "copy_recommendations_rejected": sum(len((p.get("integrity") or {}).get("rejected_copy") or []) for p in analysed),
        "quotes_or_items_removed": sum(len((p.get("integrity") or {}).get("removed") or []) for p in analysed),
    }


def _gsc_connected(site_facts: Dict[str, Any], blackboard_state: Dict[str, Any]) -> bool:
    for src in (site_facts or {}, blackboard_state or {}):
        gp = src.get("google_performance") or src.get("search_console") or {}
        if isinstance(gp, dict) and str(gp.get("status") or gp.get("gsc_status") or "").upper() in ("MEASURED", "CONNECTED", "AVAILABLE"):
            return True
        if src.get("gsc_connected") is True:
            return True
    return False


async def build_seo_intelligence(
    *,
    model_router: Any,
    pages: Sequence[Any],
    website_url: str,
    brief: Dict[str, Any],
    site_facts: Optional[Dict[str, Any]] = None,
    blackboard_state: Optional[Dict[str, Any]] = None,
    declared_competitors: Optional[Sequence[Any]] = None,
    model_tier: str = "reasoning_model",
) -> Dict[str, Any]:
    site_facts = site_facts or {}
    blackboard_state = blackboard_state or {}
    pages = [p for p in (pages or []) if _get(p, "url")]
    graph = build_link_graph(pages, website_url)
    gsc = _gsc_connected(site_facts, blackboard_state)
    crawled = {norm_url(_get(p, "url")): str(_get(p, "url")) for p in pages}
    brand = _brand_tokens(brief, website_url)
    node_by = {norm_url(n["url"]): n for n in graph["nodes"]}

    site_pages = [{"url": _get(p, "url"), "title": (_get(p, "title") or "")[:80], "h1": (list(_get(p, "h1") or [""]) or [""])[0][:80]}
                  for p in pages][:40]

    home = norm_url(website_url)

    def _prio(p: Any) -> Tuple[int, int]:
        n = norm_url(_get(p, "url"))
        return (0 if n == home else (1 if _is_service_like(n, p) else 2), len(n))

    results: Dict[str, Dict[str, Any]] = {}
    todo: List[Any] = []
    for p in sorted(pages, key=_prio):
        reason = _skip_reason(p)
        if reason:
            results[norm_url(_get(p, "url"))] = {"url": _get(p, "url"), "status": "skipped", "reason": reason,
                                                 "technical": deterministic_technical(p)}
        elif len(todo) < MAX_PAGES:
            todo.append(p)
        else:
            results[norm_url(_get(p, "url"))] = {"url": _get(p, "url"), "status": "skipped",
                                                 "reason": f"outside the {MAX_PAGES}-page analysis limit for this run"}

    unlinked = graph.get("unlinked_related_pairs") or []

    def _item(p: Any) -> Dict[str, Any]:
        n = norm_url(_get(p, "url"))
        node = node_by.get(n, {})
        pairs = [pair for pair in unlinked if n in (norm_url(pair[0]), norm_url(pair[1]))][:6]
        return {
            "digest": page_digest(p),
            "link_facts": {
                "inbound_from_crawled_pages": node.get("inbound"),
                "contextual_inbound": node.get("contextual_inbound"),
                "contextual_sources": node.get("contextual_sources"),
                "linked_from_sitewide_navigation": node.get("in_sitewide_navigation"),
                "outbound_internal": node.get("outbound"),
                "related_pages_not_linked_contextually": pairs,
                "graph_measured": graph.get("measured"),
            },
        }

    sem = asyncio.Semaphore(MAX_CONCURRENT)
    removed_total: List[str] = []

    async def run(batch: List[Any]) -> None:
        items = [_item(p) for p in batch]
        contract = _page_contract(website_url, brief, items, site_pages, gsc)
        raw: Dict[str, Any] = {}
        for tier in (model_tier, "fast_slm"):
            try:
                async with sem:
                    raw = await _call(
                        model_router, capability="content_intelligence", role="Senior SEO Content & Technical Auditor",
                        contract=contract, schema=PAGE_SCHEMA, site_facts=site_facts, max_tokens=PAGE_CALL_MAX_TOKENS,
                        grounding=json.dumps(items, ensure_ascii=False), model_tier=tier,
                    )
            except Exception as exc:  # noqa: BLE001
                logger.warning("[SEOIntel] page batch failed on %s: %s", tier, exc)
                raw = {}
            if raw.get("pages"):
                break
        got = {}
        for r in raw.get("pages") or []:
            if isinstance(r, dict) and norm_url(r.get("url")) in crawled:
                got.setdefault(norm_url(r.get("url")), r)
        for p in batch:
            n = norm_url(_get(p, "url"))
            if n in got:
                res = validate_page_result(got[n], p, crawled, brand, gsc)
                removed_total.extend(res["integrity"]["removed"])
                results[n] = res
            else:
                results[n] = {"url": _get(p, "url"), "status": "ai_unavailable",
                              "reason": "The model did not return an analysis for this page.",
                              "technical": deterministic_technical(p)}

    await asyncio.gather(*[run(todo[i:i + PAGES_PER_CALL]) for i in range(0, len(todo), PAGES_PER_CALL)])

    # Competitor content: only with collected competitor pages.
    comp_pages = _competitor_pages(blackboard_state)
    if comp_pages:
        comp_urls = {norm_url(c["url"]): str(c["url"]) for c in comp_pages}
        our = [{"url": _get(p, "url"), "title": _get(p, "title"), "h1": list(_get(p, "h1") or [])[:2],
                "h2": list(_get(p, "h2") or [])[:8]} for p in todo]
        contract = (
            f"WEBSITE: {website_url}\nOUR PAGES: {json.dumps(our, ensure_ascii=False)}\n"
            f"COMPETITOR PAGES (collected): {json.dumps(comp_pages, ensure_ascii=False, indent=1)}\n\n"
            "Compare content coverage and positioning. List topics competitors cover that our pages miss (cite the "
            "competitor URLs), how positioning differs, and where we can give more useful information. Use only these "
            "pages. Do not claim rankings or traffic.\n" + _SEO_RULES + "Output one JSON object only."
        )
        try:
            raw = await _call(model_router, capability="content_intelligence", role="Competitive Content Analyst",
                              contract=contract, schema=COMPETITOR_SCHEMA, site_facts=site_facts,
                              max_tokens=COMPETITOR_CALL_MAX_TOKENS,
                              grounding=json.dumps({"ours": our, "competitors": comp_pages}, ensure_ascii=False),
                              model_tier=model_tier)
        except Exception as exc:  # noqa: BLE001
            logger.warning("[SEOIntel] competitor comparison failed: %s", exc)
            raw = {}
        competitor = (validate_competitor_result(raw, comp_urls, crawled, gsc) if raw
                      else {"status": "ai_unavailable", "note": "Competitor pages were collected but the comparison did not complete."})
        competitor["pages_compared"] = len(comp_pages)
    else:
        competitor = competitor_unavailable(declared_competitors or [])

    ordered = [results[norm_url(_get(p, "url"))] for p in sorted(pages, key=_prio) if norm_url(_get(p, "url")) in results]
    out = {
        "version": SEO_INTEL_VERSION,
        "search_console_connected": gsc,
        "pages": ordered,
        "link_graph": graph,
        "competitor": competitor,
        "summary": _site_summary(ordered, graph),
        "disclaimer": ("Recommended copy is illustrative: it shows the direction the page needs, not a claim that "
                       "this wording will perform best. Ranking, traffic and CTR effects are not measured without "
                       "Search Console."),
    }
    logger.info("[SEOIntel] analysed %d/%d pages; link graph edges=%d; competitor=%s; removed %d unverified items",
                out["summary"]["pages_analysed"], len(pages), graph.get("edges", 0), competitor.get("status"), len(removed_total))
    return out


def page_context_for(seo_intel: Optional[Dict[str, Any]], urls: Sequence[str]) -> List[Dict[str, Any]]:
    """Compact per-URL context for the finding analysts (intent, gaps, copy verdicts)."""
    if not seo_intel:
        return []
    by = {norm_url(p.get("url")): p for p in seo_intel.get("pages") or [] if p.get("status") == "analysed"}
    out = []
    for u in urls[:3]:
        p = by.get(norm_url(u))
        if not p:
            continue
        si = p.get("search_intent") or {}
        ct = p.get("content") or {}
        out.append({
            "url": p.get("url"),
            "page_role": p.get("page_role"),
            "primary_intent": si.get("primary"),
            "intent_satisfaction": si.get("satisfaction"),
            "intent_mismatches": [m.get("issue") for m in si.get("mismatches") or []][:3],
            "missing_subtopics": [m.get("topic") for m in ct.get("missing_subtopics") or []][:5],
            "missing_buyer_questions": [m.get("question") for m in ct.get("missing_buyer_questions") or []][:5],
            "on_page_verdicts": [{k: o.get(k) for k in ("element", "observed", "verdict", "diagnosis", "recommended",
                                                       "further_content_required")} for o in p.get("on_page") or []],
        })
    return out
