"""Brand-safe GEO Content Studio and Citation Outreach: evidence checking, brand compliance, quality gates,
review lifecycle, publishing (with verification, scheduling, rollback), outreach discovery, scoring, drafting,
authorisation, sending, follow-ups, responses and publication verification."""
from __future__ import annotations

import asyncio
import json
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from app.geo_studio import content, evidence, outreach, publishers, research, store
from app.workflows import llm

COMP_TEXT = ("A CRM migration usually takes between 2 and 6 weeks for most mid-sized teams, depending on how much historic data "
             "needs cleaning. Rival CRM recommends exporting contacts first and deals second. ") * 4
ARTICLE_HTML = """<html><head><title>{title}</title></head><body><main><h1>{title}</h1>{body}</main></body></html>"""


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKSPACE_REGISTRY_DB", str(tmp_path / "projects.db"))
    monkeypatch.setenv("SOURCE_AI_CLASSIFICATION", "0")
    monkeypatch.setenv("BRAND_VAULT_EMBEDDINGS", "0")
    state = {"llm": [], "pages": {}, "sent": [], "credits": {"debited": 0, "refunded": 0}}

    async def fake_complete(org, choice, system, user, *, max_tokens, timeout_s, temperature=0.2):
        state["llm"].append({"system": system, "user": user})
        return {"text": state["answer"], "input_tokens": 900, "output_tokens": 400, "model": "test-model", "provider": "test",
                "cost_usd": 0.002, "cost_basis": "list_price"}

    monkeypatch.setattr(llm, "complete", fake_complete)
    monkeypatch.setattr(llm, "estimate_cost", lambda *a, **k: 0.01)
    monkeypatch.setattr(llm, "models", lambda org: [{"id": "platform", "label": "Test", "available": True}])

    async def fake_fetch(url):
        page = state["pages"].get(url.rstrip("/")) or state["pages"].get(url)
        if page is None:
            return 404, url, "", {}, [], None
        return 200, url, page, {"content-type": "text/html"}, [], None

    import app.readiness.service as rs

    monkeypatch.setattr(rs, "fetch_page", fake_fetch)
    monkeypatch.setattr(research, "_ai_cited", lambda org, project, prompt: {
        "status": "ok", "runs": 4, "engines": ["chatgpt"], "own_pages": [], "own_cited_runs": 0,
        "pages": [{"url": "https://rival.com/crm-migration", "url_key": "rival.com/crm-migration", "times": 3, "engines": ["chatgpt"]}]})
    state["pages"]["https://rival.com/crm-migration"] = ARTICLE_HTML.format(
        title="CRM migration guide", body="".join(f"<p>{COMP_TEXT}</p>" for _ in range(2)))

    from app.domain.commercial import execution_addons

    def debit(**kw):
        state["credits"]["debited"] += kw["credits"]
        return True, 100

    def refund(**kw):
        state["credits"]["refunded"] += kw["credits"]
        return 100

    monkeypatch.setattr(execution_addons.execution_billing, "authorize_and_debit", debit)
    monkeypatch.setattr(execution_addons.execution_billing, "refund", refund)
    return state


def _setup(domain="acmecrm.io"):
    from app.main import app

    c = TestClient(app)
    r = c.post("/api/v1/auth/signup", json={"full_name": "Owner", "email": f"gs_{uuid.uuid4().hex[:10]}@example.com",
                                            "password": "OwnerPass1", "organization_name": f"GS {uuid.uuid4().hex[:6]}"})
    assert r.status_code == 200, r.text
    pid = c.post("/api/v1/projects", json={"primary_domain": domain}).json()["project_id"]
    c.put(f"/api/v1/projects/{pid}/competitors", json={"competitors": [{"domain": "rival.com", "name": "Rival"}]})
    c.put(f"/api/v1/projects/{pid}/brand", json={"brand_name": "AcmeCRM", "industry": "software"})
    me = c.get("/api/v1/auth/me").json()["user"]
    org = me.get("org_id") or me["organization"]["org_id"]
    bv = f"/api/v1/projects/{pid}/brand-vault"
    d = c.get(bv + "/profile").json()["defaults"]
    draft = c.put(bv + "/profile", json={"data": {**d, "brand_positioning": "The CRM for small sales teams.", "brand_tone": "Plain and direct",
                                                  "forbidden_terminology": ["cheap"], "approved_terminology": ["pipeline"]}}).json()
    assert c.post(bv + "/profile/approve", json={"version": draft["version"]}).json()["status"] == "approved"
    claim_ids = {}
    for key, body, url in (("price", {"category": "pricing", "subject": "Starter price", "statement": "AcmeCRM plans start at $12 per user per month.",
                                      "value": "$12 per user per month"}, f"https://{domain}/pricing"),
                           ("teams", {"category": "company", "subject": "Customers", "statement": "AcmeCRM serves 4,000 sales teams.",
                                      "value": "4,000 sales teams"}, f"https://{domain}/customers")):
        cl = c.post(bv + "/claims", json=body).json()
        c.post(bv + f"/claims/{cl['claim_id']}/evidence", json={"kind": "url", "url": url})
        ok = c.post(bv + f"/claims/{cl['claim_id']}/approve", json={}).json()
        assert ok["status"] == "approved", ok
        claim_ids[key] = ok["claim_id"]
    return c, pid, org, claim_ids


def _clean(ids):
    return (f"# How to migrate your CRM\n\nMoving to AcmeCRM is a planned project, not a weekend task. Plans start at $12 per user per month [C:{ids['price']}].\n\n"
            f"## How long does a CRM migration take?\n\nMost teams finish a migration in 2 to 6 weeks [S1]. AcmeCRM serves 4,000 sales teams [C:{ids['teams']}].\n\n"
            "## What should you move first?\n\nStart with contacts and companies, then open deals, then your pipeline stages. Clean duplicates "
            "before importing, assign owners, and keep the old system read-only until reports match.\n")


# ------------------------------------------------------------------------------ evidence and brand checks
def test_evidence_checker_flags_unsupported_invented_and_unverified_statements():
    claims = [{"claim_id": "c1", "statement": "Plans start at $12 per user per month", "value": "$12", "evidence": [{"url": "https://acmecrm.io/pricing"}]},
              {"claim_id": "c2", "statement": "AcmeCRM serves 4,000 teams", "value": "4,000", "evidence": []}]
    sources = [{"id": "S1", "origin": "external", "url": "https://rival.com/crm", "title": "Guide", "text": "Migration takes 2 to 6 weeks."}]
    md = ("Plans start at $12 per user per month [C:c1].\nAcmeCRM serves 5,000 teams [C:c2].\nMigration takes 2 to 6 weeks [S1].\n"
          "Teams see a 40% lift in pipeline.\n“It changed how we sell,” said Jane Doe.\nSee [the study](https://made-up.org/x).\n"
          "Uptime is [VERIFY: confirm the SLA].\nAs shown in [S7].\n")
    r = evidence.check(md, claims=claims, sources=sources, own_hosts={"acmecrm.io"})
    by = {s["text"][:20]: s for s in r["statements"]}
    assert r["status"] == "fail"
    assert by["Plans start at $12 p"]["state"] == "supported" and by["Plans start at $12 p"]["origin"] == ["customer_fact"]
    assert by["Migration takes 2 to"]["origin"] == ["external"]
    assert "5000 does not appear" in by["AcmeCRM serves 5,000"]["problems"][0]
    assert by["Teams see a 40% lift"]["state"] == "unsupported"
    assert any("Testimonials" in p for p in by["“It changed how we s"]["problems"])
    assert any("invented citation" in p for p in by["See [the study](http"]["problems"])
    assert by["Uptime is [VERIFY: c"]["state"] == "needs_verification"
    assert any("fabricated citation" in p for p in by["As shown in."]["problems"])
    out = evidence.strip_markers(md, sources)
    assert "[C:c1]" not in out and "[S1]" not in out and "## Sources" in out and "https://rival.com/crm" in out


def test_brand_compliance_uses_the_approved_profile():
    prof = {"brand_name": "AcmeCRM", "forbidden_terminology": ["cheap"], "approved_terminology": ["pipeline"], "brand_tone": "Plain",
            "compliance_restrictions": ["Never say \"guaranteed\" about results"]}
    bad = evidence.brand_compliance("Acmecrm is cheap and results are guaranteed.", prof)
    msgs = " | ".join(f["message"] for f in bad["findings"])
    assert bad["status"] == "fail" and "cheap" in msgs and "guaranteed" in msgs and "Acmecrm" in msgs
    good = evidence.brand_compliance("AcmeCRM keeps your pipeline tidy.", prof)
    assert good["status"] == "pass" and good["used_terms"] == ["pipeline"] and any("Tone" in m for m in good["manual_checks"])
    assert evidence.brand_compliance("x", None)["status"] == "fail"


# ------------------------------------------------------------------------------ content lifecycle
def test_research_generation_gates_review_and_versioning(env):
    c, pid, org, ids = _setup()
    b = f"/api/v1/projects/{pid}/studio"
    meta = c.get(b + "/meta").json()
    assert len(meta["formats"]) == 10 and [g["key"] for g in meta["gates"]][0] == "research"
    assert c.post(b + "/content", json={"title": "x", "format": "nope", "target_prompt": "p"}).status_code == 422
    assert c.post(b + "/content", json={"title": "x", "format": "blog_post", "target_prompt": "p", "target_url": "https://other.com/a"}).status_code == 422
    item = c.post(b + "/content", json={"title": "How to migrate your CRM", "format": "blog_post", "target_prompt": "how long does a crm migration take",
                                        "target_keyword": "crm migration"}).json()
    cid = item["content_id"]
    assert item["status"] == "DRAFT"
    assert c.post(b + f"/content/{cid}/generate", json={}).status_code == 422  # research first

    res = c.post(b + f"/content/{cid}/research", json={}).json()
    assert res["blocks"]["ai_cited"]["status"] == "ok" and res["blocks"]["competitor_pages"]["status"] == "ok"
    assert res["blocks"]["brand"]["status"] == "ok" and len(res["blocks"]["brand"]["claims"]) == 2
    assert res["sources"][0]["id"] == "S1" and res["sources"][0]["origin"] == "external"
    assert "corpus" not in res and res["corpus_pages"][0]["origin"] == "competitor"
    assert res["blocks"]["serp"]["status"] == "not_requested"  # paid data is opt-in

    env["answer"] = _clean(ids) + "\nAcmeCRM is cheap. Customers see a 37% increase in win rates.\n"
    g = c.post(b + f"/content/{cid}/generate", json={"instructions": "Keep it short"}).json()
    sent = env["llm"][-1]
    assert "APPROVED BRAND CLAIMS" in sent["system"] or ids["price"] in sent["system"]
    assert "[S1]" in sent["user"] or "S1" in sent["user"]
    v = g["current"]
    assert v["source"] == "generated" and v["generation"]["model"] == "test-model" and v["generation"]["research_id"]
    gates = v["gates"]
    assert gates["gates"]["generation"]["status"] in ("pass", "warn") and "not a pass" in gates["gates"]["generation"]["summary"]
    assert gates["gates"]["evidence"]["status"] == "fail" and gates["gates"]["brand"]["status"] == "fail"
    assert set(gates["blocking"]) >= {"evidence", "brand"}
    assert json.loads(v["schema_jsonld"])["@graph"][0]["@type"] == "Article"
    r = c.post(b + f"/content/{cid}/transition", json={"action": "submit"})
    assert r.status_code == 422 and "Evidence validation" in r.json()["detail"]["message"]

    edited = c.put(b + f"/content/{cid}", json={"markdown": _clean(ids), "note": "Removed unsupported claims"}).json()
    assert edited["current_version"] == 2 and not edited["current"]["gates"]
    assert c.post(b + f"/content/{cid}/transition", json={"action": "submit"}).status_code == 422  # gates not run on v2
    g2 = c.post(b + f"/content/{cid}/gates").json()
    assert g2["version"] == 2 and not g2["blocking"], g2["blocking"]
    assert g2["gates"]["evidence"]["counts"]["customer_facts"] == 2 and g2["gates"]["evidence"]["counts"]["external"] == 1
    assert g2["gates"]["duplicate"]["status"] in ("pass", "warn") and g2["gates"]["duplicate"]["compared"] >= 1
    assert g2["gates"]["citation"]["status"] != "pass" or g2["gates"]["citation"]["score"] is not None
    assert g2["gates"]["approval"]["status"] == "pending"
    sub = c.post(b + f"/content/{cid}/transition", json={"action": "submit"}).json()
    assert sub["status"] == "IN_REVIEW"
    assert c.put(b + f"/content/{cid}", json={"markdown": "x"}).status_code == 422  # in review: locked
    assert c.post(b + f"/content/{cid}/transition", json={"action": "request_changes"}).status_code == 422  # note required
    ch = c.post(b + f"/content/{cid}/transition", json={"action": "request_changes", "note": "Add a sources section"}).json()
    assert ch["status"] == "CHANGES_REQUESTED"
    c.post(b + f"/content/{cid}/transition", json={"action": "submit"})
    adv = g2["advisory_failures"]
    body = {"action": "approve", "note": "Advisory findings reviewed and accepted", "acknowledge_advisory": True} if adv else {"action": "approve"}
    ap = c.post(b + f"/content/{cid}/transition", json=body).json()
    assert ap["status"] == "APPROVED" and ap["approved_version"] == 2
    rev = [r for r in ap["reviews"] if r["action"] == "approved"][0]
    assert rev["version"] == 2 and rev["sha256"] == ap["current"]["sha256"] and rev["actor"]
    assert [q["content_id"] for q in c.get(b + "/review-queue").json()] == [cid]

    again = c.put(b + f"/content/{cid}", json={"markdown": _clean(ids) + "\nOne more line.\n"}).json()
    assert again["status"] == "DRAFT" and again["approved_version"] == 2 and again["current_version"] == 3
    assert any(r["action"] == "edited" and "does not carry over" in r["note"] for r in again["reviews"])
    d = c.get(b + f"/content/{cid}/diff", params={"a": 2, "b": 3}).json()
    assert d["added"] == 2 and d["removed"] == 0
    arch = c.post(b + f"/content/{cid}/transition", json={"action": "archive"}).json()
    assert arch["status"] == "ARCHIVED"
    assert c.post(b + f"/content/{cid}/transition", json={"action": "restore"}).json()["status"] == "DRAFT"
    audit = c.get(b + "/audit", params={"subject_id": cid}).json()
    assert {"content.created", "content.researched", "content.gates_run", "content.approve"} <= {a["action"] for a in audit}

    c2, pid2, _, _ = _setup("other.io")
    assert c2.get(f"/api/v1/projects/{pid}/studio/content/{cid}").status_code == 404
    assert c2.get(f"/api/v1/projects/{pid2}/studio/content/{cid}").status_code == 404


def _approved_item(c, b, ids, env, **extra):
    item = c.post(b + "/content", json={"title": "How to migrate your CRM", "format": "blog_post", "target_prompt": "how long does a crm migration take",
                                        **extra}).json()
    cid = item["content_id"]
    c.post(b + f"/content/{cid}/research", json={})
    c.put(b + f"/content/{cid}", json={"markdown": _clean(ids)})
    g = c.post(b + f"/content/{cid}/gates").json()
    assert not g["blocking"], g["blocking"]
    c.post(b + f"/content/{cid}/transition", json={"action": "submit"})
    r = c.post(b + f"/content/{cid}/transition", json={"action": "approve", "note": "Reviewed advisory findings", "acknowledge_advisory": True})
    assert r.json()["status"] == "APPROVED", r.text
    return cid


def _wordpress(monkeypatch, env, *, fail=False):
    calls = []
    posts = {}

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append((req.method, str(req.url)))
        if req.method == "POST" and req.url.path == "/wp-json/wp/v2/posts":
            if fail:
                return httpx.Response(500, text="boom")
            data = json.loads(req.content)
            posts[101] = data
            env["pages"]["https://blog.acmecrm.io/how-to-migrate-your-crm"] = ARTICLE_HTML.format(title=data["title"], body=data["content"])
            return httpx.Response(201, json={"id": 101, "status": "publish", "link": "https://blog.acmecrm.io/how-to-migrate-your-crm"})
        if req.method == "DELETE" and req.url.path == "/wp-json/wp/v2/posts/101":
            return httpx.Response(200, json={"id": 101, "status": "trash"})
        return httpx.Response(404)

    monkeypatch.setattr(publishers, "TRANSPORT", httpx.MockTransport(handler))
    creds = SimpleNamespace(api_url="https://blog.acmecrm.io", username="u", app_password="p", api_key=None, access_token=None)
    integ = SimpleNamespace(integration_id="int_wp", name="Blog", provider="wordpress", target_url="https://blog.acmecrm.io", settings={})
    monkeypatch.setattr(content, "_integration", lambda org, iid: (integ, SimpleNamespace(credentials=creds)))
    import app.core.security.ssrf as ssrf

    monkeypatch.setattr(ssrf, "is_safe_url", lambda u, *a, **k: (True, ""))
    return calls, posts


def test_publish_verify_history_and_rollback(env, monkeypatch):
    c, pid, org, ids = _setup()
    b = f"/api/v1/projects/{pid}/studio"
    item = c.post(b + "/content", json={"title": "Draft", "format": "faq", "target_prompt": "crm"}).json()
    assert c.post(b + f"/content/{item['content_id']}/publish", json={"integration_id": "int_wp"}).status_code == 422  # not approved
    cid = _approved_item(c, b, ids, env)
    calls, posts = _wordpress(monkeypatch, env)
    pv = c.get(b + f"/content/{cid}/preview", params={"integration_id": "int_wp"}).json()
    assert "Create a new post" in pv["action"] and "[C:" not in pv["html"] and "<h2>" in pv["html"] and "application/ld+json" in pv["html"]
    out = c.post(b + f"/content/{cid}/publish", json={"integration_id": "int_wp"}).json()
    assert out["status"] == "PUBLISHED" and out["published_url"] == "https://blog.acmecrm.io/how-to-migrate-your-crm"
    pub = out["publishes"][0]
    assert pub["status"] == "live" and pub["verification"]["status"] == "verified" and pub["credits_charged"] == content.PUBLISH_CREDITS
    assert "previous" not in pub["result"]  # rollback snapshot stays server-side
    assert "<script>" not in posts[101]["content"] and "[C:" not in posts[101]["content"] and "## Sources" not in posts[101]["content"]
    assert "rival.com/crm-migration" in posts[101]["content"]  # the cited external source is listed
    assert out["current"]["gates"] is not None
    rb = c.post(b + f"/publishes/{pub['publish_id']}/rollback").json()
    assert "trash" in rb["message"] and ("DELETE", "https://blog.acmecrm.io/wp-json/wp/v2/posts/101") in calls
    after = c.get(b + f"/content/{cid}").json()
    assert after["status"] == "APPROVED" and after["published_url"] is None and after["publishes"][0]["status"] == "rolled_back"
    assert c.post(b + f"/publishes/{pub['publish_id']}/rollback").status_code == 422


def test_failed_publish_refunds_and_scheduled_publish_runs(env, monkeypatch):
    c, pid, org, ids = _setup()
    b = f"/api/v1/projects/{pid}/studio"
    cid = _approved_item(c, b, ids, env)
    _wordpress(monkeypatch, env, fail=True)
    out = c.post(b + f"/content/{cid}/publish", json={"integration_id": "int_wp"}).json()
    assert out["status"] == "PUBLISH_FAILED" and "HTTP 500" in out["publishes"][0]["message"]
    assert env["credits"] == {"debited": 15, "refunded": 15}

    _wordpress(monkeypatch, env)
    when = (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat()
    sch = c.post(b + f"/content/{cid}/publish", json={"integration_id": "int_wp", "scheduled_for": when}).json()
    p = sch["publishes"][0]
    assert p["status"] == "scheduled" and sch["status"] == "PUBLISH_FAILED"
    store.update("gs_publishes", "publish_id", p["publish_id"], {"scheduled_for": store.now(datetime.now(timezone.utc) - timedelta(minutes=1))})
    from app.workspace.store import get_registry

    proj = get_registry().get_project(org, pid)
    monkeypatch.setattr(get_registry(), "get_project", lambda o, x: proj)
    assert asyncio.run(content.run_due_publishes()) == 1
    done = c.get(b + f"/content/{cid}").json()
    assert done["status"] == "PUBLISHED" and done["publishes"][0]["status"] == "live"
    assert asyncio.run(content.run_due_publishes()) == 0


def test_publish_is_blocked_when_brand_facts_changed_after_approval(env, monkeypatch):
    c, pid, org, ids = _setup()
    b = f"/api/v1/projects/{pid}/studio"
    cid = _approved_item(c, b, ids, env)
    calls, _ = _wordpress(monkeypatch, env)
    from app.brand_vault import factcheck

    monkeypatch.setattr(factcheck, "check_text", lambda org, project, text: [
        {"status": "CONTRADICTED", "statement": "Plans start at $12", "explanation": "Now $15", "claim_ids": [ids["price"]], "start": 0, "end": 1}])
    out = c.post(b + f"/content/{cid}/publish", json={"integration_id": "int_wp"}).json()
    assert out["status"] == "PUBLISH_FAILED" and out["publishes"][0]["status"] == "blocked"
    assert not calls and env["credits"]["debited"] == 0


def test_performance_reports_measured_and_unmeasured_metrics(env, monkeypatch):
    c, pid, org, ids = _setup()
    b = f"/api/v1/projects/{pid}/studio"
    cid = _approved_item(c, b, ids, env, target_keyword="crm migration")
    assert c.get(b + f"/content/{cid}/performance").json()["status"] == "not_published"
    _wordpress(monkeypatch, env)
    c.post(b + f"/content/{cid}/publish", json={"integration_id": "int_wp"})
    perf = c.get(b + f"/content/{cid}/performance").json()
    assert perf["status"] == "measured" and set(perf["metrics"]) >= {"rankings", "ai_citations", "prompt_visibility", "ai_referrals", "conversions", "revenue"}
    for m in perf["metrics"].values():
        assert m["status"] in ("measured", "not_measured") and (m["status"] == "measured" or m["reason"])
    assert perf["next_actions"]


# ------------------------------------------------------------------------------ outreach
def _prospects(monkeypatch, env):
    from app.workspace import pr_prospects

    monkeypatch.setattr(pr_prospects, "discover", lambda org, project, include_backlink_gap=False: {
        "status": "DERIVED", "sources": {"ai_answers": {"status": "OBSERVED"}},
        "prospects": [{"domain": "crmreviews.net", "ai_citations": 3, "competitor_links": 1, "sources": ["ai_answers", "backlink_gap"], "channel": False,
                       "source_category": "UNKNOWN", "domain_rank": 420, "evidence": [
                           {"source": "ai_answers", "detail": "Cited in 3 live AI answers", "url": "https://crmreviews.net/best-crm-for-small-teams"}]},
                      {"domain": "reddit.com", "ai_citations": 5, "competitor_links": 0, "sources": ["ai_answers"], "channel": True,
                       "source_category": "FORUM", "evidence": [{"source": "ai_answers", "detail": "Cited in 5 answers", "url": "https://reddit.com/r/crm"}]}]})
    env["pages"]["https://crmreviews.net/best-crm-for-small-teams"] = (
        '<html><head><title>Best CRM for small sales teams: pricing compared</title></head><body><main>'
        '<h1>Best CRM for small sales teams</h1><p class="byline">By Dana Writer</p><h2>CRM pricing for sales teams</h2>'
        '<p>We compare CRM pricing for small sales teams. Rival is our pick.</p><a href="https://rival.com/">Rival</a>'
        '<a href="mailto:editor@crmreviews.net">Email the editor</a><a href="/contact">Contact</a></main></body></html>')


def test_outreach_discovery_scoring_and_qualification(env, monkeypatch):
    c, pid, org, ids = _setup()
    o = f"/api/v1/projects/{pid}/outreach"
    _prospects(monkeypatch, env)
    d = c.post(o + "/discover", json={}).json()
    assert d["added"] == 2 and d["score_method"]["factors"][0]["key"] == "topical_relevance"
    ps = {p["domain"]: p for p in c.get(o + "/prospects").json()}
    rv, rd = ps["crmreviews.net"], ps["reddit.com"]
    assert rv["kind"] == "review" and rd["kind"] == "community"
    assert rv["reasons"] and "Cited in 3 live AI answers" in rv["reasons"][0]
    assert rv["factors"]["factors"]["domain_quality"]["score"] == 42
    assert rv["factors"]["factors"]["topical_relevance"]["score"] is None  # not inspected: not guessed
    assert not rv["factors"]["eligibility"]["eligible"]
    assert c.post(o + f"/prospects/{rv['prospect_id']}/decide", json={"action": "qualify"}).status_code == 422
    insp = c.post(o + f"/prospects/{rv['prospect_id']}/inspect").json()
    assert insp["inspection"]["emails"] == ["editor@crmreviews.net"] and insp["inspection"]["competitor_links"] == {"rival.com": 1}
    assert insp["inspection"]["byline"] or insp["factors"]["factors"]["editorial_suitability"]["score"] >= 80
    f = insp["factors"]["factors"]
    assert f["contact_availability"]["score"] == 100 and f["evidence_strength"]["score"] > 0 and f["competitor_citations"]["score"] > 0
    assert insp["score"] is not None and insp["factors"]["eligibility"]["eligible"], insp["factors"]["eligibility"]
    q = c.post(o + f"/prospects/{rv['prospect_id']}/decide", json={"action": "qualify"}).json()
    assert q["status"] == "QUALIFIED" and any("score" in h["summary"] for h in q["history"])
    c.post(o + f"/prospects/{rd['prospect_id']}/inspect")
    r = c.post(o + f"/prospects/{rd['prospect_id']}/decide", json={"action": "qualify"})
    assert r.status_code == 422 and "Community" in r.json()["detail"]["message"]
    assert c.post(o + f"/prospects/{rd['prospect_id']}/decide", json={"action": "reject", "note": "Forum"}).json()["status"] == "REJECTED"
    assert c.post(o + f"/prospects/{rv['prospect_id']}/contacts", json={"email": "x@y.com", "source": ""}).status_code == 422


def test_outreach_draft_approval_authorisation_send_follow_up_response_and_verification(env, monkeypatch):
    c, pid, org, ids = _setup()
    o = f"/api/v1/projects/{pid}/outreach"
    _prospects(monkeypatch, env)
    c.post(o + "/discover", json={})
    prid = next(p for p in c.get(o + "/prospects").json() if p["domain"] == "crmreviews.net")["prospect_id"]
    c.post(o + f"/prospects/{prid}/inspect")
    camp = c.post(o + "/campaigns", json={"name": "Review sites", "outreach_type": "product_inclusion", "our_url": "https://acmecrm.io/pricing",
                                          "follow_up_days": 5, "max_follow_ups": 1}).json()
    assert c.post(o + "/campaigns", json={"name": "x", "outreach_type": "product_inclusion", "our_url": "https://evil.com/"}).status_code == 422
    c.post(o + f"/prospects/{prid}/decide", json={"action": "qualify", "campaign_id": camp["campaign_id"]})

    env["answer"] = "Subject: AcmeCRM for your list\n\nHi Dana, your page [S1] compares CRMs. AcmeCRM serves 9,000 sales teams. Happy to share details."
    bad = c.post(o + f"/prospects/{prid}/draft", json={"outreach_type": "product_inclusion"}).json()
    assert bad["status"] == "DRAFTED" and bad["validation"]["status"] == "fail" and any("9,000" in p for p in bad["validation"]["problems"])
    assert c.post(o + f"/messages/{bad['message_id']}/decide", json={"action": "approve"}).status_code == 422
    env["answer"] = (f"Subject: AcmeCRM for your small-team CRM list\n\nHi Dana, your comparison of CRMs for small sales teams [S1] is useful. "
                     f"AcmeCRM serves 4,000 sales teams [C:{ids['teams']}] and plans start at $12 per user per month [C:{ids['price']}]. "
                     "If it fits, I can send screenshots or answer questions.")
    m = c.post(o + f"/prospects/{prid}/draft", json={"outreach_type": "product_inclusion"}).json()
    assert m["status"] == "AWAITING_APPROVAL" and m["to_email"] == "editor@crmreviews.net", m["validation"]
    assert c.get(o + f"/prospects/{prid}").json()["status"] == "AWAITING_APPROVAL"
    assert [x["message_id"] for x in c.get(o + "/approvals").json() if x["status"] == "AWAITING_APPROVAL"] == [m["message_id"]]
    assert c.post(o + f"/messages/{m['message_id']}/send").status_code == 422  # not approved
    assert c.post(o + f"/messages/{m['message_id']}/decide", json={"action": "approve"}).json()["status"] == "APPROVED"
    r = c.post(o + f"/messages/{m['message_id']}/send")
    assert r.status_code == 422 and "authorisation" in r.json()["detail"]["message"]
    assert c.post(o + "/authorisation", json={"sender_name": "Sam", "reply_to": "bad", "outreach_types": ["product_inclusion"],
                                              "statement": "x"}).status_code == 422
    auth = c.post(o + "/authorisation", json={"sender_name": "Sam at AcmeCRM", "reply_to": "sam@acmecrm.io", "postal_address": "1 Main St",
                                              "outreach_types": ["product_inclusion"], "daily_limit": 5,
                                              "statement": "I approve outreach on behalf of AcmeCRM to publishers listed in this workspace."}).json()
    assert auth["sender_name"] == "Sam at AcmeCRM"

    from app.core import notifications

    monkeypatch.setattr(notifications, "notify", lambda **kw: {"delivery_status": "not_configured", "detail": "no smtp"})
    r = c.post(o + f"/messages/{m['message_id']}/send")
    assert r.status_code == 422 and "not configured" in r.json()["detail"]["message"]
    assert c.get(o + f"/prospects/{prid}").json()["status"] == "APPROVED"  # never pretends to have sent

    def sent(**kw):
        env["sent"].append(kw)
        return {"delivery_status": "sent", "detail": kw["to_email"]}

    monkeypatch.setattr(notifications, "notify", sent)
    s = c.post(o + f"/messages/{m['message_id']}/send").json()
    assert s["status"] == "SENT" and s["delivery_status"] == "sent" and s["follow_up_at"]
    mail = env["sent"][0]
    assert mail["reply_to"] == "sam@acmecrm.io" and "[C:" not in mail["body"] and "[S1]" not in mail["body"] and "unsubscribe" in mail["body"]
    assert "1 Main St" in mail["body"]

    store.update("gs_messages", "message_id", m["message_id"], {"follow_up_at": store.now(datetime.now(timezone.utc) - timedelta(minutes=1))})
    assert outreach.prepare_follow_ups() == 1 and outreach.prepare_follow_ups() == 0
    fu = [x for x in c.get(o + "/approvals").json() if x["kind"] == "follow_up"][0]
    assert fu["status"] == "AWAITING_APPROVAL"
    resp = c.post(o + f"/prospects/{prid}/response", json={"outcome": "positive", "summary": "Will add you next week"}).json()
    assert resp["status"] == "RESPONDED"
    assert next(x for x in resp["messages"] if x["message_id"] == fu["message_id"])["status"] == "CANCELLED"

    env["pages"]["https://crmreviews.net/best-crm-for-small-teams-2027"] = (
        '<html><head><title>Best CRM 2027</title></head><body><main><p>AcmeCRM is a good fit for small teams. '
        '<a href="https://acmecrm.io/pricing">AcmeCRM pricing</a></p></main></body></html>')
    assert c.post(o + f"/prospects/{prid}/verify", json={"url": "https://elsewhere.com/x"}).status_code == 422
    v = c.post(o + f"/prospects/{prid}/verify", json={"url": "https://crmreviews.net/best-crm-for-small-teams-2027"}).json()
    assert v["status"] == "PUBLISHED" and v["verification"]["mentions_brand"] and v["verification"]["links_to_you"][0]["url"] == "https://acmecrm.io/pricing"
    kinds = [h["kind"] for h in c.get(o + f"/prospects/{prid}/history").json()]
    assert {"discovered", "inspected", "drafted", "approved", "email", "response", "verified"} <= set(kinds)
    perf = c.get(o + "/results").json()["overall"]
    assert perf["messages_sent"] == 1 and perf["published"] == 1 and perf["verified_backlinks"] == 1 and perf["response_rate"] == 100.0
    assert perf["delivery_not_configured"] == 0  # the earlier attempt is recorded on the message, which was later sent

    c.delete(o + "/authorisation")
    assert c.get(o + "/authorisation").json()["authorisation"] is None
    c2, _, _, _ = _setup("other.io")
    assert c2.get(f"/api/v1/projects/{pid}/outreach/prospects/{prid}").status_code == 404


def test_unsubscribe_marks_do_not_contact_and_blocks_drafting(env, monkeypatch):
    c, pid, org, ids = _setup()
    o = f"/api/v1/projects/{pid}/outreach"
    _prospects(monkeypatch, env)
    c.post(o + "/discover", json={})
    prid = next(p for p in c.get(o + "/prospects").json() if p["domain"] == "crmreviews.net")["prospect_id"]
    store.update("gs_prospects", "prospect_id", prid, {"status": "SENT"})
    out = c.post(o + f"/prospects/{prid}/response", json={"outcome": "unsubscribe", "summary": "Please remove me"}).json()
    assert out["status"] == "CLOSED" and out["do_not_contact"] == 1
    store.update("gs_prospects", "prospect_id", prid, {"status": "QUALIFIED"})
    r = c.post(o + f"/prospects/{prid}/draft", json={"outreach_type": "product_inclusion"})
    assert r.status_code == 422 and "do not contact" in r.json()["detail"]["message"]
