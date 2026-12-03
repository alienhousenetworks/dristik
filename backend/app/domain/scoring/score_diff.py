"""Explain every score change between two audit runs (blueprint §2.3, item 10).

Given two sealed canonical scorecards, the diff lists each change and its cause. A
movement is never presented as an improvement or regression when the real cause is that
something became measured, stopped being measured, or the methodology changed.

Change kinds, most important first:
  METHODOLOGY_CHANGED  methodology version differs; scores are not directly comparable
  COVERAGE_CHANGED     URL coverage moved (sample vs full site, different sample size)
  NEWLY_MEASURED       capability had no score before and has one now
  NO_LONGER_MEASURED   capability had a score before and has none now
  SCORE_CHANGED        same capability measured in both runs; the value moved
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

_MEASURED = {"MEASURED", "PARTIAL"}


def _g(o: Any, k: str, d: Any = None) -> Any:
    if o is None:
        return d
    if isinstance(o, dict):
        return o.get(k, d)
    return getattr(o, k, d)


@dataclass
class ScoreChange:
    kind: str
    scope: str                 # "composite" | "SEO" | "SEO.technical_seo" | "coverage" | "methodology"
    before: Optional[float]
    after: Optional[float]
    explanation: str

    @property
    def delta(self) -> Optional[float]:
        if self.before is None or self.after is None:
            return None
        return round(self.after - self.before, 1)


@dataclass
class ScorecardDiff:
    previous_run: str
    current_run: str
    comparable: bool
    changes: List[ScoreChange] = field(default_factory=list)

    def summary(self) -> List[str]:
        return [c.explanation for c in self.changes]


def _caps(card: Any) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    for pname, p in (_g(card, "pillars", {}) or {}).items():
        for c in _g(p, "capabilities", []) or []:
            out[f"{pname}.{_g(c, 'capability_id')}"] = {
                "status": str(_g(c, "status", "") or "").upper(),
                "score": _g(c, "measured_score"),
                "note": str(_g(c, "note", "") or ""),
            }
    return out


def _measured(c: Optional[Dict[str, Any]]) -> bool:
    return bool(c) and c["status"] in _MEASURED and c["score"] is not None


def diff_scorecards(previous: Any, current: Any, *, min_delta: float = 0.1) -> ScorecardDiff:
    prev_m = str(_g(previous, "methodology_version", "") or "")
    cur_m = str(_g(current, "methodology_version", "") or "")
    comparable = prev_m == cur_m
    d = ScorecardDiff(
        previous_run=str(_g(previous, "audit_run_id", "")),
        current_run=str(_g(current, "audit_run_id", "")),
        comparable=comparable,
    )
    if not comparable:
        d.changes.append(ScoreChange(
            "METHODOLOGY_CHANGED", "methodology", None, None,
            f"Scoring methodology changed ({prev_m or 'unknown'} → {cur_m or 'unknown'}); "
            "score differences below are partly or wholly caused by the method, not the site.",
        ))

    pc, cc = _g(previous, "crawl_coverage", {}) or {}, _g(current, "crawl_coverage", {}) or {}
    p_cov, c_cov = _g(pc, "coverage_pct"), _g(cc, "coverage_pct")
    p_n, c_n = _g(pc, "inspected_urls") or _g(pc, "crawled_urls"), _g(cc, "inspected_urls") or _g(cc, "crawled_urls")
    if (p_cov, p_n) != (c_cov, c_n):
        d.changes.append(ScoreChange(
            "COVERAGE_CHANGED", "coverage", p_cov, c_cov,
            f"URL coverage changed from {p_n} URLs ({p_cov}%) to {c_n} URLs ({c_cov}%); "
            "sampled scores describe different page sets.",
        ))

    pcaps, ccaps = _caps(previous), _caps(current)
    for key in sorted(set(pcaps) | set(ccaps)):
        a, b = pcaps.get(key), ccaps.get(key)
        if _measured(a) and not _measured(b):
            d.changes.append(ScoreChange(
                "NO_LONGER_MEASURED", key, a["score"], None,
                f"{key} was {a['score']} and is now unmeasured ({(b or {}).get('status', 'absent')}); "
                "it left the denominator rather than regressing.",
            ))
        elif _measured(b) and not _measured(a):
            d.changes.append(ScoreChange(
                "NEWLY_MEASURED", key, None, b["score"],
                f"{key} is newly measured at {b['score']}; it entered the denominator.",
            ))
        elif _measured(a) and _measured(b):
            delta = round(float(b["score"]) - float(a["score"]), 1)
            if abs(delta) >= min_delta:
                d.changes.append(ScoreChange(
                    "SCORE_CHANGED", key, a["score"], b["score"],
                    f"{key} {'rose' if delta > 0 else 'fell'} {abs(delta)} points ({a['score']} → {b['score']})"
                    + (f": {b['note']}" if b["note"] else "."),
                ))

    for pname in sorted(set((_g(previous, "pillars", {}) or {})) | set((_g(current, "pillars", {}) or {}))):
        ph = _g(_g(previous, "pillars", {}).get(pname) if _g(previous, "pillars") else None, "measured_health_score")
        ch = _g(_g(current, "pillars", {}).get(pname) if _g(current, "pillars") else None, "measured_health_score")
        if ph != ch:
            causes = [c.scope.split(".", 1)[1] for c in d.changes if c.scope.startswith(pname + ".")]
            d.changes.append(ScoreChange(
                "SCORE_CHANGED", pname, ph, ch,
                f"{pname} health {ph if ph is not None else 'unmeasured'} → {ch if ch is not None else 'unmeasured'}"
                + (f", driven by: {', '.join(causes)}." if causes else "."),
            ))

    pcomp, ccomp = _g(previous, "composite_health_score"), _g(current, "composite_health_score")
    if pcomp != ccomp:
        d.changes.append(ScoreChange(
            "SCORE_CHANGED", "composite", pcomp, ccomp,
            f"Composite {pcomp} → {ccomp}; see pillar and capability changes for causes.",
        ))

    order = {"METHODOLOGY_CHANGED": 0, "COVERAGE_CHANGED": 1, "NO_LONGER_MEASURED": 2, "NEWLY_MEASURED": 3, "SCORE_CHANGED": 4}
    d.changes.sort(key=lambda c: (order.get(c.kind, 9), c.scope))
    return d
