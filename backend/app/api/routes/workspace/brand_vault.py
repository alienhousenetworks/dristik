"""Brand Knowledge Vault, FactCheck and impersonation API: /api/v1/projects/{project_id}/brand-vault/...

Permissions: reading needs audit:read; proposing and uploading needs audit:create; approving a profile
version or a claim, retiring a claim and confirming an impersonation finding need findings:approve.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.brand_vault import claims as claims_mod, facts, factcheck, impersonation, ingest, insights, knowledge, profile, store
from app.identity.authorizer import UserIdentity
from app.identity.deps import require_permission

router = APIRouter(prefix="/projects", tags=["Brand Knowledge Vault"])
V = "/{project_id}/brand-vault"
_read = require_permission("audit:read")
_write = require_permission("audit:create")
_approve = require_permission("findings:approve")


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
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


def _claims_by_id(org_id: str, project_id: str) -> Dict[str, Dict[str, Any]]:
    return {c["claim_id"]: c for c in store.query_claims(org_id, project_id)}


def _fc_results(user: UserIdentity, project: Dict[str, Any], days: int, **kw: Any) -> List[Dict[str, Any]]:
    factcheck.run(user.org_id, project)  # new answers, or all answers after approved knowledge changed
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    return store.query_factchecks(user.org_id, project["project_id"], since=since, **kw)


# ------------------------------------------------------------------------------ overview & profile
@router.get(V + "/overview")
def overview(project_id: str, days: int = Query(30, ge=1, le=730), user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    project = _project(user, project_id)
    res = _fc_results(user, project, days)
    return insights.overview(profile.view(user.org_id, project), store.query_claims(user.org_id, project_id),
                             store.list_documents(user.org_id, project_id),
                             insights.dashboard(res, _claims_by_id(user.org_id, project_id)),
                             store.candidates(user.org_id, project_id), store.access_log(user.org_id, project_id, 500))


@router.get(V + "/profile")
def get_profile(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    return profile.view(user.org_id, _project(user, project_id))


class ProfileBody(BaseModel):
    data: Dict[str, Any]
    note: str = Field("", max_length=500)


@router.put(V + "/profile")
def save_profile(project_id: str, body: ProfileBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    return _err(profile.save_draft, user.org_id, _project(user, project_id), body.data, user.user_id, body.note)


class VersionBody(BaseModel):
    version: int = Field(..., ge=1)


@router.post(V + "/profile/approve")
def approve_profile(project_id: str, body: VersionBody, user: UserIdentity = Depends(_approve)) -> Dict[str, Any]:
    return _err(profile.approve, user.org_id, _project(user, project_id), body.version, user.user_id)


# ------------------------------------------------------------------------------ documents
class DocumentBody(BaseModel):
    kind: str = Field(..., max_length=20, json_schema_extra={"enum": ["url", "document_chunk", "note"]})
    filename: str = Field(..., min_length=1, max_length=300)
    content_base64: str = Field(..., min_length=1, max_length=21_000_000)
    title: str = Field("", max_length=300)


@router.get(V + "/documents")
def documents(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return {"documents": store.list_documents(user.org_id, project_id), "kinds": list(ingest.KINDS),
            "max_bytes": ingest.MAX_BYTES, "notion": {"configured": False,
                                                      "detail": "No Notion integration is configured for this workspace."}}


@router.post(V + "/documents", status_code=201)
def upload_document(project_id: str, body: DocumentBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    _project(user, project_id)
    if body.kind == "notion":
        raise HTTPException(status_code=400, detail="Notion is not connected to this workspace; export the pages as "
                                                    "Markdown or PDF and upload them instead.")
    if body.kind in ("url", "sitemap"):
        raise HTTPException(status_code=400, detail="Use /documents/url for web pages and sitemaps.")
    try:
        return ingest.ingest_bytes(user.org_id, project_id, kind=body.kind, filename=body.filename,
                                   data=ingest.decode_b64(body.content_base64), actor=user.user_id, title=body.title)
    except ingest.IngestError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


class UrlBody(BaseModel):
    url: str = Field(..., max_length=2000)
    kind: str = Field("url", pattern="^(url|sitemap|api_docs)$")


@router.post(V + "/documents/url", status_code=201)
async def ingest_url(project_id: str, body: UrlBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    _project(user, project_id)
    try:
        return await ingest.ingest_url(user.org_id, project_id, body.url, kind=body.kind, actor=user.user_id)
    except ingest.IngestError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get(V + "/documents/{doc_id}")
def document(project_id: str, doc_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    doc = store.get_document(user.org_id, project_id, doc_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found.")
    claims = [c for c in store.query_claims(user.org_id, project_id) if any(e.get("doc_id") == doc_id for e in c["evidence"])]
    return {"document": doc, "chunks": store.chunks(user.org_id, project_id, doc_id), "claims": claims}


@router.delete(V + "/documents/{doc_id}")
def delete_document(project_id: str, doc_id: str, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    _project(user, project_id)
    if not store.delete_document(user.org_id, project_id, doc_id):
        raise HTTPException(status_code=404, detail="Document not found.")
    return {"deleted": doc_id}


# ------------------------------------------------------------------------------ product knowledge
@router.get(V + "/products")
def products(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    project = _project(user, project_id)
    prof = profile.approved_data(user.org_id, project_id)
    draft = (profile.view(user.org_id, project).get("draft") or {}).get("data") or {}
    names = (prof or draft or {}).get("products") or []
    services = (prof or draft or {}).get("services") or []
    allc = store.query_claims(user.org_id, project_id, statuses=["approved", "proposed"])
    out = []
    for n in names + services:
        low = n.lower()
        related = [c for c in allc if low in f"{c['subject']} {c['statement']} {c['entity']}".lower()]
        out.append({"name": n, "type": "product" if n in names else "service",
                    "approved_claims": [c for c in related if c["status"] == "approved"],
                    "proposed_claims": [c for c in related if c["status"] == "proposed"],
                    "reference": knowledge._rank_chunks(user.org_id, project_id, n, 4)})
    unlinked = [c for c in allc if c["category"] in ("product_specification", "pricing")
                and not any(n.lower() in f"{c['subject']} {c['statement']} {c['entity']}".lower() for n in names + services)]
    return {"profile_status": "APPROVED" if prof else "NOT_APPROVED", "items": out, "unlinked_claims": unlinked}


# ------------------------------------------------------------------------------ claims
class ClaimBody(BaseModel):
    category: str = Field(..., max_length=40)
    subject: str = Field(..., max_length=200)
    statement: str = Field(..., max_length=1000)
    value: str = Field("", max_length=500)
    disallowed_values: List[str] = Field(default_factory=list, max_length=30)
    entity: str = Field("", max_length=200)
    is_exhaustive: bool = False
    key_fact: bool = False
    valid_from: Optional[str] = None
    valid_until: Optional[str] = None
    review_interval_days: int = 180
    evidence: List[Dict[str, Any]] = Field(default_factory=list, max_length=20)


class ClaimPatch(BaseModel):
    category: Optional[str] = None
    subject: Optional[str] = None
    statement: Optional[str] = None
    value: Optional[str] = None
    disallowed_values: Optional[List[str]] = None
    entity: Optional[str] = None
    is_exhaustive: Optional[bool] = None
    key_fact: Optional[bool] = None
    valid_from: Optional[str] = None
    valid_until: Optional[str] = None
    review_interval_days: Optional[int] = None


class EvidenceBody(BaseModel):
    kind: str = Field(..., max_length=20)
    url: Optional[str] = Field(None, max_length=1000)
    doc_id: Optional[str] = Field(None, max_length=60)
    chunk_id: Optional[str] = Field(None, max_length=80)
    quote: str = Field("", max_length=2000)


class NoteBody(BaseModel):
    note: str = Field("", max_length=500)


@router.get(V + "/claims")
def list_claims(project_id: str, status: Optional[str] = None, category: Optional[str] = None,
                user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    claims_mod.import_legacy_facts(user.org_id, project_id)
    return {"claims": store.query_claims(user.org_id, project_id, statuses=[status] if status else None,
                                         categories=[category] if category else None),
            "categories": [{"key": k, "label": v} for k, v in facts.CATEGORIES.items()]}


@router.post(V + "/claims", status_code=201)
def create_claim(project_id: str, body: ClaimBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    _project(user, project_id)
    data = body.model_dump()
    ev = data.pop("evidence")
    return _err(claims_mod.create, user.org_id, project_id, data, user.user_id, evidence=ev)


@router.patch(V + "/claims/{claim_id}")
def edit_claim(project_id: str, claim_id: str, body: ClaimPatch, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    _project(user, project_id)
    return _err(claims_mod.edit, user.org_id, project_id, claim_id, body.model_dump(exclude_unset=True), user.user_id)


@router.post(V + "/claims/{claim_id}/evidence")
def add_evidence(project_id: str, claim_id: str, body: EvidenceBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    _project(user, project_id)
    return _err(claims_mod.add_evidence, user.org_id, project_id, claim_id, body.model_dump(), user.user_id)


@router.post(V + "/claims/{claim_id}/approve")
def approve_claim(project_id: str, claim_id: str, body: NoteBody, user: UserIdentity = Depends(_approve)) -> Dict[str, Any]:
    _project(user, project_id)
    return _err(claims_mod.approve, user.org_id, project_id, claim_id, user.user_id, body.note)


@router.post(V + "/claims/{claim_id}/reject")
def reject_claim(project_id: str, claim_id: str, body: NoteBody, user: UserIdentity = Depends(_approve)) -> Dict[str, Any]:
    _project(user, project_id)
    return _err(claims_mod.reject, user.org_id, project_id, claim_id, user.user_id, body.note)


@router.post(V + "/claims/{claim_id}/retire")
def retire_claim(project_id: str, claim_id: str, body: NoteBody, user: UserIdentity = Depends(_approve)) -> Dict[str, Any]:
    _project(user, project_id)
    return _err(claims_mod.retire, user.org_id, project_id, claim_id, user.user_id, body.note)


@router.post(V + "/claims/{claim_id}/verify")
def verify_claim(project_id: str, claim_id: str, body: NoteBody, user: UserIdentity = Depends(_approve)) -> Dict[str, Any]:
    _project(user, project_id)
    return _err(store.mark_verified, user.org_id, project_id, claim_id, user.user_id, body.note)


@router.get(V + "/claims/{claim_id}/history")
def claim_history(project_id: str, claim_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    claim = store.get_claim(user.org_id, project_id, claim_id)
    if claim is None:
        raise HTTPException(status_code=404, detail="Claim not found.")
    return {"versions": store.query_claims(user.org_id, project_id, lineage_id=claim["lineage_id"]),
            "events": store.claim_history(user.org_id, project_id, claim["lineage_id"])}


@router.get(V + "/review")
def review_queue(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    project = _project(user, project_id)
    claims_mod.import_legacy_facts(user.org_id, project_id)
    proposed = store.query_claims(user.org_id, project_id, statuses=["proposed"])
    approved = store.query_claims(user.org_id, project_id, statuses=["approved"])
    current_by_lineage = {c["lineage_id"]: c for c in approved}
    docs = {d["doc_id"]: d["title"] for d in store.list_documents(user.org_id, project_id)}
    for c in proposed:
        c["replaces"] = current_by_lineage.get(c["lineage_id"])
        for e in c["evidence"]:
            e["document"] = docs.get(e.get("doc_id") or "")
    return {"proposed_claims": proposed, "profile_draft": profile.view(user.org_id, project)["draft"],
            "due_for_reverification": [c for c in approved if c["validity"] in ("review_overdue", "expired")]}


# ------------------------------------------------------------------------------ factcheck
@router.post(V + "/factcheck/run")
def run_factcheck(project_id: str, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    return {"checked": factcheck.run(user.org_id, _project(user, project_id))}


@router.get(V + "/factcheck")
def factcheck_dashboard(project_id: str, days: int = Query(30, ge=1, le=730), user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    project = _project(user, project_id)
    return {"days": days, **insights.dashboard(_fc_results(user, project, days), _claims_by_id(user.org_id, project_id))}


@router.get(V + "/factcheck/results")
def factcheck_results(project_id: str, days: int = Query(30, ge=1, le=730), status: Optional[str] = None,
                      observation_id: Optional[str] = None, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    project = _project(user, project_id)
    if status and status not in factcheck.STATUSES:
        raise HTTPException(status_code=400, detail=f"status must be one of {', '.join(factcheck.STATUSES)}.")
    if observation_id:
        factcheck.run(user.org_id, project)
        res = store.query_factchecks(user.org_id, project_id, observation_id=observation_id)
    else:
        res = _fc_results(user, project, days, statuses=[status] if status else None)
    return {"results": res[:500], "total": len(res)}


@router.get(V + "/alerts/{kind}")
def fc_alerts(project_id: str, kind: str, days: int = Query(30, ge=1, le=730), user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    project = _project(user, project_id)
    status = {"contradictions": "CONTRADICTED", "outdated": "OUTDATED"}.get(kind)
    if not status:
        raise HTTPException(status_code=404, detail="Unknown alert type.")
    return insights.alerts(_fc_results(user, project, days, statuses=[status]), status,
                           store.alert_statuses(user.org_id, project_id), _claims_by_id(user.org_id, project_id))


class AlertStatusBody(BaseModel):
    key: str = Field(..., max_length=300)
    status: str = Field(..., max_length=20, json_schema_extra={"enum": ["open", "acknowledged", "resolved", "dismissed"]})
    note: str = Field("", max_length=500)


@router.put(V + "/alerts/status")
def alert_status(project_id: str, body: AlertStatusBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    _project(user, project_id)
    return _err(store.set_alert_status, user.org_id, project_id, body.key, body.status, body.note, user.user_id)


class CheckTextBody(BaseModel):
    text: str = Field(..., min_length=1, max_length=200_000)


@router.post(V + "/check-text")
def check_text(project_id: str, body: CheckTextBody, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    res = factcheck.check_text(user.org_id, _project(user, project_id), body.text)
    return {"results": res, "blocking": [r for r in res if r["status"] in ("CONTRADICTED", "OUTDATED")]}


# ------------------------------------------------------------------------------ impersonation
@router.get(V + "/impersonation")
def impersonation_list(project_id: str, days: int = Query(30, ge=1, le=730), user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    project = _project(user, project_id)
    cands = store.candidates(user.org_id, project_id)
    order = {"high": 0, "medium": 1, "low": 2, "unknown": 3, "none": 4}
    cands.sort(key=lambda c: (c["review_status"] in ("dismissed", "official", "competitor"), order.get(c["risk"], 5),
                              -c["similarity"].get("score", 0)))
    answers = _fc_results(user, project, days, statuses=["IMPERSONATION_RISK"])
    return {"candidates": cands, "ai_answer_findings": answers,
            "method": "Name similarity (edit distance, look-alike characters, brand+keyword, other TLDs), the live page "
                      "(does it present itself as the brand, claim affiliation, copy official text, ask for credentials "
                      "or payment, or name its own organisation) and the approved profile's official domains and "
                      "social profiles. A similar name alone never yields a high risk; competitors are excluded."}


class DiscoverBody(BaseModel):
    check_variants: bool = True


@router.post(V + "/impersonation/discover")
async def impersonation_discover(project_id: str, body: DiscoverBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    project = _project(user, project_id)
    found = await impersonation.discover(user.org_id, project, check_variants=body.check_variants)
    checked = await impersonation.check(user.org_id, project)
    return {"discovered": found, "checked": len(checked)}


class CandidateBody(BaseModel):
    target: str = Field(..., min_length=3, max_length=500)


@router.post(V + "/impersonation/candidates", status_code=201)
async def impersonation_add(project_id: str, body: CandidateBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    project = _project(user, project_id)
    cand = _err(impersonation.add_manual, user.org_id, project, body.target, user.user_id)
    checked = await impersonation.check(user.org_id, project, [cand["candidate_id"]])
    return checked[0] if checked else cand


class RecheckBody(BaseModel):
    candidate_ids: List[str] = Field(..., min_length=1, max_length=30)


@router.post(V + "/impersonation/check")
async def impersonation_recheck(project_id: str, body: RecheckBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    return {"checked": await impersonation.check(user.org_id, _project(user, project_id), body.candidate_ids)}


class ReviewBody(BaseModel):
    status: str = Field(..., max_length=20, json_schema_extra={"enum": ["open", "confirmed", "dismissed", "official", "competitor"]})
    note: str = Field("", max_length=500)


@router.put(V + "/impersonation/{candidate_id}/review")
def impersonation_review(project_id: str, candidate_id: str, body: ReviewBody,
                         user: UserIdentity = Depends(_approve)) -> Dict[str, Any]:
    _project(user, project_id)
    return _err(store.review_candidate, user.org_id, project_id, candidate_id, body.status, body.note, user.user_id)


# ------------------------------------------------------------------------------ shared knowledge
@router.get(V + "/knowledge")
def get_knowledge(project_id: str, consumer: str = Query("analyst"), query: str = Query("", max_length=500),
                  user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return _err(knowledge.knowledge, user.org_id, project_id, consumer=consumer, actor=user.user_id, query=query)


@router.get(V + "/access-log")
def access_log(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return {"access": store.access_log(user.org_id, project_id), "consumers": list(knowledge.CONSUMERS)}
