"""Unified Project Context Snapshot builder for Ask AI 2.0.

Reuses existing Dristik repositories (workspace registry, audit repository,
BI catalog, and live SPECIALIST_AGENTS_V3 registry) with strict (org_id, project_id)
isolation. Never fabricates missing metrics: missing data is explicitly marked
NOT_MEASURED or NOT_CONNECTED.
"""
from __future__ import annotations

import logging
import json
from collections import Counter
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from app.ask_ai.schemas import DataCoverageItem, WorkingBreakdown


logger = logging.getLogger(__name__)

def _norm_host(value: str) -> str:
    raw = (value or "").strip().lower()
    for prefix in ("https://", "http://"):
        if raw.startswith(prefix):
            raw = raw[len(prefix):]
    raw = raw.split("/", 1)[0].split(":", 1)[0]
    return raw[4:] if raw.startswith("www.") else raw


def _load_project_audits(org_id: str, project: Dict[str, Any], limit: int = 12) -> List[Dict[str, Any]]:
    """This project's recent audits, newest first, from the same store as the rest of the app.

    Reports are large, so ``raw_report_json`` is loaded only for the two newest completed audits
    (the latest result and the one it is compared with); it is None on the others.
    """
    from app.orchestration.orchestrator import orchestrator
    from app.workspace.connections import audits_for_hosts

    hosts = {_norm_host(project.get("primary_domain") or "")}
    for d in project.get("domains") or []:
        hosts.add(_norm_host(d.get("hostname") if isinstance(d, dict) else str(d)))
    hosts.discard("")

    rows = audits_for_hosts(org_id, sorted(hosts), limit=limit, project_id=project.get("project_id"))
    audits = [{**r, "raw_report_json": None} for r in rows]
    completed = [a for a in audits if str(a.get("status") or "").lower() == "completed"]
    for audit in completed[:2]:
        full = orchestrator.repository.get_run(audit["analysis_id"], org_id) or {}
        audit["raw_report_json"] = full.get("raw_report_json")
    return audits


def _safe_num(val: Any) -> Optional[float]:
    if isinstance(val, bool) or val is None:
        return None
    try:
        num = float(val)
        return round(num, 1)
    except (TypeError, ValueError):
        return None


def discover_specialist_agents(limit: int = 120) -> List[Dict[str, Any]]:
    """Discover live specialist agents from Dristik's SPECIALIST_AGENTS_V3 registry."""
    try:
        from app.orchestration.runtime.registry import SPECIALIST_AGENTS_V3
    except Exception:
        logger.warning("Specialist agent registry unavailable", exc_info=True)
        return []

    out: List[Dict[str, Any]] = []
    for aid, defn in list(SPECIALIST_AGENTS_V3.items())[:limit]:
        out.append({
            "agent_id": aid,
            "name": getattr(defn, "agent_name", aid),
            "pillar": str(getattr(defn, "domain", "") or ""),
            "capabilities": list(getattr(defn, "capabilities", None) or []),
            "dependencies": list(getattr(defn, "dependencies", None) or []),
            "allowed_models": list(getattr(defn, "allowed_models", None) or []),
            "timeout_sec": int(getattr(defn, "timeout_sec", 60) or 60),
        })
    return out


def build_project_context(org_id: str, project_id: str) -> Dict[str, Any]:
    """Build a grounded, tenant-scoped ProjectContextSnapshot."""
    from app.workspace.store import get_registry

    project = get_registry().get_project(org_id, project_id)
    audits = _load_project_audits(org_id, project, limit=12)
    completed = [a for a in audits if str(a.get("status") or "").lower() == "completed"]
    latest = completed[0] if completed else (audits[0] if audits else None)
    previous = completed[1] if len(completed) >= 2 else None

    latest_report: Dict[str, Any] = {}
    if latest and latest.get("raw_report_json"):
        try:
            latest_report = json.loads(latest["raw_report_json"])
        except Exception:
            latest_report = {}

    findings_raw = latest_report.get("findings") or []
    severity_counts: Counter[str] = Counter()
    category_counts: Counter[str] = Counter()
    top_findings: List[Dict[str, Any]] = []

    for f in findings_raw:
        if not isinstance(f, dict):
            continue
        sev = str(f.get("severity") or "MEDIUM").upper()
        cat = str(f.get("category") or "GENERAL").upper()
        severity_counts[sev] += 1
        category_counts[cat] += 1
        ev_refs = list(f.get("evidence_refs") or f.get("evidence_ids") or [])
        top_findings.append({
            "finding_id": f.get("finding_id") or "",
            "title": f.get("title") or f.get("finding") or "Untitled finding",
            "severity": sev,
            "priority": int(f.get("priority") or 5),
            "category": cat,
            "plain_english_summary": f.get("plain_english_summary") or f.get("description") or f.get("raw_observation") or "",
            "business_impact": f.get("business_impact") or "",
            "recommendation": f.get("recommendation") or f.get("recommended_solution") or "",
            "affected_urls": (f.get("affected_urls") or [])[:5],
            "evidence_count": len(ev_refs),
        })

    sev_rank = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3, "INFO": 4}
    top_findings.sort(key=lambda x: (sev_rank.get(x["severity"], 5), -x["priority"]))

    # Audit-over-audit trend series (oldest -> newest)
    trend_series: List[Dict[str, Any]] = []
    for a in reversed(completed[:10]):
        dt = (a.get("completed_at") or a.get("created_at") or "")[:10]
        trend_series.append({
            "label": dt or a["analysis_id"][:8],
            "analysis_id": a["analysis_id"],
            "overall": _safe_num(a.get("score_overall") if a.get("score_overall") is not None else a.get("overall_score")),
            "human": _safe_num(a.get("score_human")),
            "google": _safe_num(a.get("score_google")),
            "ai_readiness": _safe_num(a.get("score_ai_readiness")),
            "ai_visibility": _safe_num(a.get("score_ai_visibility")),
        })

    latest_overall = _safe_num(
        latest.get("score_overall") if latest and latest.get("score_overall") is not None else (latest.get("overall_score") if latest else None)
    )
    prev_overall = _safe_num(
        previous.get("score_overall") if previous and previous.get("score_overall") is not None else (previous.get("overall_score") if previous else None)
    )
    overall_delta = round(latest_overall - prev_overall, 1) if (latest_overall is not None and prev_overall is not None) else None

    # Working vs. Not Working breakdown
    working_well: List[str] = []
    not_working: List[str] = []
    uncertain: List[str] = []
    not_important_now: List[str] = []

    if latest_overall is not None:
        if latest_overall >= 75:
            working_well.append(f"Overall site health is strong at {latest_overall}/100.")
        elif latest_overall < 55:
            not_working.append(f"Overall site health is low at {latest_overall}/100 and needs prioritized remediation.")
    if overall_delta is not None:
        if overall_delta > 0:
            working_well.append(f"Overall score improved by +{overall_delta} points since the previous completed audit.")
        elif overall_delta < 0:
            not_working.append(f"Overall score declined by {overall_delta} points compared to the previous audit.")
    else:
        uncertain.append("Only one completed audit is available; run another audit to measure score trends over time.")

    crit_high = severity_counts.get("CRITICAL", 0) + severity_counts.get("HIGH", 0)
    if crit_high > 0:
        not_working.append(f"{crit_high} critical/high-severity findings remain open in the latest audit.")
    elif latest and findings_raw:
        working_well.append("Zero critical or high-severity blockers detected in the latest audit.")

    low_info = severity_counts.get("LOW", 0) + severity_counts.get("INFO", 0)
    if low_info > 0:
        not_important_now.append(f"{low_info} low/informational findings can be deferred until higher-impact fixes are verified.")

    cert_status = str(latest_report.get("certification_status") or "").upper()
    if cert_status == "CERTIFIED":
        working_well.append("Latest audit passed evidence certification with verified findings.")
    elif cert_status:
        uncertain.append(f"Latest audit certification status is {cert_status}; review evidence gaps before treating all claims as final.")

    # Data coverage honesty
    data_coverage: List[DataCoverageItem] = [
        DataCoverageItem(
            source="Site Audits",
            status="MEASURED" if completed else "NOT_MEASURED",
            detail=f"{len(completed)} completed audit(s), {latest.get('page_count') or 0} pages in latest run" if completed and latest else "No completed audit yet",
            last_updated=(latest.get("completed_at") or latest.get("created_at")) if latest else None,
        ),
        DataCoverageItem(
            source="Findings & Evidence Ledger",
            status="MEASURED" if findings_raw else "NOT_MEASURED",
            detail=f"{len(findings_raw)} findings, {len(latest_report.get('evidence_ledger') or {})} evidence records" if findings_raw else "No findings recorded yet",
            last_updated=(latest.get("completed_at") or latest.get("created_at")) if latest else None,
        ),
        DataCoverageItem(
            source="Historical Trend Series",
            status="MEASURED" if len(completed) >= 2 else ("PARTIAL" if len(completed) == 1 else "NOT_MEASURED"),
            detail=f"{len(completed)} historical snapshots available",
        ),
    ]

    return {
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "org_id": org_id,
        "project": {
            "project_id": project["project_id"],
            "name": project.get("name") or project.get("primary_domain"),
            "primary_domain": project.get("primary_domain"),
            "competitors": [c.get("hostname") for c in (project.get("competitors") or []) if isinstance(c, dict)],
            "markets": [f"{m.get('country')}/{m.get('device')}" for m in (project.get("markets") or []) if isinstance(m, dict)],
        },
        "audits_count": len(audits),
        "completed_audits_count": len(completed),
        "latest_audit": {
            "analysis_id": latest["analysis_id"],
            "status": latest.get("status"),
            "page_count": latest.get("page_count") or 0,
            "score_overall": latest_overall,
            "score_human": _safe_num(latest.get("score_human")),
            "score_google": _safe_num(latest.get("score_google")),
            "score_ai_readiness": _safe_num(latest.get("score_ai_readiness")),
            "score_ai_visibility": _safe_num(latest.get("score_ai_visibility")),
            "score_band": latest.get("score_band"),
            "certification_status": cert_status or None,
            "completed_at": latest.get("completed_at") or latest.get("created_at"),
            "overall_delta": overall_delta,
        } if latest else None,
        "severity_counts": dict(severity_counts),
        "category_counts": dict(category_counts),
        "top_findings": top_findings[:12],
        "trend_series": trend_series,
        "working_breakdown": WorkingBreakdown(
            working_well=working_well,
            not_working=not_working,
            uncertain=uncertain,
            not_important_now=not_important_now,
        ).model_dump(),
        "data_coverage": [c.model_dump() for c in data_coverage],
        "available_agents_count": len(discover_specialist_agents()),
    }


def compare_latest_audits(org_id: str, project_id: str) -> Dict[str, Any]:
    """Deterministic comparison of the two most recent completed audits (fixed vs persistent vs new)."""
    from app.workspace.store import get_registry

    project = get_registry().get_project(org_id, project_id)
    completed = [
        a for a in _load_project_audits(org_id, project, limit=10)
        if str(a.get("status") or "").lower() == "completed"
    ]
    if len(completed) < 2:
        return {"comparable": False, "reason": "Need at least two completed audits to compare."}

    latest, prev = completed[0], completed[1]

    def _findings_map(audit: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
        if not audit.get("raw_report_json"):
            return {}
        try:
            rep = json.loads(audit["raw_report_json"])
        except Exception:
            return {}
        out: Dict[str, Dict[str, Any]] = {}
        for f in rep.get("findings") or []:
            if not isinstance(f, dict):
                continue
            key = str(f.get("finding_id") or f.get("title") or "").strip().lower()
            if key:
                out[key] = {
                    "finding_id": f.get("finding_id") or "",
                    "title": f.get("title") or f.get("finding") or "Untitled finding",
                    "severity": str(f.get("severity") or "MEDIUM").upper(),
                }
        return out

    latest_map = _findings_map(latest)
    prev_map = _findings_map(prev)
    fixed = [prev_map[k] for k in prev_map if k not in latest_map]
    persistent = [latest_map[k] for k in latest_map if k in prev_map]
    new = [latest_map[k] for k in latest_map if k not in prev_map]

    l_score = _safe_num(latest.get("score_overall") if latest.get("score_overall") is not None else latest.get("overall_score"))
    p_score = _safe_num(prev.get("score_overall") if prev.get("score_overall") is not None else prev.get("overall_score"))
    delta = round(l_score - p_score, 1) if (l_score is not None and p_score is not None) else None

    return {
        "comparable": True,
        "latest_audit_id": latest["analysis_id"],
        "previous_audit_id": prev["analysis_id"],
        "latest_score": l_score,
        "previous_score": p_score,
        "score_delta": delta,
        "fixed": fixed,
        "persistent": persistent,
        "new": new,
    }
