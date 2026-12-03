"""Regression tests for the RUN_43B3727E report contradictions (blueprint G-01/G-03/G-04/G-06/G-07/G-11).

Each test reproduces a contradiction found in the published PDFs and checks that
canonical data wins at publication time.
"""
from types import SimpleNamespace

from app.reports.books.data import BookFinding, EvidenceItem, _pool_item_fits, _narratives
from app.reports.books.reconcile import (
    lead_capable_forms,
    narrative_contradictions,
    reconcile_form_claims,
)
from app.reports.books.render import pillar_thesis
from app.domain.scoring.canonical_scorecard import CanonicalScorecardEngine


def g(o, k, d=None):
    if isinstance(o, dict):
        return o.get(k, d)
    return getattr(o, k, d)


def _bf(pillar, severity, title="x", pillars=()):
    bf = BookFinding(source_id=title, pillar=pillar, pillars=tuple(pillars), title=title, severity=severity)
    bf.triage = "broken" if severity in ("CRITICAL", "HIGH") else "risk"
    return bf


SEO_FINDINGS = [_bf("SEO", "HIGH", f"h{i}") for i in range(5)] + [_bf("SEO", "MEDIUM", f"m{i}") for i in range(16)]

# Verbatim from the RUN_43B3727E SEO book executive brief.
SEO_AI_BRIEF = (
    "The audit covers alienhousenetworks.com with 5 sampled pages and 0 verified findings across crawl, "
    "architecture, on-page, content, schema, performance, remediation, and roadmap chapters. 0 critical, 0 high, "
    "0 medium, and 0 low severity items were identified. No verified finding IDs exist in the evidence pack, so "
    "cited_finding_ids remains empty until post-critic findings are supplied."
)


def test_g03_ai_brief_contradicting_register_is_rejected():
    problems = narrative_contradictions(SEO_AI_BRIEF, SEO_FINDINGS, "SEO", pages_inspected=5, urls_discovered=19)
    joined = " ".join(problems)
    assert "internal pipeline wording" in joined
    assert "states 0 high" in joined
    assert "states 0 medium" in joined
    # The page count (5) is correct and must not be flagged.
    assert "page(s)" not in joined


def test_verified_claims_compare_against_verified_count_only():
    # No finding here is independently verified, so "0 verified findings" is TRUE …
    assert narrative_contradictions("We recorded 0 verified findings.", SEO_FINDINGS, "SEO", 5, 19) == []
    # … but "0 findings" is false: the register has 21.
    assert narrative_contradictions("We recorded 0 findings.", SEO_FINDINGS, "SEO", 5, 19)
    verified = [_bf("SEO", "HIGH", "v1")]
    verified[0].evidence_state = "VERIFIED"
    assert narrative_contradictions("0 verified findings were recorded.", verified, "SEO", 5, 19)


def test_consistent_ai_brief_is_kept():
    ok = "Across the 5 sampled pages, 21 findings were recorded: 5 high and 16 medium. 10 high-intent CTAs were found."
    assert narrative_contradictions(ok, SEO_FINDINGS, "SEO", pages_inspected=5, urls_discovered=19) == []


def test_g01_deterministic_summary_uses_inspected_pages():
    report = SimpleNamespace(document_narratives={}, narrative_mode="deterministic_fallback")
    data = {"findings": SEO_FINDINGS, "pages_inspected": 5, "urls_discovered": 19, "domain": "example.com"}
    summary = _narratives(report, data)[0]
    assert "5 page(s) inspected" in summary
    assert "0 page(s)" not in summary


def test_ai_summary_rejected_falls_back_and_is_disclosed():
    report = SimpleNamespace(
        document_narratives={"seo_pdf": {"executive_summary": SEO_AI_BRIEF, "narrative_mode": "ai_full"}},
        narrative_mode="ai_full",
    )
    data = {"findings": SEO_FINDINGS, "pages_inspected": 5, "urls_discovered": 19}
    _, _, _, book_narratives, is_ai = _narratives(report, data)
    assert book_narratives["SEO"] == ""
    assert is_ai["SEO"] is False
    assert any("Seo book" in n for n in data["reconciliation_notes"])


FORM_REPORT = {
    "form_audit": {
        "forms": [
            {"form_id": "contact-form", "page_url": "https://example.com/", "input_count": 5,
             "input_types": ["text", "email", "tel", "text", "textarea"], "submit_button_text": "SEND MESSAGE"},
            {"form_id": "modal-contact-form", "page_url": "https://example.com/services/ai", "input_count": 5,
             "input_types": ["text", "email", "tel", "text", "textarea"], "submit_button_text": "SEND MESSAGE"},
            {"form_id": "form_1", "page_url": "https://example.com/x", "input_count": 3,
             "input_types": ["text", "select", "select"], "submit_button_text": "FILTER DATABASE"},
        ]
    }
}


def test_g06_no_form_claim_is_withheld_when_forms_exist():
    cro01 = _bf("CRO", "HIGH", "No lead capture, registration, contact, booking, application, quote request, payment, or checkout form was observed")
    other = _bf("CRO", "MEDIUM", "Form inputs lack autocomplete attributes")
    kept, withheld, notes = reconcile_form_claims([cro01, other], FORM_REPORT, g, lambda u: u.replace("https://example.com", "") or "/")
    assert kept == [other]
    assert withheld == [cro01]
    assert "contact-form" in notes[0] and "modal-contact-form" in notes[0]
    assert "not tested" in notes[0]


def test_filter_forms_are_not_lead_capture():
    only_filter = {"form_audit": {"forms": [FORM_REPORT["form_audit"]["forms"][2]]}}
    assert lead_capable_forms(only_filter, g) == []
    cro01 = _bf("CRO", "HIGH", "No contact form was observed on any page")
    kept, withheld, _ = reconcile_form_claims([cro01], only_filter, g, lambda u: u)
    assert kept == [cro01] and withheld == []


def test_g07_wcag_evidence_not_attached_to_geo_findings():
    wcag = EvidenceItem("", "/", "h2", "WCAG 1.3.1 Info and Relationships: Heading outline", "Accessibility scan")
    geo = _bf("GEO", "MEDIUM", "Homepage headings contain no question-form headings")
    cro = _bf("CRO", "HIGH", "Visual contrast and semantic document structure")
    assert _pool_item_fits(wcag, geo) is False
    assert _pool_item_fits(wcag, cro) is True


def test_g04_thesis_counts_owned_findings_and_reports_linked_separately():
    findings = [_bf("GEO", "MEDIUM", "g1")] + [_bf("SEO", "MEDIUM", f"s{i}", pillars=("GEO",)) for i in range(4)]
    for i, f in enumerate(findings):
        f.display_id = f"X-{i}"
    d = SimpleNamespace(
        pillar_scores={"GEO": 56.0}, capabilities=[],
        pillar_findings=lambda p: [f for f in findings if f.pillar == p or p in f.pillars],
        pillar_caps=lambda p: [],
    )
    text = pillar_thesis(d, "GEO")
    assert "0 broken and 1 at-risk finding are owned by this pillar" in text
    assert "4 more from other pillars" in text


def test_geo_capabilities_use_their_own_dimension_scores():
    dims = {
        "entity_clarity": {"score": 72.0},
        "content_extractability": {"score": 41.0},
        "ai_crawler_accessibility": {"score": 90.0},
    }
    report = SimpleNamespace(
        analysis_id="run_x", domain="example.com",
        crawl_manifest=SimpleNamespace(pages=[{"url": "/"}], total_pages_discovered=1),
        geo_readiness=SimpleNamespace(extractability_score=56.0, dimension_scores=dims),
    )
    card = CanonicalScorecardEngine.evaluate_from_report(report, force_recompute=True)
    caps = {c.capability_id: c for c in card.pillars["GEO"].capabilities}
    assert caps["ai_crawler_access"].measured_score == 90.0
    assert caps["entity_intelligence"].measured_score == 72.0
    assert caps["content_extractability"].measured_score == 41.0


def test_geo_capabilities_unmeasured_without_dimension_data():
    report = SimpleNamespace(
        analysis_id="run_y", domain="example.com",
        crawl_manifest=SimpleNamespace(pages=[{"url": "/"}], total_pages_discovered=1),
        geo_readiness=SimpleNamespace(extractability_score=56.0, dimension_scores={}),
    )
    card = CanonicalScorecardEngine.evaluate_from_report(report, force_recompute=True)
    caps = {c.capability_id: c for c in card.pillars["GEO"].capabilities}
    # The composite must not be copied into any capability, including content
    # extractability (§4.6: independent scores; G-04b).
    assert caps["ai_crawler_access"].status == "UNMEASURED"
    assert caps["entity_intelligence"].status == "UNMEASURED"
    assert caps["content_extractability"].status == "UNMEASURED"
    assert caps["content_extractability"].measured_score is None
