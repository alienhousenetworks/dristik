"""Content Decay Detection reusing existing GSC + GA4 Search Performance snapshots.

Zero duplicate Google API connectors: reads directly from
``app.workspace.search_performance.build`` and flags pages with significant
click or impression decline between consecutive windows.
"""
from __future__ import annotations

from typing import Any, Dict, List


def detect_content_decay(
    project: Dict[str, Any],
    *,
    period_days: int = 28,
    min_prior_clicks: int = 10,
    click_drop_pct_threshold: float = -20.0,
) -> Dict[str, Any]:
    """Identify pages losing organic clicks/impressions from existing GSC+GA4 snapshots."""
    from app.workspace import search_performance

    perf = search_performance.build(project["org_id"], project, period_days=period_days)
    pages_block = perf.get("pages") or {}
    rows = pages_block.get("rows") or []

    if not rows:
        return {
            "project_id": project["project_id"],
            "period_days": period_days,
            "status": "NOT_MEASURED",
            "reason": "Connect Google Search Console and sync Search Performance to detect decaying pages.",
            "decaying_pages": [],
        }

    decaying: List[Dict[str, Any]] = []
    for row in rows:
        clicks = row.get("clicks")
        prev_clicks = row.get("previous_clicks")
        change_pct = row.get("clicks_change_pct")
        if change_pct is None and isinstance(clicks, (int, float)) and isinstance(prev_clicks, (int, float)) and prev_clicks > 0:
            change_pct = round(((clicks - prev_clicks) / prev_clicks) * 100.0, 1)
        if isinstance(prev_clicks, (int, float)) and prev_clicks >= min_prior_clicks and isinstance(change_pct, (int, float)) and change_pct <= click_drop_pct_threshold:
            decaying.append({
                "url": row.get("url") or row.get("path"),
                "clicks": clicks,
                "previous_clicks": prev_clicks,
                "clicks_change_pct": change_pct,
                "impressions": row.get("impressions"),
                "average_position": row.get("average_position"),
                "organic_sessions": row.get("organic_sessions"),
                "recommended_status": "REFRESH_REQUIRED",
                "reason": f"Organic clicks fell {abs(change_pct):.1f}% ({int(prev_clicks)} → {int(clicks or 0)}) over the last {period_days}d.",
            })

    decaying.sort(key=lambda r: (r["clicks_change_pct"], -(r["previous_clicks"] or 0)))
    return {
        "project_id": project["project_id"],
        "period_days": period_days,
        "status": "MEASURED",
        "reason": None,
        "pages_evaluated": len(rows),
        "decaying_count": len(decaying),
        "decaying_pages": decaying[:50],
        "source": "Existing GSC + GA4 Search Performance snapshots (no duplicate connector)",
    }
