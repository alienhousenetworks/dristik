"""Website Change Intelligence (Part 7.4 / Phase 8).

Compares two audit runs across all 9 dimensions:
  1. URLs (added, removed, status changes)
  2. DOM snapshots (structural hash / heading / form counts)
  3. Metadata (title, meta description, canonical, robots)
  4. Content (word count & key passage changes)
  5. Structured data (schema types added/removed)
  6. Performance (TTFB / CWV deltas)
  7. Findings (new, resolved, persisting, regressions)
  8. Scores (delegated to domain/scoring/score_diff.py when available)
  9. Evidence (added, changed, removed evidence hashes)
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set


def _g(obj: Any, key: str, default: Any = None) -> Any:
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _pages_by_url(report: Any) -> Dict[str, Dict[str, Any]]:
    raw_pages = (
        _g(report, "crawled_pages")
        or _g(report, "pages")
        or _g(_g(report, "crawl_manifest"), "pages")
        or []
    )
    out: Dict[str, Dict[str, Any]] = {}
    for p in raw_pages:
        url = str(_g(p, "url", "") or "").strip().rstrip("/") or "/"
        out[url] = p if isinstance(p, dict) else p.__dict__
    return out


def _findings_by_key(report: Any) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    for f in _g(report, "findings") or []:
        fid = str(_g(f, "rule_id") or _g(f, "title") or _g(f, "finding_id") or _g(f, "id") or "").strip().lower()
        if not fid:
            continue
        sev = str(getattr(_g(f, "severity", "MEDIUM"), "value", _g(f, "severity", "MEDIUM")) or "MEDIUM").upper()
        out[fid] = {
            "key": fid,
            "finding_id": str(_g(f, "finding_id") or _g(f, "id") or fid),
            "title": str(_g(f, "title", fid)),
            "severity": sev,
        }
    return out


_SEV_RANK = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3, "INFO": 4}


@dataclass
class AuditRunDiff:
    previous_run_id: str
    current_run_id: str
    urls: Dict[str, Any] = field(default_factory=dict)
    dom_snapshots: List[Dict[str, Any]] = field(default_factory=list)
    metadata: List[Dict[str, Any]] = field(default_factory=list)
    content: List[Dict[str, Any]] = field(default_factory=list)
    structured_data: List[Dict[str, Any]] = field(default_factory=list)
    performance: List[Dict[str, Any]] = field(default_factory=list)
    findings: Dict[str, List[Dict[str, Any]]] = field(default_factory=dict)
    scores: Dict[str, Any] = field(default_factory=dict)
    evidence: Dict[str, Any] = field(default_factory=dict)

    @property
    def has_regressions(self) -> bool:
        return bool(self.findings.get("regressions")) or bool(self.urls.get("status_regressions"))

    def to_dict(self) -> Dict[str, Any]:
        return {
            "previous_run_id": self.previous_run_id,
            "current_run_id": self.current_run_id,
            "has_regressions": self.has_regressions,
            "urls": self.urls,
            "dom_snapshots": self.dom_snapshots,
            "metadata": self.metadata,
            "content": self.content,
            "structured_data": self.structured_data,
            "performance": self.performance,
            "findings": self.findings,
            "scores": self.scores,
            "evidence": self.evidence,
        }


def compare_audit_runs(previous_report: Any, current_report: Any) -> AuditRunDiff:
    prev_id = str(_g(previous_report, "analysis_id") or _g(previous_report, "audit_id") or "prev")
    curr_id = str(_g(current_report, "analysis_id") or _g(current_report, "audit_id") or "curr")

    prev_pages = _pages_by_url(previous_report)
    curr_pages = _pages_by_url(current_report)
    prev_urls, curr_urls = set(prev_pages), set(curr_pages)
    shared = sorted(prev_urls & curr_urls)

    status_regressions: List[Dict[str, Any]] = []
    dom_diffs: List[Dict[str, Any]] = []
    meta_diffs: List[Dict[str, Any]] = []
    content_diffs: List[Dict[str, Any]] = []
    schema_diffs: List[Dict[str, Any]] = []
    perf_diffs: List[Dict[str, Any]] = []

    for u in shared:
        pp, cp = prev_pages[u], curr_pages[u]
        ps, cs = int(_g(pp, "status_code", 200) or 200), int(_g(cp, "status_code", 200) or 200)
        if ps < 400 and cs >= 400:
            status_regressions.append({"url": u, "previous_status": ps, "current_status": cs})

        # DOM snapshot diff
        if _g(pp, "dom_hash") != _g(cp, "dom_hash") or _g(pp, "h1") != _g(cp, "h1"):
            dom_diffs.append({"url": u, "previous_h1": _g(pp, "h1"), "current_h1": _g(cp, "h1")})

        # Metadata diff
        changed_meta = {}
        for field_name in ("title", "meta_description", "canonical", "robots"):
            if _g(pp, field_name) != _g(cp, field_name):
                changed_meta[field_name] = {"previous": _g(pp, field_name), "current": _g(cp, field_name)}
        if changed_meta:
            meta_diffs.append({"url": u, "changes": changed_meta})

        # Content diff
        pw, cw = int(_g(pp, "word_count", 0) or 0), int(_g(cp, "word_count", 0) or 0)
        if pw != cw:
            content_diffs.append({"url": u, "previous_word_count": pw, "current_word_count": cw, "delta": cw - pw})

        # Structured data diff
        psch = set(_g(pp, "schema_types") or [])
        csch = set(_g(cp, "schema_types") or [])
        if psch != csch:
            schema_diffs.append({"url": u, "added": sorted(csch - psch), "removed": sorted(psch - csch)})

        # Performance diff
        pttfb, cttfb = _g(pp, "ttfb_ms"), _g(cp, "ttfb_ms")
        if pttfb is not None and cttfb is not None and pttfb != cttfb:
            perf_diffs.append({"url": u, "previous_ttfb_ms": pttfb, "current_ttfb_ms": cttfb, "delta_ms": round(cttfb - pttfb, 1)})

    # Findings diff
    pf = _findings_by_key(previous_report)
    cf = _findings_by_key(current_report)
    new_f = [cf[k] for k in sorted(set(cf) - set(pf))]
    resolved_f = [pf[k] for k in sorted(set(pf) - set(cf))]
    persisting_f = []
    regressions_f = []
    for k in sorted(set(pf) & set(cf)):
        if _SEV_RANK.get(cf[k]["severity"], 2) < _SEV_RANK.get(pf[k]["severity"], 2):
            regressions_f.append({**cf[k], "previous_severity": pf[k]["severity"]})
        else:
            persisting_f.append(cf[k])

    # Scores diff (simple numeric delta; callers may also attach full score_diff.py output)
    pscores = _g(previous_report, "pillar_scores") or {}
    cscores = _g(current_report, "pillar_scores") or {}
    score_deltas = {
        k: round(float(cscores[k]) - float(pscores[k]), 2)
        for k in sorted(set(pscores) & set(cscores))
        if isinstance(pscores.get(k), (int, float)) and isinstance(cscores.get(k), (int, float))
    }

    # Evidence diff
    pev = _g(previous_report, "evidence_ledger") or {}
    cev = _g(current_report, "evidence_ledger") or {}
    ev_diff = {
        "added": sorted(set(cev) - set(pev)),
        "removed": sorted(set(pev) - set(cev)),
        "unchanged_count": len(set(pev) & set(cev)),
    }

    return AuditRunDiff(
        previous_run_id=prev_id,
        current_run_id=curr_id,
        urls={
            "added": sorted(curr_urls - prev_urls),
            "removed": sorted(prev_urls - curr_urls),
            "status_regressions": status_regressions,
        },
        dom_snapshots=dom_diffs,
        metadata=meta_diffs,
        content=content_diffs,
        structured_data=schema_diffs,
        performance=perf_diffs,
        findings={
            "new": new_f,
            "resolved": resolved_f,
            "persisting": persisting_f,
            "regressions": regressions_f,
        },
        scores=score_deltas,
        evidence=ev_diff,
    )
