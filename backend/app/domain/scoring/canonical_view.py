"""
The one score set every surface shows.

Dristik historically produced several overall numbers for one audit:
- ``scores.overall_score``        legacy category rollup (intent-weighted categories)
- ``honest_scores.overall_score`` three-lens average (human / Google / AI)
- ``cro_audit.overall_cro_score`` CRO element audit
- ``canonical_scorecard``         capability-based pillar scorecard

Only the canonical scorecard excludes unmeasured capabilities from its
denominators and is evidence-backed per capability, so it is the single source
of truth. ``canonical_scores`` reads it; ``reconcile_report_scores`` rewrites
every duplicate field on a report to the canonical values so the API, the
dashboard, the run history and the PDF can never disagree.

The legacy category scores (``scores.category_scores``) are kept: they are the
measured inputs the canonical pillars are built from, not competing totals.
"""
from __future__ import annotations

import logging
import re
from typing import Any, Dict, Optional

from app.domain.scoring.displayed_score import _as_report, _score, align_story_score, rating_for_displayed

logger = logging.getLogger("dristik.scoring.canonical_view")

PILLARS = ("SEO", "GEO", "AEO", "CRO")
_MEASURED = {"MEASURED", "PARTIAL"}


def _card_dict(report: Any) -> Optional[Dict[str, Any]]:
    """Canonical scorecard as a dict: the sealed one on the report, else evaluated now."""
    payload = _as_report(report) or {}
    card = payload.get("canonical_scorecard")
    if isinstance(card, dict) and isinstance(card.get("pillars"), dict) and card["pillars"]:
        return card
    try:
        from app.domain.scoring.canonical_scorecard import CanonicalScorecardEngine

        source = report if not isinstance(report, str) else payload
        evaluated = CanonicalScorecardEngine.evaluate_from_report(source)
        return evaluated.model_dump(mode="json")
    except Exception as exc:  # never break a read path on scoring
        logger.warning("canonical scorecard evaluation failed: %s", exc)
        return None


def canonical_scores(report: Any) -> Dict[str, Any]:
    """{'composite', 'grade', 'label', 'pillars': {SEO..CRO: score|None}, 'pillar_status': {...}}."""
    card = _card_dict(report) or {}
    composite = _score(card.get("composite_health_score"))
    grade, label = rating_for_displayed(composite)
    if composite is not None and card.get("composite_grade"):
        grade = str(card["composite_grade"])
    pillars: Dict[str, Optional[float]] = {}
    status: Dict[str, str] = {}
    for key in PILLARS:
        p = (card.get("pillars") or {}).get(key) or {}
        st = str(p.get("status") or "UNMEASURED").upper()
        status[key] = st
        pillars[key] = _score(p.get("measured_health_score")) if st in _MEASURED else None
    confidence: Dict[str, str] = {}
    measured_of: Dict[str, str] = {}
    for key in PILLARS:
        p = (card.get("pillars") or {}).get(key) or {}
        confidence[key] = str(p.get("confidence") or "LOW")
        if p.get("total_weight"):
            measured_of[key] = f"{p.get('measured_weight', 0)}/{p.get('total_weight')}"
    cov = card.get("crawl_coverage") or {}
    return {
        "composite": composite, "grade": grade, "label": label, "pillars": pillars, "pillar_status": status,
        # Phase 2: a score is never shown without how much was measured and how confident it is.
        "composite_confidence": str(card.get("composite_confidence") or "LOW"),
        "score_basis": str(card.get("score_basis") or "SAMPLE"),
        "pillar_confidence": confidence,
        "pillar_measured_weight": measured_of,
        "url_coverage": f"{cov.get('inspected_urls') or cov.get('crawled_urls') or 0}/{cov.get('discovered_urls') or 0}",
    }




def _realign_regression_delta(reg: Any, composite: float) -> None:
    """Recompute the overall delta once the current run carries the canonical composite.

    The regression report is built before scores are unified, so its delta compared the
    legacy rollup with a canonical baseline (e.g. baseline 54.6, current 54.6, delta -13.0).
    """
    baseline = getattr(reg, "baseline_run", None)
    base_score = _score(getattr(baseline, "score", None)) if baseline is not None else None
    if base_score is None:
        return
    delta = round(composite - base_score, 1)
    reg.score_delta = delta
    current = getattr(reg, "current_run", None)
    if current is not None and hasattr(current, "status"):
        current.status = "REGRESSION" if delta < 0 else ("IMPROVED" if delta > 0 else "HEALTHY")
    drops = int(getattr(reg, "regression_count", 0) or 0)
    reg.has_regression = delta < 0 or drops > 0
    label = getattr(baseline, "run_label", None) or "the previous run"
    if reg.has_regression:
        reg.summary = f"{drops} measured drop(s) since {label}. Overall score {delta:+.1f} pts."
    else:
        reg.summary = f"No measured drop since {label}. Overall score {delta:+.1f} pts."


_WHATSAPP_SCORE = re.compile(r"(\*Score:\*\s*)[0-9]+(?:\.[0-9]+)?\s*/\s*100(?:\s*\([^)]*\))?")


def reconcile_report_scores(report: Any) -> Dict[str, Any]:
    """Rewrite every duplicate score field on an ExecutiveReport to the canonical values.

    Idempotent. Returns the canonical score set it applied.
    """
    cs = canonical_scores(report)
    composite = cs["composite"]
    if composite is None or report is None or isinstance(report, (str, dict)):
        return cs
    grade, label = cs["grade"], cs["label"]
    pillars = cs["pillars"]

    scores = getattr(report, "scores", None)
    legacy_overall = getattr(scores, "overall_score", None) if scores is not None else None
    if scores is not None:
        scores.overall_score = composite
        scores.grade = grade
        scores.health_label = label
        scores.cro_score = pillars.get("CRO")
        scores.website_geo_readiness_score = pillars.get("GEO")
        scores.aeo_readiness_score = pillars.get("AEO")

    honest = getattr(report, "honest_scores", None)
    if honest is not None:
        honest.overall_score = composite
        honest.score_band = label

    cro = getattr(report, "cro_audit", None)
    if cro is not None and pillars.get("CRO") is not None:
        cro.overall_cro_score = pillars["CRO"]
        cro.cro_grade = rating_for_displayed(pillars["CRO"])[0]

    reg = getattr(report, "regression_report", None)
    if reg is not None:
        current = getattr(reg, "current_run", None)
        snap_id = getattr(current, "snapshot_id", None) if current is not None else None
        if current is not None and hasattr(current, "score"):
            current.score = composite
        for entry in getattr(reg, "historical_timeline", None) or []:
            if snap_id and getattr(entry, "snapshot_id", None) == snap_id and hasattr(entry, "score"):
                entry.score = composite
        _realign_regression_delta(reg, composite)

    appendix = getattr(report, "scoring_methodology_appendix", None)
    if isinstance(appendix, dict) and isinstance(appendix.get("composite_derivation"), dict):
        deriv = appendix["composite_derivation"]
        if deriv.get("overall_score") != composite and "category_rollup_score" not in deriv:
            deriv["category_rollup_score"] = deriv.get("overall_score")
        deriv["overall_score"] = composite
        deriv["grade"] = grade
        deriv["honest_overall_score"] = composite
        deriv["headline_source"] = (
            "canonical_scorecard.composite_health_score. The category rollup and the weighted "
            "contributions above are inputs, not the headline score."
        )

    story = getattr(report, "story_summary", None)
    if story:
        report.story_summary = align_story_score(story, legacy_overall, composite)

    wa = getattr(report, "whatsapp_summary", None)
    if wa:
        report.whatsapp_summary = _WHATSAPP_SCORE.sub(lambda m: f"{m.group(1)}{composite:.1f}/100 ({label})", wa, count=1)
    return cs
