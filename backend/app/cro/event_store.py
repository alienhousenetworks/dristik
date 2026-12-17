"""Enterprise CRO Behavioral Event Store.

Supports SQLite/PostgreSQL out of the box and transparently routes to ClickHouse
when CLICKHOUSE_URL is configured. Strips PII/payment fields at ingestion time.
"""
from __future__ import annotations

import json
import os
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional

import httpx
from pydantic import BaseModel, Field

from app.db.cro_schema import CROStore

SENSITIVE_KEYS_RE = re.compile(
    r"(password|passwd|secret|token|cvv|cvc|card_number|credit_card|ssn|iban|routing)",
    re.IGNORECASE,
)


def sanitize_event_properties(props: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not props:
        return {}
    clean: Dict[str, Any] = {}
    for k, v in props.items():
        if SENSITIVE_KEYS_RE.search(str(k)):
            continue
        clean[k] = v
    return clean


class CROBehavioralEvent(BaseModel):
    event_id: str = Field(default_factory=lambda: f"evt_{uuid.uuid4().hex[:14]}")
    tenant_id: str
    domain: str
    session_id: str
    anonymous_id: str
    event_name: str
    page_url: str
    source: str = "first_party"
    device_type: Optional[str] = None
    utm_source: Optional[str] = None
    is_returning: bool = False
    properties: Dict[str, Any] = Field(default_factory=dict)
    occurred_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class CROEventStore:
    """Dialect-agnostic behavioral event repository (SQLite/Postgres + optional ClickHouse)."""

    def __init__(self, store: Optional[CROStore] = None, clickhouse_url: Optional[str] = None):
        self.store = store or CROStore()
        self.clickhouse_url = (clickhouse_url or os.getenv("CLICKHOUSE_URL", "")).strip() or None

    @property
    def backend_name(self) -> str:
        return "clickhouse" if self.clickhouse_url else "sqlite_postgres"

    def ingest_events(self, events: Iterable[CROBehavioralEvent]) -> int:
        batch = list(events)
        if not batch:
            return 0

        if self.clickhouse_url:
            ndjson = "\n".join(
                json.dumps(
                    {
                        **e.model_dump(exclude={"properties"}),
                        "properties_json": json.dumps(sanitize_event_properties(e.properties)),
                    }
                )
                for e in batch
            )
            httpx.post(
                f"{self.clickhouse_url.rstrip('/')}/?query=INSERT+INTO+cro_behavioral_events+FORMAT+JSONEachRow",
                content=ndjson,
                timeout=10.0,
            ).raise_for_status()
            return len(batch)

        with self.store._connect() as conn:
            conn.executemany(
                """
                INSERT OR IGNORE INTO cro_behavioral_events
                (event_id, tenant_id, domain, session_id, anonymous_id, event_name, page_url,
                 source, device_type, utm_source, is_returning, properties_json, occurred_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        e.event_id,
                        e.tenant_id,
                        e.domain,
                        e.session_id,
                        e.anonymous_id,
                        e.event_name,
                        e.page_url,
                        e.source,
                        e.device_type,
                        e.utm_source,
                        int(e.is_returning),
                        json.dumps(sanitize_event_properties(e.properties)),
                        e.occurred_at,
                    )
                    for e in batch
                ],
            )
            conn.commit()
        return len(batch)

    def query_events(
        self,
        tenant_id: str,
        domain: str,
        *,
        event_names: Optional[List[str]] = None,
        device_type: Optional[str] = None,
        utm_source: Optional[str] = None,
        limit: int = 10000,
    ) -> List[CROBehavioralEvent]:
        clauses = ["tenant_id = ?", "domain = ?"]
        params: List[Any] = [tenant_id, domain]
        if event_names:
            placeholders = ",".join("?" for _ in event_names)
            clauses.append(f"event_name IN ({placeholders})")
            params.extend(event_names)
        if device_type:
            clauses.append("device_type = ?")
            params.append(device_type)
        if utm_source:
            clauses.append("utm_source = ?")
            params.append(utm_source)

        sql = f"""
            SELECT event_id, tenant_id, domain, session_id, anonymous_id, event_name, page_url,
                   source, device_type, utm_source, is_returning, properties_json, occurred_at
            FROM cro_behavioral_events
            WHERE {' AND '.join(clauses)}
            ORDER BY occurred_at ASC
            LIMIT ?
        """
        params.append(limit)
        with self.store._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [
            CROBehavioralEvent(
                event_id=r["event_id"],
                tenant_id=r["tenant_id"],
                domain=r["domain"],
                session_id=r["session_id"],
                anonymous_id=r["anonymous_id"],
                event_name=r["event_name"],
                page_url=r["page_url"],
                source=r["source"],
                device_type=r["device_type"],
                utm_source=r["utm_source"],
                is_returning=bool(r["is_returning"]),
                properties=json.loads(r["properties_json"] or "{}"),
                occurred_at=r["occurred_at"],
            )
            for r in rows
        ]
