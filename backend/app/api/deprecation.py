"""Retirement headers for API routes that are kept working during a sunset window.

A retired route keeps answering until its sunset date so existing API-key clients have time to move.
Each response carries `Deprecation` (RFC 9745), `Sunset` (RFC 8594) and a `Link` to the replacement
(rel="successor-version"). The route is also marked `deprecated` in the OpenAPI schema.
"""
from __future__ import annotations

from datetime import datetime, timezone
from email.utils import format_datetime

from fastapi import Response

# One sunset date for the routes retired in the 2026-12-21 route-decision pass.
SUNSET_2027_Q1 = datetime(2027, 3, 31, tzinfo=timezone.utc)
DEPRECATED_ON = datetime(2026, 12, 21, tzinfo=timezone.utc)


def retired(successor: str, sunset: datetime = SUNSET_2027_Q1):
    """FastAPI dependency that stamps retirement headers pointing at `successor`."""

    def _stamp(response: Response) -> None:
        response.headers["Deprecation"] = f"@{int(DEPRECATED_ON.timestamp())}"
        response.headers["Sunset"] = format_datetime(sunset, usegmt=True)
        response.headers["Link"] = f'<{successor}>; rel="successor-version"'

    return _stamp
