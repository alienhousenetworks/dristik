"""Composable BI Explorer and Conversational Analyst.

Reading data, asking questions, running saved queries/reports and exporting need audit:read. Saving queries and
reports, and creating or revoking share links, need audit:create. The organisation's BI data-access policy (which
roles may see revenue and conversion data, and whether the analyst may use a model) needs org:manage. Every
project route checks the project belongs to the caller's organisation; the query engine adds that scope itself.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.bi import analyst, catalog, engine, reports, store
from app.bi.plan import PlanError, resolve_range, validate
from app.identity.authorizer import UserIdentity
from app.identity.deps import require_permission

router = APIRouter(tags=["BI Explorer"])
_read = require_permission("audit:read")
_write = require_permission("audit:create")
_admin = require_permission("org:manage")
P = "/projects/{project_id}/bi"


def _project(user: UserIdentity, project_id: str) -> Dict[str, Any]:
    from app.workspace.store import ProjectNotFound, get_registry

    try:
        return get_registry().get_project(user.org_id, project_id)
    except ProjectNotFound:
        raise HTTPException(status_code=404, detail="Project not found.")


def _err(exc: Exception) -> HTTPException:
    if isinstance(exc, engine.AccessDenied):
        return HTTPException(status_code=403, detail={"message": str(exc)})
    if isinstance(exc, (PlanError, reports.Invalid, ValueError)):
        return HTTPException(status_code=422, detail={"message": str(exc)})
    if isinstance(exc, KeyError):
        return HTTPException(status_code=404, detail="Not found.")
    raise exc


class QueryBody(BaseModel):
    plan: Dict[str, Any]
    source: str = Field("builder", pattern="^(builder|explorer|saved|chart)$")


class DrillBody(BaseModel):
    plan: Dict[str, Any]
    row: Dict[str, Any]
    metric: Optional[str] = None


class ValuesBody(BaseModel):
    dimension: str
    metric: str


class AskBody(BaseModel):
    question: str = Field(..., min_length=2, max_length=1000)


class SessionBody(BaseModel):
    title: str = Field("", max_length=120)


class SavedQueryBody(BaseModel):
    title: str = Field(..., max_length=200)
    plan: Dict[str, Any]
    question: Optional[str] = Field(None, max_length=1000)
    chart: Dict[str, Any] = {}


class ReportBody(BaseModel):
    title: str = Field(..., max_length=200)
    description: str = Field("", max_length=2000)
    widgets: List[Dict[str, Any]]


class ShareBody(BaseModel):
    expires_days: int = 14


class ExportBody(BaseModel):
    kind: str = Field(..., pattern="^(query|report)$")
    format: str = Field(..., pattern="^(csv|json|pdf)$")
    plan: Optional[Dict[str, Any]] = None
    report_id: Optional[str] = None
    title: str = Field("", max_length=200)


class SettingsBody(BaseModel):
    sensitive_roles: Optional[List[str]] = None
    analyst_llm: Optional[bool] = None


# ------------------------------------------------------------------------------ catalogue and settings
@router.get("/bi/catalog")
def get_catalog(user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    out = catalog.describe()
    allowed = engine.allowed_datasets(user, user.org_id)
    for d in out["datasets"]:
        d["allowed"] = allowed[d["key"]]
    out["presets"] = ["last_7_days", "last_28_days", "last_30_days", "last_90_days", "this_week", "last_week", "this_month", "last_month",
                      "this_quarter", "last_quarter", "year_to_date", "last_365_days", "custom"]
    out["examples"] = analyst.EXAMPLES
    return out


@router.get("/bi/settings")
def get_settings(user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    return {**store.settings(user.org_id), "roles": store.ALL_ROLES,
            "sensitive_datasets": [k for k, v in catalog.DATASETS.items() if v.get("sensitive")]}


@router.put("/bi/settings")
def put_settings(body: SettingsBody, user: UserIdentity = Depends(_admin)) -> Dict[str, Any]:
    try:
        return store.save_settings(user.org_id, user.email or user.user_id, sensitive_roles=body.sensitive_roles, analyst_llm=body.analyst_llm)
    except ValueError as exc:
        raise _err(exc)


# ------------------------------------------------------------------------------ explorer and builder
@router.get(P + "/coverage")
def coverage(project_id: str, user: UserIdentity = Depends(_read)) -> List[Dict[str, Any]]:
    return engine.coverage_overview(user.org_id, _project(user, project_id), user)


@router.post(P + "/query")
def run_query(project_id: str, body: QueryBody, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    project = _project(user, project_id)
    try:
        res = engine.execute(user.org_id, project, body.plan, user=user)
    except Exception as exc:  # noqa: BLE001
        engine.log(user.org_id, project_id, user, body.source, question=None, plan=body.plan if isinstance(body.plan, dict) else None,
                   status="denied" if isinstance(exc, engine.AccessDenied) else "invalid", error=str(exc))
        raise _err(exc)
    engine.log(user.org_id, project_id, user, body.source, question=None, plan=res["plan"], status="ok", rows=res["rows_total"], duration_ms=res["duration_ms"])
    return res


@router.post(P + "/drill")
def drill(project_id: str, body: DrillBody, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    project = _project(user, project_id)
    try:
        plan = validate(body.plan)
        metric = body.metric or plan["metrics"][0]
        if metric not in plan["metrics"]:
            raise PlanError("Drill into one of the query's metrics.")
        ds = catalog.metric_datasets(metric)
        engine.check_access(user, user.org_id, ds)
        match = {d: body.row.get(d) for d in plan["dimensions"]}
        s, e = resolve_range(plan["date_range"])
        ctx = engine.Ctx(user.org_id, project)
        recs = [r for d in ds for r in engine.records(ctx, d, s, e, plan["filters"], match, plan["granularity"], metric=metric, limit=200)]
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)
    private = [catalog.DATASETS[d]["label"] for d in ds if d in engine.PRIVATE]
    return {"records": recs, "row": match, "note": (f"{', '.join(private)} is aggregate-only: individual visits and conversions are never listed."
                                                     if private else None)}


@router.post(P + "/dimension-values")
def dimension_values(project_id: str, body: ValuesBody, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    """Values seen for a dimension in the last 90 days (for filter pickers)."""
    project = _project(user, project_id)
    if body.metric not in catalog.METRICS or body.dimension not in catalog.METRICS[body.metric]["dimensions"] or body.dimension == "date":
        raise HTTPException(status_code=422, detail={"message": "That dimension is not available for this metric."})
    try:
        ds = catalog.metric_datasets(body.metric)
        engine.check_access(user, user.org_id, ds)
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)
    s, e = resolve_range({"preset": "last_90_days"})
    ctx = engine.Ctx(user.org_id, project)
    counts: Dict[str, int] = {}
    for d in ds:
        for r in ctx.fetch(d, s, e, dims=[body.dimension])["rows"]:
            v = r.get(body.dimension)
            for x in (v if isinstance(v, list) else [v]):
                if x not in (None, ""):
                    counts[str(x)] = counts.get(str(x), 0) + 1
    return {"values": [k for k, _ in sorted(counts.items(), key=lambda kv: -kv[1])[:200]]}


# ------------------------------------------------------------------------------ analyst
@router.get(P + "/sessions")
def sessions(project_id: str, user: UserIdentity = Depends(_read)) -> List[Dict[str, Any]]:
    _project(user, project_id)
    return analyst.list_sessions(user.org_id, project_id, user)


@router.post(P + "/sessions")
def new_session(project_id: str, body: SessionBody, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return analyst.create_session(user.org_id, project_id, user, body.title)


@router.get(P + "/sessions/{session_id}")
def get_session(project_id: str, session_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    try:
        return analyst.get_session(user.org_id, project_id, user, session_id)
    except KeyError as exc:
        raise _err(exc)


@router.delete(P + "/sessions/{session_id}")
def delete_session(project_id: str, session_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    try:
        analyst.delete_session(user.org_id, project_id, user, session_id)
    except KeyError as exc:
        raise _err(exc)
    return {"deleted": True}


@router.post(P + "/sessions/{session_id}/ask")
async def ask(project_id: str, session_id: str, body: AskBody, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    project = _project(user, project_id)
    try:
        return await analyst.ask(user.org_id, project, user, session_id, body.question)
    except (KeyError, ValueError) as exc:
        raise _err(exc)


# ------------------------------------------------------------------------------ saved queries
@router.get(P + "/queries")
def queries(project_id: str, user: UserIdentity = Depends(_read)) -> List[Dict[str, Any]]:
    _project(user, project_id)
    return reports.list_queries(user.org_id, project_id)


@router.post(P + "/queries")
def save_query(project_id: str, body: SavedQueryBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    _project(user, project_id)
    try:
        return analyst.save_query(user.org_id, project_id, user, title=body.title, plan=body.plan, question=body.question, chart=body.chart)
    except (PlanError, ValueError) as exc:
        raise _err(exc)


@router.delete(P + "/queries/{query_id}")
def delete_query(project_id: str, query_id: str, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    _project(user, project_id)
    try:
        reports.delete_query(user.org_id, project_id, query_id)
    except KeyError as exc:
        raise _err(exc)
    return {"deleted": True}


# ------------------------------------------------------------------------------ reports and sharing
@router.get(P + "/reports")
def list_reports(project_id: str, user: UserIdentity = Depends(_read)) -> List[Dict[str, Any]]:
    _project(user, project_id)
    return reports.list_reports(user.org_id, project_id)


@router.post(P + "/reports")
def create_report(project_id: str, body: ReportBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    _project(user, project_id)
    try:
        return reports.save_report(user.org_id, project_id, user, body.model_dump())
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)


@router.get(P + "/reports/{report_id}")
def get_report(project_id: str, report_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    try:
        return reports.get_report(user.org_id, project_id, report_id)
    except KeyError as exc:
        raise _err(exc)


@router.put(P + "/reports/{report_id}")
def update_report(project_id: str, report_id: str, body: ReportBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    _project(user, project_id)
    try:
        return reports.save_report(user.org_id, project_id, user, body.model_dump(), report_id)
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)


@router.delete(P + "/reports/{report_id}")
def delete_report(project_id: str, report_id: str, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    _project(user, project_id)
    try:
        reports.delete_report(user.org_id, project_id, report_id)
    except KeyError as exc:
        raise _err(exc)
    return {"deleted": True}


@router.post(P + "/reports/{report_id}/run")
def run_report(project_id: str, report_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    project = _project(user, project_id)
    try:
        run = reports.run_report(user.org_id, project, user, report_id)
    except KeyError as exc:
        raise _err(exc)
    return {**run, "summary": reports.summary(run)}


@router.post(P + "/reports/{report_id}/share")
def share_report(project_id: str, report_id: str, body: ShareBody, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    project = _project(user, project_id)
    try:
        return reports.share(user.org_id, project, user, report_id, expires_days=body.expires_days)
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)


@router.get(P + "/shares")
def shares(project_id: str, user: UserIdentity = Depends(_read)) -> List[Dict[str, Any]]:
    _project(user, project_id)
    return reports.list_shares(user.org_id, project_id)


@router.post(P + "/shares/{share_id}/revoke")
def revoke_share(project_id: str, share_id: str, user: UserIdentity = Depends(_write)) -> Dict[str, Any]:
    _project(user, project_id)
    try:
        reports.revoke_share(user.org_id, project_id, share_id)
    except KeyError as exc:
        raise _err(exc)
    return {"revoked": True}


# ------------------------------------------------------------------------------ exports and history
@router.post(P + "/exports")
async def create_export(project_id: str, body: ExportBody, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    project = _project(user, project_id)
    try:
        return await reports.export(user.org_id, project, user, kind=body.kind, fmt=body.format, plan=body.plan, report_id=body.report_id, title=body.title)
    except Exception as exc:  # noqa: BLE001
        raise _err(exc)


@router.get(P + "/exports")
def exports(project_id: str, user: UserIdentity = Depends(_read)) -> List[Dict[str, Any]]:
    _project(user, project_id)
    return reports.list_exports(user.org_id, project_id)


@router.get(P + "/exports/{export_id}/download")
def download(project_id: str, export_id: str, user: UserIdentity = Depends(_read)) -> Response:
    _project(user, project_id)
    try:
        f = reports.download(user.org_id, project_id, export_id)
    except KeyError as exc:
        raise _err(exc)
    return Response(content=f["content"], media_type=f["media_type"], headers={"Content-Disposition": f'attachment; filename="{f["filename"]}"',
                                                                               "Cache-Control": "no-store"})


@router.get(P + "/history")
def history(project_id: str, mine: bool = Query(False), limit: int = Query(200, ge=1, le=500), user: UserIdentity = Depends(_read)) -> List[Dict[str, Any]]:
    _project(user, project_id)
    return reports.history(user.org_id, project_id, user_id=(user.email or user.user_id) if mine else None, limit=limit)


# ------------------------------------------------------------------------------ public share
@router.get("/public/bi-reports/{token}")
def public_report(token: str, response: Response) -> Dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    try:
        return reports.public(token)
    except KeyError:
        raise HTTPException(status_code=404, detail="Report not found.")
    except PermissionError as exc:
        raise HTTPException(status_code=410, detail=str(exc))
