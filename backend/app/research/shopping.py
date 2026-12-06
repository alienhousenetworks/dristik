"""Shopping Visibility Intelligence (Google Shopping + AI Product Recommendations).

Separates structured Google Shopping merchant listings (DataForSEO Merchant API,
``ESTIMATED_THIRD_PARTY``) from AI answer product recommendations (observed in
stored AI answers) so the two evidence classes are never conflated.
"""
from __future__ import annotations

import re
from collections import Counter
from typing import Any, Dict, List, Optional

from app.research import client
from app.workspace.hostnames import normalize_hostname


def google_shopping_leaderboard(
    org_id: str,
    query: str,
    market: Dict[str, Any],
    *,
    brand_terms: Optional[List[str]] = None,
    own_domain: str = "",
    limit: int = 40,
    refresh: bool = False,
) -> Dict[str, Any]:
    """Query Google Shopping listings via DataForSEO Merchant API and compute merchant/brand share."""
    q = (query or "").strip()
    if not q:
        raise ValueError("Shopping query is required.")

    res = client.call(
        org_id,
        "/v3/merchant/google/products/live/advanced",
        [{
            "keyword": q,
            "location_code": market["location_code"],
            "language_code": market["language_code"],
            "depth": max(10, min(int(limit), 100)),
        }],
        refresh=refresh,
    )
    meta = client.envelope_meta(res, "DataForSEO Merchant Google Shopping")
    if meta["status"] != "ESTIMATED":
        return {
            "query": q,
            "market": market,
            "surface": "google_shopping",
            "meta": meta,
            "products": [],
            "merchant_leaderboard": [],
            "brand_share_pct": None,
        }

    own = normalize_hostname(own_domain) if own_domain else ""
    terms = [t.lower() for t in (brand_terms or []) if t]
    products: List[Dict[str, Any]] = []
    merchants: Counter[str] = Counter()
    own_hits = 0

    for item in client.first_items(res):
        if item.get("type") not in ("google_shopping_serp", "google_shopping_paid", "shopping"):
            continue
        title = str(item.get("title") or "").strip()
        seller = str(item.get("seller") or item.get("domain") or "Unknown").strip()
        domain = str(item.get("domain") or "").lower().removeprefix("www.")
        price = item.get("price")
        currency = item.get("currency")
        rating = (item.get("product_rating") or {}).get("value") if isinstance(item.get("product_rating"), dict) else None
        reviews = (item.get("product_rating") or {}).get("votes_count") if isinstance(item.get("product_rating"), dict) else None
        is_own = bool((own and domain == own) or any(t in title.lower() or t in seller.lower() for t in terms))
        if is_own:
            own_hits += 1
        merchants[seller] += 1
        products.append({
            "position": item.get("rank_group") or len(products) + 1,
            "title": title,
            "merchant": seller,
            "domain": domain,
            "url": item.get("url"),
            "price": price,
            "currency": currency,
            "rating": rating,
            "reviews_count": reviews,
            "is_own_brand": is_own,
        })

    total = len(products)
    leaderboard = [
        {"merchant": m, "listings": c, "share_pct": round((c / total) * 100, 1) if total else 0.0}
        for m, c in merchants.most_common(15)
    ]
    return {
        "query": q,
        "market": market,
        "surface": "google_shopping",
        "meta": meta,
        "total_products": total,
        "own_brand_listings": own_hits,
        "brand_share_pct": round((own_hits / total) * 100, 1) if total else 0.0,
        "products": products[:limit],
        "merchant_leaderboard": leaderboard,
    }


def ai_shopping_mentions(
    brand_terms: List[str],
    competitors: List[str],
    answers: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Extract product/brand shortlist appearances from stored AI answers (separate from structured listings)."""
    if not answers:
        return {
            "status": "NOT_MEASURED",
            "surface": "ai_shopping_recommendations",
            "reason": "No AI answers observed yet. Run Prompt Lab shopping queries or a GEO audit first.",
            "answers_analyzed": 0,
            "brand_shortlist_rate_pct": None,
            "competitor_leaderboard": [],
            "price_mentions": [],
        }

    clean_brand = [t.lower() for t in brand_terms if t]
    comp_counts: Counter[str] = Counter()
    brand_hits = 0
    price_mentions: List[Dict[str, Any]] = []

    for ans in answers:
        text = str(ans.get("raw_content") or ans.get("response") or "")
        low = text.lower()
        if any(b in low for b in clean_brand):
            brand_hits += 1
        for c in competitors:
            if c and c.lower() in low:
                comp_counts[c] += 1
        for m in re.finditer(r"(\$|₹|€|£)\s?\d[\d,]*(?:\.\d{1,2})?", text):
            if len(price_mentions) < 25:
                start = max(0, m.start() - 40)
                end = min(len(text), m.end() + 40)
                price_mentions.append({
                    "price_text": m.group(0),
                    "context": text[start:end].strip(),
                    "engine": ans.get("engine_name") or ans.get("engine_id"),
                    "prompt": ans.get("prompt_text") or ans.get("query"),
                })

    total = len(answers)
    return {
        "status": "MEASURED",
        "surface": "ai_shopping_recommendations",
        "reason": None,
        "answers_analyzed": total,
        "brand_shortlist_count": brand_hits,
        "brand_shortlist_rate_pct": round((brand_hits / total) * 100, 1),
        "competitor_leaderboard": [
            {"brand": c, "mentions": cnt, "share_pct": round((cnt / total) * 100, 1)}
            for c, cnt in comp_counts.most_common(10)
        ],
        "price_mentions": price_mentions,
    }
