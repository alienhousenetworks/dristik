"""Unified Search Console + GA4 performance for one project.

Reads the snapshots the external-authority collector stored (it never calls Google itself) and
joins them into one view:

- headline totals for the window and the previous window of equal length;
- queries, countries, devices and search appearances (Search Console rows);
- pages: Search Console page rows joined to GA4 organic landing pages by URL path;
- opportunities derived from those rows by fixed, stated rules.

Everything a row-level table shows is a sample: Search Console returns the top rows up to the
collection cap, GA4 the top landing pages. Totals come from the un-dimensioned totals request,
so they are not sums of a capped sample. Each table says how many rows it holds and whether the
cap was reached. Nothing missing is filled with zero.
"""
from __future__ import annotations

import logging
import statistics
from typing import Any, Dict, Iterable, List, Optional, Tuple
from urllib.parse import urlsplit

from app.workspace.measurement import EvidenceClass, MeasurementStatus, MetricScope, absent, measured

logger = logging.getLogger(__name__)

GSC = "google_search_console"
GA4 = "google_analytics_4"
PROVIDERS = (GSC, GA4)
PERIODS = (7, 28, 90)
SNAPSHOT_MAX_AGE_HOURS = 72
MANUAL_SYNC_COOLDOWN_MINUTES = 15
TABLE_LIMIT = 250

_GSC_TOTALS = (
    ("clicks", "search.clicks", "Clicks", "clicks", 1.0),
    ("impressions", "search.impressions", "Impressions", "impressions", 1.0),
    ("ctr", "search.ctr", "Average CTR", "percent", 100.0),
    ("average_position", "search.average_position", "Average position", "position", 1.0),
)
_GA4_TOTALS = (
    ("organic_sessions", "analytics.organic_sessions", "Organic sessions", "sessions", 1.0),
    ("organic_users", "analytics.organic_users", "Organic users", "users", 1.0),
    ("organic_engagement_rate", "analytics.organic_engagement_rate", "Engagement rate", "percent", 100.0),
    ("organic_conversions", "analytics.organic_conversions", "Organic conversions", "conversions", 1.0),
    ("organic_revenue", "analytics.organic_revenue", "Organic revenue", "currency", 1.0),
)
# Lower is better for these: a falling value is an improvement.
_INVERTED = {"search.average_position"}


# ------------------------------------------------------------------------------------ storage
def _store():
    from app.connectors.authority.service import get_service

    return get_service().store


def _latest(org_id: str, provider: str, domain: str, period_days: int) -> Optional[Dict[str, Any]]:
    try:
        return _store().latest_snapshot(org_id, provider, domain, period_days)
    except Exception:
        logger.warning("Snapshot lookup failed provider=%s", provider, exc_info=True)
        return None


def _records(snapshot_id: str) -> List[Any]:
    try:
        return _store().records_for_snapshot(snapshot_id)
    except Exception:
        logger.warning("Record lookup failed snapshot=%s", snapshot_id, exc_info=True)
        return []


def _catalog_properties(org_id: str, provider: str) -> List[Dict[str, Any]]:
    try:
        rows = _store().list_properties(org_id, provider)
    except Exception:
        return []
    out = []
    for r in rows:
        pid = r.get("external_property_id") or r.get("property_id")
        if pid:
            out.append({"property_id": pid, "label": r.get("label") or pid, "domain": r.get("domain")})
    return sorted(out, key=lambda x: x["label"])


# --------------------------------------------------------------------------------- connection
def google_connection(org_id: str, provider: str) -> Dict[str, Any]:
    """Unified connection state: the authority OAuth connection or the Integrations catalog one."""
    from app.workspace.connections import provider_connection

    label = "Google Search Console" if provider == GSC else "Google Analytics 4"
    try:
        auth = _store().get_public_connection(org_id, provider) or {}
    except Exception:
        auth = {}
    if auth and str(auth.get("status") or "").upper() in ("CONNECTED", "VERIFIED", "OPERATIONAL") \
            and str(auth.get("token_status") or "valid").lower() not in ("revoked", "expired", "unreadable"):
        return {"provider": provider, "label": label, "linked": True, "source": "external_authority",
                "status": "CONNECTED", "last_error": auth.get("last_error"),
                "last_success_at": auth.get("last_success_at")}
    catalog = provider_connection(org_id, provider)
    if catalog.get("linked"):
        return {"provider": provider, "label": label, "linked": True, "source": "integrations_catalog",
                "status": catalog.get("status"), "last_error": catalog.get("last_error"),
                "last_success_at": catalog.get("last_sync_ok_at")}
    expired = auth and str(auth.get("token_status") or "").lower() == "expired"
    return {"provider": provider, "label": label, "linked": False, "source": None,
            "status": "EXPIRED" if expired else (catalog.get("status") or "NOT_CONNECTED"),
            "last_error": auth.get("last_error") if auth else catalog.get("last_error"), "last_success_at": None}


# -------------------------------------------------------------------------------- utilities
def _num(v: Any) -> Optional[float]:
    if v is None or v == "":
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _cmp(rec: Any) -> str:
    return str((getattr(rec, "metadata", None) or {}).get("comparison") or "current")


def _change(current: Optional[float], previous: Optional[float]) -> Tuple[Optional[float], Optional[float]]:
    if current is None or previous is None:
        return None, None
    delta = current - previous
    pct = (delta / previous * 100.0) if previous else None
    return round(delta, 4), (round(pct, 1) if pct is not None else None)


def page_key(url: str) -> Tuple[str, str]:
    """``(host, path)`` with ``www.`` removed, the query string dropped and no trailing slash."""
    raw = (url or "").strip()
    if not raw:
        return "", ""
    if raw.startswith("/"):
        host, path = "", raw
    else:
        parts = urlsplit(raw if "://" in raw else f"https://{raw}")
        host, path = (parts.hostname or "").lower().removeprefix("www."), parts.path
    path = path.split("?")[0].split("#")[0] or "/"
    if len(path) > 1:
        path = path.rstrip("/") or "/"
    return host, path


def _brand_terms(project: Dict[str, Any]) -> List[str]:
    brand = project.get("brand") or {}
    terms = [brand.get("brand_name") or "", *(brand.get("aliases") or [])]
    label = project["primary_domain"].split(".")[0]
    if len(label) >= 4:
        terms.append(label)
    return sorted({t.strip().lower() for t in terms if t and len(t.strip()) >= 3}, key=len, reverse=True)


def _is_branded(query: str, terms: List[str]) -> bool:
    q = (query or "").lower()
    compact = q.replace(" ", "")
    return any(t in q or t.replace(" ", "") in compact for t in terms)


def _scope(org_id: str, project: Dict[str, Any], snap: Optional[Dict[str, Any]]) -> MetricScope:
    market = next((m for m in project.get("markets") or [] if m.get("is_default")), {}) or {}
    return MetricScope(org_id=org_id, project_id=project["project_id"], domain=project["primary_domain"],
                       market=market.get("country"), language=market.get("language"),
                       device=market.get("device"),
                       period_start=(snap or {}).get("period_start"), period_end=(snap or {}).get("period_end"))


# ------------------------------------------------------------------------------- source state
def _source(org_id: str, project: Dict[str, Any], provider: str, period_days: int) -> Dict[str, Any]:
    conn = google_connection(org_id, provider)
    bound = (project.get("properties") or {}).get(provider) or {}
    snap = _latest(org_id, provider, project["primary_domain"], period_days)
    out: Dict[str, Any] = {
        "provider": provider,
        "label": conn["label"],
        "connection": conn,
        "bound_property": bound.get("property_id"),
        "available_properties": _catalog_properties(org_id, provider) if conn["linked"] else [],
        "snapshot": None,
        "records": [],
    }
    if snap is None:
        if not conn["linked"]:
            out["status"] = MeasurementStatus.NOT_CONNECTED.value
            out["reason"] = (f"{conn['label']} authorization expired. Reconnect it." if conn["status"] == "EXPIRED"
                             else f"Connect {conn['label']} to see this data.")
            out["action"] = {"type": "connect", "provider": provider}
        else:
            out["status"] = MeasurementStatus.NOT_MEASURED.value
            out["reason"] = f"{conn['label']} is connected but no {period_days}-day sync has been stored yet."
            out["action"] = {"type": "sync", "provider": provider}
        return out
    state = str(snap.get("data_state") or "")
    summary = snap.get("summary") or {}
    records = _records(snap["snapshot_id"]) if state in ("MEASURED", "PARTIALLY_MEASURED") else []
    collected_property = next((getattr(r, "external_property_id", None) for r in records
                               if getattr(r, "external_property_id", None)), None)
    out["snapshot"] = {
        "snapshot_id": snap["snapshot_id"],
        "collected_at": snap.get("collected_at"),
        "data_state": state,
        "period_start": snap.get("period_start"),
        "period_end": snap.get("period_end"),
        "note": summary.get("note"),
        "partial_errors": list(summary.get("partial_errors") or []),
        "property_id": collected_property,
    }
    out["records"] = records
    if state in ("MEASURED", "PARTIALLY_MEASURED"):
        out["status"] = MeasurementStatus.MEASURED.value
        out["reason"] = None
        if bound.get("property_id") and collected_property and collected_property != bound["property_id"]:
            out["status"] = MeasurementStatus.STALE.value
            out["reason"] = (f"The stored data came from {collected_property}, but this project now uses "
                             f"{bound['property_id']}. Sync again to refresh it.")
            out["action"] = {"type": "sync", "provider": provider}
    elif state == "NOT_CONNECTED":
        out["status"] = MeasurementStatus.NOT_CONNECTED.value
        out["reason"] = summary.get("note") or f"{conn['label']} is not connected."
        out["action"] = {"type": "connect", "provider": provider}
    else:
        out["status"] = MeasurementStatus.UNAVAILABLE.value
        out["reason"] = summary.get("note") or f"{conn['label']} did not return data for this domain."
        out["action"] = {"type": "select_property", "provider": provider} if out["available_properties"] else \
            {"type": "sync", "provider": provider}
    return out


def _cap_reached(source: Dict[str, Any], dimension: str) -> bool:
    errors = (source.get("snapshot") or {}).get("partial_errors") or []
    return any(str(e).startswith(f"{dimension} rows reached") for e in errors)


# ----------------------------------------------------------------------------------- totals
def _totals_kpis(org_id: str, project: Dict[str, Any], source: Dict[str, Any],
                 spec: Iterable[Tuple[str, str, str, str, float]]) -> List[Dict[str, Any]]:
    snap = source.get("snapshot")
    current: Dict[str, Optional[float]] = {}
    previous: Dict[str, Optional[float]] = {}
    unavailable: Dict[str, str] = {}
    for rec in source["records"]:
        bucket = previous if _cmp(rec) == "previous" else current
        if rec.metric in {s[0] for s in spec}:
            if rec.value is None:
                if _cmp(rec) == "current":
                    unavailable[rec.metric] = str((rec.metadata or {}).get("reason") or "Not returned by the provider.")
            elif rec.metric not in bucket:
                bucket[rec.metric] = float(rec.value)
    out = []
    for key, metric_id, label, unit, factor in spec:
        scope = _scope(org_id, project, snap)
        value = current.get(key)
        if source["status"] in (MeasurementStatus.MEASURED.value, MeasurementStatus.STALE.value) and value is not None:
            env = measured(metric_id, round(value * factor, 4), observed_at=snap["collected_at"],
                           provider=source["provider"], adapter="external_authority",
                           observation_id=snap["snapshot_id"], label=label, unit=unit, scope=scope,
                           max_age_hours=SNAPSHOT_MAX_AGE_HOURS)
            if source["status"] == MeasurementStatus.STALE.value:
                env.measurement_status = MeasurementStatus.STALE
            prev = previous.get(key)
            prev = prev * factor if prev is not None else None
            delta, pct = _change(value * factor, prev)
            out.append({"envelope": env.model_dump(mode="json"), "previous": prev, "change": delta,
                        "change_pct": pct, "higher_is_better": metric_id not in _INVERTED})
            continue
        if source["status"] == MeasurementStatus.MEASURED.value:
            reason = unavailable.get(key) or f"The latest {source['label']} sync did not return this metric."
            env = absent(metric_id, MeasurementStatus.UNAVAILABLE, reason, label=label, unit=unit, scope=scope,
                         provider=source["provider"])
        else:
            status = MeasurementStatus(source["status"]) if source["status"] in MeasurementStatus.__members__ \
                else MeasurementStatus.NOT_MEASURED
            if status in (MeasurementStatus.MEASURED, MeasurementStatus.STALE):
                status = MeasurementStatus.NOT_MEASURED
            env = absent(metric_id, status, source.get("reason") or "Not measured.", label=label, unit=unit,
                         scope=scope, provider=source["provider"], action=source.get("action"))
        out.append({"envelope": env.model_dump(mode="json"), "previous": None, "change": None, "change_pct": None,
                    "higher_is_better": metric_id not in _INVERTED})
    return out


# ------------------------------------------------------------------------------------- rows
def _gsc_rows(source: Dict[str, Any], dimension: str, comparison: str = "current") -> List[Dict[str, Any]]:
    rows = []
    for rec in source["records"]:
        if rec.metric != "search_analytics_row" or rec.metric_type != dimension or _cmp(rec) != comparison:
            continue
        m = rec.metadata or {}
        ctr = _num(m.get("ctr"))
        rows.append({
            "query": m.get("query"),
            "page": m.get("page"),
            "country": m.get("country"),
            "device": m.get("device"),
            "search_appearance": m.get("search_appearance"),
            "clicks": _num(m.get("clicks")),
            "impressions": _num(m.get("impressions")),
            "ctr": round(ctr * 100, 2) if ctr is not None else None,
            "position": round(_num(m.get("position")), 1) if _num(m.get("position")) is not None else None,
        })
    rows.sort(key=lambda r: (-(r["clicks"] or 0), -(r["impressions"] or 0)))
    return rows


def _with_previous(current: List[Dict[str, Any]], previous: List[Dict[str, Any]], key: str) -> List[Dict[str, Any]]:
    prev = {r[key]: r for r in previous if r.get(key)}
    for row in current:
        p = prev.get(row.get(key))
        row["previous_clicks"] = p["clicks"] if p else None
        row["previous_position"] = p["position"] if p else None
        row["clicks_change"] = _change(row["clicks"], p["clicks"])[0] if p else None
        row["position_change"] = _change(row["position"], p["position"])[0] if p else None
    return current


def _ga4_pages(source: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """GA4 landing pages aggregated by path (query-string variants of one path are summed)."""
    pages: Dict[str, Dict[str, Any]] = {}
    for rec in source["records"]:
        if rec.metric != "organic_landing_page" or _cmp(rec) != "current":
            continue
        m = rec.metadata or {}
        _, path = page_key(str(m.get("page") or rec.url or ""))
        if not path:
            continue
        agg = pages.setdefault(path, {"sessions": None, "users": None, "conversions": None, "revenue": None,
                                      "_engaged": 0.0, "_eng_sessions": 0.0})
        sessions = _num(m.get("sessions"))
        for key, src in (("sessions", "sessions"), ("users", "totalUsers"), ("conversions", "conversions"),
                         ("revenue", "totalRevenue")):
            v = _num(m.get(src))
            if v is not None:
                agg[key] = (agg[key] or 0.0) + v
        rate = _num(m.get("engagementRate"))
        if rate is not None and sessions:
            agg["_engaged"] += rate * sessions
            agg["_eng_sessions"] += sessions
    for agg in pages.values():
        agg["engagement_rate"] = round(agg["_engaged"] / agg["_eng_sessions"] * 100, 1) if agg["_eng_sessions"] else None
        agg.pop("_engaged"), agg.pop("_eng_sessions")
    return pages


def _unified_pages(project: Dict[str, Any], gsc: Dict[str, Any], ga4: Dict[str, Any]) -> List[Dict[str, Any]]:
    primary = project["primary_domain"]
    ga = _ga4_pages(ga4)
    current = _with_previous(_gsc_rows(gsc, "page"), _gsc_rows(gsc, "page", "previous"), "page")
    out: List[Dict[str, Any]] = []
    joined: set = set()
    for row in current:
        host, path = page_key(row["page"] or "")
        # GA4 landing pages carry no host, so only pages on the primary host are joined.
        g = ga.get(path) if host in ("", primary) else None
        if g is not None:
            joined.add(path)
        out.append({
            "page": row["page"], "path": path, "host": host,
            "clicks": row["clicks"], "impressions": row["impressions"], "ctr": row["ctr"], "position": row["position"],
            "previous_clicks": row["previous_clicks"], "clicks_change": row["clicks_change"],
            "sessions": g["sessions"] if g else None, "users": g["users"] if g else None,
            "engagement_rate": g["engagement_rate"] if g else None,
            "conversions": g["conversions"] if g else None, "revenue": g["revenue"] if g else None,
            "sources": ["google_search_console"] + (["google_analytics_4"] if g else []),
        })
    for path, g in ga.items():
        if path in joined:
            continue
        out.append({
            "page": f"https://{primary}{path}", "path": path, "host": primary,
            "clicks": None, "impressions": None, "ctr": None, "position": None,
            "previous_clicks": None, "clicks_change": None,
            "sessions": g["sessions"], "users": g["users"], "engagement_rate": g["engagement_rate"],
            "conversions": g["conversions"], "revenue": g["revenue"], "sources": ["google_analytics_4"],
        })
    out.sort(key=lambda r: (-(r["clicks"] or 0), -(r["sessions"] or 0)))
    return out[:TABLE_LIMIT]


# ----------------------------------------------------------------------------- opportunities
def _min_impressions(period_days: int) -> int:
    return max(20, round(period_days * 100 / 28))


def opportunities(project: Dict[str, Any], queries: List[Dict[str, Any]], pages: List[Dict[str, Any]],
                  query_pages: List[Dict[str, Any]], period_days: int) -> List[Dict[str, Any]]:
    """Rule-based findings over the stored rows. Each carries the rule and the evidence it used."""
    found: List[Dict[str, Any]] = []
    min_imp = _min_impressions(period_days)

    # 1. Striking distance: ranking just off the top of page one with real demand.
    for q in queries:
        if q["position"] is not None and 4 <= q["position"] <= 20 and (q["impressions"] or 0) >= min_imp:
            found.append({
                "type": "striking_distance", "query": q["query"], "page": None,
                "impact": q["impressions"],
                "title": f"“{q['query']}” ranks at {q['position']:.1f}",
                "detail": f"{int(q['impressions']):,} impressions and {int(q['clicks'] or 0):,} clicks. "
                          "Moving into the top three usually multiplies clicks.",
                "rule": f"Average position 4–20 and at least {min_imp} impressions in {period_days} days.",
                "evidence": {k: q[k] for k in ("clicks", "impressions", "ctr", "position")},
            })

    # 2. Low CTR against this site's own CTR at the same position band.
    bands: Dict[int, List[float]] = {}
    for q in queries:
        if q["position"] is not None and q["ctr"] is not None and q["position"] <= 10 and (q["impressions"] or 0) >= min_imp:
            bands.setdefault(int(min(q["position"], 10) // 3), []).append(q["ctr"])
    medians = {b: statistics.median(v) for b, v in bands.items() if len(v) >= 5}
    for q in queries:
        if q["position"] is None or q["ctr"] is None or q["position"] > 10 or (q["impressions"] or 0) < min_imp:
            continue
        band = int(min(q["position"], 10) // 3)
        median = medians.get(band)
        if median and q["ctr"] < median * 0.5:
            found.append({
                "type": "low_ctr", "query": q["query"], "page": None, "impact": q["impressions"],
                "title": f"Low click-through for “{q['query']}”",
                "detail": f"CTR {q['ctr']:.1f}% at position {q['position']:.1f}; this site's median at that "
                          f"position is {median:.1f}%. The title and description may not match the intent.",
                "rule": "CTR below half of this site's own median CTR for queries in the same position band "
                        f"(at least 5 queries per band, {min_imp}+ impressions each).",
                "evidence": {"ctr": q["ctr"], "band_median_ctr": round(median, 2), "position": q["position"],
                             "impressions": q["impressions"]},
            })

    # 3. Pages losing clicks versus the previous window.
    for p in pages:
        prev, cur = p.get("previous_clicks"), p.get("clicks")
        if prev is not None and cur is not None and prev >= 20 and cur <= prev * 0.7:
            found.append({
                "type": "declining_page", "query": None, "page": p["page"], "impact": prev - cur,
                "title": f"Clicks fell {round((1 - cur / prev) * 100)}% on {p['path']}",
                "detail": f"{int(prev):,} → {int(cur):,} clicks versus the previous {period_days} days.",
                "rule": "At least 20 clicks in the previous window and a drop of 30% or more.",
                "evidence": {"previous_clicks": prev, "clicks": cur},
            })

    # 4. Organic traffic that does not convert, on a site where organic traffic does convert.
    total_sessions = sum(p["sessions"] or 0 for p in pages)
    total_conv = sum(p["conversions"] or 0 for p in pages)
    if total_sessions and total_conv:
        site_rate = total_conv / total_sessions
        floor = max(50, round(2 / site_rate)) if site_rate else 50
        for p in pages:
            if (p["sessions"] or 0) >= floor and p["conversions"] is not None and p["conversions"] == 0:
                found.append({
                    "type": "no_conversions", "query": None, "page": p["page"], "impact": p["sessions"],
                    "title": f"No organic conversions on {p['path']}",
                    "detail": f"{int(p['sessions']):,} organic sessions and 0 conversions; site-wide organic "
                              f"conversion rate is {site_rate * 100:.2f}%.",
                    "rule": "Sessions high enough that the site-wide rate predicts at least two conversions, "
                            "and GA4 reports none.",
                    "evidence": {"sessions": p["sessions"], "conversions": 0,
                                 "site_conversion_rate": round(site_rate * 100, 3)},
                })

    # 5. Two or more pages of the site competing for the same query.
    by_query: Dict[str, List[Dict[str, Any]]] = {}
    for row in query_pages:
        if row.get("query") and row.get("page") and (row["impressions"] or 0) >= min_imp / 2:
            by_query.setdefault(row["query"], []).append(row)
    for query, rows in by_query.items():
        distinct = {page_key(r["page"]) for r in rows}
        if len(distinct) >= 2:
            rows = sorted(rows, key=lambda r: -(r["impressions"] or 0))
            found.append({
                "type": "cannibalization", "query": query, "page": rows[0]["page"],
                "impact": sum(r["impressions"] or 0 for r in rows),
                "title": f"{len(distinct)} pages compete for “{query}”",
                "detail": ", ".join(f"{page_key(r['page'])[1]} (pos {r['position']:.1f})" for r in rows[:4]
                                    if r["position"] is not None),
                "rule": f"Two or more URLs each with at least {max(1, round(min_imp / 2))} impressions for one query.",
                "evidence": {"pages": [r["page"] for r in rows[:6]]},
            })

    found.sort(key=lambda f: -(f["impact"] or 0))
    for i, f in enumerate(found, 1):
        f["id"] = f"OPP-{i:03d}"
        f["measurement_status"] = MeasurementStatus.DERIVED.value
    return found[:100]


# ------------------------------------------------------------------------------------ build
def _branded_split(project: Dict[str, Any], queries: List[Dict[str, Any]]) -> Dict[str, Any]:
    terms = _brand_terms(project)
    if not queries:
        return {"status": MeasurementStatus.NOT_MEASURED.value, "reason": "No query rows stored.", "terms": terms}
    if not terms:
        return {"status": MeasurementStatus.NOT_CONFIGURED.value,
                "reason": "Add a brand name to the project to split branded and non-branded queries.", "terms": []}
    branded = [q for q in queries if _is_branded(q["query"] or "", terms)]
    b_clicks = sum(q["clicks"] or 0 for q in branded)
    all_clicks = sum(q["clicks"] or 0 for q in queries)
    return {
        "status": MeasurementStatus.DERIVED.value,
        "terms": terms,
        "branded_queries": len(branded),
        "non_branded_queries": len(queries) - len(branded),
        "branded_clicks": b_clicks,
        "non_branded_clicks": all_clicks - b_clicks,
        "branded_click_share": round(b_clicks / all_clicks * 100, 1) if all_clicks else None,
        "basis": f"Top {len(queries)} query rows (anonymised queries are excluded by Google).",
    }


def _sitemaps(source: Dict[str, Any]) -> List[Dict[str, Any]]:
    out = []
    for rec in source["records"]:
        if rec.metric == "sitemap":
            m = rec.metadata or {}
            out.append({"path": rec.value_text or rec.url, "errors": m.get("errors"), "warnings": m.get("warnings"),
                        "is_pending": m.get("is_pending"), "last_submitted": m.get("last_submitted")})
    return out


def _public_source(source: Dict[str, Any]) -> Dict[str, Any]:
    return {k: v for k, v in source.items() if k != "records"}


def build(org_id: str, project: Dict[str, Any], period_days: int = 28) -> Dict[str, Any]:
    if period_days not in PERIODS:
        raise ValueError(f"period_days must be one of {', '.join(map(str, PERIODS))}.")
    gsc = _source(org_id, project, GSC, period_days)
    ga4 = _source(org_id, project, GA4, period_days)

    queries = _with_previous(_gsc_rows(gsc, "query"), _gsc_rows(gsc, "query", "previous"), "query")
    query_pages = _gsc_rows(gsc, "query_page")
    pages = _unified_pages(project, gsc, ga4)
    gsc_page_rows = sum(1 for p in pages if "google_search_console" in p["sources"])
    joined = sum(1 for p in pages if len(p["sources"]) == 2)

    return {
        "project_id": project["project_id"],
        "domain": project["primary_domain"],
        "period_days": period_days,
        "periods": list(PERIODS),
        "sources": {GSC: _public_source(gsc), GA4: _public_source(ga4)},
        "kpis": {"search": _totals_kpis(org_id, project, gsc, _GSC_TOTALS),
                 "analytics": _totals_kpis(org_id, project, ga4, _GA4_TOTALS)},
        "queries": {"rows": queries[:TABLE_LIMIT], "row_count": len(queries),
                    "cap_reached": _cap_reached(gsc, "query"), "status": gsc["status"]},
        "pages": {"rows": pages, "row_count": len(pages), "search_console_rows": gsc_page_rows,
                  "joined_rows": joined, "cap_reached": _cap_reached(gsc, "page"),
                  "join_rule": "Search Console page URL path = GA4 landing page path (query string removed, "
                               "trailing slash ignored, primary host only)."},
        "countries": _gsc_rows(gsc, "country")[:50],
        "devices": _gsc_rows(gsc, "device"),
        "search_appearance": _gsc_rows(gsc, "searchAppearance"),
        "branded": _branded_split(project, queries),
        "opportunities": opportunities(project, queries, pages, query_pages, period_days),
        "sitemaps": _sitemaps(gsc),
        "notes": [
            "Search Console totals come from an un-dimensioned request; row tables are the top rows only.",
            "Search Console finalises data with a delay of about two to three days.",
            "GA4 figures use GA4's Organic Search channel grouping.",
        ],
    }


# ------------------------------------------------------------------------------------- sync
def sync(org_id: str, project: Dict[str, Any], *, providers: Optional[List[str]] = None,
         period_days: int = 28) -> Dict[str, Any]:
    """Collect Search Console / GA4 now for this project's domain and bound properties.

    A manual sync forces a fresh collection unless the last one is younger than the cooldown,
    in which case the stored snapshot is kept (Google quotas are per property and shared).
    """
    from datetime import datetime, timedelta, timezone

    from app.connectors.authority.http import ProviderAuthError, ProviderRateLimitError, ProviderTransientError
    from app.connectors.authority.service import get_service

    if period_days not in PERIODS:
        raise ValueError(f"period_days must be one of {', '.join(map(str, PERIODS))}.")
    wanted = [p for p in (providers or list(PROVIDERS)) if p in PROVIDERS]
    if not wanted:
        raise ValueError("Choose google_search_console and/or google_analytics_4.")
    service = get_service()
    results = []
    for provider in wanted:
        conn = google_connection(org_id, provider)
        if not conn["linked"]:
            results.append({"provider": provider, "ok": False, "outcome": "not_connected",
                            "message": f"Connect {conn['label']} first."})
            continue
        last = _latest(org_id, provider, project["primary_domain"], period_days)
        force = True
        if last and last.get("collected_at"):
            try:
                age = datetime.now(timezone.utc) - datetime.fromisoformat(str(last["collected_at"]).replace("Z", "+00:00"))
                force = age > timedelta(minutes=MANUAL_SYNC_COOLDOWN_MINUTES)
            except ValueError:
                force = True
        bound = ((project.get("properties") or {}).get(provider) or {}).get("property_id")
        try:
            outcome = service.collect_provider(org_id, provider, project["primary_domain"], period_days,
                                               force=force, property_id=bound)
            results.append({"provider": provider, "ok": True, "outcome": "cached" if outcome.get("cached") else "collected",
                            "data_state": outcome.get("data_state"), "note": outcome.get("note"),
                            "partial_errors": outcome.get("partial_errors") or []})
        except ProviderRateLimitError:
            results.append({"provider": provider, "ok": False, "outcome": "rate_limited",
                            "message": "Google rate-limited this property. Try again later."})
        except ProviderAuthError:
            try:
                service.store.mark_connection(org_id, provider, token_status="expired",
                                              last_error="credential expired or rejected")
            except Exception:
                pass
            results.append({"provider": provider, "ok": False, "outcome": "credentials_rejected",
                            "message": f"Google rejected the {conn['label']} authorization. Reconnect it."})
        except ProviderTransientError:
            results.append({"provider": provider, "ok": False, "outcome": "transient",
                            "message": "Google did not respond. Try again shortly."})
        except Exception:
            logger.warning("Search performance sync failed provider=%s", provider, exc_info=True)
            results.append({"provider": provider, "ok": False, "outcome": "failed",
                            "message": f"{conn['label']} sync failed."})
    return {"project_id": project["project_id"], "period_days": period_days, "results": results}
