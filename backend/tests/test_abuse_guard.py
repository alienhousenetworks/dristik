"""API-wide rate limits: login is tight, machine ingest is exempt, proxies are trusted only as configured."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request

from app.core.security import abuse_guard


@pytest.fixture(autouse=True)
def enabled(monkeypatch):
    monkeypatch.setenv("RATE_LIMIT_ENABLED", "true")
    abuse_guard.limiter.reset()
    yield
    abuse_guard.limiter.reset()


def test_rule_matching():
    assert abuse_guard.match_rule("POST", "/api/v1/auth/login")[0] == "auth_credentials"
    assert abuse_guard.match_rule("POST", "/api/auth/login")[0] == "auth_credentials"
    assert abuse_guard.match_rule("POST", "/api/v1/tools/ai-crawler-checker")[0] == "public_tools"
    assert abuse_guard.match_rule("GET", "/api/v1/projects")[0] == "api_default"
    assert abuse_guard.match_rule("POST", "/api/v1/analytics/collect") is None
    assert abuse_guard.match_rule("GET", "/health") is None


def test_login_brute_force_gets_429():
    from app.main import app

    c = TestClient(app)
    codes = [c.post("/api/v1/auth/login", json={"email": "nobody@example.com", "password": "wrong"}).status_code
             for _ in range(12)]
    assert 429 not in codes[:10]
    assert codes[-1] == 429
    r = c.post("/api/v1/auth/login", json={"email": "nobody@example.com", "password": "wrong"})
    assert r.status_code == 429 and int(r.headers["Retry-After"]) >= 1


def test_window_slides():
    lim = abuse_guard.SlidingWindowLimiter()
    assert all(lim.hit("k", 2, now=t)[0] for t in (0.0, 1.0))
    assert lim.hit("k", 2, now=2.0)[0] is False
    assert lim.hit("k", 2, now=61.0)[0] is True


def _req(xff: str, peer: str = "10.0.0.2") -> Request:
    return Request({"type": "http", "headers": [(b"x-forwarded-for", xff.encode())], "client": (peer, 1234)})


def test_client_ip_trusts_only_configured_hops(monkeypatch):
    from app.core.config import settings
    from app.core.security.client_ip import client_ip

    monkeypatch.setattr(settings, "TRUSTED_PROXY_HOPS", 0)
    assert client_ip(_req("1.2.3.4")) == "10.0.0.2"
    monkeypatch.setattr(settings, "TRUSTED_PROXY_HOPS", 1)
    # nginx appends the real peer; anything to its left was written by the client.
    assert client_ip(_req("6.6.6.6, 203.0.113.9")) == "203.0.113.9"
    assert client_ip(_req("203.0.113.9")) == "203.0.113.9"
    # Straight from the internet: headers are ignored.
    assert client_ip(_req("1.1.1.1", peer="8.8.4.4")) == "8.8.4.4"
