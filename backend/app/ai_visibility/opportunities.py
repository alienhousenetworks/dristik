"""Citation opportunity intelligence.

An opportunity: for a tracked prompt on an engine, a competitor's page is cited and none of the
customer's pages is. For each, Dristik

1. records the competitor URL, prompt, engine and the answers (observation IDs) that cite it;
2. reads the competitor page (robots.txt and SSRF rules apply);
3. finds the customer's equivalent page among the pages of the latest audit crawl;
4. compares content coverage, factual evidence, entities and supporting information;
5. writes an improvement recommendation in which every item cites its evidence;
6. can send the opportunity to the GEO Content Studio as a brief.

Recommendations never state facts about the customer: they say what is missing and ask for the
customer's own verifiable information. Competitor facts are shown as evidence, never copied.
"""
from __future__ import annotations

import json
import logging
import math
import re
import sqlite3
from app.db.compat import connect as db_connect
import uuid
from collections import Counter, defaultdict
from typing import Any, Awaitable, Callable, Dict, Iterable, List, Optional, Tuple

from app.ai_visibility import store
from app.ai_visibility.source_metrics import _by_obs, category_of, is_cited

logger = logging.getLogger(__name__)

FetchFn = Callable[[str], Awaitable[Tuple[Optional[int], str, str]]]
MATCH_THRESHOLD = 0.12
ANALYZE_LIMIT = 10

_SCHEMA = """
CREATE TABLE IF NOT EXISTS ai_visibility_opportunities (
    opportunity_id TEXT PRIMARY KEY,
    org_id TEXT NOT NULL,
    project_id TEXT NOT NULL,
    prompt_id TEXT NOT NULL,
    prompt_text TEXT NOT NULL,
    engine_key TEXT NOT NULL,
    competitor_url TEXT NOT NULL,
    competitor_domain TEXT NOT NULL,
    competitor_host TEXT,
    answers INTEGER NOT NULL DEFAULT 0,
    best_position INTEGER,
    observation_ids_json TEXT NOT NULL DEFAULT '[]',
    answer_segments_json TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'new',
    customer_url TEXT,
    match_score REAL,
    analysis_json TEXT,
    analysis_status TEXT NOT NULL DEFAULT 'pending',
    analysis_error TEXT,
    content_item_id TEXT,
    dismissed_reason TEXT,
    actor TEXT,
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL,
    analyzed_at TEXT,
    updated_at TEXT NOT NULL,
    UNIQUE (org_id, project_id, prompt_id, engine_key, competitor_url)
);
CREATE INDEX IF NOT EXISTS idx_aivop ON ai_visibility_opportunities(org_id, project_id, status, answers);
"""
_migrated: set = set()

_STOP = set("""a an and are as at be by for from has have how i in is it its of on or that the this to was were what
when where which who why will with you your our we they their can do does best top vs versus more most not no
than then into about over under also any all each other such only own same so too very just""".split())
_NUM_FACT = re.compile(r"[^.!?\n]*\b\d[\d,.]*\s*(?:%|percent|x|times|million|billion|k\b|users|customers|hours|days|"
                       r"minutes|years|countries|languages|integrations|\$|€|£|₹)?[^.!?\n]*[.!?]?", re.I)
_ENTITY = re.compile(r"\b(?:[A-Z][a-zA-Z0-9&+.-]{1,}(?:\s+(?:[A-Z][a-zA-Z0-9&+.-]{1,}|of|for|and|&)){0,3})")
_PRICE = re.compile(r"[$€£₹]\s?\d|\b\d+\s?(?:usd|eur|gbp|inr)\b|/\s?(?:mo|month|year|yr)\b", re.I)


def _connect():
    conn = db_connect(store.db_path(), timeout=15)
    conn.row_factory = sqlite3.Row
    if store.db_path() not in _migrated:
        conn.executescript(_SCHEMA)
        conn.commit()
        _migrated.add(store.db_path())
    return conn


def _row(r: sqlite3.Row) -> Dict[str, Any]:
    d = dict(r)
    d["observation_ids"] = json.loads(d.pop("observation_ids_json") or "[]")
    d["answer_segments"] = json.loads(d.pop("answer_segments_json") or "[]")
    d["analysis"] = json.loads(d.pop("analysis_json") or "null")
    return d


# ------------------------------------------------------------------------------ candidates
def candidates(rows: List[Dict[str, Any]], classes: Dict[str, Dict[str, Any]],
               prompt_text: Dict[str, str]) -> List[Dict[str, Any]]:
    """Competitor URLs cited for a prompt on an engine in answers where no owned source is cited."""
    found: Dict[tuple, Dict[str, Any]] = {}
    for oid, rs in _by_obs(rows).items():
        if any(is_cited(r) and category_of(r, classes) == "OWNED" for r in rs):
            continue
        for r in rs:
            if not is_cited(r) or category_of(r, classes) != "COMPETITOR":
                continue
            key = (r["prompt_id"], r["engine_key"], r["canonical_url"])
            c = found.setdefault(key, {"prompt_id": r["prompt_id"], "prompt_text": prompt_text.get(r["prompt_id"], ""),
                                       "engine_key": r["engine_key"], "competitor_url": r["canonical_url"],
                                       "fetch_url": r["url"], "competitor_domain": r["domain"],
                                       "competitor_host": r.get("competitor_host"), "observation_ids": [],
                                       "answer_segments": [], "best_position": None, "first_seen": r["observed_at"],
                                       "last_seen": r["observed_at"]})
            if oid not in c["observation_ids"]:
                c["observation_ids"].append(oid)
            for seg in r.get("answer_segments") or []:
                if seg not in c["answer_segments"] and len(c["answer_segments"]) < 5:
                    c["answer_segments"].append(seg)
            if r.get("position") and (c["best_position"] is None or r["position"] < c["best_position"]):
                c["best_position"] = r["position"]
            c["first_seen"] = min(c["first_seen"], r["observed_at"])
            c["last_seen"] = max(c["last_seen"], r["observed_at"])
    out = list(found.values())
    out.sort(key=lambda c: (-len(c["observation_ids"]), c["best_position"] or 99))
    return out


def upsert_candidates(org_id: str, project_id: str, cands: Iterable[Dict[str, Any]]) -> int:
    ts = store.now_iso()
    n = 0
    with _connect() as conn:
        for c in cands:
            n += 1
            conn.execute(
                "INSERT INTO ai_visibility_opportunities (opportunity_id, org_id, project_id, prompt_id, prompt_text, "
                "engine_key, competitor_url, competitor_domain, competitor_host, answers, best_position, "
                "observation_ids_json, answer_segments_json, first_seen, last_seen, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(org_id, project_id, prompt_id, engine_key, competitor_url) DO UPDATE SET "
                "answers = excluded.answers, best_position = excluded.best_position, "
                "observation_ids_json = excluded.observation_ids_json, answer_segments_json = excluded.answer_segments_json, "
                "last_seen = excluded.last_seen, prompt_text = excluded.prompt_text, updated_at = excluded.updated_at",
                (f"aivop_{uuid.uuid4().hex[:14]}", org_id, project_id, c["prompt_id"], c["prompt_text"], c["engine_key"],
                 c["competitor_url"], c["competitor_domain"], c.get("competitor_host"), len(c["observation_ids"]),
                 c["best_position"], json.dumps(c["observation_ids"][:50]), json.dumps(c["answer_segments"]),
                 c["first_seen"], c["last_seen"], ts))
        conn.commit()
    return n


def list_opportunities(org_id: str, project_id: str, *, status: Optional[str] = None,
                       engine: Optional[str] = None, competitor: Optional[str] = None) -> List[Dict[str, Any]]:
    sql = "SELECT * FROM ai_visibility_opportunities WHERE org_id = ? AND project_id = ?"
    args: List[Any] = [org_id, project_id]
    for col, val in (("status", status), ("engine_key", engine), ("competitor_host", competitor)):
        if val:
            sql += f" AND {col} = ?"
            args.append(val)
    with _connect() as conn:
        rows = conn.execute(sql + " ORDER BY answers DESC, best_position", args).fetchall()
    return [_row(r) for r in rows]


def get(org_id: str, project_id: str, opportunity_id: str) -> Optional[Dict[str, Any]]:
    with _connect() as conn:
        r = conn.execute("SELECT * FROM ai_visibility_opportunities WHERE org_id = ? AND project_id = ? AND opportunity_id = ?",
                         (org_id, project_id, opportunity_id)).fetchone()
    return _row(r) if r else None


def _update(opportunity_id: str, **values: Any) -> None:
    values["updated_at"] = store.now_iso()
    cols = ", ".join(f"{k} = ?" for k in values)
    with _connect() as conn:
        conn.execute(f"UPDATE ai_visibility_opportunities SET {cols} WHERE opportunity_id = ?",
                     [*values.values(), opportunity_id])
        conn.commit()


# ------------------------------------------------------------------------------ page reading
def read_page(html: str, url: str) -> Dict[str, Any]:
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html or "", "html.parser")
    types: List[str] = []
    for s in soup.find_all("script", attrs={"type": "application/ld+json"}):
        try:
            data = json.loads(s.string or s.get_text() or "")
        except (ValueError, TypeError):
            continue
        stack = [data]
        while stack:
            node = stack.pop()
            if isinstance(node, list):
                stack.extend(node)
            elif isinstance(node, dict):
                t = node.get("@type")
                types.extend(x for x in (t if isinstance(t, list) else [t]) if isinstance(x, str) and x not in types)
                stack.extend(v for k, v in node.items() if k in ("@graph", "mainEntity"))
    author = bool(soup.find(attrs={"rel": "author"}) or soup.find("meta", attrs={"name": "author"})
                  or soup.find(class_=re.compile(r"author|byline", re.I)))
    dated = bool(soup.find("time") or soup.find("meta", attrs={"property": re.compile("article:(published|modified)_time")}))
    tables = len(soup.find_all("table"))
    for tag in soup(["script", "style", "noscript", "svg", "nav", "footer", "header", "form"]):
        tag.decompose()
    headings = [re.sub(r"\s+", " ", h.get_text(" ", strip=True)) for h in soup.find_all(["h2", "h3"])]
    h1 = [re.sub(r"\s+", " ", h.get_text(" ", strip=True)) for h in soup.find_all("h1")]
    main = soup.find("main") or soup.find("article") or soup.body or soup
    text = re.sub(r"\s+", " ", main.get_text(" ", strip=True) if main else "").strip()
    host = re.sub(r"^www\.", "", re.sub(r"^https?://", "", url).split("/")[0])
    outbound = 0
    for a in (main.find_all("a", href=True) if main else []):
        href = a["href"]
        if href.startswith("http") and host not in href:
            outbound += 1
    return {"url": url, "title": (soup.title.get_text(strip=True) if soup.title else "")[:300], "h1": h1[:3],
            "headings": [h for h in headings if h][:60], "text": text[:60000], "words": len(text.split()),
            "schema_types": types[:30], "tables": tables, "has_author": author, "has_date": dated,
            "outbound_links": outbound, "faq": bool({"FAQPage", "QAPage"} & set(types)) or any(
                h.endswith("?") for h in headings) or bool(re.search(r"\bFAQs?\b|frequently asked", text[:20000], re.I))}


def page_from_evidence(p: Any) -> Dict[str, Any]:
    """Customer page from a stored audit crawl (PageEvidence)."""
    text = (getattr(p, "body_text", "") or getattr(p, "text_content", "") or "")
    headings = list(getattr(p, "h2", None) or []) + list(getattr(p, "h3", None) or [])
    types = list(getattr(p, "schema_types", None) or [])
    return {"url": p.url, "title": p.title or "", "h1": list(getattr(p, "h1", None) or [])[:3],
            "headings": [h for h in headings if h][:60], "text": text[:60000], "words": len(text.split()),
            "schema_types": types, "tables": text.count("|") // 6, "has_author": None, "has_date": None,
            "outbound_links": None, "faq": "FAQPage" in types or any(str(h).endswith("?") for h in headings)}


# ------------------------------------------------------------------------------ comparison
def _tokens(text: str) -> List[str]:
    return [t for t in re.findall(r"[a-z0-9][a-z0-9+#.-]{1,}", (text or "").lower()) if t not in _STOP and len(t) > 2]


def _cosine(a: Counter, b: Counter) -> float:
    if not a or not b:
        return 0.0
    dot = sum(v * b.get(k, 0) for k, v in a.items())
    return dot / (math.sqrt(sum(v * v for v in a.values())) * math.sqrt(sum(v * v for v in b.values())))


def _doc(page: Dict[str, Any]) -> Counter:
    c = Counter(_tokens(page.get("title", "")) * 3)
    c.update(_tokens(" ".join(page.get("h1") or [])) * 2)
    c.update(_tokens(" ".join(page.get("headings") or [])))
    c.update(_tokens((page.get("text") or "")[:3000]))
    return c


def match_customer_page(prompt: str, competitor: Dict[str, Any], pages: List[Dict[str, Any]]) -> Tuple[Optional[Dict[str, Any]], float, List[Dict[str, Any]]]:
    query = Counter(_tokens(prompt) * 3)
    query.update(_tokens(competitor.get("title", "")) * 2)
    query.update(_tokens(" ".join(competitor.get("h1") or [])) * 2)
    query.update(_tokens(" ".join(competitor.get("headings") or [])))
    scored = sorted(((round(_cosine(query, _doc(p)), 3), p) for p in pages), key=lambda x: -x[0])
    ranked = [{"url": p["url"], "title": p.get("title"), "score": s} for s, p in scored[:5]]
    if scored and scored[0][0] >= MATCH_THRESHOLD:
        return scored[0][1], scored[0][0], ranked
    return None, scored[0][0] if scored else 0.0, ranked


def _entities(text: str, limit: int = 60) -> List[str]:
    found: Counter = Counter()
    for m in _ENTITY.finditer(text or ""):
        e = m.group(0).strip(" .-&")
        if len(e) < 3 or e.lower() in _STOP or e.split()[0].lower() in _STOP:
            continue
        found[e] += 1
    return [e for e, n in found.most_common(limit) if n >= 1]


def _facts(text: str, limit: int = 12) -> List[str]:
    out = []
    for m in _NUM_FACT.finditer(text or ""):
        s = m.group(0).strip()
        if 30 <= len(s) <= 300 and re.search(r"\d", s) and s not in out:
            out.append(s)
        if len(out) >= limit:
            break
    return out


def compare(prompt: str, competitor: Dict[str, Any], customer: Optional[Dict[str, Any]],
            answer_segments: List[str]) -> Dict[str, Any]:
    ctext_low = (customer or {}).get("text", "").lower()
    missing_topics = []
    for h in competitor.get("headings") or []:
        terms = [t for t in _tokens(h) if len(t) > 3]
        if terms and (not customer or sum(1 for t in terms if t in ctext_low) / len(terms) < 0.5):
            missing_topics.append(h)
    comp_entities = _entities(competitor.get("text", "")[:20000])
    answer_entities = _entities(" ".join(answer_segments))
    missing_entities = [e for e in dict.fromkeys(answer_entities + comp_entities)
                        if not customer or e.lower() not in ctext_low][:25]
    comp_facts = _facts(competitor.get("text", ""))
    cust_facts = _facts((customer or {}).get("text", ""))
    signals = {
        "faq": "an FAQ section", "tables": "a comparison or data table", "has_author": "a named author",
        "has_date": "a visible published/updated date", "outbound_links": "links to supporting sources",
    }
    support_gaps = []
    for key, label in signals.items():
        cv, uv = competitor.get(key), (customer or {}).get(key)
        if cv and not uv and uv is not None:
            support_gaps.append({"signal": key, "label": label, "competitor": cv, "customer": uv})
        elif cv and customer is None:
            support_gaps.append({"signal": key, "label": label, "competitor": cv, "customer": None})
    schema_gap = sorted(set(competitor.get("schema_types") or []) - set((customer or {}).get("schema_types") or []))
    price_gap = bool(_PRICE.search(competitor.get("text", "")[:30000])) and not (
        customer and _PRICE.search(customer.get("text", "")[:30000]))
    return {
        "coverage": {"competitor_words": competitor.get("words"), "customer_words": (customer or {}).get("words"),
                     "competitor_headings": len(competitor.get("headings") or []),
                     "missing_topics": missing_topics[:20]},
        "factual_evidence": {"competitor_fact_sentences": len(comp_facts), "customer_fact_sentences": len(cust_facts),
                             "competitor_examples": comp_facts[:6]},
        "entities": {"missing": missing_entities, "from_ai_answer": [e for e in answer_entities if e in missing_entities][:10]},
        "supporting_information": {"gaps": support_gaps, "schema_types_missing": schema_gap[:10],
                                   "pricing_detail_missing": price_gap},
    }


def recommend(opp: Dict[str, Any], competitor: Dict[str, Any], customer: Optional[Dict[str, Any]],
              comparison: Dict[str, Any]) -> List[Dict[str, Any]]:
    ev_base = {"competitor_url": competitor["url"], "customer_url": (customer or {}).get("url"),
               "observation_ids": opp["observation_ids"][:10]}
    recs: List[Dict[str, Any]] = []
    if customer is None:
        recs.append({"action": "create_page", "priority": "high",
                     "text": f"No page on your site answers “{opp['prompt_text']}”. Create one that answers the question "
                             "directly in its first paragraph, using your own product facts.",
                     "evidence": {**ev_base, "detail": "No crawled page matched the prompt and the cited competitor page."}})
    topics = comparison["coverage"]["missing_topics"]
    if topics:
        recs.append({"action": "cover_topics", "priority": "high",
                     "text": "Cover the sub-topics the cited competitor page answers and your page does not: "
                             + "; ".join(topics[:8]) + ".",
                     "evidence": {**ev_base, "competitor_headings": topics[:8]}})
    fe = comparison["factual_evidence"]
    if fe["competitor_fact_sentences"] > max(2, fe["customer_fact_sentences"] * 2):
        recs.append({"action": "add_verifiable_facts", "priority": "medium",
                     "text": f"The competitor page states {fe['competitor_fact_sentences']} specific, numeric facts; yours "
                             f"states {fe['customer_fact_sentences']}. Add your own verifiable figures (results, limits, "
                             "dates, counts) with their sources. Do not reuse the competitor's numbers.",
                     "evidence": {**ev_base, "competitor_examples": fe["competitor_examples"][:3]}})
    ents = comparison["entities"]
    if ents["missing"]:
        named = ents["from_ai_answer"] or ents["missing"]
        recs.append({"action": "add_entities", "priority": "medium",
                     "text": "Mention, where accurate for your offering, the entities the AI answer and the competitor "
                             "page use: " + ", ".join(named[:10]) + ".",
                     "evidence": {**ev_base, "answer_segments": opp.get("answer_segments", [])[:2]}})
    sup = comparison["supporting_information"]
    for gap in sup["gaps"]:
        recs.append({"action": f"add_{gap['signal']}", "priority": "low", "text": f"Add {gap['label']}; the cited page has it.",
                     "evidence": {**ev_base, "signal": gap["signal"]}})
    if sup["schema_types_missing"]:
        recs.append({"action": "add_structured_data", "priority": "low",
                     "text": "Add structured data that matches your content: " + ", ".join(sup["schema_types_missing"][:5])
                             + " (the competitor page declares these).",
                     "evidence": {**ev_base, "schema_types": sup["schema_types_missing"][:5]}})
    if sup["pricing_detail_missing"]:
        recs.append({"action": "add_pricing_detail", "priority": "low",
                     "text": "The cited page shows concrete pricing; if you publish prices, show them on this page.",
                     "evidence": ev_base})
    return recs


async def analyze(org_id: str, project: Dict[str, Any], opp: Dict[str, Any], *, fetch_fn: FetchFn,
                  customer_pages: List[Dict[str, Any]]) -> Dict[str, Any]:
    try:
        status, final_url, html = await fetch_fn(opp.get("fetch_url") or opp["competitor_url"])
    except Exception as exc:  # noqa: BLE001 - recorded on the opportunity
        _update(opp["opportunity_id"], analysis_status="failed", analysis_error=f"{type(exc).__name__}: {exc}"[:300],
                analyzed_at=store.now_iso())
        return get(org_id, project["project_id"], opp["opportunity_id"])
    if not html:
        _update(opp["opportunity_id"], analysis_status="failed", analysis_error=f"Competitor page returned HTTP {status} "
                "without readable HTML.", analyzed_at=store.now_iso())
        return get(org_id, project["project_id"], opp["opportunity_id"])
    competitor = read_page(html, final_url or opp["competitor_url"])
    customer, score, ranked = match_customer_page(opp["prompt_text"], competitor, customer_pages)
    comparison = compare(opp["prompt_text"], competitor, customer, opp.get("answer_segments") or [])
    recs = recommend(opp, competitor, customer, comparison)
    analysis = {
        "competitor_page": {k: competitor.get(k) for k in ("url", "title", "h1", "words", "schema_types", "tables",
                                                            "has_author", "has_date", "outbound_links", "faq")},
        "customer_page": {k: customer.get(k) for k in ("url", "title", "h1", "words", "schema_types", "faq")} if customer else None,
        "match": {"score": score, "threshold": MATCH_THRESHOLD, "candidates": ranked,
                  "basis": f"{len(customer_pages)} page(s) from the latest audit crawl"},
        "comparison": comparison, "recommendations": recs,
    }
    _update(opp["opportunity_id"], analysis_json=json.dumps(analysis, default=str), analysis_status="analyzed",
            analysis_error=None, customer_url=customer["url"] if customer else None, match_score=score,
            analyzed_at=store.now_iso(), status="open" if opp["status"] == "new" else opp["status"])
    return get(org_id, project["project_id"], opp["opportunity_id"])


def latest_analysis_id(org_id: str, project: Dict[str, Any]) -> Optional[str]:
    from app.workspace.pr_prospects import _latest_analysis

    return _latest_analysis(org_id, project)


def customer_pages_for(org_id: str, project: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], Optional[str]]:
    aid = latest_analysis_id(org_id, project)
    if not aid:
        return [], None
    try:
        from app.orchestration.orchestrator import orchestrator

        pages = orchestrator.repository.load_crawl_pages(aid)
    except Exception:  # noqa: BLE001
        logger.warning("Crawl pages unavailable for %s", aid, exc_info=True)
        return [], aid
    return [page_from_evidence(p) for p in pages if getattr(p, "url", None)], aid


async def refresh(org_id: str, project: Dict[str, Any], rows: List[Dict[str, Any]], classes: Dict[str, Dict[str, Any]],
                  prompt_text: Dict[str, str], *, fetch_fn: Optional[FetchFn] = None,
                  customer_pages: Optional[List[Dict[str, Any]]] = None, limit: int = ANALYZE_LIMIT) -> Dict[str, Any]:
    pid = project["project_id"]
    cands = candidates(rows, classes, prompt_text)
    upsert_candidates(org_id, pid, cands)
    fetch_by_url = {c["competitor_url"]: c["fetch_url"] for c in cands}
    pending = [o for o in list_opportunities(org_id, pid) if o["status"] in ("new", "open")
               and o["analysis_status"] in ("pending", "failed")][:limit]
    if customer_pages is None:
        customer_pages, _ = customer_pages_for(org_id, project)
    close = None
    if fetch_fn is None and pending:
        from app.source_intel.service import default_fetch

        fetch_fn, close = default_fetch()
    analyzed = 0
    try:
        for o in pending:
            o["fetch_url"] = fetch_by_url.get(o["competitor_url"], o["competitor_url"])
            await analyze(org_id, project, o, fetch_fn=fetch_fn, customer_pages=customer_pages)
            analyzed += 1
    finally:
        if close:
            await close()
    return {"candidates": len(cands), "analyzed": analyzed, "customer_pages": len(customer_pages)}


def send_to_studio(org_id: str, project: Dict[str, Any], opportunity_id: str, *, actor: str) -> Dict[str, Any]:
    from app.content_studio.pipeline import content_studio

    opp = get(org_id, project["project_id"], opportunity_id)
    if opp is None:
        raise LookupError("Opportunity not found.")
    if opp["analysis_status"] != "analyzed":
        raise ValueError("Analyse the opportunity before sending it to the Content Studio.")
    if opp.get("content_item_id"):
        raise ValueError("This opportunity was already sent to the Content Studio.")
    aid = latest_analysis_id(org_id, project)
    if not aid:
        raise ValueError("The Content Studio works from an audit: run an audit of this project's site first.")
    a = opp["analysis"] or {}
    brief = {
        "source": "ai_visibility_citation_opportunity", "opportunity_id": opportunity_id,
        "prompt": opp["prompt_text"], "engine": opp["engine_key"], "competitor_url": opp["competitor_url"],
        "observation_ids": opp["observation_ids"][:10], "customer_url": opp.get("customer_url"),
        "recommendations": a.get("recommendations") or [], "comparison": a.get("comparison") or {},
        "rules": "Use only the customer's own verifiable facts. Competitor content is evidence of what is missing, "
                 "not material to copy.",
    }
    from app.brand_vault import knowledge as brand_knowledge

    brief.update(brand_knowledge.studio_snapshot(org_id, project["project_id"], opp["prompt_text"], actor))
    item = content_studio.create_item(
        analysis_id=aid, org_id=org_id, title=f"Earn the AI citation: {opp['prompt_text']}"[:200],
        target_query=opp["prompt_text"][:200], target_url=opp.get("customer_url"),
        content_type="article" if opp.get("customer_url") is None else "page_refresh", pillar="GEO",
        brief=brief, created_by=actor)
    _update(opportunity_id, status="sent", content_item_id=item["item_id"], actor=actor)
    return {"opportunity": get(org_id, project["project_id"], opportunity_id), "content_item": item}


def set_status(org_id: str, project: Dict[str, Any], opportunity_id: str, status: str, *, actor: str,
               reason: str = "") -> Dict[str, Any]:
    if status not in ("open", "dismissed"):
        raise ValueError("Status must be open or dismissed.")
    if get(org_id, project["project_id"], opportunity_id) is None:
        raise LookupError("Opportunity not found.")
    _update(opportunity_id, status=status, dismissed_reason=reason or None if status == "dismissed" else None, actor=actor)
    return get(org_id, project["project_id"], opportunity_id)


def by_engine_summary(opps: List[Dict[str, Any]]) -> Dict[str, int]:
    out: Dict[str, int] = defaultdict(int)
    for o in opps:
        out[o["engine_key"]] += 1
    return dict(out)


# ------------------------------------------------------------------------------ value ranking
# Raw answer counts favour prompts that are simply asked more often by the tracker. The value score asks:
# how consistently does this competitor win the prompt, how commercially valuable is the prompt, how much
# real traffic does this engine send the customer, and can the customer realistically win it?

_INTENT_WEIGHT = {"transactional": 1.0, "commercial": 0.9, "commercial_investigation": 0.85,
                  "navigational": 0.5, "informational": 0.55}
_PRIORITY_WEIGHT = {"high": 1.0, "medium": 0.75, "low": 0.5}
_ASSISTANT_TO_ENGINES = {
    "ChatGPT": ("chatgpt", "chatgpt_search"), "Perplexity": ("perplexity",), "Gemini": ("gemini",),
    "Claude": ("claude",), "Copilot": ("copilot",), "Grok": ("grok",), "DeepSeek": ("deepseek",),
    "Meta AI": ("meta_ai",),
}


def engine_traffic_share(ai_referrals: Optional[Dict[str, Any]]) -> Dict[str, float]:
    """Share of the customer's measured AI referral sessions per engine key (GA4). Empty when not measured.

    Google AI Overviews / AI Mode visits arrive as google organic and cannot be separated in GA4; they are
    left out rather than guessed.
    """
    if not ai_referrals or ai_referrals.get("state") != "MEASURED":
        return {}
    total = float(ai_referrals.get("total_ai_sessions") or 0.0)
    if total <= 0:
        return {}
    share: Dict[str, float] = {}
    for a in ai_referrals.get("assistants") or []:
        for key in _ASSISTANT_TO_ENGINES.get(a.get("assistant"), ()):
            share[key] = share.get(key, 0.0) + float(a.get("sessions") or 0.0) / total
    return share


def score_opportunities(items: List[Dict[str, Any]], *, answers_by_prompt_engine: Dict[Tuple[str, str], int],
                        prompts: Dict[str, Dict[str, Any]], traffic_share: Dict[str, float]) -> List[Dict[str, Any]]:
    """Attach ``value_score`` (0–100) and its ``value_factors`` to each opportunity and sort by it."""
    for o in items:
        total = answers_by_prompt_engine.get((o["prompt_id"], o["engine_key"]), 0)
        consistency = min(1.0, (o.get("answers") or 0) / total) if total else None
        prompt = prompts.get(o["prompt_id"]) or {}
        intent = _INTENT_WEIGHT.get(str(prompt.get("intent") or prompt.get("category") or "").lower(), 0.7)
        priority = _PRIORITY_WEIGHT.get(str(prompt.get("priority") or "medium").lower(), 0.75)
        engine = traffic_share.get(o["engine_key"]) if traffic_share else None
        position = o.get("best_position")
        prominence = 1.0 / math.sqrt(position) if position else 0.6
        feasibility = 1.0 if o.get("customer_url") else 0.7  # improving an existing page is quicker than a new one
        factors = {
            "consistency": round(consistency, 3) if consistency is not None else None,
            "prompt_intent": intent,
            "prompt_priority": priority,
            "engine_traffic_share": round(engine, 3) if engine is not None else None,
            "citation_prominence": round(prominence, 3),
            "feasibility": feasibility,
        }
        engine_w = (0.4 + 0.6 * min(1.0, engine * 3)) if engine is not None else 0.7
        score = (
            0.30 * (consistency if consistency is not None else 0.5)
            + 0.20 * intent
            + 0.10 * priority
            + 0.20 * engine_w
            + 0.10 * prominence
            + 0.10 * feasibility
        )
        o["value_score"] = round(100 * score, 1)
        o["value_factors"] = factors
        why = []
        if consistency is not None:
            why.append(f"competitor cited in {o.get('answers')}/{total} answers")
        if engine is not None:
            why.append(f"{o['engine_key']} sends {round(100 * engine)}% of your measured AI visits")
        why.append(f"{str(prompt.get('intent') or 'unknown').replace('_', ' ')} intent")
        if o.get("customer_url"):
            why.append("you have a matching page to improve")
        o["value_reason"] = "; ".join(why)
    items.sort(key=lambda o: -o["value_score"])
    return items


def rank(org_id: str, project_id: str, items: List[Dict[str, Any]], *, days: int = 30,
         ai_referrals: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    """Value-rank opportunities from the stored answers and prompts."""
    from datetime import datetime, timedelta, timezone

    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    with store.connect() as conn:
        counts = {(r["prompt_id"], r["engine_key"]): int(r["n"]) for r in conn.execute(
            "SELECT prompt_id, engine_key, COUNT(*) AS n FROM ai_visibility_observations "
            "WHERE org_id = ? AND project_id = ? AND status = 'SUCCESS' AND observed_at >= ? GROUP BY prompt_id, engine_key",
            (org_id, project_id, since)).fetchall()}
    prompts = {p["prompt_id"]: p for p in store.list_prompts(org_id, project_id)}
    return score_opportunities(items, answers_by_prompt_engine=counts, prompts=prompts,
                               traffic_share=engine_traffic_share(ai_referrals))
