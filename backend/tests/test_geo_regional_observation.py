"""City-level and regional AI observation: registry, routing, verification, comparison, opportunities.
No network: engines are fakes that record the parameters they receive."""
from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.ai_visibility import engines, geo_registry, geo_verify, prompts, runner, store
from app.geo.adapters.base import EngineRawResponse
from app.geo.models import GEOTestingMode


# ------------------------------------------------------------------------------ registry
def test_registry_resolves_city_region_country_and_unregistered_places():
    k = geo_registry.resolve({"country": "IN", "city": "calcutta", "language": "en"})
    assert (k["level"], k["city"], k["region"], k["registered"]) == ("city", "Kolkata", "West Bengal", True)
    assert k["provider_name"] == "Kolkata,West Bengal,India" and k["lat"] and "Calcutta" in k["aliases"]
    r = geo_registry.resolve({"country": "IN", "region": "west bengal"})
    assert (r["level"], r["region"], r["provider_name"]) == ("region", "West Bengal", "West Bengal,India")
    u = geo_registry.resolve({"country": "IN", "city": "Siliguri"})
    assert u["level"] == "city" and u["registered"] is False and u["provider_name"] is None
    c = geo_registry.resolve({"country": "GB"})
    assert c["level"] == "country" and c["provider_name"] == "United Kingdom"
    found = geo_registry.search("mum", "IN")
    assert [x["name"] for x in found["cities"]] == ["Mumbai"]


def test_location_normalization_and_keys():
    loc = store.normalize_location({"country": "in", "city": "bombay"})
    assert loc == {"country": "IN", "city": "Mumbai", "language": "en", "region": "Maharashtra"}
    assert store.location_key(loc) == "IN|mumbai|en"
    reg = store.normalize_location({"country": "IN", "region": "west bengal", "language": "bn"})
    assert store.location_key(reg) == "IN|@west bengal|bn" and store.location_label(reg) == "West Bengal, IN (bn)"


def test_prompt_templates_and_language_variants():
    p = {"prompt_text": "Best digital marketing agency in {city}", "variants": {"bn": "{city}-এর সেরা ডিজিটাল মার্কেটিং এজেন্সি"}}
    a = prompts.render(p, {"country": "IN", "city": "Kolkata", "language": "en"})
    assert a == {"text": "Best digital marketing agency in Kolkata", "variant": None, "templated": True}
    b = prompts.render(p, {"country": "IN", "city": "Kolkata", "language": "bn"})
    assert b["variant"] == "bn" and b["text"].startswith("Kolkata-এর")
    c = prompts.render(p, {"country": "IN", "region": "West Bengal", "language": "en"})
    assert c["text"] == "Best digital marketing agency in West Bengal"
    with pytest.raises(ValueError):
        prompts._check_placeholders("best agency in {town}")


# ------------------------------------------------------------------------------ routing
class GeoAdapter:
    """Records what it was sent. ``location_name`` support is optional, like real adapters."""

    def __init__(self, engine_id, answer, *, names=True, meta=None):
        self.engine_id, self.model, self.answer, self.meta, self.calls = engine_id, "m", answer, meta or {}, []
        if not names:
            self.execute_query = self._country_only  # type: ignore[method-assign]

    def is_configured(self):
        return True

    def _resp(self, prompt, **kw):
        self.calls.append({"prompt": prompt, **kw})
        text = self.answer(prompt, kw) if callable(self.answer) else self.answer
        return EngineRawResponse(engine_id=self.engine_id, engine_name=self.engine_id, model_version="m", raw_content=text,
                                 citations=[], status_code=200, is_live=True, testing_mode=GEOTestingMode.API_WITH_SEARCH,
                                 tool_use_metadata=dict(self.meta))

    async def execute_query(self, prompt, *, country="US", location_code=None, location_name=None, language_code="en"):
        return self._resp(prompt, country=country, location_code=location_code, location_name=location_name,
                          language_code=language_code)

    async def _country_only(self, prompt, *, country="US"):
        return self._resp(prompt, country=country)


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKSPACE_REGISTRY_DB", str(tmp_path / "projects.db"))
    monkeypatch.setenv("SOURCE_AI_CLASSIFICATION", "0")
    monkeypatch.setattr(engines, "RETRY_BACKOFF_S", 0.0)

    def city_answer(prompt, kw):
        where = kw.get("location_name") or ""
        if "Kolkata" in where:
            return "Top agencies: 1. Rival Kolkata 2. Other Co. Call +91 33 1234 5678."
        if "Mumbai" in where:
            return "Top agencies in Mumbai: 1. Acme 2. Rival."
        return "Top agencies: 1. Acme 2. Rival."

    adapters = {
        "google_ai_overview": GeoAdapter("google_ai_overview", city_answer, meta={
            "ai_overview_present": True,
            "serp_local_results": [{"title": "Rival Digital", "description": "Park Street, Kolkata"}]}),
        "perplexity_consumer": GeoAdapter("perplexity_consumer", "Acme and Rival are both fine.", names=False,
                                          meta={"requested_country": "IN"}),
        "claude": GeoAdapter("claude", "Acme is good.", names=False),
    }
    monkeypatch.setattr(engines, "adapter_factory", lambda aid: adapters.get(aid))

    async def no_enrich(org_id, project, **kw):
        return {}

    monkeypatch.setattr(runner, "enrich_sources", no_enrich)
    return adapters


def test_city_routing_and_fallback_never_claim_verification(env, monkeypatch):
    from app.connectors import gateway

    monkeypatch.setattr(gateway, "reserve", lambda *a, **k: object())  # credits are not under test here
    monkeypatch.setattr(gateway, "settle", lambda *a, **k: None)
    monkeypatch.setattr(gateway, "release", lambda *a, **k: None)
    kol = {"country": "IN", "city": "Kolkata", "language": "en"}
    out = asyncio.run(engines.execute("org_geo", "google_ai_overviews", "best agency", kol))
    sent = env["google_ai_overview"].calls[-1]
    assert sent["location_name"] == "Kolkata,West Bengal,India" and sent["location_code"] is None
    assert out["geo_status"] == engines.GEO_CITY_TARGETED and out["verified_geo"] is None
    assert out["geo_applied"] == {"requested_level": "city", "level": "city", "mechanism": "provider_location_parameter",
                                  "provider_value": "Kolkata,West Bengal,India", "hinted_in_prompt": False,
                                  "registered_place": True}
    # Region targeting.
    out = asyncio.run(engines.execute("org_geo", "google_ai_overviews", "best agency", {"country": "IN", "region": "West Bengal"}))
    assert out["geo_status"] == engines.GEO_REGION_TARGETED and env["google_ai_overview"].calls[-1]["location_name"] == "West Bengal,India"
    # Unregistered city: country code only.
    out = asyncio.run(engines.execute("org_geo", "google_ai_overviews", "best agency", {"country": "IN", "city": "Siliguri"}))
    assert env["google_ai_overview"].calls[-1]["location_code"] == 2356 and out["geo_status"] == engines.GEO_COUNTRY_ONLY
    # Country-routed consumer UI: the echoed requested country is not proof.
    out = asyncio.run(engines.execute("org_geo", "perplexity", "best agency", kol, localize_api_prompts=True))
    assert out["geo_status"] == engines.GEO_COUNTRY_ONLY and out["verified_geo"] is None
    assert out["geo_applied"]["level"] == "country" and out["geo_applied"]["hinted_in_prompt"] is True
    assert "Kolkata" in env["perplexity_consumer"].calls[-1]["prompt"]
    # No location control.
    out = asyncio.run(engines.execute("org_geo", "claude", "best agency", kol))
    assert out["geo_status"] == engines.GEO_NOT_CONTROLLED and out["geo_applied"]["level"] == "none"


def test_verification_separates_request_from_evidence():
    kol = {"country": "IN", "city": "Kolkata", "language": "en"}
    applied = {"requested_level": "city", "level": "city", "mechanism": "provider_location_parameter"}
    v = geo_verify.verify(kol, answer="Visit Rival in Kolkata. Fees from ₹20,000.", asked_prompt="best agency",
                          cited_domains=["telegraphindia.com", "rival.in"], geo_status="CITY_TARGETED", applied=applied,
                          provider_meta={"serp_local_results": [{"title": "X", "description": "Salt Lake, Kolkata"}]})
    assert v["verdict"] == "consistent" and v["evidence_strength"] == "strong"
    assert {s["signal"] for s in v["signals"]} >= {"provider_local_results", "local_domains_cited", "place_named_in_answer",
                                                   "local_currency"}
    assert any("request, not proof" in lim for lim in v["limitations"])
    # The prompt itself named the place: the answer repeating it is not evidence.
    v = geo_verify.verify(kol, answer="Best agencies in Kolkata: Acme.", asked_prompt="best agency in Kolkata",
                          cited_domains=[], geo_status="CITY_TARGETED", applied=applied, provider_meta={})
    assert v["verdict"] == "no_location_signal" and v["evidence_strength"] == "weak"
    # Answer about another city.
    v = geo_verify.verify(kol, answer="The best agencies are in Mumbai and Bengaluru.", asked_prompt="best agency",
                          cited_domains=[], geo_status="CITY_TARGETED", applied=applied, provider_meta={})
    assert v["verdict"] == "contradicted" and "Mumbai" in v["signals"][-1]["detail"]
    v = geo_verify.verify(kol, answer="x", asked_prompt="x", cited_domains=[], geo_status="NOT_CONTROLLED",
                          applied={"requested_level": "city", "level": "none", "mechanism": "none"}, provider_meta={})
    assert v["evidence_strength"] == "none" and any("no location control" in lim for lim in v["limitations"])


# ------------------------------------------------------------------------------ end to end
def _setup():
    from app.main import app

    c = TestClient(app)
    r = c.post("/api/v1/auth/signup", json={"full_name": "Geo Owner", "email": f"geo_{uuid.uuid4().hex[:10]}@example.com",
                                            "password": "OwnerPass1", "organization_name": f"Geo {uuid.uuid4().hex[:6]}"})
    assert r.status_code == 200, r.text
    pid = c.post("/api/v1/projects", json={"primary_domain": "acme.in"}).json()["project_id"]
    c.put(f"/api/v1/projects/{pid}/competitors", json={"competitors": [{"domain": "rival.in", "name": "Rival"}]})
    c.put(f"/api/v1/projects/{pid}/brand", json={"brand_name": "Acme", "industry": "marketing"})
    me = c.get("/api/v1/auth/me").json()["user"]
    return c, pid, me.get("org_id") or me["organization"]["org_id"]


LOCS = [{"country": "IN", "city": "Kolkata"}, {"country": "IN", "city": "Mumbai"}, {"country": "IN", "city": "Delhi"}]


def _run_twice(c, base):
    r = c.post(base + "/prompts", json={"prompt_text": "Best digital marketing agency in {city}",
                                         "engines": ["google_ai_overviews"], "locations": LOCS})
    assert r.status_code == 201, r.text
    pid_ = r.json()["prompt_id"]
    for _ in range(2):
        assert c.post(base + "/run", json={}).json()["status"] == "QUEUED"
    return pid_


def test_same_prompt_compared_across_cities_with_recorded_location(env):
    c, pid, org = _setup()
    base = f"/api/v1/projects/{pid}/ai-visibility"
    prompt_id = _run_twice(c, base)
    sent = [x["prompt"] for x in env["google_ai_overview"].calls]
    assert "Best digital marketing agency in Kolkata" in sent and "Best digital marketing agency in Mumbai" in sent

    cmp_ = c.get(base + f"/geo/prompts/{prompt_id}").json()
    assert [a["text"] for a in cmp_["asked"]][:2] == ["Best digital marketing agency in Kolkata",
                                                      "Best digital marketing agency in Mumbai"]
    by = {l["city"]: l for l in cmp_["locations"]}
    kol = by["Kolkata"]["engines"]["google_ai_overviews"]
    assert kol["mentioned"] is False and kol["applied_level"] == "city"
    assert kol["competitors"][0]["name"] == "Rival"
    # The prompt names Kolkata, so the answer naming it is not counted; the local results and phone prefix are.
    assert kol["verdict"] == "consistent" and kol["evidence_strength"] == "strong"
    assert by["Mumbai"]["engines"]["google_ai_overviews"]["mentioned"] is True

    obs = c.get(base + "/observations", params={"locations": "IN|kolkata|en"}).json()["observations"]
    full = c.get(base + f"/observations/{obs[0]['observation_id']}").json()
    assert full["sent_prompt"] == "Best digital marketing agency in Kolkata"
    gv = full["geo_verification"]
    assert gv["requested"]["city"] == "Kolkata" and gv["applied"]["provider_value"] == "Kolkata,West Bengal,India"

    locs = {l["city"]: l for l in c.get(base + "/geo/locations").json()["locations"]}
    assert locs["Kolkata"]["brand_mention_rate"]["value"] == 0.0 and locs["Mumbai"]["brand_mention_rate"]["value"] == 100.0
    assert locs["Kolkata"]["ranking"][0]["name"] == "Rival" and locs["Kolkata"]["lat"] == 22.57
    assert locs["Kolkata"]["verification"]["targeted_at_requested_level"]["value"] == 100.0

    cities = c.get(base + "/geo/cities", params={"country": "IN"}).json()["locations"]
    assert {l["city"] for l in cities} == {"Kolkata", "Mumbai", "Delhi"}
    countries = c.get(base + "/geo/countries").json()
    assert countries["countries"][0]["key"] == "IN" and countries["countries"][0]["locations"] == 3
    assert countries["languages"][0]["key"] == "en"
    rank = c.get(base + "/geo/rankings").json()["locations"]
    assert len(rank) == 3
    exe = c.get(base + "/geo/execution").json()["rows"]
    assert all(r["attempted"] == 2 and r["valid"] == 2 for r in exe)
    hist = c.get(base + "/geo/citation-history").json()
    assert len(hist["series"]) == 3
    assert c.get(base + "/geo/citation-history", params={"granularity": "hour"}).status_code == 400
    caps = c.get(base + "/geo/capabilities").json()
    aio = next(e for e in caps["engines"] if e["engine_key"] == "google_ai_overviews")
    assert aio["geo"]["levels"] == ["country", "region", "city"] and "No other proxy" in caps["proxy_policy"]
    assert c.get(base + "/geo/registry", params={"q": "kolk"}).json()["cities"][0]["name"] == "Kolkata"


def test_geographic_opportunities(env, monkeypatch):
    c, pid, org = _setup()
    base = f"/api/v1/projects/{pid}/ai-visibility"
    _run_twice(c, base)
    from app.ai_visibility import opportunities as opps

    pages = [{"url": "https://acme.in/mumbai", "title": "Acme Mumbai office", "headings": [], "text": "Our Mumbai team."}]
    monkeypatch.setattr(opps, "customer_pages_for", lambda org_id, project: (pages, "ana_1"))
    o = c.get(base + "/geo/opportunities").json()
    assert [f["label"] for f in o["brand_absent"]] == ["Kolkata, West Bengal, IN (en)"]
    dom = o["competitor_dominated"][0]
    assert dom["name"] == "Rival" and dom["gap_pts"] == 100.0 and dom["observation_ids"]
    lack = {f["label"].split(",")[0] for f in o["pages_lack_local_info"]}
    assert lack == {"Kolkata", "Delhi"}
    top = o["content_opportunities"][0]
    assert top["label"].startswith("Kolkata") and top["priority"] == "high"
    assert any("Publish a page for Kolkata" in r for r in top["recommendations"])

    monkeypatch.setattr(opps, "latest_analysis_id", lambda org_id, project: "ana_1")
    created = {}

    class Studio:
        def create_item(self, **kw):
            created.update(kw)
            return {"item_id": "cnt_geo", **kw}

    import app.content_studio.pipeline as pipeline

    monkeypatch.setattr(pipeline, "content_studio", Studio())
    r = c.post(base + "/geo/opportunities/send-to-studio", json={"location_key": "IN|kolkata|en"})
    assert r.status_code == 200, r.text
    assert created["pillar"] == "GEO" and created["brief"]["location_key"] == "IN|kolkata|en"
    assert c.post(base + "/geo/opportunities/send-to-studio", json={"location_key": "IN|mumbai|en"}).status_code == 404


def test_citations_declining_by_region(env):
    c, pid, org = _setup()
    base = f"/api/v1/projects/{pid}/ai-visibility"
    _run_twice(c, base)
    # Pretend Kolkata was cited in every answer in the previous window.
    with store.connect() as conn:
        old = (datetime.now(timezone.utc) - timedelta(days=40)).isoformat()
        rows = conn.execute("SELECT * FROM ai_visibility_observations WHERE location_key = 'IN|kolkata|en'").fetchall()
        for r in rows:
            d = dict(r)
            d.update(observation_id=d["observation_id"] + "_old", observed_at=old, brand_cited=1)
            cols = ",".join(d)
            conn.execute(f"INSERT INTO ai_visibility_observations ({cols}) VALUES ({','.join('?' * len(d))})", list(d.values()))
    o = c.get(base + "/geo/opportunities").json()
    dec = o["citations_declining"]
    assert dec and dec[0]["label"].startswith("Kolkata") and dec[0]["drop_pts"] == 100.0
