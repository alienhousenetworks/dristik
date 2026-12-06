"""List summaries must read the scores the pipeline actually stores."""
from app.api.routes.audits.analyses import (
    _AEO_SCORE_PATHS,
    _GEO_SCORE_PATHS,
    _SEO_SCORE_PATHS,
    _listed_cro_score,
    _listed_pillar_score,
)


def test_listed_scores_use_honest_and_category_objects():
    report = {
        "honest_scores": {
            "google_score": 66.1,
            "ai_readiness_score": 64.5,
            "ai_visibility_score": None,
        },
        "scores": {
            "seo_score": None,
            "geo_score": None,
            "aeo_score": None,
            "cro_score": None,
            "website_geo_readiness_score": None,
            "category_scores": {
                "TECHNICAL_SEO": {"score": 63.3, "status": "PARTIAL"},
                "ON_PAGE_SEO": {"score": 69.8, "status": "PARTIAL"},
                "GEO": {"score": 63.1, "status": "MEASURED"},
                "AI_SEARCH": {"score": None, "status": "NOT_MEASURED"},
                "UX_CONVERSION": {"score": 66.7, "status": "PARTIAL"},
            },
        },
        "cro_audit": {"overall_cro_score": 67.9},
        "geo_readiness": {"extractability_score": 63.1},
    }

    assert _listed_pillar_score(report, *_SEO_SCORE_PATHS) == 66.1
    assert _listed_pillar_score(report, *_GEO_SCORE_PATHS) == 63.1
    assert _listed_pillar_score(report, *_AEO_SCORE_PATHS) == 64.5
    assert _listed_cro_score(report) == 67.9


def test_listed_geo_does_not_use_unmeasured_live_visibility():
    report = {
        "honest_scores": {"ai_visibility_score": None, "google_score": None},
        "scores": {"category_scores": {"GEO": {"score": 40.0, "status": "MEASURED"}}},
    }
    assert _listed_pillar_score(report, *_GEO_SCORE_PATHS) == 40.0
    assert _listed_pillar_score(report, *_SEO_SCORE_PATHS) is None
