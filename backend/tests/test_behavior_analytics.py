"""Visitor behaviour connectors: PostHog heatmaps, Microsoft Clarity metrics, heatmap rendering."""
from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from app.connectors.behavior import service as svc
from app.connectors.behavior.heatmap import render_click_heatmap


def _posthog_stub(clicks_for: str):
    calls = []

    def get(url, headers=None, params=None):
        calls.append(params)
        assert headers["Authorization"] == "Bearer phx_test"
        if params.get("url_exact") != clicks_for:
            return 200, {"results": []}
        if params["type"] == "click":
            return 200, {"results": [
                {"count": 40, "pointer_y": 520, "pointer_relative_x": 0.5, "pointer_target_fixed": False},
                {"count": 5, "pointer_y": 30, "pointer_relative_x": 0.9, "pointer_target_fixed": True},
            ]}
        if params["type"] == "rageclick":
            return 200, {"results": [{"count": 3, "pointer_y": 900, "pointer_relative_x": 0.2, "pointer_target_fixed": False}]}
        if params["type"] == "scrolldepth":
            return 200, {"results": [
                {"scroll_depth_bucket": 1000, "bucket_count": 10, "cumulative_count": 100},
                {"scroll_depth_bucket": 0, "bucket_count": 5, "cumulative_count": 150},
            ]}
        return 400, None

    return get, calls


CREDS = {"api_key": "phx_test", "project_id": "123", "host": "https://us.posthog.com"}


def test_posthog_page_matches_url_variant_and_parses_points():
    get, calls = _posthog_stub("https://shop.example/")
    res = svc.fetch_posthog_page(CREDS, "https://shop.example", "desktop", http_get=get)
    assert res["state"] == "MEASURED"
    assert res["matched_url"] == "https://shop.example/"
    assert res["total_clicks"] == 45
    assert res["clicks"][0] == {"x": 0.5, "y": 520.0, "n": 40, "fixed": False}
    assert res["rage_clicks"][0]["n"] == 3
    assert [b["depth_px"] for b in res["scroll"]] == [0, 1000]
    assert calls[0]["viewport_width_min"] == 1024


def test_posthog_no_data_is_not_zero_behaviour():
    get, _ = _posthog_stub("https://other.example/")
    out = svc.fetch_posthog(CREDS, ["https://shop.example"], http_get=get)
    assert out["state"] == "CONNECTED_NO_DATA"
    assert out["pages"] == {}


def test_posthog_auth_error_is_reported():
    def get(url, headers=None, params=None):
        return 401, None
    out = svc.fetch_posthog(CREDS, ["https://shop.example"], http_get=get)
    assert out["state"] == "ERROR"
    assert "personal API key" in out["error"]


def test_parse_clarity_groups_by_url_and_device():
    body = [
        {"metricName": "Traffic", "information": [
            {"totalSessionCount": "120", "URL": "https://www.shop.example/", "Device": "Mobile"},
            {"totalSessionCount": "80", "URL": "https://shop.example", "Device": "PC"},
        ]},
        {"metricName": "ScrollDepth", "information": [{"averageScrollDepth": 41.5, "URL": "https://shop.example/", "Device": "Mobile"}]},
        {"metricName": "RageClickCount", "information": [{"sessionsWithMetricPercentage": 2.5, "URL": "https://shop.example/", "Device": "PC"}]},
        {"metricName": "Unknown", "information": [{"x": 1}]},
    ]
    parsed = svc.parse_clarity(body)
    page = parsed["per_url"]["shop.example/"]
    assert page["mobile"]["sessions"] == 120
    assert page["mobile"]["avg_scroll_depth_pct"] == 41.5
    assert page["pc"]["rage_click_sessions_pct"] == 2.5
    assert parsed["totals"]["sessions"] == 200


def test_clarity_rate_limit_and_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(svc, "data_path", lambda *p: str(tmp_path.joinpath(*p)))
    calls = {"n": 0}

    def ok(url, headers=None, params=None):
        calls["n"] += 1
        assert params["dimension1"] == "URL"
        return 200, [{"metricName": "Traffic", "information": [{"totalSessionCount": "9", "URL": "https://a.example/"}]}]

    first = svc.fetch_clarity({"api_key": "tok"}, http_get=ok)
    second = svc.fetch_clarity({"api_key": "tok"}, http_get=ok)
    assert first["state"] == "MEASURED" and second.get("from_cache") is True and calls["n"] == 1

    limited = svc.fetch_clarity({"api_key": "other"}, http_get=lambda *a, **k: (429, None))
    assert limited["state"] == "RATE_LIMITED"


def test_collect_without_connectors_is_not_connected(monkeypatch):
    monkeypatch.setattr(svc, "resolve_credentials", lambda org: {})
    out = svc.collect_behavior_analytics("org_x", ["https://a.example/"])
    assert out["status"] == "NOT_CONNECTED"
    assert out["providers"]["posthog"]["state"] == "NOT_CONNECTED"
    assert out["heatmap_available"] is False


def test_collect_with_posthog_measured(monkeypatch):
    monkeypatch.setattr(svc, "resolve_credentials", lambda org: {"posthog": CREDS})
    get, _ = _posthog_stub("https://shop.example/")
    out = svc.collect_behavior_analytics("org_x", ["https://shop.example/"], http_get=get)
    assert out["status"] == "MEASURED" and out["heatmap_available"] is True
    assert "shop.example/" in out["providers"]["posthog"]["pages"]


def test_render_click_heatmap(tmp_path: Path):
    shot = tmp_path / "full.png"
    Image.new("RGB", (1440, 3000), "white").save(shot)
    png = render_click_heatmap(str(shot), [{"x": 0.5, "y": 520, "n": 40, "fixed": False}], capture_width=1440)
    assert png and png[:8] == b"\x89PNG\r\n\x1a\n"
    img = Image.open(__import__("io").BytesIO(png))
    assert img.width == 900
    # The click area is coloured, far corners are not.
    hot = img.getpixel((450, int(520 * 900 / 1440)))
    corner = img.getpixel((10, 10))
    assert hot[0] - hot[2] > 60          # hotspot is red/warm
    assert abs(corner[0] - corner[2]) < 8  # untouched area stays neutral
    assert render_click_heatmap(str(shot), [], capture_width=1440) is None


def test_scorecard_marks_heatmaps_measured_only_with_data():
    from types import SimpleNamespace
    from app.domain.scoring.canonical_scorecard import CanonicalScorecardEngine

    def caps(behavior):
        rep = {"domain": "a.example", "analysis_id": "r1", "findings": [], "page_reports": [], "behavior_analytics": behavior}
        card = CanonicalScorecardEngine.evaluate_from_report(rep)
        return {c.capability_id: c.status for c in card.pillars["CRO"].capabilities}

    assert caps(None)["heatmaps"] == "NOT_CONNECTED"
    connected = {"providers": {"posthog": {"state": "CONNECTED_NO_DATA"}, "clarity": {"state": "NOT_CONNECTED"}}}
    assert caps(connected)["heatmaps"] == "CONNECTED_NOT_MEASURED"
    measured = {"providers": {"posthog": {"state": "MEASURED"}, "clarity": {"state": "MEASURED"}}}
    got = caps(measured)
    assert got["heatmaps"] == "MEASURED" and got["session_replay"] == "MEASURED"
