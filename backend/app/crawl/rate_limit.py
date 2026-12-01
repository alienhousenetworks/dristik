"""Adaptive request rate for bulk HTTP checks (light checks, link checks).

Starts at `start_rps`. Every `step_after` fast, healthy responses it adds 1 request/second
up to `max_rps`. A 429/503 or a timeout halves the rate (never below `min_rps`), and a
Retry-After header pauses all requests for that long (max 30 s). This keeps big audits
fast on sites that can take it and polite on sites that cannot.
"""
from __future__ import annotations

import asyncio
import time
from typing import Optional


class AdaptiveRateLimiter:
    def __init__(
        self,
        start_rps: float = 6.0,
        max_rps: float = 15.0,
        min_rps: float = 1.0,
        step_after: int = 20,
        slow_response_s: float = 1.5,
    ):
        self.min_rps = max(0.2, float(min_rps))
        self.max_rps = max(self.min_rps, float(max_rps))
        self.rps = min(self.max_rps, max(self.min_rps, float(start_rps)))
        self.step_after = max(1, int(step_after))
        self.slow_response_s = float(slow_response_s)
        self._healthy_streak = 0
        self._last = 0.0
        self._pause_until = 0.0
        self._lock = asyncio.Lock()
        self.peak_rps = self.rps
        self.backoffs = 0

    async def wait(self) -> None:
        async with self._lock:
            now = time.monotonic()
            if self._pause_until > now:
                await asyncio.sleep(self._pause_until - now)
                now = time.monotonic()
            gap = (1.0 / self.rps) - (now - self._last)
            if gap > 0:
                await asyncio.sleep(gap)
            self._last = time.monotonic()

    def report(self, status_code: Optional[int], elapsed_s: float = 0.0, retry_after: Optional[str] = None) -> None:
        throttled = status_code in (429, 503) or status_code is None
        if throttled:
            self.backoffs += 1
            self._healthy_streak = 0
            self.rps = max(self.min_rps, self.rps / 2.0)
            if retry_after:
                try:
                    self._pause_until = time.monotonic() + min(30.0, float(retry_after))
                except ValueError:
                    pass
            return
        if elapsed_s > self.slow_response_s:
            self._healthy_streak = 0
            return
        self._healthy_streak += 1
        if self._healthy_streak >= self.step_after and self.rps < self.max_rps:
            self.rps = min(self.max_rps, self.rps + 1.0)
            self.peak_rps = max(self.peak_rps, self.rps)
            self._healthy_streak = 0

    def stats(self) -> dict:
        return {"final_rps": round(self.rps, 2), "peak_rps": round(self.peak_rps, 2), "backoffs": self.backoffs}
