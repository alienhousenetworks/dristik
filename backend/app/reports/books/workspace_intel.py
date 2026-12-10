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
               "crawler_telemetry")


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

    fns = {"crawler_telemetry": crawler_telemetry, "ai_visibility": ai_visibility, "regional": regional, "perception": perception, "sources": sources,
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
              "shopping": "AI shopping", "agent_pages": "Agent Pages", "crawler_telemetry": "AI crawler telemetry"}
    out = []
    for k, label in labels.items():
        v = ((snap or {}).get("modules") or {}).get(k)
        state = "failed" if isinstance(v, dict) and "_error" in v else "included" if v else "not set up"
        out.append({"key": k, "label": label, "state": state})
    return out
