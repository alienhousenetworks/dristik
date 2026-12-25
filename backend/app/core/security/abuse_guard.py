"""Per-client request limits for the whole API, tighter on login and public endpoints.

Limits are sliding one-minute windows per (rule, client IP). With ``REDIS_URL`` (or
``RATE_LIMIT_REDIS_URL``) set, the windows live in Redis and every API server shares one budget per
client. Without Redis they are held in this process, so each process enforces its own share; set
``RATE_LIMIT_SCALE`` below 1.0 to divide the budget. If Redis is unreachable the guard falls back to
the in-process limiter rather than refusing or waving through all traffic.
Rules are matched by path prefix after the ``/api/v1`` or ``/api`` mount; the first match wins.
Requests over the limit get ``429`` with ``Retry-After``.
"""
from __future__ import annotations

import logging
import os
import threading
import time
import uuid
from collections import deque
from typing import Deque, Dict, List, Optional, Tuple

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from app.core.security.client_ip import client_ip

# (name, methods or None for all, path prefixes, requests per minute)
RULES: List[Tuple[str, Optional[frozenset], Tuple[str, ...], int]] = [
    ("auth_credentials", frozenset({"POST"}), ("/auth/login", "/auth/signup", "/auth/forgot-password",
                                               "/auth/reset-password", "/auth/verify-email",
                                               "/auth/resend-verification", "/auth/accept-invite"), 10),
    # Signed-in endpoints that check a password or a six-digit code.
    ("auth_recheck", frozenset({"POST"}), ("/auth/2fa/", "/auth/delete-account"), 20),
    ("contact", frozenset({"POST"}), ("/contact",), 10),
    ("oauth_token", frozenset({"POST"}), ("/oauth2/token", "/oauth2/register", "/oauth2/revoke"), 30),
    ("credential_check", frozenset({"POST"}), ("/ai-connections/validate", "/connect/ai-connections/validate"), 20),
    ("public_tools", None, ("/tools/", "/public/"), 30),
    ("payments_public", frozenset({"POST"}), ("/payments/verify-payment",), 20),
    ("portal", frozenset({"POST"}), ("/agency-desk/portal/",), 20),
    ("api_default", None, ("/",), 1200),
]

# Machine traffic that already carries its own limits or credentials and may legitimately burst.
EXEMPT_PREFIXES = ("/analytics/collect", "/enterprise/ingest/", "/telemetry/", "/connectors/webhooks/",
                   "/payments/webhooks/", "/scim/v2/", "/axp/edge/")

# Heavy compute / fan-out endpoints capped tighter than api_default.
HEAVY_PATH_MARKERS = ("/local/geogrid", "/deck", "/audit-book", "/pdf")
HEAVY_LIMIT_PER_MIN = 30

_WINDOW = 60.0
_MAX_KEYS = 100_000


def _strip_mount(path: str) -> Optional[str]:
    for mount in ("/api/v1", "/api"):
        if path == mount or path.startswith(mount + "/"):
            return path[len(mount):] or "/"
    return None


class SlidingWindowLimiter:
    def __init__(self) -> None:
        self._hits: Dict[str, Deque[float]] = {}
        self._lock = threading.Lock()

    def hit(self, key: str, limit: int, now: Optional[float] = None) -> Tuple[bool, int]:
        """Record a request. Returns (allowed, seconds until a slot frees)."""
        t = time.monotonic() if now is None else now
        with self._lock:
            if len(self._hits) >= _MAX_KEYS:
                self._prune(t)
            q = self._hits.setdefault(key, deque())
            while q and t - q[0] >= _WINDOW:
                q.popleft()
            if len(q) >= limit:
                return False, max(1, int(_WINDOW - (t - q[0])) + 1)
            q.append(t)
            return True, 0

    def _prune(self, t: float) -> None:
        for k in [k for k, q in self._hits.items() if not q or t - q[-1] >= _WINDOW]:
            del self._hits[k]
        if len(self._hits) >= _MAX_KEYS:
            self._hits.clear()

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


limiter = SlidingWindowLimiter()

logger = logging.getLogger("dristik.abuse_guard")

# Atomic sliding window in one sorted set per key: drop expired hits, count, add if under the limit.
_REDIS_WINDOW_LUA = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
redis.call('ZREMRANGEBYSCORE', key, '-inf', now - window)
if redis.call('ZCARD', key) >= limit then
  local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
  local retry = window - (now - tonumber(oldest[2]))
  return {0, math.ceil(retry)}
end
redis.call('ZADD', key, now, ARGV[4])
redis.call('PEXPIRE', key, math.ceil(window * 1000))
return {1, 0}
"""


class RedisSlidingWindowLimiter:
    """The same sliding window as SlidingWindowLimiter, shared by every server through Redis."""

    def __init__(self, url: str, prefix: str = "dristik:rl:") -> None:
        import redis.asyncio as aioredis

        self._client = aioredis.from_url(url, socket_timeout=0.25, socket_connect_timeout=0.25)
        self._script = self._client.register_script(_REDIS_WINDOW_LUA)
        self._prefix = prefix
        self._down_until = 0.0

    async def hit(self, key: str, limit: int) -> Optional[Tuple[bool, int]]:
        """Returns (allowed, retry seconds), or None when Redis is unavailable."""
        if time.monotonic() < self._down_until:
            return None
        try:
            allowed, retry = await self._script(
                keys=[self._prefix + key],
                args=[time.time(), _WINDOW, limit, uuid.uuid4().hex],
            )
            return bool(int(allowed)), max(1, int(retry)) if not int(allowed) else 0
        except Exception as exc:
            # Back off for 10 seconds so a Redis outage costs one timeout, not one per request.
            self._down_until = time.monotonic() + 10.0
            logger.warning("Shared rate limiter unavailable, using in-process limits: %s", type(exc).__name__)
            return None


_shared: Optional[RedisSlidingWindowLimiter] = None
_shared_url: Optional[str] = None


def shared_limiter() -> Optional[RedisSlidingWindowLimiter]:
    global _shared, _shared_url
    url = (os.getenv("RATE_LIMIT_REDIS_URL") or os.getenv("REDIS_URL") or "").strip()
    if not url:
        return None
    if _shared is None or _shared_url != url:
        try:
            _shared, _shared_url = RedisSlidingWindowLimiter(url), url
        except Exception as exc:
            logger.warning("Shared rate limiter could not start: %s", exc)
            return None
    return _shared


def _scale() -> float:
    try:
        return max(0.01, float(os.getenv("RATE_LIMIT_SCALE", "1") or 1))
    except ValueError:
        return 1.0


def match_rule(method: str, path: str) -> Optional[Tuple[str, int]]:
    sub = _strip_mount(path)
    if sub is None or any(sub.startswith(p) for p in EXEMPT_PREFIXES):
        return None
    for name, methods, prefixes, per_min in RULES:
        if name == "api_default" and any(
            sub.startswith(m) or sub.endswith(m) or f"{m}/" in sub for m in HEAVY_PATH_MARKERS
        ):
            return "heavy_compute", max(1, int(HEAVY_LIMIT_PER_MIN * _scale()))
        if methods is not None and method not in methods:
            continue
        if any(sub.startswith(p) for p in prefixes):
            return name, max(1, int(per_min * _scale()))
    return None


class AbuseGuardMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        if os.getenv("RATE_LIMIT_ENABLED", "true").lower() in ("0", "false", "no", "off") or request.method == "OPTIONS":
            return await call_next(request)
        rule = match_rule(request.method, request.url.path)
        if rule is None:
            return await call_next(request)
        name, limit = rule
        key = f"{name}:{client_ip(request)}"
        shared = shared_limiter()
        result = await shared.hit(key, limit) if shared is not None else None
        ok, retry = result if result is not None else limiter.hit(key, limit)
        if not ok:
            return JSONResponse(
                status_code=429,
                content={"detail": "Too many requests. Please wait and try again.", "limit": name},
                headers={"Retry-After": str(retry)},
            )
        return await call_next(request)
