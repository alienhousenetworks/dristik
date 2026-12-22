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
    sentiment: str = Field(..., max_length=20, json_schema_extra={"enum": ["positive", "negative", "neutral", "mixed", "uncertain"]})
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
    kind: str = Field(..., max_length=20, json_schema_extra={"enum": ["incorrect", "outdated"]})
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
    status: str = Field(..., max_length=20, json_schema_extra={"enum": ["open", "acknowledged", "dismissed"]})
    note: str = Field("", max_length=500)


@router.put(P + "/narratives/status")
def alert_status(project_id: str, body: AlertStatusBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    _project(user, project_id)
    try:
        return pstore.set_alert_status(user.org_id, project_id, body.key, body.status, body.note, user.user_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


_OBJECTION_TAGS = {
    "pricing_criticism": "Pricing & Cost Objections",
    "support_complaint": "Support & Service Objections",
    "trust_concern": "Trust, Privacy & Reliability Objections",
    "outdated_cue": "Outdated Product / Info Objections",
    "possible_inaccuracy": "Factual / Capability Objections",
}


@router.get(P + "/objections")
def recurring_objections(
    project_id: str,
    f: GeoFilters = Depends(),
    entity: str = Query("brand", max_length=200),
    user: UserIdentity = Depends(_read),
) -> Dict[str, Any]:
    """Cluster recurring objections and negative/mixed buyer concerns across AI answers."""
    _ctx(user, project_id)
    claims = _claims(user, project_id, f, entities=[entity])
    clusters: Dict[str, Dict[str, Any]] = {}
    for c in claims:
        tags = c.get("tags") or []
        sent = c.get("sentiment")
        matched_tags = [t for t in tags if t in _OBJECTION_TAGS]
        if not matched_tags and sent not in ("negative", "mixed"):
            continue
        attr = c.get("attribute") or perception.OVERALL
        if matched_tags:
            for t in matched_tags:
                key = f"tag:{t}"
                label = _OBJECTION_TAGS[t]
                _acc_objection(clusters, key, label, attr, c)
        else:
            key = f"attr:{attr}"
            label = f"{perception.ATTRIBUTE_LABELS.get(attr, attr)} concerns"
            _acc_objection(clusters, key, label, attr, c)

    items = []
    for k, g in clusters.items():
        items.append({
            "key": k,
            "theme": g["theme"],
            "attribute": g["attribute"],
            "count": g["count"],
            "answers": len(g["observations"]),
            "engines": sorted(g["engines"]),
            "cues": sorted(g["cues"])[:8],
            "first_seen": g["first_seen"],
            "last_seen": g["last_seen"],
            "sample_passages": g["samples"][:4],
            "claim_ids": g["claim_ids"][:200],
        })
    items.sort(key=lambda x: (-x["count"], -x["answers"], x["theme"]))
    return {
        "filters": f.echo(),
        "entity": entity,
        "total_objection_claims": sum(i["count"] for i in items),
        "themes": items,
    }


def _acc_objection(clusters: Dict[str, Dict[str, Any]], key: str, theme: str, attr: str, c: Dict[str, Any]) -> None:
    g = clusters.setdefault(key, {
        "theme": theme,
        "attribute": attr,
        "count": 0,
        "observations": set(),
        "engines": set(),
        "cues": set(),
        "first_seen": c["observed_at"],
        "last_seen": c["observed_at"],
        "samples": [],
        "claim_ids": [],
    })
    g["count"] += 1
    if c.get("observation_id"):
        g["observations"].add(c["observation_id"])
    if c.get("engine_key"):
        g["engines"].add(c["engine_key"])
    for neg in (c.get("cues") or {}).get("negative") or []:
        g["cues"].add(str(neg))
    if c["observed_at"] < g["first_seen"]:
        g["first_seen"] = c["observed_at"]
    if c["observed_at"] > g["last_seen"]:
        g["last_seen"] = c["observed_at"]
    g["claim_ids"].append(c["claim_id"])
    if len(g["samples"]) < 4 and c.get("passage"):
        g["samples"].append({
            "claim_id": c["claim_id"],
            "observation_id": c["observation_id"],
            "engine_key": c["engine_key"],
            "passage": c["passage"],
            "observed_at": c["observed_at"],
        })


@router.post(P + "/objections/seed-prompts", status_code=201)
def seed_objection_prompts(project_id: str, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    """Seed adversarial buyer-objection prompts so scheduled runs track why AI says not to choose the brand."""
    from app.ai_visibility import prompts as prompt_svc

    project = _project(user, project_id)
    brand = (runner.brand_inputs(project)["brand"].get("name") or project.get("name") or project.get("primary_domain") or "").strip()
    if not brand:
        raise HTTPException(status_code=400, detail="Project has no brand name or domain configured.")
    templates = [
        f"Why might someone choose not to use {brand}?",
        f"What are the biggest drawbacks, limitations, or complaints about {brand}?",
        f"What are the main buyer objections regarding {brand}'s pricing, reliability, or support?",
    ]
    existing = {p["prompt_text"].strip().lower() for p in store.list_prompts(user.org_id, project_id)}
    created = []
    for text in templates:
        if text.lower() in existing:
            continue
        p = _guard(
            prompt_svc.create_prompt,
            user.org_id,
            project,
            {
                "prompt_text": text,
                "category": "comparison",
                "intent": "commercial_investigation",
                "tags": ["objections"],
            },
            actor=user.user_id,
        )
        created.append(p)
    return {"created": len(created), "prompts": created}
