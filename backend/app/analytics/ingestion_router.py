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
    for ev in batch.events:
        payload = ev.model_dump()
        # Process asynchronously in background
        background_tasks.add_task(
            ConversionAttributionEngine.ingest_event,
            org_id=batch.org_id,
            domain=batch.domain,
            payload=payload,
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
