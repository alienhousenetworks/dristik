"""Every response carries X-Request-ID; JSON logs include it; 500s return it without internals."""
from __future__ import annotations

import json
import logging

from fastapi.testclient import TestClient


def test_request_id_generated_and_propagated():
    from app.main import app

    c = TestClient(app)
    r = c.get("/health")
    assert len(r.headers["x-request-id"]) == 32
    r = c.get("/health", headers={"X-Request-ID": "proxy-abc-12345"})
    assert r.headers["x-request-id"] == "proxy-abc-12345"
    r = c.get("/health", headers={"X-Request-ID": "bad id\nwith newline"})
    assert r.headers["x-request-id"] != "bad id\nwith newline"


def test_json_formatter_includes_request_id():
    from app.logging_config import JsonFormatter, RequestIdFilter, request_id_var

    token = request_id_var.set("rid-123456789")
    try:
        rec = logging.LogRecord("x", logging.INFO, __file__, 1, "hello %s", ("world",), None)
        RequestIdFilter().filter(rec)
        out = json.loads(JsonFormatter().format(rec))
    finally:
        request_id_var.reset(token)
    assert out["msg"] == "hello world" and out["request_id"] == "rid-123456789" and out["level"] == "INFO"


def test_unhandled_error_returns_request_id_not_traceback():
    from app.main import app

    @app.get("/__boom_test")
    async def boom():
        raise RuntimeError("secret internal detail")

    r = TestClient(app, raise_server_exceptions=False).get("/__boom_test")
    assert r.status_code == 500
    body = r.json()
    assert body["detail"] == "Internal server error." and body["request_id"] == r.headers["x-request-id"]
    assert "secret" not in r.text
