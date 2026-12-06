"""Keyword Gap: compare the organic keywords of the project domain and up to four competitors.

Rankings come from DataForSEO Labs ``ranked_keywords`` (an estimate of where each domain ranks,
not your Search Console data). Buckets follow the usual definitions:

* shared    – every compared domain ranks
* missing   – every competitor ranks, you do not
* weak      – you rank, but below every competitor that ranks
* strong    – you rank above every competitor that ranks
* untapped  – at least one competitor ranks, you do not (and not all of them)
* unique    – only you rank
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Optional

from app.research import client
from app.workspace.hostnames import normalize_hostname

MAX_COMPETITORS = 4
BUCKETS = ("shared", "missing", "weak", "strong", "untapped", "unique")


def ranked(org_id: str, domain: str, market: Dict[str, Any], limit: int, refresh: bool = False) -> Dict[str, Any]:
    res = client.call(org_id, "/v3/dataforseo_labs/google/ranked_keywords/live",
                      [{"target": domain, "location_code": market["location_code"], "language_code": market["language_code"],
                        "limit": limit, "order_by": ["keyword_data.keyword_info.search_volume,desc"],
                        "filters": [["ranked_serp_element.serp_item.rank_group", "<=", 100]]}], refresh=refresh)
    rows: Dict[str, Dict[str, Any]] = {}
    for item in client.first_items(res):
        kd = item.get("keyword_data") or {}
        kw = str(kd.get("keyword") or "").lower()
        serp = ((item.get("ranked_serp_element") or {}).get("serp_item") or {})
        pos = serp.get("rank_group")
        if not kw or not isinstance(pos, (int, float)):
            continue
        info = kd.get("keyword_info") or {}
        prev = rows.get(kw)
        if prev is None or pos < prev["position"]:
            rows[kw] = {"keyword": kw, "position": int(pos), "url": serp.get("url"),
                        "search_volume": info.get("search_volume"), "cpc_usd": info.get("cpc"),
                        "keyword_difficulty": (kd.get("keyword_properties") or {}).get("keyword_difficulty"),
                        "intent": (kd.get("search_intent_info") or {}).get("main_intent")}
    blocks = res.get("result") or []
    total = blocks[0].get("total_count") if blocks and isinstance(blocks[0], dict) else None
    return {"domain": domain, "meta": client.envelope_meta(res, "DataForSEO Labs ranked_keywords"), "rows": rows,
            "total_count": total}


def keyword_gap(org_id: str, domain: str, competitors: List[str], market: Dict[str, Any], *, limit: int = 1000,
                refresh: bool = False) -> Dict[str, Any]:
    you = normalize_hostname(domain)
    rivals = []
    for c in competitors:
        h = normalize_hostname(c)
        if h != you and h not in rivals:
            rivals.append(h)
    if not rivals:
        raise ValueError("Add at least one competitor domain.")
    if len(rivals) > MAX_COMPETITORS:
        raise ValueError(f"Compare at most {MAX_COMPETITORS} competitors at once.")
    limit = max(100, min(int(limit), 5000))
    all_domains = [you, *rivals]
    with ThreadPoolExecutor(max_workers=min(5, len(all_domains))) as pool:
        fetched = list(pool.map(lambda d: ranked(org_id, d, market, limit, refresh), all_domains))
    data = dict(zip(all_domains, fetched))
    failed = {d: v["meta"] for d, v in data.items() if v["meta"]["status"] != "ESTIMATED"}
    if you in failed:
        return {"status": failed[you]["status"], "reason": failed[you]["reason"], "action": failed[you].get("action"),
                "domains": [you, *rivals], "buckets": {b: [] for b in BUCKETS}, "counts": {}, "market": market}
    rivals_ok = [r for r in rivals if r not in failed]
    keywords = set(data[you]["rows"])
    for r in rivals_ok:
        keywords |= set(data[r]["rows"])

    buckets: Dict[str, List[Dict[str, Any]]] = {b: [] for b in BUCKETS}
    for kw in keywords:
        mine = data[you]["rows"].get(kw)
        theirs = {r: data[r]["rows"].get(kw) for r in rivals_ok}
        ranking = {r: v for r, v in theirs.items() if v}
        base = mine or next(iter(ranking.values()))
        row = {"keyword": kw, "search_volume": base.get("search_volume"), "keyword_difficulty": base.get("keyword_difficulty"),
               "cpc_usd": base.get("cpc_usd"), "intent": base.get("intent"),
               "positions": {you: mine["position"] if mine else None, **{r: (v["position"] if v else None) for r, v in theirs.items()}},
               "urls": {you: mine["url"] if mine else None, **{r: (v["url"] if v else None) for r, v in theirs.items()}}}
        if mine and len(ranking) == len(rivals_ok):
            buckets["shared"].append(row)
        if not mine and ranking and len(ranking) == len(rivals_ok):
            buckets["missing"].append(row)
        elif not mine and ranking:
            buckets["untapped"].append(row)
        if mine and not ranking:
            buckets["unique"].append(row)
        if mine and ranking:
            best_rival = min(v["position"] for v in ranking.values())
            worst_rival = max(v["position"] for v in ranking.values())
            if mine["position"] > worst_rival:
                buckets["weak"].append(row)
            elif mine["position"] < best_rival:
                buckets["strong"].append(row)
    for b in buckets.values():
        b.sort(key=lambda r: -(r["search_volume"] or 0))
    truncated = {d: v["total_count"] for d, v in data.items() if v["total_count"] and v["total_count"] > limit}
    return {
        "status": "ESTIMATED", "reason": None, "market": market, "domains": [you, *rivals],
        "evidence_class": "ESTIMATED_THIRD_PARTY", "method": "DataForSEO Labs ranked_keywords, top 100 positions",
        "counts": {b: len(v) for b, v in buckets.items()},
        "buckets": {b: v[:500] for b, v in buckets.items()},
        "domain_totals": {d: v["total_count"] for d, v in data.items()},
        "skipped_competitors": {d: m["reason"] for d, m in failed.items()},
        "notes": ([f"Compared the top {limit} keywords by volume per domain; "
                   + ", ".join(f"{d} ranks for {n:,}" for d, n in truncated.items()) + "."] if truncated else []),
    }
