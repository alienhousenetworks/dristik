"""
Unit tests for Phase 2: Sitemap Parser and Regression Engine.
"""
from app.audit.regression_engine import AuditRegressionEngine


def test_regression_engine_diff_and_alerts():
    engine = AuditRegressionEngine()

    baseline = {
        "audit_id": "audit_baseline",
        "overall_score": 88,
        "category_scores": {"on_page_seo": 90, "technical": 85},
        "pages": [
            {"url": "https://linear.app/", "status_code": 200, "canonical": "https://linear.app/", "title": "Linear"},
            {"url": "https://linear.app/pricing", "status_code": 200, "canonical": "https://linear.app/pricing", "title": "Pricing"},
        ],
        "schema_types": ["Organization", "WebSite", "SoftwareApplication"],
    }

    current = {
        "audit_id": "audit_current",
        "overall_score": 79,  # dropped by 9 points!
        "category_scores": {"on_page_seo": 78, "technical": 85},
        "pages": [
            {"url": "https://linear.app/", "status_code": 200, "canonical": "https://linear.app/", "title": "Linear - Issue Tracking"},
            {"url": "https://linear.app/pricing", "status_code": 404, "canonical": None, "title": "404 Not Found"},  # Broke!
            {"url": "https://linear.app/changelog", "status_code": 200, "canonical": "https://linear.app/changelog", "title": "Changelog"},
        ],
        "schema_types": ["Organization", "WebSite"],  # Dropped SoftwareApplication!
    }

    diff = engine.compare_audits(current, baseline)
    assert diff.overall_score_delta == -9
    assert "https://linear.app/changelog" in diff.pages_added
    assert "SoftwareApplication" in diff.schema_types_dropped

    alert_types = [a.alert_type for a in diff.alerts]
    assert "SCORE_DROP" in alert_types
    assert "HTTP_STATUS_CHANGED" in alert_types
    assert "SCHEMA_DROPPED" in alert_types
