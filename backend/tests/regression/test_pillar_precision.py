"""
System-level regression tests for Sprint 3 (Pillar Precision Upgrades: Phases 6-9):
1. SEO: nav/header/footer boilerplate stripped before word count; unmeasured TTFB never defaults to 450ms;
   elevated TTFB distinguishes confirmed cache MISS vs cause_not_established.
2. GEO: Legitimate non-visible Schema.org metadata properties recognized by allowlist.
3. AEO: Scorecard emits explicit per-capability states (measured / not_configured / unavailable).
4. CRO: Form friction evaluates required fields when declared so optional fields don't trigger false HIGH friction.
"""
from app.aeo.intelligence.aeo_scorecard import AeoScorecardEngine
from app.cro.form_analyzer import FormAccessibilityAnalyzer
from app.domain.models import PageEvidence
from app.geo.schema_crosscheck import is_legitimate_non_visible_property
from app.seo.intelligence.on_page import OnPageSeoEngine
from app.seo.intelligence.technical_infrastructure import TechnicalInfrastructureDiagnostic


def test_seo_boilerplate_stripping_excludes_nav_and_footer():
    html = (
        "<html><head><title>Product Page Title For Testing</title></head><body>"
        "<header><nav>" + " ".join(["menu"] * 120) + "</nav></header>"
        "<main><h1>Main Product</h1><p>Short authentic product description here.</p></main>"
        "<footer>" + " ".join(["legal"] * 120) + "</footer>"
        "</body></html>"
    )
    rep = OnPageSeoEngine.evaluate_page("https://example.com/p", html)
    rel = next(v for v in rep.diagnostics if v.vector_name == "Content Relevance")
    assert rel.observed_value["word_count"] < 20


def test_seo_ttfb_unmeasured_never_fabricates_450_and_checks_cache_miss():
    rep_unmeasured = TechnicalInfrastructureDiagnostic.evaluate_infrastructure(domain="example.com", ttfb_ms=None)
    ttfb_check = next(c for c in rep_unmeasured.checks if c.check_name == "Server Response Timing (TTFB)")
    assert ttfb_check.status == "NOT_TESTED"
    assert ttfb_check.evidence_value["ttfb_ms"] is None
    assert ttfb_check.evidence_value["cause_status"] == "not_measured"

    rep_miss = TechnicalInfrastructureDiagnostic.evaluate_infrastructure(
        domain="example.com",
        ttfb_ms=1450.0,
        headers={"cf-cache-status": "MISS"},
    )
    ttfb_miss = next(c for c in rep_miss.checks if c.check_name == "Server Response Timing (TTFB)")
    assert ttfb_miss.status == "FAIL"
    assert ttfb_miss.evidence_value["cause_status"] == "confirmed_cache_miss"


def test_geo_legitimate_non_visible_schema_properties():
    assert is_legitimate_non_visible_property("@id") is True
    assert is_legitimate_non_visible_property("gtin13") is True
    assert is_legitimate_non_visible_property("sameAs") is True
    assert is_legitimate_non_visible_property("name") is False


def test_aeo_scorecard_emits_explicit_capability_states():
    res = AeoScorecardEngine.calculate_scorecard(
        dimension_scores={
            "question_coverage": 80.0,
            "answer_completeness": 70.0,
        },
        live_testing_ran=False,
    )
    assert res.capability_states["question_coverage"] == "measured"
    assert res.capability_states["live_answer_appearance"] == "not_configured"
    assert res.capability_states["passage_extractability"] == "unavailable"


def test_cro_form_analyzer_uses_required_fields_for_friction():
    # 10 total inputs, all properly labeled, only 2 required + captcha -> LOW friction (not HIGH)
    fields = "".join(
        f'<label for="f{i}">Field {i}</label><input id="f{i}" type="text" {"required" if i < 2 else ""} />'
        for i in range(10)
    )
    html = f'<html><body><form action="/submit">{fields}<div class="g-recaptcha"></div><button type="submit">Send</button></form></body></html>'
    page = PageEvidence(url="https://example.com/contact", title="Contact", raw_html=html)
    report = FormAccessibilityAnalyzer.analyze_forms([page])
    assert report.total_forms_detected == 1
    assert report.forms[0].input_count == 10
    assert report.forms[0].required_fields_count == 2
    assert report.forms[0].friction_risk == "LOW"
