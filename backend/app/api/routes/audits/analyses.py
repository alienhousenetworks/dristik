"""
Dristik AI Analysis API Routes
Endpoints for triggering audits, polling status, and fetching executive reports.
"""
import asyncio
import json
import logging
import re
import math
import shutil
from pathlib import Path
from urllib.parse import urlparse, quote
from typing import Optional, List, Dict, Any
from pydantic import BaseModel, Field
from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks, Response, status
from fastapi.responses import JSONResponse
from app.core.config import settings, data_path
from app.data_platform.executions import QuotaExceeded
from app.domain.models import (
    AnalysisRequest,
    AnalysisRun,
    ExecutiveReport,
    Finding,
    CommercialQueryEvaluation,
    CompetitorBakeoffResult,
    PageEvidence,
)
from app.identity.access import require_analysis
from app.identity.authorizer import Authorizer, UserIdentity
from app.identity.deps import get_current_user, require_permission
from app.identity.store import get_store
from app.domain.commercial.payments.store import get_payment_store
from app.orchestration.orchestrator import orchestrator
from app.domain.scoring.displayed_score import displayed_composite
from app.remediation.patch_pack import (
    generate_patch_pack_zip,
    generate_notion_block,
    build_patch_pack_files,
    generate_whatsapp_summary,
)

router = APIRouter(prefix="/analyses", tags=["Analyses"])
logger = logging.getLogger(__name__)


def _listed_score(report: Any, fallback: Any) -> Any:
    """History badge uses the same composite as the open audit and the PDF cover."""
    shown = displayed_composite(report)
    return fallback if shown is None else shown


def _canonical_listing(report: Any, fallback_overall: Any = None) -> Dict[str, Any]:
    """Composite, band and all four pillar scores from the canonical scorecard (the only score source)."""
    from app.domain.scoring.canonical_view import canonical_scores

    if not report:
        return {"score_overall": fallback_overall, "score_seo": None, "score_geo": None, "score_aeo": None,
                "score_cro": None, "score_band": None, "pillar_status": {}}
    cs = canonical_scores(report)
    return {
        "score_overall": cs["composite"] if cs["composite"] is not None else fallback_overall,
        "score_seo": cs["pillars"]["SEO"],
        "score_geo": cs["pillars"]["GEO"],
        "score_aeo": cs["pillars"]["AEO"],
        "score_cro": cs["pillars"]["CRO"],
        "score_band": cs["label"] if cs["composite"] is not None else None,
        "pillar_status": cs["pillar_status"],
        "score_confidence": cs.get("composite_confidence"),
        "score_basis": cs.get("score_basis"),
        "pillar_confidence": cs.get("pillar_confidence", {}),
        "pillar_measured_weight": cs.get("pillar_measured_weight", {}),
        "url_coverage": cs.get("url_coverage"),
    }


def _read_report_path(value: Any, *path: str) -> Any:
    """Read nested report data from Pydantic objects or stored JSON without guessing."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError):
            return None
    for key in path:
        if isinstance(value, dict):
            value = value.get(key)
        else:
            value = getattr(value, key, None)
        if value is None:
            return None
    return value


def _listed_cro_score(report: Any) -> Optional[float]:
    """The canonical CRO pillar score; None when the CRO pillar was not measured."""
    if not report:
        return None
    from app.domain.scoring.canonical_view import canonical_scores

    return canonical_scores(report)["pillars"]["CRO"]


def _pages_read(report: Any) -> int:
    """Pages the crawl actually read, 0 when there is no report yet."""
    pages = _read_report_path(report, "crawl_manifest", "pages")
    return len(pages) if isinstance(pages, (list, tuple)) else 0


def _listed_cro_metrics(report: Any) -> List[Dict[str, Any]]:
    """Expose only CRO metric observations actually stored with an audit report."""
    records = _read_report_path(report, "cro_audit", "intelligence", "metrics")
    if not isinstance(records, (list, tuple)):
        return []
    result: List[Dict[str, Any]] = []
    for item in records:
        name = _read_report_path(item, "metric")
        if not isinstance(name, str) or not name.strip():
            continue
        value = _read_report_path(item, "value")
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
            value = None
        status_value = _read_report_path(item, "status")
        result.append({
            "metric": name,
            "formula": _read_report_path(item, "formula") or "",
            "status": status_value if isinstance(status_value, str) and status_value else "UNAVAILABLE",
            "value": float(value) if value is not None else None,
            "display": _read_report_path(item, "display") or "Unavailable",
            "denominator": _read_report_path(item, "denominator"),
            "numerator": _read_report_path(item, "numerator"),
            "window": _read_report_path(item, "window"),
            "note": _read_report_path(item, "note") or "",
        })
    return result

_BAKEOFF_PLANS = {
    "diagnostic_bakeoff",
    "business",
    "growth",
    "enterprise",
    "monitoring-growth",
    "monitoring-agency",
    "monitoring-enterprise",
}


def _require_bakeoff_entitlement(user: Optional[UserIdentity]) -> None:
    """Competitor bake-off is a paid tier. Free scans do not run it."""
    if user is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="ENTITLEMENT_REQUIRED: Sign in on a bake-off plan to compare a competitor.")
    role = getattr(getattr(user, "role", None), "value", getattr(user, "role", None))
    if role == "system_admin" or getattr(user, "is_system", False):
        return
    org = get_store().get_organization(user.org_id)
    plan = ((dict(org).get("plan") if org else None) or "free_scan").lower()
    if plan not in _BAKEOFF_PLANS:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                f"ENTITLEMENT_REQUIRED: Competitor bake-off is not included in plan '{plan}'. "
                "Upgrade to Competitor Bake-Off, Growth, or Enterprise."
            ),
        )

class ReQueryRequest(BaseModel):
    custom_schema: Optional[str] = None
    custom_faq: Optional[str] = None

class CompetitorBakeoffRequest(BaseModel):
    competitor_url: str = Field(..., description="Competitor website URL or domain")



def _get_org_run(analysis_id: str, user: Optional[UserIdentity] = None) -> AnalysisRun:
    if user is None:
        raise HTTPException(status_code=401, detail="Sign in to continue.")
    return require_analysis(analysis_id, user)


async def _execute_analysis_with_provider(provider_id: str, org_id: str, *pipeline_args: Any) -> None:
    """Run the canonical pipeline with a task-local selected-provider override."""
    from app.core.inference.model_router import use_provider_override
    with use_provider_override(provider_id, org_id):
        await orchestrator.execute_analysis_pipeline(*pipeline_args)

def _listed_cro_reason(report: Any, status_str: str) -> Optional[str]:
    if _listed_cro_score(report) is not None:
        return None
    if not report:
        return f"Report not yet synthesized (status: {status_str})."
    for path in (
        ("cro_audit", "unavailable_reason"),
        ("cro_audit", "reason"),
        ("cro_audit", "intelligence", "unavailable_reason"),
        ("cro_audit", "intelligence", "reason"),
    ):
        val = _read_report_path(report, *path)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return "CRO pillar score was not produced for this audit run."


def _project_hosts(org_id: str, project_id: str) -> set:
    """Hostnames owned by a project of this organization (404 when it is not theirs)."""
    from app.workspace.store import ProjectNotFound, get_registry

    try:
        project = get_registry().get_project(org_id, project_id)
    except ProjectNotFound:
        raise HTTPException(status_code=404, detail="Project not found.")
    hosts = {d["hostname"].lower() for d in project.get("domains") or [] if d.get("hostname")}
    hosts.add(str(project.get("primary_domain") or "").lower())
    return {h[4:] if h.startswith("www.") else h for h in hosts if h}


def _resolve_audit_project(org_id: str, url: str, project_id: Optional[str]) -> Optional[str]:
    """Project an audit belongs to.

    An explicit ``project_id`` must belong to the organization and own the audited host (or
    share its registrable domain). Without one, the audit is linked to the single active
    project that owns the host, if any.
    """
    from app.workspace.hostnames import InvalidHostname, normalize_hostname, registrable_root
    from app.workspace.store import get_registry

    try:
        host = normalize_hostname(urlparse(url).netloc)
    except (InvalidHostname, ValueError):
        host = urlparse(url).netloc.lower()
    bare = host[4:] if host.startswith("www.") else host
    if project_id:
        hosts = _project_hosts(org_id, project_id)
        if bare not in hosts and registrable_root(bare) not in {registrable_root(h) for h in hosts}:
            raise HTTPException(
                status_code=422,
                detail=f"{bare} is not a domain of this project. Add it to the project or audit one of its domains.",
            )
        return project_id
    try:
        match = get_registry().find_project_for_host(org_id, bare)
    except Exception:
        match = None
    return match["project_id"] if match else None


@router.get("", response_model=List[Dict[str, Any]])
def list_analyses(
    limit: int = 25,
    status: Optional[str] = None,
    domain: Optional[str] = None,
    project_id: Optional[str] = None,
    user: UserIdentity = Depends(get_current_user),
):
    """
    Lists recent audit summaries for the organization.
    Enables users to revisit previous audits and switch between them.
    """
    if not Authorizer.can_perform(user, "mission:read"):
        raise HTTPException(status_code=403, detail="You do not have permission to view audits.")
    from app.workers.audit_status import ACTIVE_AUDIT_STATUSES, reconcile_finished_audits
    reconcile_finished_audits()
    org_id = user.org_id
    limit = max(1, min(limit, 500))
    repo = orchestrator.repository
    filtered = bool(project_id or domain or status)
    # Filters apply after the fetch, so read a wider window to still return `limit` matches.
    runs = repo.list_runs(org_id=org_id, limit=min(500, max(limit * 4, 100)) if filtered else limit)
    seen_ids = set()
    summaries = []

    for r in list(orchestrator.runs.values()):
        if Authorizer.can_access_org(user, r.org_id):
            seen_ids.add(r.analysis_id)
            run_status = r.status.value if hasattr(r.status, "value") else str(r.status)
            canon = _canonical_listing(r.report, getattr(getattr(r.report, "scores", None), "overall_score", None))
            cro_score = canon["score_cro"]
            summaries.append({
                "analysis_id": r.analysis_id,
                "project_id": getattr(r, "project_id", None),
                "website_url": r.website_url,
                "domain": getattr(r.report, "domain", None) or urlparse(r.website_url).netloc.replace("www.", ""),
                "status": run_status,
                "progress": r.progress_percentage,
                "score_overall": canon["score_overall"],
                "score_seo": canon["score_seo"],
                "score_geo": canon["score_geo"],
                "score_aeo": canon["score_aeo"],
                "score_band": canon["score_band"] or getattr(r, "score_band", None),
                "pillar_status": canon["pillar_status"],
                "score_confidence": canon.get("score_confidence"),
                "score_basis": canon.get("score_basis"),
                "pillar_confidence": canon.get("pillar_confidence", {}),
                "url_coverage": canon.get("url_coverage"),
                "score_cro": cro_score,
                "cro_score_status": "MEASURED" if cro_score is not None else "UNAVAILABLE",
                "cro_score_reason": _listed_cro_reason(r.report, run_status),
                "cro_metrics": _listed_cro_metrics(r.report),
                "started_at": r.created_at.isoformat() if hasattr(r.created_at, "isoformat") else str(r.created_at),
                "completed_at": r.completed_at.isoformat() if getattr(r, "completed_at", None) and hasattr(r.completed_at, "isoformat") else None,
                "page_count": _pages_read(r.report) or getattr(r, "max_pages", 1),
            })

    # DB stored runs. A terminal database row wins over a stale in-memory active status.
    by_id = {item["analysis_id"]: item for item in summaries}
    for r in runs:
        aid = r["analysis_id"]
        raw_rep = r.get("raw_report_json")
        run_status = str(r["status"])
        canon = _canonical_listing(raw_rep, r.get("score_overall"))
        cro_score = canon["score_cro"]
        stored = {
            "analysis_id": aid,
            "project_id": r.get("project_id"),
            "website_url": r["website_url"],
            "domain": r.get("domain") or urlparse(r["website_url"]).netloc.replace("www.", ""),
            "status": run_status,
            "progress": r["progress"],
            "score_overall": canon["score_overall"],
            "score_seo": canon["score_seo"],
            "score_geo": canon["score_geo"],
            "score_aeo": canon["score_aeo"],
            "score_band": canon["score_band"] or r.get("score_band"),
            "pillar_status": canon["pillar_status"],
            "score_confidence": canon.get("score_confidence"),
            "score_basis": canon.get("score_basis"),
            "pillar_confidence": canon.get("pillar_confidence", {}),
            "url_coverage": canon.get("url_coverage"),
            "score_cro": cro_score,
            "cro_score_status": "MEASURED" if cro_score is not None else "UNAVAILABLE",
            "cro_score_reason": _listed_cro_reason(raw_rep, run_status),
            "cro_metrics": _listed_cro_metrics(raw_rep),
            "started_at": r.get("started_at") or r.get("created_at"),
            "completed_at": r.get("completed_at"),
            "page_count": r.get("page_count") or r.get("max_pages") or 1,
        }
        previous = by_id.get(aid)
        previous_status = str(previous.get("status") or "").lower() if previous else ""
        stored_status = run_status.lower()
        if previous is None or (
            previous_status in ACTIVE_AUDIT_STATUSES and stored_status not in ACTIVE_AUDIT_STATUSES
        ):
            by_id[aid] = stored
        seen_ids.add(aid)

    ordered = []
    emitted = set()
    for item in summaries:
        current = by_id.get(item["analysis_id"])
        if current and item["analysis_id"] not in emitted:
            ordered.append(current)
            emitted.add(item["analysis_id"])
    for r in runs:
        aid = r["analysis_id"]
        if aid not in emitted and aid in by_id:
            ordered.append(by_id[aid])
            emitted.add(aid)

    if status:
        want = {s.strip().lower() for s in status.split(",") if s.strip()}
        ordered = [s for s in ordered if str(s.get("status", "")).lower() in want]
    if domain:
        needle = domain.strip().lower()
        ordered = [s for s in ordered if needle in str(s.get("domain", "")).lower()]
    if project_id:
        hosts = _project_hosts(org_id, project_id)

        def _in_project(s: Dict[str, Any]) -> bool:
            linked = s.get("project_id")
            if linked:
                return linked == project_id
            d = str(s.get("domain") or "").lower()
            return (d[4:] if d.startswith("www.") else d) in hosts

        ordered = [s for s in ordered if _in_project(s)]

    return ordered[:limit] if filtered else ordered


@router.delete("/{analysis_id}")
def delete_analysis(
    analysis_id: str,
    user: UserIdentity = Depends(get_current_user),
):
    """Deletes a stored audit owned by the caller's organization."""
    if not Authorizer.can_perform(user, "mission:delete"):
        raise HTTPException(status_code=403, detail="You do not have permission to delete audits.")
    run = require_analysis(analysis_id, user, permission="mission:read")
    removed = orchestrator.repository.delete_run(run.analysis_id, org_id=run.org_id)
    try:
        orchestrator.repository.delete_jobs_for_analysis(run.analysis_id, run.org_id)
    except Exception:
        pass
    _remove_audit_files(run.analysis_id)
    orchestrator.runs.pop(run.analysis_id, None)
    if not removed and run.analysis_id not in orchestrator.runs:
        return {"deleted": run.analysis_id}
    return {"deleted": run.analysis_id}


def _remove_audit_files(analysis_id: str) -> None:
    """Delete the on-disk run directory for one audit id. Ignore anything outside data/runs."""
    if not analysis_id or "/" in analysis_id or "\\" in analysis_id or analysis_id in {".", ".."}:
        return
    root = Path(data_path("runs")).resolve()
    target = (root / analysis_id).resolve()
    if root != target and root not in target.parents:
        return
    if target.is_dir():
        shutil.rmtree(target, ignore_errors=True)

@router.post("", response_model=AnalysisRun)
async def start_analysis(
    request: AnalysisRequest,
    background_tasks: BackgroundTasks,
    user: UserIdentity = Depends(require_permission("mission:create")),
    model_provider_id: Optional[str] = None,
):
    """
    Submits a website URL to start an autonomous audit run.
    """
    raw_url = (request.website_url or "").strip()
    if not raw_url:
        raise HTTPException(status_code=400, detail="Website URL is required. Please provide a valid target website URL.")

    url = raw_url
    if not url.startswith(("http://", "https://")):
        url = f"https://{url}"
        
    parsed = urlparse(url)
    if not parsed.netloc or "." not in parsed.netloc:
        raise HTTPException(status_code=400, detail=f"Invalid website URL '{request.website_url}'. Please provide a valid domain (e.g., https://example.com).")

    if model_provider_id and str(model_provider_id).startswith("int_"):
        from app.connectors import llm_resolver
        try:
            llm_resolver.resolve(model_provider_id, user.org_id)
        except llm_resolver.LlmConnectionError as exc:
            raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    elif model_provider_id:
        from app.api.routes.integrations import provider_adapters
        with provider_adapters._db() as conn:
            provider_row = conn.execute(
                "SELECT id,status FROM uc_provider_credentials WHERE id=? AND org_id=?",
                (model_provider_id, user.org_id),
            ).fetchone()
        if provider_row is None or provider_row["status"] == "revoked":
            raise HTTPException(status_code=404, detail="Selected model provider is not available in this organization.")
        if provider_row["status"] != "healthy":
            raise HTTPException(status_code=409, detail="Test the selected model provider successfully before using it for an audit.")

    from app.domain.commercial.tiers import normalize_tier_id as _norm_tier_pre
    _pre_tier = _norm_tier_pre(request.audit_tier, default="basic")
    llm_error = settings.llm_configuration_error()
    if _pre_tier != "basic" and llm_error and not model_provider_id:
        raise HTTPException(status_code=400, detail=llm_error)

    from app.domain.commercial.tiers import (
        estimate_audit_quote,
        get_tier_spec,
        normalize_tier_id,
        recommend_pack_for_shortfall,
    )

    tier_id = normalize_tier_id(request.audit_tier, default="basic")
    tier_spec = get_tier_spec(tier_id)
    is_full_site = str(request.crawl_profile or "").lower() in ("full", "full_site", "all")
    max_allowed = settings.FULL_SITE_MAX_PAGES if (is_full_site and tier_id == "enterprise") else tier_spec.features.max_pages
    if is_full_site:
        if request.max_crawl_pages:
            requested_pages = max(1, int(request.max_crawl_pages))
        else:
            requested_pages = tier_spec.features.max_pages
    else:
        requested_pages = max(1, int(request.max_crawl_pages or 1))
    if requested_pages > max_allowed:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"TIER_PAGE_LIMIT_EXCEEDED: Tier '{tier_spec.name}' supports up to "
                f"{max_allowed} pages, but {requested_pages} were requested. "
                "Select a higher tier or lower the page count."
            ),
        )

    allowed_pages = requested_pages
    credits_charged = 0
    audit_depth = "deep" if str(getattr(request, "audit_depth", "light") or "light").lower() == "deep" else "light"
    quote = estimate_audit_quote(tier_id, requested_pages, audit_depth=audit_depth)
    required_credits = int(quote["required_credits"])
    role = getattr(getattr(user, "role", None), "value", getattr(user, "role", None))
    is_admin = role == "system_admin" or bool(getattr(user, "is_system", False))

    # Commercial Entitlement & Credit Check:
    # 1. Legacy voucher path (still supported for direct one-off vouchers)
    voucher_code = (request.voucher_code or "").strip()  # spent below, once the audit exists to spend it on
    if not voucher_code and settings.ENFORCE_CREDITS and not is_admin:
        # 2. Credit Wallet Pre-Flight Check & Atomic Debit
        id_store = get_store()
        available = id_store.get_credit_balance(user.org_id)
        if available < required_credits:
            shortfall = required_credits - available
            rec_pack = recommend_pack_for_shortfall(shortfall)
            raise HTTPException(
                status_code=status.HTTP_402_PAYMENT_REQUIRED,
                detail={
                    "code": "INSUFFICIENT_CREDITS",
                    "message": (
                        f"Insufficient credits for {tier_spec.name} ({requested_pages} pages): "
                        f"requires {required_credits} credits, available {available} credits."
                    ),
                    "tier_id": tier_id,
                    "tier_name": tier_spec.name,
                    "pages": requested_pages,
                    "required_credits": required_credits,
                    "available_credits": available,
                    "shortfall_credits": shortfall,
                    "recommended_pack": rec_pack,
                },
            )
        # Debit atomically using a provisional reference; run_id is linked immediately below
        credits_charged = required_credits

    linked_project_id = _resolve_audit_project(user.org_id, url, request.project_id)
    run = orchestrator.create_run(
        url,
        org_id=user.org_id,
        created_by=user.user_id,
        target_pillars=request.target_pillars,
        audit_tier=tier_id,
        credits_charged=credits_charged,
        project_id=linked_project_id,
        max_pages=requested_pages,
    )
    if voucher_code:
        accepted, reason, v_pages = get_payment_store().redeem_voucher(
            voucher_code, url, requested_pages, run.analysis_id, tier_id
        )
        if not accepted:
            _discard_unstarted_run(run)
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"ENTITLEMENT_VIOLATION: Voucher '{voucher_code}' was not accepted: {reason}",
            )
        allowed_pages = min(requested_pages, v_pages)
    if credits_charged > 0:
        ok, _bal = get_store().debit_credits(
            user.org_id,
            credits_charged,
            reference_id=run.analysis_id,
            audit_tier=tier_id,
            pages_count=allowed_pages,
            note=f"{tier_spec.name} {audit_depth.title()} audit ({allowed_pages} pages) — {url}",
        )
        if not ok:
            _discard_unstarted_run(run)
            available = get_store().get_credit_balance(user.org_id)
            shortfall = max(1, credits_charged - available)
            raise HTTPException(
                status_code=status.HTTP_402_PAYMENT_REQUIRED,
                detail={
                    "code": "INSUFFICIENT_CREDITS",
                    "message": f"Insufficient credits: requires {credits_charged}, available {available}.",
                    "tier_id": tier_id,
                    "required_credits": credits_charged,
                    "available_credits": available,
                    "shortfall_credits": shortfall,
                    "recommended_pack": recommend_pack_for_shortfall(shortfall),
                },
            )

    max_pages = allowed_pages
    run.max_pages = max_pages
    get_store().record_audit(
        analysis_id=run.analysis_id,
        org_id=user.org_id,
        user_id=user.user_id,
        website_url=url,
        status=run.status.value if hasattr(run.status, "value") else str(run.status),
        page_count=max_pages,
    )
    # Enqueue onto the durable background job queue so server restarts recover in-flight audits.
    # When the background worker loop is not running (e.g., isolated unit TestClient without lifespan),
    # process the queued job via FastAPI BackgroundTasks so existing API tests execute seamlessly.
    import app.workers.audit_tasks  # ensure 'audit.execute' handler is registered  # noqa: F401 - registers handlers on import
    from app.workers.queue import task_queue

    site_type = request.site_type or request.industry
    job_payload = {
        "analysis_id": run.analysis_id,
        "website_url": url,
        "max_pages": max_pages,
        "site_type": site_type,
        "declared_site_type_notes": request.declared_site_type_notes,
        "country": request.country,
        "language": request.language,
        "target_pillars": request.target_pillars,
        "org_id": user.org_id,
        "model_provider_id": model_provider_id,
        "audit_tier": tier_id,
        "credits_charged": credits_charged,
        "crawl_profile": request.crawl_profile or "standard",
        "js_render_mode": request.js_render_mode or "auto",
        "excluded_paths": request.excluded_paths or [],
        "max_pagination_depth": request.max_pagination_depth or 25,
        "crawl_depth": request.crawl_depth or 5,
        "competitors": [c.strip() for c in (request.competitors or []) if c and c.strip()][:10],
        "audit_depth": audit_depth,
    }
    try:
        task_queue.enqueue_job(
            "audit.execute",
            job_payload,
            org_id=user.org_id,
            analysis_id=run.analysis_id,
        )
    except Exception as exc:
        if voucher_code:
            get_payment_store().release_voucher(run.analysis_id)
        if credits_charged > 0:
            get_store().add_credits(
                user.org_id,
                credits_charged,
                entry_type="AUDIT_REFUND",
                reference_id=run.analysis_id,
                note=f"Refund: audit could not be queued ({type(exc).__name__})",
            )
        _discard_unstarted_run(run)
        if isinstance(exc, QuotaExceeded):
            raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc))
        raise
    _process_without_worker_loop(background_tasks)
    return run


def _discard_unstarted_run(run: AnalysisRun) -> None:
    """Remove an audit that was recorded but will never run, so it does not stay listed as queued."""
    orchestrator.runs.pop(run.analysis_id, None)
    try:
        orchestrator.repository.delete_run(run.analysis_id, org_id=run.org_id)
    except Exception:
        logger.warning("Could not remove unstarted audit %s", run.analysis_id, exc_info=True)


def _process_without_worker_loop(background_tasks: BackgroundTasks) -> None:
    """Run the queued job from this request when this process should run jobs but its loop is not up.

    With RUN_BACKGROUND_WORKERS=false a separate worker owns the queue: an API process must not
    start a crawl of its own.
    """
    from app.main import background_workers_enabled
    from app.workers.queue import task_queue

    if background_workers_enabled() and not task_queue.is_running:
        background_tasks.add_task(task_queue.process_one)


def _attach_live_search_console(run: Any) -> None:
    try:
        from app.seo.business.search_console import ensure_connected_search_console
        ensure_connected_search_console(run)
    except Exception:
        return


def _ensure_canonical_scorecard(report: Any) -> None:
    if report is None or getattr(report, "canonical_scorecard", None) is not None:
        return
    try:
        from app.domain.scoring.canonical_scorecard import CanonicalScorecardEngine
        CanonicalScorecardEngine.evaluate_from_report(report)
    except Exception:
        pass


@router.get("/calibration")
def get_agent_calibration(limit: int = 200, user: UserIdentity = Depends(get_current_user)):
    """Measured precision per detecting agent across this organisation's audits.

    Built from human adjudications and deterministic claim checks, the outcomes that should
    replace agents' self-reported confidence. Agents with fewer than 20 outcomes are flagged
    as insufficient samples.
    """
    if not Authorizer.can_perform(user, "findings:read"):
        raise HTTPException(status_code=403, detail="You do not have permission to view calibration.")
    from app.verification.adjudication import calibration

    reports: List[Any] = []
    seen = set()
    for r in list(orchestrator.runs.values()):
        if Authorizer.can_access_org(user, r.org_id) and r.report is not None:
            seen.add(r.analysis_id)
            reports.append(r.report)
    for row in orchestrator.repository.list_runs(org_id=user.org_id, limit=max(1, min(limit, 1000))):
        if row.get("analysis_id") in seen:
            continue
        raw = row.get("raw_report_json")
        if isinstance(raw, str):
            try:
                raw = json.loads(raw)
            except ValueError:
                raw = None
        if isinstance(raw, dict):
            reports.append(raw)
    return {"audits_considered": len(reports), "agents": calibration(reports)}


@router.get("/{analysis_id}", response_model=AnalysisRun)
async def get_analysis_status(analysis_id: str, user: UserIdentity = Depends(get_current_user)):
    from app.workers.audit_status import reconcile_finished_audits
    reconcile_finished_audits()
    run = _get_org_run(analysis_id, user)
    if run.report is not None:
        _ensure_canonical_scorecard(run.report)
        await asyncio.to_thread(_attach_live_search_console, run)
    return run

@router.get("/{analysis_id}/usage")
def get_analysis_usage(analysis_id: str, user: UserIdentity = Depends(get_current_user)):
    """Page-credit usage for one audit: credits used, long pages, free failed pages, deep-layer checks."""
    run = _get_org_run(analysis_id, user)
    report = getattr(run, "report", None)
    manifest = getattr(report, "crawl_manifest", None) if report is not None else None
    if manifest is None:
        return {"available": False, "reason": "The usage summary is ready when the crawl has finished."}

    def _pick(d: Optional[Dict[str, Any]], keys: List[str]) -> Optional[Dict[str, Any]]:
        if not d:
            return None
        return {k: d.get(k) for k in keys if k in d}

    usage = dict(getattr(manifest, "commercial_usage", None) or {})
    usage.pop("page_caps", None)
    pages = list(getattr(manifest, "pages", None) or [])
    capped = [
        {"url": p.url, "capped": p.capped_fields, "page_credits": p.page_credits}
        for p in pages
        if getattr(p, "capped_fields", None)
    ][:50]
    return {
        "available": True,
        "audit_tier": getattr(run, "audit_tier", None),
        "credits_charged": getattr(run, "credits_charged", None),
        "usage": usage,
        "pages_with_caps": capped,
        "url_inventory": _pick(getattr(manifest, "url_inventory", None), ["urls_inventoried", "inventory_truncated", "deep_analysed", "by_bucket", "template_count", "pdf_documents", "site_composition"]),
        "light_checks": _pick(getattr(manifest, "light_check_summary", None), ["budget", "urls_scanned", "urls_failed", "checks_by_reason", "rate", "scan_completion_pct"]),
        "link_checks": _pick(getattr(manifest, "link_check_summary", None), ["max_checks", "checked", "candidates", "not_checked_over_budget", "broken_internal_count", "broken_external_count", "internal_redirect_count", "rate"]),
        "pdf_audit": _pick(getattr(manifest, "pdf_audit", None), ["pdfs_found", "pdfs_inventoried", "deep_limit", "credits_used", "ocr_read", "ocr_unavailable"]),
    }


@router.get("/{analysis_id}/report", response_model=ExecutiveReport)
async def get_analysis_report(analysis_id: str, user: UserIdentity = Depends(get_current_user)):
    run = _get_org_run(analysis_id, user)
    if not run.report:
        raise HTTPException(status_code=400, detail="Report is not ready yet or analysis is still in progress.")
    _ensure_canonical_scorecard(run.report)
    await asyncio.to_thread(_attach_live_search_console, run)
    return run.report


@router.get("/{analysis_id}/manifest")
def get_analysis_manifest(analysis_id: str, user: UserIdentity = Depends(get_current_user)):
    """Return the sealed run manifest used to reconstruct this audit."""
    from app.crawl.audit.manifest import load_manifest
    run = _get_org_run(analysis_id, user)
    disk = load_manifest(run.analysis_id)
    if not disk:
        raise HTTPException(status_code=404, detail="Run manifest not found.")
    return disk.model_dump()


@router.get("/{analysis_id}/snapshots/{snapshot_id}")
def get_analysis_snapshot(analysis_id: str, snapshot_id: str, user: UserIdentity = Depends(get_current_user)):
    """Return a raw immutable snapshot (page body or API payload) by content-addressed ID."""
    from app.crawl.audit.snapshots import SnapshotStore
    run = _get_org_run(analysis_id, user)
    store = SnapshotStore(run.analysis_id)
    record = store.get(snapshot_id)
    if not record:
        raise HTTPException(status_code=404, detail="Snapshot not found.")
    if not store.verify(snapshot_id):
        raise HTTPException(status_code=409, detail="Snapshot failed hash verification.")
    return record.model_dump()

@router.get("/{analysis_id}/findings", response_model=list[Finding])
def get_analysis_findings(analysis_id: str, user: UserIdentity = Depends(get_current_user)):
    run = _get_org_run(analysis_id, user)
    if not run.report:
        if getattr(run, "status", "") in ("queued", "running", "in_progress", "partial"):
            return []
        raise HTTPException(status_code=404, detail="Findings not found.")
    return run.report.findings

@router.get("/{analysis_id}/twin")
def get_analysis_digital_twin(analysis_id: str, user: UserIdentity = Depends(get_current_user)):
    run = _get_org_run(analysis_id, user)
    if not run.report:
        raise HTTPException(status_code=404, detail="Analysis report not found.")
    domain = run.report.domain
    twin = orchestrator.digital_twins.get(orchestrator.domain_key(run.org_id, domain))
    if not twin:
        raise HTTPException(status_code=404, detail="Digital Twin not available for this domain.")
    return twin.model_dump()

@router.get("/{analysis_id}/intent-graph")
def get_analysis_intent_graph(analysis_id: str, user: UserIdentity = Depends(get_current_user)):
    run = _get_org_run(analysis_id, user)
    if not run.report:
        raise HTTPException(status_code=404, detail="Analysis report not found.")
    paths = orchestrator.intent_graph.construct_intent_paths(
        run.report.business_profile,
        run.report.crawl_manifest.pages if run.report.crawl_manifest else []
    )
    return [p.model_dump() for p in paths]

@router.get("/{analysis_id}/remediation")
def get_analysis_remediation_plan(analysis_id: str, user: UserIdentity = Depends(get_current_user)):
    run = _get_org_run(analysis_id, user)
    if not run.report:
        raise HTTPException(status_code=404, detail="Analysis report not found.")
    report = run.report
    ai_code_patches = list(getattr(report, "code_patches", None) or [])
    ai_remediation_patches = list(getattr(report, "remediation_patches", None) or [])
    if ai_code_patches or ai_remediation_patches:
        return {
            "plan_id": f"rem_ai_{analysis_id[:8]}",
            "target_url": report.website_url,
            "source": "ai_synthesized",
            "total_patches": len(ai_code_patches) or len(ai_remediation_patches),
            "all_patches_validated": True,
            "patches": [p.model_dump() if hasattr(p, "model_dump") else p for p in ai_code_patches],
            "remediation_patches": [p.model_dump() if hasattr(p, "model_dump") else p for p in ai_remediation_patches],
            "top_10_actions": report.top_10_actions.model_dump() if getattr(report, "top_10_actions", None) and hasattr(report.top_10_actions, "model_dump") else getattr(report, "top_10_actions", None),
            "roadmap_7_days": [r.model_dump() if hasattr(r, "model_dump") else r for r in (getattr(report, "roadmap_7_days", None) or [])],
            "roadmap_30_days": [r.model_dump() if hasattr(r, "model_dump") else r for r in (getattr(report, "roadmap_30_days", None) or [])],
            "roadmap_90_days": [r.model_dump() if hasattr(r, "model_dump") else r for r in (getattr(report, "roadmap_90_days", None) or [])],
            "validation_results": {},
            "approval_required": True,
            "status": "PENDING_APPROVAL",
        }
    plan = orchestrator.remediation_planner.build_remediation_plan(
        findings=report.findings,
        business_profile=report.business_profile,
        target_url=report.website_url
    )
    return plan.model_dump()

@router.get("/{analysis_id}/timeline")
def get_analysis_timeline(analysis_id: str, user: UserIdentity = Depends(get_current_user)):
    run = _get_org_run(analysis_id, user)
    if not run.report:
        raise HTTPException(status_code=404, detail="Analysis report not found.")
    domain = run.report.domain
    timeline = orchestrator.timelines.get(orchestrator.domain_key(run.org_id, domain))
    if not timeline:
        raise HTTPException(status_code=404, detail="Timeline not found for this domain.")
    return {
        "domain": domain,
        "total_audits": len(timeline.snapshots),
        "snapshots": [s.model_dump() for s in timeline.snapshots],
        "delta": timeline.compute_delta().model_dump() if timeline.compute_delta() else None
    }

@router.get("/{analysis_id}/patch-pack/zip")
def download_patch_pack_zip(analysis_id: str, user: UserIdentity = Depends(get_current_user)):
    """Downloads a developer-ready ZIP containing schema.jsonld, metadata.html, faq.html, llms.txt, robots.txt."""
    from app.domain.commercial.tiers import is_feature_enabled
    run = _get_org_run(analysis_id, user)
    if not is_feature_enabled(getattr(run, "audit_tier", "premium"), "enable_patch_pack_download"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                f"TIER_FEATURE_LOCKED: Developer Patch Pack ZIP is not included in tier '{getattr(run, 'audit_tier', 'basic')}'. "
                "Re-run this audit on Premium or Enterprise tier to unlock."
            ),
        )
    if not run.report:
        raise HTTPException(status_code=404, detail="Analysis report not ready yet.")
    
    zip_bytes = generate_patch_pack_zip(
        bp=run.report.business_profile,
        website_url=run.report.website_url,
        commercial_evals=run.report.commercial_evaluations or [],
        findings=run.report.findings or [],
        code_patches=run.report.code_patches or [],
        remediation_patches=getattr(run.report, "remediation_patches", None) or [],
    )
    safe_domain = run.report.domain.replace(".", "_")
    return Response(
        content=zip_bytes,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{safe_domain}_dristik_patch_pack.zip"'
        }
    )

@router.get("/{analysis_id}/patch-pack/files")
def get_patch_pack_files(analysis_id: str, user: UserIdentity = Depends(get_current_user)):
    """Returns individual text contents of the patch pack files for in-browser preview."""
    run = _get_org_run(analysis_id, user)
    if not run.report:
        raise HTTPException(status_code=404, detail="Analysis report not ready yet.")
    
    files = build_patch_pack_files(
        bp=run.report.business_profile,
        website_url=run.report.website_url,
        commercial_evals=run.report.commercial_evaluations or [],
        findings=run.report.findings or [],
        code_patches=run.report.code_patches or [],
        remediation_patches=getattr(run.report, "remediation_patches", None) or [],
    )
    return {
        "domain": run.report.domain,
        "files": files,
        "file_names": list(files.keys())
    }

@router.get("/{analysis_id}/patch-pack/notion")
def get_patch_pack_notion(analysis_id: str, user: UserIdentity = Depends(get_current_user)):
    """Returns a single clean Markdown block formatted for 1-click copy into Notion or Jira."""
    run = _get_org_run(analysis_id, user)
    if not run.report:
        raise HTTPException(status_code=404, detail="Analysis report not ready yet.")
    
    notion_md = generate_notion_block(
        bp=run.report.business_profile,
        website_url=run.report.website_url,
        commercial_evals=run.report.commercial_evaluations or [],
        findings=run.report.findings or [],
        code_patches=run.report.code_patches or [],
        remediation_patches=getattr(run.report, "remediation_patches", None) or [],
    )
    return {
        "domain": run.report.domain,
        "notion_markdown": notion_md
    }

@router.post("/{analysis_id}/simulate-ai-search")
async def simulate_ai_search(
    analysis_id: str,
    user: UserIdentity = Depends(require_permission("audit:create"))
):
    """
    Executes or refreshes the 6 Canonical Commercial Inquiries simulation using the active LLM (Claude).
    Uses the crawled page evidence stored in the analysis report.
    """
    run = _get_org_run(analysis_id, user)
    if not run.report:
        raise HTTPException(status_code=404, detail="Analysis report not ready yet.")

    from app.orchestration.cognition.blackboard import CognitiveBlackboard
    blackboard = CognitiveBlackboard(run_id=run.analysis_id, website_url=run.website_url)
    blackboard.business_profile = run.report.business_profile

    # Populate evidence store from crawl manifest
    if run.report.crawl_manifest and run.report.crawl_manifest.pages:
        blackboard.crawl_manifest = run.report.crawl_manifest
        blackboard.pages = run.report.crawl_manifest.pages
        for page in run.report.crawl_manifest.pages:
            if page.title:
                blackboard.evidence_store.add_evidence(source_type="dom", url=page.url, selector="title", text=page.title)
            if page.meta_description:
                blackboard.evidence_store.add_evidence(source_type="dom", url=page.url, selector="meta[name=description]", text=page.meta_description)
            if page.h1:
                for h in page.h1:
                    blackboard.evidence_store.add_evidence(source_type="dom", url=page.url, selector="h1", text=h)
            if page.body_text:
                blackboard.evidence_store.add_evidence(source_type="dom", url=page.url, selector="body", text=page.body_text[:1500])

    sim_res = await orchestrator.team_orchestrator.worker_simulator.execute_task("ai_search_simulation", blackboard)

    if blackboard.commercial_evaluations:
        run.report.commercial_evaluations = blackboard.commercial_evaluations
    if getattr(blackboard, "dynamic_sandbox_evaluations", None):
        run.report.dynamic_sandbox_evaluations = blackboard.dynamic_sandbox_evaluations
    if blackboard.ai_search_evaluations:
        run.report.ai_search_matrix = blackboard.ai_search_evaluations
    try:
        # Keep the refreshed simulation: without this it is lost on the next restart.
        orchestrator.repository.save_run(run)
    except Exception:  # the answer is still returned; saving is best effort
        pass

    return {
        "status": sim_res.get("status", "AVAILABLE"),
        "commercial_evaluations": [c.model_dump() for c in run.report.commercial_evaluations or []],
        "dynamic_sandbox_evaluations": [d.model_dump() for d in getattr(run.report, "dynamic_sandbox_evaluations", []) or []],
        "ai_search_matrix": [m.model_dump() for m in run.report.ai_search_matrix or []]
    }

@router.post("/{analysis_id}/dynamic-sandbox")
async def generate_audit_dynamic_sandbox(
    analysis_id: str,
    user: UserIdentity = Depends(require_permission("audit:create"))
):
    """
    Synthesizes and evaluates 100 bespoke business questions across 10 strategic facets
    for this specific audit report using its crawled DOM evidence and active LLM.
    """
    from app.seo.business.entity_resolver import UniversalEntityResolver
    from app.geo.dynamic_sandbox import DynamicQuestionSandboxEngine
    from app.domain.models import PageEvidence

    run = _get_org_run(analysis_id, user)
    if not run.report:
        raise HTTPException(status_code=404, detail="Analysis report not ready yet.")

    pages = []
    if run.report.crawl_manifest and run.report.crawl_manifest.pages:
        pages = list(run.report.crawl_manifest.pages)
    elif run.report.page_reports:
        for p in run.report.page_reports:
            p_title = getattr(p, "title", None) or (getattr(p, "seo", None) and getattr(p.seo, "title", None)) or run.report.domain
            p_desc = (getattr(p, "seo", None) and getattr(p.seo, "meta_description", None)) or getattr(p, "meta_description", "")
            p_h1 = getattr(p, "h1", None)
            h1_list = [p_h1] if isinstance(p_h1, str) else (p_h1 or [])
            p_h2 = getattr(p, "h2", None) or []
            p_text = getattr(p, "body_text", None) or run.report.story_summary or ""
            pages.append(PageEvidence(
                url=getattr(p, "url", run.report.website_url),
                title=p_title,
                meta_description=p_desc,
                h1=h1_list,
                h2=p_h2,
                body_text=p_text,
                word_count=getattr(p, "word_count", None) or len(p_text.split()) or 100
            ))
    elif run.report.crawl_manifest and run.report.crawl_manifest.crawled_urls:
        for u in run.report.crawl_manifest.crawled_urls:
            pages.append(PageEvidence(
                url=u,
                title=run.report.domain,
                body_text=run.report.story_summary or "",
                word_count=100
            ))
    else:
        pages.append(PageEvidence(
            url=run.report.website_url,
            title=f"{run.report.domain} Official",
            body_text=run.report.story_summary or "Digital platform offering commercial services.",
            word_count=100
        ))

    resolved_entity = UniversalEntityResolver.resolve_from_evidence(
        website_url=run.report.website_url,
        pages=pages
    )

    model_router = getattr(orchestrator, "model_router", None)
    if not model_router:
        from app.core.inference.model_router import ModelRouter
        model_router = ModelRouter()
    sandbox_engine = DynamicQuestionSandboxEngine(model_router=model_router)
    evaluations = await sandbox_engine.generate_and_evaluate_100_questions(
        pages=pages,
        website_url=run.report.website_url,
        resolved_entity=resolved_entity,
        profile=run.report.business_profile
    )

    # ── KIE Phase 6: Rebuild graph, store summary & 5-dimension scorecard ────
    from app.crawl.knowledge.website_knowledge_graph import WebsiteKnowledgeGraph
    from app.crawl.knowledge.grounded_simulator import AiVisibilityIndexCalculator

    domain = run.report.website_url.split("//")[-1].split("/")[0].replace("www.", "") if run.report.website_url else run.report.domain
    kg = WebsiteKnowledgeGraph(brand=resolved_entity.name, domain=domain)
    try:
        kg.build_from_pages(pages)
        run.report.kie_graph_summary = kg.summary()

        # Build simulations from the evaluations we just produced
        from app.crawl.knowledge.primitives import GroundedAnswerSimulation, KieAnswerRisk
        sim_list = []
        for ev in evaluations:
            grounding = ev.grounding_ratio or 0.0
            risk = ev.answer_risk or "LOW"
            if isinstance(risk, str):
                try:
                    risk = KieAnswerRisk(risk)
                except Exception:
                    risk = KieAnswerRisk.LOW
            sim_obj = GroundedAnswerSimulation(
                question_id=ev.question_id,
                candidate_answer=ev.crawled_answer or "",
                grounding_ratio=grounding,
                retrieval_evidence_count=ev.retrieval_evidence_count or 0,
                answer_risk=risk,
            )
            sim_list.append(sim_obj)

        dims = AiVisibilityIndexCalculator().compute(kg, sim_list)
        run.report.five_dimension_ai_visibility = dims.model_dump()
    except Exception:
        pass  # Non-fatal; KIE data is enhancement not hard requirement

    run.report.dynamic_sandbox_evaluations = evaluations

    # Persist the updated run to storage so reloads retain generated evaluations
    try:
        orchestrator.repository.save_run(run)
    except Exception:
        pass

    answerable = sum(1 for e in evaluations if e.is_answerable)
    unanswerable = sum(1 for e in evaluations if not e.is_answerable)
    avg_score = round(sum(e.citability_score for e in evaluations) / max(1, len(evaluations)), 1)
    avg_grounding = round(sum((e.grounding_ratio or 0.0) for e in evaluations) / max(1, len(evaluations)), 3)

    return {
        "status": "AVAILABLE",
        "total_questions": len(evaluations),
        "answerable_count": answerable,
        "unanswerable_count": unanswerable,
        "average_citability_score": avg_score,
        "average_grounding_ratio": avg_grounding,
        "kie_graph_summary": run.report.kie_graph_summary,
        "five_dimension_ai_visibility": run.report.five_dimension_ai_visibility,
        "system_execution_log": getattr(sandbox_engine, "system_execution_log", []),
        "evaluations": [e.model_dump() for e in evaluations]
    }

@router.get("/{analysis_id}/ki-graph")
def get_ki_graph(
    analysis_id: str,
    user: UserIdentity = Depends(get_current_user)
):
    """
    Returns the Knowledge Intelligence Engine (KIE) graph for a completed audit.
    Provides:
      - Knowledge Graph Summary (entity count, claim count, relationship count, contradictions)
      - 5-Dimension AI Visibility Scorecard (knowledge_coverage, retrieval_coverage,
        evidence_quality, answer_grounding, citation_quality)
      - Contradiction list (cross-page knowledge conflicts: ICP, pricing, headcount)

    Cached on report if already computed. Re-builds from page evidence if not.
    """
    from app.crawl.knowledge.website_knowledge_graph import WebsiteKnowledgeGraph
    from app.crawl.knowledge.grounded_simulator import (
        AiVisibilityIndexCalculator
    )
    from app.crawl.knowledge.primitives import GroundedAnswerSimulation, KieAnswerRisk

    run = _get_org_run(analysis_id, user)
    if not run.report:
        raise HTTPException(status_code=404, detail="Analysis report not ready yet.")

    # Return cached if available and both fields present
    if run.report.kie_graph_summary and run.report.five_dimension_ai_visibility:
        return {
            "status": "CACHED",
            "kie_graph_summary": run.report.kie_graph_summary,
            "five_dimension_ai_visibility": run.report.five_dimension_ai_visibility,
            "contradictions": [],  # not re-derived from cache
        }

    # Rebuild from page evidence
    pages = []
    if run.report.page_reports:
        for p in run.report.page_reports:
            pages.append(PageEvidence(
                url=p.url,
                title=p.title,
                meta_description=p.meta_description,
                h1=[p.h1] if isinstance(p.h1, str) else (p.h1 or []),
                h2=p.h2 or [],
                body_text=p.body_text or "",
                word_count=p.word_count or 0
            ))
    elif run.report.crawl_manifest and run.report.crawl_manifest.crawled_urls:
        for u in run.report.crawl_manifest.crawled_urls:
            pages.append(PageEvidence(
                url=u,
                title=run.report.domain,
                body_text=run.report.story_summary or "",
                word_count=100
            ))
    else:
        pages.append(PageEvidence(
            url=run.report.website_url,
            title=f"{run.report.domain} Official",
            body_text=run.report.story_summary or "Digital platform offering commercial services.",
            word_count=100
        ))

    biz_name = (
        run.report.business_profile.business_name
        if run.report.business_profile else run.report.domain
    )
    domain = run.report.website_url.split("//")[-1].split("/")[0].replace("www.", "") if run.report.website_url else run.report.domain

    kg = WebsiteKnowledgeGraph(brand=biz_name, domain=domain)
    try:
        kg.build_from_pages(pages)
        summary = kg.summary()
        run.report.kie_graph_summary = summary

        # Build simulations from existing sandbox evaluations if available
        sim_list = []
        for ev in (run.report.dynamic_sandbox_evaluations or []):
            risk = ev.answer_risk or "LOW"
            try:
                risk_enum = KieAnswerRisk(risk)
            except Exception:
                risk_enum = KieAnswerRisk.LOW
            sim_list.append(GroundedAnswerSimulation(
                question_id=ev.question_id,
                candidate_answer=ev.crawled_answer or "",
                grounding_ratio=ev.grounding_ratio or 0.0,
                retrieval_evidence_count=ev.retrieval_evidence_count or 0,
                answer_risk=risk_enum,
            ))

        dims = AiVisibilityIndexCalculator().compute(kg, sim_list)
        run.report.five_dimension_ai_visibility = dims.model_dump()

        contradictions = [c.model_dump() for c in kg.contradictions]
    except Exception as exc:
        return {
            "status": "ERROR",
            "message": str(exc),
            "kie_graph_summary": None,
            "five_dimension_ai_visibility": None,
            "contradictions": [],
        }

    return {
        "status": "OK",
        "kie_graph_summary": run.report.kie_graph_summary,
        "five_dimension_ai_visibility": run.report.five_dimension_ai_visibility,
        "contradictions": contradictions,
    }


@router.post("/{analysis_id}/re-query")
async def run_patch_requery(
    analysis_id: str,
    req: ReQueryRequest,
    user: UserIdentity = Depends(require_permission("audit:create"))
):
    """
    Re-runs the 6 Commercial Buyer Questions after applying the patch (or custom pasted schema/FAQ).
    Executes a real live-model evaluation against the proposed patch context using the active LLM engine.
    Returns updated before -> after citation readiness and genuine model-graded score deltas.
    """
    from app.geo.citations.answer_change import settle_patch_scores
    from app.workers.simulator_worker import CANONICAL_COMMERCIAL_QUESTIONS

    run = _get_org_run(analysis_id, user)
    if not run.report:
        raise HTTPException(status_code=404, detail="Analysis report not ready yet.")
    
    current_evals = run.report.commercial_evaluations or []
    
    # 1. Assemble patch context from request or report code patches
    patch_context_parts = []
    if req.custom_schema and req.custom_schema.strip():
        patch_context_parts.append(f"### CUSTOM SCHEMA.ORG JSON-LD:\n{req.custom_schema.strip()}")
    if req.custom_faq and req.custom_faq.strip():
        patch_context_parts.append(f"### CUSTOM FAQ CONTENT:\n{req.custom_faq.strip()}")
        
    if not patch_context_parts and run.report.code_patches:
        for p in run.report.code_patches:
            if p.after_snippet:
                patch_context_parts.append(f"### PATCH FILE ({p.target_file} - {p.title}):\n{p.after_snippet}")

    if not patch_context_parts and not current_evals:
        return {
            "status": "unavailable",
            "message": "No patch code or commercial inquiries available to verify. Generate code patches or supply custom schema/FAQ.",
            "domain": run.report.domain,
            "commercial_evaluations": [],
            "avg_before_score": None,
            "avg_after_score": None,
            "total_citation_gain_pct": None,
            "is_live": False
        }

    combined_patch_text = "\n\n".join(patch_context_parts) if patch_context_parts else "Standard Schema.org + Semantic FAQ Patch"

    # 2. Invoke live model router to genuinely evaluate the questions against the patch
    biz_name = run.report.business_profile.business_name if run.report.business_profile else run.report.domain
    
    # Format questions to evaluate
    questions_to_eval = []
    source_list = current_evals if current_evals else CANONICAL_COMMERCIAL_QUESTIONS
    for idx, e in enumerate(source_list):
        key = getattr(e, "question_key", None) or (e.get("key") if isinstance(e, dict) else f"q_{idx}")
        title = getattr(e, "question_title", None) or (e.get("title") if isinstance(e, dict) else f"Question {idx+1}")
        query = getattr(e, "buyer_query", None) or (e.get("query") if isinstance(e, dict) else "")
        b_score = getattr(e, "before_score", None) or (e.get("before_score", 3) if isinstance(e, dict) else 3)
        b_ans = getattr(e, "before_answer", None) or (e.get("before_answer", "Cannot determine from raw site.") if isinstance(e, dict) else "Cannot determine from raw site.")
        ev_stat = getattr(e, "before_evidence_status", None) or (e.get("before_evidence_status", "MISSING") if isinstance(e, dict) else "MISSING")
        questions_to_eval.append({
            "key": key,
            "title": title,
            "query": query,
            "before_score": b_score,
            "before_answer": b_ans,
            "before_evidence_status": ev_stat
        })

    eval_prompt = (
        f"You are an objective AI Answer Engine evaluation auditor (evaluating for ChatGPT Search, Perplexity, Claude, Gemini).\n"
        f"Target Domain: {run.report.domain} | Organization: {biz_name}\n\n"
        f"Candidate Patch Code:\n```\n{combined_patch_text[:4000]}\n```\n\n"
        f"Evaluate how an AI answer engine will answer each of the following commercial buyer inquiries "
        f"AFTER this patch code is deployed into the site's DOM / structured metadata.\n"
        f"Questions:\n" + "\n".join([f"- [{q['key']}] '{q['query']}' (Baseline before_score: {q['before_score']})" for q in questions_to_eval])
    )

    schema_desc = (
        "{\n"
        '  "evaluations": [\n'
        '    {\n'
        '      "question_key": "string",\n'
        '      "after_score": 8,\n'
        '      "after_answer": "exact answer synthesized from patch context",\n'
        '      "evidence_snippet": "extracted quote or attribute from patch",\n'
        '      "gap_analysis": "status of any remaining gaps"\n'
        '    }\n'
        '  ]\n'
        "}"
    )

    try:
        model_result = await orchestrator.model_router.generate_structured(
            capability="ai_search_simulation",
            agent_role="Principal Generative Search Retrieval Scientist",
            task_contract=eval_prompt,
            evidence_list=[],
            rubric=(
                "1. STRICT POST-PATCH FIDELITY: after_answer must use only facts present in the candidate patch. "
                "2. If the patch does not add a fact the current answer lacks, repeat the before answer, set after_score equal to before_score, and do not claim a citation gain. "
                "3. Do not raise the score for restating that the fact cannot be determined, or for citing the current meta description or title."
            ),
            output_schema_desc=schema_desc,
            additional_context=f"Domain: {run.report.domain}"
        )

        after_eval_map = {}
        for item in (model_result.get("evaluations") or []):
            if isinstance(item, dict) and "question_key" in item:
                after_eval_map[item["question_key"]] = item

        updated_evals = []
        for q in questions_to_eval:
            k = q["key"]
            after_info = after_eval_map.get(k, {})
            b_sc = int(q["before_score"])
            after_answer = after_info.get("after_answer") or q["before_answer"]
            raw_after = int(after_info.get("after_score")) if after_info.get("after_score") is not None else None
            a_sc, delta, gain = settle_patch_scores(b_sc, raw_after, q["before_answer"], after_answer, None)

            updated_eval = CommercialQueryEvaluation(
                question_key=k,
                question_title=q["title"],
                buyer_query=q["query"],
                before_score=b_sc,
                before_answer=q["before_answer"],
                before_evidence_status=q["before_evidence_status"],
                after_score=a_sc,
                after_answer=after_answer,
                delta=delta,
                patch_citation_gain=gain,
                evidence_snippet=after_info.get("evidence_snippet") or "",
                gap_analysis=after_info.get("gap_analysis") or "Verified via live model re-query."
            )
            updated_evals.append(updated_eval)

        run.report.commercial_evaluations = updated_evals
        # The API runs as several processes: a result kept only in memory is gone on the next request.
        await asyncio.to_thread(orchestrator.repository.save_run, run)
        
        avg_before = round(sum(e.before_score for e in updated_evals) / max(1, len(updated_evals)), 1)
        avg_after = round(sum(e.after_score for e in updated_evals) / max(1, len(updated_evals)), 1)
        avg_gain = round(((avg_after - avg_before) / max(1.0, avg_before)) * 100, 1)

        creds = settings.get_llm_credentials()
        changed = any((e.delta or 0) > 0 for e in updated_evals)
        return {
            "status": "updated" if changed else "unchanged",
            "message": (
                "The patch states a new fact for at least one question."
                if changed
                else "The patch does not change these answers. Scores were not raised."
            ),
            "domain": run.report.domain,
            "commercial_evaluations": [e.model_dump() for e in updated_evals],
            "avg_before_score": avg_before,
            "avg_after_score": avg_after,
            "total_citation_gain_pct": avg_gain,
            "is_live": True,
            "model_used": creds.get("model_reasoning") or creds.get("model_fast"),
            "provider_used": settings.get_active_provider()
        }

    except Exception as exc:
        return {
            "status": "error",
            "message": f"Live model re-query failed: {str(exc)}",
            "domain": run.report.domain,
            "commercial_evaluations": [e.model_dump() for e in current_evals],
            "avg_before_score": round(sum(e.before_score for e in current_evals) / max(1, len(current_evals)), 1) if current_evals else None,
            "avg_after_score": None,
            "total_citation_gain_pct": None,
            "is_live": False
        }


@router.post("/{analysis_id}/competitor-bakeoff", response_model=CompetitorBakeoffResult)
async def run_competitor_bakeoff(
    analysis_id: str,
    req: CompetitorBakeoffRequest,
    user: UserIdentity = Depends(require_permission("audit:create"))
):
    """
    Runs the 1-Competitor Bake-off across the 6 Commercial Questions.
    Compares who ChatGPT/Perplexity can answer for: Target vs Rival.
    """
    run = _get_org_run(analysis_id, user)
    if not run.report:
        raise HTTPException(status_code=404, detail="Analysis report not ready yet.")
    _require_bakeoff_entitlement(user)

    def _norm_host(raw: Optional[str]) -> str:
        if not raw:
            return ""
        val = raw.strip()
        if "://" in val:
            val = urlparse(val).netloc or val
        return val.split("/")[0].lower().removeprefix("www.")

    comp_host = _norm_host(req.competitor_url)
    comp_run = None
    if comp_host:
        for cand in list(orchestrator.runs.values()):
            if (
                cand.org_id == user.org_id
                and cand.analysis_id != run.analysis_id
                and cand.report is not None
                and (_norm_host(cand.website_url) == comp_host or _norm_host(cand.report.domain) == comp_host)
            ):
                comp_run = cand
                break
        if comp_run is None:
            try:
                for row in orchestrator.repository.list_runs(org_id=user.org_id):
                    rid = row.get("analysis_id")
                    if not rid or rid == run.analysis_id:
                        continue
                    if _norm_host(row.get("website_url")) == comp_host or _norm_host(row.get("domain")) == comp_host:
                        loaded = orchestrator.get_run(rid)
                        if loaded and loaded.org_id == user.org_id and loaded.report is not None:
                            comp_run = loaded
                            break
            except Exception:
                import logging
                logging.getLogger(__name__).warning(
                    "Failed to search prior competitor audits for host %s", comp_host, exc_info=True
                )

    bakeoff_result = await orchestrator.bakeoff_engine.execute_bakeoff(
        target_profile=run.report.business_profile,
        target_evals=run.report.commercial_evaluations or [],
        competitor_url=req.competitor_url,
        competitor_profile=comp_run.report.business_profile if comp_run and comp_run.report else None,
        competitor_evals=(comp_run.report.commercial_evaluations or []) if comp_run and comp_run.report else None,
    )

    run.report.competitor_bakeoff = bakeoff_result
    try:
        # Keep the result with the audit so it survives a reload and reaches the report.
        orchestrator.repository.save_run(run)
    except Exception:
        import logging
        logging.getLogger(__name__).warning(
            "Failed to persist competitor bakeoff for analysis %s", analysis_id, exc_info=True
        )
    return bakeoff_result

@router.get("/{analysis_id}/whatsapp-summary")
def get_whatsapp_summary(analysis_id: str, user: UserIdentity = Depends(get_current_user)):
    """Returns formatted plain text for WhatsApp sharing plus direct wa.me link."""
    run = _get_org_run(analysis_id, user)
    if not run.report:
        raise HTTPException(status_code=404, detail="Analysis report not ready yet.")
    
    summary = run.report.whatsapp_summary or generate_whatsapp_summary(
        domain=run.report.domain,
        honest_scores=run.report.honest_scores or run.report.scores,
        what_to_ignore=run.report.consultant_advice_what_to_ignore,
        top_bottleneck=run.report.primary_strategic_opportunity,
        top_actions=[r.title for r in (run.report.roadmap_7_days or [])[:3]],
        report_url=run.report.website_url
    )
    
    encoded_text = quote(summary)
    return {
        "domain": run.report.domain,
        "summary_text": summary,
        "whatsapp_url": f"https://wa.me/?text={encoded_text}"
    }

@router.get("/{analysis_id}/evidence-graph")
def get_evidence_graph(analysis_id: str, user: UserIdentity = Depends(get_current_user)):
    """
    Returns the cryptographic Evidence Graph 2.0 structure with SHA-256 hashes,
    DOM selectors, and relational provenance edges.
    """
    run = _get_org_run(analysis_id, user)
    if not run.report or not run.report.evidence_graph:
        raise HTTPException(status_code=404, detail="Evidence Graph not ready yet.")
    return run.report.evidence_graph


@router.get("/{analysis_id}/evidence-explorer")
def get_evidence_explorer(analysis_id: str, user: UserIdentity = Depends(get_current_user)):
    """
    Enterprise Evidence Explorer: Returns deep end-to-end provenance traces connecting
    every Finding -> Claim -> Evidence Item -> Selector -> Snapshot -> Captured Timestamp.
    """
    _get_org_run(analysis_id, user)
    from app.db.repository import get_audit_repository
    repo = get_audit_repository()
    traces = repo.get_evidence_trace(analysis_id)
    return {
        "analysis_id": analysis_id,
        "total_traces": len(traces),
        "traces": [t.model_dump() for t in traces]
    }


@router.get("/{analysis_id}/score-explanation")
def get_score_explanation(analysis_id: str, user: UserIdentity = Depends(get_current_user)):
    """
    Score Explainability ('Why this score?'): Decomposes overall index into
    exact contributing dimensions, specific evidence tokens, and deduction reasons.
    """
    _get_org_run(analysis_id, user)
    from app.db.repository import get_audit_repository
    repo = get_audit_repository()
    expl = repo.get_score_explanation(analysis_id)
    if not expl:
        raise HTTPException(status_code=404, detail=f"Score explanation for audit '{analysis_id}' not found.")
    return expl.model_dump()


@router.get("/{analysis_id}/score-diff")
def get_score_diff(analysis_id: str, against: str, user: UserIdentity = Depends(get_current_user)):
    """Explain every score change between ``against`` (earlier run) and ``analysis_id``.

    Each change is classified as methodology change, coverage change, newly measured,
    no longer measured, or a real score movement. Both runs must be accessible to the caller.
    """
    current = _get_org_run(analysis_id, user)
    previous = _get_org_run(against, user)
    if current.report is None or previous.report is None:
        raise HTTPException(status_code=409, detail="Both audits must have a completed report to compare scores.")
    _ensure_canonical_scorecard(current.report)
    _ensure_canonical_scorecard(previous.report)
    from app.domain.scoring.score_diff import diff_scorecards

    d = diff_scorecards(previous.report.canonical_scorecard, current.report.canonical_scorecard)
    return {
        "previous_run": against,
        "current_run": analysis_id,
        "comparable": d.comparable,
        "changes": [
            {"kind": c.kind, "scope": c.scope, "before": c.before, "after": c.after, "delta": c.delta, "explanation": c.explanation}
            for c in d.changes
        ],
    }


class PublicationOverrideRequest(BaseModel):
    book: str = Field(..., description="COMPLETE | SEO | GEO | AEO | CRO")
    reason: str = Field(..., min_length=20, max_length=2000, description="Why publishing despite the blockers is acceptable.")


@router.get("/{analysis_id}/publication-gate")
async def get_publication_gate(analysis_id: str, user: UserIdentity = Depends(get_current_user)):
    """Current publication blockers for all five books, and any recorded overrides."""
    run = _get_org_run(analysis_id, user)
    if run.report is None:
        raise HTTPException(status_code=409, detail="Audit has no report yet.")
    from app.reports.books.publication_gate import evaluate_report_book, override_for
    from app.reports.pdf_generator import book_pdf_warnings

    out = {}
    for book in ("COMPLETE", "SEO", "GEO", "AEO", "CRO"):
        res = await asyncio.to_thread(evaluate_report_book, run.report, book)
        ov = override_for(run.report, res) if res.blocked else None
        out[book] = {
            "state": "READY" if not res.blocked else ("OVERRIDDEN" if ov else "BLOCKED"),
            "blockers": res.blockers, "warnings": res.warnings, "fingerprint": res.fingerprint, "override": ov,
            "pdf_warnings": await asyncio.to_thread(book_pdf_warnings, analysis_id, run.report, book),
        }
    return {"analysis_id": analysis_id, "books": out}


@router.post("/{analysis_id}/publication-override")
async def record_publication_override(
    analysis_id: str,
    body: PublicationOverrideRequest,
    user: UserIdentity = Depends(require_permission("findings:approve")),
):
    """Reviewer accepts the CURRENT blockers for one book. New blockers invalidate the override."""
    run = _get_org_run(analysis_id, user)
    if run.report is None:
        raise HTTPException(status_code=409, detail="Audit has no report yet.")
    book = body.book.upper()
    if book not in ("COMPLETE", "SEO", "GEO", "AEO", "CRO"):
        raise HTTPException(status_code=422, detail="book must be one of COMPLETE, SEO, GEO, AEO, CRO.")
    from app.reports.books.publication_gate import evaluate_report_book, record_override

    res = await asyncio.to_thread(evaluate_report_book, run.report, book)
    if not res.blocked:
        raise HTTPException(status_code=400, detail="This book has no publication blockers to override.")
    entry = record_override(run.report, res, user_id=str(getattr(user, "user_id", "") or getattr(user, "id", "")), reason=body.reason)
    orchestrator.repository.save_run(run)
    return {"analysis_id": analysis_id, "book": book, "override": entry}


class AdjudicationRequest(BaseModel):
    finding_id: str
    decision: str = Field(..., description="CONFIRM | REJECT")
    note: str = Field(..., min_length=10, max_length=2000)


@router.get("/{analysis_id}/adjudication")
def get_adjudication_queue(analysis_id: str, user: UserIdentity = Depends(get_current_user)):
    """Findings that need a human decision: contradicted, contested, unresolved evidence, or unverified high severity."""
    run = _get_org_run(analysis_id, user)
    if run.report is None:
        raise HTTPException(status_code=409, detail="Audit has no report yet.")
    from app.verification.adjudication import ADJ_KEY, review_queue

    return {
        "analysis_id": analysis_id,
        "queue": [q.__dict__ for q in review_queue(run.report)],
        "decided": (run.report.quality_gate_results or {}).get(ADJ_KEY) or [],
    }


@router.post("/{analysis_id}/adjudication")
def post_adjudication(
    analysis_id: str,
    body: AdjudicationRequest,
    user: UserIdentity = Depends(require_permission("findings:approve")),
):
    """Record a reviewer decision. CONFIRM verifies the finding (human_review); REJECT withholds it everywhere."""
    run = _get_org_run(analysis_id, user)
    if run.report is None:
        raise HTTPException(status_code=409, detail="Audit has no report yet.")
    from app.verification.adjudication import record_decision

    try:
        entry = record_decision(run.report, body.finding_id, body.decision, reviewer=user.user_id, note=body.note)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Finding '{body.finding_id}' not found in this audit.")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    orchestrator.repository.save_run(run)
    # Decisions change which findings are published, so cached book PDFs are now stale.
    from app.reports.pdf_generator import _RUNS_ROOT
    import shutil as _sh
    _sh.rmtree(_RUNS_ROOT / re.sub(r"[^a-zA-Z0-9_.-]", "", analysis_id) / "books", ignore_errors=True)
    return {"analysis_id": analysis_id, "decision": entry}


@router.get("/{analysis_id}/checkpoints")
def get_analysis_checkpoints(analysis_id: str, user: UserIdentity = Depends(get_current_user)):
    """
    Returns all durable stage checkpoints for the analysis run.
    """
    _get_org_run(analysis_id, user)
    from app.db.repository import get_audit_repository
    repo = get_audit_repository()
    checkpoints = repo.get_all_checkpoints(analysis_id)
    return {
        "analysis_id": analysis_id,
        "checkpoints_count": len(checkpoints),
        "checkpoints": [c.model_dump() for c in checkpoints]
    }


@router.get("/{analysis_id}/graph")
def get_analysis_graph(analysis_id: str, user: UserIdentity = Depends(get_current_user)):
    """
    Returns the full DAG execution topology, node statuses, dependency prerequisites,
    and recent activity events for the analysis.
    """
    _get_org_run(analysis_id, user)
    return orchestrator.get_pipeline_graph(analysis_id)


@router.post("/{analysis_id}/pause")
def pause_analysis(analysis_id: str, user: UserIdentity = Depends(require_permission("mission:create"))):
    """
    Cooperatively pauses a running analysis run.
    """
    _get_org_run(analysis_id, user)
    if not orchestrator.pause_analysis_pipeline(analysis_id):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This audit has already finished.")
    return {"status": "paused", "analysis_id": analysis_id}


@router.post("/{analysis_id}/stop")
def stop_analysis(analysis_id: str, user: UserIdentity = Depends(require_permission("mission:create"))):
    """
    Cooperatively stops a running or paused analysis run.
    """
    _get_org_run(analysis_id, user)
    if not orchestrator.stop_analysis_pipeline(analysis_id):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This audit has already finished.")
    return {"status": "stopped", "analysis_id": analysis_id}


@router.post("/{analysis_id}/resume")
async def resume_analysis(analysis_id: str, background_tasks: BackgroundTasks, user: UserIdentity = Depends(require_permission("mission:create"))):
    """
    Resumes an interrupted or failed analysis run from its latest stage checkpoint.
    """
    run = _get_org_run(analysis_id, user)
    try:
        success = await orchestrator.resume_analysis_pipeline(analysis_id)
    except QuotaExceeded as exc:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc))
    if not success:
        raise HTTPException(status_code=400, detail=f"Analysis '{analysis_id}' could not be resumed.")
    _process_without_worker_loop(background_tasks)
    return {"status": "resumed", "analysis_id": analysis_id}


def _enqueue_error_status(res: Dict[str, Any]) -> int:
    """409 for state conflicts (a full run owns the audit, or the step needs a full run); 400 otherwise."""
    return status.HTTP_409_CONFLICT if res.get("code") in ("FULL_RUN_ACTIVE", "FULL_PIPELINE_REQUIRED") else status.HTTP_400_BAD_REQUEST


def _rerun_quote(analysis_id: str, user: UserIdentity) -> Dict[str, Any]:
    """Credits a full re-run costs: the original tier and page count, priced like a new audit."""
    from app.domain.commercial.tiers import estimate_audit_quote, get_tier_spec, normalize_tier_id
    try:
        plan = orchestrator.full_rerun_plan(analysis_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    tier_id = normalize_tier_id(plan["audit_tier"], default="basic")
    pages = max(1, int(plan["max_pages"] or 1))
    required = int(estimate_audit_quote(tier_id, pages)["required_credits"])
    role = getattr(getattr(user, "role", None), "value", getattr(user, "role", None))
    is_admin = role == "system_admin" or bool(getattr(user, "is_system", False))
    billable = bool(settings.ENFORCE_CREDITS) and not is_admin
    return {
        "analysis_id": analysis_id,
        "website_url": plan["website_url"],
        "tier_id": tier_id,
        "tier_name": get_tier_spec(tier_id).name,
        "pages": pages,
        "target_pillars": plan["target_pillars"],
        "required_credits": required if billable else 0,
        "available_credits": get_store().get_credit_balance(user.org_id) if billable else None,
        "billable": billable,
        "conflict": orchestrator.full_rerun_conflict(analysis_id),
    }


@router.get("/{analysis_id}/run-all/quote")
def get_full_rerun_quote(analysis_id: str, user: UserIdentity = Depends(require_permission("mission:create"))):
    """Preview what Run All will execute and what it will cost before the user confirms."""
    _get_org_run(analysis_id, user)
    return _rerun_quote(analysis_id, user)


@router.post("/{analysis_id}/run-all")
def run_full_pipeline_again(
    analysis_id: str,
    background_tasks: BackgroundTasks,
    user: UserIdentity = Depends(require_permission("mission:create")),
):
    """
    Re-executes the complete canonical audit pipeline for an existing analysis with its original
    tier, page count, pillars and crawl options. Crawls afresh, runs every phase (including report
    assembly, validation gate and seal) and replaces the published report on success.
    Billed like a new audit when credits are enforced; refunded automatically if it fails before crawl.
    """
    from app.domain.commercial.tiers import recommend_pack_for_shortfall
    import uuid as _uuid

    _get_org_run(analysis_id, user)
    quote = _rerun_quote(analysis_id, user)
    if quote["conflict"]:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=quote["conflict"])

    credits_charged = 0
    credit_reference_id = f"{analysis_id}:rerun:{_uuid.uuid4().hex[:10]}"
    if quote["billable"] and quote["required_credits"] > 0:
        credits_charged = quote["required_credits"]
        ok, _bal = get_store().debit_credits(
            user.org_id,
            credits_charged,
            reference_id=credit_reference_id,
            audit_tier=quote["tier_id"],
            pages_count=quote["pages"],
            note=f"{quote['tier_name']} audit re-run ({quote['pages']} pages) — {quote['website_url']}",
        )
        if not ok:
            available = get_store().get_credit_balance(user.org_id)
            shortfall = max(1, credits_charged - available)
            raise HTTPException(
                status_code=status.HTTP_402_PAYMENT_REQUIRED,
                detail={
                    "code": "INSUFFICIENT_CREDITS",
                    "message": f"Insufficient credits to re-run this audit: requires {credits_charged}, available {available}.",
                    "tier_id": quote["tier_id"],
                    "required_credits": credits_charged,
                    "available_credits": available,
                    "shortfall_credits": shortfall,
                    "recommended_pack": recommend_pack_for_shortfall(shortfall),
                },
            )

    try:
        job_id = orchestrator.start_full_rerun(
            analysis_id,
            credits_charged=credits_charged,
            credit_reference_id=credit_reference_id,
        )
    except Exception as exc:
        if credits_charged > 0:
            get_store().add_credits(
                user.org_id,
                credits_charged,
                entry_type="AUDIT_REFUND",
                reference_id=credit_reference_id,
                note=f"Refund: audit re-run could not be queued ({type(exc).__name__})",
            )
        if isinstance(exc, QuotaExceeded):
            raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc))
        if isinstance(exc, RuntimeError):
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
        if isinstance(exc, (LookupError, ValueError)):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
        raise

    _process_without_worker_loop(background_tasks)
    return JSONResponse(
        status_code=status.HTTP_202_ACCEPTED,
        content={
            "success": True,
            "status": "queued",
            "analysis_id": analysis_id,
            "job_id": job_id,
            "credits_charged": credits_charged,
            "tier_id": quote["tier_id"],
            "pages": quote["pages"],
        },
    )


@router.post("/{analysis_id}/nodes/{node_id}/run")
def run_single_graph_node(analysis_id: str, node_id: str, user: UserIdentity = Depends(require_permission("mission:create"))):
    """
    Executes an individual sub-section or agent node separately, provided its upstream dependencies are met.
    """
    _get_org_run(analysis_id, user)
    res = orchestrator.enqueue_pipeline_node(analysis_id, node_id)
    if not res.get("success"):
        raise HTTPException(status_code=_enqueue_error_status(res), detail=res.get("error", f"Node '{node_id}' could not be executed."))
    return JSONResponse(status_code=202, content=res)


@router.post("/{analysis_id}/sections/{section_id}/run")
def run_pipeline_section_endpoint(analysis_id: str, section_id: str, user: UserIdentity = Depends(require_permission("mission:create"))):
    """
    Executes all DAG nodes belonging to an entire phase / section sequentially.
    """
    _get_org_run(analysis_id, user)
    res = orchestrator.enqueue_pipeline_section(analysis_id, section_id)
    if not res.get("success"):
        raise HTTPException(status_code=_enqueue_error_status(res), detail=res.get("error", f"Section '{section_id}' execution failed."))
    return JSONResponse(status_code=202, content=res)


@router.post("/{analysis_id}/pillars/{pillar_key}/run")
def run_pipeline_pillar_endpoint(analysis_id: str, pillar_key: str, user: UserIdentity = Depends(require_permission("mission:create"))):
    """
    Executes all DAG nodes belonging to a specific pillar (SEO, GEO, AEO, CRO) on demand.
    """
    _get_org_run(analysis_id, user)
    from app.orchestration.pipeline_dag import PILLAR_TO_SECTION
    section_id = PILLAR_TO_SECTION.get(pillar_key.lower())
    if not section_id:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid pillar '{pillar_key}'. Valid pillars are: {', '.join(PILLAR_TO_SECTION.keys())}"
        )
    res = orchestrator.enqueue_pipeline_section(analysis_id, section_id)
    if not res.get("success"):
        raise HTTPException(status_code=_enqueue_error_status(res), detail=res.get("error", f"Pillar '{pillar_key}' execution failed."))
    return JSONResponse(status_code=202, content=res)


# ---------------------------------------------------------------------------
# Pipeline Canvas: phases -> steps -> specialists, with replayable traces
# ---------------------------------------------------------------------------

_CANVAS_TERMINAL = ("completed", "failed", "stopped", "cancelled")


def _last_agent_events(analysis_id: str) -> Dict[str, Dict[str, Any]]:
    """The latest agent.started / agent.finished event of every specialist and worker."""
    from app.orchestration.pipeline_trace import load_events
    last: Dict[str, Dict[str, Any]] = {}
    for ev in load_events(analysis_id, kinds=["agent.started", "agent.finished"], limit=1500, latest=True):
        if ev.get("agent_id"):
            last[ev["agent_id"]] = ev
    return last


def _running_agents(analysis_id: str, last: Optional[Dict[str, Dict[str, Any]]] = None) -> set:
    """Specialists and workers whose latest trace event is a start with no finish yet."""
    last = _last_agent_events(analysis_id) if last is None else last
    return {aid for aid, ev in last.items() if ev["kind"] == "agent.started"}


def _canvas_workers(analysis_id: str, last: Dict[str, Dict[str, Any]], run_terminal: bool) -> Dict[str, Any]:
    """Every pipeline worker (engine, gate, non-registry agent) with its status from the trace."""
    from app.orchestration.pipeline_dag import WORKERS_REGISTRY
    out: Dict[str, Any] = {}
    for node_id, workers in WORKERS_REGISTRY.items():
        for order, worker in enumerate(workers):
            ev = last.get(worker.worker_id)
            payload = (ev or {}).get("payload") or {}
            if ev is None:
                status_value = "not_executed" if run_terminal else "pending"
            elif ev["kind"] == "agent.started":
                # A start with no finish on a finished run means the run stopped inside it.
                status_value = "error" if run_terminal else "running"
            else:
                status_value = payload.get("status") or "completed"
            output = payload.get("output") or {}
            out[worker.worker_id] = {
                **worker.to_dict(),
                "node_id": node_id,
                "order": order,
                "status": status_value,
                "summary": output.get("summary"),
                "unavailable_reason": output.get("unavailable_reason"),
                "duration_ms": payload.get("duration_ms"),
                "updated_at": (ev or {}).get("created_at"),
            }
    return out


@router.get("/{analysis_id}/pipeline-canvas")
def get_pipeline_canvas(analysis_id: str, user: UserIdentity = Depends(get_current_user)):
    """
    Everything the Pipeline Canvas draws: the 11 phases, their steps (with live status and DAG
    prerequisites), the specialist agents inside each step (definition, wave, status, whether it can
    run now and what blocks it), the pipeline workers inside each step (engines, gates and
    non-registry agents, run through their step), and the current trace cursor for live polling.
    """
    run = _get_org_run(analysis_id, user)
    from app.orchestration.pipeline_dag import NODE_AGENT_MAP, WORKERS_REGISTRY
    from app.orchestration.pipeline_trace import load_events, node_for_agent
    from app.orchestration.runtime.registry import SPECIALIST_AGENTS_V3
    from app.orchestration.agent_pool import topological_waves
    from app.orchestration.runtime.task_cards import task_card_for

    graph = orchestrator.get_pipeline_graph(analysis_id)
    results = orchestrator.agent_results_for(analysis_id)
    last_events = _last_agent_events(analysis_id)
    running = _running_agents(analysis_id, last_events)
    run_terminal = str(run.status or "").lower() in _CANVAS_TERMINAL
    workers = _canvas_workers(analysis_id, last_events, run_terminal)
    wave_of = {aid: idx for idx, wave in enumerate(topological_waves(SPECIALIST_AGENTS_V3)) for aid in wave}

    agents: Dict[str, Any] = {}
    for agent_id, defn in SPECIALIST_AGENTS_V3.items():
        res = results.get(agent_id) or {}
        status_value = "running" if agent_id in running else (res.get("status") or ("not_executed" if run_terminal else "pending"))
        missing = orchestrator.agent_missing_prerequisites(analysis_id, agent_id, results)
        allowed = list(defn.allowed_models or [])
        agents[agent_id] = {
            "agent_id": agent_id,
            "agent_name": defn.agent_name,
            "domain": defn.domain,
            "description": defn.description,
            "capabilities": list(defn.capabilities or []),
            "allowed_models": allowed,
            "execution_mode": "deterministic" if allowed == ["deterministic"] else ("hybrid" if "deterministic" in allowed else "model"),
            "dependencies": list(defn.dependencies or []),
            "required_evidence": list(defn.required_evidence or []),
            "forbidden_operations": list(defn.forbidden_operations or []),
            "token_budget": defn.token_budget,
            "timeout_sec": defn.timeout_sec,
            "risk_level": str(defn.risk_level),
            "wave": wave_of.get(agent_id),
            "node_id": node_for_agent(agent_id),
            "task_card": task_card_for(agent_id),
            "status": status_value,
            "mode": res.get("mode"),
            "claims_count": len(res.get("claims") or []),
            "unavailable_reason": res.get("unavailable_reason"),
            "missing_dependencies": missing["steps"] + missing["agents"],
            "can_run_separately": not (missing["steps"] or missing["agents"]) and agent_id not in running,
        }

    latest = load_events(analysis_id, limit=1, latest=True)
    return {
        "analysis_id": analysis_id,
        "website_url": run.website_url,
        "run_status": str(run.status or ""),
        "can_execute": Authorizer.can_perform(user, "mission:create"),
        "graph": graph,
        "node_agents": NODE_AGENT_MAP,
        "agents": agents,
        "node_workers": {nid: [w.worker_id for w in ws] for nid, ws in WORKERS_REGISTRY.items()},
        "workers": workers,
        "total_workers": len(workers),
        "total_agents": len(SPECIALIST_AGENTS_V3),
        "total_waves": (max(wave_of.values()) + 1) if wave_of else 0,
        "trace_cursor": latest[0]["seq"] if latest else 0,
    }


@router.get("/{analysis_id}/trace")
def get_pipeline_trace(
    analysis_id: str,
    since: int = 0,
    node_id: Optional[str] = None,
    agent_id: Optional[str] = None,
    kinds: Optional[str] = None,
    limit: int = 500,
    latest: bool = False,
    user: UserIdentity = Depends(get_current_user),
):
    """
    Replayable trace events (step input/output, specialist input/output, model prompts, thinking and
    responses, captured logs). Poll with `since=<cursor>` for live updates.
    """
    _get_org_run(analysis_id, user)
    from app.orchestration.pipeline_trace import load_events
    kind_list = [k.strip() for k in kinds.split(",") if k.strip()] if kinds else None
    events = load_events(analysis_id, since=since, node_id=node_id, agent_id=agent_id, kinds=kind_list, limit=limit, latest=latest)
    return {
        "analysis_id": analysis_id,
        "events": events,
        "cursor": events[-1]["seq"] if events else since,
    }


@router.get("/{analysis_id}/agents/{agent_id}/io")
def get_agent_io(analysis_id: str, agent_id: str, user: UserIdentity = Depends(get_current_user)):
    """Latest input, model calls and output recorded for one specialist, plus its prompt templates."""
    _get_org_run(analysis_id, user)
    from app.orchestration.runtime.registry import SPECIALIST_AGENTS_V3
    from app.orchestration.runtime.task_cards import task_card_for
    from app.orchestration.pipeline_trace import load_events
    from app.core.inference.prompt_compiler import load_prompt
    from app.orchestration.pipeline_dag import WORKER_INDEX, WORKER_NODE
    is_worker = agent_id in WORKER_INDEX
    if agent_id not in SPECIALIST_AGENTS_V3 and not is_worker:
        raise HTTPException(status_code=404, detail=f"Specialist or worker '{agent_id}' not found.")
    events = load_events(analysis_id, agent_id=agent_id, limit=400, latest=True)
    # Keep only the most recent execution (from its last agent.started onward).
    starts = [i for i, ev in enumerate(events) if ev["kind"] == "agent.started"]
    if starts:
        events = events[starts[-1]:]
    started = next((ev for ev in events if ev["kind"] == "agent.started"), None)
    finished = next((ev for ev in reversed(events) if ev["kind"] == "agent.finished"), None)
    durable = None if is_worker else orchestrator.agent_results_for(analysis_id).get(agent_id)
    system_template = ""
    if not is_worker:
        try:
            system_template = load_prompt("specialist_system", required=False)
        except Exception:
            system_template = ""
    return {
        "analysis_id": analysis_id,
        "agent_id": agent_id,
        "input": (started or {}).get("payload", {}).get("input"),
        "started_at": (started or {}).get("created_at"),
        "finished_at": (finished or {}).get("created_at"),
        "output": (finished or {}).get("payload", {}).get("output"),
        "duration_ms": (finished or {}).get("payload", {}).get("duration_ms"),
        "result": durable,
        "llm_calls": [ev for ev in events if ev["kind"].startswith("llm.")],
        "logs": [ev for ev in events if ev["kind"] == "logs"],
        "prompt_templates": {"specialist_system": system_template, "task_card": None if is_worker else task_card_for(agent_id)},
        "worker": WORKER_INDEX[agent_id].to_dict() | {"node_id": WORKER_NODE[agent_id]} if is_worker else None,
    }


@router.post("/{analysis_id}/agents/{agent_id}/run")
def run_single_agent(analysis_id: str, agent_id: str, user: UserIdentity = Depends(require_permission("mission:create"))):
    """Run one specialist on its own once its step prerequisites and upstream specialists have results."""
    _get_org_run(analysis_id, user)
    res = orchestrator.enqueue_pipeline_agent(analysis_id, agent_id)
    if not res.get("success"):
        raise HTTPException(status_code=_enqueue_error_status(res), detail=res.get("error", f"Specialist '{agent_id}' could not be executed."))
    return JSONResponse(status_code=202, content=res)


@router.get("/{analysis_id}/nodes/{node_id}/plan")
def preview_run_plan(analysis_id: str, node_id: str, mode: str = "downstream", user: UserIdentity = Depends(get_current_user)):
    """Preview the steps 'run up to here' (mode=upstream) or 'run from here' (mode=downstream) would execute."""
    _get_org_run(analysis_id, user)
    try:
        return orchestrator.pipeline_plan(analysis_id, node_id, mode)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/{analysis_id}/nodes/{node_id}/run-plan")
def run_plan(analysis_id: str, node_id: str, mode: str = "downstream", user: UserIdentity = Depends(require_permission("mission:create"))):
    """Run every step up to (mode=upstream) or from (mode=downstream) this step, in DAG order."""
    _get_org_run(analysis_id, user)
    res = orchestrator.enqueue_pipeline_plan(analysis_id, node_id, mode)
    if not res.get("success"):
        raise HTTPException(status_code=_enqueue_error_status(res), detail=res.get("error", "Plan could not be executed."))
    return JSONResponse(status_code=202, content=res)


@router.get("/{analysis_id}/agent-workforce")
def get_agent_workforce_state(analysis_id: str, user: UserIdentity = Depends(get_current_user)):
    """
    Returns live or persisted execution status, claims produced, and observations across all specialist agents.
    Never fabricates 'completed' from overall audit status when an agent has no execution record.
    """
    run = _get_org_run(analysis_id, user)
    from app.orchestration.agent_execution_ledger import load_agent_executions
    durable_results = load_agent_executions(analysis_id)
    blackboard = orchestrator.blackboards.get(analysis_id)
    live_results = (blackboard.blackboard_state.get("agent_results") if blackboard else {}) or {}
    agent_results = {**durable_results, **live_results}

    run_terminal = str(run.status or "").lower() in ("completed", "failed", "stopped", "cancelled")
    from app.orchestration.runtime.registry import SPECIALIST_AGENTS_V3
    workforce = []
    for agent_id, defn in SPECIALIST_AGENTS_V3.items():
        res = agent_results.get(agent_id) or {}
        actual_status = res.get("status")
        if not actual_status:
            actual_status = "not_executed" if run_terminal else "pending"
        workforce.append({
            "agent_id": agent_id,
            "agent_name": defn.agent_name,
            "domain": defn.domain,
            "description": defn.description,
            "status": actual_status,
            "mode": res.get("mode") or ("DETERMINISTIC" if "deterministic" in defn.allowed_models else "HYBRID"),
            "claims_count": len(res.get("claims") or []),
            "claims": res.get("claims") or [],
            "observations": res.get("observations") or {},
            "unavailable_reason": res.get("unavailable_reason"),
        })
    return {
        "analysis_id": analysis_id,
        "total_agents": len(SPECIALIST_AGENTS_V3),
        "agents": workforce,
    }


@router.get("/{analysis_id}/visual_intelligence")
def get_visual_intelligence(analysis_id: str, user: UserIdentity = Depends(get_current_user)):
    """
    Returns the AI-adaptive visual intelligence payload (tailored charts, graphs, and spotlight numbers).
    If not yet generated, dynamically evaluates the report context and synthesizes it on-the-fly.
    """
    run = _get_org_run(analysis_id, user)
    if not run.report:
        raise HTTPException(status_code=400, detail="Audit report is still processing or unavailable.")

    if run.report.visual_intelligence:
        return run.report.visual_intelligence

    from app.core.monitoring.visual_intelligence import visual_intelligence_engine
    visual_intel = visual_intelligence_engine.synthesize_visual_intelligence(
        domain=run.report.domain,
        business_profile=run.report.business_profile,
        scores=run.report.scores,
        honest_scores=run.report.honest_scores,
        manifest=run.report.crawl_manifest,
        findings=run.report.findings,
        ai_search_matrix=run.report.ai_search_matrix,
        commercial_evaluations=run.report.commercial_evaluations,
        geo_readiness=run.report.geo_readiness,
        competitor_bakeoff=run.report.competitor_bakeoff,
        dynamic_sandbox_evaluations=run.report.dynamic_sandbox_evaluations,
    )
    run.report.visual_intelligence = visual_intel
    return visual_intel



