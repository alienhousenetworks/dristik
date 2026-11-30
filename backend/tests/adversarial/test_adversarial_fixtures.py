"""
Phase 15.2 Adversarial Test Fixtures:
Verifies Dristik's core engines resist common false-positive traps across any website.
"""
from app.aeo.intelligence.aeo_scorecard import AeoScorecardEngine
from app.cro.form_analyzer import FormAccessibilityAnalyzer
from app.domain.enums import Category, Severity
from app.domain.models import Finding, PageEvidence
from app.geo.schema_crosscheck import SchemaContentCrosschecker, is_legitimate_non_visible_property
from app.remediation.deduplicator import FindingDeduplicator
from app.seo.intelligence.on_page import OnPageSeoEngine
from app.seo.intelligence.technical_infrastructure import TechnicalInfrastructureDiagnostic


def test_adversarial_long_meta_description_never_reported_missing():
    html = f'<html><head><meta name="description" content="{"Word " * 45}"></head><body><h1>Title</h1></body></html>'
    rep = OnPageSeoEngine.evaluate_page("https://site.test/page", html)
    meta = next(v for v in rep.diagnostics if v.vector_name == "Meta Description")
    assert meta.observed_value["classification"] == "truncated"
    assert meta.observed_value["classification"] != "missing"


def test_adversarial_empty_vs_missing_meta_description():
    html_empty = '<html><head><meta name="description" content=""></head><body><h1>Title</h1></body></html>'
    html_missing = "<html><head><title>Title</title></head><body><h1>Title</h1></body></html>"
    v_empty = next(v for v in OnPageSeoEngine.evaluate_page("https://site.test/a", html_empty).diagnostics if v.vector_name == "Meta Description")
    v_missing = next(v for v in OnPageSeoEngine.evaluate_page("https://site.test/b", html_missing).diagnostics if v.vector_name == "Meta Description")
    assert v_empty.observed_value["classification"] == "empty"
    assert v_missing.observed_value["classification"] == "missing"


def test_adversarial_shared_boilerplate_excluded_from_word_count():
    nav = "<nav>" + " ".join(["category"] * 250) + "</nav>"
    footer = "<footer>" + " ".join(["copyright"] * 250) + "</footer>"
    html = f"<html><body>{nav}<main><h1>Item</h1><p>Unique body text.</p></main>{footer}</body></html>"
    rep = OnPageSeoEngine.evaluate_page("https://site.test/item", html)
    rel = next(v for v in rep.diagnostics if v.vector_name == "Content Relevance")
    assert rel.observed_value["word_count"] < 15


def test_adversarial_30_field_form_with_few_required_fields():
    inputs = "".join(
        f'<label for="x{i}">L{i}</label><input id="x{i}" type="text" {"required" if i < 3 else ""} />'
        for i in range(30)
    )
    html = f'<html><body><form action="/apply">{inputs}<div class="cf-turnstile"></div><button type="submit">Apply</button></form></body></html>'
    rep = FormAccessibilityAnalyzer.analyze_forms([PageEvidence(url="https://site.test/apply", title="Apply", raw_html=html)])
    assert rep.forms[0].input_count == 30
    assert rep.forms[0].required_fields_count == 3
    assert rep.forms[0].friction_risk == "LOW"


def test_adversarial_unconnected_answer_engine_never_fabricates_live_score():
    res = AeoScorecardEngine.calculate_scorecard(
        dimension_scores={"question_coverage": 85.0, "answer_completeness": 75.0},
        live_testing_ran=False,
    )
    assert res.track_b_live_score is None
    assert res.overall_score is None
    assert res.capability_states["live_answer_appearance"] == "not_configured"


def test_adversarial_url_variants_cannot_exceed_tested_inventory():
    tested = ["https://site.test", "https://site.test/a"]
    f = Finding(
        finding_id="F1",
        category=Category.TECHNICAL_SEO,
        severity=Severity.HIGH,
        title="Slow TTFB response latency",
        description="Slow TTFB",
        recommendation="Optimize",
        affected_urls=[
            "https://SITE.TEST/",
            "https://site.test/#hero",
            "https://site.test/a/",
            "https://site.test/never-crawled",
        ],
    )
    out = FindingDeduplicator.deduplicate([f], tested_urls=tested)
    assert len(out[0].affected_urls) <= len(tested)


def test_adversarial_non_visible_schema_metadata_and_unmeasured_ttfb():
    assert is_legitimate_non_visible_property("gtin13")
    assert is_legitimate_non_visible_property("sku")
    rep = TechnicalInfrastructureDiagnostic.evaluate_infrastructure(domain="site.test", ttfb_ms=None)
    ttfb = next(c for c in rep.checks if c.check_name == "Server Response Timing (TTFB)")
    assert ttfb.status == "NOT_TESTED"
    assert ttfb.evidence_value["ttfb_ms"] is None
