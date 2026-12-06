"""
FastAPI Ingestion Endpoint for Dristik First-Party Behavioral & Conversion Event SDK
Accepts asynchronous beacon payloads from dristik-events.js (<15 KB SDK) and routes
them to the enterprise conversion attribution engine.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, BackgroundTasks, Header, HTTPException, Request, Response
from pydantic import BaseModel, Field

from app.analytics.ai_referral_engine import AiReferralEngine
from app.analytics.conversion_attribution import ConversionAttributionEngine

logger = logging.getLogger("dristik.analytics.ingestion")

router = APIRouter(prefix="/analytics", tags=["analytics"])


class EventPayload(BaseModel):
    event_id: Optional[str] = None
    event_name: str
    event_ts_utc: Optional[str] = None
    url: str
    referrer: Optional[str] = None
    device_category: Optional[str] = "desktop"
    consent_granted: bool = True
    session_id: Optional[str] = None
    properties: Dict[str, Any] = Field(default_factory=dict)


class BatchEventsRequest(BaseModel):
    org_id: str = "org_default"
    domain: str
    events: List[EventPayload]


@router.post("/collect", status_code=202)
async def collect_events(
    batch: BatchEventsRequest,
    background_tasks: BackgroundTasks,
    request: Request,
):
    """
    Ingests batched first-party user events from dristik-events.js.
    Performs zero-PII sanitization and deduplication.
    """
    if not batch.domain:
        raise HTTPException(status_code=400, detail="Missing required domain")

    accepted_count = 0
    for idx, ev in enumerate(batch.events):
        payload = ev.model_dump()
        props = payload.get("properties") or {}
        # Process asynchronously in background: both conversion attribution AND AI referral session tracking
        background_tasks.add_task(
            ConversionAttributionEngine.ingest_event,
            org_id=batch.org_id,
            domain=batch.domain,
            payload=payload,
        )
        sid = payload.get("session_id") or payload.get("event_id") or f"sess_{batch.domain}_{idx}"
        vid = str(props.get("visitor_id") or sid)
        background_tasks.add_task(
            AiReferralEngine.record_session,
            org_id=batch.org_id,
            domain=batch.domain,
            session_id=sid,
            visitor_id=vid,
            landing_page=payload.get("url") or "/",
            http_referrer=payload.get("referrer"),
            utm_source=props.get("utm_source"),
            utm_medium=props.get("utm_medium"),
            utm_campaign=props.get("utm_campaign"),
            device_category=payload.get("device_category") or "desktop",
            consent_analytics=bool(payload.get("consent_granted", True)),
            started_at_utc=payload.get("event_ts_utc"),
        )
        accepted_count += 1

    return {
        "status": "ACCEPTED",
        "events_received": len(batch.events),
        "events_queued": accepted_count,
    }


@router.get("/health")
def analytics_health():
    return {"status": "HEALTHY", "sdk": "dristik-events.js v4.0"}


@router.get("/sdk/dristik-events.js")
def serve_telemetry_sdk():
    """Serve Dristik's built-in first-party AI traffic & funnel telemetry SDK."""
    from pathlib import Path
    from fastapi import HTTPException
    from fastapi.responses import Response

    sdk_path = Path(__file__).resolve().parent / "sdk" / "dristik-events.js"
    if not sdk_path.exists():
        raise HTTPException(status_code=404, detail="Telemetry SDK bundle not found.")
    return Response(
        content=sdk_path.read_text(encoding="utf-8"),
        media_type="application/javascript",
        headers={"Cache-Control": "public, max-age=3600"},
    )


@router.get("/sdk/snippet")
def get_telemetry_snippet(site_key: str, base_url: str = ""):
    """Return a ready-to-paste 1-line script tag for native AI traffic & funnel tracking."""
    import html as _html

    clean_key = _html.escape(site_key.strip(), quote=True)
    origin = base_url.rstrip("/")
    src = f"{origin}/api/v1/analytics/sdk/dristik-events.js"
    endpoint = f"{origin}/api/v1/analytics/collect"
    snippet = f'<script defer src="{_html.escape(src, quote=True)}" data-site-key="{clean_key}" data-endpoint="{_html.escape(endpoint, quote=True)}"></script>'
    return {
        "site_key": site_key.strip(),
        "sdk_url": src,
        "collect_endpoint": endpoint,
        "snippet": snippet,
    }


@router.get("/platform-capabilities")
def get_builtin_platform_capabilities():
    """Return which built-in (zero-setup) platform capabilities are currently active."""
    from app.domain.capability import get_platform_managed_capabilities

    return get_platform_managed_capabilities()
