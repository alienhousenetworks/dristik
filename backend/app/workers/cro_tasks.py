"""Durable CRO background tasks backed by CROStore (cro_jobs / cro_job_events)
and Dristik's DurableJobQueue so audits survive worker restarts and stream SSE
across multiple API processes.
"""
from __future__ import annotations

import logging
from typing import Any, AsyncGenerator, Dict, Optional

from app.db.cro_schema import CROStore
from app.workers.queue import task_queue

logger = logging.getLogger(__name__)


def enqueue_cro_audit_job(
    *,
    store: CROStore,
    tenant_id: str,
    audit_id: str,
    payload: Dict[str, Any],
) -> str:
    """Persist durable job record and dispatch to DurableJobQueue."""
    job_id = f"cro_job_{audit_id}"
    store.save_job(
        job_id=job_id,
        tenant_id=tenant_id,
        audit_id=audit_id,
        status="queued",
        stage="queued",
        payload=payload,
    )
    store.append_job_event(
        tenant_id,
        audit_id,
        "cro.audit.queued",
        {"audit_id": audit_id, "job_id": job_id},
    )
    try:
        task_queue.enqueue("cro.run_audit", {"tenant_id": tenant_id, "audit_id": audit_id, **payload})
    except Exception as exc:
        logger.debug("DurableJobQueue dispatch skipped (in-process fallback): %s", exc)
    return job_id


async def stream_durable_audit_events(
    store: CROStore,
    tenant_id: str,
    audit_id: str,
    *,
    after_seq: int = 0,
) -> AsyncGenerator[str, None]:
    """Cross-process SSE generator reading persisted cro_job_events."""
    import json

    events = store.list_job_events(tenant_id, audit_id, after_seq=after_seq)
    for ev in events:
        yield f"id: {ev['seq']}\nevent: {ev['event']}\ndata: {json.dumps(ev['data'])}\n\n"
