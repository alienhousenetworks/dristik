"""Real Event-Driven Conversion Funnel Engine.

Computes step conversion, abandonment, time-between-steps, and segment breakdowns
strictly from CROBehavioralEvent records (zero fabricated numbers).
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from statistics import median
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from app.cro.event_store import CROBehavioralEvent, CROEventStore


class FunnelStepMetrics(BaseModel):
    step_index: int
    event_name: str
    sessions: int
    conversion_from_previous: Optional[float] = None
    conversion_from_start: Optional[float] = None
    abandonment_rate: Optional[float] = None
    median_seconds_from_previous: Optional[float] = None


class FunnelAnalysisResult(BaseModel):
    domain: str
    status: str  # MEASURED | INSUFFICIENT_DATA | NOT_MEASURED
    data_source: str
    min_sessions_required: int = 0
    note: Optional[str] = None
    total_sessions_entered: int = 0
    overall_conversion_rate: Optional[float] = None
    steps: List[FunnelStepMetrics] = Field(default_factory=list)
    segment_filter: Dict[str, Optional[str]] = Field(default_factory=dict)


def _parse_ts(ts: str) -> float:
    return datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()


# Below this many sessions entering step 1, rates are reported as counts with INSUFFICIENT_DATA:
# at n < 30, one session moves a conversion rate by more than 3 points.
MIN_FUNNEL_SESSIONS = 30


class CROFunnelEngine:
    def __init__(self, event_store: Optional[CROEventStore] = None):
        self.event_store = event_store or CROEventStore()

    def compute_funnel(
        self,
        *,
        tenant_id: str,
        domain: str,
        step_events: List[str],
        device_type: Optional[str] = None,
        utm_source: Optional[str] = None,
    ) -> FunnelAnalysisResult:
        if not step_events:
            return FunnelAnalysisResult(domain=domain, status="NOT_MEASURED", data_source=self.event_store.backend_name)

        events = self.event_store.query_events(
            tenant_id,
            domain,
            event_names=step_events,
            device_type=device_type,
            utm_source=utm_source,
        )
        if not events:
            return FunnelAnalysisResult(
                domain=domain,
                status="NOT_MEASURED",
                data_source=self.event_store.backend_name,
                segment_filter={"device_type": device_type, "utm_source": utm_source},
            )

        by_session: Dict[str, List[CROBehavioralEvent]] = defaultdict(list)
        for ev in events:
            by_session[ev.session_id].append(ev)

        step_counts = [0] * len(step_events)
        step_deltas: List[List[float]] = [[] for _ in step_events]

        for sess_events in by_session.values():
            sess_events.sort(key=lambda e: e.occurred_at)
            step_idx = 0
            prev_ts: Optional[float] = None
            for ev in sess_events:
                if step_idx < len(step_events) and ev.event_name == step_events[step_idx]:
                    cur_ts = _parse_ts(ev.occurred_at)
                    step_counts[step_idx] += 1
                    if prev_ts is not None and cur_ts >= prev_ts:
                        step_deltas[step_idx].append(cur_ts - prev_ts)
                    prev_ts = cur_ts
                    step_idx += 1

        entered = step_counts[0]
        metrics: List[FunnelStepMetrics] = []
        for idx, name in enumerate(step_events):
            cnt = step_counts[idx]
            prev_cnt = step_counts[idx - 1] if idx > 0 else cnt
            conv_prev = round(cnt / prev_cnt, 4) if prev_cnt > 0 else None
            conv_start = round(cnt / entered, 4) if entered > 0 else None
            abandon = round(1.0 - conv_prev, 4) if conv_prev is not None and idx > 0 else 0.0
            med_sec = round(median(step_deltas[idx]), 2) if step_deltas[idx] else None
            metrics.append(
                FunnelStepMetrics(
                    step_index=idx,
                    event_name=name,
                    sessions=cnt,
                    conversion_from_previous=conv_prev if idx > 0 else 1.0,
                    conversion_from_start=conv_start,
                    abandonment_rate=abandon,
                    median_seconds_from_previous=med_sec,
                )
            )

        overall = round(step_counts[-1] / entered, 4) if entered > 0 else None
        if entered <= 0:
            status, note = "NOT_MEASURED", None
        elif entered < MIN_FUNNEL_SESSIONS:
            status = "INSUFFICIENT_DATA"
            note = (f"Only {entered} session(s) entered the funnel; at least {MIN_FUNNEL_SESSIONS} are needed before "
                    "conversion and abandonment rates mean anything. Counts are observed; rates are indicative only.")
        else:
            status, note = "MEASURED", None
        return FunnelAnalysisResult(
            domain=domain,
            status=status,
            note=note,
            min_sessions_required=MIN_FUNNEL_SESSIONS,
            data_source=self.event_store.backend_name,
            total_sessions_entered=entered,
            overall_conversion_rate=overall,
            steps=metrics,
            segment_filter={"device_type": device_type, "utm_source": utm_source},
        )
