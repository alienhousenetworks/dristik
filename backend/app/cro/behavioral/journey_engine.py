"""Real Session-Path Journey Graph Engine (distinct from crawl-time link graphs)."""
from __future__ import annotations

from collections import Counter, defaultdict
from typing import Dict, List, Optional, Tuple

from pydantic import BaseModel, Field

from app.cro.event_store import CROBehavioralEvent, CROEventStore


class JourneyTransition(BaseModel):
    from_url: str
    to_url: str
    sessions: int


class SessionJourneyGraph(BaseModel):
    domain: str
    status: str  # MEASURED | NOT_MEASURED
    total_sessions: int = 0
    transitions: List[JourneyTransition] = Field(default_factory=list)


class CROJourneyEngine:
    def __init__(self, event_store: Optional[CROEventStore] = None):
        self.event_store = event_store or CROEventStore()

    def build_session_graph(self, *, tenant_id: str, domain: str, limit: int = 50) -> SessionJourneyGraph:
        events = self.event_store.query_events(tenant_id, domain, event_names=["page_view"])
        if not events:
            return SessionJourneyGraph(domain=domain, status="NOT_MEASURED")

        by_session: Dict[str, List[CROBehavioralEvent]] = defaultdict(list)
        for ev in events:
            by_session[ev.session_id].append(ev)

        edge_counts: Counter[Tuple[str, str]] = Counter()
        for sess_events in by_session.values():
            sess_events.sort(key=lambda e: e.occurred_at)
            urls = [e.page_url for e in sess_events]
            for a, b in zip(urls, urls[1:]):
                if a != b:
                    edge_counts[(a, b)] += 1

        transitions = [
            JourneyTransition(from_url=a, to_url=b, sessions=cnt)
            for (a, b), cnt in edge_counts.most_common(limit)
        ]
        return SessionJourneyGraph(
            domain=domain,
            status="MEASURED",
            total_sessions=len(by_session),
            transitions=transitions,
        )
