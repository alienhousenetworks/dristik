"""Rate limits shared across API servers through Redis (app/core/security/abuse_guard.py).

Runs against a real Redis when DRISTIK_TEST_REDIS_URL is set (CI provides a redis service).
"""
from __future__ import annotations

import asyncio
import os
import uuid

import pytest

from app.core.security import abuse_guard
from app.core.security.abuse_guard import RedisSlidingWindowLimiter

REDIS_URL = os.getenv("DRISTIK_TEST_REDIS_URL", "").strip()
needs_redis = pytest.mark.skipif(not REDIS_URL, reason="DRISTIK_TEST_REDIS_URL not set")


@needs_redis
def test_two_servers_share_one_budget():
    async def scenario():
        prefix = f"test:{uuid.uuid4().hex}:"
        server_a = RedisSlidingWindowLimiter(REDIS_URL, prefix=prefix)
        server_b = RedisSlidingWindowLimiter(REDIS_URL, prefix=prefix)
        results = []
        for i in range(10):
            limiter = server_a if i % 2 == 0 else server_b
            results.append(await limiter.hit("auth_credentials:203.0.113.9", 6))
        other_client = await server_a.hit("auth_credentials:198.51.100.1", 6)
        return results, other_client

    results, other_client = asyncio.run(scenario())
    allowed = [ok for ok, _ in results]
    assert allowed == [True] * 6 + [False] * 4  # one budget across both servers, not six each
    assert all(retry >= 1 for ok, retry in results if not ok)
    assert other_client == (True, 0)


def test_redis_outage_falls_back_to_in_process_limits(monkeypatch):
    async def scenario():
        down = RedisSlidingWindowLimiter("redis://127.0.0.1:1/0")  # nothing listens on port 1
        first = await down.hit("k", 5)
        second = await down.hit("k", 5)  # backed off: no second timeout
        return first, second

    assert asyncio.run(scenario()) == (None, None)


def test_without_redis_url_the_guard_uses_process_memory(monkeypatch):
    monkeypatch.delenv("REDIS_URL", raising=False)
    monkeypatch.delenv("RATE_LIMIT_REDIS_URL", raising=False)
    assert abuse_guard.shared_limiter() is None
