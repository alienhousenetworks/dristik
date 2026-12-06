"""Command Center widget registry.

A widget is declared once here: its id, label, source and the permission needed to read it.
Layouts saved by users may only reference registered widgets; size and order are clamped.
Each widget's data provider lives in ``app.workspace.kpis`` and always returns a
``MetricEnvelope`` (or a list of them), never a bare number.
"""
from __future__ import annotations

from typing import Any, Dict, List

WIDGETS: Dict[str, Dict[str, Any]] = {
    "kpi.organic_clicks": {"label": "Organic clicks", "source": "Google Search Console", "permission": "audit:read", "kind": "kpi"},
    "kpi.ai_visibility": {"label": "AI visibility", "source": "Live AI answers", "permission": "audit:read", "kind": "kpi"},
    "kpi.referring_domains": {"label": "Referring domains", "source": "Backlink provider", "permission": "audit:read", "kind": "kpi"},
    "kpi.site_health": {"label": "Site health", "source": "Dristik crawl", "permission": "audit:read", "kind": "kpi"},
    "kpi.ai_referrals": {"label": "AI referrals", "source": "First-party analytics", "permission": "audit:read", "kind": "kpi"},
    "kpi.conversions": {"label": "Conversions", "source": "Google Analytics 4", "permission": "audit:read", "kind": "kpi"},
    "chart.trend": {"label": "Performance trend", "source": "Dristik, GA4, Search Console", "permission": "audit:read", "kind": "chart"},
    "list.top_actions": {"label": "Top actions", "source": "Latest audit", "permission": "findings:read", "kind": "list"},
    "list.onboarding": {"label": "Setup checklist", "source": "Project registry", "permission": "audit:read", "kind": "list"},
    "list.alerts": {"label": "Recent alerts", "source": "Monitoring", "permission": "audit:read", "kind": "list"},
    "list.competitors": {"label": "Competitors", "source": "Project registry", "permission": "audit:read", "kind": "list"},
}

DEFAULT_LAYOUT: List[Dict[str, Any]] = [
    {"widget_id": w, "size": "sm"} for w in (
        "kpi.organic_clicks", "kpi.ai_visibility", "kpi.referring_domains",
        "kpi.site_health", "kpi.ai_referrals", "kpi.conversions",
    )
] + [
    {"widget_id": "chart.trend", "size": "lg"},
    {"widget_id": "list.onboarding", "size": "md"},
    {"widget_id": "list.top_actions", "size": "md"},
    {"widget_id": "list.alerts", "size": "md"},
]

_SIZES = {"sm", "md", "lg"}


def validate_layout(widgets: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    seen: set[str] = set()
    out: List[Dict[str, Any]] = []
    for item in widgets:
        wid = str(item.get("widget_id") or "")
        if wid not in WIDGETS:
            raise ValueError(f"Unknown widget '{wid}'.")
        if wid in seen:
            continue
        seen.add(wid)
        size = str(item.get("size") or "md")
        out.append({"widget_id": wid, "size": size if size in _SIZES else "md", "hidden": bool(item.get("hidden", False))})
    if not out:
        raise ValueError("A layout needs at least one widget.")
    return out


def catalogue() -> List[Dict[str, Any]]:
    return [{"widget_id": wid, **meta} for wid, meta in WIDGETS.items()]
