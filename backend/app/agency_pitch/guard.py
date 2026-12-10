"""Server-side restriction of pitch workspaces on the normal project routes.

While a pitch is ACTIVE its project can be read only through the features the pitch permits, and nothing can be
changed or run through the normal routes: analyses run only through the pitch API, which enforces the quotas.
Expired and purged pitch workspaces are closed. Converted pitches are ordinary projects. Authentication and
tenant checks still happen in the routes themselves; this guard only narrows what they allow.
"""
from __future__ import annotations

import json
import re
from typing import Any, Callable

PATH = re.compile(r"^/api(?:/v1)?/projects/([A-Za-z0-9_\-]+)(?:/([^/?]+))?")
READ = {"GET", "HEAD", "OPTIONS"}


def decide(method: str, path: str) -> tuple[int, str] | None:
    """None to allow; otherwise (status, message)."""
    m = PATH.match(path)
    if not m:
        return None
    from app.agency_pitch.service import pitch_for_project

    try:
        p = pitch_for_project(m.group(1))
    except Exception:  # noqa: BLE001 - a guard failure must not take the API down
        return None
    if not p or p["status"] == "CONVERTED":
        return None
    if p["status"] in ("EXPIRED", "PURGED"):
        return 410, "This pitch workspace has expired. Convert the prospect to a customer to continue working with it."
    seg = m.group(2) or ""
    if seg.endswith("-runs") or seg.startswith("workflows"):
        seg = "workflows"
    from app.agency_pitch.policy import allowed_segments

    if method.upper() not in READ:
        return 403, "Pitch workspaces are read-only here: run analyses from Agency → Prospect Manager, where the pitch quotas apply."
    if seg not in allowed_segments(p["capabilities"]):
        return 403, "This feature is not included in this pitch workspace."
    return None


class PitchGuard:
    def __init__(self, app: Callable[..., Any]):
        self.app = app

    async def __call__(self, scope: dict, receive: Callable[..., Any], send: Callable[..., Any]) -> None:
        if scope.get("type") == "http" and "/projects/" in scope.get("path", ""):
            verdict = decide(scope.get("method", "GET"), scope["path"])
            if verdict:
                status, msg = verdict
                body = json.dumps({"detail": msg, "code": "PITCH_WORKSPACE_RESTRICTED"}).encode()
                await send({"type": "http.response.start", "status": status,
                            "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
                await send({"type": "http.response.body", "body": body})
                return
        await self.app(scope, receive, send)
