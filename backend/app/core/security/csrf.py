"""Cross-site request forgery guard for cookie-authenticated, state-changing API calls.

SameSite=Lax cookies already stop most cross-site POSTs, but not same-site subdomains or
top-level form posts in every browser. This adds the OWASP "verify origin" defence:

* Only POST/PUT/PATCH/DELETE under the API mounts, and only when the session cookie is sent.
  Bearer-token, API-key, webhook and SDK calls carry no session cookie and are unaffected.
* ``Origin`` (or, if absent, ``Referer``) must be this API's own origin or an allowed frontend
  origin. ``Origin: null`` is refused. A request with neither header comes from a non-browser
  client (browsers send ``Origin`` on every cross-origin POST) and is allowed.
"""
from __future__ import annotations

from typing import Iterable, Optional
from urllib.parse import urlsplit

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from app.identity.security import SESSION_COOKIE

UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
# The IdP posts SAML responses cross-site by design; they are authenticated by XML signature and the
# browser-bound request id, not by origin.
EXEMPT_SUFFIXES = ("/acs",)
EXEMPT_PREFIXES = ("/api/v1/auth/saml/", "/api/auth/saml/")


def _origin_of(value: str) -> Optional[str]:
    try:
        parts = urlsplit(value)
    except ValueError:
        return None
    if not parts.scheme or not parts.netloc:
        return None
    return f"{parts.scheme.lower()}://{parts.netloc.lower()}"


class CSRFOriginMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, allowed_origins: Iterable[str] = ()):
        super().__init__(app)
        self._allowed = {o.rstrip("/").lower() for o in allowed_origins if o}

    def _request_hosts(self, request: Request) -> set:
        hosts = set()
        for header in ("host", "x-forwarded-host"):
            raw = request.headers.get(header)
            if raw:
                hosts.add(raw.split(",")[0].strip().lower())
        return hosts

    def _is_allowed(self, origin: str, request: Request) -> bool:
        if origin in self._allowed:
            return True
        # Same origin as the API itself (served through the frontend proxy or directly).
        return urlsplit(origin).netloc in self._request_hosts(request)

    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        exempt = path.startswith(EXEMPT_PREFIXES) and path.endswith(EXEMPT_SUFFIXES)
        if (request.method in UNSAFE_METHODS and not exempt and (path.startswith("/api/") or path == "/api")
                and request.cookies.get(SESSION_COOKIE)):
            raw_origin = request.headers.get("origin")
            if raw_origin is not None:
                origin = None if raw_origin.strip().lower() == "null" else _origin_of(raw_origin)
            else:
                referer = request.headers.get("referer")
                origin = _origin_of(referer) if referer else ""
            if origin is None or (origin and not self._is_allowed(origin, request)):
                return JSONResponse(status_code=403, content={
                    "detail": "Cross-site request refused. Reload the app and try again."})
        return await call_next(request)
