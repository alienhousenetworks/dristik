"""Citation and source intelligence API.

Mounted under /api/v1/projects/{project_id}/ai-visibility next to the visibility API. Covers
citation history and position timelines, retrieved-vs-cited analysis, source categorisation
(with manual corrections and a review queue), domain ownership, competitor sources and citation
opportunities sent to the GEO Content Studio.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.ai_visibility import opportunities as opps
from app.ai_visibility import runner, source_metrics, store
from app.api.routes.workspace.ai_visibility import BASE, Filters, _csv, _guard, _manage, _project, _read, _write
from app.identity.authorizer import UserIdentity
from app.source_intel import service as source_service
from app.source_intel import store as sstore
from app.source_intel.domains import CATEGORIES

router = APIRouter(prefix="/projects", tags=["AI Visibility: Sources"])


class SourceFilters(Filters):
    """Visibility filters plus competitor, source category and an explicit date range."""

    def __init__(self, days: int = Query(30, ge=1, le=730), engines: Optional[str] = None,
                 locations: Optional[str] = None, prompt_ids: Optional[str] = None, category: Optional[str] = None,
                 tag: Optional[str] = None, campaign: Optional[str] = None, competitor: Optional[str] = None,
                 source_category: Optional[str] = None, date_from: Optional[str] = None,
                 date_to: Optional[str] = None):
        super().__init__(days, engines, locations, prompt_ids, category, tag, campaign)
        self.competitor = competitor or None
        self.source_categories = [c.upper() for c in _csv(source_category) or []] or None
        bad = [c for c in self.source_categories or [] if c not in CATEGORIES]
        if bad:
            raise HTTPException(status_code=400, detail=f"Unknown source category: {', '.join(bad)}.")
        self.date_from, self.date_to = _date(date_from), _date(date_to, end=True)

    def window(self) -> tuple:
        since = self.date_from or self.since()
        return since, self.date_to

    def previous_window(self) -> tuple:
        since, until = self.window()
        start = datetime.fromisoformat(since)
        end = datetime.fromisoformat(until) if until else datetime.now(timezone.utc)
        return (start - (end - start)).isoformat(), since

    def rows(self, org_id: str, project_id: str, *, previous: bool = False, **extra: Any) -> List[Dict[str, Any]]:
        since, until = self.previous_window() if previous else self.window()
        return store.query_citations(org_id, project_id, since=since, until=until, engines=self.engines,
                                     location_keys=self.locations,
                                     prompt_ids=self.resolve_prompt_ids(org_id, project_id),
                                     competitor=self.competitor, **extra)

    def obs(self, org_id: str, project_id: str, *, previous: bool = False) -> List[Dict[str, Any]]:
        since, until = self.previous_window() if previous else self.window()
        return store.query_observations(org_id, project_id, since=since, until=until, engines=self.engines,
                                        location_keys=self.locations, statuses=["SUCCESS"],
                                        prompt_ids=self.resolve_prompt_ids(org_id, project_id))

    def echo(self) -> Dict[str, Any]:
        since, until = self.window()
        return {**super().echo(), "competitor": self.competitor, "source_category": self.source_categories,
                "date_from": since, "date_to": until}


def _date(value: Optional[str], *, end: bool = False) -> Optional[str]:
    if not value:
        return None
    try:
        d = datetime.fromisoformat(value)
    except ValueError:
        raise HTTPException(status_code=400, detail="Dates must be ISO format (YYYY-MM-DD).")
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    if end and len(value) <= 10:
        d += timedelta(days=1)  # date_to is inclusive of that whole day
    return d.isoformat()


def _context(org_id: str, project: Dict[str, Any], f: SourceFilters, *, previous: bool = False) -> Dict[str, Any]:
    """Filtered rows, current classes and competitor list. A source-category filter keeps whole
    answers that cite such a source, so share and co-citation figures stay meaningful."""
    pid = project["project_id"]
    rows = f.rows(org_id, pid, previous=previous)
    classes = sstore.classes(org_id, pid)
    if f.source_categories:
        keep = {r["observation_id"] for r in rows
                if source_metrics.category_of(r, classes) in f.source_categories and source_metrics.is_cited(r)}
        rows = [r for r in rows if r["observation_id"] in keep]
    comps = source_service.project_context(org_id, project)["competitors"]
    if f.competitor:
        comps = [c for c in comps if c["hostname"] == f.competitor]
    return {"rows": rows, "classes": classes, "competitors": comps}


def _prompt_text(org_id: str, project_id: str) -> Dict[str, str]:
    return {p["prompt_id"]: p["prompt_text"] for p in store.list_prompts(org_id, project_id)}


def _ensure_backfill(org_id: str, project: Dict[str, Any]) -> None:
    runner.backfill_legacy_citations(org_id, project)


# ------------------------------------------------------------------------------ dashboard & records
@router.get(BASE + "/sources/overview")
def sources_overview(project_id: str, f: SourceFilters = Depends(), user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    project = _project(user, project_id)
    _ensure_backfill(user.org_id, project)
    ctx = _context(user.org_id, project, f)
    prev = _context(user.org_id, project, f, previous=True)
    valid = len(f.obs(user.org_id, project_id))
    review = source_service.review_queue(user.org_id, project_id, store.citation_domains(user.org_id, project_id))
    return {"filters": f.echo(), "categories": list(CATEGORIES), "review_pending": len(review),
            **source_metrics.dashboard(ctx["rows"], prev["rows"], ctx["classes"], valid, ctx["competitors"])}


@router.get(BASE + "/citations/records")
def citation_records(project_id: str, f: SourceFilters = Depends(), state: Optional[str] = None,
                     domain: Optional[str] = None, url: Optional[str] = None, observation_id: Optional[str] = None,
                     limit: int = Query(200, ge=1, le=1000), offset: int = Query(0, ge=0),
                     user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    project = _project(user, project_id)
    _ensure_backfill(user.org_id, project)
    rows = f.rows(user.org_id, project_id, states=_csv(state), domains=_csv(domain), canonical_urls=_csv(url),
                  observation_ids=_csv(observation_id), limit=limit, offset=offset)
    classes = sstore.classes(user.org_id, project_id)
    for r in rows:
        r["category"] = source_metrics.category_of(r, classes)
    if f.source_categories:
        rows = [r for r in rows if r["category"] in f.source_categories]
    return {"filters": f.echo(), "records": rows, "limit": limit, "offset": offset}


@router.get(BASE + "/citations/history")
def citation_history(project_id: str, f: SourceFilters = Depends(), user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    project = _project(user, project_id)
    _ensure_backfill(user.org_id, project)
    cur, prev = f.obs(user.org_id, project_id), f.obs(user.org_id, project_id, previous=True)
    since, _ = f.previous_window()
    _, until = f.window()
    rows = store.query_citations(user.org_id, project_id, since=since, until=until, engines=f.engines,
                                 location_keys=f.locations, prompt_ids=f.resolve_prompt_ids(user.org_id, project_id))
    classes = sstore.classes(user.org_id, project_id)
    comps = _context(user.org_id, project, f)["competitors"]
    return {"filters": f.echo(), "previous_window": f.previous_window(),
            **source_metrics.history(cur, prev, rows, classes, comps, _prompt_text(user.org_id, project_id))}


@router.get(BASE + "/citations/timeline")
def citation_timeline(project_id: str, target: str = Query("brand"), value: str = Query(""),
                      granularity: str = Query("day"), f: SourceFilters = Depends(),
                      user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    project = _project(user, project_id)
    _ensure_backfill(user.org_id, project)
    if target in ("url", "domain", "competitor") and not value:
        raise HTTPException(status_code=400, detail=f"A value is required for target '{target}'.")
    ctx = _context(user.org_id, project, f)
    return {"filters": f.echo(), **_guard(source_metrics.timeline, ctx["rows"], f.obs(user.org_id, project_id),
                                          ctx["classes"], target=target, value=value, granularity=granularity)}


@router.get(BASE + "/citations/retrieval")
def retrieval(project_id: str, f: SourceFilters = Depends(), user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    project = _project(user, project_id)
    _ensure_backfill(user.org_id, project)
    ctx = _context(user.org_id, project, f)
    return {"filters": f.echo(), **source_metrics.retrieval_explorer(ctx["rows"], ctx["classes"], ctx["competitors"])}


# ------------------------------------------------------------------------------ domains
@router.get(BASE + "/sources/domains")
def domains(project_id: str, f: SourceFilters = Depends(), search: str = Query(""),
            user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    project = _project(user, project_id)
    _ensure_backfill(user.org_id, project)
    ctx = _context(user.org_id, project, f)
    items = source_metrics.domains_list(ctx["rows"], ctx["classes"], search=search.lower().strip())
    if f.source_categories:
        items = [d for d in items if d["category"] in f.source_categories]
    return {"filters": f.echo(), "domains": items}


@router.get(BASE + "/sources/domains/{domain}")
def domain_detail(project_id: str, domain: str, f: SourceFilters = Depends(),
                  user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    project = _project(user, project_id)
    _ensure_backfill(user.org_id, project)
    host = source_service.classifier.normalize_domain(domain)
    rows = f.rows(user.org_id, project_id)
    classes = sstore.classes(user.org_id, project_id)
    if host not in classes and not any(r["domain"] == host for r in rows):
        raise HTTPException(status_code=404, detail="This domain has not appeared as a source for this project.")
    return {"filters": f.echo(), **source_metrics.domain_detail(
        host, rows, classes, sstore.events(user.org_id, project_id, host),
        sstore.profiles([host]).get(host), sstore.overrides(user.org_id, project_id).get(host),
        f.obs(user.org_id, project_id))}


class ClassificationBody(BaseModel):
    category: str = Field(..., max_length=20, json_schema_extra={"enum": ["OWNED", "COMPETITOR", "EDITORIAL", "UGC", "REFERENCE", "OTHER", "UNKNOWN"]})
    note: str = Field("", max_length=500)
    competitor_name: str = Field("", max_length=120)


def _after_change(org_id: str, project_id: str, domain: str) -> None:
    c = sstore.classes(org_id, project_id, [domain]).get(domain)
    if c:
        store.apply_classification(org_id, project_id, domain, c["category"], (c.get("evidence") or {}).get("competitor"))


@router.put(BASE + "/sources/domains/{domain}/classification")
def set_classification(project_id: str, domain: str, body: ClassificationBody,
                       user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    project = _project(user, project_id)
    res = _guard(source_service.correct, user.org_id, project, domain, body.category, actor=user.user_id,
                 note=body.note, competitor_name=body.competitor_name)
    _after_change(user.org_id, project_id, res["domain"])
    return res


@router.delete(BASE + "/sources/domains/{domain}/classification")
def clear_classification(project_id: str, domain: str, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    project = _project(user, project_id)
    res = _guard(source_service.remove_correction, user.org_id, project, domain, actor=user.user_id)
    _after_change(user.org_id, project_id, res["domain"])
    return res


@router.post(BASE + "/sources/domains/{domain}/confirm")
def confirm_classification(project_id: str, domain: str, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    project = _project(user, project_id)
    return _guard(source_service.confirm, user.org_id, project, domain, actor=user.user_id)


@router.get(BASE + "/sources/review")
def review(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    project = _project(user, project_id)
    _ensure_backfill(user.org_id, project)
    items = source_service.review_queue(user.org_id, project_id, store.citation_domains(user.org_id, project_id))
    profs = sstore.profiles([i["domain"] for i in items])
    return {"items": [{**i, "profile": profs.get(i["domain"])} for i in items], "categories": list(CATEGORIES),
            "threshold": source_service.classifier.REVIEW_BELOW}


@router.post(BASE + "/sources/classify", status_code=202)
def classify(project_id: str, background: BackgroundTasks, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    """Re-run classification for all source domains; reads undecided sites in the background."""
    project = _project(user, project_id)
    _ensure_backfill(user.org_id, project)
    domains_ = store.all_source_domains(user.org_id, project_id)
    source_service.classify_domains(user.org_id, project, domains_, actor=user.user_id)
    runner.sync_ownership(user.org_id, project_id)
    background.add_task(runner.enrich_sources, user.org_id, project)
    return {"status": "QUEUED", "domains": len(domains_)}


@router.get(BASE + "/sources/events")
def classification_events(project_id: str, domain: Optional[str] = None, limit: int = Query(200, ge=1, le=1000),
                          user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return {"events": sstore.events(user.org_id, project_id, domain, limit)}


# ------------------------------------------------------------------------------ ownership manager
class OwnershipBody(BaseModel):
    domain: str = Field(..., min_length=3, max_length=253)
    category: str = Field(..., pattern="^(OWNED|COMPETITOR)$")
    competitor_name: str = Field("", max_length=120)
    note: str = Field("", max_length=500)


@router.get(BASE + "/sources/ownership")
def ownership(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    project = _project(user, project_id)
    ov = sstore.overrides(user.org_id, project_id)
    return {
        "project_domains": [d["hostname"] for d in project.get("domains") or [] if d.get("hostname")]
        or [project.get("primary_domain")],
        "project_competitors": [{"hostname": c.get("hostname"), "name": c.get("name")}
                                for c in project.get("competitors") or [] if c.get("hostname")],
        "owned": [o for o in ov.values() if o["category"] == "OWNED"],
        "competitors": [o for o in ov.values() if o["category"] == "COMPETITOR"],
        "other_overrides": [o for o in ov.values() if o["category"] not in ("OWNED", "COMPETITOR")],
    }


@router.post(BASE + "/sources/ownership", status_code=201)
def add_ownership(project_id: str, body: OwnershipBody, user: UserIdentity = Depends(_manage)) -> Dict[str, Any]:
    project = _project(user, project_id)
    res = _guard(source_service.correct, user.org_id, project, body.domain, body.category, actor=user.user_id,
                 note=body.note, competitor_name=body.competitor_name)
    # Owned/competitor sets changed: every stored classification and citation may change.
    source_service.reclassify_all(user.org_id, project, actor=user.user_id)
    runner.sync_ownership(user.org_id, project_id)
    return res


@router.delete(BASE + "/sources/ownership/{domain}")
def remove_ownership(project_id: str, domain: str, user: UserIdentity = Depends(_manage)) -> Dict[str, Any]:
    project = _project(user, project_id)
    res = _guard(source_service.remove_correction, user.org_id, project, domain, actor=user.user_id)
    source_service.reclassify_all(user.org_id, project, actor=user.user_id)
    runner.sync_ownership(user.org_id, project_id)
    return res


# ------------------------------------------------------------------------------ competitors & editorial
@router.get(BASE + "/sources/competitors")
def competitor_sources(project_id: str, f: SourceFilters = Depends(), user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    project = _project(user, project_id)
    _ensure_backfill(user.org_id, project)
    ctx = _context(user.org_id, project, f)
    return {"filters": f.echo(),
            **source_metrics.competitor_sources(ctx["rows"], ctx["classes"], ctx["competitors"]),
            "exclusive": source_metrics.competitor_exclusive(ctx["rows"], ctx["classes"], ctx["competitors"])}


@router.get(BASE + "/sources/editorial-opportunities")
def editorial(project_id: str, f: SourceFilters = Depends(), user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    project = _project(user, project_id)
    _ensure_backfill(user.org_id, project)
    ctx = _context(user.org_id, project, f)
    return {"filters": f.echo(), "items": source_metrics.editorial_opportunities(ctx["rows"], ctx["classes"])}


@router.get(BASE + "/sources/flow")
def citation_flow(
    project_id: str,
    f: SourceFilters = Depends(),
    top_domains: int = Query(12, ge=3, le=30),
    user: UserIdentity = Depends(_read),
) -> Dict[str, Any]:
    """Sankey flow graph: AI Engine -> Source Category -> Top Cited Domains -> Brand vs Competitor Outcome."""
    from collections import Counter

    project = _project(user, project_id)
    _ensure_backfill(user.org_id, project)
    ctx = _context(user.org_id, project, f)
    rows = ctx["rows"]
    classes = ctx["classes"]

    dom_counts = Counter(r.get("domain") or "unknown" for r in rows)
    kept_domains = {d for d, _ in dom_counts.most_common(top_domains)}

    node_index: Dict[tuple[str, str], int] = {}
    nodes: List[Dict[str, Any]] = []

    def nid(stage: str, label: str) -> int:
        key = (stage, label)
        if key not in node_index:
            node_index[key] = len(nodes)
            nodes.append({"name": label, "stage": stage})
        return node_index[key]

    edge_counts: Counter = Counter()
    for r in rows:
        eng_label = str(r.get("engine_key") or "unknown")
        dom = str(r.get("domain") or "unknown")
        cat = str((classes.get(dom) or {}).get("category") or r.get("category_at_observation") or "UNKNOWN")
        dom_label = dom if dom in kept_domains else "Other domains"
        brand_m = bool(r.get("brand_mentioned"))
        comp_m = bool(r.get("competitors_mentioned"))
        if brand_m and comp_m:
            outcome = "Brand + Competitor"
        elif brand_m:
            outcome = "Your Brand Mentioned"
        elif comp_m:
            outcome = "Competitor Only"
        else:
            outcome = "Neither Mentioned"

        a = nid("engine", eng_label)
        b = nid("category", cat)
        c = nid("domain", dom_label)
        d = nid("outcome", outcome)
        edge_counts[(a, b)] += 1
        edge_counts[(b, c)] += 1
        edge_counts[(c, d)] += 1

    links = [
        {"source": s, "target": t, "value": v}
        for (s, t), v in sorted(edge_counts.items(), key=lambda kv: -kv[1])
        if v > 0
    ]
    return {
        "filters": f.echo(),
        "total_citations": len(rows),
        "nodes": nodes,
        "links": links,
    }


# ------------------------------------------------------------------------------ citation opportunities
class StatusBody(BaseModel):
    status: str = Field(..., pattern="^(open|dismissed)$", json_schema_extra={"enum": ["open", "dismissed"]})
    reason: str = Field("", max_length=500)


_AI_REF_CACHE: Dict[str, Any] = {}


def _cached_ai_referrals(org_id: str) -> Optional[Dict[str, Any]]:
    """GA4 AI referral summary per organisation, cached for 30 minutes (it weights engines, not a live metric)."""
    import asyncio
    import time

    hit = _AI_REF_CACHE.get(org_id)
    if hit and time.monotonic() < hit[0]:
        return hit[1]
    ttl = 1800
    try:
        from app.connectors.google.ai_referrals import load_ai_referrals_for_org

        value = asyncio.run(load_ai_referrals_for_org(org_id))
    except Exception:
        value, ttl = None, 60  # a passing error must not hide the data for half an hour
    if len(_AI_REF_CACHE) >= 1000:
        _AI_REF_CACHE.clear()
    _AI_REF_CACHE[org_id] = (time.monotonic() + ttl, value)
    return value


@router.get(BASE + "/opportunities")
def list_opportunities(project_id: str, status: Optional[str] = None, engine: Optional[str] = None,
                       competitor: Optional[str] = None, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    items = opps.list_opportunities(user.org_id, project_id, status=status, engine=engine, competitor=competitor)
    ai_refs = _cached_ai_referrals(user.org_id)
    try:
        items = opps.rank(user.org_id, project_id, items, ai_referrals=ai_refs)
        basis = ("Value score: how consistently the competitor wins the prompt, prompt intent and priority, "
                 + ("each engine's share of your measured AI visits (GA4), " if opps.engine_traffic_share(ai_refs) else
                    "engine weight unmeasured (connect GA4 to weight engines by your real AI visits), ")
                 + "citation prominence and whether you have a page to improve.")
    except Exception:
        basis = None
    return {"items": items, "ranking_basis": basis, "by_engine": opps.by_engine_summary(items),
            "counts": {s: sum(1 for i in items if i["status"] == s) for s in ("new", "open", "sent", "dismissed")}}


async def _refresh(org_id: str, project: Dict[str, Any], days: int) -> Dict[str, Any]:
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    pid = project["project_id"]
    rows = store.query_citations(org_id, pid, since=since)
    return await opps.refresh(org_id, project, rows, sstore.classes(org_id, pid), _prompt_text(org_id, pid))


@router.post(BASE + "/opportunities/refresh", status_code=202)
def refresh_opportunities(project_id: str, background: BackgroundTasks, days: int = Query(30, ge=1, le=365),
                                user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    project = _project(user, project_id)
    _ensure_backfill(user.org_id, project)
    rows = store.query_citations(user.org_id, project_id,
                                 since=(datetime.now(timezone.utc) - timedelta(days=days)).isoformat())
    cands = opps.candidates(rows, sstore.classes(user.org_id, project_id), _prompt_text(user.org_id, project_id))
    opps.upsert_candidates(user.org_id, project_id, cands)
    background.add_task(_refresh, user.org_id, project, days)
    return {"status": "QUEUED", "candidates": len(cands)}


@router.get(BASE + "/opportunities/{opportunity_id}")
def opportunity(project_id: str, opportunity_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    o = opps.get(user.org_id, project_id, opportunity_id)
    if o is None:
        raise HTTPException(status_code=404, detail="Opportunity not found.")
    return o


@router.post(BASE + "/opportunities/{opportunity_id}/send-to-studio")
def send_to_studio(project_id: str, opportunity_id: str, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    project = _project(user, project_id)
    return _guard(opps.send_to_studio, user.org_id, project, opportunity_id, actor=user.user_id)


@router.post(BASE + "/opportunities/{opportunity_id}/status")
def opportunity_status(project_id: str, opportunity_id: str, body: StatusBody,
                       user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    project = _project(user, project_id)
    return _guard(opps.set_status, user.org_id, project, opportunity_id, body.status, actor=user.user_id,
                  reason=body.reason)
