"""
Dristik AI Strategic Intelligence API Routes
Exposes Competitor Discovery, Search Console Attribution, Real AI Citation Tracking,
Commercial Lead-Gen Opportunities, and Agency Multi-Client Workspaces.
"""
import asyncio
from typing import Optional, List
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field

from app.identity.access import require_analysis
from app.identity.authorizer import UserIdentity
from app.identity.deps import get_current_user, require_permission

from app.intelligence.competitive.discovery import competitor_discovery_engine, CompetitorBenchmarkMatrix
from app.intelligence.competitive.resolution.rejection_store import rejection_store
from app.intelligence.competitive.benchmark import (
    competitor_benchmark_engine,
    CompetitiveBenchmarkResult,
    CompetitorPillarScores,
)
from app.intelligence.competitive.engine import competitive_intelligence_engine
from app.intelligence.competitive.models import DristikCompetitiveReport
from app.intelligence.business.search_console import search_console_engine, SearchConsoleAttributionReport
from app.intelligence.citations.tracker import ai_citation_tracker, AiCitationTrackingDashboard
from app.geo.benchmark_runner import benchmark_runner, GeoBenchmarkReport
from app.intelligence.business.lead_gen import lead_gen_engine, CommercialOpportunity
router = APIRouter(prefix="/intelligence", tags=["Strategic Commercial Intelligence"])


def _owned_analysis(analysis_id: Optional[str], user: Optional[UserIdentity]):
    """Load a stored audit only for the organization that owns it."""
    if not analysis_id:
        return None
    if user is None:
        raise HTTPException(status_code=401, detail="Sign in to continue.")
    return require_analysis(analysis_id, user)

class AddAgencyClientRequest(BaseModel):
    client_name: str = Field(..., min_length=1, max_length=120, description="Display name of the client")
    domain: str = Field(..., min_length=3, max_length=253, description="Client's primary domain")

class CompetitorRejectionRequest(BaseModel):
    target_domain: str = Field(..., description="Target website domain")
    rejected_domain: str = Field(..., description="Competitor domain to reject and remember")

@router.get("/competitors", response_model=CompetitorBenchmarkMatrix)
async def get_competitor_benchmark(
    analysis_id: Optional[str] = None,
    website_url: Optional[str] = None,
    competitor_urls: Optional[List[str]] = Query(None),
    user: Optional[UserIdentity] = Depends(get_current_user),
):
    """
    Automated Competitor Discovery & 7-Vector Benchmark Matrix.
    Identifies peer-level competitors matching commercial scale and specialization,
    coexisting with user-supplied benchmarks and respecting domain rejections.
    """
    bp = None
    honest_scores = None
    url = website_url
    if analysis_id:
        run = _owned_analysis(analysis_id, user)
        if run and run.report:
            bp = run.report.business_profile
            honest_scores = run.report.honest_scores
            url = run.website_url or url

    if not url:
        raise HTTPException(status_code=400, detail="Either website_url or a valid analysis_id is required.")

    rejected = rejection_store.get_rejected_domains(url, org_id=user.org_id)

    return await competitor_discovery_engine.discover_and_benchmark(
        bp,
        url,
        competitor_urls=competitor_urls,
        honest_scores=honest_scores,
        rejected_domains=rejected,
    )

@router.post("/competitors/reject")
def record_competitor_rejection(
    req: CompetitorRejectionRequest,
    user: UserIdentity = Depends(require_permission("audit:create")),
):
    """Stores rejected competitor domain so it is permanently excluded from future suggestions."""
    rejection_store.record_rejection(req.target_domain, req.rejected_domain, org_id=user.org_id)
    return {
        "status": "ok",
        "target_domain": req.target_domain,
        "rejected_domain": req.rejected_domain,
        "message": f"Recorded rejection of {req.rejected_domain} for {req.target_domain}"
    }

@router.get("/competitors/rejections")
def list_competitor_rejections(
    domain: str = Query(..., description="Target domain"),
    user: UserIdentity = Depends(get_current_user),
):
    """Competitors this organisation has excluded for a site."""
    return {"domain": domain, "rejected": rejection_store.get_rejected_domains(domain, org_id=user.org_id)}


@router.delete("/competitors/rejections")
def undo_competitor_rejection(
    domain: str = Query(..., description="Target domain"),
    rejected_domain: str = Query(..., description="Competitor to allow again"),
    user: UserIdentity = Depends(require_permission("audit:create")),
):
    """Allow a previously rejected competitor to be suggested again."""
    if not rejection_store.remove_rejection(domain, rejected_domain, org_id=user.org_id):
        raise HTTPException(status_code=404, detail="That competitor is not rejected for this site.")
    return {"domain": domain, "restored": rejected_domain}


@router.get("/competitors/report", response_model=DristikCompetitiveReport)
async def get_unified_competitive_report(
    analysis_id: Optional[str] = None,
    domain: Optional[str] = None,
    competitors: Optional[List[str]] = Query(None),
    user: Optional[UserIdentity] = Depends(get_current_user),
):
    """
    Returns the evidence-backed Dristik Competitive Intelligence Report.
    Includes dynamic (X, Y) landscape coordinates, multi-type competitor classification,
    dimensional gaps, causal explainability proofs, and empirical evidence table.
    """
    bp = None
    pages = []
    evals = []
    obs = []
    resolved_domain = domain or ""

    if analysis_id:
        run = _owned_analysis(analysis_id, user)
        if run and run.report:
            # Check cached report first
            if getattr(run.report, "competitive_report", None):
                try:
                    return DristikCompetitiveReport(**run.report.competitive_report)
                except Exception:
                    pass
            bp = run.report.business_profile
            resolved_domain = run.report.domain or resolved_domain
            pages = (run.report.crawl_manifest.pages if run.report.crawl_manifest else [])
            evals = run.report.commercial_evaluations or []
            obs = getattr(run.report, "observatory_records", []) or []

    if not resolved_domain:
        raise HTTPException(status_code=400, detail="Either domain or a valid analysis_id is required.")

    # If competitors not supplied and business_profile has none, auto-discover direct peers
    active_competitors = competitors
    if not active_competitors and (not bp or not getattr(bp, "competitors", None)):
        rejected = rejection_store.get_rejected_domains(resolved_domain, org_id=user.org_id)
        disc = await competitor_discovery_engine.discover_and_benchmark(
            business_profile=bp,
            website_url=resolved_domain,
            rejected_domains=rejected,
        )
        if disc and disc.competitors:
            active_competitors = [c.domain for c in disc.competitors if c.domain != resolved_domain][:3]

    return competitive_intelligence_engine.build_competitive_report(
        target_domain=resolved_domain,
        business_profile=bp,
        target_pages=pages,
        competitor_domains=active_competitors,
        commercial_evaluations=evals,
        observatory_records=obs,
        audit_id=analysis_id,
    )

class CompetitiveBenchmarkRequest(BaseModel):
    target_domain: str = Field(..., description="Your target website domain")
    competitor_1_url: str = Field(..., description="First competitor website URL or domain")
    competitor_2_url: str = Field(..., description="Second competitor website URL or domain")
    analysis_id: Optional[str] = Field(None, description="Optional active audit run ID")

@router.post("/competitors/benchmark", response_model=CompetitiveBenchmarkResult)
async def run_live_competitor_benchmark(
    req: CompetitiveBenchmarkRequest,
    user: UserIdentity = Depends(require_permission("audit:create")),
):
    """
    Live Scrapes 2 Competitor Homepages with the identical CrawlerService pipeline.
    Calculates side-by-side 5-pillar scores, relative ranks, peer average deltas,
    and isolates empirical competitive moats and vulnerability gaps.
    """
    target_ev = None
    target_scores = None

    if req.analysis_id:
        run = _owned_analysis(req.analysis_id, user)
        if run and run.report:
            if run.report.crawl_manifest and run.report.crawl_manifest.pages:
                target_ev = run.report.crawl_manifest.pages[0]

    result = await competitor_benchmark_engine.benchmark_two_competitors(
        target_domain=req.target_domain,
        competitor_1_url=req.competitor_1_url,
        competitor_2_url=req.competitor_2_url,
        target_evidence=target_ev,
        target_scores=target_scores
    )
    return result

@router.get("/competitors/suggestions")
async def get_competitor_suggestions(
    domain: str = Query(..., description="Target domain"),
    niche: Optional[str] = Query(None, description="Industry niche"),
    analysis_id: Optional[str] = Query(None, description="Optional active audit run ID"),
    user: UserIdentity = Depends(get_current_user),
):
    """Suggests 2-3 direct competitor peers based on domain, business profile, and scale parity."""
    clean = domain.lower().replace("https://", "").replace("http://", "").split("/")[0]
    bp = None
    if analysis_id:
        run = _owned_analysis(analysis_id, user)
        if run and run.report:
            bp = run.report.business_profile

    rejected = rejection_store.get_rejected_domains(clean, org_id=user.org_id)
    disc = await competitor_discovery_engine.discover_and_benchmark(
        business_profile=bp,
        website_url=clean,
        rejected_domains=rejected,
    )

    suggestions = []
    if disc and disc.competitors:
        for c in disc.competitors:
            if c.domain != clean:
                tier_label = c.scale_tier.title() if c.scale_tier else "Direct"
                suggestions.append({
                    "domain": c.domain,
                    "brand": c.brand_name,
                    "category": f"{tier_label} Peer Studio" if c.scale_tier == "boutique" else f"{tier_label} Peer",
                    "scale_score": c.scale_score,
                })

    if len(suggestions) < 2 and disc and disc.aspirational_competitors:
        for a in disc.aspirational_competitors:
            if a.domain != clean:
                suggestions.append({
                    "domain": a.domain,
                    "brand": a.brand_name,
                    "category": "Aspirational Leader",
                    "scale_score": a.scale_score,
                })

    # Fewer than two real suggestions stays fewer than two: a fixed list of agencies is not
    # evidence of who competes with this domain.
    return {
        "target": clean,
        "suggestions": suggestions[:3],
        "status": "SUGGESTED" if suggestions else "NOT_MEASURED",
        "reason": None if suggestions else "No peers could be identified for this domain. Add competitors manually.",
    }

@router.get("/search-console", response_model=SearchConsoleAttributionReport)
async def get_search_console_attribution(
    response: Response,
    domain: Optional[str] = None,
    analysis_id: Optional[str] = None,
    user: Optional[UserIdentity] = Depends(get_current_user),
):
    """
    Google Search Console & Analytics Attribution Report.
    Connects: Technical problem -> Search visibility -> Traffic -> Conversion opportunity.
    """
    response.headers["Cache-Control"] = "no-store"
    if not domain and not analysis_id:
        raise HTTPException(status_code=400, detail="Either domain or analysis_id must be provided.")
    org_id = getattr(user, "org_id", None) if user is not None else None
    if analysis_id:
        owned = _owned_analysis(analysis_id, user)
        if owned is not None:
            org_id = getattr(owned, "org_id", None) or org_id
    return await asyncio.to_thread(
        search_console_engine.generate_search_attribution,
        domain or "",
        analysis_id,
        org_id,
    )

@router.get("/ai-citations", response_model=AiCitationTrackingDashboard)
async def get_real_ai_citations(
    domain: Optional[str] = None,
    biz_name: Optional[str] = None,
    niche: Optional[str] = None,
    analysis_id: Optional[str] = None,
    user: Optional[UserIdentity] = Depends(get_current_user),
):
    """
    Hero Real AI Citation Tracker.
    Monitors live commercial buyer queries across ChatGPT, Perplexity, Gemini, Google AI, and Claude.
    Records mention status, ranking position, cited URLs, and competitor substitution.
    """
    resolved_domain = domain
    resolved_biz_name = biz_name
    resolved_niche = niche

    if analysis_id:
        run = _owned_analysis(analysis_id, user)
        if run and run.report and run.report.business_profile:
            bp = run.report.business_profile
            resolved_domain = resolved_domain or bp.primary_domain or run.website_url
            resolved_biz_name = resolved_biz_name or bp.business_name
            resolved_niche = resolved_niche or bp.industry

    if not resolved_domain and not resolved_biz_name:
        raise HTTPException(status_code=400, detail="Target domain or business name is required for AI citation tracking.")

    return await ai_citation_tracker.track_buyer_queries(
        domain=resolved_domain or "",
        biz_name=resolved_biz_name or "",
        niche=resolved_niche or "",
        analysis_id=analysis_id
    )

@router.get("/geo-benchmark", response_model=GeoBenchmarkReport)
async def run_live_geo_benchmark(
    domain: Optional[str] = None,
    biz_name: Optional[str] = None,
    industry: Optional[str] = None,
    locale: str = "en-US",
    mode: str = "concise",
    analysis_id: Optional[str] = None,
    user: Optional[UserIdentity] = Depends(get_current_user),
):
    """
    Live AI Retrieval Benchmark (Layer 2).
    Executes standardized multi-category benchmark suites across active AI engines
    (ChatGPT, Perplexity, Gemini, Claude, Groq). Stores immutable raw responses.
    """
    resolved_domain = domain
    resolved_biz_name = biz_name
    resolved_industry = industry

    if analysis_id:
        run = _owned_analysis(analysis_id, user)
        if run and run.report and run.report.business_profile:
            bp = run.report.business_profile
            resolved_domain = resolved_domain or bp.primary_domain or run.website_url
            resolved_biz_name = resolved_biz_name or bp.business_name
            resolved_industry = resolved_industry or bp.industry

    if not resolved_domain and not resolved_biz_name:
        raise HTTPException(status_code=400, detail="Target domain or business name is required for GEO benchmark.")

    benchmark_mode = "comprehensive" if mode.lower() == "comprehensive" else "concise"
    return await benchmark_runner.execute_benchmark(
        domain=resolved_domain or "",
        brand_name=resolved_biz_name,
        industry=resolved_industry,
        locale=locale,
        mode=benchmark_mode,
    )

@router.get("/lead-gen", response_model=list[CommercialOpportunity])
def get_commercial_opportunities(
    domain: Optional[str] = None,
    biz_name: Optional[str] = None,
    niche: Optional[str] = None,
    analysis_id: Optional[str] = None,
    user: Optional[UserIdentity] = Depends(get_current_user),
):
    """
    Commercial Lead-Generation Void Detector & 1-Click Landing Page Generator.
    Identifies lucrative buyer queries that competitors cite, generating instant landing page blueprints.
    """
    resolved_domain = domain
    resolved_biz_name = biz_name
    resolved_niche = niche

    if analysis_id:
        run = _owned_analysis(analysis_id, user)
        if run and run.report and run.report.business_profile:
            bp = run.report.business_profile
            resolved_domain = resolved_domain or bp.primary_domain or run.website_url
            resolved_biz_name = resolved_biz_name or bp.business_name
            resolved_niche = resolved_niche or bp.industry

    if not resolved_domain and not resolved_biz_name:
        raise HTTPException(status_code=400, detail="Target domain or business name is required for commercial opportunity detection.")

    return lead_gen_engine.detect_commercial_opportunities(
        domain=resolved_domain or "",
        biz_name=resolved_biz_name or "",
        niche=resolved_niche or "",
        analysis_id=analysis_id
    )

def _portfolio_call(fn, *args, **kwargs):
    from app.workspace.hostnames import InvalidHostname
    from app.workspace.store import ProjectNotFound

    try:
        return fn(*args, **kwargs)
    except ProjectNotFound:
        raise HTTPException(status_code=404, detail="Client not found")
    except (InvalidHostname, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/agency")
def get_agency_workspace(user: UserIdentity = Depends(require_permission("audit:read"))):
    """Agency portfolio: one row per client project with its latest canonical score, AI visibility,
    rank visibility and open alerts (stored data only)."""
    from app.workspace import portfolio

    return _portfolio_call(portfolio.summary, user.org_id, include_archived=True)


@router.post("/agency/clients")
def add_agency_client(req: AddAgencyClientRequest, user: UserIdentity = Depends(require_permission("audit:create"))):
    """Add a client: creates a workspace project for the client's domain."""
    from app.workspace import portfolio

    return _portfolio_call(portfolio.add_client, user.org_id, name=req.client_name, domain=req.domain, actor=user.user_id)


@router.delete("/agency/clients/{client_id}")
def delete_agency_client(client_id: str, user: UserIdentity = Depends(require_permission("org:manage"))):
    """Archive a client's project. Nothing is deleted; it can be restored."""
    from app.workspace import portfolio

    _portfolio_call(portfolio.archive_client, user.org_id, client_id, user.user_id)
    return {"archived": True, "client_id": client_id}


@router.post("/agency/clients/{client_id}/restore")
def restore_agency_client(client_id: str, user: UserIdentity = Depends(require_permission("org:manage"))):
    from app.workspace import portfolio

    _portfolio_call(portfolio.restore_client, user.org_id, client_id, user.user_id)
    return {"restored": True, "client_id": client_id}
