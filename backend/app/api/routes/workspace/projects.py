"""Project registry API: projects, domains, competitors, markets and brand profile.

Mounted at /api/v1/projects and /api/projects. All records belong to the signed-in user's
organization; ids from another organization return 404.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field

from app.identity.authorizer import UserIdentity
from app.identity.deps import require_permission
from app.workspace.hostnames import InvalidHostname
from app.workspace.markets import InvalidMarket, catalogue
from app.workspace.store import ProjectNotFound, RegistryConflict, RegistryLimit, get_registry

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/projects", tags=["Projects"])

_read = require_permission("audit:read")
_write = require_permission("audit:create")
_manage = require_permission("org:manage")


class ProjectCreate(BaseModel):
    primary_domain: str = Field(..., max_length=300)
    name: Optional[str] = Field(None, max_length=120)
    site_type: str = Field("unspecified", max_length=40)
    country: str = Field("US", max_length=2)
    language: Optional[str] = Field(None, max_length=5)
    device: str = Field("desktop", max_length=10)


class ProjectUpdate(BaseModel):
    name: Optional[str] = Field(None, max_length=120)
    site_type: Optional[str] = Field(None, max_length=40)
    reporting_currency: Optional[str] = Field(None, min_length=3, max_length=3)


class DomainAdd(BaseModel):
    hostname: str = Field(..., max_length=300)


class CompetitorItem(BaseModel):
    domain: str = Field(..., max_length=300)
    name: Optional[str] = Field(None, max_length=120)


class CompetitorSet(BaseModel):
    competitors: List[CompetitorItem] = Field(default_factory=list, max_length=10)


class MarketAdd(BaseModel):
    country: str = Field(..., max_length=2)
    language: Optional[str] = Field(None, max_length=5)
    device: str = Field("desktop", max_length=10)
    search_engine: str = Field("google", max_length=10)
    location_name: str = Field("", max_length=120)
    make_default: bool = False


class BrandSet(BaseModel):
    brand_name: str = Field(..., min_length=1, max_length=120)
    aliases: List[str] = Field(default_factory=list, max_length=20)
    description: str = Field("", max_length=1000)
    industry: str = Field("", max_length=80)
    focus_areas: List[str] = Field(default_factory=list, max_length=12)


class LayoutSave(BaseModel):
    widgets: List[Dict[str, Any]] = Field(default_factory=list, max_length=40)


def _translate(exc: Exception) -> HTTPException:
    if isinstance(exc, ProjectNotFound):
        return HTTPException(status_code=404, detail="Project or record not found.")
    if isinstance(exc, (RegistryConflict,)):
        return HTTPException(status_code=409, detail=str(exc))
    if isinstance(exc, RegistryLimit):
        return HTTPException(status_code=422, detail=str(exc))
    if isinstance(exc, (InvalidHostname, InvalidMarket, ValueError)):
        return HTTPException(status_code=400, detail=str(exc))
    if isinstance(exc, PermissionError):
        return HTTPException(status_code=403, detail="Valid organization context required.")
    raise exc


def _call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except (ProjectNotFound, RegistryConflict, RegistryLimit, InvalidHostname, InvalidMarket, ValueError,
            PermissionError) as exc:
        raise _translate(exc) from exc


def _mirror_to_authority(user: UserIdentity, project: Dict[str, Any]) -> None:
    """Keep the legacy org-scoped brand/competitor profile in step with the default project.

    GEO, AEO and authority engines read ``external-authority`` profiles keyed by org id. The registry
    is the source of truth; this mirror lets those engines see the same values without a rewrite.
    """
    if not project.get("is_default"):
        return
    try:
        from app.connectors.authority.service import get_service

        svc = get_service()
        brand = project.get("brand")
        if brand:
            svc.save_brand(user.org_id, brand["brand_name"], brand.get("aliases") or [])
        svc.save_competitors(
            user.org_id,
            [{"name": c["name"], "domain": c["hostname"]} for c in project.get("competitors") or []],
        )
    except Exception:  # the registry write already succeeded; the mirror is best effort and logged
        logger.warning("Could not mirror project %s into the authority profile", project.get("project_id"), exc_info=True)


@router.get("/markets/catalogue")
def market_catalogue(user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    return catalogue()


@router.get("")
def list_projects(include_archived: bool = Query(False), user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    projects = _call(get_registry().list_projects, user.org_id, include_archived=include_archived)
    return {"projects": [_with_mode(user.org_id, p) for p in projects], "count": len(projects)}


def _with_mode(org: str, project: Dict[str, Any]) -> Dict[str, Any]:
    """STANDARD or PITCH (a temporary agency prospect workspace, restricted by the pitch guard)."""
    from app.agency_pitch.service import workspace_type

    try:
        return {**project, "workspace_mode": workspace_type(org, project["project_id"])}
    except Exception:  # noqa: BLE001
        return {**project, "workspace_mode": "STANDARD"}


@router.post("", status_code=201)
def create_project(body: ProjectCreate, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    from app.domain.commercial import plan_limits

    try:
        plan_limits.check_new_project(user.org_id)
    except plan_limits.PlanLimitReached as exc:
        raise HTTPException(status_code=402, detail={"code": exc.code, "limit": exc.limit, "message": str(exc)}) from exc
    return _call(
        get_registry().create_project,
        user.org_id,
        primary_domain=body.primary_domain,
        name=body.name,
        site_type=body.site_type,
        country=body.country,
        language=body.language,
        device=body.device,
        actor=user.user_id,
    )


class OrgAlertStatusBody(BaseModel):
    status: str = Field(..., pattern="^(open|acknowledged|resolved)$")


class OrgAlertRuleBody(BaseModel):
    name: str = Field(..., min_length=2, max_length=120)
    metric: str = Field(..., min_length=2, max_length=80)
    threshold: Optional[float] = None
    webhook_url: Optional[str] = Field(None, max_length=500)


@router.get("/alerts")
def org_list_alerts(
    status: Optional[str] = Query(None),
    user: UserIdentity = Depends(_read),
) -> Dict[str, Any]:
    from app.workspace import monitoring

    store = monitoring.get_monitor_store()
    return {
        "alerts": store.list_org_alerts(user.org_id, status_filter=status),
        "rule_labels": monitoring.RULE_LABELS,
    }


@router.get("/alerts/rules")
def org_list_alert_rules(user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    from app.workspace import monitoring

    return {
        "rules": monitoring.get_monitor_store().list_org_rules(user.org_id),
        "rule_labels": monitoring.RULE_LABELS,
    }


@router.post("/alerts/rules", status_code=201)
def org_create_alert_rule(body: OrgAlertRuleBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    from app.workspace import monitoring

    return _call(
        monitoring.get_monitor_store().create_org_rule,
        user.org_id,
        name=body.name,
        metric=body.metric,
        threshold=body.threshold,
        webhook_url=body.webhook_url,
        actor=user.user_id,
    )


@router.delete("/alerts/rules/{rule_id}")
def org_delete_alert_rule(rule_id: str, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    from app.workspace import monitoring

    deleted = monitoring.get_monitor_store().delete_org_rule(user.org_id, rule_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Alert rule not found.")
    return {"deleted": True, "rule_id": rule_id}


@router.patch("/alerts/{alert_id}")
def org_update_alert_status(
    alert_id: str,
    body: OrgAlertStatusBody,
    user: UserIdentity = Depends(_write),
) -> Dict[str, Any]:
    from app.workspace import monitoring

    return _call(monitoring.get_monitor_store().set_org_alert_status, user.org_id, alert_id, body.status, user.user_id)


@router.post("/alerts/{alert_id}/ack")
def org_ack_alert(alert_id: str, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    from app.workspace import monitoring

    return _call(monitoring.get_monitor_store().set_org_alert_status, user.org_id, alert_id, "acknowledged", user.user_id)


@router.get("/{project_id}")
def get_project(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    return _with_mode(user.org_id, _call(get_registry().get_project, user.org_id, project_id))


@router.patch("/{project_id}")
def update_project(project_id: str, body: ProjectUpdate, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    return _call(get_registry().update_project, user.org_id, project_id, name=body.name,
                 site_type=body.site_type, reporting_currency=body.reporting_currency, actor=user.user_id)


@router.post("/{project_id}/archive")
def archive_project(project_id: str, user: UserIdentity = Depends(_manage)) -> Dict[str, Any]:
    return _call(get_registry().archive_project, user.org_id, project_id, actor=user.user_id)


@router.post("/{project_id}/restore")
def restore_project(project_id: str, user: UserIdentity = Depends(_manage)) -> Dict[str, Any]:
    return _call(get_registry().restore_project, user.org_id, project_id, actor=user.user_id)


@router.post("/{project_id}/default")
def set_default(project_id: str, user: UserIdentity = Depends(_manage)) -> Dict[str, Any]:
    project = _call(get_registry().set_default_project, user.org_id, project_id, actor=user.user_id)
    _mirror_to_authority(user, project)
    return project


@router.post("/{project_id}/domains", status_code=201)
def add_domain(project_id: str, body: DomainAdd, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    return _call(get_registry().add_domain, user.org_id, project_id, body.hostname, actor=user.user_id)


@router.delete("/{project_id}/domains/{domain_id}")
def remove_domain(project_id: str, domain_id: str, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    return _call(get_registry().remove_domain, user.org_id, project_id, domain_id, actor=user.user_id)


@router.put("/{project_id}/competitors")
def set_competitors(project_id: str, body: CompetitorSet, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    project = _call(get_registry().set_competitors, user.org_id, project_id,
                    [c.model_dump() for c in body.competitors], actor=user.user_id)
    _mirror_to_authority(user, project)
    return project


@router.post("/{project_id}/markets", status_code=201)
def add_market(project_id: str, body: MarketAdd, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    return _call(get_registry().add_market, user.org_id, project_id, country=body.country, language=body.language,
                 device=body.device, search_engine=body.search_engine, location_name=body.location_name,
                 make_default=body.make_default, actor=user.user_id)


@router.post("/{project_id}/markets/{market_id}/default")
def default_market(project_id: str, market_id: str, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    return _call(get_registry().set_default_market, user.org_id, project_id, market_id, actor=user.user_id)


@router.delete("/{project_id}/markets/{market_id}")
def remove_market(project_id: str, market_id: str, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    return _call(get_registry().remove_market, user.org_id, project_id, market_id, actor=user.user_id)


@router.put("/{project_id}/brand")
def set_brand(project_id: str, body: BrandSet, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    project = _call(get_registry().set_brand, user.org_id, project_id, brand_name=body.brand_name,
                    aliases=body.aliases, description=body.description, industry=body.industry,
                    focus_areas=body.focus_areas, actor=user.user_id)
    _mirror_to_authority(user, project)
    return project


@router.get("/{project_id}/events")
def project_events(project_id: str, limit: int = Query(100, ge=1, le=500),
                   user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    return {"events": _call(get_registry().list_events, user.org_id, project_id, limit)}


@router.get("/{project_id}/layout")
def get_layout(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    layout = _call(get_registry().get_layout, user.org_id, project_id, user.user_id)
    return {"widgets": layout, "customized": layout is not None}


@router.put("/{project_id}/layout")
def save_layout(project_id: str, body: LayoutSave, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    from app.workspace.widgets import validate_layout

    widgets = _call(validate_layout, body.widgets)
    return {"widgets": _call(get_registry().save_layout, user.org_id, project_id, user.user_id, widgets),
            "customized": True}


@router.get("/{project_id}/onboarding")
def project_onboarding(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    from app.workspace.onboarding import onboarding_status

    project = _call(get_registry().get_project, user.org_id, project_id)
    return onboarding_status(user.org_id, project)


search_router = APIRouter(prefix="/search", tags=["Projects"])


@search_router.get("")
def universal_search(
    q: str = Query(..., min_length=1, max_length=200),
    country: Optional[str] = Query(None, max_length=2),
    user: UserIdentity = Depends(_read),
) -> Dict[str, Any]:
    from app.workspace.search import search

    projects = _call(get_registry().list_projects, user.org_id)
    return search(user.org_id, q, projects, country=country)


@router.get("/{project_id}/dashboard")
def project_dashboard(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    """Command Center payload: layout, KPI envelopes and setup checklist for one project."""
    from app.identity.authorizer import Authorizer
    from app.workspace.kpis import collect_kpis
    from app.workspace.onboarding import onboarding_status
    from app.workspace.widgets import DEFAULT_LAYOUT, WIDGETS, catalogue as widget_catalogue

    registry = get_registry()
    project = _call(registry.get_project, user.org_id, project_id)
    saved = _call(registry.get_layout, user.org_id, project_id, user.user_id)
    layout = [w for w in (saved or DEFAULT_LAYOUT)
              if Authorizer.can_perform(user, WIDGETS[w["widget_id"]]["permission"])]
    visible = [w["widget_id"] for w in layout if not w.get("hidden")]
    return {
        "project": project,
        "layout": layout,
        "layout_customized": saved is not None,
        "widget_catalogue": widget_catalogue(),
        "kpis": collect_kpis(user.org_id, project, widget_ids=visible),
        "onboarding": onboarding_status(user.org_id, project) if "list.onboarding" in visible else None,
    }


@router.get("/{project_id}/trend")
def project_trend(project_id: str, days: int = Query(180, ge=7, le=730),
                  user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    from app.workspace.kpis import trend_series

    project = _call(get_registry().get_project, user.org_id, project_id)
    return trend_series(user.org_id, project, days=days)


# ------------------------------------------------------------------ search performance (GSC + GA4)
class PerformanceSync(BaseModel):
    providers: Optional[List[str]] = None
    period_days: int = 28


class PropertyBind(BaseModel):
    property_id: Optional[str] = Field(default=None, max_length=300)
    label: str = Field(default="", max_length=200)


@router.get("/{project_id}/search-performance")
def search_performance(project_id: str, period_days: int = Query(28),
                       user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    from app.workspace.search_performance import build

    project = _call(get_registry().get_project, user.org_id, project_id)
    return _call(build, user.org_id, project, period_days)


@router.post("/{project_id}/search-performance/sync")
def search_performance_sync(project_id: str, body: PerformanceSync,
                            user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    from app.workspace.search_performance import sync

    project = _call(get_registry().get_project, user.org_id, project_id)
    if project["status"] != "ACTIVE":
        raise HTTPException(status_code=409, detail="Restore the project before syncing it.")
    return _call(sync, user.org_id, project, providers=body.providers, period_days=body.period_days)


@router.put("/{project_id}/properties/{provider}")
def bind_property(project_id: str, provider: str, body: PropertyBind,
                  user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    """Choose which Search Console / GA4 property this project reads. Only properties the
    organization's own Google connection returned can be chosen."""
    from app.workspace.search_performance import _catalog_properties

    if body.property_id:
        known = {p["property_id"] for p in _catalog_properties(user.org_id, provider)}
        if body.property_id not in known:
            raise HTTPException(status_code=400, detail="That property is not available to this organization's "
                                                        "Google connection. Sync once to list its properties.")
    return _call(get_registry().set_property, user.org_id, project_id, provider, body.property_id,
                 label=body.label, actor=user.user_id)


# ------------------------------------------------------------------ competitive intelligence
class SuggestionReject(BaseModel):
    hostname: str = Field(..., min_length=3, max_length=253)


@router.get("/{project_id}/competitive/choice-share")
def competitive_choice_share(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    from app.workspace.competitive import choice_share

    project = _call(get_registry().get_project, user.org_id, project_id)
    return choice_share(user.org_id, project)


@router.get("/{project_id}/competitive/battlecards")
def competitive_battlecards(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    from app.workspace.competitive import battlecards

    project = _call(get_registry().get_project, user.org_id, project_id)
    return battlecards(user.org_id, project)


@router.get("/{project_id}/competitive/suggestions")
def competitive_suggestions(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    from app.workspace.competitive import suggestions

    registry = get_registry()
    project = _call(registry.get_project, user.org_id, project_id)
    return suggestions(user.org_id, project, registry.rejected_suggestions(user.org_id, project_id))


@router.post("/{project_id}/competitive/suggestions/reject")
def reject_competitor_suggestion(project_id: str, body: SuggestionReject,
                                 user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    rejected = _call(get_registry().reject_suggestion, user.org_id, project_id, body.hostname, actor=user.user_id)
    return {"rejected": rejected}


# ------------------------------------------------------------------ first-party AI traffic
class SiteKeyCreate(BaseModel):
    label: str = Field("", max_length=80)


def _api_base(request: Request) -> str:
    from app.core.config import settings

    configured = (getattr(settings, "PUBLIC_API_URL", None) or "").strip()
    return configured.rstrip("/") if configured else str(request.base_url).rstrip("/") + "/api/v1"


@router.get("/{project_id}/site-keys")
def list_site_keys(project_id: str, request: Request, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    from app.workspace.ai_traffic import snippet

    keys = _call(get_registry().list_site_keys, user.org_id, project_id)
    base = _api_base(request)
    return {"keys": [{**k, "snippet": snippet(k["site_key"], base) if not k["revoked_at"] else None} for k in keys]}


@router.post("/{project_id}/site-keys", status_code=201)
def create_site_key(project_id: str, body: SiteKeyCreate, request: Request,
                    user: UserIdentity = Depends(_manage)) -> Dict[str, Any]:
    from app.workspace.ai_traffic import snippet

    created = _call(get_registry().create_site_key, user.org_id, project_id, label=body.label, actor=user.user_id)
    return {**created, "snippet": snippet(created["site_key"], _api_base(request))}


@router.delete("/{project_id}/site-keys/{site_key}", status_code=204, response_model=None)
def revoke_site_key(project_id: str, site_key: str, user: UserIdentity = Depends(_manage)):
    _call(get_registry().revoke_site_key, user.org_id, project_id, site_key, actor=user.user_id)
    return Response(status_code=204)


@router.get("/{project_id}/ai-traffic")
def project_ai_traffic(project_id: str, period_days: int = Query(28), model: str = Query("last_touch"),
                       user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    from app.workspace import ai_traffic

    registry = get_registry()
    project = _call(registry.get_project, user.org_id, project_id)
    keys = registry.list_site_keys(user.org_id, project_id)
    return _call(ai_traffic.build, {**project, "org_id": user.org_id}, keys, period_days=period_days, model=model)


# ------------------------------------------------------------------ monitoring & alerts
class MonitorSettingsBody(BaseModel):
    rules: Optional[Dict[str, Dict[str, Any]]] = None
    webhook_url: Optional[str] = Field(None, max_length=500)
    clear_webhook: bool = False


@router.get("/{project_id}/alerts")
def project_alerts(project_id: str, include_acknowledged: bool = Query(True),
                   user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    from app.workspace import monitoring

    project = _call(get_registry().get_project, user.org_id, project_id)
    if project["status"] == "ACTIVE":
        monitoring.evaluate_if_due(user.org_id, project)
    store = monitoring.get_monitor_store()
    return {"alerts": store.list(user.org_id, project_id, include_acknowledged=include_acknowledged),
            "last_evaluated_at": store.settings(user.org_id, project_id)["last_evaluated_at"],
            "rule_labels": monitoring.RULE_LABELS}


@router.post("/{project_id}/alerts/evaluate")
def evaluate_project_alerts(project_id: str, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    from app.workspace import monitoring

    project = _call(get_registry().get_project, user.org_id, project_id)
    return monitoring.evaluate(user.org_id, project)


@router.post("/{project_id}/alerts/{alert_id}/acknowledge")
def acknowledge_alert(project_id: str, alert_id: str, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    from app.workspace import monitoring

    _call(get_registry().get_project, user.org_id, project_id)
    alert = monitoring.get_monitor_store().acknowledge(user.org_id, project_id, alert_id, user.user_id)
    if not alert:
        raise HTTPException(status_code=404, detail="Alert not found.")
    return alert


@router.get("/{project_id}/monitoring")
def monitoring_settings(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    from app.workspace import monitoring

    _call(get_registry().get_project, user.org_id, project_id)
    return {**monitoring.get_monitor_store().settings(user.org_id, project_id), "rule_labels": monitoring.RULE_LABELS}


@router.put("/{project_id}/monitoring")
def save_monitoring_settings(project_id: str, body: MonitorSettingsBody,
                             user: UserIdentity = Depends(_manage)) -> Dict[str, Any]:
    from app.workspace import monitoring

    _call(get_registry().get_project, user.org_id, project_id)
    return _call(monitoring.get_monitor_store().save_settings, user.org_id, project_id, rules=body.rules,
                 webhook_url=body.webhook_url, clear_webhook=body.clear_webhook)


@router.post("/{project_id}/monitoring/test-webhook")
def test_monitoring_webhook(project_id: str, user: UserIdentity = Depends(_manage)) -> Dict[str, Any]:
    from app.workspace import monitoring

    project = _call(get_registry().get_project, user.org_id, project_id)
    sample = {"alert_id": "test", "rule": "test", "severity": "info", "title": "Dristik test alert",
              "detail": "If you can read this, alert delivery works.", "evidence": {}, "created_at": None}
    return monitoring.deliver_alert(user.org_id, project, sample, test=True)


@router.get("/{project_id}/history/compare")
def compare_project_audits(project_id: str, baseline: str = Query(...), current: str = Query(...),
                           user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    from app.workspace.history import compare

    project = _call(get_registry().get_project, user.org_id, project_id)
    return _call(compare, user.org_id, project, baseline, current)


# ------------------------------------------------------------------ GEO pages, passages & AI crawlers
@router.get("/{project_id}/geo/pages")
def project_geo_pages(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    from app.workspace.geo_pages import page_view

    project = _call(get_registry().get_project, user.org_id, project_id)
    return page_view(user.org_id, project)


@router.get("/{project_id}/ai-crawlers")
def list_crawler_logs(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    from app.workspace import ai_crawlers

    _call(get_registry().get_project, user.org_id, project_id)
    uploads = ai_crawlers.list_uploads(user.org_id, project_id)
    return {"status": "MEASURED" if uploads else "NOT_CONFIGURED",
            "reason": None if uploads else "Upload a server or CDN access log to see which AI crawlers visit the site.",
            "uploads": uploads, "identity_note": "Bots are identified by user agent, which can be spoofed."}


@router.post("/{project_id}/ai-crawlers/logs", status_code=201)
async def upload_crawler_log(project_id: str, request: Request, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    """Raw log body (plain text or gzip). Filename in the ``X-Filename`` header."""
    import asyncio

    from app.workspace import ai_crawlers

    _call(get_registry().get_project, user.org_id, project_id)
    declared = int(request.headers.get("content-length") or 0)
    if declared > ai_crawlers.MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="Upload is larger than 25 MB.")
    raw = bytearray()
    async for chunk in request.stream():
        raw.extend(chunk)
        if len(raw) > ai_crawlers.MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=413, detail="Upload is larger than 25 MB.")
    if not raw:
        raise HTTPException(status_code=400, detail="Empty upload.")
    try:
        return await asyncio.to_thread(ai_crawlers.store_upload, user.org_id, project_id,
                                       request.headers.get("x-filename") or "access.log", bytes(raw), user.user_id)
    except ai_crawlers.LogRejected as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except (OSError, EOFError) as exc:
        raise HTTPException(status_code=422, detail="The file could not be decompressed.") from exc


@router.delete("/{project_id}/ai-crawlers/logs/{upload_id}", status_code=204, response_model=None)
def delete_crawler_log(project_id: str, upload_id: str, user: UserIdentity = Depends(_write)):
    from app.workspace import ai_crawlers

    _call(get_registry().get_project, user.org_id, project_id)
    if not ai_crawlers.delete_upload(user.org_id, project_id, upload_id):
        raise HTTPException(status_code=404, detail="Upload not found.")
    return Response(status_code=204)


# ------------------------------------------------------------------ keyword research
class KeywordMagicBody(BaseModel):
    seed: str = Field(..., min_length=1, max_length=80)
    match: str = "broad"
    country: Optional[str] = Field(None, min_length=2, max_length=2)
    language: Optional[str] = Field(None, min_length=2, max_length=2)
    sort: str = "volume"
    limit: int = Field(100, ge=1, le=500)
    offset: int = Field(0, ge=0, le=10000)
    questions_only: bool = False
    min_volume: Optional[int] = Field(None, ge=0)
    max_volume: Optional[int] = Field(None, ge=0)
    min_kd: Optional[int] = Field(None, ge=0, le=100)
    max_kd: Optional[int] = Field(None, ge=0, le=100)
    intent: Optional[str] = None
    include: List[str] = Field(default_factory=list, max_length=5)
    exclude: List[str] = Field(default_factory=list, max_length=5)
    refresh: bool = False


class SaveKeywordsBody(BaseModel):
    keywords: List[str] = Field(..., min_length=1, max_length=500)
    country: str = Field(..., min_length=2, max_length=2)
    tags: List[str] = Field(default_factory=list, max_length=10)
    source: str = Field("manual", max_length=20)
    track: bool = False


class KeywordRef(BaseModel):
    keyword: str = Field(..., max_length=80)
    country: str = Field(..., min_length=2, max_length=2)


class UpdateKeywordsBody(BaseModel):
    keywords: List[KeywordRef] = Field(..., min_length=1, max_length=500)
    tracked: Optional[bool] = None
    remove: bool = False


@router.get("/{project_id}/keywords/overview")
def keyword_overview(project_id: str, keyword: str = Query(..., max_length=80), country: Optional[str] = Query(None),
                     language: Optional[str] = Query(None), refresh: bool = Query(False),
                     user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    """Third-party keyword estimates. Requires write access because each uncached call spends credits."""
    from app.research import client, keywords

    project = _call(get_registry().get_project, user.org_id, project_id)
    market = _call(client.market_params, project, country, language)
    return _call(keywords.overview, user.org_id, keyword, market, refresh=refresh)


@router.post("/{project_id}/keywords/magic")
def keyword_magic(project_id: str, body: KeywordMagicBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    from app.research import client, keywords

    project = _call(get_registry().get_project, user.org_id, project_id)
    market = _call(client.market_params, project, body.country, body.language)
    filters = body.model_dump(include={"min_volume", "max_volume", "min_kd", "max_kd", "intent", "include", "exclude"})
    return _call(keywords.magic, user.org_id, body.seed, market, match=body.match, filters=filters, sort=body.sort,
                 limit=body.limit, offset=body.offset, questions_only=body.questions_only, refresh=body.refresh)


@router.get("/{project_id}/keywords")
def saved_keywords(project_id: str, tracked_only: bool = Query(False), user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    return {"keywords": _call(get_registry().list_keywords, user.org_id, project_id, tracked_only=tracked_only)}


@router.post("/{project_id}/keywords")
def save_keywords(project_id: str, body: SaveKeywordsBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    from app.research.keywords import clean_keyword

    try:
        cleaned = sorted({clean_keyword(k) for k in body.keywords})
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    from app.workspace.markets import COUNTRIES

    if body.country.upper() not in COUNTRIES:
        raise HTTPException(status_code=422, detail=f"Unsupported country '{body.country}'.")
    return {"keywords": _call(get_registry().add_keywords, user.org_id, project_id, cleaned, country=body.country,
                              tags=body.tags, source=body.source, track=body.track, actor=user.user_id)}


@router.patch("/{project_id}/keywords")
def update_keywords(project_id: str, body: UpdateKeywordsBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    return {"keywords": _call(get_registry().update_keywords, user.org_id, project_id,
                              [k.model_dump() for k in body.keywords], tracked=body.tracked, remove=body.remove,
                              actor=user.user_id)}


class KeywordGapBody(BaseModel):
    competitors: List[str] = Field(default_factory=list, max_length=4)
    country: Optional[str] = Field(None, min_length=2, max_length=2)
    limit: int = Field(1000, ge=100, le=5000)
    refresh: bool = False


class StrategyBody(BaseModel):
    seeds: List[str] = Field(default_factory=list, max_length=5)
    use_saved: bool = False
    country: Optional[str] = Field(None, min_length=2, max_length=2)
    per_seed: int = Field(200, ge=20, le=500)
    save_as_tags: bool = False


@router.post("/{project_id}/keywords/gap")
def keyword_gap(project_id: str, body: KeywordGapBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    from app.research import client
    from app.research.gap import keyword_gap as run_gap

    project = _call(get_registry().get_project, user.org_id, project_id)
    competitors = body.competitors or [c["hostname"] for c in project.get("competitors") or []][:4]
    market = _call(client.market_params, project, body.country, None)
    return _call(run_gap, user.org_id, project["primary_domain"], competitors, market, limit=body.limit,
                 refresh=body.refresh)


@router.post("/{project_id}/keywords/strategy")
def keyword_strategy(project_id: str, body: StrategyBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    from app.research import client, keywords, strategy
    from app.workspace.connections import audits_for_hosts

    registry = get_registry()
    project = _call(registry.get_project, user.org_id, project_id)
    market = _call(client.market_params, project, body.country, None)
    rows: List[Dict[str, Any]] = []
    meta: Dict[str, Any] = {"status": "ESTIMATED", "reason": None}
    for seed in body.seeds:
        res = _call(keywords.magic, user.org_id, seed, market, match="broad", limit=body.per_seed)
        if res["status"] != "ESTIMATED":
            meta = {"status": res["status"], "reason": res["reason"], "action": res.get("action")}
            break
        rows.extend(res["rows"])
    if body.use_saved:
        saved = {k["keyword"] for k in registry.list_keywords(user.org_id, project_id) if k["country"] == market["country"]}
        known = {r["keyword"] for r in rows}
        rows.extend({"keyword": k, "search_volume": None, "keyword_difficulty": None, "intent": None}
                    for k in saved if k not in known)
    if not rows:
        return {**meta, "status": meta["status"] if meta["status"] != "ESTIMATED" else "NOT_MEASURED",
                "reason": meta.get("reason") or "Add seed keywords or save keywords first.", "pillars": []}
    unique = {r["keyword"]: r for r in rows}
    pages: List[Any] = []
    hosts = [d["hostname"] for d in project.get("domains") or []] or [project["primary_domain"]]
    latest = next((a for a in audits_for_hosts(user.org_id, hosts, limit=5, project_id=project.get("project_id")) if str(a.get("status")).lower() == "completed"), None)
    if latest:
        from app.workspace.geo_pages import _crawl_pages

        try:
            pages = _crawl_pages(latest["analysis_id"])
        except Exception:
            pages = []
    plan = strategy.build(list(unique.values()), pages)
    if body.save_as_tags:
        for pillar in plan["pillars"]:
            for c in pillar["clusters"]:
                _call(registry.add_keywords, user.org_id, project_id, [k["keyword"] for k in c["keywords"]][:500],
                      country=market["country"], tags=[f"pillar:{pillar['pillar']}"[:40], f"cluster:{c['name']}"[:40]],
                      source="strategy", actor=user.user_id)
    return {**meta, "market": market, "crawl_audit": latest["analysis_id"] if latest else None, **plan}


# ------------------------------------------------------------------ position tracking
class RankSettingsBody(BaseModel):
    frequency: str = "weekly"
    device: str = "desktop"


@router.get("/{project_id}/rankings")
def rankings(project_id: str, days: int = Query(30, ge=7, le=365), user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    from app.research import rank_tracking

    project = _call(get_registry().get_project, user.org_id, project_id)
    return rank_tracking.report(user.org_id, project, days=days)


@router.put("/{project_id}/rankings/settings")
def rank_settings(project_id: str, body: RankSettingsBody, user: UserIdentity = Depends(_manage)) -> Dict[str, Any]:
    from app.research import rank_tracking

    _call(get_registry().get_project, user.org_id, project_id)
    return _call(rank_tracking.get_store().save_settings, user.org_id, project_id, frequency=body.frequency,
                 device=body.device)


class RankDigestBody(BaseModel):
    enabled: bool = False
    recipients: List[str] = Field(default_factory=list, max_length=20)


class RankDigestSendBody(BaseModel):
    recipients: Optional[List[str]] = Field(None, max_length=10)


@router.get("/{project_id}/rankings/digest")
def rank_digest(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    """Ranking update email settings plus a preview of what the next email would say (no provider call)."""
    from app.research import rank_digest as digest, rank_tracking

    project = _call(get_registry().get_project, user.org_id, project_id)
    return {"settings": rank_tracking.get_store().digest_settings(user.org_id, project_id),
            "preview": digest.build(user.org_id, project)}


@router.put("/{project_id}/rankings/digest")
def rank_digest_settings(project_id: str, body: RankDigestBody, user: UserIdentity = Depends(_manage)) -> Dict[str, Any]:
    from app.research import rank_tracking

    _call(get_registry().get_project, user.org_id, project_id)
    return _call(rank_tracking.get_store().save_digest, user.org_id, project_id, enabled=body.enabled,
                 recipients=body.recipients)


@router.post("/{project_id}/rankings/digest/send")
def rank_digest_send(project_id: str, body: RankDigestSendBody, user: UserIdentity = Depends(_manage)) -> Dict[str, Any]:
    """Email the ranking update now: to the given addresses (a test) or to the saved recipients."""
    from app.research import rank_digest as digest, rank_tracking

    project = _call(get_registry().get_project, user.org_id, project_id)
    if body.recipients:
        bad = [r for r in body.recipients if not rank_tracking.EMAIL_RE.match(r.strip())]
        if bad:
            raise HTTPException(status_code=400, detail=f"Not a valid email address: {bad[0]}")
    out = digest.send(user.org_id, project, recipients=[r.strip() for r in body.recipients] if body.recipients else None)
    if out["status"] in ("NOT_CONFIGURED", "NOT_MEASURED"):
        raise HTTPException(status_code=400, detail=out["detail"])
    if out["status"] == "FAILED":
        raise HTTPException(status_code=502, detail=f"Email not sent: {out['detail']}")
    return out


@router.post("/{project_id}/rankings/check", status_code=202)
def rank_check_now(project_id: str, background: BackgroundTasks, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    """Check every tracked keyword now (spends provider credits; budgets apply)."""
    from app.research import rank_tracking

    _call(get_registry().get_project, user.org_id, project_id)
    due = len(rank_tracking.due_keywords(user.org_id, project_id, force=True))
    if not due:
        raise HTTPException(status_code=400, detail="No tracked keywords. Track keywords from Keyword Research first.")
    background.add_task(rank_tracking.run_project, user.org_id, project_id, force=True)
    return {"queued": min(due, rank_tracking.MAX_CHECKS_PER_RUN)}


# ------------------------------------------------------------------ owned research warehouse
# Reads Dristik's own data (collected from every provider response). No provider call, no cost.
class WarehouseLookupBody(BaseModel):
    keywords: List[str] = Field(..., min_length=1, max_length=500)
    country: Optional[str] = Field(None, max_length=2)
    language: Optional[str] = Field(None, max_length=5)


def _wh_market(project: Dict[str, Any], country: Optional[str], language: Optional[str]) -> Dict[str, Any]:
    from app.research import client

    return _call(client.market_params, project, country, language)


@router.get("/{project_id}/warehouse/stats")
def warehouse_stats(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    from app.research import warehouse

    _call(get_registry().get_project, user.org_id, project_id)
    return warehouse.stats(user.org_id)


@router.get("/{project_id}/warehouse/keywords")
def warehouse_keywords(project_id: str, contains: Optional[str] = Query(None, max_length=80),
                       min_volume: int = Query(0, ge=0), country: Optional[str] = Query(None, max_length=2),
                       language: Optional[str] = Query(None, max_length=5), limit: int = Query(100, ge=1, le=1000),
                       offset: int = Query(0, ge=0, le=100000), user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    from app.research import warehouse

    project = _call(get_registry().get_project, user.org_id, project_id)
    market = _wh_market(project, country, language)
    return {"market": market, **warehouse.keyword_search(user.org_id, market["location_code"], market["language_code"], contains=contains,
                                                         min_volume=min_volume, limit=limit, offset=offset)}


@router.post("/{project_id}/warehouse/keywords/lookup")
def warehouse_keyword_lookup(project_id: str, body: WarehouseLookupBody, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    from app.research import warehouse

    project = _call(get_registry().get_project, user.org_id, project_id)
    market = _wh_market(project, body.country, body.language)
    return {"market": market, **warehouse.keyword_lookup(user.org_id, body.keywords, market["location_code"], market["language_code"])}


@router.get("/{project_id}/warehouse/rankings")
def warehouse_rankings(project_id: str, domain: Optional[str] = Query(None, max_length=253),
                       keyword: Optional[str] = Query(None, max_length=80), days: int = Query(365, ge=1, le=3650),
                       user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    from app.research import warehouse

    project = _call(get_registry().get_project, user.org_id, project_id)
    return warehouse.ranking_history(user.org_id, domain or project["primary_domain"], keyword=keyword, days=days)


@router.get("/{project_id}/warehouse/links")
def warehouse_links(project_id: str, domain: Optional[str] = Query(None, max_length=253),
                    limit: int = Query(200, ge=1, le=5000), user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    from app.research import warehouse

    project = _call(get_registry().get_project, user.org_id, project_id)
    return warehouse.link_profile(user.org_id, domain or project["primary_domain"], limit=limit)


@router.get("/{project_id}/warehouse/link-intersect")
def warehouse_link_intersect(project_id: str, competitors: Optional[str] = Query(None, max_length=1500),
                             limit: int = Query(200, ge=1, le=2000), user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    """Domains linking to your competitors but not to you, from links Dristik has already collected."""
    from app.research import warehouse

    project = _call(get_registry().get_project, user.org_id, project_id)
    rivals = [c.strip() for c in (competitors or "").split(",") if c.strip()] or \
        [c["hostname"] for c in project.get("competitors") or []]
    if not rivals:
        raise HTTPException(status_code=400, detail="Add competitors to the project or pass ?competitors=a.com,b.com.")
    return warehouse.link_intersect(user.org_id, rivals, exclude_domain=project["primary_domain"], limit=limit)


@router.get("/{project_id}/warehouse/ads")
def warehouse_ads(project_id: str, keyword: Optional[str] = Query(None, max_length=80),
                  advertiser: Optional[str] = Query(None, max_length=253), days: int = Query(180, ge=1, le=3650),
                  user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    from app.research import warehouse

    _call(get_registry().get_project, user.org_id, project_id)
    return _call(warehouse.ads_history, user.org_id, keyword=keyword, advertiser=advertiser, days=days)


@router.get("/{project_id}/backlinks/history")
def backlink_history(project_id: str, domain: Optional[str] = Query(None, max_length=253),
                     days: int = Query(30, ge=1, le=3650), user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    """Owned backlink history: provider summary over time plus new/lost/broken/changed links."""
    from app.research import warehouse

    project = _call(get_registry().get_project, user.org_id, project_id)
    target = domain or project["primary_domain"]
    profile = warehouse.link_profile(user.org_id, target)
    return {**profile, "changes": warehouse.link_changes(user.org_id, target, days=days)}


class BacklinkVerifyBody(BaseModel):
    limit: int = Field(50, ge=1, le=500)
    include_competitors: bool = False


@router.post("/{project_id}/backlinks/verify", status_code=202)
def backlink_verify(project_id: str, body: BacklinkVerifyBody, background: BackgroundTasks,
                    user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    """Visit known linking pages with Dristik's own verifier (no provider spend)."""
    from app.research import link_verifier

    project = _call(get_registry().get_project, user.org_id, project_id)
    domains = [d["hostname"] for d in project.get("domains") or []] or [project["primary_domain"]]
    if body.include_competitors:
        domains += [c["hostname"] for c in project.get("competitors") or []]
    queued = len(link_verifier.candidate_edges(user.org_id, domains, limit=body.limit))
    if not queued:
        raise HTTPException(status_code=400, detail="No known links to verify yet. Open Backlinks to collect links first.")
    background.add_task(link_verifier.verify_project, user.org_id, project, limit=body.limit,
                        include_competitors=body.include_competitors)
    return {"queued": queued}


# ------------------------------------------------------------------ backlinks
class BacklinkGapBody(BaseModel):
    competitors: List[str] = Field(default_factory=list, max_length=4)
    limit: int = Field(1000, ge=100, le=1000)
    refresh: bool = False


class BacklinkDecisionBody(BaseModel):
    domains: List[str] = Field(..., min_length=1, max_length=500)
    decision: Optional[str] = None
    note: Optional[str] = Field(None, max_length=500)


def _bl_domain(project: Dict[str, Any], domain: Optional[str]) -> str:
    return domain or project["primary_domain"]


@router.get("/{project_id}/backlinks/summary")
def backlink_summary(project_id: str, domain: Optional[str] = Query(None, max_length=253), refresh: bool = Query(False),
                     user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    from app.research import backlinks

    project = _call(get_registry().get_project, user.org_id, project_id)
    return _call(backlinks.summary, user.org_id, _bl_domain(project, domain), refresh=refresh)


@router.get("/{project_id}/backlinks/list")
def backlink_list(project_id: str, domain: Optional[str] = Query(None, max_length=253), mode: str = Query("one_per_domain"),
                  status: str = Query("live"), dofollow_only: bool = Query(False), limit: int = Query(100, ge=1, le=1000),
                  offset: int = Query(0, ge=0, le=20000), user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    from app.research import backlinks

    project = _call(get_registry().get_project, user.org_id, project_id)
    return _call(backlinks.backlinks, user.org_id, _bl_domain(project, domain), mode=mode, status=status,
                 dofollow_only=dofollow_only, limit=limit, offset=offset)


@router.get("/{project_id}/backlinks/referring-domains")
def backlink_referring_domains(project_id: str, domain: Optional[str] = Query(None, max_length=253),
                               order: str = Query("rank"), limit: int = Query(100, ge=1, le=1000),
                               offset: int = Query(0, ge=0, le=20000), user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    from app.research import backlinks

    project = _call(get_registry().get_project, user.org_id, project_id)
    return _call(backlinks.referring_domains, user.org_id, _bl_domain(project, domain), limit=limit, offset=offset, order=order)


@router.get("/{project_id}/backlinks/anchors")
def backlink_anchors(project_id: str, domain: Optional[str] = Query(None, max_length=253),
                     user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    from app.research import backlinks

    project = _call(get_registry().get_project, user.org_id, project_id)
    return _call(backlinks.anchors, user.org_id, _bl_domain(project, domain))


@router.post("/{project_id}/backlinks/gap")
def backlink_gap(project_id: str, body: BacklinkGapBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    from app.research import backlinks

    project = _call(get_registry().get_project, user.org_id, project_id)
    competitors = body.competitors or [c["hostname"] for c in project.get("competitors") or []][:4]
    return _call(backlinks.gap, user.org_id, project["primary_domain"], competitors, limit=body.limit, refresh=body.refresh)


@router.get("/{project_id}/backlinks/audit")
def backlink_audit(project_id: str, refresh: bool = Query(False), user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    from app.research import backlinks

    project = _call(get_registry().get_project, user.org_id, project_id)
    return _call(backlinks.audit, user.org_id, project, refresh=refresh)


@router.put("/{project_id}/backlinks/decisions")
def backlink_decisions(project_id: str, body: BacklinkDecisionBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    from app.research import backlinks

    registry = get_registry()
    _call(registry.get_project, user.org_id, project_id)
    decisions = _call(backlinks.decision_store().set, user.org_id, project_id, body.domains, body.decision, body.note,
                      user.user_id)
    _call(registry.record_event, user.org_id, project_id, user.user_id, "backlinks.decision",
          {"count": len(body.domains), "decision": body.decision})
    return {"decisions": decisions}


@router.get("/{project_id}/backlinks/disavow.txt")
def backlink_disavow(project_id: str, user: UserIdentity = Depends(_read)):
    from fastapi.responses import PlainTextResponse

    from app.research import backlinks

    project = _call(get_registry().get_project, user.org_id, project_id)
    return PlainTextResponse(backlinks.disavow_file(user.org_id, project),
                             headers={"Content-Disposition": f'attachment; filename="disavow-{project["primary_domain"]}.txt"'})


# ------------------------------------------- domain overview, organic research & on-page checker
class OnPageCheckBody(BaseModel):
    url: str = Field(..., min_length=4, max_length=2048)
    target_keyword: str = Field(..., min_length=1, max_length=256)
    country: Optional[str] = Field(None, max_length=4)
    language: Optional[str] = Field(None, max_length=8)
    refresh: bool = False


class SaveStrategyBody(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    plan: Dict[str, Any] = Field(...)


@router.get("/{project_id}/seo/domain-overview")
def project_domain_overview(
    project_id: str,
    domain: Optional[str] = Query(None, max_length=253),
    country: Optional[str] = Query(None, max_length=4),
    language: Optional[str] = Query(None, max_length=8),
    refresh: bool = Query(False),
    user: UserIdentity = Depends(_write),
) -> Dict[str, Any]:
    from app.research import client as research_client, domain_overview

    project = _call(get_registry().get_project, user.org_id, project_id)
    market = research_client.market_params(project, country, language)
    target = domain or project["primary_domain"]
    return _call(domain_overview.domain_overview, user.org_id, target, market, refresh=refresh)


@router.get("/{project_id}/seo/organic-research")
def project_organic_research(
    project_id: str,
    domain: Optional[str] = Query(None, max_length=253),
    country: Optional[str] = Query(None, max_length=4),
    language: Optional[str] = Query(None, max_length=8),
    sort_by: str = Query("search_volume"),
    search: Optional[str] = Query(None, max_length=120),
    limit: int = Query(100, ge=10, le=500),
    offset: int = Query(0, ge=0, le=10000),
    refresh: bool = Query(False),
    user: UserIdentity = Depends(_write),
) -> Dict[str, Any]:
    from app.research import client as research_client, domain_overview

    project = _call(get_registry().get_project, user.org_id, project_id)
    market = research_client.market_params(project, country, language)
    target = domain or project["primary_domain"]
    return _call(
        domain_overview.organic_research,
        user.org_id,
        target,
        market,
        limit=limit,
        offset=offset,
        sort_by=sort_by,
        search=search,
        refresh=refresh,
    )


@router.get("/{project_id}/seo/competitor-traffic")
def project_competitor_traffic(
    project_id: str,
    country: Optional[str] = Query(None, max_length=4),
    language: Optional[str] = Query(None, max_length=8),
    refresh: bool = Query(False),
    user: UserIdentity = Depends(_write),
) -> Dict[str, Any]:
    from app.research import client as research_client, domain_overview

    project = _call(get_registry().get_project, user.org_id, project_id)
    market = research_client.market_params(project, country, language)
    domains = [project["primary_domain"], *[c["hostname"] for c in project.get("competitors") or []][:5]]
    return _call(domain_overview.competitor_traffic_estimates, user.org_id, domains, market, refresh=refresh)


@router.post("/{project_id}/seo/on-page-check")
def project_on_page_check(
    project_id: str,
    body: OnPageCheckBody,
    user: UserIdentity = Depends(_write),
) -> Dict[str, Any]:
    from app.research import client as research_client, on_page_checker

    project = _call(get_registry().get_project, user.org_id, project_id)
    market = research_client.market_params(project, body.country, body.language)
    return _call(on_page_checker.check_on_page, user.org_id, body.url, body.target_keyword, market, refresh=body.refresh)


@router.get("/{project_id}/keywords/strategies")
def project_list_strategies(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    from app.research import strategy

    _call(get_registry().get_project, user.org_id, project_id)
    return {"strategies": strategy.list_strategies(user.org_id, project_id)}


@router.post("/{project_id}/keywords/strategies")
def project_save_strategy(
    project_id: str,
    body: SaveStrategyBody,
    user: UserIdentity = Depends(_write),
) -> Dict[str, Any]:
    from app.research import strategy

    _call(get_registry().get_project, user.org_id, project_id)
    return _call(strategy.save_strategy, user.org_id, project_id, body.name, body.plan, user.user_id)


# ------------------------------------------- GEO Prompt Lab, Brand Facts, Narrative Drivers & Shopping
class PromptCreateBody(BaseModel):
    prompt_text: str = Field(..., min_length=4, max_length=500)
    category: str = Field("commercial", max_length=64)
    intent: str = Field("commercial_investigation", max_length=64)
    market: str = Field("US", max_length=8)
    language: str = Field("en", max_length=8)
    tracking_frequency: str = Field("weekly", max_length=16)


class PromptTestBody(BaseModel):
    prompt_text: str = Field(..., min_length=4, max_length=500)
    prompt_id: Optional[str] = None
    engine_ids: Optional[List[str]] = None


class BrandFactBody(BaseModel):
    fact_id: Optional[str] = None
    category: str = Field("product", max_length=32)
    subject: str = Field(..., min_length=2, max_length=120)
    claim: str = Field(..., min_length=4, max_length=500)
    expected_value: str = Field(..., min_length=1, max_length=240)
    disallowed_values: str = Field("", max_length=500)
    source_url: str = Field("", max_length=500)


def _collect_project_ai_answers(org_id: str, project: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Collect stored AI answers from Prompt Lab runs + recent project audit GEO evaluations."""
    from app.workspace import prompts as prompt_store

    answers: List[Dict[str, Any]] = prompt_store.list_runs(org_id, project["project_id"], limit=100)
    try:
        from app.db.repository import audit_repository
        runs = audit_repository.list_runs(org_id=org_id, limit=5)
        domain = str(project.get("primary_domain") or "").lower().removeprefix("www.")
        for run in runs:
            if domain and domain not in str(getattr(run, "website_url", "") or "").lower():
                continue
            rep = getattr(run, "report", None) or {}
            if not isinstance(rep, dict):
                continue
            bench = rep.get("geo_benchmark_report") or {}
            for ev in (bench.get("evaluations") or [])[:50]:
                if isinstance(ev, dict):
                    answers.append({
                        "engine_id": ev.get("engine_id") or ev.get("engine"),
                        "engine_name": ev.get("engine_name") or ev.get("engine"),
                        "prompt_text": ev.get("query") or ev.get("prompt"),
                        "raw_content": ev.get("raw_response") or ev.get("response") or "",
                        "cited_urls": ev.get("cited_urls") or [],
                    })
    except Exception:
        pass
    return answers


def _project_brand_terms(project: Dict[str, Any]) -> List[str]:
    terms: List[str] = []
    brand = project.get("brand") or {}
    if brand.get("brand_name"):
        terms.append(str(brand["brand_name"]))
    terms.extend(str(a) for a in (brand.get("aliases") or []) if a)
    primary = str(project.get("primary_domain") or "").lower().removeprefix("www.")
    if primary:
        terms.append(primary.split(".")[0])
    return terms


@router.get("/{project_id}/geo/prompts")
def project_list_prompts(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    from app.workspace import prompts as prompt_store

    _call(get_registry().get_project, user.org_id, project_id)
    return {
        "prompts": prompt_store.list_prompts(user.org_id, project_id),
        "recent_runs": prompt_store.list_runs(user.org_id, project_id, limit=30),
    }


@router.post("/{project_id}/geo/prompts")
def project_add_prompt(project_id: str, body: PromptCreateBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    from app.workspace import prompts as prompt_store

    _call(get_registry().get_project, user.org_id, project_id)
    return _call(
        prompt_store.add_prompt,
        user.org_id,
        project_id,
        body.prompt_text,
        category=body.category,
        intent=body.intent,
        market=body.market,
        language=body.language,
        tracking_frequency=body.tracking_frequency,
    )


@router.delete("/{project_id}/geo/prompts/{prompt_id}")
def project_delete_prompt(project_id: str, prompt_id: str, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    from app.workspace import prompts as prompt_store

    _call(get_registry().get_project, user.org_id, project_id)
    deleted = prompt_store.delete_prompt(user.org_id, project_id, prompt_id)
    return {"deleted": deleted, "prompt_id": prompt_id}


@router.post("/{project_id}/geo/prompts/test")
async def project_test_prompt(project_id: str, body: PromptTestBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    from app.workspace import prompts as prompt_store

    project = _call(get_registry().get_project, user.org_id, project_id)
    return await prompt_store.run_prompt_test(
        user.org_id,
        project,
        body.prompt_text,
        prompt_id=body.prompt_id,
        engine_ids=body.engine_ids,
    )


@router.get("/{project_id}/geo/narrative-drivers")
def project_narrative_drivers(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    from app.workspace.narrative_drivers import extract_narrative_drivers

    project = _call(get_registry().get_project, user.org_id, project_id)
    answers = _collect_project_ai_answers(user.org_id, project)
    return extract_narrative_drivers(_project_brand_terms(project), answers)


@router.get("/{project_id}/geo/brand-facts")
def project_list_brand_facts(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    from app.workspace import brand_facts

    project = _call(get_registry().get_project, user.org_id, project_id)
    answers = _collect_project_ai_answers(user.org_id, project)
    return {
        "facts": brand_facts.list_facts(user.org_id, project_id),
        "verification": brand_facts.verify_answers_against_facts(user.org_id, project_id, answers),
    }


@router.post("/{project_id}/geo/brand-facts")
def project_upsert_brand_fact(project_id: str, body: BrandFactBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    from app.workspace import brand_facts

    _call(get_registry().get_project, user.org_id, project_id)
    return _call(
        brand_facts.upsert_fact,
        user.org_id,
        project_id,
        category=body.category,
        subject=body.subject,
        claim=body.claim,
        expected_value=body.expected_value,
        disallowed_values=body.disallowed_values,
        source_url=body.source_url,
        user_id=user.user_id,
        fact_id=body.fact_id,
    )


@router.delete("/{project_id}/geo/brand-facts/{fact_id}")
def project_delete_brand_fact(project_id: str, fact_id: str, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    from app.workspace import brand_facts

    _call(get_registry().get_project, user.org_id, project_id)
    return {"deleted": brand_facts.delete_fact(user.org_id, project_id, fact_id), "fact_id": fact_id}


@router.get("/{project_id}/geo/shopping-visibility")
def project_shopping_visibility(
    project_id: str,
    query: Optional[str] = Query(None, max_length=200),
    country: Optional[str] = Query(None, max_length=4),
    language: Optional[str] = Query(None, max_length=8),
    refresh: bool = Query(False),
    user: UserIdentity = Depends(_write),
) -> Dict[str, Any]:
    from app.research import client as research_client, shopping

    project = _call(get_registry().get_project, user.org_id, project_id)
    brand_terms = _project_brand_terms(project)
    competitors = [c.get("name") or c.get("hostname") for c in (project.get("competitors") or []) if c.get("name") or c.get("hostname")]
    answers = _collect_project_ai_answers(user.org_id, project)
    ai_shop = shopping.ai_shopping_mentions(brand_terms, competitors, answers)

    google_shop = None
    if query and query.strip():
        market = research_client.market_params(project, country, language)
        google_shop = shopping.google_shopping_leaderboard(
            user.org_id,
            query.strip(),
            market,
            brand_terms=brand_terms,
            own_domain=project["primary_domain"],
            refresh=refresh,
        )

    return {
        "ai_shopping": ai_shop,
        "google_shopping": google_shop,
    }


# ------------------------------------------- Local SEO, Custom Reports & Media Mentions
class LocalGeoGridBody(BaseModel):
    keyword: str = Field(..., min_length=2, max_length=200)
    business_name: str = Field(..., min_length=2, max_length=200)
    center_lat: float = Field(..., ge=-90.0, le=90.0)
    center_lng: float = Field(..., ge=-180.0, le=180.0)
    grid_size: int = Field(3, ge=3, le=7)
    radius_km: float = Field(5.0, ge=0.5, le=50.0)


class CustomReportBody(BaseModel):
    report_id: Optional[str] = None
    name: str = Field(..., min_length=2, max_length=120)
    widgets: List[str] = Field(..., min_length=1, max_length=12)
    period_days: int = Field(28, ge=7, le=90)
    schedule_cadence: str = Field("none", max_length=16)
    recipients: List[str] = Field(default_factory=list, max_length=20)


class RunCustomReportBody(BaseModel):
    send_email: bool = False
    recipients: Optional[List[str]] = None


@router.get("/{project_id}/local/overview")
def project_local_overview(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    from app.workspace import local_hub

    project = _call(get_registry().get_project, user.org_id, project_id)
    return local_hub.get_local_overview(user.org_id, project)


@router.post("/{project_id}/local/geogrid")
def project_run_geogrid(project_id: str, body: LocalGeoGridBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    from app.research import local_geogrid

    _call(get_registry().get_project, user.org_id, project_id)
    return _call(
        local_geogrid.run_geogrid,
        user.org_id,
        project_id,
        keyword=body.keyword,
        business_name=body.business_name,
        center_lat=body.center_lat,
        center_lng=body.center_lng,
        grid_size=body.grid_size,
        radius_km=body.radius_km,
    )


@router.get("/{project_id}/reports/custom")
def project_list_custom_reports(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    from app.reports import custom_reports

    _call(get_registry().get_project, user.org_id, project_id)
    return {
        "widget_catalog": custom_reports.WIDGET_CATALOG,
        "reports": custom_reports.list_definitions(user.org_id, project_id),
    }


@router.post("/{project_id}/reports/custom")
def project_save_custom_report(project_id: str, body: CustomReportBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    from app.reports import custom_reports

    _call(get_registry().get_project, user.org_id, project_id)
    return _call(
        custom_reports.save_definition,
        user.org_id,
        project_id,
        name=body.name,
        widgets=body.widgets,
        period_days=body.period_days,
        schedule_cadence=body.schedule_cadence,
        recipients=body.recipients,
        user_id=user.user_id,
        report_id=body.report_id,
    )


@router.delete("/{project_id}/reports/custom/{report_id}")
def project_delete_custom_report(project_id: str, report_id: str, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    from app.reports import custom_reports

    _call(get_registry().get_project, user.org_id, project_id)
    deleted = custom_reports.delete_definition(user.org_id, project_id, report_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Report definition not found.")
    return {"deleted": True, "report_id": report_id}


@router.post("/{project_id}/reports/custom/{report_id}/run")
def project_run_custom_report(
    project_id: str,
    report_id: str,
    body: RunCustomReportBody,
    user: UserIdentity = Depends(_write),
) -> Dict[str, Any]:
    from app.reports import custom_reports

    project = _call(get_registry().get_project, user.org_id, project_id)
    recips = body.recipients
    if body.send_email and recips is None:
        defs = {d["report_id"]: d for d in custom_reports.list_definitions(user.org_id, project_id)}
        recips = (defs.get(report_id) or {}).get("recipients") or []
    return _call(custom_reports.run_and_deliver, user.org_id, project, report_id, recipients=recips if body.send_email else [])






@router.get("/{project_id}/reports/custom/{report_id}/pdf")
async def project_custom_report_pdf(project_id: str, report_id: str, user: UserIdentity = Depends(_read)):
    """The same report as a PDF (rendered from the report HTML; reads stored data only)."""
    import asyncio

    from fastapi.responses import Response

    from app.reporting.engines.pdf_renderer import ProgressivePDFRenderer
    from app.reports import custom_reports

    project = _call(get_registry().get_project, user.org_id, project_id)
    rendered = await asyncio.to_thread(_call, custom_reports.render_report, user.org_id, project, report_id)
    pdf = await ProgressivePDFRenderer.render_pdf(rendered["html"])
    if not pdf:
        raise HTTPException(status_code=503, detail="The PDF renderer is unavailable right now. Use the HTML report instead.")
    safe = "".join(ch if ch.isalnum() else "-" for ch in rendered["name"]).strip("-")[:60] or "report"
    return Response(content=pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{safe}-{project["primary_domain"]}.pdf"'})

# ------------------------------------------------------------------ AI Overviews & AI Mode
class AiModeCheckBody(BaseModel):
    keywords: List[KeywordRef] = Field(default_factory=list, max_length=25)


@router.get("/{project_id}/ai-search")
def ai_search_report(project_id: str, days: int = Query(30, ge=7, le=365), user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    from app.research import ai_search

    project = _call(get_registry().get_project, user.org_id, project_id)
    return ai_search.report(user.org_id, project, days=days)


@router.post("/{project_id}/ai-search/ai-mode")
def ai_mode_check(project_id: str, body: AiModeCheckBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    """Fetch Google AI Mode answers now (one provider call per keyword; budgets apply)."""
    from app.research import ai_search

    registry = get_registry()
    project = _call(registry.get_project, user.org_id, project_id)
    keywords = [k.model_dump() for k in body.keywords] or [
        {"keyword": k["keyword"], "country": k["country"]}
        for k in registry.list_keywords(user.org_id, project_id, tracked_only=True)[: ai_search.MAX_AI_MODE_KEYWORDS]]
    return _call(ai_search.check_ai_mode, user.org_id, project, keywords)


# ------------------------------------------------------------------ topic finder
class TopicBody(BaseModel):
    seed: str = Field(..., min_length=1, max_length=80)
    country: Optional[str] = Field(None, min_length=2, max_length=2)
    refresh: bool = False


def _latest_crawl_pages(org_id: str, project: Dict[str, Any]) -> tuple:
    from app.workspace.connections import audits_for_hosts

    hosts = [d["hostname"] for d in project.get("domains") or []] or [project["primary_domain"]]
    latest = next((a for a in audits_for_hosts(org_id, hosts, limit=5, project_id=project.get("project_id")) if str(a.get("status")).lower() == "completed"), None)
    if not latest:
        return None, []
    from app.workspace.geo_pages import _crawl_pages

    try:
        return latest["analysis_id"], _crawl_pages(latest["analysis_id"])
    except Exception:
        return latest["analysis_id"], []


@router.post("/{project_id}/content/topics")
def topic_finder(project_id: str, body: TopicBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    from app.research import client, topics

    project = _call(get_registry().get_project, user.org_id, project_id)
    market = _call(client.market_params, project, body.country, None)
    audit_id, pages = _latest_crawl_pages(user.org_id, project)
    result = _call(topics.find, user.org_id, project, body.seed, market, pages=pages, refresh=body.refresh)
    return {**result, "crawl_audit": audit_id}


# ------------------------------------------------------------------ YouTube
class YoutubeChannelBody(BaseModel):
    channel: Optional[str] = Field(None, max_length=200)


class YoutubeKeywordBody(BaseModel):
    keyword: str = Field(..., min_length=1, max_length=80)
    country: Optional[str] = Field(None, min_length=2, max_length=2)
    refresh: bool = False


class YoutubeAuditBody(BaseModel):
    video: str = Field(..., min_length=11, max_length=300)
    target_keyword: Optional[str] = Field(None, max_length=80)
    refresh: bool = False


@router.get("/{project_id}/youtube/channel")
def youtube_channel(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    from app.research import youtube

    _call(get_registry().get_project, user.org_id, project_id)
    return {"channel": youtube.get_channel(user.org_id, project_id)}


@router.put("/{project_id}/youtube/channel")
def youtube_set_channel(project_id: str, body: YoutubeChannelBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    from app.research import youtube

    _call(get_registry().get_project, user.org_id, project_id)
    return {"channel": _call(youtube.set_channel, user.org_id, project_id, body.channel)}


@router.post("/{project_id}/youtube/keyword")
def youtube_keyword(project_id: str, body: YoutubeKeywordBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    from app.research import client, youtube

    project = _call(get_registry().get_project, user.org_id, project_id)
    market = _call(client.market_params, project, body.country, None)
    return _call(youtube.keyword_results, user.org_id, body.keyword, market, youtube.get_channel(user.org_id, project_id),
                 refresh=body.refresh)


@router.post("/{project_id}/youtube/video-audit")
def youtube_video_audit(project_id: str, body: YoutubeAuditBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    from app.research import youtube

    _call(get_registry().get_project, user.org_id, project_id)
    return _call(youtube.video_audit, user.org_id, body.video, body.target_keyword, refresh=body.refresh)


@router.get("/{project_id}/youtube/citation-timestamps")
def youtube_citation_timestamps(
    project_id: str,
    days: int = Query(90, ge=1, le=365),
    user: UserIdentity = Depends(_read),
) -> Dict[str, Any]:
    from app.research import youtube

    _call(get_registry().get_project, user.org_id, project_id)
    return _call(youtube.extract_youtube_citation_timestamps, user.org_id, project_id, days=days)


# ------------------------------------------------------------------ Google Business Profile changes
class GbpChangeBody(BaseModel):
    kind: str
    location: str = Field(..., max_length=120)
    payload: Dict[str, Any]


class GbpEditBody(BaseModel):
    payload: Dict[str, Any]


class GbpApproveBody(BaseModel):
    acknowledge_self_approval: bool = False


class GbpRejectBody(BaseModel):
    reason: str = Field("", max_length=500)


def _gbp(fn, *args, **kwargs):
    from app.workspace import gbp_changes

    try:
        return fn(*args, **kwargs)
    except gbp_changes.NotConnected as exc:
        raise HTTPException(status_code=409, detail={"code": "NOT_CONNECTED", "message": str(exc)}) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _gbp_event(user: UserIdentity, project_id: str, action: str, change: Dict[str, Any]) -> Dict[str, Any]:
    get_registry().record_event(user.org_id, project_id, user.user_id, f"gbp.{action}",
                                {"change_id": change["change_id"], "kind": change["kind"], "status": change["status"],
                                 "self_approved": change.get("self_approved", False)})
    return change


@router.get("/{project_id}/gbp/locations")
def gbp_locations(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    from app.workspace import gbp_changes

    project = _call(get_registry().get_project, user.org_id, project_id)
    return {"locations": _gbp(gbp_changes.locations, user.org_id, project["primary_domain"])}


@router.get("/{project_id}/gbp/changes")
def gbp_changes_list(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    from app.workspace import gbp_changes

    _call(get_registry().get_project, user.org_id, project_id)
    return {"changes": gbp_changes.list_changes(user.org_id, project_id)}


@router.post("/{project_id}/gbp/changes", status_code=201)
def gbp_change_create(project_id: str, body: GbpChangeBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    from app.workspace import gbp_changes

    _call(get_registry().get_project, user.org_id, project_id)
    ch = _gbp(gbp_changes.create, user.org_id, project_id, body.kind, body.location, body.payload, user.user_id)
    return _gbp_event(user, project_id, "drafted", ch)


@router.patch("/{project_id}/gbp/changes/{change_id}")
def gbp_change_edit(project_id: str, change_id: str, body: GbpEditBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    from app.workspace import gbp_changes

    _call(get_registry().get_project, user.org_id, project_id)
    return _gbp(gbp_changes.update, user.org_id, project_id, change_id, body.payload, user.user_id)


@router.post("/{project_id}/gbp/changes/{change_id}/submit")
def gbp_change_submit(project_id: str, change_id: str, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    from app.workspace import gbp_changes

    _call(get_registry().get_project, user.org_id, project_id)
    return _gbp_event(user, project_id, "submitted", _gbp(gbp_changes.submit, user.org_id, project_id, change_id, user.user_id))


@router.post("/{project_id}/gbp/changes/{change_id}/approve")
def gbp_change_approve(project_id: str, change_id: str, body: GbpApproveBody, user: UserIdentity = Depends(_manage)) -> Dict[str, Any]:
    from app.workspace import gbp_changes

    _call(get_registry().get_project, user.org_id, project_id)
    ch = _gbp(gbp_changes.approve, user.org_id, project_id, change_id, user.user_id,
              acknowledge_self_approval=body.acknowledge_self_approval)
    return _gbp_event(user, project_id, "approved", ch)


@router.post("/{project_id}/gbp/changes/{change_id}/reject")
def gbp_change_reject(project_id: str, change_id: str, body: GbpRejectBody, user: UserIdentity = Depends(_manage)) -> Dict[str, Any]:
    from app.workspace import gbp_changes

    _call(get_registry().get_project, user.org_id, project_id)
    return _gbp_event(user, project_id, "rejected", _gbp(gbp_changes.reject, user.org_id, project_id, change_id, user.user_id, body.reason))


@router.post("/{project_id}/gbp/changes/{change_id}/publish")
def gbp_change_publish(project_id: str, change_id: str, user: UserIdentity = Depends(_manage)) -> Dict[str, Any]:
    from app.workspace import gbp_changes

    project = _call(get_registry().get_project, user.org_id, project_id)
    ch = _gbp(gbp_changes.publish, user.org_id, project_id, change_id, user.user_id, project["primary_domain"])
    return _gbp_event(user, project_id, "published" if ch["status"] == "published" else "publish_failed", ch)


@router.post("/{project_id}/gbp/changes/{change_id}/rollback")
def gbp_change_rollback(project_id: str, change_id: str, user: UserIdentity = Depends(_manage)) -> Dict[str, Any]:
    from app.workspace import gbp_changes

    project = _call(get_registry().get_project, user.org_id, project_id)
    ch = _gbp(gbp_changes.rollback, user.org_id, project_id, change_id, user.user_id, project["primary_domain"])
    return _gbp_event(user, project_id, "rolled_back", ch)


# ------------------------------------------------------------------ AI PR prospects
class ProspectRef(BaseModel):
    domain: str = Field(..., max_length=253)
    url: Optional[str] = Field(None, max_length=500)
    detail: Optional[str] = Field(None, max_length=300)
    score: Optional[float] = None
    sources: List[str] = Field(default_factory=list, max_length=5)


class AddProspectsBody(BaseModel):
    prospects: List[ProspectRef] = Field(..., min_length=1, max_length=50)


@router.get("/{project_id}/pr/prospects")
def pr_prospects(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    """Prospects from AI answers already observed (no provider spend)."""
    from app.workspace import pr_prospects as prospects

    project = _call(get_registry().get_project, user.org_id, project_id)
    return prospects.discover(user.org_id, project)


@router.post("/{project_id}/pr/prospects/discover")
def pr_prospects_with_links(project_id: str, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    """Prospects including the competitor backlink gap (may spend provider credits)."""
    from app.workspace import pr_prospects as prospects

    project = _call(get_registry().get_project, user.org_id, project_id)
    return prospects.discover(user.org_id, project, include_backlink_gap=True)


@router.post("/{project_id}/pr/prospects/add")
def pr_prospects_add(project_id: str, body: AddProspectsBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    from app.workspace import pr_prospects as prospects

    registry = get_registry()
    project = _call(registry.get_project, user.org_id, project_id)
    out = _call(prospects.add_to_campaign, user.org_id, project, [p.model_dump() for p in body.prospects], user.user_id)
    registry.record_event(user.org_id, project_id, user.user_id, "pr.prospects_added", {"count": len(out["created"])})
    return out


# ------------------------------------------------------------------ Media monitoring
class MediaCheckBody(BaseModel):
    terms: List[str] = Field(default_factory=list, max_length=3)


@router.get("/{project_id}/media")
def media_report(project_id: str, days: int = Query(30, ge=7, le=365), page_type: Optional[str] = Query(None, max_length=40),
                 sentiment: Optional[str] = Query(None, pattern="^(positive|neutral|negative)$"),
                 user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    from app.research import media

    project = _call(get_registry().get_project, user.org_id, project_id)
    return media.report(user.org_id, project, days=days, page_type=page_type, sentiment=sentiment)


@router.post("/{project_id}/media/check")
def media_check(project_id: str, body: MediaCheckBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    """Search the web index for brand mentions now (one provider call per term; budgets apply)."""
    from app.research import media

    registry = get_registry()
    project = _call(registry.get_project, user.org_id, project_id)
    terms = [t.strip()[:80] for t in body.terms if t and t.strip()]
    out = _call(media.check, user.org_id, project, terms=terms or None)
    registry.record_event(user.org_id, project_id, user.user_id, "media.checked", {"found": out["found"], "new": out["new"]})
    return out
