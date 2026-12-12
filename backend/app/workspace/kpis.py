"""Command Center KPI providers.

Each provider reads one stored observation and returns a ``MetricEnvelope``. None of them calls a
paid API: the dashboard shows what has been collected, with its source and age. When nothing has
been collected the envelope says why (not connected, connected but not synced, not measured).

Sources
- organic_clicks     Search Console snapshot (external-authority collector), last 28 days
- ai_visibility      live unbranded AI citation score of the latest completed audit
- referring_domains  latest backlink-provider snapshot (third-party index, so ESTIMATED)
- site_health        canonical composite score of the latest completed audit
- ai_referrals       first-party analytics sessions with an AI referrer, last 28 days
- conversions        GA4 organic conversions snapshot, else first-party SDK conversions
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional

from app.workspace.connections import audits_for_hosts, provider_connection
from app.workspace.measurement import (
    EvidenceClass,
    MeasurementStatus,
    MetricEnvelope,
    MetricSample,
    MetricScope,
    absent,
    measured,
)

logger = logging.getLogger(__name__)

PERIOD_DAYS = 28
SNAPSHOT_MAX_AGE_HOURS = 72          # analytics snapshots older than this are STALE
AUDIT_MAX_AGE_HOURS = 24 * 45        # an audit older than ~6 weeks is STALE
BACKLINK_PROVIDERS = ("dataforseo", "ahrefs", "semrush", "majestic", "moz", "commoncrawl")


def _scope(org_id: str, project: Dict[str, Any], **extra: Any) -> MetricScope:
    market = next((m for m in project.get("markets") or [] if m.get("is_default")), {}) or {}
    return MetricScope(org_id=org_id, project_id=project["project_id"], domain=project["primary_domain"],
                       market=market.get("country"), language=market.get("language"), device=market.get("device"),
                       **extra)


def _authority_store():
    from app.connectors.authority.service import get_service

    return get_service().store


def _snapshot(org_id: str, provider: str, domain: str, period_days: int = PERIOD_DAYS) -> Optional[Dict[str, Any]]:
    try:
        snap = _authority_store().latest_snapshot(org_id, provider, domain, period_days)
    except Exception:
        logger.warning("Snapshot lookup failed for %s/%s", provider, domain, exc_info=True)
        return None
    return snap


def _totals(snap: Dict[str, Any]) -> Dict[str, Any]:
    summary = snap.get("summary") or snap.get("summary_json") or {}
    if isinstance(summary, str):
        import json

        try:
            summary = json.loads(summary)
        except ValueError:
            summary = {}
    return dict(summary.get("totals") or {})


def _not_connected(metric_id: str, label: str, provider: str, conn: Dict[str, Any], scope: MetricScope,
                   what: str) -> MetricEnvelope:
    if conn["linked"]:
        return absent(metric_id, MeasurementStatus.NOT_MEASURED,
                      f"{conn['label']} is connected but no {what} has been collected yet.",
                      label=label, scope=scope, provider=provider,
                      action={"type": "sync", "provider": provider})
    status = MeasurementStatus.NOT_CONNECTED if conn["status"] != "NOT_CONFIGURED" else MeasurementStatus.NOT_CONFIGURED
    return absent(metric_id, status, f"Connect {conn['label']} to see {what}.", label=label, scope=scope,
                  provider=provider, action={"type": "connect", "provider": provider})


def _snapshot_metric(org_id: str, project: Dict[str, Any], *, metric_id: str, label: str, provider: str,
                     total_key: str, unit: str, what: str) -> MetricEnvelope:
    domain = project["primary_domain"]
    scope = _scope(org_id, project)
    snap = _snapshot(org_id, provider, domain)
    if snap and snap.get("data_state") in ("MEASURED", "PARTIALLY_MEASURED"):
        value = _totals(snap).get(total_key)
        if value is not None:
            scope.period_start, scope.period_end = snap.get("period_start"), snap.get("period_end")
            return measured(metric_id, float(value), observed_at=snap["collected_at"], provider=provider,
                            adapter="external_authority", observation_id=snap.get("snapshot_id"), label=label,
                            unit=unit, scope=scope, max_age_hours=SNAPSHOT_MAX_AGE_HOURS)
        return absent(metric_id, MeasurementStatus.NOT_MEASURED,
                      f"The latest {provider} sync did not return {what}.", label=label, scope=scope, provider=provider)
    if snap and snap.get("data_state") == "FAILED":
        return absent(metric_id, MeasurementStatus.FAILED, f"The latest {provider} sync failed.", label=label,
                      scope=scope, provider=provider, action={"type": "sync", "provider": provider})
    return _not_connected(metric_id, label, provider, provider_connection(org_id, provider), scope, what)


# ---------------------------------------------------------------------------------- providers
def kpi_organic_clicks(org_id: str, project: Dict[str, Any]) -> MetricEnvelope:
    return _snapshot_metric(org_id, project, metric_id="search.organic_clicks", label="Organic clicks",
                            provider="google_search_console", total_key="clicks", unit="clicks",
                            what="Search Console clicks")


def _latest_completed_audit(org_id: str, project: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    hosts = [d["hostname"] for d in project.get("domains") or [] if d.get("role") == "PRIMARY"] or [project["primary_domain"]]
    for row in audits_for_hosts(org_id, hosts, limit=20, project_id=project.get("project_id")):
        if str(row.get("status") or "").lower() == "completed":
            return row
    return None


def _audit_metric(org_id: str, project: Dict[str, Any], *, metric_id: str, label: str, column: str,
                  unit: str, missing_reason: str) -> MetricEnvelope:
    scope = _scope(org_id, project)
    audit = _latest_completed_audit(org_id, project)
    if audit is None:
        return absent(metric_id, MeasurementStatus.NOT_MEASURED,
                      f"No completed audit for {project['primary_domain']} yet.", label=label, scope=scope,
                      provider="dristik_audit", action={"type": "start_audit", "url": f"https://{project['primary_domain']}"})
    value = audit.get(column)
    observed = audit.get("completed_at") or audit.get("created_at")
    if value is None:
        return absent(metric_id, MeasurementStatus.NOT_MEASURED, missing_reason, label=label, scope=scope,
                      provider="dristik_audit", action={"type": "open_audit", "analysis_id": audit["analysis_id"]})
    pages = audit.get("page_count")
    return measured(metric_id, round(float(value), 1), observed_at=str(observed), provider="dristik_audit",
                    adapter="audit_repository", observation_id=audit["analysis_id"], label=label, unit=unit,
                    scope=scope, max_age_hours=AUDIT_MAX_AGE_HOURS,
                    sample=MetricSample(valid=int(pages), denominator_label="pages inspected") if pages else None)


def kpi_site_health(org_id: str, project: Dict[str, Any]) -> MetricEnvelope:
    return _audit_metric(org_id, project, metric_id="audit.site_health", label="Site health", column="score_overall",
                         unit="score", missing_reason="The latest audit has no canonical score.")


def kpi_ai_visibility(org_id: str, project: Dict[str, Any]) -> MetricEnvelope:
    return _audit_metric(org_id, project, metric_id="ai.visibility.unbranded_citation", label="AI visibility",
                         column="score_ai_visibility", unit="percent",
                         missing_reason="The latest audit did not measure live AI answers (engines not run or failed). "
                                        "On-site AI readiness is not a substitute.")


def kpi_referring_domains(org_id: str, project: Dict[str, Any]) -> MetricEnvelope:
    scope = _scope(org_id, project)
    domain = project["primary_domain"]
    best: Optional[Dict[str, Any]] = None
    for provider in BACKLINK_PROVIDERS:
        snap = _snapshot(org_id, provider, domain)
        if snap and snap.get("data_state") in ("MEASURED", "PARTIALLY_MEASURED") and \
                _totals(snap).get("referring_domains") is not None:
            if best is None or str(snap.get("collected_at")) > str(best["collected_at"]):
                best = {**snap, "_provider": provider}
    if best is None:
        return absent("authority.referring_domains", MeasurementStatus.NOT_CONNECTED,
                      "Connect a backlink provider (DataForSEO, Ahrefs, Semrush, Majestic or Moz) to see referring domains.",
                      label="Referring domains", scope=scope, action={"type": "connect", "provider": "dataforseo"})
    return measured("authority.referring_domains", float(_totals(best)["referring_domains"]),
                    observed_at=best["collected_at"], provider=best["_provider"], adapter="external_authority",
                    observation_id=best.get("snapshot_id"), label="Referring domains", unit="domains", scope=scope,
                    status=MeasurementStatus.ESTIMATED, method=f"{best['_provider']} backlink index count",
                    max_age_hours=24 * 14)


def _first_party_window(org_id: str, domain: str, days: int = PERIOD_DAYS) -> Dict[str, Any]:
    from app.db.enterprise_intelligence_schema import connect_enterprise_db

    since = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S")
    doms = [domain, f"www.{domain}"]
    conn = connect_enterprise_db()
    try:
        any_session = conn.execute(
            "SELECT MAX(started_at_utc) FROM visitor_sessions WHERE org_id = ? AND domain IN (?, ?)",
            (org_id, *doms),
        ).fetchone()[0]
        row = conn.execute(
            "SELECT COUNT(*), SUM(CASE WHEN ai_platform IS NOT NULL AND ai_platform != '' THEN 1 ELSE 0 END) "
            "FROM visitor_sessions WHERE org_id = ? AND domain IN (?, ?) AND started_at_utc >= ? "
            "AND is_bot_or_internal = 0 AND consent_analytics = 1",
            (org_id, *doms, since),
        ).fetchone()
        conv = conn.execute(
            "SELECT COUNT(*), MAX(event_ts_utc) FROM conversion_events WHERE org_id = ? AND domain IN (?, ?) "
            "AND event_ts_utc >= ?",
            (org_id, *doms, since),
        ).fetchone()
        any_conv = conn.execute(
            "SELECT MAX(event_ts_utc) FROM conversion_events WHERE org_id = ? AND domain IN (?, ?)", (org_id, *doms),
        ).fetchone()[0]
    finally:
        conn.close()
    return {"last_session": any_session, "sessions": int(row[0] or 0), "ai_sessions": int(row[1] or 0),
            "conversions": int(conv[0] or 0), "last_conversion": any_conv, "since": since}


def kpi_ai_referrals(org_id: str, project: Dict[str, Any]) -> MetricEnvelope:
    domain = project["primary_domain"]
    scope = _scope(org_id, project)
    try:
        fp = _first_party_window(org_id, domain)
    except Exception:
        logger.warning("First-party analytics lookup failed for %s", domain, exc_info=True)
        return absent("traffic.ai_referral_sessions", MeasurementStatus.FAILED, "First-party analytics could not be read.",
                      label="AI referrals", scope=scope, provider="dristik_events")
    if not fp["last_session"]:
        return absent("traffic.ai_referral_sessions", MeasurementStatus.NOT_CONNECTED,
                      "Install the Dristik analytics snippet to measure visits referred by AI assistants.",
                      label="AI referrals", scope=scope, provider="dristik_events",
                      action={"type": "install_snippet", "domain": domain})
    scope.period_start = fp["since"]
    scope.period_end = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
    return measured("traffic.ai_referral_sessions", float(fp["ai_sessions"]), observed_at=str(fp["last_session"]),
                    provider="dristik_events", adapter="visitor_sessions", label="AI referrals", unit="sessions",
                    scope=scope, sample=MetricSample(valid=fp["sessions"], denominator_label="consented sessions"))


def kpi_conversions(org_id: str, project: Dict[str, Any]) -> MetricEnvelope:
    ga4 = _snapshot_metric(org_id, project, metric_id="traffic.organic_conversions", label="Organic conversions (GA4)",
                           provider="google_analytics_4", total_key="organic_conversions", unit="conversions",
                           what="GA4 conversions")
    if ga4.value is not None:
        return ga4
    try:
        fp = _first_party_window(org_id, project["primary_domain"])
    except Exception:
        return ga4
    if fp["last_conversion"]:
        scope = _scope(org_id, project, period_start=fp["since"])
        return measured("traffic.conversions_first_party", float(fp["conversions"]),
                        observed_at=str(fp["last_conversion"]), provider="dristik_events", adapter="conversion_events",
                        label="Conversions (first-party)", unit="conversions", scope=scope)
    return ga4


KPI_PROVIDERS: Dict[str, Callable[[str, Dict[str, Any]], MetricEnvelope]] = {
    "kpi.organic_clicks": kpi_organic_clicks,
    "kpi.ai_visibility": kpi_ai_visibility,
    "kpi.referring_domains": kpi_referring_domains,
    "kpi.site_health": kpi_site_health,
    "kpi.ai_referrals": kpi_ai_referrals,
    "kpi.conversions": kpi_conversions,
}


def collect_kpis(org_id: str, project: Dict[str, Any], widget_ids: Optional[List[str]] = None) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for wid, fn in KPI_PROVIDERS.items():
        if widget_ids is not None and wid not in widget_ids:
            continue
        try:
            out[wid] = fn(org_id, project).model_dump(mode="json")
        except Exception:
            logger.exception("KPI %s failed for project %s", wid, project.get("project_id"))
            out[wid] = absent(wid, MeasurementStatus.FAILED, "This metric could not be computed.").model_dump(mode="json")
    return out


# ---------------------------------------------------------------------------------- trend
def trend_series(org_id: str, project: Dict[str, Any], days: int = 180) -> Dict[str, Any]:
    """Time series for the Command Center chart, one series per source. Points are real observations only."""
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    hosts = [d["hostname"] for d in project.get("domains") or [] if d.get("role") == "PRIMARY"] or [project["primary_domain"]]
    audits = [a for a in audits_for_hosts(org_id, hosts, limit=200, project_id=project.get("project_id"))
              if str(a.get("status") or "").lower() == "completed" and str(a.get("completed_at") or a.get("created_at")) >= since]
    audits.sort(key=lambda a: str(a.get("completed_at") or a.get("created_at")))
    dristik = {
        "source": "dristik",
        "label": "Dristik audits",
        "metrics": {
            "site_health": [{"t": a.get("completed_at") or a.get("created_at"), "v": a["score_overall"],
                             "observation_id": a["analysis_id"]} for a in audits if a.get("score_overall") is not None],
            "ai_visibility": [{"t": a.get("completed_at") or a.get("created_at"), "v": a["score_ai_visibility"],
                               "observation_id": a["analysis_id"]} for a in audits if a.get("score_ai_visibility") is not None],
        },
    }

    def _snap_series(provider: str, keys: List[str]) -> Dict[str, Any]:
        conn = provider_connection(org_id, provider)
        try:
            history = _authority_store().snapshot_history(org_id, project["primary_domain"], PERIOD_DAYS)
        except Exception:
            history = []
        rows = [h for h in history if h.get("provider") == provider and h.get("data_state") in ("MEASURED", "PARTIALLY_MEASURED")
                and str(h.get("collected_at")) >= since]
        metrics = {k: [{"t": h.get("period_end") or h["collected_at"], "v": _totals(h)[k], "observation_id": h.get("snapshot_id")}
                       for h in rows if _totals(h).get(k) is not None] for k in keys}
        status = "MEASURED" if any(metrics.values()) else ("NOT_MEASURED" if conn["linked"] else "NOT_CONNECTED")
        return {"source": provider, "label": conn["label"], "status": status, "metrics": metrics,
                "granularity": f"rolling {PERIOD_DAYS}-day totals per sync"}

    dristik["status"] = "MEASURED" if any(dristik["metrics"].values()) else "NOT_MEASURED"
    return {
        "project_id": project["project_id"],
        "since": since,
        "series": [
            dristik,
            _snap_series("google_search_console", ["clicks", "impressions"]),
            _snap_series("google_analytics_4", ["organic_sessions", "organic_conversions"]),
        ],
    }
