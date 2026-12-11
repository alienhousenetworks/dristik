"""Workspace modules in the audit book.

The audit book is built per audit run. The continuous modules (AI visibility monitoring, perception, citation
sources, Brand Knowledge Vault, conversations and fan-out, AI shopping, Agent Pages) hold data per project.
This module finds the project the audited site belongs to and takes a snapshot of each module, using the
same functions the workspace screens call (same 30-day window), so the PDF and the screens show the same
numbers.

A module that fails or has no data is recorded as such; it never stops the book from rendering.
"""
from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import urlsplit

logger = logging.getLogger("dristik.reports.workspace")
WINDOW_DAYS = 30
FANOUT_DAYS = 90
# Keys that change with the clock rather than with the data; left out of the cache fingerprint.
_VOLATILE = {"checked_hours_ago", "next_check_in_hours", "filters", "fresh", "as_of", "harvested"}


def _host(url: str) -> str:
    try:
        u = url if "://" in url else f"https://{url}"
        return (urlsplit(u).hostname or "").lower().removeprefix("www.")
    except ValueError:
        return ""


def find_project(org_id: str, website_url: str) -> Optional[Dict[str, Any]]:
    from app.workspace.store import get_registry

    host = _host(website_url)
    if not host or not org_id:
        return None
    try:
        projects = get_registry().list_projects(org_id)
    except Exception:  # noqa: BLE001
        return None
    for p in projects:
        hosts = {_host(p.get("primary_domain") or "")} | {_host(d.get("hostname") or "") for d in p.get("domains") or []}
        if host in hosts:
            return p
    return None


def _safe(out: Dict[str, Any], name: str, fn: Callable[[], Any]) -> None:
    try:
        out[name] = fn()
    except Exception as exc:  # noqa: BLE001 - one module must never break the book
        logger.warning("Workspace module %s skipped in the book: %s", name, exc)
        out[name] = {"_error": f"{exc.__class__.__name__}: {str(exc)[:200]}"}


MODULE_KEYS = ("ai_visibility", "regional", "perception", "sources", "brand_vault", "journeys", "shopping", "agent_pages",
               "crawler_telemetry", "readiness", "ai_files", "geo_studio", "attribution", "backlinks")


def collect(org_id: str, website_url: str) -> Optional[Dict[str, Any]]:
    """Snapshot of every workspace module for the project that owns ``website_url`` (None when there is none)."""
    project = find_project(org_id, website_url)
    if not project:
        return None
    return collect_project(org_id, project)


def collect_project(org_id: str, project: Dict[str, Any], modules: Optional[List[str]] = None) -> Dict[str, Any]:
    """Snapshot of the given modules (all when None) for one project."""
    pid = project["project_id"]
    wanted = set(modules or MODULE_KEYS)
    user = SimpleNamespace(org_id=org_id, user_id="report:book", email=None, is_active=True)
    m: Dict[str, Any] = {}

    def ai_visibility() -> Dict[str, Any]:
        from app.api.routes.workspace import ai_visibility as r

        return r.overview(pid, f=r.Filters(WINDOW_DAYS, None, None, None, None, None, None), user=user)

    def regional() -> Dict[str, Any]:
        from app.api.routes.workspace import geo_intelligence as gi

        f = gi.GeoFilters(WINDOW_DAYS, None, None, None, None, None, None, None, None)
        out = gi.countries(pid, f=f, user=user)
        try:
            out["opportunities"] = gi.opportunities(pid, f=f, user=user)
        except Exception as exc:  # noqa: BLE001
            out["opportunities"] = {"_error": str(exc)[:200]}
        return out

    def perception() -> Dict[str, Any]:
        from app.api.routes.workspace import geo_intelligence as gi
        from app.api.routes.workspace import perception as r

        return r.dashboard(pid, f=gi.GeoFilters(WINDOW_DAYS, None, None, None, None, None, None, None, None), user=user)

    def sources() -> Dict[str, Any]:
        from app.api.routes.workspace import source_intelligence as r

        return r.sources_overview(pid, f=r.SourceFilters(WINDOW_DAYS, None, None, None, None, None, None, None, None, None, None), user=user)

    def brand_vault() -> Dict[str, Any]:
        from app.api.routes.workspace import brand_vault as r

        return {"overview": r.overview(pid, days=WINDOW_DAYS, user=user),
                "factcheck": r.factcheck_dashboard(pid, days=WINDOW_DAYS, user=user)}

    def journeys() -> Dict[str, Any]:
        from app.api.routes.workspace import journeys as r

        out: Dict[str, Any] = {"conversations": r.list_conversations(pid, user=user)["conversations"]}
        try:
            out["opportunities"] = r.opportunities(pid, days=FANOUT_DAYS, country=None, user=user).get("opportunities") or []
        except Exception as exc:  # noqa: BLE001 - no fan-out data yet
            out["opportunities"], out["opportunities_note"] = [], str(getattr(exc, "detail", exc))[:200]
        return out

    def shopping() -> Dict[str, Any]:
        from app.shopping import health, insights

        return {"overview": insights.overview(org_id, project, WINDOW_DAYS),
                "skus": insights.sku_visibility(org_id, project, WINDOW_DAYS),
                "health": health.report(org_id, project, WINDOW_DAYS)}

    def agent_pages() -> Dict[str, Any]:
        from app.agent_pages import service

        return {"overview": service.overview(org_id, pid), "tokens": service.token_report(org_id, pid)}

    def crawler_telemetry() -> Dict[str, Any]:
        from app.crawler_telemetry import analytics, store as ct

        if not ct.sources(org_id, pid):
            return {}
        f = analytics.Filters(WINDOW_DAYS)
        return {"summary": analytics.summary(org_id, pid, f), "verification": analytics.verification_status(org_id, pid, f),
                "errors": analytics.errors(org_id, pid, f),
                "alerts": [a for a in ct.alerts(org_id, pid) if a["status"] != "resolved"][:20]}

    def readiness() -> Dict[str, Any]:
        from app.readiness import service as rd, store as rs

        ov = rd.overview(org_id, project)
        if not ov.get("pages_graded"):
            return {}
        recs = [r for r in rs.recs(org_id, pid, limit=500) if r.get("status") in ("open", "in_progress")]
        recs.sort(key=lambda r: (-(r.get("priority_score") or 0), str(r.get("url") or "")))
        keep = ("priority", "url", "finding", "suggested_correction", "expected_outcome", "dimension", "status")
        return {"overview": {k: ov.get(k) for k in ("pages_graded", "average", "bands", "dimensions", "lowest", "queue", "actual_citations",
                                                     "model", "scoring_version")},
                "open_recommendations": [{k: r.get(k) for k in keep} for r in recs[:40]], "open_total": len(recs)}

    def ai_files() -> Dict[str, Any]:
        from app.ai_files import service as af

        ov = af.overview(org_id, pid)
        if not ov.get("releases") and not ov.get("last_validation"):
            return {}
        return ov

    def geo_studio() -> Dict[str, Any]:
        from app.geo_studio import content as gc, outreach as go

        items = gc.list_content(org_id, pid)
        perf = go.performance(org_id, pid)
        if not items and not perf.get("prospects"):
            return {}
        pubs = gc.publishes(org_id, pid)
        return {"content": [{k: c.get(k) for k in ("content_id", "title", "format", "status", "target_prompt", "target_keyword", "current_version",
                                                      "approved_version", "published_version", "published_url", "published_at", "updated_at", "gate_summary")}
                            for c in items],
                "publishes": [{k: p.get(k) for k in ("content_id", "version", "provider", "operation", "status", "published_url", "created_at", "verification")}
                              for p in pubs[:40]],
                "outreach": perf, "campaigns": go.campaigns(org_id, pid)}

    def attribution() -> Dict[str, Any]:
        from datetime import timedelta

        from app.bi import store as bi_store
        from app.enterprise_integrations import attribution as at

        if modules is None:  # the audit book is shared with everyone who can open the audit, so it follows the strictest role rule
            roles = set(bi_store.settings(org_id)["sensitive_roles"])
            if not set(bi_store.ALL_ROLES) <= roles:
                return {"_restricted": sorted(roles)}
        end = datetime.now(timezone.utc).date()
        start = end - timedelta(days=WINDOW_DAYS)
        crm = at.crm_rows(org_id, pid, start.isoformat(), (end + timedelta(days=1)).isoformat())
        ana = at.analytics_rows(org_id, pid, start.isoformat(), (end + timedelta(days=1)).isoformat(), ["channel"])
        if crm["status"] == "NOT_CONNECTED" and ana["status"] == "NOT_CONNECTED":
            return {}
        return {"crm": crm, "analytics": ana, "start": start.isoformat(), "end": end.isoformat()}

    def backlinks() -> Dict[str, Any]:
        # Cached data only: generating a PDF must never trigger a paid link-index request.
        from app.research import backlinks as bl, warehouse as wh

        domains = [d.get("hostname") for d in project.get("domains") or [] if d.get("hostname")] or [project.get("primary_domain")]
        targets = [t for t in dict.fromkeys(wh.host(d) for d in domains) if t]
        summ = bl.summary(org_id, project["primary_domain"], cache_only=True)
        verified: List[Dict[str, Any]] = []
        if targets and wh.enabled():
            with wh.connect() as c:
                verified = c.all(f"SELECT source_url, target_url, link_state, http_status, anchor, dofollow, rel, last_verified FROM link_edges "
                                 f"WHERE scope = ? AND target_domain IN ({wh._in(targets)}) AND last_verified IS NOT NULL "
                                 f"ORDER BY last_verified DESC LIMIT 2000", (wh.DRISTIK_SCOPE, *targets))
        decisions = bl.decision_store().all(org_id, pid)
        if not summ.get("metrics") and not verified and not decisions:
            return {}
        states: Dict[str, int] = {}
        for v in verified:
            states[v.get("link_state") or "unknown"] = states.get(v.get("link_state") or "unknown", 0) + 1
        return {"summary": {k: summ.get(k) for k in ("status", "metrics", "fetched_at", "evidence_class", "reason")},
                "verified_states": states, "verified": verified[:60], "verified_total": len(verified),
                "decisions": {"disavow": sum(1 for d in decisions.values() if d.get("decision") == "disavow"),
                              "keep": sum(1 for d in decisions.values() if d.get("decision") == "keep"), "reviewed": len(decisions)}}

    fns = {"readiness": readiness, "ai_files": ai_files, "geo_studio": geo_studio, "attribution": attribution, "backlinks": backlinks,
           "crawler_telemetry": crawler_telemetry, "ai_visibility": ai_visibility, "regional": regional, "perception": perception, "sources": sources,
           "brand_vault": brand_vault, "journeys": journeys, "shopping": shopping, "agent_pages": agent_pages}
    for name in MODULE_KEYS:
        if name in wanted:
            _safe(m, name, fns[name])
    snap = {"project_id": pid, "project_name": project.get("name"), "window_days": WINDOW_DAYS,
            "as_of": datetime.now(timezone.utc).isoformat(timespec="minutes"), "modules": m}
    snap["fingerprint"] = fingerprint(snap)
    return snap


def _strip(v: Any) -> Any:
    if isinstance(v, dict):
        return {k: _strip(x) for k, x in v.items() if k not in _VOLATILE}
    if isinstance(v, list):
        return [_strip(x) for x in v]
    return v


def fingerprint(snap: Optional[Dict[str, Any]]) -> str:
    """Changes when the workspace data in the book would change; used in the PDF cache key."""
    if not snap:
        return "none"
    raw = json.dumps(_strip({"p": snap.get("project_id"), "m": snap.get("modules")}), sort_keys=True, default=str)
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def module_states(snap: Optional[Dict[str, Any]]) -> List[Dict[str, str]]:
    """One line per module: included, not set up, or failed (for the book's coverage note)."""
    labels = {"ai_visibility": "AI visibility monitoring", "regional": "Regional AI visibility", "perception": "AI perception", "sources": "Citation sources",
              "brand_vault": "Brand Knowledge Vault", "journeys": "Conversations & query fan-out",
              "shopping": "AI shopping", "agent_pages": "Agent Pages", "crawler_telemetry": "AI crawler telemetry",
              "readiness": "AI readiness grades", "ai_files": "AI files (llms.txt & robots policy)", "geo_studio": "GEO Content Studio & outreach",
              "attribution": "Revenue attribution (CRM & analytics)", "backlinks": "Backlinks (index & verified links)"}
    out = []
    for k, label in labels.items():
        v = ((snap or {}).get("modules") or {}).get(k)
        state = "failed" if isinstance(v, dict) and "_error" in v else "included" if v else "not set up"
        out.append({"key": k, "label": label, "state": state})
    return out
