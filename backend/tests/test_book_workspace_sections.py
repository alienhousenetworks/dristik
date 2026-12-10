"""Every workspace section renders with populated data (shapes as returned by the module APIs)."""
from app.reports.books.render import render_book_html

R = lambda v, n, d: {"value": v, "numerator": n, "denominator": d, "status": "MEASURED"}  # noqa: E731
NM = {"value": None, "numerator": 0, "denominator": 0, "status": "NOT_MEASURED"}
SNAP = {"project_id": "prj_1", "project_name": "Acme", "window_days": 30, "as_of": "2026-12-09T10:00", "fingerprint": "f", "modules": {
    "ai_visibility": {"prompts": {"tracked": 12, "enabled": 12}, "summary": {
        "observations": {"valid": 40, "failed": 2, "unavailable": 1}, "brand_mention_rate": R(45.0, 18, 40), "recommendation_rate": R(20.0, 8, 40),
        "share_of_voice": R(31.2, 18, 58), "citation_share": NM, "avg_brand_position": {"value": 2.4, "n": 18, "status": "MEASURED"},
        "competitors": [{"name": "Zed", "hostname": "zedrun.com", "mention_rate": R(60.0, 24, 40), "recommendation_rate": R(30.0, 12, 40),
                         "share_of_voice": R(41.4, 24, 58), "citations": 9}]},
        "engines": [{"engine_key": "chatgpt", "name": "ChatGPT", "observations": {"valid": 20, "failed": 1}, "brand_mention_rate": R(50.0, 10, 20),
                     "recommendation_rate": R(25.0, 5, 20), "share_of_voice": NM, "citation_frequency": R(10.0, 2, 20),
                     "avg_brand_position": {"value": None, "n": 0}}]},
    "perception": {"overall": {"value": 62, "band": {"label": "Mostly positive"}, "n": 30, "uncertain": 4, "distribution": {"positive": 18, "negative": 4},
                               "low_sample": False}, "delta": -3, "coverage": {"answers_with_brand_passages": 15, "answers_mentioning_brand": 18},
                   "attributes": [{"label": "Price", "value": 40, "band": {"label": "Mixed"}, "n": 8, "previous": 45}],
                   "strongest_negative": [{"engine_key": "gemini", "observed_at": "2026-12-01", "attribute": "price", "passage": "Acme is pricey."}],
                   "strongest_positive": [], "open_alerts": 1},
    "sources": {"totals": {"citations": 50, "answers_with_citations": 30, "valid_answers": 40, "domains": 12, "urls": 30, "retrieved_only": 3},
                "category_distribution": [{"category": "EDITORIAL", "citations": 20, "share": R(40.0, 20, 50)}],
                "influential_domains": [{"domain": "runnersworld.com", "category": "EDITORIAL", "cited": 9, "answers": 7}],
                "editorial_opportunities": [{"domain": "runnersworld.com", "answers_without_brand": 5, "competitors": ["zedrun.com"], "top_urls": ["https://runnersworld.com/best"]}],
                "new_sources": {"domains": ["reddit.com"]}, "lost_sources": {"domains": []}},
    "brand_vault": {"overview": {"profile": {"approved_version": 2}, "claims": {"by_status": {"approved": 14}, "awaiting_review": 2, "expired": 0},
                                 "documents": {"count": 3}, "impersonation": {"candidates": 1, "high": 1}},
                    "factcheck": {"days": 30, "answers_checked": 25, "accuracy": R(80.0, 20, 25), "error_rate": R(12.0, 3, 25),
                                  "statuses": {"VERIFIED": 20, "CONTRADICTED": 3}, "accuracy_basis": "Verified among checked statements.",
                                  "engines": [{"engine_key": "chatgpt", "accuracy": R(90.0, 9, 10), "statuses": {"VERIFIED": 9, "CONTRADICTED": 1}}],
                                  "recent_problems": [{"status": "CONTRADICTED", "engine_key": "gemini", "statement": "Acme was founded in 1990.",
                                                       "explanation": "Approved: founded 2012."}]}},
    "regional": {"countries": [{"key": "IN", "label": "India", "observations": {"valid": 20}, "brand_mention_rate": R(55.0, 11, 20),
                                "recommendation_rate": NM, "share_of_voice": R(40.0, 11, 27), "citation_frequency": NM,
                                "avg_brand_position": {"value": 1.8, "n": 11}}],
                 "languages": [],
                 "opportunities": {"competitor_dominated": [{"label": "United States", "name": "Zed", "gap_pts": 22}], "brand_absent": [],
                                   "citations_declining": [], "thresholds": {"min_valid_answers": 5}}},
    "journeys": {"conversations": [{"name": "Buying running shoes", "turns": 4, "engines": ["chatgpt"], "journeys": 2, "brand_mention_rate": 50.0,
                                    "last_run": {"started_at": "2026-12-01T10:00"}}],
                 "opportunities": [{"label": "Uncovered follow-up", "type": "gap", "question": "Are Acme shoes good for flat feet?",
                                    "action": "Publish a page answering it.", "score": 80, "status": "open"}]},
}}
REPORT = {"domain": "acmeshoes.in", "website_url": "https://acmeshoes.in", "findings": []}


def test_all_sections_render_with_data():
    html = render_book_html(REPORT, "COMPLETE", SNAP)
    assert "could not be rendered" not in html
    for text in ("ChatGPT", "45.0%", "(18/40)", "Zed", "Mostly positive", "Acme is pricey.", "runnersworld.com", "Uncovered follow-up",
                 "Acme was founded in 1990.", "Approved: founded 2012.", "80.0%", "Possible impersonation", "Buying running shoes", "India", "Zed mentioned 22 pts more often"):
        assert text in html, text
    assert html.count("Not measured") >= 2  # NOT_MEASURED rates are never printed as 0%
