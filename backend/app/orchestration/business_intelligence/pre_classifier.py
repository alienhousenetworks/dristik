"""Wave 0: deterministic crawl normalization and pre-classifier (no LLM).

For every crawled page this produces an immutable ``page_id``, content-hashed evidence items
(text blocks chunked at sentence boundaries, JSON-LD, tables, CTAs), domain signal tags with a
strength, hidden-content flags (accordions, tabs, modals, price toggles), link structure (depth,
inbound/outbound internal links, header/footer/body/orphan nav location) and deterministic price
candidates. Pre-classifier output never decides routing alone: it feeds Agent 0 and is a safety
net that force-adds pages with a strong signal to that domain's route.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple
from urllib.parse import urljoin, urlparse

from app.orchestration.business_intelligence.contracts import (
    EvidenceItem,
    PageIndexEntry,
    mint_stable_id,
    utc_now_iso,
)

CURRENCY = r"(?:[$€£¥₹]|US\$|A\$|C\$|R\$|Rs\.?|USD|EUR|GBP|INR|AUD|CAD|JPY|CHF|SGD|AED|BRL|ZAR|NZD|SEK|NOK|DKK|MXN)"

SIGNAL_RULES: Dict[str, List[Tuple[str, re.Pattern[str]]]] = {
    "commercial": [
        ("currency_amount", re.compile(rf"{CURRENCY}\s*\d[\d,]*(?:\.\d{{1,2}})?|\d[\d,]*(?:\.\d{{1,2}})?\s*(?:USD|EUR|GBP|INR)\b", re.I)),
        ("billing_frequency", re.compile(r"\b(?:per\s+(?:month|year|user|seat|location|workspace|vehicle)|/\s?mo\b|/\s?yr\b|/\s?month\b|/\s?year\b|billed\s+(?:monthly|annually|yearly))", re.I)),
        ("pricing_cta", re.compile(r"\b(?:starting\s+(?:at|from)|contact\s+sales|free\s+trial|request\s+a?\s*quote|custom\s+pricing|plans?\s*(?:&|and)\s*pricing|get\s+a\s+quote|book\s+a\s+demo)\b", re.I)),
        ("plan_cards", re.compile(r"\b(?:starter|basic|pro|professional|business|premium|enterprise|growth|team)\s+plan\b|\bcompare\s+plans\b", re.I)),
        ("checkout", re.compile(r"\b(?:add\s+to\s+cart|checkout|buy\s+now|subscribe\s+now|in\s+stock|out\s+of\s+stock)\b", re.I)),
    ],
    "legal_terms": [
        ("refund_cancellation", re.compile(r"\b(?:refund\s+policy|refunds?|returns?\s+policy|cancellation|cancel\s+anytime|auto-?renew(?:al|s)?)\b", re.I)),
        ("terms_billing", re.compile(r"\b(?:terms\s+of\s+(?:service|use|sale)|terms\s+and\s+conditions|billing|invoic(?:e|ing)|payment\s+methods?|subscriptions?)\b", re.I)),
    ],
    "identity": [
        ("company_history", re.compile(r"\b(?:founded\s+in|since\s+\d{4}|established\s+in|headquartered\s+in|our\s+mission|our\s+vision|our\s+story|manifesto|who\s+we\s+are|about\s+us)\b", re.I)),
        ("legal_entity", re.compile(r"\b(?:Inc\.|LLC|L\.L\.C\.|Ltd\.?|Limited|GmbH|Pvt\.?\s*Ltd\.?|Corp\.?|S\.A\.|B\.V\.|AG|PLC|LLP|Pty\.?\s*Ltd\.?)(?=\W|$)|©\s*\d{4}|\(c\)\s*\d{4}")),
        ("leadership", re.compile(r"\b(?:leadership\s+team|co-?founder|founder|chief\s+executive|ceo|board\s+of\s+directors|our\s+team)\b", re.I)),
        ("locations_contact", re.compile(r"\b(?:head\s*office|headquarters|hq|registered\s+office|our\s+offices?|office\s+locations?|contact\s+us|get\s+in\s+touch|visit\s+us|our\s+address)\b", re.I)),
    ],
    "offering": [
        ("product_markers", re.compile(r"\b(?:features|capabilities|specifications|specs|modules|integrations|api\s+reference|documentation|sdk|sku|add-?ons?|product\s+tour)\b", re.I)),
        ("service_markers", re.compile(r"\b(?:deliverables|consulting|managed\s+services?|implementation|onboarding|sla|warranty|guarantee|our\s+services|what\s+we\s+do)\b", re.I)),
    ],
    "customer": [
        ("social_proof", re.compile(r"\b(?:case\s+stud(?:y|ies)|testimonials?|customer\s+stor(?:y|ies)|trusted\s+by|our\s+clients|who\s+we\s+help|who\s+we\s+serve|success\s+stor(?:y|ies)|reviews?)\b", re.I)),
        ("role_targeting", re.compile(r"\b(?:built\s+for|designed\s+for|made\s+for|for\s+(?:teams|enterprises|startups|agencies|developers|marketers|founders|small\s+business(?:es)?|families|students|cfos?|ctos?|cmos?|hr|sales\s+teams))\b", re.I)),
        ("industries", re.compile(r"\b(?:industries\s+we\s+serve|industries|solutions\s+for|by\s+industry)\b", re.I)),
    ],
}

# Signal domains -> the agent whose route they safety-net.
DOMAIN_TO_AGENT = {
    "identity": "agent_1_discovery",
    "offering": "agent_2_offering",
    "customer": "agent_3_customer",
    "commercial": "agent_4_commercial",
    "legal_terms": "agent_4_commercial",
}
AGENT_KEYS = ("agent_1_discovery", "agent_2_offering", "agent_3_customer", "agent_4_commercial")

JSONLD_DOMAINS = {
    "organization": "identity", "corporation": "identity", "localbusiness": "identity", "website": "identity",
    "aboutpage": "identity", "person": "identity",
    "product": "offering", "service": "offering", "softwareapplication": "offering", "webapplication": "offering",
    "productgroup": "offering", "course": "offering",
    "offer": "commercial", "aggregateoffer": "commercial", "pricespecification": "commercial",
    "unitpricespecification": "commercial",
    "review": "customer", "aggregaterating": "customer",
}

HIDDEN_CONTENT_RULES: List[Tuple[str, re.Pattern[str]]] = [
    ("price_toggle_detected", re.compile(r"\b(?:monthly\s*/\s*(?:annual|yearly)|annual(?:ly)?\s*/\s*monthly|billed\s+annually|billed\s+yearly|save\s+\d+\s*%|pay\s+(?:monthly|yearly)|toggle)\b", re.I)),
    ("accordion_or_tab_detected", re.compile(r"(?:aria-expanded|data-accordion|role=[\"']tab[\"']|role=[\"']tabpanel[\"']|faq-accordion|<details\b|data-toggle=[\"'](?:collapse|tab)|class=[\"'][^\"']*(?:accordion|collapse|tabs?)[\"' ])", re.I)),
    ("modal_detected", re.compile(r"(?:role=[\"']dialog[\"']|data-toggle=[\"']modal|class=[\"'][^\"']*modal)", re.I)),
    ("script_loaded_content", re.compile(r"(?:id=[\"'](?:__next|root|app)[\"']\s*>\s*</div>|data-reactroot|ng-app|v-cloak|hx-get)", re.I)),
    ("calculator_detected", re.compile(r"\b(?:pricing\s+calculator|estimate\s+your\s+(?:cost|price)|slider)\b", re.I)),
]

_UNIT_WORDS = r"user|seat|member|location|vehicle|device|employee|contact|transaction|request|order|item|unit|project|hour|gb|account|workspace|site|license"
_FREQ_WORDS = r"month|mo|year|yr|annum|week|day|quarter"
PRICE_CANDIDATE_RE = re.compile(
    rf"(?P<raw>(?:(?P<prefix>starting\s+(?:at|from)|from|only|just)\s+)?"
    rf"(?:(?P<currency>{CURRENCY})\s*(?P<amount>\d[\d,]*(?:\.\d{{1,2}})?)|(?P<amount2>\d[\d,]*(?:\.\d{{1,2}})?)\s*(?P<currency2>USD|EUR|GBP|INR|AUD|CAD)\b)"
    rf"(?:\s*(?:/|per|a|an|each)\s*(?P<unit>{_UNIT_WORDS})s?)?"
    rf"(?:\s*(?:/|per|a|an|each|every)?\s*(?P<freq>{_FREQ_WORDS})s?\b)?"
    rf"(?:\s*,?\s*(?P<billed>billed\s+(?:monthly|annually|yearly|quarterly)))?)",
    re.I,
)
CUSTOM_PRICE_RE = re.compile(r"\b(?:contact\s+(?:sales|us)\s+for\s+pricing|contact\s+sales|custom\s+pricing|request\s+a\s+quote|get\s+a\s+quote|price\s+on\s+request|talk\s+to\s+sales)\b", re.I)
COPYRIGHT_RE = re.compile(r"(?:©|\(c\)|copyright)\s*(?:\d{4}\s*[-–]\s*)?(\d{4})", re.I)
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])")

BLOCK_MAX_WORDS = 350
EXCERPT_WORDS = 300


@dataclass
class Wave0Result:
    page_index: List[PageIndexEntry]
    evidence_store: List[EvidenceItem]
    safety_net_routes: Dict[str, List[str]]
    signal_routes: Dict[str, List[str]]
    price_candidates: List[Dict[str, Any]]
    navigation_tree: Dict[str, Any] = field(default_factory=dict)
    structured_data: List[Dict[str, Any]] = field(default_factory=list)
    crawl_stats: Dict[str, Any] = field(default_factory=dict)
    homepage_page_id: Optional[str] = None
    page_text: Dict[str, str] = field(default_factory=dict)


def _norm_url(url: str) -> str:
    p = urlparse(url.strip())
    path = re.sub(r"/+$", "", p.path or "") or "/"
    return f"{(p.scheme or 'https').lower()}://{(p.netloc or '').lower().removeprefix('www.')}{path}"


def _hash(*parts: str, n: int = 16) -> str:
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:n]


def _as_list(value: Any) -> List[str]:
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return [str(v).strip() for v in value if str(v or "").strip()]
    return [str(value).strip()] if str(value).strip() else []


def chunk_text(text: str, max_words: int = BLOCK_MAX_WORDS) -> List[str]:
    """Split text into blocks of whole paragraphs/sentences; never cuts a sentence in half."""
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n|\n", text or "") if p.strip()]
    blocks: List[str] = []
    current: List[str] = []
    count = 0
    for para in paragraphs:
        units = [para] if len(para.split()) <= max_words else [s for s in _SENTENCE_SPLIT.split(para) if s.strip()]
        for unit in units:
            words = len(unit.split())
            if current and count + words > max_words:
                blocks.append("\n".join(current))
                current, count = [], 0
            current.append(unit)
            count += words
    if current:
        blocks.append("\n".join(current))
    return blocks


def _parse_html(html: str, base_url: str) -> Dict[str, Any]:
    out: Dict[str, Any] = {"header_links": [], "footer_links": [], "jsonld": [], "tables": [], "ctas": [],
                           "text": "", "h1": [], "h2": [], "links": [], "title": "", "meta_description": "",
                           "lang": ""}
    if not html:
        return out
    try:
        from bs4 import BeautifulSoup
    except Exception:  # pragma: no cover - bs4 is a hard dependency of the crawler
        return out
    soup = BeautifulSoup(html, "html.parser")

    def links_in(nodes: Iterable[Any]) -> List[Dict[str, str]]:
        found: List[Dict[str, str]] = []
        for node in nodes:
            for a in node.find_all("a", href=True):
                label = " ".join(a.get_text(" ", strip=True).split())[:80]
                found.append({"label": label, "url": urljoin(base_url, a["href"])})
        return found

    out["header_links"] = links_in(soup.find_all(["header", "nav"]))
    out["footer_links"] = links_in(soup.find_all("footer"))
    out["links"] = [urljoin(base_url, a["href"]) for a in soup.find_all("a", href=True)]
    for script in soup.find_all("script", attrs={"type": re.compile("ld\\+json", re.I)}):
        raw = script.string or script.get_text() or ""
        try:
            data = json.loads(raw)
        except Exception:  # noqa: BLE001 - malformed JSON-LD is recorded as text
            data = {"_unparsed": raw[:2000]}
        out["jsonld"].append(data)
    for table in soup.find_all("table"):
        rows = []
        for tr in table.find_all("tr"):
            cells = [" ".join(c.get_text(" ", strip=True).split()) for c in tr.find_all(["th", "td"])]
            if any(cells):
                rows.append(" | ".join(cells))
        if rows:
            out["tables"].append("\n".join(rows))
    for el in soup.find_all(["button", "a"]):
        cls = " ".join(el.get("class") or []).lower()
        label = " ".join(el.get_text(" ", strip=True).split())
        if label and (el.name == "button" or "btn" in cls or "button" in cls or "cta" in cls) and len(label) <= 60:
            out["ctas"].append(label)
    out["ctas"] = list(dict.fromkeys(out["ctas"]))[:40]
    out["h1"] = [h.get_text(" ", strip=True) for h in soup.find_all("h1")]
    out["h2"] = [h.get_text(" ", strip=True) for h in soup.find_all("h2")]
    if soup.title and soup.title.string:
        out["title"] = soup.title.string.strip()
    meta = soup.find("meta", attrs={"name": "description"})
    if meta and meta.get("content"):
        out["meta_description"] = str(meta["content"]).strip()
    html_tag = soup.find("html")
    if html_tag and html_tag.get("lang"):
        out["lang"] = str(html_tag["lang"]).split("-")[0].lower()
    for tag in soup(["script", "style", "noscript", "svg"]):
        tag.decompose()
    body = soup.find("main") or soup.body or soup
    out["text"] = "\n".join(line.strip() for line in body.get_text("\n").splitlines() if line.strip())
    return out


def _jsonld_types(data: Any) -> List[str]:
    types: List[str] = []

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            t = node.get("@type")
            types.extend(_as_list(t))
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(data)
    return list(dict.fromkeys(types))


def extract_price_candidates(text: str, evidence_id: str, *, page_id: str = "") -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for m in PRICE_CANDIDATE_RE.finditer(text or ""):
        amount = (m.group("amount") or m.group("amount2") or "").replace(",", "")
        currency = (m.group("currency") or m.group("currency2") or "").upper()
        if not amount:
            continue
        start = max(0, m.start() - 60)
        out.append({
            "raw": m.group("raw").strip(),
            "context": " ".join(text[start:m.end() + 60].split()),
            "currency": currency,
            "amount": amount,
            "unit": (m.group("unit") or "").lower() or None,
            "frequency": (m.group("freq") or "").lower() or None,
            "billed": (m.group("billed") or "").lower() or None,
            "starting_at": bool(m.group("prefix")),
            "price_visibility": "starting_at" if m.group("prefix") else "public_exact",
            "evidence_id": evidence_id,
            "page_id": page_id,
        })
    for m in CUSTOM_PRICE_RE.finditer(text or ""):
        out.append({"raw": m.group(0), "context": " ".join(text[max(0, m.start() - 60):m.end() + 60].split()),
                    "currency": None, "amount": None, "unit": None, "frequency": None, "billed": None,
                    "starting_at": False, "price_visibility": "custom_quote_only", "evidence_id": evidence_id,
                    "page_id": page_id})
    return out


def _signals(text: str) -> Tuple[Dict[str, List[str]], Dict[str, float]]:
    hits: Dict[str, List[str]] = {}
    strength: Dict[str, float] = {}
    for domain, rules in SIGNAL_RULES.items():
        found = [name for name, pat in rules if pat.search(text)]
        if found:
            hits[domain] = found
            score = len(found) / 2.0
            if "currency_amount" in found or "legal_entity" in found:
                score = max(score, 1.0)
            strength[domain] = round(min(1.0, score), 2)
    return hits, strength


def run_wave0(pages: Sequence[Dict[str, Any]], *, homepage_url: Optional[str] = None) -> Wave0Result:
    """Normalize crawled pages into the page inventory, evidence store, signals and routes."""
    parsed_pages: List[Dict[str, Any]] = []
    seen: Set[str] = set()
    for raw in pages:
        url = str(raw.get("url") or "").strip()
        if not url:
            continue
        key = _norm_url(url)
        if key in seen:
            continue
        seen.add(key)
        html = str(raw.get("html") or "")
        parsed = _parse_html(html, url) if html else _parse_html("", url)
        text = str(raw.get("text") or raw.get("content") or "").strip() or parsed["text"]
        parsed_pages.append({"raw": raw, "url": url, "key": key, "html": html, "parsed": parsed, "text": text})

    # Homepage: explicit, else the shortest path on the most common host.
    home_key = _norm_url(homepage_url) if homepage_url else None
    if not home_key or home_key not in seen:
        home_key = min((p["key"] for p in parsed_pages), key=lambda k: (urlparse(k).path.count("/"), len(k)), default=None)

    # Link graph for depth / inbound counts.
    known = {p["key"] for p in parsed_pages}
    out_links: Dict[str, Set[str]] = {}
    for p in parsed_pages:
        links = _as_list(p["raw"].get("internal_links")) or p["parsed"]["links"]
        out_links[p["key"]] = {_norm_url(urljoin(p["url"], l)) for l in links} & known - {p["key"]}
    inbound: Dict[str, int] = {k: 0 for k in known}
    for src, targets in out_links.items():
        for t in targets:
            inbound[t] += 1
    depth: Dict[str, int] = {}
    if home_key:
        depth[home_key] = 0
        queue = deque([home_key])
        while queue:
            cur = queue.popleft()
            for nxt in out_links.get(cur, ()):
                if nxt not in depth:
                    depth[nxt] = depth[cur] + 1
                    queue.append(nxt)
    has_link_data = any(out_links.values())

    # Navigation tree from the homepage (fallback: any page with header/footer links).
    nav_source = next((p for p in parsed_pages if p["key"] == home_key and (p["parsed"]["header_links"] or p["parsed"]["footer_links"])), None)
    nav_source = nav_source or next((p for p in parsed_pages if p["parsed"]["header_links"] or p["parsed"]["footer_links"]), None)
    header_keys: Set[str] = set()
    footer_keys: Set[str] = set()
    navigation_tree: Dict[str, Any] = {"header": [], "footer": [], "breadcrumb_patterns": []}
    if nav_source:
        navigation_tree["header"] = nav_source["parsed"]["header_links"][:80]
        navigation_tree["footer"] = nav_source["parsed"]["footer_links"][:120]
        header_keys = {_norm_url(l["url"]) for l in navigation_tree["header"]}
        footer_keys = {_norm_url(l["url"]) for l in navigation_tree["footer"]}
    for p in parsed_pages:
        nav = p["raw"].get("navigation_tree")
        if isinstance(nav, dict) and not navigation_tree["header"]:
            navigation_tree.update({k: v for k, v in nav.items() if k in ("header", "footer", "breadcrumb_patterns")})

    page_index: List[PageIndexEntry] = []
    evidence_store: List[EvidenceItem] = []
    safety_net_routes: Dict[str, List[str]] = {k: [] for k in AGENT_KEYS}
    signal_routes: Dict[str, List[str]] = {k: [] for k in AGENT_KEYS}
    price_candidates: List[Dict[str, Any]] = []
    structured_data: List[Dict[str, Any]] = []
    page_text: Dict[str, str] = {}
    render_failures = 0
    languages: Set[str] = set()
    homepage_page_id: Optional[str] = None

    for p in parsed_pages:
        raw, url, text, parsed = p["raw"], p["url"], p["text"], p["parsed"]
        page_id = str(raw.get("page_id") or mint_stable_id("pg", p["key"]))
        if p["key"] == home_key:
            homepage_page_id = page_id
        title = str(raw.get("title") or parsed["title"] or "").strip()
        h1_list = _as_list(raw.get("h1")) or parsed["h1"]
        h2_list = _as_list(raw.get("h2")) or parsed["h2"]
        meta = str(raw.get("meta_description") or parsed["meta_description"] or "").strip()
        collected_at = str(raw.get("collected_at") or utc_now_iso())
        language = str(raw.get("language") or parsed["lang"] or "en").split("-")[0].lower() or "en"
        languages.add(language)
        status = int(raw.get("status_code") or 200)
        render_failed = status >= 400 or not text
        render_failures += int(render_failed)
        page_hash = _hash(p["key"], text, n=16)
        page_text[page_id] = text

        ev_ids: List[str] = []

        def add_ev(content: str, ev_type: str, block: int, heading: Optional[List[str]] = None) -> str:
            ev_hash = _hash(page_id, ev_type, str(block), content, n=16)
            ev_id = f"ev_{ev_hash}"
            evidence_store.append(EvidenceItem(
                evidence_id=ev_id, page_id=page_id, url=url, evidence_type=ev_type,
                selector=f"{ev_type}[{block}]", content=content, collected_at=collected_at,
                content_hash=ev_hash, block_index=block, heading_path=heading or [],
            ))
            ev_ids.append(ev_id)
            return ev_id

        for i, block in enumerate(chunk_text(text) or ([text] if text else [])):
            ev_id = add_ev(block, "text_block", i, h1_list[:1])
            price_candidates.extend(extract_price_candidates(block, ev_id, page_id=page_id))

        jsonld_items = list(raw.get("structured_data") or raw.get("raw_schema") or []) or parsed["jsonld"]
        ld_types = _as_list(raw.get("json_ld_types")) or []
        for j, item in enumerate(jsonld_items):
            content = json.dumps(item, ensure_ascii=False, default=str)
            ev_id = add_ev(content, "json_ld", j)
            types = _jsonld_types(item)
            ld_types.extend(types)
            structured_data.append({"page_id": page_id, "url": url, "types": types, "evidence_id": ev_id,
                                    "data": item if len(content) <= 4000 else {"_truncated_preview": content[:4000]}})
        ld_types = list(dict.fromkeys(ld_types))
        for t_i, table in enumerate(parsed["tables"]):
            ev_id = add_ev(table, "table", t_i)
            price_candidates.extend(extract_price_candidates(table, ev_id, page_id=page_id))
        ctas = _as_list(raw.get("ctas")) or parsed["ctas"]
        if ctas:
            add_ev("\n".join(ctas), "cta_list", 0)

        combined = "\n".join([title, " ".join(h1_list), " ".join(h2_list), meta, text, " ".join(ctas)])
        hits, strength = _signals(combined)
        for t in ld_types:
            dom = JSONLD_DOMAINS.get(t.lower())
            if dom:
                hits.setdefault(dom, [])
                if f"jsonld_{t.lower()}" not in hits[dom]:
                    hits[dom].append(f"jsonld_{t.lower()}")
                strength[dom] = max(strength.get(dom, 0.0), 1.0 if dom in ("commercial", "offering") else 0.75)
        if ld_types:
            hits.setdefault("structured_data", []).extend(ld_types)

        hidden = [name for name, pat in HIDDEN_CONTENT_RULES if pat.search(combined + "\n" + p["html"])]
        hidden.extend(f for f in _as_list(raw.get("hidden_content_flags")) if f not in hidden)
        copyright_years = [int(y) for y in COPYRIGHT_RE.findall(text)]

        for dom, score in strength.items():
            agent_key = DOMAIN_TO_AGENT.get(dom)
            if not agent_key:
                continue
            if page_id not in signal_routes[agent_key]:
                signal_routes[agent_key].append(page_id)
            if score >= 1.0 and page_id not in safety_net_routes[agent_key]:
                safety_net_routes[agent_key].append(page_id)
        if page_id == homepage_page_id:  # the homepage serves every specialist
            for agent_key in AGENT_KEYS:
                for routes in (signal_routes, safety_net_routes):
                    if page_id not in routes[agent_key]:
                        routes[agent_key].append(page_id)

        key = p["key"]
        in_header, in_footer = key in header_keys, key in footer_keys
        nav_location = str(raw.get("nav_location") or "") or (
            "header+footer" if in_header and in_footer else "header" if in_header else "footer" if in_footer
            else ("orphan" if has_link_data and inbound.get(key, 0) == 0 and key != home_key else "body"))

        page_index.append(PageIndexEntry(
            page_id=page_id, url=url, title=title, h1=h1_list[0] if h1_list else "", meta_description=meta,
            h1_list=h1_list[:5], h2_list=h2_list[:15], nav_location=nav_location,
            depth=depth.get(key, raw.get("depth") if raw.get("depth") is not None else (urlparse(key).path.strip("/").count("/") + 1 if urlparse(key).path.strip("/") else 0)),
            inbound_internal_links=inbound.get(key, 0), outbound_internal_links=len(out_links.get(key, ())),
            word_count=len(text.split()), language=language, detected_signals=hits, signal_strength=strength,
            json_ld_types=ld_types, evidence_ids=ev_ids, hidden_content_flags=hidden, content_hash=page_hash,
            render_failed=render_failed, copyright_year=max(copyright_years) if copyright_years else None,
        ))

    crawl_stats = {
        "pages_normalized": len(page_index),
        "evidence_items": len(evidence_store),
        "render_failures": render_failures,
        "languages": sorted(languages),
        "pages_with_hidden_content": sum(1 for p in page_index if p.hidden_content_flags),
        "pages_with_price_toggle": sum(1 for p in page_index if "price_toggle_detected" in p.hidden_content_flags),
    }
    return Wave0Result(
        page_index=page_index, evidence_store=evidence_store, safety_net_routes=safety_net_routes,
        signal_routes=signal_routes, price_candidates=price_candidates, navigation_tree=navigation_tree,
        structured_data=structured_data, crawl_stats=crawl_stats, homepage_page_id=homepage_page_id,
        page_text=page_text,
    )


def pre_classify_site(
    pages: Sequence[Dict[str, Any]],
) -> Tuple[List[PageIndexEntry], List[EvidenceItem], Dict[str, List[str]], List[Dict[str, Any]]]:
    """Backward-compatible 4-tuple view of ``run_wave0``."""
    w0 = run_wave0(pages)
    return w0.page_index, w0.evidence_store, w0.safety_net_routes, w0.price_candidates


def page_signal_score(page: PageIndexEntry) -> float:
    """Rank pages for budget trimming and excerpts: signal strength + nav prominence - depth."""
    score = sum(page.signal_strength.values())
    if page.nav_location.startswith("header"):
        score += 1.0
    elif "footer" in page.nav_location:
        score += 0.5
    if page.depth == 0:
        score += 3.0
    elif page.depth is not None:
        score -= 0.1 * min(page.depth, 5)
    return round(score, 3)


def excerpt(text: str, words: int = EXCERPT_WORDS) -> str:
    return " ".join((text or "").split()[:words])
