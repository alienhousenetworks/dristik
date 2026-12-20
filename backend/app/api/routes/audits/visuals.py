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

from app.core.security.safe_http import safe_async_client
from html import escape
from typing import Optional
from urllib.parse import urlparse
import re

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse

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
def get_visual_capture_index(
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
def get_page_visual_captures(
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
def get_visual_capture_manifest(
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
def get_visual_asset(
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
def list_execution_events(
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


_HIGHLIGHT_BRIDGE_SCRIPT = """
<script data-dristik-highlight-bridge>
(function () {
  // Tells the viewer the page really rendered; without it the viewer shows a "could not load" message.
  try { window.parent.postMessage({ type: 'DRISTIK_FRAME_READY' }, '*'); } catch (e) {}
  var overlayId = '__dristik_live_highlight__';
  var badgeId = '__dristik_live_badge__';
  function ensureOverlay() {
    var ov = document.getElementById(overlayId);
    if (!ov) {
      ov = document.createElement('div');
      ov.id = overlayId;
      ov.style.cssText = 'position:absolute;pointer-events:none;z-index:2147483646;border-radius:8px;transition:all 260ms ease;box-sizing:border-box;';
      document.body.appendChild(ov);
    }
    var badge = document.getElementById(badgeId);
    if (!badge) {
      badge = document.createElement('div');
      badge.id = badgeId;
      badge.style.cssText = 'position:absolute;pointer-events:none;z-index:2147483647;font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:11px;font-weight:600;color:#fff;padding:3px 8px;border-radius:999px;white-space:nowrap;box-shadow:0 4px 14px rgba(0,0,0,0.35);transition:all 260ms ease;';
      document.body.appendChild(badge);
    }
    return { ov: ov, badge: badge };
  }
  window.addEventListener('message', function (ev) {
    var msg = ev && ev.data;
    if (!msg || msg.type !== 'DRISTIK_HIGHLIGHT') return;
    var els = ensureOverlay();
    var color = msg.color || '#3b82f6';
    var rect = null;
    if (msg.selector) {
      try {
        var target = document.querySelector(msg.selector);
        if (target) {
          target.scrollIntoView({ behavior: 'smooth', block: 'center' });
          var r = target.getBoundingClientRect();
          rect = {
            left: r.left + window.scrollX,
            top: r.top + window.scrollY,
            width: Math.max(r.width, 40),
            height: Math.max(r.height, 28)
          };
        }
      } catch (e) {}
    }
    if (!rect && msg.box && msg.box.width > 0 && msg.box.height > 0) {
      rect = { left: msg.box.x, top: msg.box.y, width: msg.box.width, height: msg.box.height };
      window.scrollTo({ top: Math.max(0, rect.top - 120), behavior: 'smooth' });
    }
    if (!rect) {
      els.ov.style.display = 'none';
      els.badge.style.display = 'none';
      return;
    }
    els.ov.style.display = 'block';
    els.ov.style.left = rect.left + 'px';
    els.ov.style.top = rect.top + 'px';
    els.ov.style.width = rect.width + 'px';
    els.ov.style.height = rect.height + 'px';
    els.ov.style.border = '3px solid ' + color;
    els.ov.style.background = color + '22';
    els.ov.style.boxShadow = '0 0 0 4px ' + color + '33';
    els.badge.style.display = msg.label ? 'block' : 'none';
    els.badge.textContent = msg.label || '';
    els.badge.style.background = color;
    els.badge.style.left = rect.left + 'px';
    els.badge.style.top = Math.max(4, rect.top - 28) + 'px';
  });
})();
</script>
"""


def _inject_iframe_helpers(html: str, base_url: str) -> str:
    cleaned = re.sub(
        r'<meta[^>]+http-equiv=["\']?content-security-policy["\']?[^>]*>',
        "",
        html,
        flags=re.IGNORECASE,
    )
    base_tag = f'<base href="{escape(base_url, quote=True)}" target="_blank">'
    if re.search(r"<head(?:\s[^>]*)?>", cleaned, flags=re.IGNORECASE):
        cleaned = re.sub(r"(<head(?:\s[^>]*)?>)", lambda m: m.group(1) + base_tag, cleaned, count=1, flags=re.IGNORECASE)
    else:
        cleaned = base_tag + cleaned
    if re.search(r"</body>", cleaned, flags=re.IGNORECASE):
        cleaned = re.sub(r"</body>", lambda _m: _HIGHLIGHT_BRIDGE_SCRIPT + "</body>", cleaned, count=1, flags=re.IGNORECASE)
    else:
        cleaned = cleaned + _HIGHLIGHT_BRIDGE_SCRIPT
    return cleaned


@router.get("/{analysis_id}/pages/render", response_class=HTMLResponse)
async def render_audited_page_iframe(
    analysis_id: str,
    url: Optional[str] = Query(default=None),
    user: UserIdentity = Depends(get_current_user),
):
    """Proxies an audited page's HTML for sandboxed iframe rendering with live section highlighting."""
    run = require_analysis(analysis_id, user)
    audit_url = str(getattr(run, "website_url", None) or (run.get("website_url") if isinstance(run, dict) else "") or "").strip()
    target_url = (url or audit_url).strip()
    if not target_url:
        raise HTTPException(status_code=400, detail="No URL available for this audit.")
    if not target_url.startswith(("http://", "https://")):
        target_url = "https://" + target_url
    audit_host = urlparse(audit_url if audit_url.startswith(("http://", "https://")) else f"https://{audit_url}").hostname or ""
    target_host = urlparse(target_url).hostname or ""
    if audit_host and target_host and not (target_host == audit_host or target_host.endswith("." + audit_host)):
        raise HTTPException(status_code=403, detail="Requested URL does not belong to the audited domain.")

    try:
        async with safe_async_client(timeout=10.0, follow_redirects=True) as client:
            resp = await client.get(
                target_url,
                headers={"User-Agent": "Mozilla/5.0 (compatible; DristikLiveInspector/1.0)"},
            )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Unable to load page for live iframe preview: {exc}") from exc
    if resp.status_code >= 400:
        raise HTTPException(status_code=502, detail=f"The website answered with HTTP {resp.status_code}.")
    if "html" not in resp.headers.get("content-type", "text/html").lower():
        raise HTTPException(status_code=415, detail="This address is not a web page.")

    return HTMLResponse(
        content=_inject_iframe_helpers(resp.text, str(resp.url)),
        headers={
            # The audited site's own scripts run in here. `sandbox` without allow-same-origin gives the
            # page an opaque origin, so they can never use the signed-in user's Dristik session, even
            # when this URL is opened directly in a tab.
            "Content-Security-Policy": "sandbox allow-scripts; frame-ancestors 'self'",
            "Referrer-Policy": "no-referrer",
            "Cache-Control": "private, max-age=120",
            "X-Content-Type-Options": "nosniff",
        },
    )
