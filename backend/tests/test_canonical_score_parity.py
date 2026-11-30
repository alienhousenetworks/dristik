"""One score set: every surface shows the canonical scorecard, on one grade scale."""
from __future__ import annotations

import pytest

from app.domain.models import AuditSnapshot, CroAuditReport, ExecutiveReport, HonestScores, OverallScoreResult, RegressionReport
from app.domain.scoring.canonical_view import canonical_scores, reconcile_report_scores
from app.domain.scoring.grades import grade_and_label, letter_grade

CARD = {
    "composite_health_score": 55.9,
    "composite_grade": "D",
    "pillars": {
        "SEO": {"status": "PARTIAL", "measured_health_score": 67.8},
        "GEO": {"status": "MEASURED", "measured_health_score": 64.3},
        "AEO": {"status": "UNMEASURED", "measured_health_score": None},
        "CRO": {"status": "PARTIAL", "measured_health_score": 35.7},
    },
}


def _report() -> ExecutiveReport:
    snap = AuditSnapshot(snapshot_id="snap_1", run_label="Run #001", date="Nov 29, 2026", score=51.1, evidence_seal="snap_1")
    return ExecutiveReport(
        report_id="r1", org_id="org_test", website_url="https://a.example", domain="a.example",
        scores=OverallScoreResult(overall_score=51.1, grade="B", health_label="Good", cro_score=61.8),
        honest_scores=HonestScores(overall_score=50.3, score_band="Fragile Presence"),
        cro_audit=CroAuditReport(overall_cro_score=61.8, cro_grade="C"),
        regression_report=RegressionReport(current_run=snap, historical_timeline=[snap]),
        story_summary="Acme scores 51/100 (grade D). Fix the TTFB first.",
        whatsapp_summary="*DRISTIK AUDIT*\n*Score:* 50/100 (Fragile Presence)\n",
        primary_strategic_opportunity="x", consultant_advice_what_to_ignore="y",
        canonical_scorecard=CARD,
    )


def test_canonical_scores_reads_the_sealed_scorecard():
    cs = canonical_scores(_report())
    assert cs["composite"] == 55.9 and cs["grade"] == "D" and cs["label"] == "Needs Attention"
    assert cs["pillars"] == {"SEO": 67.8, "GEO": 64.3, "AEO": None, "CRO": 35.7}


def test_reconcile_rewrites_every_duplicate_total():
    rep = _report()
    reconcile_report_scores(rep)
    assert rep.scores.overall_score == 55.9 and rep.scores.grade == "D" and rep.scores.health_label == "Needs Attention"
    assert rep.scores.cro_score == 35.7 and rep.scores.website_geo_readiness_score == 64.3 and rep.scores.aeo_readiness_score is None
    assert rep.honest_scores.overall_score == 55.9 and rep.honest_scores.score_band == "Needs Attention"
    assert rep.cro_audit.overall_cro_score == 35.7 and rep.cro_audit.cro_grade == "F"
    assert rep.regression_report.current_run.score == 55.9
    assert [s.score for s in rep.regression_report.historical_timeline] == [55.9]
    assert "55.9/100" in rep.story_summary and "51/100" not in rep.story_summary
    assert "*Score:* 55.9/100 (Needs Attention)" in rep.whatsapp_summary


def test_reconcile_is_idempotent():
    rep = _report()
    first = reconcile_report_scores(rep)
    story = rep.story_summary
    second = reconcile_report_scores(rep)
    assert first == second and rep.story_summary == story


def test_run_list_uses_canonical_pillars():
    from app.api.routes.audits.analyses import _canonical_listing, _listed_cro_score

    row = _canonical_listing(_report())
    assert row["score_overall"] == 55.9
    assert (row["score_seo"], row["score_geo"], row["score_aeo"], row["score_cro"]) == (67.8, 64.3, None, 35.7)
    assert row["score_band"] == "Needs Attention"
    assert _listed_cro_score(_report()) == 35.7
    # Stored JSON (DB rows) gives the same answer as the live model.
    assert _canonical_listing(_report().model_dump_json()) == row


def test_pdf_books_use_the_same_numbers():
    from app.reports.books.data import grade_for
    from app.domain.scoring.canonical_view import canonical_scores

    cs = canonical_scores(_report())
    assert grade_for(cs["composite"]) == cs["grade"]


@pytest.mark.parametrize("score", [0, 39.9, 40, 59.9, 60, 69.9, 70, 79.9, 80, 89.9, 90, 100])
def test_every_grade_helper_uses_one_scale(score):
    from app.aeo.intelligence.aeo_scorecard import AeoScorecardEngine
    from app.domain.scoring.canonical_scorecard import _grade as canonical_grade
    from app.domain.scoring.displayed_score import grade_for_displayed, rating_for_displayed
    from app.geo.intelligence.geo_scorecard import GeoScorecardEngine
    from app.geo.scoring.engine import _grade as geo_engine_grade
    from app.reports.books.data import grade_for
    from app.seo.intelligence.seo_scorecard import SeoScorecardEngine

    expected = letter_grade(score)
    assert grade_and_label(score)[0] == expected
    assert {
        grade_for_displayed(score), rating_for_displayed(score)[0], canonical_grade(score, 1.0), geo_engine_grade(score),
        grade_for(score), GeoScorecardEngine._grade(score), SeoScorecardEngine._grade_for_score(score), AeoScorecardEngine._grade(score),
    } == {expected}


def test_grade_bands():
    assert [letter_grade(s) for s in (95, 85, 75, 65, 45, 10)] == ["A+", "A", "B", "C", "D", "F"]
    assert letter_grade(None, unmeasured="N/A") == "N/A"
