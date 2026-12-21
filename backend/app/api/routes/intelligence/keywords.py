"""
Keyword intelligence: competitor keyword gap.

Rank tracking moved. Dristik used to run two trackers; the organisation-level one that lived here
(``/intelligence/keywords`` list/add/delete/history/competitors/sync/movement-summary) checked the same
keywords as Position Tracking and paid for them twice. Its keywords and history were moved into Position
Tracking (``app.research.rank_merge``), and those routes now answer 410 Gone with the replacement path
and any legacy keyword that could not be matched to a project.
"""
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from app.identity.authorizer import UserIdentity
from app.identity.deps import get_current_user, require_permission

from app.domain.models import KeywordGapReport

router = APIRouter(prefix="/intelligence/keywords", tags=["Keyword Intelligence & SERP Tracking"])
REPLACEMENT = "/api/v1/projects/{project_id}/rankings"


def _project(user: UserIdentity) -> str:
    return user.org_id


def _gone(user: UserIdentity) -> None:
    from app.research.rank_merge import merge_org

    try:
        result = merge_org(user.org_id)  # moves anything still waiting, so the answer is current
    except Exception:
        result = {"unmapped": []}
    raise HTTPException(status_code=status.HTTP_410_GONE, detail={
        "code": "RANK_TRACKER_MERGED",
        "message": "Rank tracking moved to Position Tracking. Use the project rankings endpoints instead.",
        "replacement": REPLACEMENT,
        "unmapped_legacy_keywords": result.get("unmapped", []),
    })


_RETIRED = "Retired: rank tracking lives in Position Tracking (``/projects/{project_id}/rankings``)."
_write = require_permission("audit:create")


@router.get("", deprecated=True, description=_RETIRED)
@router.get("/movement-summary", deprecated=True, description=_RETIRED)
def legacy_tracker(user: UserIdentity = Depends(get_current_user)) -> Dict[str, Any]:
    _gone(user)


@router.post("", deprecated=True, description=_RETIRED)
def add_tracked_keyword(user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    _gone(user)


@router.post("/sync", deprecated=True, description=_RETIRED)
def sync_project_keywords(user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    _gone(user)


@router.delete("/{keyword_id}", deprecated=True, description=_RETIRED)
def remove_tracked_keyword(keyword_id: str, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    del keyword_id
    _gone(user)


@router.get("/{keyword_id}/history", deprecated=True, description=_RETIRED)
@router.get("/{keyword_id}/competitors", deprecated=True, description=_RETIRED)
def legacy_tracker_keyword(keyword_id: str, user: UserIdentity = Depends(get_current_user)) -> Dict[str, Any]:
    del keyword_id
    _gone(user)


class KeywordGapRequest(BaseModel):
    target_domain: str
    competitor_domains: List[str] = []
    project_id: Optional[str] = None


@router.post("/gap", response_model=KeywordGapReport)
def evaluate_keyword_gap(
    payload: KeywordGapRequest,
    user: UserIdentity = Depends(require_permission("audit:create")),
) -> KeywordGapReport:
    """
    Evaluates competitor keyword gaps and computes traffic opportunity.
    Identifies missing top-10 keywords and weak page-2 keywords with recommended page creations.
    """
    from app.intelligence.competitive.keyword_gap import keyword_gap_engine
    return keyword_gap_engine.evaluate_gap(
        target_domain=payload.target_domain,
        competitor_domains=payload.competitor_domains,
        project_id=_project(user),
    )

