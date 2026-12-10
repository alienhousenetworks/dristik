"""Owned research warehouse: capture beside DataForSEO, tenant isolation, history, and Dristik's link verifier."""
from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app.research import client, link_verifier, warehouse

US = {"location_code": 2840, "language_code": "en"}

KW_RESULT = [{"location_code": 2840, "language_code": "en", "items": [
    {"keyword": "best crm", "keyword_info": {"search_volume": 9900, "cpc": 12.5, "competition": 0.8,
                                             "monthly_searches": [{"year": 2026, "month": 10, "search_volume": 9000},
                                                                  {"year": 2026, "month": 11, "search_volume": 9900}]},
     "keyword_properties": {"keyword_difficulty": 71}, "search_intent_info": {"main_intent": "commercial"}},
    {"keyword_data": {"keyword": "crm for startups", "keyword_info": {"search_volume": 880}}},
]}]

SERP_RESULT = [{"keyword": "best crm", "se_results_count": 1000, "items": [
    {"type": "paid", "rank_group": 1, "domain": "ads.rival.com", "title": "Rival CRM", "description": "Try free",
     "url": "https://ads.rival.com/x"},
    {"type": "organic", "rank_group": 1, "domain": "rival.com", "url": "https://rival.com/"},
    {"type": "organic", "rank_group": 3, "domain": "www.acme.io", "url": "https://acme.io/crm"},
    {"type": "related_searches", "items": ["crm software", "best crm"]},
    {"type": "people_also_ask", "items": [{"title": "What is the best CRM?"}]},
]}]


def _links(lost=False):
    return [{"total_count": 1, "items": [
        {"url_from": "https://blog.example.org/post", "domain_from": "blog.example.org", "url_to": "https://acme.io/",
         "domain_to": "acme.io", "anchor": "Acme", "dofollow": True, "domain_from_rank": 300, "is_lost": lost}]}]


def _refdomains(*domains):
    return [{"items": [{"domain": d, "rank": 100 + i, "backlinks": 3} for i, d in enumerate(domains)]}]


# ------------------------------------------------------------------ isolation
def test_provider_data_is_isolated_to_the_paying_org():
    warehouse.capture(warehouse.KEYWORD_PATHS[1], [US], KW_RESULT, org_id="org_a", credential_mode="env")
    a = warehouse.keyword_lookup("org_a", ["best crm", "crm for startups", "unknown"], 2840, "en")
    assert {r["keyword"] for r in a["rows"]} == {"best crm", "crm for startups"}
    assert a["missing"] == ["unknown"]
    best = next(r for r in a["rows"] if r["keyword"] == "best crm")
    assert best["search_volume"] == 9900 and best["keyword_difficulty"] == 71
    assert best["data_classification"] == "PROVIDER_LICENSED"
    assert [m["search_volume"] for m in best["monthly_history"]] == [9000, 9900]
    b = warehouse.keyword_lookup("org_b", ["best crm"], 2840, "en")
    assert b["rows"] == [] and b["status"] == "NOT_MEASURED"


def test_builtin_sharing_switch_shares_builtin_data_but_never_byok(monkeypatch):
    monkeypatch.setenv("RESEARCH_SHARE_BUILTIN_DATA", "true")
    warehouse.capture(warehouse.KEYWORD_PATHS[0], [US], KW_RESULT, org_id="org_a", credential_mode="env")
    assert warehouse.keyword_lookup("org_b", ["best crm"], 2840, "en")["rows"]
    warehouse.capture(warehouse.REFDOMAINS_PATH, [{"target": "secret.io"}], _refdomains("x.com"), org_id="org_a",
                      credential_mode="byok")
    assert warehouse.link_profile("org_b", "secret.io")["referring_domains"] == []
    assert warehouse.link_profile("org_a", "secret.io")["referring_domains"]


def test_keyword_browse_lists_only_what_this_org_researched(monkeypatch):
    monkeypatch.setenv("RESEARCH_SHARE_BUILTIN_DATA", "true")
    warehouse.capture(warehouse.KEYWORD_PATHS[0], [US], KW_RESULT, org_id="org_a", credential_mode="env")
    assert {r["keyword"] for r in warehouse.keyword_search("org_a", 2840, "en")["rows"]} == {"best crm", "crm for startups"}
    # org_b can look up a keyword it names (platform data) but cannot browse what org_a researched.
    assert warehouse.keyword_search("org_b", 2840, "en")["rows"] == []
    assert warehouse.keyword_lookup("org_b", ["best crm"], 2840, "en")["rows"]


# ------------------------------------------------------------------ capture types
def test_serp_capture_records_rankings_ads_and_discovered_keywords():
    warehouse.capture(warehouse.SERP_PATH, [{**US, "keyword": "best crm", "device": "desktop"}], SERP_RESULT,
                      org_id="org_a")
    hist = warehouse.ranking_history("org_a", "acme.io")
    assert hist["series"][0]["keyword"] == "best crm" and hist["series"][0]["points"][0]["position"] == 3
    ads = warehouse.ads_history("org_a", keyword="best crm")
    assert ads["advertisers"][0]["domain"] == "ads.rival.com"
    disc = {d["keyword"] for d in warehouse.keyword_search("org_a", 2840, "en")["discovered_without_metrics"]}
    assert disc == {"crm software", "what is the best crm?"}
    assert warehouse.ranking_history("org_b", "acme.io")["series"] == []


def test_ranked_keywords_capture_builds_domain_history():
    result = [{"location_code": 2840, "language_code": "en", "items": [
        {"keyword_data": {"keyword": "crm", "keyword_info": {"search_volume": 1000}},
         "ranked_serp_element": {"serp_item": {"rank_group": 7, "url": "https://rival.com/crm", "etv": 12.0}}}]}]
    warehouse.capture(warehouse.RANKED_PATH, [{**US, "target": "rival.com"}], result, org_id="org_a")
    tl = warehouse.ranking_history("org_a", "rival.com")["timeline"]
    assert tl[0]["keywords"] == 1 and tl[0]["top10"] == 1 and tl[0]["etv"] == 12.0


def test_link_history_detects_new_then_lost_and_dedups_unchanged():
    warehouse.capture(warehouse.BACKLINKS_PATH, [{"target": "acme.io"}], _links(), org_id="org_a",
                      observed_at="2026-11-01T00:00:00+00:00")
    warehouse.capture(warehouse.BACKLINKS_PATH, [{"target": "acme.io"}], _links(), org_id="org_a",
                      observed_at="2026-11-08T00:00:00+00:00")
    with warehouse.connect() as conn:
        assert conn.one("SELECT COUNT(*) AS n FROM link_observations")["n"] == 1  # unchanged = no new row
    first = warehouse.link_changes("org_a", "acme.io", since="2026-10-01T00:00:00+00:00")
    assert first["counts"]["new"] == 1
    warehouse.capture(warehouse.BACKLINKS_PATH, [{"target": "acme.io"}], _links(lost=True), org_id="org_a",
                      observed_at="2026-11-15T00:00:00+00:00")
    later = warehouse.link_changes("org_a", "acme.io", since="2026-11-10T00:00:00+00:00")
    assert later["counts"]["lost"] == 1 and later["lost"][0]["source_url"] == "https://blog.example.org/post"
    assert warehouse.link_changes("org_b", "acme.io")["counts"] == {"new": 0, "lost": 0, "broken": 0, "changed": 0}


def test_link_intersect_finds_competitor_only_domains():
    warehouse.capture(warehouse.REFDOMAINS_PATH, [{"target": "rival.com"}], _refdomains("hub.com", "mine.com"), org_id="o")
    warehouse.capture(warehouse.REFDOMAINS_PATH, [{"target": "rival2.com"}], _refdomains("hub.com"), org_id="o")
    warehouse.capture(warehouse.REFDOMAINS_PATH, [{"target": "acme.io"}], _refdomains("mine.com"), org_id="o")
    out = warehouse.link_intersect("o", ["rival.com", "rival2.com"], exclude_domain="acme.io")
    assert [r["referring_domain"] for r in out["rows"]] == ["hub.com"]


def test_summary_capture_keeps_daily_history():
    warehouse.capture(warehouse.SUMMARY_PATH, [{"target": "acme.io"}], [{"backlinks": 50, "referring_domains": 9, "rank": 120}],
                      org_id="o", observed_at="2026-11-01T00:00:00+00:00")
    warehouse.capture(warehouse.SUMMARY_PATH, [{"target": "acme.io"}], [{"backlinks": 60, "referring_domains": 11, "rank": 125}],
                      org_id="o", observed_at="2026-12-01T00:00:00+00:00")
    hist = warehouse.link_profile("o", "acme.io")["summary_history"]
    assert [h["referring_domains"] for h in hist] == [9, 11]


def test_capture_never_raises_on_garbage():
    assert warehouse.capture(warehouse.SERP_PATH, [], [{"items": "nope"}], org_id="o") == {}
    assert warehouse.capture(warehouse.KEYWORD_PATHS[0], [US], None, org_id="o") == {"keywords": 0}


# ------------------------------------------------------------------ wiring through the provider client
class _Resp:
    status_code = 200

    def __init__(self, body):
        self._b = body

    def json(self):
        return self._b


@pytest.fixture
def fake_provider(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKSPACE_REGISTRY_DB", str(tmp_path / "projects.db"))
    import app.connectors.dataforseo.dataforseo_provider as dfs

    state = {"mode": "byok", "calls": 0}
    monkeypatch.setattr(dfs, "resolve_dataforseo_credentials", lambda org_id=None, **k: ("l", "p", state["mode"]))

    def post(org_id, path, payload, timeout=20.0):
        state["calls"] += 1
        return _Resp({"cost": 0.05, "tasks": [{"status_code": 20000, "result": KW_RESULT}]})

    monkeypatch.setattr(dfs, "dataforseo_post", post)
    return state


def test_client_call_feeds_warehouse_and_keeps_provider_in_the_loop(fake_provider):
    res = client.call("org_a", warehouse.KEYWORD_PATHS[0], [US])
    assert res["status"] == "ESTIMATED" and fake_provider["calls"] == 1
    assert warehouse.keyword_lookup("org_a", ["best crm"], 2840, "en")["rows"]
    # Sharing is off by default: another org still pays the provider for the same request.
    client.call("org_b", warehouse.KEYWORD_PATHS[0], [US])
    assert fake_provider["calls"] == 2


def test_shared_cache_serves_builtin_data_only_when_enabled(fake_provider, monkeypatch):
    monkeypatch.setenv("RESEARCH_SHARE_BUILTIN_DATA", "true")
    fake_provider["mode"] = "env"
    client.call("org_a", warehouse.KEYWORD_PATHS[0], [US])
    res = client.call("org_b", warehouse.KEYWORD_PATHS[0], [US])
    assert fake_provider["calls"] == 1 and res.get("shared") and res["cost_usd"] == 0.0
    # BYOK purchases never enter the shared cache.
    fake_provider["mode"] = "byok"
    client.call("org_c", warehouse.KEYWORD_PATHS[2], [US])
    client.call("org_d", warehouse.KEYWORD_PATHS[2], [US])
    assert fake_provider["calls"] == 3


# ------------------------------------------------------------------ Dristik's own link verifier
PAGES = {
    "https://blog.example.org/robots.txt": (200, "text/plain", "User-agent: *\nDisallow: /private\n"),
    "https://blog.example.org/post": (200, "text/html", '<a href="https://acme.io/">Acme home</a>'
                                                        '<a rel="nofollow" href="/x">x</a>'
                                                        '<a rel="sponsored" href="https://www.acme.io/pricing">Pricing</a>'),
    "https://blog.example.org/gone": (200, "text/html", "<p>no links here</p>"),
    "https://blog.example.org/404": (404, "text/html", "missing"),
    "https://blog.example.org/private/p": (200, "text/html", '<a href="https://acme.io/">Acme</a>'),
    "https://blog.example.org/moved": (301, "text/html", ""),
}


def _transport():
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == "https://blog.example.org/moved":
            return httpx.Response(301, headers={"location": "https://blog.example.org/post"})
        status, ctype, body = PAGES.get(url, (404, "text/html", ""))
        return httpx.Response(status, headers={"content-type": ctype}, text=body)

    return httpx.MockTransport(handler)


@pytest.fixture
def safe_urls(monkeypatch):
    monkeypatch.setattr(link_verifier, "is_safe_url",
                        lambda u, *a, **k: (False, "internal") if "127.0.0.1" in u else (True, ""))


def _edge(src):
    return {"source_url": src, "target_url": "https://acme.io/", "target_domain": "acme.io"}


def test_extract_links_reads_anchor_and_rel():
    links = link_verifier.extract_links(PAGES["https://blog.example.org/post"][2], "https://blog.example.org/post", "acme.io")
    assert [(l["anchor"], l["dofollow"]) for l in links] == [("Acme home", True), ("Pricing", False)]
    assert links[1]["rel"] == "sponsored"


def test_verifier_states_robots_ssrf_and_redirects(safe_urls):
    edges = [_edge("https://blog.example.org/post"), _edge("https://blog.example.org/gone"),
             _edge("https://blog.example.org/404"), _edge("https://blog.example.org/private/p"),
             _edge("http://127.0.0.1/admin"), _edge("https://blog.example.org/moved")]
    out = asyncio.run(link_verifier.verify_edges(edges, transport=_transport(), rps=50))
    states = {r["source_url"]: r["state"] for r in out["results"]}
    assert states == {"https://blog.example.org/post": "live", "https://blog.example.org/gone": "missing",
                      "https://blog.example.org/404": "broken", "https://blog.example.org/private/p": "robots_blocked",
                      "http://127.0.0.1/admin": "unsafe", "https://blog.example.org/moved": "live"}
    # Persisted as Dristik's own evidence, readable by any org; discovery added the pricing link.
    profile = warehouse.link_profile("any_org", "acme.io")
    assert profile["observed"]["independently_verified"] >= 3
    with warehouse.connect() as conn:
        rows = conn.all("SELECT target_url, link_state, data_classification FROM link_edges "
                        "WHERE source_url = 'https://blog.example.org/post'")
        blocked = conn.one("SELECT COUNT(*) AS n FROM link_edges WHERE source_url LIKE '%private%' OR source_url LIKE '%127.0.0.1%'")
    assert {r["data_classification"] for r in rows} == {"DRISTIK_OBSERVED"}
    assert {r["target_url"] for r in rows} == {"https://acme.io/", "https://www.acme.io/pricing"}
    assert blocked["n"] == 0


def test_candidate_edges_prefers_never_verified(safe_urls):
    warehouse.capture(warehouse.BACKLINKS_PATH, [{"target": "acme.io"}], _links(), org_id="org_a")
    assert link_verifier.candidate_edges("org_a", ["acme.io"])[0]["source_url"] == "https://blog.example.org/post"
    assert link_verifier.candidate_edges("org_b", ["acme.io"]) == []  # licensed edges stay with org_a


# ------------------------------------------------------------------ API
def test_warehouse_api_endpoints(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from app.main import app

    monkeypatch.setenv("WORKSPACE_REGISTRY_DB", str(tmp_path / "projects.db"))
    c = TestClient(app)
    r = c.post("/api/v1/auth/signup", json={"full_name": "Wh Owner", "email": f"wh_{uuid.uuid4().hex[:10]}@example.com",
                                            "password": "OwnerPass1", "organization_name": f"Wh {uuid.uuid4().hex[:6]}"})
    assert r.status_code == 200, r.text
    me = c.get("/api/v1/auth/me").json()["user"]
    org = me.get("org_id") or me["organization"]["org_id"]
    pid = c.post("/api/v1/projects", json={"primary_domain": "acme.io"}).json()["project_id"]
    warehouse.capture(warehouse.KEYWORD_PATHS[0], [US], KW_RESULT, org_id=org)
    warehouse.capture(warehouse.BACKLINKS_PATH, [{"target": "acme.io"}], _links(), org_id=org)

    kws = c.get(f"/api/v1/projects/{pid}/warehouse/keywords").json()
    assert kws["status"] == "OBSERVED_HISTORY" and kws["total"] == 2
    look = c.post(f"/api/v1/projects/{pid}/warehouse/keywords/lookup", json={"keywords": ["best crm"]}).json()
    assert look["rows"][0]["search_volume"] == 9900
    hist = c.get(f"/api/v1/projects/{pid}/backlinks/history").json()
    assert hist["observed"]["links"] == 1 and hist["changes"]["counts"]["new"] == 1
    assert c.get(f"/api/v1/projects/{pid}/warehouse/stats").json()["tables"]["link_edges"] == 1
    assert c.get(f"/api/v1/projects/{pid}/warehouse/ads").status_code == 400
    assert c.get(f"/api/v1/projects/{pid}/warehouse/link-intersect").status_code == 400  # no competitors yet
