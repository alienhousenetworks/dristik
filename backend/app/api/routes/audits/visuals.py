"""
Authenticated Visual Asset & Execution Event History API Routes.

Endpoints (mounted under /api/v1 and /api):
- GET /analyses/{analysis_id}/visuals
- GET /analyses/{analysis_id}/visuals/{page_hash}
- GET /analyses/{analysis_id}/visuals/{page_hash}/{capture_id}
- GET /analyses/{analysis_id}/visuals/{page_hash}/{capture_id}/assets/{asset_path:path}
- GET /analyses/{analysis_id}/events

Every endpoint enforces `require_analysis(analysis_id, user)` for tenant isolation
and strict path/filename validation to prevent path traversal.
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse

from app.crawl.visual_snapshots import VisualSnapshotStore
from app.identity.access import require_analysis
from app.identity.authorizer import UserIdentity
from app.identity.deps import get_current_user
from app.orchestration.execution_events import execution_event_store

router = APIRouter(prefix="/analyses", tags=["Visual Intelligence & Events"])

_MIME_BY_EXT = {
    ".webp": "image/webp",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".json": "application/json",
}


@router.get("/{analysis_id}/visuals")
async def get_visual_capture_index(
    analysis_id: str,
    user: UserIdentity = Depends(get_current_user),
):
    """Returns the visual capture index for all visually captured pages in an audit."""
    require_analysis(analysis_id, user)
    store = VisualSnapshotStore(analysis_id)
    pages = store.list_pages()
    if not pages:
        status = "unavailable"
    elif all(p.get("capture_status") == "completed" for p in pages):
        status = "completed"
    else:
        status = "partial"
    return {
        "analysis_id": analysis_id,
        "visual_capture_status": status,
        "page_count": len(pages),
        "pages": pages,
    }


@router.get("/{analysis_id}/visuals/{page_hash}")
async def get_page_visual_captures(
    analysis_id: str,
    page_hash: str,
    user: UserIdentity = Depends(get_current_user),
):
    """Returns all versioned visual captures for a single page hash."""
    require_analysis(analysis_id, user)
    store = VisualSnapshotStore(analysis_id)
    captures = store.list_page_captures(page_hash)
    if not captures:
        raise HTTPException(status_code=404, detail="No visual captures found for this page.")
    return {
        "analysis_id": analysis_id,
        "page_hash": page_hash,
        "capture_count": len(captures),
        "captures": [
            {
                "capture_id": c.get("capture_id"),
                "url": c.get("url"),
                "captured_at": c.get("captured_at"),
                "capture_status": c.get("capture_status"),
                "viewport_url": c.get("viewport_url"),
                "full_page_url": c.get("full_page_url"),
                "section_count": len(c.get("sections") or []),
            }
            for c in captures
        ],
    }


@router.get("/{analysis_id}/visuals/{page_hash}/{capture_id}")
async def get_visual_capture_manifest(
    analysis_id: str,
    page_hash: str,
    capture_id: str,
    user: UserIdentity = Depends(get_current_user),
):
    """Returns the full capture manifest (coordinates, section URLs, hashes) for one capture."""
    require_analysis(analysis_id, user)
    store = VisualSnapshotStore(analysis_id)
    manifest = store.get_manifest(page_hash, capture_id)
    if not manifest:
        raise HTTPException(status_code=404, detail="Visual capture manifest not found.")
    # Strip internal filesystem paths before returning over HTTP
    sanitized = dict(manifest)
    sanitized.pop("full_page_path", None)
    sanitized.pop("viewport_path", None)
    sanitized["sections"] = [
        {k: v for k, v in s.items() if k != "screenshot_path"}
        for s in (manifest.get("sections") or [])
    ]
    return sanitized


@router.get("/{analysis_id}/visuals/{page_hash}/{capture_id}/assets/{asset_path:path}")
async def get_visual_asset(
    analysis_id: str,
    page_hash: str,
    capture_id: str,
    asset_path: str,
    user: UserIdentity = Depends(get_current_user),
):
    """Serves an authenticated visual asset (full.webp, viewport.webp, sections/{id}.webp, dom/*.json)."""
    require_analysis(analysis_id, user)
    store = VisualSnapshotStore(analysis_id)
    resolved = store.resolve_asset_path(page_hash, capture_id, asset_path)
    if resolved is None:
        raise HTTPException(status_code=404, detail="Visual asset not found.")
    media_type = _MIME_BY_EXT.get(resolved.suffix.lower(), "application/octet-stream")
    return FileResponse(
        path=str(resolved),
        media_type=media_type,
        headers={
            "Cache-Control": "private, max-age=3600",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/{analysis_id}/events")
async def list_execution_events(
    analysis_id: str,
    since_sequence: int = Query(default=0, ge=0),
    limit: int = Query(default=200, ge=1, le=1000),
    pillar: Optional[str] = Query(default=None),
    event_type: Optional[str] = Query(default=None),
    user: UserIdentity = Depends(get_current_user),
):
    """Returns paginated durable execution event history for live recovery and audit inspection."""
    require_analysis(analysis_id, user)
    events, last_seq, has_more = execution_event_store.list_events(
        analysis_id,
        since_sequence=since_sequence,
        limit=limit,
        pillar=pillar,
        event_type=event_type,
    )
    return {
        "analysis_id": analysis_id,
        "since_sequence": since_sequence,
        "last_sequence": last_seq,
        "has_more": has_more,
        "count": len(events),
        "events": [e.model_dump(mode="json") for e in events],
    }
