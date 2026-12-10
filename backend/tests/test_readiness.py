"""AI Readiness Grader, Citation Readiness Engine, predictive model and improvement queue."""
from __future__ import annotations

import json
import random
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.readiness import citation as cit
from app.readiness import grader, model as mdl, recommend, service
from app.readiness.extract import extract, from_text

NOW = "2026-12-10T00:00:00+00:00"
ROBOTS = "User-agent: *\nDisallow: /admin\n\nUser-agent: PerplexityBot\nDisallow: /\n\nSitemap: https://acmecrm.io/sitemap.xml\n"
SITEMAP = ('<?xml version="1.0"?><urlset><url><loc>https://acmecrm.io/blog/what-is-crm</loc></url>'
           '<url><loc>https://acmecrm.io/</loc></url></urlset>')


def article(extra: str = "", hype: bool = True, ldbad: bool = True) -> str:
    return f"""<!DOCTYPE html><html lang="en"><head><title>What is CRM software? A 2026 guide | AcmeCRM</title>
<link rel="canonical" href="https://acmecrm.io/blog/what-is-crm"><meta name="author" content="Jane Doe">
<script type="application/ld+json">{{"@context":"https://schema.org","@graph":[{{"@type":"BlogPosting","headline":"What is CRM software? A 2026 guide",
"author":{{"@type":"Person","name":"Jane Doe"}},"datePublished":"2026-06-01","dateModified":"2026-11-01"}},
{{"@type":"BreadcrumbList","itemListElement":[{{"@type":"ListItem","position":1,"name":"Blog"}},{{"@type":"ListItem","position":2,"name":"What is CRM software?"}}]}}]}}</script>
{'<script type="application/ld+json">{bad json</script>' if ldbad else ''}
</head><body><header><nav><a href="/">Home</a><a href="/pricing">Pricing</a></nav></header>
<main><article><h1>What is CRM software? A 2026 guide</h1>
<p>CRM software is a system that stores every interaction a company has with its customers, so sales, support and marketing
teams work from the same record. According to <a href="https://www.gartner.com/x">Gartner</a>, CRM spending grew 13% in 2025 to $98 billion.</p>
<h2>How does CRM software work?</h2><p>CRM software collects emails, calls and deals into one timeline per customer and reminds reps
of the next step, which cuts follow-up time by 30% in a typical team of 10 reps, as <a href="https://hbr.org/y">HBR</a> reported.</p>
{'<h2>Why AcmeCRM?</h2><p>We are the best CRM in the world and the most trusted platform for revolutionary teams everywhere who want results.</p>' if hype else ''}
<h2>CRM pricing compared</h2><table><thead><tr><th>Plan</th><th>Price</th></tr></thead><tbody><tr><td>Starter</td><td>$12</td></tr>
<tr><td>Pro</td><td>$49</td></tr></tbody></table>{extra}
</article></main><footer><p>© 2026 AcmeCRM</p></footer></body></html>"""


def ctx(**kw):
    return {"source": "live", "status_code": 200, "final_url": "https://acmecrm.io/blog/what-is-crm", "redirect_chain": [],
            "headers": {}, "robots_txt": ROBOTS, "sitemap_urls": ["acmecrm.io/blog/what-is-crm"], "now": NOW, **kw}


def checks(res):
    return {c["id"]: c for d in res["dimensions"].values() for c in d["checks"]}


# ------------------------------------------------------------------------------ grader
def test_grade_is_explained_reproducible_and_honest():
    doc = extract(article(), "https://acmecrm.io/blog/what-is-crm")
    a, b = grader.grade(doc, ctx()), grader.grade(extract(article(), "https://acmecrm.io/blog/what-is-crm"), ctx())
    assert a == b and a["scoring_version"] == grader.SCORING_VERSION and a["page_type"] == "article"
    c = checks(a)
    assert c["schema_syntax"]["status"] == "fail" and c["schema_syntax"]["evidence"]["errors"][0]["index"] == 1
    assert c["ai_crawlers"]["status"] == "warn" and "PerplexityBot" in c["ai_crawlers"]["detail"]
    assert c["unsupported_claims"]["status"] == "warn" and "best CRM" in c["unsupported_claims"]["evidence"]["sentences"][0]
    assert c["definitions"]["status"] == "pass" and c["author"]["status"] == "pass" and c["freshness"]["status"] == "pass"
    assert c["schema_article"]["evidence"]["matches_page"] and "not a probability" in a["note"]
    assert set(a["dimensions"]) == set(grader.DIMENSIONS) and a["overall"] is not None
    # Fixing one check raises the score by exactly what what_if predicts.
    assert grader.what_if(a, "schema_syntax", "structured_data") > a["overall"]
    fixed = grader.grade(extract(article(ldbad=False), "https://acmecrm.io/blog/what-is-crm"), ctx())
    assert checks(fixed)["schema_syntax"]["status"] == "pass"
    assert fixed["overall"] == grader.what_if(a, "schema_syntax", "structured_data")


def test_unmeasured_inputs_are_not_failures_and_js_pages_fail_rendering():
    doc = extract(article(), "https://acmecrm.io/blog/what-is-crm")
    res = grader.grade(doc, ctx(robots_txt=None, sitemap_urls=None))
    c = checks(res)
    assert c["robots_search"]["status"] == "not_measured" and c["robots_search"]["score"] is None
    assert c["sitemap"]["status"] == "not_measured"
    spa = '<html><head><title>App</title></head><body><div id="root"></div>' + '<script src="/a.js"></script>' * 6 + "</body></html>"
    r2 = grader.grade(extract(spa, "https://acmecrm.io/app"), ctx(final_url="https://acmecrm.io/app"))
    assert checks(r2)["rendering"]["status"] == "fail"
    noidx = article().replace("<head>", '<head><meta name="robots" content="noindex">')
    assert checks(grader.grade(extract(noidx, "https://acmecrm.io/blog/what-is-crm"), ctx()))["indexing"]["status"] == "fail"


def test_structured_data_must_agree_with_the_visible_page():
    html = """<html><head><title>Widget Pro</title><script type="application/ld+json">{"@type":"Product","name":"Widget Pro",
    "offers":{"@type":"Offer","price":"79.00","priceCurrency":"USD"},"aggregateRating":{"@type":"AggregateRating","ratingValue":"4.9","reviewCount":"12"}}</script>
    </head><body><main><h1>Widget Pro</h1><p>Widget Pro is a desk widget that costs $49 and ships in two days to 30 countries worldwide.</p></main></body></html>"""
    res = grader.grade(extract(html, "https://acmecrm.io/products/widget"), ctx(final_url="https://acmecrm.io/products/widget"))
    c = checks(res)
    assert res["page_type"] == "product"
    assert any("price 79.00" in x for x in c["schema_product"]["evidence"]["not_on_page"])
    assert c["schema_aggregaterating"]["status"] == "fail" and "rating 4.9" in c["schema_aggregaterating"]["evidence"]["not_on_page"]


def test_drafts_from_markdown():
    doc = from_text("# What is a CRM?\n\nA CRM is a system that records every customer interaction in one place for 12 teams.\n\n"
                    "- Contacts\n- Deals\n\n| Plan | Price |\n|---|---|\n| Pro | $49 |", "CRM draft")
    assert doc["main_method"] == "main_element" and doc["lists"][0]["items"] == ["Contacts", "Deals"]
    assert doc["tables"][0]["has_header"]
    res = grader.grade(doc, {"source": "draft", "now": NOW})
    assert res["dimensions"]["crawlability"]["score"] is None and checks(res)["http_status"]["status"] == "not_applicable"


# ------------------------------------------------------------------------------ citation readiness
def test_citation_readiness_uses_cited_pages_when_available():
    doc = extract(article(), "https://acmecrm.io/blog/what-is-crm")
    res = grader.grade(doc, ctx())
    alone = cit.evaluate(doc, res, "What is CRM software and how does it work?")
    f = {x["key"]: x for x in alone["factors"]}
    assert len(alone["factors"]) == 12 and alone["score"] is not None and "not the probability" in alone["note"]
    assert f["direct_answerability"]["score"] > 50 and f["question_alignment"]["evidence"]["heading"]
    assert f["topical_completeness"]["basis"] == "prompt_only"
    comp = extract("<html><head><title>CRM explained</title></head><body><main><h1>CRM explained</h1>"
                   "<h2>Salesforce and HubSpot compared</h2><p>Salesforce and HubSpot are the two CRM systems most teams shortlist in 2026.</p>"
                   "<h2>Data migration</h2><p>Moving data into Salesforce or HubSpot takes 2 to 6 weeks for most teams.</p></main></body></html>",
                   "https://rival.com/crm")
    comp2 = extract("<html><body><main><h2>Data migration steps</h2><p>Salesforce and HubSpot both import CSV files "
                    "in under 1 hour for small teams.</p><h2>Salesforce and HubSpot pricing</h2><p>Pricing varies.</p></main></body></html>",
                    "https://other.com/crm")
    withc = cit.evaluate(doc, res, "What is CRM software?", competitor_docs=[comp, comp2])
    f2 = {x["key"]: x for x in withc["factors"]}
    assert f2["entity_coverage"]["basis"] == "cited_pages" and {"Salesforce", "HubSpot"} <= set(f2["entity_coverage"]["evidence"]["missing"])
    assert f2["topical_completeness"]["evidence"]["missing"]
    assert cit.match_page("crm pricing", [doc, {"url": "x", "title": "Careers", "headings": [], "main_text": "Join us"}])[0]["url"] == doc["url"]


def test_recommendations_carry_all_nine_fields():
    doc = extract(article(), "https://acmecrm.io/blog/what-is-crm")
    res = grader.grade(doc, ctx())
    row = {"grade_id": "grd_x", "url": doc["url"], "url_key": "acmecrm.io/blog/what-is-crm", "created_at": NOW, "result": res}
    recs = recommend.from_grade(row, citations=3, prompts=[{"prompt_id": "prm_1", "prompt_text": "what is crm"}])
    assert recs
    for r in recs:
        for k in ("finding", "url", "prompt_text", "evidence", "business_impact", "suggested_correction", "priority",
                  "expected_outcome", "validation"):
            assert r[k], (k, r["check_id"])
        assert r["evidence"]["grade_id"] == "grd_x" and r["priority"] in ("P1", "P2", "P3")
    syn = next(r for r in recs if r["check_id"] == "schema_syntax")
    assert syn["expected"]["to"] == grader.what_if(res, "schema_syntax", "structured_data")


# ------------------------------------------------------------------------------ model
def _rows(n, informative, seed=7):
    rnd = random.Random(seed)
    start = datetime(2026, 6, 1, tzinfo=timezone.utc)
    out = []
    for i in range(n):
        q = rnd.uniform(0, 100)
        p = 1 / (1 + pow(2.718, -(q - 60) / 8)) if informative else 0.3
        out.append({"row_id": f"r{i}", "observed_at": (start + timedelta(hours=6 * i)).isoformat(), "week": f"W{i // 60}",
                    "engine": "perplexity" if i % 2 else "chatgpt", "topic": "crm", "market": "US", "prompt_key": f"p{i % 25}",
                    "owner": "own", "url_key": f"u{i % 40}", "label": 1 if rnd.random() < p else 0,
                    "readiness": {d: rnd.uniform(40, 90) for d in mdl.DIMS}, "page_type": "article", "citation_score": q,
                    "factors": {k: q + rnd.uniform(-5, 5) for k in mdl.FACTOR_KEYS}})
    return out


def test_model_gates_on_data_then_validates_and_calibrates():
    small = mdl.train(_rows(50, True))
    assert small["status"] == "insufficient_data" and "rows 50 of 200" in small["reason"]
    good = mdl.train(_rows(600, True))
    assert good["status"] == "validated", good["reason"]
    assert good["metrics"]["auc"] >= 0.65 and good["metrics"]["ece"] <= 0.10 and good["metrics"]["brier_skill"] > 0.05
    assert good["metrics"]["split"]["train_to"] < good["metrics"]["split"]["test_from"]
    p = mdl.predict(good, {**_rows(1, True)[0], "citation_score": 95, "factors": {k: 95 for k in mdl.FACTOR_KEYS}})
    lo = mdl.predict(good, {**_rows(1, True)[0], "citation_score": 10, "factors": {k: 10 for k in mdl.FACTOR_KEYS}})
    assert p["available"] and p["likelihood"] > lo["likelihood"]
    assert not mdl.predict(good, {**_rows(1, True)[0], "engine": "grok"})["available"]
    noise = mdl.train(_rows(600, False))
    assert noise["status"] == "not_reliable" and not mdl.predict(noise, _rows(1, True)[0])["available"]
    assert mdl.train(_rows(600, True))["weights"] == good["weights"]  # deterministic


# ------------------------------------------------------------------------------ the API, end to end
@pytest.fixture
def site(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKSPACE_REGISTRY_DB", str(tmp_path / "projects.db"))
    pages = {"https://acmecrm.io/robots.txt": (200, ROBOTS, "text/plain"),
             "https://acmecrm.io/sitemap.xml": (200, SITEMAP, "application/xml"),
             "https://acmecrm.io/blog/what-is-crm": (200, article(), "text/html"),
             "https://acmecrm.io/": (200, "<html><head><title>AcmeCRM</title></head><body><main><h1>AcmeCRM</h1><p>AcmeCRM is a CRM "
                                     "for small sales teams of 5 to 50 people in 12 countries.</p></main></body></html>", "text/html"),
             "https://rival.com/crm": (200, "<html><head><title>CRM guide</title></head><body><main><h1>CRM guide</h1><h2>What is CRM software?</h2>"
                                       "<p>CRM software is a database of customers used by Salesforce and HubSpot customers alike, per a 2026 survey of 900 teams.</p>"
                                       "<h2>Data migration</h2><p>Migration takes 2 to 6 weeks.</p></main></body></html>", "text/html"),
             "https://rival.com/robots.txt": (404, "", "text/plain")}

    async def fake(url):
        st, body, ct = pages.get(url, (404, "<html>nf</html>", "text/html"))
        return st, url, body, {"content-type": ct}, [], None

    monkeypatch.setattr(service, "_fetch", fake)
    monkeypatch.setattr(service, "_crawl", lambda org, project: {"analysis_id": None, "pages": []})
    return pages


def _signup(c):
    assert c.post("/api/v1/auth/signup", json={"full_name": "Owner", "email": f"rd_{uuid.uuid4().hex[:8]}@example.com",
                                               "password": "OwnerPass1", "organization_name": f"RD {uuid.uuid4().hex[:6]}"}).status_code == 200
    me = c.get("/api/v1/auth/me").json()
    pid = c.post("/api/v1/projects", json={"primary_domain": "acmecrm.io"}).json()["project_id"]
    return (me.get("org_id") or me.get("user", {}).get("org_id")), pid


def _record_run(org, pid, prompt_id, text, cited, engine="perplexity", when=None):
    from app.workspace.prompts import _db

    conn = _db()
    conn.execute("INSERT INTO project_prompt_runs VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                 (uuid.uuid4().hex, org, pid, prompt_id, text, engine, engine.title(), "live", 1, "answer", 0, 0,
                  json.dumps(cited), "[]", 100.0, None, when or datetime.now(timezone.utc).isoformat()))
    conn.commit()
    conn.close()


def _record_observation(org, pid, prompt_id, text, cited, engine="gemini", country="DE"):
    from app.ai_visibility.store import connect

    oid, now = uuid.uuid4().hex, datetime.now(timezone.utc).isoformat()
    with connect() as conn:
        conn.execute("INSERT INTO ai_visibility_observations (observation_id, org_id, project_id, run_id, prompt_id, prompt_version, "
                     "prompt_text, category, engine_key, status, location_key, req_country, geo_status, observed_at) "
                     "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (oid, org, pid, "run1", prompt_id, 1, text, "category", engine, "SUCCESS", country, country, "PROVIDER_TARGETED", now))
        for u in cited:
            conn.execute("INSERT INTO ai_visibility_citations (citation_id, org_id, project_id, observation_id, prompt_id, engine_key, "
                         "location_key, observed_at, url, canonical_url, canonical_status, domain, state, retrieval_state, ownership) "
                         "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                         (uuid.uuid4().hex, org, pid, oid, prompt_id, engine, country, now, u, u, "self", "x", "cited", "cited", "competitor"))
        conn.execute("INSERT INTO ai_visibility_observations (observation_id, org_id, project_id, run_id, prompt_id, prompt_version, "
                     "prompt_text, category, engine_key, status, location_key, geo_status, observed_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (uuid.uuid4().hex, org, pid, "run1", prompt_id, 1, text, "category", engine, "FAILED", country, "NONE", now))


def test_grade_queue_verify_bulk_draft_citation_compare_and_model(site):
    from app.main import app

    c = TestClient(app)
    org, pid = _signup(c)
    b = f"/api/v1/projects/{pid}/readiness"
    assert c.get(b + "/overview").json()["pages_graded"] == 0

    g = c.post(b + "/grade", json={"url": "acmecrm.io/blog/what-is-crm"}).json()
    assert g["owner"] == "own" and g["result"]["page_type"] == "article"
    by = checks(g["result"])
    assert by["sitemap"]["status"] == "pass" and by["schema_syntax"]["status"] == "fail"
    rep = c.post(b + f"/grades/{g['grade_id']}/reproduce").json()
    assert rep["identical"] is True and rep["differences"] == []
    ev = c.get(b + f"/grades/{g['grade_id']}/evidence").json()
    assert ev["extraction"]["jsonld"][1]["ok"] is False and ev["context"]["sitemap_url_count"] == 2
    src = c.get(b + f"/grades/{g['grade_id']}/source")
    assert src.status_code == 200 and "{bad json" in src.text and src.headers["content-security-policy"] == "sandbox"

    q = c.get(b + "/queue").json()
    syn = next(r for r in q["items"] if r["check_id"] == "schema_syntax")
    assert syn["status"] == "open" and syn["evidence"]["grade_id"] == g["grade_id"]
    assert c.patch(b + f"/queue/{syn['rec_id']}", json={"status": "in_progress", "assignee": "dev@acme"}).json()["status"] == "in_progress"
    assert c.patch(b + f"/queue/{syn['rec_id']}", json={"status": "verified"}).status_code == 400
    # The customer fixes the page; re-checking verifies the recommendation with the new grade as evidence.
    site["https://acmecrm.io/blog/what-is-crm"] = (200, article(ldbad=False), "text/html")
    done = c.post(b + f"/queue/{syn['rec_id']}/recheck").json()
    assert done["status"] == "verified" and done["verified_grade_id"] and done["history"][-1]["event"] == "verified"
    assert "text/csv" in c.get(b + "/queue/export.csv").headers["content-type"]

    bulk = c.post(b + "/bulk", json={"source": "live", "urls": ["https://acmecrm.io/", "https://acmecrm.io/blog/what-is-crm"], "wait": True}).json()
    assert bulk["status"] == "completed" and bulk["done"] == 2 and bulk["summary"]["pages"] == 2
    assert c.post(b + "/bulk", json={"source": "live", "urls": ["https://evil.com/"]}).status_code == 400
    assert len(c.get(b + "/pages").json()) == 2
    assert len(c.get(b + "/trends", params={"url": "https://acmecrm.io/blog/what-is-crm"}).json()["series"]) == 3
    assert c.get(b + "/trends").json()["series"][0]["pages"] == 2

    d = c.post(b + "/drafts", json={"text": "# What is CRM software?\n\nCRM software is a system that keeps customer records for 12 teams.",
                                     "title": "New CRM intro", "target_url": "https://acmecrm.io/blog/what-is-crm",
                                     "prompts": ["what is crm software"]}).json()
    assert d["grade"]["source"] == "draft" and d["live"]["grade_id"] and len(d["prompts"]) == 1
    assert c.post(b + f"/grades/{d['grade']['grade_id']}/reproduce").json()["identical"] is True
    assert len(c.get(b + "/pages").json()) == 2  # drafts are not pages

    # Citation readiness and competitor comparison from observed runs.
    from app.workspace.prompts import add_prompt

    pr = add_prompt(org, pid, "What is CRM software?")
    nothing = c.post(b + "/compare", json={"prompt_id": pr["prompt_id"]}).json()
    assert nothing["result"]["status"] == "no_observations"
    _record_run(org, pid, pr["prompt_id"], pr["prompt_text"], ["https://rival.com/crm", "https://www.g2.com/x"])
    _record_run(org, pid, pr["prompt_id"], pr["prompt_text"], ["https://rival.com/crm", "https://acmecrm.io/blog/what-is-crm"], engine="chatgpt")
    _record_observation(org, pid, pr["prompt_id"], pr["prompt_text"], ["https://rival.com/crm"])  # plus one FAILED, not counted
    cited = c.get(b + "/citation/cited", params={"prompt_id": pr["prompt_id"]}).json()
    assert cited["runs"] == 3 and cited["competitor_pages"][0]["url_key"] == "rival.com/crm" and cited["competitor_pages"][0]["times"] == 3
    assert cited["engines"] == {"Perplexity": 1, "Chatgpt": 1, "gemini": 1}
    a = c.post(b + "/citation/assess", json={"prompt_id": pr["prompt_id"]}).json()
    assert a["url"] == "https://acmecrm.io/blog/what-is-crm" and a["result"]["observed"]["this_page_cited"] == 1
    assert a["result"]["prediction"]["available"] is False and len(a["competitor_grade_ids"]) >= 1
    cmp = c.post(b + "/compare", json={"prompt_id": pr["prompt_id"]}).json()["result"]
    assert cmp["status"] == "compared" and cmp["columns"][0]["role"] == "you"
    assert any(col["url"] == "https://rival.com/crm" and col["times_cited"] == 3 for col in cmp["columns"][1:])
    assert "Salesforce" in cmp["missing_entities"]
    dash = c.get(b + "/citation").json()
    row = next(r for r in dash["prompts"] if r["prompt_id"] == pr["prompt_id"])
    assert row["actual"]["runs"] == 3 and row["actual"]["runs_citing_you"] == 1 and row["readiness"]["score"] is not None
    assert row["likelihood"] is None and [x["key"] for x in dash["concepts"]] == ["readiness", "likelihood", "actual"]

    m = c.post(b + "/model/train").json()
    assert m["status"] == "insufficient_data" and "weights" not in m
    mo = c.get(b + "/model").json()
    assert mo["dataset"]["sufficiency"]["have"]["rows"] >= 3 and mo["in_use"] is None
    assert {r["value"] for r in mo["dataset"]["coverage"]["market"]} >= {"DE"}
    assert c.get(b + "/queue", params={"prompt_id": pr["prompt_id"]}).json()["items"][0]["kind"] == "citation"


def test_other_projects_cannot_read_grades(site):
    from app.main import app

    c1, c2 = TestClient(app), TestClient(app)
    _org, pid = _signup(c1)
    g = c1.post(f"/api/v1/projects/{pid}/readiness/grade", json={"url": "https://acmecrm.io/"}).json()
    _org2, pid2 = _signup(c2)
    assert c2.get(f"/api/v1/projects/{pid}/readiness/grades/{g['grade_id']}").status_code == 404
    assert c2.get(f"/api/v1/projects/{pid2}/readiness/grades/{g['grade_id']}").status_code == 404


def test_bulk_from_the_audit_crawl_uses_stored_html_and_rendering(site, monkeypatch):
    from app.main import app

    spa_raw = '<html><head><title>App</title></head><body><div id="root"></div><script src="/a.js"></script></body></html>'
    spa_rendered = "<html><head><title>App</title></head><body><main><h1>Pricing</h1><p>" + "Plans start at $12 per user. " * 20 + "</p></main></body></html>"
    pages = [{"url": "https://acmecrm.io/blog/what-is-crm", "status_code": 200, "raw_html": article(), "response_headers": {"content-type": "text/html"}},
             {"url": "https://acmecrm.io/pricing", "status_code": 200, "raw_html": spa_raw, "rendered_html": spa_rendered,
              "response_headers": {"content-type": "text/html"}},
             {"url": "https://acmecrm.io/gone", "status_code": 404, "raw_html": "<html></html>", "response_headers": {}}]
    monkeypatch.setattr(service, "_crawl", lambda org, project: {"analysis_id": "an_1", "pages": pages})
    c = TestClient(app)
    _org, pid = _signup(c)
    b = f"/api/v1/projects/{pid}/readiness"
    run = c.post(b + "/bulk", json={"source": "crawl", "wait": True}).json()
    assert run["status"] == "completed" and run["total"] == 2 and run["done"] == 2  # the 404 page is not graded
    rows = c.get(b + f"/bulk/{run['batch_id']}").json()["grades"]
    pricing = next(r for r in rows if r["url"].endswith("/pricing"))
    full = c.get(b + f"/grades/{pricing['grade_id']}").json()
    assert full["source"] == "crawl" and checks(full["result"])["rendering"]["status"] == "fail"
    assert checks(full["result"])["rendering"]["evidence"]["words_after_rendering"] > 100
    assert c.post(b + "/bulk", json={"source": "regrade", "wait": True}).json()["done"] == 2


def test_scheduled_regrade_and_interrupted_runs(site):
    import asyncio

    from app.main import app
    from app.readiness import store

    c = TestClient(app)
    org, pid = _signup(c)
    b = f"/api/v1/projects/{pid}/readiness"
    c.post(b + "/grade", json={"url": "https://acmecrm.io/"})
    old = (datetime.now(timezone.utc) - timedelta(days=9)).isoformat(timespec="seconds")
    with store._db() as conn:
        conn.execute("UPDATE rd_grades SET created_at=? WHERE project_id=?", (old, pid))
        # A run left 'running' by a restart three hours ago must not block anything.
        conn.execute("INSERT INTO rd_batches (batch_id, org_id, project_id, source, status, total, urls_json, created_at) "
                     "VALUES ('bat_stuck', ?, ?, 'live', 'running', 5, '[]', ?)", (org, pid, (datetime.now(timezone.utc) - timedelta(hours=3)).isoformat(timespec="seconds")))

    async def run():
        out = await service.scheduled_regrade()
        await asyncio.gather(*list(service._TASKS.values()))
        return out

    out = asyncio.run(run())
    assert out["regrades_started"] >= 1
    runs = c.get(b + "/bulk").json()
    assert next(r for r in runs if r["batch_id"] == "bat_stuck")["status"] == "failed"
    sched = next(r for r in runs if r["trigger"] == "scheduled")
    assert sched["status"] == "completed" and sched["done"] == 1
