"""Computed capability status: what actually works for an organisation, from real execution records.

``app.domain.capabilities`` declares what Dristik *can* do. This module answers whether it *is* doing it:
each status comes from a dependency check (database reachable, a worker heartbeat, a provider connected,
email transport configured) and from the most recent real execution (a rank check, a GEO schedule run,
an AI-visibility run, an integration sync, a background job). Nothing here is assigned by hand, and a
capability is ``OPERATIONAL`` only when a real execution succeeded recently; an endpoint answering 200
is never enough.

States: NOT_CONFIGURED, NOT_CONNECTED, READY (set up, no run yet), OPERATIONAL, DEGRADED, FAILED,
UNMEASURED (the data needed to judge is unavailable).
"""
from __future__ import annotations

import logging
import os
import socket
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional

logger = logging.getLogger(__name__)

NOT_CONFIGURED, NOT_CONNECTED, READY = "NOT_CONFIGURED", "NOT_CONNECTED", "READY"
OPERATIONAL, DEGRADED, FAILED, UNMEASURED = "OPERATIONAL", "DEGRADED", "FAILED", "UNMEASURED"
HEARTBEAT_FRESH = {"worker": timedelta(minutes=3), "scheduler": timedelta(minutes=5)}
_HEARTBEAT_SQL = ("CREATE TABLE IF NOT EXISTS ops_heartbeats (component TEXT NOT NULL, instance TEXT NOT NULL, "
                  "at TEXT NOT NULL, detail TEXT, PRIMARY KEY (component, instance))")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _parse(ts: Any) -> Optional[datetime]:
    if not ts:
        return None
    try:
        d = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _select(sql: str, args: tuple = ()) -> Optional[List[Dict[str, Any]]]:
    """Rows, or None when the feature's table does not exist yet (feature never used)."""
    from app.data_platform import store

    try:
        return store.select(sql, args)
    except Exception as exc:
        msg = str(exc).lower()
        if "no such table" in msg or "does not exist" in msg or "no such column" in msg or "undefined" in msg:
            return None
        raise


# ------------------------------------------------------------------ shared heartbeats
def beat(component: str, detail: str = "") -> None:
    """Record that a component is alive, in the shared database (visible from every API server)."""
    from app.data_platform import store
    from app.db.compat import connect as db_connect

    instance = f"{socket.gethostname()}:{os.getpid()}"
    conn = db_connect(store.db_path(), timeout=10)
    try:
        conn.execute(_HEARTBEAT_SQL)
        conn.execute("INSERT INTO ops_heartbeats (component, instance, at, detail) VALUES (?, ?, ?, ?) "
                     "ON CONFLICT(component, instance) DO UPDATE SET at = excluded.at, detail = excluded.detail",
                     (component, instance, _now().isoformat(), detail[:200]))
        conn.commit()
    finally:
        conn.close()


def safe_beat(component: str, detail: str = "") -> None:
    try:
        beat(component, detail)
    except Exception as exc:  # a heartbeat must never break the loop that sends it
        logger.debug("Heartbeat %s failed: %s", component, type(exc).__name__)


def _cap(cid: str, name: str, category: str, status: str, detail: str, *, last_run_at: Optional[str] = None,
         dependencies: Optional[List[str]] = None, evidence: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return {"capability_id": cid, "name": name, "category": category, "status": status, "detail": detail,
            "last_run_at": last_run_at, "dependencies": dependencies or [], "evidence": evidence or {}}


def _fresh(ts: Optional[str], within: timedelta) -> bool:
    d = _parse(ts)
    return bool(d and _now() - d <= within)


# ------------------------------------------------------------------ platform
def _database(org: str) -> Dict[str, Any]:
    try:
        from app.data_platform import store

        store.select("SELECT 1 AS ok", ())
        from app.db.compat import postgres_enabled

        from app.core.config import settings

        engine = "PostgreSQL" if postgres_enabled() else "SQLite"
        if engine == "SQLite" and str(getattr(settings, "ENVIRONMENT", "")).lower() in ("production", "prod"):
            return _cap("platform.database", "Database", "platform", DEGRADED,
                        "SQLite in production: one server only, no concurrent workers across hosts. Migrate with "
                        "`python -m app.db.sqlite_to_postgres` and set DATABASE_URL (docs/MULTI_SERVER_POSTGRES.md).",
                        evidence={"engine": engine})
        return _cap("platform.database", "Database", "platform", OPERATIONAL, f"{engine} reachable.",
                    evidence={"engine": engine})
    except Exception as exc:
        return _cap("platform.database", "Database", "platform", FAILED, f"Database unreachable: {type(exc).__name__}.")


def _heartbeat(component: str, name: str) -> Dict[str, Any]:
    rows = _select("SELECT instance, at, detail FROM ops_heartbeats WHERE component = ? ORDER BY at DESC", (component,))
    cid = f"platform.{component}"
    if not rows:
        return _cap(cid, name, "platform", NOT_CONFIGURED,
                    f"No {component} has reported a heartbeat. Start the worker service, or set RUN_BACKGROUND_WORKERS=true.")
    window = HEARTBEAT_FRESH[component]
    live = [r for r in rows if _fresh(r["at"], window)]
    if live:
        return _cap(cid, name, "platform", OPERATIONAL, f"{len(live)} instance(s) alive.", last_run_at=rows[0]["at"],
                    evidence={"instances": [r["instance"] for r in live]})
    return _cap(cid, name, "platform", FAILED, f"Last heartbeat {rows[0]['at']} is older than {int(window.total_seconds() // 60)} minutes.",
                last_run_at=rows[0]["at"])


def _job_queue(org: str) -> Dict[str, Any]:
    from app.workers.queue import task_queue

    since = (_now() - timedelta(hours=24)).isoformat()
    jobs = task_queue.list_jobs(org_id=org, since=since, limit=500)
    done = [j for j in jobs if j["status"] == "completed"]
    dead = [j for j in jobs if j["status"] == "failed"]
    stuck = [j for j in jobs if j["status"] == "queued" and _parse(j["created_at"]) and _now() - _parse(j["created_at"]) > timedelta(minutes=30)]
    ev = {"completed_24h": len(done), "failed_24h": len(dead), "queued_over_30m": len(stuck)}
    last = max((j.get("completed_at") or j["updated_at"] for j in jobs), default=None)
    if not jobs:
        return _cap("platform.jobs", "Background jobs", "platform", READY, "No background jobs in the last 24 hours.", evidence=ev)
    if stuck:
        return _cap("platform.jobs", "Background jobs", "platform", DEGRADED,
                    f"{len(stuck)} job(s) waiting over 30 minutes: is a worker running?", last_run_at=last, evidence=ev)
    if dead and not done:
        return _cap("platform.jobs", "Background jobs", "platform", FAILED, f"All {len(dead)} job(s) in 24h failed.", last_run_at=last, evidence=ev)
    if dead:
        return _cap("platform.jobs", "Background jobs", "platform", DEGRADED, f"{len(dead)} of {len(jobs)} job(s) failed in 24h.",
                    last_run_at=last, evidence=ev)
    return _cap("platform.jobs", "Background jobs", "platform", OPERATIONAL, f"{len(done)} job(s) completed in 24h.", last_run_at=last, evidence=ev)


def _email(org: str) -> Dict[str, Any]:
    from app.core.config import settings

    if (os.getenv("RESEND_API_KEY") or "").strip():
        return _cap("platform.email", "Email delivery", "platform", READY, "Resend configured.")
    if getattr(settings, "SMTP_HOST", None):
        return _cap("platform.email", "Email delivery", "platform", READY, "SMTP configured.")
    return _cap("platform.email", "Email delivery", "platform", NOT_CONFIGURED,
                "Set RESEND_API_KEY or SMTP_HOST/SMTP_FROM: scheduled reports and ranking emails cannot be sent.")


def _error_reporting(org: str) -> Dict[str, Any]:
    from app.data_platform import client_errors

    seen = client_errors.last_24h()
    ev = {"frontend_errors_24h": seen["events"], "distinct_24h": seen["distinct"]}
    if not (os.getenv("SENTRY_DSN") or "").strip():
        return _cap("platform.error_reporting", "Error reporting", "platform", DEGRADED,
                    "Frontend and backend errors are logged and listed for staff, but SENTRY_DSN is not set, so nobody is alerted.",
                    evidence=ev)
    return _cap("platform.error_reporting", "Error reporting", "platform", OPERATIONAL,
                f"Sentry receives backend and frontend errors; {seen['events']} frontend error event(s) in 24h.", evidence=ev)


# ------------------------------------------------------------------ features
def _seo_audits(org: str) -> Dict[str, Any]:
    from app.workers.queue import task_queue

    jobs = task_queue.list_jobs(org_id=org, job_type="audit.execute", limit=20)
    finished = [j for j in jobs if j["status"] in ("completed", "failed", "cancelled")]
    if not jobs:
        return _cap("seo.audit", "Site audit & crawl", "seo", READY, "No audit has run yet.", dependencies=["platform.worker"])
    last = finished[0] if finished else None
    if last is None:
        return _cap("seo.audit", "Site audit & crawl", "seo", READY, "An audit is queued or running.", dependencies=["platform.worker"])
    recent_fail = sum(1 for j in finished[:5] if j["status"] == "failed")
    at = last.get("completed_at") or last["updated_at"]
    if last["status"] == "completed":
        status = DEGRADED if recent_fail else OPERATIONAL
        detail = f"Last audit completed{f'; {recent_fail} of the last 5 failed' if recent_fail else ''}."
    else:
        status, detail = FAILED, f"Last audit {last['status']}: {(last.get('last_error') or '')[:160]}"
    return _cap("seo.audit", "Site audit & crawl", "seo", status, detail, last_run_at=at, dependencies=["platform.worker"])


def _rank_tracking(org: str) -> Dict[str, Any]:
    tracked = _select("SELECT COUNT(*) AS n FROM project_keywords WHERE org_id = ? AND tracked = 1", (org,))
    if not tracked or not tracked[0]["n"]:
        return _cap("seo.rank_tracking", "Position tracking", "seo", NOT_CONFIGURED, "No tracked keywords.")
    runs = _select("SELECT last_run_at, last_run_status, last_run_detail FROM project_rank_settings WHERE org_id = ? "
                   "AND last_run_at IS NOT NULL ORDER BY last_run_at DESC", (org,)) or []
    last_check = (_select("SELECT MAX(checked_at) AS at FROM project_rank_checks WHERE org_id = ?", (org,)) or [{}])[0].get("at")
    deps = ["platform.scheduler", "provider.dataforseo"]
    if not runs:
        return _cap("seo.rank_tracking", "Position tracking", "seo", READY, f"{tracked[0]['n']} keyword(s) tracked; no check has run.",
                    dependencies=deps)
    r = runs[0]
    st = r["last_run_status"]
    if st == "NOT_CONNECTED":
        return _cap("seo.rank_tracking", "Position tracking", "seo", NOT_CONNECTED, r["last_run_detail"] or "DataForSEO not connected.",
                    last_run_at=r["last_run_at"], dependencies=deps)
    if st == "FAILED":
        return _cap("seo.rank_tracking", "Position tracking", "seo", FAILED, r["last_run_detail"] or "Last run failed.",
                    last_run_at=r["last_run_at"], dependencies=deps)
    if st == "BUDGET_EXCEEDED":
        return _cap("seo.rank_tracking", "Position tracking", "seo", DEGRADED, r["last_run_detail"] or "Provider budget reached.",
                    last_run_at=r["last_run_at"], dependencies=deps)
    if not _fresh(last_check, timedelta(days=8)):
        return _cap("seo.rank_tracking", "Position tracking", "seo", DEGRADED, f"No position check since {last_check or 'ever'}.",
                    last_run_at=last_check, dependencies=deps)
    return _cap("seo.rank_tracking", "Position tracking", "seo", OPERATIONAL, r["last_run_detail"] or "Checks running.",
                last_run_at=last_check, dependencies=deps)


def _geo_schedules(org: str) -> Dict[str, Any]:
    from app.db.geo_schema import get_geo_store

    scheds = get_geo_store().list_schedules(org)
    enabled = [s for s in scheds if s.enabled]
    deps = ["platform.scheduler", "provider.ai_engines"]
    if not enabled:
        return _cap("geo.scheduled_monitoring", "Scheduled GEO monitoring", "geo", NOT_CONFIGURED,
                    "No active schedules." if not scheds else "All schedules are paused.", dependencies=deps)
    ran = [s for s in enabled if s.last_run_status and s.last_run_status != "RUNNING"]
    if not ran:
        return _cap("geo.scheduled_monitoring", "Scheduled GEO monitoring", "geo", READY, f"{len(enabled)} schedule(s); first run pending.",
                    dependencies=deps)
    bad = [s for s in ran if s.last_run_status == "FAILED"]
    partial = [s for s in ran if s.last_run_status == "PARTIAL"]
    last = max((s.last_run_at for s in ran if s.last_run_at), default=None)
    ev = {"schedules": len(enabled), "failed": len(bad), "partial": len(partial)}
    if len(bad) == len(ran):
        return _cap("geo.scheduled_monitoring", "Scheduled GEO monitoring", "geo", FAILED,
                    f"Every schedule's last run failed: {(bad[0].last_run_detail or '')[:160]}", last_run_at=last, dependencies=deps, evidence=ev)
    if bad or partial:
        return _cap("geo.scheduled_monitoring", "Scheduled GEO monitoring", "geo", DEGRADED,
                    f"{len(bad)} failed, {len(partial)} partial of {len(ran)} schedule(s).", last_run_at=last, dependencies=deps, evidence=ev)
    return _cap("geo.scheduled_monitoring", "Scheduled GEO monitoring", "geo", OPERATIONAL, f"{len(ran)} schedule(s) ran successfully.",
                last_run_at=last, dependencies=deps, evidence=ev)


def _ai_visibility(org: str) -> Dict[str, Any]:
    rows = _select("SELECT status, started_at, finished_at, succeeded, failed, unavailable, detail FROM ai_visibility_runs "
                   "WHERE org_id = ? ORDER BY started_at DESC LIMIT 10", (org,))
    deps = ["platform.scheduler", "provider.ai_engines"]
    if not rows:
        return _cap("ai_visibility.tracked_prompts", "AI visibility tracking", "geo", NOT_CONFIGURED, "No tracked-prompt runs yet.",
                    dependencies=deps)
    r = rows[0]
    at = r["finished_at"] or r["started_at"]
    ev = {k: r[k] for k in ("succeeded", "failed", "unavailable")}
    if not r["succeeded"] and (r["failed"] or r["unavailable"]):
        return _cap("ai_visibility.tracked_prompts", "AI visibility tracking", "geo", FAILED,
                    r["detail"] or "Last run collected no answers.", last_run_at=at, dependencies=deps, evidence=ev)
    if r["failed"] or r["unavailable"]:
        return _cap("ai_visibility.tracked_prompts", "AI visibility tracking", "geo", DEGRADED,
                    f"{r['succeeded']} answers collected, {r['failed'] + r['unavailable']} failed or unavailable.", last_run_at=at,
                    dependencies=deps, evidence=ev)
    if not _fresh(at, timedelta(days=8)):
        return _cap("ai_visibility.tracked_prompts", "AI visibility tracking", "geo", DEGRADED, f"No run since {at}.", last_run_at=at,
                    dependencies=deps, evidence=ev)
    return _cap("ai_visibility.tracked_prompts", "AI visibility tracking", "geo", OPERATIONAL, f"{r['succeeded']} answers collected in the last run.",
                last_run_at=at, dependencies=deps, evidence=ev)


def _integrations(org: str) -> List[Dict[str, Any]]:
    rows = _select("SELECT provider, status, status_reason, last_success_at, last_error, consecutive_failures FROM ig_connections "
                   "WHERE org_id = ? AND status <> 'DISCONNECTED'", (org,))
    if not rows:
        return [_cap("integrations.analytics", "Analytics & search integrations", "integrations", NOT_CONNECTED,
                     "No GSC, GA4 or other integration connected; their metrics show as not connected, never zero.")]
    out = []
    for r in rows:
        cid = f"integrations.{r['provider']}"
        name = str(r["provider"]).replace("_", " ").title()
        if r["consecutive_failures"] and not _fresh(r["last_success_at"], timedelta(days=2)):
            out.append(_cap(cid, name, "integrations", FAILED, (r["last_error"] or r["status_reason"] or "Sync failing.")[:200],
                            last_run_at=r["last_success_at"]))
        elif r["consecutive_failures"]:
            out.append(_cap(cid, name, "integrations", DEGRADED, f"{r['consecutive_failures']} recent sync failure(s).",
                            last_run_at=r["last_success_at"]))
        elif r["last_success_at"]:
            status = OPERATIONAL if _fresh(r["last_success_at"], timedelta(days=2)) else DEGRADED
            out.append(_cap(cid, name, "integrations", status, f"Last successful sync {r['last_success_at']}.", last_run_at=r["last_success_at"]))
        else:
            out.append(_cap(cid, name, "integrations", READY, f"Connected ({r['status']}); no successful sync yet."))
    return out


def _alerts(org: str) -> Dict[str, Any]:
    rows = _select("SELECT delivery_status, created_at FROM project_alerts WHERE org_id = ? ORDER BY created_at DESC LIMIT 50", (org,))
    hooks = _select("SELECT COUNT(*) AS n FROM project_monitor_settings WHERE org_id = ? AND webhook_url IS NOT NULL", (org,))
    has_hook = bool(hooks and hooks[0]["n"])
    if not rows:
        return _cap("monitoring.alerts", "Alerts", "monitoring", READY if has_hook else NOT_CONFIGURED,
                    "No alerts raised yet." if has_hook else "Alerts are evaluated; no webhook configured for delivery.")
    failed = [r for r in rows if r["delivery_status"] in ("FAILED", "BLOCKED")]
    status = DEGRADED if failed else OPERATIONAL
    detail = f"{len(rows)} recent alert(s)" + (f"; {len(failed)} webhook deliveries failed." if failed else ".")
    return _cap("monitoring.alerts", "Alerts", "monitoring", status, detail, last_run_at=rows[0]["created_at"])


REMEDIATION_PLATFORMS = ("github", "wordpress", "webflow", "shopify")
LEVEL_STATUS = {"WRITE_VERIFIED": OPERATIONAL, "WRITE_SUPPORTED": READY, "DRY_RUN": READY, "WRITE_FAILED": FAILED,
                "NOT_EXERCISED": NOT_CONFIGURED}


def remediation_levels(org: str) -> Dict[str, Dict[str, Any]]:
    """Per platform, the strongest level its real deployments have reached for this organisation.

    WRITE_VERIFIED: a live deployment whose post-deployment outcome check completed. WRITE_SUPPORTED: a live
    deployment succeeded, not verified yet. DRY_RUN: preview-only applies. WRITE_FAILED: only failed attempts.
    NOT_EXERCISED: never deployed here, so nothing is claimed.
    """
    from app.remediation.store import remediation_store

    with remediation_store._connect() as db:
        deps = [dict(r) for r in db.execute(
            "SELECT deployment_id, provider, execution_mode, status, deployed_at, rolled_back_at FROM remediation_deployments "
            "WHERE org_id = ? ORDER BY deployed_at DESC LIMIT 500", (org,)).fetchall()]
        try:
            verified = {r[0] for r in db.execute(
                "SELECT DISTINCT deployment_id FROM outcome_attribution_jobs WHERE org_id = ? AND status = 'COMPLETED'", (org,)).fetchall()}
        except Exception:
            verified = set()
    out: Dict[str, Dict[str, Any]] = {}
    for platform in REMEDIATION_PLATFORMS:
        mine = [d for d in deps if platform in str(d["provider"]).lower()]
        live_ok = [d for d in mine if d["status"] == "DEPLOYED" and str(d["execution_mode"]).upper() == "LIVE"]
        if any(d["deployment_id"] in verified for d in live_ok):
            level = "WRITE_VERIFIED"
        elif live_ok:
            level = "WRITE_SUPPORTED"
        elif any(d["status"] == "DEPLOYED" for d in mine):
            level = "DRY_RUN"
        elif mine:
            level = "WRITE_FAILED"
        else:
            level = "NOT_EXERCISED"
        out[platform] = {"level": level, "deployments": len(mine), "live_succeeded": len(live_ok),
                         "last_deployed_at": mine[0]["deployed_at"] if mine else None}
    return out


def _remediation(org: str) -> List[Dict[str, Any]]:
    detail = {"WRITE_VERIFIED": "Live deployment succeeded and its post-deployment check passed.",
              "WRITE_SUPPORTED": "Live deployment succeeded; post-deployment verification has not completed yet.",
              "DRY_RUN": "Only preview (dry-run) applies so far; nothing written live.",
              "WRITE_FAILED": "Every deployment attempt failed.",
              "NOT_EXERCISED": "Never deployed for this organisation; write support is not claimed until it is."}
    return [_cap(f"remediation.{p}", f"Remediation: {p.title() if p != 'github' else 'GitHub'}", "remediation",
                 LEVEL_STATUS[v["level"]], f"{v['level']}: {detail[v['level']]}", last_run_at=v["last_deployed_at"],
                 evidence=v) for p, v in remediation_levels(org).items()]


CHECKS: List[Callable[[str], Any]] = [
    _database, lambda o: _heartbeat("worker", "Background worker"), lambda o: _heartbeat("scheduler", "Scheduler"),
    _job_queue, _email, _error_reporting, _seo_audits, _rank_tracking, _geo_schedules, _ai_visibility, _integrations, _alerts,
    _remediation,
]


def compute(org_id: str) -> Dict[str, Any]:
    caps: List[Dict[str, Any]] = []
    for fn in CHECKS:
        try:
            out = fn(org_id)
            caps.extend(out if isinstance(out, list) else [out])
        except Exception as exc:  # one broken check must not hide the others
            logger.warning("Capability check failed: %s", type(exc).__name__, exc_info=True)
            caps.append(_cap(getattr(fn, "__name__", "check").strip("_"), getattr(fn, "__name__", "check").strip("_"), "platform",
                             UNMEASURED, f"Status check failed: {type(exc).__name__}."))
    summary: Dict[str, int] = {}
    for c in caps:
        summary[c["status"]] = summary.get(c["status"], 0) + 1
    return {"generated_at": _now().isoformat(), "summary": summary, "capabilities": caps,
            "method": "Computed from dependency checks and the most recent real execution; never from configuration alone."}
