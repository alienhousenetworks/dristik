"""Periodic work for integrations, run once a minute by the worker scheduler.

* due syncs and back-off retries (next_sync_at), one connection at a time per tick to respect provider limits
* access-token refresh ten minutes before expiry
* sign-ins abandoned for 30 minutes (AUTHENTICATING) are marked FAILED so the status never sits in limbo
* alert evaluation every 15 minutes, deliveries every minute, scheduled reports, monday.com workflow sync
"""
from __future__ import annotations

import logging
import time
from typing import Any, Dict

from app.enterprise_integrations import alerts, framework, store
from app.enterprise_integrations.framework import Status

logger = logging.getLogger(__name__)
MAX_SYNCS_PER_TICK = 5
_last_eval = 0.0
_last_prune = 0.0
USAGE_DAYS = 35  # the usage page shows 30


async def tick() -> Dict[str, Any]:
    global _last_eval, _last_prune
    out: Dict[str, Any] = {"synced": 0, "refreshed": 0, "expired_signins": 0}
    now = store.now()
    stale = store.select("SELECT connection_id FROM ig_connections WHERE status=? AND updated_at<?",
                         (Status.AUTHENTICATING.value, store.later(minutes=-30)))
    for c in stale:
        framework._set(c["connection_id"], status=Status.FAILED.value, stage="AUTHENTICATE",
                       status_reason="The provider sign-in was not completed within 30 minutes. Start it again.")
        out["expired_signins"] += 1
    for c in store.select("SELECT connection_id FROM ig_connections WHERE status=? AND updated_at<?",
                          (Status.VALIDATING.value, store.later(minutes=-30))):
        framework._set(c["connection_id"], status=Status.UNMEASURED.value, stage="MONITOR",
                       status_reason="The connection check was interrupted. Verify the connection again.")
    for c in store.select("SELECT org_id, connection_id FROM ig_connections WHERE status IN (?,?) AND token_expires_at IS NOT NULL "
                          "AND token_expires_at<? AND credentials_enc IS NOT NULL LIMIT 20",
                          (Status.OPERATIONAL.value, Status.DEGRADED.value, store.later(minutes=10))):
        try:
            await framework.refresh(c["org_id"], c["connection_id"])
            out["refreshed"] += 1
        except Exception as exc:  # noqa: BLE001 - refresh records its own failure on the connection
            logger.info("token refresh failed for %s: %s", c["connection_id"], exc)
    due = store.select("SELECT org_id, connection_id FROM ig_connections WHERE status IN (?,?) AND next_sync_at IS NOT NULL AND next_sync_at<=? "
                       "AND credentials_enc IS NOT NULL ORDER BY next_sync_at LIMIT ?",
                       (Status.OPERATIONAL.value, Status.DEGRADED.value, now, MAX_SYNCS_PER_TICK))
    for c in due:
        try:
            await framework.sync(c["org_id"], c["connection_id"], trigger="schedule")
            out["synced"] += 1
        except Exception as exc:  # noqa: BLE001
            logger.info("scheduled sync failed for %s: %s", c["connection_id"], exc)
    if time.time() - _last_eval >= 900:
        _last_eval = time.time()
        out["alerts"] = evaluate_all()
    for s in alerts.due_reports():
        try:
            alerts.send_report(s)
        except Exception:  # noqa: BLE001
            logger.warning("scheduled report failed for %s", s["subscription_id"], exc_info=True)
    out["deliveries"] = await alerts.deliver_pending()
    out["monday"] = await alerts.sync_workflow_tasks()
    if time.time() - _last_prune >= 3600:
        _last_prune = time.time()
        out["pruned"] = prune()
    return out


def prune() -> int:
    """Remove rate-limit counters (one row per credential per minute) and sign-in codes that can no longer be used."""
    return (store.delete("ig_usage", "bucket<?", (store.later(days=-USAGE_DAYS)[:10],))
            + store.delete("ig_oauth_codes", "expires_at<?", (store.later(days=-USAGE_DAYS),)))


def evaluate_all() -> int:
    """Evaluate alerts only for projects that have an enabled subscription: nothing is computed for projects no one listens to."""
    from app.workspace.store import ProjectNotFound, get_registry

    n = 0
    for s in store.select("SELECT DISTINCT org_id, project_id FROM ig_slack_subscriptions WHERE enabled=1 AND events_json!='[]'"):
        try:
            n += len(alerts.evaluate(s["org_id"], get_registry().get_project(s["org_id"], s["project_id"])))
        except ProjectNotFound:
            continue
        except Exception:  # noqa: BLE001
            logger.warning("alert evaluation failed for %s/%s", s["org_id"], s["project_id"], exc_info=True)
    return n
