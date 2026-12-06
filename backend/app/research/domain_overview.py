"""Domain Overview, Organic Research, and Competitor Traffic Estimates.

Powered by DataForSEO Labs (``domain_rank_overview/live`` and ``ranked_keywords/live``)
through the shared metered ``client.call`` gateway. All figures are third-party estimates
and explicitly carry ``ESTIMATED_THIRD_PARTY`` provenance (never mixed with GA4/GSC).
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Optional

from app.research import client
from app.workspace.hostnames import normalize_hostname


def _extract_metrics_block(block: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not isinstance(block, dict):
        return {}
    return {
        "etv": block.get("etv"),
        "estimated_paid_traffic_cost": block.get("estimated_paid_traffic_cost"),
        "count": block.get("count"),
        "pos_1": block.get("pos_1"),
        "pos_2_3": block.get("pos_2_3"),
        "pos_4_10": block.get("pos_4_10"),
        "pos_11_20": block.get("pos_11_20"),
        "pos_21_30": block.get("pos_21_30"),
        "pos_31_40": block.get("pos_31_40"),
        "pos_41_50": block.get("pos_41_50"),
        "pos_51_60": block.get("pos_51_60"),
        "pos_61_70": block.get("pos_61_70"),
        "pos_71_80": block.get("pos_71_80"),
        "pos_81_90": block.get("pos_81_90"),
        "pos_91_100": block.get("pos_91_100"),
        "is_new": block.get("is_new"),
        "is_up": block.get("is_up"),
        "is_down": block.get("is_down"),
        "is_lost": block.get("is_lost"),
    }


def domain_overview(
    org_id: str,
    domain: str,
    market: Dict[str, Any],
    *,
    refresh: bool = False,
) -> Dict[str, Any]:
    """Return high-level organic & paid search visibility estimates for any domain."""
    target = normalize_hostname(domain)
    res = client.call(
        org_id,
        "/v3/dataforseo_labs/google/domain_rank_overview/live",
        [{
            "target": target,
            "location_code": market["location_code"],
            "language_code": market["language_code"],
            "limit": 1,
        }],
        refresh=refresh,
    )
    meta = client.envelope_meta(res, "DataForSEO Labs domain_rank_overview")
    if meta["status"] != "ESTIMATED":
        return {
            "domain": target,
            "market": market,
            "meta": meta,
            "organic": None,
            "paid": None,
            "position_distribution": {},
        }
    items = client.first_items(res)
    metrics = (items[0].get("metrics") or {}) if items and isinstance(items[0], dict) else {}
    organic = _extract_metrics_block(metrics.get("organic"))
    paid = _extract_metrics_block(metrics.get("paid"))
    pos_dist = {
        "top_1": organic.get("pos_1"),
        "top_2_3": organic.get("pos_2_3"),
        "top_4_10": organic.get("pos_4_10"),
        "top_11_20": organic.get("pos_11_20"),
        "top_21_50": sum(
            v for v in (organic.get("pos_21_30"), organic.get("pos_31_40"), organic.get("pos_41_50"))
            if isinstance(v, (int, float))
        ) if any(isinstance(organic.get(k), (int, float)) for k in ("pos_21_30", "pos_31_40", "pos_41_50")) else None,
        "top_51_100": sum(
            v for v in (
                organic.get("pos_51_60"), organic.get("pos_61_70"), organic.get("pos_71_80"),
                organic.get("pos_81_90"), organic.get("pos_91_100"),
            )
            if isinstance(v, (int, float))
        ) if any(
            isinstance(organic.get(k), (int, float))
            for k in ("pos_51_60", "pos_61_70", "pos_71_80", "pos_81_90", "pos_91_100")
        ) else None,
    }
    return {
        "domain": target,
        "market": market,
        "meta": meta,
        "organic": {
            "estimated_traffic": organic.get("etv"),
            "keywords_count": organic.get("count"),
            "estimated_traffic_value_usd": organic.get("estimated_paid_traffic_cost"),
            "new_keywords": organic.get("is_new"),
            "improved_keywords": organic.get("is_up"),
            "declined_keywords": organic.get("is_down"),
            "lost_keywords": organic.get("is_lost"),
        },
        "paid": {
            "estimated_traffic": paid.get("etv"),
            "keywords_count": paid.get("count"),
            "estimated_spend_usd": paid.get("estimated_paid_traffic_cost"),
        },
        "position_distribution": pos_dist,
    }


def organic_research(
    org_id: str,
    domain: str,
    market: Dict[str, Any],
    *,
    limit: int = 100,
    offset: int = 0,
    sort_by: str = "search_volume",
    search: Optional[str] = None,
    refresh: bool = False,
) -> Dict[str, Any]:
    """Return paginated organic ranking keywords and top landing pages for any domain."""
    target = normalize_hostname(domain)
    limit = max(10, min(int(limit), 500))
    offset = max(0, int(offset))
    order_map = {
        "search_volume": "keyword_data.keyword_info.search_volume,desc",
        "etv": "ranked_serp_element.serp_item.etv,desc",
        "position": "ranked_serp_element.serp_item.rank_group,asc",
        "cpc": "keyword_data.keyword_info.cpc,desc",
    }
    order = order_map.get(sort_by, order_map["search_volume"])
    filters: List[Any] = [["ranked_serp_element.serp_item.rank_group", "<=", 100]]
    if search and search.strip():
        filters = [filters[0], "and", ["keyword_data.keyword", "like", f"%{search.strip().lower()}%"]]

    res = client.call(
        org_id,
        "/v3/dataforseo_labs/google/ranked_keywords/live",
        [{
            "target": target,
            "location_code": market["location_code"],
            "language_code": market["language_code"],
            "limit": limit,
            "offset": offset,
            "order_by": [order],
            "filters": filters,
        }],
        refresh=refresh,
    )
    meta = client.envelope_meta(res, "DataForSEO Labs ranked_keywords")
    if meta["status"] != "ESTIMATED":
        return {
            "domain": target,
            "market": market,
            "meta": meta,
            "total_count": 0,
            "limit": limit,
            "offset": offset,
            "keywords": [],
            "top_pages": [],
        }

    blocks = res.get("result") or []
    total_count = blocks[0].get("total_count") if blocks and isinstance(blocks[0], dict) else 0
    keywords: List[Dict[str, Any]] = []
    pages: Dict[str, Dict[str, Any]] = {}

    for item in client.first_items(res):
        kd = item.get("keyword_data") or {}
        kw = str(kd.get("keyword") or "").strip()
        serp = (item.get("ranked_serp_element") or {}).get("serp_item") or {}
        pos = serp.get("rank_group")
        if not kw or not isinstance(pos, (int, float)):
            continue
        info = kd.get("keyword_info") or {}
        rank_changes = serp.get("rank_changes") or {}
        prev_pos = rank_changes.get("previous_rank_absolute")
        pos_change = (int(prev_pos) - int(pos)) if isinstance(prev_pos, (int, float)) else None
        url = str(serp.get("url") or "")
        etv = serp.get("etv")
        serp_features = (item.get("ranked_serp_element") or {}).get("serp_item_types") or []

        keywords.append({
            "keyword": kw,
            "position": int(pos),
            "previous_position": int(prev_pos) if isinstance(prev_pos, (int, float)) else None,
            "position_change": pos_change,
            "url": url,
            "search_volume": info.get("search_volume"),
            "etv": etv,
            "cpc_usd": info.get("cpc"),
            "keyword_difficulty": (kd.get("keyword_properties") or {}).get("keyword_difficulty"),
            "intent": (kd.get("search_intent_info") or {}).get("main_intent"),
            "serp_features": serp_features,
        })

        if url:
            agg = pages.setdefault(url, {
                "url": url,
                "keywords_count": 0,
                "estimated_traffic": 0.0,
                "top_keyword": kw,
                "best_position": int(pos),
            })
            agg["keywords_count"] += 1
            if isinstance(etv, (int, float)):
                agg["estimated_traffic"] = round(agg["estimated_traffic"] + float(etv), 2)
            if int(pos) < agg["best_position"]:
                agg["best_position"] = int(pos)
                agg["top_keyword"] = kw

    top_pages = sorted(pages.values(), key=lambda p: (-p["estimated_traffic"], -p["keywords_count"]))[:50]
    return {
        "domain": target,
        "market": market,
        "meta": meta,
        "total_count": total_count or len(keywords),
        "limit": limit,
        "offset": offset,
        "keywords": keywords,
        "top_pages": top_pages,
    }


def competitor_traffic_estimates(
    org_id: str,
    domains: List[str],
    market: Dict[str, Any],
    *,
    refresh: bool = False,
) -> Dict[str, Any]:
    """Compare third-party estimated search traffic across project + competitor domains in parallel."""
    clean: List[str] = []
    for d in domains:
        h = normalize_hostname(d)
        if h and h not in clean:
            clean.append(h)
    clean = clean[:6]
    if not clean:
        return {"market": market, "evidence_class": "ESTIMATED_THIRD_PARTY", "domains": []}

    with ThreadPoolExecutor(max_workers=min(5, len(clean))) as pool:
        results = list(pool.map(lambda d: domain_overview(org_id, d, market, refresh=refresh), clean))

    return {
        "market": market,
        "evidence_class": "ESTIMATED_THIRD_PARTY",
        "method": "DataForSEO Labs domain_rank_overview (estimated monthly search traffic, not GA4 sessions)",
        "domains": results,
    }
