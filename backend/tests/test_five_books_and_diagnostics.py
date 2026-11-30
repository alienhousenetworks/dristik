from pathlib import Path
from types import SimpleNamespace

from app.api.routes.audits.enterprise_contract import _extract_crawl_urls, _build_connector_coverage
from app.reports.pdf_generator import BOOK_TEMPLATE_VERSION, _book_cache_path, _read_cached_book_pdf, _write_cached_book_pdf


def test_book_pdf_disk_cache_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setattr("app.reports.pdf_generator._RUNS_ROOT", tmp_path)
    aid = "run_test_cache_01"
    assert _read_cached_book_pdf(aid, "master") is None

    payload = b"%PDF-1.4\n%test-master-book\n"
    _write_cached_book_pdf(aid, "master", payload)

    cached_path = _book_cache_path(aid, "master")
    assert cached_path == tmp_path / aid / "books" / f"master.{BOOK_TEMPLATE_VERSION}.pdf"
    assert cached_path.is_file()
    assert _read_cached_book_pdf(aid, "master") == payload


def test_extract_crawl_urls_preserves_exact_failed_reasons():
    page_ok = SimpleNamespace(url="https://example.com/", status_code=200, error=None, html="<html></html>", title="Home")
    page_403 = SimpleNamespace(url="https://example.com/private", status_code=403, error=None)
    page_err = SimpleNamespace(url="https://example.com/timeout", status_code=504, error="ReadTimeout after 15s")
    manifest = SimpleNamespace(
        discovered_urls=["https://example.com/", "https://example.com/private", "https://example.com/timeout"],
        pages=[page_ok, page_403, page_err],
        failed_urls={"https://example.com/robots": "Blocked by robots.txt"},
    )
    run = SimpleNamespace(
        analysis_id="run_diag_1",
        website_url="https://example.com/",
        status="completed",
        report=SimpleNamespace(crawl_manifest=manifest, external_authority=None, honest_scores=None),
    )

    scope = _extract_crawl_urls(run)
    assert scope["failed_urls_detail"]["https://example.com/private"] == "HTTP 403"
    assert scope["failed_urls_detail"]["https://example.com/timeout"] == "ReadTimeout after 15s"
    assert scope["failed_urls_detail"]["https://example.com/robots"] == "Blocked by robots.txt"

    sources = _build_connector_coverage(run, scope)
    crawl_source = next(s for s in sources if s["source"] == "Website crawl")
    assert crawl_source["failed_urls_detail"]["https://example.com/robots"] == "Blocked by robots.txt"


def test_five_books_finding_routing_and_enterprise_wiring():
    from app.reports.books.data import build_book_data, classify_pillars
    from app.reports.books.render import render_book_html

    # 1. Category routing for TRUST_AUTHORITY, EXTERNAL_AUTHORITY, and AI_SEARCH
    assert classify_pillars("TRUST_AUTHORITY", "Missing trust badges")[0] == "CRO"
    assert classify_pillars("EXTERNAL_AUTHORITY", "Low off-site corroboration")[0] == "GEO"
    assert classify_pillars("AI_SEARCH", "Low conversational citation accuracy")[0] == "AEO"

    # 2. Real ExecutiveReport field paths wired into enterprise_extras
    report = {
        "domain": "shop.example.com",
        "website_url": "https://shop.example.com",
        "crawl_manifest": {
            "pages": [
                {
                    "url": "https://shop.example.com/products/widget?sort_by=price",
                    "rendering_discrepancy": {"has_discrepancy": True},
                    "lcp_ms": 2100,
                    "inp_ms": 140,
                    "cls_score": 0.05,
                },
                {
                    "url": "https://shop.example.com/collections/all?page=2",
                    "rendering_discrepancy": {"has_discrepancy": False},
                    "lcp_ms": 1800,
                },
            ]
        },
        "orphan_pages": {"orphan_count": 3, "orphan_urls": ["https://shop.example.com/old"]},
        "http_status_breakdown": {"count_4xx": 2, "count_5xx": 1},
        "external_authority": {"coverage": [{"source": "reddit", "status": "MEASURED"}]},
        "geo_readiness": {"claims_analysis": {"citable_claims_count": 4}},
        "aeo_intelligence": {
            "summary": {
                "avg_conversational_readiness_score": 72.5,
                "voice_testing_status": "VOICE_SURFACE_UNTESTED",
                "live_evaluation_status": "CONNECTED",
            },
            "live_answer_evaluation": {
                "connection_status": "CONNECTED",
                "total_questions_tested": 12,
                "citation_correctness_rate_pct": 66.7,
                "hallucination_rate_pct": 8.3,
            },
        },
        "cro_audit": {
            "intelligence": {
                "commercial_intelligence": {
                    "ecommerce_audit": {
                        "guest_checkout_supported": True,
                        "coupon_field_friction": "COLLAPSED_ACCORDION",
                        "payment_methods_detected": ["Stripe", "Apple Pay"],
                        "free_shipping_threshold_detected": True,
                        "review_stars_or_count_detected": True,
                        "returns_policy_detected": True,
                    }
                }
            }
        },
        "findings": [
            {"finding_id": "f1", "category": "TRUST_AUTHORITY", "severity": "HIGH", "title": "Missing trust badges"},
            {"finding_id": "f2", "category": "EXTERNAL_AUTHORITY", "severity": "MEDIUM", "title": "Low Reddit citations"},
        ],
    }

    data = build_book_data(report, embed_screens=False)
    assert data.enterprise_extras["seo"]["pages_checked"] == 2
    assert data.enterprise_extras["seo"]["js_disparity_count"] == 1
    assert data.enterprise_extras["seo"]["orphan_pages_count"] == 3
    assert data.enterprise_extras["seo"]["broken_internal_links_count"] == 3
    assert len(data.enterprise_extras["seo"]["param_traps"]) == 1
    assert len(data.enterprise_extras["seo"]["pagination_traps"]) == 1
    assert data.enterprise_extras["geo"]["offsite_corroboration_count"] == 1
    assert data.enterprise_extras["geo"]["has_verifiable_stats"] is True
    assert data.enterprise_extras["aeo"]["live_connection_status"] == "CONNECTED"
    assert data.enterprise_extras["aeo"]["live_tested"] == 12
    assert data.enterprise_extras["aeo"]["conversational_score"] == 72.5
    assert data.enterprise_extras["cro"]["guest_checkout"] is True
    assert data.enterprise_extras["cro"]["payment_methods"] == ["Stripe", "Apple Pay"]

    # 3. All 5 books render cleanly with connected data and no duplicate CRO subchapter
    for book in ("COMPLETE", "SEO", "GEO", "AEO", "CRO"):
        html = render_book_html(report, book)
        assert "shop.example.com" in html
    cro_html = render_book_html(report, "CRO")
    assert "1.9 E-commerce cart/checkout funnel" in cro_html
    assert "Stripe, Apple Pay" in cro_html
