"""AI Shopping and Agentic Commerce Intelligence API: /api/v1/projects/{project_id}/shopping/...

Reading needs audit:read. Changing the catalogue, settings, shopping questions and match decisions, and
running paid collection (charged through the credit gateway), needs audit:create.
"""
from __future__ import annotations

import base64
import binascii
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.identity.authorizer import UserIdentity
from app.identity.deps import require_permission
from app.shopping import amazon, catalog, health, insights, monitor, store, surfaces

router = APIRouter(prefix="/projects", tags=["AI Shopping"])
S = "/{project_id}/shopping"
_read = require_permission("audit:read")
_write = require_permission("audit:create")
MAX_UPLOAD = 15 * 1024 * 1024


def _project(user: UserIdentity, project_id: str) -> Dict[str, Any]:
    from app.workspace.store import ProjectNotFound, get_registry

    try:
        return get_registry().get_project(user.org_id, project_id)
    except ProjectNotFound:
        raise HTTPException(status_code=404, detail="Project not found.")


def _err(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except KeyError:
        raise HTTPException(status_code=404, detail="Not found.")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


def _actor(user: UserIdentity) -> str:
    return getattr(user, "user_id", None) or getattr(user, "email", None) or "user"


# ------------------------------------------------------------------------------ meta / overview / settings
@router.get(S + "/meta")
def meta(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return {"surfaces": surfaces.public(), "fields": surfaces.FIELDS, "default_surfaces": surfaces.DEFAULT_SURFACES,
            "field_statuses": {"OBSERVED": "Shown in this response.",
                               "NOT_IN_RESPONSE": "The method can carry this, but this response had none. It does not prove the surface hid it.",
                               "UNOBSERVABLE": "The collection method cannot see this. Nothing is filled in."},
            "catalogue_kinds": catalog.KINDS, "health_checks": {k: {"label": v[0], "severity": v[1]} for k, v in health.CHECKS.items()},
            "amazon_marketplaces": list(amazon.MARKETPLACES), "rufus": amazon.RUFUS}


@router.get(S + "/overview")
def overview(project_id: str, days: int = Query(30, ge=1, le=365), user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    return insights.overview(user.org_id, _project(user, project_id), days)


class SettingsBody(BaseModel):
    own_merchant_names: Optional[List[str]] = None
    approved_merchants: Optional[List[str]] = None
    price_tolerance_pct: Optional[float] = Field(None, ge=0, le=50)
    monitoring_enabled: Optional[bool] = None
    monitor_frequency_days: Optional[int] = Field(None, ge=1, le=90)


@router.get(S + "/settings")
def get_settings(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return store.settings(user.org_id, project_id)


@router.put(S + "/settings")
def put_settings(project_id: str, body: SettingsBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    _project(user, project_id)
    data = body.model_dump(exclude_none=True)
    for k in ("own_merchant_names", "approved_merchants"):
        if k in data:
            data[k] = [x.strip()[:120] for x in data[k] if x.strip()][:50]
    return store.save_settings(user.org_id, project_id, data)


# ------------------------------------------------------------------------------ catalogue
class SourceBody(BaseModel):
    kind: str
    name: str = Field("", max_length=120)
    integration_id: Optional[str] = None
    merchant_account_id: Optional[str] = None
    url: Optional[str] = None
    urls: Optional[List[str]] = None
    auto_sync: bool = False
    interval_hours: int = Field(24, ge=1, le=720)


def _source_config(body: SourceBody, org: str) -> Dict[str, Any]:
    k = body.kind
    if k not in catalog.KINDS:
        raise ValueError(f"Unknown source kind. Use one of: {', '.join(catalog.KINDS)}.")
    if k in ("shopify", "woocommerce", "merchant_center"):
        conns = [c for c in catalog.connections(org) if c["kind"] == k]
        if not body.integration_id or body.integration_id not in {c["integration_id"] for c in conns}:
            raise ValueError(f"Connect {catalog.KINDS[k].split(' (')[0]} in Integrations first, then choose that connection.")
        cfg: Dict[str, Any] = {"integration_id": body.integration_id}
        if k == "merchant_center":
            cfg["merchant_account_id"] = (body.merchant_account_id or "").strip()
        return cfg
    if k == "feed_url":
        if not (body.url or "").startswith(("http://", "https://")):
            raise ValueError("Enter the feed URL (http or https).")
        return {"url": body.url.strip()}
    if k == "structured_data":
        urls = [u.strip() for u in body.urls or [] if u.strip().startswith(("http://", "https://"))][:200]
        if not urls:
            raise ValueError("Enter product page URLs or a sitemap URL.")
        return {"urls": urls}
    return {}


@router.get(S + "/catalog/connections")
def catalog_connections(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return {"connections": catalog.connections(user.org_id), "kinds": catalog.KINDS}


@router.get(S + "/catalog/sources")
def list_sources(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    prods = store.products(user.org_id, project_id)
    out = []
    for s in store.sources(user.org_id, project_id):
        last = (store.syncs(user.org_id, project_id, source_id=s["source_id"], limit=1) or [None])[0]
        out.append({**s, "products": sum(1 for p in prods if p["source_id"] == s["source_id"]), "last_sync": last})
    return {"sources": out}


@router.post(S + "/catalog/sources", status_code=201)
def add_source(project_id: str, body: SourceBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    _project(user, project_id)
    cfg = _err(_source_config, body, user.org_id)
    if body.kind == "csv" and body.auto_sync:
        raise HTTPException(status_code=400, detail="A CSV upload cannot sync automatically. Use a feed URL for that.")
    name = body.name.strip() or catalog.KINDS[body.kind].split(" (")[0]
    return store.add_source(user.org_id, project_id, body.kind, name, cfg, body.auto_sync and body.kind in catalog.SYNCABLE,
                            body.interval_hours, _actor(user))


class SourcePatch(BaseModel):
    name: Optional[str] = Field(None, max_length=120)
    auto_sync: Optional[bool] = None
    interval_hours: Optional[int] = Field(None, ge=1, le=720)


@router.patch(S + "/catalog/sources/{source_id}")
def patch_source(project_id: str, source_id: str, body: SourcePatch, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    _project(user, project_id)
    s = store.get_source(user.org_id, project_id, source_id)
    if s is None:
        raise HTTPException(status_code=404, detail="Source not found.")
    fields = body.model_dump(exclude_none=True)
    if fields.get("auto_sync") and s["kind"] not in catalog.SYNCABLE:
        raise HTTPException(status_code=400, detail="This source cannot sync automatically.")
    if "auto_sync" in fields:
        fields["auto_sync"] = int(fields["auto_sync"])
    store.update_source(user.org_id, project_id, source_id, **fields)
    return store.get_source(user.org_id, project_id, source_id)  # type: ignore[return-value]


@router.delete(S + "/catalog/sources/{source_id}")
def delete_source(project_id: str, source_id: str, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    _project(user, project_id)
    if not store.delete_source(user.org_id, project_id, source_id):
        raise HTTPException(status_code=404, detail="Source not found.")
    return {"deleted": True}


class SyncBody(BaseModel):
    content: Optional[str] = None       # CSV / feed text, or base64 when encoding="base64"
    encoding: str = "text"


def _decode(body: SyncBody) -> Optional[str]:
    if not body.content:
        return None
    raw = body.content
    if body.encoding == "base64":
        try:
            data = base64.b64decode(raw, validate=True)
        except (binascii.Error, ValueError):
            raise HTTPException(status_code=400, detail="The file is not valid base64.")
        if len(data) > MAX_UPLOAD:
            raise HTTPException(status_code=413, detail="The file is larger than 15 MB.")
        return data.decode("utf-8-sig", errors="replace")
    if len(raw) > MAX_UPLOAD:
        raise HTTPException(status_code=413, detail="The file is larger than 15 MB.")
    return raw.lstrip("﻿")


@router.post(S + "/catalog/sources/{source_id}/sync")
async def sync_source(project_id: str, source_id: str, body: SyncBody, background: BackgroundTasks,
                      user: UserIdentity = Depends(_write)) -> Any:
    project = _project(user, project_id)
    s = store.get_source(user.org_id, project_id, source_id)
    if s is None:
        raise HTTPException(status_code=404, detail="Source not found.")
    if s["kind"] == "csv":
        data = _decode(body)
        if not data:
            raise HTTPException(status_code=400, detail="Upload a CSV file to import.")
        return await catalog.sync(user.org_id, project, source_id, data=data)
    background.add_task(catalog.sync, user.org_id, project, source_id)
    return {"status": "QUEUED", "source_id": source_id}


@router.get(S + "/catalog/products")
def list_products(project_id: str, status: str = Query("active", pattern="^(active|removed|all)$"), q: str = "",
                  user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    rows = store.products(user.org_id, project_id, status=None if status == "all" else status)
    if q:
        ql = q.lower()
        rows = [r for r in rows if ql in r["title"].lower() or ql == (r.get("sku") or "").lower() or ql == (r.get("gtin") or "")]
    return {"products": rows[:2000], "total": len(rows)}


@router.get(S + "/catalog/products/{product_key}")
def product_detail(project_id: str, product_key: str, days: int = Query(90, ge=1, le=365), user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    return _err(insights.product_detail, user.org_id, _project(user, project_id), product_key, days)


@router.get(S + "/catalog/syncs")
def list_syncs(project_id: str, source_id: Optional[str] = None, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return {"syncs": store.syncs(user.org_id, project_id, source_id=source_id)}


@router.get(S + "/catalog/changes")
def list_changes(project_id: str, product_key: Optional[str] = None, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    titles = {p["product_key"]: p["title"] for p in store.products(user.org_id, project_id, status=None)}
    return {"changes": [{**c, "title": titles.get(c["product_key"])} for c in store.changes(user.org_id, project_id, product_key=product_key)]}


@router.get(S + "/catalog/duplicates")
def list_duplicates(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return {"duplicates": health.duplicates(user.org_id, project_id), "variant_groups": health.variant_groups(user.org_id, project_id)}


class PageCheckBody(BaseModel):
    limit: int = Field(50, ge=1, le=health.MAX_PAGE_CHECKS)
    product_keys: Optional[List[str]] = None


@router.post(S + "/catalog/page-checks", status_code=202)
def page_checks(project_id: str, body: PageCheckBody, background: BackgroundTasks, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    project = _project(user, project_id)
    background.add_task(health.check_pages, user.org_id, project, limit=body.limit, product_keys=body.product_keys)
    return {"status": "QUEUED", "limit": body.limit}


# ------------------------------------------------------------------------------ shopping prompts & runs
class PromptBody(BaseModel):
    prompt_text: str
    surfaces: Optional[List[str]] = None
    country: Optional[str] = None
    category: str = ""


class PromptPatch(BaseModel):
    surfaces: Optional[List[str]] = None
    enabled: Optional[bool] = None
    category: Optional[str] = None


@router.get(S + "/prompts")
def list_prompts(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    obs = store.observations(user.org_id, project_id, limit=5000)
    last: Dict[str, Dict[str, Any]] = {}
    for o in obs:
        last.setdefault(o["prompt_id"], {}).setdefault(o["surface"], {"status": o["status"], "observed_at": o["observed_at"], "products": o["products"]})
    return {"prompts": [{**p, "latest": last.get(p["prompt_id"], {})} for p in store.prompts(user.org_id, project_id)],
            "limit": monitor.MAX_PROMPTS}


@router.post(S + "/prompts", status_code=201)
def add_prompt(project_id: str, body: PromptBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    return _err(monitor.add_prompt, user.org_id, _project(user, project_id), body.model_dump(), _actor(user))


@router.patch(S + "/prompts/{prompt_id}")
def patch_prompt(project_id: str, prompt_id: str, body: PromptPatch, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    _project(user, project_id)
    if store.get_prompt(user.org_id, project_id, prompt_id) is None:
        raise HTTPException(status_code=404, detail="Question not found.")
    fields: Dict[str, Any] = {}
    if body.surfaces is not None:
        for s in body.surfaces:
            _err(surfaces.surface, s)
        if not body.surfaces:
            raise HTTPException(status_code=400, detail="Choose at least one surface.")
        import json

        fields["surfaces_json"] = json.dumps(list(dict.fromkeys(body.surfaces)))
    if body.enabled is not None:
        fields["enabled"] = int(body.enabled)
    if body.category is not None:
        fields["category"] = body.category[:80]
    store.update_prompt(user.org_id, project_id, prompt_id, **fields)
    return store.get_prompt(user.org_id, project_id, prompt_id)  # type: ignore[return-value]


@router.delete(S + "/prompts/{prompt_id}")
def delete_prompt(project_id: str, prompt_id: str, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    _project(user, project_id)
    if not store.delete_prompt(user.org_id, project_id, prompt_id):
        raise HTTPException(status_code=404, detail="Question not found.")
    return {"deleted": True, "note": "Past observations of this question are kept."}


class RunBody(BaseModel):
    prompt_ids: Optional[List[str]] = None
    surfaces: Optional[List[str]] = None


@router.post(S + "/run", status_code=202)
def run(project_id: str, body: RunBody, background: BackgroundTasks, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    project = _project(user, project_id)
    for s in body.surfaces or []:
        _err(surfaces.surface, s)
    n = monitor.planned(user.org_id, project_id, body.prompt_ids)
    if not n:
        raise HTTPException(status_code=400, detail="Add an enabled shopping question first.")
    background.add_task(monitor.run, user.org_id, project, prompt_ids=body.prompt_ids, surface_keys=body.surfaces)
    return {"status": "QUEUED", "planned": n}


@router.get(S + "/runs")
def list_runs(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return {"runs": store.runs(user.org_id, project_id)}


@router.get(S + "/observations")
def observations(project_id: str, days: int = Query(90, ge=1, le=365), surface: Optional[str] = None,
                 prompt_id: Optional[str] = None, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    return insights.history(user.org_id, _project(user, project_id), days, surface, prompt_id)


@router.get(S + "/observations/{obs_id}")
def observation(project_id: str, obs_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    o = store.get_observation(user.org_id, project_id, obs_id)
    if o is None:
        raise HTTPException(status_code=404, detail="Observation not found.")
    return o


# ------------------------------------------------------------------------------ matching
@router.get(S + "/matches")
def matches(project_id: str, status: str = Query("unmatched", pattern="^(unmatched|possible|rejected)$"),
            days: int = Query(90, ge=1, le=365), user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    return {"rows": insights.unmatched(user.org_id, _project(user, project_id), days, status)}


@router.post(S + "/matches/rematch")
def rematch(project_id: str, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    return monitor.rematch(user.org_id, _project(user, project_id))


class MatchBody(BaseModel):
    decision: str
    product_key: Optional[str] = None


@router.post(S + "/matches/{row_id}")
def review_match(project_id: str, row_id: str, body: MatchBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    return _err(monitor.review_match, user.org_id, _project(user, project_id), row_id, body.decision, body.product_key)


# ------------------------------------------------------------------------------ insights
@router.get(S + "/sku-visibility")
def sku_visibility(project_id: str, days: int = Query(30, ge=1, le=365), surface: Optional[str] = None,
                   user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    return insights.sku_visibility(user.org_id, _project(user, project_id), days, surface)


@router.get(S + "/products/compare")
def compare(project_id: str, days: int = Query(30, ge=1, le=365), prompt_id: Optional[str] = None,
            user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    return insights.product_comparison(user.org_id, _project(user, project_id), days, prompt_id)


@router.get(S + "/merchants")
def merchants(project_id: str, days: int = Query(30, ge=1, le=365), user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    return insights.merchant_comparison(user.org_id, _project(user, project_id), days)


@router.get(S + "/competitors")
def competitors(project_id: str, days: int = Query(30, ge=1, le=365), user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    return insights.competitor_intelligence(user.org_id, _project(user, project_id), days)


@router.get(S + "/health")
def product_health(project_id: str, days: int = Query(30, ge=1, le=365), user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    return health.report(user.org_id, _project(user, project_id), days)


# ------------------------------------------------------------------------------ Amazon listings
class ListingBody(BaseModel):
    asin: str
    marketplace: str = "amazon.com"
    title: str
    brand: Optional[str] = None
    bullets: List[str] = []
    description: str = ""
    specs: Dict[str, str] = {}
    variations: List[Dict[str, Any]] = []
    price: Optional[str] = None
    currency: Optional[str] = None
    images: Optional[int] = None
    reviews: Optional[Dict[str, Any]] = None
    questions: List[Any] = []
    product_key: Optional[str] = None


@router.get(S + "/amazon/listings")
def list_listings(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    project = _project(user, project_id)
    out = []
    for lst in store.listings(user.org_id, project_id):
        a = amazon.analyse(user.org_id, project, lst)
        out.append({"listing_id": lst["listing_id"], "asin": lst["asin"], "marketplace": lst["marketplace"], "title": a["title"],
                    "product_key": lst.get("product_key"), "content_score": a["content_score"], "updated_at": lst["updated_at"],
                    "scores": {k: v.get("score") for k, v in a["dimensions"].items()}})
    return {"listings": out, "rufus_visibility": amazon.RUFUS}


@router.post(S + "/amazon/listings", status_code=201)
def save_listing(project_id: str, body: ListingBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    project = _project(user, project_id)
    lst = _err(amazon.save, user.org_id, project, body.model_dump(), _actor(user))
    return amazon.analyse(user.org_id, project, lst)


class ListingImport(BaseModel):
    content: str


@router.post(S + "/amazon/listings/import")
def import_listings(project_id: str, body: ListingImport, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    if len(body.content) > MAX_UPLOAD:
        raise HTTPException(status_code=413, detail="The file is larger than 15 MB.")
    return amazon.import_csv(user.org_id, _project(user, project_id), body.content.lstrip("﻿"), _actor(user))


@router.get(S + "/amazon/listings/{listing_id}")
def get_listing(project_id: str, listing_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    project = _project(user, project_id)
    lst = store.get_listing(user.org_id, project_id, listing_id)
    if lst is None:
        raise HTTPException(status_code=404, detail="Listing not found.")
    return {**amazon.analyse(user.org_id, project, lst), "data": lst["data"],
            "suggested_questions": amazon.suggest_questions(user.org_id, project, lst)}


@router.delete(S + "/amazon/listings/{listing_id}")
def delete_listing(project_id: str, listing_id: str, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    _project(user, project_id)
    if not store.delete_listing(user.org_id, project_id, listing_id):
        raise HTTPException(status_code=404, detail="Listing not found.")
    return {"deleted": True}
