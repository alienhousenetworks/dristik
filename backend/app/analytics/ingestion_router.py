"""
FastAPI Ingestion Endpoint for Dristik First-Party Behavioral & Conversion Event SDK
Accepts asynchronous beacon payloads from dristik-events.js (<15 KB SDK) and routes
them to the enterprise conversion attribution engine.
"""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request

from app.security.privacy_governance import IngestionRateLimiter

logger = logging.getLogger("dristik.analytics.ingestion")

from app.api.deprecation import retired

router = APIRouter(prefix="/analytics", tags=["analytics"])


MAX_BATCH_EVENTS = 100
MAX_BODY_BYTES = 262_144

_rate_limiter = IngestionRateLimiter(max_requests_per_min=600, max_payload_bytes=MAX_BODY_BYTES)


def _sdk_event(item: Dict[str, Any], site_key: str, domain: Any) -> Dict[str, Any]:
    """Map either SDK shape (``page_url``) or the older batch shape (``url``) to the ingest payload."""
    event = dict(item)
    event.pop("org_id", None)  # the organization always comes from the site key
    if not event.get("page_url") and event.get("url"):
        event["page_url"] = event.get("url")
    if not event.get("http_referrer") and event.get("referrer"):
        event["http_referrer"] = event.get("referrer")
    props = event.get("properties") if isinstance(event.get("properties"), dict) else {}
    if not event.get("visitor_id") and props.get("visitor_id"):
        event["visitor_id"] = props.get("visitor_id")
    if domain and not event.get("domain"):
        event["domain"] = domain
    event["site_key"] = site_key
    return event


@router.post("/collect", status_code=202)
async def collect_events(request: Request):
    """Browser SDK ingestion (``dristik-events.js``), authorised by the project's public site key.

    Accepts one event (the SDK's shape) or a batch ``{"site_key", "domain", "events": [...]}``, sent
    as JSON or as JSON in ``text/plain`` (what ``sendBeacon`` uses). The site key comes from the body
    or the ``X-Dristik-Site-Key`` header. Any ``org_id`` in the body is ignored: the key decides the
    organization and project, and every event must come from one of that project's hostnames.
    """
    from app.core.security.client_ip import client_ip  # the visitor, not the proxy every visitor comes through

    raw_bytes = await request.body()
    if len(raw_bytes) > MAX_BODY_BYTES:
        raise HTTPException(status_code=413, detail="Event payload too large.")
    try:
        body = json.loads(raw_bytes or b"{}")
    except ValueError:
        raise HTTPException(status_code=400, detail="Body must be a JSON object.")
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="Body must be a JSON object.")

    site_key = str(body.get("site_key") or request.headers.get("x-dristik-site-key") or "").strip()
    allowed, reason = _rate_limiter.allow(f"{site_key[-12:] or 'nokey'}:{client_ip(request)}", payload_bytes=len(raw_bytes))
    if not allowed:
        raise HTTPException(status_code=429, detail=reason)
    if not site_key:
        raise HTTPException(status_code=401, detail="A site key is required. Copy the snippet from the project's "
                                                    "AI traffic page.")

    events = body.get("events")
    if events is None:
        items = [body]
    elif isinstance(events, list):
        items = events
    else:
        raise HTTPException(status_code=400, detail="'events' must be a list.")
    if len(items) > MAX_BATCH_EVENTS:
        raise HTTPException(status_code=413, detail=f"At most {MAX_BATCH_EVENTS} events per request.")
    # Several database writes per event: on the event loop they would stall every other request.
    return await asyncio.to_thread(_store_events, items, site_key, body.get("domain"))


def _store_events(items: List[Any], site_key: str, domain: Optional[str]) -> Dict[str, Any]:
    from app.workspace.ingest import IngestRejected, ingest, resolve

    try:
        project = resolve(site_key)
    except IngestRejected as exc:
        raise HTTPException(status_code=exc.status, detail=exc.reason) from exc

    accepted = deduplicated = 0
    rejected: List[str] = []
    for item in items:
        if not isinstance(item, dict):
            rejected.append("Each event must be an object.")
            continue
        try:
            result = ingest(project, _sdk_event(item, site_key, domain))
        except IngestRejected as exc:
            if len(items) == 1:
                raise HTTPException(status_code=exc.status, detail=exc.reason) from exc
            rejected.append(exc.reason)
            continue
        if result.get("deduplicated"):
            deduplicated += 1
        elif result.get("accepted"):
            accepted += 1
        else:
            rejected.append(str(result.get("reason") or "rejected"))
    return {
        "status": "ACCEPTED" if accepted or deduplicated else "REJECTED",
        "events_received": len(items),
        "events_accepted": accepted,
        "events_deduplicated": deduplicated,
        "events_rejected": len(rejected),
        "reasons": sorted(set(rejected))[:5],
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


@router.get(
    "/platform-capabilities",
    deprecated=True,
    dependencies=[Depends(retired("/api/v1/platform/capabilities"))],
)
def get_builtin_platform_capabilities():
    """Return which built-in (zero-setup) platform capabilities are currently active."""
    from app.domain.capability import get_platform_managed_capabilities

    return get_platform_managed_capabilities()
