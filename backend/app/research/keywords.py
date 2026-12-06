"""Keyword Overview and Keyword Magic over DataForSEO Labs (estimates, labelled as such)."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from app.research import client

INTENTS = ("informational", "navigational", "commercial", "transactional")
MATCH_TYPES = {
    "broad": "/v3/dataforseo_labs/google/keyword_ideas/live",
    "phrase": "/v3/dataforseo_labs/google/keyword_suggestions/live",
    "related": "/v3/dataforseo_labs/google/related_keywords/live",
}
QUESTION_RE = re.compile(r"^(who|what|when|where|why|how|which|can|does|do|is|are|should|will)\b", re.I)
MAX_PAGE = 500


def clean_keyword(raw: str) -> str:
    kw = re.sub(r"\s+", " ", str(raw or "")).strip().lower()
    if not (1 <= len(kw) <= 80) or len(kw.split()) > 10:
        raise ValueError("Keywords must be 1–80 characters and at most 10 words.")
    if re.search(r"[<>{}\[\]\\|^`]", kw):
        raise ValueError("Keywords may not contain special characters.")
    return kw


def _num(v: Any) -> Optional[float]:
    return float(v) if isinstance(v, (int, float)) else None


def normalize(item: Dict[str, Any]) -> Dict[str, Any]:
    """One keyword row from overview/ideas/suggestions (flat) or related (nested keyword_data)."""
    data = item.get("keyword_data") if isinstance(item.get("keyword_data"), dict) else item
    info = data.get("keyword_info") or {}
    props = data.get("keyword_properties") or {}
    intent = data.get("search_intent_info") or {}
    serp = data.get("serp_info") or {}
    backlinks = data.get("avg_backlinks_info") or {}
    kw = str(data.get("keyword") or "")
    vol = _num(info.get("search_volume"))
    return {
        "keyword": kw,
        "search_volume": int(vol) if vol is not None else None,
        "cpc_usd": _num(info.get("cpc")),
        "competition": _num(info.get("competition")),
        "competition_level": info.get("competition_level"),
        "keyword_difficulty": int(props["keyword_difficulty"]) if isinstance(props.get("keyword_difficulty"), (int, float)) else None,
        "intent": intent.get("main_intent"),
        "secondary_intents": intent.get("foreign_intent") or [],
        "trend": [{"year": m.get("year"), "month": m.get("month"), "search_volume": m.get("search_volume")}
                  for m in (info.get("monthly_searches") or []) if isinstance(m, dict)][:24],
        "serp_features": [str(t) for t in (serp.get("serp_item_types") or [])],
        "results_count": serp.get("se_results_count"),
        "word_count": len(kw.split()),
        "is_question": bool(QUESTION_RE.match(kw)),
        "referring_domains_top10": _num(backlinks.get("referring_domains")),
        "depth": item.get("depth"),
    }


def overview(org_id: str, keyword: str, market: Dict[str, Any], *, refresh: bool = False) -> Dict[str, Any]:
    kw = clean_keyword(keyword)
    res = client.call(org_id, "/v3/dataforseo_labs/google/keyword_overview/live",
                      [{"keywords": [kw], "location_code": market["location_code"],
                        "language_code": market["language_code"], "include_serp_info": True}], refresh=refresh)
    meta = client.envelope_meta(res, "DataForSEO Labs keyword_overview (Google Ads + clickstream model)")
    items = client.first_items(res)
    row = normalize(items[0]) if items else None
    if res["status"] == "ESTIMATED" and row is None:
        meta = {**meta, "status": "UNAVAILABLE", "evidence_class": "NONE",
                "reason": "The provider has no data for this keyword in this market."}
    variations = questions = []
    if row is not None:
        ideas = magic(org_id, kw, market, match="phrase", limit=20, refresh=refresh)
        variations = [r for r in ideas["rows"] if not r["is_question"]][:10]
        questions = [r for r in ideas["rows"] if r["is_question"]][:10]
    return {"keyword": kw, "market": market, **meta, "metrics": row, "variations": variations, "questions": questions,
            "note": "Search volume, CPC and difficulty are third-party estimates, not your site's data."}


def _filters(f: Dict[str, Any]) -> List[Any]:
    out: List[Any] = []

    def add(cond):
        if out:
            out.append("and")
        out.append(cond)

    if f.get("min_volume") is not None:
        add(["keyword_info.search_volume", ">=", int(f["min_volume"])])
    if f.get("max_volume") is not None:
        add(["keyword_info.search_volume", "<=", int(f["max_volume"])])
    if f.get("min_kd") is not None:
        add(["keyword_properties.keyword_difficulty", ">=", int(f["min_kd"])])
    if f.get("max_kd") is not None:
        add(["keyword_properties.keyword_difficulty", "<=", int(f["max_kd"])])
    if f.get("intent"):
        if f["intent"] not in INTENTS:
            raise ValueError(f"intent must be one of {INTENTS}.")
        add(["search_intent_info.main_intent", "=", f["intent"]])
    for word in (f.get("include") or [])[:5]:
        add(["keyword", "like", f"%{clean_keyword(word)}%"])
    for word in (f.get("exclude") or [])[:5]:
        add(["keyword", "not_like", f"%{clean_keyword(word)}%"])
    return out[:15]  # provider limit on filter conditions


def _prefix(path: str, filters: List[Any]) -> List[Any]:
    """Related keywords nest fields under keyword_data."""
    if "related_keywords" not in path:
        return filters
    return [["keyword_data." + f[0], f[1], f[2]] if isinstance(f, list) else f for f in filters]


def magic(org_id: str, seed: str, market: Dict[str, Any], *, match: str = "broad", filters: Optional[Dict[str, Any]] = None,
          sort: str = "volume", limit: int = 100, offset: int = 0, questions_only: bool = False,
          refresh: bool = False) -> Dict[str, Any]:
    kw = clean_keyword(seed)
    if match not in MATCH_TYPES:
        raise ValueError(f"match must be one of {tuple(MATCH_TYPES)}.")
    limit = max(1, min(int(limit), MAX_PAGE))
    offset = max(0, min(int(offset), 10_000))
    path = MATCH_TYPES[match]
    f = dict(filters or {})
    cond = _filters(f)
    order = {"volume": "keyword_info.search_volume,desc", "kd": "keyword_properties.keyword_difficulty,asc",
             "cpc": "keyword_info.cpc,desc"}.get(sort)
    if order is None:
        raise ValueError("sort must be volume, kd or cpc.")
    body: Dict[str, Any] = {"location_code": market["location_code"], "language_code": market["language_code"],
                            "limit": limit, "offset": offset}
    if match == "broad":
        body["keywords"] = [kw]
    else:
        body["keyword"] = kw
    if match == "related":
        body["depth"] = 2
    if cond:
        body["filters"] = _prefix(path, cond)
    body["order_by"] = [("keyword_data." if match == "related" else "") + order]
    res = client.call(org_id, path, [body], refresh=refresh)
    rows = [normalize(i) for i in client.first_items(res)]
    if questions_only:
        rows = [r for r in rows if r["is_question"]]
    blocks = res.get("result") or []
    total = blocks[0].get("total_count") if blocks and isinstance(blocks[0], dict) else None
    groups: Dict[str, int] = {}
    seed_words = set(kw.split())
    for r in rows:
        for w in r["keyword"].split():
            if w not in seed_words and len(w) > 2:
                groups[w] = groups.get(w, 0) + 1
    return {"seed": kw, "match": match, "market": market,
            **client.envelope_meta(res, f"DataForSEO Labs {path.rsplit('/', 2)[-2]}"),
            "rows": rows, "total_count": total, "offset": offset, "limit": limit,
            "groups": sorted(({"word": w, "count": c} for w, c in groups.items() if c > 1), key=lambda g: -g["count"])[:30],
            "questions_filter": "local" if questions_only else None}
