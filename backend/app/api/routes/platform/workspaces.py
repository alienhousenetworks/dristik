"""
Enterprise Multi-Tenant Workspace & Domain Hierarchy API Routes.
Implements:
- Workspaces listing and creation (persisted to SQLite)
- Monitored domains management (persisted to SQLite)
- Audit run historical timeline
- Incremental regression diffing with fallback to stored analyses runs
"""
from app.core.config import data_path
import sqlite3
from app.db.compat import connect as db_connect
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.audit.regression_engine import get_regression_engine
from app.core.security.enterprise_audit_logger import ensure_enterprise_org
from app.db.enterprise_schema import init_enterprise_schema
from app.identity.authorizer import Authorizer, UserIdentity
from app.identity.deps import get_current_user, require_permission
from app.orchestration.orchestrator import orchestrator
import app.api.routes.findings  # noqa: F401 - ensures findings & compare routes register on analyses.router
from app.api.routes.findings import _report_to_regression_dict

router = APIRouter(prefix="/workspaces", tags=["Enterprise Workspaces"])

_WORKSPACES_DB_PATH: str = data_path("dristik_enterprise.db")


def set_workspaces_db_path(db_path: str) -> None:
    global _WORKSPACES_DB_PATH
    _WORKSPACES_DB_PATH = db_path
    init_enterprise_schema(_WORKSPACES_DB_PATH)


def _get_ws_conn() -> sqlite3.Connection:
    init_enterprise_schema(_WORKSPACES_DB_PATH)
    conn = db_connect(_WORKSPACES_DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


class WorkspaceCreateRequest(BaseModel):
    name: str
    slug: Optional[str] = None


class DomainCreateRequest(BaseModel):
    hostname: str
    site_type: str = "b2b_saas"
    crawl_frequency: str = "weekly"
    max_pages: int = 500


_WORKSPACE_COLUMNS = "id, org_id, name, slug, created_at"
_DOMAIN_COLUMNS = ("id, workspace_id, hostname, default_scheme, site_type, "
                   "crawl_frequency, max_pages, is_active, created_at")
_MAX_HISTORY_RUNS = 20

# Everything is read from the database: with several API servers, or after a restart, process memory is
# either stale or empty.


def _query(sql: str, params: tuple) -> List[Dict[str, Any]]:
    conn = _get_ws_conn()
    try:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


def _insert_workspace(ws: Dict[str, Any], *, if_missing: bool = False) -> None:
    conn = _get_ws_conn()
    try:
        with conn:
            ensure_enterprise_org(conn, ws["org_id"])
            conn.execute(
                f"INSERT INTO workspaces ({_WORKSPACE_COLUMNS}) VALUES (?, ?, ?, ?, ?)"
                + (" ON CONFLICT DO NOTHING" if if_missing else ""),
                (ws["id"], ws["org_id"], ws["name"], ws["slug"], ws["created_at"]),
            )
    finally:
        conn.close()


def _load_workspace(workspace_id: str) -> Optional[Dict[str, Any]]:
    rows = _query(f"SELECT {_WORKSPACE_COLUMNS} FROM workspaces WHERE id = ?", (workspace_id,))
    return rows[0] if rows else None


def _load_org_workspaces(org_id: str) -> List[Dict[str, Any]]:
    return _query(f"SELECT {_WORKSPACE_COLUMNS} FROM workspaces WHERE org_id = ? ORDER BY created_at ASC", (org_id,))


def _insert_domain(domain: Dict[str, Any]) -> None:
    conn = _get_ws_conn()
    try:
        with conn:
            conn.execute(
                f"INSERT INTO domains ({_DOMAIN_COLUMNS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    domain["id"], domain["workspace_id"], domain["hostname"], domain["default_scheme"],
                    domain["site_type"], domain["crawl_frequency"], int(domain["max_pages"]),
                    1 if domain["is_active"] else 0, domain["created_at"],
                ),
            )
    finally:
        conn.close()


def _domain_row(row: Dict[str, Any]) -> Dict[str, Any]:
    return {**row, "is_active": bool(row.get("is_active", 1))}


def _load_domain(domain_id: str) -> Optional[Dict[str, Any]]:
    rows = _query(f"SELECT {_DOMAIN_COLUMNS} FROM domains WHERE id = ?", (domain_id,))
    return _domain_row(rows[0]) if rows else None


def _load_workspace_domains(workspace_id: str) -> List[Dict[str, Any]]:
    return [_domain_row(r) for r in _query(
        f"SELECT {_DOMAIN_COLUMNS} FROM domains WHERE workspace_id = ? ORDER BY created_at ASC", (workspace_id,))]


def _load_domain_runs(hostname: str, org_id: str) -> List[Dict[str, Any]]:
    """The organization's latest finished audits of this host, oldest first."""
    host = (hostname or "").strip().lower().removeprefix("www.")
    if not host:
        return []
    runs: List[Dict[str, Any]] = []
    for row in orchestrator.repository.list_run_summaries(org_id=org_id, domains=[host], limit=100):
        run = orchestrator.get_run(row["analysis_id"])
        report = getattr(run, "report", None)
        if report is None or getattr(run, "org_id", None) != org_id:
            continue
        entry = _report_to_regression_dict(report, row["analysis_id"])
        entry["status"] = str(row.get("status") or "")
        entry["created_at"] = str(row.get("started_at") or row.get("created_at") or "")
        runs.append(entry)
        if len(runs) >= _MAX_HISTORY_RUNS:
            break
    return runs[::-1]


def _owned_workspace(workspace_id: str, user: UserIdentity) -> dict:
    workspace = _load_workspace(workspace_id)
    if not workspace or not Authorizer.can_access_org(user, workspace["org_id"]):
        raise HTTPException(status_code=404, detail="Workspace not found.")
    return workspace


def _owned_domain(workspace_id: str, domain_id: str, user: UserIdentity) -> dict:
    _owned_workspace(workspace_id, user)
    domain = _load_domain(domain_id)
    if not domain or domain.get("workspace_id") != workspace_id:
        raise HTTPException(status_code=404, detail="Domain not found.")
    return domain


@router.get("")
def list_workspaces(user: UserIdentity = Depends(get_current_user)):
    org_id = user.org_id
    org_workspaces = _load_org_workspaces(org_id)
    if not org_workspaces:
        default_id = f"ws_default_{org_id}"
        default_ws = {
            "id": default_id,
            "org_id": org_id,
            "name": "Default Workspace",
            "slug": "default",
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        _insert_workspace(default_ws, if_missing=True)
        org_workspaces = _load_org_workspaces(org_id)
    return {"workspaces": org_workspaces}


@router.post("")
def create_workspace(
    req: WorkspaceCreateRequest,
    user: UserIdentity = Depends(require_permission("org:manage"))
):
    org_id = user.org_id
    ws_id = f"ws_{uuid.uuid4().hex[:8]}"
    slug = req.slug or req.name.lower().replace(" ", "-")
    ws = {
        "id": ws_id,
        "org_id": org_id,
        "name": req.name,
        "slug": slug,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    try:
        _insert_workspace(ws)
    except sqlite3.IntegrityError as exc:
        raise HTTPException(status_code=409, detail="A workspace with this name already exists.") from exc
    return ws


@router.get("/{workspace_id}/domains")
def list_domains(
    workspace_id: str,
    user: UserIdentity = Depends(get_current_user)
):
    _owned_workspace(workspace_id, user)
    domains = _load_workspace_domains(workspace_id)
    return {"workspace_id": workspace_id, "domains": domains}


@router.post("/{workspace_id}/domains")
def add_domain(
    workspace_id: str,
    req: DomainCreateRequest,
    user: UserIdentity = Depends(require_permission("org:manage"))
):
    _owned_workspace(workspace_id, user)
    
    clean_host = req.hostname.replace("https://", "").replace("http://", "").split("/")[0]
    dom_id = f"dom_{uuid.uuid4().hex[:8]}"
    domain = {
        "id": dom_id,
        "workspace_id": workspace_id,
        "hostname": clean_host,
        "default_scheme": "https",
        "site_type": req.site_type,
        "crawl_frequency": req.crawl_frequency,
        "max_pages": req.max_pages,
        "is_active": True,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    _insert_domain(domain)
    return domain


@router.get("/{workspace_id}/domains/{domain_id}/history")
def get_domain_history(
    workspace_id: str,
    domain_id: str,
    user: UserIdentity = Depends(get_current_user)
):
    ws = _owned_workspace(workspace_id, user)
    domain = _owned_domain(workspace_id, domain_id, user)
    runs = _load_domain_runs(domain["hostname"], ws["org_id"])
    return {"domain_id": domain_id, "total_runs": len(runs), "runs": runs}


@router.get("/{workspace_id}/domains/{domain_id}/diff")
def get_domain_regression_diff(
    workspace_id: str,
    domain_id: str,
    audit_id: Optional[str] = None,
    baseline_id: Optional[str] = None,
    user: UserIdentity = Depends(get_current_user)
):
    ws = _owned_workspace(workspace_id, user)
    domain = _owned_domain(workspace_id, domain_id, user)
    
    runs = _load_domain_runs(domain["hostname"], ws["org_id"])
    by_id = {r["audit_id"]: r for r in runs}
    for wanted in (audit_id, baseline_id):
        if wanted and wanted not in by_id:
            raise HTTPException(status_code=404, detail="Audit not found for this domain.")
    if len(runs) < 2:
        return {
            "status": "INSUFFICIENT_HISTORY",
            "message": "At least 2 audit runs are required to compute regression diff.",
            "diff": None
        }

    curr = by_id[audit_id] if audit_id else runs[-1]
    base = by_id[baseline_id] if baseline_id else runs[-2]

    reg_engine = get_regression_engine()
    diff = reg_engine.compare_audits(curr, base)
    return {
        "status": "COMPUTED",
        "current_audit_id": curr.get("audit_id"),
        "baseline_audit_id": base.get("audit_id"),
        "diff": {
            "overall_score_delta": diff.overall_score_delta,
            "category_deltas": diff.category_deltas,
            "pages_added": diff.pages_added,
            "pages_removed": diff.pages_removed,
            "schema_types_dropped": diff.schema_types_dropped,
            "schema_types_added": diff.schema_types_added,
            "alerts": [
                {
                    "alert_type": a.alert_type,
                    "severity": a.severity,
                    "url": a.url,
                    "message": a.message,
                }
                for a in diff.alerts
            ]
        }
    }
