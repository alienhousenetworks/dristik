"""Normalized Session Replay Engine (PostHog / Clarity deep-links + frustration signals)."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class NormalizedReplaySession(BaseModel):
    session_id: str
    provider: str
    landing_page: str
    replay_url: Optional[str] = None
    duration_seconds: Optional[float] = None
    frustration_signals: List[str] = Field(default_factory=list)
    converted: Optional[bool] = None


class CROReplayEngine:
    @staticmethod
    def normalize_posthog_recordings(
        recordings: List[Dict[str, Any]],
        *,
        project_url: str = "",
    ) -> List[NormalizedReplaySession]:
        out: List[NormalizedReplaySession] = []
        base = project_url.rstrip("/")
        for rec in recordings:
            sid = str(rec.get("id") or rec.get("session_id") or "")
            if not sid:
                continue
            signals: List[str] = []
            if rec.get("console_error_count", 0) > 0:
                signals.append("console_errors")
            if rec.get("rage_click_count", 0) > 0:
                signals.append("rage_clicks")
            out.append(
                NormalizedReplaySession(
                    session_id=sid,
                    provider="posthog",
                    landing_page=str(rec.get("start_url") or "/"),
                    replay_url=f"{base}/replay/{sid}" if base else None,
                    duration_seconds=rec.get("recording_duration"),
                    frustration_signals=signals,
                )
            )
        return out
