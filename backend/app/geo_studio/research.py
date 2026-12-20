"""Research before generation.

Gathers, for one target prompt / keyword / market, every input the writer may use, and gives each
usable fact a source id: ``C:<claim_id>`` for approved brand claims, ``S<n>`` for everything else
(competitor and AI-cited pages, the customer's existing page, SERP questions). The writer may only
cite these ids, and the evidence gate checks every citation against them.

Each block records its status and where it came from, so the customer sees what research was used and
what was unavailable. Paid third-party data (keyword metrics, live SERP) is only fetched when asked.
"""
from __future__ import annotations
from app.db.compat import connect as db_connect

import asyncio
import re
from collections import Counter
from typing import Any, Dict, List, Optional
from urllib.parse import urlsplit

MAX_PAGES = 4
_TERM = re.compile(r"[a-z0-9]{3,}")
_STOP = {"the", "and", "for", "with", "what", "how", "best", "are", "you", "your", "from", "that", "this", "which", "why", "does", "can"}


def terms(text: str) -> set:
    return {t for t in _TERM.findall((text or "").lower()) if t not in _STOP}


def _host(u: str) -> str:
    return (urlsplit(u).hostname or "").lower().removeprefix("www.")


def _market(project: Dict[str, Any], code: str) -> Dict[str, Any]:
    """Provider location parameters for the market: {location_code, language_code, country}."""
    from app.research.client import market_params

    m = next((m for m in project.get("markets") or [] if code and str(m.get("country") or "").upper() == code.upper()), None)
    out = market_params(project, code or None, (m or {}).get("language"))
    return {**out, "language": out["language_code"]}


async def _page(url: str) -> Dict[str, Any]:
    """Fetch and extract one page (SSRF-checked); a summary the writer and the duplicate gate can use."""
    from app.readiness.extract import extract
    from app.readiness.service import fetch_page

    status, final, body, headers, _chain, error = await fetch_page(url)
    if error or not status or status >= 400 or not body:
        return {"url": url, "status": "unavailable", "reason": error or f"HTTP {status}"}
    doc = extract(body, final)
    types = sorted({str(i.get("@type")) for e in doc.get("jsonld") or [] for i in e.get("items") or [] if i.get("@type")})
    paras = [b["text"] for b in doc.get("blocks") or [] if b.get("type") == "p" and len(b.get("text", "").split()) >= 12]
    return {"url": final, "status": "ok", "title": doc.get("title"), "headings": [h["text"] for h in doc.get("headings") or []][:30],
            "schema_types": types, "words": doc["stats"]["main_words"], "passages": paras[:12], "text": doc.get("main_text", "")[:60_000],
            "byline": doc.get("byline"), "published": (doc.get("dates") or {}).get("published") if isinstance(doc.get("dates"), dict) else None}


def _ai_cited(org: str, project: Dict[str, Any], prompt: str) -> Dict[str, Any]:
    from app.readiness import service as rs

    if not prompt:
        return {"status": "not_requested", "reason": "No target prompt.", "pages": [], "runs": 0}
    try:
        res = rs.cited_pages(org, project, None, prompt)
    except Exception as exc:  # noqa: BLE001
        return {"status": "unavailable", "reason": str(exc)[:200], "pages": [], "runs": 0}
    if not res["runs"]:
        return {"status": "no_observations", "reason": "No tracked AI answers for this prompt yet. Track it in AI Visibility or Prompt Lab.",
                "pages": [], "runs": 0}
    return {"status": "ok", "runs": res["runs"], "engines": res["engines"], "pages": res["competitor_pages"][:10],
            "own_pages": res["own_pages"], "own_cited_runs": res["own_cited_runs"]}


def _serp(org: str, keyword: str, market: Dict[str, Any]) -> Dict[str, Any]:
    from app.research import topics

    return topics._serp(org, keyword, market, False)  # noqa: SLF001 - same one live SERP fetch the Topic Finder uses


def _keyword(org: str, keyword: str, market: Dict[str, Any]) -> Dict[str, Any]:
    from app.research import keywords

    return keywords.overview(org, keyword, market)


def _tracked_prompts(org: str, pid: str, prompt: str, keyword: str) -> List[str]:
    import sqlite3

    from app.workspace.store import get_registry

    want = terms(prompt) | terms(keyword)
    c = db_connect(get_registry().db_path, timeout=15)
    try:
        rows = c.execute("SELECT prompt_text FROM project_prompts WHERE org_id=? AND project_id=?", (org, pid)).fetchall()
    except sqlite3.OperationalError:
        rows = []
    finally:
        c.close()
    scored = [(len(want & terms(r[0])), r[0]) for r in rows if r[0] and r[0].strip().lower() != prompt.strip().lower()]
    return [t for s, t in sorted(scored, reverse=True) if s >= max(1, len(want) // 3)][:10]


def _own_pages(org: str, project: Dict[str, Any], prompt: str, keyword: str) -> List[Dict[str, Any]]:
    from app.readiness import store as rd

    want = terms(prompt) | terms(keyword)
    try:
        rows = rd.latest_per_url(org, project["project_id"], owner="own", limit=500)
    except Exception:  # noqa: BLE001
        return []
    scored = []
    for r in rows:
        if r.get("source") == "draft":
            continue
        s = len(want & (terms(r.get("title") or "") | terms(r.get("url") or "")))
        if s:
            scored.append((s, {"url": r["url"], "title": r.get("title"), "readiness": r.get("overall"), "match": s}))
    return [x for _, x in sorted(scored, key=lambda t: -t[0])][:8]


async def build(org: str, project: Dict[str, Any], *, prompt: str, keyword: str, market: str, fmt: str, target_url: Optional[str],
                actor: str, use_paid_data: bool = False) -> Dict[str, Any]:
    from app.brand_vault.knowledge import knowledge
    from app.readiness.service import _is_own  # noqa: PLC2701

    pid = project["project_id"]
    mk = _market(project, market)
    out: Dict[str, Any] = {"prompt": prompt, "keyword": keyword, "market": mk, "format": fmt, "target_url": target_url, "blocks": {}}
    sources: List[Dict[str, Any]] = []

    def add_source(kind: str, title: str, url: Optional[str], text: str, origin: str) -> str:
        sid = f"S{len(sources) + 1}"
        sources.append({"id": sid, "kind": kind, "title": (title or url or kind)[:200], "url": url, "text": text[:1500], "origin": origin})
        return sid

    # keyword and search intent (paid, optional)
    if use_paid_data and keyword:
        try:
            kw = await asyncio.to_thread(_keyword, org, keyword, mk)
            out["blocks"]["keyword"] = {"status": "ok", "evidence_class": "ESTIMATED_THIRD_PARTY", "data": kw}
        except Exception as exc:  # noqa: BLE001
            out["blocks"]["keyword"] = {"status": "unavailable", "reason": f"{exc.__class__.__name__}: {str(exc)[:160]}"}
    else:
        out["blocks"]["keyword"] = {"status": "not_requested", "reason": "Keyword metrics use paid data; tick “use paid research data” to include them."}
    intent = _intent(prompt or keyword, out["blocks"]["keyword"])
    out["blocks"]["intent"] = intent

    # SERP: competitor pages, related questions, related searches (paid, optional)
    serp: Dict[str, Any] = {}
    if use_paid_data and (keyword or prompt):
        try:
            serp = await asyncio.to_thread(_serp, org, keyword or prompt, mk)
            out["blocks"]["serp"] = {"status": "ok" if serp.get("status") == "OBSERVED" else "unavailable", "reason": serp.get("reason"),
                                     "evidence_class": "OBSERVED", "headlines": serp.get("headlines", []),
                                     "fetched_at": serp.get("fetched_at")}
        except Exception as exc:  # noqa: BLE001
            out["blocks"]["serp"] = {"status": "unavailable", "reason": f"{exc.__class__.__name__}: {str(exc)[:160]}"}
    else:
        out["blocks"]["serp"] = {"status": "not_requested", "reason": "Live SERP uses paid data."}
    related = list(dict.fromkeys(serp.get("people_also_ask") or []))[:12]
    out["blocks"]["related_questions"] = {"status": "ok" if related else ("not_requested" if not use_paid_data else "none_found"),
                                          "evidence_class": "OBSERVED", "questions": related, "source": "Google People Also Ask"}
    tracked = await asyncio.to_thread(_tracked_prompts, org, pid, prompt, keyword)
    fan = list(dict.fromkeys((serp.get("related_searches") or [])[:10] + tracked))
    out["blocks"]["fanouts"] = {"status": "ok" if fan else "none_found", "queries": fan,
                                "method": "Related searches from the live SERP plus this project's tracked prompts that share the topic's terms. "
                                          "No query is invented by a model."}

    # AI-cited sources for the target prompt
    cited = await asyncio.to_thread(_ai_cited, org, project, prompt)
    out["blocks"]["ai_cited"] = {k: v for k, v in cited.items()}

    # competitor pages to read: AI-cited first, then SERP results that are not ours
    urls: List[str] = [p["url"] for p in cited.get("pages") or []]
    urls += [h["url"] for h in serp.get("headlines") or [] if h.get("url") and not _is_own(project, h["url"])]
    urls = [u for u in dict.fromkeys(urls) if u and u.startswith("http")][:MAX_PAGES]
    pages = await asyncio.gather(*[_page(u) for u in urls]) if urls else []
    comp = []
    corpus: List[Dict[str, Any]] = []  # page text for the duplicate-content gate (not returned by the API)
    for p in pages:
        if p["status"] == "ok":
            corpus.append({"url": p["url"], "origin": "competitor", "text": p["text"][:20000]})
        if p["status"] == "ok":
            p["source_id"] = add_source("competitor_page", p["title"], p["url"], " ".join(p["passages"][:6]), "external")
        comp.append({k: v for k, v in p.items() if k != "text"})
    out["blocks"]["competitor_pages"] = {"status": "ok" if any(p["status"] == "ok" for p in pages) else ("none_found" if not urls else "unavailable"),
                                         "pages": comp, "evidence_class": "OBSERVED"}

    # existing customer content
    existing: Dict[str, Any] = {"pages": await asyncio.to_thread(_own_pages, org, project, prompt, keyword)}
    if target_url:
        tp = await _page(target_url)
        existing["target"] = {k: v for k, v in tp.items() if k != "text"}
        if tp["status"] == "ok":
            existing["target"]["source_id"] = add_source("customer_page", tp["title"], tp["url"], " ".join(tp["passages"][:8]), "customer")
            corpus.append({"url": tp["url"], "origin": "customer_target", "text": tp["text"][:20000]})
    existing["status"] = "ok" if existing["pages"] or existing.get("target", {}).get("status") == "ok" else "none_found"
    out["blocks"]["existing_content"] = existing

    # approved brand knowledge
    k = await asyncio.to_thread(knowledge, org, pid, consumer="content_studio", actor=actor, query=f"{prompt} {keyword}", claim_limit=60,
                                reference_limit=4)
    out["blocks"]["brand"] = {"status": "ok" if k["profile"] or k["claims"] else "not_configured",
                              "reason": None if k["profile"] else "No approved brand profile: tone, terminology and positioning cannot be applied.",
                              "profile_version": k["profile_version"], "registry_hash": k["registry_hash"], "profile": k["profile"],
                              "claims": k["claims"], "reference": k["reference"], "rules": k["rules"]}

    # structured data competitors use, and what this format should carry
    from app.geo_studio.formats import FORMATS

    used = Counter(t for p in comp if p.get("status") == "ok" for t in p.get("schema_types") or [])
    out["blocks"]["structured_data"] = {"status": "ok", "format_types": FORMATS[fmt]["schema"],
                                        "competitor_types": [{"type": t, "pages": n} for t, n in used.most_common(12)]}
    out["sources"] = sources
    out["corpus"] = corpus
    out["summary"] = {key: b.get("status") for key, b in out["blocks"].items()}
    return out


def _intent(text: str, kw_block: Dict[str, Any]) -> Dict[str, Any]:
    data = kw_block.get("data") or {}
    provided = data.get("search_intent") or data.get("intent") or (data.get("row") or {}).get("intent") if isinstance(data, dict) else None
    if provided:
        return {"status": "ok", "intent": provided, "method": "Search intent reported by the keyword data provider."}
    t = (text or "").lower()
    rules = [("transactional", r"\b(buy|price|pricing|cost|discount|deal|order|subscribe|trial)\b"),
             ("commercial", r"\b(best|top|vs|versus|alternative|alternatives|review|reviews|compare|comparison)\b"),
             ("navigational", r"\b(login|sign in|download|app|official)\b"),
             ("informational", r"^(how|what|why|when|where|who|which|can|does|is|are|should)\b|\b(guide|tutorial|examples?|definition)\b")]
    for name, rx in rules:
        if re.search(rx, t):
            return {"status": "ok", "intent": name, "method": f"Inferred from wording (rule: {rx}). Use paid keyword data for the provider's label."}
    return {"status": "ok", "intent": "informational", "method": "Default when no wording rule matches."}


def digest(research: Dict[str, Any], max_chars: int = 16000) -> str:
    """The research as the writer sees it: every citable item with its id."""
    b = research["blocks"]
    lines = [f"TARGET PROMPT: {research['prompt']}", f"TARGET KEYWORD: {research['keyword']}",
             f"MARKET: {research['market'].get('country')} / {research['market'].get('language')}", f"SEARCH INTENT: {b['intent']['intent']}"]
    if b["related_questions"].get("questions"):
        lines.append("RELATED QUESTIONS (answer the relevant ones): " + " | ".join(b["related_questions"]["questions"]))
    if b["fanouts"].get("queries"):
        lines.append("QUERY FAN-OUTS TO COVER: " + " | ".join(b["fanouts"]["queries"]))
    if b["structured_data"]["competitor_types"]:
        lines.append("SCHEMA TYPES CITED PAGES USE: " + ", ".join(f"{x['type']}({x['pages']})" for x in b["structured_data"]["competitor_types"]))
    lines.append("CITABLE SOURCES (cite with [S#]; external pages are not brand facts):")
    for s in research["sources"]:
        lines.append(f"[{s['id']}] ({s['origin']}, {s['kind']}) {s['title']} <{s['url']}>: {s['text'][:900]}")
    brand = b["brand"]
    if brand.get("claims"):
        lines.append("APPROVED BRAND CLAIMS (cite with [C:<claim_id>]):")
        for c in brand["claims"]:
            lines.append(f"[C:{c['claim_id']}] [{c['category']}] {c['statement']}" + (f" (value: {c['value']})" if c.get("value") else ""))
    text = "\n".join(lines)
    return text[:max_chars]
