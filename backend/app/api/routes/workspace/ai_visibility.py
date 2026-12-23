"""AI visibility monitoring API: engines, prompts, runs, metrics, history and evidence.

Mounted under /api/v1/projects/{project_id}/ai-visibility. Every metric is computed from stored
observations; every observation (including failed attempts) can be opened with its raw response.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.domain.commercial.plan_limits import PlanLimitReached
from app.ai_visibility import engines as eng
from app.ai_visibility import metrics, prompts, runner, store
from app.identity.authorizer import UserIdentity
from app.identity.deps import require_permission
from app.workspace.store import ProjectNotFound, get_registry

router = APIRouter(prefix="/projects", tags=["AI Visibility"])
_read = require_permission("audit:read")
_write = require_permission("audit:create")
_manage = require_permission("org:manage")
BASE = "/{project_id}/ai-visibility"


class Location(BaseModel):
    country: str = Field(..., min_length=2, max_length=2)
    region: str = Field("", max_length=80)
    city: str = Field("", max_length=80)
    language: str = Field("en", max_length=5)


class PromptBody(BaseModel):
    prompt_text: str = Field(..., min_length=4, max_length=500)
    category: str = Field("commercial_investigation", max_length=40)
    priority: str = Field("medium", max_length=10)
    tags: List[str] = Field(default_factory=list, max_length=12)
    campaign: str = Field("", max_length=80)
    tracking_frequency: str = Field("weekly", max_length=10)
    engines: List[str] = Field(default_factory=list, max_length=20)
    locations: List[Location] = Field(default_factory=list, max_length=10)
    enabled: bool = True
    variants: Dict[str, str] = Field(default_factory=dict)


class PromptPatch(BaseModel):
    prompt_text: Optional[str] = Field(None, min_length=4, max_length=500)
    category: Optional[str] = Field(None, max_length=40)
    priority: Optional[str] = Field(None, max_length=10)
    tags: Optional[List[str]] = Field(None, max_length=12)
    campaign: Optional[str] = Field(None, max_length=80)
    tracking_frequency: Optional[str] = Field(None, max_length=10)
    engines: Optional[List[str]] = Field(None, max_length=20)
    locations: Optional[List[Location]] = Field(None, max_length=10)
    enabled: Optional[bool] = None
    variants: Optional[Dict[str, str]] = None


class BulkEnable(BaseModel):
    prompt_ids: List[str] = Field(..., min_length=1, max_length=500)
    enabled: bool


class ImportBody(BaseModel):
    text: Optional[str] = Field(None, max_length=200_000)
    items: Optional[List[PromptBody]] = Field(None, max_length=500)
    defaults: Dict[str, Any] = Field(default_factory=dict)


class RunBody(BaseModel):
    prompt_ids: Optional[List[str]] = Field(None, max_length=500)
    engines: Optional[List[str]] = Field(None, max_length=20)


class SettingsBody(BaseModel):
    enabled: Optional[bool] = None
    engines: Optional[List[str]] = Field(None, max_length=20)
    localize_api_prompts: Optional[bool] = None
    max_observations_per_run: Optional[int] = Field(None, ge=1, le=2000)
    enrich_sources: Optional[bool] = None


def _project(user: UserIdentity, project_id: str) -> Dict[str, Any]:
    try:
        return get_registry().get_project(user.org_id, project_id)
    except ProjectNotFound:
        raise HTTPException(status_code=404, detail="Project or record not found.")
    except PermissionError:
        raise HTTPException(status_code=403, detail="Valid organization context required.")


def _guard(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except prompts.PromptConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except PlanLimitReached as exc:
        raise HTTPException(status_code=402, detail={"code": exc.code, "limit": exc.limit, "message": str(exc)})
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


def _csv(value: Optional[str]) -> Optional[List[str]]:
    items = [v.strip() for v in (value or "").split(",") if v.strip()]
    return items or None


class Filters:
    def __init__(self, days: int = Query(30, ge=1, le=730), engines: Optional[str] = None, locations: Optional[str] = None,
                 prompt_ids: Optional[str] = None, category: Optional[str] = None, tag: Optional[str] = None,
                 campaign: Optional[str] = None):
        self.days, self.engines, self.locations = days, _csv(engines), _csv(locations)
        self.prompt_ids, self.category, self.tag, self.campaign = _csv(prompt_ids), category, tag, campaign

    def resolve_prompt_ids(self, org_id: str, project_id: str) -> Optional[List[str]]:
        if not (self.category or self.tag or self.campaign):
            return self.prompt_ids
        ids = [p["prompt_id"] for p in store.list_prompts(org_id, project_id)
               if (not self.category or p["category"] == self.category)
               and (not self.tag or self.tag.lower() in p["tags"])
               and (not self.campaign or p["campaign"] == self.campaign)]
        if self.prompt_ids:
            ids = [i for i in ids if i in set(self.prompt_ids)]
        return ids or ["__none__"]

    def since(self) -> str:
        return (datetime.now(timezone.utc) - timedelta(days=self.days)).isoformat()

    def observations(self, org_id: str, project_id: str, **extra: Any) -> List[Dict[str, Any]]:
        return store.query_observations(org_id, project_id, since=self.since(), engines=self.engines,
                                        location_keys=self.locations,
                                        prompt_ids=self.resolve_prompt_ids(org_id, project_id), **extra)

    def echo(self) -> Dict[str, Any]:
        return {"days": self.days, "engines": self.engines, "locations": self.locations, "prompt_ids": self.prompt_ids,
                "category": self.category, "tag": self.tag, "campaign": self.campaign}


# ------------------------------------------------------------------------------ engines & settings
@router.get(BASE + "/engines")
def engines(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return {"engines": eng.availability(), "settings": store.settings(user.org_id, project_id),
            "collections": {eng.LIVE_PRODUCT: "Consumer product UI via a collection partner",
                            eng.SERP_OBSERVATION: "Live Google results page",
                            eng.API_WITH_SEARCH: "Model API with web search",
                            eng.API_MODEL_ONLY: "Model API without browsing"}}


@router.get(BASE + "/settings")
def get_settings(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return store.settings(user.org_id, project_id)


@router.put(BASE + "/settings")
def put_settings(project_id: str, body: SettingsBody, user: UserIdentity = Depends(_manage)) -> Dict[str, Any]:
    _project(user, project_id)
    return _guard(store.save_settings, user.org_id, project_id, body.model_dump())


# ------------------------------------------------------------------------------ prompts
@router.get(BASE + "/prompts")
def list_prompts(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    items = store.list_prompts(user.org_id, project_id)
    return {"prompts": items, "categories": prompts.CATEGORIES, "priorities": list(prompts.PRIORITIES),
            "frequencies": list(prompts.FREQUENCIES), "engines": [e.public() for e in eng.ENGINES.values()],
            "campaigns": sorted({p["campaign"] for p in items if p["campaign"]}),
            "tags": sorted({t for p in items for t in p["tags"]})}


@router.post(BASE + "/prompts", status_code=201)
def create_prompt(project_id: str, body: PromptBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    project = _project(user, project_id)
    return _guard(prompts.create_prompt, user.org_id, project, body.model_dump(), actor=user.user_id)


@router.patch(BASE + "/prompts/{prompt_id}")
def update_prompt(project_id: str, prompt_id: str, body: PromptPatch, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    project = _project(user, project_id)
    return _guard(prompts.update_prompt, user.org_id, project, prompt_id, body.model_dump(exclude_none=True),
                  actor=user.user_id)


@router.delete(BASE + "/prompts/{prompt_id}")
def archive_prompt(project_id: str, prompt_id: str, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    _project(user, project_id)
    if not prompts.archive_prompt(user.org_id, project_id, prompt_id):
        raise HTTPException(status_code=404, detail="Prompt not found.")
    return {"archived": True, "prompt_id": prompt_id}


@router.post(BASE + "/prompts/bulk-enable")
def bulk_enable(project_id: str, body: BulkEnable, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    project = _project(user, project_id)
    return {"changed": prompts.set_enabled(user.org_id, project, body.prompt_ids, body.enabled, actor=user.user_id)}


@router.get(BASE + "/prompts/suggestions")
def suggestions(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    return prompts.suggest(user.org_id, _project(user, project_id))


@router.post(BASE + "/prompts/import")
def import_prompts(project_id: str, body: ImportBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    project = _project(user, project_id)
    items = [i.model_dump() for i in body.items] if body.items else prompts.parse_import(body.text or "")
    if not items:
        raise HTTPException(status_code=400, detail="Nothing to import.")
    source = "suggested" if body.defaults.pop("source", None) == "suggested" else "imported"
    return prompts.import_prompts(user.org_id, project, items, defaults=body.defaults, actor=user.user_id, source=source)


@router.get(BASE + "/prompts/{prompt_id}")
def prompt_detail(project_id: str, prompt_id: str, days: int = Query(90, ge=1, le=730),
                  granularity: str = Query("week"), user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    project = _project(user, project_id)
    p = store.get_prompt(user.org_id, project_id, prompt_id)
    if p is None:
        raise HTTPException(status_code=404, detail="Prompt not found.")
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    obs = store.query_observations(user.org_id, project_id, since=since, prompt_ids=[prompt_id])
    comps = project.get("competitors") or []
    return {"prompt": p, "changes": store.prompt_versions(user.org_id, project_id, prompt_id),
            "summary": metrics.summarize(obs, comps),
            "trend": _guard(metrics.trend, obs, comps, granularity, "engine"),
            "by_location": metrics.by_location(obs, comps),
            "observations": obs[:100]}


# ------------------------------------------------------------------------------ runs
@router.post(BASE + "/run", status_code=202)
def run_now(project_id: str, body: RunBody, background: BackgroundTasks,
                  user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    project = _project(user, project_id)
    for e in body.engines or []:
        _guard(eng.engine, e)
    slots = runner.plan(user.org_id, project, force=True, prompt_ids=body.prompt_ids, engine_keys=body.engines)
    if not slots:
        return {"status": "NOTHING_TO_RUN", "planned": 0,
                "detail": "No enabled prompt, or no engine is configured. Add prompts and connect an engine."}
    background.add_task(runner.run_project, user.org_id, project_id, trigger="manual", force=True,
                        prompt_ids=body.prompt_ids, engine_keys=body.engines)
    return {"status": "QUEUED", "planned": len(slots)}


@router.get(BASE + "/runs")
def runs(project_id: str, limit: int = Query(50, ge=1, le=200), user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return {"runs": store.list_runs(user.org_id, project_id, limit)}


# ------------------------------------------------------------------------------ analytics
@router.get(BASE + "/overview")
def overview(project_id: str, f: Filters = Depends(), user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    project = _project(user, project_id)
    obs = f.observations(user.org_id, project_id)
    comps = project.get("competitors") or []
    return {"filters": f.echo(), "brand": runner.brand_inputs(project)["brand"],
            "settings": store.settings(user.org_id, project_id),
            "prompts": {"tracked": len(store.list_prompts(user.org_id, project_id)),
                        "enabled": len(store.list_prompts(user.org_id, project_id, enabled_only=True))},
            "summary": metrics.summarize(obs, comps),
            "engines": metrics.by_engine(obs, comps),
            "week": metrics.compare(user.org_id, project, "week", engines=f.engines, location_keys=f.locations,
                                    prompt_ids=f.resolve_prompt_ids(user.org_id, project_id)),
            "trend": metrics.trend(obs, comps, "day" if f.days <= 31 else "week"),
            "last_run": next(iter(store.list_runs(user.org_id, project_id, 1)), None)}


@router.get(BASE + "/engine-comparison")
def engine_comparison(project_id: str, f: Filters = Depends(), user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    project = _project(user, project_id)
    obs = f.observations(user.org_id, project_id)
    comps = project.get("competitors") or []
    return {"filters": f.echo(), "engines": metrics.by_engine(obs, comps),
            "trend": metrics.trend(obs, comps, "day" if f.days <= 31 else "week", "engine")}


@router.get(BASE + "/competitors")
def competitors(project_id: str, f: Filters = Depends(), user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    project = _project(user, project_id)
    obs = f.observations(user.org_id, project_id)
    comps = project.get("competitors") or []
    s = metrics.summarize(obs, comps)
    return {"filters": f.echo(), "brand": {k: s[k] for k in ("brand_mention_rate", "share_of_voice", "citation_frequency",
                                                             "citation_share", "avg_brand_position", "recommendation_rate")},
            "competitors": s["competitors"], "observations": s["observations"],
            "trend": metrics.trend(obs, comps, "day" if f.days <= 31 else "week"),
            "by_engine": [{"engine_key": e["engine_key"], "name": e["name"], "brand": e["brand_mention_rate"],
                           "competitors": e["competitors"]} for e in metrics.by_engine(obs, comps) if e["observations"]["scheduled"]]}


@router.get(BASE + "/prompt-performance")
def prompt_performance(project_id: str, f: Filters = Depends(), user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    project = _project(user, project_id)
    obs = f.observations(user.org_id, project_id)
    ids = f.resolve_prompt_ids(user.org_id, project_id)
    ps = [p for p in store.list_prompts(user.org_id, project_id) if not ids or p["prompt_id"] in ids]
    return {"filters": f.echo(), "prompts": metrics.by_prompt(obs, ps, project.get("competitors") or [])}


@router.get(BASE + "/trends")
def trends(project_id: str, f: Filters = Depends(), granularity: str = Query("day"), by: Optional[str] = None,
           user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    project = _project(user, project_id)
    obs = f.observations(user.org_id, project_id)
    return {"filters": f.echo(), **_guard(metrics.trend, obs, project.get("competitors") or [], granularity, by)}


@router.get(BASE + "/compare")
def compare(project_id: str, period: str = Query("week"), engines: Optional[str] = None, locations: Optional[str] = None,
            prompt_ids: Optional[str] = None, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    project = _project(user, project_id)
    return _guard(metrics.compare, user.org_id, project, period, engines=_csv(engines), location_keys=_csv(locations),
                  prompt_ids=_csv(prompt_ids))


@router.get(BASE + "/geo")
def geo(project_id: str, f: Filters = Depends(), user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    project = _project(user, project_id)
    obs = f.observations(user.org_id, project_id)
    comps = project.get("competitors") or []
    return {"filters": f.echo(), "locations": metrics.by_location(obs, comps),
            "trend": metrics.trend(obs, comps, "day" if f.days <= 31 else "week", "location"),
            "geo_status_legend": {
                eng.GEO_PROVIDER_CONFIRMED: "Provider confirmed the requested country.",
                eng.GEO_PROVIDER_TARGETED: "Requested country was sent; the provider did not confirm it.",
                eng.GEO_COUNTRY_ONLY: "A city was requested, but only the country could be applied.",
                eng.GEO_PROMPT_HINT_ONLY: "Location was stated in the prompt only; the engine has no location control.",
                eng.GEO_NOT_CONTROLLED: "The engine has no location control; the answer is not location-specific.",
                eng.GEO_MISMATCH: "The provider reports a different country than requested."}}


@router.get(BASE + "/citations")
def citation_analytics(project_id: str, f: Filters = Depends(), user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    project = _project(user, project_id)
    obs = f.observations(user.org_id, project_id)
    s = metrics.summarize(obs, project.get("competitors") or [])
    return {"filters": f.echo(), **metrics.citations(obs),
            **{k: s[k] for k in ("citation_frequency", "citation_share", "avg_citation_position")},
            "by_engine": [{"engine_key": e["engine_key"], "name": e["name"], "citation_frequency": e["citation_frequency"],
                           "avg_citation_position": e["avg_citation_position"]}
                          for e in metrics.by_engine(obs, project.get("competitors") or []) if e["observations"]["valid"]]}


# ------------------------------------------------------------------------------ evidence
@router.get(BASE + "/observations")
def observations(project_id: str, f: Filters = Depends(), status: Optional[str] = None, mentioned: Optional[bool] = None,
                 limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0),
                 user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    rows = f.observations(user.org_id, project_id, statuses=_csv(status), mentioned=mentioned, limit=limit, offset=offset)
    return {"filters": {**f.echo(), "status": status, "mentioned": mentioned}, "observations": rows,
            "limit": limit, "offset": offset}


@router.get(BASE + "/observations/{observation_id}")
def observation(project_id: str, observation_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    row = store.get_observation(user.org_id, project_id, observation_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Observation not found.")
    return row
