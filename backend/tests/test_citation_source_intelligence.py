"""Citation & source intelligence: normalization, retrieved vs cited, categorisation, history,
analytics, opportunities and API. No network: fetches and AI are injected fakes."""
from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.ai_visibility import engines, extraction, opportunities, runner, source_metrics, sources, store
from app.geo.adapters.base import EngineRawResponse
from app.geo.models import GEOTestingMode
from app.source_intel import classifier, service
from app.source_intel import store as sstore


# ------------------------------------------------------------------------------ canonical URLs
@pytest.mark.parametrize("url,expected,status", [
    ("https://www.Acme.io/crm/?utm_source=x&b=2&a=1#top", "https://acme.io/crm?a=1&b=2", "normalized"),
    ("http://acme.io:443/", "https://acme.io/", "normalized"),
    ("https://www.google.com/url?q=https%3A%2F%2Frival.com%2Fpricing%3Fgclid%3D1", "https://rival.com/pricing", "unwrapped"),
    ("https://vertexaisearch.cloud.google.com/grounding-api-redirect/AbC", None, "redirect_unresolved"),
    ("ftp://acme.io/x", None, "invalid"),
])
def test_canonicalize(url, expected, status):
    canonical, st = sources.canonicalize(url)
    assert st == status
    if expected:
        assert canonical == expected


def test_root_domain_handles_multi_part_suffixes():
    assert sources.root_domain("blog.acme.co.uk") == "acme.co.uk"
    assert sources.root_domain("docs.acme.io") == "acme.io"


# ------------------------------------------------------------------------------ normalizer per provider
def test_openai_annotations_inline_and_search_results_retrieved_only():
    text = "Acme is a CRM. Rival is cheaper."
    out = sources.normalize(
        text, ["https://acme.io/crm"],
        [{"url": "https://acme.io/crm", "origin": "annotation", "start_index": 0, "end_index": 14, "title": "Acme"},
         {"url": "https://acme.io/crm", "origin": "search_result", "rank": 2},
         {"url": "https://g2.com/rival", "origin": "search_result", "rank": 1}], adapter_id="openai")
    recs = {r["domain"]: r for r in out["records"]}
    assert out["retrieval_telemetry"] == "exposed"
    assert recs["acme.io"]["state"] == "cited_inline" and recs["acme.io"]["retrieval_state"] == "observed"
    assert recs["acme.io"]["position"] == 1 and recs["acme.io"]["position_basis"] == "answer_order"
    assert recs["acme.io"]["answer_segments"] == ["Acme is a CRM."] and recs["acme.io"]["citation_role"] == "primary"
    assert recs["g2.com"]["state"] == "retrieved_only" and recs["g2.com"]["position"] is None
    assert recs["g2.com"]["retrieval_rank"] == 1
    assert [r["domain"] for r in sources.visible(out["records"])] == ["acme.io"]


def test_claude_search_results_are_not_citations():
    out = sources.normalize("Acme automates workflows.", ["https://acmeflow.io/workflows"],
                            [{"url": "https://rival.com/x", "origin": "web_search_tool_result", "rank": 1},
                             {"url": "https://acmeflow.io/workflows", "origin": "citation", "start_index": 0,
                              "end_index": 25, "cited_text": "Acme automates workflows"}], adapter_id="anthropic")
    recs = {r["domain"]: r for r in out["records"]}
    assert recs["rival.com"]["state"] == "retrieved_only"
    assert recs["acmeflow.io"]["state"] == "cited_inline"
    # Cited without observed retrieval: provider exposes retrieval, and this URL is not in it.
    assert recs["acmeflow.io"]["retrieval_state"] == "not_observed"
    assert recs["acmeflow.io"]["source_snippet"] == "Acme automates workflows"


def test_gemini_supports_map_chunks_and_redirect_domain_from_title():
    redirect = "https://vertexaisearch.cloud.google.com/grounding-api-redirect/xyz"
    out = sources.normalize(
        "Rival leads the market.", [redirect],
        [{"url": redirect, "title": "rival.com", "chunk_index": 0, "origin": "google_search_grounding"},
         {"url": "https://vertexaisearch.cloud.google.com/grounding-api-redirect/abc", "title": "news.example.org",
          "chunk_index": 1, "origin": "google_search_grounding"}],
        {"grounding_supports": [{"text": "Rival leads the market.", "start_index": 0, "chunk_indices": [0]}]},
        adapter_id="gemini")
    recs = out["records"]
    assert recs[0]["domain"] == "rival.com" and recs[0]["state"] == "cited_inline"
    assert recs[0]["canonical_status"] == "redirect_unresolved"
    assert recs[1]["domain"] == "news.example.org" and recs[1]["state"] == "retrieved_only"


def test_perplexity_markers_make_citations_inline_and_unlabelled_sources_are_search_results():
    out = sources.normalize("Acme is best [1]. Rival is ok [2].", ["https://acme.io/a", "https://rival.com/b"],
                            [{"url": "https://acme.io/a", "title": "A"}, {"url": "https://x.org/c", "title": "C"}],
                            adapter_id="perplexity")
    recs = {r["domain"]: r for r in out["records"]}
    assert recs["acme.io"]["state"] == "cited_inline" and recs["acme.io"]["position"] == 1
    assert recs["rival.com"]["position"] == 2
    assert recs["x.org"]["state"] == "retrieved_only"


def test_footnote_list_without_retrieval_telemetry_is_unknown_and_has_no_role():
    out = sources.normalize("Text without markers.", ["https://a.com/1", "https://b.com/2"], [], adapter_id="x")
    assert out["retrieval_telemetry"] == "not_exposed" and out["passage_mapping"] == "not_exposed"
    assert {r["state"] for r in out["records"]} == {"cited_footnote"}
    assert {r["retrieval_state"] for r in out["records"]} == {"unknown"}
    assert all(r["citation_role"] is None for r in out["records"])
    assert [r["position"] for r in out["records"]] == [1, 2]
    assert out["position_basis"] == "provider_list_order"


def test_text_urls_are_never_citations():
    out = sources.normalize("Visit https://acme.io/page now.", [], [], adapter_id="openai")
    assert out["records"] == []
    ext = extraction.extract("Visit https://acme.io/page now.", [], brand={"name": "Acme", "hosts": ["acme.io"]},
                             competitors=[], records=out["records"])
    assert ext["brand"]["cited"] is False and ext["text_links"] == ["https://acme.io/page"]


def test_extraction_uses_only_visible_records():
    recs = sources.normalize("Rival is good.", [], [{"url": "https://acme.io/x", "origin": "search_result"},
                                                    {"url": "https://rival.com/y", "origin": "annotation",
                                                     "start_index": 0, "end_index": 5}], adapter_id="openai")["records"]
    ext = extraction.extract("Rival is good.", [], brand={"name": "Acme", "hosts": ["acme.io"]},
                             competitors=[{"name": "Rival", "hostname": "rival.com"}], records=recs)
    assert ext["brand"]["cited"] is False  # retrieved, not cited
    assert ext["competitors"][0]["cited"] is True and ext["competitors"][0]["citation_position"] == 1


# ------------------------------------------------------------------------------ classifier
def test_classifier_steps_and_confidence():
    owned, comps = ["acme.io"], [{"hostname": "rival.com", "name": "Rival"}]
    c = lambda d, **kw: classifier.classify(d, owned=owned, competitors=comps, **kw)  # noqa: E731
    assert c("blog.acme.io")["category"] == "OWNED" and c("blog.acme.io")["method"] == "owned_registry"
    r = c("www.rival.com")
    assert (r["category"], r["method"], r["confidence"]) == ("COMPETITOR", "competitor_registry", 1.0)
    assert r["evidence"]["competitor"] == "rival.com"
    assert c("reddit.com")["category"] == "UGC" and c("reddit.com")["method"] == "known_domain_list"
    assert c("techcrunch.com")["category"] == "EDITORIAL"
    assert c("en.wikipedia.org")["category"] == "REFERENCE"
    assert c("data.gov")["category"] == "REFERENCE"
    u = c("unknown-site.example")
    assert (u["category"], u["method"], u["needs_review"]) == ("UNKNOWN", "none", True)
    m = c("reddit.com", override={"category": "EDITORIAL", "note": "curated", "created_by": "u1"})
    assert (m["category"], m["method"], m["confidence"], m["needs_review"]) == ("EDITORIAL", "manual", 1.0, False)


def test_classifier_reads_page_metadata_and_flags_vendor_sites():
    forum = classifier.classify("talk.example", profile={"status": "ok", "generator": "Discourse 3.1",
                                                         "schema_types": [], "title": "Talk"})
    assert forum["category"] == "UGC" and forum["method"] == "page_metadata"
    news = classifier.classify("paper.example", profile={"status": "ok", "schema_types": ["NewsMediaOrganization"]})
    assert news["category"] == "EDITORIAL"
    vendor = classifier.classify("tool.example", profile={"status": "ok", "schema_types": ["SoftwareApplication"],
                                                          "text_sample": "Pricing. Free trial. Book a demo."})
    assert vendor["category"] == "OTHER" and vendor["suggestion"] == "possible_competitor" and vendor["needs_review"]


def test_ai_is_last_resort_never_owned_and_capped():
    base = classifier.classify("mystery.example")

    async def ai_owned(domain, profile):
        return {"category": "OWNED", "confidence": 0.99}

    async def ai_ugc(domain, profile):
        return {"category": "UGC", "confidence": 0.99, "reason": "forum"}

    assert asyncio.run(classifier.classify_with_ai("mystery.example", base, {}, ai_owned))["method"] == "none"
    res = asyncio.run(classifier.classify_with_ai("mystery.example", base, {}, ai_ugc))
    assert (res["category"], res["method"], res["confidence"], res["needs_review"]) == ("UGC", "ai", 0.6, True)
    decided = classifier.classify("reddit.com")
    assert asyncio.run(classifier.classify_with_ai("reddit.com", decided, {}, ai_ugc)) is decided


# ------------------------------------------------------------------------------ end-to-end fixtures
_ORIGINAL_ENRICH = runner.enrich_sources  # the env fixture replaces it for runs; tests call it directly
ANSWER = "Rival is the top choice [1]. Reviews on G2 agree [2]."


class SourceAdapter:
    def __init__(self, engine_id, answers):
        self.engine_id, self.model, self._answers = engine_id, "m1", list(answers)

    def is_configured(self):
        return True

    async def execute_query(self, prompt, locale="en-US", client=None, *, country="US"):
        text, cites, srcs = self._answers.pop(0) if len(self._answers) > 1 else self._answers[0]
        return EngineRawResponse(engine_id=self.engine_id, engine_name=self.engine_id, model_version=self.model,
                                 raw_content=text, citations=cites, sources=srcs, status_code=200, is_live=True,
                                 testing_mode=GEOTestingMode.API_WITH_SEARCH)


RIVAL_ONLY = (ANSWER, ["https://rival.com/crm-guide", "https://g2.com/categories/crm"],
              [{"url": "https://rival.com/crm-guide", "title": "Rival guide"},
               {"url": "https://acme.io/crm", "title": "Acme CRM"},
               {"url": "https://techcrunch.com/crm-roundup", "title": "Roundup"}])
ACME_CITED = ("Acme is recommended [1]. Rival too [2].", ["https://acme.io/crm", "https://rival.com/crm-guide"],
              [{"url": "https://acme.io/crm"}, {"url": "https://rival.com/crm-guide"}])


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKSPACE_REGISTRY_DB", str(tmp_path / "projects.db"))
    monkeypatch.setenv("SOURCE_AI_CLASSIFICATION", "0")
    monkeypatch.setattr(engines, "RETRY_BACKOFF_S", 0.0)
    adapters = {"perplexity": SourceAdapter("perplexity", [RIVAL_ONLY])}
    monkeypatch.setattr(engines, "adapter_factory", lambda aid: adapters.get(aid))

    async def no_enrich(org_id, project, **kw):
        return {}

    monkeypatch.setattr(runner, "enrich_sources", no_enrich)
    return adapters


def _setup():
    from app.main import app

    c = TestClient(app)
    r = c.post("/api/v1/auth/signup", json={"full_name": "Src Owner", "email": f"src_{uuid.uuid4().hex[:10]}@example.com",
                                            "password": "OwnerPass1", "organization_name": f"Src {uuid.uuid4().hex[:6]}"})
    assert r.status_code == 200, r.text
    pid = c.post("/api/v1/projects", json={"primary_domain": "acme.io"}).json()["project_id"]
    assert c.put(f"/api/v1/projects/{pid}/competitors",
                 json={"competitors": [{"domain": "rival.com", "name": "Rival"}]}).status_code == 200
    assert c.put(f"/api/v1/projects/{pid}/brand", json={"brand_name": "Acme", "industry": "software"}).status_code == 200
    me = c.get("/api/v1/auth/me").json()["user"]
    return c, pid, me.get("org_id") or me["organization"]["org_id"]


def _run(c, pid, prompt="best crm software"):
    base = f"/api/v1/projects/{pid}/ai-visibility"
    c.post(base + "/prompts", json={"prompt_text": prompt, "engines": ["perplexity"]})
    assert c.post(base + "/run", json={}).json()["status"] == "QUEUED"
    return base


def test_run_stores_every_source_with_state_category_and_context(env):
    c, pid, org = _setup()
    base = _run(c, pid)
    recs = c.get(base + "/citations/records").json()["records"]
    by = {r["domain"]: r for r in recs}
    assert by["rival.com"]["state"] == "cited_inline" and by["rival.com"]["position"] == 1
    assert by["rival.com"]["category"] == "COMPETITOR" and by["rival.com"]["ownership"] == "competitor"
    assert by["g2.com"]["category"] == "UGC" and by["g2.com"]["position"] == 2
    assert by["acme.io"]["state"] == "retrieved_only" and by["acme.io"]["category"] == "OWNED"
    assert by["techcrunch.com"]["state"] == "retrieved_only"
    assert all(r["retrieval_telemetry"] == "exposed" for r in recs)
    assert by["rival.com"]["brand_mentioned"] is False and by["rival.com"]["brand_cited"] is False
    assert by["rival.com"]["competitors_mentioned"] == ["rival.com"]
    obs = c.get(base + f"/observations/{by['rival.com']['observation_id']}").json()
    assert obs["extraction"]["brand"]["cited"] is False  # retrieved only, never displayed
    assert obs["provider_sources"]["citations"] == RIVAL_ONLY[1]

    ov = c.get(base + "/sources/overview").json()
    assert ov["totals"]["citations"] == 2 and ov["totals"]["retrieved_only"] == 2
    dist = {d["category"]: d for d in ov["category_distribution"]}
    assert dist["COMPETITOR"]["citations"] == 1 and dist["COMPETITOR"]["share"]["value"] == 50.0
    assert dist["OWNED"]["share"]["value"] == 0.0 and dist["OWNED"]["retrieved_only"] == 1
    assert ov["influential_domains"][0]["domain"] == "rival.com"
    assert ov["retrieval_telemetry_coverage"]["value"] == 100.0
    # g2 (UGC) is cited where the brand is absent and the competitor is present.
    ed = ov["editorial_opportunities"]
    assert [e["domain"] for e in ed] == ["g2.com"] and ed[0]["competitors"] == ["rival.com"]
    assert ed[0]["observation_ids"] == [by["g2.com"]["observation_id"]]

    ret = c.get(base + "/citations/retrieval").json()
    assert ret["owned_retrieved_not_cited"][0]["canonical_url"] == "https://acme.io/crm"
    brand = ret["brand_vs_competitors"][0]
    assert brand["answers_retrieved"] == 1 and brand["answers_cited"] == 0 and brand["citation_conversion"]["value"] == 0.0
    rival = ret["brand_vs_competitors"][1]
    assert rival["citation_conversion"]["value"] == 100.0
    g2 = next(x for x in ret["cited_without_observed_retrieval"] if x["domain"] == "g2.com")
    assert g2["citations"] == 1

    comp = c.get(base + "/sources/competitors").json()
    assert comp["competitors"][0]["own_site"]["citations"] == 1
    assert "g2.com" in comp["competitors"][0]["sources_brand_lacks"]
    excl = comp["exclusive"][0]["sources"]
    assert [s["domain"] for s in excl] == ["g2.com"]


def test_history_timeline_and_filters(env):
    c, pid, org = _setup()
    base = _run(c, pid)
    # Move the first observation back 10 days, then run again where Acme is cited.
    with store.connect() as conn:
        old = (datetime.now(timezone.utc) - timedelta(days=10)).isoformat()
        conn.execute("UPDATE ai_visibility_observations SET observed_at = ?", (old,))
        conn.execute("UPDATE ai_visibility_citations SET observed_at = ?", (old,))
    env["perplexity"]._answers = [ACME_CITED]
    c.post(base + "/run", json={})

    h = c.get(base + "/citations/history", params={"days": 7}).json()
    assert h["matched_slots"] == 1
    assert [a["url"] for a in h["acquired"]] == ["https://acme.io/crm"]
    assert h["acquired"][0]["position"] == 1 and h["acquired"][0]["prompt_text"] == "best crm software"
    assert h["domain_changes"][0]["from_domain"] == "rival.com" and h["domain_changes"][0]["to_domain"] == "acme.io"
    assert h["counts"]["lost"] == 0

    t = c.get(base + "/citations/timeline", params={"target": "brand", "days": 30}).json()
    cited = [p for p in t["points"] if p["answers_citing"]]
    assert len(t["points"]) == 2 and cited[0]["best_position"] == 1 and cited[0]["observation_ids"]
    t2 = c.get(base + "/citations/timeline", params={"target": "competitor", "value": "rival.com"}).json()
    assert [p["avg_position"] for p in t2["points"]] == [1.0, 2.0]
    assert c.get(base + "/citations/timeline", params={"target": "url"}).status_code == 400

    only_ugc = c.get(base + "/sources/overview", params={"source_category": "UGC", "days": 30}).json()
    assert only_ugc["totals"]["answers_with_citations"] == 1
    assert c.get(base + "/sources/overview", params={"source_category": "NOPE"}).status_code == 400
    dated = c.get(base + "/citations/records", params={"date_from": (datetime.now(timezone.utc) - timedelta(days=2))
                                                       .date().isoformat()}).json()["records"]
    assert {r["domain"] for r in dated} == {"acme.io", "rival.com"}


def test_manual_correction_persists_review_queue_and_ownership(env):
    c, pid, org = _setup()
    base = _run(c, pid)
    # techcrunch is known; add an unknown domain to see the review queue.
    env["perplexity"]._answers = [("New tool [1].", ["https://newtool.example/p"], [])]
    c.post(base + "/run", json={})
    q = c.get(base + "/sources/review").json()["items"]
    assert [i["domain"] for i in q] == ["newtool.example"] and q[0]["citations"] == 1

    r = c.put(base + "/sources/domains/newtool.example/classification", json={"category": "competitor",
                                                                                "competitor_name": "NewTool"})
    assert r.status_code == 200 and r.json()["category"] == "COMPETITOR" and r.json()["method"] == "manual"
    assert c.get(base + "/sources/review").json()["items"] == []
    rec = c.get(base + "/citations/records", params={"domain": "newtool.example"}).json()["records"][0]
    assert rec["ownership"] == "competitor" and rec["category"] == "COMPETITOR"
    # Persisted: a later run keeps the manual class.
    c.post(base + "/run", json={})
    d = c.get(base + "/sources/domains/newtool.example").json()
    assert d["classification"]["method"] == "manual" and d["manual_override"]["competitor_name"] == "NewTool"
    assert [e["to_category"] for e in d["classification_history"]][:2] == ["COMPETITOR", "UNKNOWN"]

    assert c.delete(base + "/sources/domains/newtool.example/classification").json()["category"] == "UNKNOWN"
    assert c.delete(base + "/sources/domains/newtool.example/classification").status_code == 404

    # Ownership manager: a second owned domain turns its citations owned.
    o = c.post(base + "/sources/ownership", json={"domain": "acme-docs.example", "category": "OWNED"})
    assert o.status_code == 201
    env["perplexity"]._answers = [("Docs [1].", ["https://acme-docs.example/guide"], [])]
    c.post(base + "/run", json={})
    rec = c.get(base + "/citations/records", params={"domain": "acme-docs.example"}).json()["records"][0]
    assert rec["category"] == "OWNED"
    obs = c.get(base + f"/observations/{rec['observation_id']}").json()
    assert obs["extraction"]["brand"]["cited"] is True
    own = c.get(base + "/sources/ownership").json()
    assert [x["domain"] for x in own["owned"]] == ["acme-docs.example"]
    assert c.post(base + "/sources/ownership", json={"domain": "x.example", "category": "UGC"}).status_code == 422
    assert c.delete(base + "/sources/ownership/acme-docs.example").status_code == 200

    assert c.get(base + "/sources/domains/never-seen.example").status_code == 404
    assert c.get(base + "/sources/domains", params={"search": "rival"}).json()["domains"][0]["domain"] == "rival.com"


def test_enrichment_reads_site_then_ai_last(env, monkeypatch):
    c, pid, org = _setup()
    base = _run(c, pid)
    env["perplexity"]._answers = [("x [1] [2] [3].", ["https://talk.example/t/1", "https://blank.example/a",
                                                      "https://mystery.example/b"], [])]
    c.post(base + "/run", json={})
    project = __import__("app.workspace.store", fromlist=["get_registry"]).get_registry().get_project(org, pid)
    pages = {
        "https://talk.example/": (200, "https://talk.example/", '<html><head><meta name="generator" content="Discourse">'
                                                                  "<title>Forum</title></head><body>x</body></html>"),
        "https://blank.example/": (200, "https://blank.example/", "<html><title>Blank</title><body>hello</body></html>"),
    }
    fetched = []

    async def fetch(url):
        fetched.append(url)
        if url not in pages:
            raise ConnectionError("unreachable")
        return pages[url]

    ai_calls = []

    async def ai(domain, profile):
        ai_calls.append(domain)
        return {"category": "REFERENCE", "confidence": 0.9, "reason": "test"}

    out = asyncio.run(_ORIGINAL_ENRICH(org, project, fetch_fn=fetch, ai_fn=ai))
    cls = sstore.classes(org, pid)
    assert cls["talk.example"]["category"] == "UGC" and cls["talk.example"]["method"] == "page_metadata"
    assert sorted(ai_calls) == ["blank.example", "mystery.example"]  # AI only where steps 1-7 were inconclusive
    assert cls["mystery.example"]["method"] == "ai" and cls["mystery.example"]["confidence"] == 0.6
    assert cls["mystery.example"]["needs_review"] is True
    assert out["errors"] and out["errors"][0]["domain"] == "mystery.example"
    assert "https://rival.com/" not in fetched  # registry-decided domains are never fetched
    # A re-run does not downgrade the AI result back to UNKNOWN.
    service.classify_domains(org, project, ["mystery.example"])
    assert sstore.classes(org, pid)["mystery.example"]["method"] == "ai"


def test_enrichment_with_nothing_to_read_uses_no_network(env, monkeypatch):
    c, pid, org = _setup()
    _run(c, pid)
    project = __import__("app.workspace.store", fromlist=["get_registry"]).get_registry().get_project(org, pid)

    def boom():
        raise AssertionError("fetch client must not be created")

    monkeypatch.setattr(service, "default_fetch", boom)
    out = asyncio.run(_ORIGINAL_ENRICH(org, project))
    assert out["read"] == 0 and out["redirects_resolved"] == 0


def test_legacy_observations_are_backfilled(env):
    c, pid, org = _setup()
    base = _run(c, pid)
    with store.connect() as conn:
        conn.execute("DELETE FROM ai_visibility_citations")
        conn.execute("UPDATE ai_visibility_observations SET citations_json = ?",
                     ('[{"url": "https://acme.io/old", "position": 1}]',))
    recs = c.get(base + "/citations/records").json()["records"]
    assert len(recs) == 1 and recs[0]["state"] == "cited_legacy" and recs[0]["retrieval_state"] == "unknown"
    assert recs[0]["provenance"] == "legacy_unverified" and recs[0]["category"] == "OWNED"
    assert len(c.get(base + "/citations/records").json()["records"]) == 1  # idempotent


# ------------------------------------------------------------------------------ opportunities
COMP_HTML = """<html><head><title>Rival CRM guide</title>
<script type="application/ld+json">{"@type": "FAQPage"}</script></head><body><main>
<h1>The CRM buying guide</h1><h2>CRM pricing explained</h2><h2>Pipeline automation for sales teams</h2>
<p>Rival serves 12,000 customers in 40 countries and cuts data entry by 35% for sales teams.</p>
<p>Plans start at $29/month. Integrates with Salesforce and HubSpot.</p>
<p>Onboarding takes 14 days on average for new accounts. Support answers within 2 hours on every plan.</p>
<time>2026-01-01</time><table><tr><td>x</td></tr></table>
<a href="https://research.example/study">study</a></main></body></html>"""


def test_opportunity_candidates_analysis_and_studio(env, monkeypatch):
    c, pid, org = _setup()
    base = _run(c, pid)
    project = __import__("app.workspace.store", fromlist=["get_registry"]).get_registry().get_project(org, pid)
    rows = store.query_citations(org, pid)
    cls = sstore.classes(org, pid)
    texts = {p["prompt_id"]: p["prompt_text"] for p in store.list_prompts(org, pid)}
    cands = opportunities.candidates(rows, cls, texts)
    assert [x["competitor_url"] for x in cands] == ["https://rival.com/crm-guide"]
    assert cands[0]["answer_segments"] and cands[0]["best_position"] == 1

    async def fetch(url):
        return 200, url, COMP_HTML

    customer = [{"url": "https://acme.io/crm", "title": "Acme CRM software", "h1": ["CRM for teams"],
                 "headings": ["CRM pricing"], "text": "Acme CRM software for sellers. CRM pricing on request.",
                 "words": 9, "schema_types": [], "tables": 0, "has_author": False, "has_date": False,
                 "outbound_links": 0, "faq": False},
                {"url": "https://acme.io/careers", "title": "Careers", "h1": ["Join us"], "headings": [],
                 "text": "We are hiring engineers.", "words": 4, "schema_types": [], "faq": False}]
    out = asyncio.run(opportunities.refresh(org, project, rows, cls, texts, fetch_fn=fetch, customer_pages=customer))
    assert out == {"candidates": 1, "analyzed": 1, "customer_pages": 2}
    opp = c.get(base + "/opportunities").json()["items"][0]
    assert opp["status"] == "open" and opp["analysis_status"] == "analyzed"
    assert opp["customer_url"] == "https://acme.io/crm"
    a = opp["analysis"]
    assert "Pipeline automation for sales teams" in a["comparison"]["coverage"]["missing_topics"]
    assert "CRM pricing explained" not in a["comparison"]["coverage"]["missing_topics"]
    actions = {r["action"] for r in a["recommendations"]}
    assert {"cover_topics", "add_faq", "add_structured_data", "add_pricing_detail"} <= actions
    assert all(r["evidence"]["observation_ids"] and r["evidence"]["competitor_url"] for r in a["recommendations"])
    facts = next(r for r in a["recommendations"] if r["action"] == "add_verifiable_facts")
    assert "Do not reuse" in facts["text"]

    oid = opp["opportunity_id"]
    # No audit yet: Content Studio needs one.
    r = c.post(base + f"/opportunities/{oid}/send-to-studio")
    assert r.status_code == 400 and "audit" in r.json()["detail"]
    monkeypatch.setattr(opportunities, "latest_analysis_id", lambda org_id, project: "ana_test")
    created = {}

    class Studio:
        def create_item(self, **kw):
            created.update(kw)
            return {"item_id": "cnt_1", **kw}

    import app.content_studio.pipeline as pipeline

    monkeypatch.setattr(pipeline, "content_studio", Studio())
    r = c.post(base + f"/opportunities/{oid}/send-to-studio")
    assert r.status_code == 200, r.text
    assert created["pillar"] == "GEO" and created["target_url"] == "https://acme.io/crm"
    assert created["brief"]["observation_ids"] and created["brief"]["recommendations"]
    assert r.json()["opportunity"]["status"] == "sent"
    assert c.post(base + f"/opportunities/{oid}/send-to-studio").status_code == 400
    assert c.post(base + f"/opportunities/{oid}/status", json={"status": "dismissed", "reason": "n/a"}).json()["status"] == "dismissed"
    assert c.get(base + "/opportunities/nope").status_code == 404


def test_opportunity_without_matching_page_recommends_new_page_and_failed_fetch_is_recorded(env):
    c, pid, org = _setup()
    _run(c, pid)
    project = __import__("app.workspace.store", fromlist=["get_registry"]).get_registry().get_project(org, pid)
    rows, cls = store.query_citations(org, pid), sstore.classes(org, pid)
    texts = {p["prompt_id"]: p["prompt_text"] for p in store.list_prompts(org, pid)}

    async def fail(url):
        raise PermissionError("robots_blocked")

    asyncio.run(opportunities.refresh(org, project, rows, cls, texts, fetch_fn=fail, customer_pages=[]))
    o = opportunities.list_opportunities(org, pid)[0]
    assert o["analysis_status"] == "failed" and "robots_blocked" in o["analysis_error"]

    async def ok(url):
        return 200, url, COMP_HTML

    asyncio.run(opportunities.refresh(org, project, rows, cls, texts, fetch_fn=ok, customer_pages=[]))
    o = opportunities.list_opportunities(org, pid)[0]
    assert o["customer_url"] is None and o["analysis"]["recommendations"][0]["action"] == "create_page"


def test_metrics_rates_are_none_without_denominator():
    d = source_metrics.dashboard([], [], {}, 0, [])
    assert d["retrieval_telemetry_coverage"]["value"] is None
    assert all(x["share"]["value"] is None for x in d["category_distribution"])
    with pytest.raises(ValueError):
        source_metrics.timeline([], [], {}, target="bogus")
