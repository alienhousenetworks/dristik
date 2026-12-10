"""Brand-safe GEO Content Studio (``/projects/{id}/studio``) and Citation Outreach (``/projects/{id}/outreach``).

Reading needs audit:read. Researching, generating, editing, running gates, submitting, discovering, drafting
and logging responses need audit:create. Approving content, publishing, rolling back, approving or sending
outreach, and recording the customer's outreach authorisation need patches:approve.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.geo_studio import content, formats, outreach, store
from app.identity.authorizer import UserIdentity
from app.identity.deps import require_permission

router = APIRouter(prefix="/projects", tags=["GEO Content Studio"])
C = "/{project_id}/studio"
O = "/{project_id}/outreach"
_read = require_permission("audit:read")
_write = require_permission("audit:create")
_approve = require_permission("patches:approve")


def _project(user: UserIdentity, project_id: str) -> Dict[str, Any]:
    from app.workspace.store import ProjectNotFound, get_registry

    try:
        return get_registry().get_project(user.org_id, project_id)
    except ProjectNotFound:
        raise HTTPException(status_code=404, detail="Project not found.")


def _actor(user: UserIdentity) -> str:
    return user.email or user.user_id


def _err(exc: Exception) -> HTTPException:
    if isinstance(exc, content.Invalid):
        return HTTPException(status_code=422, detail={"message": str(exc), **exc.detail})
    if isinstance(exc, outreach.Invalid):
        return HTTPException(status_code=422, detail={"message": str(exc)})
    if isinstance(exc, KeyError):
        return HTTPException(status_code=404, detail="Not found.")
    raise exc


def _call(fn, *a: Any, **kw: Any) -> Any:
    try:
        return fn(*a, **kw)
    except (content.Invalid, outreach.Invalid, KeyError) as exc:
        raise _err(exc)


async def _acall(fn, *a: Any, **kw: Any) -> Any:
    try:
        return await fn(*a, **kw)
    except (content.Invalid, outreach.Invalid, KeyError) as exc:
        raise _err(exc)


# ------------------------------------------------------------------------------ content studio
class CreateBody(BaseModel):
    title: str = Field(..., max_length=200)
    format: str
    target_prompt: str = Field("", max_length=500)
    target_keyword: str = Field("", max_length=200)
    market: str = Field("", max_length=2)
    target_url: Optional[str] = Field(None, max_length=2000)


class ResearchBody(BaseModel):
    use_paid_data: bool = False


class GenerateBody(BaseModel):
    model: str = Field("platform", max_length=200)
    instructions: str = Field("", max_length=2000)
    max_cost_usd: float = Field(1.0, ge=0.01, le=20)


class EditBody(BaseModel):
    markdown: str = Field(..., max_length=400_000)
    schema_jsonld: str = Field("", max_length=100_000)
    note: str = Field("", max_length=500)


class TransitionBody(BaseModel):
    action: str
    note: str = Field("", max_length=2000)
    acknowledge_advisory: bool = False


class PublishBody(BaseModel):
    integration_id: str
    scheduled_for: Optional[str] = None


@router.get(C + "/meta")
def studio_meta(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    from app.workflows import llm

    return {"formats": formats.public(), "statuses": content.STATUSES, "gates": [{"key": k, "label": lbl, "hard": hard} for k, lbl, hard in content.GATES],
            "integrations": content.integrations(user.org_id), "models": llm.models(user.org_id), "publish_credits": content.PUBLISH_CREDITS}


@router.get(C + "/content")
def list_content(project_id: str, status: Optional[str] = None, user: UserIdentity = Depends(_read)) -> List[Dict[str, Any]]:
    _project(user, project_id)
    return content.list_content(user.org_id, project_id, status)


@router.post(C + "/content")
def create_content(project_id: str, body: CreateBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    p = _project(user, project_id)
    return _call(content.create, user.org_id, p, _actor(user), title=body.title, fmt=body.format, prompt=body.target_prompt,
                 keyword=body.target_keyword, market=body.market, target_url=body.target_url)


@router.get(C + "/content/{content_id}")
def get_content(project_id: str, content_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return _call(content.get, user.org_id, project_id, content_id)


@router.post(C + "/content/{content_id}/research")
async def research_content(project_id: str, content_id: str, body: ResearchBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    p = _project(user, project_id)
    return await _acall(content.run_research, user.org_id, p, content_id, _actor(user), use_paid_data=body.use_paid_data)


@router.post(C + "/content/{content_id}/generate")
async def generate_content(project_id: str, content_id: str, body: GenerateBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    p = _project(user, project_id)
    return await _acall(content.generate, user.org_id, p, content_id, _actor(user), model=body.model, instructions=body.instructions,
                        max_cost_usd=body.max_cost_usd)


@router.put(C + "/content/{content_id}")
def edit_content(project_id: str, content_id: str, body: EditBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    _project(user, project_id)
    return _call(content.save_edit, user.org_id, project_id, content_id, _actor(user), body.markdown, body.schema_jsonld, body.note)


@router.post(C + "/content/{content_id}/gates")
async def run_gates(project_id: str, content_id: str, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    p = _project(user, project_id)
    return await _acall(content.run_gates, user.org_id, p, content_id, _actor(user))


@router.post(C + "/content/{content_id}/transition")
def transition(project_id: str, content_id: str, body: TransitionBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    from app.identity.authorization import Authorizer

    _project(user, project_id)
    if body.action in ("approve", "reject", "request_changes") and not Authorizer.can_perform(user, "patches:approve"):
        raise HTTPException(status_code=403, detail="Reviewing content needs the patches:approve permission.")
    return _call(content.transition, user.org_id, project_id, content_id, _actor(user), body.action, body.note,
                 acknowledge_advisory=body.acknowledge_advisory)


@router.get(C + "/content/{content_id}/diff")
def diff(project_id: str, content_id: str, a: int = Query(..., ge=1), b: int = Query(..., ge=1), user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return _call(content.diff, user.org_id, project_id, content_id, a, b)


@router.get(C + "/content/{content_id}/preview")
def preview(project_id: str, content_id: str, integration_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return _call(content.preview, user.org_id, project_id, content_id, integration_id)


@router.post(C + "/content/{content_id}/publish")
async def publish(project_id: str, content_id: str, body: PublishBody, user: UserIdentity = Depends(_approve)) -> Dict[str, Any]:
    p = _project(user, project_id)
    return await _acall(content.publish, user.org_id, p, content_id, _actor(user), body.integration_id, when=body.scheduled_for)


@router.get(C + "/content/{content_id}/performance")
def content_performance(project_id: str, content_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    p = _project(user, project_id)
    return _call(content.performance, user.org_id, p, content_id)


@router.get(C + "/review-queue")
def review_queue(project_id: str, user: UserIdentity = Depends(_read)) -> List[Dict[str, Any]]:
    _project(user, project_id)
    return content.review_queue(user.org_id, project_id)


@router.get(C + "/publishes")
def list_publishes(project_id: str, user: UserIdentity = Depends(_read)) -> List[Dict[str, Any]]:
    _project(user, project_id)
    return content.publishes(user.org_id, project_id)


@router.post(C + "/publishes/{publish_id}/verify")
async def verify_publish(project_id: str, publish_id: str, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    p = _project(user, project_id)
    return await _acall(content.reverify, user.org_id, p, publish_id, _actor(user))


@router.post(C + "/publishes/{publish_id}/rollback")
async def rollback_publish(project_id: str, publish_id: str, user: UserIdentity = Depends(_approve)) -> Dict[str, Any]:
    p = _project(user, project_id)
    return await _acall(content.rollback, user.org_id, p, publish_id, _actor(user))


@router.post(C + "/publishes/{publish_id}/cancel")
def cancel_publish(project_id: str, publish_id: str, user: UserIdentity = Depends(_approve)) -> Dict[str, Any]:
    _project(user, project_id)
    _call(content.cancel_scheduled, user.org_id, project_id, publish_id, _actor(user))
    return {"cancelled": True}


@router.get(C + "/dashboard")
def studio_dashboard(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return content.dashboard(user.org_id, project_id)


@router.get(C + "/audit")
def studio_audit(project_id: str, subject_id: Optional[str] = None, user: UserIdentity = Depends(_read)) -> List[Dict[str, Any]]:
    _project(user, project_id)
    return store.audit_log(user.org_id, project_id, subject_id)


# ------------------------------------------------------------------------------ outreach
class DiscoverBody(BaseModel):
    include_backlink_gap: bool = False


class DecideBody(BaseModel):
    action: str
    note: str = Field("", max_length=1000)
    campaign_id: Optional[str] = None


class ContactBody(BaseModel):
    email: str = Field(..., max_length=254)
    name: str = Field("", max_length=120)
    source: str = Field(..., max_length=300)


class CampaignBody(BaseModel):
    name: str = Field(..., max_length=120)
    outreach_type: str
    goal: str = Field("", max_length=1000)
    our_url: str = Field("", max_length=2000)
    follow_up_days: int = 7
    max_follow_ups: int = 1


class CloseBody(BaseModel):
    reason: str = Field("", max_length=300)


class DraftBody(BaseModel):
    outreach_type: str
    our_url: str = Field("", max_length=2000)
    model: str = Field("platform", max_length=200)
    instructions: str = Field("", max_length=1000)


class MessageEditBody(BaseModel):
    subject: str = Field(..., max_length=200)
    body: str = Field(..., max_length=6000)
    to_email: Optional[str] = Field(None, max_length=254)


class MessageDecideBody(BaseModel):
    action: str
    note: str = Field("", max_length=1000)


class AuthoriseBody(BaseModel):
    sender_name: str = Field(..., max_length=120)
    reply_to: str = Field(..., max_length=254)
    postal_address: str = Field("", max_length=300)
    outreach_types: List[str]
    daily_limit: int = 20
    statement: str = Field(..., max_length=2000)


class ResponseBody(BaseModel):
    outcome: str
    summary: str = Field(..., max_length=2000)


class VerifyBody(BaseModel):
    url: Optional[str] = Field(None, max_length=2000)


@router.get(O + "/meta")
def outreach_meta(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    from app.workflows import llm

    return {"types": outreach.TYPES, "statuses": outreach.PROSPECT_STATUSES, "score_method": outreach.method(),
            "authorisation": outreach.authorisation(user.org_id, project_id), "models": llm.models(user.org_id)}


@router.post(O + "/discover")
def discover(project_id: str, body: DiscoverBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    p = _project(user, project_id)
    return _call(outreach.discover, user.org_id, p, _actor(user), include_backlink_gap=body.include_backlink_gap)


@router.get(O + "/prospects")
def prospects(project_id: str, status: Optional[str] = None, campaign_id: Optional[str] = None, kind: Optional[str] = None,
              user: UserIdentity = Depends(_read)) -> List[Dict[str, Any]]:
    _project(user, project_id)
    return outreach.list_prospects(user.org_id, project_id, status=status, campaign_id=campaign_id, kind=kind)


@router.get(O + "/prospects/{prospect_id}")
def prospect(project_id: str, prospect_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return _call(outreach.get_prospect, user.org_id, project_id, prospect_id)


@router.post(O + "/prospects/{prospect_id}/inspect")
async def inspect(project_id: str, prospect_id: str, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    p = _project(user, project_id)
    return await _acall(outreach.inspect, user.org_id, p, prospect_id, _actor(user))


@router.post(O + "/prospects/{prospect_id}/decide")
def decide(project_id: str, prospect_id: str, body: DecideBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    p = _project(user, project_id)
    return _call(outreach.decide, user.org_id, p, prospect_id, _actor(user), body.action, body.note, body.campaign_id)


@router.post(O + "/prospects/{prospect_id}/contacts")
def add_contact(project_id: str, prospect_id: str, body: ContactBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    _project(user, project_id)
    return _call(outreach.add_contact, user.org_id, project_id, prospect_id, _actor(user), body.email, body.name, body.source)


@router.post(O + "/prospects/{prospect_id}/draft")
async def draft(project_id: str, prospect_id: str, body: DraftBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    p = _project(user, project_id)
    return await _acall(outreach.draft, user.org_id, p, prospect_id, _actor(user), outreach_type=body.outreach_type, our_url=body.our_url,
                        model=body.model, instructions=body.instructions)


@router.post(O + "/prospects/{prospect_id}/response")
def response(project_id: str, prospect_id: str, body: ResponseBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    p = _project(user, project_id)
    return _call(outreach.record_response, user.org_id, p, prospect_id, _actor(user), outcome=body.outcome, summary=body.summary)


@router.post(O + "/prospects/{prospect_id}/verify")
async def verify(project_id: str, prospect_id: str, body: VerifyBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    p = _project(user, project_id)
    return await _acall(outreach.verify_publication, user.org_id, p, prospect_id, _actor(user), body.url)


@router.get(O + "/prospects/{prospect_id}/history")
def prospect_history(project_id: str, prospect_id: str, user: UserIdentity = Depends(_read)) -> List[Dict[str, Any]]:
    _project(user, project_id)
    return outreach.history(user.org_id, project_id, prospect_id)


@router.put(O + "/messages/{message_id}")
def edit_message(project_id: str, message_id: str, body: MessageEditBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    p = _project(user, project_id)
    return _call(outreach.edit_message, user.org_id, p, message_id, _actor(user), subject=body.subject, body=body.body, to_email=body.to_email)


@router.post(O + "/messages/{message_id}/decide")
def decide_message(project_id: str, message_id: str, body: MessageDecideBody, user: UserIdentity = Depends(_approve)) -> Dict[str, Any]:
    p = _project(user, project_id)
    return _call(outreach.decide_message, user.org_id, p, message_id, _actor(user), body.action, body.note)


@router.post(O + "/messages/{message_id}/send")
def send(project_id: str, message_id: str, user: UserIdentity = Depends(_approve)) -> Dict[str, Any]:
    p = _project(user, project_id)
    return _call(outreach.send, user.org_id, p, message_id, _actor(user))


@router.get(O + "/approvals")
def approvals(project_id: str, user: UserIdentity = Depends(_read)) -> List[Dict[str, Any]]:
    _project(user, project_id)
    return outreach.approval_queue(user.org_id, project_id)


@router.get(O + "/campaigns")
def campaigns(project_id: str, user: UserIdentity = Depends(_read)) -> List[Dict[str, Any]]:
    _project(user, project_id)
    return outreach.campaigns(user.org_id, project_id)


@router.post(O + "/campaigns")
def create_campaign(project_id: str, body: CampaignBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    p = _project(user, project_id)
    return _call(outreach.create_campaign, user.org_id, p, _actor(user), name=body.name, outreach_type=body.outreach_type, goal=body.goal,
                 our_url=body.our_url, follow_up_days=body.follow_up_days, max_follow_ups=body.max_follow_ups)


@router.post(O + "/campaigns/{campaign_id}/close")
def close_campaign(project_id: str, campaign_id: str, body: CloseBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    _project(user, project_id)
    return _call(outreach.close_campaign, user.org_id, project_id, campaign_id, _actor(user), body.reason)


@router.get(O + "/authorisation")
def get_authorisation(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return {"authorisation": outreach.authorisation(user.org_id, project_id)}


@router.post(O + "/authorisation")
def authorise(project_id: str, body: AuthoriseBody, user: UserIdentity = Depends(_approve)) -> Dict[str, Any]:
    _project(user, project_id)
    return _call(outreach.authorise, user.org_id, project_id, _actor(user), sender_name=body.sender_name, reply_to=body.reply_to,
                 postal_address=body.postal_address, outreach_types=body.outreach_types, daily_limit=body.daily_limit, statement=body.statement)


@router.delete(O + "/authorisation")
def revoke(project_id: str, user: UserIdentity = Depends(_approve)) -> Dict[str, Any]:
    _project(user, project_id)
    _call(outreach.revoke, user.org_id, project_id, _actor(user))
    return {"revoked": True}


@router.get(O + "/results")
def results(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return outreach.results(user.org_id, project_id)
