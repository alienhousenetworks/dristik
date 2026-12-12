"""Request ids and access logs for every HTTP request (pure ASGI, so streaming responses are untouched).

The id comes from a well-formed incoming ``X-Request-ID`` (so a proxy's id is kept) or is generated.
It is set on the logging context, returned as ``X-Request-ID``, and included in 500 responses so a
customer's error report can be matched to the server log line.
"""
from __future__ import annotations

import logging
import re
import time
import uuid

from app.logging_config import request_id_var

logger = logging.getLogger("dristik.access")
_VALID = re.compile(r"^[A-Za-z0-9._:-]{8,64}$")
_QUIET = ("/health", "/health/ready")


class RequestContextMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        incoming = ""
        for name, value in scope.get("headers") or []:
            if name == b"x-request-id":
                incoming = value.decode("latin-1").strip()
                break
        rid = incoming if _VALID.match(incoming or "") else uuid.uuid4().hex
        token = request_id_var.set(rid)
        start = time.perf_counter()
        status = {"code": 500}

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                status["code"] = message["status"]
                headers = [(k, v) for k, v in message.get("headers", []) if k.lower() != b"x-request-id"]
                headers.append((b"x-request-id", rid.encode("latin-1")))
                message = {**message, "headers": headers}
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            path = scope.get("path", "")
            if path not in _QUIET:
                logger.info("%s %s %s %.0fms", scope.get("method"), path, status["code"],
                            (time.perf_counter() - start) * 1000,
                            extra={"http_method": scope.get("method"), "path": path, "status": status["code"],
                                   "duration_ms": round((time.perf_counter() - start) * 1000, 1)})
            request_id_var.reset(token)
