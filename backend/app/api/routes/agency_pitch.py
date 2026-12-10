"""Agency pitch workspaces (``/agency/*``) and public, read-only pitch reports (``/public/pitch-reports/{token}``).

Reading needs audit:read. Creating pitches, running analyses, generating and sharing reports, ending and converting
pitches need audit:create. Agency mode, agency limits and white-label settings need org:manage.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field

from app.agency_pitch import policy, report, service
from app.agency_pitch.engines import known_engines
from app.identity.authorizer import UserIdentity
from app.identity.deps import require_permission

router = APIRouter(tags=["Agency Pitch Workspaces"])
_read = require_permission("audit:read")
_write = require_permission("audit:create")
_admin = require_permission("org:manage")


def _actor(u: UserIdentity) -> str:
    return u.email or u.user_id


def _call(fn, *a: Any, **kw: Any) -> Any:
    try:
        return fn(*a, **kw)
    except (service.Invalid, report.Invalid) as exc:
        raise HTTPException(status_code=422, detail={"message": str(exc)})
    except KeyError:
        raise HTTPException(status_code=404, detail="Not found.")


class ModeBody(BaseModel):
    mode: str


class CapsBody(BaseModel):
    caps: Dict[str, float]


class BrandingBody(BaseModel):
    branding: Dict[str, Any]


class PitchBody(BaseModel):
    prospect_name: str = Field(..., max_length=120)
    website: str = Field(..., max_length=300)
    contact_name: str = Field("", max_length=120)
    contact_email: str = Field("", max_length=254)
    notes: str = Field("", max_length=2000)
    country: str = Field("US", max_length=2)
    capabilities: List[str]
    engines: List[str] = []
    prompts: List[str] = []
    competitors: List[str] = []
    quotas: Dict[str, float] = {}


class PromptsBody(BaseModel):
    prompts: List[str]
    competitors: Optional[List[str]] = None


class JobBody(BaseModel):
    kind: str
    pages: Optional[int] = None


class ReportBody(BaseModel):
    title: str = Field(..., max_length=200)
    prospect_name: str = Field("", max_length=120)
    expires_days: int = 7
    branding: Dict[str, Any] = {}


class ConvertBody(BaseModel):
    plan: str = Field("", max_length=120)
    deal_value: Optional[float] = None
    currency: str = Field("USD", max_length=3)
    notes: str = Field("", max_length=2000)
    project_name: Optional[str] = Field(None, max_length=120)


@router.get("/agency/overview")
def overview(user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    return {**service.dashboard(user.org_id), "catalog": policy.public_catalog(), "engines": known_engines(user.org_id)}


@router.put("/agency/mode")
def set_mode(body: ModeBody, user: UserIdentity = Depends(_admin)) -> Dict[str, Any]:
    return _call(service.set_mode, user.org_id, _actor(user), body.mode)


@router.put("/agency/caps")
def set_caps(body: CapsBody, user: UserIdentity = Depends(_admin)) -> Dict[str, Any]:
    return _call(service.set_caps, user.org_id, _actor(user), body.caps)


@router.get("/agency/branding")
def get_branding(user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    return {"branding": service.effective_branding(user.org_id), "saved": policy.agency(user.org_id)["branding"]}


@router.put("/agency/branding")
def set_branding(body: BrandingBody, user: UserIdentity = Depends(_admin)) -> Dict[str, Any]:
    return {"branding": _call(service.set_branding, user.org_id, _actor(user), body.branding)}


@router.get("/agency/pitches")
def pitches(status: Optional[str] = None, user: UserIdentity = Depends(_read)) -> List[Dict[str, Any]]:
    return service.list_pitches(user.org_id, status)


@router.post("/agency/pitches")
def create_pitch(body: PitchBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    return _call(service.create, user.org_id, _actor(user), body.model_dump())


@router.get("/agency/pitches/{pitch_id}")
def get_pitch(pitch_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    return _call(service.get, user.org_id, pitch_id)


@router.put("/agency/pitches/{pitch_id}/prompts")
def update_prompts(pitch_id: str, body: PromptsBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    return _call(service.update_prompts, user.org_id, pitch_id, _actor(user), body.prompts, body.competitors)


@router.post("/agency/pitches/{pitch_id}/jobs")
async def start_job(pitch_id: str, body: JobBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    return _call(service.start_job, user.org_id, pitch_id, user, body.kind, pages=body.pages)


@router.post("/agency/pitches/{pitch_id}/jobs/{job_id}/cancel")
def cancel_job(pitch_id: str, job_id: str, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    _call(service.cancel_job, user.org_id, pitch_id, job_id, _actor(user))
    return {"cancelled": True}


@router.post("/agency/pitches/{pitch_id}/expire")
def expire(pitch_id: str, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    return _call(service.expire_now, user.org_id, pitch_id, _actor(user))


@router.post("/agency/pitches/{pitch_id}/convert")
def convert(pitch_id: str, body: ConvertBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    return _call(service.convert, user.org_id, pitch_id, _actor(user), plan=body.plan, deal_value=body.deal_value, currency=body.currency,
                 notes=body.notes, project_name=body.project_name)


@router.get("/agency/pitches/{pitch_id}/report-preview")
def report_preview(pitch_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    return _call(report.preview, user.org_id, pitch_id)


@router.post("/agency/pitches/{pitch_id}/reports")
def create_report(pitch_id: str, body: ReportBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    return _call(report.create, user.org_id, pitch_id, _actor(user), title=body.title, prospect_name=body.prospect_name,
                 expires_days=body.expires_days, branding=body.branding)


@router.get("/agency/pitches/{pitch_id}/reports/{report_id}")
def get_report(pitch_id: str, report_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    return _call(report.get, user.org_id, pitch_id, report_id)


@router.post("/agency/pitches/{pitch_id}/reports/{report_id}/revoke")
def revoke_report(pitch_id: str, report_id: str, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    return _call(report.revoke, user.org_id, pitch_id, report_id, _actor(user))


@router.post("/agency/pitches/{pitch_id}/reports/{report_id}/rotate")
def rotate_report(pitch_id: str, report_id: str, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    return _call(report.rotate, user.org_id, pitch_id, report_id, _actor(user))


@router.get("/agency/pitches/{pitch_id}/reports/{report_id}/pdf")
async def report_pdf(pitch_id: str, report_id: str, user: UserIdentity = Depends(_read)) -> Response:
    r = _call(report.get, user.org_id, pitch_id, report_id)
    rep = {"title": r["title"], "prospect_name": r["prospect_name"], "branding": r["branding"], "sections": r["sections"], "legend": report.CLASSES,
           "generated_at": r["created_at"], "expires_at": r["expires_at"]}
    return await _pdf_response(rep)


@router.get("/agency/conversions")
def conversions(user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    return service.conversions(user.org_id)


# ------------------------------------------------------------------------------ public, read-only
def _public(token: str, count_view: bool = True) -> Dict[str, Any]:
    try:
        return report.public(token, count_view=count_view)
    except KeyError:
        raise HTTPException(status_code=404, detail="Report not found.")
    except PermissionError as exc:
        raise HTTPException(status_code=410, detail=str(exc))


async def _pdf_response(rep: Dict[str, Any]) -> Response:
    try:
        data = await report.pdf(rep)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    name = "".join(ch for ch in rep["title"] if ch.isalnum() or ch in " -_")[:60].strip() or "report"
    return Response(content=data, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{name}.pdf"',
                                                                         "Cache-Control": "no-store", "X-Robots-Tag": "noindex"})


@router.get("/public/pitch-reports/{token}")
def public_report(token: str, response: Response) -> Dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    return _public(token)


@router.get("/public/pitch-reports/{token}/html", response_class=HTMLResponse)
def public_report_html(token: str) -> HTMLResponse:
    return HTMLResponse(report.render_html(_public(token)), headers={"Cache-Control": "no-store", "X-Robots-Tag": "noindex, nofollow",
                                                                      "Content-Security-Policy": "default-src 'none'; img-src https:; style-src 'unsafe-inline'"})


@router.get("/public/pitch-reports/{token}/pdf")
async def public_report_pdf(token: str) -> Response:
    return await _pdf_response(_public(token, count_view=False))
