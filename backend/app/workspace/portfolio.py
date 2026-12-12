"""Agency portfolio: every client is a project; each row shows only stored, measured data.

Replaces the earlier in-memory agency list (lost on restart, with an invented audit date). Clients
are workspace projects, so they share everything a project has (audits, tracking, reports, white
label). Removing a client archives the project; it can be restored.

Headline per client is the canonical site-health score from the latest completed audit (the one
score source). Nothing is averaged across clients unless at least one client has the value, and the
number of clients the average covers is stated.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from app.workspace.store import get_registry

ACTIVE_AUDIT = {"queued", "pending", "running", "in_progress", "processing"}


def _hosts(project: Dict[str, Any]) -> List[str]:
    return [d["hostname"] for d in project.get("domains") or []] or [project["primary_domain"]]


def client_row(org_id: str, project: Dict[str, Any]) -> Dict[str, Any]:
    from app.research import rank_tracking
    from app.workspace.connections import audits_for_hosts
    from app.workspace.monitoring import get_monitor_store

    audits = audits_for_hosts(org_id, _hosts(project), limit=10, project_id=project.get("project_id"))
    latest = next((a for a in audits if str(a.get("status")).lower() == "completed"), None)
    running = next((a for a in audits if str(a.get("status")).lower() in ACTIVE_AUDIT), None)
    alerts = get_monitor_store().list(org_id, project["project_id"], include_acknowledged=False, limit=200)
    critical = [a for a in alerts if str(a.get("severity")).lower() in ("critical", "high")]
    try:
        ranks = rank_tracking.report(org_id, project, days=30)
        visibility = ranks["summary"]["visibility"]["value"] if ranks.get("status") == "OBSERVED" else None
        tracked = ranks.get("summary", {}).get("tracked") if ranks.get("status") == "OBSERVED" else None
    except Exception:
        visibility = tracked = None

    if running:
        status, why = "AUDITING", "An audit is in progress."
    elif not latest:
        status, why = "NO_AUDIT", "No completed audit yet."
    elif critical:
        status, why = "ATTENTION", f"{len(critical)} open high-severity alert(s)."
    else:
        status, why = "OK", None
    return {
        "project_id": project["project_id"],
        "name": project.get("name") or project["primary_domain"],
        "domain": project["primary_domain"],
        "status": status,
        "status_reason": why,
        "site_health": latest.get("score_overall") if latest else None,
        "score_band": latest.get("score_band") if latest else None,
        "ai_visibility": latest.get("score_ai_visibility") if latest else None,
        "pages_audited": latest.get("page_count") if latest else None,
        "last_audit_at": (latest.get("completed_at") or latest.get("created_at")) if latest else None,
        "last_audit_id": latest["analysis_id"] if latest else None,
        "rank_visibility": visibility,
        "tracked_keywords": tracked,
        "open_alerts": len(alerts),
        "critical_alerts": len(critical),
    }


def _avg(rows: List[Dict[str, Any]], key: str) -> Dict[str, Any]:
    vals = [r[key] for r in rows if isinstance(r.get(key), (int, float))]
    return {"value": round(sum(vals) / len(vals), 1) if vals else None, "clients_measured": len(vals), "clients": len(rows)}


def summary(org_id: str, *, include_archived: bool = False) -> Dict[str, Any]:
    from app.identity.tenancy.white_label import get_persisted_white_label

    projects = get_registry().list_projects(org_id, include_archived=include_archived)
    rows = [client_row(org_id, p) for p in projects if p.get("status", "ACTIVE") == "ACTIVE"]
    archived = [{"project_id": p["project_id"], "name": p.get("name"), "domain": p["primary_domain"],
                 "archived_at": p.get("archived_at") or p.get("updated_at")} for p in projects if p.get("status", "ACTIVE") != "ACTIVE"]
    status_rank = {"ATTENTION": 0, "NO_AUDIT": 1, "AUDITING": 2, "OK": 3}
    rows.sort(key=lambda r: (status_rank[r["status"]], r["name"].lower()))
    wl = get_persisted_white_label(org_id)
    return {
        "clients": rows,
        "archived": archived,
        "totals": {
            "clients": len(rows),
            "needs_attention": sum(1 for r in rows if r["status"] == "ATTENTION"),
            "without_audit": sum(1 for r in rows if r["status"] == "NO_AUDIT"),
            "open_alerts": sum(r["open_alerts"] for r in rows),
            "average_site_health": _avg(rows, "site_health"),
            "average_ai_visibility": _avg(rows, "ai_visibility"),
        },
        "branding": {"brand_name": wl.get("brand_name"), "enabled": wl.get("is_enabled"),
                     "custom_domain": wl.get("custom_domain"), "domain_verified": bool(wl.get("dns_verified_at"))},
        "note": "Site health is the canonical score of each client's latest completed audit. Averages cover only clients "
                "that have the value.",
    }


def add_client(org_id: str, *, name: str, domain: str, actor: Optional[str]) -> Dict[str, Any]:
    project = get_registry().create_project(org_id, primary_domain=domain, name=name, actor=actor)
    return client_row(org_id, project)


def archive_client(org_id: str, project_id: str, actor: Optional[str]) -> Dict[str, Any]:
    return get_registry().archive_project(org_id, project_id, actor=actor)


def restore_client(org_id: str, project_id: str, actor: Optional[str]) -> Dict[str, Any]:
    return get_registry().restore_project(org_id, project_id, actor=actor)
