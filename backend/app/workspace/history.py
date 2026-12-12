"""Compare two completed audits of one project.

Scores come from the canonical audit summary columns (the single headline source). Findings are
matched across runs by rule id, falling back to category + title, because finding ids are
regenerated every run. Both audits must belong to the caller's organization and to one of the
project's hostnames.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from app.workspace.competitive import _load_report
from app.workspace.connections import audits_for_hosts

SCORE_COLUMNS = (("score_overall", "Site health"), ("score_human", "Human experience"),
                 ("score_google", "Search engines"), ("score_ai_readiness", "AI readiness"),
                 ("score_ai_visibility", "AI visibility"))
SEVERITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}


def _finding_key(f: Dict[str, Any]) -> Tuple[str, str]:
    if f.get("rule_id"):
        return ("rule", str(f["rule_id"]))
    return ("title", f"{f.get('category')}|{(f.get('title') or '').strip().lower()}")


def _slim(f: Dict[str, Any]) -> Dict[str, Any]:
    return {"title": f.get("title") or f.get("rule_id") or "Finding", "severity": str(f.get("severity") or "").lower(),
            "category": f.get("category"), "rule_id": f.get("rule_id"),
            "affected_urls": (f.get("affected_urls") or [])[:5], "affected_count": len(f.get("affected_urls") or [])}


def _findings(report: Optional[Dict[str, Any]]) -> Dict[Tuple[str, str], Dict[str, Any]]:
    out: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for f in (report or {}).get("findings") or []:
        if str(f.get("status") or "OPEN").upper() in ("RESOLVED", "DISMISSED", "FALSE_POSITIVE"):
            continue
        out.setdefault(_finding_key(f), f)
    return out


def _sort(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return sorted(items, key=lambda f: (SEVERITY_ORDER.get(f["severity"], 9), f["title"]))


def compare(org_id: str, project: Dict[str, Any], baseline_id: str, current_id: str) -> Dict[str, Any]:
    from app.workspace.store import ProjectNotFound

    hosts = [d["hostname"] for d in project.get("domains") or []] or [project["primary_domain"]]
    rows = {r["analysis_id"]: r for r in audits_for_hosts(org_id, hosts, limit=200, project_id=project.get("project_id"))}
    for aid in (baseline_id, current_id):
        row = rows.get(aid)
        if not row:
            raise ProjectNotFound(f"Audit {aid} is not an audit of this project.")
        if str(row.get("status") or "").lower() != "completed":
            raise ValueError(f"Audit {aid} has not completed.")
    base, cur = rows[baseline_id], rows[current_id]

    scores = []
    for col, label in SCORE_COLUMNS:
        a, b = base.get(col), cur.get(col)
        scores.append({"key": col, "label": label, "baseline": a, "current": b,
                       "change": round(float(b) - float(a), 1) if a is not None and b is not None else None,
                       "status": "MEASURED" if a is not None and b is not None else "NOT_MEASURED"})

    base_report, cur_report = _load_report(org_id, baseline_id), _load_report(org_id, current_id)
    if base_report is None or cur_report is None:
        findings = {"status": "UNAVAILABLE", "reason": "A stored report could not be read.",
                    "new": [], "resolved": [], "persisting": 0}
    else:
        bf, cf = _findings(base_report), _findings(cur_report)
        new = _sort([_slim(cf[k]) for k in cf if k not in bf])
        resolved = _sort([_slim(bf[k]) for k in bf if k not in cf])
        findings = {"status": "MEASURED", "reason": None, "new": new, "resolved": resolved,
                    "persisting": len(set(bf) & set(cf)), "baseline_total": len(bf), "current_total": len(cf),
                    "match_rule": "Matched by rule id, else by category and title."}
    return {
        "project_id": project["project_id"],
        "baseline": {k: base.get(k) for k in ("analysis_id", "completed_at", "page_count", "website_url")},
        "current": {k: cur.get(k) for k in ("analysis_id", "completed_at", "page_count", "website_url")},
        "scores": scores,
        "findings": findings,
        "notes": ([] if base.get("page_count") == cur.get("page_count") else
                  [f"The audits crawled different page counts ({base.get('page_count')} vs {cur.get('page_count')}); "
                   "some changes may come from coverage, not the site."]),
    }
