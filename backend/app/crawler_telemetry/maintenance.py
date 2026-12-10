"""Hourly crawler-telemetry jobs: pull CloudFront logs from S3, evaluate alerts, apply retention."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict

from app.crawler_telemetry import alerts, s3, store


def retention() -> Dict[str, int]:
    """Delete events past their retention and raw log files past theirs (the delivery record is kept)."""
    now = datetime.now(timezone.utc)
    out = {"events": 0, "raw_files": 0}
    for org, pid in store.active_projects():
        st = store.settings(org, pid)
        out["events"] += store.purge(org, pid, (now - timedelta(days=int(st["event_retention_days"]))).isoformat(),
                                     (now - timedelta(days=1)).isoformat(), (now - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M"))["events"]
        for b in store.expired_raw(org, pid, now.isoformat()):
            try:
                Path(b["raw_path"]).unlink(missing_ok=True)
            except OSError:
                continue
            store.update_batch(b["batch_id"], raw_path=None)
            out["raw_files"] += 1
    return out


async def run_hourly() -> Dict[str, object]:
    import asyncio

    pulled = await s3.pull_all()
    evaluated = await asyncio.to_thread(alerts.evaluate_all)
    kept = await asyncio.to_thread(retention)
    return {"s3": pulled, "alerts": evaluated, "retention": kept}
