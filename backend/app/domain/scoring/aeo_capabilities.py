"""AEO capability measurements (remediation plan §5.5-§5.6).

AEO is scored question by question from ``aeo_intelligence.question_intelligence``.
The six visibility measurements stay separate and are never interchangeable:

    on-site coverage · search-result visibility · AI answer visibility ·
    citation presence · citation correctness · referral traffic

GEO's brand-level rates (mention rate, share of voice) are not reused here; an AEO
live score exists only when the buyer questions themselves were asked live.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from app.domain.scoring.geo_capabilities import _cap, _get, _score


def _intel(report: Any) -> Dict[str, Any]:
    aeo = _get(report, "aeo_intelligence") or {}
    qi = _get(aeo, "question_intelligence") or {}
    return qi if isinstance(qi, dict) else (qi.model_dump() if hasattr(qi, "model_dump") else {})


def _structure_score(q: Dict[str, Any]) -> Optional[float]:
    """Answer organisation: matching heading, accurate schema, self canonical, site relationships."""
    sch = q.get("answer_schema") or {}
    if not q.get("canonical_url"):
        return None
    parts = [
        bool(q.get("answer_heading")),
        sch.get("faq_schema_matches_visible") is not False,
        sch.get("canonical_is_self") is not False,
        bool(sch.get("breadcrumb_schema") or sch.get("organization_schema")),
    ]
    return sum(parts) / len(parts) * 100.0


def aeo_capabilities(report: Any, *, hist_connected: bool = False) -> List[Dict[str, Any]]:
    qi = _intel(report)
    questions: List[Dict[str, Any]] = list(qi.get("questions") or [])
    metrics: Dict[str, Dict[str, Any]] = qi.get("metrics") or {}
    n = len(questions)
    template_only = bool(qi.get("template_only"))

    def metric(key: str) -> Optional[float]:
        return _score((metrics.get(key) or {}).get("value_pct"))

    def cap(cid: str, score: Optional[float], **kw: Any) -> Dict[str, Any]:
        c = _cap(cid, score, **kw)
        c["pillar"] = "AEO"
        return c

    coverage = metric("on_site_coverage") if n else None
    if coverage is not None and template_only:
        coverage_cap = cap("question_universe", coverage, evidence=n, status="PARTIAL", accept=False, note_missing="",
                           note="Only the template buyer graph was available; no real demand source (Search Console, "
                                "support, sales, research) confirmed these questions.")
    else:
        coverage_cap = cap("question_universe", coverage, evidence=n,
                           note=(metrics.get("on_site_coverage") or {}).get("basis", ""),
                           note_missing="No buyer question universe was built for this run.")

    confident = sum(1 for q in questions if (q.get("intent_confidence") or 0) >= 0.85)
    classification = cap("prompt_classification", round(confident / n * 100.0, 1) if n else None, evidence=n,
                         note=f"{confident} of {n} questions classified by an explicit intent rule; the rest default to informational.",
                         note_missing="No questions to classify.")

    answered = [q for q in questions if q.get("quality") and (q["quality"] or {}).get("score") is not None]
    quality = cap("answer_quality",
                  round(sum(q["quality"]["score"] for q in answered) / len(answered), 1) if answered else None,
                  evidence=len(answered),
                  note=f"Mean of ten answer dimensions over {len(answered)} located answer(s).",
                  note_missing="No answer was located on the site, so answer quality could not be assessed.")

    structured = [s for s in (_structure_score(q) for q in questions) if s is not None]
    structure = cap("answer_structure", round(sum(structured) / len(structured), 1) if structured else None,
                    evidence=len(structured),
                    note="Answer under a matching heading, schema matching visible content, self canonical, site relationships.",
                    note_missing="No canonical answer URL to assess.")

    search = cap("search_answer_visibility", metric("search_result_visibility"), data_source="gsc",
                 status_missing="NOT_CONNECTED",
                 note=(metrics.get("search_result_visibility") or {}).get("basis", ""),
                 note_missing="No Search Console query matched a buyer question, or Search Console is not connected.")

    tested = [q for q in questions if q.get("live_status") == "TESTED"]
    ai_vis = cap("ai_answer_visibility", metric("ai_answer_visibility"), evidence=len(tested), data_source="live_engine",
                 status_missing="NOT_CONNECTED",
                 note=(metrics.get("ai_answer_visibility") or {}).get("basis", ""),
                 note_missing="No buyer question was asked of a live engine. No AI answer visibility is claimed.")
    citations = cap("citation_extraction", metric("citation_presence"), evidence=len(tested), data_source="live_engine",
                    status_missing="NOT_CONNECTED",
                    note="Share of live answers to buyer questions that cite a first-party page.",
                    note_missing="No live answers to buyer questions.")
    accuracy = cap("answer_accuracy", metric("citation_correctness"), data_source="live_engine",
                   note=(metrics.get("citation_correctness") or {}).get("basis", ""),
                   note_missing="No cited page could be compared with the answer it supports.")

    ref = _get(report, "ai_referral_analytics")
    ref_status = str(_get(ref, "status", "") or "").upper()
    referral = cap("ai_referral_analytics", None, data_source="analytics",
                   status_missing="CONNECTED_NOT_MEASURED" if ref_status in ("MEASURED", "CONNECTED") else "NOT_CONNECTED",
                   note_missing=("Referral sessions are reported separately; they are not a score."
                                 if ref_status in ("MEASURED", "CONNECTED") else "AI referral analytics not connected."))

    card = _get(report, "ai_visibility_scorecard")
    persistence = _score(_get(card, "citation_persistence_pct")) if card else None
    history = cap("historical_citation_persistence", persistence, data_source="live_engine",
                  note="Questions still answered with the brand since the previous stored run.",
                  note_missing="No previous live run to compare with.")

    return [coverage_cap, classification, quality, structure, search, ai_vis, citations, accuracy, referral, history]
