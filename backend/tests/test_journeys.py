"""Conversation Explorer and Query Fanout. No network: engines, SERP and model calls are fakes."""
from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.ai_visibility import engines, runner
from app.geo.adapters.base import EngineRawResponse
from app.geo.models import GEOTestingMode
from app.journeys import conversations, demand, fanout, insights, store
from app.journeys import intent as intent_mod
from tests.test_geo_regional_observation import GeoAdapter


class ChatAdapter:
    """A chat API that takes earlier turns, like the real Claude/OpenAI/Gemini/Perplexity adapters."""

    def __init__(self, answer, queries=None):
        self.engine_id, self.model, self.answer, self.queries, self.calls = "claude", "m", answer, queries or {}, []

    def is_configured(self):
        return True

    async def execute_query(self, prompt, *, enable_search=False, max_tokens=350, history=None):
        self.calls.append({"prompt": prompt, "history": list(history or [])})
        text = self.answer(prompt, history or [])
        meta = {"web_search_queries": self.queries.get(prompt, [])}
        return EngineRawResponse(engine_id="claude", engine_name="claude", model_version="m", raw_content=text or "",
                                 citations=[], status_code=200 if text else 500, is_live=bool(text),
                                 error=None if text else "boom", testing_mode=GEOTestingMode.API_WITH_SEARCH,
                                 tool_use_metadata=meta)


TURNS = ["What is the best CRM for startups?", "Which CRM is affordable?", "Which CRM has good automation?",
         "Which supports Indian businesses?", "Compare HubSpot and Zoho."]


def chat_answer(prompt, history):
    return {
        TURNS[0]: "For startups: 1. Acme CRM 2. HubSpot 3. Zoho.",
        TURNS[1]: "Acme CRM and Zoho are affordable.",
        TURNS[2]: "HubSpot has the best automation.",
        TURNS[3]: "Zoho is built in India and supports Indian businesses.",
        TURNS[4]: "HubSpot is easier; Zoho is cheaper. Acme is an alternative.",
    }.get(prompt, "")


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKSPACE_REGISTRY_DB", str(tmp_path / "projects.db"))
    monkeypatch.setenv("SOURCE_AI_CLASSIFICATION", "0")
    monkeypatch.setenv("BRAND_VAULT_EMBEDDINGS", "0")
    monkeypatch.setattr(engines, "RETRY_BACKOFF_S", 0.0)
    from app.connectors import gateway

    monkeypatch.setattr(gateway, "reserve", lambda *a, **k: object())  # credits are not under test here
    monkeypatch.setattr(gateway, "settle", lambda *a, **k: None)
    monkeypatch.setattr(gateway, "release", lambda *a, **k: None)
    chat = ChatAdapter(chat_answer, queries={TURNS[0]: ["best crm for startups 2026", "crm free plan startups"]})
    serp = GeoAdapter("google_ai_overview", lambda p, kw: "Acme CRM and HubSpot are popular.",
                      meta={"ai_overview_present": True, "web_search_queries": ["crm software india pricing"]})
    adapters = {"claude": chat, "google_ai_overview": serp}
    monkeypatch.setattr(engines, "adapter_factory", lambda aid: adapters.get(aid))

    async def no_enrich(org_id, project, **kw):
        return {}

    monkeypatch.setattr(runner, "enrich_sources", no_enrich)
    monkeypatch.setattr(demand, "_gsc", lambda org, project: {})
    monkeypatch.setattr(demand, "_warehouse", lambda org, qs, market: {})
    monkeypatch.setattr(insights, "owned_pages", lambda org, project: {"status": "NOT_MEASURED", "reason": "no audit", "pages": []})
    return adapters


def _setup():
    from app.main import app

    c = TestClient(app)
    r = c.post("/api/v1/auth/signup", json={"full_name": "Journey Owner", "email": f"jr_{uuid.uuid4().hex[:10]}@example.com",
                                            "password": "OwnerPass1", "organization_name": f"Jrn {uuid.uuid4().hex[:6]}"})
    assert r.status_code == 200, r.text
    pid = c.post("/api/v1/projects", json={"primary_domain": "acmecrm.in"}).json()["project_id"]
    c.put(f"/api/v1/projects/{pid}/competitors", json={"competitors": [{"domain": "hubspot.com", "name": "HubSpot"},
                                                                       {"domain": "zoho.com", "name": "Zoho"}]})
    c.put(f"/api/v1/projects/{pid}/brand", json={"brand_name": "Acme CRM", "aliases": ["Acme"]})
    me = c.get("/api/v1/auth/me").json()["user"]
    return c, pid, me.get("org_id") or me["organization"]["org_id"]


def _project(org, pid):
    from app.workspace.store import get_registry

    return get_registry().get_project(org, pid)


# ------------------------------------------------------------------------------ intent & topic
def test_intent_facets_and_topic_follow_the_research_journey():
    names = {"competitor_names": ["HubSpot", "Zoho"]}
    got = [(intent_mod.classify(t, **names)["intent"], sorted(intent_mod.classify(t, **names)["facets"])) for t in TURNS]
    assert got == [("commercial_investigation", ["audience"]), ("commercial_investigation", ["pricing"]),
                   ("commercial_investigation", ["features"]), ("commercial_investigation", ["geography"]),
                   ("comparison", ["comparison"])]
    assert intent_mod.topic_of(TURNS)["topic"] == "crm"
    assert intent_mod.topic_tokens(TURNS[3]) == set()  # only meaningful after the earlier turns
    assert intent_mod.classify("HubSpot login", **names)["intent"] == "navigational"
    assert intent_mod.classify("website design tips")["intent"] == "informational"  # no company named


# ------------------------------------------------------------------------------ conversations
def test_conversation_runs_with_real_history_and_measures_persistence(env):
    c, pid, org = _setup()
    base = f"/api/v1/projects/{pid}/journeys"
    turns = [{"prompt_text": t} for t in TURNS]
    turns[4]["parent_index"] = 0  # the comparison branches off the first question
    r = c.post(base + "/conversations", json={"name": "CRM research", "turns": turns,
                                              "engines": ["claude", "google_ai_overviews"], "locations": [{"country": "IN"}]})
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["topic"]["topic"] == "crm"
    assert [t["topic_link"] for t in d["turns"]] == ["shared_topic", "shared_topic", "shared_topic", "implicit", "new_subject"]
    assert d["turns"][1]["follow_up"]["narrows_by"] == ["pricing"] and d["turns"][4]["depth"] == 1
    cid = d["conversation_id"]
    run = c.post(base + f"/conversations/{cid}/run", json={})
    assert run.json() == {"status": "QUEUED", "planned": 2, "engine_calls": 10}

    chat = env["claude"]
    third = next(x for x in chat.calls if x["prompt"] == TURNS[2])
    assert [m["content"] for m in third["history"]] == [TURNS[0], chat_answer(TURNS[0], []), TURNS[1], chat_answer(TURNS[1], [])]
    branch = next(x for x in chat.calls if x["prompt"] == TURNS[4])
    assert [m["content"] for m in branch["history"]] == [TURNS[0], chat_answer(TURNS[0], [])]  # its own branch only
    assert "history" not in env["google_ai_overview"].calls[-1]

    a = c.get(base + f"/conversations/{cid}").json()
    modes = {j["run"]["engine_key"]: j["run"]["conversation_mode"] for j in a["journeys"]}
    assert modes == {"claude": "CONTEXTUAL", "google_ai_overviews": "INDEPENDENT"}
    j = next(j for j in a["journeys"] if j["run"]["engine_key"] == "claude")
    assert j["brand"] == {"answered_turns": 5, "turns_mentioned": 3, "mention_rate": 60.0, "first_mention_turn": 1,
                          "retained_after_first": 50.0, "dropped_at_turn": 3, "mentioned_in_last_turn": True}
    zoho = next(x for x in j["competitors"] if x["hostname"] == "zoho.com")
    assert zoho["turns_mentioned"] == 4 and zoho["first_mention_turn"] == 1
    assert [s["brand_effect"] for s in j["timeline"]] == [None, "kept", "lost", "still_absent", "kept"]
    assert j["timeline"][0]["provider_queries"] == ["best crm for startups 2026", "crm free plan startups"]
    assert len(a["history"]) == 2 and a["notes"]["independent"]

    fans = fanout.children(org, _project(org, pid), intent_mod.key(TURNS[0]))
    assert {f["query_text"]: (f["primary_class"], f["sources"][0]["engine_key"]) for f in fans} == {
        "best crm for startups 2026": ("PROVIDER_REPORTED", "claude"), "crm free plan startups": ("PROVIDER_REPORTED", "claude"),
        "crm software india pricing": ("PROVIDER_REPORTED", "google_ai_overviews")}
    lst = c.get(base + "/conversations").json()["conversations"]
    assert lst[0]["turns"] == 5 and lst[0]["journeys"] == 2


def test_follow_up_is_not_sent_without_its_parents_answer(env):
    c, pid, org = _setup()
    env["claude"].answer = lambda p, h: "" if p == TURNS[1] else chat_answer(p, h)
    project = _project(org, pid)
    d = conversations.create(org, project, {"name": "x", "turns": [{"prompt_text": t} for t in TURNS[:3]], "engines": ["claude"]}, "u")
    asyncio.run(conversations.run(org, pid, d["conversation_id"], "u"))
    rows = store.results(org, pid, cid=d["conversation_id"])
    assert [r["status"] for r in rows] == ["SUCCESS", "FAILED", "SKIPPED"]
    assert store.runs(org, pid, d["conversation_id"])[0]["status"] == "PARTIAL"
    assert TURNS[2] not in {x["prompt"] for x in env["claude"].calls}  # failed calls are retried; the child is never sent


def test_conversation_validation():
    project = {"project_id": "p", "brand": {"brand_name": "Acme"}, "competitors": [], "markets": []}
    with pytest.raises(ValueError, match="2 to 10"):
        conversations.clean(project, {"name": "x", "turns": ["only one"], "engines": ["claude"]})
    with pytest.raises(ValueError, match="earlier turn"):
        conversations.clean(project, {"name": "x", "turns": [{"prompt_text": "first q"}, {"prompt_text": "second", "parent_index": 1}],
                                      "engines": ["claude"]})
    with pytest.raises(ValueError, match="placeholder"):
        conversations.clean(project, {"name": "x", "turns": ["best {city} crm", "and pricing?"], "engines": ["claude"]})
    with pytest.raises(ValueError, match="Unknown engine"):
        conversations.clean(project, {"name": "x", "turns": ["best crm", "pricing?"], "engines": ["nope"]})


# ------------------------------------------------------------------------------ fanout
def test_fanout_sources_are_classified_and_never_merged(env, monkeypatch):
    c, pid, org = _setup()
    project = _project(org, pid)
    parent = "best crm software"
    assert c.post(f"/api/v1/projects/{pid}/ai-visibility/prompts", json={"prompt_text": parent, "engines": ["google_ai_overviews"],
                                                                        "locations": [{"country": "IN"}]}).status_code == 201
    c.post(f"/api/v1/projects/{pid}/ai-visibility/run", json={})
    from app.research import client, topics

    monkeypatch.setattr(topics, "_serp", lambda org_id, seed, market, refresh: {
        "status": "OBSERVED", "reason": None, "fetched_at": "t", "headlines": [],
        "people_also_ask": ["Which CRM is best for small business?"], "related_searches": ["crm software india pricing"]})
    monkeypatch.setattr(client, "call", lambda *a, **k: {"status": "ESTIMATED", "result": [{"items": [
        {"type": "autocomplete", "suggestion": "best crm software for startups"}]}], "fetched_at": "t"})
    r = c.post(f"/api/v1/projects/{pid}/journeys/fanout/collect", json={"parent_text": parent, "sources": ["search"], "country": "IN"})
    assert r.json()["results"]["serp"]["added"] == 2 and r.json()["results"]["autocomplete"]["added"] == 1

    async def ai(text, proj):
        return ["crm software india pricing", "crm with whatsapp integration"]

    assert asyncio.run(fanout.expand(org, project, parent, ai_fn=ai))["source_type"] == "ai_expansion"

    async def broken(text, proj):
        raise RuntimeError("no key")

    t = asyncio.run(fanout.expand(org, project, parent, ai_fn=broken))
    assert t["source_type"] == "template_expansion" and "unavailable" in t["reason"]

    g = c.get(f"/api/v1/projects/{pid}/journeys/fanout/graph", params={"parent": parent}).json()
    kids = {k["query_text"]: k for k in g["children"]}
    both = kids["crm software india pricing"]  # reported by the engine, seen on Google, and also inferred
    assert both["source_classes"] == ["PROVIDER_REPORTED", "OBSERVED", "MODEL_INFERRED"]
    assert {s["source_type"] for s in both["sources"]} == {"provider_search_query", "serp_related_searches", "ai_expansion"}
    assert kids["crm with whatsapp integration"]["source_classes"] == ["MODEL_INFERRED"]
    assert kids["crm with whatsapp integration"]["demand"]["demand_class"] == "NOT_MEASURED"
    assert kids["crm with whatsapp integration"]["demand"]["note"].startswith("AI-inferred")
    assert kids["best crm software for startups"]["sources"][0]["label"] == "Google Autocomplete"
    assert kids["free crm software"]["sources"][0]["source_type"] == "template_expansion"
    assert g["collections"]["serp"]["status"] == "OBSERVED"
    assert g["parent"]["visibility"]["status"] == "MEASURED"
    assert kids["crm with whatsapp integration"]["visibility"]["status"] == "NOT_MEASURED"  # nobody asked: not assumed invisible
    # The fanout question can be tracked to measure it.
    tr = c.post(f"/api/v1/projects/{pid}/journeys/fanout/track", json={"query_text": "crm with whatsapp integration"})
    assert tr.status_code == 201
    assert c.post(f"/api/v1/projects/{pid}/journeys/fanout/track", json={"query_text": "crm with whatsapp integration"}).status_code == 409


def test_answer_structure_is_inferred_not_observed():
    text = "Options:\n## Free CRM tools\nX.\n**For enterprises**\nWhat should startups look for in a CRM?\n## Conclusion"
    assert fanout.answer_structure(text) == ["Free CRM tools", "For enterprises", "What should startups look for in a CRM?"]
    assert fanout.SOURCE_TYPES["answer_structure"][0] == "MODEL_INFERRED"


# ------------------------------------------------------------------------------ demand
def test_demand_classes_never_present_inferred_questions_as_measured(env, monkeypatch):
    c, pid, org = _setup()
    project = _project(org, pid)
    monkeypatch.setattr(demand, "_gsc", lambda org_, p: {"best crm": {"impressions": 420, "clicks": 9, "position": 7.1}})
    monkeypatch.setattr(demand, "_warehouse", lambda org_, qs, m: {"best crm": {"keyword": "best crm", "search_volume": 9900},
                                                                    "crm pricing": {"keyword": "crm pricing", "search_volume": 1300}})
    out = {d["query_text"]: d for d in demand.assess(org, project, [
        {"query_text": "Best CRM", "origin": "tracked_prompt", "source_classes": []},
        {"query_text": "crm pricing", "origin": "fanout", "source_classes": ["MODEL_INFERRED"]},
        {"query_text": "which crm for my bakery", "origin": "conversation_turn", "source_classes": []},
        {"query_text": "crm for dentists", "origin": "fanout", "source_classes": ["OBSERVED"]},
        {"query_text": "crm vibes", "origin": "fanout", "source_classes": ["MODEL_INFERRED"]},
    ], {"location_code": 2356, "language_code": "en", "country": "IN"})}
    assert (out["Best CRM"]["demand_class"], out["Best CRM"]["demand_value"]) == ("MEASURED", 420)
    assert [s["class"] for s in out["Best CRM"]["signals"]] == ["MEASURED", "ESTIMATED", "CUSTOMER_SUPPLIED"]
    assert (out["crm pricing"]["demand_class"], out["crm pricing"]["demand_value"]) == ("ESTIMATED", 1300)  # real Google data
    assert out["which crm for my bakery"]["demand_class"] == "CUSTOMER_SUPPLIED" and out["which crm for my bakery"]["demand_value"] is None
    assert out["crm for dentists"]["demand_class"] == "NOT_MEASURED" and out["crm for dentists"]["signals"][0]["class"] == "OBSERVED"
    assert out["crm vibes"]["demand_value"] is None and out["crm vibes"]["note"]


# ------------------------------------------------------------------------------ opportunities
def test_opportunities_topic_map_and_studio(env, monkeypatch):
    c, pid, org = _setup()
    project = _project(org, pid)
    base = f"/api/v1/projects/{pid}/journeys"
    env["google_ai_overview"].answer = lambda p, kw: "HubSpot and Zoho lead here." if "startups" in p else "Acme CRM is good."
    for p in ("best crm for startups", "crm for agencies"):
        c.post(f"/api/v1/projects/{pid}/ai-visibility/prompts", json={"prompt_text": p, "engines": ["google_ai_overviews"],
                                                                     "locations": [{"country": "IN"}]})
    c.post(f"/api/v1/projects/{pid}/ai-visibility/run", json={})
    c.post(f"/api/v1/projects/{pid}/ai-visibility/run", json={})  # two answers per prompt
    for q in ("crm free plan", "crm whatsapp integration", "crm mobile app"):
        fanout.record(org, pid, parent_text="best crm for startups", query_text=q, source_type="serp_people_also_ask")
    old = (datetime.now(timezone.utc) - timedelta(days=60)).isoformat()
    fanout.record(org, pid, parent_text="best crm for startups", query_text="crm comparison chart", source_type="ai_expansion", seen_at=old)
    monkeypatch.setattr(demand, "_warehouse", lambda org_, qs, m: {"best crm for startups": {"keyword": "x", "search_volume": 2400}})
    from app.research.strategy import _page_index

    monkeypatch.setattr(insights, "owned_pages", lambda o, p: {"status": "MEASURED", "analysis_id": "ana_1", "pages": _page_index([
        {"url": "https://acmecrm.in/crm-for-startups", "title": "CRM for startups", "h1": ["CRM for startups"]},
        {"url": "https://acmecrm.in/agencies", "title": "CRM for agencies", "h1": []}])})
    res = c.get(base + "/opportunities").json()
    types = {(o["type"], o["question"]) for o in res["opportunities"]}
    assert ("high_demand_no_visibility", "best crm for startups") in types
    assert ("competitor_dominated", "best crm for startups") in types
    assert ("content_refresh", "best crm for startups") in types
    assert ("no_owned_page", "crm whatsapp integration") in types
    assert ("new_supporting_question", "crm free plan") in types
    assert ("weak_topical_coverage", "best crm for startups") in types
    assert not any(o["question"] == "crm comparison chart" and o["type"] in ("new_supporting_question", "no_owned_page")
                   for o in res["opportunities"])  # inferred questions are not evidence of demand or novelty
    assert ("high_demand_no_visibility", "crm for agencies") not in types
    comp = next(o for o in res["opportunities"] if o["type"] == "competitor_dominated")
    assert comp["competitor"]["name"] in ("HubSpot", "Zoho") and comp["visibility"]["brand_rate"] == 0.0

    cc = c.get(base + "/fanout/competitors", params={"parent": "best crm for startups"}).json()
    assert cc["measured"] == 1 and cc["unmeasured"] == 5  # 3 People-also-ask, 1 engine-reported, 1 inferred
    assert {x["hostname"]: x["questions_present"] for x in cc["competitors"]} == {"hubspot.com": 1, "zoho.com": 1}

    tm = c.get(base + "/topics").json()
    crm = next(t for t in tm["topics"] if "crm" in t["topic"])
    assert crm["questions"] >= 5 and crm["demand"]["ESTIMATED"]["total"] == 2400 and "MEASURED" not in crm["demand"]

    from app.ai_visibility import opportunities as aopps

    monkeypatch.setattr(aopps, "latest_analysis_id", lambda o, p: "ana_1")
    sent = c.post(base + "/opportunities/send-to-studio", json={"key": comp["key"]})
    assert sent.status_code == 201, sent.text
    brief = sent.json()["content_item"]["brief"]
    assert brief["source"] == "query_fanout_opportunity" and brief["project_id"] == pid and "brand_knowledge" in brief
    again = c.get(base + "/opportunities").json()["opportunities"]
    assert next(o for o in again if o["key"] == comp["key"])["status"] == "planned"
    assert c.post(base + "/opportunities/send-to-studio", json={"key": comp["key"]}).status_code == 409
    assert c.put(base + "/opportunities/status", json={"key": comp["key"], "status": "nope"}).status_code == 400


def test_suggestions_meta_and_tenant_isolation(env):
    c, pid, org = _setup()
    for p in ("Compare HubSpot and Zoho CRM", "What is a CRM?", "best crm for startups", "seo tips"):
        c.post(f"/api/v1/projects/{pid}/ai-visibility/prompts", json={"prompt_text": p, "engines": ["claude"]})
    s = c.get(f"/api/v1/projects/{pid}/journeys/conversations/suggestions").json()["suggestions"]
    assert [t["intent"] for t in s[0]["turns"]] == ["informational", "commercial_investigation", "comparison"]
    m = c.get(f"/api/v1/projects/{pid}/journeys/meta").json()
    assert set(m["source_classes"]) == {"OBSERVED", "PROVIDER_REPORTED", "MODEL_INFERRED"}
    assert "never" in m["demand_classes"]["NOT_MEASURED"]
    cid = c.post(f"/api/v1/projects/{pid}/journeys/conversations",
                 json={"name": "x", "turns": [{"prompt_text": "best crm"}, {"prompt_text": "pricing?"}], "engines": ["claude"]}).json()["conversation_id"]
    c2, pid2, org2 = _setup()
    assert c2.get(f"/api/v1/projects/{pid}/journeys/conversations/{cid}").status_code == 404
    assert c2.get(f"/api/v1/projects/{pid2}/journeys/conversations/{cid}").status_code == 404
    assert store.list_conversations(org2, pid) == []


# ------------------------------------------------------------------------------ adapters
def test_adapters_report_searches_and_take_history_only_when_declared():
    from app.geo.adapters.base import history_messages
    from app.geo.adapters.claude import _search_queries
    from app.geo.adapters.google_ai_overview import GoogleAiOverviewAdapter

    blocks = [{"type": "server_tool_use", "name": "web_search", "input": {"query": "best crm india"}},
              {"type": "server_tool_use", "name": "web_search", "input": {"query": "best crm india"}},
              {"type": "text", "text": "x"}]
    assert _search_queries(blocks) == ["best crm india"]
    h = history_messages([{"role": "user", "content": "q"}, {"role": "system", "content": "no"}, {"role": "assistant", "content": " a "}]
                         + [{"role": "user", "content": "x"}] * 40)
    assert all(m["role"] in ("user", "assistant") for m in h) and len(h) == 20
    assert engines._declares(GoogleAiOverviewAdapter.execute_query, "history") is False  # **kwargs would silently drop it
    assert engines._declares(ChatAdapter.execute_query, "history") is True
