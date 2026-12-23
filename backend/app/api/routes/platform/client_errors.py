"""Browser error reports: the frontend posts crashes here; staff read the recent list."""
from __future__ import annotations

import time
from collections import defaultdict, deque
from typing import Any, Deque, Dict, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from app.core.security.client_ip import client_ip
from app.identity.authorizer import UserIdentity
from app.identity.deps import get_current_user_optional, require_permission

router = APIRouter(prefix="/client-errors", tags=["Frontend Error Reporting"])

_WINDOW_S, _PER_IP = 600, 60
_seen: Dict[str, Deque[float]] = defaultdict(deque)


class ClientErrorIn(BaseModel):
    kind: Literal["render", "route", "error", "unhandledrejection"]
    message: str = Field(..., min_length=1, max_length=1000)
    stack: Optional[str] = Field(None, max_length=8000)
    component_stack: Optional[str] = Field(None, max_length=4000)
    url: str = Field("", max_length=500)
    release: Optional[str] = Field(None, max_length=80)


def _allow(ip: str) -> bool:
    now = time.monotonic()
    q = _seen[ip]
    while q and now - q[0] > _WINDOW_S:
        q.popleft()
    if len(q) >= _PER_IP:
        return False
    q.append(now)
    if len(_seen) > 10000:  # bound memory under a flood of distinct addresses
        _seen.clear()
    return True


@router.post("", status_code=202)
def report(body: ClientErrorIn, request: Request, user: Optional[UserIdentity] = Depends(get_current_user_optional)) -> Dict[str, Any]:
    """Accepts one error report. Works signed out too (login and signup pages can crash)."""
    from app.data_platform import client_errors

    # client_ip ignores X-Forwarded-For entries the caller wrote, which would otherwise dodge the limit.
    if not _allow(client_ip(request)):
        raise HTTPException(status_code=429, detail="Too many error reports.")
    url = body.url.split("?")[0].split("#")[0]  # never keep query strings: they can carry tokens
    fp = client_errors.record({**body.model_dump(), "url": url}, org_id=getattr(user, "org_id", None),
                              user_agent=request.headers.get("user-agent", ""))
    return {"accepted": True, "fingerprint": fp}


@router.get("")
def recent(limit: int = Query(100, ge=1, le=500), days: int = Query(7, ge=1, le=90),
           user: UserIdentity = Depends(require_permission("system:manage"))) -> Dict[str, Any]:
    """Recent frontend errors, newest first, one row per distinct error with its count (staff only)."""
    from app.data_platform import client_errors

    return {"errors": client_errors.recent(limit, days), "last_24h": client_errors.last_24h()}
