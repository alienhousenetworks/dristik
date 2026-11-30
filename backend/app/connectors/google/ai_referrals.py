"""AI referral attribution from GA4 session sources (Integration Manual v3.0, section 4.3).

GA4 only sees visits that arrive with an identifiable referrer or UTM source.
Direct visits, stripped referrers, app traffic and cross-device journeys are not
attributable, so these figures are a floor, never a complete count of AI-assisted
visits.

Classifications:
- VERIFIED_REFERRAL  source is a known AI assistant domain and the medium is "referral"
- OBSERVED_REFERRAL  source is a known AI assistant domain, other medium (e.g. utm_source=chatgpt.com)
- INFERRED           source mentions an AI assistant but is not a known domain
- UNKNOWN            everything else (excluded from AI totals)
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

import httpx

AI_DOMAINS: Dict[str, str] = {
    "chatgpt.com": "ChatGPT",
    "chat.openai.com": "ChatGPT",
    "perplexity.ai": "Perplexity",
    "www.perplexity.ai": "Perplexity",
    "gemini.google.com": "Gemini",
    "bard.google.com": "Gemini",
    "claude.ai": "Claude",
    "copilot.microsoft.com": "Copilot",
    "edgeservices.bing.com": "Copilot",
    "chat.deepseek.com": "DeepSeek",
    "grok.com": "Grok",
    "meta.ai": "Meta AI",
    "you.com": "You.com",
    "poe.com": "Poe",
    "chat.mistral.ai": "Mistral",
}
AI_HINTS = {"chatgpt": "ChatGPT", "openai": "ChatGPT", "perplexity": "Perplexity", "gemini": "Gemini",
            "claude": "Claude", "copilot": "Copilot", "deepseek": "DeepSeek", "grok": "Grok"}

LIMITATION = ("GA4 attributes only visits that carry an AI referrer or UTM source. Direct, app, "
              "privacy-stripped and cross-device AI journeys are not captured, so totals are a lower bound.")


def classify(source: Optional[str], medium: Optional[str]) -> Dict[str, Optional[str]]:
    src = (source or "").strip().lower()
    med = (medium or "").strip().lower()
    host = src.split("/")[0]
    if host in AI_DOMAINS:
        return {"assistant": AI_DOMAINS[host],
                "classification": "VERIFIED_REFERRAL" if med == "referral" else "OBSERVED_REFERRAL"}
    for hint, name in AI_HINTS.items():
        if hint in src:
            return {"assistant": name, "classification": "INFERRED"}
    return {"assistant": None, "classification": "UNKNOWN"}


def _num(cell: Dict[str, Any]) -> Optional[float]:
    try:
        return float(cell.get("value"))
    except (TypeError, ValueError):
        return None


def summarize(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Aggregate GA4 report rows (already parsed) into AI referral totals."""
    by_assistant: Dict[str, Dict[str, Any]] = {}
    landing: Dict[str, Dict[str, Any]] = {}
    for row in rows:
        c = classify(row.get("source"), row.get("medium"))
        if c["classification"] == "UNKNOWN":
            continue
        name = c["assistant"] or "Other AI"
        bucket = by_assistant.setdefault(name, {"assistant": name, "sessions": 0.0, "engaged_sessions": 0.0,
                                                 "key_events": 0.0, "revenue": None, "classifications": set()})
        bucket["classifications"].add(c["classification"])
        for key, field in (("sessions", "sessions"), ("engaged_sessions", "engaged_sessions"), ("key_events", "key_events")):
            if row.get(field) is not None:
                bucket[key] += row[field]
        if row.get("revenue") is not None:
            bucket["revenue"] = (bucket["revenue"] or 0.0) + row["revenue"]
        page = row.get("landing_page") or "(not set)"
        lp = landing.setdefault(page, {"landing_page": page, "sessions": 0.0})
        lp["sessions"] += row.get("sessions") or 0.0
    assistants = []
    for b in sorted(by_assistant.values(), key=lambda x: -x["sessions"]):
        b["classifications"] = sorted(b["classifications"])
        assistants.append(b)
    return {
        "assistants": assistants,
        "top_landing_pages": sorted(landing.values(), key=lambda x: -x["sessions"])[:20],
        "total_ai_sessions": sum(b["sessions"] for b in assistants),
        "limitation": LIMITATION,
    }


async def fetch_ai_referrals(access_token: str, property_id: str, days: int = 30) -> Dict[str, Any]:
    """Run one GA4 Data API report and classify AI referral sources."""
    prop = property_id.replace("properties/", "").strip()
    body = {
        "dateRanges": [{"startDate": f"{max(1, min(days, 365))}daysAgo", "endDate": "today"}],
        "dimensions": [{"name": "sessionSource"}, {"name": "sessionMedium"}, {"name": "landingPagePlusQueryString"}],
        "metrics": [{"name": "sessions"}, {"name": "engagedSessions"}, {"name": "keyEvents"}, {"name": "totalRevenue"}],
        "limit": 5000,
    }
    async with httpx.AsyncClient(timeout=httpx.Timeout(25.0, connect=8.0)) as client:
        res = await client.post(
            f"https://analyticsdata.googleapis.com/v1beta/properties/{prop}:runReport",
            headers={"Authorization": f"Bearer {access_token}"}, json=body,
        )
    if res.status_code == 401:
        raise PermissionError("401")
    if res.status_code != 200:
        raise RuntimeError(f"GA4 Data API HTTP {res.status_code}")
    payload = res.json()
    rows: List[Dict[str, Any]] = []
    for r in payload.get("rows") or []:
        dims = [d.get("value") for d in r.get("dimensionValues") or []]
        mets = r.get("metricValues") or [{}, {}, {}, {}]
        rows.append({
            "source": dims[0] if len(dims) > 0 else None,
            "medium": dims[1] if len(dims) > 1 else None,
            "landing_page": dims[2] if len(dims) > 2 else None,
            "sessions": _num(mets[0]) if len(mets) > 0 else None,
            "engaged_sessions": _num(mets[1]) if len(mets) > 1 else None,
            "key_events": _num(mets[2]) if len(mets) > 2 else None,
            "revenue": _num(mets[3]) if len(mets) > 3 else None,
        })
    summary = summarize(rows)
    summary.update({"property_id": prop, "period_days": days, "source": "ga4_data_api",
                    "rows_examined": len(rows)})
    return summary


async def load_ai_referrals_for_org(org_id: Optional[str], days: int = 30) -> Dict[str, Any]:
    """
    GA4 AI-referral totals for the org's saved GA4 connection, for use inside an audit.
    Returns {"state": ...} with MEASURED (plus the summary), NOT_CONNECTED, NOT_AUTHORIZED or
    FETCH_FAILED. Never raises and never invents traffic.
    """
    import asyncio
    import json
    import logging

    log = logging.getLogger(__name__)
    if not (org_id or "").strip():
        return {"state": "NOT_CONNECTED"}
    try:
        from app.connectors.store import connector_store
        from app.domain.enums import ConnectorType
        from app.connectors.google.google_api import refresh_google_access_token

        for integ in connector_store.list_integrations(org_id=org_id):
            if getattr(integ, "provider", None) not in (ConnectorType.GOOGLE_ANALYTICS_4, ConnectorType.GOOGLE_ANALYTICS):
                continue
            connector = connector_store.get_connector(getattr(integ, "integration_id", ""))
            creds = getattr(connector, "credentials", None)
            raw = (getattr(creds, "api_key", None) or getattr(creds, "app_password", None) or "") if creds is not None else ""
            try:
                parsed = json.loads(raw) if raw else {}
            except (TypeError, ValueError):
                parsed = {}
            parsed = parsed if isinstance(parsed, dict) else {}
            token = str(parsed.get("access_token") or "")
            refresh = str(parsed.get("refresh_token") or "")
            settings_blob = getattr(integ, "settings", None) or {}
            property_id = str(parsed.get("property_id") or (settings_blob.get("property_id") if isinstance(settings_blob, dict) else "") or "")
            if not (token or refresh) or not property_id:
                continue
            try:
                if not token:
                    raise PermissionError("401")
                summary = await fetch_ai_referrals(token, property_id, days)
            except PermissionError:
                if not refresh:
                    return {"state": "NOT_AUTHORIZED"}
                try:
                    token = await asyncio.to_thread(refresh_google_access_token, refresh)
                    summary = await fetch_ai_referrals(token, property_id, days)
                except PermissionError:
                    return {"state": "NOT_AUTHORIZED"}
                except Exception:
                    return {"state": "FETCH_FAILED"}
            except Exception:
                return {"state": "FETCH_FAILED"}
            return {"state": "MEASURED", **summary}
        return {"state": "NOT_CONNECTED"}
    except Exception:
        log.info("GA4 AI referral lookup failed")
        return {"state": "FETCH_FAILED"}
