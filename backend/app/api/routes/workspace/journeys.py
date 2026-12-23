"""Conversation Explorer and Query Fanout API: /api/v1/projects/{project_id}/journeys/...

Reading needs audit:read; defining conversations, running them and collecting search data (paid
provider calls, charged through the credit gateway) needs audit:create.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.identity.authorizer import UserIdentity
from app.identity.deps import require_permission
from app.journeys import conversations as conv
from app.journeys import demand as demand_mod
from app.journeys import fanout, insights, store
from app.journeys import intent as intent_mod

router = APIRouter(prefix="/projects", tags=["Conversation Explorer & Query Fanout"])
J = "/{project_id}/journeys"
_read = require_permission("audit:read")
_write = require_permission("audit:create")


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


def _market(project: Dict[str, Any], country: Optional[str]) -> Dict[str, Any]:
    return _err(demand_mod.market_for, project, country)


@router.get(J + "/meta")
def meta(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return {"source_classes": fanout.CLASSES, "source_types": {k: {"class": c, "label": label} for k, (c, label) in fanout.SOURCE_TYPES.items()},
            "demand_classes": demand_mod.CLASSES, "intents": intent_mod.INTENTS, "opportunity_types": insights.OPP_TYPES,
            "limits": {"turns": conv.MAX_TURNS, "engines": conv.MAX_ENGINES, "locations": conv.MAX_LOCATIONS}}


# ------------------------------------------------------------------------------ conversations
class Turn(BaseModel):
    prompt_text: str = Field(..., max_length=400)
    parent_index: Optional[int] = None
    intent: Optional[str] = Field(None, max_length=40)
    turn_id: Optional[str] = Field(None, max_length=40)


class Location(BaseModel):
    country: str = Field(..., max_length=2)
    city: Optional[str] = Field(None, max_length=80)
    region: Optional[str] = Field(None, max_length=80)
    language: Optional[str] = Field(None, max_length=5)


class ConversationBody(BaseModel):
    name: str = Field(..., max_length=120)
    description: str = Field("", max_length=500)
    turns: List[Turn] = Field(..., max_length=conv.MAX_TURNS)
    engines: List[str] = Field(..., max_length=conv.MAX_ENGINES)
    locations: List[Location] = Field(default_factory=list, max_length=conv.MAX_LOCATIONS)
    source: str = Field("manual", max_length=20)


class ConversationPatch(BaseModel):
    name: Optional[str] = Field(None, max_length=120)
    description: Optional[str] = Field(None, max_length=500)
    turns: Optional[List[Turn]] = Field(None, max_length=conv.MAX_TURNS)
    engines: Optional[List[str]] = Field(None, max_length=conv.MAX_ENGINES)
    locations: Optional[List[Location]] = Field(None, max_length=conv.MAX_LOCATIONS)
    status: Optional[str] = Field(None, max_length=10)


def _turn_dicts(turns: List[Turn]) -> List[Dict[str, Any]]:
    out = []
    for i, t in enumerate(turns):
        d = t.model_dump(exclude_none=True)
        if i and "parent_index" not in d:
            d["parent_index"] = i - 1
        out.append(d)
    return out


@router.get(J + "/conversations")
def list_conversations(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    project = _project(user, project_id)
    out = []
    for c in store.list_conversations(user.org_id, project_id):
        a = conv.analysis(user.org_id, project, c["conversation_id"])
        rates = [j["brand"]["mention_rate"] for j in a["journeys"] if j["brand"]["mention_rate"] is not None]
        out.append({**{k: a[k] for k in ("conversation_id", "name", "description", "engines", "locations", "status",
                                         "source", "topic", "created_at")},
                    "turns": len(a["turns"]), "last_run": a["runs"][0] if a["runs"] else None,
                    "brand_mention_rate": round(sum(rates) / len(rates), 1) if rates else None,
                    "journeys": len(a["journeys"])})
    return {"conversations": out}


@router.post(J + "/conversations", status_code=201)
def create_conversation(project_id: str, body: ConversationBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    project = _project(user, project_id)
    data = body.model_dump()
    data["turns"] = _turn_dicts(body.turns)
    data["locations"] = [loc.model_dump(exclude_none=True) for loc in body.locations]
    return _err(conv.create, user.org_id, project, data, user.user_id)


@router.get(J + "/conversations/suggestions")
def conversation_suggestions(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    return {"suggestions": conv.suggestions(user.org_id, _project(user, project_id))}


@router.get(J + "/conversations/{cid}")
def get_conversation(project_id: str, cid: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    return _err(conv.analysis, user.org_id, _project(user, project_id), cid)


@router.patch(J + "/conversations/{cid}")
def edit_conversation(project_id: str, cid: str, body: ConversationPatch, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    project = _project(user, project_id)
    data = body.model_dump(exclude_none=True)
    if body.turns is not None:
        data["turns"] = _turn_dicts(body.turns)
    if body.locations is not None:
        data["locations"] = [loc.model_dump(exclude_none=True) for loc in body.locations]
    return _err(conv.update, user.org_id, project, cid, data)


@router.delete(J + "/conversations/{cid}")
def delete_conversation(project_id: str, cid: str, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    _project(user, project_id)
    if not store.delete_conversation(user.org_id, project_id, cid):
        raise HTTPException(status_code=404, detail="Conversation not found.")
    return {"deleted": cid}


class RunBody(BaseModel):
    engines: Optional[List[str]] = Field(None, max_length=conv.MAX_ENGINES)


@router.post(J + "/conversations/{cid}/run", status_code=202)
def run_conversation(project_id: str, cid: str, body: RunBody, background: BackgroundTasks,
                     user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    project = _project(user, project_id)
    slots = _err(conv.planned, user.org_id, project, cid, body.engines)
    if not slots:
        return {"status": "NOTHING_TO_RUN", "planned": 0}
    turns = len(store.turns(user.org_id, project_id, cid))
    from app.domain.commercial import plan_limits

    gate = plan_limits.citation_allowance(user.org_id, turns)
    if gate["allowed"] < turns:
        raise HTTPException(status_code=402, detail=gate["reason"])
    background.add_task(conv.run, user.org_id, project_id, cid, user.user_id, body.engines)
    return {"status": "QUEUED", "planned": len(slots), "engine_calls": len(slots) * turns}


# ------------------------------------------------------------------------------ fanout
@router.get(J + "/fanout/parents")
def fanout_parents(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    project = _project(user, project_id)
    harvested = fanout.harvest(user.org_id, project_id)
    return {"parents": fanout.parents(user.org_id, project), "harvested": harvested}


@router.get(J + "/fanout/graph")
def fanout_graph(project_id: str, parent: str = Query(..., max_length=300), days: int = Query(90, ge=7, le=365),
                 country: Optional[str] = Query(None, max_length=2), user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    project = _project(user, project_id)
    pk = intent_mod.key(parent)
    index = _err(insights.question_index, user.org_id, project, days=days, country=country, parent_key=pk)
    by_key = {q["query_key"]: q for q in index["questions"]}
    root = by_key.get(pk)
    if root is None:
        raise HTTPException(status_code=404, detail="No such parent question.")
    kids = fanout.children(user.org_id, project, pk)
    return {"parent": root, "children": [{**c, **{k: by_key[c["query_key"]][k] for k in ("demand", "visibility", "owned_page")}}
                                         for c in kids if c["query_key"] in by_key],
            "collections": store.collections(user.org_id, project_id).get(pk, {}), "market": index["market"]}


class CollectBody(BaseModel):
    parent_text: str = Field(..., min_length=3, max_length=400)
    sources: List[str] = Field(default_factory=lambda: ["search", "search_console", "expansion"], max_length=3)
    country: Optional[str] = Field(None, max_length=2)
    refresh: bool = False


@router.post(J + "/fanout/collect")
async def fanout_collect(project_id: str, body: CollectBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    project = _project(user, project_id)
    bad = set(body.sources) - {"search", "search_console", "expansion"}
    if bad:
        raise HTTPException(status_code=400, detail=f"Unknown sources: {', '.join(sorted(bad))}.")
    from app.ai_visibility import store as aiv

    prompt = next((p for p in aiv.list_prompts(user.org_id, project_id) if intent_mod.key(p["prompt_text"]) == intent_mod.key(body.parent_text)), None)
    pid = prompt["prompt_id"] if prompt else None
    out: Dict[str, Any] = {}
    if "search" in body.sources:
        out.update(fanout.collect_search(user.org_id, project, body.parent_text, market=_market(project, body.country),
                                         prompt_id=pid, refresh=body.refresh))
    if "search_console" in body.sources:
        out["search_console"] = fanout.collect_search_console(user.org_id, project, body.parent_text, prompt_id=pid)
    if "expansion" in body.sources:
        out["expansion"] = await fanout.expand(user.org_id, project, body.parent_text, prompt_id=pid)
    return {"parent_key": intent_mod.key(body.parent_text), "results": out}


class TrackBody(BaseModel):
    query_text: str = Field(..., min_length=4, max_length=400)
    engines: List[str] = Field(default_factory=list, max_length=20)


@router.post(J + "/fanout/track", status_code=201)
def track_query(project_id: str, body: TrackBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    """Track a fanout question as an AI visibility prompt, so its visibility gets measured."""
    from app.ai_visibility import prompts

    project = _project(user, project_id)
    try:
        return prompts.create_prompt(user.org_id, project, {"prompt_text": body.query_text, "engines": body.engines,
                                                            "tags": ["query-fanout"]}, actor=user.user_id, source="query_fanout")
    except prompts.PromptConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get(J + "/fanout/competitors")
def fanout_competitors(project_id: str, parent: str = Query(..., max_length=300), days: int = Query(90, ge=7, le=365),
                       user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    project = _project(user, project_id)
    pk = intent_mod.key(parent)
    index = _err(insights.question_index, user.org_id, project, days=days, parent_key=pk)
    return insights.competitor_comparison(index, pk, project.get("competitors") or [])


# ------------------------------------------------------------------------------ demand, opportunities, topics
@router.get(J + "/demand")
def demand(project_id: str, days: int = Query(90, ge=7, le=365), country: Optional[str] = Query(None, max_length=2),
           user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    project = _project(user, project_id)
    index = _err(insights.question_index, user.org_id, project, days=days, country=country)
    qs = index["questions"]
    return {"questions": qs, "market": index["market"],
            "by_class": {c: sum(1 for q in qs if q["demand"]["demand_class"] == c) for c in demand_mod.ORDER},
            "classes": demand_mod.CLASSES}


class DemandRefreshBody(BaseModel):
    country: Optional[str] = Field(None, max_length=2)
    queries: Optional[List[str]] = Field(None, max_length=700)
    refresh: bool = False


@router.post(J + "/demand/refresh")
def demand_refresh(project_id: str, body: DemandRefreshBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    """Fetch DataForSEO volumes for questions without a stored estimate (paid)."""
    project = _project(user, project_id)
    market = _market(project, body.country)
    queries = body.queries or [q["query_text"] for q in insights.question_index(user.org_id, project, country=body.country)["questions"]]
    return demand_mod.fetch_volumes(user.org_id, project, queries, market, refresh=body.refresh)


@router.get(J + "/opportunities")
def opportunities(project_id: str, days: int = Query(90, ge=7, le=365), country: Optional[str] = Query(None, max_length=2),
                  user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    project = _project(user, project_id)
    index = _err(insights.question_index, user.org_id, project, days=days, country=country)
    return insights.opportunities(user.org_id, project, index)


@router.get(J + "/topics")
def topics(project_id: str, days: int = Query(90, ge=7, le=365), country: Optional[str] = Query(None, max_length=2),
           user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    project = _project(user, project_id)
    index = _err(insights.question_index, user.org_id, project, days=days, country=country)
    tm = insights.topic_map(index)
    opps = insights.opportunities(user.org_id, project, index)["opportunities"]
    for t in tm["topics"]:
        examples = {intent_mod.key(e) for e in t["examples"]}
        t["open_opportunities"] = sum(1 for o in opps if o["status"] == "open" and (o.get("topic") == t["topic"] or o["query_key"] in examples))
    return tm


class OppStatusBody(BaseModel):
    key: str = Field(..., max_length=300)
    status: str = Field(..., max_length=20, json_schema_extra={"enum": ["open", "planned", "done", "dismissed"]})
    note: str = Field("", max_length=500)


@router.put(J + "/opportunities/status")
def opportunity_status(project_id: str, body: OppStatusBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    _project(user, project_id)
    return _err(store.set_opp_status, user.org_id, project_id, body.key, body.status, user.user_id, body.note)


class StudioBody(BaseModel):
    key: str = Field(..., max_length=300)
    days: int = Field(90, ge=7, le=365)


@router.post(J + "/opportunities/send-to-studio", status_code=201)
def send_to_studio(project_id: str, body: StudioBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    from app.ai_visibility.opportunities import latest_analysis_id
    from app.brand_vault import knowledge as brand_knowledge
    from app.content_studio.pipeline import content_studio

    project = _project(user, project_id)
    opp = next((o for o in insights.opportunities(user.org_id, project, insights.question_index(user.org_id, project, days=body.days))["opportunities"]
                if o["key"] == body.key), None)
    if opp is None:
        raise HTTPException(status_code=404, detail="Opportunity not found (it may no longer apply).")
    if opp.get("content_item_id"):
        raise HTTPException(status_code=409, detail="Already sent to the Content Studio.")
    aid = latest_analysis_id(user.org_id, project)
    if not aid:
        raise HTTPException(status_code=400, detail="The Content Studio works from an audit: run an audit of this project's site first.")
    topic = opp["question"] or opp.get("topic") or ""
    brief = {"source": "query_fanout_opportunity", "opportunity": {k: opp.get(k) for k in ("key", "type", "label", "detail", "action",
                                                                                          "question", "topic", "uncovered", "examples")},
             "demand": opp.get("demand"), "visibility": opp.get("visibility"), "owned_page": opp.get("owned_page"),
             **brand_knowledge.studio_snapshot(user.org_id, project_id, topic, user.user_id),
             "rules": "Answer the question directly with the customer's own verifiable facts. Inferred sub-questions are "
                      "ideas to cover, not evidence of demand."}
    item = content_studio.create_item(analysis_id=aid, org_id=user.org_id, title=f"{opp['label']}: {topic}"[:200],
                                      target_query=topic[:200], target_url=(opp.get("owned_page") or {}).get("url"),
                                      content_type="page_refresh" if opp["type"] == "content_refresh" else "article",
                                      pillar="GEO", brief=brief, created_by=user.user_id)
    store.set_opp_status(user.org_id, project_id, opp["key"], "planned", user.user_id, "Sent to Content Studio", item["item_id"])
    return {"content_item": item}
