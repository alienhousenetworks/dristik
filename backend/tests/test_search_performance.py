"""Unified Search Console + GA4 dashboard: real collectors against a scripted Google, then the join."""
from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient

from app.connectors.authority.http import HttpResponse, ProviderAuthError
from app.connectors.authority.service import ExternalAuthorityService, reset_service
from app.connectors.authority.store import ExternalStore
from app.core.config import settings
from app.workspace import search_performance as sp

DOMAIN = "acme-perf.com"


def _ok(payload):
    return HttpResponse(200, payload, "", {})


class Transport:
    def __init__(self, handler):
        self.handler = handler
        self.calls = []

    def request(self, method, url, headers=None, params=None, json_body=None, data=None, auth=None, timeout=None):
        self.calls.append((method, url, json_body))
        out = self.handler(method, url, json_body or {})
        if isinstance(out, Exception):
            raise out
        return out


def _gsc_rows(dimension, current):
    """Current window: /pricing gains, /blog/old loses. Previous window: the reverse."""
    if dimension == "query":
        return [
            {"keys": ["acme pricing"], "clicks": 120, "impressions": 900, "ctr": 0.133, "position": 1.4},
            {"keys": ["crm for startups"], "clicks": 30, "impressions": 2400, "ctr": 0.0125, "position": 8.2},
            {"keys": ["best crm"], "clicks": 4, "impressions": 3100, "ctr": 0.0013, "position": 14.6},
        ] if current else [
            {"keys": ["crm for startups"], "clicks": 50, "impressions": 2000, "ctr": 0.025, "position": 6.1},
        ]
    if dimension == "page":
        return [
            {"keys": [f"https://www.{DOMAIN}/pricing/"], "clicks": 150, "impressions": 3000, "ctr": 0.05, "position": 3.1},
            {"keys": [f"https://{DOMAIN}/blog/old"], "clicks": 10, "impressions": 800, "ctr": 0.0125, "position": 9.0},
            {"keys": [f"https://docs.{DOMAIN}/start"], "clicks": 5, "impressions": 90, "ctr": 0.05, "position": 4.0},
        ] if current else [
            {"keys": [f"https://{DOMAIN}/blog/old"], "clicks": 80, "impressions": 1900, "ctr": 0.042, "position": 5.0},
        ]
    if dimension == "query_page":
        return [
            {"keys": ["best crm", f"https://{DOMAIN}/blog/old"], "clicks": 2, "impressions": 1600, "ctr": 0.001, "position": 13.0},
            {"keys": ["best crm", f"https://{DOMAIN}/pricing"], "clicks": 2, "impressions": 1500, "ctr": 0.001, "position": 16.0},
        ]
    if dimension == "device":
        return [{"keys": ["MOBILE"], "clicks": 100, "impressions": 4000, "ctr": 0.025, "position": 6.0}] if current else []
    return []


def google(method, url, body):
    if method == "GET" and url.endswith("/sites"):
        return _ok({"siteEntry": [{"siteUrl": f"sc-domain:{DOMAIN}", "permissionLevel": "siteOwner"},
                                  {"siteUrl": "sc-domain:other-site.com", "permissionLevel": "siteOwner"}]})
    if "/sitemaps" in url:
        return _ok({"sitemap": [{"path": f"https://{DOMAIN}/sitemap.xml", "errors": "0", "warnings": "1"}]})
    if "searchAnalytics/query" in url:
        current = body["startDate"] > "2000" and body.get("_prev") is None and _is_current(body)
        dims = body.get("dimensions")
        if not dims:
            row = {"clicks": 165, "impressions": 6400, "ctr": 0.0258, "position": 7.2} if current else \
                {"clicks": 210, "impressions": 5800, "ctr": 0.0362, "position": 6.4}
            return _ok({"rows": [row]})
        key = "query_page" if dims == ["query", "page"] else dims[0]
        return _ok({"rows": _gsc_rows(key, current)})
    if "accountSummaries" in url:
        return _ok({"accountSummaries": [{"account": "accounts/1", "displayName": "Acme", "propertySummaries": [
            {"property": "properties/111", "displayName": "acme-perf.com"},
            {"property": "properties/222", "displayName": "other-site.com"}]}]})
    if ":runReport" in url:
        headers = [{"name": n} for n in ("totalUsers", "sessions", "engagementRate", "conversions", "totalRevenue")]
        if body.get("dimensions") == [{"name": "landingPagePlusQueryString"}]:
            rows = [
                (["/pricing?utm=x"], ["300", "400", "0.7", "12", "1200"]),
                (["/pricing"], ["50", "100", "0.5", "3", "300"]),
                (["/blog/old"], ["500", "600", "0.4", "0", "0"]),
                (["/only-in-ga4"], ["20", "25", "0.9", "1", "50"]),
            ]
        else:
            rows = [(["Organic Search"], ["900", "1200", "0.55", "16", "1550"] if _is_current(body) else
                     ["800", "1000", "0.5", "10", "900"])]
        return _ok({"metricHeaders": headers, "rows": [
            {"dimensionValues": [{"value": d} for d in dims], "metricValues": [{"value": v} for v in vals]}
            for dims, vals in rows]})
    return HttpResponse(404, None, "missing", {})


_CURRENT_START = {}


def _is_current(body):
    start = body.get("startDate") or (body.get("dateRanges") or [{}])[0].get("startDate")
    return start == _CURRENT_START.get("start")


@pytest.fixture
def env(tmp_path, monkeypatch):
    from app.connectors.authority.models import period_window

    monkeypatch.setenv("WORKSPACE_REGISTRY_DB", str(tmp_path / "projects.db"))
    monkeypatch.setattr(settings, "EXTERNAL_AUTHORITY_DB_PATH", str(tmp_path / "external.db"))
    monkeypatch.setattr(settings, "EXTERNAL_INTEGRATION_ENCRYPTION_KEY", "unit-test-external-key")
    monkeypatch.setattr(settings, "GSC_ENABLED", True)
    monkeypatch.setattr(settings, "GA4_ENABLED", True)
    reset_service()
    _CURRENT_START["start"] = period_window(28)[0]
    transport = Transport(google)
    service = ExternalAuthorityService(ExternalStore(str(tmp_path / "external.db")), transport)
    import app.connectors.authority.service as module
    monkeypatch.setattr(module, "_SERVICE", service)
    yield service, transport
    reset_service()


def _client():
    from app.main import app

    client = TestClient(app)
    res = client.post("/api/v1/auth/signup", json={
        "full_name": "Perf Owner", "email": f"perf_{uuid.uuid4().hex[:10]}@example.com",
        "password": "OwnerPass1", "organization_name": f"Perf Org {uuid.uuid4().hex[:6]}"})
    assert res.status_code == 200, res.text
    return client


def _org(client):
    user = client.get("/api/v1/auth/me").json()["user"]
    return user.get("org_id") or user["organization"]["org_id"]


def _connect(service, org, provider):
    service.store.upsert_connection(
        {"project_id": org, "provider": provider, "status": "CONNECTED", "auth_mode": "oauth",
         "token_status": "valid", "credential_source": "account"},
        secret={"access_token": "ya29.test", "refresh_token": "r"},
    )


def _project(client, brand="Acme"):
    pid = client.post("/api/v1/projects", json={"primary_domain": DOMAIN}).json()["project_id"]
    client.put(f"/api/v1/projects/{pid}/brand", json={"brand_name": brand, "aliases": [], "focus_areas": []})
    return pid


def test_not_connected_shows_reasons_not_zeros(env):
    c = _client()
    pid = _project(c)
    body = c.get(f"/api/v1/projects/{pid}/search-performance").json()
    for group in ("search", "analytics"):
        for kpi in body["kpis"][group]:
            assert kpi["envelope"]["value"] is None
            assert kpi["envelope"]["measurement_status"] == "NOT_CONNECTED"
            assert kpi["envelope"]["action"]["type"] == "connect"
    assert body["queries"]["rows"] == [] and body["pages"]["rows"] == [] and body["opportunities"] == []
    sync = c.post(f"/api/v1/projects/{pid}/search-performance/sync", json={}).json()
    assert {r["outcome"] for r in sync["results"]} == {"not_connected"}


def test_sync_then_unified_dashboard(env):
    service, transport = env
    c = _client()
    org = _org(c)
    _connect(service, org, sp.GSC)
    _connect(service, org, sp.GA4)
    pid = _project(c)

    sync = c.post(f"/api/v1/projects/{pid}/search-performance/sync", json={})
    assert sync.status_code == 200, sync.text
    assert all(r["ok"] and r["outcome"] == "collected" for r in sync.json()["results"]), sync.json()

    body = c.get(f"/api/v1/projects/{pid}/search-performance").json()
    search = {k["envelope"]["metric_id"]: k for k in body["kpis"]["search"]}
    assert search["search.clicks"]["envelope"]["value"] == 165
    assert search["search.clicks"]["previous"] == 210 and search["search.clicks"]["change"] == -45
    assert search["search.ctr"]["envelope"]["unit"] == "percent" and search["search.ctr"]["envelope"]["value"] == 2.58
    assert search["search.average_position"]["higher_is_better"] is False
    analytics = {k["envelope"]["metric_id"]: k for k in body["kpis"]["analytics"]}
    assert analytics["analytics.organic_sessions"]["envelope"]["value"] == 1200
    assert analytics["analytics.organic_engagement_rate"]["envelope"]["value"] == 55.0

    pages = {p["path"]: p for p in body["pages"]["rows"]}
    # GSC /pricing/ (www, trailing slash) joins GA4 /pricing and /pricing?utm=x summed.
    assert pages["/pricing"]["sessions"] == 500 and pages["/pricing"]["conversions"] == 15
    assert pages["/pricing"]["sources"] == ["google_search_console", "google_analytics_4"]
    # A subdomain page is never joined to GA4 landing pages (they carry no host).
    assert pages["/start"]["host"] == f"docs.{DOMAIN}" and pages["/start"]["sessions"] is None
    # GA4-only page appears without inventing Search Console numbers.
    assert pages["/only-in-ga4"]["clicks"] is None and pages["/only-in-ga4"]["sessions"] == 25
    assert body["pages"]["joined_rows"] == 2

    kinds = {o["type"] for o in body["opportunities"]}
    assert {"striking_distance", "declining_page", "cannibalization", "no_conversions"} <= kinds
    assert all(o["rule"] and o["measurement_status"] == "DERIVED" for o in body["opportunities"])
    declining = next(o for o in body["opportunities"] if o["type"] == "declining_page")
    assert declining["evidence"] == {"previous_clicks": 80, "clicks": 10}

    assert body["branded"]["branded_queries"] == 1 and body["branded"]["status"] == "DERIVED"
    assert body["sitemaps"][0]["path"].endswith("/sitemap.xml")
    assert body["sources"]["google_search_console"]["snapshot"]["property_id"] == f"sc-domain:{DOMAIN}"

    # A second manual sync inside the cooldown reuses the stored snapshot instead of calling Google.
    before = len(transport.calls)
    again = c.post(f"/api/v1/projects/{pid}/search-performance/sync", json={}).json()
    assert {r["outcome"] for r in again["results"]} == {"cached"}
    assert len(transport.calls) == before


def test_project_property_binding_is_validated_and_used(env):
    service, transport = env
    c = _client()
    org = _org(c)
    _connect(service, org, sp.GA4)
    pid = _project(c)
    c.post(f"/api/v1/projects/{pid}/search-performance/sync", json={"providers": [sp.GA4]})

    bad = c.put(f"/api/v1/projects/{pid}/properties/google_analytics_4", json={"property_id": "properties/999"})
    assert bad.status_code == 400
    ok = c.put(f"/api/v1/projects/{pid}/properties/google_analytics_4",
               json={"property_id": "properties/111", "label": "Acme"})
    assert ok.status_code == 200 and ok.json()["properties"]["google_analytics_4"]["property_id"] == "properties/111"

    transport.calls.clear()
    service.collect_provider(org, sp.GA4, DOMAIN, 28, force=True, property_id="properties/111")
    assert any("properties/111:runReport" in url for _, url, _ in transport.calls)


def test_org_level_property_of_another_site_is_not_used(env):
    from app.connectors.authority.service import _org_property_for

    assert _org_property_for({"property_id": "sc-domain:other-site.com"}, DOMAIN) is None
    assert _org_property_for({"property_id": f"https://www.{DOMAIN}/"}, DOMAIN) == f"https://www.{DOMAIN}/"
    assert _org_property_for({"property_id": "properties/5", "domain": "other-site.com"}, DOMAIN) is None
    assert _org_property_for({"property_id": "properties/5", "domain": DOMAIN}, DOMAIN) == "properties/5"
    assert _org_property_for({"property_id": "properties/5"}, DOMAIN, require_host=True) is None


def test_catalog_google_signin_feeds_collector(env, monkeypatch):
    """Connecting Google on the Integrations page is enough: no second OAuth in the SEO workspace."""
    service, transport = env
    from app.connectors.authority import catalog_google

    monkeypatch.setattr(catalog_google, "catalog_google_credentials",
                        lambda org, provider: {"access_token": "ya29.catalog", "property_id": f"sc-domain:{DOMAIN}"})
    out = service.collect_provider("org_catalog", sp.GSC, DOMAIN, 28, force=True)
    assert out["data_state"] == "MEASURED"
    assert transport.calls, "collector should have called Search Console with the catalog token"


def test_rejected_credentials_reported_and_marked(env, monkeypatch):
    service, _ = env
    c = _client()
    org = _org(c)
    _connect(service, org, sp.GSC)
    pid = _project(c)

    def boom(*a, **k):
        raise ProviderAuthError("denied")

    monkeypatch.setattr(service, "collect_provider", boom)
    res = c.post(f"/api/v1/projects/{pid}/search-performance/sync", json={"providers": [sp.GSC]}).json()
    assert res["results"][0]["outcome"] == "credentials_rejected"
    assert service.store.get_public_connection(org, sp.GSC)["token_status"] == "expired"
    body = c.get(f"/api/v1/projects/{pid}/search-performance").json()
    assert body["sources"]["google_search_console"]["connection"]["linked"] is False


def test_other_tenant_cannot_read_or_sync(env):
    owner = _client()
    pid = _project(owner)
    intruder = _client()
    assert intruder.get(f"/api/v1/projects/{pid}/search-performance").status_code == 404
    assert intruder.post(f"/api/v1/projects/{pid}/search-performance/sync", json={}).status_code == 404
    assert intruder.put(f"/api/v1/projects/{pid}/properties/google_analytics_4",
                        json={"property_id": None}).status_code == 404


def test_invalid_period_rejected(env):
    c = _client()
    pid = _project(c)
    assert c.get(f"/api/v1/projects/{pid}/search-performance?period_days=30").status_code == 400


def test_page_key_normalisation():
    assert sp.page_key("https://www.a.com/x/?q=1") == ("a.com", "/x")
    assert sp.page_key("/x/") == ("", "/x")
    assert sp.page_key("https://a.com") == ("a.com", "/")
