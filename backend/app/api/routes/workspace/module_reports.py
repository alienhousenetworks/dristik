"""Per-module PDF reports: /api/v1/projects/{project_id}/reports/modules[/{module}]. Needs audit:read; no audit required."""
from __future__ import annotations

import asyncio
from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import HTMLResponse, Response

from app.identity.authorizer import UserIdentity
from app.identity.deps import require_permission
from app.reports import module_reports as mr

router = APIRouter(prefix="/projects", tags=["Module Reports"])
_read = require_permission("audit:read")


def _project(user: UserIdentity, project_id: str) -> Dict[str, Any]:
    from app.workspace.store import ProjectNotFound, get_registry

    try:
        return get_registry().get_project(user.org_id, project_id)
    except ProjectNotFound:
        raise HTTPException(status_code=404, detail="Project not found.")


@router.get("/{project_id}/reports/modules")
def list_module_reports(project_id: str, user: UserIdentity = Depends(_read)) -> Dict[str, Any]:
    _project(user, project_id)
    return {"modules": mr.catalogue()}


@router.get("/{project_id}/reports/modules/{module}")
async def module_report(project_id: str, module: str, format: str = Query("pdf", pattern="^(pdf|html)$"),
                        download: bool = False, regenerate: bool = False, user: UserIdentity = Depends(_read)) -> Response:
    project = _project(user, project_id)
    if module not in mr.MODULES:
        raise HTTPException(status_code=404, detail=f"Unknown module. Available: {', '.join(mr.MODULES)}.")
    if module == "attribution":  # CRM and analytics revenue follow the organisation's sensitive-data role rule (as in BI)
        from app.bi import engine as bi_engine

        try:
            bi_engine.check_access(user, user.org_id, ["crm", "connected_analytics"])
        except bi_engine.AccessDenied as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
    snap = await asyncio.to_thread(mr.snapshot, user.org_id, project, module)
    if format == "html":
        return HTMLResponse(await asyncio.to_thread(mr.build_html, project, module, snap, for_pdf=False))
    pdf = await mr.render_pdf(user.org_id, project, module, snap, regenerate=regenerate)
    if not pdf:
        raise HTTPException(status_code=503, detail="The PDF engine is unavailable or timed out. Open the report with format=html and print it to PDF.")
    host = (project.get("primary_domain") or "project").replace("/", "")
    disposition = "attachment" if download else "inline"
    return Response(pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'{disposition}; filename="{host}_{module}_report.pdf"', "Cache-Control": "private, no-store"})
