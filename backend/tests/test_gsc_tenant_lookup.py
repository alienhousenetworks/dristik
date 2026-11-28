"""Search Console credentials follow the audit's organization and property."""
import json
from types import SimpleNamespace

from app.connectors.google.google_api import matching_search_console_sites
from app.connectors.google.google_report import map_search_console

from app.db.repository import AuditRepository
from app.domain.enums import ConnectorHealthStatus, ConnectorType
from app.seo.business.search_console import (
    KeywordRankingItem,
    SearchConsoleAttributionReport,
    SearchConsoleEngine,
    ensure_connected_search_console,
)


def _integration(integration_id, org_id, target, status, created_at):
    return SimpleNamespace(
        integration_id=integration_id,
        org_id=org_id,
        provider=ConnectorType.GOOGLE_SEARCH_CONSOLE,
        target_url=target,
        status=status,
        settings={"auth_mode": "oauth2", "property_id": ""},
        created_at=created_at,
    )


def _connector(token):
    payload = json.dumps({"type": "oauth2", "access_token": token, "refresh_token": "refresh"})
    return SimpleNamespace(credentials=SimpleNamespace(api_key=payload, app_password=None))


def test_matching_sites_ignore_a_different_property():
    assert matching_search_console_sites(
        ["sc-domain:alienhousenetworks.com"],
        "perforacare.com",
    ) == []
    assert matching_search_console_sites(
        ["https://www.perforacare.com/", "sc-domain:alienhousenetworks.com"],
        "perforacare.com",
    ) == ["https://www.perforacare.com/"]


def test_property_mismatch_does_not_invent_metrics(monkeypatch):
    from app.integrations import google_api

    def mismatch(*args, **kwargs):
        raise RuntimeError(
            "property_mismatch: This Google account has no Search Console property for "
            "perforacare.com. It can read: sc-domain:alienhousenetworks.com."
        )

    monkeypatch.setattr(google_api, "query_search_analytics_token", mismatch)
    engine = SearchConsoleEngine()
    report = engine._report_from_oauth(
        {"type": "oauth2", "access_token": "ya29.example", "refresh_token": ""},
        "perforacare.com",
        [],
        [],
    )
    assert report.is_connected is False
    assert report.reason == "property_mismatch"
    assert "alienhousenetworks.com" in report.connection_status_message
    assert report.top_ranking_keywords == []
    channel = map_search_console(report)
    assert channel["state"] == "PROPERTY_MISMATCH"
    assert "clicks" not in channel
    assert "impressions" not in channel


def test_gsc_credentials_follow_the_org_property(monkeypatch):
    from app.seo.business import search_console as mod

    rows = {
        "org_owner": [
            _integration(
                "int_example",
                "org_owner",
                "https://example.com",
                ConnectorHealthStatus.CONNECTED,
                "2026-11-28T12:00:00+00:00",
            ),
            _integration(
                "int_old",
                "org_owner",
                "https://perforacare.com",
                ConnectorHealthStatus.DISCONNECTED,
                "2026-11-28T12:30:00+00:00",
            ),
            _integration(
                "int_live",
                "org_owner",
                "https://www.perforacare.com/",
                ConnectorHealthStatus.CONNECTED,
                "2026-11-28T15:28:22+00:00",
            ),
        ],
        "org_other": [
            _integration(
                "int_other",
                "org_other",
                "https://perforacare.com",
                ConnectorHealthStatus.CONNECTED,
                "2026-11-28T15:00:00+00:00",
            ),
        ],
    }
    secrets = {
        "int_example": _connector("token-example"),
        "int_old": _connector("token-old"),
        "int_live": _connector("token-perfora"),
        "int_other": _connector("token-other"),
    }
    monkeypatch.setattr(mod.connector_store, "list_integrations", lambda org_id=None: list(rows.get(org_id, [])))
    monkeypatch.setattr(mod.connector_store, "get_connector", lambda integration_id: secrets.get(integration_id))

    engine = SearchConsoleEngine()
    perfora = engine._get_gsc_credentials("perforacare.com", "org_owner")
    example = engine._get_gsc_credentials("example.com", "org_owner")
    other = engine._get_gsc_credentials("perforacare.com", "org_other")
    unscoped = engine._get_gsc_credentials("perforacare.com", None)

    assert perfora["access_token"] == "token-perfora"
    assert example["access_token"] == "token-example"
    assert other["access_token"] == "token-other"
    assert unscoped is None or unscoped.get("access_token") != "token-perfora"
    assert engine._get_gsc_credentials("perforacare.com", "org_default") is None or engine._get_gsc_credentials("perforacare.com", "org_default").get("access_token") != "token-perfora"


def test_completed_report_stores_measured_search_console_rows(monkeypatch):
    from app.seo.business.search_console import search_console_engine
    from app.orchestration.orchestrator import orchestrator

    attribution = SearchConsoleAttributionReport(
        domain="perforacare.com",
        is_connected=True,
        status="authenticated",
        reason=None,
        total_monthly_clicks=4,
        total_monthly_impressions=20,
        average_ctr=20.0,
        average_position=6.0,
        top_ranking_keywords=[
            KeywordRankingItem(
                query="teeth whitening powder",
                current_position=6.0,
                monthly_impressions=20,
                monthly_clicks=4,
                ctr_percentage=20.0,
                intent="",
                target_page="https://perforacare.com/products/teeth-whitening-powder",
            )
        ],
        connection_status_message="Connected to Google Search Console.",
        provenance={"source": "google_search_console", "property": "https://perforacare.com/", "date_range": "28d"},
    )
    calls = []

    def fake_generate(domain="example.com", analysis_id=None, org_id=None):
        calls.append(org_id)
        return attribution

    saved = {}
    monkeypatch.setattr(search_console_engine, "generate_search_attribution", fake_generate)
    monkeypatch.setattr(
        orchestrator.repository,
        "patch_report_sections",
        lambda analysis_id, sections: saved.update({"id": analysis_id, **sections}) or True,
    )
    report = SimpleNamespace(
        domain="perforacare.com",
        google_performance={"search_console": {"state": "NOT_CONNECTED"}, "analytics": {"state": "NOT_CONNECTED"}},
        search_demand={
            "status": "NOT_CONNECTED",
            "keywords": [],
            "queries": [],
            "serp_rows": [],
            "keyword_metrics": [],
            "seed_keywords": ["mint"],
            "on_page_topic_clusters": [],
        },
    )
    run = SimpleNamespace(
        analysis_id="run_perfora",
        org_id="org_owner",
        status="completed",
        domain="perforacare.com",
        report=report,
    )

    ensure_connected_search_console(run)

    assert calls == ["org_owner"]
    assert report.search_demand["status"] == "MEASURED"
    assert report.search_demand["seed_keywords"] == ["mint"]
    row = report.search_demand["keywords"][0]
    assert row["keyword"] == "teeth whitening powder"
    assert row["impressions"] == 20
    assert row["search_volume"] is None
    assert row["difficulty"] is None
    assert row["cpc"] is None
    assert report.google_performance["analytics"]["state"] == "NOT_CONNECTED"
    assert saved["id"] == "run_perfora"
    assert saved["search_demand"]["status"] == "MEASURED"

    ensure_connected_search_console(run)
    assert calls == ["org_owner"]


def test_running_audit_does_not_query_search_console(monkeypatch):
    from app.seo.business.search_console import search_console_engine

    def fail_generate(*args, **kwargs):
        raise AssertionError("running audit must not query Search Console from the report loader")

    monkeypatch.setattr(search_console_engine, "generate_search_attribution", fail_generate)
    run = SimpleNamespace(
        analysis_id="run_live",
        org_id="org_owner",
        status="specialist_execution",
        report=SimpleNamespace(
            domain="perforacare.com",
            google_performance={"search_console": {"state": "NOT_CONNECTED"}},
            search_demand={"status": "NOT_CONNECTED"},
        ),
    )
    ensure_connected_search_console(run)


def test_collect_google_performance_passes_the_org(monkeypatch):
    from app.connectors.google.google_report import collect_google_performance

    seen = {}

    def fake_load(domain, org_id=None):
        seen["domain"] = domain
        seen["org_id"] = org_id
        return {"status": "unavailable", "reason": "not_connected", "is_connected": False}

    monkeypatch.setattr("app.connectors.google.google_report.load_search_console", fake_load)
    sealed = collect_google_performance("perforacare.com", org_id="org_owner")
    assert seen == {"domain": "perforacare.com", "org_id": "org_owner"}
    assert sealed["search_console"]["state"] == "NOT_CONNECTED"


def test_patch_report_sections_keeps_the_rest_of_the_report(tmp_path):
    repo = AuditRepository(db_path=str(tmp_path / "audits.db"))
    original = {
        "domain": "perforacare.com",
        "findings": [{"title": "Missing alt text"}],
        "google_performance": {"search_console": {"state": "NOT_CONNECTED"}, "analytics": {"state": "MEASURED", "sessions": 3}},
        "search_demand": {"status": "NOT_CONNECTED", "seed_keywords": ["mint"]},
    }
    with repo._get_conn() as conn:
        conn.execute(
            """INSERT INTO audits
               (analysis_id, org_id, website_url, domain, status, raw_report_json)
               VALUES (?, ?, ?, ?, ?, ?)""",
            ("run_patch", "org_owner", "https://perforacare.com", "perforacare.com", "completed", json.dumps(original)),
        )
        conn.commit()

    assert repo.patch_report_sections(
        "run_patch",
        {
            "google_performance": {"search_console": {"state": "MEASURED", "queries": [{"query": "teeth whitening"}]}, "analytics": {"state": "MEASURED", "sessions": 3}},
            "search_demand": {"status": "MEASURED", "seed_keywords": ["mint"], "keywords": [{"keyword": "teeth whitening", "search_volume": None}]},
        },
    )

    stored = json.loads(repo.get_run("run_patch")["raw_report_json"])
    assert stored["findings"][0]["title"] == "Missing alt text"
    assert stored["domain"] == "perforacare.com"
    assert stored["search_demand"]["status"] == "MEASURED"
    assert stored["search_demand"]["keywords"][0]["search_volume"] is None
    assert stored["google_performance"]["analytics"]["sessions"] == 3
    assert repo.patch_report_sections("missing", {"search_demand": {"status": "MEASURED"}}) is False
