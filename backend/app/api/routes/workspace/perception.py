"""Sentiment and attribute perception API.

Mounted under /api/v1/projects/{project_id}/ai-visibility/perception/... Every score in these
responses carries the claim ids of the passages behind it; ``/perception/evidence`` returns those
passages with their surrounding answer text.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.ai_visibility import perception, perception_metrics as pm, perception_store as pstore, runner, store
from app.api.routes.workspace.ai_visibility import BASE, _csv, _guard, _project, _read, _write
from app.api.routes.workspace.geo_intelligence import GeoFilters
from app.identity.authorizer import UserIdentity

router = APIRouter(prefix="/projects", tags=["AI Visibility: Perception"])
P = BASE + "/perception"
CONTEXT_CHARS = 220


def _filter_claims(f: GeoFilters, claims: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    if f.country:
        claims = [c for c in claims if c["location_key"].startswith(f.country + "|")]
    if f.languages:
        claims = [c for c in claims if c["location_key"].rsplit("|", 1)[-1] in f.languages]
    return claims


def _claims(user: UserIdentity, project_id: str, f: GeoFilters, *, previous: bool = False,
            **kw: Any) -> List[Dict[str, Any]]:
    now = datetime.now(timezone.utc)
    since = now - timedelta(days=f.days)
    window = {"since": (since - timedelta(days=f.days)).isoformat(), "until": since.isoformat()} if previous \
        else {"since": since.isoformat()}
    return _filter_claims(f, pstore.query_claims(user.org_id, project_id, engines=f.engines, location_keys=f.locations,
                                                 prompt_ids=f.resolve_prompt_ids(user.org_id, project_id), **window, **kw))


def _ctx(user: UserIdentity, project_id: str) -> Dict[str, Any]:
    project = _project(user, project_id)
    runner.analyze_perception(user.org_id, project)
    inputs = runner.brand_inputs(project)
    return {"project": project, "entities": pm.entities_of(inputs["competitors"], inputs["brand"]["name"])}


def _narratives(user: UserIdentity, project_id: str, f: GeoFilters, project: Dict[str, Any]) -> Dict[str, Any]:
    from app.ai_visibility import opportunities as opps

    pages, analysis_id = opps.customer_pages_for(user.org_id, project)
    return pm.narratives(_claims(user, project_id, f), _claims(user, project_id, f, previous=True),
                         rules=pstore.rules(user.org_id, project_id), customer_pages=pages if analysis_id else None,
                         statuses=pstore.alert_statuses(user.org_id, project_id))


@router.get(P + "/meta")
def meta(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    c = _ctx(user, project_id)
    return {"method": perception.METHOD, "labels": list(perception.LABELS), "attributes": pm.attributes(),
            "entities": c["entities"],
            "bands": [{"min": lo, "key": k, "label": label} for lo, k, label in perception.BANDS],
            "bands_note": "Dristik's scoring bands, not a universal sentiment standard.",
            "uncertain_note": "Hedged, sarcastic, conditional, interrogative and brand-versus-brand comparative "
                              "passages stay uncertain and carry no score.",
            "method_note": "Passages are cut from the stored answers and judged with word lists that handle negation "
                           "(\"not expensive\"). Confidence reflects how directly the passage names the brand."}


@router.get(P + "/dashboard")
def dashboard(project_id: str, f: GeoFilters = Depends(), user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    c = _ctx(user, project_id)
    nar = _narratives(user, project_id, f, c["project"])
    return {"filters": f.echo(), **pm.dashboard(_claims(user, project_id, f), _claims(user, project_id, f, previous=True),
                                               f.all_obs(user.org_id, project_id), nar["open"])}


@router.get(P + "/trends")
def trends(project_id: str, f: GeoFilters = Depends(), granularity: str = Query("day"), by: str = Query(""),
           entity: str = Query("brand", max_length=200), attribute: str = Query(perception.OVERALL),
           user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _ctx(user, project_id)
    if attribute not in perception.ATTRIBUTE_LABELS:
        raise HTTPException(status_code=400, detail="Unknown attribute.")
    return {"filters": f.echo(), **_guard(pm.trends, _claims(user, project_id, f), granularity=granularity, by=by,
                                         entity=entity, attribute=attribute)}


@router.get(P + "/heatmap")
def heatmap(project_id: str, f: GeoFilters = Depends(), rows: str = Query("entity"),
            entity: str = Query("brand", max_length=200), user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    c = _ctx(user, project_id)
    return {"filters": f.echo(), **_guard(pm.heatmap, _claims(user, project_id, f), rows=rows, entity=entity,
                                         entities=c["entities"])}


@router.get(P + "/competitors")
def competitors(project_id: str, f: GeoFilters = Depends(), user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    c = _ctx(user, project_id)
    return {"filters": f.echo(), **pm.competitor_perception(_claims(user, project_id, f), c["entities"])}


@router.get(P + "/engines")
def engines(project_id: str, f: GeoFilters = Depends(), entity: str = Query("brand", max_length=200),
            user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _ctx(user, project_id)
    return {"filters": f.echo(), **pm.engine_comparison(_claims(user, project_id, f), f.all_obs(user.org_id, project_id),
                                                       entity)}


@router.get(P + "/narratives")
def narratives(project_id: str, f: GeoFilters = Depends(), user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    c = _ctx(user, project_id)
    return {"filters": f.echo(), "rules": pstore.rules(user.org_id, project_id),
            **_narratives(user, project_id, f, c["project"])}


@router.get(P + "/evidence")
def evidence(project_id: str, f: GeoFilters = Depends(), entity: Optional[str] = None, attribute: Optional[str] = None,
             sentiment: Optional[str] = None, claim_ids: Optional[str] = None, observation_id: Optional[str] = None,
             limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
             user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _ctx(user, project_id)
    ids = _csv(claim_ids)
    if ids and len(ids) > 500:
        raise HTTPException(status_code=400, detail="At most 500 claim ids.")
    if ids or observation_id:  # explicit passages: not limited by the period
        claims = pstore.query_claims(user.org_id, project_id, claim_ids=ids or None,
                                     observation_ids=[observation_id] if observation_id else None)
    else:
        claims = _claims(user, project_id, f, entities=_csv(entity), attributes=_csv(attribute))
    if sentiment:
        claims = [c for c in claims if c["sentiment"] in (_csv(sentiment) or [])]
    claims.sort(key=lambda c: c["observed_at"], reverse=True)
    page = claims[offset:offset + limit]
    answers: Dict[str, Optional[Dict[str, Any]]] = {}
    out = []
    for c in page:
        if c["observation_id"] not in answers:
            answers[c["observation_id"]] = store.get_observation(user.org_id, project_id, c["observation_id"])
        o = answers[c["observation_id"]]
        raw = (o or {}).get("raw_content") or ""
        s, e = c["span"]
        verified = raw[s:e] == c["passage"]
        out.append({**c, "attribute_label": perception.ATTRIBUTE_LABELS.get(c["attribute"], c["attribute"]),
                    "band": perception.band(c["score"]),
                    "context": {"before": raw[max(0, s - CONTEXT_CHARS):s], "passage": raw[s:e],
                                "after": raw[e:e + CONTEXT_CHARS]} if verified else None,
                    "passage_verified": verified,
                    "prompt_text": (o or {}).get("prompt_text"), "model_version": (o or {}).get("model_version")})
    return {"total": len(claims), "offset": offset, "limit": limit, "claims": out}


class ReviewBody(BaseModel):
    sentiment: str = Field(..., max_length=20)
    score: Optional[float] = None
    note: str = Field("", max_length=500)


@router.put(P + "/claims/{claim_id}/review")
def review_claim(project_id: str, claim_id: str, body: ReviewBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    _project(user, project_id)
    try:
        return pstore.review(user.org_id, project_id, claim_id, body.sentiment, body.score, body.note, user.user_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="Claim not found.")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.delete(P + "/claims/{claim_id}/review")
def clear_review(project_id: str, claim_id: str, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    _project(user, project_id)
    try:
        return pstore.clear_review(user.org_id, project_id, claim_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="Claim not found.")


class RuleBody(BaseModel):
    kind: str = Field(..., max_length=20)
    phrase: str = Field(..., max_length=200)
    correct_fact: str = Field("", max_length=500)


@router.post(P + "/rules", status_code=201)
def add_rule(project_id: str, body: RuleBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    _project(user, project_id)
    try:
        return pstore.add_rule(user.org_id, project_id, body.kind, body.phrase, body.correct_fact, user.user_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.delete(P + "/rules/{rule_id}")
def delete_rule(project_id: str, rule_id: str, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    _project(user, project_id)
    if not pstore.delete_rule(user.org_id, project_id, rule_id):
        raise HTTPException(status_code=404, detail="Rule not found.")
    return {"deleted": rule_id}


class AlertStatusBody(BaseModel):
    key: str = Field(..., max_length=300)
    status: str = Field(..., max_length=20)
    note: str = Field("", max_length=500)


@router.put(P + "/narratives/status")
def alert_status(project_id: str, body: AlertStatusBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    _project(user, project_id)
    try:
        return pstore.set_alert_status(user.org_id, project_id, body.key, body.status, body.note, user.user_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
