"""One audit, one set of numbers: every duplicate score field follows the canonical scorecard."""
from types import SimpleNamespace

import pytest

from app.domain.scoring.canonical_view import _realign_regression_delta, reconcile_report_scores
from app.domain.scoring.grades import letter_grade
from app.reports.validation_gate import _canonical_composite


class _Report(SimpleNamespace):
    def model_dump(self, mode="json"):
        return {"canonical_scorecard": self.canonical_scorecard}


def _report(composite=54.6, baseline=54.6, legacy=41.6):
    card = {
        "composite_health_score": composite,
        "composite_grade": letter_grade(composite),
        "pillars": {
            "SEO": {"status": "MEASURED", "measured_health_score": 63.1},
            "GEO": {"status": "PARTIAL", "measured_health_score": 36.0},
            "AEO": {"status": "UNMEASURED"},
            "CRO": {"status": "PARTIAL", "measured_health_score": 33.3},
        },
    }
    return _Report(
        canonical_scorecard=card,
        scores=SimpleNamespace(overall_score=legacy, grade="F", health_label="", cro_score=None,
                               website_geo_readiness_score=None, aeo_readiness_score=None),
        honest_scores=SimpleNamespace(overall_score=37.0, score_band=""),
        cro_audit=SimpleNamespace(overall_cro_score=37.5, cro_grade="D"),
        regression_report=SimpleNamespace(
            score_delta=-13.0, has_regression=True, regression_count=0, summary="0 measured drop(s). Overall score -13.0 pts.",
            baseline_run=SimpleNamespace(score=baseline, run_label="Run #001"),
            current_run=SimpleNamespace(score=legacy, snapshot_id="s2", status="REGRESSION"),
            historical_timeline=[],
        ),
        scoring_methodology_appendix={"composite_derivation": {"overall_score": legacy, "grade": "F", "honest_overall_score": 37.0}},
        story_summary=None,
        whatsapp_summary=None,
    )


def test_every_duplicate_field_matches_the_canonical_composite():
    r = _report()
    reconcile_report_scores(r)
    d = r.scoring_methodology_appendix["composite_derivation"]
    assert r.scores.overall_score == r.honest_scores.overall_score == d["overall_score"] == d["honest_overall_score"] == 54.6
    assert r.scores.grade == d["grade"] == "D"
    assert d["category_rollup_score"] == 41.6  # kept as an input, labelled, not the headline
    assert r.scores.website_geo_readiness_score == 36.0


def test_regression_delta_is_recomputed_from_the_canonical_score():
    r = _report()
    reconcile_report_scores(r)
    reg = r.regression_report
    assert reg.current_run.score == 54.6
    assert reg.score_delta == 0.0
    assert reg.has_regression is False
    assert reg.current_run.status == "HEALTHY"
    assert "+0.0 pts" in reg.summary and "No measured drop" in reg.summary


def test_regression_delta_reports_a_real_drop():
    reg = _report().regression_report
    _realign_regression_delta(reg, 50.0)
    assert reg.score_delta == -4.6 and reg.has_regression and reg.current_run.status == "REGRESSION"


def test_gate_reads_the_canonical_composite():
    assert _canonical_composite(_report()) == 54.6
    assert _canonical_composite(SimpleNamespace(canonical_scorecard=None)) is None


def test_on_site_readiness_uses_the_geo_pillar_weights():
    from app.domain.scoring.canonical_scorecard import CanonicalScorecardEngine  # noqa: F401
    from app.geo.readiness import _WEIGHTS

    positive = {k: v for k, v in _WEIGHTS.items() if v > 0}
    assert positive == {
        "entity_clarity": 0.15, "answerability": 0.10, "content_extractability": 0.10,
        "structured_data_quality": 0.10, "citation_readiness": 0.10,
        "retrieval_accessibility": 0.10, "factual_grounding": 0.10,
    }


@pytest.mark.parametrize("score,grade", [(95, "A+"), (85, "A"), (73, "B"), (62, "C"), (45, "D"), (30, "F")])
def test_shared_grade_scale(score, grade):
    assert letter_grade(score) == grade


@pytest.mark.parametrize("path", [
    "app/crawl/analyzers/security_analyzer.py", "app/cro/scoring.py", "app/cro/analyzer.py",
    "app/seo/reporting/seo_book_renderer.py", "app/domain/scoring/engine.py",
])
def test_modules_have_no_private_grade_cutoffs(path):
    import pathlib
    import re
    src = (pathlib.Path(__file__).resolve().parents[1] / path).read_text()
    assert not re.search(r'>=\s*\d+[^\n]*\n?\s*grade\s*=\s*"[A-F]', src)
    assert not re.search(r'"[A-D]" if \w+ >= \d+', src)
