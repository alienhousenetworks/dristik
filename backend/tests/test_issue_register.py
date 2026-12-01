"""Completeness gate for the audit books' issue register.

Every measured problem must reach the register and the book for its pillar;
hypotheses stay separate from findings; every source reconciles.
"""
import re

from app.reports.books.data import build_book_data
from app.reports.books.issue_register import URL_CAP_PDF, filter_issues
from app.reports.books.render import render_book_html


def _report():
    many = [{"page_url": f"https://shop.example.com/products/p{i}", "url": f"https://cdn.example.com/p{i}.png",
             "has_alt": True, "is_empty_alt": False, "has_dimensions": True, "format": "png",
             "is_modern_format": False, "is_insecure_http": False} for i in range(URL_CAP_PDF + 50)]
    return {
        "domain": "shop.example.com",
        "website_url": "https://shop.example.com",
        "findings": [
            {"finding_id": "F-META", "category": "TECHNICAL_SEO", "severity": "HIGH",
             "title": "1 page(s) are missing a meta description.", "affected_urls": ["https://shop.example.com/a"],
             "verification_notes": "[AI Review: CONFIRMED] The description tag is absent from the rendered head."},
            {"finding_id": "F-ICP", "category": "COMPETITIVE", "severity": "MEDIUM", "agent_id": "business.icp.v3",
             "title": "Declared target audience is general consumers seeking widgets."},
            {"finding_id": "F-FORM", "category": "UX_CONVERSION", "severity": "MEDIUM", "title": "One crawled form exposes 30 fields."},
        ],
        "meta_rollup": {
            "missing_descriptions": [{"url": "https://shop.example.com/a", "text": "", "char_length": 0}],
            "too_long_titles": [{"url": "https://shop.example.com/b", "text": "A very long title " * 5, "char_length": 85, "pixel_length": 700}],
            "optimal_titles": [{"url": "https://shop.example.com/", "text": "Shop", "char_length": 40}],
            "title_summary": "3 titles evaluated.",
        },
        "wcag_audit": {"violations": [
            {"rule_id": "WCAG_1_1_1", "wcag_criterion": "1.1.1 Non-text Content", "level": "A", "severity": "MEDIUM",
             "description": "Image lacks alt", "selector": "img", "url": "https://shop.example.com/b", "recommendation": "Add alt text."},
            {"rule_id": "WCAG_2_4_4", "wcag_criterion": "2.4.4 Link Purpose", "level": "A", "severity": "HIGH",
             "description": "Link text is 'click here'", "selector": "a", "url": "https://shop.example.com/c", "recommendation": "Use descriptive link text."},
        ]},
        "diagnostic_inventory": {"records": [
            {"diagnostic_id": "DIAG-1", "chapter_title": "On-Page SEO & Metadata Quality", "subchapter": "Hreflang Reciprocity",
             "status": "FAILED", "severity": "HIGH", "status_reason": "2 pages lack return links.", "affected_urls": ["https://shop.example.com/de"], "affected_count": 1},
            {"diagnostic_id": "DIAG-2", "chapter_title": "Indexability", "subchapter": "HTTP 200", "status": "PASSED", "status_reason": "All 200."},
            {"diagnostic_id": "DIAG-3", "chapter_title": "Backlinks", "subchapter": "Referring domains", "status": "NOT_CONNECTED",
             "status_reason": "No backlink connector.", "required_data_sources": ["backlink_api"]},
            {"diagnostic_id": "DIAG-4", "chapter_title": "International", "subchapter": "Geo targeting", "status": "NOT_APPLICABLE"},
        ]},
        "scores": {"category_scores": {"SCHEMA": {"check_results": [
            {"check_id": "breadcrumb", "name": "BreadcrumbList Matches Visible Trail", "status": "DEFICIT", "weight": 2,
             "evidence": [{"url": "https://shop.example.com/c", "status": "FAIL", "detail": "No breadcrumb schema."}]},
            {"check_id": "org", "name": "Organization schema present", "status": "PASS"},
            {"check_id": "gtin", "name": "GTIN present", "status": "NOT_MEASURED"},
        ]}}},
        "media_assets": {"total_images_analyzed": len(many), "flagged_images": many},
        "crawl_manifest": {
            "pages": [{"url": "https://shop.example.com/a", "status_code": 404, "viewport": "width=device-width", "html_lang": "en"}],
            "link_check_summary": {"candidates": 10, "checked": 8, "broken_internal_count": 1,
                                   "broken_internal": [{"url": "https://shop.example.com/gone", "status_code": 404, "linked_from": ["https://shop.example.com/"]}]},
            "untested_discovered_urls": ["https://shop.example.com/x", "https://shop.example.com/y"],
            "orphan_urls": ["https://shop.example.com/old"],
        },
        "orphan_pages": {"status": "UNMEASURED"},
        "contradictions": [{"id": "c0", "contradiction_type": "schema_identity_conflict", "declared_type": "Organization.name",
                            "detected_type": "og:title", "confidence": 0.9, "reason": "Names differ.",
                            "evidence": [{"url": "https://shop.example.com/", "element": "og:title", "value": "Widgets"}]}],
        "exploratory_hypotheses": [
            {"finding_id": "F-META", "category": "TECHNICAL_SEO", "title": "1 page(s) are missing a meta description."},
            {"finding_id": "H-1", "category": "UX_CONVERSION", "title": "Checkout abandonment is driven by surprise shipping fees",
             "description": "Shipping cost appears only at the last step.", "confidence": 0.45,
             "source_integrity_label": "SINGLE_SOURCE_UNVERIFIED", "acceptance_criteria": "GA4 funnel shows drop-off at the shipping step."},
        ],
        "hypotheses_matrix": [{"id": "hyp_1", "statement": "Mobile visitors leave because the hero CTA is below the fold.", "domain": "CONVERSION",
                               "posterior_confidence": 0.4, "prior_probability": 0.5, "status": "inconclusive",
                               "required_telemetry": ["GA4 Conversion Funnels"], "recommended_action": "Run a hero CTA A/B test."}],
        "ai_search_matrix": [{"query": "What does the shop sell?", "score": 3, "gap_analysis": "No category statement on the homepage."},
                             {"query": "Where do you ship?", "score": 8}],
        "geo_readiness": {"question_graph_50": {"questions": [
            {"question": "Do you ship to Canada?", "status": "UNSUPPORTED", "category": "Logistics", "recommended_answer": "State shipping countries."},
            {"question": "What is the shop?", "status": "SUPPORTED"},
        ]}},
    }


def test_register_reconciles_and_captures_every_source():
    d = build_book_data(_report(), embed_screens=False)
    reg = d.register
    assert reg.recon, "every source must be reconciled"
    for row in reg.recon:
        assert row.balanced, f"{row.source}: measured {row.measured} != placed"

    titles = {i.title for i in reg.issues}
    assert "Hreflang Reciprocity" in titles                     # failed diagnostic
    assert "BreadcrumbList Matches Visible Trail" in titles     # deficit scoring check
    assert any(t.startswith("WCAG 2.4.4") for t in titles)      # every WCAG criterion
    assert any(i.key == "link:broken_internal" and i.instances[0].path == "/gone" for i in reg.issues)
    assert any(i.key == "page:4xx" for i in reg.issues)
    assert any(i.key == "q:UNSUPPORTED" for i in reg.issues)
    assert any(i.key.startswith("aiq:") and i.analysis_is_ai for i in reg.issues)
    assert any(i.key.startswith("contra:") for i in reg.issues)
    assert {n.name for n in reg.not_tested} >= {"Referring domains", "GTIN present"}
    assert any(p.name == "Organization schema present" for p in reg.passed)

    # Detail rows link to the confirmed finding instead of becoming a second defect.
    meta_rows = [i for i in reg.issues if i.key == "meta:missing_descriptions"]
    assert meta_rows and meta_rows[0].finding_ref == "SEO-01"
    assert reg.tier_counts(None)["HIGH"] >= 1

    # Unverified orphan candidates from a sampled crawl are coverage, not defects.
    assert not any(i.key == "arch:orphan" for i in reg.issues)
    assert reg.coverage["orphan_candidates"] == ["/old"]
    assert reg.coverage["untested_discovered_urls"] == ["/x", "/y"]


def test_business_notes_and_hypotheses_stay_out_of_findings():
    d = build_book_data(_report(), embed_screens=False)
    assert [f.title for f in d.business_context] == ["Declared target audience is general consumers seeking widgets."]
    assert all(not f.title.startswith("Declared target audience") for f in d.findings)
    assert d.findings[0].ai_review.startswith("Confirmed:")

    hyps = d.register.hypotheses
    statements = [h.statement for h in hyps]
    assert "1 page(s) are missing a meta description." not in statements  # duplicate of a confirmed finding
    shipping = next(h for h in hyps if h.statement.startswith("Checkout abandonment"))
    assert shipping.hid.startswith("HYP-")
    assert shipping.supporting and shipping.confidence == 0.45
    assert any("single detector" in w for w in shipping.why_unverified)
    assert any("0.60" in w for w in shipping.why_unverified)
    assert shipping.validate_with == ["GA4 funnel shows drop-off at the shipping step."]
    matrix = next(h for h in hyps if h.source == "Hypotheses matrix")
    assert matrix.validate_with[0] == "Connect GA4 Conversion Funnels"
    issue_titles = {i.title for i in d.register.issues}
    assert not issue_titles & set(statements)


def test_each_book_prints_its_full_register_and_hypotheses():
    report = _report()
    d = build_book_data(report, embed_screens=False)
    for book in ("COMPLETE", "SEO", "GEO", "AEO", "CRO"):
        html = render_book_html(report, book)
        pillar = None if book == "COMPLETE" else book
        for i in d.register.for_pillar(pillar):
            target = f'id="f-{i.iid.lower()}"' if i.is_finding else f'id="i-{i.iid.lower()}"'
            assert target in html, f"{book} book is missing {i.iid}"
        for h in d.register.hypotheses_for(pillar):
            assert f'id="h-{h.hid.lower()}"' in html
        assert "Completeness reconciliation" in html and "Mismatch" not in html
        assert "Unverified hypotheses" in html
    complete = render_book_html(report, "COMPLETE")
    assert "Business-profile notes (context, not defects)" in complete
    assert "Buyer-query answer quality" in complete
    assert "Entity identity conflicts" in complete


def test_pdf_caps_urls_per_issue_and_points_to_full_list():
    report = _report()
    d = build_book_data(report, embed_screens=False)
    fmt = next(i for i in d.register.issues if i.key == "img:format")
    assert len(fmt.instances) == URL_CAP_PDF + 50
    html = render_book_html(report, "SEO")
    block = html.split(f'id="i-{fmt.iid.lower()}"', 1)[1]
    table_html, after = block.split("</table>", 1)
    assert len(re.findall(r"<tr>", table_html.split("<tbody>", 1)[1])) == URL_CAP_PDF
    assert "+50 more affected URL(s)" in after.split("</div>", 1)[0]


def test_filter_issues():
    d = build_book_data(_report(), embed_screens=False)
    reg = d.register
    assert all(i.in_pillar("CRO") for i in filter_issues(reg.issues, pillar="CRO"))
    assert all(i.tier == "HIGH" for i in filter_issues(reg.issues, tier="high"))
    assert filter_issues(reg.issues, q="/gone")
    payload = reg.to_dict()
    assert payload["issues"][0]["tier_label"] and "balanced" in payload["recon"][0]
