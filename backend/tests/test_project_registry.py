"""Project registry: lifecycle, validation, tenant isolation and the measurement envelope."""
import uuid

import pytest
from fastapi.testclient import TestClient

from app.workspace.hostnames import InvalidHostname, normalize_hostname
from app.workspace.markets import location_code
from app.workspace.measurement import MeasurementStatus, MetricEnvelope, absent, measured


@pytest.fixture(autouse=True)
def _isolated_registry(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKSPACE_REGISTRY_DB", str(tmp_path / "projects.db"))
    yield


def _client() -> TestClient:
    from app.main import app

    client = TestClient(app)
    res = client.post("/api/v1/auth/signup", json={
        "full_name": "Registry Owner",
        "email": f"reg_{uuid.uuid4().hex[:10]}@example.com",
        "password": "OwnerPass1",
        "organization_name": f"Registry Org {uuid.uuid4().hex[:6]}",
    })
    assert res.status_code == 200, res.text
    return client


# --------------------------------------------------------------------------- hostnames
@pytest.mark.parametrize("raw,expected", [
    ("https://www.Example.com/path?q=1", "example.com"),
    ("shop.example.co.uk", "shop.example.co.uk"),
    ("EXAMPLE.IN.", "example.in"),
])
def test_hostname_normalisation(raw, expected):
    assert normalize_hostname(raw) == expected


@pytest.mark.parametrize("raw", [
    "localhost", "127.0.0.1", "http://10.0.0.5", "[::1]", "printer.local", "db.internal",
    "user:pass@example.com", "example", "", "exa mple.com", "-bad.com",
])
def test_hostname_rejects_unsafe_or_invalid(raw):
    with pytest.raises(InvalidHostname):
        normalize_hostname(raw)


def test_location_code_derived_from_iso_numeric():
    assert location_code("US") == 2840
    assert location_code("IN") == 2356
    assert location_code("GB") == 2826


# --------------------------------------------------------------------------- envelope
def test_envelope_never_carries_value_without_measurement():
    with pytest.raises(ValueError):
        MetricEnvelope(metric_id="x", value=0, measurement_status=MeasurementStatus.NOT_CONNECTED, reason="no GSC")
    with pytest.raises(ValueError):
        MetricEnvelope(metric_id="x", measurement_status=MeasurementStatus.NOT_CONNECTED)  # no reason
    env = absent("x", MeasurementStatus.NOT_CONNECTED, "Connect Search Console.")
    assert env.value is None


def test_envelope_estimate_requires_provider_and_method():
    with pytest.raises(ValueError):
        MetricEnvelope(metric_id="x", value=10, measurement_status=MeasurementStatus.ESTIMATED,
                       observed_at="2026-12-01T00:00:00+00:00")
    env = measured("x", 10, observed_at="2026-12-01T00:00:00+00:00", provider="dataforseo",
                   status=MeasurementStatus.ESTIMATED, method="labs.domain_rank_overview")
    assert env.evidence_class.value == "ESTIMATED_THIRD_PARTY"


def test_envelope_marks_old_measurements_stale():
    env = measured("x", 5, observed_at="2020-01-01T00:00:00+00:00", provider="gsc", max_age_hours=48)
    assert env.measurement_status == MeasurementStatus.STALE
    assert env.value == 5


# --------------------------------------------------------------------------- API lifecycle
def test_project_lifecycle():
    c = _client()
    assert c.get("/api/v1/projects").json()["count"] == 0

    res = c.post("/api/v1/projects", json={"primary_domain": "https://www.acme-registry.com", "country": "IN"})
    assert res.status_code == 201, res.text
    proj = res.json()
    pid = proj["project_id"]
    assert proj["primary_domain"] == "acme-registry.com"
    assert proj["is_default"] is True
    assert proj["markets"][0]["country"] == "IN" and proj["markets"][0]["location_code"] == 2356
    assert proj["domains"][0]["role"] == "PRIMARY"
    assert proj["domains"][0]["verification_status"] == "UNVERIFIED"

    dup = c.post("/api/v1/projects", json={"primary_domain": "acme-registry.com"})
    assert dup.status_code == 409

    sub = c.post(f"/api/v1/projects/{pid}/domains", json={"hostname": "blog.acme-registry.com"})
    assert sub.status_code == 201
    roles = {d["hostname"]: d["role"] for d in sub.json()["domains"]}
    assert roles["blog.acme-registry.com"] == "SUBDOMAIN"

    bad = c.post(f"/api/v1/projects/{pid}/domains", json={"hostname": "192.168.1.1"})
    assert bad.status_code == 400

    comps = c.put(f"/api/v1/projects/{pid}/competitors", json={"competitors": [
        {"domain": "rival-one.com"}, {"domain": "https://www.rival-two.com", "name": "Rival Two"}]})
    assert comps.status_code == 200
    assert {x["hostname"] for x in comps.json()["competitors"]} == {"rival-one.com", "rival-two.com"}

    self_comp = c.put(f"/api/v1/projects/{pid}/competitors", json={"competitors": [{"domain": "acme-registry.com"}]})
    assert self_comp.status_code == 409

    shrink = c.put(f"/api/v1/projects/{pid}/competitors", json={"competitors": [{"domain": "rival-two.com"}]})
    assert [x["hostname"] for x in shrink.json()["competitors"]] == ["rival-two.com"]

    mk = c.post(f"/api/v1/projects/{pid}/markets", json={"country": "US", "device": "mobile", "make_default": True})
    assert mk.status_code == 201
    default = [m for m in mk.json()["markets"] if m["is_default"]]
    assert len(default) == 1 and default[0]["country"] == "US" and default[0]["device"] == "mobile"
    assert c.post(f"/api/v1/projects/{pid}/markets", json={"country": "US", "device": "mobile"}).status_code == 409
    assert c.post(f"/api/v1/projects/{pid}/markets", json={"country": "ZZ"}).status_code == 400

    brand = c.put(f"/api/v1/projects/{pid}/brand", json={
        "brand_name": "Acme", "aliases": ["ACME Corp", "acme", "Acme Inc"], "industry": "SaaS"})
    assert brand.status_code == 200
    assert brand.json()["brand"]["aliases"] == ["ACME Corp", "Acme Inc"]  # duplicate of the name dropped

    events = c.get(f"/api/v1/projects/{pid}/events").json()["events"]
    actions = {e["action"] for e in events}
    assert {"project.created", "domain.added", "competitors.set", "market.added", "brand.set"} <= actions

    second = c.post("/api/v1/projects", json={"primary_domain": "acme-second.com"}).json()
    assert second["is_default"] is False
    arch = c.post(f"/api/v1/projects/{pid}/archive")
    assert arch.status_code == 200 and arch.json()["status"] == "ARCHIVED"
    listed = c.get("/api/v1/projects").json()["projects"]
    assert [p["project_id"] for p in listed] == [second["project_id"]]
    assert listed[0]["is_default"] is True  # default moved to the remaining project
    assert c.post(f"/api/v1/projects/{pid}/restore").json()["status"] == "ACTIVE"


def test_layout_only_accepts_registered_widgets():
    c = _client()
    pid = c.post("/api/v1/projects", json={"primary_domain": "layout-test.com"}).json()["project_id"]
    assert c.get(f"/api/v1/projects/{pid}/layout").json()["customized"] is False
    assert c.put(f"/api/v1/projects/{pid}/layout", json={"widgets": [{"widget_id": "kpi.fake"}]}).status_code == 400
    ok = c.put(f"/api/v1/projects/{pid}/layout", json={"widgets": [
        {"widget_id": "kpi.site_health", "size": "huge"}, {"widget_id": "kpi.site_health"}]})
    assert ok.status_code == 200
    assert ok.json()["widgets"] == [{"widget_id": "kpi.site_health", "size": "md", "hidden": False}]


def test_cross_tenant_access_is_indistinguishable_from_missing():
    a, b = _client(), _client()
    pid = a.post("/api/v1/projects", json={"primary_domain": "tenant-a-only.com"}).json()["project_id"]
    assert b.get(f"/api/v1/projects/{pid}").status_code == 404
    assert b.put(f"/api/v1/projects/{pid}/competitors", json={"competitors": []}).status_code == 404
    assert b.post(f"/api/v1/projects/{pid}/archive").status_code == 404
    assert b.get("/api/v1/projects").json()["count"] == 0
    # The same domain can be a project in another organization.
    assert b.post("/api/v1/projects", json={"primary_domain": "tenant-a-only.com"}).status_code == 201


def test_unauthenticated_requests_rejected():
    from app.main import app

    c = TestClient(app)
    assert c.get("/api/v1/projects").status_code == 401
    assert c.post("/api/v1/projects", json={"primary_domain": "x.com"}).status_code == 401


# --------------------------------------------------------------------------- onboarding & search
def test_onboarding_is_derived_from_state_not_ticked():
    c = _client()
    pid = c.post("/api/v1/projects", json={"primary_domain": "onboard-me.com"}).json()["project_id"]
    ob = c.get(f"/api/v1/projects/{pid}/onboarding").json()
    steps = {s["key"]: s for s in ob["steps"]}
    assert steps["domain"]["done"] is True
    assert steps["brand"]["done"] is False and steps["brand"]["action"]["type"] == "edit_brand"
    assert steps["competitors"]["done"] is False
    assert steps["search_console"]["done"] is False and steps["search_console"]["action"]["type"] == "connect"
    assert steps["first_audit"]["done"] is False and steps["first_audit"]["action"]["type"] == "start_audit"
    assert ob["core_setup_complete"] is False
    assert ob["next_step"] == "brand"

    c.put(f"/api/v1/projects/{pid}/brand", json={"brand_name": "Onboard", "focus_areas": ["crm software"]})
    c.put(f"/api/v1/projects/{pid}/competitors", json={"competitors": [{"domain": "other-crm.com"}]})
    ob = c.get(f"/api/v1/projects/{pid}/onboarding").json()
    assert ob["core_setup_complete"] is True
    assert ob["next_step"] == "search_console"
    assert ob["completed"] == 5 and ob["total"] == 8


def test_universal_search_classifies_and_prefers_tracked_entities():
    from app.workspace.search import classify

    assert classify("https://www.Acme.com")["kind"] == "domain"
    assert classify("acme.com/pricing")["kind"] == "url"
    assert classify("best crm for startups")["kind"] == "keyword"
    assert classify("localhost:8000")["kind"] in ("keyword", "invalid_domain")

    c = _client()
    pid = c.post("/api/v1/projects", json={"primary_domain": "searchable.com", "name": "Searchable"}).json()["project_id"]
    c.put(f"/api/v1/projects/{pid}/competitors", json={"competitors": [{"domain": "rival-search.com"}]})

    own = c.get("/api/v1/search", params={"q": "searchable.com"}).json()
    assert own["results"][0]["type"] == "project"
    assert not any(r["type"] == "create_project" for r in own["results"])

    rival = c.get("/api/v1/search", params={"q": "rival-search.com", "country": "in"}).json()
    types = [r["type"] for r in rival["results"]]
    assert "competitor" in types and "create_project" in types
    assert rival["market"] == "IN"

    kw = c.get("/api/v1/search", params={"q": "crm   pricing"}).json()
    assert kw["results"][0]["type"] == "keyword_overview" and kw["results"][0]["keyword"] == "crm pricing"


# --------------------------------------------------------------------------- command center
def test_dashboard_kpis_never_invent_values():
    c = _client()
    pid = c.post("/api/v1/projects", json={"primary_domain": "fresh-dashboard.com"}).json()["project_id"]
    dash = c.get(f"/api/v1/projects/{pid}/dashboard")
    assert dash.status_code == 200, dash.text
    body = dash.json()
    assert len(body["kpis"]) == 6
    for wid, env in body["kpis"].items():
        assert env["value"] is None, wid  # nothing collected for a brand-new project
        assert env["measurement_status"] in {"NOT_CONNECTED", "NOT_CONFIGURED", "NOT_MEASURED"}, (wid, env)
        assert env["reason"]
    assert body["kpis"]["kpi.site_health"]["action"]["type"] == "start_audit"
    assert body["onboarding"]["next_step"] == "brand"

    trend = c.get(f"/api/v1/projects/{pid}/trend").json()
    assert [s["source"] for s in trend["series"]] == ["dristik", "google_search_console", "google_analytics_4"]
    assert all(not any(s["metrics"].values()) for s in trend["series"])


def test_dashboard_reads_completed_audit_and_snapshots(monkeypatch):
    from app.workspace import kpis

    audit = {"analysis_id": "run_x", "status": "completed", "score_overall": 71.26, "score_ai_visibility": None,
             "page_count": 12, "completed_at": kpis.measured("x", 1, observed_at="2026-12-05T00:00:00+00:00",
                                                             provider="p").observed_at}
    monkeypatch.setattr(kpis, "audits_for_hosts", lambda org, hosts, limit=20, **_: [audit])
    snaps = {
        "google_search_console": {"snapshot_id": "snap_g", "data_state": "MEASURED", "collected_at": kpis.measured(
            "x", 1, observed_at="2026-12-06T00:00:00+00:00", provider="p").observed_at,
            "period_start": "2026-11-08", "period_end": "2026-12-05", "summary": {"totals": {"clicks": 1234}}},
        "ahrefs": {"snapshot_id": "snap_a", "data_state": "MEASURED", "collected_at": "2026-12-06T00:00:00+00:00",
                   "summary": {"totals": {"referring_domains": 87}}},
    }
    monkeypatch.setattr(kpis, "_snapshot", lambda org, provider, domain, period_days=28: snaps.get(provider))
    project = {"project_id": "prj_1", "primary_domain": "acme.com", "markets": [], "domains": [
        {"hostname": "acme.com", "role": "PRIMARY"}]}

    health = kpis.kpi_site_health("org_x", project)
    assert health.value == 71.3 and health.source.observation_id == "run_x"
    assert health.sample.valid == 12

    vis = kpis.kpi_ai_visibility("org_x", project)
    assert vis.value is None and vis.measurement_status.value == "NOT_MEASURED"
    assert "not a substitute" in vis.reason

    clicks = kpis.kpi_organic_clicks("org_x", project)
    assert clicks.value == 1234 and clicks.scope.period_end == "2026-12-05"

    rd = kpis.kpi_referring_domains("org_x", project)
    assert rd.value == 87 and rd.measurement_status.value in ("ESTIMATED",)
    assert rd.evidence_class.value == "ESTIMATED_THIRD_PARTY" and rd.source.provider == "ahrefs"
