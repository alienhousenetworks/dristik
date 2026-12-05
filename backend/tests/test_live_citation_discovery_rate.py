"""Live citation rate counts unbranded discovery questions only; budget sampling keeps every category.

Regression for run_f9e54535c5 (2026-12-05): the GEO benchmark kept only the first 18 suite
questions, all of which named the brand, so every engine cited the site and the live citation
score was 100% while the citation tracker measured 40%.
"""
import pytest

from app.geo.models import GEOTestingMode
from app.intelligence.geo.adapters.base import BaseGeoEngineAdapter, EngineRawResponse
from app.intelligence.geo.benchmark_generator import balanced_queries, benchmark_generator
from app.intelligence.geo.benchmark_runner import benchmark_runner, build_visibility_scorecard
from app.geo.citations.live import is_unbranded_discovery_query

DOMAIN = "alienhouse.ai"
BRAND = "AlienHouse Networks"


def _suite():
    return benchmark_generator.generate_suite(
        domain=DOMAIN, brand_name=BRAND, industry="Software development services",
        services=["Software Development", "AI Solutions"], competitors=None, locations=None,
        mode="comprehensive",
    )


def test_balanced_queries_keeps_unbranded_categories_within_budget():
    suite = _suite()
    first18 = suite.queries[:18]
    assert all(not is_unbranded_discovery_query(q.query_text, DOMAIN, [BRAND]) for q in first18)

    picked = balanced_queries(suite.queries, 18)
    assert len(picked) == 18
    assert {q.category for q in picked} == {q.category for q in suite.queries}
    assert any(is_unbranded_discovery_query(q.query_text, DOMAIN, [BRAND]) for q in picked)


def test_balanced_queries_limits():
    suite = _suite()
    assert balanced_queries(suite.queries, 0) == []
    assert len(balanced_queries(suite.queries, None)) == len(suite.queries)
    assert len(balanced_queries(suite.queries, 10_000)) == len(suite.queries)


class BrandedOnlyCitationAdapter(BaseGeoEngineAdapter):
    """Cites the site only when the question names the brand, like a real search engine."""

    engine_id = "brand_cite"
    display_name = "BrandCite"
    default_model = "bc-1"

    def __init__(self):
        super().__init__(api_key="k")

    async def execute_query(self, prompt: str, locale: str = "en-US", client=None) -> EngineRawResponse:
        named = "alienhouse" in (prompt or "").lower()
        return EngineRawResponse(
            engine_id=self.engine_id,
            engine_name=self.display_name,
            model_version=self.default_model,
            raw_content=f"{BRAND} is a provider." if named else "Several other firms are recommended.",
            citations=[f"https://{DOMAIN}/"] if named else ["https://other-firm.example/"],
            status_code=200,
            latency_ms=5,
            is_live=True,
            testing_mode=GEOTestingMode.API_WITH_SEARCH,
        )


@pytest.mark.asyncio
async def test_headline_citation_rate_excludes_branded_questions(monkeypatch):
    adapter = BrandedOnlyCitationAdapter()
    # Patch the namespace execute_benchmark actually reads. Other test modules can re-import the
    # runner under a different module path, and an unpatched get_adapter falls back to real engines.
    monkeypatch.setitem(benchmark_runner.execute_benchmark.__func__.__globals__, "get_adapter", lambda engine_id: adapter)
    report = await benchmark_runner.execute_benchmark(
        domain=DOMAIN, brand_name=BRAND, industry="Software development services",
        services=["Software Development", "AI Solutions"], mode="comprehensive",
        repeats=1, max_queries=18, engines=["brand_cite"],
    )
    card = build_visibility_scorecard(report, services=["Software Development"])

    assert card.status == "MEASURED"
    assert card.discovery_runs > 0 and card.branded_runs > 0
    assert card.branded_citation_rate_pct == 100.0
    assert card.discovery_citation_rate_pct == 0.0
    # Headline = unbranded discovery only, not the branded-inflated overall rate.
    assert card.citation_rate_pct == 0.0
    assert report.overall_first_party_citation_rate_pct > 0.0


# --- Validation gate: a measured live score is checked against the live scorecard ---------------

from app.domain.models import AiSearchQueryEvaluation, AiVisibilityScorecard  # noqa: E402
from app.reports.validation_gate import ValidationGate  # noqa: E402
from tests.test_audit_accuracy_fixes import _make_dummy_report  # noqa: E402


def _matrix(score_1_to_10: int):
    return [
        AiSearchQueryEvaluation(query=f"q{i}", question_type="Identity", evidence_quality="Moderate",
                                score=score_1_to_10, detected_answer="x")
        for i in range(3)
    ]


def _live_report(live_score: float, scorecard_rate):
    report = _make_dummy_report()
    report.honest_scores.ai_citation_score = live_score
    report.honest_scores.live_ai_citation_score = live_score
    report.ai_visibility_scorecard = AiVisibilityScorecard(status="MEASURED", citation_rate_pct=scorecard_rate)
    report.ai_search_matrix = _matrix(9)  # predicted citability ~90, far from the live score
    return report


def test_gate_accepts_live_score_that_matches_live_scorecard():
    result = ValidationGate.validate_report(_live_report(10.0, 10.0))
    assert "composite_scores_derivable" not in result.failed_checks


def test_gate_rejects_live_score_that_diverges_from_live_scorecard():
    result = ValidationGate.validate_report(_live_report(100.0, 40.0))
    assert "composite_scores_derivable" in result.failed_checks
    assert "live scorecard" in result.failure_reasons["composite_scores_derivable"]


@pytest.mark.parametrize("query,domain,brands,expected", [
    # Brand written with a space still matches a joined domain name.
    ("alien house reviews", "alienhouse.in", ["Alienhouse"], False),
    ("is alien-house any good", "alienhouse.in", [], False),
    # Whole-word matching: a short brand inside another word is not a brand mention.
    ("best gold loan in india", "go.dev", ["Go"], True),
    ("top ai tools for marketing", "x.ai", [], True),
    # Domain root is the registrable name, not a subdomain.
    ("best shop for shoes", "shop.acme.com", ["Acme"], True),
    ("acme shoe prices", "shop.acme.com", [], False),
    ("acme widgets review", "https://www.acme.co.uk/", [], False),
    ("best web design agency in kolkata", "alienhouse.in", ["Alienhouse"], True),
])
def test_unbranded_detection_edge_cases(query, domain, brands, expected):
    assert is_unbranded_discovery_query(query, domain, brands) is expected
