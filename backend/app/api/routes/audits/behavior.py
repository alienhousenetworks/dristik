"""
Visitor behaviour & heatmaps for an analysis.

- GET  /analyses/{id}/behavior            stored behaviour data + which tools are connected
- POST /analyses/{id}/behavior/refresh    fetch now with the org's connected PostHog / Clarity
- GET  /analyses/{id}/behavior/heatmap    click heatmap (PNG) drawn over Dristik's own capture

Every endpoint enforces require_analysis for tenant isolation. Credentials are read only
for the caller's own organisation.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Dict, Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response

from app.identity.access import require_analysis
from app.identity.authorizer import UserIdentity
from app.identity.deps import get_current_user, require_permission

logger = logging.getLogger("dristik.api.behavior")
router = APIRouter(prefix="/analyses", tags=["Visitor Behaviour & Heatmaps"])


def _connected(org_id: Optional[str]) -> Dict[str, bool]:
    from app.connectors.behavior import resolve_credentials

    creds = resolve_credentials(org_id)
    return {"posthog": "posthog" in creds, "clarity": "clarity" in creds}


def _with_heatmap_links(analysis_id: str, data: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(data or {})
    pages = ((out.get("providers") or {}).get("posthog") or {}).get("pages") or {}
    links = []
    for key, page in pages.items():
        url = page.get("url")
        desktop = (page.get("devices") or {}).get("desktop") or {}
        if url and desktop.get("clicks"):
            links.append({
                "url": url,
                "device": "desktop",
                "total_clicks": desktop.get("total_clicks"),
                "heatmap_url": f"/api/v1/analyses/{analysis_id}/behavior/heatmap?url={quote(url, safe='')}&device=desktop",
            })
    out["heatmaps"] = links
    return out


@router.get("/{analysis_id}/behavior")
async def get_behavior(analysis_id: str, user: UserIdentity = Depends(get_current_user)) -> Dict[str, Any]:
    run = require_analysis(analysis_id, user)
    report = getattr(run, "report", None)
    data = getattr(report, "behavior_analytics", None) if report else None
    return {
        "analysis_id": analysis_id,
        "connected": await asyncio.to_thread(_connected, getattr(run, "org_id", None)),
        "behavior": _with_heatmap_links(analysis_id, data) if data else None,
    }


@router.post("/{analysis_id}/behavior/refresh")
async def refresh_behavior(analysis_id: str, user: UserIdentity = Depends(require_permission("audit:create"))) -> Dict[str, Any]:
    """Fetch behaviour data now (e.g. after connecting PostHog or Clarity) and attach it to the report."""
    run = require_analysis(analysis_id, user)
    report = getattr(run, "report", None)
    if report is None:
        raise HTTPException(status_code=400, detail="The audit report is not ready yet.")
    from app.connectors.behavior import collect_behavior_analytics

    urls = [str(getattr(p, "url", "") or "") for p in (getattr(report, "page_reports", None) or [])]
    if not urls:
        urls = [str(getattr(report, "website_url", "") or "")]
    data = await asyncio.to_thread(collect_behavior_analytics, getattr(run, "org_id", None), urls)
    report.behavior_analytics = data

    # Recompute the canonical scorecard so the Heatmaps / Session behaviour capabilities update.
    try:
        from app.domain.scoring.canonical_scorecard import CanonicalScorecardEngine
        from app.domain.scoring.canonical_view import reconcile_report_scores
        CanonicalScorecardEngine.evaluate_from_report(report, force_recompute=True)
        reconcile_report_scores(report)
    except Exception as exc:
        logger.warning("scorecard refresh after behaviour fetch failed: %s", exc)

    try:
        from app.orchestration.orchestrator import orchestrator
        orchestrator.runs[run.analysis_id] = run
        await asyncio.to_thread(orchestrator.repository.save_run, run, findings=report.findings)
    except Exception as exc:
        logger.exception("could not persist behaviour data for %s", analysis_id)
        raise HTTPException(status_code=503, detail="The behaviour data could not be saved. Try again.") from exc

    # Cached books no longer reflect this data.
    from app.reports.pdf_generator import _versioned_books
    for key in ("master", "cro"):
        for path in _versioned_books(analysis_id, key):
            try:
                path.unlink(missing_ok=True)
            except OSError as exc:
                logger.warning("could not remove the outdated report file %s: %s", path, exc)

    return {
        "analysis_id": analysis_id,
        "connected": await asyncio.to_thread(_connected, getattr(run, "org_id", None)),
        "behavior": _with_heatmap_links(analysis_id, data),
    }


@router.get("/{analysis_id}/behavior/heatmap")
async def get_heatmap(
    analysis_id: str,
    url: str = Query(..., min_length=1, max_length=2048),
    device: str = Query("desktop"),
    kind: str = Query("click", pattern="^(click|rage)$"),
    user: UserIdentity = Depends(get_current_user),
):
    run = require_analysis(analysis_id, user)
    if device != "desktop":
        raise HTTPException(status_code=400, detail="Heatmaps are drawn on the desktop capture only.")
    report = getattr(run, "report", None)
    data = getattr(report, "behavior_analytics", None) if report else None
    from app.connectors.behavior import norm_url
    from app.connectors.behavior.heatmap import find_capture_for_url, render_click_heatmap

    page = (((data or {}).get("providers") or {}).get("posthog") or {}).get("pages", {}).get(norm_url(url))
    view = ((page or {}).get("devices") or {}).get("desktop") or {}
    points = view.get("rage_clicks" if kind == "rage" else "clicks") or []
    if not points:
        raise HTTPException(status_code=404, detail="No visitor click data for this page.")
    cap = find_capture_for_url(analysis_id, url)
    if not cap:
        raise HTTPException(status_code=404, detail="No desktop capture exists for this page.")
    img = await asyncio.to_thread(
        render_click_heatmap, cap["full_page_path"], points, capture_width=int(cap.get("viewport_width") or 1440)
    )
    if not img:
        raise HTTPException(status_code=404, detail="Heatmap could not be drawn for this page.")
    return Response(content=img, media_type="image/png", headers={"Cache-Control": "private, max-age=600"})
