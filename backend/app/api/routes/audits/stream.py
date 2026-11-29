"""
Dristik AI SSE Real-Time Streaming Route
Streams live agent DAG execution progress, step logs, and live findings to the UI.
"""
import json
from typing import Optional
from fastapi import APIRouter, Depends, Header, Query
from fastapi.responses import StreamingResponse
from app.identity.access import require_analysis
from app.identity.authorizer import UserIdentity
from app.identity.deps import get_current_user
from app.orchestration.orchestrator import orchestrator

router = APIRouter(prefix="/analyses", tags=["Streaming"])

@router.get("/{analysis_id}/stream")
async def stream_analysis_progress(
    analysis_id: str,
    since_sequence: int = Query(default=0, ge=0),
    last_event_id: Optional[str] = Header(default=None, alias="Last-Event-ID"),
    user: UserIdentity = Depends(get_current_user),
):
    """
    Server-Sent Events endpoint streaming real-time agent execution events.
    Supports durable replay via `Last-Event-ID` header or `since_sequence` query param.
    """
    require_analysis(analysis_id, user)
    effective_since = since_sequence
    if last_event_id:
        try:
            effective_since = max(effective_since, int(str(last_event_id).strip()))
        except ValueError:
            pass

    def _json_default(obj):
        if hasattr(obj, "isoformat"):
            return obj.isoformat()
        if hasattr(obj, "model_dump"):
            return obj.model_dump(mode="json")
        if hasattr(obj, "__dict__"):
            return obj.__dict__
        return str(obj)

    async def event_generator():
        async for event in orchestrator.stream_events(analysis_id, since_sequence=effective_since):
            payload = json.dumps(event, default=_json_default)
            seq = event.get("sequence")
            if isinstance(seq, int):
                yield f"id: {seq}\ndata: {payload}\n\n"
            else:
                yield f"data: {payload}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no"
        }
    )
