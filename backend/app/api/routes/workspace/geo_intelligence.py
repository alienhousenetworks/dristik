"""City-level and regional AI observation API.

Mounted under /api/v1/projects/{project_id}/ai-visibility/geo/... Location registry and engine
capabilities, regional comparison (countries, cities, languages, one prompt across locations),
local competitor rankings, regional citation history, execution history and failures per
location, and geographic opportunities.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.ai_visibility import engines as eng
from app.ai_visibility import geo_metrics, geo_registry, runner, store
from app.api.routes.workspace.ai_visibility import BASE, Filters, _csv, _guard, _project, _read, _write
from app.identity.authorizer import UserIdentity
from app.source_intel import store as sstore

router = APIRouter(prefix="/projects", tags=["AI Visibility: Geography"])
GEO = BASE + "/geo"


class GeoFilters(Filters):
    def __init__(self, days: int = Query(30, ge=1, le=730), engines: Optional[str] = None, locations: Optional[str] = None,
                 prompt_ids: Optional[str] = None, category: Optional[str] = None, tag: Optional[str] = None,
                 campaign: Optional[str] = None, country: Optional[str] = None, languages: Optional[str] = None):
        super().__init__(days, engines, locations, prompt_ids, category, tag, campaign)
        self.country = (country or "").upper() or None
        self.languages = [x.lower() for x in _csv(languages) or []] or None

    def all_obs(self, org_id: str, project_id: str, *, previous: bool = False) -> List[Dict[str, Any]]:
        now = datetime.now(timezone.utc)
        since = now - timedelta(days=self.days)
        args: Dict[str, Any] = {"since": (since - timedelta(days=self.days)).isoformat(), "until": since.isoformat()} \
            if previous else {"since": since.isoformat()}
        obs = store.query_observations(org_id, project_id, engines=self.engines, location_keys=self.locations,
                                       prompt_ids=self.resolve_prompt_ids(org_id, project_id), **args)
        if self.country:
            obs = [o for o in obs if o.get("req_country") == self.country]
        if self.languages:
            obs = [o for o in obs if (o.get("req_language") or "en") in self.languages]
        return obs

    def rows(self, org_id: str, project_id: str) -> List[Dict[str, Any]]:
        rows = store.query_citations(org_id, project_id, since=self.since(), engines=self.engines,
                                     location_keys=self.locations, prompt_ids=self.resolve_prompt_ids(org_id, project_id))
        if self.country:
            rows = [r for r in rows if r["location_key"].startswith(self.country + "|")]
        if self.languages:
            rows = [r for r in rows if r["location_key"].rsplit("|", 1)[-1] in self.languages]
        return rows

    def echo(self) -> Dict[str, Any]:
        return {**super().echo(), "country": self.country, "languages": self.languages}


def _ctx(user: UserIdentity, project_id: str, f: GeoFilters) -> Dict[str, Any]:
    project = _project(user, project_id)
    runner.backfill_legacy_citations(user.org_id, project)
    inputs = runner.brand_inputs(project)
    return {"project": project, "obs": f.all_obs(user.org_id, project_id), "rows": f.rows(user.org_id, project_id),
            "classes": sstore.classes(user.org_id, project_id), "competitors": inputs["competitors"],
            "brand": inputs["brand"]["name"]}


# ------------------------------------------------------------------------------ registry & capabilities
@router.get(GEO + "/registry")
def registry(project_id: str, q: str = Query("", max_length=80), country: str = Query("", max_length=2),
             limit: int = Query(50, ge=1, le=200), user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return geo_registry.search(q, country, limit)


@router.get(GEO + "/capabilities")
def capabilities(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    out = []
    for key, e in eng.ENGINES.items():
        method, _, reasons = eng.resolve(key)
        out.append({"engine_key": key, "name": e.name, "available": method is not None,
                    "active_method": method.label if method else None,
                    "geo": eng.geo_capability(method) if method else None,
                    "methods": [{"label": m.label, **eng.geo_capability(m)} for m in e.methods],
                    "unavailable_reasons": [] if method else reasons})
    return {"engines": out, "proxy_policy": (
        "Dristik uses only location options the providers offer for their own service: a provider location "
        "parameter (city, region or country) or the provider's own country routing. No other proxy is used. "
        "Neither counts as proof of location; see each observation's verification."),
        "statuses": {
            eng.GEO_CITY_TARGETED: "City sent as a provider location parameter (requested, not verified).",
            eng.GEO_REGION_TARGETED: "Region sent as a provider location parameter (requested, not verified).",
            eng.GEO_PROVIDER_TARGETED: "Country sent to the provider (requested, not verified).",
            eng.GEO_PROVIDER_CONFIRMED: "The provider's own response reports the requested country.",
            eng.GEO_COUNTRY_ONLY: "A city or region was requested; only the country could be targeted.",
            eng.GEO_PROMPT_HINT_ONLY: "Location stated in the prompt only; the engine has no location control.",
            eng.GEO_NOT_CONTROLLED: "No location control; the answer is not location-specific.",
            eng.GEO_MISMATCH: "The provider reports a different country than requested."}}


# ------------------------------------------------------------------------------ comparison
@router.get(GEO + "/locations")
def locations(project_id: str, f: GeoFilters = Depends(), user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    c = _ctx(user, project_id, f)
    return {"filters": f.echo(), "brand": c["brand"],
            "locations": geo_metrics.locations(c["obs"], c["rows"], c["classes"], c["competitors"], c["brand"])}


@router.get(GEO + "/countries")
def countries(project_id: str, f: GeoFilters = Depends(), user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    c = _ctx(user, project_id, f)
    return {"filters": f.echo(), "brand": c["brand"],
            "countries": geo_metrics.countries(c["obs"], c["competitors"], c["brand"]),
            "languages": geo_metrics.languages(c["obs"], c["competitors"], c["brand"])}


@router.get(GEO + "/cities")
def cities(project_id: str, f: GeoFilters = Depends(), user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    c = _ctx(user, project_id, f)
    locs = geo_metrics.locations(c["obs"], c["rows"], c["classes"], c["competitors"], c["brand"])
    return {"filters": f.echo(), "brand": c["brand"], "locations": [l for l in locs if l["level"] in ("city", "region")],
            "country_baseline": [l for l in locs if l["level"] == "country"]}


@router.get(GEO + "/prompts/{prompt_id}")
def prompt_across(project_id: str, prompt_id: str, f: GeoFilters = Depends(),
                  user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    c = _ctx(user, project_id, f)
    prompt = store.get_prompt(user.org_id, project_id, prompt_id)
    if prompt is None:
        raise HTTPException(status_code=404, detail="Prompt not found.")
    from app.ai_visibility import prompts as prompt_mod

    rendered = [{"location": l, "label": store.location_label(l), **prompt_mod.render(prompt, l)} for l in prompt["locations"]]
    return {"filters": f.echo(), "asked": rendered,
            **geo_metrics.prompt_across_locations(prompt, c["obs"], c["rows"], c["classes"], c["competitors"], c["brand"])}


@router.get(GEO + "/rankings")
def rankings(project_id: str, f: GeoFilters = Depends(), user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    c = _ctx(user, project_id, f)
    locs = geo_metrics.locations(c["obs"], c["rows"], c["classes"], c["competitors"], c["brand"])
    return {"filters": f.echo(), "brand": c["brand"],
            "locations": [{k: l[k] for k in ("location_key", "label", "level", "observations", "ranking", "verification")}
                          for l in locs]}


@router.get(GEO + "/citation-history")
def citation_history(project_id: str, f: GeoFilters = Depends(), granularity: str = Query("day"),
                     user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    c = _ctx(user, project_id, f)
    from app.ai_visibility import source_metrics

    prev = f.all_obs(user.org_id, project_id, previous=True)
    since = (datetime.now(timezone.utc) - timedelta(days=2 * f.days)).isoformat()
    all_rows = store.query_citations(user.org_id, project_id, since=since, engines=f.engines, location_keys=f.locations)
    hist = source_metrics.history([o for o in c["obs"] if o["status"] == "SUCCESS"],
                                  [o for o in prev if o["status"] == "SUCCESS"], all_rows, c["classes"], c["competitors"],
                                  {p["prompt_id"]: p["prompt_text"] for p in store.list_prompts(user.org_id, project_id)})
    by_loc: Dict[str, Dict[str, int]] = {}
    for kind in ("acquired", "lost", "improved", "declined", "competitor_gains", "competitor_losses"):
        for item in hist[kind]:
            by_loc.setdefault(item["location_key"], {}).setdefault(kind, 0)
            by_loc[item["location_key"]][kind] += 1
    return {"filters": f.echo(), **_guard(geo_metrics.citation_history, c["obs"], c["rows"], c["classes"], granularity),
            "changes": hist, "changes_by_location": by_loc}


@router.get(GEO + "/execution")
def execution(project_id: str, f: GeoFilters = Depends(), user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return {"filters": f.echo(), "rows": geo_metrics.execution(f.all_obs(user.org_id, project_id))}


# ------------------------------------------------------------------------------ opportunities
@router.get(GEO + "/opportunities")
def opportunities(project_id: str, f: GeoFilters = Depends(), user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    c = _ctx(user, project_id, f)
    from app.ai_visibility import opportunities as opps

    pages, analysis_id = opps.customer_pages_for(user.org_id, c["project"])
    out = geo_metrics.opportunities(c["obs"], f.all_obs(user.org_id, project_id, previous=True), c["rows"], c["classes"],
                                    c["competitors"], c["brand"], pages if analysis_id else None)
    return {"filters": f.echo(), "audit_analysis_id": analysis_id, **out}


class GeoStudioBody(BaseModel):
    location_key: str = Field(..., max_length=200)
    days: int = Field(30, ge=1, le=730)


@router.post(GEO + "/opportunities/send-to-studio")
def geo_send_to_studio(project_id: str, body: GeoStudioBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    project = _project(user, project_id)
    from app.ai_visibility import opportunities as opps
    from app.brand_vault import knowledge as brand_knowledge
    from app.content_studio.pipeline import content_studio

    f = GeoFilters(days=body.days, engines=None, locations=body.location_key, prompt_ids=None, category=None, tag=None,
                   campaign=None, country=None, languages=None)
    c = _ctx(user, project_id, f)
    pages, analysis_id = opps.customer_pages_for(user.org_id, project)
    found = geo_metrics.opportunities(c["obs"], f.all_obs(user.org_id, project_id, previous=True), c["rows"], c["classes"],
                                      c["competitors"], c["brand"], pages if analysis_id else None)
    item = next((o for o in found["content_opportunities"] if o["location_key"] == body.location_key), None)
    if item is None:
        raise HTTPException(status_code=404, detail="No geographic content opportunity for this location in the period.")
    aid = opps.latest_analysis_id(user.org_id, project)
    if not aid:
        raise HTTPException(status_code=400, detail="The Content Studio works from an audit: run an audit of this "
                                                    "project's site first.")
    place = item["label"].split(" (")[0]
    created = content_studio.create_item(
        analysis_id=aid, org_id=user.org_id, title=f"Local visibility: {place}"[:200],
        target_query=f"{c['brand']} {place}"[:200], target_url=None, content_type="location_page", pillar="GEO",
        brief={"source": "ai_visibility_geographic_opportunity", **item,
               **brand_knowledge.studio_snapshot(user.org_id, project_id, f"{c['brand']} {place}", user.user_id),
               "rules": "Use only the customer's own verifiable local information. Do not invent addresses, "
                        "clients or local claims."},
        created_by=user.user_id)
    return {"content_item": created, "opportunity": item}
