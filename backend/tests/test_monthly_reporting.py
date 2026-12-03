"""Verification tests for Monthly SEO Reporting (13-page PDF, CSV/XLSX, Aggregator, GBP)."""
from __future__ import annotations

import pytest

from app.connectors.authority.providers.base import CollectContext
from app.connectors.authority.providers.gbp import METRICS, METRIC_NAMES, _sum_metrics
from app.reporting.monthly import (
    MonthlyPdfRenderer,
    MonthlyReportAggregator,
    MonthlyReportRequest,
    MonthlySpreadsheetExporter,
    WhiteLabelBrand,
)


def _sample_bundle():
    return {
        "domain": "seoaudit.software",
        "audit_id": "aud_test_oct2026",
        "scorecard": {"overall_score": 82},
        "findings": [
            {"severity": "critical", "title": "Fully Loaded Time", "remediation": "Compress images and defer scripts."},
            {"severity": "high", "title": "Some H2 tags length is too long", "remediation": "Keep headings 20-60 chars."},
            {"severity": "medium", "title": "Missing image alt text", "remediation": "Add descriptive alt attributes."},
        ],
    }


def _sample_request():
    return MonthlyReportRequest(
        period_start="2026-10-01",
        period_end="2026-10-31",
        brand=WhiteLabelBrand(
            prepared_for="SEO Software",
            client_domain="seoaudit.software",
            prepared_by="SEO Audit Software",
            agency_domain="seoaudit.software",
        ),
        brand_terms=["seoaudit", "brandseotools"],
        overrides={
            "gsc": {
                "clicks": 196,
                "prev_clicks": 135,
                "last_year_clicks": 244,
                "impressions": 282223,
                "prev_impressions": 265444,
                "last_year_impressions": 355878,
                "ctr": 0.0007,
                "prev_ctr": 0.0005,
                "last_year_ctr": 0.0007,
                "position": 27.8,
                "prev_position": 22.8,
                "last_year_position": 54.4,
                "device_impressions": {"Desktop": 84, "Mobile": 15, "Tablet": 1},
                "daily_clicks_current": [{"date": f"2026-10-{d:02d}", "value": d % 12 + 2} for d in range(1, 32)],
                "daily_clicks_previous": [{"date": f"2026-09-{d:02d}", "value": d % 8 + 1} for d in range(1, 31)],
                "top_queries": [
                    {"query": "seo report generator", "page": "/seo-report/", "impressions": 2316, "clicks": 3, "ctr": 0.0013, "position": 16.0},
                    {"query": "seo audit software", "page": "/", "impressions": 2636, "clicks": 18, "ctr": 0.0068, "position": 3.6},
                ],
                "top_pages": [
                    {"page": "/", "top_search": "seo audit", "clicks": 57, "prev_clicks": 20, "impressions": 3357, "ctr": 0.017, "position": 32.7},
                    {"page": "/branded-seo-tools/", "top_search": "brandseotools", "clicks": 9, "prev_clicks": 19, "impressions": 563, "ctr": 0.016, "position": 8.9},
                ],
            },
            "ga4": {
                "visits": 914,
                "prev_visits": 542,
                "last_year_visits": 722,
                "organic_visits": 251,
                "people": 685,
                "prev_people": 446,
                "new_people": 671,
                "engaged_visits_pct": 45.0,
                "key_events_count": 0,
                "last_key_event_label": "May 2026",
                "channels": [
                    {"channel": "Direct", "visits": 556, "share_pct": 60.8},
                    {"channel": "Organic Search", "visits": 251, "share_pct": 27.5},
                    {"channel": "AI Assistant", "visits": 3, "share_pct": 0.3},
                ],
                "top_landing_pages": [{"page": "/", "visits": 296, "share_pct": 32.4}],
                "monthly_visits_events": [
                    {"month_label": "Sep 2026", "visits": 542, "key_events": 0},
                    {"month_label": "Oct 2026", "visits": 914, "key_events": 0},
                ],
            },
            "leads": {"total": 6, "prev_total": 0},
            "gbp": {
                "connected": True,
                "views_maps": 169,
                "views_maps_prev": 94,
                "views_search": 67,
                "views_search_prev": 57,
                "direction_requests": 35,
                "direction_requests_prev": 33,
                "website_clicks": 3,
                "website_clicks_prev": 2,
                "calls": 0,
                "messages": 0,
                "bookings": 0,
                "daily_views": [{"date": "2026-10-01", "value": 30}, {"date": "2026-10-02", "value": 81}],
            },
            "rank_tracking": {
                "total_tracked": 64,
                "not_in_top_50": 40,
                "keywords": [
                    {"keyword": "seo audit software", "position": 1, "ranking_page": "/"},
                    {"keyword": "seo report tool", "position": 11, "ranking_page": "/"},
                ],
            },
            "backlinks": {
                "referring_domains": 147,
                "backlinks_total": 781,
                "follow_pct": 100.0,
                "authority_score": 259,
                "delta_rows": [{"referring_domain": "smashingmagazine.com", "authority": 90, "status": "New", "anchor_text": "seo audit tool"}],
            },
            "technical_health_checks": [
                {"check": "Crawl errors (4xx + 5xx)", "current": 12, "previous": 18, "lower_is_better": True},
                {"check": "LCP p75 (sec)", "current": 1.9, "previous": 2.4, "lower_is_better": True},
            ],
            "ai_visibility": [
                {"prompt": "best free seo audit tool", "chatgpt": "Cited", "perplexity": "Cited", "google_aio": "-", "gemini": "Cited", "cited_url": "/tools/seo-audit/"},
            ],
        },
    )


def test_aggregator_metrics_quick_wins_and_honest_tracking():
    data = MonthlyReportAggregator.build(_sample_bundle(), _sample_request())

    assert data.organic_clicks.mom_pct == 45.2
    assert data.organic_clicks.yoy_pct == -19.7
    assert data.website_visits.mom_pct == 68.6
    assert data.gbp.views_total == 236
    assert data.ga4_key_events_tracked is False

    # Quick win formula: 2316 * (0.08 - 0.0013) = 182
    assert len(data.quick_wins) == 1
    assert data.quick_wins[0].query == "seo report generator"
    assert data.quick_wins[0].extra_clicks == 182

    # CTR opportunity: pos 3.6 with 0.68% CTR
    assert len(data.ctr_opportunities) == 1
    assert data.ctr_opportunities[0].query == "seo audit software"

    # Gainers & losers
    assert data.biggest_gainers[0].page == "/"
    assert data.biggest_losers[0].page == "/branded-seo-tools/"


def test_pdf_renderer_outputs_all_13_pages_and_svg_charts():
    data = MonthlyReportAggregator.build(_sample_bundle(), _sample_request())
    html_doc = MonthlyPdfRenderer.render_html(data)

    assert html_doc.count('<section class="page') == 13
    assert "<svg " in html_doc
    assert "SEO Audit Software" in html_doc
    assert "Not tracked" in html_doc
    assert "13 / 13" in html_doc


def test_spreadsheet_csv_exporter_includes_all_template_sections():
    data = MonthlyReportAggregator.build(_sample_bundle(), _sample_request())
    csv_text = MonthlySpreadsheetExporter.export_csv(data)

    for section in [
        "Headline Metrics",
        "Top Queries (GSC)",
        "Top Pages (GSC)",
        "Tracked Keywords",
        "Backlinks delta",
        "Technical Health",
        "AI Visibility",
        "Wins, Losses, Risks",
        "Next month plan (prioritized)",
    ]:
        assert section in csv_text
    assert "best free seo audit tool" in csv_text
    assert "smashingmagazine.com" in csv_text


def test_gbp_provider_preserves_daily_series_and_messages_metric():
    from datetime import datetime, timezone

    assert "BUSINESS_CONVERSATIONS" in METRICS
    assert METRIC_NAMES["BUSINESS_CONVERSATIONS"] == "messages"

    ctx = CollectContext(
        project_id="proj_1",
        provider_id="google_business_profile",
        domain="seoaudit.software",
        period_days=31,
        property_id="locations/123",
        access_token="tok",
        api_key=None,
        login=None,
        password=None,
        brand_terms=[],
        transport=None,
        now=datetime.now(timezone.utc),
        period_start="2026-10-01",
        period_end="2026-10-31",
    )
    payload = {
        "multiDailyMetricTimeSeries": [{
            "dailyMetricTimeSeries": [{
                "dailyMetric": "BUSINESS_CONVERSATIONS",
                "timeSeries": {
                    "datedValues": [
                        {"date": {"year": 2026, "month": 10, "day": 1}, "value": "3"},
                        {"date": {"year": 2026, "month": 10, "day": 2}, "value": "5"},
                    ]
                },
            }]
        }]
    }
    records = _sum_metrics(ctx, payload, "locations/123", "Test Biz")
    assert len(records) == 1
    assert records[0].metric == "messages"
    assert records[0].value == 8.0
    assert records[0].metadata["daily_series"] == [
        {"date": "2026-10-01", "value": 3.0},
        {"date": "2026-10-02", "value": 5.0},
    ]
