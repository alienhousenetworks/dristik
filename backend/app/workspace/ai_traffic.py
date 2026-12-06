"""AI referral traffic and revenue for one project, from first-party SDK events.

Status is never inferred:

* NOT_CONFIGURED – the project has no active site key, so nothing can arrive.
* NOT_MEASURED   – a key exists but no event has been received yet (snippet not installed).
* MEASURED       – events are arriving. Zero AI sessions is then a real, measured zero.

Sessions without an AI referrer or UTM are reported as "not attributable" and are never assigned
to an AI platform. Revenue is only what conversion events reported, reconciled against orders when
an ``order_id`` matches a recorded transaction.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from app.workspace.measurement import MeasurementStatus

PERIODS = (7, 28, 90)
MODELS = ("last_touch", "first_touch")


def _iso(dt: datetime) -> str:
    # Same format the ingest path stores (isoformat with +00:00), so string comparison is exact.
    return dt.astimezone(timezone.utc).isoformat()


def _window(period_days: int, now: Optional[datetime] = None):
    end = now or datetime.now(timezone.utc)
    start = end - timedelta(days=period_days)
    return _iso(start - timedelta(days=period_days)), _iso(start), _iso(end)


def _totals(conn, org: str, domain: str, start: str, end: str, model: str) -> Dict[str, Any]:
    s = conn.execute(
        "SELECT COUNT(*) AS all_sessions, SUM(CASE WHEN ai_platform IS NOT NULL THEN 1 ELSE 0 END) AS ai_sessions "
        "FROM visitor_sessions WHERE org_id = ? AND domain = ? AND is_bot_or_internal = 0 AND consent_analytics = 1 "
        "AND started_at_utc >= ? AND started_at_utc < ?", (org, domain, start, end)).fetchone()
    r = conn.execute(
        "SELECT COUNT(DISTINCT ce.event_id) AS conversions, COALESCE(SUM(ra.attributed_revenue), 0) AS revenue "
        "FROM revenue_attributions ra JOIN conversion_events ce ON ce.event_id = ra.conversion_event_id "
        "WHERE ra.org_id = ? AND ce.domain = ? AND ra.model_name = ? AND ce.event_ts_utc >= ? AND ce.event_ts_utc < ?",
        (org, domain, model, start, end)).fetchone()
    all_conv = conn.execute(
        "SELECT COUNT(*) FROM conversion_events WHERE org_id = ? AND domain = ? AND event_ts_utc >= ? AND event_ts_utc < ?",
        (org, domain, start, end)).fetchone()[0]
    ai = int(s["ai_sessions"] or 0)
    total = int(s["all_sessions"] or 0)
    return {
        "sessions": total,
        "ai_sessions": ai,
        "ai_share_pct": round(ai / total * 100, 2) if total else None,
        "ai_conversions": int(r["conversions"] or 0),
        "ai_revenue": round(float(r["revenue"] or 0.0), 2),
        "all_conversions": int(all_conv or 0),
        "ai_conversion_rate_pct": round(int(r["conversions"] or 0) / ai * 100, 2) if ai else None,
    }


def _change(cur: Optional[float], prev: Optional[float]) -> Optional[float]:
    if cur is None or prev in (None, 0):
        return None
    return round((cur - prev) / prev * 100, 1)


def build(project: Dict[str, Any], keys: List[Dict[str, Any]], *, period_days: int = 28,
          model: str = "last_touch", now: Optional[datetime] = None) -> Dict[str, Any]:
    from app.db.enterprise_intelligence_schema import connect_enterprise_db

    if period_days not in PERIODS:
        raise ValueError(f"period_days must be one of {PERIODS}.")
    if model not in MODELS:
        raise ValueError(f"model must be one of {MODELS}.")
    org, domain = project["org_id"], project["primary_domain"]
    currency = project.get("reporting_currency") or "USD"
    active = [k for k in keys if not k.get("revoked_at")]
    base = {"project_id": project["project_id"], "domain": domain, "period_days": period_days, "model": model,
            "currency": currency, "has_site_key": bool(active)}
    if not active:
        return {**base, "status": MeasurementStatus.NOT_CONFIGURED.value,
                "reason": "Install the Dristik snippet on your site to measure visits and revenue from AI assistants.",
                "action": {"type": "install_snippet"}}

    prev_start, start, end = _window(period_days, now)
    conn = connect_enterprise_db()
    try:
        last = conn.execute("SELECT MAX(ingested_at_utc) FROM analytics_events WHERE org_id = ? AND domain = ?",
                            (org, domain)).fetchone()[0]
        if not last:
            return {**base, "status": MeasurementStatus.NOT_MEASURED.value,
                    "reason": "No events received yet. Check the snippet is on every page and that visitors have "
                              "granted analytics consent.", "action": {"type": "install_snippet"}}
        cur = _totals(conn, org, domain, start, end, model)
        prev = _totals(conn, org, domain, prev_start, start, model)
        platforms = conn.execute(
            "SELECT ai_platform, attribution_visibility, COUNT(*) AS sessions FROM visitor_sessions "
            "WHERE org_id = ? AND domain = ? AND ai_platform IS NOT NULL AND is_bot_or_internal = 0 "
            "AND consent_analytics = 1 AND started_at_utc >= ? AND started_at_utc < ? "
            "GROUP BY ai_platform, attribution_visibility", (org, domain, start, end)).fetchall()
        rev = conn.execute(
            "SELECT ra.ai_platform, COUNT(DISTINCT ce.event_id) AS conversions, SUM(ra.attributed_revenue) AS revenue "
            "FROM revenue_attributions ra JOIN conversion_events ce ON ce.event_id = ra.conversion_event_id "
            "WHERE ra.org_id = ? AND ce.domain = ? AND ra.model_name = ? AND ce.event_ts_utc >= ? AND ce.event_ts_utc < ? "
            "GROUP BY ra.ai_platform", (org, domain, model, start, end)).fetchall()
        assisted = conn.execute(
            "SELECT ra.ai_platform, COUNT(DISTINCT ce.event_id) AS conversions FROM revenue_attributions ra "
            "JOIN conversion_events ce ON ce.event_id = ra.conversion_event_id WHERE ra.org_id = ? AND ce.domain = ? "
            "AND ra.model_name = 'assisted' AND ce.event_ts_utc >= ? AND ce.event_ts_utc < ? GROUP BY ra.ai_platform",
            (org, domain, start, end)).fetchall()
        pages = conn.execute(
            "SELECT landing_page, ai_platform, COUNT(*) AS sessions FROM visitor_sessions WHERE org_id = ? AND domain = ? "
            "AND ai_platform IS NOT NULL AND is_bot_or_internal = 0 AND consent_analytics = 1 AND started_at_utc >= ? "
            "AND started_at_utc < ? GROUP BY landing_page, ai_platform ORDER BY sessions DESC LIMIT 200",
            (org, domain, start, end)).fetchall()
        daily = conn.execute(
            "SELECT substr(started_at_utc, 1, 10) AS day, COUNT(*) AS sessions, "
            "SUM(CASE WHEN ai_platform IS NOT NULL THEN 1 ELSE 0 END) AS ai_sessions FROM visitor_sessions "
            "WHERE org_id = ? AND domain = ? AND is_bot_or_internal = 0 AND consent_analytics = 1 "
            "AND started_at_utc >= ? AND started_at_utc < ? GROUP BY day ORDER BY day", (org, domain, start, end)).fetchall()
        reconciled = conn.execute(
            "SELECT COUNT(DISTINCT ra.conversion_event_id) FROM revenue_attributions ra JOIN conversion_events ce "
            "ON ce.event_id = ra.conversion_event_id WHERE ra.org_id = ? AND ce.domain = ? AND ra.reconciled_with_order = 1 "
            "AND ce.event_ts_utc >= ? AND ce.event_ts_utc < ?", (org, domain, start, end)).fetchone()[0]
        raw_sessions = conn.execute(
            "SELECT landing_page, http_referrer, utm_source, utm_medium, ai_platform FROM visitor_sessions "
            "WHERE org_id = ? AND domain = ? AND is_bot_or_internal = 0 AND consent_analytics = 1 "
            "AND started_at_utc >= ? AND started_at_utc < ? LIMIT 10000", (org, domain, start, end)).fetchall()
    finally:
        conn.close()

    by_platform: Dict[str, Dict[str, Any]] = {}
    for row in platforms:
        entry = by_platform.setdefault(row["ai_platform"], {"platform": row["ai_platform"], "sessions": 0,
                                                            "conversions": 0, "assisted_conversions": 0,
                                                            "revenue": 0.0, "detected_by": {}})
        entry["sessions"] += row["sessions"]
        entry["detected_by"][row["attribution_visibility"]] = row["sessions"]
    for row in rev:
        entry = by_platform.setdefault(row["ai_platform"], {"platform": row["ai_platform"], "sessions": 0,
                                                            "conversions": 0, "assisted_conversions": 0,
                                                            "revenue": 0.0, "detected_by": {}})
        entry["conversions"] = row["conversions"]
        entry["revenue"] = round(float(row["revenue"] or 0.0), 2)
    for row in assisted:
        if row["ai_platform"] in by_platform:
            by_platform[row["ai_platform"]]["assisted_conversions"] = row["conversions"]
    platform_rows = sorted(by_platform.values(), key=lambda e: (-e["sessions"], -e["revenue"]))
    for e in platform_rows:
        e["conversion_rate_pct"] = round(e["conversions"] / e["sessions"] * 100, 2) if e["sessions"] else None
        e["revenue_per_session"] = round(e["revenue"] / e["sessions"], 2) if e["sessions"] else None

    page_map: Dict[str, Dict[str, Any]] = {}
    for row in pages:
        entry = page_map.setdefault(row["landing_page"], {"landing_page": row["landing_page"], "ai_sessions": 0,
                                                          "platforms": {}})
        entry["ai_sessions"] += row["sessions"]
        entry["platforms"][row["ai_platform"]] = row["sessions"]

    from collections import Counter
    from urllib.parse import urlparse
    from app.analytics.ai_referral_engine import classify_channel

    channel_counts: Counter[str] = Counter()
    subfolder_map: Dict[str, Dict[str, Any]] = {}
    subdomain_map: Dict[str, Dict[str, Any]] = {}
    for srow in raw_sessions:
        ch = classify_channel(
            http_referrer=srow["http_referrer"],
            utm_source=srow["utm_source"],
            utm_medium=srow["utm_medium"],
            ai_platform=srow["ai_platform"],
        )
        channel_counts[ch] += 1
        lp = str(srow["landing_page"] or "/")
        parsed = urlparse(lp if "://" in lp else f"https://{domain}{lp if lp.startswith('/') else '/' + lp}")
        host = (parsed.netloc or domain).lower()
        seg = next((p for p in (parsed.path or "/").split("/") if p), "")
        sf = f"/{seg}/" if seg else "/"
        sfe = subfolder_map.setdefault(sf, {"subfolder": sf, "sessions": 0, "ai_sessions": 0})
        sfe["sessions"] += 1
        if srow["ai_platform"]:
            sfe["ai_sessions"] += 1
        sde = subdomain_map.setdefault(host, {"subdomain": host, "sessions": 0, "ai_sessions": 0})
        sde["sessions"] += 1
        if srow["ai_platform"]:
            sde["ai_sessions"] += 1

    total_classified = sum(channel_counts.values()) or 1
    channel_distribution = [
        {"channel": ch, "sessions": cnt, "share_pct": round(cnt / total_classified * 100, 1)}
        for ch, cnt in channel_counts.most_common()
    ]
    subfolders = sorted(subfolder_map.values(), key=lambda x: (-x["sessions"], -x["ai_sessions"]))[:30]
    subdomains = sorted(subdomain_map.values(), key=lambda x: (-x["sessions"], -x["ai_sessions"]))[:20]

    kpis = {k: {"value": cur[k], "previous": prev[k],
                "change_pct": _change(cur[k], prev[k]) if k not in ("ai_share_pct", "ai_conversion_rate_pct") else None,
                "change_pts": (round(cur[k] - prev[k], 2) if cur[k] is not None and prev[k] is not None
                               and k in ("ai_share_pct", "ai_conversion_rate_pct") else None)}
            for k in cur}
    return {
        **base,
        "status": MeasurementStatus.MEASURED.value,
        "reason": None,
        "observed_at": last,
        "window": {"start": start, "end": end, "previous_start": prev_start},
        "kpis": kpis,
        "not_attributable_sessions": cur["sessions"] - cur["ai_sessions"],
        "reconciled_conversions": int(reconciled or 0),
        "by_platform": platform_rows,
        "channel_distribution": channel_distribution,
        "subfolders": subfolders,
        "subdomains": subdomains,
        "top_pages": sorted(page_map.values(), key=lambda e: -e["ai_sessions"])[:25],
        "daily": [{"date": r["day"], "sessions": r["sessions"], "ai_sessions": int(r["ai_sessions"] or 0)} for r in daily],
        "disclosure": ("AI sessions are counted only when the visit carried an AI assistant referrer, an AI UTM tag, "
                       "or a Google AI Overview text fragment. Many AI-influenced visits arrive with no referrer; "
                       "they are in 'not attributable' and are never estimated. Revenue is what your conversion "
                       f"events reported, in {currency}."),
    }


def snippet(site_key: str, api_base: str) -> str:
    base = api_base.rstrip("/")
    return (
        "<script>\n"
        f"  window.DRISTIK_CONFIG = {{ siteKey: \"{site_key}\", endpoint: \"{base}/enterprise/ingest/events\" }};\n"
        "  // Call DristikSDK.setConsent({ analytics: true }) from your consent banner.\n"
        "</script>\n"
        f"<script async src=\"{base}/enterprise/sdk/dristik-events.js\"></script>"
    )
