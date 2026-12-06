"""Topic Finder: subtopics, questions and SERP headlines around a seed topic.

Sources (each labelled in the response):
* keyword ideas and suggestions — DataForSEO Labs (``ESTIMATED_THIRD_PARTY``), reused from the
  per-organization research cache when present;
* top-10 headlines, People Also Ask and related searches — one live Google SERP fetch
  (``OBSERVED``).

Subtopics are lexical clusters (see ``strategy.cluster``). When the project has a completed audit,
each subtopic is matched against crawled pages to show whether the site already covers it.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from app.research import client, keywords, strategy

QUESTION_WORDS = ("how", "what", "why", "which", "when", "where", "who", "can", "does", "is", "are", "should")


def _question_word(q: str) -> str:
    first = q.split(" ", 1)[0].lower()
    return first if first in QUESTION_WORDS else "other"


def _serp(org_id: str, seed: str, market: Dict[str, Any], refresh: bool) -> Dict[str, Any]:
    res = client.call(org_id, "/v3/serp/google/organic/live/advanced",
                      [{"keyword": seed, "location_code": market["location_code"], "language_code": market["language_code"],
                        "depth": 10}], refresh=refresh)
    out: Dict[str, Any] = {"status": "OBSERVED" if res["status"] == "ESTIMATED" else res["status"],
                           "reason": res.get("reason"), "headlines": [], "people_also_ask": [], "related_searches": [],
                           "fetched_at": res.get("fetched_at")}
    blocks = res.get("result") or []
    items = [i for i in ((blocks[0] or {}).get("items") or []) if isinstance(i, dict)] if blocks else []
    for i in items:
        kind = i.get("type")
        if kind == "organic" and len(out["headlines"]) < 10:
            out["headlines"].append({"position": i.get("rank_group"), "title": i.get("title"), "url": i.get("url"),
                                     "domain": i.get("domain")})
        elif kind == "people_also_ask":
            for q in i.get("items") or []:
                title = (q or {}).get("title")
                if title and title not in out["people_also_ask"]:
                    out["people_also_ask"].append(title)
        elif kind == "related_searches":
            for q in i.get("items") or []:
                text = q if isinstance(q, str) else (q or {}).get("title")
                if text and text not in out["related_searches"]:
                    out["related_searches"].append(text)
    return out


def find(org_id: str, project: Dict[str, Any], seed: str, market: Dict[str, Any], *, pages: Optional[list] = None,
         refresh: bool = False) -> Dict[str, Any]:
    kw = keywords.clean_keyword(seed)
    ideas = keywords.magic(org_id, kw, market, match="broad", limit=300, refresh=refresh)
    if ideas["status"] != "ESTIMATED":
        return {"seed": kw, "status": ideas["status"], "reason": ideas["reason"], "action": ideas.get("action"),
                "subtopics": [], "questions": {}, "serp": None, "market": market}
    suggestions = keywords.magic(org_id, kw, market, match="phrase", limit=200, refresh=refresh)
    rows: Dict[str, Dict[str, Any]] = {r["keyword"]: r for r in ideas["rows"]}
    if suggestions["status"] == "ESTIMATED":
        for r in suggestions["rows"]:
            rows.setdefault(r["keyword"], r)
    all_rows = list(rows.values())

    plan = strategy.build(all_rows, pages or [])
    subtopics = []
    for pillar in plan["pillars"]:
        for c in pillar["clusters"]:
            qs = [k["keyword"] for k in c["keywords"] if k.get("is_question") or re.match(r"^(how|what|why|which|when|where|who|can|does|is|are|should)\b", k["keyword"])]
            kd = c["avg_difficulty"]
            subtopics.append({
                "name": c["name"], "pillar": pillar["pillar"], "keyword_count": c["keyword_count"],
                "total_volume": c["total_volume"], "avg_difficulty": kd, "intent": c["intent"],
                "efficiency": round(c["total_volume"] / ((kd or 50) + 1), 1),
                "keywords": [k["keyword"] for k in c["keywords"][:15]], "questions": qs[:10],
                "covered_by": c["page"],
            })
    subtopics.sort(key=lambda s: -s["efficiency"])

    grouped: Dict[str, List[Dict[str, Any]]] = {}
    for r in all_rows:
        if r.get("is_question"):
            grouped.setdefault(_question_word(r["keyword"]), []).append(
                {"question": r["keyword"], "search_volume": r["search_volume"], "keyword_difficulty": r["keyword_difficulty"]})
    for qs in grouped.values():
        qs.sort(key=lambda q: -(q["search_volume"] or 0))

    serp = _serp(org_id, kw, market, refresh)
    return {
        "seed": kw, "market": market, "status": "ESTIMATED", "reason": None,
        "evidence_class": "ESTIMATED_THIRD_PARTY",
        "subtopics": subtopics[:60], "questions": {k: v[:25] for k, v in sorted(grouped.items())},
        "serp": serp,
        "counts": {"keywords": len(all_rows), "subtopics": len(subtopics),
                   "questions": sum(len(v) for v in grouped.values()),
                   "covered": sum(1 for s in subtopics if s["covered_by"]), "pages_considered": plan["pages_considered"]},
        "method": ("Keyword ideas and suggestions from DataForSEO Labs (estimates) clustered lexically into subtopics; "
                   "efficiency = total volume ÷ (average difficulty + 1). Headlines, People Also Ask and related "
                   "searches are observed from one live Google SERP. " + plan["method"]),
    }
