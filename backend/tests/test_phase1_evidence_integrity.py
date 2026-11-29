"""Phase 1 (P0) Evidence Integrity & Factual Correctness Regression Suite.

Covers all 6 Phase 1 workstreams and 8 acceptance criteria:
- 1.1 GEO fabricated commercial claims (citation_gap.py)
- 1.2 GEO passage rewriting (citation_passages.py)
- 1.3 Structured evidence serialization (serializer.py, cro/engine.py, cro/reporting.py, cro/reports/builder.py)
- 1.4 Numeric and placeholder validation (shared.py, narrative_validator.py)
- 1.5 Misleading verified labels (models.py, narrative_validator.py)
- 1.6 SEO template dictionary access (seo_audit_book.html + all templates)
"""
from __future__ import annotations

import pathlib
import re
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from jinja2 import Environment, FileSystemLoader

from app.core.inference.schemas.shared import (
    strip_ungrounded_numbers,
    validate_numeric_claims_against_evidence,
)
from app.cro.engine import build_from_executive_report
from app.cro.reporting import CroReportGenerator
from app.domain.enums import Category, Severity, VerificationStatus
from app.domain.evidence.models import Evidence, EvidenceRef
from app.domain.evidence.serializer import (
    contains_python_object_repr,
    format_evidence_summary,
    serialize_evidence_item,
    serialize_evidence_list,
)
from app.domain.models import BusinessProfile, Finding, FindingEvidence, PageEvidence
from app.geo.citation_gap import GeoCitationGapEngine
from app.geo.citation_passages import (
    CitationPassageAnalyzer,
    classify_passage_kind,
    validate_factual_preservation,
)
from app.reports.narrative_validator import (
    detect_release_blocking_tokens,
    validate_and_hydrate_bundle,
    verified_findings_for_reporting,
)


# ---------------------------------------------------------------------------
# 1.1 GEO fabricated commercial claims
# ---------------------------------------------------------------------------

def test_1_1_citation_gap_never_fabricates_commercial_or_security_claims():
    engine = GeoCitationGapEngine()
    benchmark = [
        SimpleNamespace(
            query_text="Acme pricing plans",
            category="pricing",
            was_cited=False,
            competitor_cited_instead="rival.com",
            source_domains=["g2.com"],
        ),
        SimpleNamespace(
            query_text="Acme security compliance",
            category="enterprise_trust",
            was_cited=False,
            competitor_cited_instead="rival.com",
            source_domains=["trustradius.com"],
        ),
        SimpleNamespace(
            query_text="Acme API and developer features",
            category="features",
            was_cited=False,
            competitor_cited_instead="rival.com",
            source_domains=["github.com"],
        ),
    ]
    pages = [
        PageEvidence(
            url="https://acme-bakery.com/",
            title="Acme Artisan Bakery",
            h1=["Fresh Sourdough Bread Baked Daily"],
            body_text="Acme Artisan Bakery bakes sourdough bread and pastries in Portland.",
        )
    ]
    report = engine.analyze_citation_gaps(
        target_domain="acme-bakery.com",
        brand_name="Acme Bakery",
        competitor_domains=["rival.com"],
        pages=pages,
        benchmark_results=benchmark,
    )

    serialized = report.model_dump_json()
    for forbidden in (
        "$49/month",
        "49.00",
        "14-day trial",
        "SOC 2 Type II",
        "99.9%",
        "TLS 1.3",
        "AES-256",
        "GraphQL API",
        "webhooks",
        "enterprise platform",
        "30 days of implementation",
    ):
        assert forbidden.lower() not in serialized.lower(), f"Fabricated claim leaked: {forbidden}"

    for gap in report.gaps:
        # Pricing / enterprise_trust / features are NOT in evidence for a bakery
        assert gap.actionable_copy_snippet is None
        assert gap.actionable_schema_patch is None
        assert gap.actionable_llms_txt_entry is None
        assert gap.category in gap.unsupported_claim_categories
        assert any(
            s.claim_type == gap.category and s.status == "NOT_IN_EVIDENCE"
            for s in gap.grounded_statements
        )


def test_1_1_citation_gap_emits_grounded_copy_with_evidence_ids_when_supported():
    engine = GeoCitationGapEngine()
    benchmark = [
        SimpleNamespace(
            query_text="CloudSync pricing",
            category="pricing",
            was_cited=False,
            competitor_cited_instead="other.io",
            source_domains=["g2.com"],
        )
    ]
    pages = [
        PageEvidence(
            url="https://cloudsync.io/pricing",
            title="CloudSync Pricing",
            h1=["CloudSync Transparent Pricing"],
            body_text="CloudSync Starter plan costs $19/month for small teams.",
        )
    ]
    profile = BusinessProfile(
        business_name="CloudSync",
        industry="Data Synchronization",
        products=["CloudSync Starter"],
        evidence_status="verified",
    )
    report = engine.analyze_citation_gaps(
        target_domain="cloudsync.io",
        brand_name="CloudSync",
        competitor_domains=["other.io"],
        pages=pages,
        benchmark_results=benchmark,
        business_profile=profile,
    )
    assert len(report.gaps) == 1
    gap = report.gaps[0]
    assert gap.actionable_copy_snippet is not None
    assert "$19/month" in gap.actionable_copy_snippet
    assert "$49/month" not in gap.actionable_copy_snippet
    assert len(gap.evidence_ids) >= 1
    assert any(s.claim_type == "pricing" and s.status == "SUPPORTED" and s.evidence_ids for s in gap.grounded_statements)


# ---------------------------------------------------------------------------
# 1.2 GEO passage rewriting
# ---------------------------------------------------------------------------

def test_1_2_passage_analyzer_preserves_original_and_never_blind_prefixes():
    analyzer = CitationPassageAnalyzer(brand_name="Acme Corp")
    faq_text = (
        "Yes, you can export your invoice history from the billing tab in CSV format "
        "whenever your accounting team needs monthly reconciliation records."
    )
    review_text = (
        '"Best decision we made this year — their team helped us migrate twenty stores '
        'without downtime and zero lost orders." — Verified Customer'
    )
    standard_text = (
        "We build custom cloud infrastructure and cutting-edge backend services for logistics "
        "companies across North America using Python and Kubernetes."
    )
    pages = [
        PageEvidence(
            url="https://acme.com/faq",
            body_text=f"{faq_text}\n\n{review_text}",
        ),
        PageEvidence(
            url="https://acme.com/about",
            body_text=standard_text,
        ),
    ]
    res = analyzer.analyze(pages, brand_name="Acme Corp")

    assert res.rewrite_recommendations == []
    assert res.rewrite_status == "NOT_CONFIGURED"
    for p in res.passages:
        assert p.rewrite_recommendation is None
        assert not (p.rewrite_recommendation or "").startswith("Acme Corp provides ")
    # FAQ and review must be excluded from company-claim rewriting
    kinds = {p.passage_kind for p in res.passages}
    assert "faq_answer" in kinds or classify_passage_kind(faq_text) == "faq_answer"
    assert "review_or_testimonial" in kinds or classify_passage_kind(review_text) == "review_or_testimonial"


def test_1_2_factual_preservation_rejects_blind_prefix_and_hallucinated_numbers():
    orig = "We build custom logistics software using Python and PostgreSQL for regional carriers."
    ok_blind, reason_blind = validate_factual_preservation(orig, f"Acme provides {orig}", "Acme")
    assert not ok_blind and reason_blind == "blind_brand_prefixing"

    ok_num, reason_num = validate_factual_preservation(
        orig,
        "Acme builds custom logistics software with Python and PostgreSQL delivering 99.9% uptime and SOC 2 Type II compliance.",
        "Acme",
    )
    assert not ok_num

    ok_good, _ = validate_factual_preservation(
        orig,
        "Acme develops custom logistics software using Python and PostgreSQL for regional freight carriers.",
        "Acme",
    )
    assert ok_good


@pytest.mark.asyncio
async def test_1_2_llm_rewrite_failure_omits_card_and_reports_status():
    analyzer = CitationPassageAnalyzer(brand_name="Acme")
    pages = [
        PageEvidence(
            url="https://acme.com/about",
            body_text="We build custom logistics software using Python and PostgreSQL for regional freight carriers across Europe.",
        )
    ]
    res = analyzer.analyze(pages, brand_name="Acme")
    broken_router = MagicMock()
    broken_router.generate_structured = AsyncMock(side_effect=RuntimeError("LLM unavailable"))

    with patch("app.geo.citation_passages.settings") as mock_settings:
        mock_settings.has_active_llm_key = True
        enriched = await analyzer.enrich_rewrites_with_llm(res, broken_router, "Acme", "acme.com")

    assert enriched.rewrite_status == "FAILED"
    assert enriched.rewrite_recommendations == []


# ---------------------------------------------------------------------------
# 1.3 Structured evidence serialization
# ---------------------------------------------------------------------------

def test_1_3_shared_serializer_preserves_all_required_fields_and_no_repr():
    ev_ref = EvidenceRef(
        source_type="crawl",
        source_id="ev_001",
        evidence_hash="abc123",
        url="https://example.com/pricing",
        selector="h1.hero",
    )
    fe = FindingEvidence(
        evidence_id="EV_101",
        url="https://example.com/pricing",
        element="h1",
        selector="h1.hero",
        value="Pricing",
        observed_value="Missing primary CTA above the fold",
        expected_condition="Visible primary CTA within 600px viewport",
        test_method="dom_parser",
        collection_timestamp="2026-11-29T10:00:00Z",
        source="dom",
        evidence_ref=ev_ref,
    )
    out = serialize_evidence_item(fe, audit_id="audit_99", page_id="page_7")
    for key in (
        "evidence_id",
        "audit_id",
        "page_id",
        "url",
        "element_or_selector",
        "observed_value",
        "expected_condition",
        "collection_method",
        "timestamp",
        "source_type",
        "raw_evidence_ref",
    ):
        assert key in out
    assert out["evidence_id"] == "EV_101"
    assert out["audit_id"] == "audit_99"
    assert out["page_id"] == "page_7"
    assert out["url"] == "https://example.com/pricing"
    assert out["element_or_selector"] == "h1.hero"
    assert out["observed_value"] == "Missing primary CTA above the fold"
    assert out["expected_condition"] == "Visible primary CTA within 600px viewport"
    assert out["collection_method"] == "dom_parser"
    assert out["timestamp"] == "2026-11-29T10:00:00Z"
    assert out["source_type"] == "dom"
    assert isinstance(out["raw_evidence_ref"], dict)

    summary = format_evidence_summary([fe])
    assert not contains_python_object_repr(summary)
    assert "FindingEvidence(" not in summary
    assert "[EV_101]" in summary


def test_1_3_cro_engine_and_reporting_never_leak_python_repr():
    fe = FindingEvidence(
        evidence_id="EV_CRO_1",
        url="https://shop.example.com/cart",
        selector="form#checkout",
        observed_value="Submit button missing accessible label",
        expected_condition="Explicit button text",
        test_method="cro_dom_check",
    )
    finding = Finding(
        finding_id="find_cro_1",
        category=Category.UX_CONVERSION,
        severity=Severity.HIGH,
        title="Checkout submit button lacks accessible label",
        description="Observed unlabeled submit button on cart page.",
        evidence=[fe],
        evidence_ids=["EV_CRO_1"],
        rule_id="cro_form_label",
        verified_state="VERIFIED",
    )
    report = SimpleNamespace(
        analysis_id="audit_cro_42",
        domain="shop.example.com",
        website_url="https://shop.example.com",
        findings=[finding],
        crawl_manifest=SimpleNamespace(pages=[], total_pages_discovered=1),
        page_reports=[],
        business_profile=None,
        google_performance=None,
        wcag_report=None,
        competitor_domains=[],
    )
    intel = build_from_executive_report(report)
    html_out = CroReportGenerator().render_html_report(intel, domain="shop.example.com")
    assert not contains_python_object_repr(html_out)
    assert "FindingEvidence(" not in html_out
    assert any(f.evidence_items for f in intel.findings)


# ---------------------------------------------------------------------------
# 1.4 Numeric and placeholder validation
# ---------------------------------------------------------------------------

def test_1_4_numeric_span_validation_rejects_loose_digit_match():
    # "30" appears in an unrelated copyright/post count — must NOT validate a 30-day guarantee!
    evidence = [
        {
            "evidence_id": "EV_PAGE_1",
            "url": "https://example.com/blog",
            "observed_value": "Showing 30 blog posts published since 2024.",
        }
    ]
    cleaned, matches = validate_numeric_claims_against_evidence(
        "The company offers a 30-day guarantee on every subscription.",
        evidence,
    )
    assert cleaned == ""
    assert "[metric not in evidence]" not in cleaned
    assert len(matches) == 1 and matches[0].status == "NOT_IN_EVIDENCE"

    # When evidence actually supports the exact duration + guarantee in the same span, it passes:
    supported_ev = [
        {
            "evidence_id": "EV_PAGE_2",
            "url": "https://example.com/pricing",
            "observed_value": "All plans include a 30-day money-back guarantee.",
        }
    ]
    cleaned_ok, matches_ok = validate_numeric_claims_against_evidence(
        "All plans include a 30-day guarantee.",
        supported_ev,
    )
    assert "30-day guarantee" in cleaned_ok
    assert len(matches_ok) == 1 and matches_ok[0].status == "SUPPORTED" and matches_ok[0].evidence_id == "EV_PAGE_2"


def test_1_4_narrative_validator_fails_on_release_blocking_placeholders_and_reprs():
    for bad in (
        "Traffic grew by [metric not in evidence].",
        "See FindingEvidence(evidence_id='EV_1') for details.",
        "Contact {{unknown.token}} today.",
        "Empty citation [] leaked.",
    ):
        assert detect_release_blocking_tokens(bad), f"Failed to detect blocking token in: {bad}"

    bundle = {
        "executive_summary": "Conversion improved by [metric not in evidence]. Verified summary remains.",
        "chapters": [],
        "slides": [],
    }
    hydrated, val = validate_and_hydrate_bundle(
        bundle,
        verified_finding_ids=set(),
        scorecard_vars={"brand.name": "Acme"},
    )
    assert "[metric not in evidence]" not in hydrated["executive_summary"]
    assert val.passed is False
    assert val.release_blocking_tokens


# ---------------------------------------------------------------------------
# 1.5 Misleading verified labels
# ---------------------------------------------------------------------------

def test_1_5_finding_defaults_unverified_and_7_gate_filter_enforced():
    # Default Finding must NOT be VERIFIED out of the box
    default_f = Finding(
        finding_id="find_default",
        category=Category.TECHNICAL_SEO,
        severity=Severity.MEDIUM,
        title="Default finding",
    )
    assert default_f.verified_state == "UNVERIFIED"
    assert default_f.verification_status == VerificationStatus.PROVISIONAL

    valid_f = Finding(
        finding_id="find_valid",
        audit_id="audit_A",
        category=Category.TECHNICAL_SEO,
        severity=Severity.HIGH,
        title="Valid finding",
        evidence_ids=["EV_1"],
        rule_id="seo_h1_missing",
        verified_state="VERIFIED",
        verification_status=VerificationStatus.VERIFIED,
        adversarial_reviewed=True,
    )
    no_ev_f = Finding(
        finding_id="find_no_ev",
        audit_id="audit_A",
        category=Category.TECHNICAL_SEO,
        severity=Severity.HIGH,
        title="Missing evidence",
        rule_id="seo_h1_missing",
        verified_state="VERIFIED",
        adversarial_reviewed=True,
    )
    cross_audit_f = Finding(
        finding_id="find_cross_audit",
        audit_id="audit_OTHER",
        category=Category.TECHNICAL_SEO,
        severity=Severity.HIGH,
        title="Cross audit",
        evidence_ids=["EV_1"],
        rule_id="seo_h1_missing",
        verified_state="VERIFIED",
        adversarial_reviewed=True,
    )
    dangling_ev_f = Finding(
        finding_id="find_dangling",
        audit_id="audit_A",
        category=Category.TECHNICAL_SEO,
        severity=Severity.HIGH,
        title="Dangling evidence",
        evidence_ids=["EV_DOES_NOT_EXIST"],
        rule_id="seo_h1_missing",
        verified_state="VERIFIED",
        adversarial_reviewed=True,
    )
    no_rule_f = Finding(
        finding_id="find_no_rule",
        audit_id="audit_A",
        category=Category.TECHNICAL_SEO,
        severity=Severity.HIGH,
        title="No rule provenance",
        evidence_ids=["EV_1"],
        verified_state="VERIFIED",
        adversarial_reviewed=True,
    )
    unreviewed_f = Finding(
        finding_id="find_unreviewed",
        audit_id="audit_A",
        category=Category.TECHNICAL_SEO,
        severity=Severity.HIGH,
        title="Not critic reviewed",
        evidence_ids=["EV_1"],
        rule_id="seo_h1_missing",
        verified_state="VERIFIED",
        adversarial_reviewed=False,
    )
    unverified_f = Finding(
        finding_id="find_unverified",
        audit_id="audit_A",
        category=Category.TECHNICAL_SEO,
        severity=Severity.HIGH,
        title="Unverified state",
        evidence_ids=["EV_1"],
        rule_id="seo_h1_missing",
        verified_state="UNVERIFIED",
        adversarial_reviewed=True,
    )

    report = SimpleNamespace(
        audit_id="audit_A",
        critic_review_required=True,
        evidence_ledger={"EV_1": {"id": "EV_1", "audit_id": "audit_A"}},
        findings=[
            valid_f,
            no_ev_f,
            cross_audit_f,
            dangling_ev_f,
            no_rule_f,
            unreviewed_f,
            unverified_f,
        ],
    )
    eligible = verified_findings_for_reporting(report)
    assert [f.finding_id for f in eligible] == ["find_valid"]


# ---------------------------------------------------------------------------
# 1.6 SEO template dictionary access
# ---------------------------------------------------------------------------

def test_1_6_seo_template_dict_copy_key_renders_value_not_method():
    tpl_dir = pathlib.Path(__file__).resolve().parents[1] / "app" / "seo" / "reporting" / "templates"
    env = Environment(loader=FileSystemLoader(str(tpl_dir)))
    source = (tpl_dir / "seo_audit_book.html").read_text(encoding="utf-8")
    assert "{{ sec.copy }}" not in source

    # Render the exact section loop snippet with a dict `sec`
    snippet = env.from_string(
        "{% for sec in pg.sections %}"
        "<p>{{ sec.get('name', '') if sec is mapping else sec.name }}</p>"
        "<p>{{ sec.get('copy', '') if sec is mapping else sec.copy }}</p>"
        "{% endfor %}"
    )
    rendered = snippet.render(pg={"sections": [{"name": "Hero", "copy": "Verified section copy."}]})
    assert "Verified section copy." in rendered
    assert "built-in method copy" not in rendered


def test_1_6_no_bare_dict_method_collisions_in_any_template():
    app_dir = pathlib.Path(__file__).resolve().parents[1] / "app"
    # Match bare .copy / .items / .keys / .values / .get / .pop / .update / .clear NOT followed by '('
    bare_method_re = re.compile(r"\{\{[^}]*\.(copy|items|keys|values|get|pop|update|clear)\b(?!\s*\()")
    offenders = []
    for path in list(app_dir.rglob("*.html")) + list(app_dir.rglob("*.j2")) + list(app_dir.rglob("*.jinja2")):
        text = path.read_text(encoding="utf-8")
        for idx, line in enumerate(text.splitlines(), start=1):
            if bare_method_re.search(line):
                offenders.append(f"{path.name}:{idx}: {line.strip()}")
    assert offenders == [], f"Bare Jinja dict method collisions found: {offenders}"
