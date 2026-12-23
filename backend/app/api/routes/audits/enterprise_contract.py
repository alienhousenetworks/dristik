"""
Standardized Enterprise Audit Contract, Coverage, Scorecard, Comparison,
Finding Lifecycle, and 3-Stage Publication Gate API Routes.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.domain.enums import FindingStatus
from app.domain.models import AnalysisRun, ExecutiveReport, Finding, RemediationVerificationReport
from app.domain.scoring.displayed_score import (
    compute_ttfb_summary,
    displayed_composite,
    rating_for_displayed,
)
from app.identity.deps import get_current_user, require_permission
from app.identity.authorizer import Authorizer, UserIdentity
from app.remediation.verification_loop import finding_page_urls, verification_loop_service
from app.orchestration.orchestrator import orchestrator
from app.report_finding_registry import (
    canonicalize_report_findings,
    summarize_finding_severities,
)
from app.reports.validation_gate import ValidationGate
from app.api.routes.audits.analyses import _get_org_run

logger = logging.getLogger("dristik.api.findings")

router = APIRouter(tags=["Enterprise Audit Contract"])

_RETEST_MAX_PAGES = 25
_RETEST_CONCURRENCY = 6


class FindingAssignRequest(BaseModel):
    owner: Optional[str] = Field(default=None, description="Assigned owner or team")
    responsible_role: Optional[str] = Field(default=None, description="Developer, SEO Specialist, Content Editor, Analytics Owner")
    status: Optional[str] = Field(default=None, description="Lifecycle status (e.g. TRIAGED, APPROVED, IN_PROGRESS, READY_FOR_RETEST, WONT_FIX)")
    notes: Optional[str] = None


class FindingRetestRequest(BaseModel):
    """The result always comes from our own re-check; a ``passed`` value sent by the client is ignored."""
    observed_after: Optional[str] = Field(default=None, max_length=5000, description="Your note on the state after the fix; not used as proof")


class DeliverableRequest(BaseModel):
    deliverable_type: Optional[str] = None


def _extract_crawl_urls(run: AnalysisRun) -> Dict[str, Any]:
    report = run.report
    manifest = getattr(report, "crawl_manifest", None) if report else None
    requested = [run.website_url] if getattr(run, "website_url", None) else []
    discovered: List[str] = []
    crawled: List[str] = []
    analyzed: List[str] = []
    failed: List[str] = []
    failed_detail: Dict[str, str] = {}

    if manifest:
        disc_raw = getattr(manifest, "discovered_urls", None) or []
        if isinstance(disc_raw, (list, tuple, set)):
            discovered = [str(u) for u in disc_raw if u]
        manifest_failed = getattr(manifest, "failed_urls", None)
        if isinstance(manifest_failed, dict):
            for fu, ferr in manifest_failed.items():
                fu_s = str(fu)
                if fu_s not in failed_detail:
                    failed.append(fu_s)
                    failed_detail[fu_s] = str(ferr or "Crawl request failed")
        pages = getattr(manifest, "pages", None) or []
        for p in pages:
            u = getattr(p, "url", None)
            if not u:
                continue
            u_s = str(u)
            sc = getattr(p, "status_code", 200) or 200
            page_err = getattr(p, "error", None)
            if int(sc) >= 400 or page_err:
                if u_s not in failed_detail:
                    failed.append(u_s)
                failed_detail[u_s] = str(page_err) if page_err else f"HTTP {int(sc)}"
            else:
                crawled.append(u_s)
                analyzed.append(u_s)

    if not crawled and report and getattr(report, "page_reports", None):
        for pr in report.page_reports:
            u = getattr(pr, "url", None)
            if u:
                crawled.append(str(u))
                analyzed.append(str(u))

    if not discovered:
        discovered = list(dict.fromkeys(requested + crawled + failed))

    return {
        "requested_urls": requested,
        "discovered_urls": discovered,
        "crawled_urls": crawled,
        "analyzed_urls": analyzed,
        "failed_urls": failed,
        "failed_urls_detail": failed_detail,
    }


def _first_non_empty(*values: Any) -> Optional[str]:
    for v in values:
        if isinstance(v, str) and v.strip():
            return v.strip()
    return None


def _build_connector_coverage(run: AnalysisRun, url_scope: Dict[str, Any]) -> List[Dict[str, Any]]:
    report = run.report
    crawled_cnt = len(url_scope["crawled_urls"])
    disc_cnt = max(len(url_scope["discovered_urls"]), crawled_cnt)
    failed_detail: Dict[str, str] = url_scope.get("failed_urls_detail") or {}
    manifest = getattr(report, "crawl_manifest", None) if report else None
    pages = (getattr(manifest, "pages", None) or []) if manifest else []

    dom_Snapshots = sum(
        1 for p in pages if getattr(p, "html", None) or getattr(p, "rendered_html", None) or getattr(p, "title", None)
    )
    ext_auth = getattr(report, "external_authority", None) if report else None
    gsc_connected = bool(getattr(ext_auth, "gsc_connected", False))
    ga4_connected = bool(getattr(ext_auth, "ga4_connected", False))
    crux_connected = bool(getattr(ext_auth, "crux_connected", False) or getattr(ext_auth, "pagespeed_connected", False))

    aeo_queries = (getattr(report, "ai_search_matrix", None) or []) if report else []
    comp_bakeoff = getattr(report, "competitor_bakeoff", None) if report else None
    comp_audit = getattr(report, "competitor_audit", None) if report else None
    has_competitors = bool(
        (comp_bakeoff and getattr(comp_bakeoff, "competitor_domain", None))
        or (comp_audit and getattr(comp_audit, "competitors", None))
    )

    hs = getattr(report, "honest_scores", None) if report else None
    run_status = getattr(getattr(run, "status", None), "value", getattr(run, "status", None)) or "unknown"
    run_err = _first_non_empty(getattr(run, "error_message", None), getattr(run, "error", None))

    crawl_fail_reason = (
        "; ".join(f"{u}: {err}" for u, err in list(failed_detail.items())[:3])
        if failed_detail
        else _first_non_empty(run_err, f"0 pages crawled (audit status: {run_status}).")
    )
    gsc_reason = _first_non_empty(
        getattr(ext_auth, "gsc_reason", None),
        getattr(ext_auth, "gsc_error", None),
        getattr(getattr(report, "search_console", None), "reason", None),
        "GSC OAuth property not connected for this organization.",
    )
    ga4_reason = _first_non_empty(
        getattr(ext_auth, "ga4_reason", None),
        getattr(ext_auth, "ga4_error", None),
        "GA4 OAuth property not connected for this organization.",
    )
    crux_reason = _first_non_empty(
        getattr(ext_auth, "crux_reason", None),
        getattr(ext_auth, "crux_error", None),
        getattr(ext_auth, "pagespeed_error", None),
        "No CrUX / PageSpeed field record returned (API key missing or origin below CrUX traffic threshold).",
    )
    ai_reason = _first_non_empty(
        getattr(hs, "ai_visibility_reason", None),
        getattr(getattr(report, "geo_readiness", None), "not_measured_reason", None),
        "No live AI prompt evaluations were executed in this audit run.",
    )
    comp_reason = _first_non_empty(
        getattr(comp_audit, "unavailable_reason", None),
        getattr(comp_bakeoff, "unavailable_reason", None),
        "No competitor domains were supplied or discovered for this audit.",
    )

    return [
        {
            "source": "Website crawl",
            "status": "MEASURED" if crawled_cnt > 0 else "UNAVAILABLE",
            "coverage": f"{crawled_cnt} of {disc_cnt} discovered URLs" if disc_cnt > 0 else "0 URLs",
            "notes": "Public HTML/HTTP crawl completed." if crawled_cnt > 0 else crawl_fail_reason,
            "reason": None if crawled_cnt > 0 else crawl_fail_reason,
            "failed_urls_detail": failed_detail,
        },
        {
            "source": "Rendered DOM",
            "status": "MEASURED" if dom_Snapshots > 0 else "UNAVAILABLE",
            "coverage": f"{dom_Snapshots} of {max(1, crawled_cnt)} crawled URLs" if crawled_cnt > 0 else "0 URLs",
            "notes": "DOM snapshot extraction verified." if dom_Snapshots > 0 else (crawl_fail_reason if crawled_cnt == 0 else "Crawled pages did not retain HTML/DOM content."),
            "reason": None if dom_Snapshots > 0 else (crawl_fail_reason if crawled_cnt == 0 else "Crawled pages did not retain HTML/DOM content."),
        },
        {
            "source": "Google Search Console (GSC)",
            "status": "MEASURED" if gsc_connected else "NOT_CONFIGURED",
            "coverage": "Property connected" if gsc_connected else "0 queries",
            "notes": "Verified search query & indexing telemetry." if gsc_connected else gsc_reason,
            "reason": None if gsc_connected else gsc_reason,
        },
        {
            "source": "Google Analytics 4 (GA4)",
            "status": "MEASURED" if ga4_connected else "NOT_CONFIGURED",
            "coverage": "Property connected" if ga4_connected else "0 sessions",
            "notes": "Verified session & conversion funnel telemetry." if ga4_connected else ga4_reason,
            "reason": None if ga4_connected else ga4_reason,
        },
        {
            "source": "Chrome UX Report (CrUX)",
            "status": "MEASURED" if crux_connected else "UNAVAILABLE",
            "coverage": "Origin field data" if crux_connected else "Unavailable",
            "notes": "28-day p75 field Core Web Vitals." if crux_connected else crux_reason,
            "reason": None if crux_connected else crux_reason,
        },
        {
            "source": "AI answer testing",
            "status": "MEASURED" if len(aeo_queries) > 0 else "NOT_TESTED",
            "coverage": f"{len(aeo_queries)} prompt evaluations" if aeo_queries else "0 prompts",
            "notes": "Grounded AI citation and answer synthesis." if aeo_queries else ai_reason,
            "reason": None if aeo_queries else ai_reason,
        },
        {
            "source": "Competitor research",
            "status": "MEASURED" if has_competitors else "NOT_CONFIGURED",
            "coverage": "Named competitor benchmarked" if has_competitors else "0 competitors",
            "notes": "Direct competitor bake-off observations recorded." if has_competitors else comp_reason,
            "reason": None if has_competitors else comp_reason,
        },
    ]


def _build_five_pillar_scorecard(run: AnalysisRun, url_scope: Dict[str, Any]) -> Dict[str, Any]:
    report = run.report
    crawled_cnt = len(url_scope["crawled_urls"])
    disc_cnt = max(len(url_scope["discovered_urls"]), crawled_cnt, 1)
    coverage_pct = round((crawled_cnt / disc_cnt) * 100.0, 1) if crawled_cnt > 0 else 0.0

    cat_scores = (report.scores.category_scores if report and report.scores and report.scores.category_scores else {}) or {}

    def _cat_val(*keys: str) -> Optional[float]:
        vals = []
        for k in keys:
            obj = cat_scores.get(k)
            if obj and getattr(obj, "score", None) is not None and getattr(obj, "status", None) != "NOT_MEASURED":
                vals.append(float(obj.score))
        return round(sum(vals) / len(vals), 1) if vals else None

    seo_score = _cat_val("TECHNICAL_SEO", "ON_PAGE_SEO", "CONTENT_QUALITY", "INTERNAL_LINKING")
    geo_score = _cat_val("STRUCTURED_DATA", "ENTITY_AUTHORITY", "CITATION_READINESS")
    if geo_score is None and report and getattr(report, "geo_readiness", None):
        gr = getattr(report.geo_readiness, "overall_geo_score", None)
        if isinstance(gr, (int, float)):
            geo_score = round(float(gr), 1)

    aeo_queries = (getattr(report, "ai_search_matrix", None) or []) if report else []
    aeo_score: Optional[float] = None
    if aeo_queries and report and getattr(report, "honest_scores", None):
        raw_aeo = getattr(report.honest_scores, "ai_citation_score", None)
        if isinstance(raw_aeo, (int, float)):
            aeo_score = round(float(raw_aeo), 1)

    cro_score = _cat_val("UX_CONVERSION")
    if cro_score is None and report and getattr(report, "cro_audit", None):
        raw_cro = getattr(report.cro_audit, "overall_cro_score", None)
        if isinstance(raw_cro, (int, float)):
            cro_score = round(float(raw_cro), 1)

    comp_bakeoff = getattr(report, "competitor_bakeoff", None) if report else None
    comp_score: Optional[float] = None
    if comp_bakeoff and getattr(comp_bakeoff, "target_win_rate", None) is not None:
        comp_score = round(float(comp_bakeoff.target_win_rate), 1)

    findings = canonicalize_report_findings(report.findings if report else [])
    ev_total = sum(len(f.evidence_ids or f.evidence_refs or f.evidence or []) for f in findings)

    hs = getattr(report, "honest_scores", None) if report else None
    run_status = getattr(getattr(run, "status", None), "value", getattr(run, "status", None)) or "unknown"
    failed_detail: Dict[str, str] = url_scope.get("failed_urls_detail") or {}
    crawl_reason = (
        "Crawl failed: " + "; ".join(f"{u} ({e})" for u, e in list(failed_detail.items())[:2])
        if failed_detail
        else f"No pages crawled (audit status: {run_status})."
    )

    seo_missing = _first_non_empty(
        crawl_reason if crawled_cnt == 0 else None,
        getattr(hs, "google_search_reason", None),
        "SEO category scores were not produced for this audit run.",
    )
    geo_missing = _first_non_empty(
        crawl_reason if crawled_cnt == 0 else None,
        getattr(getattr(report, "geo_readiness", None), "not_measured_reason", None),
        getattr(hs, "ai_visibility_reason", None),
        "GEO readiness score was not produced for this audit run.",
    )
    aeo_missing = _first_non_empty(
        getattr(hs, "ai_visibility_reason", None),
        getattr(hs, "ai_readiness_reason", None),
        "No live AI answer test runs were recorded for this audit.",
    )
    cro_missing = _first_non_empty(
        crawl_reason if crawled_cnt == 0 else None,
        getattr(getattr(report, "cro_audit", None), "unavailable_reason", None),
        getattr(getattr(report, "cro_audit", None), "reason", None),
        "CRO pillar score was not produced for this audit run.",
    )
    comp_missing = _first_non_empty(
        getattr(comp_bakeoff, "unavailable_reason", None),
        "No competitor benchmark was run for this audit.",
    )

    pillars_spec = [
        ("SEO", 0.30, seo_score, crawled_cnt > 0, "Technical, on-page, and crawlability signals.", seo_missing),
        ("GEO", 0.25, geo_score, crawled_cnt > 0 and geo_score is not None, "Structured schema, entity disambiguation, and extractability.", geo_missing),
        ("AEO", 0.20, aeo_score, len(aeo_queries) > 0 and aeo_score is not None, "Grounded AI answer synthesis and prompt-set evaluation.", aeo_missing),
        ("CRO", 0.15, cro_score, crawled_cnt > 0 and cro_score is not None, "Journey friction, CTA clarity, and trust architecture.", cro_missing),
        ("Competitive", 0.10, comp_score, comp_score is not None, "Head-to-head buyer query bake-off against named rivals.", comp_missing),
    ]

    pillars: List[Dict[str, Any]] = []
    weighted_num = 0.0
    weighted_den = 0.0
    for name, weight, score_val, is_available, desc, missing_note in pillars_spec:
        avail_flag = 1 if (is_available and score_val is not None) else 0
        if avail_flag:
            weighted_num += weight * float(score_val)
            weighted_den += weight
            status_str = "SAMPLE_VERIFIED" if coverage_pct < 100.0 else "MEASURED"
            grade_str, rating_str = rating_for_displayed(score_val)
        else:
            status_str = "NOT_TESTED" if name in ("AEO", "SEO", "GEO", "CRO") else "NOT_CONFIGURED"
            grade_str, rating_str = "N/A", "Not Measured"

        pillars.append({
            "pillar": name,
            "weight": weight,
            "available": bool(avail_flag),
            "score": score_val if avail_flag else None,
            "grade": grade_str,
            "rating": rating_str,
            "status": status_str,
            "coverage_pct": coverage_pct if avail_flag else 0.0,
            "evidence_count": ev_total if avail_flag else 0,
            "description": desc,
            "missing_data_explanation": None if avail_flag else missing_note,
        })

    composite_score = round(weighted_num / weighted_den, 1) if weighted_den > 0 else None
    if composite_score is None and report:
        composite_score = displayed_composite(report)
    overall_grade, overall_rating = rating_for_displayed(composite_score)

    return {
        "formula": "Score = sum(w_i * s_i * a_i) / sum(w_i * a_i)",
        "overall_score": composite_score,
        "overall_grade": overall_grade,
        "overall_rating": overall_rating,
        "overall_status": "MEASURED" if composite_score is not None else "NOT_MEASURED",
        "measured_weight_coverage": round(weighted_den * 100.0, 1),
        "pillars": pillars,
    }


def _find_finding_across_runs(
    finding_id: str, user: UserIdentity, analysis_id: Optional[str] = None
) -> tuple[AnalysisRun, Finding]:
    """The finding in the given audit, else in the organisation's newest audit that has it.

    Finding ids such as "GEO-001" repeat between audits, so callers that know the audit should name it.
    """
    def pick(run: Optional[AnalysisRun]) -> Optional[Finding]:
        if run is None or run.report is None or not Authorizer.can_access_org(user, run.org_id):
            return None
        return next((f for f in run.report.findings or [] if f.finding_id == finding_id), None)

    if analysis_id:
        run = _get_org_run(analysis_id, user)
        finding = pick(run)
        if finding is not None:
            return run, finding
        raise HTTPException(status_code=404, detail=f"Finding '{finding_id}' not found.")

    repo = orchestrator.repository
    with repo._lock, contextlib.closing(repo._get_conn()) as conn:
        rows = conn.execute(
            """SELECT f.analysis_id FROM audit_findings f JOIN audits a ON a.analysis_id = f.analysis_id
               WHERE f.finding_id = ? AND a.org_id = ? ORDER BY a.created_at DESC LIMIT 10""",
            (finding_id, user.org_id),
        ).fetchall()
    stored = (orchestrator.get_run(row["analysis_id"]) for row in rows)
    unsaved = sorted(list(orchestrator.runs.values()), key=lambda r: str(r.created_at), reverse=True)
    for run in (*stored, *unsaved):
        finding = pick(run)
        if finding is not None:
            return run, finding
    raise HTTPException(status_code=404, detail=f"Finding '{finding_id}' not found.")


def _save_finding_change(run: AnalysisRun) -> None:
    """Persist a lifecycle change; without this it would only exist in one API process."""
    try:
        orchestrator.repository.save_run(run, findings=run.report.findings)
    except Exception as exc:
        logger.exception("Could not save audit %s", run.analysis_id)
        raise HTTPException(status_code=503, detail="The change could not be saved. Try again.") from exc


@router.get("/audits/{analysis_id}")
def get_canonical_audit_record(
    analysis_id: str,
    user: UserIdentity = Depends(get_current_user),
) -> Dict[str, Any]:
    """Returns the canonical Phase 0 AuditRecord for an execution."""
    run = _get_org_run(analysis_id, user)
    report = run.report
    url_scope = _extract_crawl_urls(run)
    connectors = _build_connector_coverage(run, url_scope)
    scorecard = _build_five_pillar_scorecard(run, url_scope)
    findings = canonicalize_report_findings(report.findings if report else [])
    severity_summary = summarize_finding_severities(findings)

    disc_cnt = len(url_scope["discovered_urls"])
    crawl_cnt = len(url_scope["crawled_urls"])
    audit_mode = "initial_scan" if crawl_cnt <= 1 else ("sampled_audit" if disc_cnt > crawl_cnt else "full_site_audit")

    manifest = getattr(report, "crawl_manifest", None) if report else None
    ttfb_samples = [
        float(getattr(p, "load_time_ms", None) or getattr(p, "ttfb_ms", 0.0))
        for p in ((getattr(manifest, "pages", None) or []) if manifest else [])
        if (getattr(p, "load_time_ms", None) or getattr(p, "ttfb_ms", None)) is not None
        and float(getattr(p, "load_time_ms", None) or getattr(p, "ttfb_ms", 0.0)) > 0
    ]

    canonical_scorecard_payload = None
    if report is not None:
        try:
            from app.domain.scoring.canonical_scorecard import CanonicalScorecardEngine
            canonical_scorecard_payload = CanonicalScorecardEngine.evaluate_from_report(report).model_dump(mode="json")
        except Exception:
            canonical_scorecard_payload = getattr(report, "canonical_scorecard", None)

    return {
        "audit_id": run.analysis_id,
        "target_domain": getattr(report, "domain", None) or urlparse(run.website_url).netloc.replace("www.", ""),
        "website_url": run.website_url,
        "started_at": run.created_at.isoformat() if hasattr(run.created_at, "isoformat") else str(run.created_at),
        "completed_at": run.completed_at.isoformat() if getattr(run, "completed_at", None) and hasattr(run.completed_at, "isoformat") else None,
        "audit_mode": audit_mode,
        **url_scope,
        "connected_sources": connectors,
        "ttfb_summary": compute_ttfb_summary(ttfb_samples),
        "finding_counts": severity_summary,
        "scorecard": scorecard,
        "canonical_scorecard": canonical_scorecard_payload,
        "report_version": "enterprise_v4.2",
        "narrative_mode": getattr(report, "narrative_mode", None) if report else None,
        "narrative_tier": getattr(report, "narrative_tier", None) if report else None,
        "document_narratives": (getattr(report, "document_narratives", None) or {}) if report else {},
        "chapter_narratives": (getattr(report, "chapter_narratives", None) or {}) if report else {},
        "coverage_ledger": getattr(report, "coverage_ledger", None) if report else None,
        "commercial_evaluations": [
            c.model_dump() if hasattr(c, "model_dump") else c
            for c in ((getattr(report, "commercial_evaluations", None) or []) if report else [])
        ],
        "dynamic_sandbox_evaluations": [
            d.model_dump() if hasattr(d, "model_dump") else d
            for d in ((getattr(report, "dynamic_sandbox_evaluations", None) or []) if report else [])
        ],
        "five_dimension_ai_visibility": getattr(report, "five_dimension_ai_visibility", None) if report else None,
        "kie_graph_summary": getattr(report, "kie_graph_summary", None) if report else None,
    }


@router.get("/audits/{analysis_id}/coverage")
def get_audit_coverage(
    analysis_id: str,
    user: UserIdentity = Depends(get_current_user),
) -> Dict[str, Any]:
    """Returns URL crawl scope and the 7-source connector coverage panel."""
    run = _get_org_run(analysis_id, user)
    url_scope = _extract_crawl_urls(run)
    connectors = _build_connector_coverage(run, url_scope)
    disc_cnt = max(len(url_scope["discovered_urls"]), len(url_scope["crawled_urls"]))
    crawl_cnt = len(url_scope["crawled_urls"])
    return {
        "audit_id": run.analysis_id,
        "coverage_pct": round((crawl_cnt / max(1, disc_cnt)) * 100.0, 1) if crawl_cnt > 0 else 0.0,
        "sampling_status": "SAMPLED_AUDIT" if disc_cnt > crawl_cnt else ("FULL_COVERAGE" if crawl_cnt > 0 else "NOT_TESTED"),
        **url_scope,
        "sources": connectors,
    }


@router.get("/audits/{analysis_id}/evidence")
def get_audit_evidence_manifest(
    analysis_id: str,
    user: UserIdentity = Depends(get_current_user),
) -> Dict[str, Any]:
    """Returns all canonical evidence records with provenance and content hashes."""
    run = _get_org_run(analysis_id, user)
    report = run.report
    records: List[Dict[str, Any]] = []
    seen_ids: set[str] = set()

    if report:
        ledger = getattr(report, "evidence_ledger", None) or {}
        if isinstance(ledger, dict):
            for ev_id, item in ledger.items():
                seen_ids.add(str(ev_id))
                if isinstance(item, dict):
                    records.append({
                        "evidence_id": str(ev_id),
                        "audit_id": analysis_id,
                        "source_type": item.get("source_type") or item.get("type") or "DOM",
                        "url": item.get("url"),
                        "observed_at": item.get("timestamp") or item.get("observed_at"),
                        "observation": item,
                        "status": item.get("status") or "VERIFIED",
                        "confidence": item.get("confidence", 1.0),
                        "content_hash": item.get("content_hash") or item.get("sha256"),
                        "provenance": item.get("provenance") or {"run_id": analysis_id},
                    })
        for f in (report.findings or []):
            for ev in (f.evidence or []):
                eid = str(getattr(ev, "evidence_id", "") or "")
                if not eid or eid in seen_ids:
                    continue
                seen_ids.add(eid)
                records.append({
                    "evidence_id": eid,
                    "audit_id": analysis_id,
                    "source_type": str(getattr(ev, "type", "DOM")),
                    "url": getattr(ev, "url", None),
                    "observed_at": getattr(ev, "timestamp", None),
                    "observation": {
                        "snippet": getattr(ev, "snippet", None),
                        "selector_or_header": getattr(ev, "selector_or_header", None),
                        "measured_value": getattr(ev, "measured_value", None),
                        "expected_standard": getattr(ev, "expected_standard", None),
                    },
                    "status": "VERIFIED",
                    "confidence": f.confidence,
                    "content_hash": getattr(ev, "content_hash", None) or f.provenance_hash,
                    "provenance": {"finding_id": f.finding_id, "run_id": analysis_id},
                })

    return {
        "audit_id": analysis_id,
        "total_evidence_records": len(records),
        "evidence_manifest": records,
    }


@router.get("/audits/{analysis_id}/findings")
def get_audit_canonical_findings(
    analysis_id: str,
    user: UserIdentity = Depends(get_current_user),
) -> Dict[str, Any]:
    """Returns deduplicated canonical findings registry and reconciled severity counts."""
    run = _get_org_run(analysis_id, user)
    raw_findings = (run.report.findings if run.report and run.report.findings else [])
    findings = canonicalize_report_findings(raw_findings)
    counts = summarize_finding_severities(findings)
    return {
        "audit_id": analysis_id,
        "severity_counts": counts,
        "findings": [
            {
                **f.model_dump(),
                "developer_ticket": f.to_developer_ticket(),
            }
            for f in findings
        ],
    }


@router.get("/audits/{analysis_id}/scorecard")
def get_audit_scorecard(
    analysis_id: str,
    user: UserIdentity = Depends(get_current_user),
) -> Dict[str, Any]:
    """Returns the 5-discipline transparent scorecard with coverage and availability."""
    run = _get_org_run(analysis_id, user)
    url_scope = _extract_crawl_urls(run)
    return {
        "audit_id": analysis_id,
        **_build_five_pillar_scorecard(run, url_scope),
    }


@router.get("/audits/{analysis_id}/comparison")
def get_audit_comparison(
    analysis_id: str,
    baseline_audit_id: Optional[str] = None,
    user: UserIdentity = Depends(get_current_user),
) -> Dict[str, Any]:
    """
    Compares current audit findings against a baseline audit for the same domain:
    STILL_PRESENT, RESOLVED, REAPPEARED, NEW_ISSUE.
    """
    current_run = _get_org_run(analysis_id, user)
    target_domain = (
        getattr(current_run.report, "domain", None)
        or urlparse(current_run.website_url).netloc.replace("www.", "")
    ).lower()

    baseline_run: Optional[AnalysisRun] = None
    if baseline_audit_id:
        baseline_run = _get_org_run(baseline_audit_id, user)
    else:
        # The newest earlier audit of the same site, whichever process ran it.
        earlier = [
            row["analysis_id"]
            for row in orchestrator.repository.list_run_summaries(current_run.org_id, domains=[target_domain], limit=50)
            if row["analysis_id"] != current_run.analysis_id and str(row["created_at"]) < str(current_run.created_at)
        ]
        baseline_run = next((r for r in map(orchestrator.get_run, earlier) if r is not None and r.report is not None), None)

    curr_findings = canonicalize_report_findings(current_run.report.findings if current_run.report else [])
    curr_by_key = {f.deduplication_key or f"{f.category}:{f.title.lower().strip()}": f for f in curr_findings}

    if not baseline_run or not baseline_run.report:
        return {
            "audit_id": analysis_id,
            "baseline_audit_id": None,
            "status": "NO_BASELINE_AVAILABLE",
            "summary": {
                "STILL_PRESENT": 0,
                "RESOLVED": 0,
                "REAPPEARED": 0,
                "NEW_ISSUE": len(curr_findings),
            },
            "deltas": [
                {"key": k, "finding_id": f.finding_id, "title": f.title, "state": "NEW_ISSUE"}
                for k, f in curr_by_key.items()
            ],
        }

    base_findings = canonicalize_report_findings(baseline_run.report.findings or [])
    base_by_key = {f.deduplication_key or f"{f.category}:{f.title.lower().strip()}": f for f in base_findings}

    deltas: List[Dict[str, Any]] = []
    counts = {"STILL_PRESENT": 0, "RESOLVED": 0, "REAPPEARED": 0, "NEW_ISSUE": 0}

    for k, curr_f in curr_by_key.items():
        base_f = base_by_key.get(k)
        if base_f is None:
            state = "NEW_ISSUE"
        else:
            base_status = str(getattr(base_f.status, "value", base_f.status)).upper()
            if base_status in ("VERIFIED_FIXED", "RESOLVED"):
                state = "REAPPEARED"
            else:
                state = "STILL_PRESENT"
        counts[state] += 1
        deltas.append({
            "key": k,
            "finding_id": curr_f.finding_id,
            "title": curr_f.title,
            "severity": str(getattr(curr_f.severity, "value", curr_f.severity)),
            "state": state,
        })

    for k, base_f in base_by_key.items():
        if k not in curr_by_key:
            counts["RESOLVED"] += 1
            deltas.append({
                "key": k,
                "finding_id": base_f.finding_id,
                "title": base_f.title,
                "severity": str(getattr(base_f.severity, "value", base_f.severity)),
                "state": "RESOLVED",
            })

    return {
        "audit_id": analysis_id,
        "baseline_audit_id": baseline_run.analysis_id,
        "status": "COMPARED",
        "summary": counts,
        "deltas": deltas,
    }


@router.post("/audits/{analysis_id}/reports")
def generate_audit_deliverables_manifest(
    analysis_id: str,
    payload: Optional[DeliverableRequest] = None,
    user: UserIdentity = Depends(require_permission("audit:create")),
) -> Dict[str, Any]:
    """Returns the 5 enterprise report deliverables and ticket export pack for the audit."""
    run = _get_org_run(analysis_id, user)
    if not run.report:
        raise HTTPException(status_code=404, detail="Audit report is not ready yet.")
    findings = canonicalize_report_findings(run.report.findings or [])
    tickets = [f.to_developer_ticket() for f in findings]
    checklist = [
        {
            "finding_id": f.finding_id,
            "title": f.title,
            "verification_command": f.verification_command or (t["sections"]["09_retest_procedure"][0] if t["sections"].get("09_retest_procedure") else ""),
            "expected_post_fix_result": t["sections"].get("08_acceptance_criteria", ""),
            "status": str(getattr(f.status, "value", f.status)),
        }
        for f, t in zip(findings, tickets)
    ]
    all_deliverables = {
        "master_audit_pdf": f"/api/v1/reports/{analysis_id}/audit-book?format=pdf&download=true",
        "seo_audit_pdf": f"/api/v1/reports/{analysis_id}/seo-report?format=pdf&download=true",
        "geo_audit_pdf": f"/api/v1/reports/{analysis_id}/geo-report?format=pdf&download=true",
        "aeo_audit_pdf": f"/api/v1/reports/{analysis_id}/aeo-report?format=pdf&download=true",
        "cro_audit_pdf": f"/api/v1/reports/{analysis_id}/cro-report?format=pdf&download=true",
        "executive_deck_pptx": f"/api/v1/reports/{analysis_id}/deck.pptx",
        "executive_audit_pdf": f"/api/v1/reports/{analysis_id}/audit-book?format=pdf&download=true",
        "technical_audit_workbook": f"/api/v1/reports/{analysis_id}/seo-report?format=pdf&download=true",
        "books_catalog": f"/api/v1/reports/{analysis_id}/books",
        "developer_ticket_pack_count": len(tickets),
        "verification_checklist_count": len(checklist),
        "machine_readable_audit_json": f"/api/v1/audits/{analysis_id}",
    }
    requested_type = payload.deliverable_type if payload else None
    deliverables = (
        {requested_type: all_deliverables[requested_type]}
        if requested_type and requested_type in all_deliverables
        else all_deliverables
    )
    return {
        "audit_id": analysis_id,
        "requested_deliverable_type": requested_type,
        "deliverables": deliverables,
        "developer_tickets": tickets,
        "verification_checklist": checklist,
    }


@router.get("/findings/{finding_id}")
async def get_finding_detail(
    finding_id: str,
    analysis_id: Optional[str] = None,
    user: UserIdentity = Depends(get_current_user),
) -> Dict[str, Any]:
    """Returns a single canonical finding and its 11-part developer ticket."""
    run, finding = _find_finding_across_runs(finding_id, user, analysis_id)
    evidence_view = None
    report = getattr(run, "report", None)
    if report is not None:
        try:
            from app.reports.books.data import finding_evidence_view

            evidence_view = await asyncio.to_thread(finding_evidence_view, report, finding_id)
        except Exception as exc:  # the drill-down must never block the base record
            logger.warning("evidence_view failed for %s: %s", finding_id, exc)
    return {
        "audit_id": run.analysis_id,
        "finding": finding.model_dump(),
        "developer_ticket": finding.to_developer_ticket(),
        "evidence_view": evidence_view,
    }


@router.post("/findings/{finding_id}/assign")
def assign_finding_lifecycle(
    finding_id: str,
    req: FindingAssignRequest,
    analysis_id: Optional[str] = None,
    user: UserIdentity = Depends(require_permission("findings:assign")),
) -> Dict[str, Any]:
    """
    Updates finding ownership and lifecycle state.
    Enforces hard rule: a finding cannot be marked VERIFIED_FIXED without /retest verification.
    """
    run, finding = _find_finding_across_runs(finding_id, user, analysis_id)
    if req.status:
        norm_status = req.status.strip().upper()
        if norm_status in ("VERIFIED_FIXED", "VERIFIED"):
            raise HTTPException(
                status_code=400,
                detail=f"Cannot set status to {norm_status} directly. Run a retest with /findings/{{id}}/retest.",
            )
        try:
            finding.status = FindingStatus(norm_status)
        except ValueError:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid FindingStatus '{req.status}'. Valid states: {[s.value for s in FindingStatus]}",
            )

    if req.owner:
        finding.owner = req.owner
    if req.responsible_role:
        finding.responsible_role = req.responsible_role
    if req.notes:
        finding.verification_notes = req.notes

    now_iso = datetime.now(timezone.utc).isoformat()
    history = list(finding.change_history or [])
    history.append({
        "timestamp": now_iso,
        "action": "ASSIGN_OR_TRIAGE",
        "status": finding.status.value if hasattr(finding.status, "value") else str(finding.status),
        "owner": finding.owner,
        "notes": req.notes,
    })
    finding.change_history = history
    _save_finding_change(run)
    return {
        "audit_id": run.analysis_id,
        "finding_id": finding.finding_id,
        "status": finding.status.value if hasattr(finding.status, "value") else str(finding.status),
        "owner": finding.owner,
        "responsible_role": finding.responsible_role,
        "change_history": finding.change_history,
    }


@router.post("/findings/{finding_id}/retest")
async def retest_finding_verification(
    finding_id: str,
    req: Optional[FindingRetestRequest] = None,
    analysis_id: Optional[str] = None,
    user: UserIdentity = Depends(require_permission("findings:assign")),
) -> Dict[str, Any]:
    """
    Re-checks the finding on the live pages it affects.
    Transitions status to VERIFIED_FIXED on pass or RETEST_FAILED on fail. Answers 409 and changes
    nothing when the pages cannot be reached or no automated check exists for this finding.
    """
    run, finding = await asyncio.to_thread(_find_finding_across_runs, finding_id, user, analysis_id)
    urls = finding_page_urls(finding, run.website_url)
    limit = asyncio.Semaphore(_RETEST_CONCURRENCY)

    async def check(url: str) -> RemediationVerificationReport:
        async with limit:
            # The verifier writes to the finding it is given; the stored one changes only on a real result.
            return await verification_loop_service.verify_finding(
                finding=finding.model_copy(), website_url=url, analysis_id=run.analysis_id
            )

    results = await asyncio.gather(*(check(url) for url in urls[:_RETEST_MAX_PAGES]))
    failed = next((r for r in results if r.status in ("FAILED_RECHECK", "PARTIALLY_RESOLVED")), None)
    undecided = next((r for r in results if r.status != "RESOLVED"), None)
    if failed is None and undecided is not None:
        raise HTTPException(status_code=409, detail=f"Not verified: {undecided.target_url}: {undecided.after_state}")
    if failed is None and len(urls) > _RETEST_MAX_PAGES:
        raise HTTPException(
            status_code=409,
            detail=f"Not verified: {len(urls)} pages are affected and a retest covers {_RETEST_MAX_PAGES}. Run a new audit.",
        )
    passed = failed is None
    proof = failed or results[0]

    # Read again: someone may have changed the finding while the pages were being checked.
    run, finding = await asyncio.to_thread(_find_finding_across_runs, finding_id, user, run.analysis_id)
    now_iso = datetime.now(timezone.utc).isoformat()
    finding.last_verified_at = now_iso
    finding.status = FindingStatus.VERIFIED_FIXED if passed else FindingStatus.RETEST_FAILED
    finding.resolution_status = "RESOLVED" if passed else "OPEN"
    finding.remediation_verification = proof
    finding.retest_history = [*(finding.retest_history or []), proof]
    note = req.observed_after if req else None
    finding.verification_notes = f"Retest: {proof.after_state}" + (f" Reported by the user: {note}" if note else "")

    history = list(finding.change_history or [])
    history.append({
        "timestamp": now_iso,
        "action": "RETEST_VERIFICATION",
        "passed": passed,
        "status": finding.status.value,
        "observed_after": proof.after_state,
        "reported_by_user": note,
        "checked_urls": [r.target_url for r in results],
        "verified_by": "automated_retest",
        "requested_by": user.user_id,
    })
    finding.change_history = history
    await asyncio.to_thread(_save_finding_change, run)

    return {
        "audit_id": run.analysis_id,
        "finding_id": finding.finding_id,
        "passed": passed,
        "status": finding.status.value,
        "last_verified_at": finding.last_verified_at,
        "change_history": finding.change_history,
    }


@router.get("/reports/{analysis_id}/validation")
async def get_report_validation_gates(
    analysis_id: str,
    user: UserIdentity = Depends(get_current_user),
) -> Dict[str, Any]:
    """
    Evaluates the 3-Stage Pre-Publication Quality Gate System:
    - Gate 1: Data Integrity (evidence links, finding count reconciliation, score formula)
    - Gate 2: Analytical Completeness (root cause / diagnostic gap, verification steps, scope labels)
    - Gate 3: Publication Quality (no placeholders, TOC/page structure, repairs disclosed)
    """
    run = _get_org_run(analysis_id, user)
    if not run.report:
        raise HTTPException(status_code=404, detail="Report not available for validation.")

    val_res = ValidationGate.validate_report(run.report, getattr(run.report, "crawl_manifest", None))
    qg_res = ValidationGate.evaluate_quality_gates(run.report, getattr(run.report, "crawl_manifest", None))
    gates_map = qg_res.get("gates", {})

    gate_1_passed = all(
        gates_map.get(k, {}).get("passed", True)
        for k in ("evidence_gate", "deduplication_gate", "scoring_gate", "gate_02_evidence_reference_integrity", "gate_09_score_eligibility")
    )
    gate_2_passed = all(
        gates_map.get(k, {}).get("passed", True)
        for k in ("coverage_gate", "analysis_gate", "actionability_gate", "gate_06_scope_consistency", "gate_10_recommendation_relevance")
    )
    gate_3_passed = all(
        gates_map.get(k, {}).get("passed", True)
        for k in ("consistency_gate", "reporting_gate", "rendering_gate", "gate_12_executive_summary_reconciliation")
    )

    return {
        "audit_id": analysis_id,
        "is_valid": val_res.is_valid and qg_res.get("all_passed", False),
        "certification_status": getattr(run.report, "certification_status", "NOT_CERTIFIED") or "NOT_CERTIFIED",
        "publication_status": getattr(run.report, "publication_status", "DRAFT") or "DRAFT",
        "three_stage_gates": {
            "gate_1_data_integrity": {
                "passed": gate_1_passed,
                "status": "PASS" if gate_1_passed else "FAIL",
            },
            "gate_2_analytical_completeness": {
                "passed": gate_2_passed,
                "status": "PASS" if gate_2_passed else "FAIL",
            },
            "gate_3_publication_quality": {
                "passed": gate_3_passed,
                "status": "PASS" if gate_3_passed else "FAIL",
            },
        },
        "passed_checks": val_res.passed_checks,
        "failed_checks": val_res.failed_checks,
        "failure_reasons": val_res.failure_reasons,
        "quality_gates": qg_res,
    }


@router.get("/audits/{analysis_id}/root-causes")
def get_audit_root_causes(
    analysis_id: str,
    user: UserIdentity = Depends(get_current_user),
) -> Dict[str, Any]:
    """Canonical root-cause register grouping cross-pillar impacts by root_cause_id."""
    run = _get_org_run(analysis_id, user)
    if not run.report:
        raise HTTPException(status_code=404, detail="Report not available.")

    canonical_findings = canonicalize_report_findings(run.report)
    grouped: Dict[str, Dict[str, Any]] = {}
    for f in canonical_findings:
        rc_id = getattr(f, "root_cause_id", None) or f.finding_id
        cat_str = f.category.value if hasattr(f.category, "value") else str(f.category)
        sev_str = f.severity.value if hasattr(f.severity, "value") else str(f.severity)
        entry = grouped.setdefault(
            rc_id,
            {
                "root_cause_id": rc_id,
                "title": f.title,
                "description": f.description or "",
                "primary_pillar": cat_str,
                "impacted_pillars": [],
                "severity": sev_str,
                "confidence": float(getattr(f, "confidence", 0.0) or 0.0),
                "affected_urls": [],
                "finding_ids": [],
                "impacts": [],
                "recommendation": f.recommendation or "",
                "verification_status": str(getattr(f, "verification_status", "PENDING") or "PENDING"),
            },
        )
        if cat_str not in entry["impacted_pillars"]:
            entry["impacted_pillars"].append(cat_str)
        if f.finding_id not in entry["finding_ids"]:
            entry["finding_ids"].append(f.finding_id)
        for u in (f.affected_urls or []):
            if u not in entry["affected_urls"]:
                entry["affected_urls"].append(u)
        for lc in (getattr(f, "linked_consequences", None) or []):
            if isinstance(lc, dict):
                entry["impacts"].append(lc)
                lc_cat = lc.get("category") or lc.get("discipline")
                if lc_cat and lc_cat not in entry["impacted_pillars"]:
                    entry["impacted_pillars"].append(lc_cat)

    root_causes = list(grouped.values())
    return {
        "audit_id": analysis_id,
        "total_root_causes": len(root_causes),
        "cross_pillar_count": sum(1 for rc in root_causes if len(rc["impacted_pillars"]) > 1),
        "root_causes": root_causes,
    }


@router.get("/audits/{analysis_id}/assurance")
async def get_audit_assurance(
    analysis_id: str,
    user: UserIdentity = Depends(get_current_user),
) -> Dict[str, Any]:
    """Unified enterprise audit assurance payload combining validation gates, coverage, and methodology."""
    run = _get_org_run(analysis_id, user)
    if not run.report:
        raise HTTPException(status_code=404, detail="Report not available.")

    validation = await get_report_validation_gates(analysis_id, user)
    url_scope = _extract_crawl_urls(run)
    connectors = _build_connector_coverage(run, url_scope)
    unavailable_connectors = [c["connector"] for c in connectors if c.get("status") not in ("OPERATIONAL", "VERIFIED", "CONNECTED")]

    return {
        "audit_id": analysis_id,
        "methodology_version": getattr(run.report, "methodology_version", "2026.1") or "2026.1",
        "certification_status": validation["certification_status"],
        "publication_status": validation["publication_status"],
        "is_valid": validation["is_valid"],
        "three_stage_gates": validation["three_stage_gates"],
        "passed_checks": validation["passed_checks"],
        "failed_checks": validation["failed_checks"],
        "failure_reasons": validation["failure_reasons"],
        "quality_gates": validation["quality_gates"],
        "coverage": {
            "discovered_urls": len(url_scope["discovered_urls"]),
            "crawled_urls": len(url_scope["crawled_urls"]),
            "analyzed_urls": len(url_scope["analyzed_urls"]),
            "failed_urls": len(url_scope["failed_urls"]),
        },
        "connectors": connectors,
        "unavailable_connectors": unavailable_connectors,
    }
