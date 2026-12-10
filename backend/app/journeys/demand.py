"""Demand for questions, from every source Dristik has, each kept with its own class.

Demand classes (one per question, from its strongest signal):

* ``MEASURED``: Google Search Console impressions for the exact query on the customer's own site
  (last 28 days). Measured, but only the searches where the site appeared.
* ``ESTIMATED``: DataForSEO monthly search volume (a third-party model of Google demand), from the
  research warehouse or a fresh lookup.
* ``CUSTOMER_SUPPLIED``: the customer chose to track the question (a prompt or a conversation
  turn) without any volume data.
* ``NOT_MEASURED``: no demand data. AI-generated questions land here: an inferred question is never
  given a volume, and no figure here is AI conversation volume (no provider publishes that).

Being seen in Google features (People also ask, related searches, Autocomplete) is recorded as an
``OBSERVED`` presence signal, without a number.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Sequence

from app.journeys import intent as intent_mod

logger = logging.getLogger(__name__)

CLASSES = {
    "MEASURED": "Search Console impressions on your site (last 28 days): measured, but only where your site appeared.",
    "ESTIMATED": "DataForSEO monthly Google search volume: a third-party estimate.",
    "CUSTOMER_SUPPLIED": "You track this question; no volume data is available for it.",
    "NOT_MEASURED": "No demand data. AI-generated questions are never given a volume.",
}
ORDER = ("MEASURED", "ESTIMATED", "CUSTOMER_SUPPLIED", "NOT_MEASURED")
BATCH = 700


def _gsc(org_id: str, project: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    try:
        from app.workspace import search_performance

        data = search_performance.build(org_id, project, period_days=28)
    except Exception as exc:  # noqa: BLE001
        logger.info("Search Console unavailable for demand: %s", type(exc).__name__)
        return {}
    src = (data.get("sources") or {}).get("google_search_console") or {}
    if str(src.get("status") or "").upper() not in ("MEASURED", "STALE"):
        return {}
    return {intent_mod.key(r.get("query") or ""): r for r in (data.get("queries") or {}).get("rows") or [] if r.get("query")}


def _warehouse(org_id: str, queries: Sequence[str], market: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    from app.research import warehouse

    out: Dict[str, Dict[str, Any]] = {}
    try:
        for i in range(0, len(queries), 500):
            res = warehouse.keyword_lookup(org_id, queries[i:i + 500], market["location_code"], market["language_code"])
            for r in res.get("rows") or []:
                out[intent_mod.key(r["keyword"])] = r
    except Exception as exc:  # noqa: BLE001
        logger.info("Warehouse lookup failed: %s", type(exc).__name__)
    return out


def fetch_volumes(org_id: str, project: Dict[str, Any], queries: Sequence[str], market: Dict[str, Any],
                  refresh: bool = False) -> Dict[str, Any]:
    """Paid DataForSEO lookup for questions without a stored estimate (also stored in the warehouse)."""
    from app.research import client, keywords

    kws = list(dict.fromkeys(k for k in (keywords.clean_keyword(q) for q in queries) if k and len(k) <= 80))
    have = _warehouse(org_id, kws, market) if not refresh else {}
    missing = [k for k in kws if intent_mod.key(k) not in have]
    fetched, status, reason = 0, "ESTIMATED", None
    for i in range(0, len(missing), BATCH):
        res = client.call(org_id, "/v3/dataforseo_labs/google/keyword_overview/live",
                          [{"keywords": missing[i:i + BATCH], "location_code": market["location_code"],
                            "language_code": market["language_code"]}], refresh=refresh)
        if res["status"] != "ESTIMATED":
            status, reason = res["status"], res.get("reason")
            break
        fetched += len(client.first_items(res))
    return {"status": status, "reason": reason, "requested": len(missing), "found": fetched, "already_stored": len(kws) - len(missing)}


def assess(org_id: str, project: Dict[str, Any], questions: List[Dict[str, Any]], market: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Demand for each question: ``{"query_text", "origin", "source_classes"}`` in, signals + class out.

    ``origin``: tracked_prompt | conversation_turn | fanout. ``source_classes``: the fanout classes
    the question was seen with (PROVIDER_REPORTED / OBSERVED / MODEL_INFERRED), if any.
    """
    gsc = _gsc(org_id, project)
    wh = _warehouse(org_id, [q["query_text"] for q in questions], market)
    out = []
    for q in questions:
        k = intent_mod.key(q["query_text"])
        signals: List[Dict[str, Any]] = []
        g = gsc.get(k)
        if g:
            signals.append({"source": "google_search_console", "class": "MEASURED", "metric": "impressions_28d",
                            "value": g.get("impressions"), "clicks": g.get("clicks"), "position": g.get("position")})
        w = wh.get(k)
        if w and w.get("search_volume") is not None:
            signals.append({"source": "dataforseo_search_volume", "class": "ESTIMATED", "metric": "monthly_search_volume",
                            "value": w.get("search_volume"), "observed_at": w.get("last_observed") or w.get("fetched_at"),
                            "monthly_history": (w.get("monthly_history") or [])[-12:]})
        if "OBSERVED" in (q.get("source_classes") or []):
            signals.append({"source": "google_search_features", "class": "OBSERVED", "metric": "presence", "value": None})
        if q.get("origin") in ("tracked_prompt", "conversation_turn"):
            signals.append({"source": "customer", "class": "CUSTOMER_SUPPLIED", "metric": "tracked", "value": None})
        demand_class = next((c for c in ORDER if any(s["class"] == c for s in signals)), "NOT_MEASURED")
        top = next((s for s in signals if s["class"] == demand_class and s["value"] is not None), None)
        inferred_only = q.get("source_classes") == ["MODEL_INFERRED"]
        out.append({**q, "query_key": k, "signals": signals, "demand_class": demand_class,
                    "demand_value": top["value"] if top else None, "demand_metric": top["metric"] if top else None,
                    "note": ("AI-inferred question: no demand data unless Google data exists for the same words."
                             if inferred_only and demand_class == "NOT_MEASURED" else None)})
    return out


def market_for(project: Dict[str, Any], country: Optional[str] = None) -> Dict[str, Any]:
    from app.research import client

    return client.market_params(project, country, None)
