"""AI visibility monitoring: extraction, denominators, prompts, runs, history, geography, alerts."""
from __future__ import annotations

import asyncio
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.ai_visibility import engines, extraction, metrics, runner, store
from app.connectors import gateway
from app.geo.adapters.base import EngineRawResponse
from app.geo.models import GEOTestingMode

ANSWER = (
    "Here are the best CRM tools:\n"
    "1. **Rival** - a popular choice for small teams.\n"
    "2. **Acme** - reliable and easy to use, recommended for growing companies.\n"
    "3. Other Corp - limited features.\n\n"
    "Sources: https://acme.io/crm and https://rival.com/pricing"
)


class FakeAdapter:
    def __init__(self, engine_id, answers, *, configured=True, country_echo=False, model="fake-model-1", observed=None):
        self.engine_id, self.model, self._answers = engine_id, model, list(answers)
        self._configured, self._echo, self._observed = configured, country_echo, observed
        self.calls = []

    def is_configured(self):
        return self._configured

    async def execute_query(self, prompt, locale="en-US", client=None, *, country="US"):
        self.calls.append({"prompt": prompt, "country": country})
        a = self._answers.pop(0) if len(self._answers) > 1 else self._answers[0]
        if isinstance(a, Exception):
            raise a
        if isinstance(a, tuple):  # (status_code, error)
            return EngineRawResponse(engine_id=self.engine_id, engine_name=self.engine_id, model_version=self.model,
                                     raw_content="", status_code=a[0], error=a[1], is_live=False)
        return EngineRawResponse(engine_id=self.engine_id, engine_name=self.engine_id, model_version=self.model,
                                 raw_content=a, citations=["https://acme.io/crm"] if "acme.io" in a else [],
                                 status_code=200, is_live=True, testing_mode=GEOTestingMode.API_WITH_SEARCH,
                                 tool_use_metadata={**({"requested_country": country} if self._echo else {}),
                                                    **({"observed_country": self._observed,
                                                        "observed_country_source": "provider_response"}
                                                       if self._observed else {})})


@pytest.fixture
def fakes(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKSPACE_REGISTRY_DB", str(tmp_path / "projects.db"))
    monkeypatch.setattr(engines, "RETRY_BACKOFF_S", 0.0)
    adapters = {
        "perplexity_consumer": FakeAdapter("perplexity_consumer", [ANSWER], country_echo=True),
        "claude": FakeAdapter("claude", ["Acme is overpriced and has had complaints. Rival is a great option."]),
        "grok": FakeAdapter("grok", [(503, "upstream unavailable")]),
    }
    monkeypatch.setattr(engines, "adapter_factory", lambda aid: adapters.get(aid))
    return adapters


def _setup():
    from app.main import app

    c = TestClient(app)
    r = c.post("/api/v1/auth/signup", json={"full_name": "AIV Owner", "email": f"aiv_{uuid.uuid4().hex[:10]}@example.com",
                                            "password": "OwnerPass1", "organization_name": f"AIV {uuid.uuid4().hex[:6]}"})
    assert r.status_code == 200, r.text
    pid = c.post("/api/v1/projects", json={"primary_domain": "acme.io"}).json()["project_id"]
    assert c.put(f"/api/v1/projects/{pid}/competitors", json={"competitors": [{"domain": "rival.com", "name": "Rival"}]}).status_code == 200
    assert c.put(f"/api/v1/projects/{pid}/brand", json={"brand_name": "Acme", "industry": "software",
                                                       "focus_areas": ["CRM software"]}).status_code == 200
    me = c.get("/api/v1/auth/me").json()["user"]
    return c, pid, me.get("org_id") or me["organization"]["org_id"]


# ------------------------------------------------------------------------------ extraction
def test_extraction_positions_recommendation_citations_and_links_are_not_mentions():
    out = extraction.extract(ANSWER, ["https://acme.io/crm", "https://rival.com/pricing"],
                             brand={"name": "Acme", "hosts": ["acme.io"]},
                             competitors=[{"name": "Rival", "hostname": "rival.com"}], products=["CRM"])
    b, r = out["brand"], out["competitors"][0]
    assert b["mentioned"] and b["recommended"] and b["position"] == 2 and b["list_rank"] == 2
    assert b["cited"] and b["citation_position"] == 1 and b["citation_count"] == 1
    assert b["sentiment"] == "positive"
    assert r["mentioned"] and r["position"] == 1 and r["cited"] and r["citation_position"] == 2
    assert [c["ownership"] for c in out["citations"]] == ["owned", "competitor"]

    # A URL typed into the answer is neither a mention nor a citation: it is kept as a text link.
    only_link = extraction.extract("See https://acme.io/page for details.", [], brand={"name": "Acme", "hosts": ["acme.io"]},
                                   competitors=[])
    assert not only_link["brand"]["mentioned"] and not only_link["brand"]["cited"]
    assert only_link["citations"] == [] and only_link["text_links"] == ["https://acme.io/page"]

    neg = extraction.extract("I would not recommend Acme; it is expensive and buggy.", [],
                             brand={"name": "Acme", "hosts": ["acme.io"]}, competitors=[])
    assert neg["brand"]["mentioned"] and not neg["brand"]["recommended"] and neg["brand"]["sentiment"] == "negative"


# ------------------------------------------------------------------------------ denominators
def _obs(status, mentioned=None, engine="claude", comp_mentioned=False, prompt="p1", ts="2026-12-01T00:00:00+00:00"):
    return {"observation_id": uuid.uuid4().hex, "status": status, "brand_mentioned": mentioned, "brand_cited": False,
            "brand_recommended": False, "brand_position": 1 if mentioned else None, "engine_key": engine,
            "prompt_id": prompt, "prompt_version": 1, "location_key": "US||en", "citations": [], "observed_at": ts,
            "competitors": [{"hostname": "rival.com", "mentioned": comp_mentioned, "position": 2 if comp_mentioned else None}]}


def test_failed_observations_are_not_zero_visibility():
    comps = [{"hostname": "rival.com", "name": "Rival"}]
    s = metrics.summarize([_obs("SUCCESS", True, comp_mentioned=True), _obs("SUCCESS", False),
                           _obs("FAILED"), _obs("UNAVAILABLE"), _obs("EMPTY")], comps)
    assert s["brand_mention_rate"] == {"value": 50.0, "numerator": 1, "denominator": 2, "status": "MEASURED"}
    assert s["response_coverage"]["value"] == 40.0 and s["observations"]["failed"] == 1
    assert s["share_of_voice"]["value"] == 50.0
    assert s["competitors"][0]["mention_rate"]["value"] == 50.0

    none = metrics.summarize([_obs("FAILED"), _obs("UNAVAILABLE")], comps)
    assert none["brand_mention_rate"]["value"] is None and none["brand_mention_rate"]["status"] == "NOT_MEASURED"


# ------------------------------------------------------------------------------ engines
def test_engine_catalogue_and_availability(fakes):
    keys = set(engines.ENGINES)
    assert {"chatgpt", "chatgpt_search", "google_ai_overviews", "google_ai_mode", "gemini", "perplexity", "claude",
            "copilot", "grok", "deepseek", "meta_ai"} <= keys
    avail = {a["key"]: a for a in engines.availability()}
    assert avail["perplexity"]["available"] and avail["perplexity"]["active_method"]["collection"] == engines.LIVE_PRODUCT
    assert not avail["meta_ai"]["supported"] and not avail["meta_ai"]["available"]
    assert not avail["chatgpt"]["available"] and avail["chatgpt"]["unavailable_reasons"]


def test_execute_retries_transient_errors_then_succeeds(fakes, monkeypatch):
    fakes["grok"]._answers = [(503, "upstream unavailable"), "Acme is great."]
    out = asyncio.run(engines.execute("org_aiv_test", "grok", "best crm?", {"country": "US", "city": "", "language": "en"}))
    assert out["status"] == "SUCCESS" and out["attempts"] == 2
    assert out["geo_status"] == engines.GEO_NOT_CONTROLLED

    fakes["grok"]._answers = [(401, "bad key")]
    out = asyncio.run(engines.execute("org_aiv_test", "grok", "best crm?", {"country": "US", "city": "", "language": "en"}))
    assert out["status"] == "FAILED" and out["attempts"] == 1


def test_geo_requested_vs_verified(fakes):
    loc = {"country": "IN", "city": "Kolkata", "language": "en"}
    out = asyncio.run(engines.execute("org_aiv_test", "perplexity", "best crm?", loc))
    assert fakes["perplexity_consumer"].calls[-1]["country"] == "IN"
    # The country we routed through is echoed back by the adapter: a request, not a verification.
    assert out["geo_status"] == engines.GEO_COUNTRY_ONLY and out["verified_geo"] is None
    assert out["geo_applied"]["requested_level"] == "city" and out["geo_applied"]["level"] == "country"
    # Only a location field the provider derived itself confirms the country.
    fakes["perplexity_consumer"]._observed = "IN"
    out = asyncio.run(engines.execute("org_aiv_test", "perplexity", "best crm?", {"country": "IN"}))
    assert out["geo_status"] == engines.GEO_PROVIDER_CONFIRMED and out["verified_geo"]["country"] == "IN"
    fakes["perplexity_consumer"]._observed = "US"
    out = asyncio.run(engines.execute("org_aiv_test", "perplexity", "best crm?", {"country": "IN"}))
    assert out["geo_status"] == engines.GEO_MISMATCH
    fakes["perplexity_consumer"]._observed = None
    out = asyncio.run(engines.execute("org_aiv_test", "claude", "best crm?", loc, localize_api_prompts=True))
    assert out["geo_status"] == engines.GEO_PROMPT_HINT_ONLY
    assert "Kolkata" in fakes["claude"].calls[-1]["prompt"]


# ------------------------------------------------------------------------------ prompts
def test_prompt_management_versions_suggestions_import(fakes):
    c, pid, org = _setup()
    base = f"/api/v1/projects/{pid}/ai-visibility"
    r = c.post(base + "/prompts", json={"prompt_text": "What is the best CRM software?", "category": "product_discovery",
                                        "tags": ["Core"], "priority": "high", "campaign": "Q1",
                                        "locations": [{"country": "US"}, {"country": "IN", "city": "Kolkata"}]})
    assert r.status_code == 201, r.text
    p = r.json()
    assert p["version"] == 1 and p["tags"] == ["core"] and len(p["locations"]) == 2
    assert c.post(base + "/prompts", json={"prompt_text": "what is the best crm software?"}).status_code == 409
    assert c.post(base + "/prompts", json={"prompt_text": "Valid text", "category": "nope"}).status_code == 400

    up = c.patch(base + f"/prompts/{p['prompt_id']}", json={"priority": "low"}).json()
    assert up["version"] == 1 and up["prompt_id"] == p["prompt_id"]
    up = c.patch(base + f"/prompts/{p['prompt_id']}", json={"prompt_text": "Which CRM software is best?"}).json()
    assert up["version"] == 2 and up["prompt_id"] == p["prompt_id"]
    detail = c.get(base + f"/prompts/{p['prompt_id']}").json()
    assert [ch["changed_fields"] for ch in detail["changes"]] == [["created"], ["priority"], ["prompt_text"]]

    sug = c.get(base + "/prompts/suggestions").json()
    cats = {s["category"] for s in sug["suggestions"]}
    assert {"brand_awareness", "product_discovery", "competitor_comparison"} <= cats

    imp = c.post(base + "/prompts/import", json={"text": "prompt,category,tags,country,city\n"
                                                         "Best CRM in Mumbai,local,local;city,IN,Mumbai\n"
                                                         "x,informational,,US,\n"}).json()
    assert len(imp["created"]) == 1 and imp["created"][0]["locations"][0]["city"] == "Mumbai"
    assert imp["skipped"][0]["row"] == 2

    assert c.post(base + "/prompts/bulk-enable", json={"prompt_ids": [p["prompt_id"]], "enabled": False}).json()["changed"] == 1
    listed = c.get(base + "/prompts").json()
    assert {x["prompt_id"]: x["enabled"] for x in listed["prompts"]}[p["prompt_id"]] is False
    assert "Q1" in listed["campaigns"]


def test_legacy_prompt_lab_prompts_are_tracked_with_same_id(fakes):
    from app.workspace import prompts as legacy

    c, pid, org = _setup()
    old = legacy.add_prompt(org, pid, "Is Acme legit?", category="commercial")
    rows = c.get(f"/api/v1/projects/{pid}/ai-visibility/prompts").json()["prompts"]
    mine = next(r for r in rows if r["prompt_id"] == old["prompt_id"])
    assert mine["category"] == "commercial_investigation" and mine["locations"][0]["country"] == "US"


# ------------------------------------------------------------------------------ runs, metrics, evidence
def _age(observation_ids, days):
    with sqlite3.connect(store.db_path()) as conn:
        ts = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
        conn.executemany("UPDATE ai_visibility_observations SET observed_at = ? WHERE observation_id = ?",
                         [(ts, i) for i in observation_ids])


def test_run_records_every_slot_and_metrics_exclude_failures(fakes, monkeypatch):
    monkeypatch.setenv("ENFORCE_PLAN_LIMITS", "false")  # four engines on one prompt; plan limits are tested in test_plan_limits
    c, pid, org = _setup()
    base = f"/api/v1/projects/{pid}/ai-visibility"
    c.post(base + "/prompts", json={"prompt_text": "What is the best CRM software?", "engines": ["perplexity", "claude",
                                                                                                "grok", "meta_ai"]})
    q = c.post(base + "/run", json={}).json()
    assert q == {"status": "QUEUED", "planned": 4}
    run = c.get(base + "/runs").json()["runs"][0]
    assert (run["planned"], run["succeeded"], run["failed"], run["unavailable"]) == (4, 2, 1, 1)
    assert run["status"] == "PARTIAL"

    ov = c.get(base + "/overview").json()
    s = ov["summary"]
    assert s["observations"] == {"scheduled": 4, "valid": 2, "failed": 1, "unavailable": 1, "empty": 0}
    assert s["brand_mention_rate"]["value"] == 100.0 and s["brand_mention_rate"]["denominator"] == 2
    assert s["response_coverage"]["value"] == 50.0
    assert s["citation_frequency"]["value"] == 50.0
    assert s["sentiment"]["distribution"]["positive"] == 1 and s["sentiment"]["distribution"]["negative"] == 1
    eng = {e["engine_key"]: e for e in ov["engines"]}
    assert eng["grok"]["brand_mention_rate"]["value"] is None and eng["grok"]["last_status"] == "FAILED"
    assert eng["perplexity"]["models_seen"] == ["fake-model-1"]

    obs = c.get(base + "/observations", params={"status": "SUCCESS", "engines": "perplexity"}).json()["observations"]
    assert len(obs) == 1
    full = c.get(base + f"/observations/{obs[0]['observation_id']}").json()
    assert full["raw_content"] == ANSWER and full["extraction"]["brand"]["passages"]

    cit = c.get(base + "/citations").json()
    assert cit["ownership_share"]["owned"]["numerator"] >= 1 and cit["owned_urls"][0]["url"] == "https://acme.io/crm"
    comp = c.get(base + "/competitors").json()
    assert comp["competitors"][0]["hostname"] == "rival.com" and comp["competitors"][0]["mention_rate"]["value"] == 100.0
    perf = c.get(base + "/prompt-performance").json()["prompts"][0]
    assert perf["engines"]["grok"]["status"] == "FAILED" and perf["engines"]["perplexity"]["mentioned"] is True


def test_compare_is_like_for_like_and_finds_lost_visibility(fakes):
    c, pid, org = _setup()
    base = f"/api/v1/projects/{pid}/ai-visibility"
    c.post(base + "/prompts", json={"prompt_text": "What is the best CRM software?", "engines": ["perplexity", "claude"]})
    c.post(base + "/run", json={})
    first = [o["observation_id"] for o in c.get(base + "/observations").json()["observations"]]
    _age(first, 7)  # exactly a week ago is always in the previous calendar week
    fakes["perplexity_consumer"]._answers = ["Rival is the best CRM."]  # Acme disappears this week
    fakes["claude"]._answers = [(500, "boom")]  # claude fails this week: must not count as lost visibility
    c.post(base + "/run", json={})

    out = c.get(base + "/compare", params={"period": "week"}).json()
    assert out["matched_slots"] == 1
    assert out["metrics"]["brand_mention_rate"]["change_pts"] == -100.0
    assert [l["engine_key"] for l in out["lost_visibility"]] == ["perplexity"]
    assert out["unmatched"]["previous_only"] == 1  # claude failed this week, so it is not compared
    assert out["all_observations"]["current"]["observations"]["failed"] == 1
    assert c.get(base + "/compare", params={"period": "year"}).status_code == 400

    trs = metrics.latest_transitions(org, pid)
    assert len(trs) == 1 and trs[0]["previous"]["brand_mentioned"] and not trs[0]["current"]["brand_mentioned"]

    from app.workspace import monitoring

    res = monitoring.evaluate(org, c.get(f"/api/v1/projects/{pid}").json(), deliver=False)
    assert any(a["rule"] == "prompt_visibility_lost" for a in res["created"])


def test_geo_breakdown_and_trends(fakes):
    c, pid, org = _setup()
    base = f"/api/v1/projects/{pid}/ai-visibility"
    c.post(base + "/prompts", json={"prompt_text": "What is the best accounting software?", "engines": ["perplexity"],
                                    "locations": [{"country": "IN", "city": "Kolkata"}, {"country": "GB"},
                                                  {"country": "SG"}]})
    c.post(base + "/run", json={})
    geo = c.get(base + "/geo").json()
    by = {l["location_key"]: l for l in geo["locations"]}
    assert set(by) == {"IN|kolkata|en", "GB||en", "SG||en"}
    assert by["IN|kolkata|en"]["geo_status"] == {"COUNTRY_ONLY": 1}
    assert by["GB||en"]["geo_status"] == {"PROVIDER_TARGETED": 1}  # requested at the provider, not verified
    assert by["GB||en"]["requested"]["country"] == "GB"
    tr = c.get(base + "/trends", params={"by": "location"}).json()
    assert len(tr["series"]) == 3 and tr["series"][0]["points"][0]["brand_mention_rate"] == 100.0
    assert c.get(base + "/trends", params={"granularity": "hour"}).status_code == 400


def test_scheduler_only_runs_enabled_projects_and_due_slots(fakes):
    c, pid, org = _setup()
    base = f"/api/v1/projects/{pid}/ai-visibility"
    c.post(base + "/prompts", json={"prompt_text": "What is the best CRM software?", "engines": ["claude"],
                                    "tracking_frequency": "daily"})
    assert asyncio.run(runner.run_all_due()) == 0  # monitoring not enabled
    assert c.put(base + "/settings", json={"enabled": True}).status_code == 200
    assert asyncio.run(runner.run_all_due()) == 1
    assert asyncio.run(runner.run_all_due()) == 0  # not due again for a day


def test_budget_block_marks_remaining_slots_unavailable(fakes):
    c, pid, org = _setup()
    base = f"/api/v1/projects/{pid}/ai-visibility"
    c.post(base + "/prompts", json={"prompt_text": "What is the best CRM software?", "engines": ["claude"],
                                    "locations": [{"country": "US"}, {"country": "GB"}, {"country": "IN"}]})
    gateway.set_budget(org, provider="anthropic", period="day", limit_calls=1)
    runner.CONCURRENCY, old = 1, runner.CONCURRENCY
    try:
        out = asyncio.run(runner.run_project(org, pid, force=True))
    finally:
        runner.CONCURRENCY = old
    assert out["status"] == "BLOCKED" and out["counts"] == {"SUCCESS": 1, "UNAVAILABLE": 2}
    s = c.get(base + "/overview").json()["summary"]
    assert s["brand_mention_rate"]["denominator"] == 1 and s["response_coverage"]["value"] == pytest.approx(33.3)
